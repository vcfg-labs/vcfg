#!/usr/bin/env python3
"""Classic FG on a game that could run at 60 by itself (cls60.h, flag file cls60_<CUSA>).

The real cls60_step with the real fg60_step of main.c, one step per rate window of 0.5 s, against simple games:
1. A 60 fps game held at 30 by the pairs leaves for native 60 within 10 s.
2. A game with a limit of 30 sees one pause a minute at most, then fewer, and never leaves.
3. A 45 or a 50 fps game returns to the pairs.
4. The game goes from 30 to 60 at VideoOut: one try at once, whatever its time per frame says.
5. A submit late in the pair, a rate outside 30, FG off or no set-up: no pause. A set-up lost inside a pause gives the frames back.
6. A game that left and came back is tried again after the pairs have been steady for 4 s.
7. main.c calls it behind the flag only, not for a game that asked VideoOut for 30, and the classic gate obeys the hold.

  python test_cls60.py
"""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
MAIN = (SRC / "main.c").read_bytes().replace(b"\r\n", b"\n").decode("utf-8", "replace")

HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
@FG60@
#include "cls60.h"
/* A window with a dip shows 45 fps. to60 below 0: a change every -to60 windows, six windows at 30 before each.
   argv: own rate x10, cpu us, windows, window at which the set-up goes (0 = never), fg on, windows at which the game goes
   to 60 and back to 30 at VideoOut (0 = never), window with a dip.
   One letter a window: . pairs, p pause, w watch, B back, L leave */
