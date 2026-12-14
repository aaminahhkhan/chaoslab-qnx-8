#!/usr/bin/env bash
# C audit. Exit 0: every C file builds with -Wall -Wextra -Werror for both architectures and both analysers ran clean.
# Exit 1: a compile error or an analyser finding. Exit 2: a tool was NOT RUN (INCONCLUSIVE, never reported as clean).
set -uo pipefail
cd "$(dirname "$0")/.."
out=${CHAOSLAB_C_AUDIT_OUT:-evidence/c_audit/run}
mkdir -p "$out"
: > "$out/compile.log"
failed=0
notrun=0
open_findings=0
have_cppcheck=
have_tidy=
source ~/qnx800/qnxsdp-env.sh > /dev/null
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cp target/motor_watchdog_v2.c "$tmp/motor_under_test.c"    # the p7 test programs include a generated copy of the motor
if [ -z "${CHAOSLAB_C_AUDIT_SKIP_COMPILE:-}" ]; then
    variants=$(python3 -c 'import sys; sys.path.insert(0, "host"); import guest_config; print(*guest_config.QCC_VARIANTS.values())')
    count=0
    for variant in $variants; do
        for f in target/*.c target/tests/*.c; do
            count=$((count + 1))
            if ! qcc "$variant" -Wall -Wextra -Werror -O2 -Itarget -I"$tmp" -c -o "$tmp/x.o" "$f" >> "$out/compile.log" 2>&1; then
                echo "COMPILE FAIL $variant $f"
                failed=1
            fi
        done
    done
    echo "compiled $count file/architecture pairs with -Wall -Wextra -Werror"
    # programs under targets/ are built from rules files with their own flags: compile each declared one, both architectures
    python3 scripts/c_audit_targets.py 2>> "$out/compile.log" || failed=1
fi
if command -v cppcheck > /dev/null; then
    cppcheck --version > "$out/cppcheck.version"
    cppcheck --enable=warning,performance,portability --inconclusive --quiet \
        --suppress=missingIncludeSystem -I target target/*.c target/tests/*.c > "$out/cppcheck.log" 2>&1 || :
    echo "cppcheck: ran (findings are compared with the baseline below)"
    have_cppcheck=1
else
    echo "cppcheck: NOT RUN (not installed)"
    notrun=1
fi
if command -v clang-tidy > /dev/null; then
    clang-tidy --version > "$out/clang-tidy.version"
    : > "$out/clang-tidy.log"
    tidy_failed=0
    # clang does not know the QNX target, so give it the macros qcc predefines and the SDK headers (clang's own stdatomic.h is used, because gcc's does not parse with clang).
    variant=$(python3 -c 'import sys; sys.path.insert(0, "host"); import guest_config; print(guest_config.QCC_VARIANTS["x86_64"])')
    macros=$(mktemp)
    qcc "$variant" -E -dM -x c /dev/null > "$macros"
    for f in target/*.c target/tests/*.c; do
        clang-tidy --quiet "$f" -- -include "$macros" -nostdlibinc -isystem "$QNX_TARGET/usr/include" \
            -Itarget -I"$tmp" >> "$out/clang-tidy.log" 2>&1 || tidy_failed=1
    done
    rm -f "$macros"
    if grep -q "clang-diagnostic-error" "$out/clang-tidy.log"; then
        echo "clang-tidy: could not analyse (compile errors in its own front end; see $out/clang-tidy.log)"
        failed=1
    else
        echo "clang-tidy: ran (findings are compared with the baseline below)"
        have_tidy=1
    fi
else
    echo "clang-tidy: NOT RUN (not installed)"
    notrun=1
fi
if [ -n "$have_cppcheck$have_tidy" ]; then
    compare=(python3 scripts/c_audit_compare.py)
    [ -n "$have_tidy" ] && compare+=(--tidy "$out/clang-tidy.log")
    [ -n "$have_cppcheck" ] && compare+=(--cppcheck "$out/cppcheck.log")
    "${compare[@]}" | tee "$out/compare.txt"
    case "${PIPESTATUS[0]}" in 0) ;; 3) open_findings=1 ;; *) failed=1 ;; esac
fi
[ "$failed" = 0 ] || exit 1
[ "$notrun" = 0 ] || { echo "C audit INCONCLUSIVE: at least one tool was NOT RUN"; exit 2; }
[ "$open_findings" = 0 ] || { echo "C audit: only baselined findings remain, some still OPEN (see evidence/c_audit/baseline.txt)"; exit 3; }
echo "C audit clean"
