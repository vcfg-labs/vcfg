#!/usr/bin/env python3
"""A game closed twice on its first screens keeps frame generation (safe-<TITLE>.state, main.c).

Two starts in a row that end before frame 120 put a title into state 2: only observed, no frame generation. A closed game and one that
cannot start look the same there, so the first start in state 2 that runs (720 flips) puts it back to state 1, once. The real functions and the real lines of
plugin_load run here on a file system in memory.

  python tools/tests/test_early_close.py
"""
import pathlib
import subprocess
import tempfile
import unittest

import test_beta_heal as B

M = B.read("main.c")
STEP = B.between(M, "            int st = safe_state_read();", "            g_safe_st_boot = st;") + "            g_safe_st_boot = st;\n"
FLIP = B.fn(M, "static void oom_adapt_flip(uint32_t n)")

SRC = B.STUBS.replace("static int g_beta_exp_off = 0;", "") + r"""
#define INJECT_AFTER_FLIPS 120
typedef struct { struct { long tv_sec, tv_nsec; } st_mtim; } Ps4StatS;
#define Ps4Stat Ps4StatS
#define ps4_stat(p, st) (-1)
static int sceKernelUnlink(const char *p) { fs_rm(p); return 0; }
static int g_safe_never, g_safe_st_boot, g_adapt_early_crashes, g_adapt_oom_fg_off, g_ss_prev_fail, g_ss_prev_took;
static int64_t g_ss_prev_boot_sec, g_ss_prev_boot_nsec;
""" + B.between(M, "static void safe_path(char *buf", "// adapt ini line l sets key") + r"""
static void start(int flips)      /* one start of the game that ends after so many flips */
{
    g_safe_missed = 0;
""" + STEP + r"""
    g_safe_never = st == 2;
    if (!g_safe_never) safe_marker(1);
    if (flips >= 120 && !g_safe_never) { safe_marker(2); safe_arrived(); }
    if (flips >= 720) { safe_offer(); if (!g_safe_never) safe_offer_done(); }
    F *f = fs_find(LOG_DIR "/safe-CUSA00512.state");
    printf("%s %.*s\n", g_safe_never ? "off" : "on", f ? (int)f->n : 1, f ? f->data : "-");
}
int main(void) { SCENARIO return 0; }
"""


def run(sc: str) -> list[str]:
    with tempfile.TemporaryDirectory() as d:
        c = pathlib.Path(d) / "t.c"
        c.write_text(SRC.replace("SCENARIO", sc), encoding="utf-8")
        exe = pathlib.Path(d) / "t"
        r = subprocess.run([B.cc(), "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused", "-I", str(B.OVERLAY), str(c), "-o", str(exe)],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        out = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30).stdout
    return [ln for ln in out.splitlines() if ln.startswith(("on ", "off "))]


class TestEarlyClose(unittest.TestCase):
    def test_closed_twice_comes_back(self) -> None:
        self.assertEqual(run("start(50); start(50); start(5000); start(5000); start(5000);"),
                         ["on -", "on 1m", "off 1a", "on 1", "on 1"])

    def test_closed_once_changes_nothing(self) -> None:
        self.assertEqual(run("start(50); start(5000); start(50); start(5000);"), ["on -", "on 1", "on 1", "on 1"])

    def test_a_short_start_offers_nothing(self) -> None:
        self.assertEqual(run("start(50); start(50); start(50); start(300); start(900);"), ["on -", "on 1m", "off 2", "off 2", "off 1a"])

    def test_a_game_that_cannot_start_with_it(self) -> None:   # tried again once, then it stays off
        self.assertEqual(run("start(0); start(0); start(5000); start(0); start(0); start(5000); start(5000);"),
                         ["on -", "on 1m", "off 1a", "on 1a", "on 1ma", "off 2a", "off 2a"])

    def test_a_hang_behind_frame_120(self) -> None:   # the display is set up there: frame 120 alone does not take the letter
        self.assertEqual(run("start(0); start(0); start(900); start(120); start(0); start(0); start(900);")[-1], "off 2a")

    def test_arrival_forgives_it_all(self) -> None:   # the offer was used well: a year later two closes count anew
        self.assertEqual(run("start(0); start(0); start(900); start(900); start(0); start(0); start(900); start(900);"),
                         ["on -", "on 1m", "off 1a", "on 1", "on 1", "on 1m", "off 1a", "on 1"])

    def test_the_crash_verdicts_have_their_own_end(self) -> None:
        for v in ("g_adapt_early_crashes = 2;", "g_adapt_oom_fg_off = 1;"):
            self.assertEqual(run("start(0); start(0); " + v + " start(5000);")[-1], "off 2")

    def test_asked_before_the_crash_counts_end(self) -> None:
        self.assertLess(FLIP.index("safe_offer();"), FLIP.index("oom_fg_off_expire();"))
        self.assertIn("!__atomic_exchange_n(&asked, 1, __ATOMIC_ACQ_REL)", FLIP)      # one verdict a start, two counters


if __name__ == "__main__":
    unittest.main()
