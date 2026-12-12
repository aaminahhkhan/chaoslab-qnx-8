"""Summarize D1 marker delivery and timer overshoot from raw target traces."""

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re

from accuracy_stats import quantile_ci
from limits import ALLOWANCE_MS, CALIBRATION, LIMITS_SHA256, QUIET_REFERENCE

DELAYS = {int(delay) for delay in ALLOWANCE_MS}
LOAD_INTERVAL = re.compile(r"^Load interval: start_ns=(\d+) end_ns=(\d+)$", re.MULTILINE)
LOAD_START = re.compile(r"^ChaosLab hog started: priority=(\d+) duration=(\d+)(ms|s)$", re.MULTILINE)


def read_reference(text, load_interval=None, *, paired_load=False, rejections=None, expected_delays=DELAYS):
    lines = text.splitlines()
    groups = defaultdict(dict)
    seen = defaultdict(set)
    positions = [i for i, line in enumerate(lines) if line.startswith("D1 ") and not line.startswith(("D1 load profile: ", "D1 timer mode: ", "D1 diagnostic cell: "))]
    previous_stop = 0
    for i, end in zip(positions, [*positions[1:], len(lines)]):
        match = re.fullmatch(r"D1 (\d+) (\d+)", lines[i])
        if not match or i + 3 >= len(lines) or lines[i + 1] != "t_ns,event,a,b":
            raise ValueError("Incomplete reference record")
        delay, index = map(int, match.groups())
        marker, stop = [row.split(",") for row in lines[i + 2:i + 4]]
        if (delay not in expected_delays or index in seen[delay] or len(marker) != 4 or len(stop) != 4
                or marker[1:3] != ["MARKER", "1"] or stop[1:3] != ["STOP", "1"]):
            raise ValueError("Invalid or repeated reference marker/STOP")
        received, sent, stopped = int(marker[0]), int(marker[3]), int(stop[0])
        if not 0 < sent <= received <= stopped:
            raise ValueError("Target timestamps are out of order")
        if sent <= previous_stop:
            raise ValueError("Reference trials overlap or regress")
        windows = [] if load_interval is None else [load_interval]
        if paired_load:
            details = "\n".join(lines[i + 4:end])
            windows = [tuple(map(int, interval)) for interval in LOAD_INTERVAL.findall(details)]
            if len(windows) != 2 or LOAD_START.findall(details) != [("49", "1000", "ms")] * 2:
                raise ValueError("Expected two completed priority-49 load workers per trial")
        seen[delay].add(index)
        previous_stop = stopped
        if any(not start <= sent <= stopped <= finish for start, finish in windows):
            reason = "Reference trial is outside the observed load interval"
            if rejections is None:
                raise ValueError(reason)
            rejections.append({"delay_ms": delay, "trial": index, "reason": reason,
                               "marker_ns": sent, "stop_ns": stopped, "load_windows_ns": windows})
            continue
        groups[delay][index] = ((received - sent) / 1e6, (stopped - received) / 1e6 - delay)
    if set(seen) != expected_delays or any(indices != set(range(1, 11)) for indices in seen.values()):
        raise ValueError("Expected ten complete reference trials at each requested delay")
    return groups


