#!/usr/bin/env python3
"""The player's FPS lock below what the pairs would take (30, 40 at 120 Hz with x2 / x3): every pair has the same length.

fps_lock_steer (main.c) puts the hand-over where the pair is ready between two refreshes, from the time the monitor thread measured for the canvas.
With the monitor waking at vblanks and flips only (monev, 2.38-beta2 before release) that time was a whole number of refreshes: 1 pair in 3 to 6 was a
refresh too long or too short, and the tests did not see it, because the rig polled (review of 2026-12-25). The rig waits with the plugin's own
cc_mon_timeout_us now; here is the lock.
"""
import collections
import pathlib
import random
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cadence_rig as rig   # noqa: E402

N, FIRST = 1500, 500


class LockPairs(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.exe = rig.build()

    def odd(self, lock: int, mult: int, cpu: int, gpu: int) -> float:
        r = random.Random(lock * 100 + mult * 10 + gpu)
        tr = [(max(500, r.gauss(cpu * 1000, 300)), max(500, r.gauss(gpu * 1000, 300))) for _ in range(N)]
        real = [v for f, k, v, _ in rig.run(self.exe, 120, tr, mult=mult, fps_lock=lock).shown if k == 0 and f >= FIRST]
        n = collections.Counter(b - a for a, b in zip(real, real[1:]))
        return 1.0 - n[120 // lock] / sum(n.values())

    def test_every_pair_is_as_long_as_the_lock_asks(self) -> None:
        for lock, mult in ((30, 2), (30, 3), (40, 2)):
            for cpu, gpu in ((3, 5), (5, 9), (8, 6)):
                self.assertLess(self.odd(lock, mult, cpu, gpu), 0.01, (lock, mult, cpu, gpu))


if __name__ == "__main__":
    unittest.main()
