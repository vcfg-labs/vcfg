#!/usr/bin/env python3
"""The multiplier the player picks is the one that runs (main.c fg_eff_mult_now, tick, opt_status.h opt_mult).

1. The real pacing code on the virtual console (cadence_rig.py): x3 and x4 in a game that makes 60 fps by itself, at its
   start and after a stretch at 60 (the 60 -> 120 regime): 40 + 80 and 30 + 90 at 120 Hz, 33 + 67 at 100 Hz, x2 is still
   60 + 60. A game of 45 fps gets 40 + 80 with x3.
2. The menu row, every combination: whenever a smaller multiplier runs than the one picked it is not "active" and the text
   says what runs; a text fits the 38 characters of the header line.
"""
import pathlib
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
        s.fg_mult = m; s.eff_mult = em; s.nmid = nmid; s.ml = ml; s.detected_60fps = fast && h;
        OptStat t = opt_mult(&s); char d[96], run[4]; snprintf(run, sizeof(run), "x%d", em);
        opt_row_detail(d, sizeof(d), OPT_ROW_MULT, t);
        int says = strstr(d, run) || (em == 3 && strstr(d, h == 2 ? "40 + 80" : "33 + 67")) || (em == 4 && strstr(d, "30 + 90"));
        int ok = strlen(d) <= 38 && says && (em == m) == (t.st == OPT_ACTIVE);
        if (em == m && fast && h && m > 2) ok = ok && strstr(d, h == 2 ? "x2 can give 60 + 60" : "x2 can give 50 + 50");
        n++;
        if (!ok && bad++ < 9) printf("%d Hz x%d runs x%d, %d buffers, ml %d, fast %d, canvas %d: %d \"%s\"\n", hz[h], m, em, nmid, ml, fast, cv, t.st, d);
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
                    self.assertEqual(r.game[-1][3], mult, what)

    def test_x3_of_a_45_fps_game(self) -> None:
        exe = rig.build()
        r = rig.run(exe, 120, [(500, 15500)] * 900, mult=3, nmid=3, c1=5500, c2=7000, c3=9000, native60=1, inflight=1)
        m = rig.metrics(r, 400, 890)
        self.assertAlmostEqual(m["fps"], 39.96, delta=0.3, msg=str(m))
        self.assertGreater(m["pics"], 119.0, str(m))

    def test_the_row_says_what_runs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            c, exe = pathlib.Path(td) / "rows.c", pathlib.Path(td) / "rows.exe"
            c.write_text(ROWS, encoding="utf-8")
            subprocess.run(["clang", "-O1", "-Wall", "-Werror", "-Wno-unused-function", "-D_CRT_SECURE_NO_WARNINGS", "-I", str(SRC), str(c), "-o", str(exe)], check=True)
            p = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stdout)


if __name__ == "__main__":
    unittest.main()
