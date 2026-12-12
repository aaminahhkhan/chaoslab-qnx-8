"""Evidence report generated from a raw campaign ledger only (no hand-entered numbers)."""
import hashlib
import json
import math
import statistics
from pathlib import Path

import claims_lint
from intervals import cp_lower, cp_upper  # noqa: F401  (re-exported)
import suite_verdict
from limits import LIMITS_SHA256, R1_MS, R2_MS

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
    except (OSError, ValueError) as error:
        raise suite_verdict.InfraError(f"Unreadable predeclaration: {error}") from error
    builds = tuple(builds or declared.get("builds") or ("motor_buggy", "motor_fixed"))
    s1 = suite_verdict.evaluate_run(run, builds, cases)
    rows = [json.loads(line) for line in (run / "results.jsonl").read_text().splitlines()]
    environment = run / "environment.json"
    fingerprint = None
    if environment.is_file():
        fingerprint = {"sha256": hashlib.sha256(environment.read_bytes()).hexdigest(),
                       "content": json.loads(environment.read_text())}
    data = {"limits_sha256": LIMITS_SHA256, "seed": declared.get("seed"), "cases_per_build": cases,
            "builds": {}, "excluded": 0, "retried": 0, "fingerprint": fingerprint,
            "verdict": None, "exit_code": s1["exit_code"], "headline": s1["headline"],
            "roles": s1["roles"], "expectation": s1["expectation"]}
    for build in builds:
        mine = sorted((r for r in rows if r["build"] == build), key=lambda r: r["scenario_id"])
        r1 = _counts(mine, "R1")
        decided = r1["PASS"] + r1["FAIL"]
        loaded = [r for r in mine if r.get("R2") != "N/A"]
        entry = {"attempts": len(mine), "verdict": s1["verdicts"][build], "verdict_counts": s1["counts"][build],
                 "r1": r1, "r2": _counts(loaded, "R2"), "r2_loaded_trials": len(loaded),
                 "inconclusive_ids": [r["scenario_id"] for r in mine if suite_verdict.row_verdict(r) == "INCONCLUSIVE"],
                 "inconclusive_reasons": {str(r["scenario_id"]): r.get("error") or "a measure was INCONCLUSIVE"
                                          for r in mine if suite_verdict.row_verdict(r) == "INCONCLUSIVE"},
                 "r1_decided": decided,
                 "latency_ms": _latency([r["stop_latency_ms"] for r in mine
                                         if isinstance(r.get("stop_latency_ms"), (int, float)) and r["R1"] in ("PASS", "FAIL")])}
        if decided:
            entry["r1_fail_upper_bound"] = cp_upper(r1["FAIL"], decided)
            entry["r1_detection_lower_bound"] = cp_lower(r1["FAIL"], decided)
        if len(mine):
            entry["r1_fail_upper_bound_inconclusive_as_fail"] = cp_upper(min(len(mine), r1["FAIL"] + r1["INCONCLUSIVE"]), len(mine))
        if loaded:
            entry["r2_fail_upper_bound"] = cp_upper(entry["r2"]["FAIL"], len(loaded))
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


def _markdown(data, run_name):
    fp = data["fingerprint"]
    lines = ["# ChaosLab evidence report", "",
             f"Headline: {data['headline']}.", "",
             f"Exit code {data['exit_code']} ({data['verdict']}); it includes the expected FAIL of the planted-bug build. "
             "A PASS means no violation in the trials run; it is not a proof.", "",
             f"- Run: {run_name}, seed {data['seed']}, {data['cases_per_build']} trials per build, each attempted once",
             f"- Limits sha256: {data['limits_sha256']}",
             f"- Rules: R1 limit {R1_MS} ms (motor stop after fault), R2 limit {R2_MS} ms (watchdog wake)",
             f"- Trials retried: {data['retried']}; trials excluded: {data['excluded']}"]
    if fp:
        env = fp["content"]
        acc = env.get("accelerator", {})
        lines.append(f"- Environment fingerprint sha256: {fp['sha256']} (QEMU/KVM, two-vCPU guest: "
                     f"accelerator enabled {acc.get('enabled')}, vCPUs {acc.get('vcpus')})")
    else:
        lines.append("- Environment fingerprint: MISSING, so the verdict cannot be PASS")
    for build, b in data["builds"].items():
        c, r1 = b["verdict_counts"], b["r1"]
        label = b["verdict"] + (f" ({data['expectation'][build]})" if build in data["expectation"] else "")
        lines += ["", f"## {build}", "",
                  f"- Verdict {label} over {b['attempts']} trials: {c['PASS']} PASS, {c['FAIL']} FAIL, "
                  f"{c['INCONCLUSIVE']} INCONCLUSIVE",
                  f"- R1 decided trials {b['r1_decided']}: {r1['PASS']} PASS, {r1['FAIL']} FAIL, "
                  f"{r1['INCONCLUSIVE']} INCONCLUSIVE"]
        if "r1_fail_upper_bound" in b:
            lines.append(f"- R1 failures {r1['FAIL']}/{b['r1_decided']} (95% upper bound {_pct(b['r1_fail_upper_bound'])})"
                         + (f"; detection lower bound {_pct(b['r1_detection_lower_bound'])} (95% one-sided)" if r1["FAIL"] else ""))
        if "r1_fail_upper_bound_inconclusive_as_fail" in b:
            k = min(b["attempts"], r1["FAIL"] + r1["INCONCLUSIVE"])
            lines.append(f"- Counting INCONCLUSIVE as a failure: {k}/{b['attempts']} failures "
                         f"(95% upper bound {_pct(b['r1_fail_upper_bound_inconclusive_as_fail'])})")
        if b["r2_loaded_trials"]:
            lines.append(f"- R2 (loaded trials only): {b['r2']['FAIL']}/{b['r2_loaded_trials']} failures "
                         f"(95% upper bound {_pct(b['r2_fail_upper_bound'])}), {b['r2']['INCONCLUSIVE']} INCONCLUSIVE")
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
