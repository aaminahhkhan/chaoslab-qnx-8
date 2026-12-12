# Phase B exit-gate review

**Decision: Phase B remains open.** The work-order gate permits preserving an
unattributed stall as an open defect. The P2 controls, matched P3 comparisons
and integrity requirements below still need evidence. A passing replay does
not replace the historical R2 FAIL. No campaign or Phase C work was started.

## P2 · What the controls established

- Guest anchors are present in all six earlier joint captures. The supplemental
  audit decoded full-width hexadecimal user events and matched their intervals
  against the motor CSV. Removing a known anchor from a copy caused a rejection.
  See the [anchor audit](anchor-payload-audit.log).
- The WSL tracefs instance reports task IDs in the kernel PID namespace. The
  paused test VM mapped to QMP distro TIDs 62554 and 62555. The bounded
  unfiltered diagnostic isolated trace TIDs 30622 and 30623 through the KVM
  vCPU fields and the QMP pause. The control observed both vCPUs entering KVM
  before and after the 25.943 ms marker interval and observed no entries
  during it. See [control 03](wsl-trace-03-audit.log).
- Trace 04 overran and was rejected for attribution. The subsequent narrower
  filter captured scheduler switches/wakeups, IRQ injection and KVM entries
  carrying interrupt information, with zero trace loss counters. Both vCPUs
  appeared on each side of the 26.223 ms pause-marker interval and neither
  appeared inside. Generic KVM exits were omitted in this capture. See
  [control and replay 05](wsl-trace-05-audit.log).
- The fresh high-resolution observer control measured a confirmed 25.365 ms
  pause between QMP confirmation and the resume request on the WSL clock.
  The QNX heartbeat logged a 34.617 ms maximum gap. WSL's maximum gap across
  the pause was 1.399 ms. Windows' maximum across the complete control was
  2.441 ms. Windows uses QPC via perf_counter_ns. Its control-wide maximum
  does not supply a cross-clock alignment for individual events. The requested
  1 ms cadence yielded median intervals of 1.598 ms on Windows, 1.189 ms on
  WSL and 2.000 ms on QNX via relative nanosleep. This qualifies a known
  pause signature in an idle local fixture. The 1 ms effective cadence and
  concurrent loaded qualification remain open. See [observer plan](observer-check.md),
  [raw observer files](observer-02/) and [observer audit](observer-audit.log).
  A separate QNX absolute-deadline observer run measured a 1.918 ms median
  sample interval and 34.077 ms maximum gap during a 26.097 ms confirmed
  pause control. This change did not qualify the 1 ms QNX heartbeat.
  See [observer 03 raw files](observer-03/) and [audit](observer-03-audit.log).
- No whole-layer Windows or WSL pause was induced. An isolated disposable
  host with a verified resume path is needed to validate those signatures.
  A guest-only worker control with independent guest and host heartbeats
  remains pending.

### Decision table

Apply these only when observer coverage is complete, clocks bound event order,
and the candidate signature has passed a known-attribution control.

| Observed recurrence | Attribution candidate | Required deciding evidence |
| --- | --- | --- |
| Watchdog READY well before its delayed dispatch while the vCPU runs and guest peers advance | QNX dispatch | Guest READY/RUNNING chain and host residency spanning it |
| Expiry delayed despite timely virtual interrupt delivery and vCPU residency | QNX timer service | Deadline and timer arm, interrupt delivery, guest service and expiry |
| Guest peers stop while independent host observers advance | QEMU/KVM pause or starvation | vCPU schedule/injection and an independent guest witness. A QMP pause yields one validated idle example |
| WSL observer and guest gap overlap while Windows keeps sampling | WSL or WSL VM | Clock-bounded matching gaps and a WSL control with Windows still advancing |
| Windows, WSL and guest observers all gap | Windows/hypervisor or shared observer failure | An independently aligned observer plus a controlled reference signature |
| Missing, lossy or ambiguous timing evidence | INCONCLUSIVE | Preserve the measured rule verdict independently |

