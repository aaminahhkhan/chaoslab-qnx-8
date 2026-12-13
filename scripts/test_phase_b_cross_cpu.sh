#!/usr/bin/env bash
set -eo pipefail
source ~/qnx800/qnxsdp-env.sh
source scripts/env.sh
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
out=$(mktemp -d results/runs/phase_b_cross_cpu_XXXXXX)
guest="/tmp/${out##*/}"
printf '%s\n' "$out"
PYTHONDONTWRITEBYTECODE=1 python3 host/run_fingerprint.py "$out/environment.json"
sha256sum spec/limits.toml > "$out/limits.sha256"
qrun "mkdir '$guest'"
qcc "$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -Werror -O2 -Itarget -o "$out/reference" target/tests/d1_cross_cpu.c
qpush "$out/reference" "$guest/reference"
qpull "$guest/reference" "$out/reference.deployed"
cmp "$out/reference" "$out/reference.deployed"
sha256sum "$out/reference.deployed" > "$out/deployed.sha256"
timeout 10 ssh -oBatchMode=yes -oStrictHostKeyChecking=yes -p "$QPORT" "root@$QIP" \
    "'$guest/reference'" > "$out/samples.csv" 2> "$out/target.stderr"
PYTHONPATH=host PYTHONDONTWRITEBYTECODE=1 python3 host/d1_cross_cpu.py "$out/samples.csv" > "$out/report.json"
