#!/usr/bin/env python3
"""SUBMIT FIRST (pace_resync.h PaceFirst, main.c pace_way / pace_behind / pace_held; switch LOG_DIR/pacefix).

A game that is faster than its pairs is held at 60 Hz. Before the submit, the way of every build so far, its frame has one of the pair's two refreshes for the
game's work on the GPU and the canvas: with more than 16.7 ms of that a game that makes 30 alone made exactly 20 (players' logs, 2026-12-28: 40 consoles).
On the cadence rig, the real code of both hooks:
  - the fault with the file "0" (the way of before), and 30 without a file: 18, 24, 30 ms of work, behind a window of the governor without generation, at x3 / x4
    (pairs of two at 60 Hz as well), for a game of 26 + 26 ms, with refused pairs, behind a stall and a display that stands still;
  - over the whole range no case is slower or shows fewer pictures than before, and hardly one is later on the screen;
  - a game whose work fits keeps the hold where it was, line for line, 45 ms frames now and then included;
  - nothing else changes: 100 / 120 Hz, no generation, the classic engine, the timer pacer, VideoOut's own flips, submit_hold "0";
  - a start that goes from SubmitAndFlip to VideoOut's own flips: the rule stays behind with the first hook;
  - the file while the game runs, the governor's question, and the way the log says it.
The rule by itself, and PairWatch, in C.
"""
import pathlib
import random
import re
import statistics
import subprocess
import tempfile
import unittest

import cadence_rig as rig

