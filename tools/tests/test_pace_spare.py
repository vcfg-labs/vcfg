#!/usr/bin/env python3
"""CUSA08519 at 60 Hz, classic, 2 buffers: 78 to 83 ms from the hand-over to the screen (base console, 2026-12-25).

With present copy the timer pacer keeps up to 4 flips queued when it releases a game, for 2-buffer games whose CPU and GPU work must overlap. Many need
less. pace_resync.h PaceSpare measures release -> hand-over -> GPU done against the refresh the pair is due on and takes the rest out of the queue, one
refresh at a time, as long as every pair keeps half a refresh of its own. The real pace_pair_ex runs on the vblank / GPU / queue model of test_pace_resync:
 1. a light game (0.2 + 4.6 ms) and one like CUSA08519 (5 + 30 ms, the GPU is done after the release): less latency, the same frame rate, every refresh a picture;
 2. games that need the overlap (26 + 31 ms, 30 + 32 ms): never slower, never one late pair more, as many flips stay as they need;
 3. the scene gets heavy behind it: steps back, no more late pairs than without the rule, the next try waits longer; heavy seconds do not make it go to and fro;
 4. a slow scene in which the game is not held: back, on again after it;
 6. one long frame now and then: at most three late pairs in ten minutes more than without the rule, and what was drained comes back, no more;
 5. off with "0" in its file, at 120 Hz and in the pre-submit pacer. The wiring in main.c.
"""
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

from test_pace_resync import HARNESS, MAIN_C, ROOT, extract_function

MAIN = r"""
static volatile uint32_t lab[4];

static double doneT[MAXN * 40];
int main(int argc, char **argv)
{
    /* label, output Hz, pre; then phases: pairs own_us gpu_us ..., pairs < 0: one frame in the middle of them takes 35 ms longer. The model keeps MAXN frames: the arrays are rolled */
    int label = atoi(argv[1]); g_out_hz = atoi(argv[2]); int pre = atoi(argv[3]); g_pace_spare = label;
    double gpu = 0; int n = 0, total = 0;
    step_cfg = 2; realT[0] = midT[0] = 0;
    for (int a = 4; a + 2 < argc; a += 3) {
        int cnt = atoi(argv[a]); const int hitch = cnt < 0 ? (cnt = -cnt) / 2 : -1; double own0 = atof(argv[a + 1]), G = atof(argv[a + 2]);
        double lat = 0, t_first = 0; int ln = 0, late = 0, on0 = (int)g_spare.on, sw = 0; uint32_t f0 = g_spare.fails; int first_off = -1;
        for (int k = 0; k < cnt; k++) {
            if (n >= MAXN - 2) {   /* roll: keep the last 8 frames and the counters */
                int d = n - 8;
                for (int i = 0; i <= 8; i++) { midT[i] = midT[i + d]; realT[i] = realT[i + d]; }
                n -= d; N = n; g_dbl_frames -= d;
            }
            const double own = own0 + (k == hitch ? 35000.0 : 0.0);
            now += own; refresh();
            if (label) pace_spare_enter(&g_spare, (uint64_t)now, (uint32_t)own);
            n++;
            double start = now; if (gpu > start) start = gpu;   /* with present copy no buffer of the game waits for the screen */
            gpu = start + G;
            double m = ceil(gpu / V) * V;
            if (m < realT[n - 1] + V) m = realT[n - 1] + V; else if (m > realT[n - 1] + V + 1 && k > 3) late++;
            midT[n] = m; realT[n] = m + V; N = n; g_flips++;
            double t0 = now; doneT[0] = gpu; refresh();
            uint32_t was = g_spare.on;
            volatile uint32_t *l = &lab[total & 3]; *l = 0; done_at = gpu; plab = l;
            if (label) pace_spare_pair(&g_spare, l, 1u, (uint64_t)now);
            pace_pair_ex(5, 0, pre, 2u);
            if (g_spare.on != was) { sw++; if (!g_spare.on && first_off < 0) first_off = k; }
            if (k >= cnt - 60) { lat += realT[n] - t0; ln++; if (k == cnt - 60) t_first = realT[n]; }
            total++;
        }
        printf("fps %%.1f lat %%.1f late %%d on %%u switches %%d fails %%u need %%u first_off %%d\n", 1e6 * 59 / (realT[n] - t_first), lat / ln / 1000, late, g_spare.on, sw,
               g_spare.fails - f0, g_spare.need, first_off);
        (void)on0;
    }
    return 0;
}
"""


