#!/usr/bin/env python3
"""The first engine's crash guard (state-<TITLE>.ini, plugin/source/main.c): one start closed on its first screens changes nothing, two in a row
start without frame generation, and one that arrives at 300 flips forgives both. The real functions on a file in memory."""
import pathlib
import re
import subprocess
import tempfile
import unittest

import test_beta_heal as B

ROOT = pathlib.Path(__file__).resolve().parents[2]
P = (ROOT / "plugin" / "source" / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
APP = (ROOT / "launcher" / "src" / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")


def func(name: str) -> str:
    m = re.search(r"^static [^\n;]*\b" + name + r"\([^;{]*\)\s*\{", P, re.M)
    assert m, name
    return P[m.start():P.index("\n}\n", m.start()) + 3]


GUARD = re.search(r"static void (\w+)\(void\)\s*\{(?:(?!\n\}\n).)*crash_guard: %s had unfinished boot", P, re.S)[1]
SRC = B.STUBS + r"""
#include <stdlib.h>
#define lg(...) ((void)0)
static int g_passive_mode, g_crash_fail_count, g_boot_pending_dirty, g_known_game = 1;
static char g_inert_reason[64];
static char *skip_(char *p) { while (*p == ' ') p++; return p; }
@KV@
@GUARD@
static void write_(int p, int f) { char b[64]; snprintf(b, sizeof(b), "boot_pending=%d\nfail_count=%d\n", p, f); fs_put(LOG_DIR "/state-CUSA00512.ini", b); }
static void start(int flips)
{
    g_passive_mode = g_crash_fail_count = 0; @NAME@();
    printf("%d ", g_passive_mode);
    write_(1, g_crash_fail_count); if (flips >= 300) write_(0, 0);
}
int main(void) { SCENARIO; printf("\n"); return 0; }
"""


def run(sc: str) -> str:
    src = SRC.replace("@KV@", '#include "ini_kv.h"\n').replace("@GUARD@", func(GUARD)).replace("@NAME@", GUARD).replace("SCENARIO", sc)
    with tempfile.TemporaryDirectory() as d:
        c = pathlib.Path(d) / "t.c"
        c.write_text(src, encoding="utf-8")
        exe = pathlib.Path(d) / "t"
        r = subprocess.run([B.cc(), "-std=gnu11", "-w", "-I", str(B.OVERLAY), "-I", str(ROOT / "plugin" / "source"), str(c), "-o", str(exe)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return subprocess.run([str(exe)], capture_output=True, text=True, timeout=30).stdout.strip()


class TestPause(unittest.TestCase):
    def test_closed_once(self) -> None:
        self.assertEqual(run("start(50); start(5000); start(50); start(5000)"), "0 0 0 0")

    def test_twice_in_a_row(self) -> None:   # one start without us, and when it arrives all is forgiven
        self.assertEqual(run("start(50); start(50); start(5000); start(5000)"), "0 0 1 0")

    def test_it_never_starts(self) -> None:
        self.assertEqual(run("start(0); start(0); start(0); start(0)"), "0 0 1 1")

    def test_the_app_says_the_same(self) -> None:
        self.assertIn('ini_int((const char *)b, "boot_pending", 0) > 0 && ini_int((const char *)b, "fail_count", 0) > 0', APP)


if __name__ == "__main__":
    unittest.main()
