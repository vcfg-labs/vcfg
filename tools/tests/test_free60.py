#!/usr/bin/env python3
"""FREE60 (free60.h, main.c free60_*): a 60 Hz output and a game that keeps its own rate of 31 .. 59 fps. The real code on the virtual console of
cadence_rig.py: every refresh gets a new picture, the real frames are due exactly on refreshes, a generated one fills the gaps of two.

  python test_free60.py             the checks
  python test_free60.py --table     today's pairs of 30 + 30 against it

step = rms of (screen step - content step) between two pictures, ms; lat = start of the game's frame -> on screen, ms.
"""
import pathlib
import random
import re
import subprocess
import sys
import tempfile
import os
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cadence_rig as rig   # noqa: E402
import test_cadence_table as pinned   # noqa: E402

N, FIRST = 1200, 400
# what the canvas costs: a pair, a frame that only keeps it going; the rig's game has two frames in flight and sends its GPU work early
BASE = dict(mult=2, nmid=2, c1=5700, w1=1700, keep=1300, early=1, move=.005)
SRC = rig.ROOT / "classic" / "source"


def load(own, cpu=10.0, n=N, seed=1, more=lambda k: 0.0):
    """own: frames per second the GPU could make alone."""
    r = random.Random(seed)
    return [(max(2.0, r.gauss(cpu, .3) + more(k)) * 1e3, max(2.0, r.gauss(1000 / own, .4)) * 1e3) for k in range(n)]


def play(exe, trace, hz=60, first=FIRST, **kw):
    r = rig.run(exe, hz, trace, **{**BASE, **kw})
    m, last = rig.metrics(r, first, len(trace) - 5), len(trace) - 5
    s = [x for x in r.shown if first <= x[0] < last]
    dur, on = (s[-1][2] - s[0][2]) * r.vb_us / 1e6, {f: v for f, k, v, _ in r.shown if k == 0}
    m.update(real=sum(x[1] == 0 for x in s) / dur, gen=sum(x[1] > 0 for x in s) / dur, end=r.end, run=r,
             lat=sum(on[k] * r.vb_us / 1e3 - r.game[k][0] / 1e3 for k in range(first, last)) / (last - first))
    return m


def row(name, m):
    return f"{name:24s} {m['fps']:5.1f} | {m['real']:4.1f} + {m['gen']:4.1f} | step {m['step']:5.2f} loc {m['loc']:5.2f} lat {m['lat']:5.1f} | clock {m['end']['lag']} known {m['end']['known']} on {m['end']['on']}"


