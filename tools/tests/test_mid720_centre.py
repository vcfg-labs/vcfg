#!/usr/bin/env python3
"""The generated frame on the 1280x720 surface (netpool's 720 rung) lies where the real frames lie, and every pixel of it is made for its place.

The scanout stretches the surface by 1.5: its pixel i is shown around 1.5 (i + .5) of the 1080p picture. Until 2.38-beta4 the passes made all
1080p pixels and stored the first two of three: every generated frame stood half a pixel right and down of the real ones, the whole picture
shook at the game's rate (card, CUSA04529, 2026-12-28). Then the first and the last of three: the place was right, but each third row and column
was missing, thin strokes broke in every second frame, and the GPU still paid for nine pixels to keep four. Now the variants walk the surface.
Runs the real code of canvas/emit.py (IR.grid720, tex, tstore, _tstore_mid_ft) with numbers instead of IR values, and reads the plan."""
import pathlib
import re
import struct
import sys
import unittest

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "classic" / "canvas"))
import emit  # noqa: E402

W, H = 1280, 720


class Numbers(emit.IR):
    """IR whose values are arrays: one entry per lane of the whole dispatch"""

    def __init__(self):
        super().__init__({}, {})
        self.mid720 = True
        gx, tid = np.meshgrid(np.arange(W * H // 64), np.arange(64), indexing="ij")
        self.at = {"%gx": gx.ravel(), "%tid": tid.ravel()}

    def val(self, a):
        if isinstance(a, str) and a.startswith("0x"):
            return np.float32(struct.unpack(">d", bytes.fromhex(a[2:]))[0])
        return self.at[a] if isinstance(a, str) else a

    def keep(self, v):
        self.n += 1
        self.at[f"%n{self.n}"] = v
        return f"%n{self.n}"

    def op(self, op, a, b, typ="i32"):
        a, b = self.val(a), self.val(b)
        return self.keep({"add": lambda: a + b, "or": lambda: a | b, "and": lambda: a & b, "shl": lambda: a << b, "lshr": lambda: a >> b,
                          "urem": lambda: a % b, "udiv": lambda: a // b, "fadd": lambda: np.float32(a) + np.float32(b),
                          "fmul": lambda: np.float32(a) * np.float32(b)}[op]())

    def cast(self, op, x, t1, t2):
        return self.keep(self.val(x).astype({"sitofp": np.float32, "fptosi": np.int64}[op]))

    def desc(self, off, n=4):
        return f"%desc{off}"

    def v(self, expr):
        self.e(expr)
        return "%call"


def call(line, name):
    """the operands %n.. of an image call"""
    return re.findall(r"(?:i32|float) (%n\d+)", line[line.index(name):])


class Centre(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.k = Numbers()
        cls.x, cls.y = cls.k.grid720()

    def test_a_lane_for_each_pixel_of_the_surface(self):
        k = self.k
        self.assertEqual((k.gx, k.gy), (W * H // 64, 1))
        i, j = k.val(k.pixel720(self.x)), k.val(k.pixel720(self.y))
        self.assertTrue(((i >= 0) & (i < W) & (j >= 0) & (j < H)).all())
        self.assertTrue((np.bincount(j * W + i, minlength=W * H) == 1).all(), "each pixel of the surface once")
        sq = (i // 8 + j // 8 * (W // 8)).reshape(-1, 64)
        self.assertTrue((sq == sq[:, :1]).all(), "a wave has a square of 8x8")

    def test_the_place_is_the_centre(self):
        k = self.k
        for p, size, n in ((self.x, 1920, W), (self.y, 1080, H)):
            i, at, uv, near = k.val(k.pixel720(p)), k.val(k.cf(p)), k.val(k.at720[p][1]), k.val(p)
            np.testing.assert_array_equal(at + .5, 1.5 * (i + .5))
            self.assertLess(np.abs(uv * n - (i + .5)).max(), 2e-4)
            self.assertLessEqual(np.abs(near - at).max(), .25, "the nearest 1080p pixel, for cells and vectors")
            self.assertTrue(((near >= 0) & (near < size)).all())
            self.assertEqual((near - at).sum(), 0)
            np.testing.assert_array_equal(k.val(k.cell(p)), near >> 2)

    def test_colours_come_from_the_place_and_go_to_the_pixel(self):
        for name in ("a", "b"):
            k = self.k
            k.code = []
            k.tex(name, self.x, self.y, mask=7)
            self.assertEqual(call(k.code[-1], "image.sample.lz"), [k.at720[self.x][1], k.at720[self.y][1]])
        want = [k.val(k.pixel720(p)) for p in (self.x, self.y)]
        for store in (lambda: k.tstore("mid", self.x, self.y, "%c"), lambda: emit._tstore_mid_ft(k, dict(fttable=0), self.x, self.y, "%c")):
            k.code = []
            k.compare = lambda *a: "%flag"
            store()
            lines = [ln for ln in k.code if "image.store" in ln]
            self.assertTrue(lines)
            for ln in lines:
                for got, w in zip(call(ln, "image.store"), want):
                    np.testing.assert_array_equal(k.val(got), w)
            self.assertFalse([ln for ln in k.code if "m720" in ln], "nothing is thrown away")

    def test_every_variant_walks_the_surface(self):
        plan = (ROOT / "classic" / "source" / "canvas_plan.h").read_text(encoding="utf-8")
        rows = re.findall(r'\{ "(\w+)", cv_\w+, \d+u, 0x\w+u, 0x\w+u, (\d+)u, (\d+)u, ', plan)
        small = {n: (int(a), int(b)) for n, a, b in rows if "_720" in n}
        self.assertEqual(set(small.values()), {(W * H // 64, 1)}, small)
        self.assertEqual(len(small), 9)
        for n in small:       # the 1080p form of each: as it was
            self.assertIn((n.replace("_720", ""), str(1920 * 1080 // 64), "1"), rows)

    def test_every_dispatch_of_a_variant_has_its_own_size(self):
        live = (ROOT / "classic" / "source" / "canvas_live.h").read_text(encoding="utf-8")
        sets = [m.end() for m in re.finditer(r"SET_PASS\(cv_pass720\[\w+\]\.offset", live)]
        self.assertGreaterEqual(len(sets), 4)
        for at in sets:
            after = live[at:at + 900]
            self.assertRegex(after[after.index("PKT3(0x15, 4, 1)"):][:260], r"(?s)cv_pass720\[\w+\]\.gx.*cv_pass720\[\w+\]\.gy")


if __name__ == "__main__":
    unittest.main()
