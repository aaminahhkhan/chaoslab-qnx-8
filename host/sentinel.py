"""Generate and audit a fixed 1 ms sampling grid, including skipped slots."""

import argparse
import csv
import json
from pathlib import Path
import statistics
import time

from limits import LIMITS_SHA256

PERIOD_NS = 1_000_000


def next_slot(previous, now):
    return previous + (max(now - previous, 0) // PERIOD_NS + 1) * PERIOD_NS


def observe(duration_seconds, clock=time.perf_counter_ns):
    planned = clock() + PERIOD_NS
    end = planned + int(duration_seconds * 1e9)
    records = []
    while planned < end:
        remaining = planned - clock()
        while remaining > 0:
            time.sleep(remaining / 1e9)
            remaining = planned - clock()
        sample = clock()
        records.append((planned, sample))
        planned = next_slot(planned, sample)
    return records


def analyze(records):
    if len(records) < 2 or any(sample < deadline for deadline, sample in records):
        raise ValueError("Insufficient or early observations")
    for (deadline, sample), (next_deadline, next_sample) in zip(records, records[1:]):
        if (next_deadline <= deadline or (next_deadline - deadline) % PERIOD_NS
                or next_sample <= sample):
            raise ValueError("Nonmonotonic samples or invalid 1 ms deadline grid")
    gaps = [b[1] - a[1] for a, b in zip(records, records[1:])]
    return {
        "limits_sha256": LIMITS_SHA256, "period_ns": PERIOD_NS, "samples": len(records),
        "median_gap_ns": statistics.median(gaps), "max_gap_ns": max(gaps),
        "missed_slots": (records[-1][0] - records[0][0]) // PERIOD_NS + 1 - len(records),
        "max_lateness_ns": max(sample - deadline for deadline, sample in records),
    }


def write_capture(out, name, records):
    with (out / f"{name}.csv").open("x", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("deadline_ns", "sample_ns"))
        writer.writerows(records)
    (out / f"{name}.json").write_text(json.dumps(analyze(records), indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("name")
    parser.add_argument("duration", type=float)
    options = parser.parse_args()
    print("READY", flush=True)
    write_capture(options.out, options.name, observe(options.duration, time.monotonic_ns))
