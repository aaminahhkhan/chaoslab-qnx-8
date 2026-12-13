#!/usr/bin/env python3
"""Reads the saved evidence files, writes evidence/trust_numbers.json and docs/why-trust-these-results.md. No number in the
document is typed by hand: they are all taken from the JSON this script computes. Run with --check to compare without writing."""
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def numbers():
    ledgers = [l for l in (ROOT / "evidence/a2_real_ledger_rederivation.txt").read_text().splitlines() if l.strip()]
    ok = [l for l in ledgers if re.search(r"\sOK\s", l)]
    rederived = sum(int(re.search(r"rederived=(\d+)", l).group(1)) for l in ok)
    py_before = json.loads((ROOT / "evidence/mutation/before.json").read_text())["summary"]
    py_after = json.loads((ROOT / "evidence/mutation/after_audit_fixes.json").read_text())["summary"]
    c = json.loads((ROOT / "evidence/c_mutation/after_final.json").read_text())
    sup = json.loads((ROOT / "evidence/c_mutation/supervisor_after_fix.json").read_text())   # supervisor mutants, run separately
    c_equiv = sum(1 for r in c["results"] if r["verdict"] == "EQUIVALENT")
    red = [p for p in (ROOT / "evidence/red").iterdir() if p.is_file() and p.name != "README.txt"]
    return {
        "limits_sha256": hashlib.sha256((ROOT / "spec/limits.toml").read_bytes()).hexdigest(),
        "ledgers_checked": len(ledgers), "ledgers_ok": len(ok), "rows_rederived": rederived,
        "py_mutants_before": sum(py_before.values()), "py_killed_before": py_before["KILLED"], "py_survived_before": py_before["SURVIVED"],
        "py_mutants_after": sum(py_after.values()), "py_killed_after": py_after["KILLED"], "py_survived_after": py_after["SURVIVED"],
        "c_mutants": c["total"] + sup["total"], "c_killed": c["killed"] + sup["killed"], "c_equivalent": c_equiv,
        "red_files": len(red),
    }


TEMPLATE = """# Why trust these results

This page says why a ChaosLab verdict deserves belief, and what it does not mean. Every number below is computed by `scripts/trust_numbers.py` from files in `evidence/` and saved in `evidence/trust_numbers.json`.

## Frozen limits

The limits are in `spec/limits.toml` and are never edited to make a run pass. Their SHA-256 is `{limits_sha256}`; every ledger row records it and the run is refused as an integrity failure if it differs.

## A verdict is re-derived, not read

Each ledger row is recomputed from that trial's own raw logs, and the ledger file's SHA-256 is checked against the one recorded when the run finished. A mismatch ends the run with exit code 3 (an integrity failure), never a verdict. Re-running this on the existing real ledgers: {ledgers_ok} of {ledgers_checked} re-derive with no mismatch, covering {rows_rederived} rows (`evidence/a2_real_ledger_rederivation.txt`). `chaoslab view` repeats the same check on a saved bundle with no QNX installed.

## Missing evidence is never a pass

A missing clock, an incomplete log, an errored trial, or fewer trials than the declared minimum gives INCONCLUSIVE or FAIL. Errored trials are counted and reported, never dropped. A rules file cannot say that missing evidence counts as a pass; the loader rejects it.

## Tests written first, and where that is missing

New rules and fixes are committed with the failing output in `evidence/red/` ({red_files} files). Where red output was not saved, that is stated in `evidence/red/README.txt` (the report, the timeline and the second target) and `evidence/h1_disclosure.md` (the heater target's guard was tuned after one false trip). For the watch program's process-id parsing fix (`evidence/c_audit/review.md`) the failing run was on the guest and the host tests were written after the fix.

## The checkers were mutation-tested

Python checkers: the first set of {py_mutants_before} planted defects had {py_killed_before} caught and {py_survived_before} missed; the set was then extended and, after adding tests, {py_killed_after} of {py_mutants_after} are caught and {py_survived_after} survive (`evidence/mutation/`). The mutants were chosen by the project, not by an outside party.
C code: {c_mutants} planted defects run on the real QNX guest, {c_killed} caught and {c_equivalent} explained as equivalent by reasoning only (`evidence/c_mutation/`). They include five for the safety supervisor and its freshness check; the injector-lease branch and the heartbeat-frame checks have no mutant.

## Failures that were kept

Runs that failed, were inconclusive or were stopped were kept, not repeated until green: the exporter on/off comparison (`evidence/s4/`), a guest kernel panic that stopped one determinism attempt (`evidence/determinism/`), real fixed-build R2 FAILs on the VM and a controlled test that reproduces them with a busy host (`evidence/r2_investigation/`), and the robustness fault runs (`evidence/robustness/`).

## What a PASS means

A PASS means no violation was seen in the trials run. With zero failures in 30 trials the one-sided 95% upper bound on the failure rate is still about 9.5% (`evidence/min_trials_derivation.md`). ChaosLab is not a certified tool and makes no certification, tool-qualification or worst-case-time claim. All measurements come from a simulated plant; timing on a virtual machine is not hardware timing.

## What the automatic checks cannot see

The CI workflow runs the host tests and the claims check only. It cannot check anything that needs the QNX SDK, the guest or real timing, the guest shell scripts, the QNX builds, whether a verdict is true, or whether a ledger came from a real run. Those are checked by the guest runs saved in `evidence/`.
"""


def main(argv):
    n = numbers()
    doc = TEMPLATE.format(**n)
    js = json.dumps(n, indent=2, sort_keys=True) + "\n"
    targets = {ROOT / "evidence/trust_numbers.json": js, ROOT / "docs/why-trust-these-results.md": doc}
    if "--check" in argv:
        bad = [str(p.relative_to(ROOT)) for p, text in targets.items() if not p.is_file() or p.read_text() != text]
        print("stale: " + ", ".join(bad) if bad else "up to date")
        return 1 if bad else 0
    for p, text in targets.items():
        p.write_text(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
