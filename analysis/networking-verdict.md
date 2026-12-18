# Can the controller do a USB network link? — verdict from the 2026-12-18 dump

Short answer: **No, not without replacing the kernel.** The USB-network route is dead at the
kernel level. But we got root, and two good routes remain.

## Hardware / OS (confirmed)
- SoC Nuvoton **W55FA93**, ARM926EJ-S (armv5tejl). Linux **2.6.35.4**, build #273, gcc 4.2.1, 2019-09-13.
- RAM **32 MB** (29 MB usable, ~13 MB free at idle). BusyBox 1.15.2. init is busybox; rootfs is a ramdisk.
- Flash: mtd0 "NAND FS 0" 120 MB = /mnt/nand1-1 (jffs2, **120 MB, 3% used** — plenty of room, not the 2 MB of V1.1).
  mtd1 395 MB = /mnt/nand1-2 (ubifs). USB stick = /udisk-sda1.

## Why USB networking is blocked
- **No TCP/IP stack in the kernel.** /proc/net/protocols lists only NETLINK. `ifconfig` fails with
  "Address family not supported". Only the `lo` interface exists. In kallsyms, `inet_create`,
  `inet_init`, `ip_rcv`, `tcp_v4_rcv` are all **absent**. AF_INET sockets cannot be created, so
  nothing can speak IP — telnetd/httpd/ssh in busybox are present but have nothing to bind to.
- **The USB port is a host, not a device.** Boot log: `CONFIG_W55FA93_USB_HOST_LIKE_PORT1`, OHCI host
  active, enumerated the Lexar stick. The SoC's USB device controller (`w55fa93_udc_probe`,
  `usb_gadget_register_driver`) IS in the kernel but unused and the port is wired host-side (V1.1
  needed a hardware mod — resistor on R91 — to change port role).
- **Host-side USB drivers present: only mass-storage, HID, hub.** No usb-serial, no cdc-acm, no
  usbnet (`usb_serial_register`, `acm_probe`, `usbnet_probe` all absent). So a USB-serial or
  USB-ethernet adapter plugged into the controller would not be recognised either.

Net: g_ether would need (a) the port flipped to gadget mode and (b) an IP stack that isn't there.
Both mean a new kernel = high brick risk. Not worth it for this machine.

## What we DID get
- **Root code execution, every boot.** `ps` from the dump shows `sh /mnt/nand1-1/rc.sh` and our
  `ddcs/run.sh` running as root next to motion.out. The 23-byte patch is installed and the machine
  boots normally. rc.sh does nothing unless a stick has `ddcs/run.sh`, so it's safe at rest.
- **Boot install mechanism = /etc/init.d/rcS** (in the ramdisk, not user-editable from the stick):
  it runs `cp /udisk-sda1/install/* /mnt/nand1-1/` then launches motion.out. That's the official
  updater and our recovery route. It re-copies on every boot, so a stick with install/ reinstalls
  each time — that's why we strip install/ off the stick after use.
- **A real serial console exists.** inittab: `ttyS1::askfirst:/bin/sh`, console=ttyS1 115200 8N1.
  ttyS0 is a second, free UART. This is the interactive-shell route (needs opening the box + a
  3.3V USB-TTL adapter), matching the V1.1 reports. We already have root without it, so it's optional.
- There is a root password hash in /etc/shadow. We do NOT need it (our code already runs as root) and
  are not recording or cracking it.

## The two routes that actually work
1. **Pi Zero 2 W as a USB mass-storage gadget** — drop jobs on the controller over Wi-Fi, no controller
   change. Robust, one-way.
2. **Mailbox over the shared stick** — because we have a root script on the controller AND the Pi owns
   the backing file of the virtual stick, the two can pass small files both ways (job in, status out)
   WITHOUT any IP networking. This is how we can get near-live status. Fiddly (USB mass-storage caching
   on both ends; must cycle the LUN or use a file-backed gadget carefully) and UNPROVEN — prototype on
   the bench before trusting it. Live position may be readable from /dev/motion (char 254,0); not yet checked.

Remote HID-keyboard from the Pi is possible (controller has HID host) but deferred: it can press Start
and jog, and a dropped link could trigger the suspected stuck-jog. Keep Start a physical button.
