#!/usr/bin/env bash
# Q4: SIGKILL a run, leave a half-written line at the end of its ledger (the tear is written by this script, a real SIGKILL
# between whole-row writes rarely makes one), then `chaoslab run --resume` on the real guest. Judged from files.
set -uo pipefail
source ~/qnx800/qnxsdp-env.sh > /dev/null
parent=${1:-results/runs/q4}
if [ -z "${RUN:-}" ]; then   # RUN=folder reuses a run already killed and torn (its ledger_before_resume.jsonl is kept)
    bash scripts/test_q4_fault.sh sigkill "$parent" | tee /tmp/q4_torn_first.txt | tail -3
    run=$(sed -n 's/^run folder: //p' /tmp/q4_torn_first.txt)
    ledger=$(ls "$run"/out/*/results.jsonl)
    rows_before=$(wc -l < "$ledger")
    printf '{"scenario_id": %s, "build": "motor_bu' "$rows_before" >> "$ledger"
    cp "$ledger" "$run/ledger_before_resume.jsonl"
else
    run=$RUN
    rows_before=$(($(wc -l < "$run/ledger_before_resume.jsonl")))
fi
./chaoslab run --suite safety --seed 11 --cases "${CASES:-30}" --out "$run/out" --resume > "$run/resume.out" 2>&1
echo "resume exit $?"
python3 - "$run" "$rows_before" << 'PYEOF'
import json, sys
from pathlib import Path
run, before_rows = Path(sys.argv[1]), int(sys.argv[2])
r = next((run / "out").glob("supervised_*"))
before = (run / "ledger_before_resume.jsonl").read_bytes()
after = (r / "results.jsonl").read_bytes()
partial = (r / "results.partial").read_bytes() if (r / "results.partial").exists() else b""
whole = before[:before.rindex(b"\n") + 1]
done = json.loads((r / "completion.json").read_text())
facts = dict(rows_before_tear=before_rows, rows_after=len(after.splitlines()), whole_prefix_kept=after.startswith(whole),
             tail_in_partial=partial.startswith(before[len(whole):]), quarantined_bytes=done.get("quarantined_bytes"),
             resumed_rows=done.get("resumed_rows"), every_line_valid=all(json.loads(l) for l in after.splitlines()))
print(json.dumps(facts, sort_keys=True))
# quarantined_bytes is the size of results.partial: the torn tail plus the newline that ends it
ok = (facts["whole_prefix_kept"] and facts["tail_in_partial"] and facts["every_line_valid"] and facts["rows_after"] == 60
      and facts["quarantined_bytes"] == len(before) - len(whole) + 1 and facts["resumed_rows"] == before_rows)
print("TORN_RESUME_OK" if ok else "TORN_RESUME_VIOLATION")
sys.exit(0 if ok else 1)
PYEOF
