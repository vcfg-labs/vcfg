#!/usr/bin/env python3
"""GOVGAP (Elden Ring CUSA18723, report 152A20): the budget governor measured "whose load it is" every 30 s, always "back on tier 0", each
window without FG a visible ~1.6 s fps dip. cv_gov_gap_next (canvas_live.h) doubles the minimum gap before the next
window without generation after a window that ends the same way (same tier), up to 5 min; another verdict or a governor
reset puts it back to the base 30 s. Thresholds and decisions are untouched.
Host-compiled: the pure helper. Source checks: where the gap is set, reset and applied.
"""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CV = (ROOT / "classic" / "source" / "canvas_live.h").read_text(encoding="utf-8").replace("\r\n", "\n")


def between(s, a, b):
    i = s.index(a)
    return s[i:s.index(b, i)]


class GovGap(unittest.TestCase):
    def test_helper(self):
        cc = next((shutil.which(c) for c in ("clang", "cc", "gcc") if shutil.which(c)), None)
        if not cc:
            self.skipTest("no host C compiler")
        defs = "".join(l + "\n" for l in CV.split("\n") if l.startswith(("#define CV_GOV_MEAS_GAP_US", "#define CV_GOV_GAP_MAX_US")))
        fn = between(CV, "static uint64_t cv_gov_gap_next(", "\n}\n") + "\n}\n"
        src = ("#include <stdio.h>\n#include <stdint.h>\n" + defs + fn +
               "int main(void) {\n    uint64_t g = 0;\n"
               "    for (int i = 0; i < 6; i++) { g = cv_gov_gap_next(g, 1); printf(\"%llu\\n\", (unsigned long long)(g / 1000000ull)); }\n"
               "    g = cv_gov_gap_next(g, 0); printf(\"%llu\\n\", (unsigned long long)(g / 1000000ull));\n"
               "    g = cv_gov_gap_next(g, 1); printf(\"%llu\\n\", (unsigned long long)(g / 1000000ull));\n    return 0;\n}\n")
        with tempfile.TemporaryDirectory() as d:
            c = pathlib.Path(d) / "g.c"
            c.write_text(src, encoding="utf-8")
            exe = pathlib.Path(d) / "g"
            r = subprocess.run([cc, "-std=gnu11", "-Wall", "-Wextra", "-Werror", str(c), "-o", str(exe)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            out = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30).stdout.split()
        # 30 s base: same verdict 60, 120, 240, then the 300 s cap; a new verdict -> 30 s; the same again -> 60
        self.assertEqual(out, ["60", "120", "240", "300", "300", "300", "30", "60"])

    def test_wiring(self):
        gov = between(CV, "static void cv_gov_reset(void)", "\n}\n")
        self.assertIn("cv_gov_gap_us = 0ull; cv_gov_gap_tier = 4u;", gov)
        win = between(CV, "if (cv_gov_meas) {   /* the window without generation */", "if ((cv_gov_trial == 3u")
        dear = between(win, "if (cv_gov_dear) {", "uint32_t t = cv_gov_meas_tier")
        self.assertIn("cv_gov_gap_us = 0ull;", dear, "another verdict resets the gap")
        self.assertLess(win.index("cv_gov_gap_next(cv_gov_gap_us, cv_gov_gap_tier == cv_gov_meas_tier)"),
                        win.index("back on tier %u for its own fresh window"))
        self.assertIn("cv_gov_quant_wait(cv_gov_gap_us ? cv_gov_gap_us : CV_GOV_MEAS_GAP_US, quant && cv_gov_quant_first_gap(cv_gov_gap_us))", CV)   # QUANT: test_gov_quant.py
        self.assertEqual(CV.count("CV_GOV_MEAS_GAP_US ?"), 0)


if __name__ == "__main__":
    unittest.main()