## P3 · Original watchdog miss

The historical KVM sample was 10.106317 ms after deadline. The guest trace put
10.077 ± 0.006 ms before expiry and 16.4 µs from READY to RUNNING. The 16.540 ms
CPU 1 event gap spans the deadline. CPU 0 showed timer activity shortly before
the deadline. These measurements narrow the delayed stage and do not establish
that either vCPU ran continuously. Retain the original as an open R2 failure.
The separate 190.086 ms command/watchdog gap also remains open. See
[original analysis and ranked hypotheses](timing-follow-up.md) and
[the raw grid evidence for the separate gap](../../matrix_timed_8tTKvJ/watchdog_v2_grid40_default/).

Three earlier probe-on trials, three probe-off trials, and nine follow-up
trace attempts completed with valid R1 and R2 PASS outcomes. A separate
infrastructure attempt stopped before any trial when the capture held the
only QMP connection and blocked the run fingerprint. That attempt remains
archived. The loss-free host-trace run measured a maximum loaded watchdog
wake of 1.028 ms and a maximum motor STOP latency of 14.940 ms. Its worst
loaded deadlines and wakes still had WSL ordering brackets 1,000–1,005 ms wide.
Under two FIFO-49 workers a default-priority guest or transport observer may be
starved, but these runs do not separate guest echo execution from transport
delay. The host trace cannot be aligned to a specific missed deadline with
that uncertainty. Use the [native trace](wsl-trace-05/trace.txt) and
[raw replay results](../checkout/results/runs/joint_schedule_jwbXT6/capture/results.jsonl).

### Timer-path control

Four local trials alternated absolute nanosleep and pulse timer in
sleep/pulse/pulse/sleep order using separately staged builds from the same
workspace snapshot. Build inputs and deployed binaries were hashed. All four
trials passed R1 and R2, with no pre-fault STOP. Loaded wake maxima by attempt
were 0.958, 1.158, 0.201 and 0.456 ms. Motor STOP latencies were 13.018, 6.899,
6.970 and 6.052 ms. Both variants used the same freeze scenario and helper
binaries. The small sample produced no comparable late ticks for a causal
timer-stage comparison. See [protocol](timer-check.md) and [raw launch logs](timer-ab-01/).
### Watchdog-priority control

Four separately staged absolute nanosleep trials in FIFO-50/55/55/50 order
all passed R1 and R2. Target terminal logs confirmed the four priorities.
Loaded wake maxima by attempt were 0.869, 0.873, 0.459 and 0.499 ms. Motor STOP
latencies were 13.978, 9.941, 5.995 and 14.984 ms. The trial set did not yield
late ticks for a matched dispatch-stage comparison. The vCPU-count, accelerator
and host-setting comparisons remain open. See [protocol](priority-check.md)
and [raw launch logs](priority-ab-01/).

The cumulative audit counted 23 completed trials, including the earlier six,
with 23 R1 passes and 23 loaded R2 passes. It excluded one infrastructure
attempt that stopped before the first trial. The maximum loaded wake in
this set was 1.336 ms. It also checked raw ticks outside the loaded windows and
verified the original evidence hashes and every completed run's limits hash.
See [closure evidence audit](closure-evidence-audit.log).
## Sections 17–19

