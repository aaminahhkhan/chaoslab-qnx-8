"""Summaries for the extra timing probes. Host-only analysis of saved files; it makes no verdict and changes none.
cross_cpu_pairs: per vCPU pair, the guest's ClockCycles-minus-CLOCK_MONOTONIC difference over the 20 ms wait (from host/d1_cross_cpu.py's
own arithmetic). check_ledger: the checker's pass/fail on a ledger, with wrong vCPU placement an error. by_load_class: stop results of
one build split by the load class of the trial."""
import csv
import statistics
import sys
from pathlib import Path

import d1_cross_cpu
from intervals import cp_upper

LIMIT_MS = 50.0


class ProbeError(ValueError):
    pass


def _rows(csv_path):
    with Path(csv_path).open(newline="") as stream:
        return [list(map(int, row)) for row in csv.reader(l for l in stream if "," in l and not l.startswith("source_cpu"))]


def _checked(csv_path):
    try:
        return [d1_cross_cpu.check_pair(*row) for row in _rows(csv_path)]
    except (ValueError, TypeError) as error:
        raise ProbeError(f"{csv_path}: {error}") from error


def check_ledger(csv_path):
    rows = _checked(csv_path)
    pairs = {}
    for r in rows:
        key = (r["source_cpu"], r["target_cpu"])
        pairs[key] = pairs.get(key, 0) + 1
    passed = pairs == {(0, 0): 10, (0, 1): 10, (1, 0): 10, (1, 1): 10} and all(r["within_d1_allowance"] for r in rows)
    return {"passed": passed, "samples": len(rows), "worst_abs_error_ns": max(r["worst_abs_error_ns"] for r in rows)}


def cross_cpu_pairs(csv_path):
    out = {}
    for r in _checked(csv_path):
        lo, hi = r["cycle_minus_mono_ns"]
        out.setdefault(f"{r['source_cpu']}->{r['target_cpu']}", []).append((lo + hi) / 2)
    return {k: dict(n=len(v), median_ns=statistics.median(v), min_ns=min(v), max_ns=max(v)) for k, v in sorted(out.items())}


def drift_reading(pairs):
    same = [pairs[k] for k in ("0->0", "1->1") if k in pairs]
    cross = [pairs[k] for k in ("0->1", "1->0") if k in pairs]
    if not same or not cross:
        return "not enough pairs to compare"
    same_spread = max(p["max_ns"] - p["min_ns"] for p in same)
    same_median = statistics.median([p["median_ns"] for p in same])
    worst = max(max(p["max_ns"] - p["min_ns"], abs(p["median_ns"] - same_median)) for p in cross)
    if worst > same_spread:
        return f"a cross-vCPU pair differs by {worst:.0f} ns, which exceeds the {same_spread:.0f} ns spread inside the same-vCPU pairs"
    return f"no difference between the pairs beyond the {same_spread:.0f} ns spread inside the same-vCPU pairs (no drift seen, not proof)"


def by_load_class(ledger_path, build):
    import json
    out = {}
    with Path(ledger_path).open() as stream:
        rows = [json.loads(l) for l in stream]
    for r in rows:
        if r["build"] != build:
            continue
        verdict = r.get("stop", r.get("R1"))
        c = out.setdefault(r["load"], dict(n=0, failed=0, late=0, errored=0))
        c["n"] += 1
        c["failed"] += verdict == "FAIL"
        c["errored"] += verdict not in ("PASS", "FAIL")
        lat = r.get("stop_latency_ms")
        c["late"] += isinstance(lat, (int, float)) and lat > LIMIT_MS
    for c in out.values():
        c["upper95"] = round(cp_upper(c["failed"], c["n"]), 4)
    return dict(sorted(out.items()))


if __name__ == "__main__":
    sys.exit("library module; see evidence/timing_probes/")
