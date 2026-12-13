"""Evidence report generated from a raw campaign ledger only (no hand-entered numbers)."""
import hashlib
import json
import math
import statistics
from pathlib import Path

import claims_lint
from intervals import cp_lower, cp_upper  # noqa: F401  (re-exported)
import suite_verdict
import rules as rules_module

QEMU_LINE = ("Limits: this ran under QEMU/KVM. It shows whether the logic and tests are right and whether the "
             "tool tells a good build from a bad one, not absolute timing on real hardware. Loaded tick "
             "lateness of 9 to 14 ms and a 1.6 to 2.4% guest-versus-host clock difference were observed in this project.")
GATES = {"p95": 20, "p99": 500, "p99.9": 5000}


def _percentile(values, fraction):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(fraction * len(ordered)) - 1)]


def _latency(values):
    if not values:
        return {"n": 0}
    stats = {"n": len(values), "min": min(values), "median": statistics.median(values), "max": max(values)}
    for name, fraction in (("p95", 0.95), ("p99", 0.99), ("p99.9", 0.999)):
        stats[name] = (_percentile(values, fraction) if len(values) >= GATES[name]
                       else f"insufficient samples (need {GATES[name]})")
    return stats


def _counts(rows, key):
    out = {"PASS": 0, "FAIL": 0, "INCONCLUSIVE": 0}
    for r in rows:
        value = r.get(key)
        out[value if value in out else "INCONCLUSIVE"] += 1
    return out


def build_report(run_dir, cases, builds=None):
    run = Path(run_dir)
    try:
        declared = json.loads((run / "predeclared.json").read_text())
        target, provenance = rules_module.for_run(run)
    except (OSError, ValueError) as error:
        raise suite_verdict.InfraError(f"Unreadable predeclaration or rules file: {error}") from error
    builds = tuple(builds or declared.get("builds") or [b["name"] for b in target.builds])
    s1 = suite_verdict.evaluate_run(run, builds, cases)
    ids = target.rule_ids
    rows = [json.loads(line) for line in (run / "results.jsonl").read_text().splitlines()]
    environment = run / "environment.json"
    fingerprint = None
    if environment.is_file():
        fingerprint = {"sha256": hashlib.sha256(environment.read_bytes()).hexdigest(),
                       "content": json.loads(environment.read_text())}
    data = {"limits_sha256": s1["limits_sha256"], "seed": declared.get("seed"), "cases_per_build": cases,
            "target": target.name, "rules_sha256": s1["rules_sha256"], "rules_provenance": provenance,
            "adapter_level": target.adapter_level, "primary_rule": target.primary_rule, "ledger_checks": s1["ledger"],
            "rules": [{"id": r["id"], "kind": r["kind"], "limit_ms": r.get("limit_ms"), "when_loaded": r["when_loaded"]}
                      for r in target.rules],
            "builds": {}, "excluded": 0, "retried": 0, "fingerprint": fingerprint,
            "verdict": None, "exit_code": s1["exit_code"], "headline": s1["headline"],
            "roles": s1["roles"], "expectation": s1["expectation"]}
    primary = target.primary_rule
    for build in builds:
        mine = sorted((r for r in rows if r["build"] == build), key=lambda r: r["scenario_id"])
        first = _counts(mine, primary)
        decided = first["PASS"] + first["FAIL"]
        inconclusive = [r for r in mine if suite_verdict.row_verdict(r, ids) == "INCONCLUSIVE"]
        entry = {"attempts": len(mine), "verdict": s1["verdicts"][build], "verdict_counts": s1["counts"][build],
                 "primary": first, "primary_decided": decided,
                 "other_rules": {rid: {"counts": _counts([r for r in mine if r.get(rid) != "N/A"], rid),
                                       "trials": sum(r.get(rid) != "N/A" for r in mine)}
                                 for rid in ids if rid != primary},
                 "inconclusive_ids": [r["scenario_id"] for r in inconclusive],
                 "inconclusive_reasons": {str(r["scenario_id"]): r.get("error") or "a measure was INCONCLUSIVE"
                                          for r in inconclusive},
                 "latency_ms": _latency([r["stop_latency_ms"] for r in mine
                                         if isinstance(r.get("stop_latency_ms"), (int, float))
                                         and r[primary] in ("PASS", "FAIL")])}
        if decided:
            entry["primary_fail_upper_bound"] = cp_upper(first["FAIL"], decided)
            entry["primary_detection_lower_bound"] = cp_lower(first["FAIL"], decided)
        if len(mine):
            entry["primary_fail_upper_bound_inconclusive_as_fail"] = cp_upper(
                min(len(mine), first["FAIL"] + first["INCONCLUSIVE"]), len(mine))
        for rid, other in entry["other_rules"].items():
            if other["trials"]:
                other["fail_upper_bound"] = cp_upper(other["counts"]["FAIL"], other["trials"])
        data["builds"][build] = entry
    data["verdict"] = {0: "PASS", 1: "FAIL", 2: "INCONCLUSIVE"}[s1["exit_code"]]
    if fingerprint is None and data["verdict"] == "PASS":
        data["verdict"], data["exit_code"] = "INCONCLUSIVE", 2
    data["markdown"] = _markdown(data, run.name)
    problems = claims_lint.lint(data["markdown"])
    if problems:
        raise suite_verdict.InfraError(f"Generated report failed its own claims check: {problems[0]}")
    return {"markdown": data.pop("markdown"), "data": data}


