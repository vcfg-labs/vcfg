#!/usr/bin/env python3
"""Source tests for the field-log crash fixes (no toolchain needed).

1. Frame-120 safe-mode step rotates crash-<CUSA>.txt to crash-<CUSA>.prev.txt instead of deleting it.
2. PS4 Pro watchdog black_frame does not trip on a dark game scene (luma ~4/255, mid samples all zero).
3. Builds embed a short git sha (-DVCFG_GIT_SHA), falling back to "unknown".
"""
from __future__ import annotations

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def rd(*p: str) -> str:
    return (ROOT.joinpath(*p)).read_text(encoding="utf-8")


class TestCrashfixFieldlogs(unittest.TestCase):
    def test_crash_report_rotated(self) -> None:
        main = rd("classic", "source", "main.c")
        i = main.index('snprintf(cpath, sizeof(cpath), LOG_DIR "/crash-%s.txt", g_title_id);')
        blk = main[i - 200:i + 900]
        self.assertIn('LOG_DIR "/crash-%s.prev.txt"', blk)
        self.assertIn("boot_rotate_prev(cpath, ppath)", blk)   # rotates only if crash-<id>.txt exists
        self.assertNotIn("sceKernelUnlink", blk)               # a healthy boot must not delete the older .prev
        bs = rd("classic", "source", "boot_stage.h")
        h = bs[bs.index("static int boot_rotate_prev("):]
        h = h[:h.index("\n}\n")]
        self.assertNotIn("sceKernelUnlink", h)
        self.assertLess(h.index("sceKernelOpen(src"), h.index("sceKernelRename(src, dst)"))
        # the rotation site and ss_prev_crash_read (PR #1: ps4_stat only, never deletes)
        # upgrade rotation, plugin_load mtime snapshot, frame-120 rotation, ss_prev_crash_read: all stat or rename, never unlink
        # + beta21 mem_strikes_read and beta_exp_heal (ps4_stat mtime only)
        self.assertEqual(main.count('LOG_DIR "/crash-%s.txt", g_title_id'), 7)
        bx = main[main.index("static void beta_exp_heal(void)"):]
        self.assertNotIn("sceKernelUnlink", bx[:bx.index("\n}\n")])
        rd_fn = main[main.index("static int ss_prev_crash_read(void)"):]
        self.assertNotIn("sceKernelUnlink", rd_fn[:rd_fn.index("\n}\n")])

    def test_black_frame_ignores_dark_scene(self) -> None:
        h = rd("classic", "source", "prodiag.h")
        luma_min = int(re.search(r"PRO_WD_LUMA_MIN\s+(\d+)u", h).group(1))
        consec = int(re.search(r"PRO_WD_BLACK_CONSEC\s+(\d+)u", h).group(1))
        self.assertGreater(luma_min, 139180)          # field log: tripped at luma=139180 (~4/255)
        self.assertGreaterEqual(luma_min, 16 * 32400)  # >= 16/255 mean over 240x135
        self.assertGreaterEqual(consec, 30)

    def test_inert_reason_names_real_cause_before_no_mbuf(self) -> None:
        main = rd("classic", "source", "main.c")
        i = main.index('"INERT: HDR/FMT 0x%x"')
        blk = main[i:i + 1800]
        a = blk.index('"60FPS NATIVE (FG OFF)"')
        b = blk.index('"FG OFF (CONFIG)"')
        c = blk.index('"INERT: NO MBUF (%d)"')
        self.assertLess(a, c)   # framegen=0 / det60 with mbufs never tried must not read as NO MBUF
        self.assertLess(b, c)
        self.assertIn("g_mbuf_state == 0", blk[:c])

    def test_no_mbuf_refusal_logs_the_numbers(self) -> None:
        main = rd("classic", "source", "main.c")
        i = main.index('"INERT: NO MBUF (%d)"')
        blk = main[i:i + 4000]
        a = blk.index("memcpy(g_inert_reason, safe_reason")
        d = blk.index("NO MBUF detail: need=0x%zx largest free 2M=0x%zx 64K=0x%zx reserve=0x%zx")
        self.assertLess(a, d)   # the reason is final there
        self.assertIn('!strncmp(g_inert_reason, "INERT: NO MBUF", 14)', blk[a:d])

    def test_build_embeds_git_sha(self) -> None:
        self.assertIn("-DVCFG_GIT_SHA=$GITSHA", rd("classic", "build.sh"))


if __name__ == "__main__":
    unittest.main()
