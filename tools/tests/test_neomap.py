#!/usr/bin/env python3
"""NEOMAP (feat120 CAP2): the places of the game that ask "is this a Pro?" (classic/source/game_imports.h, neomap.h).

Both headers are compiled whole, behind the core of render_scale.h, with a made-up console around them. The made-up game is
real x86 code in executable memory, so what a changed place does is seen by running it:
A. gi_rel finds what a plain loop over all bytes finds: random code, both widths, planted at every offset, at the first and
   the last bytes of the code, with nothing readable behind it.
B. the map: calls, a call through the slot, a jump at a function's end, taken addresses, callers of functions that hand
   the answer on (as it is, turned round); not the calls of other imports, not a function that does more with the answer.
   The numbers do not depend on what ran before.
C. running: without a flag nothing is changed; the census counts every place exactly and changes no answer, no register, no
   flag and nothing below the stack pointer; "neo <k>" turns the answer at place k and nowhere else; a number too high, a
   taken address, a real Pro: nothing is changed. No memory near the image: nothing is counted, nothing is changed.
D. an import that is not there at the start: nothing is written, the census finds it later.
E. a game that asks once and keeps the answer in a variable, in six ways, one of them the guarded static of the compilers as
   seen on the console: every reader is found, for a function that only returns the variable its callers and their
   callers; "neo v<k>" turns the answer for that reader and nobody else.
F. the list: places asked every frame on the main or the flip thread first; what has no line is named with its count.
H. the limit of the frame rate by the code around a place: a frame time, a clock, a frame rate in the same function, up to
   the first and the last byte that count and not one further; not to be tried: a picture above 1080p, the video output, a place that answers for others.
G. the flag's text; the hook points in the sources.
"""
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
OUT = ROOT / "build" / "tests" / "neomap"
SRC = ROOT / "classic" / "source"
rs = (SRC / "render_scale.h").read_text(encoding="utf-8")
uc = (SRC / "uncap.h").read_text(encoding="utf-8")
main = (SRC / "main.c").read_text(encoding="utf-8")
core = rs[rs.index("/* rscale core"):rs.index("/* end rscale core */")] + uc[uc.index("/* uncap core"):uc.index("/* end uncap core */")]

