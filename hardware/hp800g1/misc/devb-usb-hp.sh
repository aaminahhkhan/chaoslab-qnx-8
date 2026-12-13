#!/bin/sh
# Stands in for devb-eide on the HP. Starts the USB stack, then the USB mass-storage block driver with the same arguments devb-eide
# would have got, and gives its partitions the /dev/hd0t... names that the rest of the start-up scripts use.
# NO SATA or IDE driver is started anywhere in this image, so the PC's own hard disk (Windows) is never opened.
# (No shell pipes here: the pipe service starts later in the boot.)
echo "devb-usb-hp: starting the USB stack"
io-usb-otg -d hcd-ehci -d hcd-xhci
waitfor /dev/usb 20 || { echo "devb-usb-hp: USB stack did not start"; exit 1; }
devb-umass "$@"
echo "devb-usb-hp: waiting up to 60 s for the USB disk"
waitfor /dev/umass0 60 || { echo "devb-usb-hp: no USB disk appeared"; ls /dev /dev/usb; exit 1; }
sleep 2
for node in /dev/umass0*; do
    ln -sP "$node" "/dev/hd0${node#/dev/umass0}"
done
echo "devb-usb-hp: USB disk ready"
