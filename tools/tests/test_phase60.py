#!/usr/bin/env python3
"""PHASE60 (phase60.h, main.c phase60_hold; switch LOG_DIR/phase60, off without the file).

A held game waits 33.4 ms less its own time in every frame. Where it waits was drawn by lot at each start: before the submit (the finished frame gets old) or
behind it. With the file all of it is behind the submit, and a frame starts as late as the slowest of the last 30 s allows. On the cadence rig, the real code
of the hook, both sides with the same games, seeds and starting phases:
  - steady games: 20 to 30 ms sooner on the screen, always the same, not one pair late;
  - a game whose work nearly fills the pair (28 and 32 ms on the GPU): every frame has its generated one;
  - rough games: fewer late pairs than before, and no later than the longest the old way gave;
  - a long frame that nobody could know costs one pair, the head start covers it at once and comes back slowly, a quarter of a refresh a second;
  - where it has to step aside or let the game go, TestRepairs: each case is run on a copy of the source without that rule too, and has to fail there;
  - a game of 24 fps, a window of the governor, a loading, refused pairs, a display that stands still, the file coming and going in play;
  - where it has no part (100 / 120 Hz, no generation, the 2.36 engine, VideoOut's own flips, a fixed order, the file pacefix, a lock of 20): the same output
    as without the file.
The rule by itself in C.
"""
import pathlib
import random
import re
import shutil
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
#define TOP (11 * (int64_t)VB / 4)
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
    p.lead = TOP;
    for (int i = 0; i < 899; i++) CHECK(!pair(&p, 10000, 0, 20000) && p.lead == TOP);   /* nothing moves before 900 pairs */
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
    memset(&p, 0, sizeof(p)); p.lead = TOP;
    for (int i = 0; i < 2000; i++) {                                            /* 12 ms of work, done 2 ms after its buffer is free at the earliest */
        const uint32_t all = p.lead - 14000 > 12000 ? (uint32_t)p.lead - 14000u : 12000u;
        CHECK(!pair(&p, all, all - 12000u, 20000));
    }
    CHECK(p.lead == 12000 + VB / 8u);
    /* more than the old way gave: once is nothing, more than one in ten is a heavy scene, and over it is over */
    memset(&p, 0, sizeof(p)); p.lead = TOP;
    for (int i = 0; i < 2000; i++) { CHECK(!pair(&p, i % 100 == 50 ? 58000 : 20000, 0, 0)); CHECK(!p.heavy); }
    CHECK(p.lead == 20000 + VB / 8u);
    for (int i = 0; i < 40; i++) (void)pair(&p, i % 4 ? 58000 : 30000, 0, 0);
    CHECK(p.heavy && p.lead == 58000 + VB / 8u);
    for (int i = 0; i < 2000; i++) (void)pair(&p, 20000, 0, 0);
    CHECK(!p.heavy && p.lead == 20000 + VB / 8u);
    for (int i = 0; i < 200; i++) (void)pair(&p, 90000, 0, 0);
    CHECK(p.lead == P60_MOST * VB);                                            /* a game that cannot make 30 */
    /* done in time and late all the same: a little more each time, a quarter of a refresh at most */
    memset(&p, 0, sizeof(p)); p.lead = TOP;
    for (int i = 0; i < 2000; i++) (void)pair(&p, 10000, 0, 20000);
    for (int i = 0; i < 20; i++) p60_slipped(&p, VB);
    (void)pair(&p, 10000, 0, 20000);
    CHECK(p.extra == VB / 4u && p.lead == 10000 + VB / 8u + p.extra && p.run == 7200u);
    for (int i = 0; i < 7300; i++) (void)pair(&p, 10000, 0, 20000);
    CHECK(!p.extra && p.run == 900u);                                          /* four minutes without: forgotten */
    /* only the long memory has caught it: it stays long */
    memset(&p, 0, sizeof(p)); p.lead = TOP; p.run = 7200u;
    for (int i = 0; i < 30000; i++) CHECK(!pair(&p, i % 3000 == 100 ? 25000 : 10000, 0, 20000));
    CHECK(p.run == 7200u && p.lead == 25000 + VB / 8u);
    /* in the wait behind the submit: late already */
    memset(&p, 0, sizeof(p)); p.lead = 15000; p.rel_was = t; p.room = 15000;
    p60_early_look(&p, t + 13000u, VB); CHECK(p.lead == 15000);
    p60_early_look(&p, t + 14000u, VB); CHECK(p.lead == 14000 + (int64_t)P60_LATCH + VB / 8u);
    /* never over 2.75 refreshes: a frame that needs 2.7 of them has no margin left */
    memset(&p, 0, sizeof(p)); p.lead = TOP;
    for (int i = 0; i < 2000; i++) { (void)pair(&p, 45000, 0, 0); CHECK(p.lead == TOP); }
    /* pairs of three refreshes: one in 25 for ever is nothing, one in 12 is too much; 30 s, then twice as long, 4 minutes at most */
    memset(&p, 0, sizeof(p));
    for (int i = 0; i < 100000; i++) CHECK(!p60_long(&p, i % 25 == 0, 1000));
    for (uint32_t k = 0; k < 6; k++) {
        int i = 0;
        while (!p60_long(&p, i % 12 == 0, 1000)) CHECK(++i < 400);
        CHECK(p.aside == 1000 + 30000000ull * (k < 3 ? 1u << k : 8u));
    }
    /* behind a stall: frames that come at once for ever are a fast game, held again after five */
    uint64_t h = 1000000;
