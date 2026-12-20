#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Memory-comparison probe. Started by rc.sh as "sh <stick>/ddcs/run.sh <stick>".
# Copies motion.out's writable memory pages out of physical RAM (via /proc/PID/pagemap and /dev/mem) into
# <stick>/ddcs/probe, six times, with a screen grab before and after each. Read-only: it never pauses or
# attaches to motion.out, and never opens /dev/motion (the motion bus has no locking; using it could
# corrupt motion.out's own transfers).
D=${1:-/udisk-sda1}; O=$D/ddcs/probe
mkdir -p $O || exit 1
exec >$O/log.txt 2>&1
up() { cut -d' ' -f1 /proc/uptime; }
sleep 25   # let motion.out finish starting
pid=$(pidof motion.out | tr ' ' '\n' | sort -n | head -1)
echo "== start $(up), motion.out pids: $(pidof motion.out), using $pid"
cat /proc/$pid/maps > $O/maps.txt; cat $O/maps.txt
grep -E 'Vm|Threads' /proc/$pid/status
ls -l /proc/$pid/fd
snap() {   # $1 = snapshot number
  S=$O/snap$1; mkdir -p $S
  dd if=/dev/fb0 of=$S/before.raw bs=4096 2>/dev/null
  echo "snap $1 start $(up)"
  # rw regions that are not shared libraries
  grep ' rw' $O/maps.txt | grep -v '/lib/' | while read range perm off dev ino path; do
    start=${range%-*}; end=${range#*-}
    vs=$((0x${start%???})); ve=$((0x${end%???})); n=$((ve - vs))
    [ $n -gt 1024 ] && { echo "skip $range ($n pages)"; continue; }
    dd if=/proc/$pid/pagemap bs=8 skip=$vs count=$n 2>/dev/null | hexdump -v -e '1/4 "%u " 1/4 "%08x" "\n"' > $S/pm.tmp
    out=$S/$start.bin; : > $out
    while read lo hi; do
      case $hi in   # top bit of the entry = page present in RAM; then lo = physical frame number
        [89a-f]*) dd if=/dev/mem bs=4096 skip=$lo count=1 2>/dev/null >> $out ;;
        *) dd if=/dev/zero bs=4096 count=1 2>/dev/null >> $out ;;
      esac
    done < $S/pm.tmp
    rm -f $S/pm.tmp
    echo "  $range $perm $path -> $(wc -c < $out) bytes"
  done
  echo "snap $1 end $(up)"
  dd if=/dev/fb0 of=$S/after.raw bs=4096 2>/dev/null
  sync
}
i=1
while [ $i -le 6 ]; do
  t=$(up); snap $i
  i=$((i+1))
  # next snapshot 40 s after this one started
  while [ "$(awk -v a=$(up) -v b=$t 'BEGIN{print (a-b<40)}')" = 1 ]; do sleep 1; done
done
echo "== end $(up)"; cat /proc/loadavg
sync; echo done > $O/DONE.txt; sync
