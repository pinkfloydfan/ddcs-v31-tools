import sys, json, math, unittest, pathlib
# SPDX-License-Identifier: GPL-3.0-or-later
R = pathlib.Path(__file__).resolve().parent.parent; sys.path.insert(0, str(R / 'tools'))
from cncjob import Job
CFG = json.loads((R / 'machine.json').read_text())
HEAD = 'G90 G21\nM3 S1000\nG0 Z5\nG0 X0 Y0\nF500\n'
def run(body, head=HEAD): return Job(head + body + '\nM5\nM30', CFG)
def errs(j): return [m[2] for m in j.msgs if m[0] == 'ERROR']
class T(unittest.TestCase):
    def bad(self, body, frag, head=HEAD): self.assertTrue(any(frag in e for e in errs(run(body, head))), errs(run(body, head)))
    def test_good(self): self.assertEqual(errs(Job((R/'tests/jobs/good.nc').read_text(), CFG)), [])
    def test_rapid_plunge(self): self.bad('G0 Z-1', 'rapid plunge')
    def test_rapid_sideways(self): self.bad('G1 Z-1\nG0 X9', 'sideways')
    def test_rapid_up_ok(self): self.assertEqual(errs(run('G1 Z-1\nG1 X5\nG0 Z5')), [])
    def test_xy_first(self): self.bad('G0 X5\nG0 Z5', 'safe Z', 'G90\n')
    def test_spindle_off(self): self.bad('M5\nG1 Z-1', 'spindle off')
    def test_no_feed(self): self.bad('G1 Z-1', 'before any F', 'G90\nM3 S100\nG0 Z5\n')
    def test_macro(self): self.bad('G1 X#5', 'macro')
    def test_unknown(self): self.bad('G68 X1', 'not simulated'); self.bad('M62', 'not recognised'); self.bad('G1 X1 @', 'parse')
    def test_comma(self): self.bad('G1 X1,5', 'comma')
    def test_offsets(self): self.bad('G43 H1', 'G43'); self.bad('G55', 'work offset'); self.bad('G92 X0', 'G92'); self.bad('G28 Z0', 'machine coord')
    def test_toolchange(self): self.bad('G1 Z-1\nG0 Z5\nM6 T2', 'M6')
    def test_mismatch(self): self.bad('G2 X10 Y0 I3 J0', 'does not lie')
    def ext(self, body):
        s = run(body).segs; return [f(p[i] for q in s for p in (q[:3], q[3:6])) for i in (0, 1) for f in (min, max)]
    def test_arc_direction(self):
        # from 0,0 to 10,0: G2 (clockwise) bulges to +Y, G3 to -Y
        for a, want in (('G2 X10 I5', (0, 10, 0, 5)), ('G3 X10 I5', (0, 10, -5, 0)), ('G2 X10 R5', (0, 10, 0, 5)), ('G3 X10 R5', (0, 10, -5, 0))):
            for g, e in zip(self.ext(a), want): self.assertAlmostEqual(g, e, delta=.02, msg=a)
    def test_arc_major_minor(self):
        h = math.sqrt(100 - 25)
        for a, want in (('G2 X10 R10', 10 - h), ('G2 X10 R-10', 10 + h)): self.assertAlmostEqual(self.ext(a)[3], want, delta=.03)
        for a, want in (('G3 X10 R10', h - 10), ('G3 X10 R-10', -10 - h)): self.assertAlmostEqual(self.ext(a)[2], want, delta=.03)
    def test_full_circle(self):
        for g, e in zip(self.ext('G2 I5'), (0, 10, -5, 5)): self.assertAlmostEqual(g, e, delta=.02)
    def test_start_not_invented(self): self.assertTrue(all(q[0]>=10 for q in Job('G90\nG0 Z5\nG0 X10 Y10\nG0 X20\nM30',CFG).segs if q[0]!=q[3]))
    def test_inch(self): self.assertAlmostEqual(run('G20\nG1 X1').segs[-1][3], 25.4)
    def test_relative(self): self.assertEqual(run('G91\nG1 X1\nG1 X1').segs[-1][3], 2)
if __name__ == '__main__': unittest.main()
