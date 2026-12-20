#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# USB keyboard diagnostic. Started by rc.sh as "sh <stick>/ddcs/run.sh <stick>". Only reads system state.
D=${1:-/udisk-sda1}; O=$D/ddcs/probe
mkdir -p $O || exit 1
exec >$O/log.txt 2>&1
sleep 20   # let late USB devices finish appearing
echo "== uptime $(cut -d' ' -f1 /proc/uptime)"
echo "== dmesg (usb/hid/input)"; dmesg | grep -iE 'usb|hid|input|hub|keyboard|ohci|low|speed|error|fail' | tail -60
echo "== /proc/bus/input/devices"; cat /proc/bus/input/devices
echo "== /dev/input"; ls -l /dev/input
echo "== usb devices"
for d in /sys/bus/usb/devices/*; do
  [ -f $d/idVendor ] || continue
  echo "$(basename $d) $(cat $d/idVendor):$(cat $d/idProduct) speed=$(cat $d/speed 2>/dev/null) class=$(cat $d/bDeviceClass) power=$(cat $d/bMaxPower 2>/dev/null) '$(cat $d/manufacturer 2>/dev/null) $(cat $d/product 2>/dev/null)'"
done
ls /sys/bus/usb/devices/
echo "== interfaces and drivers"
for i in /sys/bus/usb/devices/*:*; do echo "$(basename $i) class=$(cat $i/bInterfaceClass) sub=$(cat $i/bInterfaceSubClass) proto=$(cat $i/bInterfaceProtocol) driver=$(basename $(readlink $i/driver) 2>/dev/null)"; done
echo "== who has input devices open"
for p in /proc/[0-9]*; do ls -l $p/fd 2>/dev/null | grep -q input && echo "$(cat $p/cmdline | tr '\0' ' '): $(ls -l $p/fd | grep input | sed 's/.*-> //' | tr '\n' ' ')"; done
sync; echo done > $O/DONE.txt; sync
