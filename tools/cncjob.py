#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check and preview a G-code job for the DDCS V3.1 (JYS4). Never talks to the machine.

  cncjob.py JOB.nc --stock X,Y,Z [--origin X,Y] [--html OUT.html] [--overcut 0.2]

--stock   stock size in mm. Z0 is assumed to be the stock's TOP surface.
--origin  where work X0Y0 sits on the stock, measured from its left/front corner (default 0,0).
Exit status: 0 = no errors, 1 = errors (do not run), 2 = could not read the job.
Fails closed: anything not understood is an error. A pass is not proof that a job is safe:
clamps, tool length, tool diameter, holder collisions and wrong zeroing are NOT checked.
"""
import argparse, json, math, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORD = re.compile(r'([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))')
IGNORED_G = {17, 40, 49, 54, 64, 80, 94}
KNOWN_M = {0, 3, 5, 8, 9, 10, 11, 30}


class Job:
    def __init__(self, text, cfg):
        self.cfg, self.msgs, self.segs = cfg, [], []
        self.pos = [0.0, 0.0, None]   # Z is unknown until the job commands it
        self.known = [False, False, False]; self.xy_known = False
        self.feed = None; self.spin = False; self.speed = None; self.time = 0.0
        self.motion = None; self.abs = True; self.arc_abs = False; self.unit = 1.0
        self.ret98 = True; self.cyc = {}; self.ended = False; self.cut_seen = False
        self.seen = set(); self.lines = text.splitlines()
        for n, raw in enumerate(self.lines, 1):
            self.line(n, raw)
        if not self.segs: self.err(0, 'no movement found in file')
        if not self.ended: self.warn(0, 'no M30 at the end; file may be truncated')
        if self.spin: self.warn(0, 'job ends with the spindle still on (no M5)')

    def msg(self, sev, n, t, once=None):
        if once:
            if once in self.seen: return
            self.seen.add(once)
        self.msgs.append((sev, n, t))
    def err(self, n, t, once=None): self.msg('ERROR', n, t, once)
    def warn(self, n, t, once=None): self.msg('WARN', n, t, once)

    def line(self, n, raw):
        s = re.sub(r'\([^)]*\)', ' ', raw.split(';')[0]).upper().strip()
        if not s or s == '%': return
        if self.ended: return self.warn(n, 'code after M30 is ignored here', 'after30')
        if re.search(r'#|\b(IF|WHILE|GOTO|DO\d|END\d)|=|\[', s):
            return self.err(n, f'macro/variable line cannot be verified: {s[:40]}')
        if ',' in s:
            return self.err(n, 'comma used in a number; this controller needs a decimal point')
        left = WORD.sub('', s).strip()
        if left: return self.err(n, f'cannot parse {left[:30]!r}')
        words = [(a, float(b)) for a, b in WORD.findall(s)]
        gs = [v for a, v in words if a == 'G']; ms = [v for a, v in words if a == 'M']
        w = {}
        for a, v in words:
            if a in 'GM': continue
            if a in w: self.err(n, f'{a} appears twice on one line')
            w[a] = v
        for a in set(w) - set('NXYZIJKRFSTPQH'):
            self.err(n, f'unsupported word {a}{w[a]:g}')
        for g in gs:
            if g in (20, 21): self.unit = 25.4 if g == 20 else 1.0; self.seen.add('units')
        if any(g == 20 for g in gs): self.warn(n, 'G20 (inch) job; preview is converted to mm')
        for a in 'XYZIJKRFQ':
            if a in w: w[a] *= self.unit
        nonmodal = False
        for g in gs:
            if g in (0, 1, 2, 3, 73, 81, 82, 83):
                if g != self.motion: self.cyc = {}
                self.motion = int(g)
                if g >= 73: self.cyc = {'start': self.pos[2]}
            elif g == 90: self.abs = True
            elif g == 91: self.abs = False; self.warn(n, 'uses G91 relative moves', 'g91')
            elif g == 90.1: self.arc_abs = True
            elif g == 91.1: self.arc_abs = False
            elif g in (98, 99): self.ret98 = g == 98
            elif g == 80: self.motion = None
            elif g == 4: nonmodal = True; self.time += max(0, w.get('P', 0)) / 1000
            elif g in (20, 21): pass
            elif g in IGNORED_G: pass
            elif g == 43: self.err(n, 'G43 tool-length offset: shifts Z by a controller table value; remove it from the post')
            elif g == 92: self.err(n, 'G92 moves the work zero from inside the job'); nonmodal = True
            elif g in (28, 53, 153): self.err(n, f'G{g:g} goes to machine coordinates; cannot be checked here'); nonmodal = True
            elif g in (55, 56, 57, 58, 59): self.err(n, f'G{g:g} switches to another work offset; zero is unknown')
            else: self.err(n, f'G{g:g} is not simulated'); nonmodal = True
        if 'F' in w:
            self.feed = w['F']
            if self.feed <= 0: self.err(n, 'feed is zero or negative')
            if self.feed > self.cfg['max_feed']: self.warn(n, f"F{self.feed:g} is above the machine limit {self.cfg['max_feed']}", 'fmax')
        if 'S' in w:
            self.speed = w['S']
            if self.speed > self.cfg['max_spindle']:
                self.warn(n, f"S{self.speed:g} is above the controller maximum {self.cfg['max_spindle']}", 'smax')
        for m in ms:
            if m == 3:
                self.spin = True; self.time += 3
                if not self.speed: self.err(n, 'M3 without a spindle speed')
            elif m == 4: self.err(n, 'M4 runs the spindle backwards')
            elif m == 5: self.spin = False
            elif m == 6:
                (self.err if self.cut_seen else self.warn)(n, 'M6 tool change: there is no T.nc on this controller, so it will probably NOT stop for you. Split into one file per tool')
            elif m not in KNOWN_M: self.err(n, f'M{m:g} is not recognised')
        if not nonmodal and any(a in w for a in 'XYZ'):
            if self.motion is None: self.err(n, 'axis words with no active G0/G1')
            elif self.motion >= 73: self.cycle(n, w)
            elif self.motion in (2, 3): self.arc(n, w)
            else: self.move(n, self.target(w), self.motion == 0)
        elif not nonmodal and self.motion in (2, 3) and any(a in w for a in 'IJ'):
            self.arc(n, w)
        for m in ms:
            if m == 30: self.ended = True

    def target(self, w):
        t = list(self.pos); self.xy_known = self.known[0] and self.known[1]
        for i, a in enumerate('XYZ'):
            if a in w:
                if self.abs: t[i] = w[a]; self.known[i] = True
                elif not self.known[i]: self.err(0, f'relative {a} move before an absolute position', 'rel' + a)
                if not self.abs: t[i] = (t[i] or 0) + w[a]
        return t

    def move(self, n, t, rapid, arc=False):
        a = list(self.pos)
        xy = math.hypot(t[0] - a[0], t[1] - a[1])
        if t[2] is None or (a[2] is None and xy > 1e-6):
            self.err(n, 'moves in X/Y before setting a safe Z height; could drag the tool through the work', 'firstz')
        if t[2] is None: self.pos = t; return
        if a[2] is None: a[2] = t[2]
        d = math.dist(a, t)
        if not rapid:
            if self.feed is None: self.err(n, 'cutting move before any F feed rate', 'nofeed')
            if min(a[2], t[2]) < 0:
                self.cut_seen = True
                if not self.spin: self.err(n, 'cuts below Z0 with the spindle off', 'nospin')
        bad = False
        if rapid and min(a[2], t[2]) < -1e-6:
            if xy > 1e-6: bad = True; self.err(n, f'G0 rapid sideways at/through Z{min(a[2], t[2]):g}, below the stock surface')
            elif t[2] < a[2] - 1e-6: bad = True; self.err(n, f'G0 rapid plunge to Z{t[2]:g}, below the stock surface')
        kind = 3 if bad else 0 if rapid else 2 if (t[2] < a[2] - 1e-6 and xy < 1e-6) else 1
        # the machine's real starting X/Y is unknown, so do not draw or measure that first travel move
        if d > 1e-9 and (self.xy_known or arc or xy < 1e-9):
            self.segs.append([*(round(v, 4) for v in a + t), kind, n])
            rate = self.cfg['rapid'] if rapid else min(self.feed or 1e9, self.cfg['max_feed'])
            self.time += d / max(rate, 1e-6) * 60
        self.pos = t

    def arc(self, n, w):
        cw = self.motion == 2; a = list(self.pos); t = self.target(w)
        if a[2] is None: return self.err(n, 'arc before a Z height is set')
        if 'K' in w: return self.err(n, 'K (non-XY-plane) arcs are not simulated')
        if 'R' in w:
            r = w['R']; dx, dy = t[0] - a[0], t[1] - a[1]; q = math.hypot(dx, dy)
            if q < 1e-9 or q > 2 * abs(r) + 0.01: return self.err(n, f'impossible arc radius R{r:g}')
            h = math.sqrt(max(0, r * r - q * q / 4))
            # centre lies left of the chord for a short CCW arc, right for a short CW arc
            side = (1 if not cw else -1) * (1 if r > 0 else -1)
            cx = (a[0] + t[0]) / 2 - dy / q * h * side; cy = (a[1] + t[1]) / 2 + dx / q * h * side
        elif 'I' in w or 'J' in w:
            i, j = w.get('I', 0), w.get('J', 0)
            cx, cy = (w.get('I', a[0]), w.get('J', a[1])) if self.arc_abs else (a[0] + i, a[1] + j)
        else: return self.err(n, 'arc without I/J or R')
        r0, r1 = math.hypot(a[0] - cx, a[1] - cy), math.hypot(t[0] - cx, t[1] - cy)
        if r0 < 1e-6 or abs(r0 - r1) > 0.02:
            return self.err(n, f'arc end does not lie on the arc (radius {r0:.3f} vs {r1:.3f}); wrong I/J mode?')
        s, e = math.atan2(a[1] - cy, a[0] - cx), math.atan2(t[1] - cy, t[0] - cx)
        sw = e - s
        if cw and sw >= -1e-9: sw -= 2 * math.pi
        if not cw and sw <= 1e-9: sw += 2 * math.pi
        k = max(2, math.ceil(abs(sw) / (2 * math.acos(max(0.0, 1 - 0.01 / max(r0, 0.011))))))
        for q in range(1, k + 1):
            f = q / k; p = [cx + r0 * math.cos(s + sw * f), cy + r0 * math.sin(s + sw * f), a[2] + (t[2] - a[2]) * f]
            self.move(n, t if q == k else p, False, True)

    def cycle(self, n, w):
        if not self.abs: return self.err(n, 'drilling cycle in G91 is not simulated')
        if w.get('K', 1) != 1: return self.err(n, 'drilling cycle repeats (K) are not simulated')
        for a in 'ZRQP':
            if a in w: self.cyc[a] = w[a]
        if 'Z' not in self.cyc or 'R' not in self.cyc: return self.err(n, 'drilling cycle needs Z and R')
        if self.pos[2] is None: return self.err(n, 'drilling cycle before a Z height is set')
        z, r = self.cyc['Z'], self.cyc['R']; start = self.cyc['start']
        x, y = w.get('X', self.pos[0]), w.get('Y', self.pos[1])
        self.target({k: v for k, v in w.items() if k in 'XY'})
        if self.pos[2] < r: self.move(n, [self.pos[0], self.pos[1], r], True)
        self.move(n, [x, y, self.pos[2]], True); self.move(n, [x, y, r], True)
        self.move(n, [x, y, z], False)
        # retract is a rapid straight up the hole, which is safe
        if self.motion in (73, 83) and self.cyc.get('Q', 0) <= 0: self.err(n, 'peck cycle needs a positive Q')
        if self.motion == 82: self.time += self.cyc.get('P', 0) / 1000
        self.move(n, [x, y, max(start, r) if self.ret98 else r], True)


def limits(job, a):
    if not job.segs: return None
    P = [s[i:i + 3] for s in job.segs for i in (0, 3)]
    C = [s[i:i + 3] for s in job.segs if s[6] in (1, 2) and min(s[2], s[5]) < 0 for i in (0, 3)]
    b = [[min(p[i] for p in P), max(p[i] for p in P)] for i in range(3)]
    for i, ax in enumerate('XYZ'):
        if b[i][1] - b[i][0] > job.cfg['travel'][i]:
            job.err(0, f"{ax} span {b[i][1]-b[i][0]:.1f} mm is larger than the {job.cfg['travel'][i]} mm travel")
    sx, sy, sz = a.stock
    if b[2][0] < -(sz + a.overcut) - 1e-6:
        job.err(0, f'cuts to Z{b[2][0]:g}, but the stock is {sz:g} mm thick: would cut {-b[2][0]-sz:.2f} mm into the bed')
    elif b[2][0] < -sz - 1e-6: job.warn(0, f'cuts {-b[2][0]-sz:.2f} mm past the stock bottom; use a spoilboard')
    if b[2][1] < 2: job.warn(0, f'highest Z is only {b[2][1]:g} mm; may hit clamps')
    if C:
        for i, (ax, s) in enumerate(zip('XY', (sx, sy))):
            lo, hi = min(p[i] for p in C) + a.origin[i], max(p[i] for p in C) + a.origin[i]
            if lo < -0.01 or hi > s + 0.01: job.warn(0, f'tool centre goes outside the stock in {ax} ({lo:.1f} to {hi:.1f} of {s:g} mm); check clamps')
    else: job.warn(0, 'never goes below Z0: cuts nothing if Z0 is the stock top')
    if not job.cfg['travel_verified']: job.warn(0, 'machine travel in machine.json has not been measured yet')
    return b


def main():
    tri = lambda k: lambda s: [float(v) for v in s.split(',')] if s.count(',') == k - 1 else sys.exit(f'need {k} comma-separated numbers, got {s!r}')
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('job'); ap.add_argument('--stock', type=tri(3), required=True)
    ap.add_argument('--origin', type=tri(2), default=[0.0, 0.0]); ap.add_argument('--overcut', type=float, default=0.2)
    ap.add_argument('--html')
    a = ap.parse_args()
    try: text = pathlib.Path(a.job).read_bytes().decode('gb18030', 'replace')
    except OSError as e: print(e, file=sys.stderr); return 2
    job = Job(text, json.loads((ROOT / 'machine.json').read_text())); b = limits(job, a)
    errs = sum(m[0] == 'ERROR' for m in job.msgs)
    job.msgs.sort(key=lambda m: m[0] != 'ERROR')
    print(f"{pathlib.Path(a.job).name}: {'DO NOT RUN, %d error(s)' % errs if errs else 'no errors found'}")
    if b: print('  ' + '  '.join(f'{x} {lo:.2f}..{hi:.2f}' for x, (lo, hi) in zip('XYZ', b)) + f'  at least {job.time/60:.1f} min')
    for sev, n, t in job.msgs[:60]: print(f"  {sev:5} {'line %d' % n if n else 'job'}: {t}")
    if len(job.msgs) > 60: print(f'  ... {len(job.msgs)-60} more')
    if a.html:
        data = dict(name=pathlib.Path(a.job).name, segs=job.segs, lines=job.lines, msgs=job.msgs, errs=errs, bounds=b,
                    stock=a.stock, origin=a.origin, minutes=job.time / 60)
        js = json.dumps(data, separators=(',', ':')).replace('<', '\\u003c')
        pathlib.Path(a.html).write_text((ROOT / 'tools/preview.html').read_text().replace('/*DATA*/null', js)); print('  preview:', pathlib.Path(a.html).resolve())
    return 1 if errs else 0

if __name__ == '__main__': sys.exit(main())
