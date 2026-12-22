#!/usr/bin/env python3
"""WAITMAP dev census (classic/source/waitmap.h, wired in main.c and two_buffer_test.h, VCFG_DEV_REMOTE builds only).

0. source guards: every line of main.c / two_buffer_test.h that names the census lies inside '#if VCFG_DEV_REMOTE', and so
   does the whole header; the flag file is read before anything is hooked; the hooks never log.
1. the header compiled on the host with stubs: no flag file -> one 'off' line and nothing hooked; with the flag a made-up
   game (two vblank events and a sleep per frame on the flip thread) gives one line with those numbers; the plugin's own
   sleep on the flip thread is counted as its hold and not as a wait of the game.
"""
import pathlib
import re
import subprocess
import tempfile
import unittest

import host_cc

SRC = pathlib.Path(__file__).resolve().parents[2] / "classic" / "source"


def text(name):
    return (SRC / name).read_text(encoding="utf-8").replace("\r\n", "\n")


class Source(unittest.TestCase):
    def test_dev_only(self):
        for name in ("main.c", "two_buffer_test.h"):
            stack, seen = [], 0
            for no, line in enumerate(text(name).splitlines(), 1):
                s = line.strip()
                if s.startswith("#if"):
                    stack.append(s == "#if VCFG_DEV_REMOTE")
                elif s.startswith("#el"):
                    stack[-1] = False
                elif s.startswith("#endif"):
                    stack.pop()
                elif re.search(r"\b(g_)?wm_|waitmap", s):
                    seen += 1
                    self.assertTrue(any(stack), f"{name}:{no} outside '#if VCFG_DEV_REMOTE': {s}")
            self.assertGreaterEqual(seen, 4, name)
        code = [l for l in text("waitmap.h").splitlines() if l.strip() and not l.startswith("//")]
        self.assertEqual(code[1], "#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE")
        self.assertEqual(code[-1], "#endif")

    def test_rules(self):
        h = text("waitmap.h")
        inst = h[h.index("static void wm_install(void)"):]
        self.assertLess(inst.index("ps4_stat("), inst.index("wm_hook("))
        hooks = h[h.index("static void wm_add("):h.index("static void wm_where(")]
        self.assertNotIn("lg(", hooks)


