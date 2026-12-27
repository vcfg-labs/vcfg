#!/usr/bin/env python3
"""x2 of a 30 fps game at 120 Hz: a pair is 4 refreshes, the generated frame has 2 of them and the real one 2.

Consoles showed generated 1 / real 3 (CUSA13801 60 pairs of 60, CUSA09171 66 of 66): the code asked VideoOut for flip
rate 1 and relied on it, but the rate changes nothing at 120 Hz. The virtual console of cadence_rig.py has such a
SetFlipRate by default (rate_works=1: one that works), so these tests run the real pacing code against it.

The pairs are kept 4 refreshes apart only for a game that takes 4 by itself, and never at the price of latency: a limiter
of 33.333 ms runs away from 4 refreshes (33.367 ms) by 1 ms per second, which the first version added to the latency."""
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

    @staticmethod
    def latency(r, first, last):
        """Mean time hand-over -> on screen of the real frames first..last-1, ms."""
        t = [vb * rig.VB_US[120] / 1e3 + 3.0 - r.game[f][1] / 1e3 for f, k, vb, _ in r.shown if k == 0 and first <= f < last]
        return sum(t) / len(t)

    def test_a_limiter_beside_the_display_clock_does_not_add_latency(self) -> None:
        """33.333 ms, 62 s: the place moves one refresh forward now and then, and the latency stays where it was."""
        n = 1860
        r = random.Random(5)
        tr = [(r.gauss(9000, 600), r.gauss(8000, 600)) for _ in range(n)]
        for kw in (dict(nmid=3), dict(nmid=1), dict(nmid=3, vout=1), dict(nmid=3, fps_lock=30)):   # the player's 30 lock
            with self.subTest(**kw):
                run = rig.run(self.exe, 120, tr, mult=2, limit_us=33333.3, **kw)
                s = [(k, vb) for f, k, vb, _ in run.shown if 150 <= f < n - 10]
                h = [(a[0], b[1] - a[1]) for a, b in zip(s, s[1:])]
                pairs = [(a[1], b[1]) for a, b in zip(h, h[1:]) if a[0] and not b[0]]
                self.assertGreater(pairs.count((2, 2)), 0.95 * len(pairs))
                lat = [self.latency(run, a, a + 250) for a in range(150, n - 260, 250)]    # one beat of 8.3 s each
                self.assertLess(max(lat) - min(lat), 2.0)
                self.assertLess(max(lat), 38.0)          # one flip each (before PRES-5): 30-31 ms, and one refresh more
                self.assertAlmostEqual(rig.metrics(run, 150, n - 10)["fps"], 30.0, delta=0.05)

    def test_a_faster_game_keeps_its_rate(self) -> None:
        """Between 31 and 40 fps pairs of 3 and 4 alternate; above 40 fps the second flip would hold the game, so there is
        none. (The first version held all of these to 30 fps.) With a limiter and without one."""
        for fps in (32, 33, 36, 38, 40, 45):
            for name, tr, kw in (("limiter", trace(9000, 8000, 600, 600), dict(limit_us=1e6 / fps)),
                                 ("own work", trace(1e6 / fps, 8000, 500, 600), {})):
                with self.subTest(fps=fps, game=name):
                    mid, _, r, m = self.holds(120, tr, mult=2, nmid=3, **kw)
                    self.assertGreater(m["fps"], fps - 0.5)
                    self.assertGreater(mid.get(2 if fps < 40 else 1, 0), 0.97 * sum(mid.values()))
                    self.assertEqual(r.end["over"], 0)

    def test_the_players_30_lock_holds_every_faster_game(self) -> None:
        for tr, kw in ((trace(10000, 8000), {}), (trace(20000, 8000, 500, 500), {}), (trace(30300, 8000, 500, 500), {}),
                       (trace(10000, 8000), dict(vout=1))):
            with self.subTest(cpu=tr[0][0], **kw):
                mid, real, r, m = self.holds(120, tr, mult=2, nmid=3, fps_lock=30, **kw)
                self.assertEqual(set(mid), {2})
                self.assertGreater(real.get(2, 0), 0.97 * sum(real.values()))   # 30.3 ms: now and then a pair of 3
                self.assertAlmostEqual(m["fps"], 29.97, delta=0.1)
                self.assertEqual(r.end["over"], 0)

    def test_the_lock_finds_a_limiter_of_the_game(self) -> None:
        """Force FG on a 33.333 ms game that starts fast (CUSA13801): it stayed held, 51-55 ms of latency against 23."""
        for early in (0, 1):
            for cpu in (6000, 14000):
                with self.subTest(early=early, cpu=cpu):
                    kw = dict(mult=2, nmid=3, fps_lock=30, limit_us=33333.3, early=early)
                    steady = self.holds(120, trace(cpu, 5500, 200, 200), **kw)[3]["lat"]
                    mid, real, r, m = self.holds(120, trace(cpu, 5500, 200, 200), limit_from=100, **kw)
                    self.assertEqual(set(mid), {2})
                    self.assertGreater(real.get(2, 0), 0.95 * sum(real.values()))
                    self.assertLess(m["lat"], steady + 1.5)      # as if the limiter had been there from the start

    def test_force_fg_does_not_hold_a_faster_game(self) -> None:
        """force_fg sets the same 30 lock; at 120 Hz only the player's own one holds the game."""
        for early in (0, 1):
            for fps in (60, 57, 45):
                with self.subTest(early=early, fps=fps):
                    cpu = 6000 if fps == 60 else 1e6 / fps - 300
                    mid, _, r, m = self.holds(120, trace(cpu, 5500, 200, 200), mult=2, nmid=3, force_fg=1, early=early)
                    self.assertEqual(set(mid), {1})
                    self.assertGreater(m["fps"], fps - 0.5)
                    self.assertAlmostEqual(m["pics"], 2 * m["fps"], delta=0.2)
                    if fps == 60:
                        self.assertLess(m["lat"], 40.0)      # 38.6 before the generated frame was flipped twice
            with self.subTest(early=early, game="33.333 ms limiter"):
                mid, real, r, m = self.holds(120, trace(6000, 5500, 200, 200), mult=2, nmid=3, force_fg=1, early=early,
                                             limit_us=33333.3)
                self.assertGreater(real.get(2, 0), 0.95 * sum(real.values()))
                self.assertLess(m["lat"], 37.0)
            with self.subTest(early=early, game="60 fps, the player's own 30 lock under force_fg"):
                _, real, r, m = self.holds(120, trace(6000, 5500, 200, 200), mult=2, nmid=3, force_fg=1, fps_lock=30,
                                           early=early)
                self.assertGreater(real.get(2, 0), 0.97 * sum(real.values()))
                self.assertAlmostEqual(m["fps"], 29.97, delta=0.1)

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
