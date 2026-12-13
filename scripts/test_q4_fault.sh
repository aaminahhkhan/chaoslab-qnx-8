#!/usr/bin/env bash
# Q4: inject one infrastructure fault into a running `chaoslab run` on the real guest and judge the result from files.
# Usage: scripts/test_q4_fault.sh sshdrop|sigkill|diskfull [OUT_PARENT]
# sshdrop: kill the ssh client of the trial in flight. sigkill: SIGKILL the campaign process. diskfull: fill the guest /tmp.
set -uo pipefail
fault=${1:?fault}
parent=${2:-results/runs/q4}
source ~/qnx800/qnxsdp-env.sh > /dev/null
source scripts/env.sh > /dev/null
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
mkdir -p "$parent"
run=$(mktemp -d "$parent/${fault}_XXXXXX")
cases=${CASES:-30}
echo "run folder: $run"
./chaoslab run --suite safety --seed 11 --cases "$cases" --out "$run/out" > "$run/chaoslab.out" 2>&1 &
cl=$!
ledger=
for _ in $(seq 1 400); do
    ledger=$(ls "$run"/out/*/results.jsonl 2> /dev/null | head -1)
    [ -n "$ledger" ] && [ "$(wc -l < "$ledger")" -ge 3 ] && break
    sleep 0.25
done
[ -n "$ledger" ] || { echo "INCONCLUSIVE: the ledger never appeared"; kill "$cl" 2> /dev/null; exit 2; }
cp "$ledger" "$run/ledger_at_fault.jsonl"
case "$fault" in
    sshdrop)
        hit=0
        for _ in $(seq 1 400); do
            if pkill -9 -f "ssh.*chaoslab-matrix"; then hit=1; break; fi
            sleep 0.05
        done
        echo "ssh client killed: $hit" > "$run/injection.txt"
        ;;
    sigkill)
        pkill -9 -f "host/supervised_campaign.py"
        echo "campaign process killed" > "$run/injection.txt"
        ;;
    diskfull)
        qrun "dd if=/dev/zero of=/tmp/q4fill bs=1024 count=104000 2>/dev/null; df -k /tmp | tail -1" > "$run/injection.txt" 2>&1
        ;;
    *) echo "unknown fault $fault"; exit 3 ;;
esac
code=none
if wait "$cl"; then code=0; else code=$?; fi
echo "chaoslab exit $code"
# What the fault left on the guest, recorded before it is cleaned up.
qrun 'pidin ar | grep -E "motor|nav|hog|chaoslab_|inject" | grep -v grep; ls -d /tmp/chaoslab-matrix-* /tmp/supervised_* 2>/dev/null; df -k /tmp | tail -1' > "$run/guest_after.txt" 2>&1 || :
[ "$fault" = diskfull ] && { qrun "rm -f /tmp/q4fill; sync; sleep 3; df -k /tmp | tail -1" > "$run/after_cleanup_df.txt" 2>&1; }
python3 scripts/q4_fault_summary.py "$run/out" "$fault" "$code" | tee "$run/summary.txt"
