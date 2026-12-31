#!/usr/bin/env python3
"""PS4 Pro CUSA16579 (family CUSA16734, pace_order=2, present copy, 2 game buffers): the pacer sat one real frame late.

pace_vblank_ex (classic/source/main.c) is compiled as is and driven with a small vblank / GPU / flip-queue model.
Step 2 (present copy): on the first pair, and after a stall that drained the flip queue, the shown counter is one ahead
of the target. The old code adopted that as g_pace_off = +1 for good: the
game was released with real N-1 on screen instead of N-2, 20 ms of game work then waited 30 ms: 24 fps at GPU 31-32 ms.
pace_resync.h (pace_resync_adopt) skips that gap; a counter drift (the same excess again and again) is still adopted.
A long hitch repeats like a drift: pace_offset_too_high takes its +1 back when the screen shows the wait is too long.
"""
import os
import pathlib
import re
import subprocess
import tempfile
import shutil
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
MAIN_C = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


def extract_function(src: str, signature: str) -> str:
    start = src.index(signature)
    pos = src.index("{", src.index(")", start))
    end, depth = pos + 1, 1
    while depth:
        depth += (src[end] == "{") - (src[end] == "}")
        end += 1
    return src[start:end]


HARNESS = r"""
#include <stdio.h>
#include <string.h>
#include <math.h>
#include "pace_resync.h"
typedef struct { int32_t currentBuffer; } VoFlipStatus;
#define V 16683.0
#define MAXN 1200
static double midT[MAXN], realT[MAXN];
static int N;                     /* frames submitted */
static double now;
static int step_cfg, drift_from = 1 << 30, drift_by = 0;
static int64_t g_dbl_frames_unused;
static volatile uint64_t g_mids_shown, g_reals_shown;
static int g_submit_free;
static int g_mon_on = 1, g_opt_early = 0, g_pacefix = 0, g_ngame = 2, g_handle = 5, g_last_real_buf = -1, g_mbase = 100;
static int g_rec_shift_applied = 0;
static volatile int g_out_hz = 60;   /* the 60 Hz output: the only one these field cases ran at */
static const char *g_rec_shift_reason = 0;
static uint32_t g_flips = 0, g_pace_timeouts = 0, g_pace_resync = 0, g_pace_fix = 0;
static uint64_t g_rel_t = 0;
static struct { int dbg_rec_shift; } g_cfg;
static void pace_30(void) {}
static int pace_pcopy(void) { return step_cfg == 2; }
static uint32_t vblank_period_us(void) { return 16683u; }
static uint32_t pll_adaptive_hold_us(int32_t h, uint64_t t, uint64_t d, uint32_t m) { return m; }
#define lg(...) ((void)0)
static void refresh(void)
{
    uint64_t r = 0, m = 0;
    for (int i = 1; i <= N; i++) { if (realT[i] <= now) r++; if (midT[i] <= now) m++; }
    g_reals_shown = r + (N >= drift_from ? (uint64_t)drift_by : 0);
    g_mids_shown = m;
}
static uint64_t sceKernelGetProcessTime(void) { refresh(); return (uint64_t)(now * 1.0); }
static void sceKernelUsleep(uint32_t us) { now += us; refresh(); }
static uint32_t cc_pending_flips(void)
{
    uint32_t p = 0;
    for (int i = 1; i <= N; i++) { p += realT[i] > now; p += midT[i] > now; }
    return p;
}
static int read_flip_status(int32_t h, VoFlipStatus *s)
{
    /* two slots: the real on screen until the next mid comes; N, N-2, N-4 share slot 0, N-1, N-3 slot 1 */
    s->currentBuffer = -1;
    for (int k = 1; k < N; k++)
        if (realT[N - k] <= now) { if (now < midT[N - k + 1]) s->currentBuffer = k & 1; break; }
    return 0;
}
static uint64_t g_dbl_frames = 0;
static int64_t g_pace_off = 0;
static uint32_t g_pace_gap_run = 0;
%(FUNC)s

static double fps_of(const double *rt, int a, int b) { return 1e6 * (b - a) / (rt[b] - rt[a]); }
int main(int argc, char **argv)
{
    int G_us = (int)(atof(argv[1]) * 1000);
    step_cfg = atoi(argv[2]);
    if (argc > 3) { drift_from = atoi(argv[3]); drift_by = atoi(argv[4]); }
    int stall_at = argc > 5 ? atoi(argv[5]) : 121;
    int stall_every = argc > 6 ? atoi(argv[6]) : 0, slow_first = argc > 7 ? atoi(argv[7]) : 0;
    int slow_at = argc > 8 ? atoi(argv[8]) : 1 << 30, slow_n = argc > 9 ? atoi(argv[9]) : 0;
    struct { int cnt; double own; } ph[] = { {120, 3000}, {200, 20000}, {200, 25000} };
    double gpu = 0;
    int n = 0, pend_end[3];
    double wait_sum = 0; int wait_n = 0, waited = 0;
    double rt0 = 0;
    realT[0] = midT[0] = 0;
    for (int p = 0; p < 3; p++) {
        int first = n + 1;
        for (int k = 0; k < ph[p].cnt; k++) {
            now += ph[p].own;
            if (n + 1 == stall_at) now += 700000;
            if (stall_every && (n + 1) %% stall_every == 0) now += 150000;
            if (n < slow_first) now += 40000;
            if (n + 1 >= slow_at && n + 1 < slow_at + slow_n) now += 90000;
            n++;
            double start = now;
            if (gpu > start) start = gpu;
            if (midT[n - 1] > start) start = midT[n - 1];
            gpu = start + G_us;
            double m = ceil(gpu / V) * V;
            if (m < realT[n - 1] + V) m = realT[n - 1] + V;
            midT[n] = m; realT[n] = m + V;
            N = n;
            double t0 = now;
            g_flips++;
            refresh();
            pace_vblank_ex(1, 1, 0, 5, 0, 0);
            if (n > first + ph[p].cnt - 41) { wait_sum += now - t0; wait_n++; }
            g_rel_t = 0;
        }
        printf("phase%%d fps %%.1f wait %%.1f off %%lld resync %%u fix %%u timeouts %%u\n", p, fps_of(realT, n - 40, n),
               wait_n ? wait_sum / wait_n / 1000.0 : 0.0, (long long)g_pace_off, g_pace_resync, g_pace_fix, g_pace_timeouts);
        wait_sum = 0; wait_n = 0;
    }
    return 0;
}
"""


