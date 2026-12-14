# C review

Scope: every `.c` file under `target/` and `target/tests/`, for the list in the plan: syscall return values, time arithmetic
overflow, malformed resource-manager messages. Method and honest limits:

- **Compiler:** all 44 files build with `-Wall -Wextra -Werror` for x86_64 and aarch64 (88 pairs; `evidence/c_audit/c_audit_output.txt`).
- **Static analysers:** cppcheck 2.13.0 and clang-tidy 18.1.3 ran over every file (`evidence/c_audit/run/`). clang-tidy needed the QNX target macros (taken from `qcc -dM`) and the SDK headers; the first run without them was not a valid analysis (116 front-end errors, `evidence/red/c_audit_analysers_first_run.txt`). The analysers reported 86 distinct (file, check) findings. Each is in `evidence/c_audit/baseline.txt` with a status and a reason, and `scripts/c_audit_compare.py` fails on any finding that is not baselined and on any baseline entry that no longer matches. Result today: 0 new, 0 stale, 9 still open, so the audit exits 3 (open findings), not 0. clang-tidy runs for the x86_64 variant only.
- **Syscall review:** a scan of every call to the QNX message, timer, channel, thread, shared-memory and resource-manager functions for a checked result, plus a close read of the files marked in the table. Depth is stated per file; "call-site scan" means call sites were read, not the whole file.
- **Malformed messages:** `target/tests/chaoslab_rm_fuzz.c` ran on the real QNX guest through `scripts/test_q2_resmgr_fuzz.sh`: 20 cases, 0 failures, the manager kept answering (`evidence/c_audit/fuzz_green_run/`). A deliberately broken parser (a second trailing newline accepted) made the same client report 1 failure, so the check can fail (`evidence/c_audit/fuzz_mutant_run/`, `evidence/red/c_fuzz_mutant_red.txt`).
- A clean result here means no violation seen by these methods, not that the code is free of defects.

## Findings

| ID | Where | Finding | Status | Note |
| --- | --- | --- | --- | --- |
| C-1 | `target/chaoslab_rm.c` `map_shared` | The shared-memory descriptor is not closed when `fstat` fails or the object is too small. | accepted | Startup only, at most two calls, and the caller then exits with status 1, so the descriptor is released at once. |
| C-2 | `target/motor.c`, `target/motor_r2_v2.c`, `target/motor_watchdog_v1.c` | The `TimerTimeout` result is ignored before `MsgReceive`. If the call failed, the receive could block until a command arrives and the stale-command stop would not fire. | fixed | `motor.c`, `motor_r2_v2.c` and `motor_watchdog_v1.c` now check the `TimerTimeout` result (perror, exit status 1, as `motor_watchdog_v2.c` does). Red `evidence/red/c2_c8_red.txt`, green `host/tests/test_c_safety_fixes.py`; reruns with the new binaries in `evidence/c28/README.txt`. Verdicts recorded earlier belong to the old binaries only. |
| C-3 | motor, supervisor, robot and reference programs | `MsgReply` and `MsgError` results are ignored. | accepted | A failed reply means the client already died; no state depends on the reply. |
| C-4 | cleanup paths | `ConnectDetach`, `ChannelDestroy`, `TimerDestroy`, `fclose` after write results are ignored. | accepted | Exit or error paths only. |
| C-5 | `target/realtime.h` `send_with_timeout`, supervisor loop | `now_ns() + budget` is not checked for wrap. | accepted | `now_ns()` is monotonic nanoseconds since boot; 64 bits wrap after centuries. `trial_deadline.h` does check its offset arithmetic, and a unit check of that is part of the existing tests. |
| C-6 | `target/chaoslab_rm.c` `io_read` | A recorder read that cannot open the dump file returns end-of-file with no error. | fixed | `io_read` now returns the open or `pread` errno (ENOENT before any dump exists). Red `evidence/red/c6_recorder_nodump_red.txt`, green `evidence/c_audit/c6_recorder_nodump_green.txt`. |
| C-8 | `target/motor*.c`, `target/robot_sim.c`, `target/safety_supervisor.c`, `target/tests/phase_b_stall_proxy.c` | `rcvid_t` is a 64-bit type in QNX 8.0, but `MsgReceive` results are stored in `int`. On this guest every rcvid is far outside 32 bits (about 4.6e18 to 5.2e18). | fixed | Every receive id is now `rcvid_t` in the motor, robot, supervisor, reference and stall-proxy programs. Red `evidence/red/c2_c8_red.txt`, green `host/tests/test_c_safety_fixes.py`; reruns in `evidence/c28/README.txt`. The earlier probe (`evidence/c_audit/rcvid_probe.txt`) had shown the kernel accepted the narrowed value here; the API still did not specify it. |
| C-9 | `target/chaoslab_watch.c` | The pid for the `process_exit` observable is parsed with `atol` and not range-checked. | fixed | pid, poll and timeout now go through `strtol` with full-string and range checks (pid 2..INT_MAX, else exit 2). Red `evidence/red/c9_watch_args_red.txt`, green `evidence/c_audit/c9_watch_args_green.txt`; `process_exit` itself still not run live (H7). |
| C-10 | `target/inject.c` | `atoi` on the pid: `inject kill abc` or `inject kill 0` sent SIGKILL to pid 0, which signals the caller's whole process group, and `-1` would signal every process the caller may signal. | fixed | Red on the real guest: a victim process in the same session was killed and inject never returned (`evidence/red/inject_args_red.txt`). After the fix all seven bad-argument cases return 2 with the victim alive (`evidence/c_audit/inject_args_green.txt`). The `-1` case was never run against the unfixed binary. |
| C-7 | `target/chaoslab_rm.c`, `io_write` | Checked, no finding: `bytes` is bounded before the 64-byte stack copy; short reads are rejected; the control file refuses reads; status and metrics refuse writes. | accepted | Confirmed by the fuzz run above. |

