R2 investigation. Declaration written before the runs: declaration.json. Script: scripts/r2_host_load_experiment.sh. Nothing was tuned; no limit or rule changed.

Question: do fixed-build R2 FAILs (tick later than 5 ms) come from hogs inside the guest or from the host/VM layer?

Before the runs (analysis.txt): in 38 distinct nav/motor ledgers the fixed build had 19 R2 FAILs in 892 scored trials; the rate is about the same under hog priority 10, 49 and 49x2, and the motor runs at priority 50, above every hog.

Runs (summary.txt; order IDLE BUSY BUSY IDLE IDLE BUSY; 120 s each, no faults, no guest hogs, same binaries, binaries.sha256):
  host idle: 3 runs, 36300 ticks, 0 ticks later than 5 ms, max 2.316 ms
  host busy (12 CPU-burn loops on a 12-thread host): 3 runs, 36308 ticks, 7 + 375 + 299 ticks later than 5 ms, max 95.060 ms
All six runs are reported. No STOP events in any run.

What this shows: with nothing running in the guest except the motor and nav, late ticks of the size that fail R2 appear when the host is busy and did not appear in 36300 ticks with the host idle. So the VM/host layer can by itself produce R2 FAILs on this setup.
What it does not show: that every earlier R2 FAIL was caused by host load (the earlier runs have no host-load record), or anything about real hardware. The busy load was deliberately heavy. Counts are of ticks, which are not independent.
Consequence: R2 results from this VM are reported with this limit stated; hardware timing (HP target) is where R2 must be judged. No verdict is changed.

Ruled out: in-guest hog preemption as the necessary cause (hogs are below the motor's priority, and the effect appears with no hogs at all). Not ruled out: guest-internal causes that produce rarer misses.

Kernel panic in the determinism check (see evidence/determinism/README.txt): the serial log shows the crashing thread was the H1 feeder while its address space was still the shell's (a just-spawned process), inside the kernel's process manager. It was not in the injected fault or the hog. Cause unknown; it did not recur in 4 later runs. Not explained further without kernel symbols.

Exporter overhead errors (evidence/s4): the earlier kept logs could not separate a fixture readiness race (the fixture waits a fixed sleep before the command source starts) from a VM stall; the host-load result above makes a stall plausible but not shown. A later 1200-trial rerun with logs kept (evidence/s4/error_hunt_summary.txt) showed that in all 4 errored trials the supervisor itself had latched its safe stop on a late heartbeat or command during the trial's start-up, before the fault; why it was late is still not established.
