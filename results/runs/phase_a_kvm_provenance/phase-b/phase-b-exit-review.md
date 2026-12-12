# Phase B exit-gate review

**Current status: closed.** The final closeout below records the KVM lease, reset, and P2 boundary evidence. Earlier dispositions are historical.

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

## Load alignment, cross-vCPU D1 and independent-supervision follow-up

**At this checkpoint, independent supervision was unqualified.**
Section 14 permits retaining both late ticks as open defects. Their measured
pre-expiry intervals and raw evidence are preserved above. Host preemption
and virtual interrupt delivery remain hypotheses alongside guest timer
service. This diagnosis does not require repeating either historical miss.

### Direct UDP under load

QNX scheduling inspection showed the FIFO-51 probe could still depend on
io-sock workers at RR 21 while both FIFO-49 CPU workers were runnable. In one
separate control, only the test guest's io-sock threads were temporarily set
to RR 50. The real watchdog and both load-worker priorities were left alone.
The guard verified original settings, applied the alternate profile, then
restored and verified RR 21. QMP removed the temporary loopback-only forward.

The widest guest-to-WSL ordering bracket across the full overlap of both
workers was **5.672337 ms**. The deadline and wake of the worst loaded tick
were bracketed within **2.771718 ms**. R2 passed at 0.805907 ms and R1 passed
at 6.006497 ms. One of 4,697 requests timed out, and its delayed reply was
logged. The timeout began after the last possible loaded endpoint, so the
loaded coverage calculation includes the complete loaded interval. The
capture retained its nonzero integrity status. Whole-run cycle-minus-guest
monotonic disagreement was bounded by −238.504 to +487.496 ns. The whole-run
guest-vs-WSL drift bound was +43,732.542 to +43,923.491 ppm. These are span
bounds for the temporary-priority profile. No claim is made that the same
coverage holds under the stock RR-21 profile.

See the [loaded ordering bounds](../../phase_b_burst_tmpi13iyzqm/loaded-event-brackets.json),
[raw packets and span bounds](../../phase_b_burst_tmpi13iyzqm/bursts/),
and [verified priority restoration](../../phase_b_burst_tmpi13iyzqm/network-priority.log).

### 1 ms observer controls and inference

All three observers ran absolute 1 ms grids and counted missed slots. In the
idle control their median intervals were Windows 1.07 ms, WSL 1.00 ms and
QNX 1.00 ms. They missed 30, 0 and 1 slots respectively. Windows used QPC
and QNX used a monotonic pulse timer with requested 1 ns tolerance. Five
scoped controls completed with no harness errors. Maxima come from the
individual observers' native clocks. The table describes measured signatures
and does not infer exact cross-layer overlap from independent clock readings.

| Control | Windows maximum gap | WSL maximum gap | QNX maximum gap | What the control distinguishes |
| --- | ---: | ---: | ---: | --- |
| Idle negative control | 3.53 ms | 1.51 ms | 1.69 ms | Normal per-observer scheduling jitter. |
| Hold QNX heartbeat process | 2.19 ms | 1.66 ms | 26.57 ms | A QNX-only process hold can produce a guest-only gap. |
| QMP pause of QEMU guest | 1.94 ms | 1.59 ms | 34.57 ms | Verified QEMU pause also produces a guest-only gap. Use QMP or vCPU evidence to distinguish these first two signatures. |
| Hold WSL observer process | 1.86 ms | 26.00 ms | 1.84 ms | A WSL observer can gap while the QNX guest advances. This is a negative control for inferring an entire WSL stall from its observer alone. |
| Four scoped Windows CPU workers | 3.50 ms | 2.08 ms | 1.81 ms | Bounded Windows load completed without a pause-sized gap. This did not emulate suspending Windows or the WSL VM. |

Whole-layer WSL stall attribution remains unverified. The scoped WSL control
does not justify pausing an active shared WSL instance. See the [raw observer
controls](../../phase_b_observers_f579608b/) and the earlier decision table.

### D1 and independent supervision

- **D1 cross-vCPU check passed.** The target verified actual CPU placement,
  sampled both clocks at each interval boundary, and exercised 0→0, 0→1,
  1→0, and 1→1, ten times each. All 40 nominal 20 ms samples met the frozen
  4.584871 ms allowance. Maximum absolute bounded error was 1.143754 ms.
  See [raw samples and analysis](../../phase_b_cross_cpu_2qvKPC/).
