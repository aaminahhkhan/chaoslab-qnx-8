#!/usr/bin/env bash
set -e -o pipefail
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
pid=${1:?pass the live QEMU WSL PID}
[[ "$pid" =~ ^[0-9]+$ ]]
test -r "/proc/$pid/cmdline"
source ~/qnx800/qnxsdp-env.sh
source scripts/env.sh

printf '\n[WSL host]\n'
uname -a
lscpu | awk -F: '/^Model name|^CPU\(s\)/ {print}'
for entry in current_clocksource available_clocksource; do
    printf '%s=' "$entry"
    cat "/sys/devices/system/clocksource/clocksource0/$entry"
done
printf '\n[QEMU argv, one argument per line]\n'
tr '\0' '\n' < "/proc/$pid/cmdline"
printf '\n[QEMU tasks and affinities]\n'
for task in "/proc/$pid"/task/*; do
    awk '/^(Name|Pid|Cpus_allowed_list):/ {print}' "$task/status"
done
printf 'QEMU task count='
find "/proc/$pid/task" -mindepth 1 -maxdepth 1 -type d | wc -l
qemu_bin=$(readlink "/proc/$pid/exe")
"$qemu_bin" --version
"$qemu_bin" -accel help
if ls -l "/proc/$pid/fd" 2>/dev/null | grep -E 'anon_inode:.*kvm-vm| -> /dev/kvm' > /dev/null; then
    echo 'KVM-related descriptor observed. Confirm VM accelerator with QMP when available.'
else
    echo 'Active accelerator VERIFY. The capability list above is not a live accelerator query.'
fi

printf '\n[QNX guest]\n'
qrun 'uname -a; pidin info; df -k /tmp'
local_probe=$(mktemp)
guest_probe="/tmp/chaoslab-clock-info-$$"
trap 'rm -f "$local_probe"' EXIT
qcc "$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -O2 -o "$local_probe" target/clock_info.c
qrun "set -C; cat > '$guest_probe' && chmod 700 '$guest_probe'" < "$local_probe"
qrun "'$guest_probe'; status=\$?; rm -f '$guest_probe'; exit \$status"
