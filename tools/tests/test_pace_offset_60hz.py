#!/usr/bin/env python3
"""PS4 Pro CUSA03173 at 60 Hz: a hitch left the pacer one real frame early (g_pace_off = -1) for good.

pace_vblank_ex (classic/source/main.c) is compiled as is on its pre-submit path and driven with a small vblank / flip
queue model: the game may start its next frame when two flips are left in the queue, works, enters the hook, is paced
and hands over a mid and a real. The offset must come back once the queue stays deep, without a missed flip, and must
not come back again and again in a game that cannot hold it.
"""
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_pace_resync import MAIN_C, ROOT, extract_function

MODEL = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include "pace_resync.h"
typedef struct { int32_t currentBuffer; } VoFlipStatus;
#define V 16683.0
#define MAXN 4000
static double midT[MAXN], realT[MAXN], now;
static uint64_t shown;
static int N, lost, g_mon_on = 1, g_opt_early, g_ngame = 3, g_handle = 5, g_last_real_buf = -1, g_mbase = 100;
static int g_rec_shift_applied, g_submit_free;
static volatile int g_pacefix;
static volatile int g_out_hz = 60;
static const char *g_rec_shift_reason;
static uint32_t g_flips, g_pace_timeouts, g_pace_resync, g_pace_fix, g_pace_gap_run;
static volatile uint64_t g_mids_shown, g_reals_shown;
static uint64_t g_rel_t, g_dbl_frames;
static int64_t g_pace_off;
static struct { int dbg_rec_shift; } g_cfg;
#define lg(...) ((void)0)
static void pace_30(void) {}
static int pace_pcopy(void) { return 0; }
static uint32_t vblank_period_us(void) { return 16683u; }
static int g_pair_slots = 2;
static uint32_t g_pll_shortened;
static uint32_t vblank_to_next_edge_us(int32_t h, uint64_t t, uint32_t *vb)
{
    (void)h; *vb = 16683u;
    return 16683u - (uint32_t)(t %% 16683u);
}
%(HOLD)s
static void refresh(void)
{
    uint64_t m = 0, r = 0;
    for (int i = 1; i <= N; i++) { m += midT[i] <= now; r += realT[i] <= now; }
    shown = m + r;
    g_mids_shown = m; g_reals_shown = r - (lost && lost <= N && realT[lost] <= now);
}
static uint32_t cc_pending_flips(void) { refresh(); return (uint32_t)(2 * (uint64_t)N - shown); }
static int read_flip_status(int32_t h, VoFlipStatus *s) { (void)h; s->currentBuffer = -1; return 0; }
static uint64_t sceKernelGetProcessTime(void) { return (uint64_t)now; }
static void sceKernelUsleep(uint32_t us) { now += us; refresh(); }
%(FUNC)s
/* argv: work of a frame (us), of the slow one and of the one after it, number of the slow frame, frames,
   every n-th frame is slow (0 = one only), number of the real frame that is shown and not counted (0 = none) */
