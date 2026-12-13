#!/usr/bin/env python3
"""Mutation check: break a copy of the repo in known ways and require the host suite to notice each one.

Usage: scripts/mutation_check.py [--out FILE.json]. Never touches the working tree: every mutant is applied to a
fresh copy. A mutant that leaves the suite green SURVIVED (a missing test) unless it is listed as equivalent with a
written reason in EQUIVALENT. Exit code 0 only if the unmodified copy passes and no mutant survives."""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# (id, file, old text (must occur exactly once), new text, what it breaks)
MUTANTS = [
    ("M01", "host/suite_verdict.py", 'if "FAIL" in values:\n        return "FAIL"\n    if row.get("error")', 'if False:\n        return "FAIL"\n    if row.get("error")', "row FAIL ignored"),
    ("M02", "host/suite_verdict.py", 'if all(v == "N/A" for v in values):', 'if False:', "all-N/A row passes"),
    ("M03", "host/suite_verdict.py", 'if len(rows) < min_trials or', 'if False or', "minimum-trials gate off"),
    ("M04", "host/suite_verdict.py", 'return 1 if "FAIL" in values else 2 if', 'return 0 if "FAIL" in values else 2 if', "FAIL exits 0"),
    ("M05", "host/suite_verdict.py", 'if target.frozen_limits and any(r.get("limits_sha256") != LIMITS_SHA256 for r in rows):', 'if False:', "frozen-limits ledger check off"),
    ("M06", "host/suite_verdict.py", 'if ids_seen != list(range(cases)):', 'if False:', "missing or duplicate trials accepted"),
    ("M07", "host/suite_verdict.py", 'elif hashes != {target.sha256}:', 'elif False:', "rules-hash check off"),
    ("M08", "host/rules.py", 'if fault["id"] not in covered:', 'if False:', "uncovered fault accepted"),
    ("M09", "host/rules.py", 'if "spec_key" not in item:', 'if False:', "spec_key not required under frozen limits"),
    ("M10", "host/rules.py", 'if frozen != item.get("limit_ms"):', 'if False:', "frozen limit mismatch accepted"),
    ("M11", "host/supervised_campaign.py", 'if "expect_cause" in rule and row.get("actuator_cause") != rule["expect_cause"]:', 'if False:', "expected cause ignored in qualified"),
    ("M12", "host/chaoslab_cli.py", '(not args.out.is_dir() or any(args.out.iterdir())):', 'False):', "non-empty --out accepted"),
    ("M20", "host/recorder_dump.py", 'if b["mono_ns"] < a["mono_ns"] or (a["cycles"] and b["cycles"] and b["cycles"] < a["cycles"]):', 'if False:', "clock regression not detected"),
    ("M21", "host/recorder_dump.py", 'if any(b <= a for a, b in zip(seqs, seqs[1:])):', 'if False:', "non-increasing sequence accepted"),
    ("M22", "host/recorder_dump.py", 'if gaps != head["gaps"]:', 'if False:', "unreported gaps accepted"),
    ("M23", "host/recorder_dump.py", 'elif latency["r1"] == "FAIL":', 'elif False:', "latency FAIL via fault clock ignored"),
    ("M24", "host/recorder_dump.py", 'elif latency["r1"] == "INCONCLUSIVE":', 'elif False:', "latency straddle ignored"),
    ("M27", "host/timeline.py", 'sum(r.get(rule) == "PASS" for r in fixed)', 'len(fixed)', "every fixed trial counted as pass"),
    ("M28", "host/timeline.py", 'sum(r.get(rule) == "FAIL" for r in buggy)', 'len(buggy)', "every buggy trial counted as fail"),
    ("M30", "host/adapters.py", '"INCONCLUSIVE" if fault_id in r["faults"] and (copies or not r["when_loaded"]) else "N/A"', '"PASS" if fault_id in r["faults"] and (copies or not r["when_loaded"]) else "N/A"', "initial verdict PASS"),
    ("M31", "host/adapters.py", 'if result["R1"] not in ("PASS", "FAIL") or result["error"]:', 'if False:', "R1 INCONCLUSIVE override off"),
    ("M32", "host/probe.py", None, None, "classify bounds"),
    ("M34", "host/evidence_report.py", 'if problems:', 'if False:', "report self-lint skipped"),
    ("M17", "host/claims_lint.py", 'if _WCET.search(line) and not _NOT.search(line):', 'if False:', "WCET lint off"),
    ("M18", "host/claims_lint.py", 'if _BANNED.search(line):', 'if False:', "overclaiming-word lint off"),
    ("M40", "host/liveview.py", 'over = g["margin_ms"] < 0', 'over = False', "OVER LIMIT never shown"),
    ("M41", "host/liveview.py", '"margin_ms": None if last is None else limit - last', '"margin_ms": None if last is None else limit + last', "margin sign wrong"),
    ("M42", "host/liveview.py", 'index = int(v / (limit * SPAN) * BINS)', 'index = int(v / (limit * SPAN) * BINS) + 1', "histogram bin shifted"),
    ("M43", "host/liveview.py", 'return value if value in ("PASS", "FAIL", "INCONCLUSIVE") else "INCONCLUSIVE"', 'return value', "unknown verdict shown as is"),
    ("M44", "host/liveview.py", 'bad += 1\n            continue', 'continue', "unreadable ledger lines uncounted"),
    ("M45", "host/liveview.py", 'if tail:\n        partial = True', 'if False:\n        partial = True', "partial line not reported"),
    ("M50", "host/recorder_overhead.py", 'if low > threshold_ms:', 'if False:', "overhead FAIL never raised"),
    ("M51", "host/recorder_overhead.py", 'elif high >= threshold_ms:', 'elif False:', "straddling overhead not INCONCLUSIVE"),
    ("M52", "host/recorder_overhead.py", 'elif notes or not comparisons:', 'elif not comparisons:', "notes do not stop a PASS"),
    ("M53", "host/recorder_overhead.py", 'verdict_fail |= fails > 0', 'verdict_fail |= False', "R1 failures in a variant ignored"),
    ("M60", "host/suite_verdict.py", 'if diff:', 'if False:', "ledger row that differs from its raw logs accepted"),
    ("M61", "host/suite_verdict.py", 'if recorded is not None and recorded != actual:', 'if False:', "changed results.jsonl accepted"),
    ("M62", "host/suite_verdict.py", 'if row.get("error"):\n                skipped += 1', 'if True:\n                skipped += 1', "every row skipped from re-derivation"),
    ("M63", "host/recorder_dump.py", 'if not original.get("key_events") and not rerun.get("key_events"):', 'if False:', "empty replay lists match"),
    ("M64", "host/supersede_check.py", 'if passes and short:', 'if False:', "short PASS runs not listed"),
    ("M66", "host/suite_verdict.py", 'if recorded is None and provenance != "legacy":', 'if False:', "missing ledger hash accepted"),
    ("M68", "host/supervised_campaign.py", "        return 130", "        return 0", "interrupt reported as success"),
    ("M65", "host/chaoslab_cli.py", '        return 3\n    try:\n        if args.suite', '        return 0\n    try:\n        if args.suite', "refusal exits 0"),
]
MUTANTS = [m for m in MUTANTS if m[2] is not None]

