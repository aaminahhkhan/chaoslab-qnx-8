# Impact case: evidence that a safe state is reached in time

## The problem

**Read first:** ChaosLab is not a qualified or certified tool and makes no certification, tool-qualification, worst-case-time or safety-integrity claim. It produces repeatable timing evidence for a test setup; whether that evidence satisfies an ISO 26262 or IEC 61508 argument is for the assessor to decide.

Software that drives a motor, a brake or a heater must reach a safe state within a declared time after something goes wrong: the command source crashes, freezes or is starved of CPU. Safety arguments in the style of ISO 26262 (road vehicles) and IEC 61508 (industrial systems) ask for timing evidence of this kind: a stated fault reaction time or fault-tolerant time interval, shown to be met when faults are injected under realistic load, by tests that can be repeated and re-checked by someone else. Teams usually build this evidence by hand for each project. ChaosLab makes the check a tool: you write a rules file for your own QNX program, and it injects the faults, measures the time to the safe state on the target, and saves everything needed to re-derive the verdict.

Users this fits: automotive actuator and brake controllers, industrial drives and safety controllers, and medical devices with alarm or shut-off paths. Each has a process that must act within a stated time when another process fails.

## What ChaosLab supplies, and where to look

| What a timing argument asks for | What ChaosLab provides | Where |
| --- | --- | --- |
| A declared interval, fixed before the test | Limits frozen with a SHA-256 hash; any new limit is declared in a rules file | `spec/limits.toml`, `targets/actuator_usecase.toml` |
| Faults injected under load | Crash (SIGKILL) and freeze (SIGSTOP) of the command source, with CPU hogs at declared priorities | `docs/use_case_actuator.md` |
| Measurement not trusted on one clock | Dual timestamps (`ClockCycles()` and the monotonic clock) at fault onset and at every stop | `target/dual_clock.h` |
| A separate observer of the safe state | A separate supervisor process at the highest priority owns the simulated actuator and latches the stop; it shares the kernel, CPUs and clock with the program, so it is not independent in the safety-standard sense | `target/safety_supervisor.c` |
| Repeatable scenarios | A seed fixes the scenario list; two runs with one seed gave the same scenario list and verdicts | `evidence/determinism/README.txt` |
| A concrete failing case and a re-run of it | Counterexample, replay count and timeline | `chaoslab counterexample`, `chaoslab replay`, `chaoslab timeline` |
| Evidence a reviewer can re-check | Raw logs per trial, a ledger re-derived from them, and a bundle anyone can open with no QNX | `evidence/bundle/h1_bundle.tar`, `docs/why-trust-these-results.md` |
| Honest handling of missing data | Missing or errored evidence is INCONCLUSIVE, never a pass | `evidence/robustness/README.txt` |

## Why QNX 8.0

The measurements rely on properties of the target OS, not on the tool alone. Fixed-priority scheduling (SCHED_FIFO) with declared priorities lets the supervisor, injector, controller and logger be placed in a stated order (60, 45, 25, 10 in the nav/motor reference; the generic injector runs at 55, the heater guard at 58 and its feeder at 52). Load placed below a tier cannot preempt that tier, so the ordinary load tests show kernel, I/O and virtual-machine effects; a separate variant puts the load above the guard (`evidence/runaway_load`), and dependency faults and priority inversion are in `evidence/h2_deps`. Pulse timers and message passing give the command path a bounded, observable structure. `ClockCycles()` gives a second, high-resolution clock next to the monotonic clock. Separate processes with separate address spaces keep the observer of the safe state apart from the program under test (same kernel, same clock). A resource manager, `/dev/chaoslab`, exposes status and the recorder to tools without linking them into the program (`target/chaoslab_rm.c`).

## What was measured

On a QNX 8.0 guest in QEMU/KVM, 30 trials per build, the planted defect (a 100 ms stale-command timeout against a 50 ms interval) failed in 30 of 30 trials, and the fixed build (30 ms) passed in 30 of 30 with a 95% upper bound of 9.50% on the failure rate (`evidence/usecase/actuator_usecase_bundle.tar`). A second, unrelated program (a heater guard) gave the same pattern through a different rules file (`evidence/bundle/h1_bundle.tar`).

## What is not claimed

ChaosLab is not a qualified or certified tool and gives no certification, tool-qualification, worst-case-time or safety-integrity claim. The plant is simulated, with no real brake or motor load. Timing comes from a virtual machine: a busy host alone produced late watchdog ticks in a controlled test (`evidence/r2_investigation/README.txt`), so the VM cannot be used to bound hardware timing. Real-hardware results come from one HP desktop PC booted from USB and are partly mixed: the nav/motor planted bug was detected 30 of 30, but the heater run had one missed planted bug in 30 and false trips on the fixed build in 5 of 60 trials over the first two runs, with the beat file on the USB stick (`evidence/hardware/HP_REAL_HARDWARE.md`; 8 of 90 over three runs on the stick, and 0 of 90 with the file in memory, as the README gives); the PC's clock agrees with the PC's own real-time clock chip to about 0.3 percent. A PASS means no violation was seen in the trials run.