int main(int c, char **v)
{
    (void)c;
    uint32_t own = (uint32_t)atoi(v[1]), cpu = (uint32_t)atoi(v[2]);
    int wins = atoi(v[3]), lost = atoi(v[4]), fg = atoi(v[5]), hold = 0;
    int to60 = atoi(v[6]), to30 = atoi(v[7]), dip = atoi(v[8]);
    cls60_t s = {0};
    for (int i = 1; i <= wins; i++) {
        uint32_t paced = own < 300u ? own : 300u;
        int k = to60 < 0 ? i % -to60 : 99, at30 = to60 < 0 && k >= -to60 - 6;
        if (to60 >= 0) at30 = to30 && i >= to30;
        int a = cls60_step(&s, (!lost || i != lost) && !at30, fg && !hold, i == dip ? 450u : hold ? own : paced, cpu,
                           at30 ? -1 : to60 < 0 ? !k : to60 && i == to60);
        putchar(".pwBL"[a]);
        hold = a == C60_PAUSE || a == C60_WATCH;
    }
    putchar('\n');
    return 0;
}
"""


class Cls60(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = pathlib.Path(cls.tmp.name)
        a = MAIN.index("#define FG60_START_X10")
        core = MAIN[a:MAIN.index("/* end fg60 core */", a)]
        (d / "t.c").write_text(HARNESS.replace("@FG60@", core))
        cls.exe = d / "t"
        cc = shutil.which("gcc") or shutil.which("clang") or shutil.which("cc")
        assert cc, "no C compiler"
        subprocess.run([cc, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-I", str(SRC), str(d / "t.c"),
                        "-o", str(cls.exe)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_game(self, own, cpu=9000, wins=2400, lost=0, fg=1, to60=0, to30=0, dip=0):
        return subprocess.run([str(self.exe), *map(str, (own, cpu, wins, lost, fg, to60, to30, dip))],
                              check=True, capture_output=True, text=True).stdout.strip()

    def test_native_60_leaves(self):
        for own, cpu in ((560, 9000), (599, 9000), (599, 19700)):   # 19700: a game that waits for a refresh in its frame
            t = self.run_game(own, cpu=cpu, wins=40)
            self.assertIn("L", t[:20], t)
            self.assertEqual(t[:7], "." * 7, "pairs must be steady for 4 s first")

    def test_limit_of_30_is_asked_less_and_less(self):
        t = self.run_game(300, wins=7200)   # an hour
        self.assertNotIn("L", t)
        self.assertNotIn("w", t)
        at = [i for i, c in enumerate(t) if c == "B"]
        gaps = [b - a for a, b in zip(at, at[1:])]
        self.assertGreaterEqual(min(gaps), 120)
        self.assertEqual(gaps, sorted(gaps))
        self.assertGreaterEqual(gaps[-1], 960)
        self.assertLessEqual(len(at), 12)
        self.assertLessEqual(max(len(p) for p in t.replace("B", ".").split(".")), 2, "a pause is one second")

    def test_between_30_and_60_returns(self):
        for own in (400, 450, 500, 520):
            t = self.run_game(own, wins=60)
            self.assertNotIn("L", t, own)
            self.assertIn("B", t, own)
            self.assertEqual(t[-20:], "." * 20, own)

    def test_no_pause(self):
        self.assertEqual(set(self.run_game(600, cpu=26000)), {"."})
        self.assertEqual(set(self.run_game(600, cpu=0)), {"."})
        self.assertEqual(set(self.run_game(250)), {"."})
        self.assertEqual(set(self.run_game(600, fg=0)), {"."})

    def test_rate_change_is_one_try(self):
        t = self.run_game(599, cpu=33100, wins=60, to60=20)
        self.assertEqual(set(t[:26]), {"."}, t)
        self.assertEqual(t.index("p"), 26, t)
        self.assertIn("L", t[:45], t)
        self.assertNotIn("p", t[t.index("L"):], "it left; at 60 nothing asks again")
        t = self.run_game(300, cpu=33100, to60=20)   # still 30: one pause, never another
        self.assertEqual((t.count("B"), t.count("L")), (1, 0), t)
        self.assertEqual(self.run_game(599, cpu=33100, wins=60, to60=20, to30=24), "." * 60)

    def test_rate_change_does_not_wait(self):
        t = self.run_game(300, cpu=9000, wins=100, to60=40)   # the first try failed at window 10, the next is 60 s away
        self.assertEqual([i for i, c in enumerate(t) if c == "B"], [9, 41], t)

    def test_a_dip_does_not_spend_the_try(self):
        t = self.run_game(599, cpu=33100, wins=300, to60=20, dip=33)
        self.assertEqual(t.index("B"), 32, t)
        self.assertIn("L", t, "60 s later it is tried again")
        self.assertGreaterEqual(t.index("p", 33) - 32, 120, t)

    def test_many_rate_changes_are_not_many_pauses(self):
        t = self.run_game(300, cpu=33100, wins=7200, to60=-60)   # an hour, a menu every 30 s
        self.assertGreaterEqual(t.count("B"), 2, t)
        self.assertLessEqual(t.count("B"), 12, t)

    def test_rate_change_outlives_the_menu(self):
        t = self.run_game(599, cpu=33100, wins=60, to60=20, lost=22)
        self.assertEqual(t.index("p"), 29, t)

    def test_setup_lost_in_pause(self):
        t = self.run_game(600, wins=200, lost=10)
        self.assertEqual(t[7:10], "pwB")
        self.assertGreaterEqual(t.index("p", 10) - 9, 120, "a pause cut short is not followed by the next one at once")

    def test_back_from_60_starts_fresh(self):
        t = self.run_game(600, wins=60)
        first = t.index("L")
        self.assertEqual(t[first + 1:first + 9], "." * 7 + "p")

    def test_wiring(self):
        self.assertEqual(MAIN.count("cls60_tick("), 2)
        self.assertIn("if (g_cls60 && n > INJECT_AFTER_FLIPS) cls60_tick(", MAIN)
        self.assertIn('g_cls60 = cc_file("cls60");', MAIN)
        self.assertEqual(MAIN.count("!__atomic_load_n(&g_fg60_hold, __ATOMIC_ACQUIRE);   // fg60: watching"), 2)
        body = MAIN[MAIN.index("static void cls60_tick("):MAIN.index("static void tick(")]
        for need in ("g_canvas_mode ? 10 : 11", "!fg_forced()", "!lock_keeps60(0u)", "< 100", "g_auto_route",
                     "rate <= 0", "ask = rate >= 1 ? -1 : last_rate >= 1", "if (native60_take())"):
            self.assertIn(need, body)
        self.assertLess(body.index("if (native60_take())"), body.index("fetch_and(&g_fg60_hold"))
        # in native 60 VideoOut hears the game's own rate, and the pairs take it over again when they are back
        self.assertLess(body.index("if (native60_take())"), body.index("g_cls60_native = 1;"))
        back = body[body.index("if (g_cls60_native && !native60_blocks_fg())"):]
        self.assertLess(back.index("g_cls60_native = 0;"), back.index("hz_sync_flip_rate_hw();"))
        self.assertLess(body.index("hz_sync_flip_rate_hw();"), body.index("cls60_step("))


if __name__ == "__main__":
    unittest.main()
