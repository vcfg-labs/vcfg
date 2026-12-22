#!/usr/bin/env python3
"""RSCALE (feat120 RES): the finder of a game's own 1920x1080 constants (classic/source/render_scale.h).

The core block of the header is compiled unchanged and run over images built here:
A. every form a pair takes is found once, with the right two addresses: a variable in .data, the immediate of
   mov r64, two mov immediates (stack, RIP-relative, register, with and without REX, height before width), an int64
   pair; what only looks like one is not: a compare, an unaligned pair in data, a lone 1920, a float pair, and the
   fields 0x780 and 0x438 of a structure (B8..BF or C7 as the operand byte of a load, a compare, movss, lea, VEX),
   and an address that holds these bytes (mov dword [rip + 0x780xxxx], 0).
B. random images: the 16-byte steps find exactly what a byte-by-byte search finds, at every alignment and at the end.
C. the scan of a writable segment stops in .bss and does not read past the stop (reading takes memory from the game).
D. tag sizes: all 360 numbers differ, stay below 1920x1080, and survive an engine that rounds up to 16 x 8.
E. the command line of the flag file: scan / tag / set / pct, and nothing for anything else.
F. Unreal 4, an image in small: from the name r.ScreenPercentage to the two floats of its variable, for both forms of
   the start-up code; nothing before that code ran, for a longer name, a neighbouring variable or a wrong shape. The
   next variable of the file, a percentage too and nearer to the name, is not taken. Only the game thread's float is
   written. A segment that begins like the middle of the name: no byte in front of it is read (that page is closed).
G. the write: a candidate in a segment without write permission, whatever its number, gets its page opened first (real
   page rights: without that the test program dies) and closed again; a refused page or changed bytes = nothing written.
H. how much of a segment can be read: all of it, several mappings, a closed page in the middle.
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
__declspec(dllimport) void *VirtualAlloc(void *, size_t, unsigned long, unsigned long);
__declspec(dllimport) int VirtualProtect(void *, size_t, unsigned long, unsigned long *);
#define VM_PROT_ALL 7
static int opened, refuse, rights;
static int sceKernelMprotect(const void *a, size_t n, int prot)      /* the console's call on the PC's real page rights */
{
    static const unsigned long win[8] = { 0x01, 0x02, 0x04, 0x04, 0x10, 0x20, 0x40, 0x40 };
    unsigned long old;
    opened += prot == VM_PROT_ALL;
    if (refuse || !VirtualProtect((void *)a, n, win[prot & 7], &old)) return -1;
    rights = prot;
    return 0;
}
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
/* an Unreal 4 image in small: code at 0, names at NAMES, variables at VARS; the two "heap" blocks are the variables' own */
enum { CODE = 0x1000, NAMES = 0x9000, VARS = 0x10000, HEAP = 0x18000, UEND = 0x20000 };
static int rd(uintptr_t va, size_t n) { return va >= (uintptr_t)img && va + n <= (uintptr_t)img + UEND; }
static size_t rip(size_t at, const char *op, size_t to)      /* op = rex, opcode, modrm */
{
    put(at, op);
    int32_t d = (int32_t)(to - (at + 7)); memcpy(img + at + 3, &d, 4);
    return at + 7;
}
static void name16(size_t at, const char *n) { do { img[at++] = (uint8_t)*n; img[at++] = 0; } while (*n++); }
static void object(size_t o, size_t var, size_t val, float a, float b)      /* what the start-up code leaves behind */
{
    name16(HEAP + 0x1000, "To render in lower resolution and upscale for better performance"); name16(HEAP + 0x1100, "Maximum frame rate");
    uintptr_t t = (uintptr_t)(img + (var == HEAP + 0x100 ? HEAP + 0x1000 : HEAP + 0x1100)); memcpy(img + var + 8, &t, 8);
    uintptr_t p = (uintptr_t)(img + var); memcpy(img + o + 8, &p, 8);
    p = (uintptr_t)(img + var + val); memcpy(img + o + 16, &p, 8);
    memcpy(img + var + val, &a, 4); memcpy(img + var + val + 4, &b, 4);
}
static RsUe U;
static void ue_scan(void)
{
    memset(&U, 0, sizeof(U));
    rs_ue_name(&U, img + NAMES, img + VARS);
    if (U.names) rs_ue_uses(&U, img + CODE, img + NAMES, (uintptr_t)(img + VARS), (uintptr_t)(img + HEAP));
}
static void ue_noise(void)
{
    static const uint8_t al[8] = { 0x48, 0x8D, 0x05, 0x4C, 0x00, 0x2E, 0x72, 0x89 };
    for (size_t i = 0; i < UEND; i++) img[i] = i < HEAP ? al[rand() & 7] : 0;
    memset(img + VARS, 0, HEAP - VARS);
}
static void unreal(void)
{
    const float *v;
    for (int k = 0; k < 40; k++) {
        size_t c = CODE + 0x200 + (size_t)(rand() %% 0x6000), n = NAMES + 0x100 + 2u * (size_t)(rand() %% 0x1000), o = VARS + 0x100 + 8u * (size_t)k;
        /* the call form: lea rdi, object; lea rsi, name; the neighbour r.Other = 100.0 is registered right after it */
        ue_noise();
        name16(n, "r.ScreenPercentage"); name16(n + 100, "r.ScreenPercentageX");
        size_t q = rip(c, "488d3d", o); q = rip(q, "488d35", n); q = rip(q, "488d15", n + 100); put(q, "e800000000"); q += 5;
        q = rip(q, "488d3d", o + 64); rip(q, "488d35", n + 100);
        ue_scan();
        CHECK(U.names && U.uses == 1u && U.n >= 2u, "unreal %%d: name %%u, %%u uses, %%u addresses", k, U.names, U.uses, U.n);
        CHECK(!rs_ue_value(&U, rd), "unreal %%d: a value before the start-up code ran", k);
        object(o + 64, HEAP + 0x400, 0x48, 100.0f, 100.0f);
        object(o, HEAP + 0x100, 0x48, 100.0f, 100.0f);
        v = (const float *)rs_ue_value(&U, rd);
        CHECK(v == (const float *)(img + HEAP + 0x148), "unreal %%d: the call form", k);
        /* inlined: stores of the variable and of the value pointer, 60 bytes after the name */
        ue_noise();
        name16(n, "r.ScreenPercentage");
        rip(c, "488d35", n); rip(c + 60, "488905", o + 8); rip(c + 67, "48890d", o + 16);
        object(o, HEAP + 0x100, 0x60, 83.0f, 83.0f);
        ue_scan();
        v = (const float *)rs_ue_value(&U, rd);
        CHECK(v == (const float *)(img + HEAP + 0x160), "unreal %%d: the inlined form", k);
        /* the next variable's object, 60.0, is nearer to the name than the right one: help text of its own */
        ue_noise();
        name16(n, "r.ScreenPercentage");
        q = rip(c, "488d3d", o); q = rip(q + 30, "488d35", n); put(q, "e800000000"); rip(q + 5, "488d3d", o + 64);
        object(o + 64, HEAP + 0x400, 0x48, 60.0f, 60.0f);
        ue_scan();
        CHECK(U.n >= 2u && U.at[0] == (uintptr_t)(img + o + 64), "unreal %%d: the neighbour is not the nearest", k);
        CHECK(!rs_ue_value(&U, rd), "unreal %%d: the next variable was taken", k);
        object(o, HEAP + 0x100, 0x48, 100.0f, 100.0f);
        v = (const float *)rs_ue_value(&U, rd);
        CHECK(v == (const float *)(img + HEAP + 0x148), "unreal %%d: the right one behind its neighbour", k);
        rs_ue_hold((volatile float *)(img + HEAP + 0x148), 67.0f);
        CHECK(v && v[0] == 67.0f && v[1] == 100.0f, "unreal %%d: the floats after the write", k);
        /* the value is not a percentage: another variable */
        ue_noise();
        name16(n, "r.ScreenPercentage"); rip(c, "488d35", n); rip(c + 60, "488905", o + 8); ue_scan();
        object(o, HEAP + 0x100, 0x60, 0.0f, 0.0f);
        object(o, HEAP + 0x100, 0x60, 0.0f, 0.0f);
        CHECK(!rs_ue_value(&U, rd), "unreal %%d: 0 taken for a percentage", k);
        object(o, HEAP + 0x100, 0x300, 100.0f, 100.0f);
        CHECK(!rs_ue_value(&U, rd), "unreal %%d: a value outside its variable", k);
        /* two copies of the name; the first one is only looked up by other code */
        ue_noise();
        name16(n, "r.ScreenPercentage"); name16(n + 0x400, "r.ScreenPercentage");
        rip(c + 0x700, "488d35", n); q = rip(c, "488d3d", o); rip(q, "488d35", n + 0x400);
        object(o, HEAP + 0x100, 0x48, 100.0f, 100.0f);
        ue_scan();
        v = (const float *)rs_ue_value(&U, rd);
        CHECK(U.names == 2u && U.uses == 2u && v == (const float *)(img + HEAP + 0x148), "unreal %%d: the second copy of the name", k);
        /* only a longer name, or the name in plain ASCII */
        ue_noise();
        name16(n, "r.ScreenPercentageX"); memcpy(img + n + 100, "r.ScreenPercentage", 19);
        rip(c, "488d35", n); rip(c + 7, "488d3d", o);
        ue_scan();
        CHECK(!U.names && !U.uses, "unreal %%d: a longer name was taken", k);
        if (bad > 5) return;
    }
}
static int asked;
static int whole(uintptr_t va, size_t n) { asked++; return 1; }
static int pages(uintptr_t va, size_t n) { return n <= 0x4000u && va + n <= 0x10C000u; }      /* every page a mapping of its own */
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
    one("mov edi, [rax+780]; mov esi, [rsi+438]", "8bb8 80070000 8bbe 38040000", 33, 1, 0, 0, 0);
    one("mov [rcx+780], r15d; mov [rcx+438], r15d", "4489b9 80070000 4489b9 38040000", 33, 1, 0, 0, 0);
    one("mov r12d, [rax+780] after mov edi, eax (89 C7)", "89c7 448ba0 80070000 89c7 448ba6 38040000", 33, 1, 0, 0, 0);
    one("cmp dword [rax+780], 5; cmp byte [rbx+438], 0", "83b8 80070000 05 80bb 38040000 00", 33, 1, 0, 0, 0);
    one("lea rdi, [rbx+780]; lea r15, [rbx+438]", "488dbb 80070000 4c8dbb 38040000", 33, 1, 0, 0, 0);
    one("movss xmm7, [rax+780]; movss xmm7, [rax+438]", "f30f10b8 80070000 f30f10b8 38040000", 33, 1, 0, 0, 0);
    one("vmovss xmm7, [rax+780]; vmovss xmm7, [rax+438]", "c5fa10b8 80070000 c5fa10b8 38040000", 33, 1, 0, 0, 0);
    one("a field and a true constant", "8bb8 80070000 be 38040000", 33, 1, 0, 0, 0);
    one("after mov rax, [rbx] and mov rax, [rcx]", "488b03 be 80070000 488b01 ba 38040000", 33, 1, RS_IMM, 4, 12);
    one("a field after mov rax, [rbx]", "488b03 8bb8 80070000 488b01 8bb8 38040000", 33, 1, 0, 0, 0);
    one("cmp byte [rax+780], 0 after or [rcx], ecx", "0909 80b8 80070000 00 0909 80b8 38040000 00", 33, 1, 0, 0, 0);
    one("after xor eax, eax", "31c0 bf 80070000 31c9 be 38040000", 33, 1, RS_IMM, 3, 10);
    one("after mov edi, eax", "89c7 be 80070000 89d1 ba 38040000", 33, 1, RS_IMM, 3, 10);
    one("after a call backwards", "e8112233ff bf 80070000 e8112233ff c7442410 38040000", 33, 1, RS_IMM, 6, 19);
    /* 1920 inside an address: mov dword [rip + 0x780be02], 0 and mov dword [rip + 0x780bd7e], 0, then mov eax, 1080 */
    one("addresses that read as mov esi / mov ebp, 1920", "c705 02be8007 00000000 488905 a7bd8007 c605 a8bd8007 00 c5f8110d 68bd8007 c705 7ebd8007 00000000 b8 38040000", 33, 1, 0, 0, 0);
    one("the first byte of an address", "c705 be800700 00000000 b8 38040000", 33, 1, 0, 0, 0);
    one("1080 inside an address", "bf 80070000 c705 02be3804 00000000", 33, 1, 0, 0, 0);
    one("or [rip], imm / test [rip], imm / imul eax, [rip], imm", "810d 02be8007 00000000 f705 02be8007 00000000 6905 02be8007 00000000 b8 38040000", 33, 1, 0, 0, 0);
    one("1920 stored at such an address", "c705 02be8007 80070000 c705 06be8007 38040000", 33, 1, RS_IMM, 6, 16);
    one("a move right after mov [rip], imm", "c705 02be8007 00000000 be 80070000 b8 38040000", 33, 1, RS_IMM, 11, 16);
    one("a move right after mov eax, [rip]", "8b05 02be8007 be 80070000 b8 38040000", 33, 1, RS_IMM, 7, 12);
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
    size_t done = rs_segment(&L, w, big, 3, 2);
    CHECK(L.n == 2u && done < 0x90000 + 0x4000 + RS_ZERO_STOP, ".bss: %%u candidates, stopped at 0x%%zx", L.n, done);
    memset(&L, 0, sizeof(L));
    done = rs_segment(&L, w, big, 1, 1);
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
    /* F */
    unreal();
    /* G: one pair in each kind of segment; the page rights are real, a write to a closed page ends this program */
    static const struct { const char *name; int prot, writable, seg; unsigned long page; } sg[4] = {
        { "code", 5, 0, 0, 0x20 }, { "data", 3, 1, 1, 0x04 }, { "relocated data", 1, 0, 2, 0x02 }, { "data as segment 0", 3, 1, 0, 0x04 } };
    for (int i = 0; i < 4; i++) {
        unsigned long old;
        uint8_t *m = VirtualAlloc(0, 0x4000, 0x3000, 0x04);
        memcpy(m + 0x100, "\x80\x07\0\0\x38\x04\0\0", 8);
        VirtualProtect(m, 0x4000, sg[i].page, &old);
        memset(&L, 0, sizeof(L)); opened = 0;
        rs_segment(&L, m, 0x4000, sg[i].prot, sg[i].seg);
        CHECK(L.n == 1u, "%%s: %%u candidates", sg[i].name, L.n);
        if (L.n != 1u) continue;
        if (!sg[i].writable) {
            refuse = 1; CHECK(!rs_write(&L.c[0], 1280, 720) && rs_u32(m + 0x100) == 1920u, "%%s: written without the right", sg[i].name); refuse = 0;
        }
        opened = 0; rights = sg[i].prot;
        CHECK(rs_write(&L.c[0], 1280, 720) && rs_u32(m + 0x100) == 1280u && rs_u32(m + 0x104) == 720u, "%%s: not written", sg[i].name);
        CHECK(opened == !sg[i].writable, "%%s: page opened %%d times", sg[i].name, opened);
        CHECK(rights == sg[i].prot, "%%s: left with the rights %%d", sg[i].name, rights);
        CHECK(!rs_write(&L.c[0], 1600, 900) && rs_u32(m + 0x100) == 1280u, "%%s: written over other bytes", sg[i].name);
    }
    /* H; then F's segment behind a closed page: 00 2E are its first bytes */
    CHECK(rs_readable(0x100000, 0x9000, whole) == 0x9000u && asked == 1, "one mapping: %%d questions", asked);
    CHECK(rs_readable(0x100000, 0x9000, pages) == 0x9000u, "several mappings");
    CHECK(rs_readable(0x100000, 0x10000, pages) == 0xC000u, "a closed page: 0x%%zx", rs_readable(0x100000, 0x10000, pages));
    CHECK(rs_readable(0x10C000, 0x4000, pages) == 0u, "a closed segment");
    uint8_t *two = VirtualAlloc(0, 0x2000, 0x2000, 0x04), *seg = two + 0x1000;
    VirtualAlloc(seg, 0x1000, 0x1000, 0x04);
    memcpy(seg, "\0.", 2);
    memset(&U, 0, sizeof(U)); rs_ue_name(&U, seg, seg + 0x1000);
    CHECK(!U.names, "half a name at the start of a segment");
    for (size_t i = 0; i < 19; i++) { seg[2 * i] = (uint8_t)"r.ScreenPercentage"[i]; seg[2 * i + 1] = 0; }
    memset(&U, 0, sizeof(U)); rs_ue_name(&U, seg, seg + 0x1000);
    CHECK(U.names == 1u && U.name[0] == (uintptr_t)seg, "the name as the first thing of a segment");
    /* E */
    RsCmd c;
    rs_parse("scan\n", &c); CHECK(c.mode == 1, "scan");
    rs_parse("tag\n", &c); CHECK(c.mode == 2 && c.lo == 0 && c.hi == RS_MAX - 1, "tag: %%u..%%u", c.lo, c.hi);
    rs_parse("tag 12 40", &c); CHECK(c.mode == 2 && c.lo == 12 && c.hi == 40, "tag 12 40: %%u..%%u", c.lo, c.hi);
    rs_parse("set 7 1280x720\n", &c); CHECK(c.mode == 3 && c.nset == 1 && c.set[0] == 7 && c.w == 1280 && c.h == 720, "set 7");
    rs_parse("set 7,9,30 1600x900", &c); CHECK(c.mode == 3 && c.nset == 3 && c.set[2] == 30 && c.w == 1600, "set 7,9,30");
    rs_parse("pct 67\n", &c); CHECK(c.mode == 4 && c.pct == 67, "pct 67: mode %%d %%u", c.mode, c.pct);
    static const char *no[] = { "", "1", "set", "set 7", "set 7 1280", "set 7 100x100", "set 7 3840x2160", "set 400 1280x720", "off", "pct", "pct 10", "pct 120" };
    for (int i = 0; i < 12; i++) { rs_parse(no[i], &c); CHECK(c.mode == 0, "\"%%s\" gives mode %%d", no[i], c.mode); }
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
