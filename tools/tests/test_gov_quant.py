#!/usr/bin/env python3
"""QUANT / TIE (console CUSA10213, FPS lock 30 / 60 at 60 Hz): a probe of FULL made 20.0 fps against 20.4 on LITE, FULL was kept and the next
look came a minute later; the game stayed at 20.0 while LITE makes 27-29 once it runs. A rate on a whole number of refreshes is held by the
vsync and hides what a tier leaves to spare (canvas_live.h):
  - cv_gov_held: the mean period on k >= 2 refreshes within k us (rounding of vb_us) or 2 standard errors, never beyond half the felt margin;
  - cv_gov_tie: neither window faster by the felt margin beyond 2 standard errors (cv_gov_harm both ways); a late probe of FULL that ties with
    the tier below on a divisor gives way to that tier, the cheaper one for the GPU;
  - cv_gov_quant_wait: on a divisor the wait before the next look is cut to CV_GOV_MEAS_GAP_US (30 s), never below it, and only for the
    first looks (cv_gov_quant_first_*: fewer than two verdicts in a row; after that the old growing wait).
Host-compiled: the pure helpers. Source checks: where they are applied. The whole loop: test_gpu_governor.py case 8c, and here (review of
PR 89) the windows without FG of the real cv_gov_sample in 10 minutes per case, built twice: as it is and with cv_gov_held 0 (the
behaviour before QUANT). The new count is never higher.
"""
import os
import pathlib
import shutil
import subprocess
import sys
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


def line(name):
    return between(CV, name, "\n") + "\n"


