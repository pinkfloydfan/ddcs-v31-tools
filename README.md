# Jingyan 4060 CNC — a safer workflow for the DDCS V3.1 (JYS4)

Open tools for making a **Jingyan 4060 / DDCS V3.1 "JYS4"** engraving machine safer and more usable:
a G-code **checker and 3D previewer** that runs on your PC, notes on the controller, and a small,
reversible **root patch** for the controller firmware.

This is **repair and modification of hardware you own** — backup-first, reversible, and aimed at
avoiding crashes on a powerful 2.2 kW machine. It is **not** an exploit or a way into someone else's
equipment. The DDCS V3.1 is a widely documented, off-warranty controller.

> ⚠️ **Safety.** CNC machines can injure you and destroy themselves. The checker **fails closed** but
> cannot see clamps, tool length/diameter, holder collisions or a wrong work-zero. Keep your E-stop and
> limit switches hard-wired and independent of software. Air-cut first. You are responsible for your machine.

### What's here
- **`tools/cncjob.py`** — checks a `.nc` job and renders an interactive 3D preview (`tools/preview.html`). Pure Python + a browser; never talks to the machine.
- **`tools/decode_settings.py`, `disasm.py`, `strings.py`** — read-only analysis helpers.
- **`controller/rc/`** + **`tools/build_rc_patch.py`** — a 23-byte, same-size patch that launches a root script at boot, plus a USB-stick recovery flow.
- **`docs/architecture.html`**, **`analysis/networking-verdict.md`** — design + findings.

### What you must bring yourself
This repo **does not contain any vendor firmware** — that's Digital Dream/Jingyan's copyright (and the
dumps include GPL BusyBox binaries). You supply your **own** backup of your **own** controller. Put it in
`backup/` (git-ignored); `build_rc_patch.py` reads it locally and refuses to run against anything but the
original. **Always back up before patching, and keep the recovery stick ready.**

### Quick start (checker only — safe, no hardware)
```bash
python3 tools/cncjob.py path/to/job.nc --stock 100,80,12 --html previews/job.html
# Z0 = top of stock. Open the HTML for the 3D preview. Exit 1 = do not run.
python3 -m unittest tests/test_cncjob.py
```

See `docs/handover-2026-12-18.md` for history; where it differs from this file, this file is newer.

| Path | What |
|---|---|
| `backup/` | Original controller files, checksummed, read-only. Never edit. |
| `tools/cncjob.py` | Job checker and 3D preview (run on the PC) |
| `tools/decode_settings.py` | Decodes `setting` + `uservar`; output in `analysis/settings-decoded.txt` |
| `tools/disasm.py`, `tools/strings.py` | Firmware analysis (needs capstone in `.pydeps/`) |
| `tools/build_rc_patch.py` | Builds the controller USB stages into `controller/build/` |
| `machine.json` | Limits used by the checker |

## Checking a job
    python3 tools/cncjob.py JOB.nc --stock 100,80,12 --html previews/job.html
Z0 must be the stock top. It fails closed. It does NOT check clamps, tool length or diameter, holder
collisions or wrong zeroing. Split multi-tool jobs into one file per tool.
Tests: `python3 -m unittest tests/test_cncjob.py`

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

Never press the storage-format item: the firmware contains a handler that erases nand1-2 (saved jobs).
Never run a job with a `ddcs/` stick inserted.

## Planned end state
Pi Zero 2 W presenting itself to the controller as a USB stick (and possibly keyboard), with a web page for upload,
check and preview. An agent may prepare, check and load jobs and read status. Cycle start stays a physical
button pressed by a person at the machine, and the E-stop stays hard-wired and independent of all of this.

## Our own startup code / networking
See `analysis/networking-verdict.md` (2026-12-18): USB networking needs a new kernel (no IP stack). Our boot-time `rc.sh` works. Use Pi-as-mass-storage + mailbox over the stick.

## Prior art & thanks
- **Digital Dream** DDCS V3.1 — the controller ([manual](http://nvcnc.net/pdf/NVCNC_DDCSV3.1_EN_v3.pdf)).
- **[Pandora-CNC](https://github.com/Pandora-CNC)** — open firmware work on the older DDCS V1.1.
- JSFrouws's **ddcs-4.1 "Sea Otter"** — open replacement firmware/UI for the DDCS **V4.1** (not installable on V3.1, but a good blueprint).
- The MadModder "DDCSV1.1 4 Axis controller" thread (topic 11598), for V1.1 shell/serial findings.

Hardware details here (kernel 2.6.35.4, Nuvoton W55FA93, no IP stack) were established on **this** V3.1
and may differ on other units/firmware. Verify on your own machine.

## Contributing
Issues and PRs welcome — especially confirmations or corrections from other DDCS V3.1 units.
**Never attach vendor firmware, dumps, `setting` files or the manual to an issue or PR.**

## Licence
[GPL-3.0-or-later](LICENSE). The tools and scripts in this repo are free software: use, study, share and
improve them, and keep derivatives open. No warranty — see the licence.

## Disclaimer
Provided as-is, with no warranty of any kind. Modifying your controller can brick it and running a CNC
machine can cause injury or damage. Not affiliated with Digital Dream or Jingyan. Use at your own risk.
