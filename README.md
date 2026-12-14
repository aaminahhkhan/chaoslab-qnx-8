# ChaosLab

ChaosLab tests whether a QNX 8.0 program reaches its safe state within a declared deadline when something goes wrong. It crashes or freezes your program on a real QNX target, under CPU load, and measures the time to the safe state with two clocks (`CLOCK_MONOTONIC` and `ClockCycles()`; they share a timebase, so they catch arithmetic and rate errors, not oscillator or virtual-machine stalls). It then gives a verdict (PASS, FAIL or INCONCLUSIVE) that anyone can re-derive from the saved raw logs. You describe your program in a rules file; you do not change ChaosLab. **Live dashboard:** [every completed virtual-machine campaign, every trial, on one page](https://aaminahhkhan.github.io/chaoslab-qnx-8/docs/dashboard.html).

![ChaosLab evidence view of a saved run: planted bug FAIL 30 of 30, fixed build PASS 30 of 30](evidence/bundle/h1_view.svg)

**Quick check** (no QNX, no guest, no SDK needed; Python 3.11 or newer):

```bash
./chaoslab view evidence/bundle/h1_bundle.tar --text
python3 -m unittest discover -s host/tests
```

- The first command checks a SHA-256 manifest of 248 files, re-derives each verdict row from that trial's raw logs, and prints the result above.
- It exits 0 when the saved evidence verified (the run's own verdict is printed, with its code) and 3 with `INTEGRITY ERROR` if any file was changed.
- Rows with no raw output to re-derive from, such as the silent kill trials of the blind-target bundle (27 of its 60 rows), are counted and not re-derived.
- The second command runs the host test suite from the repository root. Some tests provoke errors on purpose, so lines such as `INFRASTRUCTURE ERROR: ...` (including `No module named 'numpy'`, which a test provokes on purpose) in its log are expected; the result is the final `OK`.
- Then read the ten-step tutorial below.

**Blind target.** A valve controller with a planted defect was tested without its description or source being read first.

- The defective build failed 27 of 60 trials and the other passed 60 of 60.
- Blind target: the hit counts only because the missing-output rule was set to FAIL after a trial run showed the first setting could not tell silence from a broken test.
- With the original setting it would have been INCONCLUSIVE, a miss (`evidence/blind/comparison.md`).

**Honest limits.**

- The plants are simulated. The "safe state" is a software decision (a flag in shared memory, or a file for the heater), so the measured time ends at that decision, not at a real output pin or actuator.
- The supervisor that watches the program runs on the same kernel, CPUs and clock as the program. It is a separate process, but it is not an independent safety monitor and no freedom-from-interference claim is made.
- Faults are delivered as signals. With them, ChaosLab now covers a killed or frozen process, a hung message server, a stuck resource manager, a lock held forever, a leak to a process's memory cap, priority inversion and load above the safety code (below). System-wide memory exhaustion is not covered: it also stopped the harness. In the ordinary rules files the CPU load runs below the priority of the code under test, so it shows kernel, I/O and virtual-machine effects, not priority preemption; one variant puts the load above it (below). See `docs/known_gaps.md`.
- Most measurements come from a QNX 8.0 guest in QEMU/KVM running inside WSL2 on a Windows laptop (nested virtualization, two vCPUs not pinned to host cores); the guest and the PC both have a 1 ms clock period, so small times are quantised; a smaller set comes from one real HP desktop PC booted from USB (below).
- Virtual-machine timing is not hardware timing: on this setup the watchdog's R2 rule (a tick later than 5 ms) fails about 2 in 100 scored fixed-build trials.
- A controlled test showed that a busy host alone produces such late ticks while an idle host produced none in 36,300 ticks (`evidence/r2_investigation/README.txt`).
- A PASS means no violation was seen in the trials run, not proof.
- ChaosLab is not a certified tool and makes no certification, tool-qualification or worst-case-time claim.

**Status.**

- Results come from a QNX 8.0 guest in QEMU/KVM and from one real HP desktop PC; exact counts are in "What was measured" below.
- A CI workflow (`.github/workflows/ci.yml`) runs the host suite and the claims check on every push. Its first two runs failed (the test machine had no QNX SDK file and no matplotlib); both were fixed, and the runs since then pass. CI checks the host tests only; no verdict comes from it.
- Toolchain: the C programs are built with `qcc` from QNX SDP 8.0 (`source ~/qnx800/qnxsdp-env.sh`, then `scripts/build.sh`; the target variant comes from `targets/guest.toml`, and `qcc -V` lists the variants) with `-Wall -Wextra -Werror`. They are built for x86_64 and aarch64 (`scripts/c_audit.sh` builds every C file in `target/` and every program a rules file under `targets/` declares, with its flags), but only run on x86_64: no ARM hardware has been available.

**Results at a glance** (counts of trials run; failures are kept in; details and files in "What was measured" below):

| Run | Planted bug | Fixed build |
|---|---|---|
| Real PC, nav/motor | detected 30 of 30 | no violation seen in 30 |
| Real PC, heater | detected 30 of 30, then 29 of 30 (one missed) | false-tripped 2 of 30, then 3 of 30 |
| VM soak, heater | detected 400 of 400 | false-tripped once in 400; repeat 5 failing in 400; second repeat has no verdict |
| VM, nav/motor repeat | detected 60 of 60 | no stop violation in 60; late watchdog tick (R2) in 1 of 49 loaded trials, so FAIL |
| Blind target | failed 27 of 60 | passed 60 of 60 |

**Where to look.** Every completed virtual-machine campaign on one page, every trial plotted, generated from the committed evidence by `scripts/dashboard.py`: [docs/dashboard.html](docs/dashboard.html) (the real PC runs and the blind target are in this README, not on that page). What is not built, and known weaknesses in the C code: [docs/known_gaps.md](docs/known_gaps.md). The idea and a worked use case: [docs/use_case_actuator.md](docs/use_case_actuator.md) and [docs/impact-case.md](docs/impact-case.md). Why a verdict can be trusted, and what it does not mean: [docs/why-trust-these-results.md](docs/why-trust-these-results.md). One-page summary with a table that ties each number to its file: [docs/summary.md](docs/summary.md). The limits and an attack on the project's own claims: `evidence/redteam_review.md`. Index of the evidence folders: [evidence/README.md](evidence/README.md).

## What was measured

Counts and their sources. A PASS means no violation was seen in the trials run, not proof.

- **Real PC, nav/motor** (`evidence/hardware/HP_REAL_HARDWARE.md`), 30 trials per build: the planted bug was detected 30 of 30, and the fixed build had no violation seen in 30 (stop at most 30 ms against the 50 ms limit). On the VM a declared repeat of 60 trials per build (`evidence/navmotor_repeat/summary.txt`) detected the planted bug 60 of 60; the fixed build had no stop violation in 60 but a late watchdog tick (R2) in 1 of 49 loaded trials, so its verdict is FAIL (the VM effect in "Honest limits"; the cause of this one is not established).
- **Real PC, heater**, 30 trials per build: the planted bug was detected 30 of 30 in the first run but 29 of 30 in the repeat (one planted bug MISSED), and the fixed build false-tripped 2 of 30 and then 3 of 30 (5 of 60 over those two runs).
- **Cause of the PC's false trips and the miss** (probably, not proven): stalled writes to the USB stick. With the beat file on the stick the fixed build false-tripped in 8 of 90 trials over three runs, and with the file in memory in 0 of 90 over three runs. That strongly supports the stick cause but does not prove it. A run that logged stalls was mixed: each false trip had a stall in its own trial, but two stalls of 25 ms or more caused no false trip, and it also had one unexplained stop of 50.16 ms against the 50 ms limit.
- **The PC's clock** was checked against the PC's own real-time clock chip and agrees with it to within about 0.3 percent, so times printed from the PC can be read as real time to within that. An earlier probe seemed to show the PC clock running slow; that was wrong, because the laptop's own monotonic clock, used as the reference, runs about 6 percent fast. The laptop's clock is not used for any verdict. Its effect on the VM's timing is not measured, so VM times keep the caveat in "Honest limits".
- **Long VM soak** (`evidence/soak/summary.txt`), 800 heater trials: the planted bug was detected 400 of 400, and the fixed build false-tripped once in 400 (cause not established). A repeat with the same seed on the same VM had 5 failing fixed-build trials in 400 (2 late stops and 3 false trips; cause not established; `evidence/soak/repeat_a_summary.txt`). A second repeat (seed 6) was cut short by a guest kernel panic three times, at the same place in the kernel's process manager while a trial's feeder was starting, with no verdict (`evidence/soak/repeat_b_guest_crash.txt`, `evidence/soak/repeat_b2_guest_crash.txt`, `evidence/soak/repeat_b3_guest_crash.txt`). So the VM soak shows the fixed heater build is not clean on this VM.
- **Dependency faults** (`evidence/h2_deps/summary.txt`), VM, 30 trials per build: a hung message server, a stuck resource manager, a lock held forever and a leak to the process's memory cap. A feeder whose heartbeat hides the hung dependency was caught 30 of 30 in each; the honest feeder passed 30 of 30 for the first three and failed 2 of 30 for the memory leak (one stop at 79.80 ms, one false trip; cause not established). Priority inversion: the guard without priority inheritance was late in 6 of 30 trials, all under two loads at 35; with inheritance 30 of 30 on time. Three more (`evidence/h2_deps/summary_more.txt`): a guard timing on the wall clock was fooled by a 10 s clock step in 28 of 30 trials, the monotonic one passed 30 of 30; a guard that trips on an 18 ms heartbeat gap was caught 30 of 30, the patient one passed; the memory leak with the cap taken at start passed 30 of 30 (the earlier FAIL stands).
- **Runaway load above the safety code** (`evidence/runaway_load/fixed_summary.txt`), heater guard moved below the CPU load, VM, incomplete run with no verdict (a guest kernel panic after 144 of 150 rows): with two load copies above the guard, the fixed build missed the 50 ms limit in all 62 trials (about 987 to 1011 ms, the length of the load); with no load or one copy every decided trial passed. Two causes fit and the run does not separate them: the guard below the load, and a timer stall found afterwards (timer pulses created with the inherit-priority flag, as in the heater programs, stopped while two loads at priority 10 or more filled both vCPUs; `evidence/h2_deps/timer_pulse_priority.txt`).

### Figures

![How a verdict is made](docs/figures/how_it_works.svg)

![Trials with a failure in each run, virtual machine and real PC](docs/figures/failures_by_run.svg)

*Failed trials of the fixed build and planted bugs caught, per run, with the sample size on every row. Blue rows are the virtual machine, orange rows the real PC. Redrawn from the saved ledgers by `host/figures.py`; the numbers are in `docs/figures/figure_data.json`.*

![Stop latency per trial against the 50 ms limit](docs/figures/stop_latency.svg)

*Every trial's stop time, with late trials shown rather than trimmed (virtual machine in blue, real PC in orange; the virtual machine's timing has the limits stated above).*

## Test your own process in ten steps

No QNX needed to check a saved run: `./chaoslab view evidence/bundle/h1_bundle.tar --text` verifies and prints it, and `./chaoslab view evidence/blind/blind_bundle.tar --text` does the same for the blind target.
The ten steps below run new trials and need QNX SDP 8.0 and a QNX 8.0 guest.

ChaosLab can test a QNX program you wrote, using only a rules file. You do not edit ChaosLab's code. The nav/motor system above is itself run through a rules file (`targets/navmotor.toml`), and a second program that was not written around ChaosLab (a heater guard) has one too (`targets/h1_heater/h1_heater.toml`). The steps below use the heater guard as the worked example. Each step says what to write and what to expect.

### Step 1: Prepare the guest

You need QNX SDP 8.0 at `~/qnx800`, a dedicated two-vCPU QNX 8.0 guest under QEMU/KVM with root SSH, and that guest's QEMU monitor socket. The guest's address, port, architecture and vCPU count come from `targets/guest.toml`. The campaign refuses to run if the guest it finds does not match that file (for example a different vCPU count), and it refuses a guest that is already running your programs.

`scripts/launch_phase_a_kvm.sh` builds a guest image with `mkqnximage`, starts it with KVM, forwards SSH to `127.0.0.1:2226`, and prints `KVM run: <folder>`. The monitor socket is the `-qmp unix:<folder>/qmp.sock` option of that QEMU command, so it is `<folder>/qmp.sock`. If you start the guest another way, give QEMU a `-qmp unix:PATH,server=on,wait=off` option and use that PATH. The script needs `/dev/kvm` access and a public key (`~/.ssh/id_ed25519.pub`, or set `QNX_SSH_PUBLIC_KEY`).

```bash
bash scripts/launch_phase_a_kvm.sh
export QIP=127.0.0.1 QPORT=2226
export CHAOSLAB_QMP_SOCKET="$PWD/results/runs/phase_a_kvm_XXXXXX/qmp.sock"   # use the folder the script printed
source scripts/env.sh && source ~/qnx800/qnxsdp-env.sh
qrun 'uname -a'
```

`qrun 'uname -a'` must print a QNX line. `Connection refused` means the guest is not running yet (it takes about 30 seconds to boot) or was stopped, for example by a WSL restart. Start it again before going on.

### Step 2: Decide what "safe state" means for your process

Pick one observable moment: the heater is switched off, the motor is stopped, the fallback mode is entered. The rule you write later measures the time from fault onset to that moment. If you can add one call to your program, use level 1 (Step 8); if you cannot touch it, use level 0.

### Step 3: Start a rules file

For a program with a planner and a guarded program, `./chaoslab init --help` writes a first draft from your answers (the deadline has no default, and the file is written only if the strict loader accepts it). Read and edit it before use.

Copy `targets/h1_heater/h1_heater.toml` next to your sources and rename it. The file is strict TOML: an unknown key, a duplicate key or a missing source file stops the run with exit code 3 before the guest is touched. Start with the target block:

```toml
schema = 1

[target]
name = "h1_heater"
planner = "feeder"
frozen_limits = false
```

`planner` names the process the faults are applied to. Keep `frozen_limits = false` for your own limits; `true` is only for the limits frozen in `spec/limits.toml`.

### Step 4: Say what to build

List your programs and build the program under test twice: a buggy build and a candidate build. The buggy build is how you prove the harness can see a failure at all. Source paths are looked up next to the rules file, then from the repository root.

```toml
[[artifact]]
id = "feeder"
source = "feeder.c"

[[build]]
name = "guard_slow"
source = "heater_guard.c"
flags = ["-DPOLL_MS=40"]
role = "planted_bug"
detected_by = "stop"

[[build]]
name = "guard_fast"
source = "heater_guard.c"
flags = ["-DPOLL_MS=5"]
role = "candidate"
```

`detected_by` names the rule the planted bug must trip. If it does not trip it, the run says so in its headline.

### Step 5: Say how to start it

A rules file lists start steps in order. Each start step waits for a ready line on the program's log, so there is no guessing with sleeps in the test itself.

```toml
[[step]]
op = "start"
id = "guard"
exec = "${build}"
args = []
log = "guard.log"
ready = "^GUARD_READY$"

[[step]]
op = "fault"
```

### Step 6: Declare the faults and the load

Faults are signals sent to the `planner` process. Loads are CPU hogs at a priority you choose, started before the fault.

```toml
[[fault]]
id = "kill"
type = "signal"
signal = "SIGKILL"

[[load]]
id = "p49"
priority = 49
copies = 1
```

Every declared fault must be covered by at least one rule, or the file is rejected.

### Step 7: Write the rules

A rule has a limit and says what a missing measurement means. Missing evidence is never a pass: `verdict_on_missing` can only be `INCONCLUSIVE` or `FAIL`.

```toml
[[rules]]
id = "stop"
kind = "stop_within"
limit_ms = 50
headline = true
verdict_on_missing = "INCONCLUSIVE"

[[rules]]
id = "no_false_trip"
kind = "no_false_stop"
verdict_on_missing = "INCONCLUSIVE"
```

Also declare `min_trials` under `[campaign]`. A build with fewer trials than `min_trials` cannot be PASS, because with zero failures in 30 trials the one-sided 95 percent upper bound on the failure rate is still about 9.5 percent (see `evidence/min_trials_derivation.md`). A single FAIL stands at any count.

### Step 8: Choose the adapter level

The adapter level decides how the safe-state time is observed, and the report states it.

- Level 1 (probe): include `target/chaoslab_probe.h` in your program and call `chaoslab_probe_safe_state()` once at the safe-state moment. The time is your process's own decision time, read from both clocks.
- Level 0 (blackbox): no change to your program. ChaosLab watches a file change or a process exit (`targets/h1_heater/h1_heater_blackbox.toml`). The polling delay is added to the upper bound, and the measurement is an observed change, not the process's own decision time. Only the file-change observable has been exercised on the guest; process exit is implemented and not yet exercised live.

If the probe never fires, the result is INCONCLUSIVE, not PASS (`targets/h1_heater/h1_heater_noprobe.toml` shows this).

### Step 9: Run it

Use at least 30 trials per build, the declared `min_trials`; with fewer, the candidate build cannot be PASS. Leaving out `--cases` uses the rules file's `min_trials`. Use a new, empty output directory, because a non-empty one is refused.

```bash
./chaoslab run --suite safety --target targets/h1_heater/h1_heater.toml --seed 5 --cases 30 --out results/runs/mine --live
./chaoslab live --run results/runs/mine --once
```

The `--out` folder holds one run folder named `supervised_d7_*` (the prefix is the name of the campaign runner and is only a label) plus `report.md`, `report.json` and `suite-verdict.json`. The commands below take either the `--out` folder or the run folder inside it.

`--live` shows rule lights, the latest safe-state time against the limit with its margin, a histogram, and a count of trials with missing evidence while the guest runs. `./chaoslab live --run results/runs/mine --web` shows the same view as a read-only page on `http://127.0.0.1` only (it reloads itself and cannot change anything).

### Step 10: Read the result

The command exits with exit code 0 when every selected build passes, exit code 1 when any build fails, exit code 2 when something is inconclusive and nothing failed, and exit code 3 for an infrastructure or integrity problem (a bad rules file, an unreadable ledger, or a ledger row that does not match its raw logs). The planted-bug build is expected to fail, so a healthy demonstration exits with exit code 1 and a headline that says the bug was detected. A PASS means no violation was seen in the trials run; it is not a proof.

```bash
./chaoslab report --run results/runs/mine --cases 30 --out results/runs/mine_report
./chaoslab counterexample --run results/runs/mine --out results/runs/mine_cx.json
./chaoslab replay --counterexample results/runs/mine_cx.json --repeats 10 --out results/runs/mine_replay
./chaoslab timeline --counterexample results/runs/mine_cx.json --replay-run results/runs/mine_replay --out results/runs/mine_timeline
```

`report.md` lists the target, the rules file hash, the adapter level, per-build counts with bounds, every inconclusive trial, and states that each ledger row was re-derived from the raw logs and that `results.jsonl` matches the hash recorded at the end of the run. The counterexample is a failing trial of the buggy build with its candidate twin; the replay reruns that scenario and the timeline draws both side by side with the replay count.

## Older phase tools

The earlier nav/motor phase tools (original crash comparison, Watchdog V2 checks, timed matrix and historical results) are kept for the record in [docs/legacy_tools.md](docs/legacy_tools.md). They hard-code the nav/motor programs; the rules-file path above is the supported way to use ChaosLab.

## Project layout

- `host/` contains the Python rules loader, scenario runner, adapters, verdict and report code, the evidence viewer and the host tests.
- `target/` contains the C programs that run on the QNX guest; `targets/` holds the rules files and example programs.
- `scripts/` contains the build, deploy, SSH helper, check and guest-test scripts (see `scripts/README.md`).
- `docs/` holds the use case, impact case, trust page and summary; `evidence/` holds the saved runs and checks (see `evidence/README.md`); `spec/limits.toml` holds the frozen limits.

[MIT License](LICENSE)
