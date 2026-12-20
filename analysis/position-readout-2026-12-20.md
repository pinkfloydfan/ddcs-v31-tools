# Live position from motion.out's memory, 20 Dec 2026

One unit, firmware 2020-01-08-112, motors disconnected. Raw data in `analysis/recon-2026-12-20-probe-mem/` and
`-probe-pos/` (git-ignored).

## Where the position lives
- `motion.out` (single process, VmSize 2.8 MB) keeps four **int32 step counters** at virtual **0x001b9cac**
  (in its heap): X, Y, Z, A. Divide by the pulse equivalency (#34-#36 = 320, #38 = 640) to get machine
  coordinates. Matched the screen exactly in every snapshot (e.g. 82669 / 320 = 258.3406 = X 258.341).
- The four words before them are always `512 512 512 512`; the readers use that as a marker and refuse to
  run if it is missing.
- float32 copies of the machine coordinates repeat every 0x550 bytes from 0x001d86cc (seven copies), and
  work-coordinate floats exist at 0x001cc638 and 0x001d817c (X). Not yet used; G54 offsets are probably nearby.
- `motion.out` also maps hardware registers (physical 0xb8000000, 0xb8001000) through /dev/mem. **Never read
  those**: register reads can have side effects. The probes skip every /dev mapping.
- The heap address was the same across three boots so far (it comes from fixed startup allocations); keep
  checking the marker.
- The controller saves its position across power cycles.

## How it is read
`/proc/PID/pagemap` gives the physical frame of the page; `dd if=/dev/mem` copies 16 bytes. Nothing pauses or
attaches to `motion.out`, and `/dev/motion` is never opened (see bench notes).

## Shell-loop rate and cost (controller/probe-pos/run.sh)
- 1800 updates in 478 s: **3.4/s on average, about 2/s while jogging**; median gap 243 ms, longest 1.9 s.
  Each update is two `dd` runs with `conv=fsync` plus a 100 ms sleep.
- CPU over the run (HZ=100): motion.out 14.1%, the probe 14.8% (mostly forks), idle 40%, iowait 29%.
  The limit is fork and fsync latency, not CPU starvation; motion.out still had idle time available.
- For 10 Hz or more: a small native helper (no libc, raw syscalls, one process, one 512-byte write per
  update) should remove the fork cost. Needs an ARM EABI cross-compiler on the PC.

## Native helper (controller/posrd), same day
3.9 KB static ARM EABI binary, no libc, raw syscalls; one 512-byte sector + fsync per update, marker checked on
every read. Run from the probe stick with the user jogging in continuous mode:

| Target | Seen on the Pi | Median gap | 95% | Longest | posrd CPU | motion.out CPU |
|---|---|---|---|---|---|---|
| 10 Hz | 10.0/s | 101 ms | 102 ms | 446 ms | 0.5% | 4.5% |
| 20 Hz | 18.7/s | 51 ms | 81 ms | 132 ms | 0.6% | 30.5% (more jogging) |

Both phases ended cleanly (`CNCPOS2 END`), no marker failures. CPU per update fell from about 15% (shell) to
under 1%. Build: `arm-linux-gnueabi-gcc` (Ubuntu package gcc-arm-linux-gnueabi), flags in the Makefile.
