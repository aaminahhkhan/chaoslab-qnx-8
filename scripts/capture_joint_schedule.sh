#!/usr/bin/env bash
set -e -o pipefail
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
source ~/qnx800/qnxsdp-env.sh
source scripts/env.sh
helpers=${1:?pass the guest directory for the trace-enabled watchdog}
pid=${2:?pass the QEMU host PID}
count=${3:-6}
warmup=${4:-1}
probe_ms=${5:-0}

run=$(mktemp -d results/runs/joint_schedule_XXXXXX)
guest="/tmp/${run##*/}"
echo "$run"
{
    qrun "df -k /tmp"
    qcc "$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -O2 -Itarget -o "$run/clock_echo" target/clock_echo.c
    qrun "mkdir '$guest'"
    qrun "cat > '$guest/clock_echo' && chmod 700 '$guest/clock_echo'" < "$run/clock_echo"
    status=0
    PYTHONDONTWRITEBYTECODE=1 python3 host/schedule_capture.py --pid "$pid" \
        --out "$run/capture" --helpers "$helpers" --clock-echo "$guest/clock_echo" \
        --n "$count" --warmup "$warmup" --probe-ms "$probe_ms" "${@:6}" ||
        status=$?
    for trace in "$run"/capture/*/scheduler.kev; do
        if [[ -f "$trace" ]]; then
            "$QNX_HOST/usr/bin/traceprinter" -f "$trace" > "${trace%.kev}.txt"
        fi
    done
    exit "$status"
} 2>&1 | tee "$run/terminal.log"
