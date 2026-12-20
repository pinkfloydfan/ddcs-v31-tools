#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Status-disk probe. Started by rc.sh as "sh <stick>/ddcs/run.sh <stick>".
# Finds the raw status disk by the marker the Pi writes in its first sector ("CNCSTAT0"), never by name,
# then copies the screen to it about once a second for 3 minutes. Reads /dev/fb0 only; never /dev/motion.
D=${1:-/udisk-sda1}; O=$D/ddcs/probe
mkdir -p $O || exit 1
exec >$O/log.txt 2>&1
up() { cut -d' ' -f1 /proc/uptime; }
echo "== start $(up), stick at $D"
sleep 5   # let the second disk finish appearing
echo "== block devices"; for b in /sys/block/sd*; do echo "$b size=$(cat $b/size) removable=$(cat $b/removable)"; ls $b | grep sd; done
ls -l /dev/sd*; mount | grep -E 'sd|udisk'
echo "== dmesg"; dmesg | grep -iE 'scsi|sd[a-z]|usb|lun' | tail -30
DEV=
for d in /dev/sd?; do
  m=$(dd if=$d bs=8 count=1 2>/dev/null | tr -c "A-Z0-9" .)
  echo "$d starts with: $m"
  [ "$m" = CNCSTAT0 ] && DEV=$d
done
[ -n "$DEV" ] || { echo "== no status disk found"; sync; echo done > $O/DONE.txt; sync; exit 0; }
echo "== status disk is $DEV"
hdr() { printf 'CNCSTAT1 %s %d %s\n' $1 $2 $(up) | dd of=$DEV bs=512 count=1 conv=sync,fsync 2>/dev/null; }
pid=$(pidof motion.out | tr ' ' '\n' | sort -n | head -1)
echo "motion.out cpu start: $(cut -d' ' -f14,15 /proc/$pid/stat 2>&1)"
t0=$(up); n=1; slow=0
while [ $n -le 180 ]; do
  a=$(up)
  hdr W $n
  nice -n 19 dd if=/dev/fb0 of=$DEV bs=4096 seek=1 conv=fsync 2>/dev/null
  hdr R $n
  b=$(up)
  [ $((n % 30)) = 1 ] && echo "frame $n took $a..$b"
  n=$((n+1)); sleep 1
done
echo "== 180 frames from $t0 to $(up)"
echo "motion.out cpu end: $(cut -d' ' -f14,15 /proc/$pid/stat 2>&1)"
cat /proc/loadavg
sync; echo done > $O/DONE.txt; sync