UNIT = r"""
#include <stdio.h>
#include "pace_resync.h"
int main(void)
{
    uint32_t run = 0;
    int g[5];
    for (int i = 0; i < 5; i++) g[i] = pace_resync_adopt(2, &run);
    printf("gap:%d,%d,%d,%d,%d\n", g[0], g[1], g[2], g[3], g[4]);
    run = 0;
    printf("step1:%d\n", pace_resync_adopt(1, &run));
    run = 0;
    int a = pace_offset_too_high(1, 1, 1, &run), b = pace_offset_too_high(1, 1, 1, &run), c = pace_offset_too_high(1, 1, 1, &run);
    printf("over:%d,%d,%d\n", a, b, c);
    pace_offset_too_high(1, 1, 1, &run); pace_offset_too_high(1, 1, 1, &run);
    a = pace_offset_too_high(1, 1, 0, &run); b = pace_offset_too_high(1, 1, 1, &run);
    printf("again:%d,%d\n", a, b);
    run = 9;
    printf("never:%d,", pace_offset_too_high(0, 1, 1, &run));
    run = 9;
    printf("%d\n", pace_offset_too_high(1, 0, 1, &run));
    return 0;
}
"""


def build(old: bool) -> pathlib.Path:
    func = extract_function(MAIN_C, "static void pace_vblank_ex(")
    if old:   # the logic before the fixes: every resync is adopted, and for good
        func = re.sub(r"pace_resync_adopt\([^;]*?\)\)", "1)", func, count=1)
        func = re.sub(r"pace_offset_too_high\(.*\);", "0;", func, count=1)
        assert "pace_resync_adopt" not in func and "pace_offset_too_high" not in func
    src = "#include <stdlib.h>\n" + HARNESS % {"FUNC": func}
    cc = shutil.which("clang") or shutil.which("cc")
    if cc is None:
        raise unittest.SkipTest("no C compiler")
    td = pathlib.Path(tempfile.mkdtemp())
    c = td / "pace_resync_test.c"
    c.write_text(src, encoding="utf-8")
    exe = td / "t"
    subprocess.run([cc, "-O0", "-Wall", "-Wno-unused-variable", "-Wno-unused-function", "-Wno-unused-parameter",
                    "-I" + str(ROOT / "classic" / "source"), str(c), "-o", str(exe),
                    *([] if os.name == "nt" else ["-lm"])], check=True)   # Windows has no separate libm
    return exe


