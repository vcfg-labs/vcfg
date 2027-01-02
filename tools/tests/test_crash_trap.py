#!/usr/bin/env python3
"""A debugger's trap is no crash (debug_hooks.h crash_is_trace).

nexHEN leaves its hardware breakpoint at the entry of a game armed. The plugin called that a crash (CUSA07408, 28.12), and a crash report switches
the beta defaults off in the next start. A trap of the code TRAP_TRACE is let go now. So is an int3 in memory that is nobody's module, before the
first flip: a loader's own stub on the game's thread (eight titles of two players, 2.38-beta4 / beta5). Everything else is reported as ever.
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
static uint32_t g_flips, g_vo_submit_flips; static int known, readable = 1, g_crash_nmods, list_ok; static void crash_load_modules(void) { g_crash_nmods = list_ok; } static uint8_t page[16];
static int crash_resolve_addr(uintptr_t a, char *o, size_t n) { (void)a; (void)o; (void)n; return known; }
static int crash_addr_readable(uintptr_t a, size_t n) { return readable && a >= (uintptr_t)page && a + n <= (uintptr_t)page + sizeof(page); }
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
    info[2] = 1; page[4] = 0xCC; uc[28] = (uint64_t)(uintptr_t)(page + 5); memcpy(was, uc, sizeof(uc));
    CHECK(!crash_is_trace(5, info, uc)); list_ok = 30;   /* no list of modules: nobody can say whose it is */
    known = 1; CHECK(!crash_is_trace(5, info, uc));      /* int3 in the game's or a module's code: its own stop */
    known = 0; readable = 0; CHECK(!crash_is_trace(5, info, uc)); readable = 1;
    g_flips = 1; CHECK(!crash_is_trace(5, info, uc)); g_flips = 0; g_vo_submit_flips = 1; CHECK(!crash_is_trace(5, info, uc)); g_vo_submit_flips = 0;
    page[4] = 0x90; CHECK(!crash_is_trace(5, info, uc)); page[4] = 0xCC;
    CHECK(g_trap_n == 1 && crash_is_trace(5, info, uc) && !memcmp(uc, was, sizeof(uc)) && g_trap_n == 2);   /* the loader's: nothing touched, the thread goes on */
    g_trap_n = 1;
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
    e = HOOKS.index("\n}\n", HOOKS.index("static int crash_is_trace(", i)) + 3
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
