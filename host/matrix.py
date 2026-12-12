"""Run the crash/freeze and CPU-load matrix on the dedicated QNX guest."""

import argparse
import csv
import io
import json
import platform
import random
import re
import shlex
import subprocess
import uuid
from collections import Counter
from pathlib import Path

import chaoslab
from guest_storage import archive_trials, check_space

LOADS = {"none": (0, 0), "p10": (10, 1), "p49": (49, 1), "p49x2": (49, 2)}
from limits import LIMITS_SHA256, R2_NS as R2_LIMIT_NS, R3_MS
from run_fingerprint import record_environment
TRIAL = r"""
set -e
dir=$1 build=$2 fault=$3 jitter=$4 priority=$5 copies=$6 helpers=$7 nav_bin=$8 trace=$9 warmup=${10}
mkdir "$dir"
if pidin ar | awk '$1 ~ /^[0-9]+$/ && $2 ~ /^(\/data\/var)?\/tmp\/(matrix_timed_[^/ ]+\/)?(nav|motor[^/ ]*|hog[^/ ]*)$/ {found=1} END {exit !found}'; then
    echo "Existing ChaosLab processes" >&2
    exit 1
fi
for name in motor.csv nav.pid; do
    if [ -e "/tmp/$name" ]; then mv "/tmp/$name" "$dir/previous-$name"; fi
done
motor= nav= hogs= tracer=
cleanup() {
    for child in $hogs $nav $motor; do kill -KILL "$child" 2>/dev/null || true; done
    if [ -n "$tracer" ]; then kill -INT "$tracer" 2>/dev/null || true; fi
}
trap cleanup EXIT
if [ "$trace" = 1 ]; then
    tracelogger -s "$((warmup + 5))" -F 1 -F 2 -f "$dir/scheduler.kev" > "$dir/tracelogger.log" 2>&1 &
    tracer=$!
fi
if [ "$trace" != skip ]; then
    sleep 1
fi
if [ -n "$tracer" ]; then
    kill -0 "$tracer"
fi
"$build" > "$dir/motor.log" 2>&1 &
motor=$!
printf 'motor_pid=%s\n' "$motor"
sleep 1
"$nav_bin" > "$dir/nav.log" 2>&1 &
nav=$!
sleep "$warmup"
test "$(cat /tmp/nav.pid)" = "$nav"
if [ "$copies" -gt 0 ]; then
    marker=$(/tmp/load_marker start)
    printf '%s\n' "$marker"
    start=$((${marker##*t_ns=} + 500000000))
    fault_at=$((start + 5000000))
    index=1
    while [ "$index" -le "$copies" ]; do
        "$helpers/hog_ms" "$priority" 1000 "$start" > "$dir/hog-$index.log" 2>&1 &
        hogs="$hogs $!"
        index=$((index + 1))
    done
    "$helpers/inject" "$fault" "$nav" "$jitter" "$fault_at"
else
    "$helpers/inject" "$fault" "$nav" "$jitter"
fi
for child in $hogs; do wait "$child"; done
hogs=
if [ "$copies" -gt 0 ]; then
    /tmp/load_marker end
    cat "$dir"/hog-*.log
else
    sleep 1
fi
/tmp/inject shutdown
wait "$motor"
motor=
cat "$dir/motor.log"
cp /tmp/motor.csv "$dir/motor.csv"
if [ -n "$tracer" ]; then
    wait "$tracer"
    tracer=
    test -s "$dir/scheduler.kev"
fi
"""


def scenarios(count, seed):
    pairs = [(fault, load) for fault in ("kill", "freeze") for load in LOADS]
    grid = [(fault, load, 0) for fault, load in pairs]
    grid.extend((fault, load, jitter) for jitter in (2500, 5000, 7500, 9900)
                for fault, load in pairs)
    rng = random.Random(seed)
    while len(grid) < count:
        fault, load = rng.choice(pairs)
        grid.append((fault, load, rng.randrange(9901)))
    return grid[:count]


