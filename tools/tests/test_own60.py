#!/usr/bin/env python3
"""A game of 60 that loaded slowly is not held at 30 for the whole session (own60, main.c).

Frame 120 decides once whether a game makes 60 by itself. LOG_DIR/own60-<TITLE> keeps the answer of a pause of the pairs, a second long, in which
the game's own rate decides (cls60.h). The real own60 functions, cls60_tick and fg60_step of main.c against a model game, one step per window of half a second.

  python tools/tests/test_own60.py
"""
import pathlib
import subprocess
import tempfile
import unittest

import test_beta_heal as B

M = B.read("main.c")
SRC_DIR = B.ROOT / "classic" / "source" if hasattr(B, "ROOT") else pathlib.Path(__file__).resolve().parents[2] / "classic" / "source"
OWN = B.between(M, "#define OWN60_LOOKS", "static int from60_on(void)")
TICK = B.between(M, "static void cls60_tick(", "static void tick(uint32_t n, uint32_t handle")
FG60 = B.between(M, "#define FG60_START_X10", "/* end fg60 core */")

SRC = B.STUBS.replace("static int g_beta_exp_off = 0;", "") + r"""
#include <stdlib.h>
#define INJECT_AFTER_FLIPS 120
#define VN_LADDER_NATIVE_60 0
#define FR60_FREE_X10 480u
#define C60_HOLD_BIT 4
#define vn_event(...) ((void)0)
static char g_log_[8192];
#define lg(...) snprintf(g_log_ + strlen(g_log_), sizeof(g_log_) - strlen(g_log_), __VA_ARGS__)
""" + FG60 + r"""
#include "cls60.h"
static int g_cls60, g_cls60_native, g_detected_60fps, g_inject_on = 8, g_canvas_mode = 1, g_mbuf_state = 1, g_fg_off, g_menu_open, g_auto_route = 1, g_game_flip_rate;
static int g_fg60_hold, g_out_hz = 60, g_mem_hibernating, g_st_fg_on, g_forcefg_seen;
static struct { int framegen; } g_cfg = { 1 };
static uint32_t g_cpu_ema_us = 1000u, g_osd_real_fps_x10;
static int g_fg60_left, g_late60_30_wins; static char g_inert_reason[64]; static void gv_start(int on) { (void)on; }
static int g_hfr; static int g_from60;
static int hfr_allows_60fps_fg(void) { return g_hfr; }
static int fg_forced(void) { return 0; }
static int lock_keeps60(uint32_t w) { (void)w; return 0; }
static void hz_sync_flip_rate_hw(void) {}
static int native60_blocks_fg(void) { return g_detected_60fps && !g_hfr; }
static int native60_take(void) { g_detected_60fps = 1; g_fg60_left = 1; return 1; }
""" + OWN + TICK + r"""
static int g_looks, g_changes; static fg60_t f60; static uint32_t g_sm;
static void game(uint32_t own10, int from, int to)      /* windows; own10: what the game makes alone */
{
    for (int i = from; i < to; i++) {
        const int pairs = !g_detected_60fps && !g_fg60_hold;
        const uint32_t r = pairs && own10 > 300u ? 300u : own10, n = 121u + (uint32_t)i * 20u;
        g_st_fg_on = pairs; g_osd_real_fps_x10 = r;
        const int was = g_fg60_hold, off = g_detected_60fps || g_fg60_hold;
        g_sm = g_sm ? (g_sm + r) / 2u : r;
        const int fa = g_canvas_mode ? fg60_step(&f60, !g_detected_60fps && !g_hfr, g_sm, r) : FG60_NONE;      /* as tick(): in front of cls60_tick */
        if (fa == FG60_HOLD) g_fg60_hold |= 1;
        else if (fa == FG60_RESUME) g_fg60_hold &= ~1;
        else if (fa == FG60_LEAVE) { g_detected_60fps = 1; g_fg60_left = 1; g_fg60_hold &= ~1; }
        if (g_cls60 && n > INJECT_AFTER_FLIPS) cls60_tick(r / 10.0, r, n);
        own60_watch(r, n);
        own60_note();
        own60_io();
        g_looks += !was && g_fg60_hold;
        g_changes += off != (g_detected_60fps || g_fg60_hold);
    }
}
static void own60_write(char c) { g_own60_known = -1; own60_say(c == '1'); own60_io(); g_own60_known = -1; }
static void load(void) { if (own60_known()) g_cls60 |= 8; }
int main(void) { SCENARIO; printf("60=%d looks=%d note=%d hold=%d\n", g_detected_60fps, g_looks, own60_read(), g_fg60_hold); return 0; }
"""


