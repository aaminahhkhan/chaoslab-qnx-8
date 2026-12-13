#!/usr/bin/env bash
# Phase D acceptance: post-mortem STOP-trigger flight recorder on the dedicated QNX KVM guest.
# Usage: scripts/test_phase_d_recorder.sh [baseline|paused|slow|postmortem ...]   (default: all four)
set -eo pipefail
source ~/qnx800/qnxsdp-env.sh
source scripts/env.sh
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
RUN_S=${RUN_S:-35}
out=$(mktemp -d results/runs/phase_d_recorder_XXXXXX)
guest="/tmp/${out##*/}"
printf '%s\n' "$out"
PYTHONDONTWRITEBYTECODE=1 python3 host/run_fingerprint.py "$out/environment.json"
commit=$(cat .chaoslab-source-commit 2>/dev/null || git rev-parse HEAD)
env_sha=$(sha256sum "$out/environment.json" | cut -d' ' -f1)
limits_sha=$(sha256sum spec/limits.toml | cut -d' ' -f1)
free_kb=$(qrun "df -k /tmp | tail -1" | awk '{print $4}')
(( free_kb > 40000 )) || { echo "guest /tmp has only ${free_kb} KiB free"; exit 1; }
qrun "mkdir '$guest'"
trap 'qrun "rm -rf $guest" >/dev/null 2>&1 || :' EXIT
sdk=("$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -Werror -O2 -Itarget)
for program in safety_supervisor robot_sim flight_drain; do
    qcc "${sdk[@]}" -o "$out/$program" "target/$program.c"
done
qcc "${sdk[@]}" -o "$out/flight_fault" target/tests/flight_fault.c
for program in safety_supervisor robot_sim flight_drain flight_fault; do
    qpush "$out/$program" "$guest/$program"
    qpull "$guest/$program" "$out/$program.deployed"
    cmp "$out/$program" "$out/$program.deployed"
done
sha256sum spec/limits.toml "$out"/*.deployed > "$out/deployed.sha256"
scenarios=("${@:-baseline paused slow postmortem}")
read -ra scenarios <<< "${scenarios[*]}"
status=0
for scenario in "${scenarios[@]}"; do
    rc=0
    timeout $((RUN_S + 60)) ssh -oBatchMode=yes -oStrictHostKeyChecking=yes -p "$QPORT" "root@$QIP" \
        "cd '$guest' && SCEN='$scenario' RUN_S='$RUN_S' COMMIT='$commit' ENVSHA='$env_sha' LIMITS='$limits_sha' sh -s${SHDEBUG:+x}" \
        <<'EOF' > "$out/$scenario.log" 2>&1 || rc=$?
set -e
sup= robot= cmds= drain=
cleanup() {
    for p in $cmds $robot $drain $sup; do kill -CONT "$p" 2>/dev/null || :; kill -KILL "$p" 2>/dev/null || :; done
    for p in $cmds $robot $drain $sup; do wait "$p" 2>/dev/null || :; done
}
trap 'cleanup; rm -f "/dev/shmem$shm" "/dev/shmem$shm-fr"' EXIT
if pidin ar | awk '$2 ~ /\/(robot_sim|safety_supervisor|flight_drain|motor[^/ ]*|nav|hog[^/ ]*)$/ {f=1} END {exit !f}'; then
    echo "Dedicated guest must be idle"; exit 1
fi
shm="/fr-$SCEN-$$"
./safety_supervisor "$shm" > sup.log 2>&1 &
sup=$!
sleep 1
sup_chid=$(sed -n "s/^SUPERVISOR_READY pid=$sup chid=\([0-9][0-9]*\)$/\1/p" sup.log)
test -n "$sup_chid"
slow=0
if [ "$SCEN" = slow ] || [ "$SCEN" = postmortem ]; then slow=2000; fi
./flight_drain "$shm-fr" "dump-$SCEN.txt" --slow-ms "$slow" \
    --meta build_id="$COMMIT" --meta source_commit="$COMMIT" --meta limits_sha256="$LIMITS" \
    --meta environment_sha256="$ENVSHA" --meta seed=42 --meta scenario="$SCEN" \
    --meta tier_profile=60/45/30/25/10 > drain.log 2>&1 &
drain=$!
./robot_sim "$sup" "$sup_chid" > robot.log 2>&1 &
robot=$!
sleep 1
robot_chid=$(sed -n "s/^ROBOT_READY pid=$robot chid=\([0-9][0-9]*\)$/\1/p" robot.log)
test -n "$robot_chid"
./robot_sim command "$robot" "$robot_chid" > cmds.log 2>&1 &
cmds=$!
if [ "$SCEN" = paused ]; then
    ( sleep $((RUN_S - 1)); kill -STOP "$drain"; sleep 4; kill -CONT "$drain" ) &
fi
./flight_fault "$shm" "$robot" "$RUN_S" > fault.log 2>&1
if [ "$SCEN" = postmortem ]; then kill -KILL "$sup"; wait "$sup" 2>/dev/null || :; echo SUPERVISOR_KILLED_BEFORE_DUMP; fi
i=0
while [ ! -s "dump-$SCEN.txt" ] && [ $i -lt 150 ]; do sleep 0.1; i=$((i+1)); done
echo "--- fault.log"; cat fault.log
echo "--- drain.log"; cat drain.log
echo "--- dump"; cat "dump-$SCEN.txt" 2>/dev/null || echo "DUMP_MISSING"
EOF
    cat "$out/$scenario.log" | sed -n '/^--- fault.log/,/^--- dump/p' | head -20
    sed -n '/^--- dump/,$p' "$out/$scenario.log" | tail -n +2 > "$out/dump-$scenario.txt"
    sed -n '/^--- fault.log/,/^--- drain.log/p' "$out/$scenario.log" | grep -E '^(FAULT_CLOCK|OBSERVED|FIXTURE_ERROR)' > "$out/fault-$scenario.log" || :
    if ! PYTHONPATH=host PYTHONDONTWRITEBYTECODE=1 python3 host/recorder_dump.py verify \
            "$out/dump-$scenario.txt" --fault-log "$out/fault-$scenario.log" \
            --out "$out/verdict-$scenario.json"; then status=1; fi
    printf 'scenario=%s ssh_rc=%s\n' "$scenario" "$rc"
    [[ $rc == 0 ]] || status=1
done
exit $status
