#!/usr/bin/env python3
"""overlay/other_fg.h knows the modules of another frame generation plugin by hash. The hash must accept and refuse exactly
what the plain comparison with the name does, on the console side and in tools/triage_logs.py."""
from __future__ import annotations

import base64
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

OTHER_FG_PRX = base64.b64decode("Z25tc2NhbGVfcGx1Z2luLnByeA==").decode()

C = """
#include <stdio.h>
#include <string.h>
#include "other_fg.h"
int main(int argc, char **argv)
{
    const char *full = argv[1];
    int bad = 0;
    for (int i = 2; i < argc; i++) {
        int mod = !strncmp(argv[i], full, 8), prx = !strcmp(argv[i], full);
        if (other_fg_module(argv[i]) != mod || other_fg_prx(argv[i]) != prx) { printf("differs: arg %d\\n", i); bad = 1; }
        printf("%d%d ", mod, prx);
    }
    return bad;
}
"""


def names() -> list[tuple[str, str]]:
    n = OTHER_FG_PRX
    return [
        (n, "11"), (n[:8], "10"), (n[:8] + "2.prx", "10"), (n + "x", "10"), (n[:-1], "10"),
        ("", "00"), (n[:7], "00"), (n[1:], "00"), (" " + n, "00"), (n.upper(), "00"), (n.capitalize(), "00"),
        (n[:7] + "f" + n[8:], "00"), ("vcfg.prx", "00"), ("vcfg_classic.prx", "00"), ("libSceGnmDriver.prx", "00"),
        ("fullgame.prx", "00"), ("gs_resident_plugin.prx", "00"), ("x" * 63, "00"),
    ]


def test_hash_is_the_same_as_the_comparison() -> None:
    with tempfile.TemporaryDirectory() as d:
        src, exe = pathlib.Path(d) / "t.c", pathlib.Path(d) / "t"
        src.write_text(C, encoding="utf-8")
        cc = shutil.which("clang") or shutil.which("cc")
        assert cc, "no C compiler"
        subprocess.run([cc, "-Wall", "-Werror", "-I", str(ROOT / "overlay"), str(src), "-o", str(exe)], check=True)
        r = subprocess.run([str(exe), OTHER_FG_PRX, *(n for n, _ in names())], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout
    assert r.stdout.split() == [want for _, want in names()], r.stdout


def test_triage_does_not_blame_it() -> None:
    import triage_logs as tl

    def fault(mod: str) -> str:
        return f"  FAULT_ADDR: si_addr=0x0000000080a8de9f ({mod}+0x1000)\n"

    assert tl.detect_third_party_prx_crash(fault(OTHER_FG_PRX)) is None
    assert tl.detect_third_party_prx_crash(fault(OTHER_FG_PRX.upper())) is None
    assert tl.detect_third_party_prx_crash(fault("x" + OTHER_FG_PRX)) == "x" + OTHER_FG_PRX


if __name__ == "__main__":
    test_hash_is_the_same_as_the_comparison()
    test_triage_does_not_blame_it()
    print("test_other_fg OK")
