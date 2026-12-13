#!/usr/bin/env bash
# C-9: `chaoslab_watch process_exit PID ...` must refuse a missing, non-numeric, trailing-junk, out-of-range, zero, negative or 1 pid
# with exit 2 before it watches anything. A valid pid (a running sleeper) must NOT be refused (negative control).
# Usage: scripts/test_q2_watch_args.sh [CASES]   (default: all cases)
set -eo pipefail
source ~/qnx800/qnxsdp-env.sh
source scripts/env.sh
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
cases=${1:-"abc 0 -1 1 12x HUGE WRAP EMPTY VALID"}
out=$(mktemp -d results/runs/q2_watch_args_XXXXXX)
guest="/tmp/${out##*/}"
printf '%s\n' "$out"
qcc "$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -Werror -O2 -Itarget -o "$out/chaoslab_watch" target/chaoslab_watch.c
qrun "mkdir '$guest'"
trap 'qrun "rm -rf $guest" >/dev/null 2>&1 || :' EXIT
qpush "$out/chaoslab_watch" "$guest/chaoslab_watch"
rc=0
timeout 120 ssh -oBatchMode=yes -oStrictHostKeyChecking=yes -p "$QPORT" "root@$QIP" \
    "cd '$guest' && CASES='$cases' sh -s" <<'EOF2' > "$out/guest.log" 2>&1 || rc=$?
for name in $CASES; do
    arg=$name
    [ "$name" = HUGE ] && arg=99999999999999999999
    [ "$name" = WRAP ] && arg=4294967298
    [ "$name" = EMPTY ] && arg=
    sleeper=0
    if [ "$name" = VALID ]; then sleep 30 & sleeper=$!; arg=$sleeper; fi
    ./chaoslab_watch process_exit "$arg" 1000 300 > watch.out 2>&1
    wrc=$?
    echo "WATCH_CASE name=$name rc=$wrc"
    [ "$sleeper" != 0 ] && kill -KILL "$sleeper" 2>/dev/null
    rm -f watch.out
done
echo GUEST_DONE
EOF2
printf 'ssh_rc=%s\n' "$rc"
python3 - "$out/guest.log" "$cases" <<'PY'
import re, sys
text = open(sys.argv[1]).read()
rows = {m["name"]: m["rc"] for m in re.finditer(r"^WATCH_CASE name=(\S+) rc=(\d+)$", text, re.M) for m in [{"name": m.group(1), "rc": m.group(2)}]}
bad = []
for name in sys.argv[2].split():
    rc = rows.get(name)
    if rc is None:
        print(f"INCONCLUSIVE: no result for case {name}"); sys.exit(2)
    ok = (rc != "2") if name == "VALID" else (rc == "2")
    print(f"case={name} rc={rc} {'OK' if ok else 'BAD'}")
    if not ok:
        bad.append(name)
if "GUEST_DONE" not in text:
    print("INCONCLUSIVE: guest script did not finish"); sys.exit(2)
print("FAIL" if bad else "PASS (no violation seen in these cases; not proof)")
sys.exit(1 if bad else 0)
PY
