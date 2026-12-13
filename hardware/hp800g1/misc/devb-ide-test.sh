#!/bin/sh
# QEMU-ONLY test variant (never for the HP): QEMU cannot run the guest USB drivers reliably, so the test image reads its disk through IDE.
devb-eide "$@"
waitfor /dev/hd0 30 || { echo "devb-ide-test: no disk"; exit 1; }
