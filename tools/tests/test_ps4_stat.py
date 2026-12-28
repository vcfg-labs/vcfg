#!/usr/bin/env python3
"""overlay/ps4_stat.h: sceKernelStat / sceKernelFstat fill the PS4 kernel's FreeBSD-9 struct stat (120 bytes: st_mtim at
40, st_size at 72), not the OpenOrbis OrbisKernelStat layout (FreeBSD 12: st_mtim at 48, st_size at 80). Console
evidence 2026-12-18: a 67-byte crash report read through OrbisKernelStat gave st_size 8 (its blocks) and st_mtim.tv_sec
0 (its nsec, the file came over FTP).

Host-compiled: the real header on stub kernel calls that write the FreeBSD-9 bytes of that crash report.
Source check: no plugin source calls sceKernelStat / sceKernelFstat or names OrbisKernelStat outside ps4_stat.h.
"""
from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
OVERLAY = ROOT / "overlay"


def cc() -> str | None:
    return next((shutil.which(c) for c in ("cc", "gcc", "clang") if shutil.which(c)), None)


HARNESS = r"""
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#define PS4_STAT_WRAPPERS 1
typedef struct OrbisKernelStat OrbisKernelStat;
static int g_rc = 0;
static void fill(unsigned char *b)
{
    int64_t sec = 1766050000, nsec = 0, csec = 1766050001, size = 67, blocks = 8;
    uint16_t mode = 0100644, nlink = 1;
    memset(b, 0xEE, 512);   /* the kernel writes 120 bytes; the rest stays as the caller left it */
    memset(b, 0, 120);
    memcpy(b + 8, &mode, 2);
    memcpy(b + 10, &nlink, 2);
    memcpy(b + 40, &sec, 8);
    memcpy(b + 48, &nsec, 8);
    memcpy(b + 56, &csec, 8);
    memcpy(b + 72, &size, 8);
    memcpy(b + 80, &blocks, 8);
}
static int sceKernelStat(const char *p, OrbisKernelStat *st)
{
    if (g_rc) { memset(st, 0x55, 120); return g_rc; }
    (void)p;
    fill((unsigned char *)st);
    return 0;
}
static int sceKernelFstat(int fd, OrbisKernelStat *st)
{
    if (fd < 0) return (int)0x80020009;
    fill((unsigned char *)st);
    return 0;
}
#include "ps4_stat.h"
int main(void)
{
    Ps4Stat s;
    int rc = ps4_stat("/data/bb_probe/crash-CUSA00001.txt", &s);
    printf("STAT rc=%d sec=%lld nsec=%lld size=%lld blocks=%lld mode=0%o nlink=%u\n", rc, (long long)s.st_mtim.tv_sec,
           (long long)s.st_mtim.tv_nsec, (long long)s.st_size, (long long)s.st_blocks, (unsigned)s.st_mode,
           (unsigned)s.st_nlink);
    printf("LEGACY mtime=%lld size=%lld\n", (long long)ps4_stat_legacy_mtime(&s), (long long)ps4_stat_legacy_size(&s));
    rc = ps4_fstat(3, &s);
    printf("FSTAT rc=%d size=%lld mode=0%o\n", rc, (long long)s.st_size, (unsigned)s.st_mode);
    rc = ps4_fstat(-1, &s);
    printf("FSTATBAD rc=0x%x size=%lld sec=%lld\n", (unsigned)rc, (long long)s.st_size, (long long)s.st_mtim.tv_sec);
    g_rc = -2;
    rc = ps4_stat("/nope", &s);
    printf("STATBAD rc=%d size=%lld sec=%lld\n", rc, (long long)s.st_size, (long long)s.st_mtim.tv_sec);
    return 0;
}
"""


@unittest.skipUnless(cc(), "no host C compiler")
class TestPs4StatHost(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        with tempfile.TemporaryDirectory() as d:
            c = pathlib.Path(d) / "t.c"
            exe = pathlib.Path(d) / "t"
            c.write_text(HARNESS, encoding="utf-8")
            r = subprocess.run([cc(), "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-I", str(OVERLAY), str(c), "-o",
                                str(exe)], capture_output=True, text=True)
            assert r.returncode == 0, r.stderr
            cls.out = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30).stdout.splitlines()

    def test_console_crash_report(self) -> None:
        # the 67-byte report of 2026-12-18: real size and seconds, mode without st_nlink in it
        self.assertIn("STAT rc=0 sec=1766050000 nsec=0 size=67 blocks=8 mode=0100644 nlink=1", self.out)

    def test_legacy_values_are_what_old_builds_read(self) -> None:
        # OrbisKernelStat st_mtim.tv_sec = byte 48 (real nsec), st_size = byte 80 (real blocks)
        self.assertIn("LEGACY mtime=0 size=8", self.out)

    def test_fstat(self) -> None:
        self.assertIn("FSTAT rc=0 size=67 mode=0100644", self.out)
        self.assertIn("FSTATBAD rc=0x80020009 size=0 sec=0", self.out)

    def test_failed_stat_is_zero(self) -> None:
        self.assertIn("STATBAD rc=-2 size=0 sec=0", self.out)


class TestPs4StatSource(unittest.TestCase):
    def test_layout_asserts(self) -> None:
        h = (OVERLAY / "ps4_stat.h").read_text(encoding="utf-8")
        for want in ('offsetof(Ps4Stat, st_mtim) == 40', 'offsetof(Ps4Stat, st_size) == 72',
                     'sizeof(Ps4Stat) == 120', 'uint8_t raw[512]'):
            self.assertIn(want, h)

    def test_no_direct_kernel_stat(self) -> None:
        # every stat result is read through ps4_stat / ps4_fstat (Ps4Stat), never through OrbisKernelStat
        bad = []
        for d in ("classic/source", "overlay", "plugin/source", "plugin/common", "launcher/src"):
            base = ROOT / d
            if not base.is_dir():
                continue
            for f in sorted(base.rglob("*")):
                if f.suffix not in (".c", ".h") or f.name == "ps4_stat.h":
                    continue
                for n, ln in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                    code = ln.split("//")[0]   # code, not comments
                    if re.search(r"\bsceKernelF?stat\s*\(|\bOrbisKernelStat\b", code):
                        bad.append(f"{f.relative_to(ROOT)}:{n}: {ln.strip()}")
        self.assertEqual(bad, [])

    def test_launcher_reads_no_field_of_struct_stat(self) -> None:
        # The launcher calls libc's stat(), which hands out the same kernel bytes: up to 2.38-beta4 every file time was 0 there and sizes were
        # blocks (field reports: "last start file 0", "COPIED vcfg_classic51.prx (14 KB)"). It may ask whether a file is there, no more.
        src = (ROOT / "launcher/src/main.c").read_text(encoding="utf-8")
        i = src.index("static int file_stat(")
        rest = src[:i] + src[src.index("\n}\n", i):]
        self.assertEqual([ln.strip() for ln in rest.splitlines() if re.search(r"\bst_(mtime|mtim|size|ctime|blocks)\b", ln.split("//")[0])], [])
        self.assertIn("ps4_stat(path, &st)", src[i:i + 300])


if __name__ == "__main__":
    unittest.main()
