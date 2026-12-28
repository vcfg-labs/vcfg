#!/usr/bin/env python3
"""CRASH FACTS (classic/source/crash_facts.h): what a crash report says of the game's memory, its flips and the text of an assert.

The core is compiled unchanged; the places of the calls are read in the source.
"""
import re
import sys

import test_cvosd as C

M = C.MAIN_C
ROOT = __file__.replace("\\", "/").rsplit("/tools/", 1)[0]
H = open(ROOT + "/classic/source/crash_facts.h", encoding="utf-8").read().replace("\r\n", "\n")
D = open(ROOT + "/classic/source/debug_hooks.h", encoding="utf-8").read().replace("\r\n", "\n")
CORE = H[H.index("/* crash facts core"):H.index("/* end crash facts core */")]

# what may leave the console of a text, and what never may
PUBLIC = r"""
    static const struct { const char *in, *out; } pub[] = {
        { "Assertion failed: x > 0", "Assertion failed: x > 0" },
        { "%s(%d): %s", "%s(%d): %s" },
        { "ratio a / b out of range, error 0x80020023", "ratio a / b out of range, error 0x80020023" },
        { "user %s not found", "user %s not found" },
        { "D:\\work\\engine\\render.cpp(214): index < count", "(path)render.cpp(214): index < count" },
        { "at \"/home/build/x y/src/mem.h\" line 7", "at \"(path)mem.h\" line 7" },
        { "ASSERT ../../src/a.cpp and ../b.cpp:12 failed", "ASSERT (path)b.cpp:12 failed" },
        { "cannot open /user/home/1a2b3c4d/savedata now", "cannot open (path)" },
        { "namespace gfx: a name is missing", "namespace gfx: a name is missing" },
        { "texture name: rock01", "texture name (...)" },
        { "mail ivan@example.org please", "mail (...) please" },
        { "id 1234567890123456 lost", "id (...) lost" },
        { "", "" }, { "/", "/" }, { "a/", "(path)" }, { "\\", "\\" }, { "user", "user" }, { "user ", "user " },
    };
    for (unsigned i = 0; i < sizeof(pub) / sizeof(pub[0]); i++) {
        char o[128];
        cf_public(o, sizeof(o), pub[i].in);
        if (strcmp(o, pub[i].out)) { printf("FAIL public \"%s\" -> \"%s\", wanted \"%s\"\n", pub[i].in, o, pub[i].out); bad = 1; }
    }
    /* a person in every place of a text: no part of the name comes through, whatever the buffer cuts */
    static const char *const holds[] = { "C:\\Users\\%s\\proj\\render.cpp", "C:\\Users\\%s", "/home/%s/src/x.c", "/Users/%s/Library/a b/x.dat", "\\\\server\\%s\\t.h", "user: %s", "user %s", "User='%s'", "UserName = %s", "userName=%s",
        "name: %s", "name \"%s\"", "playerName='%s'", "nickname %s", "Online ID: %s", "onlineId=%s", "PSN %s", "account <%s>", "login as %s", "owner (%s)", "e-mail %s", "Hello player %s" };
    static const char *const before[] = { "", "Assertion failed: ", "error 5, ", "in file a.cpp: ", "at (" }, *const behind[] = { "", " failed", ", line 12", ") x > 0", "\" == 0" };
    static const char *const who_[] = { "Vasilisa", "Vasilisa Zimina", "Vasilisa Q. Zimina", "vasilisa_zimina88", "\xd0\x92\xd0\xb0\xd1\x81\xd1\x8f Zimina" };
    for (unsigned h = 0; h < sizeof(holds) / sizeof(holds[0]); h++) for (unsigned b = 0; b < 5u; b++) for (unsigned e = 0; e < 5u; e++) for (unsigned w = 0; w < 5u; w++) for (size_t cut = 8; cut <= 128u; cut += 5u) {
        char mid[160], in[400], s[128], o[128];
        snprintf(mid, sizeof(mid), holds[h], who_[w]);
        snprintf(in, sizeof(in), "%s%s%s", before[b], mid, behind[e]);
        if (!cf_text(s, cut, in, strlen(in) + 1u)) continue;
        cf_public(o, sizeof(o), s);
        if (strstr(o, "asilisa") || strstr(o, "Zim") || strstr(o, "zim") || strstr(o, "\xd0") || strstr(o, "Vas") || strstr(o, "vas")) { printf("FAIL a name came through: \"%s\" -> \"%s\"\n", s, o); bad = 1; goto named; }
    }
named:
    /* any bytes: it ends, inside its buffer */
    for (uint32_t r = 1, k = 0; k < 200000u; k++) {
        static const char abc[] = "ab /\\:.='\"(@19user name%c";
        char s[40], o[24];
        size_t n = 0;
        for (; n < k % 39u; n++) { r = r * 1103515245u + 12345u; s[n] = abc[(r >> 16) % (sizeof(abc) - 1u)]; }
        s[n] = 0; memset(o, 7, sizeof(o));
        cf_public(o, 20u, s);
        CK(memchr(o, 0, 20u) != NULL && o[20] == 7 && o[23] == 7);
        if (bad) break;
    }

    /* only constants of the module that stopped */
    g_crash_nmods = 2;
    g_crash_mods[0].base0 = 0x400000u; g_crash_mods[0].end0 = 0x800000u; g_crash_mods[1].base0 = 0x900000u; g_crash_mods[1].end0 = 0xA00000u;
    g_prot = 5;     CK(crash_constant(0x700000u, 128u, 0x500000u) && crash_constant(0x800000u - 128u, 128u, 0x500000u));
    CK(!crash_constant(0x800000u - 127u, 128u, 0x500000u) && !crash_constant(0x3FFFFFu, 128u, 0x500000u) && !crash_constant(0x950000u, 128u, 0x500000u));     /* its end, its data, another module */
    CK(!crash_constant(0x700000u, 128u, 0x880000u) && crash_constant(0x950000u, 128u, 0x901000u));                                                          /* code of no module */
    static const int no_[] = { 0, 2, 3, 7, 0x33, 0x21, 0x25, 4 };
    for (unsigned i = 0; i < sizeof(no_) / sizeof(no_[0]); i++) { g_prot = no_[i]; CK(!crash_constant(0x700000u, 128u, 0x500000u)); }                       /* writable for the CPU or the GPU, or not readable */
    g_prot = 0x11;  CK(crash_constant(0x700000u, 128u, 0x500000u));
    g_vq_end = 0x700040u; g_prot = 5; CK(!crash_constant(0x700000u, 128u, 0x500000u));                                                                      /* the mapping ends in the text */
    /* the whole way: a constant is printed without the path, the same text in writable memory not at all */
    {
        static uint8_t img[4096];
        memset(img, 0x90, sizeof(img));
        strcpy((char *)img + 2048, "C:\\Users\\Vasilisa\\mem.cpp(9): free list"); strcpy((char *)img + 3000, "Vasilisa Zimina");
        const uint8_t l1[] = { 0x48, 0x8D, 0x3D }; int32_t d = 2048 - (900 + 7);
        memcpy(img + 900, l1, 3); memcpy(img + 903, &d, 4);
        g_crash_nmods = 1; g_crash_mods[0].base0 = (uintptr_t)img; g_crash_mods[0].end0 = (uintptr_t)img + 2900u; g_vq_end = 0;
        g_prot = 5; g_said[0] = 0; cf_report_text(1, 2, (uintptr_t)img + 960u); CK(strstr(g_said, "\"(path)mem.cpp(9): free list\"") != NULL);
        g_prot = 7; g_said[0] = 0; cf_report_text(1, 2, (uintptr_t)img + 960u); CK(!g_said[0]);
        d = 3000 - (900 + 7); memcpy(img + 903, &d, 4);
        g_prot = 5; g_said[0] = 0; cf_report_text(1, 2, (uintptr_t)img + 960u); CK(!g_said[0]);      /* behind the first segment */
    }
"""