| Gate | Review |
| --- | --- |
| Frozen limits, tests and counts | R1/R2 retain 50/5 ms and the original hash. The existing 21 checks passed. The control protocols were recorded locally before sessions. They were not committed, per the local-only instruction. Counting keeps rule verdicts separate from attribution and infrastructure outcomes. |
| Red before green and regression memory | Missing anchor and trace-overrun evidence were rejected by supplemental audits. Original R2 and 190.086 ms gaps remain recorded with raw data. |
| Held-out validation, matrix and mutants | No configured held-out set was found. This is a Phase B diagnostic, with the full campaign and mutation matrix deferred under the work order. Production watchdog, rule and analyzer code were left untouched. |
| Fail-safe state and independent stop path | The P2 collectors and QMP trace run outside the watchdog; the original trace was collected with an instrumented binary and an observer effect remains possible. The comprehensive fail-safe behavior is not requalified here. |
| Priority inversion | The original post-READY interval rules out delayed dispatch as its main component. It does not audit lock inheritance or other watchdog paths. |
| Bounded resources | QNX observer uses bounded storage. Tracefs is private and bounded, with an explicit loss gate. Wide tracing overflowed and was retained. |
| Input validation | Anchor recovery validates PID, exact wake set and compatible intervals. No target message interpretation changed. |
| Observability | Replay manifests include KVM, QNX clock/profile and limits hash. Host KVM/scheduler evidence now exists. Loaded cross-clock alignment and effective 1 ms sampling are still inadequate. |
| Externalized configuration | Frozen limits remain in TOML and replay parameters are recorded. These diagnostic fixtures do not claim the product CLI exit-code qualification. |
| Infrastructure resilience | SSH capture and control failures were retained. QMP confirms resumed state and the trace instance is removed on normal return and handled errors. Full guest/disk/concurrency fault coverage was not repeated. |
| Portability and reproducibility | This is local QNX/WSL/KVM evidence. Other host and board profiles remain unverified. The original raw logs and replay inputs were retained. |
| Honest timing limits | Reported durations are from their named clocks. Neither a virtual-platform pass nor a small replay sample establishes worst-case motor or hardware timing. |



## Target and rapid-clock follow-up

The original 10.106317 ms violation remains an open pre-expiry timing defect.
The trace does not identify hypervisor delivery, host vCPU scheduling or QNX
timer handling as its cause.

### P2 loaded alignment and R2 observer control

The new probe sends sequence-numbered UDP requests through a temporary
loopback-only QEMU forward and samples guest monotonic time on either side of
ClockCycles. The QNX responder confirmed FIFO 51 and cycles_per_sec of
2,215,337,546. Each attempt and every delayed reply is retained. The recovered
control completed 4,178 of 4,226 probes, with 48 timeouts and 48 delayed
datagrams. Whole-run cycle minus guest monotonic was bounded from −280.278
to +352.722 ns. Whole-run guest versus WSL clock drift was bounded from
+19,383.213 to +19,573.762 ppm. These span bounds do not support interpolation
through the loaded transport outage. The worst loaded event's two WSL
ordering intervals were both 985.796 ms wide.

That same run recorded an R2 FAIL at 7.225060 ms, split into 7.183 ± 0.007 ms
before recorded expiry, 0.001 ms to READY, 0.025 ms to RUNNING and
0.016 ± 0.007 ms to the sample. R1 passed at 15.080 ms. This was a workload
with an additional FIFO-51 observer. Whether the observer contributed is
open. The same stage can be late on CPU 0, as it was here, or CPU 1, as in
the historical 10.106 ms case. Both misses retain their raw evidence. The
23 prior passing trials still stand in their original conditions.

- [First UDP run and packet accounting](../../phase_b_burst_tmpxmt0kv0j/)
- [Second UDP run, raw packet CSV and bounds](../../phase_b_burst_tmp7w65ggrz/bursts/)
- [New R2 raw trace and stage audit](../../phase_b_burst_tmp7w65ggrz/trial/)
- [New R2 verdict and loaded brackets](../../phase_b_burst_tmp7w65ggrz/trial.json)

Whole-layer WSL and Windows stall attribution controls remain unqualified.
The existing QEMU pause and guest process fault controls remain valid in
their measured conditions. The 1 ms requested observer cadence is below the
measured medians of the three earlier idle sentinels.

### Section 21 and 25 target checks

