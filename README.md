# Jingyan 4060 CNC / DDCS V3.1 (JYS4) tools

Open tools for understanding and improving a CNC controller **you own**. There are two parts, plus a job
checker that runs on your PC:

| | What it does | Status |
|---|---|---|
| **1. Survey** | Gets the controller to describe itself and back itself up to a USB stick | Working |
| **2. Bridge** | A Raspberry Pi poses as a USB stick, a status disk and a keyboard: send jobs, see live position, step-jog | Working on one unit; see [handoff](docs/handoff.md) |
| **Job checker** | Checks G-code and previews it in 3D on your PC; never talks to the machine | Working |

> ⚠️ **CNC machines can injure you, and patching can brick the controller.** Patch with the motors and spindle
> disconnected. Keep the E-stop and limit switches hard-wired and independent of software. Nothing here makes
> the machine itself safer: check that your limits are enabled and your E-stop works.

## Part 1: Survey
A 23-byte patch to the firmware (`motion.out`) makes it start `rc.sh` at every boot. `rc.sh` looks for a USB
stick containing `ddcs/run.sh` for about a minute and runs it as root. The survey script, `recon.sh`, goes on
the stick under that name. It saves system information and a backup to `ddcs/out`, then exits.

Motion control, screens, settings and saved jobs are unchanged. One side effect: the firmware no longer
recreates `/mnt/nand1-1/gcode` at boot if that folder is missing. The backup doesn't include jobs saved in `nand1-2`.

**Read [Security](#security-read-before-installing-the-patch) before you start.**

1. Copy everything in the controller's `nand1-1` to `backup/2026-12-18-nand1-1/` (the builder expects that
   name), then record the checksum:
   ```bash
   (cd backup/2026-12-18-nand1-1 && sha256sum motion.out > ../2026-12-18-nand1-1.sha256)
   ```
