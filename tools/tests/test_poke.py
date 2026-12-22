#!/usr/bin/env python3
"""POKE (feat120, dev only): the entries of LOG_DIR/poke (classic/source/poke.h). The core block is compiled unchanged: right
entries in every form the flag file may take, and nothing at all for a wrong one."""
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
OUT = ROOT / "build" / "tests" / "poke"
src = (ROOT / "classic" / "source" / "poke.h").read_text(encoding="utf-8")
core = src[src.index("/* poke core"):src.index("/* end poke core */")]
main = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8")
call = main.index("    pk_boot();")
assert main.rindex("#if VCFG_DEV_REMOTE", 0, call) > main.rindex("#endif", 0, call), "pk_boot outside the dev block"

T = r"""
#define _CRT_SECURE_NO_WARNINGS
#include <stdint.h>
#include <string.h>
#include <stdio.h>
""" + core + r"""
#define OK(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); return 1; } } while (0)
static PkOne p[PK_MAX + 1];
int main(void)
{
    OK(pk_parse("9fc932 20c3 b301\n", p) == 1 && p[0].at == 0x9fc932u && p[0].len == 2 && p[0].was[0] == 0x20 && p[0].was[1] == 0xc3 && p[0].now[0] == 0xb3 && p[0].now[1] == 1);
    OK(pk_parse("9fc932 20c3 b301; 2DCE788 4006000084030000 00050000d0020000", p) == 2 && p[1].at == 0x2dce788u && p[1].len == 8 && p[1].now[4] == 0xd0);
    OK(pk_parse("9fc932 20c3 b301 \r\n2dce788 40 41\r\n", p) == 2 && p[1].len == 1 && p[1].now[0] == 0x41);
    OK(pk_parse("", p) == 0 && pk_parse(" ;\n", p) == 0);
    static const char *bad[] = { "9fc932", "9fc932 20c3", "9fc932 20c3 b3", "9fc932 20c b301", "9fc932 20c3 b301 ff", "x 20 21", "123456789 20 21", "9fc932 20c3 b301; 5",
        "400000 0011223344556677889900112233445566 0011223344556677889900112233445566", "9fc932 20 21; zz 20 21" };
    for (int i = 0; i < (int)(sizeof(bad) / sizeof(bad[0])); i++) OK(pk_parse(bad[i], p) == -1);
    char t[200] = "";
    for (int i = 0; i < PK_MAX; i++) strcat(t, "400000 00 01;");
    OK(pk_parse(t, p) == PK_MAX);
    strcat(t, "400000 00 01"); p[PK_MAX].at = 77;
    OK(pk_parse(t, p) == -1 && p[PK_MAX].at == 77);
    puts("test_poke: ok");
    return 0;
}
"""
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "t.c").write_text(T, encoding="utf-8")
r = subprocess.run([str(LLVM / "clang.exe"), "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-O1", str(OUT / "t.c"), "-o", str(OUT / "t.exe")])
sys.exit(r.returncode or subprocess.run([str(OUT / "t.exe")]).returncode)