def run(sc: str) -> str:
    with tempfile.TemporaryDirectory() as d:
        c = pathlib.Path(d) / "t.c"
        c.write_text(SRC.replace("SCENARIO", sc), encoding="utf-8")
        exe = pathlib.Path(d) / "t"
        r = subprocess.run([B.cc(), "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused", "-I", str(B.OVERLAY), "-I", str(SRC_DIR), str(c), "-o", str(exe)],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return subprocess.run([str(exe)], capture_output=True, text=True, timeout=30).stdout.strip()


class TestOwn60(unittest.TestCase):
    def test_a_native_start_is_remembered(self) -> None:
        self.assertEqual(run("load(); g_detected_60fps = 1; game(599u, 0, 100)"), "60=1 looks=0 note=1 hold=0")

    def test_not_before_20_seconds_and_not_a_slow_one(self) -> None:
        self.assertEqual(run("g_detected_60fps = 1; game(599u, 0, 39)"), "60=1 looks=0 note=-1 hold=0")
        self.assertEqual(run("g_detected_60fps = 1; game(450u, 0, 200)"), "60=1 looks=0 note=-1 hold=0")

    def test_a_slow_load_does_not_keep_it_at_30(self) -> None:
        self.assertEqual(run("own60_write('1'); load(); game(599u, 0, 30)"), "60=1 looks=1 note=1 hold=0")

    def test_a_title_that_always_loads_slowly(self) -> None:   # nothing is known: asked all the same, and remembered
        self.assertEqual(run("load(); game(599u, 0, 100)"), "60=1 looks=1 note=1 hold=0")

    def test_a_game_of_30_is_asked_twice_in_its_life(self) -> None:
        for own in ("300u", "430u"):
            self.assertEqual(run(f"load(); game({own}, 0, 2400)"), "60=0 looks=2 note=0 hold=0")
        self.assertEqual(run("own60_write('0'); load(); game(599u, 0, 2400)"), "60=0 looks=0 note=0 hold=0")

    def test_a_loading_scene_is_no_answer(self) -> None:
        self.assertEqual(run("load(); game(300u, 0, 9); game(100u, 9, 14); game(599u, 14, 400)"), "60=1 looks=2 note=1 hold=0")

    def test_seen_at_60_after_all(self) -> None:
        self.assertEqual(run("own60_write('0'); load(); g_detected_60fps = 1; game(599u, 0, 100)"), "60=1 looks=0 note=1 hold=0")

    def test_a_game_that_makes_60_in_its_menu_only(self) -> None:   # 43 in play: two looks in 20 minutes, then the pairs stay
        self.assertEqual(run("own60_write('1'); load(); game(430u, 0, 2400)"), "60=0 looks=2 note=1 hold=0")

    def test_a_busy_game_is_not_asked(self) -> None:
        self.assertEqual(run("own60_write('1'); load(); g_cpu_ema_us = 30000u; game(599u, 0, 2400)"), "60=0 looks=0 note=1 hold=0")

    def test_a_menu_at_60_and_play_below(self) -> None:   # 13801: the pairs are back 3 s behind the menu, and the play is not left at 48 again
        for own in ("480u", "370u", "300u"):
            self.assertEqual(run(f"load(); game(599u, 0, 100); game({own}, 100, 107)"), "60=0 looks=1 note=1 hold=0", own)
            self.assertEqual(run(f"load(); game(599u, 0, 100); game({own}, 100, 2400)"), "60=0 looks=2 note=1 hold=0", own)

    def test_a_rate_around_50(self) -> None:   # fg60 takes the look over there; the pairs may not go and come for ever
        for own in ("480u", "500u", "525u"):
            self.assertEqual(run(f"load(); game({own}, 0, 2400)"), "60=0 looks=2 note=0 hold=0", own)

    def test_a_rate_that_swings_around_52(self) -> None:   # ten minutes
        out = run("load(); for (int k = 0; k < 200; k++) game(k & 1 ? 550u : 490u, k * 6, k * 6 + 6); printf(\"changes %d \", g_changes)")
        self.assertLessEqual(int(out.split()[1]), 8, out)
        out = run("load(); for (int k = 0; k < 60; k++) game(k & 1 ? 580u : 430u, k * 20, k * 20 + 20); printf(\"changes %d \", g_changes)")
        self.assertLessEqual(int(out.split()[1]), 8, out)

    def test_a_menu_at_60_is_no_note(self) -> None:
        self.assertEqual(run("own60_write('0'); load(); game(300u, 0, 40); g_detected_60fps = 1; game(599u, 40, 60)"), "60=1 looks=0 note=0 hold=0")

    def test_a_loading_that_spins_is_no_answer(self) -> None:
        self.assertIn("note=-1", run("load(); game(300u, 0, 9); game(2000u, 9, 12); game(300u, 12, 140); game(2000u, 140, 150)"))

    def test_120_hz_between(self) -> None:   # the windows there do not count for the way back
        self.assertEqual(run("load(); game(599u, 0, 60); g_hfr = 1; game(400u, 60, 90); g_hfr = 0; game(480u, 90, 94)"), "60=1 looks=1 note=1 hold=0")

    def test_one_slow_second_changes_nothing(self) -> None:
        self.assertEqual(run("load(); game(599u, 0, 100); game(430u, 100, 104); game(599u, 104, 200); game(100u, 200, 230); game(599u, 230, 240)"), "60=1 looks=1 note=1 hold=0")

    def test_the_classic_path_too(self) -> None:
        self.assertEqual(run("g_canvas_mode = 0; load(); game(599u, 0, 100)"), "60=1 looks=1 note=1 hold=0")
        self.assertEqual(run("g_canvas_mode = 0; load(); game(300u, 0, 2400)"), "60=0 looks=2 note=0 hold=0")

    def test_wiring(self) -> None:
        self.assertIn("if (own60) g_cls60 |= 8;", M)
        self.assertEqual(M.count("own60_watch(cur_rfps, n);"), 1)
        self.assertLess(M.index("cls60_tick(rfps, cur_rfps, n);"), M.index("own60_watch(cur_rfps, n);"))


if __name__ == "__main__":
    unittest.main()
