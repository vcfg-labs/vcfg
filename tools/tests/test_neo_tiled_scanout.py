#!/usr/bin/env python3
"""Source tests for the PS4 Pro (Neo) tiled scanout size and the cvmap diagnostics (no toolchain needed).

On a PS4 Pro with a tiled surface (alt_tile_mode in the T#) the GPU wrote our 1080p scanout at +0x800000, +0x833000 and
+0x855000, past the 0x800000 that pitch * align64(height) * 4 gives, and faulted (CUSA04865 console run, 2026-12-10).
The scanout is now sized align256(pitch) * align128(height) * 4 (0x900000 at 1080p) on Neo + tiled, in every build.
Base PS4 and linear surfaces keep the align64 size. cvmap (the per-frame buffer map) stays dev-only.
"""
from __future__ import annotations

import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
DEV = "#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE"
FAULTS = (0x800000, 0x833000, 0x855000)


def align(v: int, a: int) -> int:
    return (v + a - 1) & ~(a - 1)


def neo_tiled_scan_bytes(neo: bool, tidx: int, pitch: int, h: int) -> int:
    """Model of main.c neo_tiled_scan_bytes()."""
    if not neo or tidx == 8 or pitch < 640 or h < 360:
        return 0
    return align(align(pitch, 256) * align(h, 128) * 4, 0x80000)


def surface_stride(neo: bool, tidx: int, pitch: int, h: int, gap: int) -> int:
    """Model of main.c safe_surface_stride() for two game buffers `gap` bytes apart (no early reserve)."""
    one = gap if 0x100000 <= gap <= 0x4000000 and not gap & 0x7FFF else 0
    if pitch >= 640 and h >= 360:
        surf = align(pitch * align(h, 64) * 4, 0x80000)
        if surf >= 0x100000 and (not one or one > surf + 0x100000):
            one = surf
    neo_b = neo_tiled_scan_bytes(neo, tidx, pitch, h)
    if one and neo_b > one:
        one = neo_b
    return 0 if one < 0x100000 or one > 0x4000000 or one & 0x7FFF else one


class TestNeoTiledScanout(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.main = (SRC / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")

    def block(self, start: str) -> str:
        i = self.main.index(start)
        return self.main[i:self.main.index("\n}\n", i)]

    def test_sizes(self) -> None:
        # CUSA04865: 1920x1080, pitch 1920, game buffers 0x1100000 apart (interleaved: clamped to the computed size)
        for gap in (0x1100000, 0x800000):
            self.assertEqual(surface_stride(True, 10, 1920, 1080, gap), 0x900000, hex(gap))
            self.assertEqual(surface_stride(False, 10, 1920, 1080, gap), 0x800000, hex(gap))   # base PS4: unchanged
            self.assertEqual(surface_stride(True, 8, 1920, 1080, gap), 0x800000, hex(gap))     # linear: unchanged
        # 720p: pitch 1280 is 256-aligned and align128(720) == align64(720) == 768: the same 0x400000 on Neo and base
        self.assertEqual(surface_stride(True, 10, 1280, 720, 0x1000000), 0x400000)
        self.assertEqual(surface_stride(False, 10, 1280, 720, 0x1000000), 0x400000)
        for fault in FAULTS:
            self.assertGreaterEqual(fault, 0x800000)
            self.assertLess(fault, 0x900000)

    def test_helper_all_builds(self) -> None:
        fn = self.block("static size_t neo_tiled_scan_bytes(void)\n{")
        self.assertIn("if (!g_t_is_neo || tile_idx_now() == 8u || g_pitch < 640 || g_bh < 360) return 0;", fn)
        self.assertIn("(size_t)((g_pitch + 255u) & ~255u) * (size_t)((g_bh + 127u) & ~127u) * 4u", fn)
        self.assertIn("return (raw + 0x7FFFFu) & ~(size_t)0x7FFFFu;", fn)
        i = self.main.index("static size_t neo_tiled_scan_bytes(void)")
        last_if, last_end = self.main.rfind(DEV, 0, i), self.main.rfind("#endif", 0, i)
        self.assertGreater(last_end, last_if, "neo_tiled_scan_bytes must not be dev-gated")
        self.assertNotIn("scanpad", self.main)
        self.assertNotIn("/data/bb_probe/scanpad", self.main)

    def test_floor_in_both_allocations(self) -> None:
        fn = self.block("static size_t safe_surface_stride(void)\n{")
        i = fn.index("size_t neo = neo_tiled_scan_bytes();")
        self.assertGreater(i, fn.index("one = surf_sz;"))
        self.assertIn("if (one && neo > one) one = neo;", fn)
        self.assertLess(i, fn.index("return (one < 0x100000"))
        self.assertNotIn(DEV, fn)
        # early RegisterBuffers mbufs path (classic, not g_safe): the same floor before the stride check
        j = self.main.index("size_t neo_one = neo_tiled_scan_bytes();")
        self.assertGreater(j, self.main.index('lg("mbufs: using computed surface size'))
        self.assertLess(j, self.main.index('lg("mbufs: unexpected buffer stride'))

    def test_prodiag_need_uses_surface(self) -> None:
        fn = self.block("static void prodiag_log_frame120(uint32_t handle)")
        self.assertIn("size_t cv_full = cv_scan + CV_POOL_BYTES", fn)
        self.assertIn("size_t need = cv_scan + CV_POOL_BYTES", fn)

    def test_cvmap_dev_gated_bounded_and_called(self) -> None:
        i = self.main.index("static void cvmap_note(")
        gate = self.main.rindex("#if", 0, i)
        self.assertTrue(self.main.startswith(DEV, gate))
        self.assertIn("#define cvmap_note(path, game_idx, mid, tidx, slot, n) ((void)0)", self.main)
        fn = self.block("static void cvmap_note(")
        self.assertIn("if (g_cvmap_n >= CVMAP_FRAMES) return;", fn)
        self.assertIn("neo_tiled=0x%zx", fn)
        self.assertIn("#define CVMAP_FRAMES 8u", self.main)
        for call in ("cvmap_note(1u, index, mid, tidx, slot, n);", "cvmap_note(2u, u_idx, mid, tidx, slot, n);"):
            self.assertEqual(self.main.count(call), 1, call)
            self.assertLess(self.main.rindex("n = canvas_build(&mine", 0, self.main.index(call)), self.main.index(call))
        self.assertIn("g_ext_one = one;", self.main)


if __name__ == "__main__":
    unittest.main()