def summarize(groups):
    output = {}
    for delay, group in sorted(groups.items()):
        offsets = list(group.values())
        transit = [a for a, _ in offsets]
        timer = [b for _, b in offsets]
        errors = [a + b for a, b in offsets]
        output[str(delay)] = {
            "n": len(errors), "median_end_to_end_error_ms": quantile_ci(errors, 0.5),
            "end_to_end_observed_range_ms": [min(errors), max(errors)],
            "median_marker_delivery_ms": quantile_ci(transit, 0.5),
            "median_timer_overshoot_ms": quantile_ci(timer, 0.5),
        }
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("terminal", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--quiet-baseline", type=Path,
                        help="predeclared quiet report for the nominal delay comparison")
    parser.add_argument("--frozen-baseline", action="store_true")
    args = parser.parse_args()
    if args.frozen_baseline:
        if args.quiet_baseline and args.quiet_baseline.resolve() != QUIET_REFERENCE.resolve():
            parser.error("Quiet baseline path differs from the frozen specification")
        args.quiet_baseline = QUIET_REFERENCE
    raw = args.terminal.read_bytes()
    terminal = raw.decode().replace("\r\n", "\n")
    modes = re.findall(r"^D1 timer mode: (.*)$", terminal, re.MULTILINE)
    if modes not in ([], ["sleep"], ["hrt"], ["counter"]):
        parser.error("Expected one supported D1 timer mode")
    mode = modes[0] if modes else "sleep"
    diagnostic_cells = re.findall(r"^D1 diagnostic cell: (\d+)$", terminal, re.MULTILINE)
    if diagnostic_cells and (len(diagnostic_cells) != 1 or int(diagnostic_cells[0]) not in DELAYS):
        parser.error("Invalid D1 diagnostic cell")
    expected_delays = {int(diagnostic_cells[0])} if diagnostic_cells else DELAYS
    profiles = re.findall(r"^D1 load profile: (.*)$", terminal, re.MULTILINE)
    intervals = LOAD_INTERVAL.findall(terminal)
    load_interval = None
    paired_load = profiles == ["p49x2"]
    if paired_load and len(intervals) != 20 * len(expected_delays):
        parser.error("Expected two load intervals for each reference trial")
    if not paired_load and (profiles or intervals):
        if (len(profiles) != 1 or profiles[0] not in {"p10", "p49"}
                or LOAD_START.findall(terminal) != [(profiles[0][1:], "60", "s")] or len(intervals) != 1):
            parser.error("Expected one supported load profile with a matching worker and completed load interval")
        load_interval = tuple(map(int, intervals[0]))
    rejections = []
    groups = read_reference(terminal, load_interval, paired_load=paired_load,
                            rejections=rejections if paired_load else None, expected_delays=expected_delays)
    report = {"schema": "chaoslab-d1-v1", "source": str(args.terminal),
              "source_sha256": hashlib.sha256(raw).hexdigest(),
              "limits_sha256": LIMITS_SHA256,
              "fixture": {"sleep": "Nominal QNX nanosleep after marker receipt",
                          "hrt": "QNX high-resolution absolute monotonic pulse timer",
                          "counter": "Bounded ClockCycles polling diagnostic"}[mode],
              "diagnostic_only": bool(diagnostic_cells) or mode == "counter",
              "timer_mode": mode,
              "load_profile": profiles[0] if profiles else "quiet",
              "load_interval_ns": load_interval,
              "observed_load_intervals": len(intervals),
              "method": "Uncorrected target monotonic timestamps. Separates delivery and timer overshoot.",
              "status": "descriptive", "validated_rules": [],
              "limitations": "Nominal delay is not an independent time standard. "
                             "This descriptive fixture does not qualify a rule-specific calibration.",
              "rejected_trials": rejections, "delays_ms": summarize(groups)}
    if args.quiet_baseline:
        baseline_bytes = args.quiet_baseline.read_bytes()
        baseline_digest = hashlib.sha256(baseline_bytes).hexdigest()
        if args.frozen_baseline and baseline_digest != CALIBRATION["quiet_reference_sha256"]:
            parser.error("Quiet baseline hash differs from the frozen specification")
        baseline = json.loads(baseline_bytes)
        if baseline.get("schema") != "chaoslab-d1-v1" or baseline.get("load_profile", "quiet") != "quiet":
            parser.error("expected a quiet D1 baseline")
        cells = {}
        for delay, observed in report["delays_ms"].items():
            tolerance = ALLOWANCE_MS[delay]
            loaded_range = observed["end_to_end_observed_range_ms"]
            cells[delay] = {"tolerance_ms": tolerance,
                            "within_tolerance": max(abs(value) for value in loaded_range) <= tolerance}
        report["nominal_comparison"] = {
            "baseline_sha256": baseline_digest,
            "method": "Frozen per-delay allowances from spec/limits.toml.",
            "status": ("incomplete" if rejections else
                       "diagnostic_only" if report["diagnostic_only"] else
                       "within_tolerance" if all(cell["within_tolerance"] for cell in cells.values())
                       else "exceeded_tolerance"),
            "cells_ms": cells,
        }
    with args.out.open("x") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
