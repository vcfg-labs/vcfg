#!/usr/bin/env python3
"""HZ WORLD (classic/source/hz_world.h): a game that counts refreshes sees 60 a second while VCFG runs the output at 100 / 120 Hz.

The whole header is compiled unchanged, core and hooks, against a small console: a display with a clock of its own (refreshes at the
rate of the output, a counter per handle, a queue that keeps ONE pending vblank event with the number of its refreshes, as the system
does), and an image whose import slots hzw_boot has to find through a stand-in of gi_slots. The game calls through its slots.
A. no flag file, or "0": not one slot is written, the ticks do nothing.
B. 60 Hz: every answer is the display's own, to the refresh.
C. 60 -> 120 -> 60 -> 100 -> 60 while the game runs: in every phase the count, the events and the waits go at 60 a second, the count
   never goes back and never jumps, the time stamps are those of the refresh that was counted (100 Hz has none at 16.7 ms: 20, 20, 10).
D. the event that comes late: the number in it is that of the game's refreshes, so "wait again when it is odd" (a real title) works;
   and never more than the system's own number and one, when somebody else has emptied the queue.
E. a wait with a time limit ends by it, a poll never blocks; other events pass, together with a vblank event and alone, in their order.
F. the output is at 120 Hz when the game's handle appears (start in the middle); a new handle begins with the count seen on it.
G. a rate the player did not ask for (the game's own 120 Hz): the truth.
H. a counter that stands still, or cannot be read, never makes a wait endless.
I. both flip paths: the header knows nothing of flips, and a flip event in the same queue is never touched.
J. the source: the places in main.c; the game's answers are changed only through the slots.
"""
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
OUT = ROOT / "build" / "tests" / "hz_world"
SRC = ROOT / "classic" / "source"
hzw = (SRC / "hz_world.h").read_text(encoding="utf-8")
main = (SRC / "main.c").read_text(encoding="utf-8")

