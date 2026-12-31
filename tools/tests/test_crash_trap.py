#!/usr/bin/env python3
"""A debugger's trap is no crash (debug_hooks.h crash_is_trace).

nexHEN leaves its hardware breakpoint at the entry of a game armed. The plugin called that a crash (CUSA07408, 28.12), and a crash report switches
the beta defaults off in the next start. A trap of the code TRAP_TRACE is let go now, everything else is reported as ever.
"""
import json
import pathlib
import subprocess
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
HOOKS = (ROOT / "classic/source/debug_hooks.h").read_text(encoding="utf-8")
SRC = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
@FN@
#define CHECK(c) do { if (!(c)) { printf("FAIL %d: %s\n", __LINE__, #c); return 1; } } while (0)
int main(void)
{
    uint64_t uc[40], was[40]; int info[20];
    memset(info, 0, sizeof(info)); memset(uc, 0x5a, sizeof(uc)); uc[30] = 0x346; memcpy(was, uc, sizeof(uc));
    info[2] = 2;                                         /* si_code */
    CHECK(crash_is_trace(5, info, uc));
    CHECK(uc[30] == 0x10246);                            /* TF gone, RF set, the rest as it was */
    uc[30] = was[30]; CHECK(!memcmp(uc, was, sizeof(uc)));
    info[2] = 1; CHECK(!crash_is_trace(5, info, uc));    /* int3 in the code of somebody */
    info[2] = 2; CHECK(!crash_is_trace(11, info, uc));   /* SIGSEGV has a code 2 of its own */
    CHECK(!crash_is_trace(5, 0, uc) && !crash_is_trace(5, info, 0) && g_trap_n == 1);
    int n = 1; while (crash_is_trace(5, info, uc)) CHECK(++n <= 64);
    CHECK(n == 64);                                      /* not for ever */
    puts("test_crash_trap: PASS");
    return 0;
}
"""


def main() -> None:
    i = HOOKS.index("#define TRAP_LET")
    e = HOOKS.index("}\n", HOOKS.index("return 1;", i)) + 2
    h = HOOKS.index("static void crash_sig_handler(int sig", i)
    body = HOOKS[h:HOOKS.index("static void crash_handlers_install(void)", h)]
    assert body.index("crash_is_trace(sig, info, uctx)) return;") < body.index("g_in_crash, 1"), "before anything of a report is touched"
    llvm = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
    with tempfile.TemporaryDirectory() as td:
        c, bc = pathlib.Path(td) / "t.c", pathlib.Path(td) / "t.bc"
        c.write_text(SRC.replace("@FN@", HOOKS[i:e]), encoding="utf-8")
        subprocess.run([str(llvm / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-fno-builtin", "-w", "-emit-llvm", "-c", str(c), "-o", str(bc)], check=True)
        r = subprocess.run([str(llvm / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True, text=True, timeout=60)
    print(r.stdout, end="")
    assert r.returncode == 0 and "PASS" in r.stdout, r.stderr


def test_main() -> None:
    main()


if __name__ == "__main__":
    main()