SRC = rig.ROOT / "classic" / "source"
MAIN = (SRC / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
BASE = dict(c1=4400, copy=2000, inject=0)

CORE = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "pace_resync.h"
#define CHECK(c) do { if (!(c)) { printf("line %d: %s\n", __LINE__, #c); return 1; } } while (0)
#define VB 16683u
static uint64_t t = 1000000; static uint32_t f;
/* one held pair: handed over so long after the last release, held so long; its canvas done so long behind the submit (0: never seen) */
static int pair(PaceFirst *p, uint32_t own, uint32_t held, uint32_t work, int pre)
{
    static volatile uint32_t lbl[4];
    t += own; f++;
    const int r = pace_first_step(p, f, t + held, held, VB, pre);
    t += held;
    lbl[f & 3u] = 0u;
    pace_first_sent(p, &lbl[f & 3u], f, t, pre ? held : 0u);
    for (uint32_t us = 200; work && us < 30000u; us += 200) { if (us >= work) lbl[f & 3u] = f; pace_first_look(p, t + us, VB); }
    return r;
}
int main(void)
{
    PaceFirst p; memset(&p, 0, sizeof(p));
    for (int i = 0; i < 1000; i++) CHECK(!pair(&p, 10000, 23366, 12400, 1));                    /* fits: never */
    CHECK(p.work_us == 12400u && !p.tight && !p.first);
    CHECK(!pair(&p, 10000, 40050, 12400, 1));                                                 /* ready in time, a refresh late: once is a long frame */
    for (int i = 0; i < 32; i++) CHECK(!pair(&p, 10000, 23366, 12400, 1));
    CHECK(!pair(&p, 10000, 40050, 12400, 1));                                                 /* a second behind it: again once */
    for (int i = 0; i < 30; i++) CHECK(!pair(&p, 10000, 23366, 12400, 1));
    CHECK(pair(&p, 10000, 40050, 12400, 1) && p.first && !pair(&p, 10000, 40050, 12400, 1));    /* twice within one: decided, and said once */
    memset(&p, 0, sizeof(p));
    for (int i = 0; i < 200; i++) CHECK(!pair(&p, 45000, 5050, 12400, 1));                      /* late by itself: the hold is not what was missing */
    for (int i = 0; i < 200; i++) CHECK(!pair(&p, 50050, 0, 25000, 1));                         /* nothing held it: its work may take what it likes */
    for (int i = 0; i < 200; i++) CHECK(!pair(&p, 10000, 200000, 12400, 1));                    /* stalls */
    memset(&p, 0, sizeof(p));
    CHECK(!pair(&p, 10000, 23366, 13000, 1) && p.tight);                                      /* on time, but with less than a quarter of a refresh left */
    CHECK(!pair(&p, 10000, 23366, 13000, 1) && pair(&p, 10000, 23366, 13000, 1));
    memset(&p, 0, sizeof(p));
    for (int i = 0; i < 100; i++) CHECK(!pair(&p, 10000, 23366, 20000, 0));                     /* behind the submit the GPU has longer: only late ones count */
    CHECK(!pair(&p, 10000, 40050, 20000, 0) && pair(&p, 10000, 40050, 20000, 0));
    memset(&p, 0, sizeof(p));
    for (int i = 0; i < 100; i++) { f++; t += 33366; CHECK(!pair(&p, 10000, 23366, 12400, 1)); }   /* every second frame has no pair: 4 refreshes, and none is late */
    p.ask = 1; CHECK(pair(&p, 10000, 23366, 12400, 1) && p.first);                              /* the governor */
    /* what is known of the work goes with the next pair: seen, or at least so long */
    memset(&p, 0, sizeof(p)); (void)pair(&p, 10000, 23366, 9000, 1); (void)pair(&p, 10000, 23366, 0, 1); CHECK(p.last_us == 9000u);
    (void)pair(&p, 10000, 23366, 9000, 1); CHECK(p.last_us == 33366u);
    /* PairWatch: windows of 64, late from 2.1 refreshes on, a line at most every 30 s and only when it says something about us */
    PairWatch w; PairWindow o; int win = 0, late = 0, say = 0;
    memset(&w, 0, sizeof(w)); memset(&o, 0, sizeof(o));
    #define RUN(n, us, every, extra, held, work) do { win = late = say = 0; for (int i = 0; i < (n); i++) { t += (us) + (i % (every) == 0 ? (extra) : 0); \
        if (pair_watch_step(&w, &o, t, 1, 2u * VB, held, work)) { win++; late += o.late; say += o.say; } } } while (0)
    RUN(6401, 33366, 1, 0, 12000, 9000); CHECK(win == 100 && !late && !say && o.held_us == 12000u && o.work_us == 9000u && o.us == 33366u);
    RUN(6400, 33366, 16, 16683, 12000, 9000); CHECK(win == 100 && !late);                       /* one in sixteen */
    RUN(6400, 33366, 8, 16683, 12000, 9000); CHECK(late == 100 && say >= 7 && say <= 9);        /* one in eight, 230 s */
    memset(&w, 0, sizeof(w)); RUN(640, 50049, 1, 0, 0, 0); CHECK(late && !say);                 /* a slow game: nothing of ours */
    memset(&w, 0, sizeof(w)); RUN(640, 50049, 1, 0, 0, 40000); CHECK(late && !say);
    memset(&w, 0, sizeof(w)); RUN(640, 50049, 1, 0, 0, 20000); CHECK(late && say == 1 + (win * 64 * 50 > 30000));   /* it had the time */
    memset(&w, 0, sizeof(w)); win = 0;                                                          /* every second frame without a pair */
    for (int i = 0; i < 1280; i++) { t += 33366; if (pair_watch_step(&w, &o, t, i & 1, 2u * VB, 5000, 0)) { win++; CHECK(!o.late && o.us == 33366u); } }
    CHECK(win == 10);
    return 0;
}
"""


class TestSubmitFirst(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = rig.build()

    def play(self, cpu, gpu, frames=760, first=420, last=740, trace=None, hz=60, **kw):
        r = rig.run(self.exe, hz, trace or [(cpu * 1e3, gpu * 1e3)] * frames, **{**BASE, **kw})
        last = min(last, len(r.game) - 20)
        r.fps = (last - first) / (r.game[last][1] - r.game[first][1]) * 1e6
        r.gen = sum(1 for f, k, _, _ in r.shown if k and first <= f < last) / (last - first)
        vb = {f: v for f, k, v, _ in r.shown if k == 0}
        r.lat = statistics.mean(vb[f] * r.vb_us + kw.get("phase_us", 3000) - r.game[f][0] for f in range(first, last) if f in vb) / 1e3   # the frame begins -> on the screen
        r.way = r.end["first"]
        return r

    def test_core(self):
        with tempfile.TemporaryDirectory() as td:
            c, exe = pathlib.Path(td) / "core.c", pathlib.Path(td) / "core.exe"
            c.write_text(CORE, encoding="utf-8")
            subprocess.run(["clang", "-O1", "-Wall", "-Werror", "-Wno-unknown-warning-option", "-Wno-unused-function", "-D_CRT_SECURE_NO_WARNINGS", f"-I{SRC}", str(c), "-o", str(exe)], check=True)
            p = subprocess.run([str(exe)], capture_output=True, text=True, timeout=20)
            self.assertEqual(p.returncode, 0, p.stdout)

    # (CPU, GPU without the canvas of 4.4 ms), ms; no limiter of its own, or one of 30
    LATE = {"18 ms": (24, 14, dict(phase_us=0)), "18 ms, own limit": (20, 14, dict(limit_us=33366, off_from=300, off_to=348)), "24 ms": (24, 19.6, {}),
            "24 ms, own limit": (28, 20, dict(limit_us=33366, phase_us=12000)), "30 ms, own limit": (30, 25.6, dict(limit_us=33366)), "26 + 26": (26, 21.6, dict(nbuf=2)),
            "x3": (24, 19.6, dict(mult=3, nmid=3)), "x4": (24, 19.6, dict(mult=4, nmid=3)), "refused": (24, 19.6, dict(drop=37)),
            "stall": (24, 19.6, dict(stall_at=460, stall_us=380000)), "display still": (24, 14, dict(phase_us=0, still_at=460, still_us=400000))}

    def test_thirty_stays_thirty(self):
        for name, (cpu, gpu, kw) in self.LATE.items():
            r = self.play(cpu, gpu, first=520, **kw)
            self.assertGreater(r.fps, 29.6, name)
            old = self.play(cpu, gpu, first=520, pacefix=0, **kw)
            if name != "display still": self.assertLess(old.fps, 27.0, f"{name}: the rig does not show the fault")
            self.assertGreaterEqual(r.fps * (1 + r.gen), old.fps * (1 + old.gen) - .6, name)
            self.assertEqual((r.end["lost"], r.end["over"], r.way), (0, 0, 1), name)

    def test_behind_a_window_of_the_governor(self):
        """30 before 48 frames without generation, late behind them: the hold is there now."""
        for nbuf in (2, 3):
            for cpu, gpu, ph in ((20, 14, 3000), (26, 14, 9000), (26, 20, 9000)):
                kw = dict(limit_us=33366, off_from=300, off_to=348, nbuf=nbuf, phase_us=ph)
                old, new = self.play(cpu, gpu, pacefix=0, **kw), self.play(cpu, gpu, **kw)
                before = (290 - 150) / (old.game[290][1] - old.game[150][1]) * 1e6
                self.assertGreater(before, 29.5)
                self.assertLess(old.fps, 23.0)
                self.assertGreater(new.fps, 29.6)

    def test_the_whole_range(self):
        old, new = [], []
        for lim in (33366, 0):
            for nbuf in (2, 3):
                for ph in (0, 5000, 10000):
                    for cpu in (8, 14, 20, 26, 30):
                        for gpu in (8, 13, 18, 23, 26):
                            kw = dict(limit_us=lim, nbuf=nbuf, phase_us=ph, off_from=300, off_to=348)
                            old.append(self.play(cpu, gpu, pacefix=0, **kw)); new.append(self.play(cpu, gpu, **kw))
                            self.assertGreater(new[-1].fps, 29.6, (cpu, gpu, kw))
        self.assertGreater(sum(r.fps < 29 for r in old), 20)
        pics = lambda r: r.fps * (1 + r.gen)
        self.assertLessEqual(sum(pics(b) < pics(a) - 1 for a, b in zip(old, new)), 2)
        self.assertGreater(statistics.mean(map(pics, new)), statistics.mean(map(pics, old)) + 2)
        self.assertLess(statistics.mean(r.lat for r in new), statistics.mean(r.lat for r in old))
        self.assertLessEqual(sum(b.lat > a.lat + 5 for a, b in zip(old, new) if b.fps < a.fps + .3), 6)

    def test_uneven(self):
        for seed in (1, 2):
            for cpu, gpu in ((20, 23), (26, 18), (26, 23)):
                rnd = random.Random(seed)
                tr = [(1e3 * (45 if i % 97 == 50 else max(1, rnd.gauss(cpu, 2))), 1e3 * max(1, rnd.gauss(gpu, 1))) for i in range(1500)]
                r, old = (self.play(0, 0, trace=tr, first=300, last=1480, limit_us=33366, **k) for k in ({}, dict(pacefix=0)))
                self.assertGreater(r.fps, 29.6, (seed, cpu, gpu))
                self.assertGreaterEqual(r.fps, old.fps)
                self.assertGreaterEqual(r.fps * (1 + r.gen), old.fps * (1 + old.gen))

    def test_what_fits_is_not_touched(self):
        """Under 12.5 ms of work the frame is submitted when it always was."""
        for lim in (0, 33366):
            for cpu, gpu, j in ((8, 5, 0), (20, 7.5, 0), (14, 5, 1.0), (26, 5, 1.0), (20, 5, 1.0)):
                rnd = random.Random(7)
                tr = [(1e3 * (45 if j and i % 97 == 50 else max(1, rnd.gauss(cpu, j))), 1e3 * max(1, rnd.gauss(gpu, j / 2))) for i in range(1200)]
                a, b = self.play(0, 0, trace=tr, limit_us=lim), self.play(0, 0, trace=tr, limit_us=lim, pacefix=0)
                self.assertEqual((a.way, a.shown, a.game), (0, b.shown, b.game), (lim, cpu, gpu, j))

    def test_everything_else(self):
        """The same output with and without the rule where no pair of two is held by vblank pacing before a SubmitAndFlip."""
        rnd = random.Random(5)
        for kw in (dict(hz=120), dict(hz=100), dict(hz=120, mult=4, nmid=3), dict(hz=120, vout=1), dict(fg=0), dict(fg=0, fps_lock=30), dict(fg=0, native60=1), dict(canvas=0),
                   dict(canvas=0, timer=1), dict(timer=1), dict(timer=1, vout=1), dict(vout=1), dict(vout=1, early=1), dict(submit_free=1), dict(free60=1, nmid=2, keep=1500), dict(pace_order=1)):
            for cpu, gpu in ((24, 19), (8, 23), (12, 8)):
                kw2 = {**kw, "limit_us": rnd.choice((0, 33366)), "nbuf": rnd.choice((2, 3))}
                a, b = self.play(cpu, gpu, **kw2), self.play(cpu, gpu, pacefix=0, **kw2)
                self.assertEqual((a.way, a.shown, a.game), (0, b.shown, b.game), kw2)

    def test_a_start_that_changes_the_hook(self):
        """The rule has switched, then the game goes on with VideoOut's own flips: they are held before the submit, as in a start that has nothing but them."""
        for nbuf in (2, 3):
            for cpu, gpu, gpu2 in ((24, 19.6, 4), (24, 19.6, 6), (26, 21.6, 6)):
                tr = [(cpu * 1e3, gpu * 1e3)] * 400 + [(8e3, gpu2 * 1e3)] * 500
                a, b = (self.play(0, 0, trace=tr, first=550, last=870, nbuf=nbuf, vout_at=400, **k) for k in (dict(pacefix=0), {}))
                self.assertEqual((a.way, b.way), (0, 1))
                self.assertAlmostEqual(b.fps, a.fps, delta=.3, msg=(nbuf, gpu2))
                self.assertAlmostEqual(b.gen, a.gen, delta=.03, msg=(nbuf, gpu2))

    def test_under_force_fg(self):
        """Force FG lets FREE60 run in every game with two buffers. One it has given up on, and that our hold makes late, keeps its 30 all the same."""
        for lim, nbuf, cpu, gpu, ph in ((0, 3, 24, 19.6, 0), (0, 3, 30, 25, 6000), (33366, 2, 24, 14, 6000), (33366, 2, 30, 25, 0), (33366, 3, 24, 19.6, 6000)):
            r = rig.run(self.exe, 60, [(cpu * 1e3, gpu * 1e3)] * 2000, **BASE, nmid=2, keep=1500, off_from=300, off_to=348, force_fg=1, limit_us=lim, nbuf=nbuf, phase_us=ph)
            slow = [i for i in range(420, 1900, 60) if (r.game[i + 60][1] - r.game[i][1]) / 60 > 1e6 / 27]
            self.assertEqual(slow, [], (lim, nbuf, cpu, gpu, ph))

    def test_the_file_and_the_governor(self):
        # "1" and "2" still say it for every game; "0" is the way of before
        self.assertLess(self.play(24, 19.6, pacefix=0).fps, 21)
        self.assertGreater(self.play(24, 19.6, pacefix=2).fps, 29.6)
        self.assertEqual([self.play(24, 19.6, pacefix=p).way for p in (0, 2)], [0, 0])
        # back to "0" and on to "2" while the game runs: no wait of its own, the count goes on
        for a, b in ((2, 0), (0, 2)):
            r = self.play(20, 5, first=500, pacefix=a, way_at=400, way_to=b)
            self.assertAlmostEqual(r.fps, 30.0, delta=.3)      # the queue gives its extra pair back
            self.assertLess(r.end["hook_us"], 45000)
        # the governor finds a loss that is not the canvas: the other way, though the rule itself sees nothing
        r = self.play(20, 5, first=500, ask_at=400)
        self.assertEqual(r.way, 1)
        self.assertAlmostEqual(r.fps, 30.0, delta=.3)
        self.assertGreater(r.gen, .97)                         # one frame in sixty comes before its canvas can write the one buffer: lock_hold's count

    def test_the_submit_thread(self):
        """A game with a thread of its own for the submits (test_submit_hold.py): it waits no longer than with the way of before."""
        for gpu in (16.0, 24.0, 28.0):
            for seed in (1, 2):
                rnd = random.Random(seed)
                tr = [(1e3 * max(.3, rnd.gauss(12, 1)), 1e3 * max(1, rnd.gauss(gpu, 1))) for _ in range(900)]
                late = []
                for k in (dict(pacefix=0), {}):
                    r = rig.run(self.exe, 60, tr, sub=1, depth=3, inject=120, stall_at=120, stall_us=380000, mult=2, nmid=1, limit_us=33366.7, **k)
                    late.append(statistics.mean(l[2] - l[1] for l in r.lag[300:880]))
                self.assertLessEqual(late[1], late[0] + .1, (gpu, seed))

    def test_wiring(self):
        fn = lambda sig: rig.func(MAIN, sig)
        self.assertTrue("static volatile int g_pacefix = -1;" in MAIN)                               # no file: the rule
        self.assertIn("c == '2' ? 2 : c == '0' ? 0 : 1", fn("static void pacefix_io(void)\n"))
        self.assertIn("return !(pace_way() && !pace_timer_on());", fn("static int pacefix_pre_auto(void)\n"))
        self.assertNotIn("g_mids_shown", fn("static void pace_behind(void)"))                    # the queue is read, no flip is counted
        # only SubmitAndFlip asks the rule; the hold of VideoOut's own flips gives the GPU the time the hook waits for the canvas
        self.assertEqual(len(re.findall(r"\bpace_held\(g_flips, ", MAIN)), 2)
        self.assertEqual(len(re.findall(r"\bpace_held\(", MAIN)), 3)
        self.assertEqual(MAIN.count("if (pace_way() == 2) pace_behind();"), 2)
        self.assertEqual(MAIN.count("pace_first_look(&g_pace_first, t_hook_in, vblank_period_us());"), 2)
        # the governor hears whether there is another way, and when it was taken (test_gpu_governor.py 10b2)
        held = fn("static void pace_held(")
        # whether FREE60 can run here, not what its file says; without a file (Force FG) it stays out only while FREE60 is on: it can run in every game there
        self.assertIn("&& (!free60_run() || (g_free60 < 0 && !g_f60.on));", held)
        self.assertEqual(held.count("g_free60"), 1)
        self.assertLess(held.index("__atomic_store_n(&cv_gov_pace_can, may && !g_pace_first.first"), held.index("if (!may) return;"))
        self.assertLess(held.index("if (!pace_first_step("), held.index("__atomic_store_n(&cv_gov_pace_t, now"))
        # the line of the log, at the decision and for windows of late pairs (at most every 30 s, PairWatch)
        lines = re.findall(r'"PACE: held %\.1f ms, work behind the release [^"]*', MAIN)
        self.assertEqual(len(lines), 2)
        self.assertTrue(all("pair %.2f refreshes" in l for l in lines))


if __name__ == "__main__":
    unittest.main()
