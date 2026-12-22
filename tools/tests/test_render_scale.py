#!/usr/bin/env python3
"""RSCALE (feat120 RES): the finder of a game's own 1920x1080 constants (classic/source/render_scale.h).

The core block of the header is compiled unchanged and run over images built here:
A. every form a pair takes is found once, with the right two addresses: a variable in .data, the immediate of
   mov r64, two mov immediates (stack, RIP-relative, register, with and without REX, height before width), an int64
   pair; what only looks like one is not: a compare, an unaligned pair in data, a lone 1920, a float pair.
B. random images: the 16-byte steps find exactly what a byte-by-byte search finds, at every alignment and at the end.
C. the scan of a writable segment stops in .bss and does not read past the stop (reading takes memory from the game).
D. tag sizes: all 360 numbers differ, stay below 1920x1080, and survive an engine that rounds up to 16 x 8.
E. the command line of the flag file: scan / tag / set, and nothing for anything else.
"""
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
OUT = ROOT / "build" / "tests" / "render_scale"
src = (ROOT / "classic" / "source" / "render_scale.h").read_text(encoding="utf-8")
core = src[src.index("/* rscale core"):src.index("/* end rscale core */")]

T = r"""
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdlib.h>
#include <stdio.h>
%s
static int bad;
#define CHECK(c, ...) do { if (!(c)) { bad++; printf("FAIL: " __VA_ARGS__); printf("\n"); } } while (0)
static RsList L;
static _Alignas(64) uint8_t img[0x40000];
static void put(size_t at, const char *hex)
{
    for (; *hex; hex++) {
        if (*hex == ' ') continue;
        unsigned v; sscanf(hex, "%%2x", &v); img[at++] = (uint8_t)v; hex++;
    }
}
static void one(const char *name, const char *hex, size_t at, int text, int kind, int dw, int dh)   /* kind 0 = nothing */
{
    memset(img, 0x90, 4096); memset(&L, 0, sizeof(L));
    put(at, hex);
    rs_scan(&L, img, 4096, img, img + 4096, text, 1);
    CHECK(L.n == (kind ? 1u : 0u), "%%s: %%u candidates", name, L.n);
    if (kind && L.n == 1u)
        CHECK(L.c[0].kind == kind && L.c[0].w == (uintptr_t)(img + at + dw) && L.c[0].h == (uintptr_t)(img + at + dh),
              "%%s: kind %%d w %%+d h %%+d", name, L.c[0].kind, (int)(L.c[0].w - (uintptr_t)(img + at)), (int)(L.c[0].h - (uintptr_t)(img + at)));
}
int main(void)
{
    /* A */
    one("data pair", "80070000 38040000", 64, 0, RS_DATA, 0, 4);
    one("data pair 1088", "80070000 40040000", 68, 0, RS_DATA, 0, 4);
    one("data pair unaligned", "80070000 38040000", 65, 0, 0, 0, 0);
    one("table in rodata of the code segment", "80070000 38040000", 128, 1, RS_DATA, 0, 4);
    one("movabs rax", "48b8 80070000 38040000", 101, 1, RS_MOVABS, 2, 6);
    one("movabs r9", "49b9 80070000 38040000", 98, 1, RS_MOVABS, 2, 6);
    one("int64 pair", "80070000 00000000 38040000 00000000", 64, 0, RS_QUAD, 0, 8);
    one("float pair (coordinates of a menu)", "0000f044 00008744", 64, 0, 0, 0, 0);
    one("mov [rip]", "c705 11223344 80070000 c705 15223344 38040000", 33, 1, RS_IMM, 6, 16);
    one("mov eax / mov r8d", "b8 80070000 41b8 38040000", 33, 1, RS_IMM, 1, 7);
    one("height first", "be 38040000 ba 80070000", 33, 1, RS_IMM, 6, 1);
    one("[rbp+d8]", "c745f0 80070000 c745f4 38040000", 33, 1, RS_IMM, 3, 10);
    one("[rsp+d8]", "c7442410 80070000 c7442414 38040000", 33, 1, RS_IMM, 4, 12);
    one("[rbx+d32]", "c78300010000 80070000 c78304010000 38040000", 33, 1, RS_IMM, 6, 16);
    one("[r12+d32]", "41c7842400010000 80070000 41c7842404010000 38040000", 33, 1, RS_IMM, 8, 20);
    one("cmp eax", "3d 80070000 b8 38040000", 33, 1, 0, 0, 0);
    one("cmp [rbp+d8]", "817df0 80070000 817df4 38040000", 33, 1, 0, 0, 0);
    one("width alone", "b8 80070000 b9 01000000", 33, 1, 0, 0, 0);
    one("immediates in data", "b8 80070000 b9 38040000", 33, 0, 0, 0, 0);
    one("too far apart", "b8 80070000 9090909090909090909090909090909090909090909090909090909090909090909090909090909090909090 b9 38040000", 33, 1, 0, 0, 0);
    one("width, height, pitch", "b9 80070000 41b8 38040000 41b9 80070000", 33, 1, RS_IMM, 1, 7);
    one("pitch on the stack, width, height", "c70424 80070000 b904000000 41b8 80070000 41b9 38040000", 33, 1, RS_IMM, 14, 20);
    one("at the end", "80070000 38040000", 4096 - 8, 0, RS_DATA, 0, 4);
    /* B */
    srand(7);
    uint32_t total = 0;
    for (int round = 0; round < 400; round++) {
        static const uint8_t al[12] = { 0x80, 0x07, 0x00, 0x00, 0x38, 0x04, 0xF0, 0x44, 0x87, 0xB8, 0xC7, 0x48 };
        size_t n = 700 + rand() %% 600, off = rand() %% 32;
        int text = rand() & 1;
        for (size_t i = 0; i < n; i++) img[off + i] = al[rand() %% 12];
        for (int k = 0; k < 40; k++) {
            size_t at = off + rand() %% (n - 24);
            put(at, rand() & 1 ? "80070000 38040000" : rand() & 1 ? "0000f044 00008744" : rand() & 1 ? "b8 80070000 b9 38040000" : "48b8 80070000 38040000");
        }
        const uint8_t *lo = img + off, *hi = lo + n;
        static RsList R;
        memset(&R, 0, sizeof(R)); memset(&L, 0, sizeof(L));
        for (const uint8_t *p = lo; p + 4 <= hi - 0 && p < hi - 4; p++) {
            if (rs_u32(p) == 1920u) rs_look(&R, p, lo, hi, text, 1);
        }
        rs_scan(&L, lo, n, lo, hi, text, 1);
        total += R.n;
        CHECK(L.n == R.n && !memcmp(L.c, R.c, R.n * sizeof(RsCand)), "round %%d: %%u candidates, %%u expected", round, L.n, R.n);
        if (bad > 5) break;
    }
    CHECK(total > 2000u, "the random images hold only %%u pairs", total);
    /* C */
    size_t big = 0x500000;
    uint8_t *w = _aligned_malloc(big, 0x4000);
    memset(w, 0, big); memset(&L, 0, sizeof(L));
    memcpy(w + 0x8000, "\x80\x07\0\0\x38\x04\0\0", 8);
    memcpy(w + 0x90000, "\x80\x07\0\0\x38\x04\0\0", 8);     /* behind 0x84000 zero bytes: still .data */
    memcpy(w + 0x300000, "\x80\x07\0\0\x38\x04\0\0", 8);    /* behind the stop */
    size_t done = rs_segment(&L, w, big, 0, 1, 2);
    CHECK(L.n == 2u && done < 0x90000 + 0x4000 + RS_ZERO_STOP, ".bss: %%u candidates, stopped at 0x%%zx", L.n, done);
    memset(&L, 0, sizeof(L));
    done = rs_segment(&L, w, big, 0, 0, 1);
    CHECK(L.n == 3u && done == big, "read-only segment: %%u candidates, read 0x%%zx", L.n, done);
    /* D */
    for (uint32_t k = 0; k < RS_MAX; k++) {
        uint32_t a, b;
        rs_tag(k, &a, &b);
        CHECK(a < 1920u && b < 1080u && a >= 1280u && b >= 720u && !(b & 7u) && !(a & 31u), "tag %%u is %%ux%%u", k, a, b);
        for (uint32_t ra = 0; ra <= 15u; ra++)
            for (uint32_t rb = 0; rb <= 7u; rb++)
                if (rs_untag(a + ra, b + rb) != (int)k) { CHECK(0, "tag %%u: %%ux%%u reads as %%d", k, a + ra, b + rb, rs_untag(a + ra, b + rb)); ra = 99; break; }
    }
    CHECK(rs_untag(1920, 1080) == -1 && rs_untag(1920, 1088) == -1 && rs_untag(1280, 720) == -1 && rs_untag(960, 540) == -1, "a normal size reads as a tag");
    /* E */
    RsCmd c;
    rs_parse("scan\n", &c); CHECK(c.mode == 1, "scan");
    rs_parse("tag\n", &c); CHECK(c.mode == 2 && c.lo == 0 && c.hi == RS_MAX - 1, "tag: %%u..%%u", c.lo, c.hi);
    rs_parse("tag 12 40", &c); CHECK(c.mode == 2 && c.lo == 12 && c.hi == 40, "tag 12 40: %%u..%%u", c.lo, c.hi);
    rs_parse("set 7 1280x720\n", &c); CHECK(c.mode == 3 && c.nset == 1 && c.set[0] == 7 && c.w == 1280 && c.h == 720, "set 7");
    rs_parse("set 7,9,30 1600x900", &c); CHECK(c.mode == 3 && c.nset == 3 && c.set[2] == 30 && c.w == 1600, "set 7,9,30");
    static const char *no[] = { "", "1", "set", "set 7", "set 7 1280", "set 7 100x100", "set 7 3840x2160", "set 400 1280x720", "off" };
    for (int i = 0; i < 9; i++) { rs_parse(no[i], &c); CHECK(c.mode == 0, "\"%%s\" gives mode %%d", no[i], c.mode); }
    printf("%%u pairs in the random images; %%d failures\n", total, bad);
    return bad != 0;
}
"""
OUT.mkdir(parents=True, exist_ok=True)
c = OUT / "t.c"
exe = OUT / "t.bc"
c.write_text(T % core, encoding="utf-8", newline="\n")
r = subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-w", "-emit-llvm", "-c", str(c), "-o", str(exe)],
                   capture_output=True, text=True)
if r.returncode:
    print(r.stderr[:3000])
    sys.exit(1)
r = subprocess.run([str(LLVM / "lli.exe"), str(exe)], capture_output=True, text=True)
print(r.stdout[-3000:], r.stderr[-1500:])
print("test_render_scale:", "PASS" if r.returncode == 0 else "FAIL")
sys.exit(r.returncode)
