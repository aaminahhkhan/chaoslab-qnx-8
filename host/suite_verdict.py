"""Fail-closed evaluation of a campaign ledger into per-build verdicts and an exit code.

Which rules exist, which build is the planted bug and whether limits are frozen all come from the run's rules file."""
import json
from pathlib import Path

from intervals import cp_lower, cp_upper
from limits import LIMITS_SHA256
import rules as rules_module

VERDICTS = ("PASS", "FAIL", "INCONCLUSIVE")


class InfraError(Exception):
    """The run itself is unusable (exit code 3), as opposed to a verdict about the system under test."""


def row_verdict(row, rule_ids):
    values = [row.get(key) for key in rule_ids]
    if "FAIL" in values:
        return "FAIL"
    if row.get("error") or any(v not in ("PASS", "N/A") for v in values):
        return "INCONCLUSIVE"
    if all(v == "N/A" for v in values):
        return "INCONCLUSIVE"  # no rule applied to this trial, so nothing was checked
    return "PASS"


def build_verdict(rows, rule_ids, min_trials=1):
    """FAIL stands at any count (one counterexample is decisive); PASS needs at least min_trials trials."""
    verdicts = {row_verdict(r, rule_ids) for r in rows}
    if "FAIL" in verdicts:
        return "FAIL"
    if len(rows) < min_trials or "INCONCLUSIVE" in verdicts:
        return "INCONCLUSIVE"
    return "PASS"


def exit_code(verdicts, infra=False):
    if infra:
        return 3
    values = set(verdicts.values())
    return 1 if "FAIL" in values else 2 if "INCONCLUSIVE" in values or not values else 0


def evaluate_run(run_dir, builds, cases):
    try:
        target, provenance = rules_module.for_run(run_dir)
    except rules_module.RulesError as error:
        raise InfraError(f"Unusable rules file for this run: {error}") from error
    ids = target.rule_ids
    ledger = Path(run_dir) / "results.jsonl"
    try:
        lines = ledger.read_text().splitlines()
        rows = [json.loads(line) for line in lines]
    except (OSError, ValueError) as error:
        raise InfraError(f"Unreadable ledger: {error}") from error
    if not rows or not all(isinstance(r, dict) for r in rows):
        raise InfraError("Ledger is empty or malformed")
    if target.frozen_limits and any(r.get("limits_sha256") != LIMITS_SHA256 for r in rows):
        raise InfraError("Ledger was not produced under the frozen limits")
    hashes = {r.get("rules_sha256") for r in rows}
    if provenance == "legacy":
        if hashes != {None}:
            raise InfraError("Ledger carries a rules-file hash but the run holds no copy of the rules file")
    elif hashes != {target.sha256}:
        raise InfraError("Ledger rows were not all produced under the rules file stored with the run")
    per_build = {b: [] for b in builds}
    for r in rows:
        if r.get("build") not in per_build:
            raise InfraError(f"Unexpected build {r.get('build')!r}")
        per_build[r["build"]].append(r)
    for build in per_build:
        if build not in target.roles:
            raise InfraError(f"Build {build!r} is not declared in the rules file")
    for build, items in per_build.items():
        ids_seen = sorted(r.get("scenario_id") for r in items)
        if ids_seen != list(range(cases)):
            raise InfraError(f"{build}: expected trials 0..{cases - 1} exactly once, found {len(ids_seen)} rows")
    verdicts = {b: build_verdict(items, ids, target.campaign["min_trials"]) for b, items in per_build.items()}
    counts = {b: {v: sum(row_verdict(r, ids) == v for r in items) for v in VERDICTS} for b, items in per_build.items()}
    roles = {b: target.roles[b].replace("_", "-") for b in per_build}
    measures = {b: {rid: _tally([r for r in items if r.get(rid) != "N/A"], rid) for rid in ids}
                for b, items in per_build.items()}
    expectation = {b: ("expected: bug detected" if measures[b][target.detected_by(b)]["FAIL"]
                       else "UNEXPECTED: bug not detected")
                   for b in per_build if target.roles[b] == "planted_bug"}
    return {"verdicts": verdicts, "counts": counts, "exit_code": exit_code(verdicts), "roles": roles,
            "expectation": expectation, "measures": measures,
            "headline": headline(target, builds, verdicts, counts, measures),
            "target": target.name, "rules_sha256": None if provenance == "legacy" else target.sha256,
            "rules_provenance": provenance, "adapter_level": target.adapter_level,
            "limits_sha256": LIMITS_SHA256 if target.frozen_limits else None, "ledger": str(ledger)}


def _tally(rows, key):
    out = {"PASS": 0, "FAIL": 0, "INCONCLUSIVE": 0}
    for r in rows:
        out[r.get(key) if r.get(key) in out else "INCONCLUSIVE"] += 1
    return out


def _pct(value):
    return f"{100 * value:.2f}%"


def headline(target, builds, verdicts, counts, measures):
    """Plain-words summary: the planted bug's failure is the expected result, the candidate keeps its own numbers."""
    parts = []
    for build in builds:
        if target.roles[build] == "planted_bug":
            rule = target.detected_by(build)
            m = measures[build][rule]
            decided = m["PASS"] + m["FAIL"]
            if m["FAIL"]:
                parts.append(f"planted bug detected in {build}: {rule} FAIL {m['FAIL']}/{decided} decided trials "
                             f"(95% lower bound on detection {_pct(cp_lower(m['FAIL'], decided))}), as expected")
            else:
                parts.append(f"planted bug NOT detected in {build}: {rule} FAIL 0/{decided} decided trials "
                             f"(95% lower bound on detection {_pct(0.0)})")
            continue
        rule = target.primary_rule
        r1 = measures[build][rule]
        decided = r1["PASS"] + r1["FAIL"]
        if decided:
            word = "FAIL" if r1["FAIL"] else "PASS"
            k = r1["FAIL"] if r1["FAIL"] else r1["PASS"]
            text = (f"{build}: {rule} {word} {k}/{decided} decided trials "
                    f"(95% upper bound on failures {_pct(cp_upper(r1['FAIL'], decided))})")
        else:
            text = f"{build}: {rule} has no decided trials"
        if counts[build]["INCONCLUSIVE"]:
            text += f", {counts[build]['INCONCLUSIVE']} INCONCLUSIVE"
        for other in target.rules:
            if other["id"] == rule or not other["headline"]:
                continue
            m = measures[build][other["id"]]
            n = sum(m.values())
            if n:
                word = "FAIL" if m["FAIL"] else "PASS"
                k = m["FAIL"] if m["FAIL"] else m["PASS"]
                kind = "loaded" if other["when_loaded"] else "applicable"
                text += (f"; {other['id']} {word} {k}/{n} {kind} trials "
                         f"(95% upper bound on failures {_pct(cp_upper(m['FAIL'], n))})")
        parts.append(text + f"; build verdict {verdicts[build]}")
    return "; ".join(parts)
