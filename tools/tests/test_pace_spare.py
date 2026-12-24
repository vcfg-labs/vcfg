#!/usr/bin/env python3
"""CUSA08519 at 60 Hz, classic, 2 buffers: 78 to 83 ms from the hand-over to the screen, 3 flips queued at every call (base console, 2026-12-25).

With present copy pace_vblank_ex releases a game two real frames behind, for 2-buffer games whose CPU and GPU work must overlap. This one is done
5 ms after its release. pace_resync.h PaceSpare measures release -> hand-over -> GPU done and takes one real frame out of the queue when that is
not needed. The real function runs on the vblank / GPU / queue model of test_pace_resync:
 1. a game like CUSA08519: one real frame behind instead of two or three, the same frame rate, no refresh without a new picture;
 2. a game that needs the overlap (20 + 31 ms, 26 + 26 ms): nothing changes, bit for bit;
 3. the scene gets heavy behind it: back within one pair, nothing missed on the way, the next try waits twice as long; a scene at the line does not go to and fro;
 4. a slow scene in which the game is not held: back without a longer wait, on again after it;
 5. no label (every other pacing), 120 Hz, the pre-submit pacer: never on. The wiring in main.c.
"""
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

from test_pace_resync import HARNESS, MAIN_C, ROOT, extract_function

