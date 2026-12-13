#!/usr/bin/env bash
set -eo pipefail
source ~/qnx800/qnxsdp-env.sh
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
export PYTHONDONTWRITEBYTECODE=1
# Only the QEMU/KVM guest (require_kvm = true) has a control socket; real hardware has none and must never borrow the VM's.
if [ "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --get require_kvm)" = "True" ]; then
    export CHAOSLAB_QMP_SOCKET="${CHAOSLAB_QMP_SOCKET:-$PWD/results/runs/phase_a_kvm_OumGxk/qmp.sock}"
else
    unset CHAOSLAB_QMP_SOCKET    # a shell that started a VM run still has the VM's socket exported; never pass it to real hardware
fi
exec python3 host/supervised_campaign.py "$@"
