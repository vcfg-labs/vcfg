#!/usr/bin/env python3
"""CUSA11560 registers its display buffers at 3..5 and never at 0: the first group gives the handle and the attributes.

Before, only a group at index 0 did, so our own late group was registered as 0x0 (0x80290005) and frame generation
refused itself with 4.8 GB of free memory. The two statements of sceVideoOutRegisterBuffers_hook are compiled as is.
"""
import re
import shutil
import subprocess
import tempfile
import pathlib
import unittest

from test_pace_resync import MAIN_C

MODEL = r"""
#include <stdint.h>
#include <stdio.h>
typedef struct { uint32_t format, tilingMode, width, height; } VoAttr;
static VoAttr g_attr;
static int32_t g_handle = -1;
static uint32_t g_bw, g_bh;
static void reg(int32_t handle, int32_t startIndex, const VoAttr *attr)
{
%s
    if (attr && !is_aux_plane) { g_bw = attr->width; g_bh = attr->height; }
}
int main(void)
{
    VoAttr main4k = {0x88740000u, 0, 3840, 2160}, aux = {0x80000000u, 1, 1280, 720}, hd = {0x80000000u, 0, 1920, 1080};
    reg(7, 3, &main4k);
    printf("%%d %%u %%x\n", g_handle, g_attr.width, g_attr.format);
    reg(8, 6, &aux);
    printf("%%d %%u %%x\n", g_handle, g_attr.width, g_attr.format);
    reg(9, 0, &hd);
    printf("%%d %%u %%x\n", g_handle, g_attr.width, g_attr.format);
    return 0;
}
"""


class FirstGroupIndex(unittest.TestCase):
    def test_first_group_above_index_zero(self):
        cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
        if not cc:
            self.skipTest("no C compiler")
        aux = re.search(r"^    int is_aux_plane = .*?;\n", MAIN_C, re.M | re.S)
        save = re.search(r"^    if \(attr && .*\{ g_handle = handle; g_attr = \*attr; \}\n", MAIN_C, re.M)
        self.assertTrue(aux and save)
        with tempfile.TemporaryDirectory() as d:
            c, exe = pathlib.Path(d, "m.c"), pathlib.Path(d, "m")
            c.write_text(MODEL % (aux.group(0) + save.group(0)))
            subprocess.run([cc, "-o", str(exe), str(c)], check=True)
            out = subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout.splitlines()
        self.assertEqual(out[0], "7 3840 88740000")   # the first group, at index 3
        self.assertEqual(out[1], "7 3840 88740000")   # a later plane of another size changes nothing
        self.assertEqual(out[2], "9 1920 80000000")   # a group at index 0 always counts


if __name__ == "__main__":
    unittest.main()