2. Run `python3 tools/build_rc_patch.py`. It writes three sets of USB stick files to `controller/build/`.
3. Follow stages 1 and 2 of the [bench stages](docs/bench-notes.md#bench-stages-motors-and-spindle-disconnected-copy-folder-contents-to-stick-root)
   in order. Stage 3 is the undo. **If stage 1 fails, stop: you have no proven way to recover.**

To undo the patch, boot with the `restore` files on the stick. `rc.sh` stays on the controller, but nothing starts it.

Tested on one unit. Other units and firmware versions may differ.

## Part 2: Bridge
The survey showed that the controller has no TCP/IP support, so it can't join a network
([details](analysis/networking-verdict.md)). Instead a Pi Zero 2 W poses as a USB stick:

    browser <-> VPN <-> web page (any Ubuntu 24.04 box) <-> SSH <-> Pi <-> one USB cable <-> controller

Over that one cable the Pi is three devices: a read-only **job stick**, a raw **status disk** the controller writes
its position into, and a **keyboard** that can only tap jog, jog-distance, mode and zero-all keys.

**Working (one unit, 20 Dec 2026):** `tools/send-job` checks a job, then puts it on the Pi's virtual stick. The
stick disconnects for about 4 seconds while it changes, so never send while a job runs. Copy jobs to the
controller's internal memory and run them from there. Sending jobs doesn't need the patch.

```bash
tools/send-job part.nc --stock 100,80,12     # checker options follow the file name
tools/send-job --list
```

Setting up the Pi (Raspberry Pi OS Lite 64-bit): copy `pi/` to it and run `sudo sh setup.sh`, then reboot. It
switches the Pi's USB port to device mode, creates a 1 GB read-only stick image, and lets the login user run
`cnc-put` as root without a password. Power the Pi from its own supply, and block the 5 V line in the cable to
the controller (tape over that contact on the USB-A plug), or the two supplies are joined.

**Web page** (`web/`): upload, check, 3D preview, send, and a list of what is on the stick. Install on any
Ubuntu 24.04 / Debian 13 machine that can reach the bridge:

```bash
sudo sh web/install.sh 100.x.y.z:8080        # listen address: ideally a Tailscale/VPN address only
sudo cnc-web-passwd                           # set the page password (10+ characters)
```

The installer prints an SSH key line; append it to `~/.ssh/authorized_keys` of the bridge's login user, and put the
bridge's host key in `/var/lib/cnc-web/.ssh/known_hosts`. That key can only run `list`, `put`, `watch` and `key`
(allow-listed keys only) through `pi/cnc-gate`.

**Live position** (needs the patch): `controller/posrd/` is a tiny C helper that reads the step counters and work
offsets out of `motion.out`'s memory, 10 times a second, and writes them to the status disk. Build it with
`arm-linux-gnueabi-gcc` (see its Makefile), run `tools/build_rc_patch.py`, and install
`controller/build/stage4-status-agent/` with a physical stick (see `docs/bench-notes.md`). The page then shows work
and machine position and draws the tool on each job's preview. The memory addresses are for firmware
2020-01-08-112 only; the helper checks a marker on every read and stops if it doesn't match.

**Jog tab** (off unless `CNC_WEB_JOG=1` in `/etc/cnc-web/config`): W/S, A/D, R/F jog Y, X, Z in the controller's
STEP mode, 1-4 pick the jog distance, holding repeats steps, plus a work-zero workflow. Every step is checked against
the live position and any mismatch locks the tab. The page cannot reset, start, home, go to zero, probe or run the
spindle, and the controller ignores keys until Reset is pressed on its panel. Turn it on only once your limit
switches work, and stay at the E-stop.

**Clearer English screen text:** `tools/build_eng.py` rewrites the controller's `eng` text file from your own backup
(install and restore sets in `controller/build/`).

**Planned:** soft runs (box trace and air cut). Start stays a physical button and the E-stop stays hard-wired. See
the [architecture](docs/architecture.html).

## Job checker
```bash
python3 tools/cncjob.py JOB.nc --stock 100,80,12 --html previews/job.html
python3 -m unittest tests/test_cncjob.py
```
Set your machine's limits in `machine.json` first. Z0 must be the top of the stock. Exit code 1 means do not run the job.
It does **not** check clamps, tool length or diameter, holder collisions or a wrong work zero. Use one tool per file.

## Security: read before installing the patch
- **The patch makes USB sticks trusted.** For about the first minute after every boot, the controller
  runs `ddcs/run.sh` from any inserted stick **as root**, with no signature check. Only use sticks you
  control, and don't install the patch on a machine where others can reach the USB port.
- **Stock firmware is open too.** At boot it copies `install/*` from any stick over its own files, so
  restoring the original `motion.out` removes our hook but does not make the USB port safe.
- **If a networked device acts as the stick** (the Pi), anyone who can write to `ddcs/` or `install/` on it
  controls the machine. `cnc-put` only writes `NAME.nc` files to the stick's root folder, but the Pi's login
  is effectively root, and with the keyboard it can also press jog keys. Use SSH keys only (no password
  logins) and make the Pi reachable only over a VPN.
- **Keep dumps private.** `recon.sh` leaves out the usual credential files in `/etc`, but the dump still
  holds vendor firmware and your settings. Dumps made before this change also contain `/etc/shadow`.

## Contributing
Corrections from other DDCS V3.1 units are welcome. **Never attach vendor firmware, dumps, `setting` files or
the manual.** They aren't included here; you bring your own.

More: [bench notes](docs/bench-notes.md) · [project history](docs/handover-2026-12-18.md)

Thanks to [Pandora-CNC](https://github.com/Pandora-CNC), JSFrouws's ddcs-4.1 "Sea Otter", and the MadModder
DDCSV1.1 thread (topic 11598).

## Licence
[GPL-3.0-or-later](LICENSE), with no warranty. Not affiliated with Digital Dream or Jingyan.
