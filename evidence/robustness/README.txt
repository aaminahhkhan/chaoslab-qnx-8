Robustness: infrastructure faults injected into a running `chaoslab run` on the real QNX guest (scripts/test_q4_fault.sh).
Judged from files by scripts/q4_fault_summary.py: whole ledger lines, earlier rows unchanged, an exit code that is not 0, no dropped trials.
sshdrop_Ktqs2l   ssh client of the trial in flight killed: one trial recorded with an error, counted INCONCLUSIVE, run finished (exit 1, 60 rows).
diskfull_mZ8UJ1  guest /tmp filled to 98%: 55 of 60 trials recorded with the storage error (INCONCLUSIVE), none counted PASS. Rows 1-5 ran before the fill.
sigkill_cQwLAw   campaign process SIGKILLed after 3 rows: exit 3, no completion record, verdict is an infrastructure error with no counts. (This run predates resume support and is correctly refused by --resume: it recorded no guest config.)
sigkill_2dwpd4   same fault, then `chaoslab run --resume`: 3 rows kept byte for byte, the interrupted trial folder kept as 003.interrupted-1, 57 more trials run, 60 rows, completion records resumed_rows=3 interrupted_attempts=1.
NOT RUN: a guest reboot (it would restart the owner's VM; ask first).
A torn ledger line: host tests, plus the live torn-resume runs in the second pass below (the tear is written by the script).
Not run for the host disk filling: covered by a real file-size limit in the host test, not by filling the real disk.

Found while completing this check (second pass):
sigkill_YvPY06   SIGKILL of the campaign left the interrupted trial's safety_supervisor (priority 60) and motor_buggy running on the guest.
                 The first resume was refused ("Guest already has a test workload", resume_refused_orphans.out). That was the bug.
                 Fix (test first, evidence/red/robustness_orphans_red.txt): resume stops, by pid, only programs that run from this run's own
                 deployment folder and writes them to orphans-killed-N.txt. The second resume then ran to 60 rows. Its quarantined_bytes is 0
                 only because the refused first attempt had already moved the torn line to results.partial.
sigkill_2xchXE   Full pass after the fix, SIGKILL + torn last line (37 bytes, written by scripts/test_q4_torn_resume.sh) + resume: TORN_RESUME_OK,
                 3 rows kept, 37 bytes quarantined, 60 rows, every line valid JSON.
The interrupted trials' guest folders were archived to interrupted-trial-*.tar in each run folder and removed from the guest.
Still NOT RUN: a guest reboot. The torn line is written by the script, not produced by the kill.

Third pass (after the advisor review), all on the real guest:
sshdrop_D2iSaS  ssh drop at row ~23 (before the settle fix): 3 errored rows (23 killed, 24 and 25 "kill: No such process"), counted INCONCLUSIVE.
                The safety_supervisor of trial 23 stayed alive on the guest AFTER the run ended (pid 266440726, killed by hand by pid; it was this run's own).
                FINDING kept: motor_fixed row 37 (scenario 7, freeze, load p49x2) R2 FAIL, stop_latency 21.0 ms against actuator_upper 17.0 ms. Not retried, not dropped.
                Whether the ssh drop or the VM caused it is not known; the other robustness runs had 0 fixed-build FAIL in 120 fixed trials.
sshdrop_lfGbGV  refused at preflight because that old orphan was still running ("Guest already has a test workload"). Kept.
sshdrop_5fUY1q  run with the settle-after-error fix: the ssh kill landed but no row errored (0 error rows, 60 rows, buggy FAIL 30, fixed PASS 30).
                So the settle fix is covered by host tests only; it has NOT been seen working live. Rerun needed.
sigkill_ZBuJmg (kill between trials, nothing to archive) and sigkill_0yDgzq (DELAY=4): torn-line resume, the second one with DELAY=4 so the kill lands mid-trial: interrupted trial's guest folder
                archived by the code (guest.tar inside 003.interrupted-1), no new /tmp/chaoslab-matrix-* left on the guest.


Fourth pass (live, real guest, after the host suite was green at 437):
sshdrop_LNoLvy  DELAY=4: the ssh kill landed in the trial's cleanup step (rm of the trial folder), not in a running trial. 1 errored row (34), counted INCONCLUSIVE,
                no workload left on the guest, no orphans file (nothing to stop). Left one trial folder on the guest (removed by hand afterwards, it was this run's own).
                FINDING kept: motor_fixed row 44 (scenario 13, freeze, load p10, jitter 2500 us) actuator_R1 FAIL: stop_latency 28.96 ms, actuator_upper 52.03 ms. Not retried, not dropped.
                Cause not known (VM jitter or the injected fault). With D2iSaS this is the second fixed-build FAIL seen in the robustness runs; the others had none.
sshdrop_6nisZ9  DELAY=1.5: the kill hit a RUNNING trial. orphans-killed-1.txt lists the 4 guest programs stopped by pid (safety_supervisor, motor_fixed, nav, d7_actuator, all from
                this run's own folder). 1 errored row, no extra errored rows after it, nothing left on the guest. The settle-after-error fix is now seen working live.
sigint_QPZ6Xs   FIRST SIGINT attempt, kept as a test-script bug: the interrupt was IGNORED (a shell background job starts with SIGINT ignored, SigIgn 0x6), the run finished 60 rows.
                Fix: the script resets SIGINT before launching (red: evidence/red/robustness_sigint_launch_red.txt).
sigint_RUL2SO   Real Ctrl-C style SIGINT after 33 rows: exit 130 with a Python KeyboardInterrupt traceback, 33 valid rows, no completion record, no verdict.
                The guest trial kept running on its own and had ended by the time of the resume, so no orphans file. `chaoslab run --resume`: 60 rows, first 33 byte-identical
                (sha256 compared), 003.interrupted-1 kept with guest.tar, old deployment manifest renamed *.before-resume-1.
                `chaoslab live --run DIR --once` and `chaoslab report --run DIR --cases 30` both work on that resumed folder (exit 0, nothing broke on 003.interrupted-1).
Known weakness, SIGINT: the campaign died with a Python traceback (resume still worked). Fixed afterwards in host/supervised_campaign.py cli(): status 130 and a one-line resume hint (host test tests/test_sigint.py, red evidence/red/sigint_red.txt); Checked live on the guest afterwards (evidence/robustness/sigint_live_check.txt): that check found a second traceback in the outer `chaoslab run`, fixed with a red test. phase_c_d7.lock stays in the out folder after every run, interrupted or not (not fixed).
Guest reboot (owner said yes; method: in-guest `shutdown -S reboot`; QEMU PID 5083 stayed up):
reboot_pZTR2Z   FIRST ATTEMPT, a no-op, kept: the guest has no `reboot` command ("cannot execute"), nothing restarted, the run finished 60 rows normally, yet the script printed
                "guest back after reboot: 1". Script bug (it could not tell). Fix, red first (evidence/red/robustness_reboot_proof_red.txt): the script now writes a marker in RAM
                (/dev/shmem/q4_boot_marker) and reports INCONCLUSIVE (exit 2) if the marker survives; it uses `shutdown -S reboot` (QNX `shutdown -b` powers OFF, never used).
reboot_R6VE91   REAL reboot after row 33, DELAY=1.5 (inside trial 34): ssh closed by the guest, RAM marker gone (the guest really restarted), guest answered ssh again by itself.
                1 errored row (34, motor_fixed), counted INCONCLUSIVE; trials 35 to 60 ran normally after the guest was back; 60 rows, first 33 rows unchanged (prefix check OK);
                motor_buggy FAIL 30/30 (expected), motor_fixed INCONCLUSIVE (29 PASS, 1 errored): no PASS from a run that lost a trial. Exit 1. FAULT_RUN_OK.
                The rebooted trial's folder stayed on /data (persistent) and was removed by hand afterwards (it was this run's own). No resume was needed here because the campaign
                survived (the ssh error is recorded as a normal errored trial); a reboot that also ends the campaign is the SIGKILL/resume case above.
All five faults now have a live run: ssh drop, SIGKILL, SIGINT, disk full, guest reboot.
