#!/usr/bin/env python3
"""Hooking a function that another plugin has already hooked with FF 25 00000000 <address> (GTA 5, CUSA00419).

The jump reads its address from the 8 bytes behind it, and our own jump overwrites those bytes. The stub must therefore
hold the address itself. Runs vcfg_can_patch_pi14, vcfg_build_stub and vcfg_write_pi14_jump of both engines on the host,
in a child process: a wrong stub jumps back into the hook and never returns.
"""
import json
import os
import pathlib
import shutil
import subprocess

HERE = pathlib.Path(__file__).resolve().parent
ROOT = pathlib.Path(os.environ.get("VCFG_TEST_ROOT", str(HERE.parents[1]))).resolve()
OUT = ROOT / "build" / "tests" / "abs_jump_hook"
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
CLANG = shutil.which("clang") or shutil.which("gcc")
SDK = pathlib.Path(CFG["goldhen_sdk"])
if not SDK.is_dir():
    SDK = pathlib.Path("/opt/goldhen-sdk")   # the build image; its config.json is the example one

HARNESS = r"""
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#ifdef _WIN32
#include <windows.h>
#define GAME __attribute__((sysv_abi))   /* the console's convention: the bytes of the "ordinary function" below use it */
#define alarm(s) (void)0
#else
#include <unistd.h>
#include <sys/mman.h>
#define GAME
#endif
#include "HDE64.h"
typedef struct { void *StubPtr; } Detour;
static void Detour_WriteJump64(Detour *d, void *at, uint64_t to)
{
    static const uint8_t j[6] = { 0xFF, 0x25, 0, 0, 0, 0 };
    (void)d; memcpy(at, j, 6); memcpy((uint8_t *)at + 6, &to, 8);
}
@CODE@
static GAME int foreign(int x) { return x + 1000; }
typedef GAME int (*Fn)(int);
static Fn g_orig;
static GAME int hook(int x) { return g_orig(x) + 1; }
static int fails;
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); fails++; } } while (0)
int main(void)
{
    alarm(5);
#ifdef _WIN32
    uint8_t *m = VirtualAlloc(NULL, 8192, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE);
    if (!m) return 2;
#else
    uint8_t *m = mmap(NULL, 8192, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (m == MAP_FAILED) return 2;
#endif
    /* The address bytes are data: whatever they decode to (return, trap, jump) must not matter. */
    static const uint64_t addr[] = { 0x00000008C3C3C3C3ull, 0x00000008CCCCCCCCull, 0x00000008909090E9ull, 0x0000000812345678ull };
    for (size_t i = 0; i < sizeof(addr) / sizeof(addr[0]); i++) {
        Detour d = { m + 4096 };
        size_t sz = 0;
        uint64_t got = 0;
        Detour_WriteJump64(&d, m, addr[i]);
        memset(m + 14, 0xCC, 16);
        CHECK(vcfg_can_patch_pi14((uint64_t)(uintptr_t)m, "t", &sz) && sz == 14);
        memset(d.StubPtr, 0, 64);
        vcfg_build_stub(&d, (uint64_t)(uintptr_t)m, 14);
        memcpy(&got, (uint8_t *)d.StubPtr + 6, 8);
        CHECK(!memcmp(d.StubPtr, "\xFF\x25\0\0\0\0", 6) && got == addr[i]);
    }
    /* An indirect jump through a table elsewhere is still refused. */
    { size_t sz = 0; uint8_t *f = m + 256; memset(f, 0x90, 32); f[0] = 0xFF; f[1] = 0x25; f[2] = 0x40; f[3] = f[4] = f[5] = 0;
      CHECK(!vcfg_can_patch_pi14((uint64_t)(uintptr_t)f, "t", &sz)); }
    /* An ordinary function: copied, then back to its rest. */
    { static const uint8_t body[] = { 0x89,0xF8, 0x83,0xC0,0x05, 0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90, 0x83,0xC0,0x07, 0xC3 };
      Detour d = { m + 4096 }; size_t sz = 0; uint8_t *f = m + 512; memcpy(f, body, sizeof(body));
      CHECK(vcfg_can_patch_pi14((uint64_t)(uintptr_t)f, "t", &sz) && sz == 14);
      vcfg_build_stub(&d, (uint64_t)(uintptr_t)f, sz); vcfg_write_pi14_jump(f, (uint64_t)(uintptr_t)hook, sz);
      g_orig = (Fn)(uintptr_t)d.StubPtr; CHECK(((Fn)(uintptr_t)f)(1) == 14); }
    /* The real thing: ours over theirs, called. */
    { Detour d = { m + 4096 }; Detour_WriteJump64(&d, m, (uint64_t)(uintptr_t)foreign);
      vcfg_build_stub(&d, (uint64_t)(uintptr_t)m, 14); vcfg_write_pi14_jump(m, (uint64_t)(uintptr_t)hook, 14);
      fflush(stdout); g_orig = (Fn)(uintptr_t)d.StubPtr; CHECK(((Fn)(uintptr_t)m)(5) == 1006); }
    return fails != 0;
}
"""


def function(text, name):
    at = text.index(f"{name}(")
    start = text.rindex("static inline", 0, at)
    return text[start:text.index("\n}\n", at) + 3]


OUT.mkdir(parents=True, exist_ok=True)
names = ("vcfg_in_rel32", "vcfg_is_l2_thunk", "vcfg_is_abs_jump", "vcfg_build_stub", "vcfg_can_patch_pi14", "vcfg_write_pi14_jump")
bad = []
for engine, path in (("classic", "classic/source/plugin_common.h"), ("l3", "plugin/common/plugin_common.h")):
    text = (ROOT / path).read_text(encoding="utf-8")
    c = OUT / f"{engine}.c"
    c.write_text(HARNESS.replace("@CODE@", "\n".join(function(text, n) for n in names)), encoding="utf-8")
    exe = OUT / f"{engine}.exe"
    subprocess.run([CLANG, "-O1", "-w", "-fcf-protection=none", f"-I{SDK / 'include'}", str(c), str(SDK / "source" / "HDE64.c"), "-o", str(exe)], check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True)
    print(engine, "ok" if r.returncode == 0 else f"FAILED rc={r.returncode}\n{r.stdout}")
    if r.returncode:
        bad.append(engine)
assert not bad, bad
print("abs jump hook: OK")
