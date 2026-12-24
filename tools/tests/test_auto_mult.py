#!/usr/bin/env python3
"""Multiplier "Auto" (auto_mult.h, main.c auto_mult_frame): the smallest multiplier that fills the display.

The real pacing code on the virtual console of cadence_rig.py, closed loop: the game sends its GPU work with the flip and
waits for it, the canvas costs what the console logs say (x2 6.9, x3 9, x4 11.1 ms; 0.9 / 3 / 5.6 of them writing).
1. Steady games: x2 while it holds 60, else x3 while it holds 40, else x4, within 2 s, and the display is full.
2. Swings, steps and short loads: the display stays full; a try of a smaller multiplier that did not last is not repeated
   within a minute, so there is no switching to and fro.
3. A limiter in the game, a lock of the player, the output at 100 Hz, GPU work that began before the flip.
4. The load of a real session (fixtures/auto_mult_load.txt, half a second a number).
5. The steps of auto_mult_step alone: pauses, the remembered miss, a hand-picked multiplier is only watched.

  python test_auto_mult.py [--table]
"""
import math
import pathlib
import random
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cadence_rig as rig   # noqa: E402

LOAD = pathlib.Path(__file__).resolve().parent / "fixtures" / "auto_mult_load.txt"
COST = dict(nmid=3, c1=6870, c2=9000, c3=11100, w1=900, w2=3000, w3=5600)