TIMER = r"""
static uint64_t g_freq = 1000000, g_pair_next = 0;
static int g_submit_free;
static struct { uint32_t wait_us; } g_qd;
static struct { uint32_t x; } unused_cfg;
static uint32_t refresh_period_q8(void) { return 16683u * 256u; }
static uint64_t vb_ticks(uint64_t f, uint32_t p, uint32_t n) { return 16683ull * n; }
static uint64_t sceKernelGetProcessTimeCounter(void) { return sceKernelGetProcessTime(); }
static void cc_wait_until(uint64_t t) { if (now < (double)t) now = (double)t; refresh(); }
static uint32_t vblank_to_next_edge_us(int32_t h, uint64_t t, uint32_t *v) { return 16683u - (uint32_t)(t % 16683u); }
#define PLL_LEAD_US 1500u
"""


def build() -> pathlib.Path:
    head = HARNESS[:HARNESS.index("static double fps_of(")].replace("static void refresh(void)\n{", "static double done_at; static volatile uint32_t *plab;\nstatic void refresh(void)\n{\n    if (plab && now >= done_at) *plab = 1;", 1)
    func = TIMER + extract_function(MAIN_C, "static void pace_pair_ex(")
    src = "#include <stdlib.h>\n" + (head + MAIN) % {"FUNC": func}
    cc = shutil.which("clang") or shutil.which("cc")
    if cc is None:
        raise unittest.SkipTest("no C compiler")
    td = pathlib.Path(tempfile.mkdtemp())
    (td / "t.c").write_text(src, encoding="utf-8")
    subprocess.run([cc, "-O1", "-w", "-I" + str(ROOT / "classic" / "source"), str(td / "t.c"), "-o", str(td / "t.exe"),
                    *([] if __import__("os").name == "nt" else ["-lm"])], check=True)
    return td / "t.exe"


FAST, RDR, SLOW = (200, 4600), (5000, 30000), (40000, 5000)