#define FRAME(own, stall, load, empty) p60_let(&p, stall, h += (own), own, empty, VB)
    memset(&p, 0, sizeof(p));
    CHECK(!FRAME(400000, 1, 0, 1) && p.let == P60_LET);
    for (int i = 0; i < 4; i++) CHECK(!FRAME(5000, 0, 0, 1) && p.let && p.blind);
    CHECK(!FRAME(5000, 0, 0, 1) && !p.let && p.blind);
    for (int i = 0; i < 4; i++) CHECK(!FRAME(5000, 0, 0, 1) && !p.let);
    CHECK(!p.blind);
    /* the first one is not ready at once: nothing has waited, held at once */
    CHECK(!FRAME(400000, 1, 0, 1) && p.let); CHECK(!FRAME(30000, 0, 0, 1) && !p.let);
    /* two were waiting, then its own limiter: that is a game with a queue. Not while our flips are still in front, not at another pace, and not with one alone */
    for (int c = 0; c < 4; c++) {
        CHECK(!FRAME(400000, 1, 0, 1)); CHECK(!FRAME(1400, 0, 0, 0)); if (c != 3) CHECK(!FRAME(1400, 0, 0, 0)); CHECK(!FRAME(20600, 0, 0, 0));
        int got = 0;
        for (int i = 0; i < 9; i++) got |= FRAME(c == 2 ? 24000 : 33366 + (i & 1 ? 2000 : -2000), 0, 0, c != 1);
        CHECK(got == (c == 0 ? 2 : 0) && !p.let);
    }
    /* one that came at once proves nothing. In less than a millisecond it is worth a pause, no more: a menu with its own limiter does it too */
    CHECK(!FRAME(400000, 1, 0, 1)); CHECK(!FRAME(4000, 0, 0, 1)); { int got = 0; for (int i = 0; i < 4; i++) got |= FRAME(33366, 0, 0, 1); CHECK(!got); }
    CHECK(!FRAME(400000, 1, 0, 1)); CHECK(!FRAME(400, 0, 0, 1)); { int got = 0; for (int i = 0; i < 4; i++) got |= FRAME(33366, 0, 0, 1); CHECK(got == 1); }
    /* without a stall: again after two minutes, where the own time has fallen to next to nothing */
    for (int c = 0; c < 2; c++) {
        p.own_top = 20000; p.own = c ? 1500 : 5000; p.since = p.looks = 0; p.let = 0; p.maybe = 0;   /* behind a pause it would be 30 s */
        for (uint32_t i = 1; i < P60_AGAIN; i++) CHECK(!FRAME(5000, 0, 0, 1) && !p.let);
        CHECK(!FRAME(5000, 0, 0, 1) && (p.let == P60_LET) == c && p.looks == (uint32_t)c);   /* twice as long until the next time */
        p.let = 0;
    }
    /* own time and head start: 0 fall together, 1 the own time stays, 2 it falls once, with a scene that gets lighter */
    for (int c = 0; c < 3; c++) {
        memset(&p, 0, sizeof(p)); p.lead = 33000;
        int got = 0;
        for (int i = 0; i < 100; i++) got |= p60_no_use(&p, 25000, VB);
        for (int i = 0; i < 200; i++) { p.lead -= 140; got |= p60_no_use(&p, c == 0 ? 25000u - 140u * (uint32_t)(i < 170 ? i : 170) : c == 2 && i > 60 ? 12000 : 25000, VB); }
        CHECK(got == (c == 0));
    }
    /* over two refreshes it says nothing: a game that waits for its buffer to leave the screen looks the same there */
    memset(&p, 0, sizeof(p)); p.lead = 46000;
    for (int i = 0; i < 90; i++) { p.lead -= 140; CHECK(!p60_no_use(&p, (uint32_t)p.lead - 20000u, VB)); }
    /* it begins again, and keeps what it knows of the game */
    p.aside = 5; p.run = 1800; p60_forget(&p); CHECK(!p.lead && !p.seen && !p.mark && p.aside == 5 && p.run == 1800);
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
        self.assertLess(max(r.lat for r in new), 63.5)                             # 3.75 refreshes, the hold before the submit gives up to 4
        old, new = self.both("24 fps")
        for a, b in zip(old, new): self.assertEqual((a.late, round(a.gen, 2)), (b.late, round(b.gen, 2))); self.assertAlmostEqual(a.lat, b.lat, delta=.5)
        old, new = self.both("own limiter")
        self.assertLessEqual(max(r.late for r in new), 1)                          # one thread and a limiter of 1/30 s: the look after two minutes (p60_let) costs one pair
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
                self.assertGreaterEqual(b.gen, a.gen - (.007 if what == "loading" else .005), (name, what))    # behind a stall, and once more after two minutes, some frames go alone (p60_let)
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
        self.assertIn("phase60_read()", io)
        self.assertIn('LOG_DIR "/phase60"', fn("static int phase60_read(void)     // no stdio"))
        self.assertIn("if ((g_phase60 = phase60_read()) != 0) STAGE(", MAIN)       # known before the first frame
        self.assertRegex(MAIN, r"static volatile int g_phase60; ")
        self.assertEqual(re.search(r"#define PLL_LATCH_US (\d+)u", MAIN)[1], re.search(r"#define P60_LATCH\s+(\d+)u", (SRC / "phase60.h").read_text(encoding="utf-8"))[1])
        hold = fn("static void lock_hold(int32_t handle, uint32_t flips)\n")
        self.assertRegex(hold, r"const int p60 = n == 2u && fits && ohz < 100u && !own && !there && ")   # never a game that is let go, nor one the player has locked below 30
        self.assertLess(hold.index("submit_hold_said(own, there, asked_us);"), hold.index("const int p60 ="))
        self.assertLess(hold.index("const int p60 ="), hold.index("if (free_run) {"))
        run = fn("static int phase60_can(void)") + fn("static int phase60_run(void)")
        for x in ("g_submit_free < 2", "g_pacefix", "pace_order != 1", "!free60_run()", "g_last_submit_enter_t > g_vo_last_submit_enter_t", "player_lock() >= 30"): self.assertIn(x, run)


