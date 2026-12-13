#!/usr/bin/env bash
# Q2: malformed-message fuzz of /dev/chaoslab on the QNX guest (chaoslab_rm_fuzz). Exit 0 only if every case behaved as required.
set -eo pipefail
source ~/qnx800/qnxsdp-env.sh
source scripts/env.sh
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
out=$(mktemp -d results/runs/q2_resmgr_fuzz_XXXXXX)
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
programs=(safety_supervisor robot_sim flight_drain chaoslab_rm chaos_inject hog chaoslab_rm_fuzz)
for program in "${programs[@]}"; do
    src="target/$program.c"; [ "$program" = chaoslab_rm_fuzz ] && src="target/tests/$program.c"
    qcc "${sdk[@]}" -o "$out/$program" "$src"
done
for program in "${programs[@]}"; do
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
cat /dev/chaoslab/metrics > metrics-before.txt
fuzz_rc=0
./chaoslab_rm_fuzz /dev/chaoslab > fuzz.txt 2>&1 || fuzz_rc=$?
echo "FUZZ_EXIT rc=$fuzz_rc" >> fuzz.txt
sleep 1
cat /dev/chaoslab/status > status-after.txt
cat /dev/chaoslab/metrics > metrics-after.txt
echo GUEST_DONE
EOF
printf 'ssh_rc=%s\n' "$rc"
for f in fuzz status-start status-after metrics-before metrics-after; do qpull "$guest/$f.txt" "$out/$f.txt" 2>/dev/null || :; done
for f in rm.log sup.log drain.log; do qpull "$guest/$f" "$out/$f" 2>/dev/null || :; done
# Verdict: exact key=value checks, fail closed.
python3 - "$out" <<'PY'
import re, sys
from pathlib import Path
out = Path(sys.argv[1])
def kv(name):
    d = {}
    for line in (out / name).read_text().splitlines():
        if "=" in line and not line.startswith("run "):
            k, v = line.split("=", 1)
            if k in d:
                sys.exit(f"INFRASTRUCTURE ERROR: duplicate key {k} in {name}")
            d[k] = v
    return d
try:
    fuzz = (out / "fuzz.txt").read_text()
    after, before, status = kv("metrics-after.txt"), kv("metrics-before.txt"), kv("status-after.txt")
except (OSError, SystemExit) as error:
    print("INCONCLUSIVE:", error); sys.exit(2)
summary = re.findall(r"^FUZZ_SUMMARY cases=(\d+) failures=(\d+)$", fuzz, re.M)
exit_line = re.findall(r"^FUZZ_EXIT rc=(\d+)$", fuzz, re.M)
if len(summary) != 1 or len(exit_line) != 1:
    print("INCONCLUSIVE: fuzz client did not finish"); sys.exit(2)
cases, failures = map(int, summary[0])
rejected = int(after["rejected_malformed"]) - int(before["rejected_malformed"])
bad = [l for l in fuzz.splitlines() if l.startswith("FUZZ case=") and l.endswith(" BAD")]
print(f"cases={cases} failures={failures} rejected_malformed_delta={rejected} state={status.get('state')}")
if failures or bad or exit_line[0] != "0" or status.get("state") != "RUNNING" or rejected < 1:
    print("FAIL"); sys.exit(1)
print("PASS (no violation seen in these cases; not proof)")
PY
exit $?