FRAME = r"""
#include <stdio.h>
#include "auto_mult.h"
#define FG_MULT_AUTO 5
#define CV_GOV_FULL 0u
#define CV_GOV_CHEAP 2u
static void lg(const char *f, ...) { (void)f; }
static struct { int fg_mult, render_mode, fps_lock; } g_cfg = { 4, 0, 60 };
static int g_out_hz = 120, plan, g_nmid = 3, g_hfr_60_regime, cv_need_cold, resets; static uint64_t now = 5000000;
static uint32_t cv_gov_meas_backoff, c236; static uint32_t cv_gov_c236_route(void) { return c236; }
static int net; static int cv_gov_net_lost(void) { return net; }
static uint32_t g_flips, g_vo_submit_flips;
static uint32_t cv_gov_tier, cv_gov_nm_cap, cv_gov_more, g_cv_ready_us[4], cv_lp_fence_us, cv_lp_frame_us = 9000, g_cpu_ema_us = 9000, g_am_most = 2;
static AutoMult g_am;
static int slotplan_on(void) { return plan; }
static int player_lock(void) { return g_cfg.fps_lock; }
static uint32_t vblank_period_us(void) { return 8342u; }
static uint64_t sceKernelGetProcessTime(void) { return now; }
static void cv_gov_reset(void) { resets++; cv_gov_tier = 0; cv_gov_nm_cap = 0; }
static uint32_t fg_eff_mult_now(void)
{
    uint32_t m = g_cfg.fg_mult == FG_MULT_AUTO ? g_am.mult : (uint32_t)g_cfg.fg_mult;
    return m < 2u ? 2u : m > (uint32_t)g_nmid + 1u ? (uint32_t)g_nmid + 1u : m;
}
@FN@
#define CHECK(c) do { if (!(c)) { printf("line %d: %s (x%u)\n", __LINE__, #c, g_am.mult); return 1; } } while (0)
static void run(int n, uint32_t dt) { while (n--) { now += dt; g_flips++; auto_mult_frame(dt); } }
int main(void)
{
    run(50, 33400); cv_gov_tier = 3; run(50, 33400); CHECK(!resets && cv_gov_tier == 3);       /* a verdict stands while nothing changes */
    now += 3000000; run(1, 33400); CHECK(resets == 1 && cv_gov_tier == 0 && cv_need_cold);     /* FG off and on */
    cv_gov_tier = 3; run(5, 33400); g_cfg.render_mode = 3; run(1, 33400); CHECK(resets == 2);  /* another render size */
    cv_gov_nm_cap = 1; run(5, 33400); g_cfg.fg_mult = 3; run(1, 33400); CHECK(resets == 3 && !cv_gov_nm_cap);   /* another multiplier */
    /* on the full tier too, since 23.12: its pause and what it has found are about the picture before. No copy frame for it */
    cv_need_cold = 0; now += 3000000; run(5, 33400); CHECK(resets == 4 && !cv_need_cold);
    g_flips += 20; run(5, 33400); CHECK(resets == 5);                                          /* FG off for less than two seconds */
    cv_gov_tier = 1; g_cfg.fps_lock = 40; run(1, 33400); CHECK(resets == 6 && cv_gov_tier == 0 && cv_need_cold); g_cfg.fps_lock = 60; run(1, 33400);
    cv_gov_tier = 1; g_nmid = 2; run(1, 33400); CHECK(resets == 7 && cv_gov_tier == 1);        /* x3 picked and running: nothing has changed */
    g_nmid = 1; run(1, 33400); CHECK(resets == 8 && cv_gov_tier == 0); g_nmid = 3; run(1, 33400);   /* fewer buffers: another multiplier runs */
    g_am = (AutoMult){ 0 };
    CHECK(!cv_gov_more && g_am_most == 2);
    g_cfg.fg_mult = FG_MULT_AUTO; g_am.mult = 0; run(80, 22000); CHECK(g_am.mult == 3 && g_am_most == 3 && cv_gov_more);
    g_nmid = 2; run(1, 25000); CHECK(!cv_gov_more);                                            /* no buffer for more: the governor's turn */
    g_nmid = 3; run(200, 40000); CHECK(g_am.mult == 4 && !cv_gov_more && g_am_most == 4);
    g_out_hz = 60; run(5, 33400); CHECK(!cv_gov_more);
    /* 120 -> 100 Hz: there is no x4, and nobody says that its memory is missing */
    g_out_hz = 100; run(1, 40000); CHECK(g_am.mult == 3 && !cv_gov_more); g_out_hz = 120;
    /* a scene for x4 with buffers for x2 only, then a light one: x2 is all it wants */
    g_nmid = 1; g_am.mult = 2; run(100, 40000); CHECK(g_am.mult == 4); run(300, 40000); CHECK(g_am.mult == 4); g_cv_ready_us[1] = 14000; run(900, 16700); CHECK(g_am.mult == 2);
    /* the same when x2 has no time to spare, 17.2 ms of 16.7: it holds, so nothing is missing. And that is no try of a smaller one */
    g_am.mult = 2; run(100, 40000); CHECK(g_am.mult == 4); g_cv_ready_us[1] = 17200; run(900, 17200); CHECK(g_am.mult == 2 && !g_am.up_t);
    g_nmid = 2; g_am.mult = 3; run(100, 40000); CHECK(g_am.mult == 4); g_cv_ready_us[2] = 24700; run(700, 25026); CHECK(g_am.mult == 3 && !g_am.up_t);
    run(60, 40000); CHECK(g_am.mult == 4 && !g_am.fails); g_cv_ready_us[2] = 0; g_nmid = 3;
    /* 55 fps at x2: the cheaper tier is asked for, for 5 s; not when it was tried, is no cheaper, or could not do it */
    #define X2() do { g_am = (AutoMult){ 0 }; g_am.mult = 2; cv_gov_tier = cv_gov_meas_backoff = 0; cv_lp_frame_us = 7000; g_cv_ready_us[1] = 18100; } while (0)
    X2(); run(70, 18200); CHECK(g_am.mult == 2 && cv_gov_more == 2);
    cv_gov_tier = 1; run(40, 16700); CHECK(g_am.mult == 2 && cv_gov_more == 1);                /* it holds 60 now */
    X2(); run(400, 18200); CHECK(g_am.mult == 3 && cv_gov_more == 1);
    X2(); cv_gov_meas_backoff = 1; run(90, 18200); CHECK(g_am.mult == 3);                      /* the governor waits after a try: x3 at once */
    X2(); c236 = 1; run(90, 18200); CHECK(g_am.mult == 3); c236 = 0;
    X2(); net = 1; run(90, 18200); CHECK(g_am.mult == 3); net = 0;                             /* the cheaper tier has no net, x3 has */
    X2(); g_cv_ready_us[1] = 22000; run(70, 22000); CHECK(g_am.mult == 3);
    X2(); run(1, 16700); int r0 = resets; cv_gov_tier = 1; run(90, 18200); CHECK(g_am.mult == 3 && resets > r0 && cv_gov_tier == 0);   /* x3 is judged from the top */
    /* a lock under the 60 fps class: x4 from the first frame, and the 60 -> 120 state is left alone */
    X2(); g_hfr_60_regime = 0; g_cfg.fps_lock = 30; run(1, 16700); CHECK(g_am.mult == 4 && !g_hfr_60_regime); g_cfg.fps_lock = 60;
    g_am.mult = 2; g_hfr_60_regime = 0; run(1, 16700); CHECK(g_hfr_60_regime == 1);   /* Auto's x2 are pairs of two refreshes */
    return 0;
}
"""


