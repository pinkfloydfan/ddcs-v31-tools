# Jingyan 4060 CNC / DDCS V3.1 (JYS4) tools

Open tools for understanding and improving a CNC controller **you own**. There are two parts, plus a job
checker that runs on your PC:

| | What it does | Status |
|---|---|---|
| **1. Survey** | Gets the controller to describe itself and back itself up to a USB stick | Working |
| **2. Bridge** | Would send jobs and status over Wi-Fi, using a Raspberry Pi that poses as a USB stick | **Not built** |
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

## Part 2: Bridge (not built)
The survey showed that the controller has no TCP/IP support, so it can't join a network
([details](analysis/networking-verdict.md)). The idea is for a Pi to pose as a USB stick and pass files both ways:

    phone/laptop <-> Wi-Fi <-> Pi <-> files on the "stick" <-> script on the controller

Sending jobs shouldn't need the patch. Getting status back would, and is unproven. Start would stay a physical
button and the E-stop would stay hard-wired. See the [proposed design](docs/architecture.html).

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
- **If a networked device acts as the stick** (the planned Pi), anyone who can write to `ddcs/` or
  `install/` on it controls the machine. Its upload page must never be able to write there.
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
