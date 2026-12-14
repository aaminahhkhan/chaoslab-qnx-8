# Earlier phase tools (kept for the record)

These hard-code the nav/motor programs and are not the supported way to use ChaosLab; see the README for the rules-file path. Paths are relative to the repository root.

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

A clean short baseline has navigation commands (`CMD_RX`), watchdog ticks (`TICK_LATE`), a transition to RUNNING (`RESUME`), and zero unexpected `STOP` events. A separate 60-second test uses a longer observation window.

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

The supervised campaign runner stages the pulse-driven motor, navigation, armed injector and independent actuator supervisor on the dedicated two-vCPU KVM profile. It records the motor's STOP and the supervisor's SAFE_ESTOP separately, with fault-onset and stop clock brackets. The runner writes a new schedule and ledger under `results/runs/` and archives each guest trial before reclaiming its files.

```bash
export CHAOSLAB_QMP_SOCKET=/path/to/the/dedicated/qmp.sock
bash scripts/run_supervised_campaign.sh
bash scripts/run_p7_matrix.sh
```

Run `python3 host/campaign_inventory.py RUN_DIR NEW_AUDIT_DIR` to reconcile the completed campaign ledger to the guest archives. The exported `stops.csv` includes both fault-clock brackets, both STOP clocks, latency intervals and the event's ordering relative to the fault. The JSON summary retains inconclusive trials and their reasons.

The historical measurements below belong to earlier build profiles and earlier binaries (before the C review fixes to the motor, robot and supervisor programs: the ignored `TimerTimeout` result and the 64-bit receive ids, see `evidence/c_audit/review.md`); they are not re-measured with the current binaries. Raw CSVs remain in the local evidence archive.

| Experiment | Observation |
|---|---|
| Original motor under CPU contention | Still RUNNING through a **14,371.781 ms** command gap, with zero recorded STOPs. Counterexample file `counterexample_starvation.json` (in the original local run folder, which is not tracked in this repository) |
| Watchdog V1 under contention | A shorter interruption caused a **151.042 ms** STOP delay, exceeding the 50 ms comparison limit. |
| Watchdog V2, short contention pulse | A **170.686 ms** command gap produced one STOP **38.031 ms** after the last command. |
| Watchdog V2, traced run without injected faults | A **53.652 ms** command gap produced an unexpected STOP **53.170 ms** after the last command. |

Crash and freeze latency uses the injector's target-side fault timestamp. Contention rows measure from the last command to STOP. Watchdog V2 passed the tested unloaded crash and freeze cases. Late watchdog ticks and the unexpected STOP remain open findings. These measurements describe a simulated motor running on QNX in QEMU/WSL.

