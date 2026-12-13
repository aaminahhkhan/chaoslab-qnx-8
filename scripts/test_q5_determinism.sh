#!/usr/bin/env bash
# Q5: make the same run twice on the real guest (one after the other) and compare them with scripts/determinism_check.py.
# Usage: scripts/test_q5_determinism.sh NAME RULES_FILE SEED CASES [PARENT]     (guest only; nothing else may use the guest meanwhile)
set -uo pipefail
name=${1:?name}; rules=${2:?rules file}; seed=${3:?seed}; cases=${4:?cases}; parent=${5:-results/runs/q5}
source ~/qnx800/qnxsdp-env.sh > /dev/null
source scripts/env.sh > /dev/null
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
mkdir -p "$parent"
for n in 1 2; do
    out="$parent/${name}_$n"
    [ -e "$out" ] && { echo "refusing to reuse $out"; exit 3; }
    qrun 'pidin ar | grep -E "motor|nav|hog|safety_sup|feeder|heater" | grep -v grep' > /dev/null 2>&1 && { echo "INCONCLUSIVE: the guest is not idle"; exit 2; }
    ./chaoslab run --suite safety --target "$rules" --seed "$seed" --cases "$cases" --out "$out" > "$parent/${name}_$n.out" 2>&1
    echo "run $n exit $?" | tee -a "$parent/${name}.log"
done
python3 scripts/determinism_check.py "$parent/${name}_1" "$parent/${name}_2" | tee "$parent/${name}_determinism.txt"
