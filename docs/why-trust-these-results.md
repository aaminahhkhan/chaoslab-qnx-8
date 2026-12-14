# Why trust these results

This page says why a ChaosLab verdict deserves belief, and what it does not mean. Every number below is computed by `scripts/trust_numbers.py` from files in `evidence/` and saved in `evidence/trust_numbers.json`.

## Frozen limits

The limits are in `spec/limits.toml` and are never edited to make a run pass. Their SHA-256 is `8d45ec702e3c93fefe7153cf699c7ddfc54fc55ad206eff2ef6e5fe72603d0ec`; every ledger row records it and the run is refused as an integrity failure if it differs.

## A verdict is re-derived, not read

Each ledger row is recomputed from that trial's own raw logs, and the ledger file's SHA-256 is checked against the one recorded when the run finished. A mismatch ends the run with exit code 3 (an integrity failure), never a verdict. Re-running this on the existing real ledgers: 15 of 15 re-derive with no mismatch, covering 1010 rows (`evidence/a2_real_ledger_rederivation.txt`). `chaoslab view` repeats the same check on a saved bundle with no QNX installed.

## Missing evidence is never a pass

A missing clock, an incomplete log, an errored trial, or fewer trials than the declared minimum gives INCONCLUSIVE or FAIL. Errored trials are counted and reported, never dropped. A rules file cannot say that missing evidence counts as a pass; the loader rejects it.

## Tests written first, and where that is missing

New rules and fixes are committed with the failing output in `evidence/red/` (87 files). Where red output was not saved, that is stated in `evidence/red/README.txt` (the report, the timeline and the second target) and `evidence/h1_disclosure.md` (the heater target's guard was tuned after one false trip). For the watch program's process-id parsing fix (`evidence/c_audit/review.md`) the failing run was on the guest and the host tests were written after the fix.

## The checkers were mutation-tested

Python checkers: the first set of 34 planted defects had 20 caught and 14 missed; the set was then extended and, after adding tests, 42 of 42 are caught and 0 survive (`evidence/mutation/`). The mutants were chosen by the project, not by an outside party.
C code: 21 planted defects run on the real QNX guest, 19 caught and 2 explained as equivalent by reasoning only (`evidence/c_mutation/`). They include five for the safety supervisor and its freshness check; the injector-lease branch and the heartbeat-frame checks have no mutant.

## Failures that were kept

Runs that failed, were inconclusive or were stopped were kept, not repeated until green: the exporter on/off comparison (`evidence/s4/`), a guest kernel panic that stopped one determinism attempt (`evidence/determinism/`), real fixed-build R2 FAILs on the VM and a controlled test that reproduces them with a busy host (`evidence/r2_investigation/`), and the robustness fault runs (`evidence/robustness/`).

## What a PASS means

A PASS means no violation was seen in the trials run. With zero failures in 30 trials the one-sided 95% upper bound on the failure rate is still about 9.5% (`evidence/min_trials_derivation.md`). ChaosLab is not a certified tool and makes no certification, tool-qualification or worst-case-time claim. All measurements come from a simulated plant; timing on a virtual machine is not hardware timing.

## What the automatic checks cannot see

The CI workflow runs the host tests and the claims check only. It cannot check anything that needs the QNX SDK, the guest or real timing, the guest shell scripts, the QNX builds, whether a verdict is true, or whether a ledger came from a real run. Those are checked by the guest runs saved in `evidence/`.
