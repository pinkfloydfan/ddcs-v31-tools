#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build controller/build/{stage1-installer-test,stage2-recon,restore}. Writes only inside controller/build.
The patch replaces one startup shell command string, in place, with the file size unchanged."""
import hashlib, pathlib, shutil
R = pathlib.Path(__file__).resolve().parent.parent
src = (R/'backup/2026-12-18-nand1-1/motion.out').read_bytes()
want = next(l.split()[0] for l in (R/'backup/2026-12-18-nand1-1.sha256').read_text().splitlines() if l.endswith(' motion.out'))
assert hashlib.sha256(src).hexdigest() == want, 'motion.out is not the backed-up original'
old = b'mkdir /mnt/nand1-1/gcode\0'; new = b'sh /mnt/nand1-1/rc.sh &'.ljust(len(old), b'\0')
assert src.count(old) == 1 and len(new) == len(old)
out = src.replace(old, new); at = src.find(old)
diff = [i for i, (a, b) in enumerate(zip(src, out)) if a != b]
assert len(out) == len(src) and min(diff) >= at and max(diff) < at + len(old)
B = R/'controller/build'; shutil.rmtree(B, ignore_errors=True)
def put(p, data): p = B/p; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(data)
rc, recon = ((R/'controller/rc'/n).read_bytes() for n in ('rc.sh', 'recon.sh'))
assert b'\r' not in rc + recon
put('stage1-installer-test/install/zztest.nc', b'(installer test file, safe to delete)\n')
put('restore/install/motion.out', src)
put('stage2-recon/install/rc.sh', rc); put('stage2-recon/install/motion.out', out); put('stage2-recon/ddcs/run.sh', recon)
print(f'{len(diff)} bytes differ, all within {at:#x}..{at+len(old):#x}'); print('patched sha256', hashlib.sha256(out).hexdigest())
