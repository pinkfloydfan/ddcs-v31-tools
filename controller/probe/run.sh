#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Screen and timing probe. Started by rc.sh as "sh <stick>/ddcs/run.sh <stick>".
# Only reads system state; writes nothing outside <stick>/ddcs/probe. Does not touch /dev/motion.
D=${1:-/udisk-sda1}; O=$D/ddcs/probe
mkdir -p $O || exit 1
exec >$O/log.txt 2>&1
up() { cut -d' ' -f1 /proc/uptime; }
cpu() { head -1 /proc/stat; }
echo "== start $(up)"; uname -a; cat /proc/loadavg
echo "== top"; top -b -n1 | head -15
echo "== fb"; fbset 2>&1; for f in virtual_size bits_per_pixel stride; do echo "$f: $(cat /sys/class/graphics/fb0/$f 2>&1)"; done
echo "== storage"; cat /proc/scsi/scsi 2>&1; ls /sys/module/usb_storage/parameters /sys/module/scsi_mod/parameters 2>&1
for p in /sys/module/scsi_mod/parameters/*; do echo "$p=$(cat $p 2>&1)"; done
ls /sys/block; ls /proc/sys/vm; mount
echo "== dd applet"; dd --help 2>&1 | head -12
echo "== cost: 10 screen reads to /dev/null, low priority"
cpu; t=$(up); i=0
while [ $i -lt 10 ]; do nice -n 19 dd if=/dev/fb0 of=/dev/null bs=4096 2>/dev/null; i=$((i+1)); done
echo "start $t end $(up)"; cpu
echo "== cost: one screen written to the stick + sync"
t=$(up); nice -n 19 dd if=/dev/fb0 of=$O/cost.raw bs=4096 2>&1; sync; echo "start $t end $(up)"
echo "== frames: 6, every 10 s (change screens on the controller meanwhile)"
i=0
while [ $i -lt 6 ]; do
  nice -n 19 dd if=/dev/fb0 of=$O/fb$i.raw bs=4096 2>/dev/null; sync; echo "frame $i at $(up)"
  i=$((i+1)); sleep 10
done
echo "== end $(up)"; cat /proc/loadavg; top -b -n1 | head -8
sync; echo done > $O/DONE.txt; sync
