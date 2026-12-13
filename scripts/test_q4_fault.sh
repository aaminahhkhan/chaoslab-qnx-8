#!/usr/bin/env bash
# Q4: inject one infrastructure fault into a running `chaoslab run` on the real guest and judge the result from files.
# Usage: scripts/test_q4_fault.sh sshdrop|sigkill|sigint|diskfull|reboot [OUT_PARENT]
# AFTER_ROWS=N waits for N ledger rows first (default 3; 33 of 30 per build hits the second build). sshdrop: kill the ssh client of the trial in flight. sigkill: SIGKILL the campaign process. diskfull: fill the guest /tmp. reboot: run `reboot` inside the guest (the QEMU process stays up; only run it with the owner's OK).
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
# Own process group, so a Ctrl-C style SIGINT can go to the whole group the way a terminal sends it.
# A shell background job starts with SIGINT ignored, so a plain launch would never see the interrupt; reset it to the default first (like a terminal job).
setsid python3 -c 'import os, signal, sys; signal.signal(signal.SIGINT, signal.SIG_DFL); os.execv(sys.argv[1], sys.argv[1:])' ./chaoslab run --suite safety --seed 11 --cases "$cases" --out "$run/out" > "$run/chaoslab.out" 2>&1 &
cl=$!
ledger=
for _ in $(seq 1 1600); do
    ledger=$(ls "$run"/out/*/results.jsonl 2> /dev/null | head -1)
    [ -n "$ledger" ] && [ "$(wc -l < "$ledger")" -ge "${AFTER_ROWS:-3}" ] && break
    sleep 0.25
done
[ -n "$ledger" ] || { echo "INCONCLUSIVE: the ledger never appeared"; kill "$cl" 2> /dev/null; exit 2; }
cp "$ledger" "$run/ledger_at_fault.jsonl"
sleep "${DELAY:-0}"   # DELAY=4 lets the next trial start on the guest before the fault, so it is hit mid-trial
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
    sigint)
        kill -INT -- "-$cl"
        echo "SIGINT sent to process group $cl" > "$run/injection.txt"
        ;;
    diskfull)
        qrun "dd if=/dev/zero of=/tmp/q4fill bs=1024 count=104000 2>/dev/null; df -k /tmp | tail -1" > "$run/injection.txt" 2>&1
        ;;
    reboot)
        # A marker in RAM (/dev/shmem) disappears only if the guest really restarts. The shutdown flag that means "do not reboot" powers the guest off; never use it.
        qrun "touch /dev/shmem/q4_boot_marker && test -e /dev/shmem/q4_boot_marker" > "$run/injection.txt" 2>&1 || { echo "INCONCLUSIVE: no boot marker could be written"; kill "$cl" 2> /dev/null; exit 2; }
        qrun "shutdown -S reboot" >> "$run/injection.txt" 2>&1 || :
        echo "in-guest reboot issued (shutdown -S reboot)" >> "$run/injection.txt"
        ;;
    *) echo "unknown fault $fault"; exit 3 ;;
esac
code=none
if wait "$cl"; then code=0; else code=$?; fi
echo "chaoslab exit $code"
if [ "$fault" = reboot ]; then   # wait (at most 180 s) for the guest to answer ssh again; the result is recorded either way
    up=0
    for _ in $(seq 1 90); do qrun true > /dev/null 2>&1 && { up=1; break; }; sleep 2; done
    echo "guest back after reboot: $up" >> "$run/injection.txt"
    if [ "$up" = 1 ] && qrun "test -e /dev/shmem/q4_boot_marker" > /dev/null 2>&1; then
        echo "INCONCLUSIVE: the guest did not reboot (the RAM boot marker survived), so this run proves nothing about a reboot" | tee -a "$run/injection.txt"
        exit 2
    fi
    echo "boot marker gone: the guest really restarted" >> "$run/injection.txt"
fi
# What the fault left on the guest, recorded before it is cleaned up.
qrun 'pidin ar | grep -E "motor|nav|hog|chaoslab_|inject" | grep -v grep; ls -d /tmp/chaoslab-matrix-* /tmp/supervised_* 2>/dev/null; df -k /tmp | tail -1' > "$run/guest_after.txt" 2>&1 || :
[ "$fault" = diskfull ] && { qrun "rm -f /tmp/q4fill; sync; sleep 3; df -k /tmp | tail -1" > "$run/after_cleanup_df.txt" 2>&1; }
python3 scripts/q4_fault_summary.py "$run/out" "$fault" "$code" | tee "$run/summary.txt"