class PaceSpare(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.exe = build()

    def go(self, *phases, label=1, hz=60, pre=0):
        a = [str(self.exe), str(label), str(hz), str(pre)] + [str(x) for p in phases for x in p]
        out = subprocess.run(a, check=True, capture_output=True, text=True).stdout
        return [{k: float(v) for k, v in re.findall(r"(\w+) (-?[\d.]+)", l)} for l in out.splitlines()]

    def test_1_less_latency(self) -> None:
        for name, work, on, less in (("light", FAST, 2, 33.4), ("like CUSA08519", RDR, 2, 32.0)):
            was, now = self.go((120, *SLOW), (2400, *work), label=0)[1], self.go((120, *SLOW), (2400, *work))[1]
            print("1 %s: %.1f -> %.1f ms at %.1f fps, late %d" % (name, was["lat"], now["lat"], now["fps"], now["late"]))
            self.assertEqual((now["on"], now["late"], now["fails"]), (on, 0, 0), name)
            self.assertAlmostEqual(was["lat"] - now["lat"], less, delta=3.0)
            self.assertGreater(now["fps"], 29.8)

    def test_2_the_overlap_stays_where_it_is_needed(self) -> None:
        for work, most in (((20000, 31000), 1), ((26000, 26000), 1), ((26000, 31000), 1), ((30000, 32000), 0), ((32000, 32500), 0)):
            a, b = self.go((120, *SLOW), (2700, *work))[1], self.go((120, *SLOW), (2700, *work), label=0)[1]
            print("2 %d + %d ms: %.1f -> %.1f ms, %.1f fps, on %d, late %d (without the rule %.1f fps, %d)" % (work[0] // 1000, work[1] // 1000, b["lat"], a["lat"], a["fps"], a["on"], a["late"], b["fps"], b["late"]))
            self.assertLessEqual(a["on"], most, work)
            self.assertLessEqual(a["late"], b["late"], work)
            self.assertGreaterEqual(a["fps"], b["fps"] - 0.1, work)
            self.assertLessEqual(a["lat"], b["lat"] + 0.1, work)

    def test_3_heavy_scenes(self) -> None:
        for work in (FAST, RDR):
            p = ((2400, *work), (300, 20000, 13000), (300, 20000, 25000), (95, *work), (6000, *work))
            r, base = self.go(*p), self.go(*p, label=0)
            print("3 33 then 45 ms of work: on %s, late %s (without the rule %s), back %d times" % ([int(x["on"]) for x in r], [int(x["late"]) for x in r], [int(x["late"]) for x in base], sum(x["fails"] for x in r)))
            self.assertLessEqual(r[2]["on"], 1)
            self.assertGreaterEqual(r[4]["on"], 1)
            self.assertLessEqual(sum(x["late"] for x in r), sum(x["late"] for x in base) + 1)
        line = [p for _ in range(40) for p in ((1200, *RDR), (20, 20000, 26000))]
        r, base = self.go(*line), self.go(*line, label=0)
        print("3 a heavy second every 41 s, 40 times: back %d times, the wait at the end %d pairs, late %d (without the rule %d)" % (sum(x["fails"] for x in r), r[-1]["need"], sum(x["late"] for x in r), sum(x["late"] for x in base)))
        self.assertLessEqual(sum(x["fails"] for x in r), 26)
        self.assertLessEqual(sum(x["late"] for x in r), sum(x["late"] for x in base) + 4)

    def test_4_a_slow_scene(self) -> None:
        r = self.go((2400, *FAST), (60, 45000, 4000), (4000, *FAST))
        self.assertGreaterEqual(r[0]["on"], 1)
        self.assertEqual((r[1]["on"], r[1]["fails"]), (0, 1))   # one scene, one failure
        self.assertGreaterEqual(r[2]["on"], 1)

    def test_6_a_long_frame_now_and_then(self) -> None:
        """The review of 2026-12-25: each of them was a picture shown twice, and nothing was learnt, because the game is not held after a long frame."""
        for work in ((5000, 30000), (18000, 8000), (25000, 6000)):
            for every in (180, 300, 900, 1800):
                p = ((120, *SLOW), *[(-every, *work)] * (18000 // every))
                r, base = self.go(*p), self.go(*p, label=0)
                late, was = sum(x["late"] for x in r), sum(x["late"] for x in base)
                print("6 %d + %d ms, one frame 35 ms longer every %d s, 10 minutes: late %d (without the rule %d)" % (work[0] // 1000, work[1] // 1000, every // 30, late, was))
                self.assertLessEqual(late, was + 3, (work, every))
        f = extract_function(MAIN_C, "static void pace_pair_ex(")   # a stop of the game: the queue begins anew
        self.assertLess(f.index("now > g_pair_next + period * 3"), f.index("g_spare.drained_us = 0u;"))
        self.assertLess(f.index("g_spare.drained_us = 0u;"), f.index("int do_rec_shift"))
        for work in (FAST, RDR):   # what was drained comes back, no more
            r, base = self.go((2400, *work), (-60, *work), (300, *work)), self.go((2400, *work), (-60, *work), (300, *work), label=0)
            print("6 after the step back: %.1f ms, without the rule %.1f and %.1f" % (r[2]["lat"], base[0]["lat"], base[2]["lat"]))
            self.assertGreaterEqual(r[1]["fails"], 1)
            self.assertLessEqual(r[2]["lat"], base[0]["lat"] + 4.0)   # it drains in steps of 2 ms

    def test_5_only_this_pacing(self) -> None:
        for kw in (dict(label=0), dict(hz=120), dict(pre=1)):
            self.assertEqual(self.go((2400, *FAST), **kw)[0]["on"], 0, kw)
        self.assertEqual(MAIN_C.count("{ pace_spare_sent(slot, g_flips); pace_pair_ex("), 1)
        self.assertEqual(MAIN_C.count("{ pace_spare_sent(slot, vf); pace_pair_ex("), 1)
        self.assertEqual(MAIN_C.count("if (g_pace_spare) pace_spare_enter(&g_spare, t_hook_in,"), 2)
        self.assertNotIn("g_spare", extract_function(MAIN_C, "static void pace_vblank_ex("))   # its 60 ms limit would end the longer wait


if __name__ == "__main__":
    unittest.main()
