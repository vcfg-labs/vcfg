#!/usr/bin/env python3
"""FLIP ONCE (classic/source/flip_once.h, flip_events.h): a game that counts its flips hears of each one once, with generated frames too.

Both headers are compiled unchanged against a small console: a display that shows one flip per refresh, a queue that keeps ONE pending
flip event with the number of flips in it (as the system does), an image with an import slot. The game is the one of the logs, as far
as they show it: a thread that waits for a flip event and goes from the number after the last one to the number of the event.
0. without the switch that thread runs away at the first pair, with one more status poll than flips before it (121 in the logs).
A. no file, "0", no such slot, a slot that cannot be written: nothing is changed, the guard of flip_args.h stays.
B. x2, x3, x4, with refused second flips, late readers and pauses: every number once, in order, none left out, the counts add up.
C. GetFlipStatus: the truth until the first pair; then count, buffer, time and what is pending go by the game's own flips.
D. a wait with a time limit ends by it, a poll never blocks, other events pass in their order.
E. hz_world.h has its function in the slot already: ours calls it, and puts it back.
F. a game that does not count: not one event is touched.
G. the source: the places in main.c and in the status hook.
"""
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
OUT = ROOT / "build" / "tests" / "flip_once"
SRC = ROOT / "classic" / "source"