## Files

| File | Depth | Notes |
| --- | --- | --- |
| `target/chaos_inject.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/chaoslab_inject.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/chaoslab_rm.c` | call-site scan | read in detail: io_read, io_write, enqueue, map_shared. Writes bounded by CMD_MAX_BYTES before the stack copy; euid checked; offsets bounded. Startup abort on a failed map (C-1). Single dispatch thread, so `text` is not shared across handlers. |
| `target/chaoslab_watch.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/clock_burst.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/clock_echo.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/clock_info.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/d1_reference.c` | call-site scan | call-site scan. Timer, channel and send results checked; MsgReply unchecked (C-3). |
| `target/flight_drain.c` | call-site scan | call-site scan. mmap result and ring header validated before use. |
| `target/hog.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/hog_ms.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/inject.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/injector_lease.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/load_marker.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/motor.c` | call-site scan | read in detail: receive loop. TimerTimeout result ignored (C-2). The wait subtraction is guarded by the stale check just above it. |
| `target/motor_r2_v2.c` | call-site scan | call-site scan. TimerTimeout result ignored (C-2). |
| `target/motor_watchdog_v1.c` | call-site scan | call-site scan. TimerTimeout result ignored (C-2). |
| `target/motor_watchdog_v2.c` | call-site scan | read in detail: receive loop and TimerTimeout use. Checked. The wait is computed from `now - g_last_cmd` after a stale check. |
| `target/nav.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/robot_sim.c` | call-site scan | call-site scan. MsgReceive result checked; MsgError/MsgReply unchecked (C-3). |
| `target/safety_supervisor.c` | call-site scan | read in detail: startup, main receive loop. Every startup syscall checked; TimerTimeout and MsgReceive results checked; frame size checked before use; MsgReply/MsgError replies are not checked (C-3). |
| `target/tests/abi_check.c` | call-site scan | new with the build evidence: compile-time width checks. |
| `target/tests/armed_lease.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/tests/chaoslab_client.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/tests/chaoslab_cmd_unit.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/tests/chaoslab_rm_fuzz.c` | call-site scan | new with this review: the malformed-message client. |
| `target/tests/d1_cross_cpu.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/tests/d7_actuator.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/tests/flight_fault.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/tests/flight_recorder_unit.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/tests/independent_actuator.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/tests/beat_write_probe.c` | full read | diagnostic probe, no verdict. Every syscall result is checked (open, ChannelCreate, ConnectAttach, timer_create, timer_settime, pwrite length); a failed MsgReceivePulse retries; the argument is parsed with strtol and range-checked; no finding. |
| `target/tests/clock_compare.c` | full read | diagnostic probe, no verdict. clock_gettime and printf/fflush results are checked, nanosleep resumes on EINTR, arguments are range-checked, cycles_per_sec of 0 is refused, the cycles-to-nanoseconds conversion splits seconds so it cannot overflow; no finding. |
| `target/tests/rtc_rate_probe.c` | full read | diagnostic probe, no verdict, x86 only. clock_gettime, ThreadCtl and mmap_device_io results are checked; the chip's update bit is polled with a bounded loop (1000 tries) and the probe exits 1 if it never settles; the argument is range-checked; skipped chip seconds are counted and make the exit status 3. The nanosleep result is not checked (an interrupted nap only shortens the pause; the loop ends on the number of chip edges, not on time); the printed lines are not checked (diagnostic output). No finding. |
| `target/tests/p7_commands.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/tests/trial_deadline_unit.c` | call-site scan | new with the C mutation check: guest unit test for `trial_deadline.h` (parsing, overflow guards, the wait itself). |
| `target/tests/rcvid_probe.c` | call-site scan | new with this review: prints rcvid values and tests a narrowed reply. |
| `target/tests/p7_native.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/tests/p7_update_lock.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/tests/p7_write_ownership.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/tests/phase_b_denied_priority.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/tests/phase_b_heartbeat.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/tests/phase_b_ipc_timeout.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
| `target/tests/phase_b_stall_proxy.c` | call-site scan | syscall results at every call site seen in the scan; no finding. |
