#!/usr/bin/env bash
set -e -o pipefail
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
profile=${1:-quiet}
timer_mode=${3:-sleep}
case "$timer_mode" in
    sleep|hrt|counter) ;;
    *) echo "Reference timer mode must be sleep, hrt, or counter" >&2; exit 2 ;;
esac
case "$profile" in
    quiet) priority=0 ;;
    p10) priority=10 ;;
    p49|p49x2) priority=49 ;;
    *) echo "Usage: $0 [quiet|p10|p49|p49x2] [quiet-baseline.json] [sleep|hrt|counter] [delay-ms|all]" >&2; exit 2 ;;
esac
delay_cell=${4:-all}
case "$delay_cell" in
    all|5|10|20|40|80|120|160|200) ;;
    *) echo "Invalid D1 delay cell" >&2; exit 2 ;;
esac
source ~/qnx800/qnxsdp-env.sh
source scripts/env.sh

run=$(mktemp -d results/runs/d1_calibration_XXXXXX)
guest="/tmp/${run##*/}"
echo "$run"
PYTHONDONTWRITEBYTECODE=1 python3 host/run_fingerprint.py "$run/environment.json"
{
    printf 'Profile: %s\n' "$profile"
    uname -a
    qrun "set -e; uname -a; pidin info; df -k /tmp; mkdir '$guest'"
} | tee "$run/setup.log"
if [[ "$profile" == p49 || "$profile" == p49x2 ]] && [[ $(grep -c '^Processor[0-9]' "$run/setup.log") -lt 2 ]]; then
    echo "The priority-49 profiles require at least two guest vCPUs" >&2
    exit 1
fi
qcc "$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -O2 -Itarget -o "$run/d1_reference" target/d1_reference.c
qrun "cat > '$guest/d1_reference' && chmod 700 '$guest/d1_reference'" < "$run/d1_reference"

if [[ "$profile" == p49x2 ]]; then
    for helper in hog_ms clock_echo; do
        qcc "$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -O2 -Itarget -o "$run/$helper" "target/$helper.c"
        qpush "$run/$helper" "$guest/$helper"
    done
elif (( priority > 0 )); then
    qcc "$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -O2 -Itarget -o "$run/hog" target/hog.c
    qrun "cat > '$guest/hog' && chmod 700 '$guest/hog'" < "$run/hog"
fi

sha256sum "$run"/d1_reference "$run"/clock_echo "$run"/hog_ms 2>/dev/null > "$run/loaded-binaries.sha256" || [[ "$profile" != p49x2 ]]
qrun "cd '$guest' && D1_PROFILE='$profile' D1_PRIORITY='$priority' D1_TIMER='$timer_mode' D1_CELL='$delay_cell' sh -s" <<'EOF' | tee "$run/terminal.log"
set -e
if pidin ar | awk '$2 ~ /\/(motor[^/ ]*|nav|hog[^/ ]*|tracelogger|d1_reference)$/ {found=1} END {exit !found}'; then
    echo "Dedicated guest must be idle before calibration" >&2
    exit 1
fi
server=
worker=
pair_workers=
cleanup() {
    if [ -n "$server" ]; then kill "$server" 2>/dev/null || true; fi
    if [ -n "$worker" ]; then kill "$worker" 2>/dev/null || true; fi
    for load_pid in $pair_workers; do kill "$load_pid" 2>/dev/null || true; done
}
trap cleanup EXIT
if [ "$D1_PROFILE" = p49x2 ]; then
    echo "D1 load profile: p49x2"
elif [ "$D1_PRIORITY" -gt 0 ]; then
    echo "D1 load profile: $D1_PROFILE"
    ./hog "$D1_PRIORITY" 60 > load.log 2>&1 &
    worker=$!
fi
echo "D1 timer mode: $D1_TIMER"
if [ "$D1_CELL" != all ]; then
    echo "D1 diagnostic cell: $D1_CELL"
    set -- "$D1_CELL"
else
    set -- 10 5 20 40 80 120 160 200
fi
for delay in "$@"; do
    if [ "$D1_PROFILE" = p49x2 ]; then
        on -p 50f ./d1_reference server "$delay" "$D1_TIMER" > "server-$delay.log" 2>&1 &
    else
        ./d1_reference server "$delay" "$D1_TIMER" > "server-$delay.log" 2>&1 &
    fi
    server=$!
    sleep 1
    kill -0 "$server"
    trial=1
    while [ "$trial" -le 10 ]; do
        printf 'Attempt delay_ms=%s trial=%s
' "$delay" "$trial"
        if [ "$D1_PROFILE" = p49x2 ]; then
            now=$(printf 'now\n' | ./clock_echo)
            load_start=$((now + 250000000))
            ./hog_ms 49 1000 "$load_start" 1 > load-1.log 2>&1 &
            pair_workers=$!
            ./hog_ms 49 1000 "$load_start" 2 > load-2.log 2>&1 &
            pair_workers="$pair_workers $!"
            on -p 55f ./d1_reference mark-gated
            for load_pid in $pair_workers; do wait "$load_pid"; done
            pair_workers=
        else
            ./d1_reference mark
        fi
        ./d1_reference dump
        printf 'D1 %s %s\n' "$delay" "$trial"
        cat chaos_d1.csv
        if [ "$D1_PROFILE" = p49x2 ]; then
            cat load-1.log load-2.log
        fi
        trial=$((trial + 1))
    done
    ./d1_reference shutdown
    wait "$server"
    server=
done
if [ -n "$worker" ]; then
    wait "$worker"
    worker=
    cat load.log
fi
EOF
report_args=()
if [[ -n "${2:-}" ]]; then report_args=(--frozen-baseline --quiet-baseline "$2"); fi
python3 host/d1_calibration.py "$run/terminal.log" --out "$run/d1.json" "${report_args[@]}"
