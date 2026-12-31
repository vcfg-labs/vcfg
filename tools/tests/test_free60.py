#!/usr/bin/env python3
"""FREE60 (free60.h, main.c free60_*): a 60 Hz output and a game that keeps its own rate of 31 .. 59 fps. The real code on the virtual console of
cadence_rig.py: every refresh gets a new picture, the real frames are due exactly on refreshes, a generated one fills the gaps of two.

  python test_free60.py             the checks
  python test_free60.py --table     today's pairs of 30 + 30 against it

step = rms of (screen step - content step) between two pictures, ms; lat = start of the game's frame -> on screen, ms.
"""
import math
import pathlib
import random
import re
import subprocess
import sys
import tempfile
import unittest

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
        cls.exe, cls.say = rig.build(), rig.build(say=True)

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
        for name, hz, one, kw in pinned.SCENES:                             # off: test_cadence_table has the table
            if hz >= 100:
                tr = [one] * 300
                self.assertTrue(rig.run(self.exe, hz, tr, **kw).shown == rig.run(self.exe, hz, tr, **kw, free60=1).shown, name)

        for hz in (100, 120):
            for mult in (2, 3):
                a, b = (play(self.exe, load(45), hz=hz, mult=mult, nmid=3, c2=8500, free60=on)["run"].shown for on in (0, 1))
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

    # ---- when it starts ----
    def held(self, more=(), n=2400, cpu=8, own=60, **kw):
        """A game with three buffers and one frame at a time, behind a queue that hitches have left full: the display holds it, and no hold of ours."""
        t = load(own, cpu=cpu, n=n)
        for k, ms in more:
            t[k] = (ms * 1e3, t[k][1])
        return rig.run(self.exe, 60, t, **{**BASE, "free60": 1, "clock_lag": 1, "inflight": 1, "deep_at": 15, "deep": 50, "move": 0, **kw})

    @staticmethod
    def turns(r):
        """(second it begins, seconds it lasts) of every time on the free way."""
        at = [g[1] / 1e6 for g in r.game]
        on = [k for k in range(1, len(at)) if r.free[k][0] and not r.free[k - 1][0]]
        off = [k for k in range(1, len(at)) if r.free[k - 1][0] and not r.free[k][0]] + [len(at) - 1]
        return [(at[a], at[b] - at[a]) for a, b in zip(on, off)]

    @staticmethod
    def rate(r, s0, s1):
        k = [g[1] / 1e6 for g in r.game if s0 <= g[1] / 1e6 < s1]
        return (len(k) - 1) / (k[-1] - k[0])

    def test_a_game_held_by_its_buffers_goes_free(self) -> None:
        for cpu, own in ((8, 60), (5, 50)):
            r = self.held(cpu=cpu, own=own)
            k = next(k for k in range(100, 2400) if r.game[k][1] > 4e6)      # today's pairs hold nothing back: every bit of the wait looks like the game's own
            self.assertTrue(all(x[0] > 32000 and x[1] < 1000 for x in r.held[60:k]), (cpu, own))
            on = self.turns(r)
            self.assertEqual(len(on), 1, on)
            self.assertLess(on[0][0], 6.0)
            self.assertGreater(self.rate(r, 20, 60), 33.0)
        r = self.held(more=((1200, 1000),))                                  # a pause of a second in it
        on = self.turns(r)
        self.assertEqual(len(on), 2, on)
        self.assertLess(on[1][0] - sum(on[0]), 7.0)
        self.assertGreater(self.rate(r, on[1][0] + 10, on[1][0] + 25), 33.0)

    def test_the_queue_of_the_pairs_does_not_decide(self) -> None:
        """The free way takes over a full queue, and a light game makes 30 behind it. It is judged when that is gone."""
        r = self.held(cpu=2, own=250, nbuf=2)                                # base: on, 2 s, off, 20 s, on, 2 s ..
        on = self.turns(r)
        self.assertEqual(len(on), 1, on)
        self.assertGreater(self.rate(r, 25, 40), 40.0)
        r = self.held(cpu=8, own=90)                                         # 45 fps of its own: there within 8 s, and it stays free
        on = self.turns(r)
        self.assertEqual(len(on), 1, on)
        self.assertGreater(self.rate(r, 8, 10), 43.0)
        self.assertGreater(self.rate(r, 20, 50), 44.0)

    def test_a_limiter_is_tried_a_few_times_only(self) -> None:
        """30 fps by a timer of 33.3 ms: the display takes 33.37, so after a while the pairs hold the game and hide the limiter."""
        for us in (33333, 33300):
            for infl in (1, 2):
                n = 20000                                                    # 11 minutes
                t = load(100, cpu=8, n=n)
                a = play(self.exe, t, first=100, limit_us=us, inflight=infl, free60=1)
                on = self.turns(a["run"])
                self.assertLessEqual(len(on), 5, on)
                self.assertLess(sum(on[-1]), 180, on)                        # and none after three minutes
                self.assertLess(max(x[1] for x in on), 6.0)
                self.assertLessEqual(a["maxhold"], 2)                        # a try doubles one picture at most
                self.assertAlmostEqual(a["real"], 30.0, delta=.1)
                self.assertAlmostEqual(a["gen"], 30.0, delta=.1)
        t = load(100, cpu=8, n=n)
        for k in range(1800, n, 1800):                                       # a loading every minute: one try more in 8 minutes
            t[k] = (1e6, t[k][1])
        on = self.turns(play(self.exe, t, first=100, limit_us=33333, free60=1)["run"])
        self.assertLessEqual(len([x for x in on if x[0] > 240]), 2, on)
        self.assertLessEqual(len(on), 7, on)

    def test_a_scene_at_the_limit_does_not_go_to_and_fro(self) -> None:
        """31 .. 38 fps in a slow swing: as even as in the pairs, so it stays free. Around 30 .. 35 it leaves, and waits longer every time."""
        def swing(lo, hi, per, n=7000):
            r, s, t = random.Random(3), 0.0, []
            for _ in range(n):
                g = 1000 / ((lo + hi) / 2 + (hi - lo) / 2 * math.sin(2 * math.pi * s / per)); s += (g + 5) / 1e3
                t.append((r.gauss(10, .3) * 1e3, r.gauss(g, .4) * 1e3))
            return t
        t = swing(37, 45, 40)
        a, b = self.play(t), self.play(t, free60=1, clock_lag=1)
        self.assertEqual(len(self.turns(b["run"])), 1)
        self.assertGreater(b["real"], 34.0)
        self.assertGreater(b["real"] + b["gen"], a["real"] + a["gen"])       # and no picture more is shown twice
        self.assertLess(b["step"], a["step"])
        on = self.turns(self.play(swing(36, 42, 20), free60=1, clock_lag=1)["run"])
        self.assertLessEqual(len(on), 6, on)                                 # 4 minutes. base: 13

    def test_the_start_by_the_figures_of_the_console(self) -> None:
        """free60.h alone, fed with what the logs of 2026-12-28 say, a frame at a time."""
        code = """#include <stdio.h>
#include "free60.h"
static Free60 f; static uint64_t now = 1000000;
static int go(int n, uint32_t dt, uint32_t held, uint32_t gpu, uint32_t wait, uint32_t queued)   /* frames until it changes, n: it does not */
{
    int was = f.on;
    for (int i = 0; i < n; i++) {
        now += dt;
        F60Own in = { dt, held, gpu, wait, queued, 16683, 0 };
        f60_regime(&f, now, &in);
        if (f.on != was) return i;
    }
    return n;
}
#define NEW(...) (f = (Free60){ .lag = 1u }, now += 1000000, f60_regime(&f, now, &(F60Own){ 33367, 0, 0, 0, 0, 16683, 0 }), go(__VA_ARGS__))
int main(void)
{
    const char *said = "";
    /* CUSA13801 m6, held by the canvas's wait: 33.4 - 13.9 = 19.5 ms of its own */
    printf("%d ", NEW(3000, 33367, 0, 32100, 13900, 3)); printf("%u ", f.tried_us / 1000u);
    /* the same without a wait of the canvas: nobody sees the game's time, 4 s */
    printf("%d ", NEW(3000, 33367, 0, 18200, 0, 3)); printf("%d ", f.blind);
    /* z1 21:09:19, a game that is slower than its pairs; a game of 33.4 ms with a short queue; both stay */
    printf("%d ", NEW(3000, 34300, 700, 33100, 0, 3)); printf("%d ", NEW(3000, 33367, 0, 15000, 0, 2));
    /* z1 21:09:44: 24.2 ms and 8.8 of ours. Free it makes 33.4 with nothing of ours: that is the queue. No verdict after 60 frames */
    printf("%d ", NEW(3000, 33367, 8800, 22500, 0, 3)); printf("%d ", go(200, 33367, 0, 0, 0, 3) > 120);
    /* a limiter, an hour: 3 tries. With a loading every 3 minutes: one more in 8 minutes. 0, 1: our hold hides it; 2, 3: nothing holds the game, and the queue is full */
    for (int kind = 0; kind < 4; kind++) {
        int tries = 0;
        const uint32_t held = kind < 2 ? 25000u : 0u, queued = kind < 2 ? 2u : 3u;
        NEW(1, 33367, held, 5700, 0, queued);
        for (int s = 0; s < 3600; s++) for (int i = 0; i < 30; i++) {
            const int was = f.on;
            uint32_t dt = kind % 2 && !i && s % 180 == 179 ? 900000u : 33333u;
            now += dt;
            F60Own in = { dt, f.on ? 0u : held, 5700, 0, queued, 16683, 0 };
            f60_regime(&f, now, &in);
            tries += f.on && !was;
            if (f.on && i == 15) f.fresh = 0;          /* f60_need: the queue is gone */
        }
        printf("%d ", tries);
        if (kind == 2) said = f60_said(&f);
    }
    printf("%s", said);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as td:
            c, exe = pathlib.Path(td) / "s.c", pathlib.Path(td) / "s.exe"
            c.write_text(code)
            subprocess.run(["clang", "-O1", "-Wall", "-Werror", "-Wno-unused-function", "-D_CRT_SECURE_NO_WARNINGS", "-I" + str(SRC), str(c), "-o", str(exe)], check=True)
            out = subprocess.run([str(exe)], capture_output=True, text=True).stdout.split(" ", 12)
        n = [int(x) for x in out[:12]]
        self.assertLess(n[0], 90, out); self.assertEqual(n[1], 19, out)      # room as soon as the average knows the wait
        self.assertLess(n[2], 130, out); self.assertEqual(n[3], 1, out)
        self.assertEqual(n[4:6], [3000, 3000], out)
        self.assertLess(n[6], 30, out); self.assertEqual(n[7], 1, out)
        self.assertEqual((n[8], n[10]), (3, 3), out)
        self.assertLessEqual(max(n[9], n[11]), 3 + 60 // 8, out)
        self.assertIn("no more tries", out[12])

    # ---- a game that makes 60 by itself loses nothing ----
    def screen(self, r, s0, s1):
        """Frames a second on the screen between two seconds of the run: the game's, generated ones, refreshes without a new picture."""
        at = [(x[2] * r.vb_us / 1e6, x) for x in r.shown]
        v = [x for a, x in at if at[0][0] + s0 <= a < at[0][0] + s1]
        d = (v[-1][2] - v[0][2]) * r.vb_us / 1e6
        return sum(x[1] == 0 for x in v) / d, sum(x[1] > 0 for x in v) / d, sum(b[2] - a[2] - 1 for a, b in zip(v, v[1:])) / d

    def sixty(self, cpu, gpu, n=1300, **kw):
        t = kw.pop("trace", None) or load(1000 / gpu, cpu=cpu, n=n)
        return rig.run(self.exe, 60, t, **{**BASE, "c1": 3000, "w1": 900, "keep": 1000, "move": 0, "free60": 1, "clock_lag": 1, **kw})

    def test_a_light_game_of_60_keeps_its_60(self) -> None:
        """CUSA02532: two buffers, 2 ms of GPU work, the next frame waits for the last one. It made 43 for as long as a generated frame lay in the queue."""
        for cpu, gpu in ((16.4, 3), (3, 1.7), (3, 11), (3, 13.5)):
            for nbuf in (2, 3, 4):
                for infl in (1, 2) if gpu < 5 and cpu < 5 else (2,):
                    what, r = (cpu, gpu, nbuf, infl), self.sixty(cpu, gpu, nbuf=nbuf, inflight=infl)
                    real, gen, rep = self.screen(r, 1.9, 2.9)                # the pairs of the start end after 0.8 s
                    self.assertGreater(real, 57.5, what)
                    real, gen, rep = self.screen(r, 4, 20)
                    self.assertGreater(real, 59.5, what); self.assertLess(gen, .3, what); self.assertLess(rep, .3, what)

    def test_nothing_brings_the_loop_back(self) -> None:
        for infl in (1, 2):
            kw = dict(nbuf=2, inflight=infl)
            for what, more in (("the governor's window", dict(off_from=500, off_to=548)), ("off for 5 s, then a probe", dict(off_from=500, off_to=800)), ("refused flips", dict(drop=60))):
                r = self.sixty(3, 1.7, **kw, **more)
                self.assertGreater(min(self.screen(r, x, x + 1)[0] for x in range(3, 19)), 58.0, (what, infl))
            t = load(600, cpu=3, n=1300); t[600] = (300e3, t[600][1])        # a gap: pairs for 24 frames, as at any start, then 60
            r = self.sixty(3, 1.7, trace=t, **kw)
            k = next(x[2] for x in r.shown if x[0] == 601) - r.shown[0][2]
            self.assertGreater(self.screen(r, k * r.vb_us / 1e6 + 1.0, k * r.vb_us / 1e6 + 6)[0], 58.5)

    def test_an_uneven_game_of_60_keeps_its_60(self) -> None:
        r = random.Random(3)
        uneven = lambda cpu, sd, ms=0, every=1 << 30: [(max(1.0, ms if k % every == every - 1 else r.gauss(cpu, sd)) * 1e3, max(1.0, r.gauss(3, .3)) * 1e3) for k in range(1500)]
        for what, t, least in (("15.5 +- 1", uneven(15.5, 1), 59.5), ("10 +- 2", uneven(10, 2), 59.0), ("14 +- 2", uneven(14, 2), 58.0), ("3, and 25 every 2 s", uneven(3, .3, 25, 120), 59.0), ("14, and 30 every second", uneven(14, .3, 30, 60), 58.0)):
            for nbuf in (2, 3):
                self.assertGreater(self.screen(self.sixty(0, 1, trace=t, nbuf=nbuf), 4, 22)[0], least, (what, nbuf))

    def test_the_beat_costs_no_frames(self) -> None:
        """A CPU part of about a refresh: 32.5 of 55 with a beat that waits for the next refresh at once."""
        for cpu, own, least in ((18, 125, 44), (17.5, 55, 40.5), (16, 55, 44), (20, 125, 38)):
            m = self.play(load(own, cpu=cpu, n=1800), free60=1, clock_lag=1)
            self.assertGreater(m["real"], least, cpu); self.assertGreater(m["real"] + m["gen"], 59.3, cpu); self.assertLess(m["step"], 3.0, cpu)

    # ---- Force FG at 60 Hz ----
    def force(self, t, **kw):
        return rig.run(self.say, 60, t, **{**BASE, "force_fg": 1, "clock_lag": 1, **kw})

    @staticmethod
    def words(r):
        return [x[9:] for _, x in r.said if x.startswith("FORCEFG: ")]

    def test_force_fg_fills_what_the_game_misses(self) -> None:
        for own, real in ((55, 43), (45, 37)):
            r = self.force(load(own, n=1300))
            a = self.screen(r, 6, 20)
            self.assertGreater(a[0], real, own); self.assertGreater(a[0] + a[1], 59.3, own)
            self.assertEqual(len(self.words(r)), 2, self.words(r))           # the look, and what it found
            self.assertRegex(self.words(r)[1], rf"^the game makes ({own}|{own - 1})\.\d fps by itself: FG on")
        r = self.force(load(32, n=900))                                      # no room: the pairs of today, tried once
        self.assertLessEqual(len(self.turns(r)), 2)
        r = self.force(load(100, cpu=8, n=6000), limit_us=33333)             # a limiter: a try about once a minute, who could tell else that a film is over
        a = self.screen(r, 5, 100)
        self.assertLessEqual(len([x for x in self.turns(r) if x[0] < 120]), 4)
        self.assertAlmostEqual(a[0], 30, delta=.2); self.assertAlmostEqual(a[1], 30, delta=.2)

    def test_force_fg_leaves_a_true_60_alone(self) -> None:
        for cpu, gpu, nbuf in ((3, 3, 2), (3, 13.5, 2), (15.5, 3, 3), (3, 15, 3)):
            r = self.force(load(1000 / gpu, cpu=cpu, n=2400), nbuf=nbuf)
            real, gen, rep = self.screen(r, 1.5, 38)
            self.assertGreater(real, 59.7, (cpu, gpu)); self.assertEqual(gen, 0, (cpu, gpu)); self.assertLess(rep, .1)
            self.assertEqual(len(self.words(r)), 1, self.words(r))           # one look, and no coming and going
        t = load(300, cpu=3, n=600) + load(50, n=700) + load(300, cpu=3, n=700)   # a menu, play, the menu
        r = self.force(t)
        at = lambda k: (next(x[2] for x in r.shown if x[0] >= k) - r.shown[0][2]) * r.vb_us / 1e6
        self.assertEqual(self.screen(r, 2, at(590))[1], 0)
        a = self.screen(r, at(600) + 5, at(1290))
        self.assertGreater(a[0], 38.5); self.assertGreater(a[0] + a[1], 59.0)
        self.assertGreater(self.screen(r, at(1300) + 4, at(1990))[0], 59.5)
        self.assertRegex(" | ".join(self.words(r)), r"^a look[^|]*\| the game makes (49|50)\.\d fps by itself now: FG on[^|]*\| the game makes 60 by itself: it is left alone[^|]*$")

    def until_60(self, r, k0):
        """Seconds from frame k0 of the game until 60 of its frames are shown in a second."""
        at = {x[0]: x[2] * r.vb_us / 1e6 for x in r.shown if x[1] == 0}
        ks = [k for k in sorted(at) if k >= k0]
        return next((at[k] - at[ks[0]] for i, k in enumerate(ks[:-60]) if at[ks[i + 60]] - at[k] < 1.05), 1e9)

    def test_force_fg_lets_go_behind_a_film(self) -> None:
        """The pairs hold a game at 30 that could make 60 since its film, its menu, its loading is over: for 2 minutes, or to the end, before."""
        light = lambda n: load(300, cpu=3, n=n)
        for us, most in ((33366, 4), (33333, 62), (33300, 62)):              # the limiter is seen through the pairs, or hidden behind them
            for film in (0, 8, 40, 150):
                a, b = (600, 600 + 30 * film) if film else (0, 900)          # 0: the game begins with 30 s of it
                for nbuf in (2, 3) if film == 40 else (3,):
                    r = self.force(light(b + 60 * 75), limit_us=us, limit_from=a, limit_to=b, nbuf=nbuf)
                    self.assertLess(self.until_60(r, b), most, (us, film, nbuf))
                    end = (r.shown[-1][2] - r.shown[0][2]) * r.vb_us / 1e6
                    self.assertGreater(self.screen(r, end - 8, end)[0], 59.5, (us, film, nbuf))
        r = self.force(light(600 + 1230 + 60 * 75), limit_us=33333, limit_from=600, limit_to=1830, load=1, fast_at=1000, fast_to=1830)   # a loading at its end
        self.assertLess(self.until_60(r, 1830), 4)

    def test_what_the_tries_cost_a_game_of_30(self) -> None:
        for kw in (dict(limit_us=33333), dict(limit_us=33300), dict(limit_us=33333, nbuf=2), dict(limit_us=33333, inflight=1), dict(limit_us=33366)):
            r = self.force(load(100, cpu=8, n=18000), **kw)                  # 10 minutes
            self.assertLessEqual(len(self.turns(r)), 17, kw)
            self.assertEqual(len(self.words(r)), 2, self.words(r))           # no look at the game alone: that costs 45 pictures
            v = [x for x in r.shown if (x[2] - r.shown[0][2]) * r.vb_us > 5e6]
            h = [b[2] - a[2] for a, b in zip(v, v[1:])]
            self.assertLessEqual(max(h), 2, kw); self.assertLess(sum(h) - len(h), 30, kw)   # refreshes without a new picture, of 35700
        r = self.force(load(100, cpu=33, n=6000))                            # slow by itself, and seen to be: not one try
        self.assertEqual(self.turns(r), [])

    def test_force_fg_with_an_averaged_clock_and_a_scene_of_60(self) -> None:
        r = self.force(load(50, n=5400) + load(300, cpu=3, n=2400), clock_mean=4)
        self.assertEqual(len(self.turns(r)), 2, self.turns(r))
        self.assertLess(self.until_60(r, 5400), 8)
        self.assertEqual(self.words(r)[-1][:6], "a look", self.words(r))     # and it is left alone from there on
        r = self.force(load(57, n=12000), clock_mean=4)                      # one that does not get there: 1 s in 2 minutes
        self.assertLessEqual(sum(w.startswith("a look") for w in self.words(r)), 4, self.words(r))
        self.assertGreater(self.screen(r, 80, 380)[1], 29.0)

    def test_force_fg_with_a_game_that_swings(self) -> None:
        def swing(slow, a, b):
            t = []
            for i in range(int(200 / (a + b))):
                t += load(slow, n=int(slow * a), seed=i) + load(300, cpu=3, n=int(60 * b), seed=i)
            return t
        for a, b in ((5, 5), (2, 2), (8, 4)):
            r = self.force(swing(48, a, b))
            s = self.screen(r, 30, 190)
            self.assertLess(s[2], 1.6, (a, b)); self.assertGreater(s[1], 8, (a, b))   # 5.9 refreshes a second without a new picture, and 0.1 generated
            self.assertLessEqual(len(self.words(r)), 6, self.words(r))       # and it does not come and go
        r = self.force(swing(50, 2, 28))                                     # a dip now and then is no reason
        self.assertLessEqual(len(self.turns(r)), 1, self.turns(r))           # the one of the start, the look falls on a dip

    def test_force_fg_where_the_free_way_cannot_run(self) -> None:
        """As before it: 30 + 30. (Byte by byte against the tree before: same.py of the report.)"""
        for what, kw in (("one buffer", dict(nmid=1)), ("asked for 30", dict(game_rate=1)), ("a canvas without a history", dict(cv_lite=2)), ("a Pro", dict(neo=1)), ("VideoOut", dict(vout=1, early=0)), ("a lock of 30", dict(fps_lock=30))):
            t = load(250, cpu=5, n=900) if "vout" in kw else load(100, cpu=8, n=900)
            r = self.force(t, **kw)
            a = self.screen(r, 2, 25)
            self.assertAlmostEqual(a[0], 30, delta=.2, msg=what); self.assertAlmostEqual(a[1], 30, delta=.2, msg=what)
            self.assertEqual((self.words(r), self.turns(r)), ([], []), what)

    def test_force_fg_with_a_lock_a_clock_and_the_menu_row(self) -> None:
        a = self.screen(self.force(load(100, cpu=8, n=900), fps_lock=40), 3, 20)   # the player's lock is the rate he wants, there is no 60 to look for
        self.assertAlmostEqual(a[0], 40, delta=.3); self.assertAlmostEqual(a[1], 20, delta=.3)
        r = self.force(load(55, n=6000), clock_mean=4)
        self.assertEqual(len(self.turns(r)), 2, self.turns(r))               # an averaged clock: asked again after a minute, then the pairs to the end
        a = self.screen(r, 90, 150)
        self.assertAlmostEqual(a[0], 30, delta=.2); self.assertAlmostEqual(a[1], 30, delta=.2)
        for own, on in ((50, (39, 59.3)), (300, (59.5, 59.5))):              # switched on and off in the menu
            r = rig.run(self.say, 60, load(own, cpu=3, n=2600), **{**BASE, "clock_lag": 1, "ff_on": 300, "ff_off": 1400})
            at = lambda k: (next(x[2] for x in r.shown if x[0] >= k) - r.shown[0][2]) * r.vb_us / 1e6
            a, b, c = self.screen(r, 2, at(300)), self.screen(r, at(300) + 6, at(1390)), self.screen(r, at(1400) + 2, at(1400) + 20)
            self.assertAlmostEqual(a[0], 30, delta=.4); self.assertAlmostEqual(c[0], 30, delta=.4)
            self.assertGreater(b[0], on[0], own); self.assertGreater(b[0] + b[1], on[1], own)
        a = self.screen(self.force(load(50, n=1300), drop=60), 6, 20)        # refused flips
        self.assertGreater(a[0], 38.0); self.assertGreater(a[0] + a[1], 57.5)

    # ---- FROM60: the same without Force FG, for a game that was taken for a native 60 (from60.h; its rules window by window: test_from60.py) ----
    def from60(self, t, **kw):
        return rig.run(self.say, 60, t, **{**BASE, "from60": 1, "clock_lag": 1, **kw})

    @staticmethod
    def words60(r):
        return [x[8:] for _, x in r.said if x.startswith("FROM60: ")]

    def test_from60_a_game_nobody_asked_for(self) -> None:
        for own, real in ((51, 43.5), (45, 37), (40, 33)):                   # its own frames, and the gaps filled
            r = self.from60(load(own, n=1200))
            a = self.screen(r, 6, 20)
            self.assertGreater(a[0], real, own); self.assertGreater(a[0] + a[1], 59.3, own)
            self.assertEqual(len(self.words60(r)), 2, self.words60(r))
        for cpu, gpu, nbuf in ((3, 1.7, 2), (3, 13.5, 2), (15.5, 3, 3), (3, 15, 3), (3, 1000 / 57, 3), (3, 1000 / 54, 3), (18.4, 8, 3)):   # a true 60 is left alone, and one that is near it: it would lose more than it gains
            r = self.from60(load(1000 / gpu, cpu=cpu, n=1500), nbuf=nbuf)
            real, gen, rep = self.screen(r, 1.5, 22)
            alone = 1000 / max(gpu, cpu, 1000 / 60)
            self.assertGreater(real, alone - .4, (cpu, gpu)); self.assertEqual(gen, 0, (cpu, gpu))
            self.assertRegex(" | ".join(self.words60(r)), r"^a look[^|]*\| the game makes [^|]*: it is left alone[^|]*$")

    def test_from60_has_to_pay(self) -> None:
        two = dict(nbuf=2)
        r = self.force(load(125, cpu=20, n=1500), **two)                   # two buffers, 50 alone, held by its CPU: 35 + 6 for the player who wants it so
        self.assertLess(sum(self.screen(r, 6, 20)[:2]), 45)
        for what, t, kw in (("two buffers", load(125, cpu=20, n=1500), two), ("an averaged clock", load(50, n=1500), dict(clock_mean=4)), ("a limiter of 50 in the frame", load(100, cpu=8, n=1500), dict(limit_us=20000))):
            r = self.from60(t, **kw)
            self.assertGreater(self.screen(r, 13, 25)[0], 49.5, what); self.assertEqual(self.screen(r, 13, 25)[1], 0, what)
            self.assertIn("too many of them: it is left alone", self.words60(r)[-1], what)
        r = self.from60(load(45, n=1500), clock_mean=4)                      # under 48 pairs show more than the game alone
        a = self.screen(r, 13, 25)
        self.assertAlmostEqual(a[0], 30, delta=.2); self.assertAlmostEqual(a[1], 30, delta=.2)

    def test_from60_lets_a_60_near_its_limit_go(self) -> None:
        """16 ms of its own and a canvas in every frame are no refresh: behind a heavy scene it stood at 51 + 9 for good, with two buffers at 41 + 9."""
        for own, cpu, nbuf, heavy in ((16, 10, 3, 20.8), (16, 10, 3, 26), (15.6, 10, 3, 24), (15, 3, 2, 20.8), (14.5, 3, 2, 26)):
            t = load(1000 / own, cpu=cpu, n=300) + load(1000 / heavy, cpu=cpu, n=int(12000 / heavy)) + load(1000 / own, cpu=cpu, n=2400)
            r = self.from60(t, nbuf=nbuf)
            k = 300 + int(12000 / heavy)
            at = {x[0]: x[2] * r.vb_us / 1e6 for x in r.shown if x[1] == 0}
            back = next(at[j] for j in range(k, k + 60) if j in at) - r.shown[0][2] * r.vb_us / 1e6
            self.assertGreater(self.screen(r, back - 5, back - 1)[1], 9, (own, nbuf))       # it was filled in the scene
            real, gen, _ = self.screen(r, back + 16, back + 34)
            self.assertGreater(real, 59.4, (own, nbuf, heavy)); self.assertEqual(gen, 0, (own, nbuf, heavy))
        for own in (50, 45, 40):                                             # and where the free way runs well nothing is asked again
            w = self.words60(self.from60(load(own, n=own * 100)))
            self.assertEqual(len(w), 2, w)

    def test_the_monitor_polls_only_for_generated_frames(self) -> None:
        """Events cost the console less than looks every half a millisecond: a game that is left alone from its first look on keeps them."""
        m = rig._read(SRC / "main.c")
        self.assertIn("return free60_run() && (g_f60.on || g_f60_time);", rig.func(m, "static int free60_times(void) {"))
        self.assertIn("if (g_cc_monev && g_flips > INJECT_AFTER_FLIPS && free60_times()) {", rig.func(m, "static int cc_mon_wait(void)"))

    def test_the_look_at_the_game_alone(self) -> None:
        """f60_rest: half a second at a time."""
        code = """#include <stdio.h>
#include "free60.h"
static F60Rest r; static uint32_t line;
static int go(int n, int can, uint32_t fps10, int skip, uint32_t alone10) { int i = 0, was = r.rest; for (; i < n; i++) { F60RestIn in = { can, skip, fps10, alone10, 0, line }; if (f60_rest(&r, &in) != was) break; } return i; }
int main(void)
{
#define GO(...) printf("%d ", go(__VA_ARGS__))
    GO(9, 1, 300, 0, 0); GO(9, 1, 480, 0, 0); printf("%u ", r.own10);   /* the look begins at once; half a window counts for nothing, two do */
    GO(99, 1, 440, 0, 0); GO(99, 1, 440, 0, 581);                       /* it generates, until a window of the governor says 58.1 */
    GO(99, 1, 599, 0, 0);                                               /* it makes 60 and is left alone */
    GO(99, 1, 300, 1, 0);                                               /* a loading says nothing */
    GO(99, 1, 560, 0, 0);                                               /* under 57 for 3 s */
    GO(99, 1, 599, 0, 0); GO(99, 1, 500, 0, 0);                         /* 60 with FG for 4 s, as it had been left alone for less than a minute; 3 s under 57 again */
    GO(99, 1, 5990, 0, 0);                                              /* a loading that spins is no 60 */
    GO(99, 1, 599, 0, 0); GO(99, 0, 599, 0, 0); printf("%d", r.run);    /* it cannot run any more: let go at once */
    printf(" | "); line = 480u; go(1, 1, 500, 0, 0); GO(3, 1, 500, 0, 0); printf("%d ", r.look); GO(99, 1, 476, 0, 0); GO(99, 1, 470, 0, 0);   /* another line: 50 is enough, 47 for 3 s is not */
    GO(99, 1, 481, 0, 0); printf("%d", r.line == 480u);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as td:
            c, exe = pathlib.Path(td) / "r.c", pathlib.Path(td) / "r.exe"
            c.write_text(code)
            subprocess.run(["clang", "-O1", "-Wall", "-Werror", "-Wno-unused-function", "-D_CRT_SECURE_NO_WARNINGS", "-I" + str(SRC), str(c), "-o", str(exe)], check=True)
            out = subprocess.run([str(exe)], capture_output=True, text=True).stdout
        self.assertEqual(out, "0 2 480 99 0 99 99 5 7 6 99 15 0 0 | 3 0 99 5 7 1")

    def test_the_log_says_why(self) -> None:
        exe, t = rig.build(say=True), load(100, cpu=8, n=2400)
        for what, want in ((dict(nmid=1), "ONE buffer"), (dict(game_rate=1), "asked VideoOut for 30"), (dict(limit_us=33367), "as slow as its pairs"), (dict(limit_us=33333), "a pause after the last try")):
            at = [(s, x) for s, x in rig.run(exe, 60, t, **{**BASE, "free60": 1, **what}).said if x.startswith("FREE60: pairs")]
            self.assertGreaterEqual(len(at), 4, what)
            self.assertTrue(all(b[0] - a[0] >= 10.0 for a, b in zip(at, at[1:])), what)
            self.assertIn(want, at[-1][1] if "limit_us" not in what else " ".join(x for _, x in at))
            self.assertRegex(at[-1][1], r"[\d.]+ ms a frame: its own [\d.]+, submit -> done [\d.]+ with [\d.]+ of waiting for a buffer = [\d.]+ without the pairs")
            self.assertLess(max(len(x) for _, x in at), 380)                 # one line of the log
        r = rig.run(exe, 60, t, **BASE)                                      # the switch is off: nothing is said, and nothing measured
        self.assertFalse([x for _, x in r.said if "FREE60" in x])
        self.assertEqual({x[3] for x in r.held}, {0})

    def test_the_words_and_the_rule_agree(self) -> None:
        """free60_not() names what free60_run() asks for."""
        m = rig._read(SRC / "main.c")
        code = """#include <stdio.h>
