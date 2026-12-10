#!/usr/bin/env python3
"""np_slim (/data/bb_probe/np_slim): the netpool canvas rungs with less game DirectMemory (no toolchain).

H7 ideas 1-3, all behind one flag read once in plugin_load (np_slim_note, g_np_slim; absent = every rule as before):
1. the 4 MB margin beside a fresh scanout is NP_SLIM_MARGIN (0x40000) in np_dm_fits (NpFitIn.margin, 0 = 4 MB),
   canvas_dm_fits, avail_need_of and the one-buffer scanout rule of safe_try_activate;
2. the control and base blocks take FlexibleMemory first (canvas_ctl_flex, g_pre_gpu), so the netpool fit counts them
   in FlexibleMemory (in.own 0, lite_flex + own) when it holds them with the lite margin;
3. the np720 scanout is 64 KB-rounded and allocated on the 64 KB grid (alloc_mbufs stays 2 MB), logged as unproven.
Host-compiled: avail_need_of against np_fit for each form and rung, slim and not, at the need and 64 KB below.
"""
from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"


def read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def between(s: str, a: str, b: str) -> str:
    i = s.index(a)
    return s[i:s.index(b, i)]


class TestNpSlim(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.main = read("main.c")
        cls.np = read("netpool.h")
        cls.live = read("canvas_live.h")

    def test_flag(self) -> None:
        self.assertIn("static int g_np_slim = 0;", self.main)
        self.assertIn("#define NP_SLIM_MARGIN 0x40000u", self.main)
        self.assertIn("static inline size_t scan_margin(void) { return g_np_slim ? (size_t)NP_SLIM_MARGIN : (size_t)0x400000u; }",
                      self.main)
        fn = between(self.main, "static void np_slim_note(void)\n{", "\n}\n")
        self.assertIn('sceKernelOpen(LOG_DIR "/np_slim", 0, 0)', fn)
        self.assertIn("g_np_slim = fd >= 0;", fn)
        self.assertIn('lg("np_slim: on (" LOG_DIR "/np_slim): scanout margin 0x%x (was 0x400000)', fn)
        self.assertEqual(len(re.findall(r"^\s+g_np_slim = ", self.main, re.M)), 1, "set once, in np_slim_note")
        i = self.main.index("    np_slim_note();")
        self.assertLess(i, self.main.index("g_avail_need_fn = avail_need_bytes;", i))
        self.assertLess(i, self.main.index("if (!g_bench_enabled) debug_hooks_install();", i))

    def test_margin(self) -> None:
        self.assertIn("uint64_t margin;        /* np_slim (main.c): the margin beside a fresh scanout; 0 = the 4 MB */",
                      self.np)
        fits = between(self.np, "static int np_dm_fits(const NpFitIn *in, uint64_t rest)\n{", "\n}\n")
        self.assertIn("in->dm_big >= in->scan + (in->margin ? in->margin : 0x400000u)", fits)
        cdf = between(self.main, "static int canvas_dm_fits(size_t one, size_t pool)\n{", "\n}\n")
        self.assertIn("return big >= scan + scan_margin() && big >= scan + rest;", cdf)
        act = between(self.main, "static void safe_try_activate(uint32_t handle)", "static uint64_t g_pace_next = 0;")
        self.assertIn("if (n == 1 && dm_avail(mb_al) < need + scan_margin()) continue;", act)
        self.assertIn("((one + 0x1FFFFFu) & ~(size_t)0x1FFFFFu) + scan_margin(), dm_avail(0x200000)", act)

    def test_choose(self) -> None:
        ch = between(self.main, "static int canvas_np_choose(size_t one)\n{", "\n}\n")
        self.assertIn("in.margin = g_np_slim ? NP_SLIM_MARGIN : 0u;", ch)
        own = ch.index("if (g_np_slim && in.flex >= in.own + CV_LITE_FLEX_MARGIN) {")
        self.assertIn("in.lite_flex += in.own;\n            in.own = 0;", ch[own:own + 300])
        self.assertLess(ch.index("in.lite_flex = CV_LITE_FLEX_BYTES;"), own)
        self.assertLess(own, ch.index("form = np_fit(pl, &in);"))
        self.assertEqual(ch.count("in.scan = ((uint64_t)CV_720_SURFACE + 0xFFFFu) & ~(uint64_t)0xFFFFu;"), 1)
        self.assertEqual(ch.count("in.dm_big = in.dm_64k;"), 2)
        self.assertIn("NETPOOL np_slim at frame %u", ch)

    def test_own_in_flex(self) -> None:
        act = between(self.main, "static void safe_try_activate(uint32_t handle)", "static uint64_t g_pace_next = 0;")
        self.assertIn("if (!g_pre_gpu && (stream_3buf || g_np_slim)) {", act)
        flex = between(self.live, "static void canvas_ctl_flex(void)\n{", "\n}\n")
        self.assertIn("static void *(*cv_ctl_flex_fn)(size_t sz, size_t align) = 0;", self.live)
        self.assertIn("if (cv_ctl || !cv_ctl_flex_fn) return;", flex)
        self.assertIn("cv_ctl = (uint8_t *)cv_ctl_flex_fn(CV_CTL_BYTES, 0x10000u);", flex)
        note = between(self.main, "static void np_slim_note(void)\n{", "\n}\n")
        self.assertLess(note.index("if (fd < 0) return;"), note.index("cv_ctl_flex_fn = alloc_flex_gpu;"))
        self.assertIn("cv_ctl_phys = -1L;", flex)   # free_dm_block unmaps it as FlexibleMemory
        alloc = between(self.live, "static int canvas_ctl_alloc(void)\n{", "\n}\n")
        self.assertLess(alloc.index("canvas_ctl_flex();"), alloc.index("alloc_dm_range("))
        setup = between(self.live, "static int canvas_setup(void)\n{", "memset(cv_ctl, 0, CV_CTL_BYTES);")
        self.assertLess(setup.index("canvas_ctl_flex();"), setup.index("alloc_dm_range("))

    def test_scanout_64k(self) -> None:
        act = between(self.main, "static void safe_try_activate(uint32_t handle)", "static uint64_t g_pace_next = 0;")
        self.assertIn("size_t mb_al = (g_np_slim && g_cv_720 && g_cv_np && one == CV_720_SURFACE) ? 0x10000u : 0x200000u;",
                      act)
        self.assertIn("size_t need = (one * (size_t)n + mb_al - 1u) & ~(mb_al - 1u);", act)
        self.assertIn("np_slim: np720 scanout on the 64 KB grid: len 0x%zx align 0x%zx", act)
        self.assertIn("m = (uint8_t *)alloc_mbufs(need);", act)
        # alloc_mbufs itself is untouched (2 MB)
        mb = between(self.main, "static void *alloc_mbufs(size_t total)\n{", "\n}\n")
        self.assertEqual(mb.count("0x200000, 3 /*WC_GARLIC*/"), 2)
        self.assertNotIn("g_np_slim", mb)

    def test_sizes(self) -> None:
        cc = next((shutil.which(c) for c in ("clang", "cc", "gcc") if shutil.which(c)), None)
        if not cc:
            self.skipTest("no host C compiler")
        plan = read("canvas_plan.h")
        defs = "".join(m.group(0) + "\n" for m in re.finditer(r"^#define CV_[A-Z0-9_]+ [0-9]+u$", plan, re.M))
        ctl = re.search(r"^#define CV_CTL_BYTES (0x[0-9a-fA-F]+u)$", self.live, re.M).group(1)
        base = re.search(r"^#define GPU_SZ_BASE (0x[0-9a-fA-F]+u)$", self.main, re.M).group(1)
        lite = "".join(re.search(rf"^#define {n} .*$", self.live, re.M).group(0) + "\n"
                       for n in ("CV_LITE_POOL_RING", "CV_720_SURFACE"))
        src = (
            "#include <stdint.h>\n#include <stddef.h>\n#include <stdio.h>\n" + defs
            + f"#define CV_CTL_BYTES {ctl}\n#define GPU_SZ_BASE {base}\n#define NP_SLIM_MARGIN 0x40000u\n" + lite
            + between(self.np, "#define NP_NG 5", "#define NP_ALIGN")
            + between(self.np, "typedef struct {\n    uint32_t mask;", "} NpPlan;") + "} NpPlan;\n"
            + between(self.np, "typedef struct {\n    uint64_t scan;", "/* the rule of main.c canvas_dm_fits")
            + between(self.np, "static int np_dm_fits(const NpFitIn *in, uint64_t rest)\n{", "\n}\n") + "\n}\n"
            + between(self.np, "static int np_fit(const NpPlan *p, const NpFitIn *in)\n{", "\n}\n") + "\n}\n"
            + between(self.main, "static size_t avail_need_of(size_t one, size_t rest, int slim)\n{", "\n}\n") + "\n}\n"
            + between(self.main, "static size_t avail_need_rest(uint32_t mask)\n{", "\n}\n") + "\n}\n"
            + r"""
static int fits_at(uint32_t mask, size_t one, uint64_t free, int slim) {
    NpPlan p = {0}; p.mask = mask;
    NpFitIn in = {0};
    uint64_t al = slim && one == CV_720_SURFACE ? 0x10000u : 0x200000u;   /* canvas_np_choose */
    in.scan = ((uint64_t)one + al - 1u) & ~(al - 1u);
    in.dm_big = in.dm_64k = free; in.own = CV_CTL_BYTES + GPU_SZ_BASE;
    in.hist = CV_CODE_OFFSET - CV_HISTORY_OFFSET; in.lite_ring = CV_LITE_POOL_RING;
    in.flex = 1ull << 32; in.lite_flex = 0x1000000u; in.flex_margin = 0x800000u;
    in.margin = slim ? NP_SLIM_MARGIN : 0u;
    if (slim) { in.lite_flex += in.own; in.own = 0; }   /* FlexibleMemory holds control + base */
    return np_fit(&p, &in) != NP_FIT_NONE;
}
int main(void) {
    const size_t ones[3] = {0x800000u, 0xA00000u, CV_720_SURFACE};
    const uint32_t masks[3] = {NP_ALL, NP_ALL & ~(1u << NP_G_HISTORY), 1u << NP_G_HISTORY};
    for (int s = 0; s < 2; ++s)
        for (int m = 0; m < 3; ++m)
            for (int i = 0; i < 3; ++i) {
                size_t n = avail_need_of(ones[i], avail_need_rest(masks[m]), s);
                printf("%d %d %d 0x%zx %d %d\n", s, m, i, n, fits_at(masks[m], ones[i], n, s),
                       fits_at(masks[m], ones[i], n - 0x10000u, s));
            }
    return 0;
}
"""
        )
        with tempfile.TemporaryDirectory() as d:
            c = pathlib.Path(d) / "np_slim.c"
            c.write_text(src, encoding="utf-8")
            exe = pathlib.Path(d) / "np_slim"
            r = subprocess.run([cc, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", str(c), "-o",
                                str(exe)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            out = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30).stdout.split("\n")[:18]
        got = {(int(a), int(b), int(c)): (int(n, 16), f, g) for a, b, c, n, f, g in (x.split() for x in out)}
        for k, (n, f, g) in got.items():
            self.assertEqual((f, g), ("1", "0"), (k, hex(n)))   # fits at the need, not 64 KB below
        # all groups: before 12 / 14 / 8 MB, with np_slim scanout + 0.25 MB (np720 on the 64 KB grid)
        self.assertEqual([got[(0, 0, i)][0] for i in range(3)], [0xC00000, 0xE00000, 0x800000])
        self.assertEqual([got[(1, 0, i)][0] for i in range(3)], [0x840000, 0xA40000, 0x3D0000])
        for m in range(3):
            for i in range(3):
                self.assertLess(got[(1, m, i)][0], got[(0, m, i)][0])


if __name__ == "__main__":
    unittest.main()
