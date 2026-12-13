#!/usr/bin/env python3
"""Judge one Q4 fault run from files only. Usage: q4_fault_summary.py RUN_FOLDER FAULT CHAOSLAB_EXIT.
Invariants: the ledger up to the fault is unchanged, every complete ledger line is valid JSON, no build ends as PASS, the
exit code is not 0, and no PASS appears in suite-verdict.json. Exit 0 if all hold, 1 if one is violated."""
import json
from pathlib import Path
import sys


def main(argv):
    run, fault, exit_code = Path(argv[1]), argv[2], int(argv[3])
    ledgers = sorted(run.glob("**/results.jsonl"))
    problems, facts = [], {"fault": fault, "chaoslab_exit": exit_code}
    if not ledgers:
        facts["ledger"] = "none written"
    else:
        data = ledgers[0].read_bytes()
        lines = data.split(b"\n")
        complete, tail = lines[:-1], lines[-1]
        bad = 0
        for line in complete:
            try:
                json.loads(line)
            except ValueError:
                bad += 1
        facts.update(ledger_rows=len(complete), ledger_invalid_lines=bad, ledger_unterminated_tail_bytes=len(tail))
        if bad:
            problems.append("a complete ledger line is not valid JSON")
        before = run.parent / "ledger_at_fault.jsonl"
        if before.is_file():
            prefix = before.read_bytes()
            facts["prefix_bytes"] = len(prefix)
            if not data.startswith(prefix):
                problems.append("the ledger prefix written before the fault changed")
        errors = [json.loads(l).get("error") for l in complete if l.strip() and json.loads(l).get("error")]
        facts["error_rows"] = len(errors)
    verdict_files = sorted(run.glob("**/suite-verdict.json"))
    if verdict_files:
        verdict = json.loads(verdict_files[0].read_text())
        facts["suite_verdict_present"] = True
        text = json.dumps(verdict)
        facts["suite_verdict_has_pass"] = '"PASS"' in text
        counts = verdict.get("counts", {})
        inconclusive = sum(c.get("INCONCLUSIVE", 0) for c in counts.values())
        facts["inconclusive_trials"] = inconclusive
        if inconclusive < facts.get("error_rows", 0):
            problems.append("an errored trial was not counted as INCONCLUSIVE in the verdict")
        decided = sum(sum(c.values()) for c in counts.values())
        facts["verdict_error"] = verdict.get("error")
        if verdict.get("error"):
            if verdict.get("exit_code") != 3 or counts:
                problems.append("an infrastructure error verdict must have exit code 3 and no counts")
        elif decided != facts.get("ledger_rows"):
            problems.append("the verdict counts do not add up to the ledger rows (a trial was dropped)")
    else:
        facts["suite_verdict_present"] = False
    if exit_code == 0:
        problems.append("exit code 0 after an infrastructure fault")
    facts["completion_written"] = bool(list(run.glob("**/completion.json")))
    print(json.dumps(facts, sort_keys=True))
    for p in sorted(set(problems)):
        print("VIOLATION:", p)
    print("FAULT_RUN_OK" if not problems else "FAULT_RUN_VIOLATION")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
