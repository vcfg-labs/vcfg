#!/usr/bin/env python3
"""WAITMAP dev census (classic/source/waitmap.h, wired in main.c and two_buffer_test.h, VCFG_DEV_REMOTE builds only).

0. source guards: every line of main.c / two_buffer_test.h that names the census lies inside '#if VCFG_DEV_REMOTE', and so
   does the whole header; the flag file is read before anything is hooked; the hooks never log.
1. the header compiled on the host with stubs: no flag file -> one 'off' line and nothing hooked; with the flag a made-up
   game (two vblank events and a sleep per frame on the flip thread) gives one line with those numbers; the plugin's own
   sleep on the flip thread is counted as its hold and not as a wait of the game.
2. the lever "vblank" (uncap_wait.h) in the same hooks, before a made-up display: a game that waits N refreshes a frame,
   on a queue (also one that carries flips) or with sceVideoOutWaitVblank, runs as fast as its work and one refresh allow;
   a game that counts by the event's counter, waits on a thread that does not flip, or waits an uneven number of times
   runs exactly as without the lever; without the flag nothing is let through.
3. the lever "sleep" in the same hooks: a game that sleeps for the rest of 33.3 ms (sceKernelUsleep, usleep, nanosleep; on
   the flip or the main thread; by the time that has passed or by a deadline) runs as fast as its work; when the lever is
   taken away it is back at 30, without one long stop. Short sleeps in a loop, a sleep that comes now and then, a thread
   that is neither main nor flip: untouched.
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
typedef struct { void *unk01, *unk02; int64_t offset; int32_t unk04; } OrbisKernelVirtualQueryInfo;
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
static uint64_t g_per, g_last;   // a display: the refresh period in us (0 = none) and the last refresh handed out
static void refresh(void);
static int32_t sceKernelWaitEqueue(OrbisKernelEqueue q, OrbisKernelEvent *e, int32_t n, int32_t *out, OrbisKernelUseconds *to)
{
    (void)q; (void)n; (void)to;
    if (g_per) { refresh(); g_next.data = (intptr_t)(g_last << 16); } else g_t += 8000;
    e[0] = g_next; *out = 1; return 0;
}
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
static uintptr_t g_refused;   // the first bytes of this one cannot be moved
static int padhook_prologue_bad(const uint8_t *p, size_t need, size_t *len, size_t *at) { (void)need; *len = 17; *at = 0; return (uintptr_t)p == g_refused ? 3 : 0; }
// game_imports.h and render_scale.h: an image with one import slot, that of g_refused (0: it does not call it)
typedef struct { uintptr_t fn, slot; } GiImp;
static uintptr_t g_slot;
static int rs_image(OrbisKernelModuleInfo *mi) { mi->segmentInfo[0].address = &g_slot; mi->segmentInfo[0].size = 0x1000u; return 1; }
static int vcfg_va_readable(uintptr_t va, size_t n) { (void)va; (void)n; return 1; }
static size_t rs_readable(uintptr_t va, size_t n, int (*f)(uintptr_t, size_t)) { return f(va, n) ? n : 0; }
static uint32_t gi_slots(GiImp *im, uint32_t n, const uint8_t *lo, const uint8_t *hi, int (*f)(uintptr_t, size_t), uint32_t *stubs)
{ (void)lo; (void)hi; (void)f; *stubs = 1; for (uint32_t i = 0; i < n; i++) if (g_slot == im[i].fn) { im[i].slot = (uintptr_t)&g_slot; return 1; } return 0; }
static int gi_prot(const OrbisKernelModuleInfo *mi, uintptr_t at) { (void)mi; (void)at; return 3; }
static int gi_put(uintptr_t at, const void *b, size_t n, int prot) { (void)prot; memcpy((void *)at, b, n); return 1; }
static int vcfg_can_patch_pi14(uint64_t f, const char *n, size_t *z) { (void)f; (void)n; (void)z; return 0; }
static struct { char name[40]; void *hk; } g_hk[32];
static int g_nhk;
static void *vcfg_hook_install(Detour *d, uint64_t fn, void *hk, const char *name)
{ d->StubPtr = (void *)(uintptr_t)fn; snprintf(g_hk[g_nhk].name, 40, "%s", name); g_hk[g_nhk++].hk = hk; return hk; }
static void *hook_of(const char *n) { for (int i = 0; i < g_nhk; i++) if (!strcmp(g_hk[i].name, n)) return g_hk[i].hk; return 0; }
// as on the console: the list at plugin_load holds the game's own modules, not the plugin and no system library
static int sceKernelGetModuleList(OrbisKernelModule *l, size_t n, size_t *a) { (void)n; l[0] = 0; *a = 1; return 0; }
static int sceKernelVirtualQuery(const void *a, int f, OrbisKernelVirtualQueryInfo *q, size_t n);
static int sceKernelGetModuleInfo(OrbisKernelModule m, OrbisKernelModuleInfo *i);
#include "uncap_wait.h"
#include "waitmap.h"
static void refresh(void) { if (g_t / g_per <= g_last) g_t = (g_t / g_per + 1) * g_per; g_last = g_t / g_per; }
int32_t sceVideoOutWaitVblank(int32_t h) { (void)h; if (g_per) g_t = (g_t / g_per + 1) * g_per; else g_t += 16000; return 0; }
int32_t sceVideoOutIsFlipPending(int32_t h) { (void)h; return 0; }
int nanosleep(const struct timespec *a, struct timespec *b) { (void)a; (void)b; return 0; }   // = nanosleep_stub
static int sceKernelGetModuleInfo(OrbisKernelModule m, OrbisKernelModuleInfo *i)
{   // the whole test is the game; the plugin and the system libraries are one byte each: no return address lies in them
    (void)m;
    strcpy(i->name, "eboot.bin");
    i->segmentInfo[0].address = (void *)((uintptr_t)&wm_install - 0x1000000u); i->segmentInfo[0].size = 0x2000000u;
    return 0;
}
static int sceKernelVirtualQuery(const void *a, int f, OrbisKernelVirtualQueryInfo *q, size_t n)
{
    const uintptr_t at[4] = { (uintptr_t)&wm_install, (uintptr_t)sceKernelUsleep, (uintptr_t)sceVideoOutGetVblankStatus, (uintptr_t)sceGnmSubmitDone };
    (void)f; (void)n;
    for (int k = 0; k < 4; k++) if ((uintptr_t)a == at[k]) { q->unk01 = (void *)at[k]; q->unk02 = (void *)(at[k] + 1u); q->unk04 = 5; return 0; }
    // a library in three mappings (a hook has split it), its data behind it, not executable
    static const uintptr_t lib[5] = { 0x10000u, 0x14000u, 0x18000u, 0x20000u, 0x24000u };
    for (int k = 0; k < 4; k++) if ((uintptr_t)a >= lib[k] && (uintptr_t)a < lib[k + 1]) {
        q->unk01 = (void *)lib[k]; q->unk02 = (void *)lib[k + 1]; q->unk04 = k == 1 ? 7 : k == 3 ? 3 : 5; return 0; }
    return -1;
}
// "vblank" of uncap_wait.h: a game with work_us of its own work a frame that keeps itself at every Nth refresh. kind 0 waits
// N times on the queue, 1 = N times with sceVideoOutWaitVblank, 2 = by the counter inside the event, 3 = on a thread that does
// not flip, 4 = N differs from frame to frame, 5 = as 0, with a flip event on the same queue in between.
static void game(int kind, uint32_t n, uint64_t per, uint32_t work_us, int on)
{
    WmEqFn eq = (WmEqFn)hook_of("sceKernelWaitEqueue");
    int32_t (*vb)(int32_t) = (int32_t (*)(int32_t))hook_of("sceVideoOutWaitVblank");
    OrbisKernelEvent ev[4]; int32_t got; uint64_t base = 0, t0 = 0, dt = 0, least = ~0ull, was = 0;
    memset(&g_uc_vbl, 0, sizeof(g_uc_vbl)); g_uc_vbl_let = 0; g_uc_vbl_on = on; g_per = per; g_last = g_t / per;
    for (int f = 0; f < 700; f++) {
        if (f == 400) t0 = g_t;
        g_t += work_us;
        g_next.filter = -13; g_next.ident = 7;
        if (kind == 3) g_tid = 9;
        if (kind == 2) do { eq(1, ev, 4, &got, 0); } while ((uint64_t)ev[0].data >> 16 < base + n);
        else for (uint32_t k = 0; k < (kind == 4 ? n + (uint32_t)(f & 1) : n); k++) {
            memset(ev, 0, sizeof(ev)); got = 0;
            if (kind == 1) { vb(1); continue; }
            if (kind == 5 && k == 0) { uint64_t p = g_per, t = g_t; g_per = 0; g_next.ident = 6; eq(1, ev, 4, &got, 0); g_t = t; g_per = p; g_next.ident = 7; }
            eq(1, ev, 4, &got, 0);
            if (got != 1 || ev[0].filter != -13 || ev[0].ident != 7) printf("BAD EVENT\n");
        }
        base = (uint64_t)ev[0].data >> 16;
        g_tid = 7;
        if (f >= 400) { dt = g_t - was; if (dt < least) least = dt; }
        was = g_t;
        wm_flip();
    }
    printf("GAME %d N %u %u us work %u on %d: %.1f fps, least %u us, let %u strikes %u\n", kind, n, (unsigned)per, work_us, on,
           300e6 / (double)(g_t - t0), (unsigned)least, g_uc_vbl_let, g_uc_vbl.strikes);
}
// "sleep": work_us of work a frame and a limiter by the clock at 33333 us. kind 0 the time since the last frame, 1 a deadline
// that moves by 33333 us a frame, 2 = 0 in a loop of 1 ms sleeps, 3 = 0 on the main thread, 4 = 0 on a third thread, 5 = 0
// with nanosleep, 6 a 20 ms sleep in every fifth frame only. The lever is on for frames 0..499, then taken away.
static void clocked(int kind, uint32_t work_us, int on)
{
    int32_t (*us)(uint32_t) = (int32_t (*)(uint32_t))hook_of("sceKernelUsleep");
    int32_t (*ns)(const struct timespec *, struct timespec *) = (int32_t (*)(const struct timespec *, struct timespec *))hook_of("sceKernelNanosleep");
    uint64_t last = g_t, next = g_t, t0 = 0, t1 = 0, was = g_t, most = 0;
    memset(g_uc_slp, 0, sizeof(g_uc_slp)); g_uc_slp_on = on; g_uc_main = 9;
    for (int f = 0; f < 800; f++) {
        if (f == 200) t0 = g_t;
        if (f == 500) { t1 = g_t; g_uc_slp_on = 0; }
        g_t += work_us;
        g_tid = kind == 3 ? 9 : kind == 4 ? 11 : 7;
        next = kind == 1 ? next + 33333u : last + 33333u;
        if (kind == 6) { if (f % 5 == 0) us(20000); }
        else if (kind == 2) while (g_t < next) us(1000);
        else if (kind == 5 && g_t < next) { struct timespec a = { 0, (long)(next - g_t) * 1000 }; ns(&a, 0); }
        else if (g_t < next) us((uint32_t)(next - g_t));
        last = g_t;
        g_tid = 7;
        if (f > 100 && g_t - was > most) most = g_t - was;
        was = g_t;
        wm_flip();
    }
    printf("CLOCK %d work %u on %d: %.1f fps, after %.1f fps, longest frame %u us, cuts %u\n", kind, work_us, on, 300e6 / (double)(t1 - t0),
           300e6 / (double)(g_t - t1), (unsigned)most, g_uc_slp[0].cuts + g_uc_slp[1].cuts);
}
int main(int argc, char **argv)
{
    if (argc > 1 && !strcmp(argv[1], "slots")) {   // sceKernelUsleep cannot be hooked: the game's import slot, if it has one
        const int has = argv[2][0] == '1';
        g_flag = LOG_DIR "/waitmap";
        g_refused = (uintptr_t)sceKernelUsleep;
        g_slot = has ? g_refused : 1u;
        wm_install();
        printf("SLOTS hooks %d, slot %s\n%s", g_nhk, !has ? "none" : g_slot == (uintptr_t)&wm_usleep_hook ? "ours" : "as it was", strstr(g_out, "WAITMAP: sceKernelUsleep:")); g_out[0] = 0;
        if (!has) return 0;
        wm_tick(g_t);
        for (int f = 0; f < 400; f++) { ((int32_t (*)(uint32_t))g_slot)(14000); g_t += 2583; wm_flip(); }   // 14.1 ms and its work
        wm_tick(g_t);
        printf("%s", g_out);
        return 0;
    }
    if (argc > 2) {
        g_flag = LOG_DIR "/waitmap";
        wm_install();
        for (int on = 0; on < 2; on++) for (int kind = 0; kind < 7; kind++) clocked(kind, 15000, on);
        clocked(0, 40000, 1);
        return 0;
    }
    if (argc > 1) {
        g_flag = LOG_DIR "/waitmap";
        wm_install();
        for (int on = 0; on < 2; on++) for (int kind = 0; kind < 6; kind++) game(kind, 2, 16683, 9000, on);
        for (int on = 0; on < 2; on++) { game(0, 4, 8341, 9000, on); game(0, 4, 8341, 3000, on); game(0, 1, 16683, 9000, on); }
        return 0;
    }
    { uintptr_t lo, hi, at[3] = { 0x10000u, 0x15000u, 0x1FFFFu };
      for (int i = 0; i < 3; i++) { int ok = wm_code(at[i], &lo, &hi); printf("CODE %d %llx..%llx\n", ok, (unsigned long long)lo, (unsigned long long)hi); }
      printf("CODE %d %d\n", wm_code(0x21000u, &lo, &hi), wm_code(0x30000u, &lo, &hi)); }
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
    def run_c(self, *args):
        with tempfile.TemporaryDirectory() as d:
            c, exe = pathlib.Path(d) / "w.c", pathlib.Path(d) / "w.exe"
            c.write_text(HARNESS, encoding="utf-8")
            subprocess.run(host_cc.cmd("-O0", "-Wall", "-Werror", "-Wno-unused-function", "-I", str(SRC), str(c), "-o", str(exe)), check=True)
            return subprocess.run([str(exe), *args], check=True, capture_output=True, text=True, timeout=60).stdout.splitlines()   # a waiting loop that never ends is a failure, not a process that spins for days

    def test_vblank_lever(self):
        out = self.run_c("vblank")
        g = {}
        for l in out:
            m = re.match(r"GAME (\d) N (\d) (\d+) us work (\d+) on (\d): ([\d.]+) fps, least (\d+) us, let (\d+) strikes (\d+)$", l)
            self.assertTrue(m, l)
            v = [float(x) for x in m.groups()]
            g[tuple(int(x) for x in v[:5])] = v[5:]
        self.assertEqual(len(g), 18)
        for k, (fps, least, let, strikes) in g.items():
            kind, n, per, work, on = k
            if not on:
                self.assertEqual((let, strikes), (0, 0), k)          # off: the game keeps its own limit
                self.assertAlmostEqual(fps, 1e6 / (n * per) if kind != 4 else 1e6 / (2.5 * per), delta=0.3, msg=str(k))
            elif kind in (0, 1, 5) and n > 1:                          # on: its own work or one refresh, whichever is longer
                self.assertAlmostEqual(fps, 1e6 / max(work, per), delta=1.0, msg=str(k))
                self.assertGreater(let, 0, k)
                self.assertEqual(strikes, 0, k)
            else:                                                      # not a limiter this lever knows: as without it
                self.assertAlmostEqual(fps, g[(kind, n, per, work, 0)][0], delta=0.3, msg=str(k))
                self.assertEqual((let, strikes) == (0, 0), kind != 2, k)   # nothing let through where no steady N was seen
        self.assertEqual(g[(2, 2, 16683, 9000, 1)][3], 3)              # the counter in the event: let go for good

    def test_sleep_lever(self):
        g = {}
        for l in self.run_c("sleep", "1"):
            m = re.match(r"CLOCK (\d) work (\d+) on (\d): ([\d.]+) fps, after ([\d.]+) fps, longest frame (\d+) us, cuts (\d+)$", l)
            self.assertTrue(m, l)
            v = [float(x) for x in m.groups()]
            g[tuple(int(x) for x in v[:3])] = v[3:]
        self.assertEqual(len(g), 15)
        for (kind, work, on), (fps, after, longest, cuts) in g.items():
            k = (kind, work, on)
            if on and work < 33333 and kind in (0, 1, 3, 5):
                self.assertAlmostEqual(fps, 1e6 / (work + 200), delta=0.6, msg=str(k))
                self.assertGreater(cuts, 300, k)
                self.assertLess(longest, 34000, k)                     # also after the lever is gone, with a deadline far ahead
            else:                                                      # untouched
                self.assertEqual(cuts, 0, k)
                self.assertEqual((fps, longest), (g[(kind, work, 0)][0], g[(kind, work, 0)][2]) if work < 33333 else (fps, longest), k)
            if kind != 1 and work < 33333:
                self.assertAlmostEqual(after, g[(kind, work, 0)][1], delta=0.1, msg=str(k))

    def test_import_slots(self):
        out = self.run_c("slots", "1")
        self.assertEqual(out[:3], ["SLOTS hooks 13, slot ours", "WAITMAP: sceKernelUsleep: at the game's import slot", out[2]])
        self.assertRegex(out[2], r"^WAITMAP: on, 14 of 14 calls hooked")
        self.assertRegex(out[3], r"^WAITMAP flip\+main Render 16\.7 ms x400: wait 14\.1 cpu 0\.0 vcfg 0\.0 rest 2\.6 \| usleep 1\.00/f 14\.1ms ask 14000us \+[0-9a-f]+$")
        out = self.run_c("slots", "0")
        self.assertEqual(out[:2], ["SLOTS hooks 13, slot none", "WAITMAP: sceKernelUsleep: the game's image does not call it"])
        self.assertRegex(out[2], r"^WAITMAP: on, 13 of 14 calls hooked")

    def test_census(self):
        out = self.run_c()
        # a library that a hook has split into three mappings is one piece; data and holes are not code
        self.assertEqual(out[:4], ["CODE 1 10000..20000"] * 3 + ["CODE 0 0"])
        out = out[4:]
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
