#!/usr/bin/env python3
"""NEOMAP (feat120 CAP2): the places of the game that ask "is this a Pro?" (classic/source/game_imports.h, neomap.h).

Both headers are compiled whole, behind the core of render_scale.h, with a made-up console around them. The made-up game is
real x86 code in executable memory, so what a changed place does is seen by running it:
A. gi_rel finds what a plain loop over all bytes finds: random code, both widths, planted at every offset, at the first and
   the last bytes of the code, with nothing readable behind it.
B. the map: calls, a call through the slot, a jump at a function's end, taken addresses, callers of functions that hand
   the answer on (as it is, turned round); not the calls of other imports, not a function that does more with the answer.
   The numbers do not depend on what ran before.
C. running: without a flag nothing is changed; the census counts the game's calls per place and changes no answer; "neo <k>"
   turns the answer at place k and nowhere else; a number too high, a taken address, a real Pro: nothing is changed.
D. an import that is not there at the start: nothing is written, the census finds it later.
E. the flag's text; the hook points in main.c.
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
#define VM_PROT_ALL 7
#define LOG_DIR "/data/bb_probe"
typedef struct { void *address; uint32_t size; int32_t prot; } Seg;
typedef struct { size_t size; char name[256]; Seg segmentInfo[4]; uint32_t segmentCount; } OrbisKernelModuleInfo;
typedef struct { int unused; } Ps4Stat;
static int opened;                                     /* mprotect calls */
static int sceKernelMprotect(const void *a, size_t n, int prot) { opened++; return 0; }
@CORE@
enum { STUBS = 0x100, FUNCS = 0x4000, TLEN = 0x40000, SLOTS = 0x41000, DATA = 0x42000, IEND = 0x44000 };
static uint8_t *img;
static uint64_t clk = 1;
static uint32_t flips;
static int census, truth, has_there = 1;
static volatile int g_is_neo;
static UcCmd g_uc_cmd;
static char out[200000];
static size_t on;
static void lg(const char *f, ...) { va_list a; va_start(a, f); on += (size_t)vsnprintf(out + on, sizeof(out) - on, f, a); va_end(a); }
#define STAGE(...) do { lg(__VA_ARGS__); lg("\n"); } while (0)
static uint64_t sceKernelGetProcessTime(void) { return clk; }
static uint32_t boot_stage_flips(void) { return flips; }
static int vcfg_va_readable(uintptr_t va, size_t n) { return va >= (uintptr_t)img && va + n <= (uintptr_t)img + IEND; }
static int ps4_stat(const char *p, Ps4Stat *s) { return census && !strcmp(p, LOG_DIR "/neomap") ? 0 : -1; }
static int32_t sceKernelIsNeoMode(void) { return truth; }
static int32_t has_neo(void) { return truth; }
static int32_t other(void) { return 77; }
static int32_t sceKernelDlsym(int h, const char *n, void **p) { *p = (void *)has_neo; return has_there && h == 0x2001 && !strcmp(n, "sceKernelHasNeoMode") ? 0 : -1; }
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
    noise(img, IEND);
    memset(img + SLOTS, 0, IEND - SLOTS);
    for (int i = 0; i < 40; i++) {
        q = rel(STUB(i), "ff25", SLOT(i)); q = put(q, "68"); memcpy(img + q, &i, 4); rel(q + 4, "e9", STUBS);
        uintptr_t v = (uintptr_t)(i == 17 ? sceKernelIsNeoMode : i == 23 ? has_neo : other);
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
    q = put(F[F_WRAP], IN); q = rel(q, "e8", STUB(17)); put(q, "85c0" "0f95c0" "0fb6c0" OUT_);
    q = put(F[F_TURN], IN); q = rel(q, "e8", STUB(17)); put(q, "85c0" "0f94c0" "0fb6c0" OUT_);                         /* "is this a base console" */
    q = put(F[F_VIA_WRAP], IN); q = rel(q, "e8", F[F_WRAP]); put(q, "0fb6c0" "83e001" OUT_);
    q = put(F[F_VIA_TURN], IN); q = rel(q, "e8", F[F_TURN]); put(q, "83f001" "0fb6c0" OUT_);
    q = put(F[F_VIA_TAIL], IN); q = rel(q, "e8", F[F_TAIL]); put(q, "0fb6c0" "83e001" OUT_);
    q = put(F[F_OTHER], IN); q = rel(q, "e8", STUB(18)); put(q, OUT_);
    q = put(F[F_HAS], IN); q = rel(q, "e8", STUB(23)); put(q, "83e001" "83c000" OUT_);
    q = put(F[F_LEA], IN); q = rel(q, "488d05", STUB(17)); put(q, "ffd0" "83c000" OUT_);
}
static int run(int f) { return ((int (*)(void))(uintptr_t)(img + F[f]))(); }
static void start(int with_census, const char *flag)
{
    memset(&g_neo, 0, sizeof(g_neo)); memset(g_neo_ask, 0, sizeof(g_neo_ask)); memset(g_neo_imp, 0, sizeof(g_neo_imp)); g_neo_tries = 0;
    census = with_census; uc_parse(flag, &g_uc_cmd); on = 0; out[0] = 0; opened = 0;
    neo_boot();
}
static int place(int f)     /* the number of the place in function f, -1 = none */
{
    for (uint32_t k = 0; k < g_neo.n; k++) if (g_neo.s[k].at - (uintptr_t)(img + F[f]) < 0x20u) return (int)k;
    return -1;
}
static void second(void) { clk += 1000001; neo_io_tick(clk); }
int main(void)
{
    static uint8_t was[IEND];
    static const int asks[] = { F_PLAIN, F_NEG, F_SLOT, F_TAIL, F_WRAP, F_TURN, F_VIA_WRAP, F_VIA_TURN, F_VIA_TAIL, F_HAS, F_LEA };
    img = VirtualAlloc(0, IEND, 0x3000, 0x40);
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
        CHECK(strstr(out, "NEOMAP: 10 has call at 0x") && strstr(out, "(turned) | ") && strstr(out, "85c00f95c00fb6c083c000"), "the lines");
        /* C: the census changes nothing but the two slots, and counts */
        memcpy(was + SLOT(17), img + SLOT(17), 8); memcpy(was + SLOT(23), img + SLOT(23), 8);
        CHECK(!memcmp(was, img, IEND), "the census changed the game");
        flips = 5; on = 0;
        for (truth = 0; truth < 2; truth++) for (int i = 0; i < 11; i++) CHECK(run(asks[i]) == (truth != (asks[i] == F_TURN)), "census, truth %d, function %d: %d", truth, asks[i], run(asks[i]));
        truth = 0; flips = 6; run(F_NEG); second();
        char want[120];
        snprintf(want, sizeof(want), "NEOMAP: asked (is) from 0x%08llx = place %d: 3 times, first at flip 5\n", neo_va((uintptr_t)(img + F[F_NEG] + 13)), place(F_NEG));
        CHECK(strstr(out, want), "no line %s in\n%s", want, out);
        on = 0; out[0] = 0; second(); run(F_NEG); second(); CHECK(!on, "a line although nothing new: %s", out);
        for (int i = 0; i < 26; i++) run(F_NEG);
        second(); CHECK(on && strstr(out, ": 30 times"), "no line at ten times as many: %s", out);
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
            for (size_t i = 0; i < TLEN; i++) changed += was[i] != img[i];
            const NeoSite *s = &g_neo.s[k];
            CHECK(s->kind == NEO_REF ? changed == 0 : changed > 0 && changed <= neo_len(s->kind), "place %u: %u bytes changed", k, (unsigned)changed);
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
        start(0, "neo 11,96,900"); CHECK(!memcmp(was, img, IEND) && strstr(out, "no such place"), "a number too high");
        g_is_neo = 1; start(0, "neo 0,1"); CHECK(!memcmp(was, img, IEND) && strstr(out, "this is a Pro"), "a real Pro"); g_is_neo = 0;
        start(0, "neo 1,3"); CHECK(memcmp(was, img, TLEN) != 0, "two places");
        has_there = 0; game(1); start(1, ""); CHECK(g_neo.n == 10u && place(F_HAS) < 0, "without the second question: %u", g_neo.n); has_there = 1;
        /* D */
        game(0); memcpy(was, img, IEND);
        start(1, "neo 2"); CHECK(!memcmp(was, img, IEND) && strstr(out, "UNCAP neo does nothing"), "not resolved: %s", out);
        second(); CHECK(!memcmp(was, img, IEND) && !g_neo.n, "still not resolved");
        for (int i = 0; i < 40; i++) { uintptr_t v = (uintptr_t)(i == 17 ? sceKernelIsNeoMode : i == 23 ? has_neo : other); memcpy(img + SLOT(i), &v, 8); }
        second(); CHECK(g_neo.n == 11u && strstr(out, "found late"), "found later: %u", g_neo.n);
        CHECK(!memcmp(was, img, TLEN), "a late find changed the code");
        srand((unsigned)(round + 1000));
    }
    /* E */
    UcCmd c;
    uc_parse("neo 3\n", &c); CHECK(c.nneo == 1 && c.neo[0] == 3 && !c.on && !c.slp && !c.vbl, "neo 3");
    uc_parse("neo 3,17,4\r\n", &c); CHECK(c.nneo == 3 && c.neo[1] == 17 && c.neo[2] == 4, "neo 3,17,4");
    uc_parse("neo 1,2,3,4,5,6,7,8,9,10", &c); CHECK(c.nneo == 8, "at most eight");
    static const char *no[] = { "", "neo", "neo\n", "neo x", "neo3", "neo 1000", "ue4", "sleep" };
    for (int i = 0; i < 8; i++) { uc_parse(no[i], &c); CHECK(!c.nneo, "\"%s\" names a place", no[i]); }
end:
    printf("%d failures\n", bad);
    return bad != 0;
}
"""
rc = 0
neo = (SRC / "neomap.h").read_text(encoding="utf-8")
boot = neo[neo.index("static void neo_boot"):neo.index("static void neo_io_tick")]
for ok, what in ((boot.index("if (!g_neo_census && !g_uc_cmd.nneo) return;") < boot.index("rs_image("), "no flag: no scan"),
                 (main.count("neo_boot();") == 1 and main.count("neo_io_tick(") == 2, "one call of each in main.c"),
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