def evaluate(contents, terminal, copies, r1_ms=None, r2_ns=None):
    limit_ms = chaoslab.LIMIT_MS if r1_ms is None else r1_ms
    r2_limit_ns = R2_LIMIT_NS if r2_ns is None else r2_ns
    reader = csv.DictReader(io.StringIO(contents))
    if reader.fieldnames != ["t_ns", "event", "a", "b"]:
        raise ValueError("Unexpected motor CSV header")
    rows = []
    for row in reader:
        if None in row or any(value is None for value in row.values()):
            raise ValueError(f"Incomplete motor CSV row at line {reader.line_num}")
        rows.append((int(row["t_ns"]), row["event"], int(row["a"]), int(row["b"])))
    rows.sort()
    exported = re.findall(r"motor replied: status=0 value=(\d+)", terminal)
    if exported != [str(len(rows))]:
        raise ValueError("CSV row count does not match the motor's shutdown reply")
    faults = [b for _, event, a, b in rows if event == "MARKER" and a == 1]
    if len(faults) != 1 or re.findall(r"\bt0=(\d+)", terminal) != [str(faults[0])]:
        raise ValueError("Fault marker missing, duplicated, or inconsistent with injector output")
    t0 = faults[0]
    if not any(t >= t0 + round(limit_ms * 1e6) for t, _, _, _ in rows):
        # A stopped motor can legitimately have no further events. Require post-fault
        # evidence before interpreting a missing STOP as a deadline violation.
        if not any(t >= t0 and event == "STOP" for t, event, _, _ in rows):
            raise ValueError("Trace ended before the STOP deadline could be evaluated")
    states = [event for t, event, _, _ in rows if t < t0 and event in ("STOP", "RESUME")]
    prefault_stops = [(t, age) for t, event, _, age in rows if t < t0 and event == "STOP"]
    last_cmd = max((t for t, event, _, _ in rows if t < t0 and event == "CMD_RX"),
                   default=None)
    stop = next((t for t, event, _, _ in rows if t >= t0 and event == "STOP"), None)
    latency = (stop - t0) / 1e6 if stop is not None else None
    r1 = ("ERROR" if latency is None else "PASS" if latency <= limit_ms else "FAIL") if states and states[-1] == "RESUME" else "INVALID"
    if r1 != "INVALID" and stop is None:
        r1 = "FAIL"
    r2, tick_ms, deadline_ns, wake_ns = "N/A", None, None, None
    preload_stops, stops_before_arming, stops_during_arming = None, None, None
    main_ms = None
    error = "Motor did not start the fault in RUNNING" if r1 == "INVALID" else ""
    if copies:
        starts = [b for _, event, a, b in rows if event == "MARKER" and a == 101]
        ends = [b for _, event, a, b in rows if event == "MARKER" and a == 102]
        windows = [(int(a), int(b)) for a, b in
                   re.findall(r"start_ns=(\d+) end_ns=(\d+)", terminal)]
        if (len(starts) != 1 or len(ends) != 1 or len(windows) != copies
                or not all(starts[0] <= a <= t0 < b <= ends[0] for a, b in windows)):
            raise ValueError("Fault did not overlap all verified load intervals")
        start = max(a for a, _ in windows)
        end = min(b for _, b in windows)
        first_load_start = min(a for a, _ in windows)
        stops_before_arming = sum(t < starts[0] for t, _ in prefault_stops)
        stops_during_arming = sum(starts[0] <= t < first_load_start for t, _ in prefault_stops)
        preload_stops = stops_before_arming + stops_during_arming
        ticks = [(b, t) for t, event, _, b in rows
                 if event == "TICK_LATE" and start <= t and t - b <= end]
        # Main-loop timeout wakes are scored by the same frozen R2 limit as watchdog ticks.
        main_loop = [b for t, event, _, b in rows
                     if event == "MAIN_LATE" and start <= t and t - b <= end]
        main_ms = max(main_loop) / 1e6 if main_loop else None
        if ticks:
            worst, wake_ns = max(ticks)
            deadline_ns = wake_ns - worst
            tick_ms = worst / 1e6
            r2 = "PASS" if worst <= r2_limit_ns and max(main_loop, default=0) <= r2_limit_ns else "FAIL"
        else:
            r2 = "ERROR"
            error = "; ".join(filter(None, (error, "No watchdog ticks overlapping load")))
    return dict(t0_ns=t0, t_stop_ns=stop, stop_latency_ms=latency,
                last_command_age_ms=(t0 - last_cmd) / 1e6 if last_cmd is not None else None,
                prefault_stops=len(prefault_stops), preload_stops=preload_stops,
                stops_before_arming=stops_before_arming, stops_during_arming=stops_during_arming,
                max_prefault_stop_age_ms=(max(age for _, age in prefault_stops) / 1e6
                                          if prefault_stops else None),
                max_tick_late_ms=tick_ms, max_main_late_ms=main_ms, worst_tick_deadline_ns=deadline_ns,
                worst_tick_wake_ns=wake_ns, R1=r1, R2=r2, error=error)