int main(int argc, char **argv)
{
    (void)argc;
    double own = atof(argv[1]), slow = atof(argv[2]), after = atof(argv[3]), enter = 0;
    int at = atoi(argv[4]), frames = atoi(argv[5]), every = atoi(argv[6]), low = 0, late = 0, holds = 0;
    lost = atoi(argv[7]);
    for (int n = 1; n <= frames; n++) {
        while (cc_pending_flips() > 2u) sceKernelUsleep(100);
        int since = n < at ? -1 : every ? (n - at) %% every : n - at;
        now += since == 0 ? slow : since == 1 ? after : own;
        double dt = enter > 0 ? now - enter : 0;
        enter = now;
        refresh();
        pace_vblank_ex(0, 1, 2, 5, (uint64_t)dt, 1);
        holds += now - enter > 55000;
        double m = ceil((now + 1500) / V) * V;
        if (m < realT[n - 1] + V) m = realT[n - 1] + V;
        if (n > at + 4 && !every && m > realT[n - 1] + 1.5 * V) late++;
        midT[n] = m; realT[n] = m + V; N = n;
        if (n > at) low += g_pace_off < 0;
    }
    printf("%%lld %%d %%d %%u %%d\n", (long long)g_pace_off, low, late, g_pace_fix, holds);
    return 0;
}
"""

UNIT = r"""
#include <stdio.h>
#include "pace_resync.h"
static int calls(PaceDeep *d, int64_t off, uint32_t pend, int max)
{
    for (int i = 1; i <= max; i++) if (pace_offset_too_low(off, pend, d)) return i;
    return 0;
}
static int mixed(PaceDeep *d, int every)
{
    for (int i = 1; i <= 5000; i++) if (pace_offset_too_low(-1, i % every ? 2 : 3, d)) return i;
    return 0;
}
int main(void)
{
    PaceDeep d = {0};
    printf("%d ", calls(&d, -1, 1, 5000));                        /* the queue is not deep: never */
    printf("%d ", calls(&d, 0, 4, 5000));                         /* no shortfall: never */
    printf("%d %d ", calls(&d, -1, 3, 5000), calls(&d, -2, 4, 5000));   /* the game fills the queue by itself: never */
    int a = calls(&d, -1, 2, 5000), b = calls(&d, -1, 2, 5000), c = calls(&d, -1, 2, 5000);
    printf("%d %d %d ", a, b, c);                                 /* relapses at once: each wait doubles */
    for (int i = 0; i < 6; i++) a = calls(&d, -1, 2, 5000);
    printf("%d ", a);                                             /* the longest wait */
    calls(&d, 0, 2, 1920);
    printf("%d ", calls(&d, -1, 2, 5000));                        /* held long enough: forgotten */
    calls(&d, -1, 2, 50); calls(&d, -1, 1, 1);
    printf("%d ", calls(&d, -1, 2, 5000));                        /* one shallow call starts the count again */
    PaceDeep e = {0};
    printf("%d %d\n", mixed(&e, 20), mixed(&e, 5));               /* now and then three (CUSA11560); every fifth call */
    return 0;
}
"""


def compile_c(src: str) -> pathlib.Path:
    cc = shutil.which("clang") or shutil.which("cc")
    if cc is None:
        raise unittest.SkipTest("no C compiler")
    td = pathlib.Path(tempfile.mkdtemp())
    (td / "t.c").write_text(src, encoding="utf-8")
    subprocess.run([cc, "-O1", "-Wall", "-Wno-unused-variable", "-Wno-unused-function", "-Wno-unused-parameter",
                    "-I" + str(ROOT / "classic" / "source"), str(td / "t.c"), "-o", str(td / "t.exe"), *([] if sys.platform == "win32" else ["-lm"])], check=True)
    return td / "t.exe"


class TestPaceOffset60Hz(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        func = extract_function(MAIN_C, "static void pace_vblank_ex(")
        call = "pace_offset_too_low(g_pace_off, pend_enter, &s_deep)"
        assert call in func
        hold = "\n".join(re.findall(r"^#define PLL_(?:LEAD|LATCH)_US\b.*$", MAIN_C, re.M))
        hold += "\n" + extract_function(MAIN_C, "static uint32_t pll_adaptive_hold_us(")
        cls.new = compile_c(MODEL % {"HOLD": hold, "FUNC": func})
        cls.old = compile_c(MODEL % {"HOLD": hold, "FUNC": func.replace(call, "0")})

    def run_model(self, exe: pathlib.Path, *args: int) -> tuple:
        out = subprocess.run([str(exe), *map(str, args)], check=True, capture_output=True, text=True).stdout
        return tuple(int(x) for x in out.split())

    def test_a_hitch_no_longer_sticks(self) -> None:
        for own, slow, after in ((2500, 41000, 20000), (9000, 41000, 20000), (2500, 50000, 30000), (9000, 60000, 20000)):
            case = f"work {own}, slow {slow}, then {after} us"
            off, low, *_ = self.run_model(self.old, own, slow, after, 200, 1200, 0, 0)
            self.assertEqual((off, low), (-1, 1000), f"old logic, {case}")
            off, low, late, ups, _ = self.run_model(self.new, own, slow, after, 200, 1200, 0, 0)
            self.assertEqual((off, late, ups), (0, 0, 1), case)
            self.assertLess(low, 70, case)

    def test_a_game_that_relapses_is_left_alone_longer_and_longer(self) -> None:
        *_, ups, _ = self.run_model(self.new, 5000, 41000, 20000, 200, 3800, 100, 0)
        self.assertGreater(ups, 0)
        self.assertLess(ups, 4)      # 36 hitches

    def test_a_real_frame_that_was_not_counted(self) -> None:
        """The count is one short for good: at most two full waits for the frame that never comes, not one per try."""
        for own in (2500, 9000, 14000):
            off, *_, holds = self.run_model(self.new, own, own, own, 200, 3800, 0, 300)
            self.assertEqual(off, 0, own)
            self.assertLessEqual(holds, 2, own)

    def test_decision(self) -> None:
        out = subprocess.run([str(compile_c(UNIT))], check=True, capture_output=True, text=True).stdout.split()
        self.assertEqual(out, ["0", "0", "0", "0", "60", "120", "240", "1920", "60", "120", "75", "0"])


if __name__ == "__main__":
    unittest.main()
