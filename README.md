# ChaosLab

ChaosLab injects faults into a simulated navigation and motor system on **QNX 8.0**. It measures how long the motor takes to stop, checks watchdog timing, and saves event traces and counterexamples. The experiments run on an x86-64 QNX guest in QEMU under Ubuntu/WSL.

Navigation sends commands approximately every 10 ms using QNX message passing. The Watchdog V2 motor checks for stale commands from a separate FIFO thread, with a 30 ms stale timeout. The injector and motor record timestamps using the guest's monotonic clock. The host orchestrates tests and reads the traces.

## Run the original crash comparison

Use Bash, Python 3, an SSH client, QNX SDP 8.0 at `~/qnx800`, and an x86-64 QNX 8.0 QEMU guest with working root SSH access. Run the following from the repository root in Ubuntu. Set `QIP` to your guest's address before running the commands. The helper defaults to `192.168.122.163`.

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

## Selected QNX results

| Experiment | Observation |
|---|---|
| Original motor under CPU contention | Still RUNNING through a **14,371.781 ms** command gap, with zero recorded STOPs. [Counterexample](results/runs/r2_v2_marked_load49_01/counterexample_starvation.json) · [CSV](results/runs/r2_v2_marked_load49_01/motor.csv) |
| Watchdog V1 under contention | A shorter interruption caused a **151.042 ms** STOP delay, exceeding the 50 ms comparison limit. [CSV](results/runs/watchdog_v1_load49_01/motor.csv) |
| Watchdog V2, short contention pulse | A **170.686 ms** command gap produced one STOP **38.031 ms** after the last command. [CSV](results/runs/watchdog_v2_pulse150_3GtzeC/motor.csv) · [Load log](results/runs/watchdog_v2_pulse150_3GtzeC/terminal.log) |
| Watchdog V2, traced run without injected faults | A **53.652 ms** command gap produced an unexpected STOP **53.170 ms** after the last command. [CSV](results/runs/watchdog_v2_scheduler_nofault_BGnYcd/motor.csv) |

Crash and freeze latency uses the injector's target-side fault timestamp. Contention rows measure from the last command to STOP. Watchdog V2 passed the tested unloaded crash and freeze cases, but late watchdog ticks and the unexpected STOP remain open findings. Automatic navigation recovery and the full scenario campaign are pending. These measurements describe a simulated motor running on QNX in QEMU/WSL.

## Project layout

- `target/` contains the QNX motor revisions, navigation, injector, and timing and load utilities.
- `host/` contains the Python scenario runner, CSV analyzer, and plotting script.
- `scripts/` contains the build, deploy, SSH helper, and manual stop-test scripts.

[MIT License](LICENSE)
