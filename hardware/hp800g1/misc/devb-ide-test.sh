#!/bin/sh
# QEMU-ONLY test variant (never for the HP): QEMU cannot run the guest USB drivers reliably, so the test image reads its disk through IDE.
devb-eide "$@"
waitfor /dev/hd0 30 || { echo "devb-ide-test: no disk"; exit 1; }

# Mount the three partitions HERE, with sync=optional. A USB stick cannot flush its cache, and fs-qnx6 then refuses read/write ("Read-only file system")
# unless told sync=optional (QNX documentation, fs-qnx6.so). The image's own mount_fs.sh exits at once when /data and /system already exist.
# Risk, stated plainly: without cache flushing a power cut can damage the stick; this is a test target and the image can be rewritten.
mount_partitions() {
    mount -t qnx6 -o sync=optional /dev/hd0t177 /boot
    mount -t qnx6 -o noatime,sync=optional /dev/hd0t178 /system
    mount -t qnx6 -o sync=optional /dev/hd0t179 /data
    echo "devb-usb-hp: partitions mounted"
}
mount_partitions
on -d -t /dev/con1 /proc/boot/hp-netcheck.sh
on -d -t /dev/con1 /proc/boot/hp-net-fixup.sh
