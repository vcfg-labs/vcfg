#!/usr/bin/env python3
"""BB KIT (classic/source/bb_kit.h): the plugin writes the app's kit into /data/bb_probe where the folder never got one (PKG of 2.38-beta3).

The real function on a folder of the PC: nothing there -> every file with the bytes of launcher/assets/bb_probe, but debug_log (the player's
switch); one of the two asked files there -> nothing is touched, also when others are missing; files of the player stay as they are; a write
that fails leaves the next start to try again. The generated data is what the assets say. plugin_load: behind "turned off", before the first reader."""
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC, KIT = ROOT / "classic" / "source", ROOT / "launcher" / "assets" / "bb_probe"
MAIN = (SRC / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
C = r"""
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <fcntl.h>
#include <io.h>
#include <direct.h>
#include <stdint.h>
typedef long long kit_ssize;
#define ssize_t kit_ssize
#define LOG_DIR "/data/bb_probe"
static int fail_at = -1, writes;
static const char *at(const char *p) { static char b[300]; snprintf(b, sizeof(b), "%s%s", getenv("KIT_ROOT"), p + strlen("/data")); return b; }
static int sceKernelOpen(const char *p, int flags, int mode) { return _open(at(p), flags == 0x601 ? _O_WRONLY | _O_CREAT | _O_TRUNC | _O_BINARY : _O_RDONLY | _O_BINARY, 0600); }
static int sceKernelClose(int fd) { return _close(fd); }
static int sceKernelMkdir(const char *p, int m) { return _mkdir(at(p)); }
static int sceKernelUnlink(const char *p) { return _unlink(at(p)); }
static ssize_t sceKernelWrite(int fd, const void *b, size_t n) { return ++writes == fail_at ? -1 : _write(fd, b, (unsigned)n); }
#include "bb_kit.h"
int main(int argc, char **argv) { if (argc > 1) fail_at = atoi(argv[1]); bb_kit_restore(); printf("%d", g_bb_kit_done); return 0; }
"""


class Kit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        c, cls.exe = pathlib.Path(cls.td.name) / "k.c", pathlib.Path(cls.td.name) / "k.exe"
        c.write_text(C, encoding="utf-8")
        subprocess.run(["clang", "-O1", "-Wall", "-Werror", "-Wno-unused-parameter", "-Wno-deprecated-declarations", "-D_CRT_SECURE_NO_WARNINGS", "-D_CRT_NONSTDC_NO_WARNINGS", f"-I{SRC}", str(c), "-o", str(cls.exe)], check=True)
        cls.want = {p.name: p.read_bytes() for p in KIT.iterdir() if p.name != "debug_log"}

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def start(self, root, *a):
        return int(subprocess.run([str(self.exe), *a], capture_output=True, text=True, check=True, env={"KIT_ROOT": str(root), "SystemRoot": "C:/Windows"}).stdout)

    def files(self, root):
        d = pathlib.Path(root) / "bb_probe"
        return {p.name: p.read_bytes() for p in d.iterdir()} if d.exists() else {}

    def test_a_folder_without_the_kit(self):
        with tempfile.TemporaryDirectory() as r:
            self.assertEqual(self.start(r), len(self.want))
            self.assertEqual(self.files(r), self.want)
            self.assertEqual(self.start(r), 0)

    def test_what_is_there_stays(self):
        for there in ("netpool", "gv_scan"):
            with tempfile.TemporaryDirectory() as r:
                d = pathlib.Path(r) / "bb_probe"; d.mkdir(); (d / there).write_bytes(b"0\n")
                self.assertEqual(self.start(r), 0)
                self.assertEqual(self.files(r), {there: b"0\n"})
        with tempfile.TemporaryDirectory() as r:
            d = pathlib.Path(r) / "bb_probe"; d.mkdir(); (d / "egomo").write_bytes(b"1\n"); (d / "config-CUSA00001.ini").write_bytes(b"x")
            self.assertEqual(self.start(r), len(self.want) - 1)
            self.assertEqual(self.files(r), {**self.want, "egomo": b"1\n", "config-CUSA00001.ini": b"x"})

    def test_a_write_that_fails(self):
        for k in range(1, len(self.want) + 1):
            with tempfile.TemporaryDirectory() as r:
                self.assertEqual(self.start(r, str(k)), -1)
                if k < len(self.want):                                   # the last one is netpool: gv_scan is there by then
                    self.assertGreater(self.start(r), 0, k)
                    self.assertEqual(self.files(r), self.want, k)

    def test_the_copy_and_its_place(self):
        subprocess.run([sys.executable, str(ROOT / "tools" / "gen_bb_kit.py"), "--check"], check=True)
        names = re.search(r"k_bb_kit\[\] = \{(.*?)\};", (ROOT / "launcher" / "src" / "main.c").read_text(encoding="utf-8"), re.S)[1]
        self.assertEqual(set(re.findall(r'"([^"]+)"', names)) - {"debug_log"}, set(self.want))
        load = MAIN[MAIN.index("plugin_load(s32 argc"):]
        at = load.index("    bb_kit_restore();")
        self.assertLess(load.index("if (vcfg_is_turned_off())"), at)
        self.assertLess(at, load.index("check_title_version_upgrade();"))


if __name__ == "__main__":
    unittest.main()
