#!/usr/bin/env python3
"""avail_need (/data/bb_probe/avail_need): the late AvailableDirectMemorySize cut sized to the canvas rung (no toolchain).

The generic late branch of sceKernelAvailableDirectMemorySize_hook (debug_hooks.h) reports 8 MB less so the game leaves
one mid buffer. With the flag, on a netpool title (g_np.on), it keeps what the netpool rung that will be tried needs in
game DirectMemory: the rule of np_dm_fits (netpool.h) without a display reserve, the 2 MB-rounded scanout + max(the 4 MB
margin, control + base). Host-compiled: avail_need_of (main.c) against np_dm_fits for each rung (1080p linear, Neo
tiled, np720), at the need it fits and 64 KB below it does not. Without the flag (or without the netpool) the cut stays
the flat 8 MB.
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


class TestAvailNeed(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.main = read("main.c")
        cls.hooks = read("debug_hooks.h")
        cls.np = read("netpool.h")
        cls.live = read("canvas_live.h")

    def test_hook_branch(self) -> None:
        hook = between(self.hooks, "int32_t sceKernelAvailableDirectMemorySize_hook(", "\n}\n")
        late = hook[hook.index("} else if (!g_pre_mem && g_cfg.shave_mode != 1"):]
        self.assertIn("size_t need = g_avail_need_fn ? g_avail_need_fn() : 0u;", late)
        self.assertIn("size_t base = need ? need : 0x800000u;", late)   # default: the flat 8 MB
        self.assertIn("if (out_lo + out_hi < base) {", late)
        self.assertIn("size_t keep = (align > base) ? align : base;", late)
        self.assertIn('need ? "the canvas rung (avail_need)" : "1 mid buffer"', late)
        # the pointer is declared in the part the trace harnesses extract (HOOKS_CORE): NULL there, the flat 8 MB
        core = between(self.hooks, "static size_t dm_avail_range(", "static void debug_hooks_install(void)")
        self.assertIn("static size_t (*g_avail_need_fn)(void);", core)

    def test_flag_and_install(self) -> None:
        fn = between(self.main, "static size_t avail_need_bytes(void)\n{", "\n}\n")
        self.assertIn('sceKernelOpen(LOG_DIR "/avail_need", 0, 0)', fn)
        self.assertIn("if (!on || !g_np.on) return 0;", fn)
        self.assertIn("avail_need_of(np720 ? CV_720_SURFACE : neo_tiled ? 0xA00000u : 0x800000u)", fn)
        self.assertIn("avail_need: on, the late AvailableDirectMemorySize cut is 0x%zx", fn)
        # set before the hooks go in
        i = self.main.index("g_avail_need_fn = avail_need_bytes;")
        self.assertLess(i, self.main.index("if (!g_bench_enabled) debug_hooks_install();", i))

    def test_need_matches_np_dm_fits(self) -> None:
        cc = next((shutil.which(c) for c in ("clang", "cc", "gcc") if shutil.which(c)), None)
        if not cc:
            self.skipTest("no host C compiler")
        ctl = re.search(r"^#define CV_CTL_BYTES (0x[0-9a-fA-F]+u)$", self.live, re.M).group(1)
        base = re.search(r"^#define GPU_SZ_BASE (0x[0-9a-fA-F]+u)$", self.main, re.M).group(1)
        surf720 = re.search(r"^#define CV_720_SURFACE (.*)$", self.live, re.M).group(1)
        fit_in = between(self.np, "typedef struct {\n    uint64_t scan;", "} NpFitIn;") + "} NpFitIn;\n"
        fits = between(self.np, "static int np_dm_fits(const NpFitIn *in, uint64_t rest)\n{", "\n}\n") + "\n}\n"
        need_of = between(self.main, "static size_t avail_need_of(size_t one)\n{", "\n}\n") + "\n}\n"
        src = (
            "#include <stdint.h>\n#include <stddef.h>\n#include <stdio.h>\n"
            f"#define CV_CTL_BYTES {ctl}\n#define GPU_SZ_BASE {base}\n#define CV_720_SURFACE {surf720}\n"
            + fit_in + fits + need_of +
            "static int fits_at(size_t one, uint64_t free) {\n"
            "    NpFitIn in = {0};\n"
            "    in.scan = ((uint64_t)one + 0x1FFFFFu) & ~(uint64_t)0x1FFFFFu;\n"
            "    in.dm_big = in.dm_64k = free; in.own = CV_CTL_BYTES + GPU_SZ_BASE;\n"
            "    return np_dm_fits(&in, 0);\n}\n"
            "int main(void) {\n"
            "    const size_t ones[3] = {0x800000u, 0xA00000u, CV_720_SURFACE};\n"
            "    for (int i = 0; i < 3; ++i) {\n"
            "        size_t n = avail_need_of(ones[i]);\n"
            "        printf(\"0x%zx %d %d\\n\", n, fits_at(ones[i], n), fits_at(ones[i], n - 0x10000u));\n"
            "    }\n"
            "    return 0;\n}\n"
        )
        with tempfile.TemporaryDirectory() as d:
            c = pathlib.Path(d) / "avail_need.c"
            c.write_text(src, encoding="utf-8")
            exe = pathlib.Path(d) / "avail_need"
            r = subprocess.run([cc, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", str(c), "-o",
                                str(exe)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            out = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30).stdout.split("\n")
        # 1080p linear 12 MB, Neo tiled 14 MB, np720 8 MB: each fits at its need and not 64 KB below
        self.assertEqual(out[:3], ["0xc00000 1 0", "0xe00000 1 0", "0x800000 1 0"])


if __name__ == "__main__":
    unittest.main()
