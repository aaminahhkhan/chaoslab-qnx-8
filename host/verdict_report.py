"""Generate a plain-language verdict report from audited campaign and accuracy inputs."""

import argparse
import csv
import hashlib
import json
from math import isfinite
from pathlib import Path
import re

from accuracy_stats import quantile_ci, zero_failure_upper

from limits import LIMITS_SHA256, R1_MS, R2_MS

RULES = {"R1": ("stop_latency_ms", R1_MS), "R2": ("max_tick_late_ms", R2_MS)}
OVERCLAIM = re.compile(r"\b(?:proven|guaranteed|always)\b", re.IGNORECASE)
MEASURED = re.compile(r"\d(?:\.\d+)?\s*(?:ms|µs|ns|%)\b|\d(?:\.\d+)?\s*%", re.IGNORECASE)
ANNOTATED = re.compile(r"(?:\bCI\b|confidence|uncertainty|fixed rule limit|clock bracket|"
                       r"observed range|model interval|measurement resolution|sampling probability)", re.IGNORECASE)


def lint(text):
    problems = []
    for number, line in enumerate(text.splitlines(), start=1):
        if OVERCLAIM.search(line):
            problems.append(f"line {number}: unsupported certainty word")
        if MEASURED.search(line) and not ANNOTATED.search(line):
            problems.append(f"line {number}: timing or probability claim lacks its uncertainty")
    return problems


def assess(rows, rule, manifest, calibration, campaign_digest):
    field, limit = RULES[rule]
    eligible = [row for row in rows
                if rule == "R1" or row.get("load") not in (None, "none") or row[rule] != "N/A"]
    valid = [row for row in eligible if row[rule] in {"PASS", "FAIL"}]
    failures = sum(row[rule] == "FAIL" for row in valid)
    values = [float(row[field]) for row in valid if row.get(field)]
    if any(not isfinite(value) or value < 0 for value in values):
        raise ValueError(f"{rule} has a nonfinite or negative latency")
    if any(row.get(field) and (float(row[field]) <= limit) != (row[rule] == "PASS")
           for row in valid):
        raise ValueError(f"{rule} verdict conflicts with its measurement")
    entries = calibration.get("validated_rules", {})
    entry = entries.get(rule, {}) if isinstance(entries, dict) else {}
    allowance = entry.get("error_bound_ms")
    matched = (calibration.get("schema") == "chaoslab-d1-v1" and
               calibration.get("status") == "matched" and
               campaign_digest is not None and
               calibration.get("campaign_sha256") == campaign_digest and
               isinstance(allowance, (float, int)) and
               not isinstance(allowance, bool) and isfinite(allowance) and allowance >= 0)
    stats = ({label: quantile_ci(values, p) for label, p in
              (("median", 0.5), ("p95", 0.95), ("p99", 0.99))} if len(values) > 1 else {})
    complete = (manifest.get("requested_trials") == len(rows) and len(eligible) == len(valid)
                and len(values) == len(valid)
                and len({row["scenario_id"] for row in rows}) == len(rows))
    reasons = []
    if not complete:
        reasons.append("campaign or measurement evidence is incomplete")
    if not stats or not stats["median"]["tail_sample_supported"]:
        reasons.append("sample is too small for the central confidence claim")
    if not matched:
        reasons.append("matched rule-specific calibration is missing")
    elif values and max(values) + allowance > limit:
        reasons.append("some measurements are too close to the limit given calibration uncertainty")
    verdict = "VIOLATIONS OBSERVED" if failures else ("WITHHELD" if reasons else "PASS")
    return {"verdict": verdict, "valid": len(valid), "eligible": len(eligible),
            "failures": failures, "reasons": reasons, "stats": stats,
            "zero_upper": zero_failure_upper(len(valid)) if valid and not failures else None}


