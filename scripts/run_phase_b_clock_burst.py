"""Run a temporary loopback-only dual-clock control on the dedicated KVM guest."""

from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import tempfile

import chaoslab
from clock_burst import Sample, collect, order_window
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


def run(out):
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
    }, indent=2) + "\n")
    qmp(qmp_socket, f"hostfwd_add {FORWARD}-:{PORT}")
    try:
        with (out / "server.stderr").open("wb") as stderr:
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
    controls["limits_sha256"] = LIMITS_SHA256
    (out / "loaded-event-brackets.json").write_text(json.dumps(controls, indent=2) + "\n")
    return probe_status


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        # A unique leaf keeps accidental reruns from overwriting previous evidence.
        path = ROOT / "results/runs" / f"phase_b_burst_{Path(tmp).name}"
        print(path, flush=True)
        raise SystemExit(run(path))
