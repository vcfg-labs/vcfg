#!/usr/bin/env python3
"""At >= 100 Hz the flip queue holds a game that is faster than its pairs (main.c hfr_fifo_wait). The real pacing code on the
virtual console of cadence_rig.py: no native frame between the pairs, never more than VideoOut's 6 flips, small age.

  python test_flip_queue_hold.py [--root TREE]     TREE: another source tree (the tree before the change fails)
"""
import pathlib
import random
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cadence_rig as rig   # noqa: E402

ROOT = rig.ROOT
if "--root" in sys.argv:
    i = sys.argv.index("--root")
    ROOT = pathlib.Path(sys.argv[i + 1])
    del sys.argv[i:i + 2]
N, FIRST = 900, 300


def load(cpu, gpu, jc=0, jg=0, seed=5):
    r = random.Random(seed)
    return [(max(500, r.gauss(cpu, jc)), max(500, r.gauss(gpu, jg))) for _ in range(N)]


# own CPU and GPU time of a game frame, ms: none of them needs the whole pair
FAST = {"5 + 3": load(5000, 3000), "10 + 3": load(10000, 3000), "10 + 8": load(10000, 8000),
        "10 + 10, uneven": load(10000, 10000, 1500, 1000), "15 + 8": load(15000, 8000, 500, 500)}


class TestFlipQueueHold(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.exe = rig.build(ROOT)

    def go(self, tr, hz=120, **kw):
        r = rig.run(self.exe, hz, tr, nmid=4, c3=6650, **kw)
        return r, rig.metrics(r, FIRST, N - 10)

    def test_a_game_faster_than_its_pairs_gets_only_pairs(self) -> None:
        """Lock 30, 45, 30: x2 / x3 / x4 hold it at 30 / 40 / 30 fps, every pair whole and on its phases."""
        for name, tr in FAST.items():
            for mult, fps, pics, age in ((2, 30, 60, 90), (3, 40, 120, 80), (4, 30, 120, 80)):
                r, m = self.go(tr, mult=mult, fps_lock=45 if mult == 3 else 30)
                what = f"{name} ms, x{mult}: {r.end} fps {m['fps']:.1f} age {m['lat']:.1f}"
                self.assertEqual(r.end["busy"], 0, what)
                self.assertAlmostEqual(m["fps"], fps * 0.999, delta=0.15, msg=what)
                self.assertAlmostEqual(m["pics"], pics * 0.999, delta=0.6, msg=what)
                self.assertLess(m["loc"], 0.6, what)
                self.assertLess(m["lat"], age, what)

    def test_the_60_regime_still_starts(self) -> None:
        """x2 without the 30 lock: the wait counts as a hold, so a game that can do 60 goes 60 -> 120. x3 went there as well; it
        is the player's choice now and stays 40 + 80 (test_multiplier.py)."""
        for name, tr in {**FAST, "own 60 fps limiter": load(16700, 3000)}.items():
            for mult, fps in ((2, 59.94), (3, 39.96)):
                r, m = self.go(tr, mult=mult)
                self.assertEqual((r.end["regime"], r.end["busy"]), (int(mult == 2), 0), (name, mult))
                self.assertAlmostEqual(m["fps"], fps, delta=0.15, msg=(name, mult))

    def test_never_more_than_six_flips(self) -> None:
        for hz in (100, 120):
            for tr in list(FAST.values()) + [load(34000, 8000, 800, 800), load(8000, 25000, 500, 800)]:
                for mult in (2, 3, 4):
                    for vout in (0, 1):
                        r, _ = self.go(tr, hz, mult=mult, vout=vout)
                        self.assertEqual(r.end["over"], 0, (hz, mult, vout))
                        self.assertLessEqual(r.end["qpeak"], 6)

    def test_a_gpu_bound_game_gets_only_pairs(self) -> None:
        """25 ms of its own GPU work: a pair waits for the canvas before it instead of going native every second time."""
        for mult in (2, 3, 4):
            r, m = self.go(load(8000, 25000, 500, 800), mult=mult)
            self.assertEqual(r.end["busy"], 0, mult)
            self.assertLess(m["loc"], 3.0, mult)

    def test_a_slow_game_is_not_held(self) -> None:
        for mult, vb in ((2, 4), (3, 3), (4, 4)):
            tr = load(42000, 8000, 800, 800)
            _, m = self.go(tr, mult=mult)
            self.assertGreater(m["fps"], 0.985e6 * N / sum(c for c, _ in tr), mult)

    def test_60_hz_never_waits_here(self) -> None:
        src = rig.source(ROOT)
        body = src[src.index("static uint32_t hfr_fifo_wait("):]
        self.assertLess(body.index("< 100) return 0u;"), body.index("for (;;"))


if __name__ == "__main__":
    unittest.main()