SWITCH = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define LOG_DIR "/data/bb_probe"
static uint64_t now_us; static const char *file, *beta; static int g_is_neo;
static uint64_t sceKernelGetProcessTime(void) { return now_us; }
static int sceKernelOpen(const char *p, int f, int m) { (void)f; (void)m; return !strcmp(p, LOG_DIR "/phase60") && file ? 3 : -1; }
static int flag_fd_text(int fd, char *t, size_t cap) { if (fd < 0) return 0; snprintf(t, cap, "%s", file); return 1; }
static int beta_default(const char *n) { return beta && !strcmp(n, beta); }
#define lg(...) ((void)0)
static volatile int g_phase60;
"""


class TestRepairs(unittest.TestCase):
    """What a review found, each with the numbers it was found by. bad(): the same case on a copy of the source without the rule."""
    @classmethod
    def setUpClass(cls):
        cls.exe, cls.dirs = rig.build(), []

    @classmethod
    def tearDownClass(cls):
        for d in cls.dirs: shutil.rmtree(d, ignore_errors=True)

    def bad(self, *edits):
        """edits: (file, text, without it)"""
        root = pathlib.Path(tempfile.mkdtemp(prefix="phase60_")); self.dirs.append(root)
        to = root / "classic" / "source"
        shutil.copytree(SRC, to, ignore=lambda d, names: [n for n in names if (pathlib.Path(d) / n).is_dir() or (pathlib.Path(d) / n).stat().st_size > 3000000])
        for f, a, b in edits:
            t = (to / f).read_text(encoding="utf-8").replace("\r\n", "\n")
            self.assertEqual(t.count(a), 1, a)
            (to / f).write_text(t.replace(a, b), encoding="utf-8")
        return rig.build(root, keep=root / "exe")

    def go(self, exe, own, gpu, n=2400, first=1000, seed=1, jitter=(1.0, .5), canvas=4.4, tr=None, **kw):
        rnd = random.Random(seed)
        tr = tr or [(1e3 * max(.3, rnd.gauss(own, jitter[0])), 1e3 * max(.3, rnd.gauss(gpu, jitter[1]))) for _ in range(n)]
        o = {**dict(c1=canvas * 1e3, copy=1000, inject=0, latch=1.55, nbuf=2, phase_us=2500 * seed, phase60=1), **kw}
        r = rig.run(exe, 60, tr, **o)
        vb, last = {f: v for f, k, v, _ in r.shown if k == 0}, len(tr) - 40
        fr = [f for f in range(first, last) if f in vb and f - 1 in vb]
        r.fps = (last - first) / (r.game[last][1] - r.game[first][1]) * 1e6
        r.gen = sum(1 for f, k, _, _ in r.shown if k and first <= f < last) / (last - first)
        r.late = sum(vb[f] - vb[f - 1] > 2 for f in fr)
        r.lat = statistics.mean(o["phase_us"] + vb[f] * r.vb_us - (r.lag[f][0] * 1e3 if o.get("sub") else r.game[f][0]) for f in fr) / 1e3
        return r

    def test_no_room_for_a_canvas_in_every_frame(self):
        """34.4 ms on the GPU, two buffers: the game keeps its 30, as without the file. 20 + 20 when every frame waits for a canvas."""
        bad = self.bad(("phase60.h", "    if (p->slow < P60_ASIDE) return 0;\n", "    return 0;\n"))
        for own in (6, 20):
            old, new, was = self.go(self.exe, own, 30, phase60=0), self.go(self.exe, own, 30), self.go(bad, own, 30)
            self.assertGreater(new.fps, old.fps - .3)
            self.assertGreater(new.fps, 29.6)
            self.assertLess(new.lat, old.lat + 3)
            self.assertLess(was.fps, 23)
        r = self.go(self.exe, 6, 28, nbuf=3)                                       # 32.4 ms fit: nothing steps aside
        self.assertEqual((r.end["aside"], round(r.fps, 1), round(r.gen, 2)), (0, 30.0, 1.0))
        rnd = random.Random(5)                                                     # nor do long frames of the game's own, a loading nobody knows for one
        tr = [(rnd.uniform(20, 90) * 1e3, rnd.uniform(5, 25) * 1e3) if 1500 <= i < 1600 else (rnd.gauss(20, .7) * 1e3, rnd.gauss(23.6, .5) * 1e3) for i in range(3000)]
        r = self.go(self.exe, 0, 0, tr=tr, first=1640)
        self.assertEqual((r.end["aside"], r.late), (0, 0))

    def threads(self, exe, seed, **kw):
        return self.go(exe, 12, 8, n=3000, first=2000, seed=seed, canvas=3.5, sub=1, inject=120, nmid=1, inflight=3, **{**dict(depth=3, limit_us=33366.7), **kw})

    def test_frames_that_wait_for_the_thread_we_hold(self):
        """A main loop with a limiter of 30 and a queue in front of the thread that flips. What a stall leaves in the queue stays there under a hold: every frame
        waits 55 ms for its thread, and is seen 50 ms later. The first frames behind the stall show such a game, and it has the way of before."""
        late = lambda r: sum(x[2] - x[1] > 20 for x in r.lag[2000:2900]) / 900
        bad = self.bad(("phase60.h", "    if (p->ask) {", "    if (0) {"))
        for seed in (1, 2, 3):
            new, was, old = self.threads(self.exe, seed, stall_at=120, stall_us=380000), self.threads(bad, seed, stall_at=120, stall_us=380000), self.threads(self.exe, seed, stall_at=120, stall_us=380000, phase60=0)
            self.assertEqual((new.end["aside"], late(new)), (9, 0))
            self.assertLess(new.lat, old.lat + 1)
            self.assertGreater(late(was), .95)
            self.assertGreater(was.lat, new.lat + 35)
            r = self.threads(self.exe, seed, stall_at=120, stall_us=380000, limit_us=0)   # the main loop is as fast as it can: a later start is a gain there
            self.assertEqual(r.end["aside"], 0)
            self.assertLess(r.lat, self.threads(self.exe, seed, stall_at=120, stall_us=380000, limit_us=0, phase60=0).lat - 5)
            r = self.go(self.exe, 3, 2, seed=seed, stall_at=1200, stall_us=600000, first=1300)   # one thread
            self.assertEqual((r.end["aside"], r.late, round(r.gen, 2)), (0, 0, 1.0))

    def test_a_limiter_a_little_faster_than_the_display(self):
        """1/30 s against 33.37 ms, no stall in the whole start: the queue fills by itself, two minutes until it is seen. For ever without the second look."""
        bad = self.bad(("phase60.h", "    if (++p->since >= (p->maybe ? PACE_SPARE_RUN : P60_AGAIN << p->looks) && ", "    if (0 && "))
        k = dict(sub=1, inject=120, nmid=1, inflight=3, depth=3, limit_us=33333., n=6500, first=5000, canvas=3.5)
        new, was = (self.go(e, 12, 8, **k) for e in (self.exe, bad))
        self.assertEqual((new.end["aside"], was.end["aside"]), (9, 0))
        self.assertLess(new.lat, was.lat - 20)
        self.assertLess(sum(x[2] - x[1] > 20 for x in new.lag[5000:6400]), 14)
        self.assertEqual(self.go(self.exe, 6, 4, n=6500, first=5000, jitter=(2, 1)).end["aside"], 0)

    def test_a_later_start_that_makes_nothing_younger(self):
        """The same game without a stall: its queue is empty, the frames come by its own limiter, and every step of the head start only makes them wait longer."""
        bad = self.bad(("phase60.h", "    return p->idle >= 3u;\n", "    return 0;\n"))
        held = lambda r: statistics.mean(x[4] - x[3] for x in r.lag[8000:8900])      # the thread in our hook, ms
        for phase in (1300,):                                                       # it takes a head start under two refreshes, so not every start shows it
            new, was = (self.go(e, 12, 8, n=9000, first=8000, seed=1, phase_us=phase, canvas=3.5, sub=1, inject=120, nmid=1, inflight=3, depth=3, limit_us=33366.7) for e in (self.exe, bad))
            self.assertEqual((new.end["aside"], was.end["aside"]), (9, 0))
            self.assertLess(abs(new.lat - was.lat), 1.0)                            # it was no gain
            self.assertLess(held(new), 1)                                          # and the thread is held for nothing
            self.assertGreater(held(was), 25)
        for seed in range(1, 7):                                                    # one thread, and scenes that get lighter while the head start comes down
            rnd = random.Random(seed)
            tr = [(1e3 * max(.3, rnd.gauss(24 - 18 * min(1, max(0, i - 900) / 90) if seed & 1 else 24 if i < 960 else 6, .5)), 6e3) for i in range(2400)]
            self.assertEqual(self.go(self.exe, 0, 0, tr=tr).end["aside"], 0, seed)

    def test_frames_without_a_generated_one(self):
        """The governor's window without FG: the game is held at 30 there as ever. With a head start of more than two refreshes it ran at 60."""
        bad = self.bad(("main.c", "        if (!paired && due < was_due + 2u * vb_us) due = was_due + 2u * vb_us;", "        (void)was_due;"))
        for own in (3, 8, 14):
            new, was = (self.go(e, own, 6, n=1200, first=500, canvas=3.5, nbuf=3, off_from=400, off_to=9999) for e in (self.exe, bad))
            self.assertAlmostEqual(new.fps, 30.0, delta=.1)
            self.assertGreater(was.fps, 45)

    def test_a_monitor_that_wakes_late(self):
        """One look in 700 comes up to 16 ms late. The screen shows every pair in time: nothing is to be learnt from it."""
        bad = self.bad(("main.c", "            if (done <= p->sub && !canvas_release_blocked()) done = now;\n", ""),
                       ("main.c", "            if (!late && (int64_t)(done + P60_LATCH - p->rel_was) > p->room) done", "            if (0) done"))
        for own, gpu, canvas in ((3, 2, 2.0), (10, 8, 5.5)):
            k = dict(n=5000, first=2600, canvas=canvas, jitter=(.3, .2))
            want = self.go(self.exe, own, gpu, **k)
            new, was = (self.go(e, own, gpu, mon_lag_in=700, mon_lag=16000, **k) for e in (self.exe, bad))
            self.assertEqual((new.late, new.free[-1][1]), (0, 0))
            self.assertLess(new.lat, want.lat + 1)
            self.assertGreater(was.lat, want.lat + 4)
            self.assertGreater(was.free[-1][1], 2)                                  # "late by our hold", and not one was

    def test_the_longest_head_start(self):
        """2.75 refreshes: a rough game is no later than with the old hold's average. And a steady one that needs more than that gets it."""
        bad = self.bad(("phase60.h", "#define P60_TOP4   11u", "#define P60_TOP4   12u"))
        k = dict(n=3000, first=1400, jitter=(5.0, 2.0), nbuf=3)
        new, was = (self.go(e, 14, 11, **k) for e in (self.exe, bad))
        self.assertLess(new.lat, 63.0)
        self.assertGreater(was.lat, new.lat + 3)
        self.assertLess(max(x[0] for x in new.free), 46000)
        self.assertLess(self.go(self.exe, 27, 14, n=3000, first=1400, jitter=(.3, .3), nbuf=3).late, 5)

    def test_a_wait_has_an_end(self):
        """VideoOut's time 0.3 s ahead in one frame: three refreshes at the most. It was one wait for all of it."""
        bad = self.bad(("main.c", "        if (due > stop) due = stop;\n", ""))
        new, was = (self.go(e, 6, 5, ahead_at=1500, nbuf=3) for e in (self.exe, bad))
        self.assertLess(new.end["hold_us"], 50700)
        self.assertGreater(was.end["hold_us"], 80000)

    def test_a_display_that_is_behind_is_waited_for_asleep(self):
        bad = self.bad(("main.c", "        if (open || real > first) sceKernelUsleep(due - now < 500u ? (uint32_t)(due - now) : 500u);", "        if (open) sceKernelUsleep(due - now < 500u ? (uint32_t)(due - now) : 500u);\n        else if (real > first) cc_wait_until(sceKernelGetProcessTimeCounter() + (due - now > 1000u ? 1000u : due - now) * g_freq / 1000000ull);"))
        new, was, calm = self.go(self.exe, 6, 5, still_at=1500, still_us=900000), self.go(bad, 6, 5, still_at=1500, still_us=900000), self.go(self.exe, 6, 5)
        self.assertLess(new.end["spin_us"], calm.end["spin_us"] + 20000)
        self.assertGreater(was.end["spin_us"], new.end["spin_us"] + 100000)

    def test_a_refused_pair_is_no_stall(self):
        """One pair in 50 is refused: nothing steps aside, and the frame behind it is held as ever."""
        bad = self.bad(("main.c", "p60_let(p, stall,", "p60_let(p, !next,"))
        new, was = (self.go(e, 3, 2, drop=50, n=3000, first=1800, canvas=2.0, jitter=(.3, .2)) for e in (self.exe, bad))
        self.assertEqual((new.late, new.end["aside"], new.end["lost"]), (0, 0, 0))
        self.assertLess(new.lat, 31)
        self.assertGreater(was.lat, new.lat + 5)

    def test_pairs_come_back_where_no_hold_does(self):
        """The game is let go by the governor right behind a stall: no hold of ours counts the frames that go alone. They end all the same."""
        bad = self.bad(("main.c", "return g_p60.let && g_flips == g_p60.frame + 1u && phase60_run(); }", "return g_p60.let && phase60_run(); }"))
        new, was = (self.go(e, 3, 2, n=1600, first=1100, stall_at=1000, stall_us=500000, free_from=1001, free_to=9999) for e in (self.exe, bad))
        self.assertGreater(new.gen, .95)
        self.assertEqual(was.gen, 0)

    def test_the_plugins_own_default(self):
        """submit_hold "1" (OWN PACE), what a player has: a game of 30 with a queue is let go, no frame waits. A fast one is held again behind a stall, with its pairs."""
        r = self.go(self.exe, 12, 8, n=3000, first=2000, canvas=3.5, sub=1, inject=120, nmid=1, inflight=3, depth=3, limit_us=33366.7, submit_own=1, stall_at=120, stall_us=380000)
        self.assertLess(sum(x[2] - x[1] > 20 for x in r.lag[2000:2900]), 9)
        bad = self.bad(("main.c", "    if (g_submit_free) g_p60w.stall = 0; ", "    if (0) ; "))
        new, was = (self.go(e, 5, 4, n=1840, first=1501, submit_own=1, inject=120, stall_at=1500, stall_us=400000) for e in (self.exe, bad))
        self.assertGreater(new.gen, was.gen)                                       # OWN PACE has let it go already: not once more
        self.assertGreater(new.gen, .92)

    def test_a_menu_with_a_limiter(self):
        """One thread, 0.4 ms a frame, 30 by its own limiter, a stall: aside for half a minute, not for good. Behind it the game itself is played with PHASE60."""
        tr = [((.4 if i < 1500 else 8) * 1e3, 3e3) for i in range(5200)]
        r = self.go(self.exe, 0, 0, tr=tr, first=4200, stall_at=1200, stall_us=400000, limit_us=33366.7, limit_to=1500, canvas=3.5)
        self.assertEqual((r.end["aside"], r.late), (1, 0))
        self.assertLess(r.lat, 40)

    def test_a_scene_of_few_draws(self):
        """The loading detector is on for all of it (console: a menu of two draws a frame). The game is held, so it has to be measured: with that detector asked the
        head start stood at its longest to the end, 60 ms from the hand-over to the screen in every start, and the log said nothing."""
        bad = self.bad(("main.c", "p->rel && t0 - p->rel < PACE_FIRST_GAP;", "p->rel && t0 - p->rel < PACE_FIRST_GAP && !gv_loading_now();"))
        k = dict(n=2600, first=1700, inject=120, load=1, fast_at=0, fast_to=99999, stall_at=120, stall_us=700000, canvas=1.5, timer=1)
        new, was = (self.go(e, 6.5, 3, **k) for e in (self.exe, bad))
        self.assertLess(new.lat, 38)
        self.assertGreater(was.lat, 60)
        self.assertEqual((new.late, round(new.gen, 2)), (0, 1.0))

    def test_it_says_why_it_does_not_hold(self):
        exe = rig.build(keep=self.dirs[0] / "sayall" if self.dirs else None, say=True)
        for k, want in (({}, "it holds the game"), (dict(submit_own=1, limit_us=33366.7), "keeps the pace by itself"), (dict(stop_from=600), "the canvas has stopped"), (dict(hz50=1), "50 Hz"),
                        (dict(two_at=600), "two threads"), (dict(pacefix=0), "is fixed"), (dict(fps_lock=20), "a lock under 30"), (dict(off_from=500, off_to=900, free_from=500, free_to=900), "no pairs are asked for")):
            r = rig.run(exe, 60, [(8e3, 5e3)] * 1200, **{**dict(c1=3500, copy=1000, inject=0, latch=1.55, nbuf=2, phase_us=2500, phase60=1), **k})
            said = [l for _, l in r.said if "PHASE60: " in l and "(frame" in l]
            self.assertTrue(any(want in l for l in said), (k, said))
            self.assertLess(len(said), 9, k)
        self.assertFalse([l for _, l in rig.run(exe, 60, [(8e3, 5e3)] * 300, c1=3500, copy=1000, inject=0).said if "PHASE60" in l])

    def test_a_game_that_waits_for_its_buffer(self):
        """Two buffers, and the processor waits until one leaves the screen: down to two refreshes the own time falls with the head start. Under them the gain begins."""
        bad = self.bad(("phase60.h", " || p->lead > 2 * (int64_t)vb_us) {", ") {"))
        new, was = (self.go(e, 4, 3, n=3600, first=2600, cpu_wait=1, canvas=3.5) for e in (self.exe, bad))
        self.assertEqual((new.end["aside"], was.end["aside"]), (0, 9))
        self.assertLess(new.lat, was.lat - 10)

    def test_a_picture_that_stood_longer(self):
        """A game of 14 fps: what is due is counted from the refresh the flips get, not from the picture before, which has stood for up to five. Seen in the log."""
        bad = self.bad(("main.c", "g_p60w.lat += real > p->rel ? real - p->rel : 0u;", "g_p60w.lat += was + 2u * vb_us - p->rel;"))
        def log(root):
            r = rig.run(rig.build(root, keep=self.dirs[0] / ("say" + root.name), say=True), 60, [(70e3, 4e3)] * 900, c1=3500, copy=1000, inject=0, latch=1.55, nbuf=2, phase_us=2500, phase60=1)
            vb = {f: v for f, k, v, _ in r.shown if k == 0}
            real = statistics.mean(2500 + vb[f] * r.vb_us - r.game[f][0] for f in range(500, 850)) / 1e3
            return [abs(float(m[1]) - real) for _, l in r.said for m in [re.search(r"on screen ([\d.]+) ms \|", l)] if m][-1]
        self.assertLess(log(rig.ROOT), 9)
        self.assertGreater(log(self.dirs[-1]), 15)

    def test_a_display_of_50(self):
        """The plugin takes it for 60 Hz: PHASE60 is out, the same pictures as without the file."""
        bad = self.bad(("main.c", "refresh_period_q8() < 18000u << 8 && ", ""))
        k = dict(n=1500, sub=1, inject=120, nmid=1, inflight=3, depth=3, limit_us=33333.3, stall_at=120, stall_us=380000, hz50=1)
        old, new, was = self.go(self.exe, 12, 8, phase60=0, **k), self.go(self.exe, 12, 8, **k), self.go(bad, 12, 8, **k)
        self.assertEqual(old.shown, new.shown)
        self.assertNotEqual(old.shown, was.shown)

    def test_back_from_another_way(self):
        """The governor had the game for 200 frames: no stall, so every frame behind it has its pair. And a canvas that has stopped (HDR): held at 30 across a hitch."""
        bad = self.bad(("main.c", "stall = g_p60w.stall ||", "stall = !p->rel || t0 - p->rel >= PACE_FIRST_GAP ||"))
        new, was = (self.go(e, 5, 4, n=1300, first=1201, free_from=1000, free_to=1200, off_from=1000, off_to=1200) for e in (self.exe, bad))
        self.assertGreater(new.gen, was.gen + .03)
        self.assertGreater(new.gen, .98)
        bad = self.bad(("main.c", "&& !cv_stop_why && !cv_fault ", ""))
        fps = lambda e: (lambda r: 6e6 / (r.game[1307][1] - r.game[1301][1]))(self.go(e, 5, 4, n=1500, off_from=900, off_to=9999, stop_from=900, stall_at=1300, stall_us=300000))
        self.assertLess(fps(self.exe), 31)
        self.assertGreater(fps(bad), 40)

    def test_flips_from_two_threads(self):
        bad = self.bad(("main.c", "if (other) g_p60w.two = 1; else", "if (!other)"), ("main.c", "g_p60w.in, __ATOMIC_ACQUIRE)) g_p60w.two = 1;", "g_p60w.in, __ATOMIC_ACQUIRE)) g_p60w.at = 0ull;"))
        old, new, was = self.go(self.exe, 5, 4, two_at=1200, first=1400, phase60=0), self.go(self.exe, 5, 4, two_at=1200, first=1400), self.go(bad, 5, 4, two_at=1200, first=1400)
        self.assertGreater(new.free[1100][0], 0)
        self.assertEqual(len({x[0] for x in new.free[1400:]}), 1)                   # the head start stands still: nothing of it runs any more
        self.assertAlmostEqual(new.fps, old.fps, delta=.2)
        self.assertGreater(was.end["hold_us"], 0)

    def test_the_file_in_the_middle_of_a_frame(self):
        """The way is asked once a frame. Else the old one has not held this frame any more, and the new one does not either."""
        bad = self.bad(("main.c", "{ return g_p60w.on && g_submit_free < 2", "{ return phase60_can() && g_submit_free < 2"))
        dt = lambda e: (lambda r: (r.game[1201][1] - r.game[1200][1]) / 1e3)(self.go(e, 5, 4, p60_mid=1200, p60_to=0))
        self.assertGreater(dt(self.exe), 25)
        self.assertLess(dt(bad), 15)

    def test_the_switch(self):
        """No file: off, and on as a beta default once its name is in the list, which BETAHEAL empties after a crash. Then never on a PS4 Pro. The file decides."""
        fn = rig.func(MAIN, "static int phase60_read(void)     // no stdio") + "\n" + rig.func(MAIN, "static void phase60_io(void)   // PHASE60's switch, live")
        main = SWITCH + "\nstatic int beta_flag_eff(const char *t, int def, int zero_off)\n" + rig.block(MAIN, "static int beta_flag_eff(const char *t, int def, int zero_off)\n{").split("\n", 1)[1] + "\n" + fn + r"""
int main(void)
{
    static const struct { const char *file, *beta; int neo, on; } c[] = { {0, 0, 0, 0}, {"1", 0, 0, 1}, {"0", 0, 0, 0}, {0, "phase60", 0, 1}, {0, "two_canvas", 0, 0}, {"0", "phase60", 0, 0},
                                                                          {"off", "phase60", 0, 0}, {0, "phase60", 1, 0}, {"1", "phase60", 1, 1}, {0, "phase60", 0, 1} };
    for (unsigned i = 0; i < sizeof(c) / sizeof(c[0]); i++) {
        file = c[i].file; beta = c[i].beta; g_is_neo = c[i].neo; now_us += 3000000u; phase60_io();
        if (g_phase60 != c[i].on) { printf("case %u: %d\n", i, g_phase60); return 1; }
    }
    return 0;
}
"""
        for text, ok in ((main, True), (main.replace("g_is_neo <= 0 && beta_default", "beta_default"), False), (main.replace('g_is_neo <= 0 && beta_default("phase60")', "0"), False)):
            with tempfile.TemporaryDirectory() as td:
                c, exe = pathlib.Path(td) / "sw.c", pathlib.Path(td) / "sw.exe"
                c.write_text(text, encoding="utf-8")
                subprocess.run(["clang", "-O1", "-w", str(c), "-o", str(exe)], check=True)
                self.assertEqual(subprocess.run([str(exe)], capture_output=True, timeout=20).returncode == 0, ok)


if __name__ == "__main__":
    unittest.main()
