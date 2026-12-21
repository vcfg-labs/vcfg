#!/usr/bin/env python3
"""PRES-1: a generated frame is made for the refresh it is shown on (pace_policy.h slot_phase_q16, main.c
pll_canvas_pair, canvas_live.h canvas_set_phases), not for a constant of the multiplier. The real code on the virtual
console of cadence_rig.py, with steady and with uneven game and GPU times.

  python test_slot_phases.py [--root TREE]     TREE: the source tree to test (the tree before the change must fail)
"""
import math
import pathlib
import random
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cadence_rig as rig   # noqa: E402

TREE = rig.ROOT
N = 900
OWN30 = dict(limit_us=33366.7)


def trace(cpu, gpu, jc=0.0, jg=0.0, seed=7):
    r = random.Random(seed)
    return [(max(500.0, r.gauss(cpu, jc)), max(500.0, r.gauss(gpu, jg))) for _ in range(N)]


def phase_error(r, free=lambda n, k: True):
    """(rms of made-for minus due, share of generated frames more than 1/50 of a pair off) over the frames that have a
    phase input. t = 1 is a copy of the new real frame (the pair after a native frame): it has no phase."""
    e = []
    for n, mids in rig.pairs(r, N // 3, N - 4):
        e += [t - s / n for k, (s, t) in enumerate(mids) if free(len(mids), k) and t < 1.0]
    return math.sqrt(sum(x * x for x in e) / len(e)), sum(abs(x) > 0.02 for x in e) / len(e)


class TestSlotPhases(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.exe = rig.build(TREE)

    def check(self, hz, tr, kw, rms, off, free=lambda n, k: True):
        r = rig.run(self.exe, hz, tr, **kw)
        got = phase_error(r, free)
        self.assertLessEqual(got[0], rms, f"{hz} Hz {kw}: rms {got[0]:.4f}, {got[1]:.1%} off")
        self.assertLessEqual(got[1], off, f"{hz} Hz {kw}: rms {got[0]:.4f}, {got[1]:.1%} off")

    def test_x3_of_a_30_fps_game_at_120_hz(self) -> None:
        for vout in (0, 1):
            self.check(120, trace(10000, 6000), dict(mult=3, nmid=3, vout=vout, **OWN30), 0.001, 0.0)
            # 1.5 ms CPU and 0.8 ms GPU noise with the frame ready close to a vblank: which side it falls on is not
            # known at the submit, so some pairs stay one refresh off (before: rms 0.14, 75 % off)
            self.check(120, trace(10000, 6000, 1500, 800), dict(mult=3, nmid=3, vout=vout, **OWN30), 0.05, 0.18)

    def test_x3_at_100_hz_follows_the_uneven_grid(self) -> None:
        self.check(100, trace(10000, 6000), dict(mult=3, nmid=3, **OWN30), 0.03, 0.05)

    def test_x3_x4_of_a_slow_game(self) -> None:
        # x4: the middle frame comes from the writer without a phase input (t = 1/2)
        self.check(120, trace(41300, 8000, 700, 500), dict(mult=4, nmid=4, c3=6650), 0.03, 0.10, lambda n, k: not (n == 3 and k == 1))
        self.check(120, trace(37000, 8000, 700, 500), dict(mult=3, nmid=3), 0.02, 0.06)

    def test_the_236_tier_takes_the_same_phase(self) -> None:
        # x2 at 100 Hz: the generated frame is due at 2/3 or 3/4 (phase8 accepts 1/4..3/4)
        self.check(100, trace(10000, 6000), dict(mult=2, nmid=3, c236=1, c1=3000, **OWN30), 0.02, 0.05)

    def test_even_pairs_keep_their_phases(self) -> None:
        # 3 ms of GPU time after the hand-over: finished before the next one, as on the console (no busy skips)
        for kw in (dict(mult=4, nmid=4, c3=6650, **OWN30), dict(mult=4, nmid=4, c3=6650), dict(mult=2, nmid=4, **OWN30)):
            self.check(120, trace(10000, 3000), kw, 0.001, 0.0)
        self.check(120, trace(25025, 3000), dict(mult=3, nmid=3), 0.001, 0.0)

    def test_a_pair_finished_right_at_a_vblank(self) -> None:
        # The finish time crosses the vblank grid in steps of 0.25 ms: whichever side a steady pair lands on, the phases
        # must follow. A plain average of the measured time stays on the wrong side for good there (x4 at 30 fps: made
        # for 0.4 / 0.8, shown at 0.25 / 0.75).
        for mult, nmid in ((3, 3), (4, 4)):
            for gpu in range(1000, 9500, 250):
                r = rig.run(self.exe, 120, trace(10000, gpu), mult=mult, nmid=nmid, c3=6650, **OWN30)
                got = phase_error(r)
                self.assertLessEqual(got[1], 0.02, f"x{mult}, game GPU {gpu} us: rms {got[0]:.4f}, {got[1]:.1%} off")

    def test_classic_behind_a_long_flip_queue(self) -> None:
        # flip rate 1: a flip lasts two refreshes, so the first generated frame is never one refresh after the real
        self.check(120, trace(10000, 6000), dict(mult=2, nmid=3, canvas=0), 0.001, 0.0)


if __name__ == "__main__":
    if "--root" in sys.argv:
        i = sys.argv.index("--root")
        TREE = pathlib.Path(sys.argv[i + 1])
        del sys.argv[i:i + 2]
    unittest.main()