def build_report(rows, manifest, calibration, digest, clock, environment=None):
    output = ["# ChaosLab measurement report", "",
              "Trial counts are exact. Limits are configured targets. Timing uses the QNX monotonic clock.",
              f"Limits SHA-256 {LIMITS_SHA256}.", ""]
    for rule in RULES:
        result = assess(rows, rule, manifest, calibration, digest)
        output.extend([f"## {rule} · {result['verdict']}",
                       f"Valid trials {result['valid']} of {result['eligible']}. "
                       f"Observed violations {result['failures']}."])
        if result["reasons"]:
            output.append("Evidence gaps: " + "; ".join(result["reasons"]) + ".")
        if result["zero_upper"] is not None:
            output.append(f"No violation in {result['valid']} valid runs. Conditional one-sided 95% "
                          f"Clopper–Pearson upper confidence bound {100 * result['zero_upper']:.2f}%. "
                          "This probability bound requires independent trials from a specified population. "
                          "A deterministic grid does not establish that population.")
        for measure, item in result["stats"].items():
            if not item["tail_sample_supported"]:
                output.append(f"{measure} claim withheld. Need at least {item['tail_minimum_n']} "
                              "independent observations for a 95% sampling probability of exceeding that quantile at least once.")
                continue
            lo, hi = item["ci95"]
            output.append(f"{measure} {item['estimate']:.3f} ms, 95% bootstrap CI [{lo:.3f}, {hi:.3f}] ms "
                          f"across {item['n']} trial rows. CI is conditional on exchangeability and excludes "
                          "absolute calibration uncertainty.")
        output.append("")
    output.extend(["## Other evidence", "R3 and R4 are outside this matrix. Separate validated evidence is required.",
                   f"D1 calibration status: {calibration.get('status', 'missing')}. No bias correction was applied."])
    checks = calibration.get("delays_ms", {})
    if checks:
        output.append(f"D1 reference observations: {sum(item['n'] for item in checks.values())}. "
                      "The calibration artifact holds per-delay uncertainty and observed ranges.")
    comparison = calibration.get("nominal_comparison")
    if comparison:
        cells = comparison["cells_ms"]
        within = sum(cell["within_tolerance"] for cell in cells.values())
        output.append(f"Nominal loaded D1 comparison ({calibration.get('load_profile', 'unknown')}): "
                      f"{within} of {len(cells)} delay settings within the predeclared quiet reference allowance.")
    for index, model in enumerate(clock, start=1):
        if model.get("rate_ci95") is not None:
            lo, hi = model["rate_ci95"]
            output.append(f"Clock fit {index}: WSL/guest rate {model['host_per_guest_rate']:.6f}, "
                          f"95% block-bootstrap CI [{lo:.6f}, {hi:.6f}], conditional on affine fit. "
                          f"Missed brackets {model['brackets_missed']} of {model['n']}. "
                          f"Alignment status: {model.get('alignment_status', 'unverified')}.")
    output.extend(["The two clock domains were not mixed for rule scoring.",
                   f"Environment snapshot: {environment} (collected separately unless recorded in the campaign)."
                   if environment else "Environment fingerprint pending.",
                   "Mutation evidence pending.", "",
                   "## Limits", "Results refer to this QNX guest and workload. Hardware timing and the cause "
                   "of the previously observed joint scheduling gap remain unverified."])
    text = "\n".join(output) + "\n"
    errors = lint(text)
    if errors:
        raise ValueError("\n".join(errors))
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("--calibration", type=Path)
    parser.add_argument("--clock", type=Path)
    parser.add_argument("--environment", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    manifest_path = args.results.with_name("campaign.json")
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    digest = hashlib.sha256(manifest_path.read_bytes()).hexdigest() if manifest_path.exists() else None
    calibration = json.loads(args.calibration.read_text()) if args.calibration else {}
    clock = json.loads(args.clock.read_text()) if args.clock else []
    with args.results.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    if args.environment and not args.environment.is_file():
        parser.error("environment fingerprint file does not exist")
    report = build_report(rows, manifest, calibration, digest, clock, args.environment)
    with args.out.open("x") as stream:
        stream.write(report)


if __name__ == "__main__":
    main()
