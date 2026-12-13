"""Drift summary for a long run (plan Q7): for each build, the first quarter of its trials against the last quarter.
Reads a finished run's results.jsonl in the order the rows were written (a build's trials are consecutive, so file order is time order).
Reports counts, failure rates with 95% Clopper-Pearson intervals, errored trials (counted, never dropped), and the shift of the median
stop latency with a bootstrap interval. It produces no verdict; the verdict stays with suite_verdict. Quiet drift is reported as
'no drift seen in this run', never as proof."""
import json
import statistics
import sys
from pathlib import Path

from intervals import cp_lower, cp_upper
from recorder_overhead import _bootstrap_diff

LATENCY_FIELD = "stop_latency_ms"


def read_rows(run):
    path = Path(run) / "results.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _failed(row, rule_ids):
    return any(row.get(r) == "FAIL" for r in rule_ids)


def _quarter(rows, rule_ids):
    n = len(rows)
    fails = sum(_failed(r, rule_ids) for r in rows)
    errors = sum(bool(r.get("error")) for r in rows)
    return {"n": n, "fails": fails, "errors": errors,
            "fail_rate_ci95": [cp_lower(fails, n) if n else None, cp_upper(fails, n) if n else None]}


def summarize(rows, rule_ids, min_per_quarter=10, seed=11):
    by_build = {}
    for row in rows:
        by_build.setdefault(row["build"], []).append(row)
    out = {}
    for build, items in by_build.items():
        k = len(items) // 4
        entry = {"n": len(items), "errors_total": sum(bool(r.get("error")) for r in items)}
        if k < min_per_quarter:
            entry["drift"] = f"not assessed: a quarter would hold only {k} trials (need {min_per_quarter})"
            out[build] = entry
            continue
        first, last = items[:k], items[-k:]
        entry["first_quarter"], entry["last_quarter"] = _quarter(first, rule_ids), _quarter(last, rule_ids)
        lo1, hi1 = entry["first_quarter"]["fail_rate_ci95"]
        lo2, hi2 = entry["last_quarter"]["fail_rate_ci95"]
        entry["failure_rate_intervals_overlap"] = not (hi1 < lo2 or hi2 < lo1)
        a = [r[LATENCY_FIELD] for r in first if r.get(LATENCY_FIELD) is not None and not r.get("error")]
        b = [r[LATENCY_FIELD] for r in last if r.get(LATENCY_FIELD) is not None and not r.get("error")]
        if len(a) >= min_per_quarter and len(b) >= min_per_quarter:
            low, high = _bootstrap_diff(b, a, seed)
            entry["median_latency_shift_ms"] = {"last_minus_first": statistics.median(b) - statistics.median(a),
                                                "ci95": [low, high], "zero_inside": low <= 0 <= high}
        drifted = (not entry["failure_rate_intervals_overlap"]) or \
                  (entry.get("median_latency_shift_ms") and not entry["median_latency_shift_ms"]["zero_inside"])
        entry["drift"] = "seen" if drifted else "none seen in this run (not proof)"
        out[build] = entry
    return out


def main(argv):
    if len(argv) != 3:
        print("usage: soak_summary.py RUN_DIR RULE_ID[,RULE_ID...]", file=sys.stderr)
        return 2
    print(json.dumps(summarize(read_rows(argv[1]), argv[2].split(",")), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
