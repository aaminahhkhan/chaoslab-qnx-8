"""chaoslab run --suite safety --seed N --out DIR

Starts the guest checks (supervised campaign), writes the per-build verdicts and exits:
  0 every selected build PASS      1 any FAIL      2 any INCONCLUSIVE (and no FAIL)
  3 infrastructure error (guest unavailable, incomplete or unreadable ledger, bad arguments)
A PASS means no violation in the trials run. It is not a proof."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import evidence_report
import suite_verdict
from matrix import scenarios
from limits import LIMITS_SHA256, ROOT

BUILDS = {"both": ("motor_buggy", "motor_fixed"), "buggy": ("motor_buggy",), "fixed": ("motor_fixed",)}


def _find_run(out):
    runs = [p for p in out.iterdir() if (p / "predeclared.json").is_file()]
    if len(runs) != 1:
        raise suite_verdict.InfraError(f"Expected exactly one campaign run under {out}, found {len(runs)}")
    return runs[0]


def _report(args):
    try:
        report = evidence_report.build_report(args.run, args.cases)
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "report.md").write_text(report["markdown"])
        (args.out / "report.json").write_text(json.dumps(report["data"], indent=2, sort_keys=True) + "\n")
    except (suite_verdict.InfraError, OSError, ValueError, KeyError) as error:
        print("INFRASTRUCTURE ERROR:", error)
        return 3
    print("report written:", args.out / "report.md", "verdict", report["data"]["verdict"])
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="chaoslab", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("--suite", required=True)
    run.add_argument("--seed", type=int, required=True)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--cases", type=int, default=20, help="trials per build (default 20)")
    run.add_argument("--build", choices=sorted(BUILDS), default="both")
    report = sub.add_parser("report", help="write report.md and report.json from a campaign directory")
    report.add_argument("--run", type=Path, required=True)
    report.add_argument("--cases", type=int, required=True)
    report.add_argument("--out", type=Path, required=True)
    run.add_argument("--evaluate-only", type=Path, help="evaluate an existing campaign directory")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 3 if stop.code else 0
    if args.command == "report":
        return _report(args)
    builds = BUILDS[args.build]
    try:
        if args.suite != "safety" or args.cases < 1:
            raise suite_verdict.InfraError(f"Unknown suite {args.suite!r} or bad --cases")
        args.out.mkdir(parents=True, exist_ok=True)
        if args.evaluate_only:
            run_dir = args.evaluate_only
        else:
            if any(args.out.iterdir()):
                raise suite_verdict.InfraError("--out must be empty")
            env = dict(os.environ, CHAOSLAB_RESULTS=str(args.out.resolve()))
            subprocess.run(["bash", str(ROOT / "scripts/run_supervised_campaign.sh"), "--seed", str(args.seed),
                            "--cases", str(args.cases), "--builds", args.build], env=env, cwd=ROOT, check=False)
            run_dir = _find_run(args.out)
        result = suite_verdict.evaluate_run(run_dir, builds, args.cases)
    except (suite_verdict.InfraError, OSError) as error:
        result = {"verdicts": {}, "counts": {}, "exit_code": 3, "error": str(error),
                  "limits_sha256": LIMITS_SHA256}
    result.update(suite=args.suite, seed=args.seed, cases=args.cases, builds=list(builds),
                  seed_changes_scenarios=scenarios(max(args.cases, 1), args.seed) !=
                  scenarios(max(args.cases, 1), args.seed + 1))
    try:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "suite-verdict.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    except OSError as error:
        print("cannot write verdict:", error, file=sys.stderr)
        return 3
    if not result.get("error"):
        report = evidence_report.build_report(run_dir, args.cases, builds)
        (args.out / "report.md").write_text(report["markdown"])
        (args.out / "report.json").write_text(json.dumps(report["data"], indent=2, sort_keys=True) + "\n")
        if report["data"]["exit_code"] != result["exit_code"]:
            result["exit_code"] = report["data"]["exit_code"]
            (args.out / "suite-verdict.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    for build, verdict in result["verdicts"].items():
        c = result["counts"][build]
        tag = result.get("expectation", {}).get(build)
        print(f"{build:12} {verdict:12}{' (' + tag + ')' if tag else ''} PASS={c['PASS']} FAIL={c['FAIL']} INCONCLUSIVE={c['INCONCLUSIVE']}")
    if result.get("headline"):
        print("headline:", result["headline"])
    if result.get("error"):
        print("INFRASTRUCTURE ERROR:", result["error"])
    if not result["seed_changes_scenarios"]:
        print("note: with this few trials every scenario comes from the fixed grid, so --seed does not change them")
    print(f"exit code {result['exit_code']}  (limits sha256 {LIMITS_SHA256[:12]}…)")
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
