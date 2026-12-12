"""Analyze matched trace-on/off records without treating the sample as the whole VM."""

import argparse
import json
from pathlib import Path

from accuracy_stats import paired_test


def compare(paths):
    off_tick, on_tick, off_stop, on_stop = [], [], [], []
    for path in paths:
        pairs = {}
        for line in path.read_text().splitlines():
            row = json.loads(line)
            if row.get("max_tick_late_ms") is None or row.get("R2") not in {"PASS", "FAIL"}:
                raise ValueError(f"Missing usable watchdog evidence in trial {row['trial']}")
            pair = row["trial"].rsplit("-", 1)[0]
            condition = row["trace"]
            group = pairs.setdefault(pair, {})
            if condition in group:
                raise ValueError(f"Duplicate condition in pair {pair}")
            group[condition] = row
        for pair, group in pairs.items():
            if set(group) != {False, True}:
                raise ValueError(f"Incomplete pair {pair}")
            off, on = group[False], group[True]
            off_tick.append(off["max_tick_late_ms"])
            on_tick.append(on["max_tick_late_ms"])
            off_stop.append(off.get("prefault_stops", off.get("early_stops")) > 0)
            on_stop.append(on.get("prefault_stops", on.get("early_stops")) > 0)
    return {"loaded_tick_difference_ms": paired_test(off_tick, on_tick),
            "prefault_stop_rate_difference": paired_test(off_stop, on_stop),
            "limitations": "Small paired sample. Confidence intervals assume exchangeable pairs. "
                           "A large p-value does not establish equivalence. Applies to tracing, not probes."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pairs", nargs="+", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    result = compare(args.pairs)
    with args.out.open("x") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
