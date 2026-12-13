#!/usr/bin/env bash
# Exercise actual QNX startup denial and send/reply block states.
set -eo pipefail
source ~/qnx800/qnxsdp-env.sh
source scripts/env.sh
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
out=$(mktemp -d results/runs/phase_b_target_XXXXXX)
guest="/tmp/${out##*/}"
printf '%s\n' "$out"
PYTHONDONTWRITEBYTECODE=1 python3 host/run_fingerprint.py "$out/environment.json"
sha256sum spec/limits.toml > "$out/limits.sha256"
qrun "mkdir '$guest'"
sdk=("$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -Werror -O2)
wrap=(-Wl,--wrap=pthread_setschedparam -Wl,--wrap=name_open -Wl,--wrap=name_attach)
mkdir "$out/source-reference"
git archive b9251c6 target | tar -x -C "$out/source-reference"
historical="$out/source-reference/target"
for target in nav inject motor_watchdog_v2 load_marker; do
    qcc "${sdk[@]}" -Itarget "${wrap[@]}" -o "$out/denied-$target" \
        "target/$target.c" target/tests/phase_b_denied_priority.c
    qpush "$out/denied-$target" "$guest/denied-$target"
    qcc "${sdk[@]}" -Itarget -o "$out/$target" "target/$target.c"
    qpush "$out/$target" "$guest/$target"
done
for target in nav inject; do
    qcc "${sdk[@]}" "-I$historical" "${wrap[@]}" -o "$out/historical-$target" \
        "$historical/$target.c" target/tests/phase_b_denied_priority.c
    qpush "$out/historical-$target" "$guest/historical-$target"
done
qcc "${sdk[@]}" -Itarget -o "$out/ipc-timeout" target/tests/phase_b_ipc_timeout.c
qpush "$out/ipc-timeout" "$guest/ipc-timeout"
qcc "${sdk[@]}" -Itarget -o "$out/hog_ms" target/hog_ms.c
qpush "$out/hog_ms" "$guest/hog_ms"
for file in "$out"/{denied-*,historical-*,ipc-timeout,nav,inject,motor_watchdog_v2,load_marker,hog_ms}; do
    qpull "$guest/${file##*/}" "$file.deployed"
    cmp "$file.deployed" "$file"
done
sha256sum "$out"/*.deployed > "$out/deployed.sha256"

check_denial() {
    local binary=$1 expected=$2
    shift 2
    local rc=0
    timeout 8 ssh -oBatchMode=yes -oStrictHostKeyChecking=yes -p "$QPORT" "root@$QIP" \
        "cd '$guest'; './$binary' $*" > "$out/$binary.log" 2>&1 || rc=$?
    printf 'exit=%s expected=%s\n' "$rc" "$expected" >> "$out/$binary.log"
    [[ $rc == "$expected" ]]
    grep -q 'SCHED_FIFO denied' "$out/$binary.log"
    if [[ $expected == 42 ]]; then
        grep -q 'IPC reached despite scheduling denial' "$out/$binary.log"
    else
        ! grep -q 'IPC reached' "$out/$binary.log"
    fi
}
check_denial historical-nav 42
check_denial historical-inject 42 dump
check_denial denied-nav 1
check_denial denied-inject 1 dump
check_denial denied-motor_watchdog_v2 1
check_denial denied-load_marker 1 start
for state in send reply; do
    timeout 10 ssh -oBatchMode=yes -oStrictHostKeyChecking=yes -p "$QPORT" "root@$QIP" \
        "cd '$guest'; ./ipc-timeout '$state'" | tee "$out/ipc-$state.log"
done
printf '%s\n' "$guest" > "$out/guest-path.txt"

# Preserve a native fault and STOP clock pair from the same deployed inputs.
qrun "cd '$guest' && mkdir runtime && cd runtime && sh -s" <<'EOF' | tee "$out/runtime.log"
set -e
motor= nav=
cleanup() {
    for child in $nav $motor; do kill -KILL "$child" 2>/dev/null || true; done
}
trap cleanup EXIT
mvdir=$(pwd)
if pidin ar | awk '$2 ~ /\/(motor[^/ ]*|nav|hog[^/ ]*)$/ {found=1} END {exit !found}'; then
    echo "Dedicated guest must be idle for the runtime test" >&2
    exit 1
fi
../motor_watchdog_v2 > motor.log 2>&1 &
motor=$!
sleep 1
../nav > nav.log 2>&1 &
nav=$!
sleep 1
../inject freeze "$nav" 9900
sleep 1
../inject shutdown
wait "$motor"
motor=
cat motor.log nav.log
cp /tmp/motor.csv "$mvdir/motor.csv"
EOF
mkdir "$out/runtime"
cp "$out/runtime.log" "$out/runtime/terminal.log"
qpull "$guest/runtime/motor.csv" "$out/runtime/motor.csv"
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=host python3 host/dual_clock.py "$out/runtime" | tee "$out/runtime/dual-clock.json"
