#!/usr/bin/env bash
set -e -o pipefail
export PYTHONPATH=host
export PYTHONDONTWRITEBYTECODE=1
d1=${1:?pass the D1 raw terminal log}
clock=${2:?pass the paired raw clock CSV}
campaign=${3:?pass the campaign results CSV}
environment=()
if [[ -n ${4:-} ]]; then environment=(--environment "$4"); fi
run=$(mktemp -d results/runs/accuracy_XXXXXX)
echo "$run"
{
    set -x
    python3 -m unittest discover -s host/tests -v
    python3 host/d1_calibration.py "$d1" --out "$run/d1.json"
    python3 host/clock_quality.py "$clock" --out "$run/clock-quality.json"
    python3 host/observer_effect.py results/runs/trace_comparison_02/results.jsonl \
        --out "$run/observer-effect.json"
    python3 host/judge_report.py "$campaign" --calibration "$run/d1.json" \
        --clock "$run/clock-quality.json" "${environment[@]}" --out "$run/judge-report.md"
    python3 - "$run/judge-report.md" <<'PY'
from pathlib import Path
import sys

result = Path(sys.argv[1]).read_text()
assert "R1 · WITHHELD" in result
assert "R2 · VIOLATIONS OBSERVED" in result
assert "PASS" not in result
print("Real-data report withheld R1 and preserved R2 violations.")
PY
} 2>&1 | tee "$run/verification.log"