T = r"""
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#include <stdarg.h>
#define LOG_DIR "/d"
typedef uint64_t OrbisKernelEqueue;
typedef uint32_t OrbisKernelUseconds;
typedef struct { uintptr_t ident; short filter; unsigned short flags; unsigned int fflags; intptr_t data; void *udata; } OrbisKernelEvent;
typedef struct { uint64_t count, processTime, tsc, reserved; uint8_t flags, pad[7]; } VoVblankStatus;
typedef struct { uint32_t width, height, paneWidth, paneHeight; uint64_t refreshRate; float screenSize; uint16_t flags, r0; uint32_t r1[3]; } VoResStatus;
typedef struct { uintptr_t fn, slot; } GiImp;
typedef struct { struct { void *address; uint32_t size; int32_t prot; } segmentInfo[4]; uint32_t segmentCount; } OrbisKernelModuleInfo;
static uint64_t g_freq = 1000000ull;   /* a tick is a microsecond here */
static volatile int g_out_hz = 60;
static int32_t g_handle = -1;
static struct { int target_hz; } g_cfg = { 60 };
static char g_said[4096];
static void say(const char *f, ...) { va_list a; va_start(a, f); size_t n = strlen(g_said); vsnprintf(g_said + n, sizeof(g_said) - n, f, a); va_end(a); }
#define STAGE(...) (say(__VA_ARGS__), say("\n"))
#define lg say
#define lgd say

/* ---- the console ---- */
static uint64_t now_us = 1000000, edge_us = 1000000;   /* the time; the last refresh */
static uint64_t raw_n[4];                              /* the display's count, by handle */
static int real_hz = 60, dead_count, blind;            /* dead_count: the counter stands still; blind: it cannot be read */
static struct { int on, handle; uint32_t pend; int flip; } eqs[4];
static uint32_t per(void) { return real_hz == 120 ? 8342u : real_hz == 100 ? 10000u : 16683u; }
static void step_to(uint64_t t)
{
    while (edge_us + per() <= t) {
        edge_us += per();
        for (int h = 0; h < 4; h++) raw_n[h] += !dead_count;
        for (int q = 0; q < 4; q++) if (eqs[q].on) eqs[q].pend++;
    }
    now_us = t;
}
static uint64_t sceKernelGetProcessTime(void) { return now_us; }
static int32_t sceVideoOutGetVblankStatus(int32_t h, VoVblankStatus *s)
{
    if (blind) return -1;
    s->count = raw_n[h]; s->processTime = edge_us; s->tsc = edge_us + 7;
    return 0;
}
int32_t sceVideoOutWaitVblank(int32_t h) { (void)h; step_to(edge_us + per()); return 0; }
static int32_t sceVideoOutAddVblankEvent(OrbisKernelEqueue q, int32_t h, void *u) { (void)u; eqs[q & 3].on = 1; eqs[q & 3].handle = h; return 0; }
static int32_t sceVideoOutGetResolutionStatus(int32_t h, VoResStatus *s) { (void)h; s->refreshRate = real_hz == 120 ? 13 : real_hz == 100 ? 12 : 3; return 0; }
static int32_t sceKernelWaitEqueue(OrbisKernelEqueue q, OrbisKernelEvent *ev, int32_t num, int32_t *out, OrbisKernelUseconds *to)
{
    const uint64_t end = to ? now_us + *to : ~0ull;
    q &= 3; *out = 0;
    for (int guard = 0;; guard++) {
        if (eqs[q].flip && *out < num) { ev[*out] = (OrbisKernelEvent){ 6, -13, 0, 0, (intptr_t)(77 << 16 | 1 << 12), 0 }; ++*out; eqs[q].flip--; }
        if (eqs[q].pend && *out < num) { ev[*out] = (OrbisKernelEvent){ 7, -13, 0, 0, (intptr_t)((eqs[q].pend > 15 ? 15 : eqs[q].pend) << 12 | 5), 0 }; ++*out; eqs[q].pend = 0; }
        if (*out) return 0;
        if (edge_us + per() > end || !eqs[q].on || guard > 1000) { step_to(to ? end : now_us); return (int32_t)0x8002003C; }
        step_to(edge_us + per());
    }
}
/* ---- what the header takes from main.c ---- */
static int flag_have; static const char *flag_text = "1";
static int sceKernelOpen(const char *p, int a, int b) { (void)a; (void)b; return flag_have && !strcmp(p, "/d/hz_world") ? 3 : -1; }
static int flag_fd_text(int fd, char *t, size_t cap) { if (fd < 0) return 0; snprintf(t, cap, "%s", flag_text); return 1; }
static uint8_t image[4096];
static int rs_image(OrbisKernelModuleInfo *m) { memset(m, 0, sizeof(*m)); m->segmentInfo[0].address = image; m->segmentInfo[0].size = sizeof(image); m->segmentCount = 1; return 1; }
static int vcfg_va_readable(uintptr_t a, size_t n) { (void)a; (void)n; return 1; }
static size_t rs_readable(uintptr_t a, size_t n, int (*f)(uintptr_t, size_t)) { (void)a; (void)f; return n; }
static uintptr_t slot[8]; static int slots = 5, puts_n;
static uint32_t gi_slots(GiImp *im, uint32_t n, const uint8_t *lo, const uint8_t *hi, int (*rd)(uintptr_t, size_t), uint32_t *stubs)
{ uint32_t f = 0; (void)lo; (void)hi; (void)rd; *stubs = (uint32_t)slots;
  for (uint32_t i = 0; i < n; i++) for (int k = 0; k < 8; k++) if (slot[k] && slot[k] == im[i].fn) { im[i].slot = (uintptr_t)&slot[k]; f++; } return f; }
static int gi_prot(const OrbisKernelModuleInfo *m, uintptr_t a) { (void)m; (void)a; return 3; }
static int gi_put(uintptr_t at, const void *b, size_t n, int prot) { (void)prot; memcpy((void *)at, b, n); puts_n++; return 1; }
@HZW@
/* ---- the game: only through its slots ---- */
#define G_STATUS ((int32_t (*)(int32_t, VoVblankStatus *))slot[0])
#define G_WAITV ((int32_t (*)(int32_t))slot[1])
#define G_ADD ((int32_t (*)(OrbisKernelEqueue, int32_t, void *))slot[2])
#define G_EQ ((int32_t (*)(OrbisKernelEqueue, OrbisKernelEvent *, int32_t, int32_t *, OrbisKernelUseconds *))slot[3])
#define G_RES ((int32_t (*)(int32_t, VoResStatus *))slot[4])
static int bad;
static void ck(int ok, const char *what, long long a, long long b) { if (!ok) { printf("FAIL %s: %lld, wanted %lld\n", what, a, b); bad = 1; } }
#define CK(ok, what) ck(ok, what, 0, 0)
static void fill(void)
{ slot[0] = (uintptr_t)sceVideoOutGetVblankStatus; slot[1] = (uintptr_t)sceVideoOutWaitVblank; slot[2] = (uintptr_t)sceVideoOutAddVblankEvent;
  slot[3] = (uintptr_t)sceKernelWaitEqueue; slot[4] = (uintptr_t)sceVideoOutGetResolutionStatus; }
static void output(int hz, int asked) { real_hz = hz; edge_us = now_us; g_cfg.target_hz = asked; g_out_hz = hz; hzw_io_tick(now_us); }
static uint64_t cnt(void) { VoVblankStatus s; memset(&s, 0, sizeof(s)); G_STATUS(g_handle, &s); return s.count; }
static int near(long long a, long long b, long long by) { return a - b <= by && b - a <= by; }
/* 5 seconds of a rate: polls every 700 us, then a game loop on the events, then one on WaitVblank. All three have to run at 60. */
static void phase(const char *name, int hz)
{
    char w[96];
    uint64_t c0 = cnt(), last = c0, t0 = now_us, stamp = 0;
    uint32_t big = 0, moved = 0, wrong = 0;
    while (now_us < t0 + 5000000) {
        VoVblankStatus s; memset(&s, 0, sizeof(s));
        step_to(now_us + 700); G_STATUS(g_handle, &s);
        if (s.count < last) wrong++;
        if (s.count > last + 1) big++;
        if (s.count != last) { const long long d = (long long)(s.processTime - stamp); if (stamp && moved > 2 && !(hz == 100 ? d == 10000 || d == 20000 : near(d, 16683, 40))) wrong++; stamp = s.processTime; moved++; }
        else if (moved > 2 && s.processTime != stamp) wrong++;      /* the same refresh has the same time */
        if (s.tsc != s.processTime + 7) wrong++;
        last = s.count;
    }
    snprintf(w, sizeof(w), "%s: refreshes in 5 s", name); ck(near((long long)(last - c0), 300, 2), w, (long long)(last - c0), 300);
    snprintf(w, sizeof(w), "%s: back, or a wrong time", name); ck(!wrong, w, wrong, 0);
    snprintf(w, sizeof(w), "%s: jumps", name); ck(!big, w, big, 0);
    OrbisKernelEvent ev[4]; int32_t n; uint32_t got = 0, sum = 0;
    eqs[1].pend = 0; c0 = cnt(); t0 = now_us;
    while (now_us < t0 + 5000000) { if (G_EQ(1, ev, 4, &n, 0) != 0 || n != 1) { CK(0, "an event wait failed"); break; } got++; sum += (uint32_t)(ev[0].data >> 12 & 15); CK((ev[0].data & 0xFFF) == 5, "the other bits of an event"); }
    snprintf(w, sizeof(w), "%s: events in 5 s", name); ck(near(got, 300, 2), w, got, 300);
    snprintf(w, sizeof(w), "%s: their numbers against the count", name); ck(near(sum, (long long)(cnt() - c0), 2), w, sum, (long long)(cnt() - c0));
    for (got = 0, t0 = now_us; now_us < t0 + 5000000; got++) { uint64_t b = cnt(); G_WAITV(g_handle); ck(cnt() == b + 1, "one wait, one refresh", (long long)(cnt() - b), 1); }
    snprintf(w, sizeof(w), "%s: waits in 5 s", name); ck(near(got, 300, 2), w, got, 300);
    VoResStatus r; G_RES(g_handle, &r); snprintf(w, sizeof(w), "%s: the rate it is told", name); ck(r.refreshRate == 3, w, (long long)r.refreshRate, 3);
}
int main(void)
{
    uint64_t a, b;
    OrbisKernelEvent ev[4]; int32_t n; OrbisKernelUseconds to;
    /* A */
    fill(); hzw_boot(); g_out_hz = 120; g_handle = 0; hzw_io_tick(now_us); CK(!puts_n && !g_hzw_on && slot[0] == (uintptr_t)sceVideoOutGetVblankStatus && !g_said[0], "no flag: nothing happens");
    flag_have = 1; flag_text = "0"; hzw_boot(); CK(!puts_n && !g_said[0], "flag 0: nothing happens");
    g_out_hz = 60; g_handle = -1; flag_text = "1";
    slot[2] = 0; hzw_boot(); CK(g_hzw_on == 3 && slot[3] == (uintptr_t)sceKernelWaitEqueue, "no vblank event in the image: its waits on queues stay the system's");
    hzw_unload(); CK(!g_hzw_on && slot[0] == (uintptr_t)sceVideoOutGetVblankStatus && slot[4] == (uintptr_t)sceVideoOutGetResolutionStatus, "unload: the slots as they were");
    memset(g_hzw_imp, 0, sizeof(g_hzw_imp)); fill(); hzw_boot(); CK(g_hzw_on == 5, "all five");
    /* B: before the handle is known and after it, at 60 Hz */
    raw_n[0] = 1234; G_ADD(1, 0, 0);
    for (int i = 0; i < 400; i++) { if (i == 200) { g_handle = 0; hzw_io_tick(now_us); } step_to(now_us + 5000); ck(cnt() == raw_n[0] || g_handle < 0, "60 Hz: the display's own count", (long long)cnt(), (long long)raw_n[0]); }
    phase("60 at first", 60); CK(cnt() == raw_n[0], "60 Hz: still the display's own count");
    /* C */
    a = cnt(); output(120, 120); b = cnt(); ck(b == a || b == a + 1, "60 -> 120: goes on", (long long)(b - a), 0); phase("120", 120);
    a = cnt(); output(60, 60); b = cnt(); ck(b == a || b == a + 1, "120 -> 60: goes on", (long long)(b - a), 0); phase("60 again", 60);
    a = cnt(); output(100, 100); b = cnt(); ck(b == a || b == a + 1, "60 -> 100: goes on", (long long)(b - a), 0); phase("100", 100);
    a = cnt(); output(120, 120); b = cnt(); ck(b == a || b == a + 1, "100 -> 120: goes on", (long long)(b - a), 0); phase("120 the second time", 120);
    /* the row in the menu says 60 before it is applied: the world stays */
    g_cfg.target_hz = 60; hzw_io_tick(now_us); phase("120, the menu already at 60", 120); g_cfg.target_hz = 120;
    /* D: the game is late by 3 of its refreshes (6 of the display): one event, the number 3 or 4, never 6 */
    G_EQ(1, ev, 4, &n, 0); a = cnt(); step_to(now_us + 3 * 16684); G_EQ(1, ev, 4, &n, 0);
    ck((uint64_t)(ev[0].data >> 12 & 15) == cnt() - a, "a late event has the number of the game's refreshes", ev[0].data >> 12 & 15, (long long)(cnt() - a));
    { uint32_t frames = 0; uint64_t t0 = now_us; /* "count % 2 == 1: wait once more" makes 30 a second at 60 Hz, and has to here */
      while (now_us < t0 + 5000000) { G_EQ(1, ev, 1, &n, 0); if ((ev[0].data >> 12 & 15) % 2 == 1) G_EQ(1, ev, 1, &n, 0); frames++; }
      ck(near(frames, 150, 2), "wait again when it is odd: frames in 5 s", frames, 150); }
    /* E */
    for (int i = 0; i < 40; i++) { step_to(now_us + 3100); a = now_us; to = 0; int32_t r = G_EQ(1, ev, 4, &n, &to); CK(now_us == a, "a poll does not wait"); CK((r == 0) == (n > 0), "a poll with nothing for the game says so"); }
    for (int i = 0; i < 40; i++) { step_to(now_us + 1700); a = now_us; to = 5000; int32_t r = G_EQ(1, ev, 4, &n, &to); CK(now_us <= a + 5000 + per(), "a time limit holds"); if (r) CK(now_us >= a + 5000, "not before its time"); }
    eqs[1].pend = 0; { uint32_t fl = 0, vb = 0; uint64_t t0 = now_us;   /* E, I: flips of a game with generated frames in the same queue */
      while (now_us < t0 + 5000000) { eqs[1].flip++; G_EQ(1, ev, 4, &n, 0); int seen = 0;
        for (int i = 0; i < n; i++) { if (ev[i].ident == 6) { fl++; CK(ev[i].data == (77 << 16 | 1 << 12), "a flip event is not touched"); CK(!seen, "the order of the events"); } else { vb++; seen = 1; } }
        if (!seen) step_to(edge_us + per()); }
      CK(fl > 300 && near(vb, 300, 4), "flips and refreshes on one queue"); CK(!eqs[1].flip, "no flip event is lost"); }
    /* a queue nobody has noted, and a second output on a noted one */
    eqs[2].on = 1; eqs[2].pend = 0; { uint32_t k = 0; uint64_t t0 = now_us; while (now_us < t0 + 1000000) { G_EQ(2, ev, 4, &n, 0); k++; } CK(k > 115, "a queue without a vblank event of the game is left alone"); }
    G_ADD(3, 0, 0); G_ADD(3, 2, 0); eqs[3].pend = 0; { uint32_t k = 0; uint64_t t0 = now_us; while (now_us < t0 + 1000000) { G_EQ(3, ev, 4, &n, 0); k++; } CK(k > 115, "two outputs on one queue: all events pass"); }
    /* F: a new handle while the output is at 120 */
    raw_n[2] = 9; g_handle = 2; b = cnt(); CK(b == 9, "a new handle, before it is known: the display's own"); hzw_io_tick(now_us); a = cnt();
    ck(a == 9 || a == 10, "a new handle: from the count seen on it", (long long)a, 9);
    for (int i = 0; i < 2000; i++) { step_to(now_us + 1000); if (cnt() < a) CK(0, "a new handle: back"); a = cnt(); }
    ck(near((long long)a, 9 + 120, 3), "a new handle at 120: 60 a second", (long long)a, 129);
    g_handle = 0; hzw_io_tick(now_us); output(60, 60);
    /* G */
    output(120, 60); a = cnt(); step_to(now_us + 1000000); ck(near((long long)(cnt() - a), 120, 2), "120 Hz of somebody else: the truth", (long long)(cnt() - a), 120);
    { VoResStatus r; G_RES(0, &r); CK(r.refreshRate == 13, "and the rate"); } output(60, 60);
    /* H */
    output(120, 120); dead_count = 1; a = now_us; G_WAITV(0); CK(now_us - a < 60000, "a counter that stands still: the wait ends"); a = now_us; G_EQ(1, ev, 4, &n, 0); CK(n == 1 && now_us - a < 60000, "and the event comes");
    dead_count = 0; blind = 1; a = now_us; CK(G_WAITV(0) == 0 && now_us - a < 9000, "a counter that cannot be read: the wait is the system's"); eqs[1].pend = 0; a = now_us; G_EQ(1, ev, 4, &n, 0); CK(n == 1 && now_us - a < 9000, "and the event as well"); blind = 0;
    CK(strstr(g_said, "HZWORLD: output 120 Hz by us on handle 0: the game sees 1 of 2 refreshes") != 0, "the log says what it did");
    printf(bad ? "FAILED\n" : "ok\n");
    return bad;
}
"""
fail = False
core = hzw[hzw.index("/* hzw core"):hzw.index("/* end hzw core */")]
tick = main.index("        hz_io_tick(sceKernelGetProcessTime());\n        hzw_io_tick(")
for what, ok in (
        ("the header knows no flip: neither of the two paths, nor their counters", not re.search(r"SubmitFlip|SubmitAndFlip|g_flips|GetFlipStatus\(|flipPending", hzw)),
        ("nothing is detoured", not re.search(r"HOOK32|HOOK_INIT|Detour", hzw)),
        ("the slots are written in one place", hzw.count("gi_put(") == 1),
        ("no title in the header", not re.search(r"CUSA\d", hzw)),
        ("the core calls nothing of the system", "sceKernel" not in core and "sceVideoOut" not in core),
        ("the new rate is seen right behind hz_io_tick", tick > 0),
        ("the slots before the game runs", main.index("    uc_boot();   //") < main.index("    hzw_boot();  //") < main.index("    neo_boot();  //")),
        ("the slots back at the end", main.count("    hzw_unload();") == 1)):
    if not ok:
        print("FAIL:", what)
        fail = True
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "t.c").write_text(T.replace("@HZW@", hzw.replace("#pragma once", "")), encoding="utf-8", newline="\n")
r = subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-Wall", "-Wno-unused-function", "-emit-llvm", "-c", str(OUT / "t.c"), "-o", str(OUT / "t.bc")],
                   capture_output=True, text=True, timeout=120)
print(r.stderr[:3000], end="")
if r.returncode:
    sys.exit(1)
r = subprocess.run([str(LLVM / "lli.exe"), str(OUT / "t.bc")], capture_output=True, text=True, timeout=120)
print(r.stdout[-3000:], r.stderr[-1500:], end="")
fail = fail or r.returncode != 0
print("test_hz_world:", "FAIL" if fail else "PASS")
sys.exit(1 if fail else 0)
