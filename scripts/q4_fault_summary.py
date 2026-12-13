#!/usr/bin/env python3
"""Judge one Q4 fault run from files only. Usage: q4_fault_summary.py OUT_FOLDER FAULT CHAOSLAB_EXIT.
Checked, each by exact fields:
  - every complete ledger line is valid JSON, and the ledger still starts with the bytes it had when the fault hit;
  - the exit code of `chaoslab run` is not 0;
  - suite-verdict.json: an error verdict has exit_code 3 and no counts; otherwise the per-build counts add up to the ledger rows
    (no trial dropped), every errored row is counted INCONCLUSIVE, and a build with an errored row is never PASS.
A PASS on a build with no errored row is legitimate (the fault may have hit the other build). Exit 0 if all hold, else 1."""
import json
from pathlib import Path
import sys


def judge(out, fault, exit_code):
    problems, facts = [], {"fault": fault, "chaoslab_exit": exit_code}
    rows, builds_with_errors = [], set()
    ledgers = sorted(out.glob("**/results.jsonl"))
    if not ledgers:
        facts["ledger"] = "none written"
    else:
        data = ledgers[0].read_bytes()
        *complete, tail = data.split(b"\n")
        bad = 0
        for line in complete:
            try:
                rows.append(json.loads(line))
            except ValueError:
                bad += 1
        facts.update(ledger_rows=len(rows), ledger_invalid_lines=bad, ledger_unterminated_tail_bytes=len(tail))
        if bad:
            problems.append("a complete ledger line is not valid JSON")
        before = out.parent / "ledger_at_fault.jsonl"
        if before.is_file():
            prefix = before.read_bytes()
            facts["prefix_bytes"] = len(prefix)
            if not data.startswith(prefix):
                problems.append("the ledger prefix written before the fault changed")
        errored = [r for r in rows if isinstance(r, dict) and r.get("error")]
        builds_with_errors = {r.get("build") for r in errored}
        facts["error_rows"] = len(errored)
    verdict_files = sorted(out.glob("**/suite-verdict.json"))
    facts["suite_verdict_present"] = bool(verdict_files)
    if verdict_files:
        verdict = json.loads(verdict_files[0].read_text())
        counts, verdicts = verdict.get("counts", {}), verdict.get("verdicts", {})
        facts["verdict_error"] = verdict.get("error")
        if verdict.get("error"):
            if verdict.get("exit_code") != 3 or counts or verdicts:
                problems.append("an infrastructure error verdict must have exit code 3 and no counts or verdicts")
        else:
            total = sum(sum(c.values()) for c in counts.values())
            inconclusive = sum(c.get("INCONCLUSIVE", 0) for c in counts.values())
            facts.update(verdict_trials=total, inconclusive_trials=inconclusive)
            if total != facts.get("ledger_rows"):
                problems.append("the verdict counts do not add up to the ledger rows (a trial was dropped)")
            if inconclusive < facts.get("error_rows", 0):
                problems.append("an errored trial was not counted as INCONCLUSIVE in the verdict")
            for build in builds_with_errors:
                if verdicts.get(build) == "PASS":
                    problems.append(f"build {build} has an errored trial but its verdict is PASS")
    if exit_code == 0:
        problems.append("exit code 0 after an infrastructure fault")
    facts["completion_written"] = bool(list(out.glob("**/completion.json")))
    return facts, sorted(set(problems))


def main(argv):
    facts, problems = judge(Path(argv[1]), argv[2], int(argv[3]))
    print(json.dumps(facts, sort_keys=True))
    for p in problems:
        print("VIOLATION:", p)
    print("FAULT_RUN_OK" if not problems else "FAULT_RUN_VIOLATION")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
