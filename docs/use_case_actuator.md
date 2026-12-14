# Use case: loss of command to a motor or brake actuator

**Hazard.** The program that commands an actuator stops (crash, freeze or starvation) while the actuator keeps driving.
**Safe state.** The actuator supervisor, a separate process, latches the actuator to a safe emergency stop, and the motor program stops.
**Declared interval.** 50 ms from fault onset to the stop, the frozen limit `r1_motor_stop_ms` in `spec/limits.toml` (SHA-256 `8d45ec702e3c93fefe7153cf699c7ddfc54fc55ad206eff2ef6e5fe72603d0ec`). The watchdog rule R2 (a tick no later than 5 ms under load) is declared in the same file. No new limit was introduced for this use case.

## What runs

`targets/actuator_usecase.toml` is an ordinary rules file for the same programs as `targets/navmotor.toml`: a supervisor at priority 60, an injector at 55, the motor at 50, navigation and the robot at 30 and the command source at 25 (read from the program sources), with native message passing and pulse-driven timers. It differs only in the declared load set: CPU hogs at priority 10, 25, 45 and 49 (the last with two copies), all below the motor and the injector, plus no load.

Faults: SIGKILL (crash) and SIGSTOP (freeze) of the command source, with a random delay (jitter) before the fault. Other fault types in the plan (stuck sensor, disk full, delay) are not built; the loader refuses them rather than ignoring them.

Two builds: `motor_buggy` (stale-command timeout 100 ms, a planted defect) and `motor_fixed` (30 ms).

## Result (QEMU/KVM guest, 30 trials per build, seed 21)

`evidence/usecase/actuator_usecase_bundle.tar`; open it with `./chaoslab view evidence/usecase/actuator_usecase_bundle.tar --text` (no QNX needed). Command output: `evidence/usecase/run_output.txt`.

- `motor_buggy`: R1 FAIL in 30 of 30 trials, as planted (95% lower bound on detection 90.50%).
- `motor_fixed`: R1 PASS in 30 of 30 trials (95% upper bound on the failure rate 9.50%); R2 PASS in 24 of 24 loaded trials (95% upper bound 11.73%). No trial errored.
- The run is a PASS for the fixed build and an expected FAIL for the planted bug; the command exits 1 because a build failed.

## Limits

- The plant is simulated; there is no real brake or motor load.
- Timing comes from a virtual machine. On this setup a busy host alone produces late watchdog ticks (`evidence/r2_investigation/README.txt`), and earlier nav/motor runs saw about 2 in 100 fixed-build trials fail R2; this run saw none in 24.
- The observer is the supervisor's own clock on the same guest, not separate hardware, and not independent in the safety-standard sense. The safe state is a variable in shared memory, so the measured time ends at a software decision, not at an output.
- 30 trials per build bound the failure rate, they do not prove it is zero. A PASS means no violation was seen in the trials run.
- ChaosLab is not a certified tool; no certification, tool-qualification or worst-case-time claim is made.
- Real-hardware results for the nav/motor actuator come from one HP desktop PC (`evidence/hardware/HP_REAL_HARDWARE.md`): planted bug detected 30 of 30, fixed build no violation seen in 30, stop at most 30 ms against 50 ms, with the PC clock agreeing with the PC's own real-time clock chip to about 0.3 percent. The actuator use-case run itself (`evidence/usecase/`) was on the VM.
