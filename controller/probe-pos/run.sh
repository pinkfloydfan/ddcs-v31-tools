#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Live position probe. Started by rc.sh as "sh <stick>/ddcs/run.sh <stick>".
# Copies motion.out's four step counters (X,Y,Z,A; int32 at 0x001b9cac, found 20 Dec 2026) from physical RAM to
# the raw status disk about 10 times a second for 3 minutes. Read-only: never pauses motion.out, never opens
# /dev/motion, and refuses to run unless the four marker words (512) sit just before the counters.
D=${1:-/udisk-sda1}; O=$D/ddcs/probe
mkdir -p $O || exit 1
exec >$O/log.txt 2>&1
up() { cut -d' ' -f1 /proc/uptime; }
VA_PAGE=0x1b9; VA_OFF=0xcac
sleep 20
pid=$(pidof motion.out | tr ' ' '\n' | sort -n | head -1)
echo "== start $(up), motion.out pid $pid"
DEV=
for d in /dev/sd?; do [ "$(dd if=$d bs=8 count=1 2>/dev/null | tr -c 'A-Z0-9' .)" = CNCSTAT0 ] && DEV=$d; done
[ -n "$DEV" ] || { echo "no status disk"; sync; echo done > $O/DONE.txt; exit 0; }
echo "status disk $DEV"
phys() {   # physical address of the counters, or empty if the page is not present
  set -- $(dd if=/proc/$pid/pagemap bs=8 skip=$((VA_PAGE)) count=1 2>/dev/null | hexdump -v -e '1/4 "%u " 1/4 "%08x" "\n"')
  case $2 in [89a-f]*) echo $(($1 * 4096 + VA_OFF)) ;; esac
}
P=$(phys); [ -n "$P" ] || { echo "page not present"; sync; echo done > $O/DONE.txt; exit 0; }
marker=$(dd if=/dev/mem bs=4 skip=$((P / 4 - 4)) count=8 2>/dev/null | hexdump -v -e '8/4 "%d " "\n"')
echo "phys $P, words: $marker"
case "$marker" in "512 512 512 512 "*) ;; *) echo "MARKER MISMATCH: layout differs, not trusting it"; sync; echo done > $O/DONE.txt; exit 0;; esac
cpu0=$(head -1 /proc/stat); m0=$(cut -d' ' -f14,15 /proc/$pid/stat); s0=$(cut -d' ' -f14-17 /proc/$$/stat); t0=$(up)
n=1
while [ $n -le 1800 ]; do
  dd if=/dev/mem of=$DEV bs=4 skip=$((P / 4)) seek=128 count=4 conv=notrunc,fsync 2>/dev/null
  printf 'CNCPOS1 %d\n' $n | dd of=$DEV bs=512 count=1 conv=sync,fsync 2>/dev/null
  if [ $((n % 300)) = 0 ]; then Q=$(phys); [ "$Q" = "$P" ] || { echo "page moved at $n: $P -> $Q"; P=$Q; [ -n "$P" ] || break; }; fi
  n=$((n + 1)); usleep 100000
done
t1=$(up)
echo "== $((n - 1)) updates from $t0 to $t1"
echo "cpu total start: $cpu0"; echo "cpu total end:   $(head -1 /proc/stat)"
echo "motion.out utime stime start: $m0 end: $(cut -d' ' -f14,15 /proc/$pid/stat)"
echo "this script utime stime cutime cstime start: $s0 end: $(cut -d' ' -f14-17 /proc/$$/stat)"
cat /proc/loadavg
sync; echo done > $O/DONE.txt; sync