class Play:
    """gpu(t): the game's GPU time in ms at second t; the frames are found by three passes over the time axis."""

    def __init__(self, exe, gpu, secs, cpu=0.5, sd=0.35, limit=0.0, hz=120, inflight=1, **kw):
        n = int(secs * 62)
        t = [i / 60 for i in range(n)]
        for _ in range(3):
            r = random.Random(3)
            tr = [(1e3 * max(.1, cpu + r.gauss(0, .1)), 1e3 * max(.5, gpu(x) + r.gauss(0, sd))) for x in t]
            self.r = rig.run(exe, hz, tr, mult=5, inflight=inflight, **{**COST, **kw}, **({"limit_us": limit} if limit else {}))
            t = [(g[1] - self.r.game[0][1]) / 1e6 for g in self.r.game]
        last = max(i for i in range(n) if t[i] <= secs)
        self.mult = [g[3] for g in self.r.game[:last]]
        self.steps = [(t[i], self.mult[i - 1], self.mult[i]) for i in range(1, last) if self.mult[i] != self.mult[i - 1]]
        self.m = rig.metrics(self.r, 200, last - 2)
        self.fps, self.pics = self.m["fps"], self.m["pics"]
        self.text = f"{self.fps:.1f} + {self.pics - self.fps:.1f}, {' '.join(f'{a:.1f}:x{c}' for a, _, c in self.steps)}"


def at(fps):                     # GPU time of a game that makes fps with x2
    return 1e3 / fps - 6.87 - 0.3


def swing(lo, hi, per):
    return lambda t: at((lo + hi) / 2 + (hi - lo) / 2 * math.sin(2 * math.pi * t / per))


def load(fps, every, length, ms):
    return lambda t: at(fps) + (ms if t > 5 and t % every < length else 0)


