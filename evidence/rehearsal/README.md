# Clean-clone rehearsal of the README tutorial (2026-12-13)

Each pass starts from a fresh `git clone` of the local repository into `/tmp/rehearsal` and uses only the commands in
the README's "Test your own process in ten steps".

| Pass | Clone commit | Result |
|---|---|---|
| 1 | f954646 | Step 1: the QMP socket path was a placeholder with no explanation. Step 9: with the guest stopped, the command ended with "Unreadable ledger" and hid the real cause. |
| 2 | 615c68e | Steps 1 and 9 work. Step 10: `RUN_DIR` was never explained, and `live`/`report` rejected the `--out` folder. |
| 3 | d0f5793 | Steps 1 (guest check), 3-8 (copy, rename, run; a typo is refused with exit 3), 9 and 10 (live, report, counterexample, replay, timeline) all work. |

Fixes (tests first, red output in `evidence/red/`): `615c68e` (dead campaign named, QMP socket explained),
`d0f5793` (run folder argument, real paths in the tutorial).

Deviations from the README, stated plainly:
- The step 1 launch script was run from the clone on port 2227 (not 2226) so it could not collide with the guest
  already running on 2226, and `CHAOSLAB_QMP_SOCKET` for the 30-trial run pointed at that existing guest's socket.
  The launch script's own guest answered `uname -a` and was stopped afterwards.
- Steps 3-8 were rehearsed as "copy the H1 files, rename, run 3 trials" (the candidate is INCONCLUSIVE below 30 trials, as the README says), not by writing a new program from nothing.
- The step 9 30-trial run and the step 10 commands were run on the guest from the existing image, not on a guest newly built by the script.
