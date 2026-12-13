"""Diagnostic: rates of a target's clocks against the host's. Host only; it reads probe output and produces no verdict.

usage: clock_rate_check.py        runs scripts' probe over ssh on the configured target (CHAOSLAB_GUEST_CONFIG) and prints the rates.
A rate is target elapsed time divided by host elapsed time over the same span: 1.0 means the clocks agree, below 1.0 the target clock runs slow.
WARNING: the host reference here is the laptop's monotonic clock, which under WSL2 was measured running about 6 percent fast (evidence/hardware/hp_clock_rtc_check.txt); a rate below 1.0 may be the laptop's error. For the PC use target/tests/rtc_rate_probe.c, which compares with the PC's own clock chip.
"""
import re
import sys

KEYS = ("mono_ns", "cycles_ns", "real_ns")
MIN_SPAN_NS = 10_000_000_000


class ClockCheckError(Exception):
    pass


def parse_samples(lines):
    """Exact parse of `sample N mono_ns=.. cycles_ns=.. real_ns=..` lines; anything else is ignored; malformed samples are refused."""
    samples = []
    for line in lines:
        if not line.startswith("sample "):
            continue
        fields = line.split()[2:]
        found = {}
        for field in fields:
            key, sep, value = field.partition("=")
            if not sep or key not in KEYS:
                raise ClockCheckError(f"unexpected field {field!r} in {line!r}")
            if key in found:
                raise ClockCheckError(f"duplicate key {key} in {line!r}")
            if not re.fullmatch(r"[0-9]+", value):
                raise ClockCheckError(f"non-numeric {key} in {line!r}")
            found[key] = int(value)
        if set(found) != set(KEYS):
            raise ClockCheckError(f"missing key in {line!r}")
        samples.append(found)
    return samples


def rates(samples, host):
    """host: one (host_monotonic_ns, host_realtime_ns) pair per sample. Rate = target elapsed / host monotonic elapsed, first to last sample."""
    if len(samples) < 3:
        raise ClockCheckError("need at least 3 samples")
    if len(samples) != len(host):
        raise ClockCheckError("sample count and host timestamp count differ")
    for key in KEYS:
        values = [s[key] for s in samples]
        if any(b <= a for a, b in zip(values, values[1:])):
            raise ClockCheckError(f"target clock {key} is not increasing")
    span = host[-1][0] - host[0][0]
    if span < MIN_SPAN_NS:
        raise ClockCheckError(f"span {span / 1e9:.1f} s is shorter than {MIN_SPAN_NS / 1e9:.0f} s")
    result = {key: (samples[-1][key] - samples[0][key]) / span for key in KEYS}
    result["host_realtime_over_monotonic"] = (host[-1][1] - host[0][1]) / span
    return result


def main():
    """Compile the probe for the target, run it over ssh and stamp each output line with the host's clocks."""
    import os
    import subprocess
    import tempfile
    import time
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    samples, gap = (int(sys.argv[1]), int(sys.argv[2])) if len(sys.argv) == 3 else (6, 5)
    def setting(name):
        got = subprocess.run([sys.executable, str(root / "host/guest_config.py"), "--get", name], capture_output=True, text=True, timeout=20)
        if got.returncode != 0 or not got.stdout.strip():
            raise ClockCheckError(f"no usable target configuration for {name}: {got.stderr.strip()[:200]}")
        return got.stdout.strip()
    found = {"QIP": setting("address"), "QPORT": setting("port")}
    import guest_config
    variant = guest_config.load().qcc_variant      # the one place that maps the configured architecture to the compiler variant
    ssh = ["ssh", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", "-p", found["QPORT"], f"{setting('ssh_user')}@{found['QIP']}"]
    path = "export PATH=/system/bin:/proc/boot:/usr/bin:/bin"
    remote_path = f"/tmp/clock_compare-{os.getpid()}"
    with tempfile.TemporaryDirectory() as directory:
        probe = Path(directory) / "clock_compare"
        subprocess.run(["qcc", variant, "-Wall", "-Wextra", "-Werror", "-O2", "-o", str(probe), str(root / "target/tests/clock_compare.c")],
                       check=True, timeout=60)
        subprocess.run(ssh + [f"{path}; cat > {remote_path} && chmod 700 {remote_path}"], input=probe.read_bytes(), check=True, timeout=30)
    lines, host = [], []
    try:
        proc = subprocess.Popen(ssh + [f"{path}; exec {remote_path} {samples} {gap}"], stdout=subprocess.PIPE, text=True)
        for line in proc.stdout:
            stamp = (time.monotonic_ns(), time.time_ns())
            lines.append(line.rstrip("\n"))
            if line.startswith("sample "):
                host.append(stamp)
        if proc.wait(timeout=60) != 0:
            raise ClockCheckError("the probe exited with an error")
    finally:
        subprocess.run(ssh + [f"{path}; rm -f {remote_path}"], timeout=20)
    result = rates(parse_samples(lines), host)
    print("\n".join(l for l in lines if l.startswith("cycles_per_sec")))
    for key, value in result.items():
        print(f"rate {key}: {value:.6f}")
    print("A rate is target elapsed time over host elapsed time: below 1.0, the target clock runs slow. Diagnostic only; no verdict.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ClockCheckError as exc:
        print(f"CLOCK CHECK FAILED: {exc}", file=sys.stderr)
        sys.exit(3)
