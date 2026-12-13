#!/usr/bin/env bash
# Stage independent simulation services on the dedicated guest and read its interlock.
# CHAOSLAB_TARGET_DIR (default target) is the source folder to build, so the C mutation check can run mutated copies.
# Final words on stdout: INDEPENDENT_VERDICT PASS or FAIL (a check failed), BUILD_FAILED <program> (exit 3), INDEPENDENT_INFRA (ssh itself failed, exit 4; no verdict).
set -eo pipefail
tdir=${CHAOSLAB_TARGET_DIR:-target}
checking=0
trap 'rc=$?; if [ "$rc" != 0 ] && [ "$checking" = 1 ]; then echo "INDEPENDENT_VERDICT FAIL"; fi' EXIT
source ~/qnx800/qnxsdp-env.sh
source scripts/env.sh
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
out=$(mktemp -d results/runs/phase_b_independent_XXXXXX)
guest="/tmp/${out##*/}"
printf '%s\n' "$out"
PYTHONDONTWRITEBYTECODE=1 python3 host/run_fingerprint.py "$out/environment.json"
qrun "mkdir '$guest'"
sdk=("$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -Werror -O2 -I"$tdir")
for program in safety_supervisor robot_sim independent_actuator; do
    source="$tdir/$program.c"
    if [[ $program == independent_actuator ]]; then source="$tdir/tests/$program.c"; fi
    qcc "${sdk[@]}" -o "$out/$program" "$source" || { echo "BUILD_FAILED $program"; exit 3; }
    qpush "$out/$program" "$guest/$program"
    qpull "$guest/$program" "$out/$program.deployed"
    cmp "$out/$program" "$out/$program.deployed"
done
sha256sum spec/limits.toml "$out"/*.deployed > "$out/deployed.sha256"
qcc "${sdk[@]}" -Wl,--wrap=pthread_setschedparam -o "$out/supervisor-denied" \
    "$tdir/safety_supervisor.c" "$tdir/tests/phase_b_denied_priority.c" || { echo "BUILD_FAILED supervisor-denied"; exit 3; }
checking=1
qpush "$out/supervisor-denied" "$guest/supervisor-denied"
denied=0
timeout 8 ssh -oBatchMode=yes -oStrictHostKeyChecking=yes -p "$QPORT" "root@$QIP" \
    "cd '$guest'; ./supervisor-denied '/${out##*/}-denied'" > "$out/denied.log" 2>&1 || denied=$?
printf 'fixture_exit=%s\n' "$denied" >> "$out/denied.log"
[[ $denied != 255 ]] || { checking=0; echo "INDEPENDENT_INFRA"; exit 4; }
[[ $denied == 1 ]]
grep -q 'SCHED_FIFO denied' "$out/denied.log"
! grep -q 'SUPERVISOR_READY' "$out/denied.log"
statuses=()
for mode in freeze kill starve command; do
    rc=0
    timeout 20 ssh -oBatchMode=yes -oStrictHostKeyChecking=yes -p "$QPORT" "root@$QIP" \
        "cd '$guest' && MODE='$mode' SHM='/${out##*/}-$mode' sh -s" <<'EOF' > "$out/$mode.log" 2>&1 || rc=$?
set -e
sup= robot= commands=
cleanup() {
    for child in $commands $robot $sup; do kill -KILL "$child" 2>/dev/null || :; done
    for child in $commands $robot $sup; do wait "$child" 2>/dev/null || :; done
    cat "$MODE.supervisor.log" "$MODE.robot.log" "$MODE.commands.log" 2>/dev/null || :
}
trap cleanup EXIT
if pidin ar | awk '$2 ~ /\/(robot_sim|safety_supervisor|motor[^/ ]*|nav|hog[^/ ]*)$/ {found=1} END {exit !found}'; then
    echo "Dedicated guest must be idle"
    exit 1
fi
./safety_supervisor "$SHM" > "$MODE.supervisor.log" 2>&1 &
sup=$!
sleep 1
sup_chid=$(sed -n "s/^SUPERVISOR_READY pid=$sup chid=\([0-9][0-9]*\)$/\1/p" "$MODE.supervisor.log")
test -n "$sup_chid"
./robot_sim "$sup" "$sup_chid" > "$MODE.robot.log" 2>&1 &
robot=$!
sleep 1
robot_chid=$(sed -n "s/^ROBOT_READY pid=$robot chid=\([0-9][0-9]*\)$/\1/p" "$MODE.robot.log")
test -n "$robot_chid"
./robot_sim command "$robot" "$robot_chid" > "$MODE.commands.log" 2>&1 &
commands=$!
if [ "$MODE" = command ]; then
    ./independent_actuator "$MODE" "$SHM" "$robot" "$commands"
else
    ./independent_actuator "$MODE" "$SHM" "$robot"
fi
kill -0 "$sup"
EOF
    printf 'fixture_exit=%s\n' "$rc" >> "$out/$mode.log"
    cat "$out/$mode.log"
    [[ $rc != 255 ]] || { checking=0; echo "INDEPENDENT_INFRA"; exit 4; }
    statuses+=("$rc")
done
PYTHONPATH=host PYTHONDONTWRITEBYTECODE=1 python3 host/supervision_audit.py \
    "$out"/{freeze,kill,starve,command}.log | tee "$out/verdicts.jsonl"
[[ "${statuses[*]}" == "0 0 0 0" ]]
echo "INDEPENDENT_VERDICT PASS"
