#!/usr/bin/env bash
set -eo pipefail
source ~/qnx800/qnxsdp-env.sh
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
export PYTHONDONTWRITEBYTECODE=1
export CHAOSLAB_QMP_SOCKET="${CHAOSLAB_QMP_SOCKET:-$PWD/results/runs/phase_a_kvm_OumGxk/qmp.sock}"
exec python3 host/supervised_campaign.py "$@"
