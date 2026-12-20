#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Status agent. Lives at /mnt/nand1-1/cnc-agent.sh, started in the background by rc.sh at every boot.
# Whenever the Pi bridge's raw status disk is present (first sector starts "CNCSTAT" or "CNCPOS2"), runs
# cnc-posrd to copy motion.out's step counters to it 10 times a second. Restarts posrd if the Pi reconnects.
# If posrd reports that the memory marker or page is wrong, gives up until the next boot.
# Never opens /dev/motion and never writes to the controller's flash. Disable: install the agent-off set.
exec </dev/null >/dev/null 2>&1
BIN=/mnt/nand1-1/cnc-posrd
VA=0x001b9c9c   # marker before the X,Y,Z,A counters; firmware 2020-01-08-112 only (checked on every read)
HZ=10
OFF=0x001d51ac   # work offsets X (float32, G54 = machine - work); Y, Z, A follow every 0x154 bytes
OSTR=0x154
[ -f $BIN ] || exit 0
chmod 755 $BIN
i=0
while :; do
  pid=$(pidof motion.out | tr ' ' '\n' | sort -n | head -1)
  [ -n "$pid" ] && break
  i=$((i+1)); [ $i -gt 120 ] && exit 0; sleep 1
done
sleep 15   # let motion.out finish starting
while [ -d /proc/$pid ]; do
  DEV=
  for d in /dev/sd?; do
    [ -b $d ] || continue
    case "$(dd if=$d bs=7 count=1 2>/dev/null | tr -c 'A-Z0-9' .)" in CNCSTAT|CNCPOS2) DEV=$d ;; esac
  done
  if [ -n "$DEV" ]; then
    nice -n 10 $BIN $DEV $pid $VA $HZ 86400 $OFF $OSTR
    case "$(dd if=$DEV bs=40 count=1 2>/dev/null | tr -c ' -~' ' ')" in
      "CNCPOS2 STOP marker"*|"CNCPOS2 STOP page-not-present"*) exit 0 ;;
    esac
  fi
  sleep 3
done
