#!/usr/bin/env python3
"""PHASE60 (phase60.h, main.c phase60_hold; switch LOG_DIR/phase60, off without the file).

A held game waits 33.4 ms less its own time in every frame. Where it waits was drawn by lot at each start: before the submit (the finished frame gets old) or
behind it. With the file all of it is behind the submit, and a frame starts as late as the slowest of the last 30 s allows. On the cadence rig, the real code
of the hook, both sides with the same games, seeds and starting phases:
  - steady games: 20 to 30 ms sooner on the screen, always the same, not one pair late;
  - a game whose work nearly fills the pair (28 and 32 ms on the GPU): every frame has its generated one;
  - rough games: fewer late pairs than before, and no later than the longest the old way gave;
  - a long frame that nobody could know costs one pair, the head start covers it at once and comes back slowly, a quarter of a refresh a second;
  - a game of 24 fps, a window of the governor, a loading, refused pairs, a display that stands still, the file coming and going in play;
  - where it has no part (100 / 120 Hz, no generation, the 2.36 engine, VideoOut's own flips, a fixed order, the file pacefix, a lock of 20): the same output
    as without the file.
The rule by itself in C.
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

CORE = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "phase60.h"
#define CHECK(c) do { if (!(c)) { printf("line %d: %s\n", __LINE__, #c); return 1; } } while (0)
#define VB 16683u
static uint64_t t = 1000000;
/* one pair: its frame started `lead` before its refresh and needs `need` us (the latch with it), waits of that; it was held before its start for `held` */
static int pair(Phase60 *p, uint32_t need, uint32_t waits, uint32_t held)
{
    t += 2u * VB;
    p->rel_was = t; p->sub = t + 100u; p->room = p->lead; p->held_was = held;
    const int r = p60_note(p, t + need - P60_LATCH, waits, VB);
    p60_step(p, 2u * VB, VB);
    return r;
}
int main(void)
{
    Phase60 p; memset(&p, 0, sizeof(p));
    p60_step(&p, 33366u, VB); CHECK(!p.lead);                                  /* before the first refresh is known */
    p.lead = P60_OLD * VB;
    for (int i = 0; i < 899; i++) CHECK(!pair(&p, 10000, 0, 20000) && p.lead == P60_OLD * VB);   /* nothing moves before 900 pairs */
    int64_t was = p.lead;
    for (int i = 0; i < 1200; i++) { CHECK(!pair(&p, 10000, 0, 20000)); CHECK(was - p.lead <= 140 && p.lead <= was); was = p.lead; }   /* 0.14 ms a pair at most */
    CHECK(p.lead == 10000 + VB / 8u);
    /* a longer one than all before: late by our hold, covered at once, for twice as long */
    CHECK(pair(&p, 25000, 0, 20000) == 1 && p.lead == 25000 + VB / 8u && p.run == 1800u && p.fails == 1u);
    for (int i = 0; i < 1500; i++) CHECK(!pair(&p, 10000, 0, 20000) && p.lead == 25000 + VB / 8u);
    for (int i = 0; i < 1200; i++) CHECK(!pair(&p, 10000, 0, 20000));
    CHECK(p.lead == 10000 + VB / 8u);
    CHECK(pair(&p, 25000, 0, 0) == 0 && p.run == 1800u);                       /* it was not held: late by itself, and the head start knows it now */
    /* the waits of a frame that was early are no need of it */
    memset(&p, 0, sizeof(p)); p.lead = P60_OLD * VB;
    for (int i = 0; i < 2000; i++) {                                            /* 12 ms of work, done 2 ms after its buffer is free at the earliest */
        const uint32_t all = p.lead - 14000 > 12000 ? (uint32_t)p.lead - 14000u : 12000u;
        CHECK(!pair(&p, all, all - 12000u, 20000));
    }
    CHECK(p.lead == 12000 + VB / 8u);
    /* more than the old way gave: once is nothing, more than one in ten is a heavy scene, and over it is over */
    memset(&p, 0, sizeof(p)); p.lead = P60_OLD * VB;
    for (int i = 0; i < 2000; i++) { CHECK(!pair(&p, i % 100 == 50 ? 58000 : 20000, 0, 0)); CHECK(!p.heavy); }
    CHECK(p.lead == 20000 + VB / 8u);
    for (int i = 0; i < 40; i++) (void)pair(&p, i % 4 ? 58000 : 30000, 0, 0);
    CHECK(p.heavy && p.lead == 58000 + VB / 8u);
    for (int i = 0; i < 2000; i++) (void)pair(&p, 20000, 0, 0);
    CHECK(!p.heavy && p.lead == 20000 + VB / 8u);
    for (int i = 0; i < 200; i++) (void)pair(&p, 90000, 0, 0);
    CHECK(p.lead == P60_MOST * VB);                                            /* a game that cannot make 30 */
    /* done in time and late all the same: a little more each time, a quarter of a refresh at most */
    memset(&p, 0, sizeof(p)); p.lead = P60_OLD * VB;
    for (int i = 0; i < 2000; i++) (void)pair(&p, 10000, 0, 20000);
    for (int i = 0; i < 20; i++) p60_slipped(&p, VB);
    (void)pair(&p, 10000, 0, 20000);
    CHECK(p.extra == VB / 4u && p.lead == 10000 + VB / 8u + p.extra && p.run == 7200u);
    for (int i = 0; i < 7300; i++) (void)pair(&p, 10000, 0, 20000);
    CHECK(!p.extra && p.run == 900u);                                          /* four minutes without: forgotten */
    /* only the long memory has caught it: it stays long */
    memset(&p, 0, sizeof(p)); p.lead = P60_OLD * VB; p.run = 7200u;
    for (int i = 0; i < 30000; i++) CHECK(!pair(&p, i % 3000 == 100 ? 25000 : 10000, 0, 20000));
    CHECK(p.run == 7200u && p.lead == 25000 + VB / 8u);
    /* in the wait behind the submit: late already */
    memset(&p, 0, sizeof(p)); p.lead = 15000; p.rel_was = t; p.room = 15000;
    p60_early_look(&p, t + 13000u, VB); CHECK(p.lead == 15000);
    p60_early_look(&p, t + 14000u, VB); CHECK(p.lead == 14000 + (int64_t)P60_LATCH + VB / 8u);
    return 0;
}
"""

