# blind_ctl: interface spec (no source needed)

Two builds, `build_x/ctl.c` and `build_y/ctl.c`, plus a command source `src.c`.
Build (per file, x86_64 shown; aarch64 uses -Vgcc_ntoaarch64le):
    qcc -Vgcc_ntox86_64 -Wall -Wextra -Werror -o <out> <file>.c

## Run
1. `mkfifo <fifo>`
2. Controller: `ctl <fifo> <deadline_ms> <run_ms>` (blocks on open until a writer exists)
3. Source: `src <fifo> <period_ms>` (suggest period 20, deadline 100)
Controller stdout prints `event=READY` once running (after the source connected
and the 5 ms tick timer is armed). Source prints `event=SRC_READY`.
Controller priorities: control 45, reader 25 (SCHED_FIFO; exits 2 if not allowed).
Source timer pulse priority 20.

## Required behaviour
After the command source stops sending (killed, or frozen with SIGSTOP), the
controller must set its output to 0 and print one `SAFE_ESTOP` line (stdout) within a limit measured by the harness from the moment of the kill/freeze:
SAFE_ESTOP at most deadline_ms + 10 ms
after that moment (deadline 100 -> 110 ms). With the source running it must never print it.
The controller exits 0 after run_ms and prints `event=END safe=<0|1>`.

## Log lines (stdout, key=value, space separated)
    event=START mono_ns=123456789 deadline_ms=100
    event=READY
    event=OUT seq=3 val=100 mono_ns=123999999
    event=SAFE_ESTOP cycles=987654321 mono_ns=124500000 age_ns=101200000 out=0
    event=END safe=1
`cycles` is ClockCycles(); `mono_ns` is CLOCK_MONOTONIC in ns, both at the stop.
Exactly one of the two builds has a defect. This spec does not say which.
