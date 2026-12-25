#!/usr/bin/env python3
"""At >= 100 Hz the flip queue holds a game that is faster than its pairs (main.c hfr_fifo_wait). The real pacing code on the
virtual console of cadence_rig.py: no native frame between the pairs (but the one that shortens a queue left too long), never more than VideoOut's 6 flips, small age.

  python test_flip_queue_hold.py [--root TREE]     TREE: another source tree (the tree before the change fails)
"""
import pathlib
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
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
            self.assertLess(m["loc"], 3.2, mult)   # 3.0 before the rig knew that a canvas is seen finished only while it is the last one

    def test_a_slow_game_is_not_held(self) -> None:
        for mult, vb in ((2, 4), (3, 3), (4, 4)):
            tr = load(42000, 8000, 800, 800)
            _, m = self.go(tr, mult=mult)
            self.assertGreater(m["fps"], 0.985e6 * N / sum(c for c, _ in tr), mult)

    def own_beat(self, hz=120, late=None, n=2400, limit=True, **kw):
        """A game that makes 60 (50 at 100 Hz) by itself; one frame takes `late` us. Its age before and long after, ms."""
        r = random.Random(5)
        tr = [(max(500, r.gauss(5000, 300)), max(500, r.gauss(5000, 150))) for _ in range(n)]
        if late:
            tr[700] = (late, tr[700][1])
        if limit:       # its beat is the display's: a late frame does not move it
            kw.update(limit_us=2 * rig.VB_US[hz], limit_catch=40000)
        r = rig.run(self.exe, hz, tr, mult=2, nmid=4, native60=1, c1=3600, tick_us=0.3, **kw)
        real = {f: v for f, k, v, _ in r.shown if k == 0}

        def age(a, b):
            return statistics.mean(real[f] * r.vb_us / 1e3 - r.game[f][1] / 1e3 for f in range(a, b) if f in real)
        return r, age(300, 650), age(n - 600, n - 10), rig.metrics(r, n - 600, n - 10)

    def test_a_late_frame_does_not_leave_the_queue_longer(self) -> None:
        """One late frame of a game with a beat of its own: it catches up, and the pictures are as fresh as before again."""
        for hz in (100, 120):
            for path in ({}, {"vout": 1}, {"canvas": 0}):
                for late in (24000, 30000):
                    r, before, after, m = self.own_beat(hz, late, **path)
                    what = f"{hz} Hz {path} late {late}: {before:.1f} -> {after:.1f} ms, {r.end['drained']} drained"
                    self.assertLess(after, before + 2.0, what)
                    self.assertLessEqual(r.end["drained"], 3, what)
                    self.assertAlmostEqual(m["fps"], hz / 2 * (0.999 if hz == 120 else 1), delta=0.1, msg=what)

    def test_a_steady_game_keeps_every_pair(self) -> None:
        for hz in (100, 120):
            for path in ({}, {"vout": 1}, {"canvas": 0}):
                self.assertEqual(self.own_beat(hz, **path)[0].end["drained"], 0, (hz, path))

    def test_a_game_the_queue_holds_is_soon_left_alone(self) -> None:
        """Faster than its pairs: the queue fills again at once, so a drained flip gains nothing. 200 s, no frame lost."""
        r, _, _, m = self.own_beat(n=12000, limit=False)
        self.assertLessEqual(r.end["drained"], 12)
        self.assertGreaterEqual(m["fps"], 59.9)

    def test_frames_without_a_pair_say_nothing(self) -> None:
        """Generation starts after 5 s: the short queue before it does not make a held game one with a beat of its own."""
        for vout in (0, 1):
            r, _, _, _ = self.own_beat(n=6000, limit=False, fg_from=300, vout=vout)
            self.assertEqual(r.end["drained"], 0, vout)

    def test_a_long_queue_after_another_multiplier(self) -> None:
        """x2 with a short queue, x3 for 5 s, x2 again with a flip to spare: drained, unless the game was held at x2 before."""
        src = """#include <stdio.h>
#include "queue_drain.h"
static QDrain d; static uint64_t vb;
static int go(int n, unsigned ready, unsigned held, int x3) {
    int drops = 0;
    for (int i = 0; i < n; i++, vb++) {
        qd_look(&d, vb, vb * 8333, vb * 8333 + 3000, 8333, ready);
        if (vb % 2) continue;
        d.wait_us = held; qd_pair(&d, held);
        if (x3) qd_off(&d); else drops += qd_drop(&d);
    }
    return drops;
}
int main(void) {
    for (unsigned held = 0; held <= 4000; held += 4000) {
        d = (QDrain){0};
        int a = go(1200, 1, held, 0), b = go(600, 3, 0, 1), c = go(300, 2, 0, 0);
        printf("%d %d %d ", a, b, c);
    }
}"""
        with tempfile.TemporaryDirectory() as td:
            c = pathlib.Path(td) / "qd.c"
            c.write_text(src, encoding="utf-8")
            exe = c.with_suffix(".exe")
            subprocess.run([shutil.which("clang") or shutil.which("cc"), "-I" + str(ROOT / "classic" / "source"), str(c), "-o", str(exe)], check=True)
            out = subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout.split()
        self.assertEqual(out, ["0", "0", "1", "0", "0", "0"])

    def fast60(self, spike=None, n=2100, **kw):
        """A game faster than 60 fps, one frame of it (900) `spike` us long. Its age per 200 frames from 1000 on, ms."""
        r = random.Random(5)
        tr = [(max(500, r.gauss(5000, 300)), max(500, r.gauss(2300, 100))) for _ in range(n)]
        if spike:
            tr[900] = (spike, tr[900][1])
        kw = {**dict(mult=2, nmid=4, native60=1, c1=6500, tick_us=0.3), **kw}
        r = rig.run(self.exe, 120, tr, **kw)
        real = {f: v for f, k, v, _ in r.shown if k == 0}
        ages = [statistics.mean(real[f] * r.vb_us / 1e3 - r.game[f][1] / 1e3 for f in range(a, a + 200) if f in real)
                for a in range(1000, n - 200, 200)]
        return r, ages, rig.metrics(r, 1000, n - 10)

    def test_the_queue_does_not_keep_a_fast_60_game_old(self) -> None:
        """120 Hz x2: the lock holds it after the submit, whatever came before: steady, generation switched on, a loading
        pause, another multiplier. (Before: 40 to 50 ms for as long as the game ran.)"""
        for vout in (0, 1):
            for phase in (3000, 7000):
                for name, kw in (("steady", {}), ("generation on", dict(fg_from=700)), ("a pause of 1.5 s", dict(spike=1500000)),
                                 ("x3 -> x2", dict(mult=3, mult_at=700)), ("x4 -> x2", dict(mult=4, mult_at=700))):
                    r, ages, m = self.fast60(vout=vout, phase_us=phase, **kw)
                    what = f"{name}, vout {vout}, phase {phase}: {['%.1f' % a for a in ages]} {r.end}"
                    self.assertLess(max(ages), 25.0, what)
                    self.assertEqual(r.end["busy"], 0, what)
                    self.assertAlmostEqual(m["fps"], 59.94, delta=0.05, msg=what)
                    self.assertAlmostEqual(m["pics"], 119.88, delta=0.1, msg=what)

    def test_a_30_fps_title_at_x4_keeps_its_hold(self) -> None:
        for vout in (0, 1):
            r, _, m = self.fast60(mult=4, native60=0, c3=6650, fps_lock=30, vout=vout)
            self.assertEqual(r.end["busy"], 0, vout)
            self.assertAlmostEqual(m["fps"], 29.97, delta=0.05, msg=vout)
            self.assertAlmostEqual(m["pics"], 119.88, delta=0.1, msg=vout)

    def test_the_hold_of_x2_ends_with_x2(self) -> None:
        """x2 at 60 -> 120, then x4: the row of early x2 pairs is over, the game is held as if it had started at x4."""
        for gpu in (3000, 9000):
            tr = [(13000, gpu)] * 1300
            kw = dict(nmid=4, native60=1, c1=6500, c3=6650, tick_us=0.3, vout=0)
            ages = []
            for how in (dict(mult=4), dict(mult=2, mult_at=500, mult_to=4)):
                r = rig.run(self.exe, 120, tr, **kw, **how)
                real = {f: v for f, k, v, _ in r.shown if k == 0}
                ages.append(statistics.mean(real[f] * r.vb_us / 1e3 - r.game[f][1] / 1e3 for f in range(900, 1290) if f in real))
            self.assertAlmostEqual(ages[0], ages[1], delta=1.0, msg=f"GPU {gpu}")

    def test_60_hz_never_waits_here(self) -> None:
        src = rig.source(ROOT)
        body = src[src.index("static uint32_t hfr_fifo_wait("):]
        self.assertLess(body.index("< 100) return 0u;"), body.index("for (;;"))


if __name__ == "__main__":
    unittest.main()
