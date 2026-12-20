#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Search motion.out memory snapshots (from controller/probe-mem) for values matching known screen readings.

  memsearch.py PROBE_DIR SNAP=VALUE[,VALUE...] [SNAP=...] [--tol 0.002]

Each SNAP=VALUE lists the acceptable readings of one quantity in that snapshot (several when the screen showed
different values before and after). Prints addresses where every snapshot matches, for float32, float64 and
int32 scaled by common factors (including 320 and 640 pulses per unit from the settings).
"""
import argparse, pathlib, re, struct

def load(d):
    regions = {}
    for f in sorted(pathlib.Path(d).glob('*.bin')):
        if f.stat().st_size and f.stem[:2] not in ('40',):   # skip framebuffer and register mappings
            regions[int(f.stem, 16)] = f.read_bytes()
    return regions

TYPES = [('f32', 4, '<f', 1), ('f64', 8, '<d', 1)] + [(f'i32/{k}', 4, '<i', k) for k in (1, 10, 100, 1000, 10000, 320, 640)] \
      + [(f'i64/{k}', 8, '<q', k) for k in (1000, 10000, 320, 640, 3200)]

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('probe'); ap.add_argument('want', nargs='+'); ap.add_argument('--tol', type=float, default=0.002)
    a = ap.parse_args()
    want = {int(k): [float(v) for v in vs.split(',')] for k, vs in (w.split('=') for w in a.want)}
    snaps = {n: load(f'{a.probe}/snap{n}') for n in want}
    first = min(want)
    for name, size, fmt, k in TYPES:
        hits = []
        for base, data in snaps[first].items():
            for off in range(0, len(data) - size + 1, 4):
                if all(n in snaps and base in snaps[n] and off + size <= len(snaps[n][base]) and
                       any(abs(struct.unpack_from(fmt, snaps[n][base], off)[0] / k - v) <= a.tol for v in want[n])
                       for n in want):
                    hits.append(base + off)
        for h in hits[:20]:
            base = max(b for b in snaps[first] if b <= h)
            vals = ' '.join(f'{n}:{struct.unpack_from(fmt, snaps[n][base], h - base)[0] / k:.4f}' for n in sorted(want))
            print(f'{name:8} 0x{h:08x}  {vals}')
        if len(hits) > 20: print(f'{name:8} ... {len(hits)} hits')

if __name__ == '__main__': main()
