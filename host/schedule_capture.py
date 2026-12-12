"""Capture QNX replay logs and time-aligned WSL scheduling samples."""

import argparse
import csv
import json
from pathlib import Path
import select
import subprocess
import threading
import time
import uuid

from matrix import LOADS, chaoslab, run_trial
from run_fingerprint import record_environment


def calibrate(clock, output, phase, count=12):
    for _ in range(count):
        before = time.monotonic_ns()
        clock.stdin.write(b"now\n")
        clock.stdin.flush()
        if not select.select([clock.stdout], [], [], 3)[0]:
            raise TimeoutError("QNX clock probe did not respond")
        reply = clock.stdout.readline()
        after = time.monotonic_ns()
        output.writerow((phase, before, int(reply), after))


def probe_during_trial(clock, writer, stop, cadence, errors):
    try:
        while not stop.wait(cadence):
            calibrate(clock, writer, "during", count=1)
    except (OSError, ValueError) as exc:
        errors.append(str(exc))


def sample_tasks(tasks, stop, writer, errors):
    reads = []
    try:
        for task in tasks:
            reads.append((int(task.name), (task / "schedstat").open(), (task / "stat").open()))
        sample = 0
        while not stop.is_set():
            for tid, schedstat, stat in reads:
                before = time.monotonic_ns()
                schedstat.seek(0)
                runtime, runqueue, slices = (int(x) for x in schedstat.read().split())
                stat.seek(0)
                state = stat.read().rsplit(")", 1)[1].split()[0]
                after = time.monotonic_ns()
                writer.writerow((sample, tid, before, after, runtime, runqueue, slices, state))
            sample += 1
            stop.wait(0.005)
    except (OSError, ValueError, IndexError) as exc:
        errors.append(str(exc))
    finally:
        for _, schedstat, stat in reads:
            schedstat.close()
            stat.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", required=True, type=int)
    parser.add_argument("--helpers", required=True)
    parser.add_argument("--clock-echo", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--n", type=int, default=6)
    parser.add_argument("--fault", choices=("kill", "freeze"), default="kill")
    parser.add_argument("--load", choices=LOADS, default="p10")
    parser.add_argument("--jitter-us", type=int, choices=range(9901), metavar="0..9900",
                        default=7500)
    parser.add_argument("--warmup", type=int, default=1, help="unloaded seconds before arming")
    parser.add_argument("--probe-ms", type=int, default=0,
                        help="guest clock probe interval during the replay (zero disables)")
    args = parser.parse_args()
    if args.n < 1 or args.warmup < 1 or args.probe_ms < 0:
        parser.error("trial count and warmup must be positive and probe interval nonnegative")
    if not all(part.isalnum() or part in "/_-" for part in args.clock_echo):
        parser.error("--clock-echo must be a simple guest path")
    args.out.mkdir(parents=True, exist_ok=False)
    record_environment(args.out / "environment.json")
    process = Path(f"/proc/{args.pid}")
    tasks = sorted((process / "task").iterdir())
    (args.out / "host.json").write_text(json.dumps(
        {"pid": args.pid, "argv": (process / "cmdline").read_text().split("\0")[:-1],
         "tasks": {task.name: (task / "comm").read_text().strip() for task in tasks},
         "fault": args.fault, "load": args.load, "jitter_us": args.jitter_us, "launcher": "default",
         "warmup_seconds": args.warmup, "sampler_sleep_ms": 5,
         "probe_ms": args.probe_ms,
         "clock": "CLOCK_MONOTONIC"}, indent=2))
    guest = f"/tmp/chaoslab-host-{uuid.uuid4().hex[:12]}"
    clock_cmd = chaoslab.SSH + [f"{chaoslab.QPATH}; exec {args.clock_echo}"]
    capture_failed = False
    with (args.out / "clock-ssh.log").open("wb") as clock_log:
        clock = subprocess.Popen(clock_cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=clock_log)
        try:
            with (args.out / "results.jsonl").open("w") as output:
                for index in range(args.n):
                    label = f"{index:03}"
                    host = args.out / f"{label}-host"
                    host.mkdir()
                    with (host / "clock.csv").open("w", newline="") as anchors, \
                            (host / "schedstat.csv").open("w", newline="") as stats:
                        bounds = csv.writer(anchors)
                        bounds.writerow(("phase", "host_before_ns", "guest_ns", "host_after_ns"))
                        writer = csv.writer(stats)
                        writer.writerow(("sample", "tid", "before_ns", "after_ns", "runtime_ns",
                                         "runqueue_ns", "slices", "state"))
                        stop = threading.Event()
                        errors = []
                        sampler = threading.Thread(target=sample_tasks, args=(tasks, stop, writer, errors))
                        sampler.start()
                        try:
                            calibrate(clock, bounds, "before")
                            probe_stop = threading.Event()
                            probe = None
                            if args.probe_ms:
                                probe = threading.Thread(
                                    target=probe_during_trial,
                                    args=(clock, bounds, probe_stop, args.probe_ms / 1000, errors))
                                probe.start()
                            try:
                                result = run_trial("motor_watchdog_v2", args.fault, args.load, args.jitter_us,
                                                   args.out / label, f"{guest}-{label}", args.helpers,
                                                   candidate=True, scheduler=True, warmup=args.warmup)
                            except (ValueError, OSError, subprocess.SubprocessError) as exc:
                                result = {"R1": "ERROR", "R2": "ERROR", "error": str(exc)}
                            finally:
                                if probe is not None:
                                    probe_stop.set()
                                    probe.join()
                            calibrate(clock, bounds, "after")
                        finally:
                            stop.set()
                            sampler.join()
                        record = json.dumps(dict(trial=label, fault=args.fault, load=args.load, jitter_us=args.jitter_us,
                                                 sampler_errors=errors, **result))
                        print(record, file=output, flush=True)
                        print(record, flush=True)
                        capture_failed |= bool(errors or result.get("error"))
        finally:
            clock.stdin.close()
            try:
                clock.wait(timeout=3)
            except subprocess.TimeoutExpired:
                clock.terminate()
                clock.wait(timeout=3)
            clock.stdout.close()
    return int(capture_failed)


if __name__ == "__main__":
    raise SystemExit(main())
