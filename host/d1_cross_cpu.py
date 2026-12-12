"""Assess same-CPU and cross-vCPU D1 clock conversion against the frozen 20 ms allowance."""
import argparse
from collections import Counter
import csv
from fractions import Fraction
import json
from pathlib import Path

from limits import ALLOWANCE_MS, LIMITS_SHA256

DELAY_NS = 20_000_000
ALLOWANCE_NS = round(ALLOWANCE_MS["20"] * 1_000_000)


def check_pair(source, target, actual_source, actual_target,
               start_before, start_cycles, start_after, end_before, end_cycles, end_after, hz):
    if (source not in (0, 1) or target not in (0, 1)
            or (source, target) != (actual_source, actual_target)):
        raise ValueError("Measured vCPU indices disagree with requested runmasks")
    if not (0 < start_before <= start_after < end_before <= end_after
            and 0 < start_cycles < end_cycles and hz > 0):
        raise ValueError("Invalid or regressing dual-clock samples")
    mono_lo = end_before - start_after
    mono_hi = end_after - start_before
    cycles = Fraction((end_cycles - start_cycles) * 1_000_000_000, hz)
    error = max(abs(cycles - DELAY_NS), abs(mono_lo - DELAY_NS), abs(mono_hi - DELAY_NS),
                abs(cycles - mono_lo), abs(cycles - mono_hi))
    return {
        "source_cpu": source, "target_cpu": target,
        "guest_elapsed_ns": [mono_lo, mono_hi], "cycle_elapsed_ns": float(cycles),
        "cycle_minus_mono_ns": [float(cycles - mono_hi), float(cycles - mono_lo)],
        "worst_abs_error_ns": float(error), "within_d1_allowance": error <= ALLOWANCE_NS,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    with args.csv.open(newline="") as stream:
        rows = [check_pair(*map(int, row)) for row in csv.reader(
            line for line in stream if "," in line and not line.startswith("source_cpu"))]
    counts = Counter((row["source_cpu"], row["target_cpu"]) for row in rows)
    expected = {(0, 0): 10, (0, 1): 10, (1, 0): 10, (1, 1): 10}
    passed = counts == expected and all(row["within_d1_allowance"] for row in rows)
    print(json.dumps({
        "limits_sha256": LIMITS_SHA256, "nominal_ns": DELAY_NS,
        "allowance_ns": ALLOWANCE_NS, "samples": len(rows), "passed": passed,
        "pairs": {f"{a}->{b}": count for (a, b), count in sorted(counts.items())},
        "worst_absolute_error_ns": max((row["worst_abs_error_ns"] for row in rows), default=None),
        "results": rows,
    }, indent=2))
    return 0 if passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
