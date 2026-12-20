# Bench notes

Detailed notes from one Jingyan 4060 / DDCS V3.1, moved out of the README. The settings listed here are
from that machine; check your own. Where the handover differs, this file is newer.

## Fix before the machine moves again (from the decoded settings)
1. Hard limits are off on every axis (#400-#407 = Disable). Homing uses X--, Y++ and Z++ switches,
   so those inputs should exist; the opposite ends may have no switch. Confirm on the I/O page.
2. Soft limits are off (#374). Stored box: X -2..400, Y -400..2, Z -120..2. Measure real travel first:
   the handover says 400 x 600. Soft limits only mean anything after homing.
3. Feed override does not slow G0 rapids (#2037 = No); rapids are 4000 mm/min.
4. Max spindle is 14000 (#98) but the spindle is described as 24000 rpm. If full output drives the VFD to
   24000, S14000 really means 24000. Compare a commanded speed with the VFD display.
5. Probe plate thicknesses are all 0 (#69, #2001-#2003). Probing drives Z down up to 100 mm and stops only on
   contact, so touch the plate to the tool by hand and see PROBE change on the I/O page first.
6. Pause lifts Z 5 mm but leaves the spindle running (#219 = No).
7. Extended E-stop input is enabled (#423). Still prove that the button works before anything else.

## Keyboard (built into stock firmware, manual section 3.5)
Arrows = X/Y, PgUp/PgDn = Z, keypad * = CONT/STEP/MPG, keypad 5 = step size (0.01/0.1/1/10 mm),
F12 = toolpath, F7 = home, Tab = page, Pause/Break and Scroll Lock = start/pause.
The manual's table is misaligned around start/pause: establish on the bench which is which.
Needs a numeric keypad; a hub allows stick + keyboard.

**Suspected stuck-jog fault.** In the key reader (`motion.out` 0x8d184) a vanished keyboard only has its file
handle cleared; no key-release was seen. Not proven. Bench test: CONT mode, hold an arrow, unplug the
keyboard, watch the on-screen position. Until it passes, keyboard-jog in STEP mode only.

## Running our own startup code at boot (root)
The aim is to run a small script of our own alongside the stock firmware, on a controller
we own, so we can take a full backup, handle jobs more safely, and later add a better UI.
The route rides the vendor's **own** update mechanism (it ships with no signature or
checksum check) and is fully reversible — the original `motion.out` is kept and restorable.

- Menu update = `cp <stick>/install/* /mnt/nand1-1/`, no signature or checksum check seen.
- The manual describes a boot-time install. `motion.out` has only the menu version, so the boot one
  is probably an init script. Stage 1 PASSED on 2026-12-18: boot-time install works, so it is the recovery route.
- `motion.out` runs `mkdir /mnt/nand1-1/gcode` at startup. The patch changes that one string to
  `sh /mnt/nand1-1/rc.sh &`: same file size, 23 bytes differ. Use this, not the handover's wrapper, which needs
  a second 1.4 MB binary (on the older V1.1 the small partition is only 2 MB).
- `rc.sh` does nothing unless the stick has `ddcs/run.sh`.
- V1.1 (not confirmed for V3.1): Nuvoton W55FA93, Linux 2.6.35.4, console ttyS1 at 115200.
  Source: madmodder.net topic 11598.

### Bench stages (motors and spindle disconnected; copy folder CONTENTS to stick root)
1. `stage1-installer-test`: power on with stick in, do not use the menu. Pass = `zztest.nc` appears in nand1-1.
   If it does not appear, STOP: there is no proven recovery.
2. `stage2-recon`: installs the patch and dumps system information to `ddcs/out` on the stick. Wait for `DONE.txt`,
   then delete `install/` from the stick. One stick is enough: if the controller fails to start, bring the stick to the PC,
   replace its `install/` with the one from `restore`, and boot with it again. Do not reformat a stick that passed stage 1.
3. `restore`: puts the original `motion.out` back. Never cut power during an install.
4. `stage4-status-agent` (20 Dec 2026): installs `rc.sh` v2, `cnc-agent.sh` and `cnc-posrd` (no `motion.out`). Use a
   physical stick with **only** this `install/` folder, and unplug the Pi/hub first so the stick is the only disk.
   After the controller starts, delete `install/` from the stick (the installer re-copies it at every boot). With the
   Pi connected again, `cnc-status pos` on the Pi shows live position about 30 s after boot.
   `agent-off` turns the agent off again (rc.sh stays; `restore` also stops it, since nothing starts rc.sh then).
   While the agent is installed, don't run probes with `cnc-probe ... --status`: both would write the status disk.

Never press the storage-format item: the firmware contains a handler that erases nand1-2 (saved jobs).
Never run a job with a `ddcs/` stick inserted.

## Keyboard through a USB hub: fails for low-speed keyboards (20 Dec 2026)
A wired HP keyboard works plugged straight into the controller but not through a hub (Terminus FE1.1s,
1a40:0101). The controller's log: `new low speed USB device ... device descriptor read/64, error -62`, then
`unable to enumerate USB device on port 2`. Full-speed devices (the Pi stick) work through the same hub. The
W55FA93's USB 1.1 host appears unable to reach low-speed devices through a hub. Most basic keyboards are low
speed. Use a full-speed keyboard (check on a PC: `lsusb -t` shows 12M, not 1.5M) or try a different hub.
Diagnostic: `controller/probe-input/run.sh`.

## Never open /dev/motion from our code (20 Dec 2026)
`motiondev.ko` is a thin bus driver: `motion_ioctl` drives an external motion chip through GPIO
(`ADDROUT`, `DATAOUT`, `RD_DATA`, `WR_DATA`) with no locking seen. A second user of `/dev/motion` could interleave
with `motion.out`'s bus transfers and corrupt its commands. It holds no position data and has no mmap. Read
status from the screen (`/dev/fb0`) or from `motion.out`'s memory through `/proc/PID/pagemap` + `/dev/mem`,
which never touch the bus.

## Clearer English screen text (`eng`, 20 Dec 2026)
The English UI text is the plain-text file `eng` in nand1-1. `tools/build_eng.py` reads the backup copy (checks its
sha256 against the backup manifest), rewrites only quoted label/option text (menus, status words, homing and probe
prompts, parameter names), checks lengths and that every other byte is unchanged, and writes
`controller/build/eng-english/install/eng` and `controller/build/eng-restore/install/eng` (the original, byte for byte).
`build_rc_patch.py` wipes `controller/build`, so run `build_eng.py` after it. The 2nd menu now reads
`X-:go 0 Y-:set 0 Z-:home`: "go 0" moves to work zero, "set 0" only zeroes the display, "home" moves to the switches.

- **Install**: a stick with **only** `install/eng` from `eng-english`. Unplug the Pi and hub first. Power on with the
  stick in, wait for the main screen, then delete `install/` from the stick (it is re-copied at every boot).
- **Verify**: press 2nd and check the menu line above. Parameter pages should show e.g. "Enable limit switch X--".
- **Restore**: same procedure with `install/eng` from `eng-restore`.
- **Unknown**: whether the controller reads `eng` at every boot or only when the language changes. If the old text still
  shows after a reboot, set #1 (language) to 1, then back to 0 (Eng), and reboot.
