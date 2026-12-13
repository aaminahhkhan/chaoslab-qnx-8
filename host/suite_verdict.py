"""Fail-closed evaluation of a campaign ledger into per-build verdicts and an exit code.

Which rules exist, which build is the planted bug and whether limits are frozen all come from the run's rules file."""
import hashlib
import json
from pathlib import Path

import adapters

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
        raw_ledger = ledger.read_bytes()
        lines = raw_ledger.decode().splitlines()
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
    ledger_checks = check_ledger(Path(run_dir), target, per_build, raw_ledger, provenance)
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
            "limits_sha256": LIMITS_SHA256 if target.frozen_limits else None, "ledger_path": str(ledger), "ledger": ledger_checks}


def check_ledger(run, target, per_build, raw_ledger, provenance):
    """The ledger is not trusted on its own: its recorded hash must match, and every row without an error must give
    the same verdicts when re-derived from that trial's own raw logs. Any difference is an integrity failure."""
    recorded = None
    try:
        recorded = json.loads((run / "completion.json").read_text()).get("results_sha256")
    except (OSError, ValueError):
        pass
    if recorded is None and provenance != "legacy":
        raise InfraError("completion.json is missing, unreadable or records no results.jsonl SHA-256 (the ledger cannot be shown unchanged)")
    actual = hashlib.sha256(raw_ledger).hexdigest()
    if recorded is not None and recorded != actual:
        raise InfraError("results.jsonl does not match the SHA-256 recorded in completion.json (ledger was changed)")
    rederived = skipped = 0
    problems = []
    if provenance == "legacy" and not (run / "trials").is_dir():
        # A run from before rules files that kept no raw logs cannot be re-derived; the report says so.
        return {"rederived_rows": 0, "skipped_error_rows": 0, "not_rederivable": True,
                "hash": "verified" if recorded is not None else "not recorded", "results_sha256": actual}
    for build, items in per_build.items():
        for row in items:
            where = f"{build}/{row.get('scenario_id', 0):03d}" if isinstance(row.get("scenario_id"), int) else build
            if row.get("error"):
                skipped += 1
                continue
            work = run / "trials" / build / f"{row['scenario_id']:03d}"
            try:
                terminal = (work / "terminal.log").read_text()
                raw = (work / target.adapter["file"]).read_text()
                _, verdicts, _ = adapters.evaluate_trial(target, row["fault"], target.load_spec(row["load"])["copies"],
                                                         terminal, raw)
            except (OSError, ValueError, KeyError) as error:
                problems.append(f"{where}: raw logs unusable ({type(error).__name__})")
                continue
            rederived += 1
            diff = [f"{r}: ledger {row.get(r)}, raw logs {verdicts[r]}" for r in target.rule_ids if row.get(r) != verdicts[r]]
            if diff:
                problems.append(f"{where}: " + "; ".join(diff))
    if problems:
        raise InfraError(f"{len(problems)} ledger row(s) do not match their raw logs; first: {problems[0]}")
    return {"rederived_rows": rederived, "skipped_error_rows": skipped,
            "hash": "verified" if recorded is not None else "not recorded", "results_sha256": actual}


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
