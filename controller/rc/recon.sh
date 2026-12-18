#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Goes on the stick as ddcs/run.sh. READ-ONLY on the controller: writes only to the stick.
# Runs once: an existing ddcs/out folder makes it exit.
O=$1/ddcs/out
[ -e $O ] && exit
mkdir $O || exit
t() { n=$1; shift; "$@" >$O/$n.txt 2>&1; }
t uname uname -a;          t cpuinfo cat /proc/cpuinfo;   t cmdline cat /proc/cmdline
t mtd cat /proc/mtd;       t partitions cat /proc/partitions; t mounts cat /proc/mounts
t df df;                   t free free;                   t ps ps
t modules cat /proc/modules; t interrupts cat /proc/interrupts; t filesystems cat /proc/filesystems
t input cat /proc/bus/input/devices; t devices cat /proc/devices; t tty cat /proc/tty/drivers
t net ls -la /sys/class/net; t usb ls -la /sys/bus/usb/drivers
t dmesg dmesg;             t busybox busybox;             t dev ls -la /dev
t nand1 ls -la /mnt/nand1-1 /mnt/nand1-2;  t kmods find /lib -name '*.ko'
t env env;                 t kallsyms cat /proc/kallsyms
# networking: is there a TCP/IP stack, can modules load, which tools exist
t version cat /proc/version; t proc ls -la /proc /proc/net; t netproto cat /proc/net/protocols
t netdev cat /proc/net/dev;  t ifconfig ifconfig -a;        t usbdevs cat /proc/bus/usb/devices
t sysusb ls -laR /sys/bus/usb; t bins ls -la /bin /sbin /usr/bin /usr/sbin
[ -f /proc/config.gz ] && cat /proc/config.gz >$O/config.gz
sync
# Leave out files that can hold credentials (password hashes, Wi-Fi keys). The * also skips dotfiles
# such as .netrc. Needs no tar --exclude, which this BusyBox may lack.
ETC=
for f in /etc/*; do
  case ${f##*/} in
    *passwd*|*shadow*|*secret*|*[Ww]ireless*|*wpa*|ssh|ssl|ppp) ;;
    *) ETC="$ETC $f" ;;
  esac
done
tar cf $O/rootfs.tar /bin /sbin $ETC /lib /usr /init /linuxrc >$O/tar.txt 2>&1
tar cf $O/nand1-1.tar /mnt/nand1-1 >>$O/tar.txt 2>&1
echo finished >$O/DONE.txt
sync
