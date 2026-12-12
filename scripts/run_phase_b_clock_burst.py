"""Run a temporary loopback-only dual-clock control on the dedicated KVM guest."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import select
import shlex
import socket
import subprocess
import tempfile

import chaoslab
from clock_burst import Sample, collect, interval_coverage, order_window
from limits import LIMITS_SHA256, ROOT
from matrix import run_trial
from run_fingerprint import record_environment

PORT = 40256
FORWARD = f"udp:127.0.0.1:{PORT}"
HELPERS = "/tmp/phase-a-helpers"


def qmp(socket_path, operation):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(4)
        connection.connect(socket_path)
        with connection.makefile("rwb") as stream:
            json.loads(stream.readline())

            def request(command, arguments):
                stream.write(json.dumps(dict(execute=command, arguments=arguments)).encode() + b"\n")
                stream.flush()
                while line := stream.readline():
                    message = json.loads(line)
                    if "error" in message:
                        raise RuntimeError(message["error"])
                    if "return" in message:
                        return message["return"]
                raise RuntimeError(f"QMP disconnected during {command}")

            request("qmp_capabilities", {})
            if not request("query-kvm", {})["enabled"]:
                raise RuntimeError("Expected dedicated KVM guest")
            answer = request("human-monitor-command", {"command-line": operation})
            if answer.strip() and answer.strip() != f"host forwarding rule for {FORWARD} removed":
                raise RuntimeError(f"QMP {operation}: {answer}")


NETWORK_GUARD = r"""
set -eu
pid=$(slay -p -m name io-sock || :)
case "$pid" in
    ''|*[!0-9]*) echo "Expected exactly one io-sock PID"; exit 1 ;;
esac

capture() { pidin -p "$pid" sched; }
verify() {
    capture | awk -v expected="$1" '
        $3 ~ /\/io-sock$/ {found++; if ($4 != expected) bad++}
        END {exit (!found || bad)}
    '
}
set_all() {
    for tid in $tids; do
        code=0
        slay -Q -m pid -T "$tid" -P "$1" "$pid" || code=$?
        test "$code" = 1 || return 1
    done
}

