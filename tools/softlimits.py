#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Write soft-limit values (#374-#382) into a copy of the controller's `setting` file, changing nothing else.

usage: softlimits.py CURRENT_SETTING OUT_DIR [--check NEW_SETTING]
Values and the allowed envelope come from machine.json-style limits below (measured 21 Dec 2026; Z-- limited to -100: below that the spindle stops while the Z carriage moves on).
Writes OUT_DIR/install/setting (new) and OUT_DIR/restore/install/setting (byte copy of CURRENT).
With --check, only verifies that NEW_SETTING differs from CURRENT in #374-#382 values and lies in the envelope.
"""
import hashlib, pathlib, struct, sys
R, N = 340, 500
WANT = {374: 1, 375: 1, 376: -615, 377: -100, 378: 0, 379: 393, 380: -1, 381: -1, 382: 0}
# per axis: (low param, high param, low min, low max, high min, high max)
ENV = [(375, 379, 0, 5, 300, 393), (376, 380, -615, -500, -5, 0), (377, 381, -100, -50, -5, 0)]

def val(s, i): return struct.unpack_from('<f', s, i * R)[0]

def check(cur, new):
    if len(cur) != R * N or len(new) != R * N: return 'wrong file size'
    for i in range(len(cur)):
        if cur[i] != new[i] and not (374 <= i // R <= 382 and i % R < 4):
            return f'byte {i} (record {i // R}) differs outside the soft-limit values'
    if val(new, 374) not in (0.0, 1.0): return '#374 must be 0 or 1'
    for lo, hi, lmin, lmax, hmin, hmax in ENV:
        a, b = val(new, lo), val(new, hi)
        if not (lmin - 1e-3 <= a <= lmax + 1e-3): return f'#{lo} = {a:g} outside {lmin}..{lmax}'
        if not (hmin - 1e-3 <= b <= hmax + 1e-3): return f'#{hi} = {b:g} outside {hmin}..{hmax}'
        if not a < b: return f'#{lo} must be below #{hi}'
    return None

def main(a):
    cur = pathlib.Path(a[0]).read_bytes()
    if len(a) > 3 and a[2] == '--check':
        err = check(cur, pathlib.Path(a[3]).read_bytes()); print(err or 'ok'); return 1 if err else 0
    new = bytearray(cur)
    for i, v in WANT.items(): struct.pack_into('<f', new, i * R, float(v))
    err = check(cur, bytes(new))
    if err: print('refused:', err); return 1
    out = pathlib.Path(a[1])
    for sub, data in (('install', bytes(new)), ('restore/install', cur)):
        p = out / sub / 'setting'; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(data)
    for i in sorted(WANT): print(f'#{i}: {val(cur, i):g} -> {val(new, i):g}')
    print('new sha256', hashlib.sha256(new).hexdigest())
    return 0

if __name__ == '__main__': sys.exit(main(sys.argv[1:]))
