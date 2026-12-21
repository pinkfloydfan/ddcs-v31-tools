# Handoff: state of the rig, 21 Dec 2026

Read with [architecture.html](architecture.html) (design) and [bench-notes.md](bench-notes.md) (measurements and
procedures). This file covers what is running now, what is unfinished, and what to watch out for.

## What runs where
| Box | Runs | Installed from |
|---|---|---|
| Controller (DDCS V3.1) | patched `motion.out` → `rc.sh` → `cnc-agent.sh` → `cnc-posrd` (live position, 10 Hz) | physical stick, `controller/build/stage4-status-agent/` |
| Pi Zero 2 W (bridge) | USB gadget: job stick, status disk, boot keyboard; `cnc-put`, `cnc-gate`, `cnc-key`, `cnc-status`; `~/sweep.py` (= `pi/cnc-sweep`) | `pi/setup.sh`, then the files updated by hand |
| Web host (Ubuntu 24.04) | `cnc-web`: jobs, checker, preview, live panel, Jog tab (`CNC_WEB_JOG=1`) | `web/install.sh`, then `cnc_web.py`, `preview.html` and `machine.json` copied to `/opt/cnc-web` |

Branch `feat/pi-bridge`, PR #1 into `main`.

## Working
- Sending checked jobs to the virtual stick; the controller sees them after a ~4 s reconnect.
- Live machine and work position at 10 Hz, per-axis sensor state, trip positions kept when the helper stops.
- Jog tab: STEP-mode jogs, every step verified, hold to repeat, zero-all. Used with motors connected.
- Homing; all six sensors; measured travel in `machine.json`.

## Not finished, in order
1. **Install Z-- = -100** (`controller/build/softlimits/`, staged with `CNC_PROBE_INSTALL`, see bench-notes),
   then jog to X 393 in verified steps; it should stop there without a sensor trip. Panel edits of parameters
   did not persist on this unit; the bridge install did.
2. **Settings page** (design in architecture.html, "Next: settings page"): read via the agent, write
   `install/setting` over the network, with limits, E-stop and homing read-only.
3. **Agent restart after a trip:** today the helper stops on unknown status words and waits for a reboot.
   Teach it 0x100 (far-end trip) and E-stop patterns so it keeps streaming and reports the trip instead.
4. **Per-axis zero** through the keyboard (2nd function, zero, axis key): needs a bench test of the sequence.
5. **Soft runs** (BOX/AIR files), then a first real job with the spindle.
6. Install the clearer English `eng` (`controller/build/eng-english/`) and check which key probes (A- or Z+).
7. Spindle cooling interlock (flow switch), spindle speed check (#98 = 14000 against a 24000 rpm spindle).

## Watch out for
- **After every reboot the controller is in RESET and CONT mode.** Press Reset; select STEP before using the page.
- **A far-end sensor trip is an E-stop.** It can't be jogged off: power off, move the axis back by hand, home.
- **Homing Z while sitting on the top sensor may not reset Z** (it stayed at +21.6). Z must read -2.000 with its
  sensor clear after homing.
- **Check what is under the spindle before long Z moves.** Homing moves X/Y to the home corner.
- **Root on the bridge can change controller code at the next boot** (the vendor installs `install/` from any
  stick). Keep the bridge reachable only over the VPN, with no password logins. If Tailscale SSH is on, the web
  host must reach the bridge by its LAN name: Tailscale SSH would bypass the `cnc-gate` restriction.
- **Never open `/dev/motion`, and never read 0xb8000000/0xb8001000** from controller code (bench-notes).
- Helper memory addresses are for firmware 2020-01-08-112 only.
