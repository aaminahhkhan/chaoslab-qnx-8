# Source this file:  source scripts/env.sh
# Helpers to work with the QNX virtual machine over SSH.
# 1) If QNX shows a different IP (run ifconfig vtnet0 in the QNX window), edit QIP or export it first.
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)"
# The ssh command runs in a minimal shell on QNX, so we give it a PATH first.
export QPATH='export PATH=/system/bin:/proc/boot:/usr/bin:/bin'

qrun()  { ssh -p "$QPORT" -o StrictHostKeyChecking=accept-new "root@$QIP" "$QPATH; $*"; }
qpush() { cat "$1" | qrun "cat > $2; chmod +x $2"; }     # qpush localfile /tmp/remotefile
qpull() { qrun "cat $1" > "$2"; }                         # qpull /tmp/remotefile localfile
