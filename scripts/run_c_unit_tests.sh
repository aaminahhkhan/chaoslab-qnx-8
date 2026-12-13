#!/usr/bin/env bash
# Build the C unit tests from a target source folder and run them on the QNX guest.
# Usage: scripts/run_c_unit_tests.sh [TARGET_DIR] [OUT_DIR]     (default TARGET_DIR: target)
# Exit 0 only if every unit program built, ran, and exited 0. Build failure: 3. A program that ran and failed: 1.
set -eo pipefail
source ~/qnx800/qnxsdp-env.sh > /dev/null
source scripts/env.sh > /dev/null
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
tdir=${1:-target}
out=${2:-$(mktemp -d results/runs/c_unit_XXXXXX)}
mkdir -p "$out"
guest="/tmp/c_unit_$$"
units=(chaoslab_cmd_unit flight_recorder_unit trial_deadline_unit)
for unit in "${units[@]}"; do
    qcc "$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -Werror -O2 -I"$tdir" -o "$out/$unit" "$tdir/tests/$unit.c" > "$out/$unit.build.log" 2>&1 || {
        echo "BUILD_FAILED $unit"; exit 3; }
done
qrun "mkdir $guest"
trap 'qrun "rm -rf $guest" > /dev/null 2>&1 || :' EXIT
for unit in "${units[@]}"; do qpush "$out/$unit" "$guest/$unit"; done
status=0
for unit in "${units[@]}"; do
    rc=0
    timeout 60 ssh -oBatchMode=yes -oStrictHostKeyChecking=yes -p "$QPORT" "root@$QIP" \
        "cd $guest && ./$unit; echo UNIT_EXIT=\$?" > "$out/$unit.out" 2>&1 || rc=$?
    code=$(sed -n 's/^UNIT_EXIT=\([0-9][0-9]*\)$/\1/p' "$out/$unit.out")
    echo "UNIT $unit exit=${code:-missing} ssh=$rc"
    [ "$code" = 0 ] || status=1
done
exit $status
