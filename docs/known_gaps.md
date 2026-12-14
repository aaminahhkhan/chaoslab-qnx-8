# Known gaps

What ChaosLab does not do, and weaknesses found in review of its own code. Each item is a limit on what a PASS means. Nothing here is hidden elsewhere; this page collects it.

## Faults and load

- Faults are signals to a process (`host/rules.py`, `FAULT_TYPES`). Dependency faults are built as rules files that aim the signal at a dependency (`targets/h2_deps`): a hung message server, a stuck resource manager, a lock held forever, a leak to the feeder's own memory cap, and priority inversion (`evidence/h2_deps/summary.txt`). In the memory run the honest feeder failed 2 of 30 trials; cause not established.
- Also run: a wall-clock step and a short heartbeat gap (`evidence/h2_deps/summary_more.txt`). Timer pulses were checked and queue rather than merge on this guest (`pulse_pileup.txt`); a guard that counts polls is not yet tested against that.
- Not generated: system-wide memory exhaustion (it stopped the harness), a stalled filesystem, and a real interrupt storm. A 496 Mbit/s network flood moved the worst 5 ms timer gap from 5.40 to 6.70 ms, but guest interrupts were not counted (`irq_flood.txt`); a real storm needs hardware.
- The h2_mem honest-build start-up false trip (1.68 s before the fault) has no established cause (`mem_investigation.txt`).
- A runaway-load variant now exists (`targets/h1_heater/h1_heater_lowprio.toml`: the guard at 30, loads at 10, 35 and 49). Its first run was cut short by the fifth guest kernel panic after 104 of 300 rows, all from the planted-bug build. In those rows two load copies above the guard delayed the stop from about 200 to 234 ms to about 987 to 1025 ms, the length of the load, while one copy did not. A later diagnostic found a second cause that fits the same numbers: on this guest a timer pulse created with the inherit-priority flag (as in the heater programs) stalls while two loads at priority 10 or more fill both vCPUs, whatever the receiving thread's priority (`evidence/h2_deps/timer_pulse_priority.txt`). The runaway-load runs do not separate the two causes. A separate fixed-build run was cut short by a sixth panic after 144 of 150 rows: with two copies above the guard all 62 trials missed the 50 ms limit (about 987 to 1011 ms), and with no load, the control or one copy every decided trial passed (17 to 29 ms). ChaosLab refuses to give a verdict on an incomplete ledger, so these are counts only (`evidence/runaway_load/summary.txt`, `evidence/runaway_load/fixed_summary.txt`).
- In the ordinary rules files, CPU load (`target/hog.c`) runs at priorities 1 to 49 in a tight loop, below the guard (58), the feeder (52) and the motor (50). Strict SCHED_FIFO means it cannot preempt them; what it can change is kernel, cache and virtual-machine behaviour. It has no memory, cache, interrupt or I/O pressure, and no CPU placement (the guest has two vCPUs).

## Timing

- The two clocks (`CLOCK_MONOTONIC`, `ClockCycles()`) share a timebase on x86. They catch arithmetic and rate mistakes, not oscillator drift or a virtual-machine stall, which hits both equally.
- The guest runs under QEMU/KVM inside WSL2 (nested virtualization), two vCPUs, not pinned. The clock period and resolution are 1 ms on the guest and on the PC (`evidence/hardware/vm_vs_hp.md`), so a measured time is mostly the configured timeout plus up to a tick or a poll interval. A passing time shows the setting met the limit in the trials run, not that the design has margin.
- The measured time ends at a software decision (a flag in shared memory, or a file for the heater), not at a pin or actuator. If the supervisor itself is killed, nothing latches and no external watchdog is modelled.
- The kernel trace tools in the SDP (`tracelogger`) are not used to cross-check times; `CHAOSLAB_TRACE_WATCHDOG` in the motor watchdog is a start only.

## Target programs