T = r"""
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdarg.h>
#define LOG_DIR "/d"
#define VM_PROT_ALL 7
typedef uint64_t OrbisKernelEqueue;
typedef uint32_t OrbisKernelUseconds;
typedef struct { uintptr_t ident; short filter; unsigned short flags; unsigned int fflags; intptr_t data; void *udata; } OrbisKernelEvent;
typedef struct { uintptr_t fn, slot; } GiImp;
typedef struct { struct { void *address; uint32_t size; int32_t prot; } segmentInfo[4]; uint32_t segmentCount; } OrbisKernelModuleInfo;
static char g_said[4096];
static void say(const char *f, ...) { va_list a; va_start(a, f); size_t n = strlen(g_said); vsnprintf(g_said + n, sizeof(g_said) - n, f, a); va_end(a); }
#define STAGE(...) (say(__VA_ARGS__), say("\n"))
#define lgd say
#include "flip_args.h"
#include "flip_once.h"
static FlipArgs g_fa;
static FlipOnce g_fo;
static volatile int g_fo_on;
enum { HZW_STATUS, HZW_WAIT, HZW_ADD, HZW_EQ, HZW_IMPS };
static GiImp g_hzw_imp[HZW_IMPS];

/* ---- the console: a refresh every 16683 us shows the next flip; its event joins the one that is pending ---- */
#define VB 16683u
#define Q 0x20c700000012ull
typedef struct { int64_t arg; int idx, ours; } Flip;
static Flip fifo[64];
static unsigned f_in, f_out;
static uint64_t now_us = 1000000u, shown_t, raw_count = 1u;
static int64_t shown_arg = -1;
static int shown_idx = -1, ev_n, blocked, n_waits;
static int64_t ev_arg;
static int other_ev;                                     /* another event of the same queue is waiting too */
static void vblank(void)
{
    now_us += VB - now_us % VB;
    if (f_out == f_in) return;
    const Flip f = fifo[f_out++ % 64u];
    shown_arg = f.arg; shown_idx = f.idx; shown_t = now_us; raw_count++;
    ev_arg = f.arg; if (ev_n < 15) ev_n++;
}
static uint64_t sceKernelGetProcessTime(void) { return now_us; }
static int32_t sceKernelWaitEqueue(OrbisKernelEqueue q, OrbisKernelEvent *ev, int32_t num, int32_t *out, OrbisKernelUseconds *to)
{
    const uint64_t end = to ? now_us + *to : ~0ull;
    n_waits++;
    for (int i = 0; ; i++) {
        int n = 0;
        if (other_ev && n < num) { ev[n] = (OrbisKernelEvent){ .ident = 9, .filter = -11, .data = 77 }; n++; other_ev = 0; }
        if (ev_n && n < num) { ev[n] = (OrbisKernelEvent){ .ident = 6, .filter = -13, .data = (intptr_t)((uint64_t)ev_arg << 16 | (uint64_t)ev_n << 12 | (now_us & 0xFFFu)) }; n++; ev_n = 0; }
        *out = n;
        if (n) return 0;
        if (now_us >= end) return (int32_t)0x8002003C;
        if (i > 1000) { blocked = 1; return -1; }        /* nothing will ever come */
        if (end - now_us < VB - now_us % VB) now_us = end; else vblank();
    }
}
/* ---- the image ---- */
static uint8_t text[512];
static uintptr_t slot;
static int has_slot = 1, writable = 1, writes;
static const char *flag;
static int sceKernelOpen(const char *p, int f, int m) { return strcmp(p, "/d/flip_once") || !flag ? -1 : 3; }
static int flag_fd_text(int fd, char *t, size_t n) { if (fd < 0) return 0; snprintf(t, n, "%s", flag); return 1; }
static int rs_image(OrbisKernelModuleInfo *mi) { mi->segmentInfo[0].address = text; mi->segmentInfo[0].size = sizeof(text); mi->segmentCount = 1; return 1; }
static int vcfg_va_readable(uintptr_t va, size_t len) { return 1; }
static size_t rs_readable(uintptr_t lo, size_t len, int (*r)(uintptr_t, size_t)) { return len; }
static int searches;
static uint32_t gi_slots(GiImp *im, uint32_t n, const uint8_t *lo, const uint8_t *hi, int (*r)(uintptr_t, size_t), uint32_t *stubs)
{
    searches++; *stubs = 400;
    if (has_slot && slot == im->fn) { im->slot = (uintptr_t)&slot; return 1; }
    return 0;
}
static int gi_prot(const OrbisKernelModuleInfo *mi, uintptr_t at) { return 1; }
static int gi_put(uintptr_t at, const void *b, size_t n, int prot) { if (!writable) return 0; writes++; memcpy((void *)at, b, n); return 1; }
#include "flip_events.h"

static int bad;
#define CK(c, ...) do { if (!(c)) { bad++; printf("FAIL line %d: %s ", __LINE__, #c); printf(__VA_ARGS__); printf("\n"); } } while (0)
static void reset(void)
{
    memset(&g_fa, 0, sizeof(g_fa)); memset(&g_fo, 0, sizeof(g_fo)); memset(g_hzw_imp, 0, sizeof(g_hzw_imp));
    g_fo_on = 0; g_fo_next = 0; g_fo_slot = 0; g_fo_given = g_fo_kept = 0; g_said[0] = 0; writes = searches = n_waits = 0;
    f_in = f_out = 0; now_us = 1000000u; raw_count = 1u; shown_arg = -1; shown_idx = -1; ev_n = other_ev = blocked = 0; shown_t = 0;
    slot = (uintptr_t)sceKernelWaitEqueue; has_slot = writable = 1; flag = "1";
}
static int32_t game_wait(OrbisKernelEvent *ev, int32_t num, int32_t *out, OrbisKernelUseconds *to) { return ((FoWait)slot)(Q, ev, num, out, to); }

/* one flip of the game with m generated ones in front; back = the last of them is refused */
static int64_t first_number = FA_FIRST;
static void game_flip(uint32_t f, int m, int refused)
{
    const int64_t arg = first_number + f - 1;
    const int idx = (int)((f - 1u) % 3u);
    fa_note(&g_fa, arg);                                  /* fa_flip */
    if (g_fo_on && fa_on(&g_fa)) fo_sent(&g_fo, arg, idx);
    if (g_fo_on && m) fo_pair(&g_fo, arg);
    for (int i = 0; i < m; i++) fifo[f_in++ % 64u] = (Flip){ arg, 15 - i, 1 };
    if (!refused) fifo[f_in++ % 64u] = (Flip){ arg, idx, 0 };
}
typedef struct { uint64_t count, time, tsc; int64_t arg; int32_t gcq, pend, buf; } St;
static St status(int raw)
{
    St s = { raw_count, shown_t, shown_t * 1600u, shown_arg, (int32_t)(f_in - f_out) > 1 ? 1 : 0, (int32_t)(f_in - f_out), shown_idx };
    if (!raw && g_fo_on && fa_on(&g_fa)) fo_status(&g_fo, s.arg, &s.count, &s.time, &s.tsc, &s.gcq, &s.pend, &s.buf);
    return s;
}
/* the game's thread. Returns the walk's length for this event; over 1000 = it never arrives */
static int64_t heard;
static uint64_t walked, polls, bits;
static uint32_t walk(const OrbisKernelEvent *e)
{
    const int64_t arg = (int64_t)e->data >> 16;
    uint32_t n = 0;
    for (int64_t i = heard + 1; ; i++) { if (++n > 1000u) return n; if (i == arg) break; }
    heard = arg; walked += n; bits += (uint64_t)e->data >> 12 & 15u;
    return n;
}
static uint32_t rnd = 7u;
static uint32_t r_(uint32_t n) { rnd = rnd * 1664525u + 1013904223u; return (rnd >> 8) % n; }

/* a game: 120 flips alone, then mult - 1 generated ones each; late: its thread is late now and then; returns the polls until it hangs, 0 = it lives */
static uint32_t play(int mult, int late, int drops, uint32_t frames)
{
    heard = first_number - 1; walked = polls = bits = 0;
    St was = { 0 };
    for (uint32_t f = 1; f <= frames; f++) {
        const int m = f <= 120u || (f > 300u && f < 340u) ? 0 : mult - 1;                  /* a pause of generation in the middle */
        game_flip(f, m, m && drops && r_(9) == 0u);
        const int skip = late && r_(4) == 0u && f + 1u < frames && f_in - f_out < 12u;
        if (skip) for (uint32_t i = r_(6); i > 0u; i--) vblank();                           /* the events join */
        while (!skip && (f_out != f_in || ev_n)) {                                          /* until the display has caught up */
            OrbisKernelEvent ev[2];
            int32_t n = 0;
            const int32_t r = game_wait(ev, 2, &n, NULL);
            if (r != 0) { CK(blocked && f_out == f_in, "%d", r); blocked = 0; break; }      /* only repeats were left */
            for (int i = 0; i < n; i++) if (walk(&ev[i]) > 1000u) return (uint32_t)polls;
            polls++;
            const St s = status(0), t = status(1);
            if (!g_fo_on) continue;
            if (!g_fo.pair || s.arg < g_fo.pair) CK(!memcmp(&s.count, &t.count, 8) && s.buf == t.buf && s.time == t.time && s.arg == t.arg, "the truth before the first pair");
            CK(s.buf == (int)((s.arg - first_number) % 3), "the buffer of number %lld is %d", (long long)(s.arg - first_number), s.buf);
            CK(s.pend == g_fo.sent - s.arg && s.gcq <= s.pend, "pending %d", s.pend);
            CK(s.count == 2u + (uint64_t)(s.arg - first_number), "count %llu", (unsigned long long)s.count);
            if (was.arg == s.arg && was.count) CK(was.time == s.time && was.tsc == s.tsc, "one time for one number");
            else CK(s.time > was.time && s.arg > was.arg, "and it goes on");
            was = s;
            if (f_out != f_in && r_(3) == 0u) { vblank(); const St u = status(0); CK(u.count >= s.count && u.arg >= s.arg && (u.arg > s.arg || (u.time == s.time && u.tsc == s.tsc)), "never back, one time"); was = u; }
        }
    }
    return 0u;
}
static int32_t hz_said;
static int32_t hz_eq(OrbisKernelEqueue q, OrbisKernelEvent *ev, int32_t num, int32_t *out, OrbisKernelUseconds *to) { hz_said++; return sceKernelWaitEqueue(q, ev, num, out, to); }

int main(void)
{
    /* 0. */
    reset(); flag = 0; fo_boot();
    CK(!g_fo_on && !writes && !searches && !g_said[0], "no file: nothing");
    const uint32_t p0 = play(2, 0, 0, 400u);
    CK(p0 == 121u, "the logs: 121 polls, here %u", p0);
    /* A. */
    reset(); flag = "0"; fo_boot(); CK(!g_fo_on && !writes && !g_said[0], "0");
    reset(); has_slot = 0; fo_boot(); CK(!g_fo_on && !writes && strstr(g_said, "NOT found"), "no slot");
    reset(); writable = 0; fo_boot(); CK(!g_fo_on && slot == (uintptr_t)sceKernelWaitEqueue, "not writable");
    /* B, C */
    for (int mult = 1; mult <= 4; mult++) for (int late = 0; late < 2; late++) for (int drops = 0; drops < 2; drops++) {
        reset(); fo_boot();
        CK(g_fo_on && slot == (uintptr_t)fo_eq_hook && writes == 1, "on");
        const uint32_t p = play(mult, late, drops, 3000u);
        CK(!p, "x%d late %d drops %d: the thread hangs after %u polls", mult, late, drops, p);
        CK(heard == first_number + 2999 && walked == 3000u && bits == 3000u, "x%d late %d drops %d: heard %lld, walked %llu, bits %llu", mult, late, drops,
           (long long)(heard - first_number), (unsigned long long)walked, (unsigned long long)bits);
        CK((g_fo_kept > 0u) == (mult > 1), "kept %u", g_fo_kept);
        fo_unload(); CK(slot == (uintptr_t)sceKernelWaitEqueue && !g_fo_on, "back");
    }
    /* D. */
    reset(); fo_boot(); heard = first_number - 1;
    for (uint32_t f = 1; f <= 30u; f++) { game_flip(f, 0, 0); OrbisKernelEvent ev[2]; int32_t n; game_wait(ev, 2, &n, NULL); }
    game_flip(31u, 1, 0);
    { OrbisKernelEvent ev[2]; int32_t n = 0; OrbisKernelUseconds to = 50000u, none = 0u;
      CK(game_wait(ev, 2, &n, &to) == 0 && n == 1, "the first of the pair");
      uint64_t t = now_us;
      CK(game_wait(ev, 2, &n, &to) == FO_ETIMEDOUT && now_us - t == 50000u && to == 50000u, "the repeat does not end the wait: %llu us", (unsigned long long)(now_us - t));
      game_flip(32u, 1, 0); vblank(); CK(game_wait(ev, 2, &n, &none) == 0 && n == 1, "a poll");
      vblank(); t = now_us; CK(game_wait(ev, 2, &n, &none) == FO_ETIMEDOUT && now_us == t, "a poll with a repeat only");
      game_flip(33u, 1, 0); vblank(); game_wait(ev, 2, &n, &none); vblank(); other_ev = 1;
      CK(game_wait(ev, 2, &n, NULL) == 0 && n == 1 && ev[0].ident == 9u && ev[0].data == 77, "the other event alone");
      game_flip(34u, 0, 0); vblank(); other_ev = 1;
      CK(game_wait(ev, 2, &n, NULL) == 0 && n == 2 && ev[0].ident == 9u && ev[1].ident == 6u, "both"); }
    /* the numbers begin again: the count of the display does not */
    { St a = status(0); g_fo.pair = first_number; OrbisKernelEvent ev[2]; int32_t n;
      for (uint32_t f = 1; f <= 40u; f++) { game_flip(f, 1, 0); CK(game_wait(ev, 2, &n, NULL) == 0 && n == 1 && (int64_t)ev[0].data >> 16 == first_number + f - 1, "again %u", f);
          const St s = status(0); CK(s.count == a.count + f, "count %llu after %llu", (unsigned long long)s.count, (unsigned long long)a.count); } }
    /* E. */
    reset(); slot = (uintptr_t)hz_eq; g_hzw_imp[HZW_EQ].fn = (uintptr_t)sceKernelWaitEqueue; g_hzw_imp[HZW_EQ].slot = (uintptr_t)&slot; hz_said = 0; fo_boot();
    CK(g_fo_on && !searches && g_fo_next == hz_eq && strstr(g_said, "hz_world behind it"), "shared");
    CK(!play(2, 1, 1, 500u) && hz_said > 300, "both work"); fo_unload(); CK(slot == (uintptr_t)hz_eq, "its function is back");
    /* F. */
    for (int k = 0; k < 2; k++) {
        reset(); fo_boot();
        for (uint32_t f = 1; f <= 200u; f++) {
            const int64_t arg = k ? (int64_t)f : 0;
            fa_note(&g_fa, arg); CK(!fa_on(&g_fa), "no count");
            fifo[f_in++ % 64u] = (Flip){ arg, 15, 1 }; fifo[f_in++ % 64u] = (Flip){ arg, 0, 0 };
            for (int i = 0; i < 2; i++) { OrbisKernelEvent ev[2]; int32_t n = 0; CK(game_wait(ev, 2, &n, NULL) == 0 && n == 1 && ((uint64_t)ev[0].data >> 12 & 15u) == 1u, "every event"); }
        }
        CK(!g_fo_kept && !g_fo_given, "untouched");
    }
    /* the line of the io thread */
    reset(); fo_boot(); play(2, 0, 0, 200u); g_said[0] = 0; fo_io_tick(1u); CK(!g_said[0], "not at once"); fo_io_tick(20000001u); CK(strstr(g_said, "repeats kept back"), "%s", g_said);
    printf(bad ? "%d wrong\n" : "all as told\n", bad);
    return bad != 0;
}
"""


