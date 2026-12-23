#!/usr/bin/env python3
"""Issue #41 overlay only from config-<TITLE>.ini (classic/source/main.c read_mode_raw, plugin_load, vout_fg_ctx_init).

Base Slim 12-18 (CUSA18723, framegen=0 overlay=1 overlay_only=1, started by the system): 'injection mode 0 ... inert=FG
OFF (CONFIG)' and no overlay_only line. read_mode_raw returned 0 for every framegen=0 config, so plugin_load never took
its 'g_ov_only && m == 8' branch and frame 120 never ran safe_try_activate (the counter-only set-up).

Host-compiled: read_mode_raw's decision on stub configs. Source checks: the plugin_load gate, the frame-120 path, and
the 'config (...)' and 'injection mode' lines print overlay_only.
"""
from __future__ import annotations

import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
MAIN_C = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")


def fn(head: str) -> str:
    i = MAIN_C.index(head)
    return MAIN_C[i:MAIN_C.index("\n}\n", i) + 3]


def cc() -> str | None:
    return next((shutil.which(c) for c in ("cc", "gcc", "clang") if shutil.which(c)), None)


STUBS = r"""
#include <stdio.h>
#include <string.h>
#define LOG_DIR "/data/bb_probe"
typedef struct { int framegen, mode, overlay, overlay_only, target_hz; } fg_config_t;
static char g_title_id[16] = "CUSA18723";
static int g_adapt_early_crashes = 0, g_boot_fg_off, g_ov_only;
static fg_config_t g_file;   /* what config-<TITLE>.ini says */
static void init_title_id(void) {}
static void cfg_defaults(fg_config_t *c) { memset(c, 0, sizeof(*c)); c->framegen = 1; c->mode = 8; }
static int sceKernelOpen(const char *p, int f, int m) { (void)p; (void)f; (void)m; return -1; }
static long sceKernelRead(int fd, void *b, size_t n) { (void)fd; (void)b; (void)n; return 0; }
static int sceKernelClose(int fd) { (void)fd; return 0; }
static int parse_ini_file(const char *p, fg_config_t *c, void *h)
{
    (void)h;
    if (!strstr(p, "config-")) return 0;
    *c = g_file;
    return 1;
}
static void load_adapt_ini(fg_config_t *c, void *h) { (void)c; (void)h; }
"""

DRIVER = r"""
int main(void)
{
    int fg, ov, ovo, ec;
    for (fg = 0; fg < 2; fg++) for (ov = 0; ov < 2; ov++) for (ovo = 0; ovo < 2; ovo++) for (ec = 0; ec < 3; ec += 2) {
        g_file.framegen = fg; g_file.mode = 8; g_file.overlay = ov; g_file.overlay_only = ovo;
        g_adapt_early_crashes = ec;
        printf("fg=%d ov=%d ovo=%d ec=%d -> %d\n", fg, ov, ovo, ec, read_mode_raw());
        if (fg || ec) continue;
        /* MENU: asked again in the running game, after the menu has saved FG on and 120 Hz: the start stays what it was */
        g_ov_only = read_mode_raw() == 8; g_boot_fg_off = 1;
        g_file.framegen = 1; g_file.target_hz = 120;
        printf("later fg=%d ov=%d ovo=%d ec=%d -> %d\n", fg, ov, ovo, ec, read_mode_raw());
        g_boot_fg_off = g_ov_only = g_file.target_hz = 0;
    }
    return 0;
}
"""


@unittest.skipUnless(cc(), "no host C compiler")
class TestReadModeRaw(unittest.TestCase):
    def test_modes(self) -> None:
        src = STUBS + fn("static int read_mode_raw(void)") + DRIVER
        with tempfile.TemporaryDirectory() as d:
            c = pathlib.Path(d) / "t.c"
            c.write_text(src, encoding="utf-8")
            exe = pathlib.Path(d) / "t"
            r = subprocess.run([cc(), "-std=gnu11", "-Wall", "-Wextra", "-Werror", str(c), "-o", str(exe)],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            out = dict(ln.split(" -> ") for ln in subprocess.run([str(exe)], capture_output=True, text=True).stdout.splitlines())
        # overlay only: mode 8 (the counter-only branch); not after two early crashes
        self.assertEqual(out["fg=0 ov=1 ovo=1 ec=0"], "8")
        self.assertEqual(out["fg=0 ov=1 ovo=1 ec=2"], "0")
        # framegen=0 without overlay_only, or with the overlay off: mode 0 as before
        for k in ("fg=0 ov=0 ovo=0 ec=0", "fg=0 ov=1 ovo=0 ec=0", "fg=0 ov=0 ovo=1 ec=0"):
            self.assertEqual(out[k], "0", k)
        # framegen=1: the configured mode, overlay_only changes nothing
        for k in ("fg=1 ov=0 ovo=0 ec=0", "fg=1 ov=1 ovo=1 ec=0"):
            self.assertEqual(out[k], "8", k)
        self.assertEqual(out["fg=1 ov=1 ovo=1 ec=2"], "0")
        later = [k for k in out if k.startswith("later")]
        self.assertEqual(len(later), 4)
        for k in later:
            self.assertEqual(out[k], out[k[6:]], k)


class TestSource(unittest.TestCase):
    def test_parse_and_flag(self) -> None:
        self.assertIn('else if (strcmp(key, "overlay_only") == 0) c->overlay_only = (val != 0);', MAIN_C)
        self.assertIn("g_ov_only          = c.overlay_only && !c.framegen && c.overlay > 0;", MAIN_C)

    def test_boot_gate_and_frame_120(self) -> None:
        pl = MAIN_C[MAIN_C.index("plugin_load(s32 argc"):]
        self.assertIn("int m = g_bench_enabled ? 8 : read_mode_raw();", pl)
        self.assertIn("if (g_ov_only && m == 8 && !g_safe_never) {", pl)
        self.assertIn("g_inject_on = read_mode_raw();", fn("static void vout_fg_ctx_init(uint32_t handle, int from_vout)"))
        self.assertIn("safe mode frame %u: overlay_only -> counter overlay only", fn("static void safe_try_activate(uint32_t handle)"))

    def test_log_lines(self) -> None:
        self.assertIn("force_fg=%d overlay_only=%d\\n", MAIN_C)
        self.assertIn("overlay=%d, overlay_only=%d, inert='%s'", MAIN_C)
        self.assertIn("g_cfg.upscale, g_cfg.overlay, g_ov_only, g_inert_reason", MAIN_C)


if __name__ == "__main__":
    unittest.main()