def run_trial(build, fault, load, jitter, directory, guest, helpers, candidate=False,
              scheduler=None, launcher_fifo=False, warmup=1):
    directory.mkdir()
    priority, copies = LOADS[load]
    binary_dir = helpers if candidate else "/tmp"
    trace = "skip" if scheduler is None else str(int(scheduler))
    args = shlex.join([guest, f"{binary_dir}/{build}", fault, str(jitter),
                       str(priority), str(copies), helpers, f"{binary_dir}/nav", trace,
                       str(warmup)])
    launcher = "on -p 51f sh" if launcher_fifo else "sh"
    result = chaoslab.remote(f"{launcher} -c {shlex.quote(TRIAL)} trial {args}", capture=True,
                             timeout=warmup + 40)
    terminal = result.stdout + result.stderr
    (directory / "terminal.log").write_text(f"guest_trial_dir={guest}\n{terminal}")
    if result.returncode:
        raise ValueError(f"Guest trial exited {result.returncode}. See terminal.log.")
    trace = chaoslab.remote(f"cat {shlex.quote(guest + '/motor.csv')}", capture=True)
    trace.check_returncode()
    (directory / "motor.csv").write_text(trace.stdout)
    if scheduler:
        remote_trace = shlex.quote(guest + "/scheduler.kev")
        archived_trace = directory / "scheduler.kev"
        with archived_trace.open("xb") as stream:
            subprocess.run(chaoslab.SSH + [f"{chaoslab.QPATH}; cat {remote_trace}"],
                           stdout=stream, timeout=40, check=True)
        if not archived_trace.stat().st_size:
            raise ValueError("Archived scheduler trace is empty")
    try:
        outcome = evaluate(trace.stdout, terminal, copies)
    except ValueError as exc:
        outcome = {"R1": "ERROR", "R2": "ERROR" if load != "none" else "N/A", "error": str(exc)}
    try:
        archive_trials([guest], directory / "guest.tar")
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        with (directory / "terminal.log").open("a") as log:
            print(f"Guest scratch archival or cleanup failed: {exc}", file=log)
        outcome["error"] = "; ".join(filter(None, (outcome.get("error"), f"Guest cleanup: {exc}")))
    return outcome


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", choices=("motor_buggy", "motor_fixed", "motor_watchdog_v2"),
                        required=True)
    parser.add_argument("--n", type=int, help="trial count (200 for a campaign, 10 for replay)")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--helpers", required=True, help="guest directory with timed hog_ms and inject")
    parser.add_argument("--candidate", action="store_true",
                        help="run the motor and nav from the helper directory")
    parser.add_argument("--scheduler", action="store_true", help="capture a QNX scheduler trace per trial")
    parser.add_argument("--launcher", choices=("fifo51", "default"), default="default",
                        help="scheduling policy for the guest trial shell (default: normal priority)")
    parser.add_argument("--replay", type=Path, help="repeat a saved matrix counterexample")
    args = parser.parse_args()
    if args.n is None:
        args.n = 10 if args.replay else 200
    if args.n < 1:
        parser.error("--n must be at least 1")
    if args.replay:
        try:
            example = json.loads(args.replay.read_text())
            fault, load, jitter = (example[key] for key in ("fault", "load", "jitter_us"))
            if (example["build"] != args.build or fault not in ("kill", "freeze") or load not in LOADS
                    or type(jitter) is not int or not 0 <= jitter <= 9900):
                raise ValueError("counterexample does not match the build or scenario range")
        except (KeyError, TypeError, ValueError, OSError) as exc:
            parser.error(f"invalid counterexample: {exc}")
        trials = [(fault, load, jitter)] * args.n
    else:
        trials = scenarios(args.n, args.seed)
    args.out.mkdir(parents=True, exist_ok=False)
    target = chaoslab.remote("set -e; uname -a; pidin info; df -k /tmp", capture=True)
    target.check_returncode()
    (args.out / "environment.txt").write_text(platform.platform() + "\n" + target.stdout)
    try:
        check_space(target.stdout)
    except ValueError as exc:
        diagnostic = {"status": "INCONCLUSIVE", "reason": str(exc), "limits_sha256": LIMITS_SHA256}
        (args.out / "preflight.json").write_text(json.dumps(diagnostic) + "\n")
        print(json.dumps(diagnostic))
        return 2
    record_environment(args.out / "environment.json")
    (args.out / "campaign.json").write_text(json.dumps(
        {"seed": args.seed, "build": args.build, "requested_trials": args.n,
         "helpers": args.helpers, "candidate": args.candidate,
         "scheduler": args.scheduler,
         "launcher": args.launcher,
         "replay": str(args.replay) if args.replay else None,
         "environment": "environment.json", "limits_sha256": LIMITS_SHA256,
         "r3_limit_ms": R3_MS,
         "r1_limit_ms": chaoslab.LIMIT_MS, "r2_limit_ms": R2_LIMIT_NS / 1e6}, indent=2))
    guest_prefix = f"/tmp/chaoslab-matrix-{uuid.uuid4().hex[:12]}"
    fields = ("scenario_id", "build", "fault", "load", "jitter_us", "t0_ns", "t_stop_ns",
              "stop_latency_ms", "last_command_age_ms", "max_tick_late_ms",
              "worst_tick_deadline_ns", "worst_tick_wake_ns", "prefault_stops",
              "preload_stops", "stops_before_arming", "stops_during_arming",
              "max_prefault_stop_age_ms", "R1", "R2", "error")
    r1_counts, r2_counts = Counter(), Counter()
    with (args.out / "results.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for index, (fault, load, jitter) in enumerate(trials):
            row = dict(scenario_id=index, build=args.build, fault=fault, load=load,
                       jitter_us=jitter)
            try:
                row.update(run_trial(args.build, fault, load, jitter,
                                     args.out / f"{index:03d}", f"{guest_prefix}-{index}",
                                     args.helpers, args.candidate, True if args.scheduler else None,
                                     launcher_fifo=args.launcher == "fifo51"))
            except (ValueError, OSError, subprocess.SubprocessError) as exc:
                row.update(R1="ERROR", R2="ERROR" if load != "none" else "N/A", error=str(exc))
            writer.writerow(row)
            stream.flush()
            for rule, counts in (("R1", r1_counts), ("R2", r2_counts)):
                if row[rule] == "FAIL" and not counts["FAIL"]:
                    evidence = dict(row, seed=args.seed, rule=rule, trace=f"{index:03d}/motor.csv")
                    (args.out / f"counterexample_{rule}.json").write_text(
                        json.dumps(evidence, indent=2))
                counts[row[rule]] += 1
            print(json.dumps(row), flush=True)
    print(json.dumps({"R1": r1_counts, "R2": r2_counts}), flush=True)
    return int(r1_counts["PASS"] != args.n or r2_counts["PASS"] + r2_counts["N/A"] != args.n)


if __name__ == "__main__":
    raise SystemExit(main())