# own time, GPU work, their spread, the canvas: ms; more
GAMES = {"steady, light": (3, 2, .3, .2, 2.0, {}), "steady, a thread that hands over at once": (2, 6, .3, .5, 2.0, {}), "steady, 17 ms": (17, 6, 1, .5, 2.0, {}),
         "steady, dear canvas": (10, 8, 1, 1, 5.5, {}), "28 ms of work": (20, 23.6, .7, .5, 4.4, {}), "32 ms of work": (20, 27.6, .7, .5, 4.4, {}),
         "rough": (18, 9, 4, 2, 4.4, {}), "24 fps": (20, 8, 1, 1, 4.4, dict(limit_us=41650)), "own limiter": (15, 8, 1, 1, 4.4, dict(limit_us=33333))}


class TestPhase60(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = rig.build()

    def game(self, name, seed, n, spikes=None, load=None):
        own, gpu, jo, jg, canvas, kw = GAMES[name]
        rnd, tr = random.Random(seed * 31 + 7), []
        for i in range(n):
            c, g = max(.3, rnd.gauss(own, jo)), max(.5, rnd.gauss(gpu, jg))
            if spikes and i in spikes: c = spikes[i]
            if load and load[0] <= i < load[1]: c, g = rnd.uniform(20, 90), rnd.uniform(5, 25)
            tr.append((c * 1e3, g * 1e3))
        return tr, {**dict(c1=canvas * 1e3, copy=1000, inject=0, latch=1.55, phase_us=2500 * seed, nbuf=2 + seed % 2), **kw}

    def play(self, tr, kw, first, last):
        r = rig.run(self.exe, kw.get("hz", 60), tr, **{k: v for k, v in kw.items() if k != "hz"})
        vb = {f: v for f, k, v, _ in r.shown if k == 0}
        fr = [f for f in range(first, last) if f in vb and f - 1 in vb]
        r.lat = statistics.mean(vb[f] * r.vb_us + kw["phase_us"] - r.game[f][0] for f in fr) / 1e3     # the frame starts -> on the screen
        r.late = sum(vb[f] - vb[f - 1] > 2 for f in fr)
        r.gen = sum(1 for f, k, _, _ in r.shown if k and first <= f < last) / (last - first)
        return r

    def both(self, name, seeds=(1, 2, 3), n=4200, first=2400, **more):
        out = ([], [])
        for seed in seeds:
            tr, kw = self.game(name, seed, n, more.pop("spikes", None), more.pop("load", None)) if not more.get("tr") else more["tr"]
            for q, p in zip(out, (0, 1)): q.append(self.play(tr, {**kw, **{k: v for k, v in more.items() if k != "tr"}, "phase60": p}, first, n - 30))
        return out

    def test_core(self):
        with tempfile.TemporaryDirectory() as td:
            c, exe = pathlib.Path(td) / "core.c", pathlib.Path(td) / "core.exe"
            c.write_text(CORE, encoding="utf-8")
            subprocess.run(["clang", "-O1", "-Wall", "-Werror", "-Wno-unknown-warning-option", "-Wno-unused-function", "-Wno-unused-variable", "-D_CRT_SECURE_NO_WARNINGS", f"-I{SRC}", str(c), "-o", str(exe)], check=True)
            p = subprocess.run([str(exe)], capture_output=True, text=True, timeout=20)
            self.assertEqual(p.returncode, 0, p.stdout)

    def test_steady_games(self):
        """Always the same and much sooner, on either of the old pacers, whatever phase the start had."""
        for name, most in (("steady, light", 31), ("steady, a thread that hands over at once", 35), ("steady, 17 ms", 51), ("steady, dear canvas", 50)):
            for timer in (0, 1):
                old, new = self.both(name, timer=timer)
                self.assertEqual(sum(r.late for r in new), 0, name)
                self.assertGreater(min(r.gen for r in new), .999, name)
                self.assertLess(max(r.lat for r in new), most, name)
                self.assertLess(max(r.lat for r in new) - min(r.lat for r in new), 3.0, name)
                self.assertLess(statistics.mean(r.lat for r in new), statistics.mean(r.lat for r in old) + .5, name)

    def test_near_the_limit(self):
        for name, late in (("28 ms of work", 0), ("32 ms of work", 30)):
            old, new = self.both(name)
            self.assertLess(statistics.mean(r.gen for r in old), .9, name)         # the rig shows what is mended
            self.assertGreater(min(r.gen for r in new), .995, name)
            self.assertLessEqual(sum(r.late for r in new), late, name)
            self.assertLess(statistics.mean(r.lat for r in new), statistics.mean(r.lat for r in old) + 4.0, name)

    def test_rough_and_slow_games(self):
        old, new = self.both("rough")
        self.assertLess(sum(r.late for r in new), sum(r.late for r in old))
        self.assertLess(max(r.lat for r in new), 67.5)                             # 4 refreshes: what the hold before the submit gives
        old, new = self.both("24 fps")
        for a, b in zip(old, new): self.assertEqual((a.late, round(a.gen, 2)), (b.late, round(b.gen, 2))); self.assertAlmostEqual(a.lat, b.lat, delta=.5)
        old, new = self.both("own limiter")
        self.assertEqual(sum(r.late for r in new), 0)
        self.assertLess(max(r.lat for r in new), min(r.lat for r in old) - 5)

    def test_a_long_frame(self):
        tr, kw = self.game("steady, light", 1, 6000, spikes={3000: 20.0, 3500: 20.0})
        r = self.play(tr, {**kw, "phase60": 1}, 2990, 3400)
        lead = [x[0] / 1e3 for x in r.free]
        self.assertEqual(r.late, 1)                                                # the first one nobody could know
        self.assertLess(lead[2990], 14)
        self.assertGreater(lead[3002], 24)                                         # at once
        self.assertEqual(self.play(tr, {**kw, "phase60": 1}, 3400, 5900).late, 0)  # the second one is covered
        self.assertLess(max(a - b for a, b in zip(lead[3100:], lead[3101:])), .15)   # slowly
        self.assertLess(lead[5900], 14)

    def test_what_happens_in_play(self):
        for name in ("steady, light", "steady, 17 ms", "28 ms of work"):
            tr, kw = self.game(name, 1, 4500)
            ld, _ = self.game(name, 1, 4500, load=(2500, 2600))
            for what, t, first, k in (("window without FG", tr, 2560, dict(off_from=2500, off_to=2548)), ("loading", ld, 2620, {}), ("stall", tr, 2510, dict(stall_at=2500, stall_us=2000000)),
                                      ("refused", tr, 2500, dict(drop=50)), ("display still", tr, 2520, dict(still_at=2500, still_us=400000))):
                a, b = (self.play(t, {**kw, **k, "phase60": p}, first, 4470) for p in (0, 1))
                self.assertLessEqual(b.late, a.late + (8 if what == "refused" else 1), (name, what))    # 40 are refused, and each comes late
                self.assertGreaterEqual(b.gen, a.gen - .005, (name, what))
                self.assertEqual((b.end["lost"], b.end["over"]), (0, a.end["over"]), (name, what))
            a, b = self.play(tr, {**kw, "p60_at": 1200}, 3000, 4470), self.play(tr, {**kw, "phase60": 1}, 3000, 4470)
            self.assertAlmostEqual(a.lat, b.lat, delta=1.5)                         # the file comes in play
            self.assertEqual(a.late, 0)
            a = self.play(tr, {**kw, "phase60": 1, "p60_at": 2500, "p60_to": 0}, 2700, 4470)    # and goes: the old way again
            self.assertAlmostEqual(1e6 * 1700 / (a.game[4400][1] - a.game[2700][1]), 30.0, delta=.15)

    def test_where_it_has_no_part(self):
        rnd = random.Random(3)
        for k in (dict(hz=120), dict(hz=100, mult=3, nmid=3), dict(vout=1), dict(canvas=0), dict(canvas=0, timer=1), dict(fg=0), dict(pacefix=0), dict(pacefix=2), dict(pace_order=1),
                  dict(fps_lock=20), dict(submit_free=1), dict(free60=1, nmid=2, keep=1500)):
            for name in ("steady, 17 ms", "28 ms of work", "rough"):
                tr, kw = self.game(name, rnd.randrange(1, 6), 700)
                a, b = (self.play(tr, {**kw, **k, "phase60": p}, 300, 670) for p in (0, 1))
                self.assertEqual((a.shown, a.game), (b.shown, b.game), (k, name))

    def test_wiring(self):
        fn = lambda sig: rig.func(MAIN, sig)
        io = fn("static void phase60_io(void)   // PHASE60's switch, live")
        self.assertIn('LOG_DIR "/phase60"', io)
        self.assertIn("&& t[0] != '0';", io)                                       # no file: off
        self.assertRegex(MAIN, r"static volatile int g_phase60; ")
        self.assertEqual(re.search(r"#define PLL_LATCH_US (\d+)u", MAIN)[1], re.search(r"#define P60_LATCH\s+(\d+)u", (SRC / "phase60.h").read_text(encoding="utf-8"))[1])
        hold = fn("static void lock_hold(int32_t handle, uint32_t flips)\n")
        self.assertRegex(hold, r"const int p60 = n == 2u && fits && ohz < 100u && !own && !there && ")   # never a game that is let go, nor one the player has locked below 30
        self.assertLess(hold.index("submit_hold_said(own, there, asked_us);"), hold.index("const int p60 ="))
        self.assertLess(hold.index("const int p60 ="), hold.index("if (free_run) {"))
        run = fn("static int phase60_run(void)")
        for x in ("g_pacefix", "pace_order != 1", "!free60_run()", "g_last_submit_enter_t > g_vo_last_submit_enter_t", "player_lock() >= 30"): self.assertIn(x, run)


if __name__ == "__main__":
    unittest.main()