class GovQuant(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = next((shutil.which(c) for c in ("clang", "cc", "gcc") if shutil.which(c)), None)
        if not cc:
            raise unittest.SkipTest("no host C compiler")
        defs = "".join(l + "\n" for l in CV.split("\n") if l.startswith("#define CV_GOV_MEAS_GAP_US"))
        body = (fn("static int cv_gov_harm(") + fn("static int cv_gov_held(") + line("static int cv_gov_quant_first_gap(") +
                line("static int cv_gov_quant_first_pause(") + fn("static uint64_t cv_gov_quant_wait(") + fn("static int cv_gov_tie("))
        main = r"""
#include <stdlib.h>
int main(int argc, char **argv) {
    const char *op = argv[1];
    if (op[0] == 'w') { printf("%llu\n", (unsigned long long)cv_gov_quant_wait(strtoull(argv[2], 0, 10), atoi(argv[3]))); return 0; }
    if (op[0] == 'h') { printf("%d\n", cv_gov_held((uint32_t)atol(argv[2]), (uint32_t)atol(argv[3]), (int32_t)atol(argv[4]), strtoull(argv[5], 0, 10))); return 0; }
    if (op[0] == 'g') { printf("%d\n", cv_gov_quant_first_gap(strtoull(argv[2], 0, 10))); return 0; }
    if (op[0] == 'p') { printf("%d\n", cv_gov_quant_first_pause((uint32_t)atol(argv[2]))); return 0; }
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

    def divisor(self, own, var=0):
        return self.run_c("h", own, VB, FELT, var)

    def probe_keeps_full(self, full_us, below_us, var=0):
        """The new rule of the probe of FULL, late: back to the tier below when the rate is on a divisor and the two tie"""
        late = full_us - T30 >= FELT
        tie = self.run_c("t", full_us - T30, below_us - T30, FELT, var)
        return not (late and self.divisor(full_us, var) and tie)

    def test_tie_on_divisor_takes_cheaper(self):
        # the console case: FULL 20.0 fps (3 refreshes, 50.05 ms) against LITE 20.4 (49.0 ms): 1030 us apart, under the felt 1390
        self.assertEqual(self.divisor(50050), 1)
        self.assertEqual(self.run_c("t", 50050 - T30, 49020 - T30, FELT, 0), 1)
        self.assertFalse(self.probe_keeps_full(50050, 49020))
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
        for own in (2 * VB, 3 * VB, 4 * VB, 3 * VB + 3, 3 * VB - 3):
            self.assertEqual(self.divisor(own), 1, own)
        # with the noise of the mean the band widens up to half the felt margin, never beyond
        noisy = (FELT // 2) ** 2
        for own in (3 * VB + FELT // 2 - 1, 3 * VB - FELT // 2 + 1):
            self.assertEqual(self.divisor(own), 0, own)
            self.assertEqual(self.divisor(own, noisy), 1, own)
        for own in (VB, 42000, 3 * VB + FELT // 2 + 1, 46000):
            self.assertEqual(self.divisor(own, 10 ** 8), 0, own)
        # 120 Hz: 6 refreshes = 20 fps (felt of the 30 fps period there: 4 refreshes)
        self.assertEqual(self.run_c("h", 6 * 8341, 8341, 4 * 8341 // 24, 0), 1)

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

    def test_held_by_vsync(self):
        # 3 refreshes at 60 Hz, no spread (test_gpu_governor 8c): held, the 1 us is the rounding of vb_us
        self.assertEqual(self.run_c("h", 50050, VB, FELT, 0), 1)
        # 5 refreshes at 120 Hz = 41710; a game late by itself at 41940, standard error 91 us (test_gov_picture): near, not held
        self.assertEqual(self.run_c("h", 41940, 8342, 33368 // 24, 8293), 0)
        # the same mean with a spread that covers the 230 us: held
        self.assertEqual(self.run_c("h", 41940, 8342, 33368 // 24, 15000), 1)

    def test_first_looks_only(self):
        # GOVGAP: 0 / 30 s = no same verdict yet, 60 s = one: cut; 120 s and more = two in a row: the old growing gap
        for g, want in ((0, 1), (30, 1), (60, 1), (120, 0), (240, 0), (300, 0)):
            self.assertEqual(self.run_c("g", g * S), want, g)
        # the pause of a verdict: cv_gov_meas_backoff 0 (30 s) and 1 (60 s): cut; 2 (120 s) and 3 (240 s): the old pause
        for b, want in ((0, 1), (1, 1), (2, 0), (3, 0)):
            self.assertEqual(self.run_c("p", b), want, b)

    def test_wiring(self):
        probe = between(CV, "if (cv_gov_probing) {   /* the probe against the tier below it", "if (cv_gov_trial) {")
        i = probe.index("if (!back && nb < CV_GOV_LONG) return;")
        j = probe.index("int even = !back && full && !own30 && late && cv_gov_held((uint32_t)((int32_t)t_nat + ex), vb_us, felt, vm) &&")
        self.assertLess(i, j, "the tie is judged on the full window only")
        self.assertIn("cv_gov_tie(ex, cv_gov_base, felt, vm + cv_gov_base_v);", probe)
        self.assertIn("if (even) back = 1;", probe)
        self.assertLess(probe.index("if (even) back = 1;"), probe.index("if (back) {"), "a tie takes the back path: backoff++")
        self.assertIn('even ? "even on a refresh divisor, the cheaper tier"', probe)
        late = between(CV, "if ((late || shorted) && cv_gov_tier != CV_GOV_OFF && slk_max < 5000u && !light) {", "int32_t alone = cv_gov_alone(")
        self.assertIn("int quant = cv_gov_tier != cv_gov_cheapest() && cv_gov_held((uint32_t)((int32_t)t_nat + ex), vb_us, felt, vm);", late, "the waits are cut only for a late title")
        self.assertIn("cv_gov_quant_wait(cv_gov_gap_us ? cv_gov_gap_us : CV_GOV_MEAS_GAP_US, quant && cv_gov_quant_first_gap(cv_gov_gap_us))", late)
        self.assertIn("since >= cv_gov_quant_wait(pause, quant && cv_gov_quant_first_pause(cv_gov_meas_backoff))", late)
        gap = between(CV, "uint64_t gap = cv_gov_gap_next(cv_gov_gap_us, cv_gov_gap_tier == cv_gov_meas_tier);", "cv_gov_gap_us = gap;")
        self.assertIn("int quant = cv_gov_meas_tier != cv_gov_cheapest() && cv_gov_held((uint32_t)((int32_t)t_nat + cv_gov_before), vb_us, felt, cv_gov_before_v)", gap)
        self.assertIn("cv_gov_quant_first_gap(gap);", gap, "the GOVGAP line names the wait the go line uses")
        self.assertIn("cv_gov_quant_wait(gap, quant)", gap)


# The closed loop of test_gov_goal.py (the real cv_gov_sample, every tier its own frame time), 10 simulated minutes per case. Windows
# without FG = the steps from a tier with FG to OFF, the ones the player sees
COUNT_MAIN = r'''
    static uint32_t rnd = 1u;
    #define RND(n) ((rnd = rnd * 1103515245u + 12345u) >> 16 & 0x7fffu) % (n)
    static uint32_t ft[4], jit = 250u, gp = 5000u;
    static const struct { const char *name; uint32_t vb, nm, lock, f, l, o; } C[] = {
        { "60Hz x2 lock30 own30", 16683u, 1u, 30u, 33367u, 33367u, 33367u },
        { "60Hz x2 lock60 own30", 16683u, 1u, 60u, 33367u, 33367u, 33367u },
        { "60Hz x2 lock30 own20 alone", 16683u, 1u, 30u, 50050u, 50050u, 50050u },
        { "60Hz x2 lock30 FULL20 LITE28 own30", 16683u, 1u, 30u, 50050u, 35000u, 33367u },
        { "120Hz x2 own40", 8342u, 1u, 0u, 25026u, 25026u, 25026u },
        { "120Hz x3 own40", 8342u, 2u, 0u, 25026u, 25026u, 25026u },
        { "120Hz x2 own30", 8342u, 1u, 0u, 33368u, 33368u, 33368u },
        { "120Hz x3 own30", 8342u, 2u, 0u, 33368u, 33368u, 33368u },
    };
    for (unsigned c = 0; c < sizeof(C) / sizeof(C[0]); c++) {
        canvas_forget_pool(); arm_ownflow(); cv_gov_reset(); cv_gov_route_id = 0u; cv_gov_vb_us = C[c].vb;
        cv_gov_n_mids = C[c].nm; cv_gov_pair_slots = C[c].nm + 1u; cv_gov_lock_fps = C[c].lock; cv_gov_hold_now = 0u; log_clear();
        ft[0] = C[c].f; ft[1] = C[c].l; ft[2] = C[c].l; ft[3] = C[c].o;
        uint64_t e = sim_now + 600000000ull, off_us = 0ull; uint32_t wins = 0u;
        while (sim_now < e) {
            uint32_t k = cv_gov_tier, d = ft[k] + RND(2u * jit) - jit;
            sim_now += d; if (k == CV_GOV_OFF) off_us += d;
            cv_gov_sample(sim_now, d, k ? gp - 3000u : gp, 10u);
            if (k != CV_GOV_OFF && cv_gov_tier == CV_GOV_OFF) wins++;
        }
        printf("COUNT|%s|%u|%.1f|%u\n", C[c].name, wins, off_us / 1e6, cv_gov_tier);
    }
    return 0;
}
'''


class GovQuantCount(unittest.TestCase):
    def test_windows_not_more(self):
        if not (ROOT / "config.json").exists():
            self.skipTest("no config.json (llvm_bin)")
        out = {}
        with tempfile.TemporaryDirectory() as d:
            old_src = pathlib.Path(d) / "old"
            shutil.copytree(ROOT / "classic" / "source", old_src)
            h = old_src / "canvas_live.h"
            t = h.read_text(encoding="utf-8")
            a = "    if (!vb_us || felt <= 0) return 0;\n    uint32_t k = (own_us + vb_us / 2u) / vb_us;"
            self.assertEqual(t.count(a), 1)
            h.write_text(t.replace(a, "    (void)own_us; (void)vb_us; (void)felt; (void)var; return 0;\n    uint32_t k = 0u;"), encoding="utf-8")
            for tag, src in (("new", ROOT / "classic" / "source"), ("old", old_src)):
                os.environ["VCFG_TEST_OUT"] = str(ROOT / "build" / "tests" / ("gov_quant_" + tag))
                sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
                sys.modules.pop("test_gpu_governor", None)
                import test_gpu_governor as T  # noqa: E402
                T.SRC = src
                a0 = T.C_BODY.index("int main(int argc, char **argv)")
                b0 = T.C_BODY.index("    /* Optional CLI replay mode")
                T.C_BODY = T.C_BODY[:b0] + COUNT_MAIN
                self.assertLess(a0, b0)
                bc = T.build_bin()
                r = subprocess.run([str(T.LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True, text=True, timeout=600)
                self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-1500:])
                out[tag] = [l.split("|")[1:] for l in r.stdout.splitlines() if l.startswith("COUNT|")]
        self.assertEqual(len(out["new"]), 8)
        print("\n%-36s %12s %12s" % ("case (10 min)", "old win/off", "new win/off"))
        for (name, nw, noff, nt), (name2, ow, ooff, ot) in zip(out["new"], out["old"]):
            self.assertEqual(name, name2)
            print("%-36s %6s/%5ss %6s/%5ss  tier %s -> %s" % (name, ow, ooff, nw, noff, ot, nt))
            self.assertLessEqual(int(nw), int(ow), name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
