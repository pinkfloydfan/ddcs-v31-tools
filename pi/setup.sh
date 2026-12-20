#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Run on the Pi as root, from the folder holding these files. Reboot afterwards.
# Undo: systemctl disable --now cnc-stick; rm /etc/sudoers.d/cnc-put; restore /boot/firmware/config.txt.before-cnc-stick; reboot.
set -e
PATH=/usr/sbin:/sbin:$PATH
CFG=/boot/firmware/config.txt
LINE='dtoverlay=dwc2,dr_mode=peripheral'
for c in sfdisk mkfs.vfat losetup; do command -v $c >/dev/null || { echo "missing $c" >&2; exit 1; }; done

install -m 755 cnc-stick /usr/local/sbin/cnc-stick
install -m 755 cnc-put /usr/local/sbin/cnc-put
install -m 755 cnc-probe /usr/local/sbin/cnc-probe
install -m 755 cnc-status /usr/local/sbin/cnc-status
install -m 755 cnc-gate /usr/local/sbin/cnc-gate
install -m 755 cnc-key /usr/local/sbin/cnc-key
# The login user may run this one command as root without a password.
echo "${SUDO_USER:?run with sudo} ALL=(root) NOPASSWD: /usr/local/sbin/cnc-put, /usr/local/sbin/cnc-key" > /run/cnc-put.sudoers
visudo -cqf /run/cnc-put.sudoers
install -m 440 /run/cnc-put.sudoers /etc/sudoers.d/cnc-put; rm /run/cnc-put.sudoers
install -m 644 cnc-stick.service /etc/systemd/system/cnc-stick.service

# Never replace an existing image: it may hold jobs.
mkdir -p /var/lib/cnc-stick
IMG=/var/lib/cnc-stick/stick.img
if [ ! -f $IMG ]; then
  T=$IMG.tmp; rm -f $T; truncate -s 1G $T
  printf 'label: dos\nstart=2048, type=c\n' | sfdisk -q $T
  DEV=$(losetup --find --show --partscan $T)
  trap 'umount /run/cnc-stick-mnt 2>/dev/null || true; losetup -d $DEV' EXIT
  udevadm settle
  mkfs.vfat -F 32 -n CNCBRIDGE ${DEV}p1
  mkdir -p /run/cnc-stick-mnt; mount ${DEV}p1 /run/cnc-stick-mnt
  echo 'Hello from the Pi. Virtual stick works.' > /run/cnc-stick-mnt/PITEST.TXT
  umount /run/cnc-stick-mnt
  losetup -d $DEV; trap - EXIT
  mv $T $IMG
fi

if ! grep -qxF "$LINE" $CFG; then
  [ -f $CFG.before-cnc-stick ] || cp $CFG $CFG.before-cnc-stick
  printf '\n[all]\n# CNC bridge: USB port acts as a device\n%s\n' "$LINE" >> $CFG
fi
systemctl daemon-reload
systemctl enable cnc-stick.service
sync
echo SETUP-OK
