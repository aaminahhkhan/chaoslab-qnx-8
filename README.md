# ChaosLab

ChaosLab tests whether a QNX 8.0 program reaches its safe state within a declared deadline when something goes wrong. It crashes or freezes your program on a real QNX target, under CPU load, and measures the time to the safe state with two independent clocks. It then gives a verdict (PASS, FAIL or INCONCLUSIVE) that anyone can re-derive from the saved raw logs. You describe your program in a rules file; you do not change ChaosLab.

![ChaosLab evidence view of a saved run: planted bug FAIL 30 of 30, fixed build PASS 30 of 30](evidence/bundle/h1_view.svg)

**Quick check** (no QNX, no guest, no SDK needed; Python 3.11 or newer):

```bash
./chaoslab view evidence/bundle/h1_bundle.tar --text
python3 -m unittest discover -s host/tests
```

The first command checks a SHA-256 manifest of 248 files, re-derives every verdict row from the raw trial logs, and prints the result above. It exits 3 with `INTEGRITY ERROR` if any file was changed. The second runs the host test suite. Then read the ten-step tutorial below.

**Honest limits.** Every measurement comes from a simulated plant on a QNX 8.0 guest in QEMU/KVM. Virtual-machine timing is not hardware timing: on this setup the watchdog's R2 rule (a tick later than 5 ms) fails about 2 in 100 scored fixed-build trials, and a controlled test showed that a busy host alone produces such late ticks while an idle host produced none in 36,300 ticks (`evidence/r2_investigation/README.txt`). A PASS means no violation was seen in the trials run, not proof. ChaosLab is not a certified tool and makes no certification, tool-qualification or worst-case-time claim.

Status: a CI workflow (`.github/workflows/ci.yml`) is set up to run the host suite and the claims check on every push; it has not run on GitHub yet. The C programs are built for x86_64 and aarch64, but only run on x86_64: no ARM hardware has been available. Real-hardware campaigns (an HP desktop booted from USB) are not done yet; see `evidence/hardware/README.txt`.

## Test your own process in ten steps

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

The `--out` folder holds one `supervised_d7_*` run folder plus `report.md`, `report.json` and `suite-verdict.json`. The commands below take either the `--out` folder or the run folder inside it.

`--live` shows rule lights, the latest safe-state time against the limit with its margin, a histogram, and a count of trials with missing evidence while the guest runs.

### Step 10: Read the result

The command exits with exit code 0 when every selected build passes, exit code 1 when any build fails, exit code 2 when something is inconclusive and nothing failed, and exit code 3 for an infrastructure or integrity problem (a bad rules file, an unreadable ledger, or a ledger row that does not match its raw logs). The planted-bug build is expected to fail, so a healthy demonstration exits with exit code 1 and a headline that says the bug was detected. A PASS means no violation was seen in the trials run; it is not a proof.

```bash
./chaoslab report --run results/runs/mine --cases 30 --out results/runs/mine_report
./chaoslab counterexample --run results/runs/mine --out results/runs/mine_cx.json
./chaoslab replay --counterexample results/runs/mine_cx.json --repeats 10 --out results/runs/mine_replay
./chaoslab timeline --counterexample results/runs/mine_cx.json --replay-run results/runs/mine_replay --out results/runs/mine_timeline
```

`report.md` lists the target, the rules file hash, the adapter level, per-build counts with bounds, every inconclusive trial, and states that each ledger row was re-derived from the raw logs and that `results.jsonl` matches the hash recorded at the end of the run. The counterexample is a failing trial of the buggy build with its candidate twin; the replay reruns that scenario and the timeline draws both side by side with the replay count.

## Legacy phase tools

The rest of this file documents the earlier phase tools (the original crash comparison, Watchdog V2 checks, the timed matrix and the historical results). They hard-code the nav/motor programs and are kept for the record; the rules-file path above is the supported way to use ChaosLab.

## Run the original crash comparison

Use Bash, Python 3, an SSH client, QNX SDP 8.0 at `~/qnx800`, and an x86-64 QNX 8.0 QEMU guest with working root SSH access. Run the following from the repository root in Ubuntu. The guest's address, port, architecture and expected vCPU count are read from `targets/guest.toml`; `QIP` and `QPORT` in the environment override the address and port. `arch` (`x86_64` or `aarch64`) chooses the QNX compiler variant, and `scripts/build.sh` writes to `build/<arch>/`. The aarch64 build is compiled with the same warning flags but never run, because no ARM hardware is available; every result here comes from the x86_64 QEMU/KVM guest. Run `python3 host/preflight.py` to check Python (3.11 or newer), the SDK and ssh before anything else.

Use a dedicated test guest. The deployment and harness reuse ChaosLab paths under `/tmp`, including the deployed binaries, `motor.csv`, and `nav.pid`. Copy any guest results you want to retain before starting.

```bash
source scripts/env.sh
qrun 'uname -a'
bash scripts/build.sh
bash scripts/deploy.sh

mkdir -p results/runs
fixed_run=$(mktemp -d results/runs/demo_fixed_XXXXXX)
python3 host/chaoslab.py --build motor_fixed --n 5 --seed 42 \
    --faults kill --repro 0 --out "$fixed_run"

buggy_run=$(mktemp -d results/runs/demo_buggy_XXXXXX)
python3 host/chaoslab.py --build motor_buggy --n 5 --seed 42 \
    --faults kill --repro 0 --out "$buggy_run"
```

The fixed demo uses a 30 ms stale timeout. The deliberately buggy demo uses 100 ms and is expected to report violations against the **50 ms** crash-to-STOP requirement. The harness returns a nonzero exit status for a violation or measurement error. Read the individual verdicts and CSV to distinguish the two.