- **Independent supervision is unqualified during a motor-process hold.** The
  staged simulated motor had reported RUNNING before the hold. Both its
  main and watchdog threads were then confirmed STOPPED in QNX scheduler
  state. The held dump timed out. The hold was at least 331.238 ms, and the
  first recorded simulated STOP came 343.108 ms after the held state was
  bracketed, after resume. There was no independent actuator observation
  during the hold. This is INCONCLUSIVE for actuator state, and the observed
  STOP provides no evidence of meeting the 50 ms gate in that scenario.
  During the hold the main motor thread also showed FIFO 30 after serving
  the FIFO-30 nav client, while the watchdog remained FIFO 50. Startup
  policy verification alone therefore does not verify main-thread priority
  under IPC. See the [negative supervision evidence](../../phase_b_supervision_XQzIqP/).

The local host suite passed 39 tests and 29 subtests. The unchanged limits
hash remains in the execution fingerprints and [raw evidence inventory](target-and-clock-evidence.json).
Phase C remains gated by the independent-supervision and unqualified
whole-layer controls.

## Standalone simulated actuator and supervision follow-up

**Independent heartbeat and command supervision passes for the new profile.**
The earlier [in-process motor hold](../../phase_b_supervision_XQzIqP/) remains
the red baseline. That run found both motor threads held and first recorded a
STOP after resume.

The new `safety_supervisor` runs at verified FIFO 60 and owns the simulated
actuator mode in shared memory. `robot_sim` runs at FIFO 30, and its separate
command source runs at FIFO 25. The fixed-priority IPC channel keeps the
supervisor policy independent of message sender priority. A 5 ms absolute
monotonic pulse drives supervisor checks. The heartbeat budget is 25 ms
and the independent command-freshness budget is 40 ms. Output starts
STOPPED, requires two continuous seconds of healthy input to run, and
latches SAFE_ESTOP after a deadline. The observer maps the actuator
read-only in a separate process and does not query the stopped robot.

| KVM fault | Conservative guest-monotonic latency interval | Converted cycle sample difference | Verdict |
| --- | ---: | ---: | --- |
| Robot SIGSTOP | 21.822324–21.905308 ms | 21.905288 ms | PASS |
| Robot SIGKILL | 20.960647–21.960205 ms | 21.960174 ms | PASS |
| Robot starvation, one FIFO-49 worker on each vCPU | 22.920467–22.935403 ms | 22.934468 ms | PASS |
| Hold separate command source | 34.062997–35.973617 ms | 35.973596 ms | PASS |

The upper bound uses the timestamp immediately before fault injection and
the timestamp immediately after observing the interlock state. For the
freeze case the hold lasted at least 339.192 ms, and QNX explicitly recorded
the held robot as STOPPED before release. The E-stop remained latched
afterward. The kill and starvation cases identified heartbeat loss, and the
command-source hold identified command loss. The supervisor refused startup
when a fixture injected EPERM at FIFO setup. The normal build and both
independent actuator attempts were retained. The intervening suite replay
stopped at an unused test helper cross-build warning before launching
independent trials. The targeted follow-up removed that unused helper and
executed all four cases, including the stricter kernel STOPPED check.

See [first independent measurements](../../phase_b_independent_B5wEvC/),
[final KVM measurements and startup denial](../../phase_b_independent_SlhpQq/),
and the [test runner](../../../../scripts/test_phase_b_independent.sh).

### Regression checks and remaining closure gates

The rebuild and fresh target acceptance suite passed scheduling denial,
bounded SEND/REPLY, the IPC stall motor tests, and the dual-clock target
freeze. The legacy watchdog stopped on an omitted pulse at 11.038 ms.
The separate D1 check passed all 40 samples, with a maximum bounded error
of 0.288367 ms against 4.584871 ms. The host suite passed 45 tests and
29 subtests. All three matched legacy watchdog load replays passed R1 and
R2, with a maximum loaded wake of 1.205988 ms. See the [target and host
rerun logs](../../phase_b_independent_verification/) and [loaded watchdog
replays](../../joint_schedule_lA3M9r/capture/). Frozen R1, R2 and R3 limits remain 50, 5 and 2,000 ms, and the
same SHA-256 is recorded in the run fingerprints and evidence inventory.

This verifies the independent 50 ms interlock for the four tested fault
classes. The new profile has a permanent latch for each execution and
moves through a fresh baseline only on a new supervisor start. It has no
armed-injector lease or explicit reset/re-arm protocol yet. The earlier R2
misses remain documented open pre-expiry defects. P2 still lacks a
whole-WSL-layer stall control. **Phase B therefore remains open, and
Phase C has not started.**

