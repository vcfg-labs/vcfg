#!/usr/bin/env python3
"""x2 of a 30 fps game at 120 Hz: a pair is 4 refreshes, the generated frame has 2 of them and the real one 2.

Consoles showed generated 1 / real 3 (CUSA13801 60 pairs of 60, CUSA09171 66 of 66): the code asked VideoOut for flip
rate 1 and relied on it, but the rate changes nothing at 120 Hz. The virtual console of cadence_rig.py has such a
SetFlipRate by default (rate_works=1: one that works), so these tests run the real pacing code against it."""
import collections
import pathlib
import random
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cadence_rig as rig   # noqa: E402

FRAMES = 900
OWN30 = dict(limit_us=33366.7)


def trace(cpu, gpu, jc=0.0, jg=0.0):
    r = random.Random(5)
    return [(max(500.0, r.gauss(cpu, jc)), max(500.0, r.gauss(gpu, jg))) for _ in range(FRAMES)]


class TestX2MidHold(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.exe = rig.build()

    def holds(self, hz, tr, **kw):
        """Refreshes on screen: {generated: pairs}, {real: pairs}, the run, its metrics."""
        r = rig.run(self.exe, hz, tr, **kw)
        s = [(k, vb) for f, k, vb, _ in r.shown if 300 <= f < FRAMES - 10]
        mid, real = collections.Counter(), collections.Counter()
        for a, b in zip(s, s[1:]):
            (mid if a[0] else real)[b[1] - a[1]] += 1
        return dict(mid), dict(real), r, rig.metrics(r, 300, FRAMES - 10)

    def test_half_of_the_pair_each(self) -> None:
        for kw in (dict(nmid=1), dict(nmid=3), dict(nmid=3, vout=1), dict(nmid=3, canvas=0), dict(nmid=1, mult=4)):
            with self.subTest(**kw):
                mid, real, r, m = self.holds(120, trace(10000, 3000), **{**dict(mult=2), **kw}, **OWN30)
                self.assertEqual((set(mid), set(real)), ({2}, {2}))
                self.assertLess(m["step"], 0.5)          # ms: every picture is up as long as the time it stands for

    def test_it_does_not_need_the_flip_rate(self) -> None:
        """A VideoOut whose flip rate works gives the same picture: nothing asks for rate 1 any more."""
        a = self.holds(120, trace(10000, 3000), mult=2, nmid=3, **OWN30)
        b = self.holds(120, trace(10000, 3000), mult=2, nmid=3, rate_works=1, **OWN30)
        self.assertEqual(a[2].shown, b[2].shown)
        self.assertEqual({g[5] for g in a[2].game}, {0})

    def test_a_late_gpu_costs_no_refresh(self) -> None:
        """28 ms of the game's GPU work and 5 ms of ours, now and then over the 33 ms: the real frame gives the refresh,
        the next pair is on time. (Two flips of two refreshes each would need 4 every time and fall behind: 28.3 fps.)"""
        mid, real, r, m = self.holds(120, trace(9000, 28000, 1000, 500), mult=2, nmid=3, **OWN30)
        self.assertGreater(m["fps"], 29.9)
        self.assertGreater(mid.get(2, 0), 0.97 * sum(mid.values()))
        self.assertGreater(real.get(2, 0), 0.85 * sum(real.values()))
        self.assertEqual(r.end["over"], 0)               # VideoOut's queue takes 6 flips

    def test_a_faster_game_is_held_to_four_refreshes(self) -> None:
        """The queue alone would let pairs of three flips follow each other every 3 refreshes. 25 + 8 ms with the default
        settings (CUSA09171 ran pairs of 3 and 4), 10 + 8 and 20 + 8 ms with the 30 lock (it ran away to 60 and 40 fps)."""
        for tr, kw in ((trace(25000, 8000, 800, 800), {}), (trace(10000, 8000), dict(auto=0)),
                       (trace(20000, 8000, 500, 500), dict(auto=0)), (trace(10000, 8000), dict(auto=0, vout=1))):
            with self.subTest(**kw):
                mid, real, r, m = self.holds(120, tr, mult=2, nmid=3, **kw)
                self.assertEqual((set(mid), set(real)), ({2}, {2}))
                self.assertAlmostEqual(m["fps"], 29.97, delta=0.1)
                self.assertLess(m["loc"], 0.6)
                self.assertEqual(r.end["over"], 0)

    def test_slower_games_keep_two_refreshes(self) -> None:
        mid, real, _, m = self.holds(120, trace(41300, 8000, 800, 800), mult=2, nmid=3)     # 24 fps: pairs of 5
        self.assertEqual(set(mid), {2})
        self.assertGreater(real.get(3, 0), 0.8 * sum(real.values()))

    def test_the_60_fps_class_and_60_hz_have_one_flip_each(self) -> None:
        for hz, tr, kw in ((120, trace(8000, 4000), dict(native60=1, c1=3500, limit_us=16683.3, nmid=4)),
                           (100, trace(8000, 4000), dict(native60=1, c1=3500, limit_us=20000.0, nmid=3)),
                           (60, trace(10000, 3000), dict(nmid=1, **OWN30))):
            with self.subTest(hz=hz):
                mid, real, r, _ = self.holds(hz, tr, mult=2, **kw)
                self.assertEqual((set(mid), set(real), r.end["sub"]), ({1}, {1}, 2))

    def test_the_game_is_told_how_many_flips_are_ours(self) -> None:
        """g_last_sub_mult divides the queue length the game reads (two_buffer_test.h): one entry per frame of its own."""
        _, _, r, _ = self.holds(120, trace(10000, 3000), mult=2, nmid=3, **OWN30)
        self.assertEqual(r.end["sub"], 3)


if __name__ == "__main__":
    unittest.main()