MAIN = r"""
static volatile uint32_t lab;
static double doneT[MAXN * 40];
int main(int argc, char **argv)
{
    /* label, output Hz, pre; then phases: pairs own_us gpu_us ... The model keeps MAXN frames: the arrays are rolled */
    int label = atoi(argv[1]); g_out_hz = atoi(argv[2]); int pre = atoi(argv[3]);
    double gpu = 0; int n = 0, total = 0;
    step_cfg = 2; realT[0] = midT[0] = 0;
    for (int a = 4; a + 2 < argc; a += 3) {
        int cnt = atoi(argv[a]); double own = atof(argv[a + 1]), G = atof(argv[a + 2]);
        double lat = 0, t_first = 0; int ln = 0, late = 0, on0 = (int)g_spare.on, sw = 0; uint32_t f0 = g_spare.fails; int first_off = -1;
        for (int k = 0; k < cnt; k++) {
            if (n >= MAXN - 2) {   /* roll: keep the last 8 frames and the counters */
                int d = n - 8;
                for (int i = 0; i <= 8; i++) { midT[i] = midT[i + d]; realT[i] = realT[i + d]; }
                n -= d; N = n; g_dbl_frames -= d;
            }
            now += own; n++;
            double start = now; if (gpu > start) start = gpu; if (midT[n - 1] > start && G > 20000) start = midT[n - 1];
            gpu = start + G;
            double m = ceil(gpu / V) * V;
            if (m < realT[n - 1] + V) m = realT[n - 1] + V; else if (m > realT[n - 1] + V + 1 && k > 3) late++;
            midT[n] = m; realT[n] = m + V; N = n; g_flips++;
            double t0 = now; doneT[0] = gpu; refresh();
            uint32_t was = g_spare.on;
            if (label) { lab = 0; g_spare.lbl = &lab; g_spare.seq = 1; g_spare.cpu_us = (uint32_t)own; }
            done_at = gpu; plab = &lab;
            pace_vblank_ex(1, 1, 0, 5, 0, pre);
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


def build() -> pathlib.Path:
    head = HARNESS[:HARNESS.index("static double fps_of(")].replace("static void refresh(void)\n{", "static double done_at; static volatile uint32_t *plab;\nstatic void refresh(void)\n{\n    if (plab && now >= done_at) *plab = 1;", 1)
    src = "#include <stdlib.h>\n" + (head + MAIN) % {"FUNC": extract_function(MAIN_C, "static void pace_vblank_ex(")}
    cc = shutil.which("clang") or shutil.which("cc")
    if cc is None:
        raise unittest.SkipTest("no C compiler")
    td = pathlib.Path(tempfile.mkdtemp())
    (td / "t.c").write_text(src, encoding="utf-8")
    subprocess.run([cc, "-O1", "-w", "-I" + str(ROOT / "classic" / "source"), str(td / "t.c"), "-o", str(td / "t.exe"),
                    *([] if __import__("os").name == "nt" else ["-lm"])], check=True)
    return td / "t.exe"


class PaceSpare(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.exe = build()

    def go(self, *phases, label=1, hz=60, pre=0):
        a = [str(self.exe), str(label), str(hz), str(pre)] + [str(x) for p in phases for x in p]
        out = subprocess.run(a, check=True, capture_output=True, text=True).stdout
        return [{k: float(v) for k, v in re.findall(r"(\w+) (-?[\d.]+)", l)} for l in out.splitlines()]

    def test_1_two_refreshes_less(self) -> None:
        for name, first in (("from the start", (2, 200, 4600)), ("after a slow scene", (120, 40000, 5000))):   # the offset is -1 in both
            was = self.go(first, (600, 200, 4600), label=0)[1]
            now = self.go(first, (600, 200, 4600))[1]
            print("1 like CUSA08519, %s: %.1f -> %.1f ms at %.1f fps, late %d" % (name, was["lat"], now["lat"], now["fps"], now["late"]))
            self.assertGreaterEqual(now["on"], 1)
            self.assertEqual((now["late"], now["fails"]), (0, 0), name)
            self.assertLessEqual(now["switches"], 3, "one at a time, no to and fro")
            self.assertAlmostEqual(was["lat"] - now["lat"], 66.8, delta=1.0)
            self.assertLess(now["lat"], 70)
            self.assertGreater(now["fps"], 29.8)

    def test_2_the_overlap_stays_where_it_is_needed(self) -> None:
        for own, gpu in ((20000, 31000), (26000, 26000), (12000, 15000), (25500, 100)):
            a, b = self.go((400, own, gpu)), self.go((400, own, gpu), label=0)
            for x in (a[0], b[0]):
                x.pop("need")
            self.assertEqual(a, b, (own, gpu))
            self.assertEqual(a[0]["on"], 0)

    def test_3_a_heavy_scene_takes_it_back(self) -> None:
        r = self.go((300, 200, 4600), (300, 20000, 25000), (95, 200, 4600), (200, 200, 4600))
        self.assertEqual(r[0]["on"], 1)
        self.assertEqual((r[1]["on"], r[1]["fails"], r[1]["need"]), (0, 1, 180))
        self.assertLessEqual(r[1]["first_off"], 1)
        self.assertEqual(r[1]["late"], 0, "back in time: no refresh without a new picture")
        self.assertEqual((r[2]["on"], r[3]["on"]), (0, 1), "the next try waits 180 pairs")
        line = [p for _ in range(40) for p in ((400, 200, 4600), (20, 20000, 23000))]
        r = self.go(*line)
        print("3 a heavy second every 14 s, 40 times: %d times back, the wait at the end %d pairs, late %d" % (sum(x["fails"] for x in r), r[-1]["need"], sum(x["late"] for x in r)))
        self.assertLessEqual(sum(x["fails"] for x in r), 26)
        self.assertEqual(sum(x["late"] for x in r), 0)

    def test_4_a_slow_scene(self) -> None:
        r = self.go((300, 200, 4600), (60, 45000, 4000), (200, 200, 4600))
        self.assertEqual((r[0]["on"], r[1]["on"], r[2]["on"]), (1, 0, 1))

    def test_5_only_this_pacing(self) -> None:
        for kw in (dict(label=0), dict(hz=120), dict(pre=1)):
            self.assertEqual(self.go((600, 200, 4600), **kw)[0]["on"], 0, kw)
        self.assertEqual(MAIN_C.count("pace_spare_pair(slot, g_flips);\n                        pace_vblank_ex("), 1)
        self.assertEqual(MAIN_C.count("pace_spare_pair(slot, vf);\n                        pace_vblank_ex("), 1)
        self.assertEqual(MAIN_C.count("g_spare.cpu_us = 1000000u;"), 2)


if __name__ == "__main__":
    unittest.main()
