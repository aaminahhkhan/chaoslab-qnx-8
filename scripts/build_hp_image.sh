#!/usr/bin/env bash
# Build the bootable USB image for the HP EliteDesk 800 G1 (Intel I217-LM) from the installed QNX SDP 8.0 parts.
# Usage: scripts/build_hp_image.sh OUT_DIR      (OUT_DIR must not exist; the raw image is OUT_DIR/img/output/disk-hp800g1)
# HP_IMAGE_VARIANT=qemu-ide-test builds the QEMU-only test variant (IDE disk). Default: the USB image for the HP.
# Host-only: nothing is written to any disk or USB by this script. The recipe is in hardware/hp800g1/.
set -euo pipefail
out=${1:?output folder (must not exist)}
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
[ ! -e "$out" ] || { echo "refusing to reuse $out"; exit 3; }
out=$(realpath -m "$out")
source ~/qnx800/qnxsdp-env.sh > /dev/null
key=${QNX_SSH_PUBLIC_KEY:-$HOME/.ssh/id_ed25519.pub}
test -r "$key" || { echo "no ssh public key at $key"; exit 3; }
mkdir -p "$out/img/local/misc_files"
if [ "${HP_IMAGE_VARIANT:-usb}" = qemu-ide-test ]; then   # QEMU-only check of everything except the USB disk path; never written to a USB stick
    cp "$repo/hardware/hp800g1/misc/devb-ide-test.sh" "$out/img/local/misc_files/devb-usb-hp.sh"
    mkdir -p "$out/img/local/snippets"; echo "sbin/devb-eide" > "$out/img/local/snippets/ifs_files.custom"
else
    cp "$repo/hardware/hp800g1/misc/devb-usb-hp.sh" "$out/img/local/misc_files/"
fi
cp "$repo/hardware/hp800g1/misc/hp-netcheck.sh" "$repo/hardware/hp800g1/misc/hp-net-fixup.sh" "$out/img/local/misc_files/"
cp "${HP_NETWORK_CONF:-$repo/hardware/hp800g1/network.conf}" "$out/img/local/misc_files/hp-network.conf"
cd "$out/img"
mkqnximage --build --noprompt --type=hp800g1 --extra-dirs="$repo/hardware/hp800g1" --arch=x86_64 \
    --cpu=4 --ram=8G --usb=no --data-size=400 --hostname=chaoslab-hp --ssh-ident="$key" --force > "$out/build.log" 2>&1 || {
    tail -n 40 "$out/build.log" >&2; exit 1; }
ls -l output/disk-hp800g1 output/ifs.bin
sha256sum output/disk-hp800g1 | tee "$out/disk-hp800g1.sha256"
