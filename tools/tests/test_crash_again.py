#!/usr/bin/env python3
"""A second fault while crash_sig_handler writes its report (debug_hooks.h crash_again).

The handler returned at once with itself still installed (SA_NODEFER): the faulting instruction ran again, for ever when
the report itself had faulted (a frozen game, the 120 Hz output never taken back), and as a busy loop on every other
thread that had crashed at the same time. The real function runs here with a counted sigaction / sleep.
"""
import json
import pathlib
import subprocess
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
HOOKS = (ROOT / "classic/source/debug_hooks.h").read_text(encoding="utf-8")


def cut(a: str, b: str) -> str:
    i = HOOKS.index(a)
    return HOOKS[i:HOOKS.index(b, i)]


SRC = r"""
#include <stdio.h>
#include <string.h>
typedef struct { void *sa_handler; int sa_flags; int m[4]; } OrbisSigaction;
static int dfl_sig, dfl_n, reverts, sleeps, done_after;
static void hz_crash_revert(void) { reverts++; }
static int sigaction(int s, const OrbisSigaction *a, OrbisSigaction *o) { (void)o; if (!a->sa_handler) { dfl_sig = s; dfl_n++; } return 0; }
static void sceKernelUsleep(unsigned us);
@FN@
static void sceKernelUsleep(unsigned us) { (void)us; if (++sleeps == done_after) g_crash_done = 1; }
#define CHECK(c) do { if (!(c)) { printf("FAIL %d: %s\n", __LINE__, #c); return 1; } } while (0)
int main(void)
{
    g_crash_tid = 7;
    done_after = 3; crash_again(10, 8);      /* another thread: waits for the report, then the system's action for ITS signal */
    CHECK(sleeps == 3 && dfl_n == 1 && dfl_sig == 10 && !reverts);
    g_crash_done = 0; sleeps = 0; done_after = -1; crash_again(11, 9);   /* the report never ends: not for ever */
    CHECK(sleeps == 200 && dfl_n == 2);
    sleeps = 0; crash_again(11, 7);          /* the report itself faulted: the output rate back, no wait, the system takes over */
    CHECK(!sleeps && reverts == 1 && dfl_n == 3 && dfl_sig == 11);
    crash_again(11, 7);                      /* that faulted as well: not a second time */
    CHECK(reverts == 1 && dfl_n == 4);
    puts("test_crash_again: PASS");
    return 0;
}
"""


def main() -> None:
    body = cut("static void crash_sig_handler(int sig", "static void crash_handlers_install(void)")
    assert "crash_again(sig, scePthreadGetthreadid()); return; }\n    g_crash_tid = " in body, "the handler enters through it"
    assert body.index("sigaction(sig, &dsa, NULL);") < body.index("&g_crash_done, 1"), "the default action first, then the others go on"
    llvm = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
    with tempfile.TemporaryDirectory() as td:
        c, bc = pathlib.Path(td) / "t.c", pathlib.Path(td) / "t.bc"
        c.write_text(SRC.replace("@FN@", cut("static volatile int g_crash_tid = 0;", "static void crash_sig_handler(int sig")), encoding="utf-8")
        subprocess.run([str(llvm / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-fno-builtin", "-w", "-emit-llvm", "-c", str(c), "-o", str(bc)], check=True)
        r = subprocess.run([str(llvm / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True, text=True, timeout=60)
    print(r.stdout, end="")
    assert r.returncode == 0 and "PASS" in r.stdout, r.stderr[-400:]


if __name__ == "__main__":
    main()
