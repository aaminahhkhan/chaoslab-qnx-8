#!/usr/bin/env bash
# Replay a saved counterexample with a trace-enabled Watchdog V2 build.
set -e -o pipefail
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
source ~/qnx800/qnxsdp-env.sh
source scripts/env.sh
candidate=${1:?pass the original candidate build directory}
example=${2:?pass the saved counterexample JSON}
count=${3:-3}
launcher=${4:-default}
timer_mode=${CHAOSLAB_WATCHDOG_TIMER:-sleep}
timer_flags=()
case "$timer_mode" in
    sleep) ;;
    pulse) timer_flags=(-DCHAOSLAB_PULSE_WATCHDOG) ;;
    *) echo "Use watchdog timer sleep or pulse for this replay" >&2; exit 2 ;;
esac
watchdog_priority=${CHAOSLAB_WATCHDOG_PRIORITY:-50}
case "$watchdog_priority" in
    50|60) ;;
    *) echo "Use watchdog priority 50 or 60 for this replay" >&2; exit 2 ;;
esac
case "$launcher" in
    default|fifo51) ;;
    *) echo "Usage: $0 CANDIDATE COUNTEREXAMPLE [COUNT] [default|fifo51]" >&2; exit 2 ;;
esac

run=$(mktemp -d results/runs/matrix_timed_XXXXXX)
guest="/tmp/${run##*/}"
echo "$run"
{
    printf 'Requested watchdog FIFO priority: %s\n' "$watchdog_priority"
    printf '%s\n' "$watchdog_priority" > "$run/watchdog-priority"
    printf '%s\n' "$timer_mode" > "$run/watchdog-timer"
    qcc "$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -O2 -Itarget -DCHAOSLAB_TRACE_WATCHDOG \
        -DWATCHDOG_PRIO="$watchdog_priority" "${timer_flags[@]}" \
        -o "$run/motor_watchdog_v2" target/motor_watchdog_v2.c
    qrun "mkdir '$guest'"
    for helper in nav hog_ms inject; do
        qpush "$candidate/$helper" "$guest/$helper"
    done
    qpush "$run/motor_watchdog_v2" "$guest/motor_watchdog_v2"
    status=0
    PYTHONDONTWRITEBYTECODE=1 python3 host/matrix.py --build motor_watchdog_v2 \
        --out "$run/replay" --helpers "$guest" --candidate --scheduler --launcher "$launcher" \
        --n "$count" --replay "$example" || status=$?
    for trace in "$run"/replay/*/scheduler.kev; do
        if [[ -f "$trace" ]]; then
            "$QNX_HOST/usr/bin/traceprinter" -f "$trace" > "${trace%.kev}.txt"
        fi
    done
    exit "$status"
} 2>&1 | tee "$run/terminal.log"
