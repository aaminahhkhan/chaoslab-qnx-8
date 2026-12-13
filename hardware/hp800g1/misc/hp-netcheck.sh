#!/bin/sh
# Shows the HP's network state on the screen every 10 seconds, for a photo: the HP has no working keyboard (no USB keyboard driver in the image).
# Read-only: it only prints. Stops after about 30 minutes.
. /proc/boot/hp-network.conf
export PATH=$PATH:/proc/boot:/system/bin:/system/xbin:/system/sbin
waitfor /system/bin/ifconfig 180
waitfor /dev/pipe 180      # pipes (the grep lines below) only work once the pipe service is up
n=0
while [ $n -lt 180 ]; do
    print -n "\033[2J\033[H"
    echo "=== HP NETWORK CHECK $n  $(date) ==="
    echo "--- em0 (address line starts with inet; status active = cable ok):"
    ifconfig em0 2>&1 | grep -E "ether|inet |status|No such|not found" | cut -c1-78
    echo "--- running (want io-sock, dhcpcd, sshd):"
    pidin ar 2>&1 | grep -E "io-sock|dhcpcd|sshd" | grep -v grep | cut -c1-60
    echo "--- can the HP reach the router ($HP_GATEWAY)?"
    ping -c 1 -W 2 $HP_GATEWAY 2>&1 | tail -2 | cut -c1-78
    arp -an 2>&1 | head -4 | cut -c1-78
    echo "--- last network log lines:"
    slog2info 2>&1 | grep -iE "em0|dhcp|io-sock|link|if_up" | tail -3 | sed -e "s/^.*slog *[0-9]* *//" | cut -c1-78
    echo "--- fixed-address helper log:"
    tail -3 /dev/shmem/hp-net-fixup.log 2>&1 | cut -c1-78
    n=$((n+1))
    sleep 10
done
