#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Settings read-back probe. Started by rc.sh as "sh <stick>/ddcs/run.sh <stick>".
# Copies the controller's parameter file (/mnt/nand1-1/setting) to <stick>/ddcs/probe, plus the
# stick's install/setting (if any) checksum, so a boot-time install can be verified. Read-only on flash.
D=${1:-/udisk-sda1}; O=$D/ddcs/probe
mkdir -p $O || exit 1
exec >$O/log.txt 2>&1
echo "== uptime $(cut -d' ' -f1 /proc/uptime)"
ls -l /mnt/nand1-1/setting
cp /mnt/nand1-1/setting $O/setting && md5sum $O/setting /mnt/nand1-1/setting
[ -f $D/install/setting ] && md5sum $D/install/setting
sync; echo done > $O/DONE.txt; sync
