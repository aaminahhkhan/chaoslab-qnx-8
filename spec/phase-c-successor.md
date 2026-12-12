# Phase C successor verification

Use the existing seed-42 scenario generator, 200 trials each, first buggy then fixed. Record every attempt once. The simulated navigation process receives SIGKILL or SIGSTOP. Run the pulse-driven Watchdog V2 motor (100 ms stale mutant or 30 ms control) with the independent production safety supervisor. Keep its heartbeat, command and lease budgets intact in both profiles. Report motor STOP, independently latched SAFE_ESTOP, cause and loaded R2 separately. Treat missing or invalid provenance as inconclusive. Record fault, decision and observed latch uncertainty. Preserve any safety violation and every setup or cleanup error. Do not use the frozen held-out set again.

For P7 M2 exercise the command path that writes the last-command deadline under the state lock. The clean worker must wait while the lock is held. The mutant must complete the deadline update during the hold. A worker startup or command acceptance error is inconclusive.

For M7 run one matched freeze with two FIFO 49 workers and 9,900 us jitter. Use FIFO 50 for the control main and watchdog. Change only motor main to FIFO 40 and retain watchdog FIFO 50 in the mutant. Require clean R1 and R2 passes and an actual R1 or R2 failure on the mutant. Preserve a surviving mutant or an inconclusive trial. The priority observation alone cannot qualify detection.