#include <stdint.h>
static volatile int g_free60 = 1, g_out_hz; static struct { int framegen, force_fg; } g_cfg; enum { F60_OFF, F60_BEAT };
static int g_from60, t_from60, g_submit_free, g_canvas_mode, lock, g_fg_off, g_ov_only, g_nmid, g_game_flip_rate, g_cv_lite, g_sh_stop, g_is_neo, g_mbuf_state; static uint32_t g_vo_submit_flips, g_flips, g_osd_real_fps_x10;
static int player_lock(void) { return lock; }
static int from60_free(void) { return t_from60; }   /* FROM60: a native 60 that plays under it */
""" + "\n".join(rig.func(m, f"static int {x}(void)" + e) for x, e in (("free60_sw", "\n"), ("free60_want", ""), ("free60_may", ""))) + "\n" + rig.func(m, "static int free60_run(void)\n{") + "\n#define F60_LESS 570u\n" + rig.func(m, "static int free60_would(void)") + "\n" + rig.func(m, "static const char *free60_not(void)") + """
int main(void)
{
    int bad = 0, can = 0;
    for (int i = 0; i < 1 << 13; i++) {
        g_sh_stop = i >> 12; g_submit_free = (i & 1) * 2 + (i >> 1 & 1) * (i & 1 ? 0 : 1); g_canvas_mode = i >> 2 & 1; lock = i >> 3 & 1 ? 60 : 30; g_out_hz = i >> 4 & 1 ? 120 : 60; g_cfg.framegen = i >> 5 & 1;
        g_fg_off = i >> 6 & 1; g_ov_only = i >> 7 & 1; g_nmid = 1 + (i >> 8 & 1); g_game_flip_rate = i >> 9 & 1; g_cv_lite = (i >> 10 & 3) + 1;
        bad += !free60_not() != !!free60_run(); can += free60_run();
    }
    for (int i = 0; i < 1 << 7; i++) {   /* the file decides when there is one; without it Force FG does, not on a Pro and not in a game that flips by VideoOut */
        g_free60 = (i & 1) - 1; g_cfg.force_fg = i >> 1 & 1; g_is_neo = (i >> 2 & 1) - (i >> 3 & 1); g_flips = i >> 4 & 1 ? 900 : 0; g_vo_submit_flips = (i >> 5 & 1) * 2 + (i >> 6 & 1) * 1000;
        for (int k = 1; k >= 0; k--) t_from60 = k, bad += free60_sw() != (g_free60 >= 0 ? 0 : (g_cfg.force_fg || t_from60) && g_is_neo <= 0 && g_flips >= g_vo_submit_flips);
    }
    g_from60 = 1; bad += free60_would(); g_from60 = 0;   /* nobody has to be told about Force FG where that comes by itself */
    int told = 0;                        /* the notice names Force FG: then it really runs with it, and the game misses frames */
    for (int i = 0; i < 1 << 14; i++) {
        g_free60 = -(i & 1); g_is_neo = i >> 1 & 1; g_vo_submit_flips = (i >> 2 & 1) * 1000; g_flips = 900; g_canvas_mode = i >> 3 & 1; lock = i >> 4 & 1 ? 60 : 30; g_out_hz = i >> 5 & 1 ? 120 : 60;
        g_nmid = 1 + (i >> 6 & 1); g_game_flip_rate = i >> 7 & 1; g_cv_lite = (i >> 8 & 3) + 1; g_sh_stop = i >> 10 & 1; g_submit_free = (i >> 11 & 1) * 2; g_mbuf_state = i >> 12 & 1; g_osd_real_fps_x10 = i >> 13 & 1 ? 599 : 540;
        g_cfg.force_fg = 0; g_cfg.framegen = 1; g_fg_off = g_ov_only = 0;
        int w = free60_would(), now = free60_run(); g_cfg.force_fg = 1;
        told += w; bad += w && (now || !free60_run() || g_osd_real_fps_x10 >= 570);
    }
    printf("%d %d", bad, can > 0 && told > 0);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as td:
            c, exe = pathlib.Path(td) / "w.c", pathlib.Path(td) / "w.exe"
            c.write_text(code)
            subprocess.run(["clang", "-O1", "-Wall", "-Werror", "-D_CRT_SECURE_NO_WARNINGS", str(c), "-o", str(exe)], check=True)
            self.assertEqual(subprocess.run([str(exe)], capture_output=True, text=True).stdout, "0 1")

    def test_source(self) -> None:
        m, h = rig._read(SRC / "main.c"), rig._read(SRC / "free60.h")
        self.assertTrue(all(ord(c) < 128 for c in h))
        self.assertEqual(len(re.findall(r"fr = free60_frame\(", m)), 2)     # both hooks
        self.assertEqual(len(re.findall(r"if \(fr >= 0 && cv_built\) free60_pace\(fifo_wait_us\);", m)), 2)
        self.assertEqual(len(re.findall(r"if \(fr >= 0 && cv_built\) free60_sent\(second_flip\);", m)), 2)
        self.assertEqual(len(re.findall(r"free60_sent\(second_flip\);\n(?: +else if \(cv_built && second_flip && phase60_run\(\)\) phase60_sent\(\);\n)? +else if \(cv_built\) free60_pair_sent\(\);", m)), 2)   # and a pair of today is timed
        self.assertIn("free60_sent(1);", rig.func(m, "static void phase60_sent(void)\n{"))   # PHASE60's too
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
