Same seed, same verdicts (determinism check). Declaration (written before any run): declaration.json. Checker: scripts/determinism_check.py (host tests: host/tests/test_determinism.py, red output evidence/red/determinism_red.txt).

STATE: DONE. The first guest attempt (folders h1_1, h1_2, navmotor_1, navmotor_2 below) was stopped by a guest kernel panic; after the owner's QMP system_reset the whole comparison was rerun from fresh folders (q5b_*). Both attempts are kept.

h1_1       complete: guard_slow FAIL 30/30 (expected), guard_fast PASS 30/30, exit 1. (Scenario list: 24 grid + 6 from seed 5.)
h1_2       the repeat: stopped after 11 ledger rows with exit 3. The guest kernel (procnto-smp-instr) panicked while the H1 `feeder` of this run was running
           (guest_kernel_crash_serial.log: "Shutdown[1] ... kernel persona", instruction in nto_process@1134, process tmp/supervised_d7_326456w5/feeder, 11:30 PKT).
           ssh then refused (exit 255). The partial ledger is kept as it is.
navmotor_1, navmotor_2   never started: ssh to the dead guest failed at the first call (exit 3, no rows). Kept, not retried.
*_determinism.txt   the checker says INCONCLUSIVE for both targets (missing or partial files), never "same".
FINDING (not explained, not retried away): a QNX 8.0 kernel panic during a ChaosLab trial. Unknown whether our workload (a priority-49 hog, the injected signal, the feeder)
caused it, or whether it is related to the earlier in-guest `shutdown -S reboot` of the guest-reboot robustness test in the same VM session. Do not claim either.
NEXT: the guest must be restarted by the owner (the QEMU process is the owner's). Then the whole guest comparison is rerun from fresh folders, h1_1 stays as a kept first run.

SECOND ATTEMPT (guest restarted by the owner with QMP system_reset; QEMU PID 5083 stayed up; h1_2's guest folder archived to h1_2_guest_leftover.tar, then removed from the guest):
q5b_h1_1, q5b_h1_2  H1 (seed 5, 30 cases = 24 grid + 6 from the seed): guard_slow FAIL 30/30 (expected), guard_fast PASS 30/30 in both runs. Checker: DETERMINISM_OK.
q5b_navmotor_1, _2  nav/motor (seed 11, 50 cases = 40 grid + 10 from the seed): motor_buggy FAIL, motor_fixed PASS 50/50 in both. Checker: DETERMINISM_OK.
   Run 1 had one INCONCLUSIVE trial (row 45, motor_buggy, "Fault did not overlap all verified load"), run 2 had none. Reported as found; the build verdict (FAIL) is the same in both. Per-trial outcomes are not claimed identical, only the scenario list, the ledger order and the per-build verdicts.
What this shows: in 2 runs per target, the same seed gave the same scenario list and the same per-build verdicts. It does not show that every rerun would. The kernel panic of the first attempt is NOT explained and did not recur in the 4 runs of the second attempt (4 runs is not evidence that it is gone).
