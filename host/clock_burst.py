"""Bound QNX ClockCycles and monotonic time against the WSL monotonic clock."""

import argparse
from bisect import bisect_left, bisect_right
import csv
from dataclasses import astuple, dataclass
from fractions import Fraction
import json
from pathlib import Path
import socket
import time

from limits import LIMITS_SHA256


@dataclass(frozen=True)
class Sample:
    sequence: int
    host_before: int
    host_after: int
    guest_before: int
    cycles: int
    guest_after: int
    frequency: int


def decode_sample(reply, sequence, before, after):
    try:
        fields = reply.split()
        if len(fields) != 5 or not all(field.isdigit() for field in fields):
            raise ValueError("Expected five unsigned decimal fields")
        echoed, guest_before, cycles, guest_after, frequency = map(int, fields)
        if (echoed != sequence or guest_before > guest_after or frequency == 0
                or not 0 <= before < after or max(guest_after, cycles, frequency) >= 2**64):
            raise ValueError("Invalid sequence, time interval or clock frequency")
    except (TypeError, ValueError) as error:
        raise ValueError(f"Invalid clock response for sequence {sequence}: {reply!r}") from error
    return Sample(sequence, before, after, guest_before, cycles, guest_after, frequency)


def describe(samples):
    if len(samples) < 2:
        raise ValueError("Need two ordered clock samples")
    for start, end in zip(samples, samples[1:]):
        if (end.sequence <= start.sequence or end.host_before < start.host_after
                or end.guest_before < start.guest_after or end.cycles <= start.cycles
                or end.frequency != start.frequency):
            raise ValueError("Probe clocks, order or frequency inconsistent")
    start, end = samples[0], samples[-1]
    guest_lo = end.guest_before - start.guest_after
    guest_hi = end.guest_after - start.guest_before
    host_lo = end.host_before - start.host_after
    host_hi = end.host_after - start.host_before
    if host_lo <= 0:
        raise ValueError("Host probe brackets do not bound a positive elapsed interval")
    cycle_ns = Fraction((end.cycles - start.cycles) * 1_000_000_000, start.frequency)
    lower = guest_lo / host_hi
    upper = guest_hi / host_lo
    return {
        "limits_sha256": LIMITS_SHA256,
        "samples": len(samples),
        "cycle_frequency_hz": start.frequency,
        "cycle_minus_guest_ns": [float(cycle_ns - guest_hi), float(cycle_ns - guest_lo)],
        "guest_over_host_ratio": [lower, upper],
        "guest_vs_host_drift_ppm": [(lower - 1) * 1_000_000, (upper - 1) * 1_000_000],
        "largest_probe_bracket_ns": max(s.host_after - s.host_before for s in samples),
        "largest_interprobe_gap_ns": max(b.host_before - a.host_after
                                        for a, b in zip(samples, samples[1:])),
    }


def order_window(samples, guest_ns):
    before = [sample.host_before for sample in samples if sample.guest_after <= guest_ns]
    after = [sample.host_after for sample in samples if sample.guest_before >= guest_ns]
    if not before or not after or max(before) > min(after):
        raise ValueError("Event lacks a valid ordered pair of probes")
    return max(before), min(after)


def interval_coverage(samples, start, end):
    """Return the widest ordered host window anywhere in the guest interval."""
    if start >= end:
        raise ValueError("Expected a nonempty guest load interval")
    describe(samples)
    before = [sample.guest_before for sample in samples]
    after = [sample.guest_after for sample in samples]
    changes = {start, end}
    changes.update(ns + 1 for ns in before if start <= ns < end)
    changes.update(ns for ns in after if start <= ns <= end)
    widest = 0
    for event in changes:
        left = bisect_right(after, event) - 1
        right = bisect_left(before, event)
        if left < 0 or right >= len(samples):
            raise ValueError("Load interval is not fully bracketed")
        widest = max(widest, samples[right].host_after - samples[left].host_before)
    return widest


def collect(out, port, seconds, probe_timeout, pace):
    out.mkdir(exist_ok=False)
    samples = []
    sequence = 0
    failed = False
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as transport, (
        out / "clock-burst.csv"
    ).open("w", newline="") as stream, (out / "unmatched.csv").open("w", newline="") as unmatched:
        transport.connect(("127.0.0.1", port))
        transport.settimeout(probe_timeout)
        writer = csv.writer(stream)
        mismatches = csv.writer(unmatched)
        mismatches.writerow(("waiting_for", "received_ns", "response_hex"))
        late_replies = 0
        writer.writerow((*Sample.__dataclass_fields__, "status", "response_hex"))
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            sequence += 1
            before = time.monotonic_ns()
            reply = b""
            try:
                transport.send(str(sequence).encode("ascii"))
                deadline = before + round(probe_timeout * 1e9)
                while True:
                    remaining = (deadline - time.monotonic_ns()) / 1e9
                    if remaining <= 0:
                        raise TimeoutError("probe deadline reached")
                    transport.settimeout(remaining)
                    reply = transport.recv(256)
                    after = time.monotonic_ns()
                    prefix = reply.split(maxsplit=1)[0] if reply else b""
                    if prefix.isdigit() and int(prefix) < sequence:
                        late_replies += 1
                        mismatches.writerow((sequence, after, reply.hex()))
                        continue
                    sample = decode_sample(reply, sequence, before, after)
                    break
            except (OSError, ValueError) as error:
                failed = True
                writer.writerow((sequence, before, time.monotonic_ns(), "", "", "", "",
                                 type(error).__name__, reply.hex()))
            else:
                samples.append(sample)
                writer.writerow((*astuple(sample), "OK", reply.hex()))
            if pace:
                time.sleep(pace)
    summary = {
        "limits_sha256": LIMITS_SHA256, "transport": "QEMU user NIC UDP loopback forward",
        "attempts": sequence, "failures": sequence - len(samples), "late_replies": late_replies,
        "requested_interval_ms": pace * 1000, "timeout_ms": probe_timeout * 1000,
    }
    try:
        summary.update(describe(samples))
    except ValueError as error:
        summary["error"] = str(error)
        failed = True
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return 2 if failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--seconds", type=float, default=5)
    parser.add_argument("--timeout-ms", type=float, default=20)
    parser.add_argument("--pace-ms", type=float, default=0)
    options = parser.parse_args()
    if not 0 < options.port <= 65535 or not 0 < options.seconds <= 120:
        parser.error("port or run duration outside supported range")
    if not 0 < options.timeout_ms <= 1000 or not 0 <= options.pace_ms <= 1000:
        parser.error("pace or timeout outside supported range")
    return collect(options.out, options.port, options.seconds,
                   options.timeout_ms / 1000, options.pace_ms / 1000)


if __name__ == "__main__":
    raise SystemExit(main())
