#!/usr/bin/env python3
"""The launcher's plugins.ini check (launcher/src/main.c, 'ini state core') on the host.

plugin_state() judges plugins.ini fine only when:
 1. one of our three plugin files is an ACTIVE entry of a non-default section when the console has a game to map:
    the whole line (spaces, tabs, CR trimmed) equals the path. A ';' or '#' comment line (the comment characters
    map_of and ini_has_ours_in_default use), a longer line containing the path, or a line before any section
    does not count. (Until 2.38-beta3 both vcfg16 and vcfg_classic51 had to be there: the whole title table was
    written on every console. Now only installed games are, and one engine may be missing.)
 2. no VCFG line is active in [default] (ini_has_ours_in_default, unchanged).
 3. source guards: plugin_state uses ini_state_ok and no strstr on the ini text is left there.
"""
import json
import os
import pathlib
import subprocess

HERE = pathlib.Path(__file__).resolve().parent
ROOT = pathlib.Path(os.environ.get("VCFG_TEST_ROOT", str(HERE.parents[1]))).resolve()
OUT = ROOT / "build" / "tests" / "ini_state"
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])

src = (ROOT / "launcher" / "src" / "main.c").read_text(encoding="utf-8")
# 3
assert '#define PLUG "/data/GoldHEN/plugins/"' in src
ps = src[src.index("static int plugin_state(void)"):]
ps = ps[:ps.index("\n}\n")]
assert "if (st == 1 && !ini_state_ok((char *)ini, map_lines())) st = dev == -1 ? 2 : 3;" in ps
assert "strstr" not in ps
block = src[src.index("/* ini state core */"):src.index("/* end ini state core */")]
assert "fopen" not in block and "read_all" not in block

P = "/data/GoldHEN/plugins/"


def c_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t") + '"'


# an ini as do_ini / ini_update writes it: one section per CUSA id, one plugin line each, foreign lines kept
DOINI = (f"[CUSA07439]\n{P}vcfg16.prx\n[CUSA08519]\n{P}vcfg_classic51.prx\n[CUSA00207]\n{P}vcfg_classic51.prx\n"
         f"[CUSA17419]\n{P}vcfg_alt_16.prx\n[default]\n/data/GoldHEN/plugins/game_patch.prx\n"
         f"[CUSA99999]\n/data/GoldHEN/plugins/other.prx\n")
cases = [
    # (name, ini text, ini_state_ok, ini_has_ours_in_default)
    ("do_ini output", DOINI, 1, 0),
    ("an unfinished header opens no section", f"[\n{P}vcfg16.prx\n{P}vcfg_classic51.prx\n", 0, 0),
    ("an empty header opens no section", f"[]\n{P}vcfg16.prx\n{P}vcfg_classic51.prx\n", 0, 0),
    ("an unfinished header closes the section before it", f"[CUSA07439]\n/x.prx\n[CUSA08519\n{P}vcfg_classic51.prx\n", 0, 0),
    ("do_ini output, no [default]", f"[CUSA07439]\n{P}vcfg16.prx\n[CUSA08519]\n{P}vcfg_classic51.prx\n", 1, 0),
    ("both files in one section", f"[CUSA07439]\n{P}vcfg16.prx\n{P}vcfg_classic51.prx\n", 1, 0),
    ("header with comment", f"[CUSA07439] ; x\n{P}vcfg16.prx\n[CUSA08519]\n{P}vcfg_classic51.prx\n", 1, 0),
    ("CRLF and trailing spaces", f"[CUSA07439]\r\n  {P}vcfg16.prx  \r\n[CUSA08519]\r\n\t{P}vcfg_classic51.prx\t \r\n", 1, 0),
    ("no final newline", f"[CUSA07439]\n{P}vcfg16.prx\n[CUSA08519]\n{P}vcfg_classic51.prx", 1, 0),
    ("classic only in ; comment", f"[CUSA07439]\n{P}vcfg16.prx\n[CUSA08519]\n;{P}vcfg_classic51.prx\n", 1, 0),
    ("classic only in ; comment, spaced", f"[CUSA07439]\n{P}vcfg16.prx\n[CUSA08519]\n  ; {P}vcfg_classic51.prx\n", 1, 0),
    ("vcfg16 only in # comment", f"[CUSA07439]\n#{P}vcfg16.prx\n[CUSA08519]\n{P}vcfg_classic51.prx\n", 1, 0),
    ("both only in comments", f"[CUSA07439]\n#{P}vcfg16.prx\n[CUSA08519]\n; {P}vcfg_classic51.prx\n", 0, 0),
    ("substring of a longer line", f"[CUSA07439]\n{P}vcfg16.prx.bak\n", 0, 0),
    ("path after a prefix", f"[CUSA07439]\nx{P}vcfg16.prx\n", 0, 0),
    ("path with trailing comment", f"[CUSA07439]\n{P}vcfg16.prx ; on\n", 0, 0),
    ("only before any section", f"{P}vcfg16.prx\n{P}vcfg_classic51.prx\n", 0, 0),
    ("only in [default]", f"[default]\n{P}vcfg16.prx\n{P}vcfg_classic51.prx\n", 0, 1),
    ("mapped, plus ours active in [default]", f"[default]\n{P}vcfg_alt_16.prx\n" + DOINI, 0, 1),
    ("mapped, ours commented in [default]", f"[default]\n;{P}vcfg16.prx\n#{P}bb_probe/x.prx\n" + DOINI, 1, 0),
    ("mapped, bb_probe active in [default]", DOINI + f"[default]\n{P}bb_probe/x.prx\n", 0, 1),
    ("[default] substring in a longer line", DOINI + f"[default]\nfoo {P}vcfg16.prx bar\n", 0, 1),
    ("vcfg16 missing (all games one engine)", f"[CUSA08519]\n{P}vcfg_classic51.prx\n", 1, 0),
    ("only the alt file", f"[CUSA17419]\n{P}vcfg_alt_16.prx\n", 1, 0),
    ("empty text", "", 0, 0),
    ("text without sections", "hello\n; comment\n", 0, 0),
]

body = []
for i, (name, ini, ok, dflt) in enumerate(cases):
    body.append(f"    {{ const char *t = {c_str(ini)};\n"
                f"      if (ini_state_ok(t, 1) != {ok} || ini_state_ok(t, 0) != {int(not dflt)} || ini_has_ours_in_default(t) != {dflt}) {{\n"
                f"          printf(\"FAILED case {i} ({name}): ok=%d default=%d\\n\", ini_state_ok(t, 1), ini_has_ours_in_default(t)); bad = 1; }} }}\n")

C = r'''
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#define PLUG "/data/GoldHEN/plugins/"
''' + block + r'''
int main(void)
{
    int bad = 0;
    if (ini_state_ok(NULL, 1) || ini_state_ok(NULL, 0) || ini_has_ours_in_default(NULL)) { printf("FAILED NULL\n"); bad = 1; }
''' + "".join(body) + r'''
    if (bad) return 1;
    printf("test_launcher_ini_state: ''' + str(len(cases) + 1) + r''' cases OK\n");
    return 0;
}
'''
OUT.mkdir(parents=True, exist_ok=True)
cf = OUT / "ini_state.c"
cf.write_text(C, encoding="utf-8")
bc = OUT / "ini_state.bc"
subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O1", "-w", "-emit-llvm", "-c", str(cf), "-o", str(bc)],
               check=True)
subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], check=True)
