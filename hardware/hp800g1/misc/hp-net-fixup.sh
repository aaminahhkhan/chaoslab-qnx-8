#!/bin/sh
# Runs in the background after the network starts. If the router gives a real DHCP address within HP_DHCP_WAIT seconds, it does nothing.
# Otherwise it stops dhcpcd and sets the fixed address from network.conf (copied into the image as /proc/boot/hp-network.conf).
exec >> /dev/shmem/hp-net-fixup.log 2>&1      # the status page (hp-netcheck.sh) shows the end of this log
echo "hp-net-fixup: started"
. /proc/boot/hp-network.conf
export PATH=$PATH:/proc/boot:/system/bin:/system/xbin:/system/sbin
waitfor /system/bin/ifconfig 180
waitfor /dev/pipe 180
# Do not start counting until the network card exists and dhcpcd is running (they start after this script does).
w=0
while [ $w -lt 150 ]; do
    if ifconfig em0 > /dev/null 2>&1 && [ -n "$(pidin ar 2>/dev/null | grep 'dhcpcd' | grep -v grep)" ]; then break; fi
    sleep 2
    w=$((w+2))
done
echo "hp-net-fixup: network card and dhcpcd are up (waited $w s)"
t=0
while [ $t -lt $HP_DHCP_WAIT ]; do
    if [ -n "$(ifconfig em0 2>/dev/null | grep 'inet ' | grep -v 'inet 169\.254')" ]; then
        echo "hp-net-fixup: DHCP lease present, nothing to do"
        exit 0
    fi
    sleep 5
    t=$((t+5))
done
echo "hp-net-fixup: no DHCP lease after $HP_DHCP_WAIT s, using the fixed address $HP_IP"
slay dhcpcd
ifconfig em0 inet $HP_IP netmask $HP_NETMASK
route add default $HP_GATEWAY
echo "hp-net-fixup: done"
