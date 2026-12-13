#!/usr/bin/env bash
# Red/green lease and reset control on the dedicated loopback KVM guest.
set -eo pipefail
source ~/qnx800/qnxsdp-env.sh
source scripts/env.sh
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
out=$(mktemp -d results/runs/phase_b_lease_XXXXXX)
guest="/tmp/${out##*/}"
printf '%s\n' "$out"
PYTHONDONTWRITEBYTECODE=1 python3 host/run_fingerprint.py "$out/environment.json"
qrun "mkdir '$guest'"
for binary in safety_supervisor robot_sim armed_lease; do
    source="target/$binary.c"
    [[ $binary != armed_lease ]] || source=target/tests/armed_lease.c
    if [[ $binary == safety_supervisor && -n ${LEASE_MUTATION:-} ]]; then
        python3 - "$source" "$out/supervisor-mutant.c" "$LEASE_MUTATION" <<'PY'
from pathlib import Path
import sys
source, output, mode = sys.argv[1:]
changes = {
    "unauthorized-reset": ("frame->command_ns != state->capability",
                           "(frame->command_ns != state->capability && frame->kind != SUPERVISION_RESET)"),
    "early-rearm": ("now - state->baseline_ns >= HEALTHY_BASELINE_NS",
                    "now - state->baseline_ns >= 20000000"),
}
old, new = changes[mode]
text = Path(source).read_text()
if text.count(old) != 1:
    raise ValueError("Mutation anchor must occur exactly once")
Path(output).write_text(text.replace(old, new))
PY
        printf '%s\n' "$LEASE_MUTATION" > "$out/mutation.txt"
        source="$out/supervisor-mutant.c"
    fi
    qcc "$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -Werror -O2 -Itarget -o "$out/$binary" "$source"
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
    [[ -z ${LEASE_MUTATION:-} ]] || break
    [[ ${TEST_RED:-0} != 1 ]] || break
done
PYTHONPATH=host PYTHONDONTWRITEBYTECODE=1 python3 host/lease_verifier.py "$out" | tee "$out/verdicts.jsonl"
