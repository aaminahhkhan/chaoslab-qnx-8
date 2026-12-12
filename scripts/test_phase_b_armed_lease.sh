#!/usr/bin/env bash
# Red/green lease and reset control on the dedicated loopback KVM guest.
set -eo pipefail
source ~/qnx800/qnxsdp-env.sh
source scripts/env.sh
[[ $QIP == 127.0.0.1 && $QPORT == 2226 ]]
out=$(mktemp -d results/runs/phase_b_lease_XXXXXX)
guest="/tmp/${out##*/}"
printf '%s\n' "$out"
PYTHONDONTWRITEBYTECODE=1 python3 host/run_fingerprint.py "$out/environment.json"
qrun "mkdir '$guest'"
for binary in safety_supervisor robot_sim armed_lease; do
    source="target/$binary.c"
    [[ $binary != armed_lease ]] || source=target/tests/armed_lease.c
    qcc -Vgcc_ntox86_64 -Wall -Wextra -Werror -O2 -Itarget -o "$out/$binary" "$source"
    qpush "$out/$binary" "$guest/$binary"
    qpull "$guest/$binary" "$out/$binary.deployed"
    cmp "$out/$binary" "$out/$binary.deployed"
done
sha256sum spec/limits.toml "$out"/*.deployed > "$out/deployed.sha256"
for mode in kill disconnect expire; do
    token=$(python3 -c 'import secrets; print(secrets.token_hex(8))')
    rc=0
    timeout 20 ssh -oBatchMode=yes -oStrictHostKeyChecking=yes -p "$QPORT" "root@$QIP" \
        "cd '$guest' && MODE='$mode' SHM='/${out##*/}-$mode' CAP='$token' RED='${TEST_RED:-0}' sh -s" <<'EOF' > "$out/$mode.log" 2>&1 || rc=$?
set -e
sup= robot= commands=
cleanup() {
    for child in $commands $robot $sup; do kill -KILL "$child" 2>/dev/null || :; done
    for child in $commands $robot $sup; do wait "$child" 2>/dev/null || :; done
    cat supervisor.log robot.log commands.log 2>/dev/null || :
}
trap cleanup EXIT
if pidin ar | awk '$2 ~ /\/(robot_sim|safety_supervisor|motor[^/ ]*|nav|hog[^/ ]*)$/ {found=1} END {exit !found}'; then
    echo "Dedicated guest must be idle"
    exit 1
fi
if [ "$RED" = 1 ]; then
    ./safety_supervisor "$SHM" > supervisor.log 2>&1 &
else
    ./safety_supervisor "$SHM" "$CAP" > supervisor.log 2>&1 &
fi
sup=$!
sleep 1
sup_chid=$(sed -n "s/^SUPERVISOR_READY pid=$sup chid=\([0-9][0-9]*\)$/\1/p" supervisor.log)
test -n "$sup_chid"
./robot_sim "$sup" "$sup_chid" > robot.log 2>&1 &
robot=$!
sleep 1
robot_chid=$(sed -n "s/^ROBOT_READY pid=$robot chid=\([0-9][0-9]*\)$/\1/p" robot.log)
test -n "$robot_chid"
./robot_sim command "$robot" "$robot_chid" > commands.log 2>&1 &
commands=$!
./armed_lease "$MODE" "$SHM" "$sup" "$sup_chid" "$robot" "$CAP" "$commands"
EOF
    printf 'fixture_exit=%s\n' "$rc" >> "$out/$mode.log"
    cat "$out/$mode.log"
    [[ ${TEST_RED:-0} != 1 ]] || break
done
PYTHONPATH=host PYTHONDONTWRITEBYTECODE=1 python3 - "$out" <<'PY' | tee "$out/verdicts.jsonl"
import json,re,sys
from pathlib import Path
from limits import LIMITS_SHA256,R1_MS
root = Path(sys.argv[1])
fail = False
for name in ("kill","disconnect","expire"):
    path = root/f"{name}.log"
    if not path.exists():
        continue
    text = path.read_text()
    fault = re.search(r"lease_fault=\w+ fault_before_ns=(\d+) fault_after_ns=(\d+) observed_ns=(\d+) cause=(\d+) owner=(\d+) disconnected_live=(\d+)",text)
    reset = re.search(r"reset=PASS baseline_after_resume_ns=(\d+) unarmed_after_reset=PASS",text)
    limit = round(R1_MS*1e6)
    duration = (int(fault[3])-int(fault[1])) if fault else None
    passed = bool(fault and reset and "unarmed_baseline=PASS" in text
                  and "cleanup_and_untrusted_reset=PASS" in text and "fixture_exit=0" in text
                  and fault[4]=="4" and fault[6]=="1" and 0<=duration<=limit
                  and int(reset[1])>=2_000_000_000)
    print(json.dumps(dict(mode=name, verdict="PASS" if passed else "FAIL",
                          upper_ns=duration, limits_sha256=LIMITS_SHA256)))
    fail |= not passed
raise SystemExit(int(fail))
PY
