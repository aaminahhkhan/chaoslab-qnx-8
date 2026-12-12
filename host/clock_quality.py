"""Fit a guest-to-WSL clock model from send/echo/receive brackets."""

import argparse
import csv
import json
from math import fsum
from pathlib import Path
from random import Random

from accuracy_stats import interval


def line(points):
    n = len(points)
    x_mean = fsum(p[0] for p in points) / n
    y_mean = fsum(p[1] for p in points) / n
    square = fsum((x - x_mean) ** 2 for x, _ in points)
    if square == 0:
        raise ValueError("No variation in guest timestamps")
    rate = fsum((x - x_mean) * (y - y_mean) for x, y in points) / square
    return y_mean - rate * x_mean, rate


def fit(probes, *, block_size=8, draws=1000, seed=42):
    if len(probes) < 3 or block_size < 1 or draws < 100:
        raise ValueError("Need at least three clock probes and a valid bootstrap configuration")
    if any(before > after for before, _, after in probes):
        raise ValueError("Host clock bracket is reversed")
    if any(a[1] >= b[1] or a[2] > b[0] for a, b in zip(probes, probes[1:])):
        raise ValueError("Clock probes must be sequential and guest timestamps increasing")
    origin = probes[len(probes) // 2][1]
    bounds = [((guest - origin) / 1e6, (before - origin) / 1e6, (after - origin) / 1e6)
              for before, guest, after in probes]
    points = [(x, (lo + hi) / 2) for x, lo, hi in bounds]
    offset, rate = line(points)
    misses = [max(lo - (offset + rate * x), offset + rate * x - hi, 0.0)
              for x, lo, hi in bounds]
    blocks = [points[index:index + block_size] for index in range(0, len(points), block_size)]
    fits = []
    if len(blocks) >= 8:
        rng = Random(seed)
        for _ in range(draws):
            drawn = [point for block in rng.choices(blocks, k=len(blocks)) for point in block]
            if drawn[0][0] == drawn[-1][0] and all(x == drawn[0][0] for x, _ in drawn):
                continue
            fits.append(line(drawn))
    return {
        "schema": "chaoslab-clock-v1", "guest_origin_ns": origin, "n": len(probes),
        "host_offset_at_guest_origin_ms": offset, "host_per_guest_rate": rate,
        "offset_ci95_ms": interval([item[0] for item in fits]) if fits else None,
        "rate_ci95": interval([item[1] for item in fits]) if fits else None,
        "brackets_missed": sum(error > 1e-9 for error in misses),
        "alignment_status": ("rejected_affine_fit" if max(misses) > 1e-9 else
                             "bracket_consistent" if fits else "insufficient_blocks"),
        "max_bracket_miss_ms": max(misses),
        "round_trip_min_ms": min(hi - lo for _, lo, hi in bounds),
        "round_trip_max_ms": max(hi - lo for _, lo, hi in bounds),
        "block_size": block_size, "distinct_blocks": len(blocks),
        "bootstrap_draws": len(fits), "seed": seed,
        "method": "OLS on bracket midpoints with contiguous-block percentile bootstrap",
        "limits": "Confidence intervals describe the affine fit conditional on model and probe blocks. "
                  "Asymmetric transport delay may bias the fit. Missed brackets flag model mismatch. "
                  "Use ordering bounds for event attribution and raw guest time for same-guest rules.",
    }


def read_probes(path):
    with path.open(newline="") as stream:
        return [(int(row["host_before_ns"]), int(row["guest_ns"]), int(row["host_after_ns"]))
                for row in csv.DictReader(stream)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", nargs="+", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    reports = []
    for path in args.captures:
        report = fit(read_probes(path))
        report["source"] = str(path)
        reports.append(report)
    with args.out.open("x") as stream:
        json.dump(reports, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
