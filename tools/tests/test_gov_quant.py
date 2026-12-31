#!/usr/bin/env python3
"""QUANT / TIE (console CUSA10213, FPS lock 30 / 60 at 60 Hz): a probe of FULL made 20.0 fps against 20.4 on LITE, FULL was kept and the next
look came a minute later; the game stayed at 20.0 while LITE makes 27-29 once it runs. A rate on a whole number of refreshes is held by the
vsync and hides what a tier leaves to spare (canvas_live.h):
  - cv_gov_on_divisor: the mean period within half the felt margin of k >= 2 refreshes;
  - cv_gov_tie: neither window faster by the felt margin beyond 2 standard errors (cv_gov_harm both ways); a late probe of FULL that ties with
    the tier below on a divisor gives way to that tier, the cheaper one for the GPU;
  - cv_gov_quant_wait: on a divisor the wait before the next look is cut to CV_GOV_MEAS_GAP_US (30 s), never below it.
Host-compiled: the pure helpers. Source checks: where they are applied. The whole loop: test_gpu_governor.py case 8c.
"""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CV = (ROOT / "classic" / "source" / "canvas_live.h").read_text(encoding="utf-8").replace("\r\n", "\n")

VB = 16683          # CV_GOV_VB_US: 60 Hz
T30 = 33367         # the 30 fps period at 60 Hz (lock 30)
FELT = T30 // 24    # CV_GOV_FELT_DIV
S = 1000000


def between(s, a, b):
    i = s.index(a)
    return s[i:s.index(b, i)]


def fn(name):
    return between(CV, name, "\n}\n") + "\n}\n"


