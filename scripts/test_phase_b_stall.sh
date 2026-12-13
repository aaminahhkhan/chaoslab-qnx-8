#!/usr/bin/env bash
# Prove that either form of a real nav IPC stall halts a running simulated motor.
set -eo pipefail
source ~/qnx800/qnxsdp-env.sh
source scripts/env.sh
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
out=$(mktemp -d results/runs/phase_b_stall_XXXXXX)
guest="/tmp/${out##*/}"
printf '%s\n' "$out"
PYTHONDONTWRITEBYTECODE=1 python3 host/run_fingerprint.py "$out/environment.json"
sha256sum spec/limits.toml > "$out/limits.sha256"
qrun "mkdir '$guest'"
sdk=("$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -Werror -O2 -Itarget)
qcc "${sdk[@]}" '-DMOTOR_NAME="chaos_motor_backend"' '-DLOG_PATH="motor.csv"' \
    -o "$out/motor" target/motor_watchdog_v2.c
qcc "${sdk[@]}" '-DMOTOR_NAME="chaos_motor_backend"' -o "$out/control" target/inject.c
qcc "${sdk[@]}" -o "$out/nav" target/nav.c
qcc "${sdk[@]}" -o "$out/proxy" target/tests/phase_b_stall_proxy.c
for name in motor control nav proxy; do
    qpush "$out/$name" "$guest/$name"
    qpull "$guest/$name" "$out/$name.deployed"
    cmp "$out/$name" "$out/$name.deployed"
done
sha256sum "$out"/*.deployed > "$out/deployed.sha256"
for state in send reply; do
    qrun "cd '$guest' && mkdir '$state' && cd '$state' && MODE='$state' sh -s" <<'EOF' | tee "$out/$state.log"
set -e
motor= proxy= nav=
cleanup() {
    for child in $nav $proxy $motor; do kill "$child" 2>/dev/null || true; done
}
trap cleanup EXIT
../motor > motor.log 2>&1 &
motor=$!
sleep 1
../proxy "$MODE" > proxy.log 2>&1 &
proxy=$!
sleep 1
../nav > nav.log 2>&1 &
nav=$!
wait "$proxy"
proxy=
status=0
wait "$nav" || status=$?
nav=
printf 'nav_exit=%s\n' "$status"
../control shutdown
wait "$motor"
motor=
cat proxy.log nav.log motor.log
test "$status" = 1
grep -i 'nav: command send/reply' nav.log
test -s motor.csv
EOF
    qpull "$guest/$state/motor.csv" "$out/$state.csv"
done
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=host python3 - "$out" <<'PY' | tee "$out/verification.log"
import csv
import re
import sys
from pathlib import Path
from limits import LIMITS_SHA256, R1_MS

path = Path(sys.argv[1])
for name in ("send", "reply"):
    terminal = (path / f"{name}.log").read_text()
    onset = int(re.search(r"onset_ns=(\d+)", terminal)[1])
    with (path / f"{name}.csv").open(newline="") as stream:
        rows = [(int(row["t_ns"]), row["event"]) for row in csv.DictReader(stream)]
    prior = sorted((ns, event) for ns, event in rows if ns <= onset and event in {"STOP", "RESUME"})
    assert prior and prior[-1][1] == "RESUME", (name, prior)
    stop = min(ns for ns, event in rows if event == "STOP" and ns >= onset)
    delta_ms = (stop - onset) / 1e6
    print(f"{name}: {delta_ms:.6f} ms from stall onset to observed STOP, limits={LIMITS_SHA256}")
    assert delta_ms <= R1_MS, (name, delta_ms, R1_MS)
PY