CODE = r"""
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
@CORE@
#include <stdarg.h>
typedef struct { void *unk01, *unk02; int unk04; } OrbisKernelVirtualQueryInfo;
static struct { char name[32]; uintptr_t base0, end0; } g_crash_mods[4];
static int g_crash_nmods, g_prot;
static uintptr_t g_vq_end;
static char g_said[600];
static int sceKernelVirtualQuery(const void *a, int f, OrbisKernelVirtualQueryInfo *q, size_t n) { (void)f; (void)n; q->unk01 = (void *)a; q->unk02 = (void *)(g_vq_end ? g_vq_end : (uintptr_t)a + 0x10000u); q->unk04 = g_prot; return 0; }
static void crash_write_both(int c, int b, const char *f, ...) { va_list v; (void)c; (void)b; va_start(v, f); vsnprintf(g_said, sizeof(g_said), f, v); va_end(v); }
@CONSTANT@
@TEXT@
#define CK(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); bad = 1; } } while (0)
static CfGrowth g;
static void take(int32_t tid, uint64_t n) { int fresh; cf_thread(&g, tid, &fresh)->bytes += n; }
int main(void)
{
    int bad = 0, fresh;
    /* the thread that took most, also when there are more threads than places */
    cf_begin(&g, 120u, 0, 5u, 77u);
    CK(g.flip == 120u && !g.first && g.free0 == 77u);
    take(11, 100u); take(12, 5000u); take(11, 200u);
    CK(cf_most(&g)->tid == 12 && cf_most(&g)->bytes == 5000u);
    cf_thread(&g, 11, &fresh); CK(!fresh);
    cf_thread(&g, 13, &fresh); CK(fresh);
    for (int32_t t = 100; t < 140; t++) take(t, 10u);
    CK(g.thr[CF_THREADS - 1].tid == 0 && g.thr[CF_THREADS - 1].bytes > 0u && cf_most(&g)->tid == 12);
    /* the first generated frame begins the count again, the threads keep their places */
    cf_begin(&g, 121u, 1, 9u, 70u);
    CK(g.flip == 121u && g.first && cf_most(&g)->bytes == 0u);
    take(12, 1u); CK(cf_most(&g)->tid == 12);
    cf_begin(&g, 0u, 0, 0u, 0u); CK(g.flip == 1u);              /* 0 means "not counting" */

    /* lea rdi, [rip + 0x100]; call; lea rsi, [rip - 0x20]; call; ud2 */
    uint8_t c[96];
    uint64_t to[6];
    memset(c, 0x90, sizeof(c));
    const uint64_t ip = 0x1000000u;
    static const uint8_t a[] = { 0x48, 0x8D, 0x3D, 0x00, 0x01, 0x00, 0x00 }, b[] = { 0x48, 0x8D, 0x35, 0xE0, 0xFF, 0xFF, 0xFF }, no[] = { 0x48, 0x8D, 0x05, 0x44, 0x00, 0x00, 0x00 };
    memcpy(c + 40, a, 7); memcpy(c + 60, b, 7); memcpy(c + 80, no, 7);
    CK(cf_leas(c, 96, ip, to, 6) == 2);                          /* rax is no argument */
    CK(to[0] == ip - 96u + 67u - 0x20u && to[1] == ip - 96u + 47u + 0x100u);
    CK(cf_leas(c, 96, ip, to, 1) == 1 && cf_leas(c, 6, ip, to, 6) == 0);
    memcpy(c + 89, a, 7); CK(cf_leas(c, 96, ip, to, 6) == 3 && to[0] == ip + 0x100u);   /* ends right at ip */

    char t[32];
    CK(cf_text(t, sizeof(t), "Assertion failed:\n  x > 0\n", 27u) && !strcmp(t, "Assertion failed:   x > 0"));
    CK(!cf_text(t, sizeof(t), "ab", 3u) && !cf_text(t, sizeof(t), "\x01\x02 text", 8u) && !cf_text(t, sizeof(t), "", 1u) && !cf_text(t, sizeof(t), "\n\n\n\n\n", 6u));
    CK(cf_text(t, sizeof(t), "0123456789012345678901234567890123456789", 41u) && strlen(t) == 31u);
    CK(cf_text(t, sizeof(t), "\xd0\xbf\xd0\xbe\xd0\xbb", 7u));   /* other alphabets pass */
@PUBLIC@
    printf(bad ? "FAILED\n" : "OK\n");
    return bad;
}
"""