class GovQuant(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = next((shutil.which(c) for c in ("clang", "cc", "gcc") if shutil.which(c)), None)
        if not cc:
            raise unittest.SkipTest("no host C compiler")
        defs = "".join(l + "\n" for l in CV.split("\n") if l.startswith("#define CV_GOV_MEAS_GAP_US"))
        body = (fn("static int cv_gov_harm(") + fn("static int cv_gov_on_divisor(") + fn("static uint64_t cv_gov_quant_wait(") +
                fn("static int cv_gov_tie("))
        main = r"""
#include <stdlib.h>
int main(int argc, char **argv) {
    const char *op = argv[1];
    if (op[0] == 'd') { printf("%d\n", cv_gov_on_divisor((uint32_t)atol(argv[2]), (uint32_t)atol(argv[3]), (int32_t)atol(argv[4]))); return 0; }
    if (op[0] == 'w') { printf("%llu\n", (unsigned long long)cv_gov_quant_wait(strtoull(argv[2], 0, 10), atoi(argv[3]))); return 0; }
    if (op[0] == 't') { printf("%d\n", cv_gov_tie((int32_t)atol(argv[2]), (int32_t)atol(argv[3]), (int32_t)atol(argv[4]), strtoull(argv[5], 0, 10))); return 0; }
    (void)argc; return 1;
}
"""
        cls.tmp = tempfile.TemporaryDirectory()
        c = pathlib.Path(cls.tmp.name) / "q.c"
        c.write_text("#include <stdio.h>\n#include <stdint.h>\n" + defs + body + main, encoding="utf-8")
        cls.exe = str(pathlib.Path(cls.tmp.name) / "q")
        r = subprocess.run([cc, "-std=gnu11", "-Wall", "-Wextra", "-Werror", str(c), "-o", cls.exe], capture_output=True, text=True)
        if r.returncode:
            raise AssertionError(r.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_c(self, *a):
        return int(subprocess.run([self.exe, *map(str, a)], capture_output=True, text=True, timeout=30, check=True).stdout)

    def divisor(self, own):
        return self.run_c("d", own, VB, FELT)

    def probe_keeps_full(self, full_us, below_us, var=0):
        """The new rule of the probe of FULL, late: back to the tier below when the rate is on a divisor and the two tie"""
        late = full_us - T30 >= FELT
        tie = self.run_c("t", full_us - T30, below_us - T30, FELT, var)
        return not (late and self.divisor(full_us) and tie)

    def test_tie_on_divisor_takes_cheaper(self):
        # the console case: FULL 20.0 fps (50.0 ms, 3 refreshes) against LITE 20.4 (49.0 ms): 980 us apart, under the felt 1390
        self.assertEqual(self.divisor(50000), 1)
        self.assertEqual(self.run_c("t", 50000 - T30, 49020 - T30, FELT, 0), 1)
        self.assertFalse(self.probe_keeps_full(50000, 49020))
        # felt-sized but inside 2 standard errors (noisy windows) is a tie too
        self.assertEqual(self.run_c("t", 1600, 0, FELT, 1000 * 1000), 1)

    def test_clear_win_unchanged(self):
        # FULL clearly faster than the tier below: kept
        self.assertEqual(self.run_c("t", 50050 - T30, 58000 - T30, FELT, 0), 0)
        self.assertTrue(self.probe_keeps_full(50050, 58000))
        # FULL clearly slower but no tenth (TENTH decides as before: kept here, the old rules send it back when they do)
        self.assertEqual(self.run_c("t", 50050 - T30, 46000 - T30, FELT, 0), 0)
        self.assertTrue(self.probe_keeps_full(50050, 46000))

    def test_tie_off_divisor_unchanged(self):
        # 42 ms (2.52 refreshes): a tie, but the rate is free: TENTH keeps FULL as in test_gpu_governor case 8
        self.assertEqual(self.divisor(42000), 0)
        self.assertTrue(self.probe_keeps_full(42000, 42000))
        # on time is never late: nothing changes
        self.assertTrue(self.probe_keeps_full(T30, T30))

    def test_divisor_rates(self):
        for own in (2 * VB, 3 * VB, 4 * VB, 3 * VB + FELT // 2 - 1, 3 * VB - FELT // 2 + 1):
            self.assertEqual(self.divisor(own), 1, own)
        for own in (VB, 42000, 3 * VB + FELT // 2 + 1, 46000):
            self.assertEqual(self.divisor(own), 0, own)
        # 120 Hz: 6 refreshes = 20 fps (felt of the 30 fps period there: 4 refreshes)
        self.assertEqual(self.run_c("d", 6 * 8341, 8341, 4 * 8341 // 24), 1)

    def test_divisor_wait_shorter(self):
        for w in (60, 120, 240, 300):
            self.assertEqual(self.run_c("w", w * S, 1), 30 * S, w)

    def test_non_divisor_wait_unchanged(self):
        for w in (30, 60, 120, 240, 300):
            self.assertEqual(self.run_c("w", w * S, 0), w * S, w)

    def test_floor(self):
        # never sooner than the shortest gap between two windows without FG, and a shorter wait is never lengthened
        self.assertEqual(self.run_c("w", 30 * S, 1), 30 * S)
        self.assertEqual(self.run_c("w", 15 * S, 1), 15 * S)

    def test_wiring(self):
        probe = between(CV, "if (cv_gov_probing) {   /* the probe against the tier below it", "if (cv_gov_trial) {")
        i = probe.index("if (!back && nb < CV_GOV_LONG) return;")
        j = probe.index("int even = !back && full && !own30 && late && cv_gov_on_divisor((uint32_t)((int32_t)t_nat + ex), vb_us, felt) &&")
        self.assertLess(i, j, "the tie is judged on the full window only")
        self.assertIn("cv_gov_tie(ex, cv_gov_base, felt, vm + cv_gov_base_v);", probe)
        self.assertIn("if (even) back = 1;", probe)
        self.assertLess(probe.index("if (even) back = 1;"), probe.index("if (back) {"), "a tie takes the back path: backoff++")
        self.assertIn('even ? "even on a refresh divisor, the cheaper tier"', probe)
        susp = between(CV, "uint64_t pause = cv_gov_meas_backoff ?", "int32_t alone = cv_gov_alone(")
        self.assertIn("int quant = cv_gov_on_divisor((uint32_t)((int32_t)t_nat + ex), vb_us, felt);", susp)
        self.assertIn("cv_gov_quant_wait(cv_gov_gap_us ? cv_gov_gap_us : CV_GOV_MEAS_GAP_US, quant)", susp)
        self.assertIn("since >= cv_gov_quant_wait(pause, quant)", susp)


if __name__ == "__main__":
    unittest.main(verbosity=2)