class TestAutoMult(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.exe = rig.build()

    def calm(self, p, what, pics=117.0):
        """The display is full, and after a smaller multiplier that did not last a minute the next one comes a minute later."""
        self.assertGreater(p.pics, pics, what + ": " + p.text)
        tries = [(t, next((u for u, a, b in p.steps if u > t and b > a), 1e9)) for t, a, b in p.steps if b < a]
        for (t0, end), (t1, _) in zip(tries, tries[1:]):
            if end - t0 < 60:
                self.assertGreater(t1 - end, 9.5 if len([1 for x, e in tries if x < t1 and e - x < 60]) == 0 else 59.0, what + ": " + p.text)

    def test_steady_games(self) -> None:
        for gpu, want in ((5, 2), (8, 2), (9, 2), (11, 3), (13, 3), (15.5, 3), (18, 4), (19.6, 4), (21, 4)):
            p = Play(self.exe, lambda t, g=gpu: g, 40)
            self.assertEqual(p.mult[-1], want, f"{gpu} ms: {p.text}")
            self.assertLessEqual(len(p.steps), 1, f"{gpu} ms: {p.text}")
            self.assertTrue(not p.steps or p.steps[0][0] < 2.0, f"{gpu} ms: {p.text}")
            self.assertGreater(p.pics, 118.4, f"{gpu} ms: {p.text}")

    def test_no_switching_to_and_fro(self) -> None:
        for name, gpu in {"30-40 fps, 6 s": swing(30, 40, 6), "40-60 fps, 6 s": swing(40, 60, 6), "40-60 fps, 20 s": swing(40, 60, 20),
                          "40-60 fps, 60 s": swing(40, 60, 60), "50-65 fps, 6 s": swing(50, 65, 6), "57 fps": lambda t: at(57),
                          "45 / 62 fps, 20 s each": lambda t: at(62 if t % 40 < 20 else 45), "short loads": load(62, 10, .3, 12),
                          "long loads": load(62, 20, 1.5, 12), "loads at 45 fps": load(45, 15, 1, 15)}.items():
            p = Play(self.exe, gpu, 240)
            self.assertLessEqual(len(p.steps), 9, name + ": " + p.text)
            self.calm(p, name, 113.0 if name.startswith("30") else 117.0)

    def test_a_cheaper_tier_before_x3(self) -> None:
        """A game x2 just misses 60 with: the governor's cheaper tier (here: half the canvas time) makes 60 + 60, x3 would be 40 + 80."""
        for vout in (0, 1):
            for gpu, want in ((8.0, 2), (10.5, 2), (12.0, 2), (14.5, 3)):
                p = Play(self.exe, lambda t, g=gpu: g, 60, lite=0.5, vout=vout)
                self.assertEqual(p.mult[-1], want, f"{gpu} ms, vout {vout}: {p.text}")
                self.assertGreater(p.pics, 117.0, f"{gpu} ms, vout {vout}: {p.text}")
                self.assertAlmostEqual(p.fps, 119.88 / want, delta=1.7, msg=f"{gpu} ms, vout {vout}: {p.text}")   # the probes of tier 0

        # with the game's vectors only the full tier has the net: x3 with it comes before x2 without
        p = Play(self.exe, lambda t: 10.5, 30, lite=0.5, net=1)
        self.assertEqual((p.mult[-1], len(p.steps)), (3, 1), p.text)

    def test_no_pacer_in_front_of_the_submit(self) -> None:
        """pace_order 2, copies for 2-buffer games: the flip queue holds the game and no pacer notes when it was let go. The game's own time stood
        still at that of the heaviest scene, and Auto never came down again."""
        for vout in (0, 1):
            for heavy, light in ((18.0, 5.0), (21.0, 6.0)):
                p = Play(self.exe, lambda t, h=heavy, g=light: h if t < 15 else g, 60, pace_order=2, vout=vout)
                self.assertEqual(p.mult[-1], 2, f"{heavy} -> {light} ms, vout {vout}: {p.text}")

    def test_a_lighter_scene_is_found(self) -> None:
        p = Play(self.exe, lambda t: at(40) if t < 40 else 5.0, 80)
        self.assertEqual(p.mult[-1], 2, p.text)
        self.assertLess(next(t for t, _, b in p.steps if b == 2), 46.0, p.text)

    def test_limits_of_the_game_and_the_player(self) -> None:
        for limit, want in ((60, 2), (50, 3), (45, 3), (40, 3), (30, 4)):
            p = Play(self.exe, lambda t: 6.0, 200, limit=1e6 / limit)
            self.assertEqual(p.mult[-1], want, f"limiter {limit}: {p.text}")
            self.calm(p, f"limiter {limit}")
            if limit in (30, 40):                             # one try is enough to know a limiter at the pair's own rate
                self.assertLessEqual(len(p.steps), 3, f"limiter {limit}: {p.text}")
        for lock, want in ((60, 2), (55, 3), (45, 3), (40, 3), (35, 4), (30, 4)):
            p = Play(self.exe, lambda t: 6.0, 60, fps_lock=lock)
            self.assertEqual((p.mult[-1], len(p.steps)), (want, 0), f"lock {lock}: {p.text}")   # known from the first frame (it was one step, after 1.2 s)
            self.assertGreater(p.pics, 118.4, f"lock {lock}: {p.text}")
        for gpu, want in ((8, 2), (15, 3), (20, 3)):
            p = Play(self.exe, lambda t, g=gpu: g, 40, hz=100)
            self.assertEqual(p.mult[-1], want, f"100 Hz, {gpu} ms: {p.text}")
            self.assertGreater(p.pics, 98.5, f"100 Hz, {gpu} ms: {p.text}")
        for vout in (0, 1):
            for gpu in (12, 18):
                self.calm(Play(self.exe, lambda t, g=gpu: g, 200, cpu=8, early=1, inflight=2, vout=vout), f"GPU work early, {gpu} ms, vout {vout}", 105.0)

    def test_a_real_session(self) -> None:
        v = [float(x) for x in LOAD.read_text().split()]
        p = Play(self.exe, lambda t: v[min(len(v) - 1, int(t * 2))], len(v) / 2, sd=0.0)
        self.calm(p, "session")
        self.assertLessEqual(len(p.steps), 9, p.text)

    def test_fewer_buffers(self) -> None:
        p = Play(self.exe, lambda t: 19.6, 30, nmid=2)
        self.assertEqual(p.mult[-1], 3, p.text)               # it wants x4 and runs what there are buffers for
        self.assertEqual(Play(self.exe, lambda t: 19.6, 30, nmid=1).mult[-1], 2)

    def test_the_frame_step(self) -> None:
        """main.c auto_mult_frame: what a changed setting, or FG off and on, does to the verdicts of the budget governor."""
        main = (rig.ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8")
        src = FRAME.replace("@FN@", rig.func(main, "static void auto_mult_frame("))
        with tempfile.TemporaryDirectory() as td:
            c, exe = pathlib.Path(td) / "frame.c", pathlib.Path(td) / "frame.exe"
            c.write_text(src, encoding="utf-8")
            subprocess.run(["clang", "-O1", "-Wall", "-Werror", "-Wno-unused-function", "-I", str(rig.ROOT / "classic" / "source"), str(c), "-o", str(exe)], check=True)
            p = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stdout)

    def test_the_steps(self) -> None:
        src = r"""
#include <stdio.h>
#include "auto_mult.h"
#define CHECK(c) do { if (!(c)) { printf("line %d: %s (x%u, %.1f s, fails %u, room %u)\n", __LINE__, #c, a.mult, now / 1e6, a.fails, a.room); return 1; } } while (0)
static AutoMult a; static uint64_t now = 1000000;
/* seconds of a game that needs g us without the canvas, which costs 6900 / 9000 / 11200 us; the pairs hold it */
static void run(double s, uint32_t g, int picked, uint32_t mult)
{
    static const uint32_t c[5] = { 0, 0, 6900, 9000, 11200 };
    for (uint64_t e = now + (uint64_t)(s * 1e6); now < e;) {
        uint32_t m = picked ? mult : a.mult ? a.mult : 2u, need = g + c[m], dt = need > m * 8342u ? need : m * 8342u;
        now += dt;
        AutoIn in = { now, dt, need + 500u, need + 500u, 500u, c[m], 8342u, m, 4u, 2u };
        auto_mult_step(&a, &in, picked);
    }
}
int main(void)
{
    run(0.9, 8000, 0, 0); CHECK(a.mult == 2 && !a.room);
    run(1.3, 15300, 0, 0); CHECK(a.mult == 3);                       /* 45 fps: two looks */
    run(9, 8000, 0, 0); CHECK(a.mult == 3 && a.room == 2);           /* room for x2, the pause is not over */
    run(2, 8000, 0, 0); CHECK(a.mult == 2 && a.up_t);
    run(1, 13000, 0, 0); CHECK(a.mult == 3 && a.fails == 1);         /* it does not hold: one look is enough */
    run(55, 8900, 0, 0); CHECK(a.mult == 3);
    run(8, 8900, 0, 0); CHECK(a.mult == 2);                          /* a minute later */
    run(1, 11000, 0, 0); CHECK(a.mult == 3 && a.fails == 2);         /* missed by 1.2 ms */
    run(100, 8900, 0, 0); CHECK(a.mult == 3 && a.room == 2);         /* two minutes now */
    run(4, 7000, 0, 0); CHECK(a.mult == 2);                          /* lighter by more than the miss: at once */
    run(61, 8000, 0, 0); CHECK(a.mult == 2 && !a.fails);             /* it has lasted: forgotten */
    run(0.4, 60000, 0, 0); run(3, 8000, 0, 0); CHECK(a.mult == 2);   /* a hitch */
    run(3, 30000, 0, 0); CHECK(a.mult == 4);                         /* straight to x4 */
    run(12, 14000, 0, 0); CHECK(a.mult == 3);                        /* and back to the smallest there is room for */
    AutoMult y = { 0 }; a = y; a.mult = 4;                           /* x2 ran for 25 s, then a level loads: no limiter, a minute and not 8 */
    run(12, 9000, 0, 0); CHECK(a.mult == 2 && a.up_t);
    run(25, 9000, 0, 0); CHECK(a.mult == 2 && a.up_t);
    run(1.5, 38000, 0, 0); CHECK(a.mult > 2 && a.fails == 1);
    run(75, 9000, 0, 0); CHECK(a.mult == 2);
    AutoMult z = { 0 }; a = z;                                       /* picked by hand: only the room */
    run(20, 5000, 1, 4); CHECK(a.mult == 4 && a.room == 2);
    run(20, 14000, 1, 4); CHECK(a.mult == 4 && a.room == 3);
    run(20, 19600, 1, 4); CHECK(a.mult == 4 && a.room == 0);
    run(20, 30000, 1, 3); CHECK(a.mult == 3);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as td:
            c, exe = pathlib.Path(td) / "steps.c", pathlib.Path(td) / "steps.exe"
            c.write_text(src, encoding="utf-8")
            subprocess.run(["clang", "-O1", "-Wall", "-Werror", "-Wno-unused-function", "-I", str(rig.ROOT / "classic" / "source"), str(c), "-o", str(exe)], check=True)
            p = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stdout)


if __name__ == "__main__":
    unittest.main()