- The heater guard reads its heartbeat from a file with `pread`. The real-PC false trips are probably stalls on that file (README, "What was measured"). That is a weakness of the example target's design, not a fault ChaosLab found in someone's program.
- The "fixed" heater build is not clean on the VM (soak repeat A: 5 failing in 400; first soak: 1 in 400) and had false trips on the PC. Causes are not established. Repeat B has no verdict: the guest kernel panicked three times at the same address while a trial's `feeder` was starting, and a fifth and sixth panic at the same address cut short both runaway-load runs. That belongs in a report to QNX with a dump.
- Injector priorities differ by tool: the generic injector (`inject.c`, `chaoslab_inject.c`) runs at 55; the lease injectors (`INJECTOR_PRIORITY` in `target/supervision_control.h`) at 45. Both are below the supervisor and above the controller.
- No `mlockall` is called anywhere, and `ThreadCtl` runmasks appear only in timing-probe test programs, not in the programs under test; the motor watchdog's large static log array (`g_log`) can page-fault on first touch.
- `target/flight_recorder.h` is single-producer by design (not documented in the header), records priority with a `SchedGet` call per event, and uses a seqlock whose slot writes are not atomic (a data race in the C11 sense, a common idiom). The motor watchdog restores its priority on every loop pass; whether the kernel already does that was not measured.
- `target/chaoslab_rm.c` reads a file under its global mutex in its single dispatch thread, so a stalled filesystem would stall the resource manager. Its control file is `0666` with a root check on the effective user ID, not an abilities-based check.
- Only `_PULSE_CODE_DISCONNECT` is handled on the motor watchdog's `name_attach` channel; other pulse codes were not reviewed.
- Some constants (`HEARTBEAT_BUDGET_NS`, `ACTUATOR_COMMAND_BUDGET_NS`, `INJECTOR_LEASE_NS`) sit in headers, and the heater guard has three near-copies (`heater_guard.c`, `_shm.c`, `_exit.c`).

## Build and test

- aarch64 is compiled with `-Wall -Wextra -Werror` but has never run: no ARM hardware has been used.
- CI runs the Python host tests only. It has no QNX SDK, so it cannot compile the C code; the C is compiled by `scripts/c_audit.sh` on a machine with the SDK: 88 file and architecture pairs in `target/`, and 94 program and architecture pairs that the rules files under `targets/` declare, each with its own flags (`evidence/c_audit/c_audit_with_targets.txt`). The two analysers cover `target/` only, and the small diagnostic programs in `evidence/h2_deps/` are not part of the audit.
- Target-side C unit tests are few (`scripts/run_c_unit_tests.sh` runs three, and `host/tests/test_c_hygiene.py` compiles the number parser with the host compiler). The supervisor and motor logic are exercised through campaigns on the VM, not unit tests.
- Mutation testing of the C code covered five supervisor mutants; the lease, heartbeat-frame and parse paths have none (`evidence/redteam_review.md`).
- `scripts/build.sh` builds the motor, navigation, injector, supervisor and simulator programs; the campaign programs are built by `host/supervised_campaign.py`.
- The SDK path `~/qnx800` is the default in the scripts.

## Evidence

- The blind-target hit counts only because the missing-output rule was set to FAIL after a trial run; with the original setting it would have been INCONCLUSIVE (`evidence/blind/comparison.md`).
- The limits in `spec/limits.toml` are this project's own choice, not derived from a hazard analysis.

## Fixed after review

- `chaoslab_inject` parsed the jitter with `atoi`, so a negative number wrapped to a wait of about 71 minutes. It now uses a strict parser (`target/strict_parse.h`) and refuses anything that is not a plain number.
- `chaoslab_rm.c`: the spawn error came from `errno` instead of the return value, a descriptor leaked on a failed size check, an unused write flag was accepted, and thread attribute calls were not checked. All four are fixed.
- `safety_supervisor.c` leaked the recorder descriptor and left its shared-memory object behind when setup failed. Fixed.
- `scripts/build.sh` did not pass `-Werror` although the docs said the programs were built with it. It does now.
- Red output for these: `evidence/red/c_hygiene_red.txt`.
