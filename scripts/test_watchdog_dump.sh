#!/usr/bin/env bash
# Use with the isolated candidate directory printed by run_matrix_smoke.sh.
set -e -o pipefail
source scripts/env.sh
helpers=${1:?pass the staged /tmp/matrix_timed_* directory}
[[ $helpers =~ ^/tmp/matrix_timed_[[:alnum:]]+$ ]]
run=$(mktemp -d results/runs/watchdog_dump_XXXXXX)
guest="/tmp/${run##*/}"
echo "$run"
qrun "mkdir '$guest' && cd '$guest' && sh -s '$helpers'" <<'EOF' | tee "$run/terminal.log"
set -e
helpers=$1
if pidin ar | awk '$1 ~ /^[0-9]+$/ && $2 ~ /^(\/data\/var)?\/tmp\/(matrix_timed_[^/ ]+\/)?(nav|motor[^/ ]*|hog[^/ ]*)$/ {found=1} END {exit !found}'; then
    echo "Existing ChaosLab processes" >&2
    exit 1
fi
for name in motor.csv nav.pid; do
    if [ -e "/tmp/$name" ]; then mv "/tmp/$name" "previous-$name"; fi
done
motor= nav=
cleanup() {
    for child in $nav $motor; do kill -KILL "$child" 2>/dev/null || true; done
}
trap cleanup EXIT
"$helpers/motor_watchdog_v2" > motor.log 2>&1 &
motor=$!
sleep 1
"$helpers/nav" > nav.log 2>&1 &
nav=$!
sleep 2
test "$(cat /tmp/nav.pid)" = "$nav"
"$helpers/inject" dump
cp /tmp/motor.csv live.csv
sleep 61
"$helpers/inject" freeze "$nav" 0
sleep 1
kill -CONT "$nav"
sleep 1
"$helpers/inject" shutdown
wait "$motor"
motor=
cp /tmp/motor.csv final.csv
EOF
qpull "$guest/live.csv" "$run/live.csv"
qpull "$guest/final.csv" "$run/final.csv"
