#!/usr/bin/env python3
"""A mark on the disk that keeps something out holds only for the version of the plugin that wrote it (busy_memo.h mark_holds, netpool.h, main.c).

Seen on a console on 2026-12-24: netpool_scan.refused of 1 December was still in force for every title, netpool-<title>.nopool of an older
layout kept the net out of a game. Nothing but RETRY or a file manager took them away.
1. The rule itself, and broken copies of it. 2. Both writers put the version in, both readers ask for it, a new version clears what is the title's."""
import pathlib
import re
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "marks"
CLANG = pathlib.Path(__import__("json").loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"]) / "clang.exe"
BM, NP = ((SRC / f).read_text(encoding="utf-8") for f in ("busy_memo.h", "netpool.h"))
MAIN = (SRC / "main.c").read_text(encoding="utf-8")
CORE = BM[BM.index("/* mark core"):BM.index("/* end mark core */")]
C = r"""
#include <stdio.h>
@CORE@
int main(void)
{
    static const struct { const char *text, *ver; int holds; } t[] = {
        { "CANVAS LOWMEM v=2.37-beta22\n", "2.37-beta22", 1 }, { "CANVAS LOWMEM v=2.37-beta22", "2.37-beta22", 1 },
        { "RegisterBuffers 0x80290013 title CUSA00000 v=2.37\r\n", "2.37", 1 }, { "x v=2.37 more", "2.37", 1 },
        { "CANVAS LOWMEM", "2.37-beta22", 0 }, { "LATE60 LOWMEM\n", "2.37-beta22", 0 }, { "", "2.37", 0 }, { 0, "2.37", 0 }, { "x v=2.37", 0, 0 }, { "x v=", "", 0 },
        { "x v=2.37-beta22", "2.37-beta2", 0 }, { "x v=2.37-beta2", "2.37-beta22", 0 }, { "x v=2.37-beta22", "2.37", 0 }, { "x v=2.37", "2.37-beta22", 0 },
        { "v=2.37", "2.37", 0 }, { "env=2.37", "2.37", 0 }, { "a v=2.36 b v=2.37", "2.37", 1 }, { "a v=2.37 b v=2.36", "2.37", 0 } };
    int bad = 0;
    for (unsigned i = 0; i < sizeof(t) / sizeof(t[0]); i++)
        if (mark_holds(t[i].text, t[i].ver) != t[i].holds) { printf("wrong: \"%s\" for %s\n", t[i].text ? t[i].text : "(null)", t[i].ver ? t[i].ver : "(null)"); bad = 1; }
    return bad;
}
"""


def run(name: str, core: str) -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    c = OUT / f"{name}.c"
    c.write_text(C.replace("@CORE@", core), encoding="utf-8")
    subprocess.run([str(CLANG), "-O1", "-w", str(c), "-o", str(c.with_suffix(".exe"))], check=True)
    r = subprocess.run([str(c.with_suffix(".exe"))], capture_output=True, text=True, timeout=20)
    if name == "real" and r.returncode:
        print(r.stdout)
    return r.returncode


def fn(src: str, head: str) -> str:
    at = src.index(head)
    return src[at:src.index("\n}\n", at) + 3]


def main() -> None:
    assert run("real", CORE) == 0, "mark_holds"
    broken = {"without a version it holds": ("if (!at) return 0;", "if (!at) return 1;"), "the beginning is enough": ("return !*ver && (!*at ||", "return !*ver || (!*at ||"),
              "a longer version is the same": ("(!*at || *at == ' ' ||", "(1 || *at == ' ' ||"), "the first one counts": ("at = c + 3;", "{ if (!at) at = c + 3; }")}
    for i, (what, (a, b)) in enumerate(broken.items()):
        assert CORE.count(a) == 1, what
        assert run(f"broken{i}", CORE.replace(a, b)) != 0, f"this broken copy passes: {what}"
    for f in (fn(NP, "static void np_strike_write("), fn(MAIN, "static int np_scan_refused_write(")):
        assert re.search(r'" v=" VCFG_TRACE_VERSION "|v=" VCFG_TRACE_VERSION "', f), "a writer without the version"
    assert "mark_holds(b, VCFG_TRACE_VERSION)" in fn(NP, "static int mark_on_disk(")
    for f in (fn(NP, "static int np_strike_read("), fn(MAIN, "static int np_scan_refused(")):
        assert "mark_on_disk(" in f and "sceKernelOpen" not in f, "a reader that takes any file for a mark"
    up = fn(MAIN, "static void check_title_version_upgrade(void)")
    for name in ("netpool-%s.nopool", "netpool_scan-%s.refused"):
        assert re.search(re.escape(name) + r'", g_title_id\);[^\n]*\n\s*sceKernelUnlink\(p\);', up), f"{name} outlives its version"
    print("test_marks: PASS")


if __name__ == "__main__":
    main()
