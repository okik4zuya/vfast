"""Source time <-> output time (core/timemap.py). Pure."""
import os
import random
import sys
import unittest
from fractions import Fraction

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.cut import plan_segments  # noqa: E402
from core.timemap import TimeMap, frame_rate  # noqa: E402


def tmap(remove=(), fast=(), total=60.0, fps="30", factor=3.0):
    pairs = lambda rows: [(f"00:00:{s:06.3f}", f"00:00:{e:06.3f}") for s, e in rows]  # noqa: E731
    return TimeMap(plan_segments(pairs(remove), pairs(fast), total), fps, total, factor)


class Maps(unittest.TestCase):
    def test_unchanged(self):
        m = tmap()
        self.assertTrue(m.unchanged)
        self.assertEqual(m.output_length, 60.0)
        for t in (0, 12.345, 59.9):
            self.assertAlmostEqual(m.to_output(t), t)
            self.assertAlmostEqual(m.to_source(t), t)

    def test_remove_and_fast(self):
        m = tmap(remove=[(10, 20)], fast=[(30, 42)])
        self.assertAlmostEqual(m.output_length, 60 - 10 - 8)
        self.assertAlmostEqual(m.to_output(5), 5)
        self.assertAlmostEqual(m.to_output(15), 10)          # inside the removed part: the moment of the cut
        self.assertAlmostEqual(m.to_output(25), 15)
        self.assertAlmostEqual(m.to_output(36), 22)          # 6 s into the 3x part
        self.assertAlmostEqual(m.to_output(42), 24)
        self.assertAlmostEqual(m.to_output(60), 42)
        self.assertAlmostEqual(m.to_source(10), 20)
        self.assertAlmostEqual(m.to_source(22), 36)
        self.assertAlmostEqual(m.to_source(99), 60)
        self.assertFalse(m.unchanged)

    def test_removed_and_next_kept(self):
        m = tmap(remove=[(0, 3), (10, 20), (55, 60)])
        self.assertEqual([m.is_removed(t) for t in (0, 2.9, 3, 9.9, 10, 19.9, 20, 55, 59)],
                         [True, True, False, False, True, True, False, True, True])
        self.assertEqual((m.next_kept(1), m.next_kept(5), m.next_kept(12), m.next_kept(57)), (3, 5, 20, None))
        self.assertEqual(m.to_output(1), 0.0)

    def test_everything_removed(self):
        m = tmap(remove=[(0, 60)])
        self.assertEqual((m.pieces, m.output_length, m.to_output(5), m.to_source(5)), ([], 0.0, 0.0, 0.0))

    def test_random_edits_are_monotone_and_round_trip(self):
        rnd = random.Random(7)
        for _ in range(60):
            cuts = sorted(rnd.uniform(0, 59) for _ in range(12))
            rem = list(zip(cuts[0:6:2], cuts[1:6:2]))
            fast = list(zip(cuts[6::2], cuts[7::2]))
            fps, factor = rnd.choice(["30", "25", "30000/1001", "60"]), rnd.choice([1.25, 2, 2.3, 3, 8])
            m = tmap(rem, fast, fps=fps, factor=factor)
            ts = [k * 0.05 for k in range(1200)]
            outs = [m.to_output(t) for t in ts]
            self.assertEqual(outs, sorted(outs))
            for t, o in zip(ts, outs):
                if not m.is_removed(t):
                    self.assertLess(abs(m.to_source(o) - t), (factor + 1) / 25)
            self.assertEqual(sum(p.n for p in m.pieces), m.output_frames)

    def test_frame_rate(self):
        self.assertEqual(frame_rate("30000/1001"), Fraction(30000, 1001))
        self.assertEqual((frame_rate("0/0"), frame_rate(None)), (30, 30))


if __name__ == "__main__":
    unittest.main()