- **Scheduling denial.** The QNX linker-wrap fixture returned EPERM on
  SCHED_FIFO setup. Historical nav and injector continued to the IPC trap
  (exit 42). Hardened motor, nav, injector and load marker exited with status
  1 before IPC. The watchdog worker uses explicit pthread attributes and
  the motor checks its effective FIFO policy and priority before dispatch.
- **Pulse cadence.** The Watchdog V2, nav, fixture, and timed injector/load
  paths use absolute monotonic pulse waits. The host static check covers the
  active V2 paths. In the first positive idle runtime, 304 watchdog ticks
  had a median separation of 9.995 ms, a 10.781 ms maximum separation, and
  zero TICK_MISSED records. A loaded attempt with inherited pulse priority
  was invalid in all three trials because fault onset followed the actual
  worker intervals. Those captures are QNX evidence of missed fault
  admission, and no R1 or R2 PASS is assigned to them.
- **IPC and independent STOP.** A direct isolated QNX channel returned
  ETIMEDOUT independently in SEND (10.767 ms) and REPLY (10.442 ms). The
  named stalled-server fixture independently observed STOP 30.782 ms
  after SEND stall onset and 20.959 ms after REPLY stall onset. In the
  named REPLY fixture the client saw ESRCH when the proxy disconnected.
  Prompt REPLY release through the named-server unblock path remains
  unverified. The motor stopped without waiting for that release.
- **Dual clock.** The native freeze runtime measured 29.322411–29.331256 ms
  from onset bracket to STOP in guest monotonic time and
  29.322473–29.330893 ms using converted cycles. Worst signed disagreement
  was bounded by −8.783 to +8.482 µs. This records one run under the existing
  KVM clock profile. It does not complete the cross-vCPU D1 calibration,
  the instrument-on/off comparison, or independent actuator observation
  with the motor process frozen.
- **Remaining target gates.** The armed injector lease, latch/reset path,
  independent interlock, and full target fault and mutation qualifications
  are still open. A successful replay or IPC control cannot close these
  gates.

See [target denial and timing artifacts](../../phase_b_target_IYKa5b/),
[stalled server controls](../../phase_b_stall_Tk4RyC/), and
[invalid inherited-priority trials](../../joint_schedule_DAQ8zx/capture/).
The full host pytest run passed 30 tests and 29 subtests. Historical R1,
R2 and R3 values and the limits file SHA-256 are unchanged. Phase C remains
gated on Phase B closure.

### Explicit pulse-priority follow-up

After the invalid loaded cases, the deadline pulse helper was changed to use
the thread's verified FIFO priority explicitly. The separate acceptance run
with that change repeated scheduling denial and isolated timeout controls,
and captured a successful idle timed freeze. All three new loaded attempts
admitted the freeze inside both priority-49 worker intervals, had zero
pre-fault STOPs, and passed both R1 and R2. The maximum loaded watchdog wake
was 0.948336 ms. The maximum R1 latency was 12.853743 ms. Converted cycles
versus monotonic disagreement intervals were bounded across these three
runs by −74.326 to +73.215 µs, including the conservative fault-onset brackets.
The omitted-pulse mutant independently latched STOPPED 10.459 ms after the
omitted deadline and returned failure. These passes preserve the failing
R2 result observed with the separate UDP clock observer.

- [Final target denial, timeout, and idle freeze evidence](../../phase_b_target_skxDuu/)
- [Three hardened loaded results and raw per-trial clocks](../../joint_schedule_0bwaiY/capture/)
- [Missing pulse positive and negative control](../../pulse_failure_50R28H/verification.log)
- [Evidence hashes](target-and-clock-evidence.json)

**Disposition:** The Phase B closure block remains. The clock probe still loses
coverage during the actual fault workload, one observer-active R2 violation
is open, and the four-layer controls and D1/cross-vCPU and independent
supervision gates are not fully qualified. Phase C remains pending.
