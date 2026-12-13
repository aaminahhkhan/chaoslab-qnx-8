#!/usr/bin/env bash
# Q2: `inject kill|freeze` must refuse a missing, non-numeric, zero, negative or 1 pid before it sends any signal.
# An unvalidated atoi() turns "abc" into pid 0, and kill(0, SIGKILL) signals the caller's whole process group.
# Usage: scripts/test_q2_inject_args.sh [CASES]   (default: all cases; the red run on the unfixed binary uses only the
# contained cases "abc 0", because "-1" would signal every process on the guest.)
set -eo pipefail
source ~/qnx800/qnxsdp-env.sh
source scripts/env.sh
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
cases=${1:-"abc 0 -1 1 12x NEG5 EMPTY"}
out=$(mktemp -d results/runs/q2_inject_args_XXXXXX)
guest="/tmp/${out##*/}"
printf '%s\n' "$out"
qcc "$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -Werror -O2 -Itarget -o "$out/inject" target/inject.c
qcc "$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -Werror -O2 -Itarget -DSTALE_TIMEOUT_MS=30 -o "$out/motor_fixed" target/motor.c
qrun "mkdir '$guest'"
trap 'qrun "rm -rf $guest" >/dev/null 2>&1 || :' EXIT
qpush "$out/inject" "$guest/inject"
qpush "$out/motor_fixed" "$guest/motor_fixed"
rc=0
timeout 120 ssh -oBatchMode=yes -oStrictHostKeyChecking=yes -p "$QPORT" "root@$QIP" \
    "cd '$guest' && CASES='$cases' sh -s" <<'EOF2' > "$out/guest.log" 2>&1 || rc=$?
if pidin ar | awk '$2 ~ /\/(robot_sim|safety_supervisor|flight_drain|chaoslab_rm|hog|motor[^/ ]*|nav)$/ {f=1} END {exit !f}'; then
    echo "Dedicated guest must be idle"; exit 1
fi
./motor_fixed > motor.log 2>&1 &
motor=$!
sleep 1
for name in $CASES; do
    arg=$name
    [ "$name" = NEG5 ] && arg=-5
    [ "$name" = EMPTY ] && arg=
    # The victim and the injector share one process group, as a runner and its injector would.
    on -s sh -c 'sleep 60 & echo $! > victim.pid; ./inject kill "$1" > inject.out 2>&1; echo $? > inject.rc; wait' sh "$arg" &
    sleep 2
    victim=$(cat victim.pid 2>/dev/null || echo 0)
    alive=0
    kill -0 "$victim" 2>/dev/null && alive=1 || :
    irc=$(cat inject.rc 2>/dev/null || echo none)
    motor_alive=0
    kill -0 "$motor" 2>/dev/null && motor_alive=1 || :
    echo "INJECT_CASE name=$name rc=$irc victim_alive=$alive motor_alive=$motor_alive"
    kill -KILL "$victim" 2>/dev/null || :
    rm -f victim.pid inject.rc inject.out
done
kill -KILL "$motor" 2>/dev/null || :
echo GUEST_DONE
EOF2
printf 'ssh_rc=%s\n' "$rc"
python3 - "$out/guest.log" "$cases" <<'PY'
import re, sys
text = open(sys.argv[1]).read()
wanted = sys.argv[2].split()
rows = {m["name"]: m for m in re.finditer(r"^INJECT_CASE name=(?P<name>\S+) rc=(?P<rc>\S+) victim_alive=(?P<v>[01]) motor_alive=(?P<m>[01])$", text, re.M)}
bad = []
for name in wanted:
    row = rows.get(name)
    if row is None:
        print(f"INCONCLUSIVE: no result for case {name}"); sys.exit(2)
    ok = row["rc"] == "2" and row["v"] == "1" and row["m"] == "1"
    print(f"case={name} rc={row['rc']} victim_alive={row['v']} motor_alive={row['m']} {'OK' if ok else 'BAD'}")
    if not ok:
        bad.append(name)
if "GUEST_DONE" not in text:
    print("INCONCLUSIVE: guest script did not finish"); sys.exit(2)
print("FAIL" if bad else "PASS (no violation seen in these cases; not proof)")
sys.exit(1 if bad else 0)
PY
