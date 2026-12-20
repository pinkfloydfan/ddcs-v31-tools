# Screen and timing probe, 20 Dec 2026

Run with `controller/probe/run.sh`, offered by the Pi as a writable stick (`pi/cnc-probe`), motors and spindle
disconnected. One run on one unit. Raw grabs and the log are in `analysis/recon-2026-12-20-probe/` (git-ignored:
they show vendor UI).

## Screen mirror: works
- `/dev/fb0` is 480x272, 16 bpp RGB565 (`rgba 5/11,6/5,5/0`), stride 960, 261,120 bytes. `tools/fb2png.py`
  converts a grab.
- A grab is a perfect copy of the main page: work coordinates (large) and machine coordinates (small) for
  X/Y/Z/A, feed/spindle/jog overrides, F and S actual/set, G54, M codes, loaded file, timer, and a
  state field at the top (复位 reset, 设备忙 busy, blank when blinking). Mode (连续 = continuous) top left.
- Fixed fonts at fixed positions, so the numbers and state can be read by template matching later.
- One frame showed X moving at F66 with state 设备忙: status changes are visible as they happen.

## Cost
- Reading the screen: 10 reads in 0.34 s, about 34 ms of CPU each (nice 19), so 1 frame/s is about 3-4% CPU.
- Writing one frame to the USB stick and syncing: about 0.44 s per frame after the first (the first took
  3.9 s, probably FAT allocation). Full-speed USB (OHCI).
- **motion.out used about 43% CPU while busy** (idle ~0%), load 2.4, CPU 28% idle. Headroom is smaller
  during motion than at rest, so the motion-timing test (job run time with and without the agent) still
  matters. Keep frames at 1/s or slower and nice 19.

## For the status disk
- `scsi_mod max_luns=512`, scan=sync: the SCSI layer will scan more than one LUN. Not yet tried.
- BusyBox dd supports `conv=fsync`; `/proc/sys/vm/drop_caches` exists, so the controller can bypass its own
  cache when reading.
- `/sys/block` lists only `sda` (plus mtd, loop, ram).
- The probe started 8.5 s after boot; the first frame (14 s) was the blank splash.