HARNESS = r"""
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#define VCFG_DEV_REMOTE 1
#define LOG_DIR "/data/bb_probe"
#define CC_CLK_THREAD 14
typedef uint64_t OrbisKernelEqueue;
typedef struct { uintptr_t ident; short filter; uint16_t flags; uint32_t fflags; intptr_t data; void *udata; } OrbisKernelEvent;
typedef uint32_t OrbisKernelUseconds;
typedef int OrbisKernelModule;
typedef struct { void *address; uint32_t size; int32_t prot; } Seg;
typedef struct { size_t size; char name[256]; Seg segmentInfo[4]; uint32_t segmentCount; } OrbisKernelModuleInfo;
typedef struct { int unused; } Ps4Stat;
typedef struct { void *StubPtr; } Detour;
typedef struct { uint64_t count; } VoVblankStatus;
static char g_out[65536];
static void lg(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static void lg(const char *fmt, ...) { size_t n = strlen(g_out); va_list a; va_start(a, fmt); vsnprintf(g_out + n, sizeof(g_out) - n, fmt, a); va_end(a); }
static const char *g_flag;
static int ps4_stat(const char *p, Ps4Stat *s) { (void)s; return g_flag && strcmp(p, g_flag) == 0 ? 0 : -1; }
static uint64_t g_t = 1000000, g_cpu;   // the clock of the test; the CPU time of its threads
static int g_tid = 7;
static uint64_t sceKernelGetProcessTime(void) { return g_t; }
static void sceKernelClockGettime(void) {}
#define sceKernelClockGettime clock_stub
static int32_t clock_stub(int32_t c, struct timespec *t) { (void)c; t->tv_sec = (time_t)(g_cpu / 1000000); t->tv_nsec = (long)(g_cpu % 1000000 * 1000); return 0; }
static int scePthreadGetthreadid(void) { return g_tid; }
static void *scePthreadSelf(void) { return 0; }
static int scePthreadGetname(void *t, char *n) { (void)t; strcpy(n, g_tid == 7 ? "Render" : "Game"); return 0; }
static OrbisKernelEvent g_next;
static int32_t sceKernelWaitEqueue(OrbisKernelEqueue q, OrbisKernelEvent *e, int32_t n, int32_t *out, OrbisKernelUseconds *to)
{ (void)q; (void)n; (void)to; g_t += 8000; e[0] = g_next; *out = 1; return 0; }
static int32_t sceKernelUsleep(uint32_t us) { g_t += us + 100; return 0; }
#define usleep usleep_stub
#define nanosleep nanosleep_stub
static int usleep_stub(uint32_t us) { g_t += us; return 0; }
static int32_t sceKernelNanosleep(const struct timespec *a, struct timespec *b) { (void)b; g_t += (uint64_t)a->tv_nsec / 1000; return 0; }
static int32_t scePthreadCondWait(void *c, void *m) { (void)c; (void)m; g_t += 3000; return 0; }
static int32_t scePthreadCondTimedwait(void *c, void *m, uint32_t us) { (void)c; (void)m; g_t += us; return (int32_t)0x8002003Cu; }
static int32_t sceKernelWaitSema(void *s, int32_t n, uint32_t *t) { (void)s; (void)n; (void)t; return 0; }
static int32_t sceKernelWaitEventFlag(void *f, uint64_t b, uint32_t m, uint64_t *r, uint32_t *t) { (void)f; (void)b; (void)m; (void)r; (void)t; return 0; }
static int32_t sceGnmSubmitDone(void) { return 0; }
static int32_t sceVideoOutGetVblankStatus(int32_t h, VoVblankStatus *s) { (void)h; s->count = 1; return 0; }
static int32_t sceGnmInsertWaitFlipDone(uint32_t *p, uint32_t n, int32_t h, uint32_t i) { (void)p; (void)n; (void)h; (void)i; return 0; }
static void padhook_hex(uintptr_t fn, char *s, size_t n) { (void)fn; snprintf(s, n, "55"); }
static int padhook_prologue_bad(const uint8_t *p, size_t need, size_t *len, size_t *at) { (void)p; (void)need; *len = 17; *at = 0; return 0; }
static int vcfg_can_patch_pi14(uint64_t f, const char *n, size_t *z) { (void)f; (void)n; (void)z; return 0; }
static struct { char name[40]; void *hk; } g_hk[32];
static int g_nhk;
static void *vcfg_hook_install(Detour *d, uint64_t fn, void *hk, const char *name)
{ d->StubPtr = (void *)(uintptr_t)fn; snprintf(g_hk[g_nhk].name, 40, "%s", name); g_hk[g_nhk++].hk = hk; return hk; }
static void *hook_of(const char *n) { for (int i = 0; i < g_nhk; i++) if (!strcmp(g_hk[i].name, n)) return g_hk[i].hk; return 0; }
static int sceKernelGetModuleList(OrbisKernelModule *l, size_t n, size_t *a) { (void)n; for (int i = 0; i < 5; i++) l[i] = i; *a = 5; return 0; }
static int sceKernelGetModuleInfo(OrbisKernelModule m, OrbisKernelModuleInfo *i);
#include "waitmap.h"
int32_t sceVideoOutWaitVblank(int32_t h) { (void)h; g_t += 16000; return 0; }
int32_t sceVideoOutIsFlipPending(int32_t h) { (void)h; return 0; }
int nanosleep(const struct timespec *a, struct timespec *b) { (void)a; (void)b; return 0; }   // = nanosleep_stub
static int sceKernelGetModuleInfo(OrbisKernelModule m, OrbisKernelModuleInfo *i)
{   // the whole test is the game; the plugin and the system libraries are one byte each: no return address lies in them
    static const char *const name[5] = { "eboot.bin", "vcfg_classic.prx", "libkernel.sprx", "libSceVideoOut.sprx", "libSceGnmDriver.sprx" };
    const uintptr_t at[5] = { (uintptr_t)&wm_install - 0x1000000u, (uintptr_t)&wm_install, (uintptr_t)sceKernelUsleep,
                              (uintptr_t)sceVideoOutGetVblankStatus, (uintptr_t)sceGnmSubmitDone };
    uintptr_t a = at[m];
    strcpy(i->name, name[m]);
    i->segmentInfo[0].address = (void *)a; i->segmentInfo[0].size = m == 0 ? 0x2000000u : 1u;
    return 0;
}
int main(void)
{
    wm_install();
    wm_tick(g_t);
    printf("OFF hooks %d\n%s", g_nhk, g_out); g_out[0] = 0;
    g_flag = LOG_DIR "/waitmap";
    wm_install();
    printf("ON hooks %d\n", g_nhk); g_out[0] = 0;
    WmEqFn eq = (WmEqFn)hook_of("sceKernelWaitEqueue");
    int32_t (*us)(uint32_t) = (int32_t (*)(uint32_t))hook_of("sceKernelUsleep");
    int32_t (*ct)(void *, void *, uint32_t) = (int32_t (*)(void *, void *, uint32_t))hook_of("scePthreadCondTimedwait");
    int32_t (*pv)(int32_t, VoVblankStatus *) = (int32_t (*)(int32_t, VoVblankStatus *))hook_of("sceVideoOutGetVblankStatus");
    wm_tick(g_t);   // opens the window
    uintptr_t lo = g_wm_lo[0], hi = g_wm_hi[0];
    for (int f = 0; f < 200; f++) {
        OrbisKernelEvent ev[4]; int32_t n; VoVblankStatus vs;
        g_next.filter = -13; g_next.ident = 7;
        for (int k = 0; k < 2; k++) eq(1, ev, 4, &n, 0);   // 16.0 ms
        us(900);                                            // 1.0 ms
        for (int k = 0; k < 5; k++) pv(1, &vs);
        g_wm_lo[0] = (uintptr_t)&wm_install - 0x1000000u; g_wm_hi[0] = g_wm_lo[0] + 0x2000000u;
        us(1900);                                           // 2.0 ms, called by the plugin
        g_wm_lo[0] = lo; g_wm_hi[0] = hi;
        g_t += 6000; g_cpu += 6000;                         // the thread computes
        g_tid = 9; ct(0, 0, 0); g_tid = 7;                  // another thread, no display call: no line
        wm_flip();
    }
    wm_tick(g_t);
    printf("%s", g_out);
    return 0;
}
"""


