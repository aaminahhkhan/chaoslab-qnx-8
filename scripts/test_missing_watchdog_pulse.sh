#!/usr/bin/env bash
# Exercise the missing-pulse timeout with the simulated motor running.
set -e -o pipefail
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
source ~/qnx800/qnxsdp-env.sh
source scripts/env.sh
run=$(mktemp -d results/runs/pulse_failure_XXXXXX)
guest="/tmp/${run##*/}"
echo "$run"
qrun "set -e; uname -a; pidin info; df -k /tmp; mkdir '$guest'" | tee "$run/environment.log"

# Mutate a copy, leaving the normal timer path unchanged.
sed 's/^    if (TimerSettime(g_tick_timer, TIMER_ABSTIME, /    static unsigned armed;\n    if (++armed != 200 \&\& TimerSettime(g_tick_timer, TIMER_ABSTIME, /' \
    target/motor_watchdog_v2.c > "$run/missing_pulse.c"
grep -q '++armed != 200' "$run/missing_pulse.c"
sed 's|"/tmp/nav.pid"|"nav.pid"|' target/nav.c > "$run/nav.c"
for entry in "control:target/motor_watchdog_v2.c" "missing_pulse:$run/missing_pulse.c"; do
    name=${entry%%:*}
    qcc "$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -O2 -Itarget -DCHAOSLAB_PULSE_WATCHDOG \
        '-DLOG_PATH="motor.csv"' -o "$run/$name" "${entry#*:}"
    qpush "$run/$name" "$guest/$name"
done
qcc "$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -O2 -Itarget -o "$run/nav" "$run/nav.c"
qcc "$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -O2 -Itarget -o "$run/inject" target/inject.c
qpush "$run/nav" "$guest/nav"
qpush "$run/inject" "$guest/inject"

for name in control missing_pulse; do
    qrun "cd '$guest' && mkdir '$name-run' && cd '$name-run' && CASE='$name' sh -s" <<'EOF' | tee "$run/$name.log"
set -e
processes=$(pidin ar)
if printf '%s\n' "$processes" | awk '$2 ~ /\/(motor[^/ ]*|nav|hog[^/ ]*|control|missing_pulse)$/ {found=1} END {exit !found}'; then
    echo "Dedicated guest must be idle for this test" >&2
    exit 1
fi
motor= nav=
cleanup() {
    for child in $nav $motor; do kill "$child" 2>/dev/null || true; done
}
trap cleanup EXIT
../"$CASE" > motor.log 2>&1 &
motor=$!
sleep 1
../nav > nav.log 2>&1 &
nav=$!
sleep 2
kill -0 "$motor"
kill -0 "$nav"
reply=0 motor_status=0
../inject shutdown || reply=$?
wait "$motor" || motor_status=$?
motor=
printf 'shutdown_status=%s motor_exit=%s\n' "$reply" "$motor_status"
cat motor.log
test -s motor.csv
EOF
    qpull "$guest/$name-run/motor.csv" "$run/$name.csv"
done

python3 - "$run" <<'PY' | tee "$run/verification.log"
from pathlib import Path
import csv
import sys

root = Path(sys.argv[1])

def evidence(name):
    with (root / f"{name}.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    return rows, (root / f"{name}.log").read_text()

control, log = evidence("control")
assert "shutdown_status=0 motor_exit=0" in log, log
assert any(row["event"] == "RESUME" for row in control), "Control never ran"
assert all(row["event"] not in {"STOP", "WATCHDOG_ERROR"} for row in control), "Unexpected stop or watchdog error in control"
print("Control ran and shut down normally.")

fault, log = evidence("missing_pulse")
assert "shutdown_status=1 motor_exit=1" in log, log
transitions = [row for row in fault if row["event"] in {"RESUME", "STOP", "WATCHDOG_ERROR"}]
assert [row["event"] for row in transitions] == ["RESUME", "STOP", "WATCHDOG_ERROR"], transitions
_, stop, error = transitions
elapsed = int(stop["t_ns"]) - int(error["b"])
assert int(error["a"]) != 0 and 0 <= elapsed <= 50_000_000, (error, elapsed)
print(f"Missing pulse stopped a running motor {elapsed / 1e6:.3f} ms after the omitted tick deadline. "
      "The watchdog latched the error, refused to resume, and returned failure.")
PY