def main() -> int:
    print(C.run_c("crash_facts", CODE.replace("@CORE@", CORE).replace("@PUBLIC@", PUBLIC).replace("@CONSTANT@", C.extract_func(D, "static int crash_addr_readable(") + C.extract_func(D, "static int crash_constant(")).replace("@TEXT@", C.extract_func(H, "static __attribute__((noinline)) void cf_report_text("))).strip())
    alloc = C.extract_func(D, "int32_t sceKernelAllocateDirectMemory_hook(")
    assert alloc.count("if (r == 0) CF_GAME_ALLOC(len);") == 1 and D.count("if (r == 0) CF_GAME_FREE(len);") == 1
    crash = C.extract_func(D, "static void crash_sig_handler(int sig, void *info, void *uctx)")
    assert crash.index("API_COUNTS") < crash.index("FG_STATE") < crash.index("CF_REPORT(fd_c, fd_b, us);") < crash.index("CF_REPORT_TEXT(") < crash.index("UCONTEXT QWORDS")
    # crash_write_both has 512 bytes: the four state lines go in two calls
    call = [x for x in re.split(r"crash_write_both\(", crash) if "MEM_STATE" in x or "CFG_STATE" in x]
    assert len(call) == 2, "CFG_STATE was cut in every report"
    assert M.index('#include "crash_facts.h"') < M.index('#include "debug_hooks.h"')
    init = C.extract_func(M, "static void vout_fg_ctx_init(")
    assert "cf_start(from_vout ? g_vo_submit_flips : g_flips, 0);" in init
    assert M.count("if (can_fg8 && want_fg && !g_cf.first) cf_start(") == 2, "both flip paths"
    print("test_crash_facts: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