class Host(unittest.TestCase):
    def test_census(self):
        with tempfile.TemporaryDirectory() as d:
            c, exe = pathlib.Path(d) / "w.c", pathlib.Path(d) / "w.exe"
            c.write_text(HARNESS, encoding="utf-8")
            subprocess.run(host_cc.cmd("-O0", "-Wall", "-Werror", "-Wno-unused-function", "-I", str(SRC), str(c), "-o", str(exe)), check=True)
            out = subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout.splitlines()
        self.assertEqual(out[0], "OFF hooks 0")
        self.assertEqual(out[1], "WAITMAP: off (no /data/bb_probe/waitmap)")
        self.assertEqual(out[2], "ON hooks 14")
        lines = out[3:]
        self.assertEqual(len(lines), 1, lines)
        m = re.match(r"WAITMAP flip\+main Render 25\.0 ms x200: wait ([\d.]+) cpu ([\d.]+) vcfg ([\d.]+) rest (-?[\d.]+) \| (.*)", lines[0])
        self.assertTrue(m, lines[0])
        self.assertEqual(m[1], "17.0")
        self.assertAlmostEqual(float(m[2]), 6.0, delta=0.3)
        self.assertEqual(m[3], "2.0")
        self.assertAlmostEqual(float(m[4]), 0.0, delta=0.3)
        parts = m[5].split(" | ")
        self.assertRegex(parts[0], r"^eq-vbl 2\.00/f 16\.0ms \+[0-9a-f]+$")
        self.assertRegex(parts[1], r"^usleep 1\.00/f 1\.0ms ask 900us \+[0-9a-f]+$")
        self.assertRegex(parts[2], r"^poll-vbl 5\.00/f 0\.0ms \+[0-9a-f]+$")


if __name__ == "__main__":
    unittest.main()