def fn(m: str, head: str) -> str:
    at = m.index("\n" + head) + 1
    return m[at:m.index("\n}\n", at) + 3]


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "t.c").write_text(T, encoding="utf-8", newline="\n")
    clang, lli = LLVM / ("clang.exe" if sys.platform == "win32" else "clang"), LLVM / "lli.exe"
    win = sys.platform == "win32" and lli.exists()
    out = OUT / ("t.bc" if win else "t")
    r = subprocess.run([str(clang), *(["--target=x86_64-pc-windows-msvc", "-emit-llvm", "-c"] if win else []), "-O1", "-Wall", "-Werror", "-Wno-unused", "-Wno-deprecated-declarations", "-Wno-format-security",
                        f"-I{SRC}", str(OUT / "t.c"), "-o", str(out)], capture_output=True, text=True)
    assert r.returncode == 0, "\n".join(l for l in r.stderr.splitlines() if "error" in l)
    r = subprocess.run([str(lli), "--dlopen=msvcrt.dll", str(out)] if win else [str(out)], capture_output=True, text=True)
    print(r.stdout[-3000:].strip())
    bad = r.returncode
    # G.
    m = (SRC / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
    tb = (SRC / "two_buffer_test.h").read_text(encoding="utf-8")
    hook = tb[tb.index("int32_t sceVideoOutGetFlipStatus_hook("):]
    hook = hook[:hook.index("\n}\n")]
    assert hook.index("if (vq_active())") < hook.index("on_our_buf) {\n") < hook.index("if (g_fo_on && fa_on(&g_fa)) fo_status(") < hook.index("&g_tb_last_vp, s->flipPendingNum"), "the last word, and what the log counts"
    assert "read_flip_status" not in hook and "fo_status" not in tb[:tb.index("int32_t sceVideoOutGetFlipStatus_hook(")], "our own reads get the truth"
    assert re.search(r"hzw_boot\(\);.*\n    fo_boot\(\);.*\n    sh_boot\(\);.*\n    neo_boot\(\);", m) and re.search(r"fo_unload\(\);.*\n    hzw_unload\(\);", m)
    assert "return fa_on(&g_fa) && !g_fo_on;" in m
    for f, a in (("static int32_t flip_inner_ex(", "flipArg"), ("int32_t sceVideoOutSubmitFlip_hook(", "arg")):
        h = fn(m, f)
        note, pair = h.index("fa_flip(" + a), h.index(f"if (g_fo_on && can_fg8 && want_fg) fo_pair(&g_fo, {a});")
        assert h.index("queue_drain(") < pair < h.index("canvas_build_multi("), "known before the pair is sent"
        assert note < min(x.start() for x in re.finditer(r"= (gnm_submit_and_flip_raw|vo_submit_flip_raw)\(", h) if x.start() > h.index("tick(") - 4000 and "owed" not in h[max(0, x.start() - 400):x.start()]), "the number is known before its flip goes out"
    ff = fn(m, "static void fa_flip(int64_t arg, uint32_t index, uint32_t flips)")
    assert ff.index("fa_note(") < ff.index("fo_sent(") < ff.index("return;") < ff.index("g_late60_done")
    print("test_flip_once:", "PASS" if not bad else "FAIL")
    return bad


if __name__ == "__main__":
    sys.exit(main())
