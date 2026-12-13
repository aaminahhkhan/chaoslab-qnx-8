#!/usr/bin/env bash
# Old-binary vs new-binary nav/motor runs, alternating (declared in evidence/c28/declaration.json). OLD_REV is the commit before the C-2/C-8 fixes.
set -uo pipefail
cd "$(dirname "$0")/.."
OLD_REV=${OLD_REV:?commit of the old source}; parent=${1:-results/runs/c28}; n=${2:-3}
source ~/qnx800/qnxsdp-env.sh > /dev/null; source scripts/env.sh > /dev/null
eval "$(python3 host/guest_config.py --shell)" || exit 3
mkdir -p "$parent/src_old"; abs=$(realpath -m "$parent")
[ -e "$parent/src_old/chaoslab" ] || git archive "$OLD_REV" | tar -x -C "$parent/src_old"
for i in $(seq 1 "$n"); do
    for which in old new; do
        out="$parent/navmotor_${which}_$i"
        [ -e "$out" ] && { echo "refusing to reuse $out"; exit 3; }
        qrun 'pidin ar | grep -E "motor|nav|hog|safety_sup" | grep -v grep' > /dev/null 2>&1 && { echo "INCONCLUSIVE: the guest is not idle"; exit 2; }
        if [ "$which" = old ]; then root="$parent/src_old"; else root=.; fi
        (cd "$root" && ./chaoslab run --suite safety --seed 11 --cases 30 --out "$abs/navmotor_${which}_$i") > "$parent/navmotor_${which}_$i.out" 2>&1
        echo "$which $i exit $?" | tee -a "$parent/ab.log"
    done
done