echo BEFORE
capture
verify 21r
tids=$(capture | awk '$3 ~ /\/io-sock$/ {print $2}')
restore() {
    status=$?
    trap - EXIT
    set_all 21r || exit 2
    echo RESTORED
    capture
    verify 21r || exit 2
    exit "$status"
}
trap restore EXIT
trap 'exit 3' HUP INT TERM
set_all 50r
echo DURING
capture
verify 50r
echo PRIORITY_READY
IFS= read -r done || :
test "$done" = restore
"""


@contextmanager
def network_control(out):
    with (out / "network.stderr").open("wb") as errors:
        guard = subprocess.Popen(
            chaoslab.SSH + ["sh -c " + shlex.quote(NETWORK_GUARD)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, bufsize=0,
        )
        with (out / "network-priority.log").open("wb") as log:
            try:
                while select.select([guard.stdout], [], [], 6)[0]:
                    line = guard.stdout.readline()
                    if not line:
                        break
                    log.write(line)
                    if line == b"PRIORITY_READY\n":
                        break
                else:
                    raise TimeoutError("Guest network priority control did not become ready")
                if line != b"PRIORITY_READY\n":
                    raise RuntimeError("Guest network priority setup failed")
                yield
            finally:
                tail, _ = guard.communicate(b"restore\n", timeout=10)
                log.write(tail)
                if guard.returncode != 0 or b"RESTORED\n" not in tail:
                    raise RuntimeError("Verify guest network priority restoration; see network-priority.log")


def run(out, network_priority_control):
    qmp_socket = os.environ["CHAOSLAB_QMP_SOCKET"]
    if chaoslab.QIP != "127.0.0.1" or os.environ.get("QPORT") != "2226":
        raise ValueError("Expected dedicated local guest on 127.0.0.1:2226")
    out.mkdir(exist_ok=False)
    record_environment(out / "environment.json")
    binary = out / "clock_burst"
    subprocess.run(["qcc", "-Vgcc_ntox86_64", "-Wall", "-Wextra", "-Werror", "-O2",
                    "-Itarget", "-o", binary, "target/clock_burst.c", "-lsocket"], cwd=ROOT, check=True)
    remote_dir = chaoslab.remote("mktemp -d /tmp/phase-b-burst.XXXXXX", capture=True, timeout=5)
    remote_dir.check_returncode()
    guest = remote_dir.stdout.strip()
    if not guest.startswith("/tmp/phase-b-burst.") or not guest.removeprefix(
        "/tmp/phase-b-burst."
    ).isalnum():
        raise ValueError(f"Unexpected guest directory: {guest!r}")
    remote = f"{guest}/clock_burst"
    with binary.open("rb") as executable:
        subprocess.run(chaoslab.SSH + [f"cat > {remote} && chmod 700 {remote}"],
                       stdin=executable, timeout=8, check=True)
    deployed = subprocess.check_output(chaoslab.SSH + [f"cat {remote}"], timeout=8)
    if deployed != binary.read_bytes():
        raise RuntimeError("Clock observer deployment differs from saved binary")
    (out / "identity.json").write_text(json.dumps({
        "limits_sha256": LIMITS_SHA256, "deployed_sha256": hashlib.sha256(deployed).hexdigest(),
        "guest_dir": guest, "requested_observer_policy": "FIFO 51",
        "network_priority_control": network_priority_control,
    }, indent=2) + "\n")
    qmp(qmp_socket, f"hostfwd_add {FORWARD}-:{PORT}")
    try:
        control = network_control(out) if network_priority_control else nullcontext()
        with control, (out / "server.stderr").open("wb") as stderr:
            server = subprocess.Popen(chaoslab.SSH + [remote], stdout=subprocess.PIPE, stderr=stderr)
            try:
                if not select.select([server.stdout], [], [], 5)[0]:
                    raise RuntimeError("Clock observer readiness timed out")
                ready = server.stdout.readline()
                (out / "server.stdout").write_bytes(ready)
                if not ready.startswith(b"READY policy=FIFO priority=51 "):
                    raise RuntimeError(f"Clock observer did not start: {ready!r}")
                with ThreadPoolExecutor(max_workers=1) as worker:
                    probes = worker.submit(collect, out / "bursts", PORT, 10, 0.020, 0.001)
                    result = run_trial("motor_watchdog_v2", "freeze", "p49x2", 9900,
                                       out / "trial", f"{guest}/trial", HELPERS,
                                       candidate=True, scheduler=True)
                    (out / "trial.json").write_text(json.dumps(result, indent=2) + "\n")
                    probe_status = probes.result(timeout=12)
            finally:
                try:
                    server.wait(timeout=23)
                except subprocess.TimeoutExpired:
                    server.terminate()
                    server.wait(timeout=3)
                server.stdout.close()
            if server.returncode != 0:
                raise RuntimeError(f"Guest clock observer exited {server.returncode}")
    finally:
        qmp(qmp_socket, f"hostfwd_remove {FORWARD}")
        (out / "qmp-cleanup.txt").write_text("Removed temporary loopback UDP forwarding.\n")
    with (out / "bursts/clock-burst.csv").open(newline="") as stream:
        samples = [Sample(*(int(row[name]) for name in Sample.__dataclass_fields__))
                   for row in csv.DictReader(stream) if row["status"] == "OK"]
    controls = {
        key: order_window(samples, result[key])
        for key in ("worst_tick_deadline_ns", "worst_tick_wake_ns")
    }
    terminal = (out / "trial/terminal.log").read_text()
    workers = [(int(start), int(end)) for start, end in
               re.findall(r"start_ns=(\d+) end_ns=(\d+)", terminal)]
    if len(workers) != 2:
        raise ValueError("Expected two measured worker intervals")
    start, end = max(i[0] for i in workers), min(i[1] for i in workers)
    width = interval_coverage(samples, start, end)
    controls.update(limits_sha256=LIMITS_SHA256, loaded_interval_ns=[start, end],
                    widest_loaded_bracket_ns=width, sub_10_ms=width < 10_000_000)
    (out / "loaded-event-brackets.json").write_text(json.dumps(controls, indent=2) + "\n")
    return 2 if probe_status or width >= 10_000_000 or result["R2"] != "PASS" else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--network-priority-control", action="store_true")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        # A unique leaf keeps accidental reruns from overwriting previous evidence.
        path = ROOT / "results/runs" / f"phase_b_burst_{Path(tmp).name}"
        print(path, flush=True)
        raise SystemExit(run(path, options.network_priority_control))
