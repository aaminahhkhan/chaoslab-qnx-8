"""Capture same-run guest identity and bounded host/guest clock probes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import select
import socket
import subprocess
import tempfile
import time
import uuid

from chaoslab import QIP, QPATH, SSH, _GUEST, remote
from limits import LIMITS_SHA256, ROOT


def query_kvm(path):
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(5)
        connection.connect(path)
        with connection.makefile("rwb") as stream:
            json.loads(stream.readline())
            for command in ("qmp_capabilities", "query-kvm", "query-cpus-fast"):
                stream.write(json.dumps({"execute": command}).encode() + b"\n")
                stream.flush()
                while True:
                    response = json.loads(stream.readline())
                    if "error" in response:
                        raise ValueError(f"QMP {command}: {response['error']}")
                    if "return" in response:
                        break
                if command == "query-kvm":
                    kvm = response["return"]
    return dict(kvm, vcpus=len(response["return"]))


def guest_cpu_count(pidin_text):
    """Processors reported by `pidin info`: lines that START with ProcessorN: (N = 1, 2, 3, ... each once). Anything else gives None, never a guess."""
    numbers = [int(m.group(1)) for line in pidin_text.splitlines() if (m := re.match(r"Processor(\d+):", line))]
    if not numbers or sorted(numbers) != list(range(1, len(numbers) + 1)):
        return None
    return len(numbers)


def checked_remote(command):
    result = remote(command, capture=True, timeout=12)
    result.check_returncode()
    return result.stdout


def measure_clock(helper):
    with tempfile.TemporaryFile() as stderr:
        clock = subprocess.Popen(SSH + [f"{QPATH}; exec {helper}"],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr)
        try:
            probes = []
            for index in range(32):
                before = time.monotonic_ns()
                clock.stdin.write(b"now\n")
                clock.stdin.flush()
                if not select.select([clock.stdout], [], [], 3)[0]:
                    raise TimeoutError("QNX clock probe did not respond")
                guest = int(clock.stdout.readline())
                probes.append((before, guest, time.monotonic_ns()))
                if index < 31:
                    time.sleep(0.1)
        finally:
            clock.stdin.close()
            try:
                clock.wait(timeout=3)
            except subprocess.TimeoutExpired:
                clock.kill()
                clock.wait()
            clock.stdout.close()
    if any(a[1] >= b[1] or a[2] > b[0] for a, b in zip(probes, probes[1:])):
        raise ValueError("Guest clock brackets are not sequential")
    # Bound the average rate using separated, low-round-trip endpoints.
    start = min(probes[1:8], key=lambda row: row[2] - row[0])
    end = min(probes[-8:], key=lambda row: row[2] - row[0])
    span = end[1] - start[1]
    return {
        "scope": "idle execution-time preflight before the workload",
        "sample_columns": ["host_before_ns", "guest_ns", "host_after_ns"],
        "samples_ns": probes,
        "endpoints_ns": [start, end],
        "host_per_guest_elapsed_rate_bounds": [(end[0] - start[2]) / span,
                                              (end[2] - start[0]) / span],
    }


def source_identity():
    archive_commit = ROOT / ".chaoslab-source-commit"
    if archive_commit.is_file():
        return {"kind": "git archive", "commit": archive_commit.read_text().strip()}
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT,
                                     text=True, timeout=5).strip()
    diff = subprocess.check_output(["git", "diff", "--binary", "HEAD", "--", "host", "target",
                                    "scripts", "spec"], cwd=ROOT, timeout=5)
    return {"kind": "working tree", "commit": commit,
            "tracked_diff_sha256": hashlib.sha256(diff).hexdigest()}


def record_environment(path):
    qmp_socket = os.environ.get("CHAOSLAB_QMP_SOCKET")
    kvm = query_kvm(qmp_socket) if qmp_socket else None
    if qmp_socket and not kvm["enabled"]:
        raise ValueError("KVM required for this run")
    port = str(_GUEST.port)
    host_key_name = QIP if port == "22" else f"[{QIP}]:{port}"
    qemu_process = None
    if qmp_socket:
        pid = int(Path(qmp_socket).with_name("qemu.pid").read_text())
        argv = Path(f"/proc/{pid}/cmdline").read_bytes().decode().rstrip("\0").split("\0")
        if not any(f"hostfwd=tcp:{QIP}:{port}-:22" in arg for arg in argv):
            raise ValueError("SSH endpoint does not match the QMP guest forwarding")
        qemu_process = {"pid": pid, "argv": argv}
    identity = checked_remote("set -e; uname -a; pidin info; df -k /tmp")
    keys = subprocess.check_output(["ssh-keygen", "-F", host_key_name], text=True, timeout=5)
    fingerprints = subprocess.check_output(["ssh-keygen", "-lf", "-"], input=keys,
                                           text=True, timeout=5)
    prefix = f"/tmp/chaoslab-fingerprint-{uuid.uuid4().hex}"
    checked_remote(f"mkdir {prefix}")
    try:
        hashes = {}
        for name in ("clock_info", "clock_echo"):
            with tempfile.TemporaryDirectory() as directory:
                executable = Path(directory) / name
                source = ROOT / "target" / f"{name}.c"
                subprocess.run(["qcc", _GUEST.qcc_variant, "-Wall", "-Wextra", "-O2",
                                "-o", str(executable), str(source)], check=True, timeout=30)
                binary = executable.read_bytes()
                hashes[name] = hashlib.sha256(binary).hexdigest()
                subprocess.run(SSH + [f"{QPATH}; cat > {prefix}/{name} && chmod 700 {prefix}/{name}"],
                               input=binary, check=True, timeout=15)
        clock_info = checked_remote(f"{prefix}/clock_info")
        drift = measure_clock(f"{prefix}/clock_echo")
    finally:
        checked_remote(f"rm -f {prefix}/clock_info {prefix}/clock_echo && rmdir {prefix}")
    record = {
        "limits_sha256": LIMITS_SHA256,
        "source": source_identity(),
        "ssh_endpoint": {"address": QIP, "port": int(port), "host_key_fingerprints": fingerprints.splitlines()},
        "host": platform.platform(), "guest_identity": identity, "guest_cpus": guest_cpu_count(identity),
        "qmp_socket": qmp_socket, "accelerator": kvm, "qemu_process": qemu_process,
        "clock_period_ns": int(clock_info.splitlines()[0].split("=")[1]),
        "clock_resolution_ns": int(clock_info.splitlines()[1].split("=")[1]),
        "clock_drift": drift, "probe_binary_sha256": hashes,
    }
    with Path(path).open("x") as stream:
        json.dump(record, stream, indent=2)
        stream.write("\n")
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    record_environment(parser.parse_args().out)