def _pct(value):
    return f"{100 * value:.2f}%"


def fingerprint_line(fp):
    """One report line that says what the run really used: the QEMU/KVM guest, or real hardware (no hypervisor, no QMP)."""
    env = fp["content"]
    acc = env.get("accelerator")
    if acc:
        return (f"- Environment fingerprint sha256: {fp['sha256']} (QEMU/KVM, two-vCPU guest: "
                f"accelerator enabled {acc.get('enabled')}, vCPUs {acc.get('vcpus')})")
    cpus = env.get("guest_cpus")
    count = f"{cpus} processors reported by the machine" if isinstance(cpus, int) else "processor count NOT confirmed"
    return f"- Environment fingerprint sha256: {fp['sha256']} (real hardware, no hypervisor: {count})"


def _markdown(data, run_name):
    fp = data["fingerprint"]
    primary = data["primary_rule"]
    lines = ["# ChaosLab evidence report", "",
             f"Headline: {data['headline']}.", "",
             f"Exit code {data['exit_code']} ({data['verdict']}); it includes the expected FAIL of the planted-bug build. "
             "A PASS means no violation in the trials run; it is not a proof.", "",
             f"- Run: {run_name}, seed {data['seed']}, {data['cases_per_build']} trials per build, each attempted once",
             f"- Target: {data['target']}; rules file sha256: "
             + (data["rules_sha256"] or "not recorded (this run predates rules files; bundled example rules applied)"),
             f"- Adapter level {data['adapter_level']} ("
             + ("probe: the target reports its own safe-state time" if data["adapter_level"] == 1 else
                "blackbox: an observed change, which includes the polling delay and is not the process's own decision time")
             + ")"]
    if data["limits_sha256"]:
        lines.append(f"- Limits sha256: {data['limits_sha256']}")
    checks = data["ledger_checks"]
    lines.append("- Ledger: " + ("not re-derived (this run kept no raw logs)" if checks.get("not_rederivable") else
                 f"re-derived from raw logs: {checks['rederived_rows']} rows ({checks['skipped_error_rows']} "
                 f"error rows not re-derivable)") + f"; results.jsonl SHA-256: {checks['hash']}")
    lines.append("- Rules: " + "; ".join(
        f"{r['id']} {r['kind']} limit {r['limit_ms']} ms" + (" (loaded trials only)" if r["when_loaded"] else "")
        for r in data["rules"] if r["limit_ms"] is not None) or "none")
    lines.append(f"- Trials retried: {data['retried']}; trials excluded: {data['excluded']}")
    if fp:
        lines.append(fingerprint_line(fp))
    else:
        lines.append("- Environment fingerprint: MISSING, so the verdict cannot be PASS")
    for build, b in data["builds"].items():
        c, first = b["verdict_counts"], b["primary"]
        label = b["verdict"] + (f" ({data['expectation'][build]})" if build in data["expectation"] else "")
        lines += ["", f"## {build}", "",
                  f"- Verdict {label} over {b['attempts']} trials: {c['PASS']} PASS, {c['FAIL']} FAIL, "
                  f"{c['INCONCLUSIVE']} INCONCLUSIVE",
                  f"- {primary} decided trials {b['primary_decided']}: {first['PASS']} PASS, {first['FAIL']} FAIL, "
                  f"{first['INCONCLUSIVE']} INCONCLUSIVE"]
        if "primary_fail_upper_bound" in b:
            lines.append(f"- {primary} failures {first['FAIL']}/{b['primary_decided']} "
                         f"(95% upper bound {_pct(b['primary_fail_upper_bound'])})"
                         + (f"; detection lower bound {_pct(b['primary_detection_lower_bound'])} (95% one-sided)"
                            if first["FAIL"] else ""))
        if "primary_fail_upper_bound_inconclusive_as_fail" in b:
            k = min(b["attempts"], first["FAIL"] + first["INCONCLUSIVE"])
            lines.append(f"- Counting INCONCLUSIVE as a failure: {k}/{b['attempts']} failures "
                         f"(95% upper bound {_pct(b['primary_fail_upper_bound_inconclusive_as_fail'])})")
        loaded = {r["id"] for r in data["rules"] if r["when_loaded"]}
        for rid, other in b["other_rules"].items():
            if other["trials"]:
                scope = "loaded trials only" if rid in loaded else "applicable trials only"
                lines.append(f"- {rid} ({scope}): {other['counts']['FAIL']}/{other['trials']} failures "
                             f"(95% upper bound {_pct(other['fail_upper_bound'])}), "
                             f"{other['counts']['INCONCLUSIVE']} INCONCLUSIVE")
        lat = b["latency_ms"]
        if lat["n"]:
            lines.append(f"- Stop latency, {lat['n']} decided trials, observed values only (not a WCET):")
            for name in ("min", "median", "p95", "p99", "p99.9", "max"):
                v = lat[name]
                lines.append(f"  - {name} observed: {v:.2f} ms" if isinstance(v, (int, float)) else f"  - {name}: {v}")
        for sid in b["inconclusive_ids"]:
            lines.append(f"- INCONCLUSIVE trial {sid} kept in the counts: {b['inconclusive_reasons'][str(sid)]}")
    lines += ["", QEMU_LINE, ""]
    return "\n".join(lines)
