#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Work-offset test. Started by rc.sh as "sh <stick>/ddcs/run.sh <stick>".
# For this boot only: stops the installed status agent and its posrd, then runs <stick>/ddcs/posrd (with work
# offsets) at 10 Hz for 10 minutes. The next boot runs the installed agent again as normal.
D=${1:-/udisk-sda1}; O=$D/ddcs/probe
mkdir -p $O || exit 1
exec >$O/log.txt 2>&1
up() { cut -d' ' -f1 /proc/uptime; }
sleep 25
for p in $(pidof cnc-posrd) ; do kill $p; done
for p in /proc/[0-9]*; do grep -q cnc-agent.sh $p/cmdline 2>/dev/null && kill ${p#/proc/}; done
sleep 1; for p in $(pidof cnc-posrd) ; do kill $p; done
pid=$(pidof motion.out | tr ' ' '\n' | sort -n | head -1)
DEV=
for d in /dev/sd?; do case "$(dd if=$d bs=7 count=1 2>/dev/null | tr -c 'A-Z0-9' .)" in CNCSTAT|CNCPOS2) DEV=$d ;; esac; done
echo "== start $(up), motion.out $pid, status disk $DEV, agent stopped: $(pidof cnc-posrd || echo yes)"
[ -n "$DEV" ] && $D/ddcs/posrd $DEV $pid 0x001b9c9c 10 600 0x001d51ac 0x154
echo "== posrd exit $? at $(up)"
sync; echo done > $O/DONE.txt; sync