T = r"""
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdlib.h>
#include <stdio.h>
#include <stdarg.h>
__declspec(dllimport) void *VirtualAlloc(void *, size_t, unsigned long, unsigned long);
__declspec(dllimport) int VirtualProtect(void *, size_t, unsigned long, unsigned long *);
__declspec(dllimport) int VirtualFree(void *, size_t, unsigned long);
__declspec(dllimport) void *CreateThread(void *, size_t, unsigned long (*)(void *), void *, unsigned long, unsigned long *);
__declspec(dllimport) unsigned long WaitForSingleObject(void *, unsigned long);
#define NEO_SELF 0x65, 0x48, 0x8B, 0x04, 0x25, 0x30, 0x00, 0x00, 0x00   /* mov rax, gs:[0x30]: the thread, as Windows has it */
typedef void *OrbisPthread;
typedef struct { void *unk01, *unk02; int64_t offset; int32_t unk04; } OrbisKernelVirtualQueryInfo;
#define VM_PROT_ALL 7
#define LOG_DIR "/data/bb_probe"
typedef struct { void *address; uint32_t size; int32_t prot; } Seg;
typedef struct { size_t size; char name[256]; Seg segmentInfo[4]; uint32_t segmentCount; } OrbisKernelModuleInfo;
typedef struct { int unused; } Ps4Stat;
static int opened;                                     /* mprotect calls */
static int prot_now;                                    /* what the last mprotect left */
static int sceKernelMprotect(const void *a, size_t n, int prot) { opened++; prot_now = prot; return 0; }
static void *near_mem;
#define VM_PROT_READ 1
#define VM_PROT_WRITE 2
typedef int64_t off_t;
static void *file_mem;                                 /* the plugin's buffer for the game's file */
static int near_n, near_no, near_bad;                  /* tries; 1 = the system gives no memory; memory asked for where a piece is */
static uintptr_t taken;
static int sceKernelVirtualQuery(const void *a, int f, OrbisKernelVirtualQueryInfo *q, size_t n)
{
    if (f != 1 || ++near_n > 1) return -1;             /* the first piece is taken, above it all is free */
    taken = (uintptr_t)a + 0x4000; q->unk01 = (void *)taken; q->unk02 = (void *)((uintptr_t)a + 0x8000); return 0;
}
static int sceKernelMmap(void *a, size_t n, int prot, int fl, int fd, int64_t o, void **p)
{
    if (!a) { *p = file_mem = VirtualAlloc(0, n, 0x3000, 4); return prot == 3 && fl == 0x1002 ? 0 : -1; }
    near_bad += (uintptr_t)a < taken + 0x4000 && (uintptr_t)a + n > taken;
    if (near_no || prot != 7 || fl != 0x1012) return -1;
    *p = near_mem = VirtualAlloc(a, n, 0x3000, 0x40);
    return near_mem ? 0 : -1;
}
static int sceKernelMunmap(void *a, size_t n) { if (a == file_mem) { VirtualFree(a, 0, 0x8000); file_mem = 0; } return 0; }
static OrbisPthread scePthreadSelf(void) { void *p; __asm__ volatile("movq %%gs:0x30, %0" : "=r"(p)); return p; }
static int scePthreadGetname(OrbisPthread t, char *n) { strcpy(n, t == scePthreadSelf() ? "GameMain" : "?"); return 0; }
@CORE@
enum { STUBS = 0x100, FUNCS = 0x4000, TLEN = 0x40000, SLOTS = 0x41000, DATA = 0x42000, IEND = 0x44000 };
static uint8_t *img;
static uint64_t clk = 1;
static uint32_t flips;
static int census, truth, has_there = 1;
static volatile int g_is_neo;
static UcCmd g_uc_cmd;
static char out[2000000];
static size_t on;
static void lg(const char *f, ...) { va_list a; va_start(a, f); on += (size_t)vsnprintf(out + on, sizeof(out) - on, f, a); va_end(a); }
#define STAGE(...) do { lg(__VA_ARGS__); lg("\n"); } while (0)
static uint64_t sceKernelGetProcessTime(void) { return clk; }
static uint32_t boot_stage_flips(void) { return flips; }
static int vcfg_va_readable(uintptr_t va, size_t n) { return va >= (uintptr_t)img && va + n <= (uintptr_t)img + IEND; }
static int ps4_stat(const char *p, Ps4Stat *s) { return census && !strcmp(p, LOG_DIR "/neomap") ? 0 : -1; }
static int32_t sceKernelIsNeoMode(void) { return truth; }
static int32_t has_neo(void) { return truth; }
static int by_name;                                    /* the system gives "is this a PS5?" by its name */
static int32_t is_ps5(void) { return 0; }
static uint8_t file[0x90000]; static size_t file_n, file_at; static int file_open, reads;   /* /app0/eboot.bin */
static int sceKernelOpen(const char *p, int f, int m) { if (strcmp(p, "/app0/eboot.bin") || !file_n) return -1; file_open++; return 5; }
static int sceKernelClose(int fd) { file_open -= fd == 5; return 0; }
static off_t sceKernelLseek(int fd, off_t at, int how) { file_at = (size_t)at; return at; }
static long sceKernelRead(int fd, void *b, size_t n) { reads++; if (file_at > file_n) return 0; if (n > file_n - file_at) n = file_n - file_at; memcpy(b, file + file_at, n); return (long)n; }
static struct { uint32_t own_w, own_h; } g_ups = { 1920, 1080 };
static uint32_t gv_main_target(uint32_t *w, uint32_t *h) { *w = 1600; *h = 900; return 321; }
static int32_t sceKernelAvailableFlexibleMemorySize(size_t *n) { *n = 7u << 20; return 0; }
static size_t sceKernelGetDirectMemorySize(void) { return 1u << 30; }
static int32_t sceKernelAvailableDirectMemorySize(off_t a, off_t b, size_t al, off_t *p, size_t *n) { *n = b == 1 << 30 ? 55u << 20 : 0; return 0; }
static int32_t other(void) { return 77; }
static int32_t tsc(void) { return 78; }
static int32_t gtod(void) { return 79; }
static int32_t sceVideoOutOpen(void) { return 80; }
static int32_t sceVideoOutRegisterBuffers(void) { return 81; }
static int32_t sceKernelDlsym(int h, const char *n, void **p)
{
    if (h == 0x2001 && !strcmp(n, "sceKernelIsProspero")) { *p = by_name ? (void *)is_ps5 : (void *)1; return by_name ? 0 : -1; }
    *p = !strcmp(n, "sceKernelReadTsc") ? (void *)tsc : !strcmp(n, "gettimeofday") ? (void *)gtod : (void *)has_neo;
    return h == 0x2001 && (*p != (void *)has_neo || (has_there && !strcmp(n, "sceKernelHasNeoMode"))) ? 0 : -1;
}
static int rs_image(OrbisKernelModuleInfo *mi)
{
    memset(mi, 0, sizeof(*mi));
    strcpy(mi->name, "eboot.bin");
    mi->segmentInfo[0] = (Seg){ img, TLEN, 5 }; mi->segmentInfo[1] = (Seg){ img + SLOTS, 0x1000, 1 }; mi->segmentInfo[2] = (Seg){ img + DATA, 0x2000, 3 };
    mi->segmentCount = 3;
    return 1;
}
#include "game_imports.h"
#include "neomap.h"
static int bad;
#define CHECK(c, ...) do { if (!(c)) { bad++; printf("FAIL %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)
static size_t put(size_t at, const char *hex) { for (unsigned v; *hex; hex += 2) { sscanf(hex, "%2x", &v); img[at++] = (uint8_t)v; } return at; }
static size_t rel(size_t at, const char *op, size_t to)      /* op, then the distance to to */
{
    at = put(at, op);
    int32_t d = (int32_t)(to - (at + 4)); memcpy(img + at, &d, 4);
    return at + 4;
}
static void noise(uint8_t *p, size_t n)     /* the bytes calls and stubs are made of, but no 00 00 or FF FF: a distance here never ends inside the game */
{
    static const uint8_t al[12] = { 0xE8, 0xFF, 0x25, 0x15, 0x00, 0x00, 0x48, 0x8B, 0x05, 0xE9, 0x0F, 0x84 };
    for (size_t i = 0; i < n; i++) { p[i] = rand() % 3 ? al[rand() % 12] : (uint8_t)rand(); if (i && (uint8_t)(p[i] + 1) < 2 && p[i] == p[i - 1]) p[i] = 0xE8; }
}
static void rels(void)      /* A */
{
    uint8_t *p = VirtualAlloc(0, 0x3000, 0x3000, 4);
    unsigned long old;
    VirtualProtect(p + 0x2000, 0x1000, 0x01, &old);
    for (int k = 0; k < 400; k++) {
        size_t len = 4 + (size_t)rand() % 300, planted = 0;
        uint8_t *lo = p + 0x2000 - len, *hi = p + 0x2000;
        uintptr_t t = (uintptr_t)p - 0x100000 + (uintptr_t)(rand() * 64);
        uint32_t w = k & 1 ? 64 : 1;
        noise(lo, len);
        for (int j = 0; j < 4; j++) {
            uint8_t *q = j == 0 ? lo : j == 1 ? hi - 4 : lo + (size_t)rand() % (len - 3);
            int32_t d = (int32_t)(t + (uint32_t)rand() % (w + 2) - 1 - ((uintptr_t)q + 4)); memcpy(q, &d, 4);   /* some just outside */
        }
        const uint8_t *a = lo, *b;
        for (int guard = 0; guard < 400; guard++) {
            const uint8_t *want = a;
            while (want + 4 <= hi && gi_to(want) - t >= w) want++;
            if (want + 4 > hi) want = 0;
            b = gi_rel(a, hi, t, w);
            CHECK(b == want, "%d: found %d, there is %d", k, b ? (int)(b - lo) : -1, want ? (int)(want - lo) : -1);
            if (!b || b != want) break;
            planted++;
            a = b + 1;
        }
        CHECK(planted || w == 1, "%d: nothing planted", k);
        if (bad > 5) return;
    }
}
/* The game. Functions f0..f8, each called by the test like a function of the game. */
enum { F_PLAIN, F_NEG, F_SLOT, F_TAIL, F_WRAP, F_TURN, F_VIA_WRAP, F_VIA_TURN, F_VIA_TAIL, F_OTHER, F_HAS, F_LEA, F_N };
static size_t F[F_N];
#define STUB(i) (STUBS + 16u * (size_t)(i))
#define SLOT(i) (SLOTS + 0x20u + 8u * (size_t)(i))
#define IN "554889e54883ec20"
#define OUT_ "4883c4205dc3"
static void game(int resolved)
{
    size_t q;
    const int alt = rand() & 1;
    noise(img, IEND);
    memset(img + SLOTS, 0, IEND - SLOTS);
    for (int i = 0; i < 40; i++) {
        q = rel(STUB(i), "ff25", SLOT(i)); q = put(q, "68"); memcpy(img + q, &i, 4); rel(q + 4, "e9", STUBS);
        uintptr_t v = (uintptr_t)(i == 17 ? sceKernelIsNeoMode : i == 23 ? has_neo : i == 30 ? tsc : i == 31 ? gtod : i == 32 ? sceVideoOutOpen : i == 27 ? is_ps5 : i == 28 ? (void *)sceKernelDlsym : i == 33 ? sceVideoOutRegisterBuffers : other);
        if (!resolved) v = (uintptr_t)(img + STUB(i) + 6);
        memcpy(img + SLOT(i), &v, 8);
    }
    for (int i = 0; i < F_N; i++) F[i] = FUNCS + 0x2000u * (size_t)((i * 5) % F_N) + 16u * (size_t)(rand() % 64);
    for (int i = 0; i < F_N; i++) memset(img + F[i] - 64, 0xCC, 128);     /* padding: noise there could be a call that ends at a function */
    /* eax = is it a Pro: 1 / 0 for every function here */
    q = put(F[F_PLAIN], IN); q = rel(q, "e8", STUB(17)); put(q, "85c0" "0f95c0" "0fb6c0" "83c000" OUT_);              /* does more with it: no wrapper */
    q = put(F[F_NEG], IN); q = rel(q, "e8", STUB(17)); put(q, "85c0" "7407" "b801000000" "eb02" "31c0" OUT_);          /* a branch */
    q = put(F[F_SLOT], IN); q = rel(q, "ff15", SLOT(17)); put(q, "83f801" "0f94c0" "0fb6c0" "83c000" OUT_);
    rel(F[F_TAIL], "e9", STUB(17));
    q = put(F[F_WRAP], IN); q = rel(q, "e8", STUB(17)); put(q, alt ? "83f801" "0f94c0" "0fb6c0" OUT_ : "85c0" "0f95c0" "0fb6c0" OUT_);
    q = put(F[F_TURN], IN); q = rel(q, "e8", STUB(17)); put(q, alt ? "83f801" "0f95c0" "0fb6c0" OUT_ : "85c0" "0f94c0" "0fb6c0" OUT_);                         /* "is this a base console" */
    q = put(F[F_VIA_WRAP], IN); q = rel(q, "e8", F[F_WRAP]); put(q, "0fb6c0" "83e001" OUT_);
    q = put(F[F_VIA_TURN], IN); q = rel(q, "e8", F[F_TURN]); put(q, "83f001" "0fb6c0" OUT_);
    q = put(F[F_VIA_TAIL], IN); q = rel(q, "e8", F[F_TAIL]); put(q, "0fb6c0" "83e001" OUT_);
    q = put(F[F_OTHER], IN); q = rel(q, "e8", STUB(18)); put(q, OUT_);
    q = put(F[F_HAS], IN); q = rel(q, "e8", STUB(23)); put(q, "83e001" "83c000" OUT_);
    q = put(F[F_LEA], IN); q = rel(q, "488d05", STUB(17)); put(q, "ffd0" "83c000" OUT_);
    rel(F[F_OTHER] + 32, "e8", F[F_WRAP] + 1);            /* bytes that look like a call into the middle of a function */
}
/* E: function K asks and keeps the answer, functions R + i return "is it a Pro" from the variable */
enum { R_CMP0, R_CMP1, R_TEST, R_LOAD, R_LOAD9, R_DWORD, R_BYTE, R_GET, R_REF, R_KEEP, R_ECX, R_LONE, R_READ, R_VIA = R_READ, R_WRAP, R_VIA2, R_N };
static size_t K, R[R_N];
_Static_assert(R_N % 7, "two functions at one place");
#define FORMS 7
#define VAR (DATA + 0x104)
#define GUARD (DATA + 0x10C)
static size_t imm8(size_t at, const char *op, const char *imm) { at = rel(at, op, VAR - 1); return put(at, imm); }
static int keeper(int form)     /* returns what the variable holds on a Pro */
{
    size_t q;
    game(1);
    for (int i = 0; i < R_N; i++) R[i] = 0x20000 + 0x400u * (size_t)((i * 7) % R_N) + 16u * (size_t)(rand() % 16) + 0x40;
    K = 0x30040;
    memset(img + 0x20000, 0xCC, 0x4000); memset(img + K - 0x80, 0xCC, 0x180);
    put(K + 0x90, "4c893f" "c60701" "c3");                                                         /* the release of the guard: it is done */
    const int y = form != 1 && form != 6;
    const char *turn = y ? "83f000" : "83f001";
    if (form == 5) {   /* the function that keeps the answer returns it too, first run and later ones */
        q = rel(put(K, "554889e5" "4157"), "8a05", GUARD); q = put(q, "84c0" "7546");
        for (int i = 0; i < 0x28; i++) q = put(q, "90");
        q = rel(q, "e8", STUB(17)); q = rel(put(q, "31c9" "85c0"), "488d3d", GUARD);
        q = rel(put(q, "0f95c1"), "890d", VAR); q = rel(q, "e8", K + 0x90);
        q = rel(put(q, "90909090"), "8b05", VAR); put(q, "415f" "5d" "c3");
        q = rel(put(K + 0xC0, IN), "e8", K); put(q, OUT_);                                      /* its caller */
    } else {
        q = put(K, IN); q = rel(q, "e8", form == 6 ? F[F_TURN] : STUB(17));
        if (form == 0) q = rel(put(q, "85c0"), "0f9505", VAR);
        if (form == 1) q = rel(put(q, "85c0" "0f94c0"), "8805", VAR);
        if (form == 2 || form == 6) q = rel(q, "8905", VAR);
        if (form == 3) q = imm8(put(q, "85c0" "7407"), "c605", "01");
        if (form == 4) q = rel(put(q, "4531c0" "83f801" "410f94c0" "410fb6d0"), "8915", VAR);
        put(q, OUT_);
    }
    q = imm8(put(R[R_CMP0], IN "31c0"), "803d", "00"); put(q, y ? "0f95c0" "83c000" OUT_ : "0f94c0" "83c000" OUT_);
    q = imm8(put(R[R_CMP1], IN "31c0"), "833d", "01"); put(q, y ? "7502" "ffc0" "83c000" OUT_ : "7402" "ffc0" "83c000" OUT_);
    q = imm8(put(R[R_TEST], IN "31c0"), "f605", "01"); put(q, y ? "0f95c0" "83c000" OUT_ : "0f94c0" "83c000" OUT_);
    q = rel(put(R[R_LOAD], IN), "0fb60d", VAR); put(put(put(q, "89c8"), turn), OUT_);
    q = rel(put(R[R_LOAD9], IN), "440fb60d", VAR); put(put(put(q, "4489c8"), turn), OUT_);
    q = rel(put(R[R_DWORD], IN), "8b15", VAR); put(put(put(q, "89d0"), turn), OUT_);
    q = rel(put(R[R_BYTE], IN), "8a0d", VAR); put(put(put(q, "0fb6c1"), turn), OUT_);
    q = rel(put(R[R_GET], IN), "0fb605", VAR); put(q, OUT_);                                   /* says what the variable says */
    q = rel(put(R[R_REF], IN "31c0" "b201"), "3a15", VAR); put(q, y ? "0f94c0" "83c000" OUT_ : "0f95c0" "83c000" OUT_);
    /* rax, the flags and the bytes below the stack pointer live across the reader; 77 = one of them was lost */
    q = rel(put(R[R_KEEP], "b805000000" "48894424f8" "39c0"), "8b15", VAR);
    put(put(put(q, "750d" "483b4424f8" "7506" "89d0"), turn), "c3" "b84d000000" "c3");
    q = rel(put(R[R_ECX], IN "31c0"), "8b0d", VAR); put(q, OUT_);                              /* returns, but not the answer */
    q = rel(put(R[R_ECX] + 0x60, IN), "e8", R[R_ECX]); put(q, OUT_);
    put(R[R_GET] - 0x30, "555dc3"); rel(R[R_ECX] + 0xA0, "e8", R[R_GET] - 0x30);                /* another function in front of it, and its caller */
    q = rel(put(R[R_LONE], IN), "0fb605", VAR); put(q, OUT_);                                  /* nobody calls this one, but the one in front */
    put(R[R_LONE] - 0x30, "555dc3"); rel(R[R_ECX] + 0xC0, "e8", R[R_LONE] - 0x30);
    q = rel(put(R[R_VIA], IN), "e8", R[R_GET]); put(put(put(q, turn), OUT_), "8988083d");       /* 1/30 behind it */
    q = rel(put(R[R_WRAP], IN), "e8", R[R_GET]); put(q, OUT_);
    q = rel(put(R[R_VIA2], IN), "e8", R[R_WRAP]); put(put(q, turn), OUT_);
    return y;
}
static int say(size_t f) { return ((int (*)(void))(uintptr_t)(img + f))(); }
static int reader(size_t f) { for (uint32_t k = 0; k < g_neo_v.n; k++) if (g_neo_v.s[k].at - (uintptr_t)(img + f) < (f == K ? 0x60u : 0x20u)) return (int)k; return -1; }
static void ask_all(int y, int told, const char *what)    /* told = the reader that is told Pro, -1 = none, -2 = all (the place that asks was) */
{
    const int g = reader(R[R_GET]), w = reader(R[R_WRAP]);
    memset(img + VAR, 0, 16);
    if (told != -2 && !y) img[VAR] = 1;                    /* before the game asks */
    truth = 0; say(K);
    for (int i = 0; i < R_N; i++) {
        int k = reader(R[i]), pro = told == -2 || k == told || ((i == R_VIA || i == R_WRAP) && g == told) || (i == R_VIA2 && (g == told || w == told));
        if (i == R_GET || i == R_WRAP || i == R_LONE) pro = pro == y;
        if (i == R_ECX) pro = 0;
        CHECK(say(R[i]) == pro, "%s: reader %d (v%d) says %d", what, i, k, say(R[i]));
    }
    int k = reader(K), k2 = reader(K + 0xC0);
    if (k >= 0) CHECK(k2 > k && say(K + 0xC0) == (told == -2 || told == k || told == k2), "%s: the function that keeps the answer (v%d), its caller (v%d)", what, k, k2);
}
static int run(int f) { return ((int (*)(void))(uintptr_t)(img + F[f]))(); }
static int run_at(size_t at) { return ((int (*)(void))(uintptr_t)(img + at))(); }
static void start(int with_census, const char *flag)
{
    memset(&g_neo, 0, sizeof(g_neo)); memset(&g_neo_v, 0, sizeof(g_neo_v)); if (near_mem) VirtualFree(near_mem, 0, 0x8000); near_mem = 0; near_n = 0; g_neo_cnt = 0; memset(g_neo_was, 0, sizeof(g_neo_was)); g_neo_flip0 = 0; g_neo_flip = 0; g_neo_slot_n = 0; memset(g_neo_imp, 0, sizeof(g_neo_imp)); g_neo_tries = 0; g_neo_told = 0; g_neo_t300 = 0; g_neo_ps5_n = g_neo_byname = 0;
    census = with_census; uc_parse(flag, &g_uc_cmd); on = 0; out[0] = 0; opened = 0;
    neo_boot();
}
static int place(int f)     /* the number of the place in function f, -1 = none */
{
    for (uint32_t k = 0; k < g_neo.n; k++) if (g_neo.s[k].at - (uintptr_t)(img + F[f]) < 0x20u) return (int)k;
    return -1;
}
static int there = F_HAS;
static unsigned long elsewhere(void *x) { run(there); return 0; }
static void second(void) { clk += 1000001; neo_io_tick(clk); }
/* The game's executable file: the ELF header, its program headers, the code, the import tables; self = inside a SELF with
   its pieces elsewhere, prop = the properties of those pieces */
static void w64(size_t at, uint64_t v) { memcpy(file + at, &v, 8); }
static void w32(size_t at, uint32_t v) { memcpy(file + at, &v, 4); }
static void phdr(size_t at, uint32_t type, uint64_t off, uint64_t va, uint64_t size) { w32(at, type); w64(at + 8, off); w64(at + 16, va); w64(at + 32, size); w64(at + 40, size); }
static void make_file(int self, uint64_t prop, const char *name)
{
    enum { CODE = 0x4000, LIB = CODE + TLEN, NAMES = 0x18, SYMS = 0x100, REL = 0x200, DYN = 0x400, LIBN = 0x600 };
    const size_t elf = self ? 32 + 32 * 3 : 0, code = self ? 0x5000 : CODE, lib = self ? 0x1000 : LIB;   /* a SELF: the pieces in another order */
    static const uint32_t tag[6] = { 0x61000035, 0x61000037, 0x61000039, 0x6100003F, 0x61000029, 0x6100002D }, val[6] = { NAMES, 60, SYMS, 72, REL, 72 };
    memset(file, 0, sizeof(file));
    file_n = self ? code + TLEN : LIB + LIBN;
    if (self) {
        w32(0, 0x1D3D154F); file[24] = 3;
        w64(32, 0ull << 20 | 1); w64(40, 0x700);                                     /* the hashes of piece 0: not the piece */
        w64(64, 0ull << 20 | 0x800 | prop); w64(72, code); w64(96, 3ull << 20 | 0x800 | prop); w64(104, lib);
    }
    w32(elf, 0x464C457F); w64(elf + 32, 64); file[elf + 56] = 4;
    phdr(elf + 64, 1, CODE, 0, TLEN); phdr(elf + 120, 1, CODE + SLOTS, SLOTS, 0); phdr(elf + 176, 2, LIB + DYN, 0, 0x80); phdr(elf + 232, 0x61000000, LIB, 0, LIBN);
    memcpy(file + code, img, TLEN);
    strcpy((char *)file + lib + NAMES + 1, "xmpxAdqW7dK#A#B"); strcpy((char *)file + lib + NAMES + 20, name); strcpy((char *)file + lib + NAMES + 40, "WslcK1FQcGI#A#B");
    w32(lib + SYMS + 24, 40); w32(lib + SYMS + 48, 20);
    w64(lib + REL, SLOT(17)); w64(lib + REL + 8, 1ull << 32 | 7); w64(lib + REL + 24, SLOT(5)); w64(lib + REL + 32, 0ull << 32 | 7); w64(lib + REL + 48, SLOT(27)); w64(lib + REL + 56, 2ull << 32 | 7);
    for (int i = 0; i < 6; i++) { w64(lib + DYN + 16 * i, tag[i]); w64(lib + DYN + 16 * i + 8, val[i]); }
}
static void ps5_question(void)      /* I: "is this a PS5?" */
{
    static uint8_t was[IEND];
    enum { A = 0x39000, B = 0x3A000, C = 0x3B000 };   /* a call through the stub, one through the slot, a search by name */
    char fl[40], want[80];
    for (int how = 0; how < 12 && bad < 6; how++) {
        /* 0 by name; 1 the file, a SELF; 2 the file, an ELF; 3 the flag's address; from 4 on it is not found */
        static const char *const why[12] = { 0, 0, 0, 0, "the file is encrypted", "the file is of another image", "the game does not import it", "the file does not open",
                                             "no such address in the image", "the slot holds no function of the system", "no program headers in the file", "the file is encrypted" };
        for (int c = 0; c < 2; c++) for (int told = 0; told < 3; told++) {        /* told 1: ps5; 2: neo <k> for the first place */
            srand((unsigned)(how + 70)); game(1);
            memset(img + A - 32, 0xCC, 0x2100);
            size_t q = put(A, "554889e5"); q = rel(q, "e8", STUB(27)); put(q, "83f801" "0f94c0" "0fb6c0" "5dc3");
            q = put(B, "554889e5"); q = rel(q, "ff15", SLOT(27)); put(q, "83f801" "0f94c0" "0fb6c0" "5dc3");
            by_name = how == 0;
            make_file(how != 2, how == 4 ? 2 : how == 11 ? 8 : 0, how == 6 ? "mpxAdqW7dKZ#A#B" : "mpxAdqW7dKY#A#B");
            if (how == 5) file[0x5000 + (TLEN / 2 & ~0xFFF) + 77] ^= 1;
            if (how == 7 || how == 3 || how == 8 || how == 9) file_n = 0;
            if (how == 10) memset(file, 0, 0x400);
            snprintf(fl, sizeof(fl), "ps5 %x\n", 0x400000 + (how == 8 ? 0x7000000 : how == 9 ? DATA : SLOT(27)));
            if (how == 9) { uintptr_t in = (uintptr_t)img + 64; memcpy(img + DATA, &in, 8); }
            memcpy(was, img, IEND); prot_now = 0;
            start(1, how == 3 || how == 8 || how == 9 ? fl : "");
            const uint32_t first = g_neo.n - (how < 4 ? 2u : 0u);
            if (how < 4) CHECK(g_neo.s[first].fn == 2 && g_neo.s[first + 1].fn == 2 && (!first || g_neo.s[first - 1].fn < 2), "way %d: the places come last\n%s", how, out);
            else { snprintf(want, 80, "not found %s: %s\n", how == 8 || how == 9 ? "from the flag's address" : "from the game's file", why[how]); CHECK(strstr(out, want), "way %d, wanted %s: %s", how, want, out); }
            for (uint32_t k = 0; k < g_neo.n; k++) CHECK(how < 4 || g_neo.s[k].fn != 2, "way %d: a place of a question that was not found", how);
            memcpy(img, was, IEND); reads = 0;
            char ask[40]; snprintf(ask, sizeof(ask), "neo %u", first);
            if (told == 2 && (how >= 4 || how == 3)) continue;                      /* the address stands in the ps5 flag only */
            start(c, told == 2 ? ask : told ? (how == 3 || how == 8 || how == 9 ? fl : "ps5") : how == 3 ? "ue4" : "");
            const int yes = told && how < 4;
            CHECK(run_at(A) == yes && run_at(B) == (yes && told == 1), "way %d, census %d, told %d: %d %d\n%s", how, c, told, run_at(A), run_at(B), out);
            truth = 0; CHECK(!run(F_PLAIN) && !run(F_HAS) && is_ps5() == 0, "another question is answered");
            CHECK(!file_open && !file_mem && (how || !reads), "way %d: the file is left open, or was read for nothing", how);
            if (told == 1) CHECK(strstr(out, how < 4 ? "UNCAP: ps5: the game is told it runs on a PS5" : "UNCAP: ps5: the game does not ask, or its slot was not found: nothing done"), "way %d: %s", how, out);
            if (told == 1 && how < 4) CHECK(g_neo_ps5_n == 2u, "%u answers", g_neo_ps5_n);
            if (told == 2) CHECK(strstr(out, "this place is told it runs on a PS5, 0x"), "%s", out);
            if (told == 1 && how >= 4 && !c) CHECK(!memcmp(was, img, IEND), "way %d: something was changed", how);
            if (told == 1 && how < 4 && !c) { size_t d = 0; for (size_t i = 0; i < IEND; i++) d += was[i] != img[i] && i - SLOT(27) >= 8; CHECK(!d, "more than the slot was changed"); }
            /* the line at frame 600: with either flag, once */
            flips = 0; on = 0; out[0] = 0; for (int i = 0; i < 30; i++) { second(); flips += 50; }
            { char *l = strstr(out, "at frame 6"); const int due = c || (told == 1 && how < 4);
              CHECK(due ? l && !strstr(l + 1, "at frame ") && strstr(out, "scan-out 1920x1080, main target 1600x900 (321 draws), 49.9 flips/s, free: 55 MB direct in one piece, 7 MB flexible") : !l, "way %d, census %d, told %d: %s", how, c, told, out); }
        }
        /* a real Pro is told as well: this is another question */
        if (how == 0) { game(1); size_t q = put(A, "554889e5"); q = rel(q, "e8", STUB(27)); put(q, "5dc3"); g_is_neo = 1; start(0, "ps5"); CHECK(run_at(A) == 1, "a real Pro"); g_is_neo = 0; }
        /* the game looks a question up by name: counted with the census, the answer is the system's */
        if (how == 0) for (int c = 0; c < 2; c++) {
            void *p = 0, *fn;
            game(1); start(c, "ps5"); memcpy(&fn, img + SLOT(28), 8);
            CHECK(((int32_t (*)(int, const char *, void **))fn)(0x2001, "sceKernelIsProspero", &p) == 0 && p == (void *)is_ps5, "the search by name");
            ((int32_t (*)(int, const char *, void **))fn)(0x2001, "sceKernelReadTsc", &p); CHECK(p == (void *)tsc && g_neo_byname == (uint32_t)c, "%u searches", g_neo_byname);
            flips = 5000; on = 0; second(); CHECK(!c == !strstr(out, "looked up by name: 1"), "the line: %s", out);
        }
    }
    by_name = 0; file_n = 0; flips = 0;
}
int main(void)
{
    static uint8_t was[IEND];
    static const int asks[] = { F_PLAIN, F_NEG, F_SLOT, F_TAIL, F_WRAP, F_TURN, F_VIA_WRAP, F_VIA_TURN, F_VIA_TAIL, F_HAS, F_LEA };
    img = VirtualAlloc(0, IEND, 0x3000, 0x40);
    {   /* a segment smaller than what is asked for holds nothing: until 24.12.2026 it held every address there is */
        const OrbisKernelModuleInfo keep = g_neo_mi; const uintptr_t at = (uintptr_t)img;
        for (uint32_t size = 0; size <= 5u; size++) {
            memset(&g_neo_mi, 0, sizeof(g_neo_mi)); g_neo_mi.segmentCount = 1; g_neo_mi.segmentInfo[0].address = img; g_neo_mi.segmentInfo[0].size = size;
            CHECK(!neo_inside(at + 0x100000u, 4) && !neo_inside(at - 8u, 4) && neo_inside(at, 4) == (size > 4u), "a segment of %u bytes", size);
        }
        g_neo_mi = keep;
    }
    {   /* a load with a prefix the answer has none for is seen and left alone: mov eax, 1 behind a 48 is mov rax, imm64 and swallows what follows */
        static const struct { const char *what; uint8_t in[4]; int n, at, len; } k[] = {   /* at, len: of the bytes that are changed, 0 = none */
            { "movzx eax, byte", { 0x0F, 0xB6, 0x05 }, 3, 0, 7 }, { "movzx r8d, byte", { 0x44, 0x0F, 0xB6, 0x05 }, 4, 0, 8 }, { "mov eax", { 0x8B, 0x05 }, 2, 0, 6 },
            { "movzx rax, byte", { 0x48, 0x0F, 0xB6, 0x05 }, 4, 0, 0 }, { "movzx r8, byte", { 0x4C, 0x0F, 0xB6, 0x05 }, 4, 0, 0 }, { "movzx ax, byte", { 0x66, 0x0F, 0xB6, 0x05 }, 4, 0, 0 },
            { "mov ax", { 0x66, 0x8B, 0x05 }, 3, 0, 0 }, { "jnp", { 0x0F, 0x8B, 0x05 }, 3, 0, 0 } };
        static uint8_t t[0x400] __attribute__((aligned(64))); static NeoMap m;
        for (size_t i = 0; i < sizeof(k) / sizeof(k[0]); i++) {
            uint32_t w = 0, o = 0; uint8_t b[8]; uint8_t *in = t + 0x40; const uint8_t *var = t + 0x300;
            memset(t, 0x90, sizeof(t)); memset(&m, 0, sizeof(m)); memcpy(in, k[i].in, (size_t)k[i].n);
            const int32_t d = (int32_t)(var - (in + k[i].n + 4)); memcpy(in + k[i].n, &d, 4);
            neo_readers(&m, (uintptr_t)var, 0, 1, -1, t, t + 0x200, &w, &o);
            const size_t n = m.n ? neo_answer(&m.s[0], b) : 0u;
            CHECK(m.n == 1u && (int)n == k[i].len && (!n || m.s[0].at == (uintptr_t)in + (uintptr_t)k[i].at), "%s: %u places, %d bytes changed at +%d", k[i].what, (unsigned)m.n, (int)n, m.n ? (int)(m.s[0].at - (uintptr_t)in) : -1);
        }
    }
    rels();
    for (int round = 0; round < 40 && bad < 6; round++) {
        /* no flag */
        game(1); memcpy(was, img, IEND);
        start(0, "ue4");
        CHECK(!memcmp(was, img, IEND) && !on && !opened, "without a flag something happened");
        /* B */
        start(1, "");
        CHECK(g_neo.n == 11u && g_neo.dropped == 0u, "%d places\n%s", (int)g_neo.n, out);
        for (int i = 0; i < 11; i++) CHECK(place(asks[i]) >= 0, "function %d is not in the map", asks[i]);
        CHECK(place(F_OTHER) < 0, "another import's call is in the map");
        for (uint32_t k = 1; k < 7; k++) CHECK(g_neo.s[k].at > g_neo.s[k - 1].at && g_neo.s[k].via < 0, "order of the calls");
        for (uint32_t k = 7; k < 10; k++) CHECK(g_neo.s[k].via >= 0 && (k == 7 || g_neo.s[k].at > g_neo.s[k - 1].at), "order of the callers");
        CHECK(g_neo.s[place(F_VIA_WRAP)].via == place(F_WRAP) && g_neo.s[place(F_VIA_TURN)].via == place(F_TURN) &&
              g_neo.s[place(F_VIA_TAIL)].via == place(F_TAIL), "through which function");
        CHECK(g_neo.s[place(F_VIA_WRAP)].yes == 1 && g_neo.s[place(F_VIA_TURN)].yes == 0 && g_neo.s[place(F_VIA_TAIL)].yes == 1, "turned round");
        CHECK(place(F_HAS) == 10 && g_neo.s[10].fn == 1 && g_neo.s[place(F_LEA)].kind == NEO_REF, "the other question, the address");
        CHECK(strstr(out, " 10:has-call@") && strstr(out, "~ ") && strstr(out, "NEOMAP: 10 of 11 places are counted"), "the lines\n%s", out);
        /* C: the census changes the places and two slots (the question, the search by name), no answer, and counts */
        memcpy(was + SLOT(17), img + SLOT(17), 8); memcpy(was + SLOT(28), &(void *){ (void *)&neo_dlsym_hook }, 8);
        for (uint32_t k = 0; k < 11; k++) {
            size_t at = g_neo.s[k].at - (uintptr_t)img;
            CHECK((g_neo.s[k].kind == NEO_REF) == !memcmp(was + at, img + at, g_neo.s[k].len), "place %u and its counter", k);
            memcpy(was + at, img + at, g_neo.s[k].len);
        }
        CHECK(!memcmp(was, img, IEND), "the census changed something else");
        flips = 5; on = 0;
        for (truth = 0; truth < 2; truth++) for (int i = 0; i < 11; i++) CHECK(run(asks[i]) == (truth != (asks[i] == F_TURN)), "census, truth %d, function %d: %d", truth, asks[i], run(asks[i]));
        truth = 0;
        for (int i = 0; i < 11; i++) {
            int f = asks[i], through = f == F_WRAP || f == F_TURN || f == F_TAIL;      /* its caller was run too */
            CHECK(g_neo_cnt[place(f)].n == (f == F_LEA ? 0u : through ? 4u : 2u), "function %d was asked %u times", f, g_neo_cnt[place(f)].n);
            CHECK(f == F_LEA || g_neo_cnt[place(f)].thr == (uint64_t)(uintptr_t)scePthreadSelf(), "the thread of place %d", place(f));
        }
        second(); CHECK(!on, "a list before 200 frames: %s", out);
        CHECK(g_neo_cnt[place(F_NEG)].first == 6u, "first asked at %u", g_neo_cnt[place(F_NEG)].first);
        flips = 200; run(F_NEG); second();
        char want[160];
        snprintf(want, sizeof(want), "%u call 0x%08llx | 0.01 a frame, 3 in all, from frame 5, main GameMain | branch", place(F_NEG), neo_va((uintptr_t)(img + F[F_NEG] + 8)));
        CHECK(strstr(out, want) && strstr(out, "frames 0..200: 11 places, 10 asked so far, 0 every frame | import slot: our counter, "), "no line %s in\n%s", want, out);
        on = 0; out[0] = 0; flips = 799; second(); CHECK(!on, "a list too early: %s", out);
        flips = 800; second(); CHECK(strstr(out, "frames 200..800: ") && strstr(out, " 0.00 a frame, 3 in all"), "the second list: %s", out);
        /* no memory near the image */
        srand((unsigned)(round * 100)); game(1); memcpy(was, img, IEND); memcpy(was + SLOT(17), &(void *){ (void *)&neo_slot_hook }, 8); memcpy(was + SLOT(28), &(void *){ (void *)&neo_dlsym_hook }, 8);
        near_no = 1; start(1, ""); near_no = 0;
        CHECK(!memcmp(was, img, IEND) && strstr(out, "0 of 11 places are counted: no memory near the image"), "no memory: %s", out);
        flips = 5000; on = 0; second(); CHECK(!on, "a list without counters: %s", out);
        /* C: every place on its own, with and without the census */
        for (int c = 0; c < 2; c++) for (uint32_t k = 0; k < 11; k++) {
            char fl[16];
            srand((unsigned)(round * 100)); game(1);
            snprintf(fl, sizeof(fl), "neo %u\n", k);
            start(1, ""); NeoMap m0 = g_neo;                 /* the map of this image */
            srand((unsigned)(round * 100)); game(1); memcpy(was, img, IEND);
            start(c, fl);
            CHECK(!memcmp(&m0, &g_neo, sizeof(g_neo)), "the numbers differ with a flag");
            size_t changed = 0;
            for (size_t i = 0; i < TLEN; i++) changed += was[i] != img[i] && (!c || i - (g_neo.s[k].at - (uintptr_t)img) < g_neo.s[k].len);
            const NeoSite *s = &g_neo.s[k];
            CHECK(s->kind == NEO_REF ? changed == 0 : changed > 0 && changed <= s->len, "place %u: %u bytes changed", k, (unsigned)changed);
            CHECK(strstr(out, s->kind == NEO_REF ? "no such place, nothing done" : "this place is told it runs on a Pro, 0x"), "no line for place %u: %s", k, out);
            for (int i = 0; i < 11; i++) {
                int f = asks[i], p = place(f), yes = p == (int)k && s->kind != NEO_REF;
                yes |= (f == F_VIA_WRAP && place(F_WRAP) == (int)k) || (f == F_VIA_TURN && place(F_TURN) == (int)k) || (f == F_VIA_TAIL && place(F_TAIL) == (int)k);
                if (f == F_TURN) yes = p != (int)k;            /* it says "base console": 0 when told Pro */
                CHECK(run(f) == yes, "place %u told: function %d says %d, not %d", k, f, run(f), yes);
            }
            if (bad > 6) goto end;
        }
        srand((unsigned)(round * 100 + 7)); game(1); memcpy(was, img, IEND);
        start(0, "neo 11,96,900,v0"); CHECK(!memcmp(was, img, IEND) && strstr(out, "no such place"), "a number too high");
        g_is_neo = 1; start(0, "neo 0,1"); CHECK(!memcmp(was, img, IEND) && strstr(out, "this is a Pro"), "a real Pro"); g_is_neo = 0;
        start(0, "neo 1,3"); CHECK(memcmp(was, img, TLEN) != 0, "two places");
        has_there = 0; game(1); start(1, ""); CHECK(g_neo.n == 10u && place(F_HAS) < 0, "without the second question: %u", g_neo.n); has_there = 1;
        /* D */
        game(0); memcpy(was, img, IEND);
        start(1, "neo 2"); CHECK(!memcmp(was, img, IEND) && strstr(out, "UNCAP neo does nothing"), "not resolved: %s", out);
        second(); CHECK(!memcmp(was, img, IEND) && !g_neo.n, "still not resolved");
        for (int i = 0; i < 40; i++) { uintptr_t v = (uintptr_t)(i == 17 ? sceKernelIsNeoMode : i == 23 ? has_neo : other); memcpy(img + SLOT(i), &v, 8); }
        second(); CHECK(g_neo.n == 11u && strstr(out, "found late"), "found later: %u", g_neo.n);
        CHECK(!memcmp(was, img, IEND - 0x3000) && !g_neo_cnt, "a late find changed the code");
        srand((unsigned)(round + 1000));
    }
    /* no stub in the image: the calls go through the slot */
    game(1); memset(img + STUB(17), 0xCC, 16); start(1, "");
    CHECK(place(F_SLOT) == 0 && g_neo.n == 2u, "without a stub: %u places", g_neo.n);
    /* E */
    for (int form = 0; form < 5 * FORMS && bad < 6; form++) {
        char fl[16];
        const uint32_t own = form % FORMS == 5, more = 2 * own;      /* the function that keeps the answer has a reader itself, and a caller */
        srand((unsigned)form); int y = keeper(form % FORMS);
        start(1, "");
        CHECK(g_neo.n == 12u && g_neo_v.n == R_N + more, "form %d: %u places, %u readers\n%s", form, g_neo.n, g_neo_v.n, out);
        for (int i = 0; i < R_N; i++) CHECK(reader(R[i]) >= 0, "form %d: reader %d is not in the map", form, i);
        CHECK(reader(R[R_VIA2]) == (int)(R_N + more) - 1 && g_neo_v.s[reader(R[R_VIA2])].via == reader(R[R_WRAP]) && g_neo_v.s[reader(R[R_VIA])].via == reader(R[R_GET]), "form %d: the callers", form);
        for (uint32_t k = 1; k < R_READ + own; k++) CHECK(g_neo_v.s[k].at > g_neo_v.s[k - 1].at, "order of the readers");
        CHECK(strstr(out, "readers and callers of readers (0 dropped), 1 writers, 0 other uses"), "form %d: the lines\n%s", form, out);
        for (uint32_t k = 0; k < g_neo.n + g_neo_v.n; k++) {        /* who answers for others */
            const uint32_t v = k - g_neo.n;
            int all_ = k < g_neo.n ? (int)k == g_neo_v.s[0].via || (int)k == place(F_WRAP) || (int)k == place(F_TURN) || (int)k == place(F_TAIL) :
                       (int)v == reader(R[R_GET]) || (int)v == reader(R[R_WRAP]) || (own && (int)v == reader(K));
            CHECK(neo_for_all(&g_neo, &g_neo_v, k) == all_, "form %d: place %s%u answers for others: %d", form, k < g_neo.n ? "" : "v", k < g_neo.n ? k : v, !all_);
        }
        ask_all(y, -1, "census");
        for (int i = 0; i < R_N; i++) {
            const uint32_t k = (uint32_t)reader(R[i]), n = g_neo_cnt[g_neo.n + k].n;       /* say() runs twice only when a check fails */
            CHECK(n == (i == R_REF ? 0u : i == R_GET ? 4u : i == R_WRAP ? 2u : 1u), "form %d: reader %d counted %u times", form, i, n);
        }
        flips = 200; on = 0; clk += 1000001; neo_io_tick(clk);
        char *l1 = strstr(out, "NEOMAP: #1 "), *h = strstr(out, "near 1/30");
        CHECK(l1 && h && h < strchr(l1, '\n') && atoi(l1 + 12) == reader(R[R_VIA]), "form %d: a number of the frame rate comes first: %s", form, l1 ? l1 : out);
        NeoMap m0 = g_neo_v;
        const int pk = m0.s[0].via;
        for (uint32_t k = 0; k < g_neo_v.n; k++) {
            srand((unsigned)form); keeper(form % FORMS); memcpy(was, img, IEND);
            snprintf(fl, sizeof(fl), "neo v%u", k); start(0, fl);
            CHECK(!memcmp(&m0, &g_neo_v, sizeof(m0)), "the numbers of the readers differ");
            int ref = g_neo_v.s[k].kind == NEO_VREF;
            CHECK(strstr(out, ref ? "no such place, nothing done" : "is told it runs on a Pro"), "v%u: %s", k, out);
            CHECK(prot_now == 5, "the code stays writable");
            size_t changed = 0, at = g_neo_v.s[k].at - (uintptr_t)img;
            for (size_t i = 0; i < TLEN; i++) if (was[i] != img[i]) { changed++; CHECK(i >= at && i < at + g_neo_v.s[k].len, "v%u: a byte outside the instruction", k); }
            CHECK(ref == (changed == 0), "v%u: %u bytes changed", k, (unsigned)changed);
            ask_all(y, ref ? -1 : (int)k, fl);
            srand((unsigned)form); keeper(form % FORMS); start(1, fl);
            ask_all(y, ref ? -1 : (int)k, "with the census");
        }
        srand((unsigned)form); keeper(form % FORMS);
        snprintf(fl, sizeof(fl), "neo %d", pk); start(form & 1, fl);
        ask_all(y, -2, "the place that asks");
    }
    /* what is no store of the answer */
    {
        static const char *no[] = { "31c0" "85c0" "0f95c1" "890d00010000", "85c0" "31c9" "0f95c1" "890d00010000", "85c0" "0f95c1" "891500010000", "0f95c1" "890d00010000",
                                    "85c9" "0f95c0" "890500010000", "e800010000" "890500010000", "c3" "890500010000", "85c0" "7407" "c60500010000" "05", "85c0" "7408" "c60500010000" "01", "85c0" "0f95c6" "890500010000" };
        for (int i = 0; i < 10; i++) { int y; memset(img, 0x90, 80); put(0, no[i]); CHECK(!neo_store(img, &y), "bytes %d are no store", i); }
        int y; memset(img, 0x90, 80); put(0, "31c9" "85c0" "488d3d11223344" "0f95c1" "890d00010000"); CHECK(neo_store(img, &y) == (uintptr_t)img + 20 + 0x100 && y == 1, "the guarded static");
    }
    CHECK(!near_bad, "memory asked for where a piece is");
    ps5_question();
    /* F */
    srand(5); game(1); flips = 0; start(1, ""); on = 0;
    for (flips = 0; flips < 200; flips++) {
        neo_flip();
        for (int i = 0; i < 20; i++) run(F_PLAIN);
        run(F_SLOT); if (flips == 7) run(F_NEG);
        WaitForSingleObject(CreateThread(0, 0, elsewhere, 0, 0, 0), 0xFFFFFFFF);
    }
    second();
    {
        char w1[40], w2[40], w3[40], w4[40], *a1, *a2, *a3, *a4;
        snprintf(w1, 40, "#1 %d call ", place(F_SLOT)); snprintf(w2, 40, "#2 %d call ", place(F_PLAIN)); snprintf(w3, 40, "#3 %d ", place(F_HAS)); snprintf(w4, 40, "#4 %d ", place(F_NEG));
        a1 = strstr(out, w1); a2 = strstr(out, w2); a3 = strstr(out, w3); a4 = strstr(out, w4);
        CHECK(a1 && a2 && a3 && a4 && !strstr(out, "#5 "), "the order of the list:\n%s", out);
        CHECK(strstr(out, "11 places, 4 asked so far, 3 every frame") && strstr(a1, "1.00 a frame, 200 in all, from frame 200, main GameMain") && strstr(a2, "20.00 a frame"), "the list:\n%s", out);
        CHECK(strstr(a3, "thread ?") && strstr(a3, "thread ?") < a4, "another thread:\n%s", out);
        g_neo_main = 1; flips = 800; for (int i = 0; i < 600; i++) run(F_SLOT);
        on = 0; second(); CHECK(strstr(out, "1.00 a frame, 800 in all, from frame 200, flip GameMain"), "the flip thread: %s", out);
        there = F_PLAIN;
        for (; flips < 2600; flips++) { run(F_HAS); if (flips % 2) WaitForSingleObject(CreateThread(0, 0, elsewhere, 0, 0, 0), 0xFFFFFFFF); }
        on = 0; second(); snprintf(w1, 40, "#1 %d ", place(F_HAS)); CHECK(strstr(out, w1), "every frame on the flip thread before a flag elsewhere: %s", out);
    }
    /* more asked places than the list has lines: the others are named with their counts, nobody twice */
    srand(9); keeper(0); flips = 0; start(1, ""); on = 0;
    truth = 0; say(K);
    for (int i = 0; i < R_N; i++) for (int j = 0; j <= i; j++) say(R[i]);
    for (int i = 0; i < 11; i++) run(asks[i]);
    flips = 200; second();
    {
        uint32_t named = 0;
        for (uint32_t i = 0; i < g_neo.n + g_neo_v.n; i++) {
            char row[32], more[32]; const char *v = i >= g_neo.n ? "v" : ""; uint32_t k = i >= g_neo.n ? i - g_neo.n : i, n = g_neo_cnt[i].n;
            snprintf(row, 32, " %s%u %s%s 0x", v, k, k_neo_ask[neo_site(i)->fn], k_neo_kind[neo_site(i)->kind]); snprintf(more, 32, " %s%u:%u", v, k, n);
            char *rest = strstr(out, "NEOMAP: asked too:"), *r1 = strstr(out, row), *m = rest ? strstr(rest, more) : 0;
            while (m && m[strlen(more)] != ' ' && m[strlen(more)] != '\n') m = strstr(m + 1, more);
            CHECK(n ? !r1 != !m : !r1 == !g_neo_clue[i].rank && !m, "place %s%u, asked %u times: %s %s\n%s", v, k, n, r1 ? "listed" : "-", m ? "named" : "-", out);
            named += m != 0;
        }
        CHECK(named >= 1u, "nobody was left for the short form\n%s", out);
    }
    CHECK(neo_order(0, 9, 200, 200, 1, 0) < neo_order(0, 9, 200, 200, 0, 1) && neo_order(0, 9, 100, 200, 0, 0) < neo_order(0, 9, 99, 200, 1, 1) && neo_order(0, 1, 0, 200, 0, 0) < neo_order(0, 0, 0, 200, 1, 1), "the four kinds");
    CHECK(neo_order(0, 9, 1600, 200, 1, 0) < neo_order(0, 9, 1700, 200, 1, 1) && neo_order(0, 9, 12800, 200, 1, 0) < neo_order(0, 9, 13000, 200, 1, 1), "few times a frame first");
    CHECK(neo_order(0, 1, 0, 9, 1, 1) < neo_order(0, 1, 0, 9, 1, 2) && neo_order(0, 1, 0, 9, 1, 3) < neo_order(0, 1, 0, 9, 1, 0), "now and then: the shape");
    CHECK(neo_order(0, ~0u, ~0u, 1, 1, 0) < neo_order(0, ~0u, 1, 1, 0, 0), "a huge count stays in its kind");
    CHECK(neo_order(neo_rank(1, NEO_NEAR), 0, 0, 200, 0, 0) < neo_order(0, 9, 200, 200, 1, 1), "evidence before any count");
    CHECK(neo_rank(7, 1023) < neo_rank(3, 0) && neo_rank(6, 1023) < neo_rank(4, 0) && neo_rank(2, 5) < neo_rank(1, 6) && neo_rank(5, 9) == neo_rank(3, 9) && !neo_rank(0, 0), "more kinds, then the nearer one");
    /* H: function i asks at Q(i) + 0x800, the next function starts at Q(i) + 0x1000 */
    enum { H_BOTH, H_FAR, H_LAST, H_PAST, H_FIRST, H_BEFORE, H_NEXT, H_SIZE, H_HALF, H_OPEN, H_REG, H_RATE, H_SPLIT, H_HIGH, H_THREE, H_N };
    _Static_assert(H_N % 7 && 0x31000 + 0x1000 * H_N <= TLEN, "two functions at one place, or outside the code");
    for (int round = 0; round < 30 && bad < 6; round++) {
        srand((unsigned)(4000 + round)); keeper(0);
        const size_t q0 = 0x31000, ask = 0x800;
        size_t at[H_N];
        memset(img + q0, 0xCC, TLEN - q0);
        for (int i = 0; i < H_N; i++) { at[i] = q0 + 0x1000u * (size_t)((i * 7) % H_N) + ask; put(at[i] - ask, IN); imm8(at[i], "833d", "01"); }
        put(at[H_BOTH] + 0x60, "c743188988083d"); rel(at[H_BOTH] + 0x300, "e8", STUB(30));
        const float f60 = 60.0f; memcpy(img + SLOTS + 0x800, &f60, 4);
        rel(at[H_FAR] - 0x100, "c5fa1005", SLOTS + 0x800); rel(at[H_FAR] + 0x200, "ff15", SLOT(31));
        put(at[H_LAST] + 0x3FF, "8988883c"); put(at[H_PAST] + 0x400, "8988883c");
        put(at[H_FIRST] - 0x400, "35820000"); put(at[H_BEFORE] - 0x401, "35820000");                      /* 33333 */
        put(at[H_NEXT] - 0x20, IN); put(at[H_NEXT] - 0x30, "8988083d"); put(at[H_NEXT] + 0x20, IN); rel(at[H_NEXT] + 0x30, "e8", STUB(30));   /* the functions next to it */
        put(at[H_SIZE] + 0x20, "8988083d"); put(at[H_SIZE] - 0x700, "c705000000" "00800c0000" "b808070000");
        put(at[H_HALF] + 0x24, "8988083d"); put(at[H_HALF] - 0x700, "b8a0050000" "b8800c0000"); put(at[H_HALF] + 0x700, "b808070000");         /* no pair, or far apart */
        put(at[H_OPEN] + 0x28, "8988083d"); rel(at[H_OPEN] - 0x300, "e8", STUB(32));   /* near, and no clock */
        put(at[H_THREE] - 0x180, "b80000f041"); put(at[H_THREE] + 0x110, "8988083d"); rel(at[H_THREE] + 0x150, "e8", STUB(31)); put(at[H_THREE] + 0x200, "b800007042");
        put(at[H_REG] + 0x2C, "8988083d"); rel(at[H_REG] + 0x700, "e9", STUB(33));
        put(at[H_RATE] + 0x10, "b80000f041"); put(at[H_SPLIT] + 0x10, "b8000000f04157"); put(at[H_HIGH] + 0x30, "49be000000000000f041");
        put(R[R_GET] + 0x20, "b9" "8988083d");                       /* the function its callers get the answer from */
        start(1, "");
        char want[2][400] = { "", "" }, one[60];
        static const struct { int i; const char *t; } say_[] = { { H_THREE, "1/30, clock" }, { H_BOTH, "1/30, clock" }, { H_FAR, "60.0, clock" }, { -1, "1/30" }, { H_RATE, "30.0" }, { -2, "1/30; answers for others" }, { H_SIZE, "1/30; picks a picture size" }, { H_HALF, "1/30" },
            { H_OPEN, "1/30; video output" }, { H_REG, "1/30; video output" }, { H_HIGH, "30.0" }, { H_LAST, "1/60" }, { H_FIRST, "33333" } };
        int k3 = reader(R[R_VIA]);
        for (int k = 0; k < 13; k++) {
            int k2 = say_[k].i == -2 ? reader(R[R_GET]) : say_[k].i < 0 ? k3 : reader(at[say_[k].i]), b = strchr(say_[k].t, ';') != 0;
            CHECK(k2 >= 0, "function %d is not in the map", say_[k].i);
            snprintf(one, sizeof(one), " v%d (%s)", k2, say_[k].t); strcat(want[b], one);
        }
        char *l = strstr(out, "NEOMAP: the limit of the frame rate, by the code around the places:"), all_[900];
        snprintf(all_, sizeof(all_), "places:%s | not to be tried:%s | ", want[0], want[1]);
        CHECK(l && strstr(l, all_), "round %d: wanted %s\ngot %.600s", round, all_, l ? l : "nothing");
        for (int i = 0; i < 11; i++) for (int j = 0; j < 400; j++) run(asks[i]);
        flips = 200; on = 0; second();
        snprintf(one, sizeof(one), "#1 v%d cmp ", reader(at[H_THREE])); CHECK(strstr(out, one) && strstr(out, "near 1/30, a clock"), "evidence comes before the counts: %s", out);
        snprintf(one, sizeof(one), "#8 v%d cmp ", reader(at[H_LAST])); CHECK(strstr(out, one), "never asked, but listed: %s", out);
        snprintf(one, sizeof(one), " v%d cmp ", reader(at[H_SIZE])); CHECK(!strstr(out, one), "not to be tried, never asked, and listed: %s", out);
        flips = 0;
    }
    /* G */
    UcCmd c;
    uc_parse("neo 3\n", &c); CHECK(c.nneo == 1 && c.neo[0] == 3 && !c.on && !c.slp && !c.vbl, "neo 3");
    uc_parse("neo 3,17,4\r\n", &c); CHECK(c.nneo == 3 && c.neo[1] == 17 && c.neo[2] == 4, "neo 3,17,4");
    uc_parse("neo v3,17,v4", &c); CHECK(c.nneo == 3 && c.neo[0] == 0x8003 && c.neo[1] == 17 && c.neo[2] == 0x8004, "neo v3,17,v4");
    uc_parse("neo 1,2,3,4,5,6,7,8,9,10", &c); CHECK(c.nneo == 8, "at most eight");
    uc_parse("ps5\r\n", &c); CHECK(c.ps5 && !c.ps5at && !c.nneo && !c.on, "ps5");
    uc_parse("ps5 1234ab8\n", &c); CHECK(c.ps5 && c.ps5at == 0x1234ab8u, "ps5 with an address: %x", c.ps5at);
    uc_parse("ps55", &c); CHECK(!c.ps5, "ps55"); uc_parse("neo 3", &c); CHECK(!c.ps5 && !c.ps5at, "neo is not ps5");
    static const char *no[] = { "", "neo", "neo\n", "neo x", "neo3", "neo 1000", "ue4", "sleep", "neo v", "neo vv1" };
    for (int i = 0; i < 10; i++) { uc_parse(no[i], &c); CHECK(!c.nneo, "\"%s\" names a place", no[i]); }
end:
    printf("%d failures\n", bad);
    return bad != 0;
}
"""
rc = 0
neo = (SRC / "neomap.h").read_text(encoding="utf-8")
boot = neo[neo.index("static void neo_boot"):neo.index("static void neo_io_tick")]
for ok, what in ((boot.index("if (!g_neo_census && !g_uc_cmd.nneo && !g_uc_cmd.ps5) return;") < boot.index("rs_image("), "no flag: no scan"),
                 (boot.index("if (!g_neo_census && !g_uc_cmd.nneo && !g_uc_cmd.ps5) return;") < boot.index("__asm__"), "no flag: nothing is read"),
                 (main.count("neo_boot();") == 1 and main.count("neo_io_tick(") == 2, "one call of each in main.c"),
                 (len(re.findall(r"neo_flip\(\);[^\n]*\n\s*tb_on_game_submit\(\);", main)) == main.count("tb_on_game_submit();") == 3, "the flip thread at every way to submit"),
                 (main.index("uc_boot();") < main.index("neo_boot();"), "the flag is read before neo_boot"),
                 (not re.search(r"CUSA\d", neo), "no title in the header")):
    if not ok:
        print("FAIL:", what)
        rc = 1
OUT.mkdir(parents=True, exist_ok=True)
c = OUT / "t.c"
bc = OUT / "t.bc"
c.write_text(T.replace("@CORE@", core), encoding="utf-8", newline="\n")
r = subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-w", "-I", str(SRC), "-emit-llvm", "-c", str(c), "-o", str(bc)],
                   capture_output=True, text=True)
if r.returncode:
    print(r.stderr[:3000])
    sys.exit(1)
r = subprocess.run([str(LLVM / "lli.exe"), str(bc)], capture_output=True, text=True)
print(r.stdout[-3000:], r.stderr[-1500:])
rc = rc or r.returncode
print("test_neomap:", "PASS" if rc == 0 else "FAIL")
sys.exit(1 if rc else 0)