# Mutants that cannot change observable behaviour, each with the written reason. Empty unless proven.
EQUIVALENT = {}


def copy_repo(dest):
    """Copy what a fresh clone would hold: every tracked file plus new files that are not ignored (never scratch results)."""
    listing = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                             capture_output=True, check=True).stdout.decode().split("\0")
    for name in sorted(set(filter(None, listing))):
        source = ROOT / name
        if not source.is_file() and not source.is_symlink():
            continue                      # removed from the working tree, not yet committed
        target = Path(dest) / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target, follow_symlinks=False)


def run_suite(repo):
    proc = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=repo / "host",
                          capture_output=True, text=True, timeout=600)
    tail = proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else ""
    return proc.returncode, tail


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path)
    parser.add_argument("--only", help="comma-separated mutant ids")
    args = parser.parse_args(argv)
    only = set(args.only.split(",")) if args.only else None
    work = Path(tempfile.mkdtemp(prefix="chaoslab_mut_"))
    results = []
    try:
        copy_repo(work / "base")
        code, tail = run_suite(work / "base")
        if code != 0:
            print("unmodified copy does not pass:", tail)
            return 3
        for mid, rel, old, new, what in MUTANTS:
            if only and mid not in only:
                continue
            repo = work / mid
            copy_repo(repo)
            path = repo / rel
            text = path.read_text()
            count = text.count(old)
            if count != 1:
                results.append(dict(id=mid, file=rel, what=what, status="NOT APPLICABLE", detail=f"pattern found {count} times"))
                shutil.rmtree(repo)
                continue
            path.write_text(text.replace(old, new))
            code, tail = run_suite(repo)
            status = "KILLED" if code != 0 else ("EQUIVALENT" if mid in EQUIVALENT else "SURVIVED")
            results.append(dict(id=mid, file=rel, what=what, status=status, detail=EQUIVALENT.get(mid, tail)))
            shutil.rmtree(repo)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    for r in results:
        print(f"{r['id']:4} {r['status']:14} {r['file']:32} {r['what']}")
    summary = {s: sum(r["status"] == s for r in results) for s in ("KILLED", "SURVIVED", "EQUIVALENT", "NOT APPLICABLE")}
    print(summary)
    if args.out:
        args.out.write_text(json.dumps(dict(mutants=results, summary=summary), indent=1) + "\n")
    return 0 if not summary["SURVIVED"] and not summary["NOT APPLICABLE"] else 1


if __name__ == "__main__":
    sys.exit(main())
