#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Native position helper test. Started by rc.sh as "sh <stick>/ddcs/run.sh <stick>".
# Runs <stick>/ddcs/posrd at 10 Hz for 90 s, then 20 Hz for 90 s, logging CPU for each phase.
# Read-only towards motion.out; posrd stops itself if the marker check fails.
D=${1:-/udisk-sda1}; O=$D/ddcs/probe
mkdir -p $O || exit 1
exec >$O/log.txt 2>&1
up() { cut -d' ' -f1 /proc/uptime; }
VA=0x001b9c9c   # marker (512 x4) just before the X,Y,Z,A counters at 0x001b9cac
sleep 20
pid=$(pidof motion.out | tr ' ' '\n' | sort -n | head -1)
DEV=
for d in /dev/sd?; do [ "$(dd if=$d bs=8 count=1 2>/dev/null | tr -c 'A-Z0-9' .)" = CNCSTAT0 ] && DEV=$d; done
echo "== start $(up), motion.out $pid, status disk $DEV"
[ -n "$DEV" ] || { sync; echo done > $O/DONE.txt; exit 0; }
phase() {   # $1 = Hz, $2 = seconds
  c0=$(head -1 /proc/stat); m0=$(cut -d' ' -f14,15 /proc/$pid/stat); s0=$(cut -d' ' -f16,17 /proc/$$/stat); t0=$(up)
  $D/ddcs/posrd $DEV $pid $VA $1 $2; rc=$?
  echo "-- $1 Hz: exit $rc, $t0 .. $(up)"
  echo "   cpu total: $c0  ->  $(head -1 /proc/stat)"
  echo "   motion.out utime stime: $m0 -> $(cut -d' ' -f14,15 /proc/$pid/stat)"
  echo "   posrd (children) utime stime: $s0 -> $(cut -d' ' -f16,17 /proc/$$/stat)"
  echo "   status sector: $(dd if=$DEV bs=64 count=1 2>/dev/null | tr -c ' -~' ' ')"
}
phase 10 90
phase 20 90
cat /proc/loadavg
sync; echo done > $O/DONE.txt; sync
