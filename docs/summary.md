# ChaosLab: summary and claims table

A one-page description of what ChaosLab is, what it found, and where each number comes from. MIT license in `LICENSE`.

## Why it exists

Code that drives a motor, a brake or a heater has to reach a safe state within a declared time when something fails. That is rarely tested with repeatable fault injection on the real operating system, and the evidence is rarely something another person can re-check. ChaosLab does this on QNX 8.0.

## What it does

ChaosLab crashes or freezes a QNX program on a real QNX 8.0 target, under CPU load, measures the time to its safe state with two clocks, and gives PASS, FAIL or INCONCLUSIVE. You describe your program in a rules file; ChaosLab's code does not change. Every verdict is re-derived from the raw trial logs, and a saved run can be opened and checked on any machine with `./chaoslab view`, with no QNX installed.

## How it is built

Host tools in Python (standard library only) drive a QNX 8.0 guest over ssh. Target programs are C built with qcc and `-Wall -Wextra -Werror` for x86_64 and aarch64 (the aarch64 builds are compiled, not run). The safety path uses fixed priorities (supervisor 60, injector 45, controller 25, logger 10), pulse timers, message passing, `ClockCycles()` next to the monotonic clock, and a resource manager at `/dev/chaoslab`. A separate supervisor process owns the simulated actuator, so the observer of the safe state is independent of the program under test. The tools used are QNX 8.0, qcc, QEMU/KVM, Python, C and TOML rules files.

## Problems met

Virtual-machine timing: a busy host produced late watchdog ticks on its own, so the VM cannot bound hardware timing. A guest kernel panic stopped some runs. Some checks stayed inconclusive and are reported that way. Keeping a tester honest meant refusing every shortcut: no verdict from host code, no dropped trials, no changed limits.

## Results

A planted defect in two different programs was caught through the same command and different rules files. The claims table gives the counts: on the QEMU VM the planted defect was caught in every trial of the use-case runs and the long soak, but the soak's fixed build still false-tripped once. On the real PC the nav/motor planted bug was caught every time and its fixed build showed no violation, while on the heater the repeat run missed one planted bug and the fixed build false-tripped several times (the table's count covers the first two runs, with the beat file on the USB stick; `evidence/hardware/HP_REAL_HARDWARE.md` and the README also give the later runs). The checkers themselves were attacked with planted defects. Failed and inconclusive runs are kept in the repository.

## What was learned

Timing evidence is only as good as its weakest clock and its weakest log. Treating missing data as a failure, and counting errored trials, changed several results from PASS to INCONCLUSIVE.

## A planted defect nobody told the tester about

A valve controller with a planted defect was written separately, and its description was sealed outside the repository before any rules were written. The rules file was written from the interface description alone, without opening the sealed description or either build's source. ChaosLab failed the defective build in its kill trials and passed the other build in every trial (`evidence/blind/comparison.md`; counts in the claims table). Read this carefully: the failure rests on silence, meaning no safe-state record after the kill, and it counts as a failure only because the rule for missing output was set to FAIL after a plumbing run had shown that the first setting could not tell a silent build from a broken test. With the original setting that build would have been INCONCLUSIVE, which is a miss. It is one target in one run on the VM.

## Open work

Finding the cause of the heater false trips and of the overhead-run errors, and testing more blind targets.

## Claims table

The numbers in the prose were written from these rows, and each table row's quote is checked against its file. The test `host/tests/test_summary.py` checks that each row's file exists and contains the quoted text.

| Claim | Quoted text | Source file |
| --- | --- | --- |
| Planted defect caught in every actuator use-case trial | 30/30 | `evidence/usecase/run_output.txt` |
| Fixed build passed every actuator use-case trial | R1 PASS 30/30 | `evidence/usecase/run_output.txt` |
| Same pattern for the heater program | 30/30 | `evidence/bundle/h1_view.svg` |
| Upper bound on failures with zero in 30 | 9.50% | `evidence/usecase/run_output.txt` |
| Host idle: no late ticks over 5 ms | 36300 ticks | `evidence/r2_investigation/README.txt` |
| Blind target: defective build failed the kill trials | `27 of 60 trials failed, 33 passed` | `evidence/blind/verdict_notes.txt` |
| Real PC nav/motor: planted bug caught every time | `FAILED 30 of 30 on R1` | `evidence/hardware/HP_REAL_HARDWARE.md` |
| VM soak: planted bug caught every time | `FAIL=400` | `evidence/soak/chaoslab_output.txt` |
| VM soak: fixed build failed once (400 trials in total, 399 decided and passed, 1 failed) | `399 of 399 decided trials PASS, 1 trial FAIL` | `evidence/soak/summary.txt` |
| Blind target: fixed build passed every trial | `PASS, 60 of 60 trials` | `evidence/blind/comparison.md` |
| Real PC heater repeat: planted bug caught 29 of 30 | `FAIL in 29 of 30` | `evidence/hardware/HP_REAL_HARDWARE.md` |
| Real PC heater fixed build false trips | `5 false trips in 60` | `evidence/hardware/HP_REAL_HARDWARE.md` |
| Python checker defects all caught | `"py_killed_after": 42` | `evidence/trust_numbers.json` |
| C defects caught | `"c_killed": 19` | `evidence/trust_numbers.json` |
| Existing real ledgers re-derive with no mismatch | `"ledgers_ok": 15` | `evidence/trust_numbers.json` |
