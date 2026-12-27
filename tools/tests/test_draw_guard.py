#!/usr/bin/env python3
"""DRAW GUARD (classic/source/draw_guard.c, draw_guard_ps4.h): draws that run past the end of a bound target.

The walker and the console part run on the host with made-up command buffers and a fake kernel. The case that matters: a
1920x1080 colour target with a 1280x720 depth target (CUSA00411 hung the GPU that way) is found and the draw becomes a NOP of
the same length; everything that fits, or that the walk cannot know, is left alone. That no recorded game raises an alarm was
checked outside the repository (the recordings hold game data): DEV_UPS.md, DRAW GUARD.
"""
from __future__ import annotations

import pathlib
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_regress_profile_walk as T  # noqa: E402

SRC = HERE.parents[1] / "classic" / "source"

COMMON = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#define VCFG_DEV_REMOTE 1
#include "draw_guard.c"
static int bad;
#define CHECK(c, ...) do { if (!(c)) { bad++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)
static uint32_t F(float f) { union { float f; uint32_t u; } x = { f }; return x.u; }
typedef struct { uint32_t d[20000]; uint32_t n; } L;
static void one(L *l, uint32_t v) { l->d[l->n++] = v; }
static void pkt(L *l, uint32_t op, uint32_t body) { one(l, 0xC0000000u | ((body - 1u) << 16) | (op << 8)); }
static void ctx(L *l, uint32_t r, uint32_t v) { pkt(l, 0x69, 2); one(l, r); one(l, v); }
static void colour(L *l, uint32_t i, uint32_t base, uint32_t w, uint32_t h, uint32_t slice_px, uint32_t noted)
{
    pkt(l, 0x69, 12); one(l, 0x318 + 15 * i);
    uint32_t v[11] = { base, (w / 8 - 1) | ((w / 8 - 1) << 20), slice_px / 64 - 1, 0, (10u << 2) | 0x8000u, 14, 0, 0, 0, 0, 0 };
    for (int k = 0; k < 11; k++) one(l, v[k]);
    if (noted) { pkt(l, 0x10, 1); one(l, noted); }
    (void)h;
}
static void depth(L *l, uint32_t base, uint32_t w, uint32_t h)
{
    ctx(l, 0x10, 3u); ctx(l, 0x11, 0); ctx(l, 0x14, base); ctx(l, 0x16, (w / 8 - 1) | ((h / 8 - 1) << 11));
}
static void area(L *l, float w, float h)
{
    pkt(l, 0x69, 7); one(l, 0x10F); one(l, F(w / 2)); one(l, F(w / 2)); one(l, F(-h / 2)); one(l, F(h / 2)); one(l, F(1)); one(l, 0);
    pkt(l, 0x69, 3); one(l, 0xC); one(l, 0); one(l, (uint32_t)w | ((uint32_t)h << 16));
}
static void state(L *l) { ctx(l, 0x206, 0x43F); ctx(l, 0x8E, 0xF); ctx(l, 0x8F, 0xF); ctx(l, 0x202, 0xCC0010); ctx(l, 0x200, 0x76); ctx(l, 0x292, 2); }
static void mark(L *l, const char *s) { pkt(l, 0x10, 1 + 4); one(l, 0x68750001u); char b[16] = { 0 }; strncpy(b, s, 15); memcpy(l->d + l->n, b, 16); l->n += 4; }
static uint32_t draw(L *l) { uint32_t at = l->n; pkt(l, 0x2D, 2); one(l, 3); one(l, 2); return at; }
static uint32_t drawx(L *l) { uint32_t at = l->n; pkt(l, 0x27, 5); one(l, 9); one(l, 0x1000); one(l, 0); one(l, 9); one(l, 0); return at; }
static void call(L *l, const uint32_t *p, uint32_t n, int chain)
{
    pkt(l, 0x3F, 3); one(l, (uint32_t)(uintptr_t)p); one(l, (uint32_t)((uint64_t)(uintptr_t)p >> 32)); one(l, n | (chain ? 1u << 20 : 0));
}
"""

PURE = COMMON + r"""
#ifdef _WIN32
__declspec(dllimport) void *__stdcall VirtualAlloc(void *, size_t, unsigned long, unsigned long);
#endif
static int g_wr = 1; static const uint32_t *g_gone;
static const uint32_t *map(uint64_t a, uint32_t n, int *wr, void *u) { (void)n; (void)u; *wr = g_wr; return (const uint32_t *)(uintptr_t)a == g_gone ? NULL : (const uint32_t *)(uintptr_t)a; }
static dg_t g; static L a, b, c, o;
static void fresh(int act) { a.n = b.n = c.n = 0; g.map = map; g.act = act; g_wr = 1; g_gone = NULL; dg_init(&g); }
static void go(L *l) { o = *l; dg_walk(&g, (uint64_t)(uintptr_t)l->d, l->n); }
static void full(L *l) { state(l); colour(l, 0, 0x5000000, 1920, 1088, 1920 * 1088, 1080u << 16 | 1920); depth(l, 0x6000000, 1920, 1088); area(l, 1920, 1080); }
int main(void)
{
    // fits: nothing said, nothing changed
    fresh(1); full(&a); draw(&a); drawx(&a); go(&a);
    CHECK(g.judged == 2 && !g.over && !g.n_ev && !memcmp(o.d, a.d, sizeof(a.d)), "fits: judged %u over %u", g.judged, g.over);
    // the hang: depth 1280x720 under a 1920x1080 colour target. Both draw forms become a NOP of the same length, one record
    fresh(1); full(&a); depth(&a, 0x6000000, 1280, 720); mark(&a, "BasePass"); uint32_t d1 = draw(&a), d2 = drawx(&a); area(&a, 1280, 720); uint32_t d3 = draw(&a); go(&a);
    CHECK(g.over == 2 && g.cut == 2 && g.n_ev == 1 && g.ev[0].hits == 2, "over %u cut %u ev %u", g.over, g.cut, g.n_ev);
    CHECK(a.d[d1] == 0xC0011000u && a.d[d2] == 0xC0041000u && a.d[d3] == o.d[d3], "%08x %08x %08x", a.d[d1], a.d[d2], a.d[d3]);
    a.d[d1] = o.d[d1]; a.d[d2] = o.d[d2]; CHECK(!memcmp(o.d, a.d, sizeof(a.d)), "only the two headers change");
    { const dg_ev_t *e = &g.ev[0]; CHECK(e->slot == 8 && e->base == 0x600000000ull && e->w == 1920 && e->h == 1080 && e->pitch == 1280 && e->rows == 720 && e->other_w == 1920 &&
        e->other_h == 1088 && e->draw == 1 && e->cut == 1 && !strcmp(e->mark, "BasePass") && e->head == (uint64_t)(uintptr_t)(a.d + d1),
        "record: slot %u base %llx %ux%u in %ux%u draw %u cut %d '%s'", e->slot, (unsigned long long)e->base, e->w, e->h, e->pitch, e->rows, e->draw, e->cut, e->mark); }
    // walked again: the NOPs stay NOPs and the draw that was left is judged as before
    dg_flip(&g); { uint32_t n = g.over; a.d[d1] = 0xC0011000u; a.d[d2] = 0xC0041000u; dg_walk(&g, (uint64_t)(uintptr_t)a.d, a.n); CHECK(g.over == n && g.draws == 4 && !g.bad, "again: over %u draws %u bad %u", g.over, g.draws, g.bad); }
    // report only, and memory that cannot be written: seen, not changed
    fresh(0); full(&a); depth(&a, 0x6000000, 1280, 720); draw(&a); go(&a); CHECK(g.over == 1 && !g.cut && g.ev[0].cut == 0 && !memcmp(o.d, a.d, sizeof(a.d)), "report only");
    fresh(1); full(&a); depth(&a, 0x6000000, 1280, 720); draw(&a); g_wr = 0; go(&a); CHECK(g.over == 1 && !g.cut && g.ev[0].cut == -1 && !memcmp(o.d, a.d, sizeof(a.d)), "read-only memory");
    // too many rows alone, too wide alone
    fresh(0); full(&a); depth(&a, 0x6000000, 1920, 1024); draw(&a); depth(&a, 0x7000000, 1912, 1088); draw(&a); go(&a); CHECK(g.over == 2 && g.n_ev == 2, "rows / pitch: %u", g.over);
    // depth counts as soon as it is bound, tested or not (a clear need not test); format off or no address: not bound; size not known: no verdict
    fresh(0); full(&a); depth(&a, 0x6000000, 1280, 720); ctx(&a, 0x200, 0); draw(&a); go(&a); CHECK(g.over == 1, "bound, not tested: %u", g.over);
    fresh(0); full(&a); depth(&a, 0x6000000, 1280, 720); ctx(&a, 0x10, 0); draw(&a); depth(&a, 0, 1280, 720); draw(&a); go(&a); CHECK(!g.over && g.judged == 2, "not bound: %u", g.over);
    fresh(0); state(&a); colour(&a, 0, 0x5000000, 1920, 1088, 1920 * 1088, 0); area(&a, 1920, 1080); ctx(&a, 0x10, 3); draw(&a); go(&a); CHECK(!g.over && g.unknown == 1, "depth size not known");
    // stencil alone (no depth format)
    fresh(0); full(&a); depth(&a, 0x6000000, 1280, 720); ctx(&a, 0x10, 0); ctx(&a, 0x11, 1); ctx(&a, 0x15, 0x6100000); draw(&a); go(&a);
    CHECK(g.over == 1 && g.ev[0].base == 0x610000000ull, "stencil: %u", g.over);
    // a small colour target: slot 1, and only when the draw writes it
    fresh(0); full(&a); colour(&a, 1, 0x7000000, 1280, 720, 1280 * 768, 720u << 16 | 1280); draw(&a); go(&a); CHECK(!g.over, "slot 1 is masked off");
    fresh(0); full(&a); colour(&a, 1, 0x7000000, 1280, 720, 1280 * 768, 720u << 16 | 1280); ctx(&a, 0x8E, 0xFF); ctx(&a, 0x8F, 0xFF); draw(&a); go(&a);
    CHECK(g.over == 1 && g.ev[0].slot == 1 && g.ev[0].rows == 768 && g.ev[0].other_w == 1920, "slot 1: %u", g.over);
    // the slice says less than the noted size (CUSA00093: pitch 2048, slice of 1920x1088): the noted size counts, and only for its own target
    fresh(0); full(&a); colour(&a, 0, 0x5000000, 2048, 1088, 1920 * 1088, 1080u << 16 | 1920); draw(&a); go(&a); CHECK(!g.over && g.judged == 1, "noted size: %u", g.over);
    fresh(0); full(&a); colour(&a, 0, 0x5000000, 2048, 1088, 1920 * 1088, 0); draw(&a); go(&a); CHECK(g.over == 1, "no noted size: %u", g.over);
    // scissors cut the area: each of the four, the viewport one only when it is switched on; an empty one draws nothing
    static const uint32_t sc[4] = { 0x0D, 0x82, 0x91, 0x95 };
    for (int i = 0; i < 4; i++) { fresh(0); full(&a); depth(&a, 0x6000000, 1280, 720); ctx(&a, sc[i] - 1, 0x80000000u); ctx(&a, sc[i], 1280u | 720u << 16); draw(&a); go(&a); CHECK(!g.over && g.judged == 1, "scissor %x", sc[i]); }
    fresh(0); full(&a); depth(&a, 0x6000000, 1280, 720); ctx(&a, 0x292, 0); ctx(&a, 0x95, 1280u | 720u << 16); draw(&a); go(&a); CHECK(g.over == 1, "viewport scissor off");
    fresh(0); full(&a); depth(&a, 0x6000000, 1280, 720); ctx(&a, 0x91, 0); draw(&a); go(&a); CHECK(!g.over && g.no_area == 1, "empty scissor");
    // a viewport that starts further right ends further right
    fresh(0); full(&a); area(&a, 1280, 720); depth(&a, 0x6000000, 1280, 720); draw(&a); ctx(&a, 0x0D, 1920u | 1080u << 16); ctx(&a, 0x110, F(700)); draw(&a); go(&a); CHECK(g.over == 1 && g.ev[0].w == 1340, "offset viewport: %u", g.ev[0].w);
    // vertices in window coordinates: the scissors alone, and nothing without one
    fresh(0); full(&a); depth(&a, 0x6000000, 1280, 720); ctx(&a, 0x206, 0x300); draw(&a); go(&a); CHECK(g.over == 1, "window coordinates");
    fresh(0); full(&a); depth(&a, 0x6000000, 1280, 720); ctx(&a, 0x206, 0x300); ctx(&a, 0x0D, 16384u | 16384u << 16); draw(&a); go(&a); CHECK(!g.over && g.unknown == 1, "window coordinates, no scissor");
    // state of an earlier submit, and of an earlier frame
    fresh(0); full(&a); go(&a); dg_flip(&g); depth(&b, 0x6000000, 1280, 720); go(&b); draw(&c); go(&c); CHECK(g.over == 1 && g.ev[0].frame == 1 && g.ev[0].draw == 1, "state from earlier submits: %u", g.over);
    // state or draw in called lists, a call inside a call, a chain, and going on behind a call
    fresh(1); full(&a); depth(&c, 0x6000000, 1280, 720); call(&b, c.d, c.n, 0); uint32_t db = draw(&b); call(&a, b.d, b.n, 0); uint32_t da = draw(&a); go(&a);
    CHECK(g.over == 2 && g.ibs == 2 && b.d[db] == 0xC0011000u && a.d[da] == 0xC0011000u, "called lists: over %u ibs %u", g.over, g.ibs);
    fresh(1); full(&a); depth(&a, 0x6000000, 1280, 720); draw(&b); call(&a, b.d, b.n, 1); uint32_t dn = draw(&a); go(&a); CHECK(g.over == 1 && a.d[dn] == 0xC0012D00u, "nothing behind a chain is run: %u", g.over);
    // a chain in a circle ends
    fresh(0); full(&a); call(&b, c.d, 4, 1); call(&c, b.d, 4, 1); call(&a, b.d, 4, 1); go(&a); CHECK(g.ibs < 16 && g.unread == 1, "circle: %u calls", g.ibs);
    // what the walk cannot know is not judged until it is written again: an unreadable list, CLEAR_STATE, state from memory, not a packet
    for (int i = 0; i < 5; i++) {
        fresh(1); full(&a); depth(&a, 0x6000000, 1280, 720); draw(&b);
        if (i == 0) { g_gone = b.d; call(&a, b.d, b.n, 0); }
        if (i == 1) { pkt(&a, 0x12, 1); one(&a, 0); }
        if (i == 2) { pkt(&a, 0x61, 3); one(&a, 0); one(&a, 0); one(&a, 0); }
        if (i == 3) { pkt(&a, 0x73, 2); one(&a, 0); one(&a, 0); }
        if (i == 4) { one(&a, 0x00000005u); }
        draw(&a); go(&a);
        c.n = 0; draw(&c); go(&c);
        CHECK(!g.over && !memcmp(o.d, c.d, sizeof(c.d)) && g.unknown >= 1 && g.unread == (i == 0) && g.bad == (i == 4), "unknown %d: over %u unknown %u", i, g.over, g.unknown);
        c.n = 0; full(&c); depth(&c, 0x6000000, 1280, 720); draw(&c); go(&c); CHECK(g.over == 1, "known again %d", i);
    }
    // a window offset or a viewport index from the shader: not judged
    fresh(0); full(&a); depth(&a, 0x6000000, 1280, 720); ctx(&a, 0x80, 5); draw(&a); ctx(&a, 0x80, 0); ctx(&a, 0x207, 1u << 19); draw(&a); go(&a); CHECK(!g.over && g.unknown == 2, "offset, index");
    // fillers, one-dword NOPs, long bodies and packets across the edge of the read window, at every offset
    for (uint32_t k = 0; k < 540; k++) {
        fresh(1); for (uint32_t i = 0; i < k; i++) one(&a, i & 1 ? 0x80000000u : 0xFFFF1000u);
        full(&a); pkt(&a, 0x10, 1500); for (int i = 0; i < 1500; i++) one(&a, 0xC0012D00u);
        depth(&a, 0x6000000, 1280, 720); uint32_t x = draw(&a); go(&a);
        CHECK(g.draws == 1 && g.over == 1 && !g.bad && a.d[x] == 0xC0011000u && g.dwords == a.n, "edge %u: draws %u over %u bad %u", k, g.draws, g.over, g.bad);
        if (bad) break;
    }
    // the noted size has to be found there as well: missed, a colour target like CUSA00093's would raise an alarm
    for (uint32_t k = 0; k < 540 && !bad; k++) {
        fresh(1); for (uint32_t i = 0; i < k; i++) one(&a, 0x80000000u);
        full(&a); colour(&a, 0, 0x5000000, 2048, 1088, 1920 * 1088, 1080u << 16 | 1920); draw(&a); go(&a); CHECK(!g.over && g.judged == 1, "noted size at the edge %u", k);
    }
    // a predicated draw: the NOP is not predicated
    fresh(1); full(&a); depth(&a, 0x6000000, 1280, 720); { uint32_t x = draw(&a); a.d[x] |= 1u; go(&a); CHECK(a.d[x] == 0xC0011000u, "predicate: %08x", a.d[x]); }
    // a length that runs past the end of the list: what lies behind it is not read as packets
    fresh(1); full(&a); one(&a, 0xC0106900u); one(&a, 0x3F0); { uint32_t n = a.n; memset(a.d + n, 0, 64); a.n += 16; draw(&a); a.n = n; } go(&a); CHECK(g.bad == 1 && !g.draws, "a cut packet: draws %u", g.draws);
#ifdef _WIN32
    {   // nothing behind the last dword is touched: the next page is not there
        uint8_t *m = VirtualAlloc(NULL, 0x10000, 0x2000, 1); VirtualAlloc(m, 0x1000, 0x1000, 4);
        fresh(0); full(&a); depth(&a, 0x6000000, 1280, 720); draw(&a); uint32_t *e = (uint32_t *)(m + 0x1000) - a.n; memcpy(e, a.d, a.n * 4);
        dg_walk(&g, (uint64_t)(uintptr_t)e, a.n); CHECK(g.over == 1, "at the end of a page");
    }
#endif
    // more targets than records
    fresh(0); full(&a); for (uint32_t i = 0; i < 40; i++) { depth(&a, 0x6000000 + i, 1280, 720); draw(&a); } go(&a); CHECK(g.over == 40 && g.n_ev == DG_EV_N, "records: %u", g.n_ev);
    CHECK(dg_calls(&g, (uint64_t)(uintptr_t)a.d, a.n) == 0, "no calls"); a.n = 0; full(&a); call(&a, b.d, 4, 0); call(&a, b.d, 4, 0); CHECK(dg_calls(&g, (uint64_t)(uintptr_t)a.d, a.n) == 2, "calls");
    printf(bad ? "BAD %d\n" : "OK\n", bad);
    return bad != 0;
}
"""

CONSOLE = COMMON + r"""
#define LOG_DIR "/x"
typedef struct { void *unk01, *unk02; int unk04; int isCommitted; } OrbisKernelVirtualQueryInfo;
static char out[20000]; static const char *flag; static int opens, queries, prot = 3, fault; static uint64_t clk;
#define STAGE(...) snprintf(out + strlen(out), sizeof(out) - strlen(out), __VA_ARGS__)
#define lg STAGE
static int sceKernelOpen(const char *p, int f, int m) { (void)f; (void)m; opens++; return flag && !strcmp(p, "/x/draw_guard") ? 5 : -1; }
static long sceKernelRead(int fd, void *b, size_t n) { (void)fd; size_t k = strlen(flag); if (k > n) k = n; memcpy(b, flag, k); return (long)k; }
static int sceKernelClose(int fd) { (void)fd; return 0; }
static uint64_t sceKernelGetProcessTime(void) { return clk += 7; }
static int sceKernelUsleep(unsigned u) { (void)u; return 0; }
static int sceKernelVirtualQuery(const void *a, int f, OrbisKernelVirtualQueryInfo *v, size_t n)
{ (void)f; (void)n; queries++; v->unk01 = (void *)((uintptr_t)a & ~0xFFFull); v->unk02 = (void *)(((uintptr_t)a & ~0xFFFull) + 0x1000); v->unk04 = prot; v->isCommitted = 1; return 0; }
static int vcfg_probe_call(void (*fn)(void *), void *a) { if (fault) return 0; fn(a); return 1; }
#include "draw_guard_ps4.h"
static L a, b;
static void full(L *l) { state(l); colour(l, 0, 0x5000000, 1920, 1088, 1920 * 1088, 0); depth(l, 0x6000000, 1280, 720); area(l, 1920, 1080); }
static void submit(L *l) { void *d[2] = { l->d, NULL }; uint32_t s[2] = { l->n * 4, 0 }; DG_SUBMIT(2, d, s); }
int main(int argc, char **argv)
{
    int m = atoi(argv[1]); (void)argc;
    flag = m == 0 ? NULL : m == 1 ? "report\n" : "";
    if (m == 3) prot = 1;
    full(&a); uint32_t x = draw(&a); b = a;
    DG_FLIP(); dgp_io(1); submit(&a); DG_FLIP(); clk += 20000000; dgp_io(clk);
    if (m == 0) {
        submit(&a); submit(&a);
        CHECK(!memcmp(a.d, b.d, sizeof(a.d)) && opens == 1 && !queries && !out[0] && !g_dg.packets && g_dg_on == 0, "off: opens %d queries %d '%s'", opens, queries, out);
    } else {
        CHECK(opens == 1 && queries >= 1 && g_dg.over == 1 && g_dg.frame == 1, "on: opens %d over %u", opens, g_dg.over);
        CHECK((a.d[x] == 0xC0011000u) == (m == 2 || m == 4), "header %08x", a.d[x]);
        CHECK(strstr(out, "depth at 0x600000000 holds 1280x720, the draw covers 1920x1080 (other target 1920x1088): frame 0 draw 1 op 2d"), "%s", out);
        CHECK(strstr(out, m == 1 ? "only reported" : m == 3 ? "NOT CUT" : ": NOP"), "%s", out);
        CHECK(strstr(out, "DGUARD 1 frames, a frame: 1 draws, 1 judged") && strstr(out, "past the end 1"), "%s", out);
        size_t k = strlen(out); dgp_io(clk + 1); CHECK(strlen(out) == k, "said once");
    }
    if (m == 4) {
        // the list grows by a call after its submit: from the flip on only reports
        L *c = &b; b.n = 0; full(&b); uint32_t y = b.n; for (int i = 0; i < 4; i++) one(&b, 0x80000000u); submit(&b);
        CHECK(g_dg.act == 1, "before"); b.n = y; call(c, a.d, 4, 0); DG_FLIP(); CHECK(g_dg_late == 1 && !g_dg.act, "late %u", g_dg_late);
        dgp_io(clk); CHECK(strstr(out, "REPORT ONLY"), "%s", out);
        a.n = 0; full(&a); x = draw(&a); submit(&a); CHECK(a.d[x] == 0xC0012D00u, "only reported now");
        fault = 1; submit(&a); CHECK(g_dg_fault == 1 && !g_dg.kn[0x16] && !g_dg_lock, "a fault: nothing is known, the lock is free");
    }
    printf(bad ? "BAD %d\n" : "OK\n", bad);
    return bad != 0;
}
"""


class TestDrawGuard(unittest.TestCase):
    def run_c(self, text: str, *args: str) -> None:
        kind, cc, lli = T.find_toolchain()
        flags = ["-O2", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter", "-Wno-unused-function", "-Wno-format-security",
                 "-Wno-deprecated-declarations", "-D_CRT_SECURE_NO_WARNINGS", "-fno-strict-aliasing", "-I", str(SRC)]
        with tempfile.TemporaryDirectory() as td:
            c, o = pathlib.Path(td) / "t.c", pathlib.Path(td) / "t.out"
            c.write_text(text, encoding="utf-8")
            build = ["--target=x86_64-pc-windows-msvc", "-emit-llvm", "-c"] if kind == "win_lli" else []
            run = [lli, "--dlopen=msvcrt.dll", str(o)] if kind == "win_lli" else [str(o)]
            r = subprocess.run([cc] + build + flags + [str(c), "-o", str(o)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr[-3000:])
            for a in args or ("",):
                r = subprocess.run(run + [a], capture_output=True, text=True, timeout=120)
                self.assertEqual((r.returncode, r.stdout.strip()), (0, "OK"), (a, r.stdout[-3000:], r.stderr[-800:]))

    def test_walk(self) -> None:
        self.run_c(PURE)

    def test_console_part(self) -> None:
        """no flag, "report", an empty flag, memory that cannot be written, a list that grows after its submit"""
        self.run_c(CONSOLE, "0", "1", "2", "3", "4")

    def test_hooks(self) -> None:
        """every submit hook: the guard right behind the nested-call check, ahead of gv_rewrite and the driver"""
        main = (SRC / "main.c").read_text(encoding="utf-8")
        for name in ("sceGnmSubmitAndFlipCommandBuffers", "sceGnmSubmitCommandBuffers", "sceGnmSubmitCommandBuffersForWorkload",
                     "sceGnmSubmitAndFlipCommandBuffersForWorkload"):
            i = main.index("int32_t %s_hook(" % name)
            body = main[i:main.index("\n}\n", i)]
            nested, at = body.index("if (vcfg_in_submit_get()) {"), body.index("DG_SUBMIT(count, dcb, dcbSz);")
            self.assertLess(nested, at)
            self.assertLess(at, body.index("gv_note_submit("))
            self.assertLess(at, body.index("gv_rewrite("))
            self.assertEqual(body.count("HOOK_CONTINUE(", nested, at), 1)      # the nested call's own way out, nothing else

    def test_public_build_has_none(self) -> None:
        self.assertRegex((SRC / "draw_guard.c").read_text(encoding="utf-8"), r'#include "draw_guard.h"\n#if defined\(VCFG_DEV_REMOTE\) && VCFG_DEV_REMOTE\n')
        h = (SRC / "draw_guard_ps4.h").read_text(encoding="utf-8")
        self.assertIn("#pragma once\n#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE\n", h)
        self.assertIn("#else\n#define DG_SUBMIT(count, dcb, sz) ((void)0)\n#define DG_FLIP() ((void)0)\n#endif", h)


if __name__ == "__main__":
    unittest.main()
