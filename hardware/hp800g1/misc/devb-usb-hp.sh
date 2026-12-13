#!/bin/sh
# Stands in for devb-eide on the HP. Starts the USB stack, then the USB mass-storage block driver in plug-and-play mode (`cam pnp`: it does NOT
# exit when no stick is enumerated yet, which is what the first HP try did) and waits for the disk. devb-umass names its disk /dev/hd0 and the
# partitions /dev/hd0t177, t178, t179, which is what the rest of the start-up scripts expect.
# If the stick does not show up it retries with other USB controller settings (both, EHCI only, xHCI only) before giving up.
# NO SATA or IDE driver is started anywhere in this image, so the PC's own hard disk (Windows) is never opened.
# (No shell pipes here: the pipe service starts later in the boot.)
BLK="cache=64M,auto=partition,vnode=2000,ncache=2000,commit=low"

# Mount the three partitions HERE, with sync=optional. A USB stick cannot flush its cache, and fs-qnx6 then refuses read/write ("Read-only file system")
# unless told sync=optional (QNX documentation, fs-qnx6.so). The image's own mount_fs.sh exits at once when /data and /system already exist.
# Risk, stated plainly: without cache flushing a power cut can damage the stick; this is a test target and the image can be rewritten.
mount_partitions() {
    mount -t qnx6 -o sync=optional /dev/hd0t177 /boot
    mount -t qnx6 -o noatime,sync=optional /dev/hd0t178 /system
    mount -t qnx6 -o sync=optional /dev/hd0t179 /data
    echo "devb-usb-hp: partitions mounted"
}

try_usb() {   # $1 = label, rest = io-usb-otg arguments
    label=$1; shift
    echo "devb-usb-hp: attempt '$label': io-usb-otg $*"
    io-usb-otg "$@"
    waitfor /dev/usb 20 || { echo "devb-usb-hp: USB stack did not start"; return 1; }
    sleep 6                                   # ports need a few seconds to enumerate
    devb-umass cam pnp blk $BLK
    if waitfor /dev/hd0 45; then
        sleep 2
        echo "devb-usb-hp: USB disk ready (attempt '$label')"
        mount_partitions
        on -d -t /dev/con1 /proc/boot/hp-netcheck.sh   # on-screen network status for a photo
        on -d -t /dev/con1 /proc/boot/hp-net-fixup.sh  # fixed address if the router gives no DHCP lease
        return 0
    fi
    echo "devb-usb-hp: no USB disk with '$label'"
    slay devb-umass
    slay io-usb-otg
    sleep 3
    return 1
}

try_usb both -d hcd-ehci -d hcd-xhci && exit 0
try_usb ehci -d hcd-ehci && exit 0
try_usb xhci -d hcd-xhci && exit 0

# Failure: show what the USB stack saw, so a photo of the screen says why. A shell is still open on this console.
echo "devb-usb-hp: NO USB DISK after three attempts. /dev:"
ls /dev
io-usb-otg -d hcd-ehci -d hcd-xhci
sleep 8
echo "devb-usb-hp: usb -v:"
usb -v > /dev/shmem/usb-v.txt 2>&1
cat /dev/shmem/usb-v.txt
slog2info > /dev/shmem/slog.txt 2>&1
echo "devb-usb-hp: USB lines of the system log:"
grep -iE "xhci|ehci|usb|umass|hcd" /dev/shmem/slog.txt
exit 1