def run(exe, g_ms, step, *extra):
    out = subprocess.run([str(exe), str(g_ms), str(step), *map(str, extra)], check=True, capture_output=True, text=True).stdout
    res = []
    for line in out.splitlines():
        m = re.match(r"phase\d fps ([\d.]+) wait ([\d.]+) off (-?\d+) resync (\d+) fix (\d+) timeouts (\d+)", line)
        res.append(dict(fps=float(m[1]), wait=float(m[2]), off=int(m[3]), resync=int(m[4]), fix=int(m[5]), to=int(m[6])))
    return res


class TestPaceResync(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.new = build(False)
        cls.old = build(True)
        td = pathlib.Path(tempfile.mkdtemp())
        (td / "u.c").write_text(UNIT, encoding="utf-8")
        cls.unit = td / "u"
        cc = shutil.which("clang") or shutil.which("cc")
        subprocess.run([cc, "-Wall", "-I" + str(ROOT / "classic" / "source"), str(td / "u.c"), "-o", str(cls.unit)], check=True)

    def test_old_logic_sticks_at_plus_one(self) -> None:
        # GPU 31-32 ms: the first real frame needs more than 60 ms in this model, the pacer timeout resets the offset
        # (as in the field, where FG starts with a running game); 25..30 ms show the stuck +1
        for g in (26, 28, 30):
            r = run(self.old, g, 2)
            self.assertEqual(r[0]["off"], 1)
            self.assertLess(r[2]["fps"], 25.0, f"GPU {g} ms: old logic is expected to run about 24 fps")

    def test_fixed_logic_reaches_30_fps(self) -> None:
        for g in (24, 26, 28, 30, 31, 32):
            for ph, r in enumerate(run(self.new, g, 2)):
                self.assertAlmostEqual(r["fps"], 30.0, delta=0.6, msg=f"GPU {g} ms phase {ph}")
                self.assertLessEqual(r["off"], 0, f"GPU {g} ms phase {ph}: no permanent +1")
                self.assertEqual(r["to"], 0, f"GPU {g} ms phase {ph}: no 60 ms timeout")

    def test_game_waits_less_than_old_after_the_stall(self) -> None:
        old, new = run(self.old, 32, 2), run(self.new, 32, 2)
        self.assertLess(new[2]["wait"], old[2]["wait"] + 1e-9)
        self.assertLess(new[1]["wait"], 15.0, "20 ms of game work next to a 32 ms GPU frame")

    def test_no_oscillation(self) -> None:
        for g in (24, 28, 32):
            r = run(self.new, g, 2)
            self.assertLessEqual(r[2]["resync"], 4, "a few resyncs (start, stall), not one per frame")
            self.assertLessEqual(r[2]["fix"], 2, "the late decrement does not fight the resync")

    def test_counter_drift_is_still_absorbed(self) -> None:
        # from frame 200 the shown counter is ahead for good: the offset settles below the old stuck value (the old +1
        # was the gap itself), and the frame rate stays at 30 without a timeout
        for g in (24, 28, 32):
            for by in (1, 2, 3):
                new, old = run(self.new, g, 2, 200, by), run(self.old, g, 2, 200, by)
                if by == 1:   # a one-frame drift is the size of the gap the fix skips: 30 fps, offset left at its base
                    self.assertAlmostEqual(new[2]["fps"], 30.0, delta=0.6)
                    continue
                self.assertIn(new[2]["off"], range(-1, by), f"GPU {g} drift {by}: adopted, never above the drift")
                self.assertAlmostEqual(new[2]["fps"], 30.0, delta=0.6)
                self.assertEqual(new[2]["to"], 0)
                self.assertEqual(new[2]["resync"], new[1]["resync"], "settled: no resync after the drift is absorbed")
                self.assertLessEqual(new[2]["wait"], old[2]["wait"] + 1e-9, f"GPU {g} drift {by}")

    def test_stall_after_an_absorbed_drift_does_not_stick(self) -> None:
        for g in (26, 28, 30, 32):
            for by in (1, 2, 3, 5):
                r = run(self.new, g, 2, 50, by, 300)
                self.assertAlmostEqual(r[2]["fps"], 30.0, delta=0.6, msg=f"GPU {g} drift {by}")
                self.assertLessEqual(r[2]["off"], by, f"GPU {g} drift {by}")
                self.assertEqual(r[2]["to"], 0)

    def test_repeated_stalls_and_slow_start_never_stick(self) -> None:
        # a 150 ms stall every 7..40 frames, and 3..10 slow frames (+40 ms) right after the start: PACE_GAP_MAX
        # calls in a row never happen, the offset never ends above 0, and the frame rate is never below the old logic's
        for g in (26, 30, 32):
            for every in (7, 13, 40):
                for slow in (0, 3, 10):
                    new = run(self.new, g, 2, 1 << 30, 0, 121, every, slow)
                    old = run(self.old, g, 2, 1 << 30, 0, 121, every, slow)
                    for a, b in zip(new, old):
                        self.assertLessEqual(a["off"], 0, f"GPU {g} stall {every} slow {slow}")
                        self.assertGreaterEqual(a["fps"], b["fps"] - 0.3, f"GPU {g} stall {every} slow {slow}")

    def test_a_long_hitch_does_not_hold_the_game_at_20_fps(self) -> None:
        # PS4 Pro CUSA16579, 2026-12-24: slow frames in a row (a level appears) look like a drift, +1 was adopted and
        # stayed for minutes: 20 fps, the pacer waited 27 ms of every frame
        for g in (24, 26, 28, 30, 32):
            for slow in (4, 5, 8, 20):
                r = run(self.new, g, 2, 1 << 30, 0, 121, 0, 0, 200, slow)
                self.assertAlmostEqual(r[2]["fps"], 30.0, delta=0.6, msg=f"GPU {g} slow {slow}")
                self.assertLessEqual(r[2]["off"], 0, f"GPU {g} slow {slow}")
                self.assertLessEqual(r[2]["resync"] - r[1]["resync"], 1, f"GPU {g} slow {slow}: settled")
        self.assertLess(run(self.old, 28, 2, 1 << 30, 0, 121, 0, 0, 200, 4)[2]["fps"], 25.0)

    def test_two_slots_a_large_drift_is_not_taken_back(self) -> None:
        # pairs of another pacer count as shown but not as frames here: the offset is large and right. Real N-3 has the
        # slot of N-1; the queue tells them apart
        for g in (16, 24, 28, 32):
            r = run(self.new, g, 2, 150, 100)
            self.assertAlmostEqual(r[2]["fps"], 30.0, delta=0.6, msg=f"GPU {g}")
            self.assertGreaterEqual(r[2]["off"], 97, f"GPU {g}")
            self.assertEqual(r[2]["resync"], r[1]["resync"], f"GPU {g}: no cycle of taking back and adopting")

    def test_a_long_hitch_on_top_of_a_drift(self) -> None:
        for g in (26, 30, 32):
            for by in (1, 2, 3, 5):
                r = run(self.new, g, 2, 50, by, 121, 0, 0, 200, 8)
                self.assertAlmostEqual(r[2]["fps"], 30.0, delta=0.6, msg=f"GPU {g} drift {by}")
                self.assertLessEqual(r[2]["off"], by, f"GPU {g} drift {by}")
                self.assertEqual(r[2]["to"], 0)

    def test_gap_or_drift_decision(self) -> None:
        out = subprocess.run([str(self.unit)], check=True, capture_output=True, text=True).stdout.split()
        self.assertEqual(out, [
            "gap:0,0,0,1,0",      # skipped 3 times, the 4th call in a row adopts (a drift repeats), then it counts again
            "step1:1",            # no present copy: unchanged
            "over:0,0,1",         # the third wait in a row that ends with the previous real frame on screen
            "again:0,0",          # one right wait in between starts the count again
            "never:0,0",          # no offset to take back, or no wait
        ])

    def test_step_1_unchanged(self) -> None:
        for g in (16, 24, 32):
            self.assertEqual(run(self.new, g, 1), run(self.old, g, 1), f"GPU {g} ms")
            self.assertEqual(run(self.new, g, 1, 200, 1), run(self.old, g, 1, 200, 1), f"GPU {g} ms drift")

    def test_main_c_wiring(self) -> None:
        f = extract_function(MAIN_C, "static void pace_vblank_ex(")
        self.assertIn("pace_resync_adopt(step, &g_pace_gap_run)", f)
        self.assertIn("g_pace_gap_run = 0;", f)
        # the game's own flips may still be queued when FG starts: the pending count must not decide
        self.assertNotIn("pending", f[f.index("if (have > target)"):f.index("g_pace_resync++")])
        self.assertRegex(MAIN_C, r'#include "pace_resync.h"')
        self.assertIn("fix %u off %lld | game cpu", MAIN_C)
        self.assertIn("g_pace_fix, (long long)g_pace_off,", MAIN_C)


if __name__ == "__main__":
    unittest.main()
