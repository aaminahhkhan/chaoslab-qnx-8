Q4 robustness: infrastructure faults injected into a running `chaoslab run` on the real QNX guest (scripts/test_q4_fault.sh).
Judged from files by scripts/q4_fault_summary.py: whole ledger lines, earlier rows unchanged, an exit code that is not 0, no dropped trials.
sshdrop_Ktqs2l   ssh client of the trial in flight killed: one trial recorded with an error, counted INCONCLUSIVE, run finished (exit 1, 60 rows).
diskfull_mZ8UJ1  guest /tmp filled to 98%: 55 of 60 trials recorded with the storage error (INCONCLUSIVE), none counted PASS. Rows 1-5 ran before the fill.
sigkill_cQwLAw   campaign process SIGKILLed after 3 rows: exit 3, no completion record, verdict is an infrastructure error with no counts. (This run predates resume support and is correctly refused by --resume: it recorded no guest config.)
sigkill_2dwpd4   same fault, then `chaoslab run --resume`: 3 rows kept byte for byte, the interrupted trial folder kept as 003.interrupted-1, 57 more trials run, 60 rows, completion records resumed_rows=3 interrupted_attempts=1.
NOT RUN: a guest reboot (it would restart the owner's VM; ask first). A torn ledger line is covered by host tests only (quarantine_tail), not by a live run.
Not run for the host disk filling: covered by a real file-size limit in the host test, not by filling the real disk.

Found while completing Q4 (second pass):
sigkill_YvPY06   SIGKILL of the campaign left the interrupted trial's safety_supervisor (priority 60) and motor_buggy running on the guest.
                 The first resume was refused ("Guest already has a test workload", resume_refused_orphans.out). That was the bug.
                 Fix (test first, evidence/red/robustness_orphans_red.txt): resume stops, by pid, only programs that run from this run's own
                 deployment folder and writes them to orphans-killed-N.txt. The second resume then ran to 60 rows. Its quarantined_bytes is 0
                 only because the refused first attempt had already moved the torn line to results.partial.
sigkill_<newest> Full pass after the fix, SIGKILL + torn last line (37 bytes, written by scripts/test_q4_torn_resume.sh) + resume: TORN_RESUME_OK,
                 3 rows kept, 37 bytes quarantined, 60 rows, every line valid JSON.
The interrupted trials' guest folders were archived to interrupted-trial-*.tar in each run folder and removed from the guest.
Still NOT RUN: a guest reboot. The torn line is written by the script, not produced by the kill.
