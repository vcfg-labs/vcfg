#!/usr/bin/env python3
"""Source tests for ring_auto (/data/bb_probe/ring_auto): the ring modes without the canvas_ring list (no toolchain).

Memory diet S3: the lite ring (2) and the pc-lite ring (4) read frame A from the game's previous buffer instead of an
8 MB history. They were only for titles listed in canvas_ring. With the flag they are also open to any title on a
3/4-buffer ring when neither the full nor the lite-with-history pool fits; LOG_DIR/ring_deny-<CUSA> keeps a title off.
canvas_ring stays a force. Without the flag nothing changes.
"""
from __future__ import annotations

import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"


def between(s: str, a: str, b: str) -> str:
    i = s.index(a)
    return s[i:s.index(b, i)]


class TestRingAuto(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.main = (SRC / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")

    def test_flag_and_deny(self) -> None:
        fn = between(self.main, "static int canvas_ring_auto(void)\n{", "\n}\n")
        self.assertIn('sceKernelOpen(LOG_DIR "/ring_auto", 0, 0)', fn)
        self.assertIn('LOG_DIR "/ring_deny-%s", g_title_id', fn)
        self.assertIn("static int on = -1;", fn)
        self.assertIn("canvas ring_auto: %s", fn)
        # the deny file is read only when the flag is on, and turns it off
        self.assertLess(fn.index('"/ring_auto"'), fn.index('"/ring_deny-%s"'))
        self.assertIn("on = 0;", fn)

    def test_ring_ok(self) -> None:
        fn = between(self.main, "static int canvas_ring_ok(void)\n{", "\n}\n")
        self.assertIn("g_ngame >= 3 && g_ngame <= 4 && !g_runtime_2buf && (canvas_ring_listed() || canvas_ring_auto())", fn)
        # the list is asked first: a listed title never reads ring_auto (a force)
        self.assertLess(fn.index("canvas_ring_listed()"), fn.index("canvas_ring_auto()"))

    def test_users(self) -> None:
        lite = between(self.main, "static int canvas_lite_choose(size_t one, int force_pcl)", "\n}\n")
        self.assertIn("int ring_ok = canvas_ring_ok(), mode = 0;", lite)
        # the ring only after the history form did not fit
        self.assertLess(lite.index("if (canvas_dm_fits(one, CV_LITE_POOL_HIST)) mode = 1;"),
                        lite.index("else if (ring_ok && canvas_dm_fits(one, CV_LITE_POOL_RING)) mode = 2;"))
        self.assertIn("(ring_ok && canvas_dm_fits(one, CV_PCL_POOL_RING)) ? 4", lite)
        short = between(self.main, "static void ladder_record_cv_shortfall(size_t one, const char *why)", "\n}\n")
        self.assertIn("int ring_ok = flex_ok && canvas_ring_ok();", short)
        # canvas_lite_choose runs only where the full pool does not fit
        act = between(self.main, "static void safe_try_activate(uint32_t handle)", "static uint64_t g_pace_next")
        self.assertIn("!one_cv || !canvas_dm_fits(one_cv, CV_POOL_BYTES)) {\n            g_cv_lite = canvas_lite_choose(", act)
        self.assertEqual(self.main.count("canvas_ring_listed()"), 1)


if __name__ == "__main__":
    unittest.main()
