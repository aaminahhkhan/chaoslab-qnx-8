#!/usr/bin/env bash
set -eo pipefail
source ~/qnx800/qnxsdp-env.sh >&2
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
export CHAOSLAB_QMP_SOCKET=results/runs/phase_a_kvm_OumGxk/qmp.sock
source scripts/env.sh
out=$1 mode=$2
leaf=${out#results/runs/phase_b_observers_}
[[ $leaf =~ ^[a-f0-9]+/[a-z-]+$ ]]
guest="/tmp/phase-b-heartbeat-${leaf/\//-}"
PYTHONDONTWRITEBYTECODE=1 python3 host/run_fingerprint.py "$out/environment.json"
qrun "mkdir '$guest'"
qcc "$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -Werror -O2 -Itarget -o "$out/heartbeat" target/tests/phase_b_heartbeat.c
qpush "$out/heartbeat" "$guest/heartbeat"
qpull "$guest/heartbeat" "$out/heartbeat.deployed"
cmp "$out/heartbeat" "$out/heartbeat.deployed"
sha256sum "$out/heartbeat.deployed" spec/limits.toml > "$out/artifacts.sha256"
PYTHONPATH=host PYTHONDONTWRITEBYTECODE=1 python3 scripts/run_phase_b_observers.py --backend "$out" "$mode" "$guest/heartbeat"
