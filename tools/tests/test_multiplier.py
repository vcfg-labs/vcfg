#!/usr/bin/env python3
"""The multiplier the player picks is the one that runs (main.c fg_eff_mult_now, tick, opt_status.h opt_mult).

1. The real pacing code on the virtual console (cadence_rig.py): x3 and x4 in a game that makes 60 fps by itself, at its
   start and after a stretch at 60 (the 60 -> 120 regime): 40 + 80 and 30 + 90 at 120 Hz, 33 + 67 at 100 Hz, x2 is still
   60 + 60. A game of 45 fps gets 40 + 80 with x3.
2. x4 in a game that sends all its GPU work with the flip (numbers of a console log: 19.6 ms of the game, 11.1 of the canvas, 5.6 of
   them writing): 30 + 90. All four flips waited for a place before the submit: 24 + 72, the GPU idle a quarter of the time. The
   same game on VideoOut's own flips. (The wait for a place itself: test_flip_room.py.)
3. The menu row, every combination: whenever a smaller multiplier runs than the one picked it is not "active" and the text
   says what runs; a text fits the 38 characters of the header line.
"""
import pathlib
import random
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cadence_rig as rig   # noqa: E402

SRC = rig.ROOT / "classic" / "source"
ROWS = r"""
#include <stdio.h>
#include <string.h>
#include "opt_status.h"
int main(void)
{
    static const int hz[3] = { 60, 100, 120 };
    int n = 0, bad = 0;
    for (int h = 0; h < 3; h++) for (int m = 2; m <= 4; m++) for (int em = 2; em <= m; em++) for (int nmid = 1; nmid <= 3; nmid++)
    for (int ml = 0; ml <= OPT_ML_GAME; ml++) for (int fast = 0; fast < 2; fast++) for (int cv = 0; cv < 2; cv++) {
        if (em > 2 && (!h || !cv || em - 1 > nmid || (h == 1 && em == 4))) continue;     /* never runs */
        OptState s; memset(&s, 0, sizeof(s));
        s.framegen = s.started = s.fg_path = s.mode8 = 1; s.fps_lock = 60; s.canvas_mode = cv; s.out_hz = s.target_hz = hz[h];
        s.fg_mult = m; s.eff_mult = em; s.nmid = nmid; s.ml = ml; s.room = fast && em > 2 ? 2 : 0;
        OptStat t = opt_mult(&s); char d[96], run[4]; snprintf(run, sizeof(run), "x%d", em);
        opt_row_detail(d, sizeof(d), OPT_ROW_MULT, t);
        int says = strstr(d, run) || (em == 3 && strstr(d, h == 2 ? "40 + 80" : "33 + 67")) || (em == 4 && strstr(d, "30 + 90"));
        int ok = strlen(d) <= 38 && says && (em == m) == (t.st == OPT_ACTIVE);
        if (h && cv && em == 2 && m > 2) {   /* the governor's x2: not a word about memory or a restart (the buffers have gone back meanwhile) */
            char e[96]; s.mult_cap = 1; opt_row_detail(e, sizeof(e), OPT_ROW_MULT, opt_mult(&s)); s.mult_cap = 0;
            ok = ok && !strncmp(e, "x2 runs, ", 9) && strstr(e, "too much for the GPU") && strlen(e) <= 38;
        }
        if (em == m && fast && h && m > 2) ok = ok && strstr(d, h == 2 ? "x2 can give 60 + 60" : "x2 can give 50 + 50");
        if (em == 4) { s.room = 3; opt_row_detail(d, sizeof(d), OPT_ROW_MULT, opt_mult(&s)); ok = ok && !strcmp(d, "30 + 90 now, x3 can give 40 + 80"); }
        n++;
        if (!ok && bad++ < 9) printf("%d Hz x%d runs x%d, %d buffers, ml %d, fast %d, canvas %d: %d \"%s\"\n", hz[h], m, em, nmid, ml, fast, cv, t.st, d);
    }
    {   /* the governor has switched generation off: said by the row "Frame generation" and by the rows that depend on it */
        OptState s; memset(&s, 0, sizeof(s)); char d[96];
        s.framegen = s.started = s.mode8 = s.canvas_mode = s.gov_off = s.force_fg = s.game_vectors = 1; s.fg_mult = 4; s.eff_mult = 4; s.nmid = 3; s.out_hz = s.target_hz = 120;
        opt_row_detail(d, sizeof(d), OPT_ROW_FG, opt_fg(&s));
        if (strcmp(d, "FG: paused, the GPU is full here") || strcmp(opt_mult(&s).why, "fg paused") || strcmp(opt_force(&s).why, "fg paused") || strcmp(opt_gv(&s).why, "fg paused")) { bad++; printf("paused: \"%s\"\n", d); }
        s.gov_off = 2; opt_row_detail(d, sizeof(d), OPT_ROW_FG, opt_fg(&s));   /* OWN30 */
        if (strcmp(d, "FG: paused, own fps under 25") || strcmp(opt_mult(&s).why, "fg paused")) { bad++; printf("paused at 30: \"%s\"\n", d); }
        s.gov_off = 3; opt_row_detail(d, sizeof(d), OPT_ROW_FG, opt_fg(&s)); if (strcmp(d, "FG: paused, no GPU time for a picture") || strlen(d) > 38) bad++;
        s.gov_off = 4; opt_row_detail(d, sizeof(d), OPT_ROW_FG, opt_fg(&s)); if (strcmp(d, "FG: paused, the game alone shows more") || strlen(d) > 38) bad++;
        n++;
    }
    {   /* FREE60: 60 Hz, the game keeps its own rate: the row says what is shown, the lock row does not say that anything holds it at 30 */
        OptState s; memset(&s, 0, sizeof(s)); char d[96], e[96];
        s.framegen = s.started = s.fg_path = s.mode8 = s.canvas_mode = 1; s.fg_mult = s.eff_mult = 2; s.nmid = 2; s.fps_lock = 60; s.out_hz = s.target_hz = 60;
        int ok = !strcmp(opt_mult(&s).why, "x2: up to 30 + 30 fps") && !strcmp(opt_lock(&s).why, "30 now: 60 Hz with x2");
        s.free60 = 1; ok = ok && !strcmp(opt_mult(&s).why, "x2: up to 30 + 30 fps") && opt_lock(&s).st == OPT_OFF;      /* it may, but the game makes no more than 30 */
        strcpy(s.f60_text, "x2: 45 + 15 fps now");
        opt_row_detail(d, sizeof(d), OPT_ROW_MULT, opt_mult(&s)); s.forced60 = 1; opt_row_detail(e, sizeof(e), OPT_ROW_FG, opt_fg(&s));
        ok = ok && !strcmp(d, "x2: 45 + 15 fps now") && !strstr(e, "held");
        s.fps_lock = 45; ok = ok && !strcmp(opt_lock(&s).why, "limits the game's own frames");
        s.free60 = 2; s.gov_off = 1; opt_row_detail(e, sizeof(e), OPT_ROW_FG, opt_fg(&s)); ok = ok && !strcmp(e, "FG: not needed, the game makes 60") && strlen(e) <= 38;
        s.gov_off = 0; s.force_fg = 1; s.free60 = 1;                                                                    /* Force FG: what it does, or why it does nothing */
        opt_row_detail(e, sizeof(e), OPT_ROW_FORCE, opt_force(&s)); ok = ok && !strcmp(e, "FORCE FG: fills the game's rate to 60") && strlen(e) <= 38;
        s.f60_text[0] = 0; ok = ok && !strcmp(opt_force(&s).why, "60 fps game: fg forced");                              /* the pairs run */
        for (int r = 1; r <= 2; r++) {
            s.rest = r; opt_row_detail(d, sizeof(d), OPT_ROW_FG, opt_fg(&s)); opt_row_detail(e, sizeof(e), OPT_ROW_FORCE, opt_force(&s));
            ok = ok && strlen(d) <= 38 && strlen(e) <= 38 && opt_fg(&s).st == OPT_READY && opt_force(&s).st == OPT_READY && !strcmp(opt_fg_word(&s, opt_fg(&s)), "fg paused")
                 && !strcmp(d, r == 1 ? "FG: not needed, the game makes 60" : "FG: looking at the game's rate") && !strcmp(e, r == 1 ? "FORCE FG: not needed, game makes 60" : "FORCE FG: looking at the game's rate");
        }
        s.rest = s.force_fg = 0; s.free60 = 2; s.gov_off = 1;
        strcpy(s.f60_text, "x2: 60 fps of the game, no gaps"); ok = ok && strlen(s.f60_text) <= 38 && opt_mult(&s).st == OPT_OFF;
        if (!ok) { bad++; printf("FREE60 rows: \"%s\" \"%s\" \"%s\"\n", d, e, opt_lock(&s).why); }
        n++;
    }
    /* Auto: what runs, in the same words; fewer buffers than it wants are named like for a multiplier picked by hand */
    for (int h = 0; h < 3; h++) for (int want = 2; want <= 4; want++) for (int nmid = 1; nmid <= 3; nmid++) for (int ml = 0; ml <= OPT_ML_GAME; ml++) {
        int w = h == 1 && want == 4 ? 3 : want, em = !h ? 2 : w < nmid + 1 ? w : nmid + 1;
        OptState s; memset(&s, 0, sizeof(s));
        s.framegen = s.started = s.fg_path = s.mode8 = s.canvas_mode = 1; s.fps_lock = 60; s.out_hz = s.target_hz = hz[h];
        s.fg_mult = FG_MULT_AUTO; s.auto_want = w; s.eff_mult = em; s.nmid = nmid; s.ml = ml;
        OptStat t = opt_mult(&s); char d[96], run[4]; snprintf(run, sizeof(run), "x%d", em);
        opt_row_detail(d, sizeof(d), OPT_ROW_MULT, t);
        int ok = strlen(d) <= 38 && strstr(d, run) && (h && em == w) == (t.st == OPT_ACTIVE) && (h && em == w) == !strncmp(d, "Auto: ", 6);
        n++;
        if (!ok && bad++ < 9) printf("Auto at %d Hz wants x%d, runs x%d, %d buffers, ml %d: %d \"%s\"\n", hz[h], w, em, nmid, ml, t.st, d);
    }
    printf("%d rows, %d wrong\n", n, bad);
    return bad || n < 300;
}
"""


