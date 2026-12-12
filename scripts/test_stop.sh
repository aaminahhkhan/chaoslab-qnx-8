#!/bin/bash
# One manual test: crash nav, measure how fast motor stops.
#   ./scripts/test_stop.sh motor_fixed [jitter_us]
#   ./scripts/test_stop.sh motor_buggy [jitter_us]
source scripts/env.sh
M=${1:-motor_fixed}
J=${2:-0}
mkdir -p results

# Best-effort cleanup of earlier runs (errors are fine here).
qrun "slay motor_buggy; slay motor_fixed; slay nav; rm -f /tmp/motor.csv /tmp/nav.pid; true" >/dev/null 2>&1

qrun "/tmp/$M >/tmp/motor.out 2>&1 </dev/null &"
sleep 1
qrun "/tmp/nav >/tmp/nav.out 2>&1 </dev/null &"
sleep 1                                     # let nav run normally for a moment
PID=$(qrun "cat /tmp/nav.pid" | tr -d '\r\n ')
echo "nav pid on QNX: $PID"
qrun "/tmp/inject kill $PID $J"
sleep 1
qrun "/tmp/inject dump"
qpull /tmp/motor.csv results/${M}_j${J}.csv
python3 host/analyze.py results/${M}_j${J}.csv