## Phase B closeout · Armed lease, explicit reset and P2 boundary

**Phase B is closed on the dedicated KVM profile.** The P2 boundary below
satisfies the Section 14 documentation path for the whole-WSL observer.
The earlier negative disposition entries remain as historical checkpoints.

### Armed-injector and re-arm verification

A credentialed ARM request binds one injector PID and QNX connection to
a 25 ms CLOCK_MONOTONIC lease. Its renewal is independent of the robot
heartbeat and command streams. The FIFO-60 supervisor checks the lease on
its 5 ms monotonic pulse and message path. It latches a distinct injector-loss
cause when the bound connection disappears or the lease expires. An
unarmed run has no injector requirement. A credentialed RESET clears the
armed association and puts the actuator in STOPPED. Healthy heartbeat
and command input must remain continuous for two seconds before RUNNING
returns. A new ARM can be sent with a fresh connection once RUNNING is
restored. Startup capabilities stay scoped to the simulated guest;
read-only telemetry and callers without the capability have no reset
authority. Stop records are immutable across reset in the bounded
64-record interlock history. At capacity, the supervisor stays latched
until a new instance is started.

The [red run](../../phase_b_lease_iSqDPO/kill.log) ran unarmed and rejected ARM
with the previous supervisor. The first implementation run verified all
three injector-loss causes but did not pass reset because the fixture
held the robot until its command client timed out and exited. The corrected
fixture held the independent command source while keeping the robot live,
which interrupted the same required healthy baseline. All attempts are
retained. [First implementation run](../../phase_b_lease_Qr9sZh/)

| Final KVM case | Fault-to-observed SAFE_ESTOP upper bound | Healthy time observed after interruption before RUNNING |
| --- | ---: | ---: |
| Injector SIGKILL | 2.009094 ms | 2.003967 s |
| Injector disconnected while still alive | 5.949717 ms | 2.008067 s |
| Injector held so lease refresh ceased | 21.943379 ms | 2.003007 s |

All three observed the separate injector-loss cause and met the unchanged
50 ms limit. The output stayed latched through injector cleanup and a
reset sent without the capability. The explicit reset test then interrupted
the command baseline and observed STOPPED until a fresh healthy interval
elapsed. The test also observed RUNNING without any injector before ARM
and after reset. All four unarmed independent-supervisor regressions
passed on the new code, and the production target build and all 45 host
tests (29 subtests) passed. [Final raw lease and reset control](../../phase_b_lease_4zmcqB/) ·
[Independent supervisor regression](../../phase_b_independent_2KRzUE/)

### P2 decision table · Whole-WSL observation boundary

| Observer signature | What the local evidence can distinguish | Attribution boundary |
| --- | --- | --- |
| WSL observer alone has a gap while QNX and Windows samples continue | A deliberately held WSL observer produced a 26.00 ms gap while QNX and Windows still sampled | Observer-thread scheduling or observer failure is sufficient. Whole-WSL suspension cannot be inferred. |
| Both guest and WSL have aligned gaps while an independent Windows QPC observer continues | Consistent with the WSL utility VM or its scheduling being delayed. Require bounded clock alignment and vCPU trace coverage before using this signature. | The WSL sentinel executes inside the utility VM. Windows QPC is outside it. That observer pair cannot distinguish WSL guest-kernel delay from Hyper-V scheduling of the WSL VM. |
| Guest gaps while WSL and Windows continue | Verified scoped QNX process hold and QEMU pause both produced this signature. Use guest kernel and WSL KVM/scheduler evidence to distinguish them. | No blanket host attribution follows from the gap alone. |
| All observers gap, or a required observer loses coverage | Shared timing impairment or incomplete observer evidence | A separately aligned outside observer is needed. Report layer attribution as inconclusive. |

The whole active WSL utility VM was never suspended. The scoped control and
explicit observer boundary are the Section 14 closeout evidence. The original
10.106317 ms miss and the 7.225060 ms observer-active miss remain documented
open pre-expiry defects with their raw evidence. An exact host-versus-guest
cause is still unknown. Neither defect is erased by closing the phase.

The frozen R1/R2/R3 limits remain 50 ms, 5 ms, and 2,000 ms. SHA-256
`8d45ec702e3c93fefe7153cf699c7ddfc54fc55ad206eff2ef6e5fe72603d0ec`
matches the execution fingerprints and [artifact inventory](target-and-clock-evidence.json).
Phase C starts with the D7 matched 200-trial-per-build campaign, followed by
the saved buggy replay, P6 adaptive search and P7 mutation qualification.
