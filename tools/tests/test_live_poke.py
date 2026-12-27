#!/usr/bin/env python3
"""LIVE POKE (feat120, dev only): the entries of LOG_DIR/live_poke (classic/source/live_poke.h). The core block is compiled
unchanged and runs over a small image and two objects in the memory of the test program: every form of an entry; the way over
the pointers, and no read behind one that is not allowed (the closed page is really closed); nothing is written when the value
is outside the limits, is no number or cannot be written; a new value, a value the game has overwritten, an object made anew;
the game's own value comes back, but not over one the game has written since."""
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
OUT = ROOT / "build" / "tests" / "live_poke"
def core(name, mark):
    s = (ROOT / "classic" / "source" / name).read_text(encoding="utf-8")
    return s[s.index("/* " + mark + " core"):s.index("/* end " + mark + " core */")]
main = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8")
for use in ("        lpk_io(sceKernelGetProcessTime());", '#include "live_poke.h"'):
    at = main.index(use)
    assert main.rindex("#if VCFG_DEV_REMOTE", 0, at) > main.rindex("#endif", 0, at), use + " outside the dev block"

T = r"""
#define _CRT_SECURE_NO_WARNINGS
#include <stdint.h>
#include <string.h>
#include <stdio.h>
#include <math.h>
#ifdef _WIN32
__declspec(dllimport) void *VirtualAlloc(void *, size_t, unsigned long, unsigned long);
#else
#include <sys/mman.h>
/* Windows keeps a reservation (MEM_RESERVE, 0x2000) apart from a commit
 * (MEM_COMMIT, 0x1000): the reservation is address space nothing may touch,
 * the commit makes a slice of it readable and writable.  One PROT_NONE mmap
 * plus an mprotect over the committed slice reproduces that, so a read past
 * the commit still ends the process the way this test insists it must. */
static void *VirtualAlloc(void *addr, size_t n, unsigned long type, unsigned long prot) {
    (void)prot;
    if (addr && (type & 0x1000))                 /* MEM_COMMIT over a reservation */
        return mprotect(addr, n, PROT_READ | PROT_WRITE) == 0 ? addr : NULL;
    void *p = mmap(NULL, n, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);   /* MEM_RESERVE */
    return p == MAP_FAILED ? NULL : p;
}
#endif
""" + core("poke.h", "poke") + core("live_poke.h", "live poke") + r"""
#define OK(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); return 1; } } while (0)
static uint8_t *m;                 /* image at m, objects at m + 0x4000 and m + 0x8000, a closed page at m + 0xC000 */
static uintptr_t ro;               /* a place that can be read only */
static int rights(uintptr_t va, size_t n)
{
    const uintptr_t lo = (uintptr_t)m;
    if (va < lo || va + n > lo + 0xC000u) return 0;
    return va == ro ? 1 : 3;
}
static void ptr(uint32_t at, uint8_t *to) { memcpy(m + at, &to, 8); }
static void flt(uint8_t *a, float f) { memcpy(a, &f, 4); }
static float get(uint8_t *a) { float f; memcpy(&f, a, 4); return f; }
static LpkPlace P;
static uint32_t was, st;
static int step(void) { return lpk_step(&P, (uintptr_t)m, rights, &was, &st); }
static int set(const char *s) { static LpkOne e[LPK_MAX]; if (lpk_parse(s, e) != 1) return 0; P.e = e[0]; return 1; }
int main(void)
{
    static LpkOne e[LPK_MAX + 1];
    /* the text */
    OK(lpk_parse("49d1478 139d0 1c f 0.6667 0.5..1; 3e57cbc u 1280 640..1920\n", e) == 2);
    OK(e[0].at == 0x49d1478u && e[0].n == 2 && e[0].off[0] == 0x139d0u && e[0].off[1] == 0x1cu && e[0].kind == 'f' && !e[0].look);
    OK(fabs(e[0].now - 0.6667) < 1e-9 && e[0].lo == 0.5 && e[0].hi == 1.0);
    OK(e[1].at == 0x3e57cbcu && e[1].n == 0 && e[1].kind == 'u' && e[1].now == 1280 && e[1].lo == 640 && e[1].hi == 1920);
    OK(lpk_parse("  D1203C8  11cc 0f  f  ?  -1..2.25 \r\n;\n 400000 u 0 0..0", e) == 2 && e[0].look && e[0].n == 2 && e[0].off[1] == 15 && e[0].lo == -1 && e[0].hi == 2.25);
    OK(lpk_parse("", e) == 0 && lpk_parse("\n", e) == 0 && lpk_parse(" ; ;\r\n", e) == 0);
    static const char *bad[] = { "49d1478", "49d1478 1c", "49d1478 1c f", "49d1478 1c f 0.5", "49d1478 1c f 0.5 0.4", "49d1478 1c f 0.5 0.4 0.6", "49d1478 1c f 0.5 0.4..", "49d1478 1c f 0.5 0.6..1",
        "49d1478 1c f 2 0.6..1", "49d1478 1c 0.5 0.4..1", "49d1478 1c d 0.5 0.4..1", "3fffff f 1 0..2", "123456789 f 1 0..2", "400000 123456789 f 1 0..2", "400000 u 1.5 0..2", "400000 u -1 -2..2",
        "400000 u 4294967296 0..5000000000", "400000 f 1 0..2 x", "400000 f 1 0..2; x", "400000 1 2 3 4 5 6 7 f 1 0..2", "f 1 0..2", "400000 f nan 0..2" };
    for (int i = 0; i < (int)(sizeof(bad) / sizeof(bad[0])); i++) if (lpk_parse(bad[i], e) != -1) { printf("FAIL taken: %s\n", bad[i]); return 1; }
    char t[400] = "";
    for (int i = 0; i < LPK_MAX; i++) strcat(t, "400000 f 1 0..2;");
    OK(lpk_parse(t, e) == LPK_MAX);
    strcat(t, "400000 f 1 0..2"); e[LPK_MAX].at = 77;
    OK(lpk_parse(t, e) == -1 && e[LPK_MAX].at == 77);

    /* the way: image + 0x100 -> object A, A + 0x20 -> object B, the value at B + 0x1c */
    m = VirtualAlloc(0, 0x10000, 0x2000, 1);                                     /* reserved: a read behind 0xC000 ends the test */
    OK(m && VirtualAlloc(m, 0xC000, 0x1000, 4) == m);
    uint8_t *A = m + 0x4000, *B = m + 0x8000, *v = B + 0x1c;
    ptr(0x100, A); ptr(0x4020, B); flt(v, 0.7f);
    OK(set("400100 20 1c f 0.6667 0.6..1"));
    OK(step() == LPK_WROTE && fabs(lpk_val('f', was) - 0.7) < 1e-6 && get(v) == 0.6667f && P.own == lpk_bits('f', 0.7));
    OK(step() == LPK_SAME && get(v) == 0.6667f);
    OK(set("400100 20 1c f 0.75 0.7..1") && step() == LPK_WROTE && get(v) == 0.75f && P.own == lpk_bits('f', 0.7));   /* ours is outside the limits, still ours */
    flt(v, 0.9f);
    OK(step() == LPK_AGAIN && lpk_val('f', was) == (double)0.9f && get(v) == 0.75f && step() == LPK_SAME);
    flt(v, 3.0f);
    OK(step() == LPK_RANGE && get(v) == 3.0f);
    flt(v, 0.75f);
    OK(step() == LPK_SAME && lpk_back(&P, (uintptr_t)m, rights) && get(v) == 0.7f);
    OK(!lpk_back(&P, (uintptr_t)m, rights) && get(v) == 0.7f);                    /* no longer ours */
    /* what must not be written */
    memset(&P, 0, sizeof(P)); set("400100 20 1c f 0.75 0.7..1");
    static const float no[] = { 0.69f, 1.01f, -0.7f, 0, INFINITY, NAN };
    for (int i = 0; i < 6; i++) { flt(v, no[i]); OK(step() == LPK_RANGE && !P.have && !memcmp(v, &no[i], 4) && !lpk_back(&P, (uintptr_t)m, rights)); }
    flt(v, 0.7f); ro = (uintptr_t)v;
    OK(step() == LPK_WAY && st == 2 && get(v) == 0.7f);
    set("400100 20 1c f ? 0..1"); OK(step() == LPK_SEEN && step() == LPK_SAME);      /* looking needs no right to write */
    ro = 0; flt(v, 5); OK(step() == LPK_SEEN && lpk_val('f', was) == 5 && get(v) == 5 && !lpk_back(&P, (uintptr_t)m, rights));
    /* a pointer that is not there yet, leads out, is crooked */
    memset(&P, 0, sizeof(P)); set("400100 20 1c f 0.75 0.7..1"); flt(v, 0.7f);
    ptr(0x100, 0); OK(step() == LPK_WAY && st == 1);
    ptr(0x100, m + 0xC000 - 0x20); OK(step() == LPK_WAY && st == 1);
    ptr(0x100, A + 4); OK(step() == LPK_WAY && st == 1);
    ptr(0x100, A); ptr(0x4020, (uint8_t *)~(uintptr_t)0); OK(step() == LPK_WAY && st == 2);
    ptr(0x4020, B + 2); OK(step() == LPK_WAY && st == 2);
    ptr(0x4020, B); OK(step() == LPK_WROTE && get(v) == 0.75f);
    /* the object is made anew: its own value is read again, the old place is left alone */
    uint8_t *C = m + 0x9000;
    flt(C + 0x1c, 1.0f); ptr(0x4020, C);
    OK(!lpk_back(&P, (uintptr_t)m, rights) && step() == LPK_WROTE && lpk_val('f', was) == 1.0 && get(C + 0x1c) == 0.75f && get(v) == 0.75f);
    OK(lpk_back(&P, (uintptr_t)m, rights) && get(C + 0x1c) == 1.0f);
    /* a number in the image itself */
    uint32_t w = 1920; memcpy(m + 0x200, &w, 4); memset(&P, 0, sizeof(P));
    OK(set("400200 u 1280 640..1920") && step() == LPK_WROTE && was == 1920 && !memcmp(m + 0x200, "\0\5\0\0", 4) && lpk_back(&P, (uintptr_t)m, rights) && !memcmp(m + 0x200, "\x80\7\0\0", 4));
    /* the same place in a new text */
    OK(lpk_parse("400100 20 1c f 0.75 0.7..1; 400100 20 1c f 1 0..1; 400100 20 20 f 1 0..1; 400100 20 1c f ? 0..1", e) == 4);
    OK(lpk_same_place(&e[0], &e[1]) && !lpk_same_place(&e[0], &e[2]) && !lpk_same_place(&e[0], &e[3]));
    puts("test_live_poke: ok");
    return 0;
}
"""
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "t.c").write_text(T, encoding="utf-8")
r = subprocess.run([str(LLVM / "clang.exe"), "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-O1", str(OUT / "t.c"), "-o", str(OUT / "t.exe")])
sys.exit(r.returncode or subprocess.run([str(OUT / "t.exe")]).returncode)