## Build and check Watchdog V2

The automated comparison above supports the original motor builds. The following separate test builds Watchdog V2 and records a short no-fault trace. It uses the `nav` and `inject` programs deployed above. Run it on an idle test guest, with no other motor or navigation process active.

```bash
(
    set -e
    source ~/qnx800/qnxsdp-env.sh
    source scripts/env.sh
    mkdir -p build results/runs
    qcc -Vgcc_ntox86_64 -Wall -Wextra -O2 -Itarget \
        -DSTALE_TIMEOUT_MS=30 -o build/motor_watchdog_v2 target/motor_watchdog_v2.c
    qpush build/motor_watchdog_v2 /tmp/motor_watchdog_v2

    run_dir=$(mktemp -d results/runs/demo_watchdog_v2_XXXXXX)
    guest_dir="/tmp/${run_dir##*/}"
    qrun "mkdir '$guest_dir'"
    qrun '
set -e
guest_dir="/tmp/'"${run_dir##*/}"'"
for name in motor.csv nav.pid; do
    if [ -e "/tmp/$name" ]; then
        mv "/tmp/$name" "$guest_dir/$name"
    fi
done
/tmp/motor_watchdog_v2 &
motor_pid=$!
trap "kill $motor_pid 2>/dev/null || true" EXIT
sleep 1
kill -0 "$motor_pid"
/tmp/nav &
nav_pid=$!
trap "kill $nav_pid $motor_pid 2>/dev/null || true" EXIT
sleep 15
kill -0 "$nav_pid"
/tmp/inject shutdown
wait "$motor_pid"
kill "$nav_pid" 2>/dev/null || true
wait "$nav_pid" 2>/dev/null || true
trap - EXIT
wc -lc /tmp/motor.csv
'
    qpull /tmp/motor.csv "$run_dir/motor.csv"
    test -s "$run_dir/motor.csv"
    printf 'Saved %s/motor.csv\n' "$run_dir"
    awk -F, 'NR > 1 {count[$2]++}
        END {for (event in count) print event, count[event]}' "$run_dir/motor.csv" | sort
)
```

A clean short baseline has navigation commands (`CMD_RX`), watchdog ticks (`TICK_LATE`), a transition to RUNNING (`RESUME`), and zero unexpected `STOP` events. The 60-second R4 test uses a longer observation window.

## Run the timed fault and load matrix

To repeat the timed crash and freeze matrix on the isolated Watchdog V2 candidate, use a dedicated, idle QNX guest with `/tmp/load_marker` deployed. The script builds the candidate and the timed helpers for QNX, stages them in a fresh guest directory, and saves each terminal log and motor CSV.

```bash
bash scripts/run_matrix_smoke.sh
```

Use the run directory printed by the script to generate the Markdown report and both graphs. The report records how many trial rows were completed and separates rule failures from trials with invalid or missing evidence.

```bash
run=results/runs/matrix_timed_REPLACE_WITH_PRINTED_SUFFIX
python3 host/matrix_report.py "$run/watchdog_v2/results.csv" --out "$run/report"
```

Pass `--replay` to `host/matrix.py` with a saved `counterexample_R1.json` or `counterexample_R2.json` to repeat the exact fault, load, and jitter. Use the same build, guest helper directory, and candidate setting as the original run. The default replay count is ten, and `--out` takes a fresh directory.

## Selected QNX results (historical builds)

The supervised D7 runner stages the pulse-driven motor, navigation, armed injector and independent actuator supervisor on the dedicated two-vCPU KVM profile. It records the motor's STOP and the supervisor's SAFE_ESTOP separately, with fault-onset and stop clock brackets. The runner writes a new schedule and ledger under `results/runs/` and archives each guest trial before reclaiming its files.

```bash
export CHAOSLAB_QMP_SOCKET=/path/to/the/dedicated/qmp.sock
bash scripts/run_supervised_campaign.sh
bash scripts/run_p7_matrix.sh
```

Run `python3 host/campaign_inventory.py RUN_DIR NEW_AUDIT_DIR` to reconcile the completed D7 ledger to the guest archives. The exported `stops.csv` includes both fault-clock brackets, both STOP clocks, latency intervals and the event's ordering relative to the fault. The JSON summary retains inconclusive trials and their reasons.

The historical measurements below belong to earlier build profiles and earlier binaries (before the C-2 and C-8 fixes); they are not re-measured with the current binaries. Raw CSVs remain in the local evidence archive.

| Experiment | Observation |
|---|---|
| Original motor under CPU contention | Still RUNNING through a **14,371.781 ms** command gap, with zero recorded STOPs. [Counterexample](results/runs/r2_v2_marked_load49_01/counterexample_starvation.json) |
| Watchdog V1 under contention | A shorter interruption caused a **151.042 ms** STOP delay, exceeding the 50 ms comparison limit. |
| Watchdog V2, short contention pulse | A **170.686 ms** command gap produced one STOP **38.031 ms** after the last command. |
| Watchdog V2, traced run without injected faults | A **53.652 ms** command gap produced an unexpected STOP **53.170 ms** after the last command. |

Crash and freeze latency uses the injector's target-side fault timestamp. Contention rows measure from the last command to STOP. Watchdog V2 passed the tested unloaded crash and freeze cases. Late watchdog ticks and the unexpected STOP remain open findings. These measurements describe a simulated motor running on QNX in QEMU/WSL.

## Project layout

- `host/` contains the Python scenario runner, rules loader, adapters, verdict and report code, and the evidence viewer.
- `host/` contains the Python scenario runner, CSV analyzer, and plotting script.
- `scripts/` contains the build, deploy, SSH helper, and manual stop-test scripts.

[MIT License](LICENSE)
