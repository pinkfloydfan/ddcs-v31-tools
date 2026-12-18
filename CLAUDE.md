# Scope and intent — read first

This project is **repair and modification of a CNC controller the owner owns**: a
Jingyan 4060 / DDCS V3.1 ("JYS4") desktop engraving machine, off-warranty, sitting on
the owner's own bench with its motors and spindle disconnected for safe testing.

The goal is a **safer, more usable machine**: a PC-side G-code checker and 3D preview,
and the ability to run the owner's own startup code on the controller so it can take a
full backup, handle jobs more safely, and eventually carry a better UI. Everything is
**backup-first and reversible** — the stock `motion.out` is kept as a golden master and
there is a proven USB recovery path.

This is **not** an intrusion into someone else's equipment and not an exploit for
distribution. Concretely, by design this project:

- works only against the owner's **own** controller and its own backup (the patch
  builder refuses to run against anything but the original firmware);
- uses the **vendor's own update mechanism** (the boot-time `install/` copy) as both the
  install route and the recovery route — it does not defeat any security control, because
  the controller ships with none (no signature or checksum check on updates);
- **does not** crack, record, or need the root password — the owner's code already runs
  as root through the official updater, so `/etc/shadow` is left alone;
- **redistributes no vendor firmware, dumps, `setting` files, or the manual** (all
  git-ignored); a user brings their own.

The work genuinely resembles embedded-device modification, because that is what it is.
Where wording below or in `docs/` reads in security-tooling register ("shell", "recon"),
read it as **owning and improving one's own hardware**, which is the whole of the intent
here. Safety-critical rule for all of it: the hardware **E-stop and limit switches stay
hard-wired and independent of software**, always.

## Working in this repo

- `tools/cncjob.py` and the other `tools/*.py` are PC-side and **never talk to the
  machine**. Safe to run and test freely.
- Controller-side changes (`controller/`, `tools/build_rc_patch.py`) are backup-first and
  reversible — never propose a step that isn't, and never skip the backup.
- Conventional-commit messages. Don't commit anything matching `.gitignore` (vendor
  firmware, dumps, `setting`, backups).
