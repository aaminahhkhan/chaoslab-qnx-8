"""Record interpolant-free P2 controls across Windows, WSL and QNX."""

import argparse
from contextlib import ExitStack
import csv
import json
import os
from pathlib import Path
import select
import signal
import socket
import subprocess
import sys
import time
import uuid

from chaoslab import _GUEST
from limits import LIMITS_SHA256
from sentinel import observe, write_capture

MODES = ("baseline", "qnx-process-pause", "qemu-pause", "wsl-observer-pause", "windows-load")
REPO = str(Path(__file__).resolve().parents[1])
QMP = "results/runs/phase_a_kvm_OumGxk/qmp.sock"
SSH = ["ssh", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", "-oConnectTimeout=3",
       f"-p{_GUEST.port}", f"{_GUEST.ssh_user}@{_GUEST.address}"]


def qemu_pause(out):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(4)
        connection.connect(QMP)
        with connection.makefile("rwb") as stream, (out / "qmp-control.jsonl").open("w") as log:
            json.loads(stream.readline())

            def command(name):
                before = time.monotonic_ns()
                stream.write(json.dumps({"execute": name}).encode() + b"\n")
                stream.flush()
                while data := stream.readline():
                    message = json.loads(data)
                    if "error" in message:
                        raise RuntimeError(message["error"])
                    if "return" in message:
                        result = message["return"]
                        print(json.dumps(dict(command=name, before_ns=before,
                                              after_ns=time.monotonic_ns(), result=result)), file=log)
                        return result
                raise RuntimeError("QMP disconnected")

            command("qmp_capabilities")
            if not command("query-kvm")["enabled"] or not command("query-status")["running"]:
                raise RuntimeError("Expected dedicated and running KVM guest")
            try:
                command("stop")
                if command("query-status")["running"]:
                    raise RuntimeError("Pause was not confirmed")
                time.sleep(0.025)
            finally:
                command("cont")
            if not command("query-status")["running"]:
                raise RuntimeError("QMP did not verify recovery")


def ready(process, log):
    while select.select([process.stdout], [], [], 8)[0]:
        line = process.stdout.readline()
        if not line:
            break
        log.write(line)
        if line == b"READY\n":
            return
    raise RuntimeError(f"Observer {process.args} did not become ready")


def backend(out, mode, remote):
    guest_mode = "process-pause" if mode == "qnx-process-pause" else "baseline"
    with ExitStack() as stack:
        guest_err = stack.enter_context((out / "qnx.stderr").open("wb"))
        guest_log = stack.enter_context((out / "qnx.raw").open("wb"))
        guest = stack.enter_context(subprocess.Popen(
            [*SSH, f"{remote} {guest_mode}"], stdout=subprocess.PIPE, stderr=guest_err, bufsize=0,
        ))
        host = stack.enter_context(subprocess.Popen(
            [sys.executable, "host/sentinel.py", str(out), "wsl", "3.5"],
            stdout=subprocess.PIPE, bufsize=0,
        ))
        try:
            ready(host, sys.stdout.buffer)
            ready(guest, guest_log)
            print("COLLECTING", flush=True)
            if mode == "qemu-pause":
                time.sleep(1)
                qemu_pause(out)
            elif mode == "wsl-observer-pause":
                time.sleep(1)
                before = time.monotonic_ns()
                try:
                    os.kill(host.pid, signal.SIGSTOP)
                    time.sleep(0.025)
                finally:
                    os.kill(host.pid, signal.SIGCONT)
                (out / "wsl-control.json").write_text(json.dumps({
                    "target": "observer process only", "before_ns": before,
                    "after_ns": time.monotonic_ns(),
                }) + "\n")
            data, _ = guest.communicate(timeout=10)
            guest_log.write(data)
            if guest.returncode or host.wait(timeout=8):
                raise RuntimeError("Observer exited unsuccessfully")
        finally:
            for process in (guest, host):
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=3)
    rows = [tuple(map(int, row)) for row in csv.reader(
        line for line in data.decode("ascii").splitlines() if line.split(",", 1)[0].isdigit())]
    write_capture(out, "qnx", rows)


def windows_case(out, mode):
    folder = out / mode
    folder.mkdir()
    cmd = ["wsl.exe", "-d", "Ubuntu-24.04", "--cd", REPO, "--", "bash",
           "scripts/run_phase_b_observers.sh", folder.as_posix(), mode]
    with (folder / "wsl-launch.log").open("ab") as log, subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    ) as worker:
        load_workers = []
        try:
            for line in worker.stdout:
                log.write(line)
                if line == b"COLLECTING\n":
                    break
            else:
                raise RuntimeError(f"WSL did not reach collection in {mode}")
            if mode == "windows-load":
                load_cmd = ("import time; end=time.perf_counter()+2; "
                            "exec('while time.perf_counter()<end: sum(range(20000))')")
                start = time.perf_counter_ns()
                for _ in range(min(4, os.cpu_count() or 1)):
                    load_workers.append(subprocess.Popen(
                        [sys.executable, "-c", load_cmd], creationflags=subprocess.CREATE_NO_WINDOW))
                (folder / "windows-load.json").write_text(json.dumps({
                    "workers": len(load_workers), "qpc_before_ns": start,
                    "qpc_after_launch_ns": time.perf_counter_ns(), "requested_seconds_per_worker": 2,
                }) + "\n")
            write_capture(folder, "windows", observe(3.5))
            tail, _ = worker.communicate(timeout=15)
            log.write(tail)
            if worker.returncode:
                raise RuntimeError(f"WSL control {mode} exited {worker.returncode}")
        finally:
            for load in load_workers:
                if load.poll() is None:
                    load.terminate()
                    load.wait(timeout=3)
            if worker.poll() is None:
                worker.kill()
                worker.wait(timeout=3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", nargs=3, metavar=("OUT", "MODE", "BINARY"))
    parser.add_argument("--modes", nargs="+", choices=MODES, default=MODES)
    args = parser.parse_args()
    if args.backend:
        folder, mode, binary = args.backend
        backend(Path(folder), mode, binary)
        return
    out = Path("results/runs") / f"phase_b_observers_{uuid.uuid4().hex[:8]}"
    out.mkdir()
    print(out, flush=True)
    (out / "protocol.json").write_text(json.dumps({
        "limits_sha256": LIMITS_SHA256, "modes": args.modes, "requested_period_ns": 1_000_000,
        "windows_clock": "QPC", "wsl_clock": "CLOCK_MONOTONIC",
        "qnx_clock": "CLOCK_MONOTONIC pulse with requested 1 ns tolerance",
    }, indent=2) + "\n")
    failures = {}
    for mode in args.modes:
        try:
            windows_case(out, mode)
        except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as error:
            failures[mode] = str(error)
    (out / "outcomes.json").write_text(json.dumps(failures, indent=2) + "\n")
    if failures:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