class TestFree60(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.exe = rig.build()

    def play(self, *a, **kw):
        return play(self.exe, *a, **kw)

    def test_every_refresh_a_new_picture(self) -> None:
        for own, least in ((40, 33), (45, 37), (50, 39), (55, 43), (62, 48)):
            for early in (0, 1):
                t = load(own)
                a, b = self.play(t, early=early, pacefix=0), self.play(t, early=early, free60=1)      # pacefix 0: the pairs these numbers were made with (SUBMIT FIRST can bring them on the screen earlier)
                what = f"{own} fps alone, early {early}"
                self.assertGreater(b["fps"], least, what)
                self.assertGreater(b["real"] + b["gen"], 59.5, what)
                self.assertLess(b["gen"], 60.5 - b["real"], what)          # no more generated frames than there are gaps
                self.assertLess(b["step"], 1.0, what)
                self.assertLessEqual(b["maxhold"], 2, what)
                if a["gen"] > 29.5:                                        # today's pairs hold: 30 + 30
                    self.assertAlmostEqual(a["fps"], 30.0, delta=.1)
                    self.assertLess(b["lat"], a["lat"] + (9.0 if own == 40 else 1.5), what)   # 33 fps: the GPU is never idle, so a frame waits for the one before
                    self.assertGreater(b["fps"], a["fps"] + 3, what)

    def test_the_clock_of_the_game_is_found(self) -> None:
        """The picture shows the time its own frame, the one before or the one before that began."""
        for lag in (0, 1, 2):
            for own in (45, 50, 55):
                m = self.play(load(own, n=1800), first=700, free60=1, clock_lag=lag)
                self.assertEqual((m["end"]["lag"], m["end"]["known"]), (lag, 1), (lag, own))
                self.assertLess(m["step"], 1.0, (lag, own))
        still = self.play(load(45), free60=1, move=0)                      # nothing moves: nothing is learnt, and nothing is worse for it
        self.assertEqual((still["end"]["known"], still["end"]["on"]), (0, 1))

    def test_a_clock_that_is_averaged_goes_back_to_pairs(self) -> None:
        for own in (45, 55):
            m = self.play(load(own, n=1800), first=900, free60=1, clock_mean=4)
            self.assertEqual((m["end"]["known"], m["end"]["on"]), (2, 0))
            self.assertAlmostEqual(m["real"], 30.0, delta=.2)
            self.assertAlmostEqual(m["gen"], 30.0, delta=.2)
            self.assertLess(m["step"], .3)
        # the switch in play: off is 30 + 30 at once, on again asks anew, and "2" does not care for the clock
        kw = dict(first=1300, free60=1, clock_mean=4, sw_off=900, sw_on=1000)
        a, b = self.play(load(55, n=1500), **kw), self.play(load(55, n=2400), **kw, sw_to=2)
        self.assertEqual((a["end"]["on"], b["end"]["on"], b["end"]["known"]), (0, 1, 0))
        self.assertGreater(sum(1 for k in range(1020, 1200) if b["run"].game[k][0] - b["run"].game[k - 1][0] < 30000), 60)

    def test_games_that_are_no_faster_stay_as_they_are(self) -> None:
        cases = {"limiter 30": (load(120), dict(limit_us=33367)), "bound by the CPU": (load(100, cpu=26), {}), "asked VideoOut for 30": (load(55), dict(game_rate=1)),
                 "one buffer": (load(55), dict(nmid=1)), "the player's lock 30": (load(55), dict(fps_lock=30))}
        for what, (t, kw) in cases.items():
            self.assertTrue(self.play(t, **kw)["run"].shown == self.play(t, **kw, free60=1)["run"].shown, what)
        m = self.play(load(100, cpu=21, n=2400), first=1200, free60=1)      # every second beat: tried, and left
        self.assertAlmostEqual(m["real"], 30.0, delta=.3)
        self.assertLess(m["step"], 1.5)

    def test_60_fps_and_more_are_the_games_own(self) -> None:
        for own in (75, 100):
            m = self.play(load(own, cpu=8), free60=1, native60=0)
            self.assertGreater(m["real"], 59.8)
            self.assertLess(m["gen"], .3)
            self.assertLess(m["lat"], 36.0)
            self.assertGreater(m["end"]["keep"], N * 8 // 10)               # and the canvas is warm for the first gap

    def test_the_lock_of_the_player(self) -> None:
        for lock in (35, 45, 55):
            m = self.play(load(100, cpu=8), free60=1, fps_lock=lock)
            self.assertAlmostEqual(m["real"], lock, delta=.3)
            self.assertAlmostEqual(m["gen"], 60 - lock, delta=.3)
            self.assertLess(m["step"], 1.0, lock)

    def test_swings_and_spikes(self) -> None:
        import math
        for lo, hi, per in ((45, 65, 2.0), (40, 60, 10.0)):
            r, t, tr = random.Random(2), 0.0, []
            for _ in range(2000):
                g = 1000 / ((lo + hi) / 2 + (hi - lo) / 2 * math.sin(2 * math.pi * t / per)); t += g * 1.2e-3
                tr.append((r.gauss(10, .3) * 1e3, r.gauss(g, .4) * 1e3))
            m = self.play(tr, free60=1)
            self.assertGreater(m["fps"], 38, (lo, hi)); self.assertGreater(m["real"] + m["gen"], 58.5); self.assertLess(m["step"], 3.0, (lo, hi))
        t = load(50, more=lambda k: 30.0 if k % 60 == 30 else 0.0)
        a, b = self.play(t), self.play(t, free60=1)
        self.assertLess(b["step"], a["step"]); self.assertGreater(b["fps"], a["fps"])
        self.assertLess(b["lat"], a["lat"] + 25)                            # a spike every second is covered half, nothing piles up

    def test_a_gap_is_a_new_start(self) -> None:
        """A pause, a loading, the menu of the console: the game makes no frame, and the first ones behind it are heavy."""
        g = 700
        for lag in (0, 1, 2):
            for gap in (.15, .3, 1, 10, 300):
                t, what = load(50, n=1400), f"clock n - {lag}, {gap} s"
                t[g], t[g + 1], t[g + 2] = (gap * 1e6, t[g][1]), (60e3, 25e3), (60e3, 25e3)
                r = self.play(t, first=1000, free60=1, clock_lag=lag)["run"]
                off = [k - g for k in range(g + 1, len(t)) if not r.free[k][0]]
                self.assertTrue(24 <= len(off) <= 40 if gap > .25 else not off, what)   # the 24 frames of any start, from the first light one on
                self.assertLessEqual(max([0] + off), 40, what)
                self.assertLess(max(x[1] for x in r.free[g:]), max(x[1] for x in r.free[g - 100:g]) + 2 * r.vb_us, what)   # nothing measured across it
                m = rig.metrics(r, g + 60, len(t) - 5)
                self.assertGreater(m["fps"], 38, what)
                self.assertGreater(m["pics"], 59.5, what)
                self.assertLess(m["step"], 1.0, what)
        t = load(36, n=5000) + load(50, n=500)                              # tried in vain in a heavy scene: that counts no more either
        t[5000] = (1e6, t[5000][1])
        self.assertEqual(min(x[0] for x in self.play(t, free60=1)["run"].free[5040:]), 1)

    def test_a_hitch_costs_nothing(self) -> None:
        """100 to 249 ms from frame to frame, the flip queue runs empty: the mode stays, and the frames behind it are shown as soon as the ones before."""
        for lag in (0, 1, 2):
            for ms in (100, 150, 200, 232):
                for every in (0, 190):                                      # one alone, one every 5 s
                    t, what = load(50, n=2400), f"clock n - {lag}, {ms} ms, every {every} frames"
                    for k in range(700, 2300 if every else 701, every or 1):
                        t[k] = ((ms - 6) * 1e3, t[k][1])                    # the hook and its pacer: 6 ms and up to a refresh more
                    r = self.play(t, free60=1, clock_lag=lag)["run"]
                    gap = max(b[1] - a[1] for a, b in zip(r.game[600:], r.game[601:]))
                    self.assertTrue(ms * 1e3 <= gap <= 250000, (what, gap))
                    self.assertTrue(all(x[0] for x in r.free[700:]), what)
                    self.assertLess(max(x[1] for x in r.free[700:]), r.free[699][1] + 6000, what)
                if ms < 232:                                                # and VideoOut says nothing just then: a new latency, not one across the hitch
                    r = self.play(t[:701] + load(50, n=900), free60=1, clock_lag=lag, mute_at=700)["run"]
                    self.assertTrue(all(x[0] for x in r.free[700:]), what)
                    self.assertLess(max(x[1] for x in r.free[700:]), r.free[699][1] + 3 * r.vb_us, what)

    def test_films_and_loadings_cost_no_minutes(self) -> None:
        def without(parts):                                                 # seconds of play that are not on the free way
            t, light = [], []
            for sec, cpu, own, is_play in parts:
                n = int(sec * 1000 / max(cpu, 1000 / own + 3, 16.7))
                t, light = t + load(own, cpu, n, len(t) + 1), light + [is_play] * n
            r = self.play(t, free60=1, clock_lag=1)["run"]
            return sum((r.game[k + 1][1] - r.game[k][1]) / 1e6 for k in range(len(t) - 1) if light[k] and not r.free[k][0])

        game, film, loading, heavy = (8, 10, 50, 1), (20, 33.3, 200, 0), (4, 48, 200, 0), (150, 10, 36, 0)
        self.assertLess(without([game] + [film, game] * 3), 1.5 * 4)
        self.assertLess(without([game] + [loading, game] * 5), 1.5 * 6)
        self.assertLess(without([game, heavy, (60, 10, 50, 1)]), 45)         # tried in vain there: again every 40 s, no longer
        for lag in (0, 1, 2):                                               # cuts and flashes say nothing about the clock
            for own in (45, 50, 55):
                r = self.play(load(own, n=3600), first=3100, free60=1, clock_lag=lag, film_at=600, film_to=3000)
                self.assertEqual((r["end"]["known"], r["end"]["lag"], min(x[0] for x in r["run"].free[600:])), (1, lag, 1), (lag, own))
                self.assertLess(r["step"], 1.0)
        for gaps, on in ((1, 1), (3, 0)):                                   # one averaged clock may be a film's: asked again behind a gap. Twice is the engine
            t = load(50, n=500 + 400 * gaps)
            for k in range(400, 400 * gaps + 1, 400):
                t[k] = (1e6, t[k][1])
            r = self.play(t, free60=1, clock_mean=4)["run"]
            self.assertEqual(max(x[0] for x in r.free[400 * gaps + 1:]), on, gaps)

    def test_only_frames_that_are_shown_are_counted(self) -> None:
        """The menu's number and the game's view of the queue: no generated frame while the governor makes none, none that was refused."""
        for own in (45, 58):
            m = self.play(load(own), first=750, free60=1, off_from=700)
            self.assertEqual((m["gen"], m["end"]["gen10"], m["end"]["on"]), (0, 0, 1))
            self.assertGreater(m["real"], own - 1)                           # and nothing holds the game
        for drop in (0, 50, 7):
            m = self.play(load(250, cpu=5), vout=1, early=0, fps_lock=45, free60=1, drop=drop)
            self.assertEqual((m["end"]["on"], m["end"]["pend_bad"]), (1, 0), drop)
            self.assertAlmostEqual(m["end"]["gen10"] / 10, m["gen"], delta=1)
            self.assertEqual(self.play(load(45), free60=1, drop=drop)["end"]["pend_bad"], 0, drop)

    def test_the_other_flip_path(self) -> None:
        """VideoOut's own flips: the hook waits there until the generated frame is finished, so a light game under a lock."""
        m = self.play(load(250, cpu=5), vout=1, early=0, free60=1, fps_lock=45)
        self.assertEqual(m["end"]["on"], 1)
        self.assertAlmostEqual(m["real"], 45.0, delta=.3)
        self.assertGreater(m["real"] + m["gen"], 59.0)
        self.assertLess(m["step"], 1.5)

    def test_off_and_at_120_hz_nothing_changes(self) -> None:
        with mock.patch.dict(os.environ, RIG_MON="poll"):   # the flag brings the monitor's poll with it (cc_read_cuts): the same monitor on both sides
            poll = rig.build()
        for name, hz, one, kw in pinned.SCENES:                             # off: test_cadence_table has the table
            if hz >= 100:
                tr = [one] * 300
                self.assertTrue(rig.run(poll, hz, tr, **kw).shown == rig.run(self.exe, hz, tr, **kw, free60=1).shown, name)

        for hz in (100, 120):
            for mult in (2, 3):
                a, b = (play(exe, load(45), hz=hz, mult=mult, nmid=3, c2=8500, free60=on)["run"].shown for exe, on in ((poll, 0), (self.exe, 1)))
                self.assertTrue(a == b, (hz, mult))

    def test_switched_off_in_play(self) -> None:
        r = self.play(load(55, n=1000), free60=1, sw_off=700)["run"]
        on = [v for f, k, v, _ in r.shown if k == 0 and f > 740]
        self.assertTrue(all(b - a == 2 for a, b in zip(on, on[1:])))
        near = [x[2] for x in r.shown if 690 < x[0] < 740]
        self.assertLessEqual(max(b - a for a, b in zip(near, near[1:])), 2)

    def test_the_start_is_moved_only_where_asked(self) -> None:
        m = self.play(load(45), free60=2)
        self.assertGreater(m["step"], 3.0)                                  # what the beat is for
        self.assertGreater(m["real"] + m["gen"], 59.0)

    def test_the_games_view_of_the_queue(self) -> None:
        """two_buffer_test.h: of the waiting flips the game is shown its own, however the generated ones lie between them."""
        m = rig._read(SRC / "main.c")
        sent = re.search(r"\n    (__atomic_store_n\(&g_f60_kinds, g_f60_kinds << 1 \| 2u, [^;]*;)", m)[1]
        noted = re.search(r"\n    (__atomic_store_n\(&g_f60_kinds, g_f60_kinds << 1, [^;]*;)", m)[1]
        code = """#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
static volatile uint32_t cv_fill60, g_f60_kinds;
""" + rig.func(m, "static int32_t free60_pending(int32_t p, int gen_shown)    //") + """
int main(void)
{
    int q[64], n = 0, bad = free60_pending(3, 1) != -1; srand(7);   /* q: 1 = generated, oldest first */
    cv_fill60 = 1u;
    for (int k = 0; k < 5000; k++) {
        int gen = rand() % 3 == 0, shown = 0;
        """ + noted + """ if (gen) { """ + sent + """ q[n++] = 1; } q[n++] = 0;
        while (n > rand() % 6) { shown = q[0]; for (int i = 1; i < n; i++) q[i - 1] = q[i]; n--; }
        int real = 0; for (int i = 0; i < n; i++) real += !q[i];
        bad += free60_pending(n, shown) != (shown && real ? real - 1 : real);
    }
    printf("%d", bad);
    return bad != 0;
}
"""
        with tempfile.TemporaryDirectory() as td:
            c, exe = pathlib.Path(td) / "q.c", pathlib.Path(td) / "q.exe"
            c.write_text(code)
            subprocess.run(["clang", "-O1", "-Wall", "-Werror", "-D_CRT_SECURE_NO_WARNINGS", str(c), "-o", str(exe)], check=True)
            self.assertEqual(subprocess.run([str(exe)], capture_output=True, text=True).stdout, "0")

    def test_source(self) -> None:
        m, h = rig._read(SRC / "main.c"), rig._read(SRC / "free60.h")
        self.assertTrue(all(ord(c) < 128 for c in h))
        self.assertEqual(len(re.findall(r"fr = free60_frame\(", m)), 2)     # both hooks
        self.assertEqual(len(re.findall(r"if \(fr >= 0 && cv_built\) free60_pace\(fifo_wait_us\);", m)), 2)
        self.assertEqual(len(re.findall(r"if \(fr >= 0 && cv_built\) free60_sent\(second_flip\);", m)), 2)
        hook = m[m.index("static int32_t flip_inner_ex("):]                 # the other wait for the queue stays out: it would come behind the plan
        self.assertRegex(hook[:hook.index("int shq_on = shq_step(")], r"\n +if \(fr >= 0\) shq_ok = 0;")
        self.assertEqual(len(re.findall(r"if \(fr > 0 && cv_built && second_flip(?: && vr1 == 0)?\) free60_shown\(\);", m)), 2)   # what was refused is none
        self.assertEqual(len(re.findall(r"^    free60_start\((?:g_flips|vf)\);", m, re.M)), 2)


def table(exe) -> str:
    out = []
    for own in (32, 36, 40, 45, 50, 55, 62):
        for lag in (0, 1):
            t = load(own, n=1800)
            out += [row(f"{own} alone, clock {lag}, today", play(exe, t, clock_lag=lag)), row(f"{own} alone, clock {lag}, free", play(exe, t, clock_lag=lag, free60=1))]
    return "\n".join(out)


if __name__ == "__main__":
    if "--table" in sys.argv:
        print(table(rig.build()))
    else:
        unittest.main()