class TestMultiplier(unittest.TestCase):
    def test_the_players_multiplier_runs_in_a_60_fps_game(self) -> None:
        exe = rig.build()
        for vout in (0, 1):
            for start60 in (0, 1):
                for hz, mult, limit, own in ((120, 2, 16683.3, 59.9), (120, 3, 16683.3, 39.96), (120, 4, 16683.3, 29.97),
                                             (100, 2, 20000.0, 50.0), (100, 3, 20000.0, 33.3)):
                    r = rig.run(exe, hz, [(8000, 4000)] * 700, mult=mult, nmid=4 if vout else 3, c1=3500, c2=4500, c3=5500, native60=start60,
                                vout=vout, limit_us=limit)
                    m = rig.metrics(r, 300, 690)
                    what = f"{hz} Hz x{mult} vout {vout} start60 {start60}: {m}"
                    self.assertAlmostEqual(m["fps"], own, delta=0.3, msg=what)
                    self.assertGreater(m["pics"], hz * 0.99, what)
                    self.assertEqual((r.game[-1][3], r.end["regime"]), (mult, int(mult == 2)), what)   # the 60 -> 120 state is x2's

    def test_force_fg_leaves_the_multiplier_alone(self) -> None:
        exe = rig.build()
        for hz, mult, own in ((120, 2, 59.94), (120, 3, 39.96), (100, 2, 50.0), (100, 3, 33.3)):   # 100 Hz x2 ran as x3: Force FG's own lock of 30
            r = rig.run(exe, hz, [(6000, 4000)] * 700, mult=mult, nmid=3, c1=5500, c2=6500, c3=7500, force_fg=1, native60=1, fps_lock=60, limit_us=16683.3)
            m = rig.metrics(r, 300, 690)
            self.assertEqual(r.game[-1][3], mult, (hz, mult))
            self.assertAlmostEqual(m["fps"], own, delta=0.3, msg=f"{hz} Hz x{mult}: {m}")

    def test_x3_of_a_45_fps_game(self) -> None:
        exe = rig.build()
        r = rig.run(exe, 120, [(500, 15500)] * 900, mult=3, nmid=3, c1=5500, c2=7000, c3=9000, native60=1, inflight=1)
        m = rig.metrics(r, 400, 890)
        self.assertAlmostEqual(m["fps"], 39.96, delta=0.3, msg=str(m))
        self.assertGreater(m["pics"], 119.0, str(m))

    def test_x4_when_all_gpu_work_comes_with_the_flip(self) -> None:
        exe, rnd = rig.build(), random.Random(7)
        for vout in (0, 1):
            for gpu in (8.0, 13.0, 15.5, 19.6, 21.0):
                tr = [(1e3 * max(.1, rnd.gauss(.5, .1)), 1e3 * rnd.gauss(gpu, .4)) for _ in range(900)]
                r = rig.run(exe, 120, tr, mult=4, nmid=3, c1=6870, c2=9000, c3=11100, w1=900, w2=3000, w3=5600, vout=vout,
                            early=vout, inflight=1 + vout)
                m = rig.metrics(r, 300, 890)
                what = f"game GPU {gpu} ms, vout {vout}: {m} {r.end}"
                self.assertGreater(m["fps"], 29.5, what)
                self.assertGreater(m["pics"], 118.0, what)
                self.assertLess(m["lat"], 64.0, what)
                self.assertEqual(r.end["over"], 0, what)

    def test_the_row_says_what_runs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            c, exe = pathlib.Path(td) / "rows.c", pathlib.Path(td) / "rows.exe"
            c.write_text(ROWS, encoding="utf-8")
            subprocess.run(["clang", "-O1", "-Wall", "-Werror", "-Wno-unused-function", "-D_CRT_SECURE_NO_WARNINGS", "-I", str(SRC), str(c), "-o", str(exe)], check=True)
            p = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stdout)


if __name__ == "__main__":
    unittest.main()
