#!/usr/bin/env bash
# R2 investigation (declared in evidence/r2_investigation/declaration.json): tick lateness of motor_fixed with the host idle vs busy.
set -uo pipefail
cd "$(dirname "$0")/.."
source ~/qnx800/qnxsdp-env.sh > /dev/null; source scripts/env.sh > /dev/null
eval "$(python3 host/guest_config.py --shell)" || exit 3
out=${1:?output folder}; secs=${SECS:-120}; order=${ORDER:-"IDLE BUSY BUSY IDLE IDLE BUSY"}
[ -e "$out" ] && { echo "refusing to reuse $out"; exit 3; }
mkdir -p "$out"
qcc "$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -Werror -O2 -Itarget -DSTALE_TIMEOUT_MS=30 -o "$out/motor_fixed" target/motor.c || exit 3
qcc "$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -Werror -O2 -Itarget -o "$out/nav" target/nav.c || exit 3
qcc "$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -Werror -O2 -Itarget -o "$out/inject" target/inject.c || exit 3
sha256sum "$out"/motor_fixed "$out"/nav "$out"/inject > "$out/binaries.sha256"
i=0
for cond in $order; do
    i=$((i+1)); g="/tmp/r2host_$i"
    qrun 'pidin ar | grep -E "motor|nav|hog|safety_sup" | grep -v grep' > /dev/null 2>&1 && { echo "INCONCLUSIVE: guest not idle before run $i"; exit 2; }
    free_kb=$(qrun "df -k /tmp | tail -1" | awk '{print $4}'); (( free_kb > 40000 )) || { echo "guest space low"; exit 2; }
    qrun "rm -rf $g; mkdir $g"; for b in motor_fixed nav inject; do qpush "$out/$b" "$g/$b" || exit 3; done
    pids=()
    if [ "$cond" = BUSY ]; then for _ in $(seq "$(nproc)"); do ( while :; do :; done ) & pids+=($!); done; fi
    qrun "cd $g; rm -f /tmp/motor.csv; ./motor_fixed > motor.log 2>&1 & m=\$!; sleep 1; ./nav > nav.log 2>&1 & n=\$!; sleep $secs; ./inject shutdown; wait \$m; kill \$n 2>/dev/null; echo done" > "$out/run$i.guest.txt" 2>&1
    for p in "${pids[@]}"; do kill -KILL "$p" 2>/dev/null; wait "$p" 2>/dev/null; done
    qpull /tmp/motor.csv "$out/run$i.$cond.motor.csv" || echo "pull failed run $i" >> "$out/errors.txt"
    qrun "rm -rf $g /tmp/motor.csv" > /dev/null 2>&1
    echo "run $i $cond done"
done
python3 - "$out" <<'PY'
import sys, glob, csv
rows = []
for f in sorted(glob.glob(sys.argv[1] + "/run*.motor.csv")):
    late = []; stops = 0
    for r in csv.DictReader(open(f)):
        if r["event"] == "TICK_LATE": late.append(int(r["b"]) / 1e6)
        if r["event"] == "STOP": stops += 1
    late.sort(); n = len(late)
    q = lambda p: late[min(n - 1, int(p * n))] if n else float("nan")
    rows.append((f.split("/")[-1], n, sum(1 for x in late if x > 5.0), q(0.99), q(0.999), late[-1] if n else float("nan"), stops))
print("file ticks over_5ms p99_ms p99.9_ms max_ms stops")
for r in rows: print("%s %d %d %.3f %.3f %.3f %d" % r)
PY
