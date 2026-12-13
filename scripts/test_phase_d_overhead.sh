#!/usr/bin/env bash
# Phase D: matched recorder-on (ring + Tier-4 drain) vs recorder-off stop-latency trials on the QNX KVM guest.
# Usage: scripts/test_phase_d_overhead.sh [TRIALS_PER_VARIANT] [FIRST_BLOCK]   (default 40, 1)
# FIRST_BLOCK reruns only blocks FIRST..N of the same seeded schedule (order and delays identical to the full run).
# Variants off / ring (ring, no drain) / on (ring + Tier-4 drain). The order of the three variants in each
# block and the robot start delay (0-4 ms, to randomise the supervisor/robot timer phase) come from a
# seeded host schedule (seed 20261212), so no variant is tied to a fixed launch phase.
set -eo pipefail
source ~/qnx800/qnxsdp-env.sh
source scripts/env.sh
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
N=${1:-40}
FIRST=${2:-1}
(( FIRST >= 1 && FIRST <= N )) || { echo "FIRST_BLOCK must be from 1 to $N"; exit 2; }
out=$(mktemp -d results/runs/phase_d_overhead_XXXXXX)
guest="/tmp/${out##*/}"
printf '%s\n' "$out"
PYTHONDONTWRITEBYTECODE=1 python3 host/run_fingerprint.py "$out/environment.json"
commit=$(cat .chaoslab-source-commit 2>/dev/null || git rev-parse HEAD)
free_kb=$(qrun "df -k /tmp | tail -1" | awk '{print $4}')
(( free_kb > 40000 )) || { echo "guest /tmp has only ${free_kb} KiB free"; exit 1; }
qrun "mkdir '$guest'"
trap 'qrun "rm -rf $guest" >/dev/null 2>&1 || :' EXIT
sdk=("$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -Werror -O2 -Itarget)
qcc "${sdk[@]}" -o "$out/sup_on" target/safety_supervisor.c
qcc "${sdk[@]}" -DCHAOSLAB_NO_RECORDER -o "$out/sup_off" target/safety_supervisor.c
qcc "${sdk[@]}" -o "$out/robot_sim" target/robot_sim.c
qcc "${sdk[@]}" -o "$out/flight_drain" target/flight_drain.c
qcc "${sdk[@]}" -o "$out/flight_fault" target/tests/flight_fault.c
for program in sup_on sup_off robot_sim flight_drain flight_fault; do
    qpush "$out/$program" "$guest/$program"
    qpull "$guest/$program" "$out/$program.deployed"
    cmp "$out/$program" "$out/$program.deployed"
done
sha256sum spec/limits.toml "$out"/*.deployed > "$out/deployed.sha256"
schedule=$(python3 - "$N" "$FIRST" <<'PY'
import random, sys
rng = random.Random(20261212)
first = int(sys.argv[2]) if len(sys.argv) > 2 else 1
for i in range(1, int(sys.argv[1]) + 1):
    order = ["off", "ring", "on"]
    rng.shuffle(order)
    for variant in order:
        delay = rng.randrange(5)
        if i >= first:
            print(f"{i}:{variant}:{delay}")
PY
)
printf '%s\n' "$schedule" > "$out/schedule.txt"
rc=0
timeout $(((N - FIRST + 1) * 3 * 14 + 120)) ssh -oBatchMode=yes -oStrictHostKeyChecking=yes -p "$QPORT" "root@$QIP" \
    "cd '$guest' && N='$N' COMMIT='$commit' SCHEDULE='$(tr '\n' ' ' < "$out/schedule.txt")' sh -s" <<'EOF' > "$out/trials.raw" 2>&1 || rc=$?
set -e
if pidin ar | awk '$2 ~ /\/(robot_sim|safety_supervisor|sup_on|sup_off|flight_drain|motor[^/ ]*|nav|hog[^/ ]*)$/ {f=1} END {exit !f}'; then
    echo "Dedicated guest must be idle"; exit 1
fi
run_one() {
    v=$1; i=$2; d=$3
    shm="/ov-$v-$i-$$"
    sup= robot= cmds= drain=
    bin=$v; if [ "$v" = ring ]; then bin=on; fi
    ./sup_$bin "$shm" > sup.log 2>&1 &
    sup=$!
    sleep 1
    chid=$(sed -n "s/^SUPERVISOR_READY pid=$sup chid=\([0-9][0-9]*\)$/\1/p" sup.log)
    rm -f drain.log   # a log left by an earlier trial must never be read as this trial's
    if [ "$v" = on ]; then
        ./flight_drain "$shm-fr" "d-$i.txt" --once --meta build_id="$COMMIT" --meta source_commit="$COMMIT" \
            --meta limits_sha256=x --meta environment_sha256=x --meta seed=42 --meta scenario=overhead \
            --meta tier_profile=60/45/30/25/10 > drain.log 2>&1 &
        drain=$!
    fi
    sleep 0.00$d
    ./robot_sim "$sup" "$chid" > robot.log 2>&1 &
    robot=$!
    sleep 1
    rchid=$(sed -n "s/^ROBOT_READY pid=$robot chid=\([0-9][0-9]*\)$/\1/p" robot.log)
    ./robot_sim command "$robot" "$rchid" > cmds.log 2>&1 &
    cmds=$!
    status=0
    ./flight_fault "$shm" "$robot" 3 > fault.log 2>&1 || status=$?
    if [ "$status" = 0 ]; then
        echo "TRIAL variant=$v index=$i $(sed -n 's/^TRIALDATA //p' fault.log)"
    else
        echo "TRIAL_ERROR variant=$v index=$i status=$status $(tr '\n' ' ' < fault.log)" \
            "sup.log: $(tr '\n' ' ' < sup.log) robot.log: $(tr '\n' ' ' < robot.log)" \
            "cmds.log: $(tr '\n' ' ' < cmds.log) drain.log: $(if [ -f drain.log ]; then tr '\n' ' ' < drain.log; fi)"
    fi
    sleep 1
    for p in $cmds $robot $drain $sup; do kill -CONT "$p" 2>/dev/null || :; kill -KILL "$p" 2>/dev/null || :; done
    for p in $cmds $robot $drain $sup; do wait "$p" 2>/dev/null || :; done
    rm -f "/dev/shmem$shm" "/dev/shmem$shm-fr" "d-$i.txt"
}
for item in $SCHEDULE; do
    i=${item%%:*}; rest=${item#*:}; v=${rest%%:*}; d=${rest#*:}
    run_one "$v" "$i" "$d"
done
EOF
printf 'ssh_rc=%s\n' "$rc"
grep -E '^TRIAL variant' "$out/trials.raw" > "$out/trials.txt" || :
grep -E '^TRIAL_ERROR' "$out/trials.raw" > "$out/trial-errors.txt" || :
PYTHONPATH=host PYTHONDONTWRITEBYTECODE=1 python3 - "$out" <<'PY'
import json, sys
from pathlib import Path
import recorder_overhead as ro
from limits import R1_MS
out = Path(sys.argv[1])
trials = ro.parse_trials((out / "trials.txt").read_text())
errors = (out / "trial-errors.txt").read_text().splitlines()
result = ro.analyze(trials, R1_MS)
result["trial_errors"] = len(errors)
if errors:
    result["verdict"] = "FAIL" if result["verdict"] == "FAIL" else "INCONCLUSIVE"
(out / "overhead.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
print(json.dumps(result, indent=2, sort_keys=True))
sys.exit(0 if result["verdict"] == "PASS" else 1)
PY
