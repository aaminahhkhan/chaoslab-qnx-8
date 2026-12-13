# Red-team review: the ten weakest claims

Each entry gives the claim, the strongest objection, the evidence for or against it, and what is still open. Written against the repository state at the time; open items name their next action.

### 1. Verdicts come from a real QNX 8.0 target
Objection: the target is a virtual machine; its timing is not hardware timing, and the host can distort it.
Evidence: `evidence/r2_investigation/README.txt` (a busy host alone produces late watchdog ticks), `evidence/hardware/README.txt`.
Open item or fix: the VM limit is stated in the README. Real-hardware campaigns on the HP desktop are not done; until they are, no claim is made about hardware timing.

### 2. The planted bug is caught in every trial
Objection: the bug was planted by the same people who wrote the tool, so catching it shows little about bugs they did not think of.
Evidence: `evidence/usecase/run_output.txt`, `evidence/h1_disclosure.md` (the second target's guard was tuned after one false trip).
Open item or fix: the blind-target test (a bug sealed by someone else, rules file written without seeing it) is not done; its result will be added here as hit, miss or false alarm.

### 3. The fixed build passes
Objection: 30 passes in 30 trials only bounds the failure rate at about 9.5%; it does not show the build is safe.
Evidence: `evidence/min_trials_derivation.md`, `evidence/usecase/run_output.txt`.
Open item or fix: the bound is printed next to every PASS and the README says a PASS means no violation was seen in the trials run. A longer soak run is planned and not done.

### 4. The occasional R2 failure is VM jitter
Objection: a busy-host test shows host load can cause late ticks, not that it caused the earlier failures; guest-internal causes are not ruled out.
Evidence: `evidence/r2_investigation/README.txt`, `evidence/r2_investigation/analysis.txt`.
Open item or fix: earlier runs have no host-load record. The comparison on real hardware is the way to separate the two; not done.

### 5. Every verdict is re-derived from the raw logs
Objection: the re-derivation uses the same code as the run, so a bug shared by both would not be seen.
Evidence: `evidence/a2_real_ledger_rederivation.txt`, `evidence/mutation/after_final.json`.
Open item or fix: the planted-defect tests cover the rule code, but no independent second implementation of the rules exists. Open.

### 6. The checkers are mutation-tested
Objection: the defects were chosen by the project, and the C safety supervisor has no mutants.
Evidence: `evidence/mutation/table_a1.txt`, `evidence/c_mutation/README.txt`.
Open item or fix: two C mutants are called equivalent by reasoning only. Mutants for the supervisor and `supervision.h` are not written. Open.

### 7. The limits are frozen
Objection: the 50 ms and 5 ms limits are the project's own choice, not derived from a hazard analysis.
Evidence: `spec/limits.toml`, `docs/use_case_actuator.md`.
Open item or fix: the documents say the limits are declared, not derived. The hash guarantees only that they were not edited after the fact.

### 8. The same seed gives the same verdicts
Objection: only the scenario list and per-build verdicts were compared, two runs per target, and the first attempt stopped on a guest kernel panic.
Evidence: `evidence/determinism/README.txt`.
Open item or fix: per-trial timing is not claimed to repeat. The panic cause is unknown and did not recur in four later runs.

### 9. Infrastructure faults never give a PASS
Objection: some paths are covered by host tests only, and an interrupt used to leave a traceback and the guest trial still running.
Evidence: `evidence/robustness/README.txt`.
Open item or fix: the host disk-full case and the ssh drop on the candidate build were not seen live; the interrupt now ends with status 130 and a resume hint (host test only; the live guest check is still to do). Open.

### 10. The exporter costs less than the 1 ms margin
Objection: the comparison has now been INCONCLUSIVE three times, each time because of errored trials whose cause is not established, so no cost claim can be made.
Evidence: `evidence/s4/overhead_rerun_2.json`, `evidence/s4/overhead_rerun_2_summary.txt`, `evidence/s4/declaration_rerun.json`.
Open item or fix: the declared 400-per-variant rerun gave INCONCLUSIVE under its own rule (3 errored trials of 1200). Where trials ran, the differences were inside the 1.0 ms margin (on minus off [-0.079, +0.066] ms; ring minus off [-0.932, +0.003] ms), which is not a PASS. The cause of the errors (the actuator left RUNNING before any fault) is being measured next. Open.
