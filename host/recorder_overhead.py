"""Matched flight-recorder on/off stop-latency comparison (fail closed)."""

import math
import random
import re
import statistics

from dual_clock import ClockStamp, latency_bounds

_LINE = re.compile(r"^TRIAL variant=(on|off|ring) index=(\d+) hz=(\d+) before=(\d+),(\d+),(\d+) "
                   r"after=(\d+),(\d+),(\d+) stop=(\d+),(\d+),(\d+) cause=(\d+)$")
HEARTBEAT_CAUSE = 1


def parse_trials(text):
    trials, seen = [], set()
    for number, line in enumerate(text.splitlines(), 1):
        if not line:
            continue
        match = _LINE.match(line)
        if not match:
            raise ValueError(f"Malformed trial line {number}")
        values = list(map(int, match.groups()[1:]))
        key = (match.group(1), values[0])
        if key in seen:
            raise ValueError(f"Duplicate trial {key}")
        seen.add(key)
        trials.append(dict(variant=match.group(1), index=values[0], hz=values[1],
                           before=tuple(values[2:5]), after=tuple(values[5:8]),
                           stop=tuple(values[8:11]), cause=values[11]))
    return trials


def _percentile(sorted_values, fraction):
    return sorted_values[max(0, math.ceil(fraction * len(sorted_values)) - 1)]


def _bootstrap_diff(on, off, seed, rounds=4000):
    rng = random.Random(seed)
    diffs = sorted(statistics.median(rng.choices(on, k=len(on))) -
                   statistics.median(rng.choices(off, k=len(off))) for _ in range(rounds))
    return diffs[int(0.025 * rounds)], diffs[int(0.975 * rounds) - 1]


def analyze(trials, r1_ms, threshold_ms=1.0, minimum=30, seed=7):
    limit_ns = r1_ms * 1_000_000
    per = {"on": [], "off": [], "ring": []}
    stats, notes = {}, []
    invalid = 0
    for t in trials:
        try:
            bounds = latency_bounds(ClockStamp(*t["before"]), ClockStamp(*t["after"]),
                                    ClockStamp(*t["stop"]), t["hz"])
        except ValueError:
            invalid += 1
            continue
        lo, hi = bounds["mono_ns"]
        per[t["variant"]].append({"lo": lo, "hi": hi, "cause": t["cause"]})
    if invalid:
        notes.append(f"{invalid} trial(s) had inconsistent clock samples")
    verdict_fail = False
    for variant, rows in per.items():
        mids = sorted((r["lo"] + r["hi"]) / 2e6 for r in rows)
        fails = sum(r["lo"] > limit_ns for r in rows)
        straddle = sum(r["lo"] <= limit_ns < r["hi"] for r in rows)
        odd_cause = sum(r["cause"] != HEARTBEAT_CAUSE for r in rows)
        stats[variant] = {"n": len(rows), "r1_fail": fails, "r1_straddle": straddle,
                          "unexpected_cause": odd_cause}
        if mids:
            stats[variant].update(min_ms=mids[0], median_ms=statistics.median(mids),
                                  p95_ms=_percentile(mids, 0.95), p99_ms=_percentile(mids, 0.99),
                                  max_ms=mids[-1])
        verdict_fail |= fails > 0
        if not rows and variant == "ring":
            continue
        if len(rows) < minimum:
            notes.append(f"{variant}: {len(rows)} trials is below the minimum of {minimum}")
        if straddle:
            notes.append(f"{variant}: {straddle} trial interval(s) straddle R1")
        if odd_cause:
            notes.append(f"{variant}: {odd_cause} trial(s) latched a cause other than heartbeat")
    ci = None
    over = False
    comparisons = {}
    for variant in ("ring", "on"):
        if per[variant] and per["off"]:
            low, high = _bootstrap_diff([(r["lo"] + r["hi"]) / 2e6 for r in per[variant]],
                                        [(r["lo"] + r["hi"]) / 2e6 for r in per["off"]], seed)
            comparisons[variant] = (low, high)
            if low > threshold_ms:
                verdict_fail = True
                notes.append(f"recorder overhead exceeds the threshold for variant {variant}")
            elif high >= threshold_ms:
                notes.append(f"overhead interval straddles the threshold for variant {variant}")
                over = True
    if per["on"] and per["off"]:
        ci = comparisons["on"]
    elif not comparisons:
        notes.append("need the off variant and at least one recorder variant")
    if verdict_fail:
        verdict = "FAIL"
    elif notes or not comparisons:
        verdict = "INCONCLUSIVE"
    else:
        verdict = "PASS"
    return {"verdict": verdict, "notes": notes, "variants": stats, "median_diff_ci_ms": ci, "comparisons": comparisons,
            "threshold_ms": threshold_ms, "inconclusive_overhead": over}
