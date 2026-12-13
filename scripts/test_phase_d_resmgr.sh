#!/usr/bin/env bash
# Phase D acceptance: /dev/chaoslab resource manager on the dedicated QNX KVM guest.
set -eo pipefail
source ~/qnx800/qnxsdp-env.sh
source scripts/env.sh
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
out=$(mktemp -d results/runs/phase_d_resmgr_XXXXXX)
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
programs=(safety_supervisor robot_sim flight_drain chaoslab_rm chaos_inject hog)
for program in "${programs[@]}"; do qcc "${sdk[@]}" -o "$out/$program" "target/$program.c"; done
qcc "${sdk[@]}" -o "$out/chaoslab_client" target/tests/chaoslab_client.c
for program in "${programs[@]}" chaoslab_client; do
    qpush "$out/$program" "$guest/$program"
    qpull "$guest/$program" "$out/$program.deployed"
    cmp "$out/$program" "$out/$program.deployed"
done
sha256sum spec/limits.toml "$out"/*.deployed > "$out/deployed.sha256"
rc=0
timeout 180 ssh -oBatchMode=yes -oStrictHostKeyChecking=yes -p "$QPORT" "root@$QIP" \
    "cd '$guest' && COMMIT='$commit' ENVSHA='$env_sha' LIMITS='$limits_sha' sh -s" \
    <<'EOF' > "$out/guest.log" 2>&1 || rc=$?
set -e
sup= robot= cmds= drain= rmpid=
cleanup() {
    for p in $cmds $robot $rmpid $drain $sup; do kill -CONT "$p" 2>/dev/null || :; kill -KILL "$p" 2>/dev/null || :; done
    for p in $cmds $robot $rmpid $drain $sup; do wait "$p" 2>/dev/null || :; done
    pidin ar | awk '$2 ~ /\/hog$/ {print $1}' | while read h; do kill -KILL "$h" 2>/dev/null || :; done
    rm -f "/dev/shmem$shm" "/dev/shmem$shm-fr"
}
trap cleanup EXIT
if pidin ar | awk '$2 ~ /\/(robot_sim|safety_supervisor|flight_drain|chaoslab_rm|hog|motor[^/ ]*|nav)$/ {f=1} END {exit !f}'; then
    echo "Dedicated guest must be idle"; exit 1
fi
token=0123456789abcdef
shm="/rm-$$"
./safety_supervisor "$shm" "$token" > sup.log 2>&1 &
sup=$!
sleep 1
sup_chid=$(sed -n "s/^SUPERVISOR_READY pid=$sup chid=\([0-9][0-9]*\)$/\1/p" sup.log)
test -n "$sup_chid"
./flight_drain "$shm-fr" dump-trigger.txt --meta build_id="$COMMIT" --meta source_commit="$COMMIT" \
    --meta limits_sha256="$LIMITS" --meta environment_sha256="$ENVSHA" --meta seed=42 \
    --meta scenario=resmgr --meta tier_profile=60/45/30/25/10 > drain.log 2>&1 &
drain=$!
./robot_sim "$sup" "$sup_chid" > robot.log 2>&1 &
robot=$!
sleep 1
robot_chid=$(sed -n "s/^ROBOT_READY pid=$robot chid=\([0-9][0-9]*\)$/\1/p" robot.log)
./robot_sim command "$robot" "$robot_chid" > cmds.log 2>&1 &
cmds=$!
./chaoslab_rm --actuator "$shm" --ring "$shm-fr" --token "$token" --sup-pid "$sup" --sup-chid "$sup_chid" \
    --robot-pid "$robot" --dump-dir . --trigger-dump dump-trigger.txt \
    --inject ./chaos_inject --hog ./hog --meta build_id="$COMMIT" --meta source_commit="$COMMIT" \
    --meta limits_sha256="$LIMITS" --meta environment_sha256="$ENVSHA" --meta seed=42 \
    --meta scenario=resmgr --meta tier_profile=60/45/30/25/10 > rm.log 2>&1 &
rmpid=$!
i=0
while ! grep -q 'state=RUNNING' /dev/chaoslab/status 2>/dev/null && [ $i -lt 150 ]; do sleep 0.1; i=$((i+1)); done
cat /dev/chaoslab/status > status-start.txt
hogs() { pidin ar | awk '$2 ~ /\/hog$/ {n++} END {print n+0}'; }
valid=0; malformed=0; unauth=0
send() {
    printf '%s\n' "$2" > /dev/chaoslab/control 2> "write-$1.err" && echo "WRITE name=$1 rc=0" || echo "WRITE name=$1 rc=$?"
}
for n in 1 2 3; do send valid$n dump; valid=$((valid+1)); sleep 1; done
for text in garbage "inject cpu_spike 99 1" "inject cpu_spike 60 1" DUMP \
    "$(awk 'BEGIN{for(i=0;i<200;i++)printf "a"}')"; do
    send malformed$malformed "$text"; malformed=$((malformed+1)); sleep 0.3
done
./chaoslab_client write -1 /dev/chaoslab/control 'dump\0junk' || :; malformed=$((malformed+1))
./chaoslab_client write 1000 /dev/chaoslab/control 'dump\n' || :; unauth=$((unauth+1))
./chaoslab_client write 1000 /dev/chaoslab/control 'load stop\n' || :; unauth=$((unauth+1))
sleep 1
n=0; bp=
while [ $n -lt 8 ]; do
    ( printf 'dump\n' > /dev/chaoslab/control 2>/dev/null && echo "BURST $n rc=0" || echo "BURST $n rc=$?" ) > "burst-$n.txt" &
    bp="$bp $!"; valid=$((valid+1)); n=$((n+1))
done
wait $bp || :
sleep 2
cat burst-*.txt > bursts.txt
send spike "inject cpu_spike 5 2"; valid=$((valid+1)); sleep 2
echo "HOGS_RUNNING count=$(hogs)"
send stop "load stop"; valid=$((valid+1)); sleep 2
echo "HOGS_AFTER_STOP count=$(hogs)"
on -p 60f cat /dev/chaoslab/status > status-p60.txt
./chaoslab_client read -1 /dev/chaoslab/status || :
./chaoslab_client read -1 /dev/chaoslab/metrics || :
./chaoslab_client read 1000 /dev/chaoslab/status || :
pidin -p chaoslab_rm sched > rm-sched.txt 2>&1 || :
cat /dev/chaoslab/metrics > metrics-pre.txt
send kill "inject kill"; valid=$((valid+1)); sleep 4
cat /dev/chaoslab/status > status-after.txt
cat /dev/chaoslab/metrics > metrics-final.txt
cat /dev/chaoslab/recorder > recorder.txt
echo "SENT valid=$valid malformed=$malformed unauthorized=$unauth" > sent.txt
ls > files.txt
echo GUEST_DONE
EOF
printf 'ssh_rc=%s\n' "$rc"
for f in status-start status-p60 status-after metrics-pre metrics-final recorder sent files rm-sched bursts; do
    qpull "$guest/$f.txt" "$out/$f.txt" 2>/dev/null || :
done
for f in $(grep -E '^(dump-trigger|manual-.*)\.txt$' "$out/files.txt" 2>/dev/null || :); do qpull "$guest/$f" "$out/$f"; done
for f in rm.log sup.log drain.log; do qpull "$guest/$f" "$out/$f" 2>/dev/null || :; done
PYTHONPATH=host PYTHONDONTWRITEBYTECODE=1 python3 host/chaoslab_control.py verify "$out" --guest-log "$out/guest.log" \
    --out "$out/verdict.json"
exit $?
