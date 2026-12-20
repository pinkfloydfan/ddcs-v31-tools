#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Lives at /mnt/nand1-1/rc.sh. Started in the background by the patched motion.out.
# 1. Starts the status agent (/mnt/nand1-1/cnc-agent.sh) if it is installed. It only does something when the
#    Pi bridge's status disk is present.
# 2. Runs ddcs/run.sh from a USB stick if one appears within about a minute (bench probes); otherwise nothing.
exec </dev/null >/dev/null 2>&1
[ -f /mnt/nand1-1/cnc-agent.sh ] && sh /mnt/nand1-1/cnc-agent.sh &
i=0
while [ $i -lt 60 ]; do
  for d in /udisk-sda1 /udisk-sda; do
    if [ -f $d/ddcs/run.sh ]; then sh $d/ddcs/run.sh $d; exit; fi
  done
  i=$((i+1)); sleep 1
done
