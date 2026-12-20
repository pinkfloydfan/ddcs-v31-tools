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

# Status-disk probe, 20 Dec 2026 (second run)

`controller/probe-status/run.sh` with the Pi offering two LUNs (`cnc-probe start run.sh --status`). Raw results
in `analysis/recon-2026-12-20-probe-status/` (git-ignored).

- **Two LUNs work.** The old kernel enumerated LUN 0 as `sda` (probe stick, mounted at `/udisk-sda1` as usual)
  and LUN 1 as `sdb` (4 MiB raw, "unknown partition table", not mounted). The Pi was behind a USB hub (1-1.1)
  and that worked too.
- **Live frames work.** 180 frames in 376 s (one every 2.1 s: about 1.1 s to write a frame and its two headers
  with `conv=fsync`, plus a 1 s sleep). The Pi read 60 in a row with no torn reads and no gap over 2.6 s.
- The firmware's file page lists `sdb` as a location. It has no filesystem; never format or delete there.
- Screen states seen: 复位 reset, 设备忙 busy, 空闲 idle; mode 连续 continuous and 仿真 simulation (what the
  simulation mode does is not yet known). One grab caught the screen mid-redraw.
- motion.out CPU over the run: 21.9 s user + 1.1 s system in 376 s (about 6%), with the user jogging and browsing.
  Load average 4.1 at the end, mostly our processes waiting on fsync. The timing test under a running job is still to do.
