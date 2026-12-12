#!/usr/bin/env bash
set -eo pipefail
source ~/qnx800/qnxsdp-env.sh
export QIP=127.0.0.1 QPORT=2226 PYTHONDONTWRITEBYTECODE=1
export CHAOSLAB_QMP_SOCKET="${CHAOSLAB_QMP_SOCKET:-$PWD/results/runs/phase_a_kvm_OumGxk/qmp.sock}"
exec python3 host/supervised_campaign.py "$@"
