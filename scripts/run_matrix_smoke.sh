#!/usr/bin/env bash
set -e -o pipefail
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
source ~/qnx800/qnxsdp-env.sh
source scripts/env.sh

run=$(mktemp -d results/runs/matrix_timed_XXXXXX)
guest="/tmp/${run##*/}"
echo "$run"
{
  set -x
  qrun "mkdir '$guest'"
  for helper in hog_ms inject nav motor_watchdog_v2; do
    qcc "$CHAOSLAB_QCC_VARIANT" -Wall -Wextra -O2 -Itarget \
      -o "$run/$helper" "target/$helper.c"
    qrun "cat > '$guest/$helper' && chmod 700 '$guest/$helper'" < "$run/$helper"
  done
  PYTHONDONTWRITEBYTECODE=1 python3 host/matrix.py --build motor_watchdog_v2 \
    --n 8 --out "$run/watchdog_v2" --helpers "$guest" --candidate
} 2>&1 | tee "$run/terminal.log"
