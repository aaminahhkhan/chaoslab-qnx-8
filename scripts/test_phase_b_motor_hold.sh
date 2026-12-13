#!/usr/bin/env bash
# Probe the boundary of same-process watchdog independence with a held motor.
set -eo pipefail
source ~/qnx800/qnxsdp-env.sh
source scripts/env.sh
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
out=$(mktemp -d results/runs/phase_b_supervision_XXXXXX)
guest="/tmp/${out##*/}"
printf '%s\n' "$out"
PYTHONDONTWRITEBYTECODE=1 python3 host/run_fingerprint.py "$out/environment.json"
qrun "mkdir '$guest'"
sdk=("$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -Werror -O2 -Itarget)
qcc "${sdk[@]}" '-DLOG_PATH="motor.csv"' -o "$out/motor" target/motor_watchdog_v2.c
for binary in nav inject clock_echo; do
    qcc "${sdk[@]}" -o "$out/$binary" "target/$binary.c"
done
for binary in motor nav inject clock_echo; do
    qpush "$out/$binary" "$guest/$binary"
    qpull "$guest/$binary" "$out/$binary.deployed"
    cmp "$out/$binary" "$out/$binary.deployed"
done
sha256sum spec/limits.toml "$out"/*.deployed > "$out/deployed.sha256"
qrun "cd '$guest' && sh -s" <<'EOF' | tee "$out/control.log"
set -e
motor= nav=
cleanup() {
    if [ -n "$motor" ]; then kill -CONT "$motor" 2>/dev/null || :; fi
    for child in $nav $motor; do kill -KILL "$child" 2>/dev/null || :; done
}
trap cleanup EXIT
if pidin ar | awk '$2 ~ /\/(motor[^/ ]*|nav|hog[^/ ]*)$/ {found=1} END {exit !found}'; then
    echo "Dedicated guest must be idle"
    exit 1
fi
./motor > motor.log 2>&1 &
motor=$!
sleep 1
./nav > nav.log 2>&1 &
nav=$!
sleep 1
./inject dump
cp motor.csv before.csv
printf 'hold_before_ns=%s\n' "$(printf 'now\n' | ./clock_echo)"
kill -STOP "$motor"
printf 'hold_confirm_ns=%s\n' "$(printf 'now\n' | ./clock_echo)"
pidin -p "$motor" sched
status=0
./inject dump > during.log 2>&1 || status=$?
printf 'held_dump_exit=%s held_dump_end_ns=%s\n' "$status" "$(printf 'now\n' | ./clock_echo)"
cat during.log
printf 'resume_before_ns=%s\n' "$(printf 'now\n' | ./clock_echo)"
kill -CONT "$motor"
sleep 1
./inject shutdown
wait "$motor"
motor=
cat motor.log nav.log
EOF
for leaf in before.csv motor.csv during.log; do
    qpull "$guest/$leaf" "$out/$leaf"
done
PYTHONPATH=host PYTHONDONTWRITEBYTECODE=1 python3 - "$out" <<'PY' | tee "$out/check.log"
import csv
import re
import sys
from pathlib import Path
from limits import LIMITS_SHA256, R1_MS

root = Path(sys.argv[1])
text = (root / "control.log").read_text()
field = lambda name: int(re.search(rf"\b{name}=(\d+)", text)[1])
with (root / "before.csv").open() as stream:
    prior = [row["event"] for row in csv.DictReader(stream) if row["event"] in ("RESUME", "STOP")]
assert prior[-1] == "RESUME"
hold = field("hold_confirm_ns")
resume = field("resume_before_ns")
assert resume - hold > R1_MS * 1_000_000
with (root / "motor.csv").open() as stream:
    stop = min(int(row["t_ns"]) for row in csv.DictReader(stream)
               if row["event"] == "STOP" and int(row["t_ns"]) >= field("hold_before_ns"))
assert stop >= resume
assert field("held_dump_exit") > 0
print(f"limits_sha256={LIMITS_SHA256}")
print(f"hold_lower_bound_ms={(resume-hold)/1e6:.6f} first_STOP_after_hold_ms={(stop-hold)/1e6:.6f}")
print("INCONCLUSIVE for independent actuator supervision: no during-hold observation and STOP was logged after resume")
PY
