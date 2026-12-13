#!/usr/bin/env bash
# Create a private, loopback-only QNX guest for Phase A KVM measurements.
set -e -o pipefail
source ~/qnx800/qnxsdp-env.sh
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
cd "$repo"
port=${QPORT:-$(python3 "$(dirname "$0")/../host/guest_config.py" --get port)}
key=${QNX_SSH_PUBLIC_KEY:-$HOME/.ssh/id_ed25519.pub}
test -r "$key"
vm=$(mktemp -d "$repo/results/runs/phase_a_kvm_XXXXXX")
printf 'KVM run: %s\n' "$vm"
(
    mkdir "$vm/image"
    cd "$vm/image"
    mkqnximage --build --noprompt --type=qemu --arch=x86_64 --cpu=2 --ram=1G \
        --data-size=120 --ssh-ident="$key"
) > "$vm/image-build.log" 2>&1 || {
    tail -n 50 "$vm/image-build.log" >&2
    exit 1
}

qemu-system-x86_64 -accel kvm -cpu host -smp 2 -m 1G \
    -kernel "$vm/image/output/ifs.bin" \
    -drive "file=$vm/image/output/disk-qemu.vmdk,format=vmdk,if=ide,id=drv0" \
    -netdev "user,id=net0,hostfwd=tcp:${QIP:-127.0.0.1}:$port-:22" \
    -device virtio-net-pci,netdev=net0 \
    -object rng-random,filename=/dev/urandom,id=rng0 -device virtio-rng-pci,rng=rng0 \
    -display none -monitor none \
    -chardev "socket,id=serial,path=$vm/serial.sock,server=on,wait=off,logfile=$vm/serial.log" \
    -serial chardev:serial -qmp "unix:$vm/qmp.sock,server=on,wait=off" \
    -pidfile "$vm/qemu.pid" -daemonize

python3 - "$vm/qmp.sock" <<'PY' | tee "$vm/kvm.json"
import json
import socket
import sys

with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
    connection.settimeout(5)
    connection.connect(sys.argv[1])
    with connection.makefile("rwb") as stream:
        json.loads(stream.readline())
        def command(name):
            stream.write(json.dumps({"execute": name}).encode() + b"\n")
            stream.flush()
            while True:
                response = json.loads(stream.readline())
                if "error" in response:
                    raise RuntimeError(response["error"])
                if "return" in response:
                    return response["return"]

        command("qmp_capabilities")
        state = command("query-kvm")
        print(json.dumps(state))
        if not state.get("enabled"):
            raise SystemExit("KVM is not enabled")
PY
printf 'QIP=%s QPORT=%s\n' "${QIP:-127.0.0.1}" "$port"

