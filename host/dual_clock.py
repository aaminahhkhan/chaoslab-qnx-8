"""Cross-check dual-clock fault and STOP intervals without correcting R1."""

import argparse
import csv
from dataclasses import dataclass
from fractions import Fraction
import json
from pathlib import Path
import re

from limits import LIMITS_SHA256


@dataclass(frozen=True)
class ClockStamp:
    before: int
    cycles: int
    after: int


def latency_bounds(fault_before, fault_after, stop, hz):
    stamps = (fault_before, fault_after, stop)
    if hz <= 0 or any(not 0 <= stamp.before <= stamp.after for stamp in stamps):
        raise ValueError("Invalid clock stamp or cycle frequency")
    if any(first.after > second.before or first.cycles > second.cycles
           for first, second in zip(stamps, stamps[1:])):
        raise ValueError("Fault and STOP samples overlap or regress")
    mono_lo = stop.before - fault_after.after
    mono_hi = stop.after - fault_before.before
    cycle_lo = Fraction((stop.cycles - fault_after.cycles) * 1_000_000_000, hz)
    cycle_hi = Fraction((stop.cycles - fault_before.cycles) * 1_000_000_000, hz)
    return {
        "mono_ns": [mono_lo, mono_hi],
        "cycle_ns": [float(cycle_lo), float(cycle_hi)],
        "cycle_minus_mono_ns": [float(cycle_lo - mono_hi), float(cycle_hi - mono_lo)],
    }


def read_trial(trial):
    terminal = (trial / "terminal.log").read_text()
    faults = re.findall(r"^FAULT_CLOCK hz=(\d+) before=(\d+),(\d+),(\d+) after=(\d+),(\d+),(\d+)$",
                        terminal, re.MULTILINE)
    stops_hz = re.findall(r"^motor dual clock: cycles_per_sec=(\d+)$", terminal, re.MULTILINE)
    if len(faults) != 1 or len(stops_hz) != 1:
        raise ValueError("Expected exactly one fault-clock record and motor clock frequency")
    hz, b1, c1, a1, b2, c2, a2 = map(int, faults[0])
    if int(stops_hz[0]) != hz:
        raise ValueError("Motor and injector clock frequencies differ")
    with (trial / "motor.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    stop = min((int(row["t_ns"]) for row in rows if row["event"] == "STOP"
                and int(row["t_ns"]) >= b1), default=None)
    pairs = {}
    for event in ("STOP_CYCLES", "STOP_MONO_BEFORE"):
        found = [int(row["b"]) for row in rows if row["event"] == event and int(row["t_ns"]) == stop]
        if len(found) != 1:
            raise ValueError(f"Expected exactly one {event} record for first STOP after fault")
        pairs[event] = found[0]
    result = latency_bounds(ClockStamp(b1, c1, a1), ClockStamp(b2, c2, a2),
                            ClockStamp(pairs["STOP_MONO_BEFORE"], pairs["STOP_CYCLES"], stop), hz)
    result.update(limits_sha256=LIMITS_SHA256, cycles_per_sec=hz, fault_onset_ns=[b1, a2],
                  stop_ns=stop)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", type=Path)
    arguments = parser.parse_args()
    print(json.dumps(read_trial(arguments.trial), indent=2))
