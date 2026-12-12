"""Fail-closed evaluation of a supervised-campaign ledger into per-build verdicts and an exit code."""
import json
from pathlib import Path

from intervals import cp_lower, cp_upper
from limits import LIMITS_SHA256

PLANTED_BUILDS = ('motor_buggy',)

VERDICTS = ("PASS", "FAIL", "INCONCLUSIVE")
CHECKED = ("R1", "R2", "actuator_R1")


class InfraError(Exception):
    """The run itself is unusable (exit code 3), as opposed to a verdict about the system under test."""


def row_verdict(row):
    values = [row.get(key) for key in CHECKED]
    if "FAIL" in values:
        return "FAIL"
    if row.get("error") or any(v not in ("PASS", "N/A") for v in values):
        return "INCONCLUSIVE"
    return "PASS"


def build_verdict(rows):
    verdicts = {row_verdict(r) for r in rows}
    if "FAIL" in verdicts:
        return "FAIL"
    if not rows or "INCONCLUSIVE" in verdicts:
        return "INCONCLUSIVE"
    return "PASS"


def exit_code(verdicts, infra=False):
    if infra:
        return 3
    values = set(verdicts.values())
    return 1 if "FAIL" in values else 2 if "INCONCLUSIVE" in values or not values else 0


def evaluate_run(run_dir, builds, cases):
    ledger = Path(run_dir) / "results.jsonl"
    try:
        lines = ledger.read_text().splitlines()
        rows = [json.loads(line) for line in lines]
    except (OSError, ValueError) as error:
        raise InfraError(f"Unreadable ledger: {error}") from error
    if not rows or not all(isinstance(r, dict) for r in rows):
        raise InfraError("Ledger is empty or malformed")
    if any(r.get("limits_sha256") != LIMITS_SHA256 for r in rows):
        raise InfraError("Ledger was not produced under the frozen limits")
    per_build = {b: [] for b in builds}
    for r in rows:
        if r.get("build") not in per_build:
            raise InfraError(f"Unexpected build {r.get('build')!r}")
        per_build[r["build"]].append(r)
    for build, items in per_build.items():
        ids = sorted(r.get("scenario_id") for r in items)
        if ids != list(range(cases)):
            raise InfraError(f"{build}: expected trials 0..{cases - 1} exactly once, found {len(ids)} rows")
    verdicts = {b: build_verdict(items) for b, items in per_build.items()}
    counts = {b: {v: sum(row_verdict(r) == v for r in items) for v in VERDICTS} for b, items in per_build.items()}
    roles = {b: "planted-bug" if b in PLANTED_BUILDS else "candidate" for b in per_build}
    measures = {b: {"r1": _tally(items, "R1"), "r2": _tally([r for r in items if r.get("R2") != "N/A"], "R2")}
                for b, items in per_build.items()}
    expectation = {b: ("expected: bug detected" if measures[b]["r1"]["FAIL"] else "UNEXPECTED: bug not detected")
                   for b in per_build if roles[b] == "planted-bug"}
    return {"verdicts": verdicts, "counts": counts, "exit_code": exit_code(verdicts), "roles": roles,
            "expectation": expectation, "measures": measures,
            "headline": headline(builds, verdicts, counts, roles, measures),
            "limits_sha256": LIMITS_SHA256, "ledger": str(ledger)}


def _tally(rows, key):
    out = {"PASS": 0, "FAIL": 0, "INCONCLUSIVE": 0}
    for r in rows:
        out[r.get(key) if r.get(key) in out else "INCONCLUSIVE"] += 1
    return out


def _pct(value):
    return f"{100 * value:.2f}%"


def headline(builds, verdicts, counts, roles, measures):
    """Plain-words summary: the planted bug's failure is the expected result, the candidate keeps its own numbers."""
    parts = []
    for build in builds:
        r1, r2 = measures[build]["r1"], measures[build]["r2"]
        decided = r1["PASS"] + r1["FAIL"]
        if roles[build] == "planted-bug":
            if r1["FAIL"]:
                parts.append(f"planted bug detected in {build}: R1 FAIL {r1['FAIL']}/{decided} decided trials "
                             f"(95% lower bound on detection {_pct(cp_lower(r1['FAIL'], decided))}), as expected")
            else:
                parts.append(f"planted bug NOT detected in {build}: R1 FAIL 0/{decided} decided trials "
                             f"(95% lower bound on detection {_pct(0.0)})")
            continue
        if decided:
            word = "FAIL" if r1["FAIL"] else "PASS"
            k = r1["FAIL"] if r1["FAIL"] else r1["PASS"]
            text = (f"{build}: R1 {word} {k}/{decided} decided trials "
                    f"(95% upper bound on failures {_pct(cp_upper(r1['FAIL'], decided))})")
        else:
            text = f"{build}: R1 has no decided trials"
        if counts[build]["INCONCLUSIVE"]:
            text += f", {counts[build]['INCONCLUSIVE']} INCONCLUSIVE"
        loaded = sum(r2.values())
        if loaded:
            word = "FAIL" if r2["FAIL"] else "PASS"
            k = r2["FAIL"] if r2["FAIL"] else r2["PASS"]
            text += (f"; R2 {word} {k}/{loaded} loaded trials "
                     f"(95% upper bound on failures {_pct(cp_upper(r2['FAIL'], loaded))})")
        parts.append(text + f"; build verdict {verdicts[build]}")
    return "; ".join(parts)
