#!/usr/bin/env python3
"""velfind.h, pm4_find_cb and pm4_uv_t (pm4scan.c): the velocity in an integer target whose address changes from frame to frame.

A. pm4_find_cb on small lists: the register write alone, split over packets, in a chained and in a nested buffer, another slot, format, pitch or size; cut
   and looping lists; the time limit
B. pm4_uv_t on a small frame: the target of a pass with depth, not one without; overwritten behind its last draw by a colour target, a depth target, a
   DMA; written before it; drawn again behind the other one; a dispatch that binds a texture in its memory; read
C. the whole gv.c: a look makes the target a candidate behind every other one, under a name; the canvas gets the address of the frame at hand, over two
   layouts, and nothing in a frame without the pass; its decode; one that is overwritten is none; gvcache keeps it and the next start has it at once; it
   stays while scans do not see its name, and goes when three looks do not show it; when every decode has failed the search goes on
D. recorded lists, when VCFG_ATLAS_DUMP names the folder with their .npz files (needs numpy): found in every capture that holds the pass
Broken copies of pm4scan.c fail A or B."""
import json
import os
import pathlib
import re
import subprocess
import sys

import host_cc

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "velfind"

C = r"""
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include "pm4scan.c"
static int bad;
#define OK(c) do { if (!(c)) { bad++; printf("line %d: %s\n", __LINE__, #c); } } while (0)
#define P3(op, n) ((3u << 30) | ((((uint32_t)(n)) & 0x3FFFu) << 16) | ((uint32_t)(op) << 8))
static uint32_t m[1 << 20], at;
static uint64_t now_us = 1000u, step;
static int rd(const void *p, size_t n, void *u) { (void)u; return (const char *)p >= (const char *)m && (const char *)p + n <= (const char *)m + sizeof(m); }
static uint64_t clk(void *u) { (void)u; now_us += step; return now_us; }
static void ctxn(uint32_t r, const uint32_t *v, uint32_t n) { m[at++] = P3(0x69, n); m[at++] = r; for (uint32_t i = 0; i < n; i++) m[at++] = v[i]; }
static void ctx(uint32_t r, uint32_t v) { ctxn(r, &v, 1); }
static void nop(uint32_t n) { m[at++] = P3(0x10, n - 1u); for (uint32_t i = 0; i < n; i++) m[at++] = 0xC00E6900u; }   /* looks like the packet it is not */
static void draw(void) { m[at++] = P3(0x2D, 1); m[at++] = 3; m[at++] = 2; }
static void ib(const uint32_t *b, uint32_t n, int chain) { uint64_t a = (uint64_t)(uintptr_t)b; m[at++] = 0xC0023F00u; m[at++] = (uint32_t)a; m[at++] = (uint32_t)(a >> 32); m[at++] = n | (chain ? 0x01900000u : 0x01800000u); }
#define PITCH 1792u
#define ROWS  1024u
#define UV0 0x8da3b0000ull
#define UV1 0x8da5f0000ull
static uint32_t info(uint32_t f, uint32_t n) { return f << 2 | n << 8 | 1u << 15; }
static void cb(uint32_t slot, uint64_t b, uint32_t f, uint32_t n)
{
    uint32_t v[14] = { (uint32_t)(b >> 8), PITCH / 8u - 1u, PITCH * ROWS / 64u - 1u, 0, info(f, n), 14u };
    ctxn(0x318u + 15u * slot, v, 14);
}
static void zb(uint64_t b, int on) { ctx(0x010, on ? 3u : 0u); ctx(0x014, (uint32_t)(b >> 8)); ctx(0x016, (PITCH / 8u - 1u) | (ROWS / 8u - 1u) << 11); ctx(0x017, PITCH * ROWS / 64u - 1u); ctx(0x200, on ? 2u | 4u | 6u << 4 : 0u); }
static void vp(uint32_t w, uint32_t h) { union { float f; uint32_t u; } x = { w * .5f }, y = { h * .5f }; ctx(0x10F, x.u); ctx(0x110, x.u); ctx(0x111, y.u); ctx(0x112, y.u); }
static pm4_find_t key(void)
{
    pm4_find_t k; memset(&k, 0, sizeof(k));
    k.slot = 3; k.fmt = 5; k.num = 4; k.pitch = PITCH / 8u - 1u; k.slice = PITCH * ROWS / 64u - 1u; k.readable = rd; k.clock = clk;
    return k;
}
static void part_a(void)
{
    pm4_find_t k = key();
    at = 0; nop(40); cb(0, 0x100000000ull, 10, 0); cb(1, 0x100000000ull, 5, 4); cb(3, UV0, 5, 7); draw(); cb(3, UV0, 5, 4); uint32_t want = at; draw(); cb(3, UV1, 5, 4);
    OK(pm4_find_cb(&k, m, at) == 1 && k.base == UV0 && k.dw == want);
    k = key(); k.pitch |= 0xDF0000u; OK(pm4_find_cb(&k, m, at) == 1);
    k = key(); k.slot = 2; OK(!pm4_find_cb(&k, m, at)); k = key(); k.num = 5; OK(!pm4_find_cb(&k, m, at));
    k = key(); k.pitch++; OK(!pm4_find_cb(&k, m, at)); k = key(); k.slice++; OK(!pm4_find_cb(&k, m, at));
    /* the registers one by one, and a buffer that ends inside a packet */
    at = 0; ctx(0x345, UV1 >> 8); ctx(0x349, info(5, 4)); ctx(0x347, PITCH * ROWS / 64u - 1u); ctx(0x346, PITCH / 8u - 1u);
    k = key(); OK(pm4_find_cb(&k, m, at) == 1 && k.base == UV1);
    k = key(); OK(!pm4_find_cb(&k, m, at - 1u));
    /* behind a chain, and in a nested buffer with more of the list behind it */
    at = 5000; cb(3, UV0, 5, 4); uint32_t n = at - 5000;
    at = 0; nop(8); ib(m + 5000, n, 1); nop(4); k = key(); OK(pm4_find_cb(&k, m, at) == 1 && k.base == UV0);
    at = 6000; nop(3); n = at - 6000;
    at = 0; ib(m + 6000, n, 0); cb(3, UV1, 5, 4); k = key(); OK(pm4_find_cb(&k, m, at) == 1 && k.base == UV1);
    /* a chain to itself ends, one into nowhere too */
    at = 0; nop(8); ib(m, 13, 1); k = key(); OK(!pm4_find_cb(&k, m, at));
    at = 0; ib((const uint32_t *)0x200000, 13, 1); cb(3, UV1, 5, 4); k = key(); OK(!pm4_find_cb(&k, m, at));
    /* the time */
    at = 0; for (int i = 0; i < 5000; i++) nop(4); cb(3, UV1, 5, 4);
    k = key(); k.until = now_us + 5u; step = 1; OK(!pm4_find_cb(&k, m, at) && k.late && k.dw < 5000u * 5u); step = 0;
    k = key(); OK(pm4_find_cb(&k, m, at) == 1);
}
enum { PLAIN, COLOUR, DEPTH, DMA, BEFORE, AGAIN, CS, READ, ONE_CB, NO_Z, NKIND };
static void frame(int kind, uint64_t uv)
{
    static uint32_t tb[16];
    at = 0; vp(1742, 980); ctx(0x202, 1u << 4); ctx(0x08E, 0xF); ctx(0x08F, 0xFFFFFFFF); zb(0x100000000ull, 0);
    if (kind == BEFORE) { cb(0, uv + 0x100000, 10, 0); draw(); }
    for (int r = 0; r < (kind == AGAIN ? 2 : 1); r++) {
        if (r) { zb(0x100000000ull, 0); ctx(0x08E, 0xF); cb(0, uv + 0x100000, 10, 0); draw(); }
        zb(0x100000000ull, kind != NO_Z); ctx(0x08E, kind == ONE_CB ? 0xF000 : 0xFFFF);
        cb(0, 0x110000000ull, 10, 1); cb(1, 0x120000000ull, 5, 7); cb(2, 0x130000000ull, 10, 0); cb(3, uv, 5, 4);
        for (int i = 0; i < 20; i++) { nop(6); draw(); }
    }
    zb(0x100000000ull, 0); ctx(0x08E, 0xF); cb(0, 0x140000000ull, 12, 7); draw();
    if (kind == COLOUR) { cb(0, uv + 0x100000, 10, 0); draw(); draw(); }
    if (kind == DEPTH) { zb(uv - 0x100000, 1); ctx(0x08E, 0); draw(); zb(uv, 0); ctx(0x08E, 0xF); }
    if (kind == DMA) { uint64_t d = uv + 0x200000; m[at++] = P3(0x50, 5); m[at++] = 2u << 29; m[at++] = 0; m[at++] = 0; m[at++] = (uint32_t)d; m[at++] = (uint32_t)(d >> 32); m[at++] = 0x40000; }
    if (kind == CS || kind == READ) {
        uint64_t b = kind == READ ? uv : uv + 0x100000, a = (uint64_t)(uintptr_t)tb;
        tb[0] = (uint32_t)(b >> 8); tb[1] = (uint32_t)(b >> 40) | 5u << 20 | 4u << 26; tb[2] = 1741u | 979u << 14; tb[3] = 14u << 20 | 9u << 28; tb[4] = 1791u << 13;
        m[at++] = P3(0x76, 8); m[at++] = 0x240; for (int i = 0; i < 8; i++) m[at++] = tb[i];
        m[at++] = P3(0x15, 3); m[at++] = 240; m[at++] = 135; m[at++] = 1; m[at++] = 1; (void)a;
    }
    cb(0, 0x140000000ull, 12, 7); draw();
}
static void part_b(void)
{
    static pm4_frame_t f;
    for (int kind = 0; kind < NKIND; kind++) {
        frame(kind, UV0);
        memset(&f, 0, sizeof(f));
        f.mode = PM4_SIZES; f.uv_on = 1; f.readable = rd; f.readable_fresh = rd; f.clock = clk; f.budget_us = 1000000u; f.max_dwords = 8u << 20;
        pm4_frame_begin(&f); pm4_call_begin(&f); OK(pm4_walk_entry(&f, m, at, 0) == 0);
        const pm4_uv_t *u = &f.uv[0];
        while (u < f.uv + f.nuv && u->d.num == 7u) u++;   /* colour 1 is 16_16 FLOAT: noted too (test_velfloat.py) */
        if (kind == ONE_CB || kind == NO_Z) { OK(f.nuv == f.nuvf); continue; }
        OK(f.nuv == f.nuvf + 1u && f.nuvf <= 1u && u->base == UV0 && u->slot == 3 && u->ncol == 4 && u->draws == (kind == AGAIN ? 40u : 20u) && u->w == 1742 && u->h == 980 && u->d.num == 4 && u->cb_pitch == PITCH / 8u - 1u);
        OK((u->by_draw != 0) == (kind == COLOUR || kind == DEPTH || kind == DMA));
        if (kind == COLOUR) OK(u->by == UV0 + 0x100000 && u->by_kind == 10u && u->by_draw == 22u);
        if (kind == DEPTH) OK(u->by_kind >> 16 == 1u);
        if (kind == DMA) OK(u->by_kind == ~0u && u->by_draw == 21u);
        OK((u->cs != 0) == (kind == CS)); OK(u->rd_cs == (kind == READ));
    }
}
int main(int argc, char **argv)
{
    if (argc > 1) {   /* part D: list files, each: address, dwords, words */
        pm4_find_t k = key(); int hit = 0; uint32_t cap = sizeof(m) / 4u;
        for (int i = 1; i < argc; i++) {
            FILE *f = fopen(argv[i], "rb"); uint32_t n = f ? (uint32_t)fread(m, 4, cap, f) : 0; if (f) fclose(f);
            k.have = 0; if (!hit && pm4_find_cb(&k, m, n)) { hit = i; }
        }
        if (hit) printf("%010llx in list %d behind %u dwords\n", (unsigned long long)k.base, hit, k.dw); else printf("none\n");
        return 0;
    }
    part_a(); part_b();
    printf("%s\n", bad ? "FAIL" : "ok");
    return bad != 0;
}
"""

GV_MAIN = r"""
#define PITCH 1792u
#define ROWS  1024u
#define UV0 0x8da3b0000ull
#define UV1 0x8da5f0000ull
static uint32_t xm[1 << 17], xn;
static void x_ctx(uint32_t r, const uint32_t *v, uint32_t n) { xm[xn++] = 3u << 30 | n << 16 | 0x69u << 8; xm[xn++] = r; for (uint32_t i = 0; i < n; i++) xm[xn++] = v[i]; }
static void x_nop(uint32_t n) { xm[xn++] = 3u << 30 | (n - 1u) << 16 | 0x10u << 8; for (uint32_t i = 0; i < n; i++) xm[xn++] = 0; }
static uint32_t g_num = 4u; static char g_first[1024];
// the lists of a frame, six in two calls, the pass in list `in` (6: in none)
static void lists(uint64_t uv, int in)
{
    void *l[6]; uint32_t z[6];
    xn = 0;
    for (int k = 0; k < 6; k++) {
        l[k] = xm + xn; const uint32_t s = xn;
        for (int q = 0; q < 200; q++) x_nop(20);
        if (k == in) { const uint32_t v[14] = { (uint32_t)(uv >> 8), 0xDF0000u | (PITCH / 8u - 1u), PITCH * ROWS / 64u - 1u, 0, 5u << 2 | g_num << 8, 14u }; x_ctx(0x345u, v, 14); }
        x_nop(9);
        z[k] = (xn - s) * 4u;
    }
    vf_submit(4, l, z); vf_submit(2, l + 4, z + 4);
}
static pm4_frame_t g_lf;
static const pm4_uv_t *look(uint32_t draws, int has, int over, int whole)
{
    memset(&g_lf, 0, sizeof(g_lf));
    g_lf.draws = draws; g_lf.nuv = (uint32_t)has;
    pm4_uv_t *u = &g_lf.uv[0];
    u->base = UV0; u->size = (uint64_t)PITCH * ROWS * 4u; u->d.fmt = 5; u->d.num = g_num; u->d.pitch = PITCH; u->d.alloc_h = ROWS; u->d.tile = 14; u->w = 1742; u->h = 980;
    u->slot = 3; u->ncol = 4; u->cb_pitch = 0xDF0000u | (PITCH / 8u - 1u); u->cb_slice = PITCH * ROWS / 64u - 1u; u->draws = 142; u->last = 900; u->rd_ps = 2;
    if (over) { u->by = UV0 + 0x100000; u->by_size = 0x700000; u->by_kind = 10; u->by_draw = 1000; }
    g_now += 100000u;
    vf_look(&g_lf, 6, g_vf.seq, whole);
    (void)vf_io(g_now);
    return u;
}
static void fresh(const char *t) { memset(&g_vf, 0, sizeof(g_vf)); g_uv_now = NULL; g_uv_gone = 0; memset(g_v4_dead, 0, sizeof(g_v4_dead)); start(t); g_host_lo1 = (uintptr_t)xm; g_host_hi1 = (uintptr_t)xm + sizeof(xm); }
static void scene(int other)   // a complete scan of a scene of 1742x980 without vectors; other: a 16_16 FLOAT target is there too
{
    frame_new(900u, 40u);
    row_t z = Row(0x0a00000000ull, 1, 3, 7, 1742u, 980u, PITCH, ROWS, 300u, PM4RT_SAMPLED), c = Row(0x0a04000000ull, 0, 12, 7, 1742u, 980u, PITCH, ROWS, 300u, PM4RT_SAMPLED),
          v = Row(0x0a08000000ull, 0, 5, 7, 1742u, 980u, PITCH, ROWS, 300u, PM4RT_SAMPLED);
    one_row(&z, 940u); one_row(&c, 940u); if (other) one_row(&v, 940u);
    scan_done();
}
static int target(uint64_t *a, uint32_t t[8], float d[4]) { uint32_t b, g; float s; return gv_mvfg_target(t, a, &b, &g, &s) && gv_mvfg_wide(d) && b == PITCH * ROWS * 4u; }
int main(int argc, char **argv)
{
    uint64_t a; uint32_t t[8]; float d[4];
    snprintf(g_bb_dir, sizeof(g_bb_dir), "%s", argv[1]);
    memset(g_keep_p, 0, sizeof(g_keep_p));
    // overwritten, not read to the end, or a menu: no candidate
    fresh("CUSA00001\n"); scene(0);
    look(2200, 1, 1, 1); look(2200, 1, 0, 0); look(90, 1, 0, 1); ASSERT(!V.ok && !g_mvc_n && log_seen("overwritten by colour target 8_8_8_8 UNORM"));
    // whole: a candidate, weak, and nothing for the canvas before the lists of a frame are known
    look(2200, 1, 0, 1);
    ASSERT(V.ok && V.wide && V.weak && V.addr == UV_NAME(3u, 4u) && V.w == 1742u && V.h == 980u && !strcmp(V.dec.name, "i-uv") && v4_trial() && g_vf.on);
    ASSERT(!target(&a, t, d));
    uint32_t gen = V.gen;
    for (int i = 0; i < 200; i++) {
        const uint64_t uv = i % 7 < 4 ? UV0 : UV1;
        const int in = i == 50 ? 6 : i < 100 ? 3 : 2;
        lists(uv, in);
        const int got = target(&a, t, d);
        ASSERT(got == (in != 6));
        if (got) {
            ASSERT(a == uv && t[0] == (uint32_t)(uv >> 8) && ((t[1] >> 20) & 63u) == 5u && ((t[1] >> 26) & 15u) == 0u && (t[2] & 0x3FFFu) == 1741u && ((t[2] >> 14) & 0x3FFFu) == 979u &&
                   (t[4] >> 13) == PITCH - 1u && gv_mvfg_wide_strict() == (2 | 16 | 32));
            ASSERT(target(&a, t, d) && a == uv);
        }
        if (i % 3 == 0) { gv_frame_end(); ASSERT(target(&a, t, d) == got && (!got || a == uv)); }   // built behind the end of the frame (vout_ahead)
        else gv_frame_end();
        ASSERT(!g_vf.n && !g_walk_sp && g_vf.base[g_vf.seq % VF_RING] == (got ? uv : 0u));
    }
    ASSERT(g_vf.frames == 200u && g_vf.found == 199u && g_vf.first >= 197u && g_vf.nset == 2u && g_vf.dw < 200u * 6000u && V.gen == gen);
    log_clear(); g_now += 200000000u; (void)vf_io(g_now);
    printf("%s", strstr(g_log, "VELFIND 200"));
    ASSERT(log_seen("found in 199") && log_seen("a=08da3b0000") && log_seen("b=08da5f0000"));
    ASSERT(log_seen("USED in"));
    // the next frame has begun: neither its address, before its pass is there, nor the old one
    { void *l[1] = { xm }; uint32_t z[1] = { 21u * 4u }; lists(UV0, 3); ASSERT(target(&a, t, d) && a == UV0); gv_frame_end(); vf_submit(1, l, z); ASSERT(!target(&a, t, d)); gv_frame_end(); }
    // a frame that ends without gv_frame_end (no generation in it) leaves nothing behind
    lists(UV0, 3); gv_cam_mv_flip(); lists(UV1, 6); ASSERT(!target(&a, t, d)); gv_frame_end();
    // more lists than fit: not known, so not used; the next frame is
    for (int i = 0; i < 50; i++) lists(UV0, i ? 6 : 3);
    ASSERT(g_vf.lost && !target(&a, t, d)); gv_frame_end(); ASSERT(g_vf.full == 1u);
    lists(UV1, 3); ASSERT(target(&a, t, d) && a == UV1); gv_frame_end();
    // the decode: 32767 stands still, 65535 is one picture to the previous one
    #define DEC(k, raw) (d[k] * ((raw) / 65535.f) + d[k + 2])
    lists(UV0, 3); ASSERT(target(&a, t, d));
    ASSERT(DEC(0, 32767.f) > -.001f && DEC(0, 32767.f) < .001f && DEC(1, 32767.f) > -.001f && DEC(1, 32767.f) < .001f);
    ASSERT(DEC(0, 65535.f) > 1919.9f && DEC(0, 65535.f) < 1920.1f && DEC(1, 32768.f) > .032f && DEC(1, 32768.f) < .034f);
    // proven by the canvas: stored, and it stays although no scan ever names it
    goods();
    for (int i = 0; i < 40; i++) gv_mvfg_good();
    V.id = 1; gen = V.gen;
    for (int i = 0; i < 4; i++) scene(0);
    ASSERT(V.ok && V.gen == gen && has(GMAIN, "mv e0000004300 fmt 5 num 4 w 1742 h 980 pitch 1792 alloch 1024 tile 14") && has(GMAIN, " weak 1"));
    for (int i = 0; i < 5; i++) look(2200, 0, 0, 0);
    look(2200, 0, 0, 1); look(2200, 0, 0, 1); look(2200, 1, 0, 1); look(2200, 0, 0, 1); look(2200, 0, 0, 1);
    ASSERT(V.ok && V.gen == gen);                                        // two looks in a row without it
    look(2200, 0, 0, 1); ASSERT(!V.ok && !V.id && log_seen("in none of the last three looks"));
    // the next start has it before any look
    {
        char keep[1024]; snprintf(keep, sizeof(keep), "%s", text_of(GMAIN)); strcpy(g_first, keep);
        strcpy(g_keep_p[0], GMAIN); strcpy(g_keep_t[0], keep);
        fresh("CUSA00001\n"); memset(g_keep_p, 0, sizeof(g_keep_p));
        idle(); (void)vf_io(g_now);
        ASSERT(V.ok && V.seeded && V.weak && V.addr == UV_NAME(3u, 4u) && g_vf.on && g_vf.k.slot == 3u && g_vf.k.num == 4u);
        lists(UV1, 2); ASSERT(target(&a, t, d) && a == UV1);
        // the record of an address that is no name of this kind, or of a name with another format, is none
        char *q = strstr(keep, "mv e0000004300"); memcpy(q, "mv 08da3b0000 ", 14);
        strcpy(g_keep_p[0], GMAIN); strcpy(g_keep_t[0], keep); fresh("CUSA00001\n"); memset(g_keep_p, 0, sizeof(g_keep_p));
        idle(); ASSERT(!V.ok);
    }
    // "stored at the last start -> seeded -> the rectangle settles -> used", the address another one in every frame; a scan for another reason,
    // a trial without evidence and a target that is away for a while on the way there (CUSA08609, 2026-12-30: it never got back)
    {
        char keep[1024];
        snprintf(keep, sizeof(keep), "%s", g_first);
        #define AGAIN() do { strcpy(g_keep_p[0], GMAIN); strcpy(g_keep_t[0], keep); fresh("CUSA00001\n"); memset(g_keep_p, 0, sizeof(g_keep_p)); memset(&g_sr, 0, sizeof(g_sr)); idle(); (void)vf_io(g_now); } while (0)
        #define IS_UV (V.ok && V.wide && V.weak && V.addr == UV_NAME(3u, 4u) && !strcmp(V.dec.name, "i-uv"))
        #define EMPTY_FAIL() do { gv_mvfg_bad(); gv_mvfg_invalid_gen(V.gen); g_now += 1000u; gv_io_tick(); gv_io_tick(); g_scan_state = 0; } while (0)
        AGAIN(); ASSERT(IS_UV && V.seeded == 1);
        gen = V.gen;
        scene(1); ASSERT(IS_UV && V.gen == gen && g_mvc_n >= 1);         // a scan finds a 16_16 FLOAT target with 300 draws: it waits
        lists(UV0, 3); ASSERT(target(&a, t, d) && a == UV0 && gv_mvfg_wide_strict() == (2 | 4 | 16 | 32)); gv_frame_end();
        EMPTY_FAIL(); ASSERT(V.addr != UV_NAME(3u, 4u) || !V.ok);        // the picture moved, the vectors did not: out for ten seconds, and not counted
        ASSERT(log_seen("not counted") && GC.v.ok && GC.fails == 0u);
        scene(1); ASSERT(V.ok && V.addr == 0x0a08000000ull);
        look(2200, 1, 0, 1); ASSERT(V.addr == 0x0a08000000ull);
        g_now += 11000000u; look(2200, 1, 0, 1);                         // seen again: it does not wait for the fifteen decodes of the other one
        ASSERT(IS_UV && V.seeded == 1 && log_seen("takes the place of 0a08000000"));
        // away for three looks: others may try, no blind seed; back with the next look
        look(2200, 0, 0, 1); look(2200, 0, 0, 1); look(2200, 0, 0, 1); ASSERT(!V.ok);
        idle(); idle(); ASSERT(V.addr != UV_NAME(3u, 4u) || !V.ok);
        look(2200, 1, 0, 1); ASSERT(IS_UV && V.seeded == 1);
        // the rectangle settles in the middle of the trial
        gen = V.gen;
        for (int i = 0; i < 3; i++) sr_vote(96u << 16 | 54u, 1728u << 16 | 972u);
        idle(); gv_scene_rect_ready(1); idle();
        { float r[4]; uint32_t ser; ASSERT(gv_scene_rect(r, &ser) == 1 && r[0] == 96.f && r[3] == 972.f); }
        ASSERT(IS_UV && V.seeded == 1 && V.gen != gen);                  // judged anew, at the right places, and at once
        gen = V.gen;
        const uint64_t at[5] = { UV0, UV1, 0x8da830000ull, UV0, 0x8daa70000ull };
        int used = 0;
        for (int i = 0; i < 60; i++) { lists(at[i % 5], 3); used += target(&a, t, d) && a == at[i % 5]; (void)gv_mvfg_trusted(V.gen); gv_mvfg_good(); gv_frame_end(); if (i % 10 == 9) idle(); }
        ASSERT(used == 60 && IS_UV && V.gen == gen && gv_mvfg_trusted(V.gen));
        scene(1); look(2200, 1, 0, 1); lists(UV1, 3); ASSERT(IS_UV && target(&a, t, d) && a == UV1); gv_frame_end();
        ASSERT(has(GMAIN, "mv e0000004300") && has(GMAIN, "rect 6c003cc in 600036"));
        // failed checks do count, and after the second time the record is gone
        AGAIN();
        for (int k = 0; k < 2; k++) {
            for (int i = 0; i < 100 && !IS_UV; i++) { g_now += 11000000u; look(2200, 1, 0, 1); }
            ASSERT(IS_UV); gv_mvfg_good(); for (int i = 0; i < 20; i++) gv_mvfg_bad();
            gv_mvfg_invalid_gen(V.gen); g_now += 1000u; gv_io_tick(); gv_io_tick(); g_scan_state = 0;
            ASSERT(k || GC.fails == 1u);
        }
        ASSERT(!GC.v.ok);
        // a start without a search: no look, no search in the lists
        AGAIN(); g_search_shut = 1; g_scan_done = 1; V.ok = 0; ASSERT(!vf_io(g_now) && !sr_every()); g_search_shut = 0; g_scan_done = 0;
    }
    // any other candidate is tried before it
    fresh("CUSA00001\n"); scene(1); ASSERT(V.ok && V.addr == 0x0a08000000ull);
    look(2200, 1, 0, 1); ASSERT(V.ok && V.addr == 0x0a08000000ull && g_mvc_n == 2);
    // two decodes of the other one fail: this one has its turn; all of this one fail: back to the third of the other. The search does not end
    #define FAIL_ONE() do { g_mv_why = 1u | 0x8000u | 600u << 16; gv_mvfg_invalid_gen(V.gen); g_now += 1000u; gv_io_tick(); g_scan_state = 0; } while (0)
    int first = 0;
    for (; first < 40 && V.ok && V.addr != UV_NAME(3u, 4u); first++) FAIL_ONE();
    ASSERT(first == 2 && V.ok && V.addr == UV_NAME(3u, 4u) && !g_mvw_gaveup);
    int n = 0; char seen[200] = "";
    for (; n < 40 && V.ok && V.addr == UV_NAME(3u, 4u); n++) { strcat(seen, " "); strcat(seen, V.dec.name); FAIL_ONE(); }
    printf("decodes:%s\n", seen);
    ASSERT(n == 6 && !g_mvw_gaveup && !g_mv_done);
    ASSERT(V.ok && V.addr == 0x0a08000000ull && V.hyp == 2);
    look(2200, 1, 0, 1); FAIL_ONE(); ASSERT(V.addr == 0x0a08000000ull && V.hyp == 3);     // set aside for two minutes, and once more; then for good
    g_now += 200000000u; look(2200, 1, 0, 1); FAIL_ONE(); ASSERT(V.addr == UV_NAME(3u, 4u) && V.hyp == 0);
    for (n = 0; n < 40 && V.addr == UV_NAME(3u, 4u); n++) FAIL_ONE();
    g_now += 2000000000u; look(2200, 1, 0, 1); FAIL_ONE(); ASSERT(V.addr != UV_NAME(3u, 4u));
    // every other candidate has failed and waits for its retry round, 60 s of motion: the integer one does not wait with them, and the round stays (CUSA08609: 150 s)
    fresh("CUSA00001\n"); scene(1); for (n = 0; n < 40 && !g_mvw_gaveup; n++) FAIL_ONE(); ASSERT(g_mvw_gaveup && g_mvw_retry_pend && !g_mvw_retry_done);
    look(2200, 1, 0, 1); ASSERT(IS_UV && !g_mvw_gaveup && g_mvw_retry_pend && log_seen("while they wait for their retry round"));
    for (n = 0; n < 40 && V.ok && V.addr == UV_NAME(3u, 4u); n++) FAIL_ONE(); ASSERT(n == 6 && !V.ok && g_mvw_retry_pend);
    __atomic_add_fetch(&g_mvw_mov_us, 61000000u, __ATOMIC_RELAXED); idle(); ASSERT(g_mvw_retry_done && !g_mvw_retry_pend && V.ok && V.addr == 0x0a08000000ull && V.hyp == 0);
    // behind the second round it is over for all of them
    for (n = 0; n < 40 && !g_mvw_gaveup; n++) FAIL_ONE(); ASSERT(g_mvw_gaveup && !g_mvw_retry_pend); g_now += 200000000u; look(2200, 1, 0, 1); ASSERT(g_mvw_gaveup && !V.ok);
    // SINT: as SNORM
    g_num = 5u; fresh("CUSA00001\n"); scene(0); look(2200, 1, 0, 1); lists(UV0, 3);
    ASSERT(V.ok && V.addr == UV_NAME(3u, 5u) && target(&a, t, d) && ((t[1] >> 26) & 15u) == 1u && !strcmp(V.dec.name, "uv") && d[0] == 1920.f && d[2] == 0.f);
    printf("all checks passed\n");
    return 0;
}
"""


BROKEN = [
    ("pm4scan.c", "any number format", "&& ((k->reg[CB_INFO] >> 8) & 7u) == k->num &&", "&&"),
    ("pm4scan.c", "the bits of the FMASK count", "!((k->reg[CB_PITCH] ^ k->pitch) & 0x7FFu)", "k->reg[CB_PITCH] == k->pitch"),
    ("pm4scan.c", "a nested buffer ends the list", "            if (!chain) d++;", "            if (!chain) (void)0;"),
    ("pm4scan.c", "no end of the time", "k->late = 1u; k->at = FIND_AT(); return 0;", "k->late = 0u;"),
    ("pm4scan.c", "what was written before the pass counts", "u->draws++; u->last = f->draws; u->by_draw = 0;", "u->draws++; u->last = f->draws;"),
    ("pm4scan.c", "a pass without depth", "            zon && t[i].w >= 640u", "            t[i].w >= 640u"),
    ("pm4scan.c", "a DMA is no write", "if (f->uv_on) uv_wrote(f, dst, nbytes, ~0u, 0, 0, -1);", ""),
]


def build(name: str, edits=()) -> pathlib.Path:
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    for fn in ("pm4scan.c",):
        t = (SRC / fn).read_text(encoding="utf-8", errors="replace")
        for f, _, old, new in edits:
            if f == fn:
                assert t.count(old) == 1, (old, t.count(old))
                t = t.replace(old, new)
        (d / fn).write_text(t, encoding="utf-8")
    (d / "t.c").write_text("#include <stdarg.h>\n" + C, encoding="utf-8")
    exe = d / "t.exe"
    subprocess.run(host_cc.cmd("-O1", "-Wall", "-Wno-unused-function", "-Wno-unused-variable", "-I", str(d), "-I", str(SRC), str(d / "t.c"), "-o", str(exe)), check=True)
    return exe


def recorded(exe: pathlib.Path) -> None:
    where = os.environ.get("VCFG_ATLAS_DUMP", "")
    try:
        import numpy as np
    except ImportError:
        np = None
    files = sorted(pathlib.Path(where).glob("*.npz")) if where else []
    if not files or np is None:
        print("SKIPPED: the recorded lists, needs numpy and their folder in VCFG_ATLAS_DUMP")
        return
    for fn in files:
        z = np.load(fn)
        if "meta" not in z.files:
            continue
        page = 16384
        d, at = z["data"].reshape(-1, page), {int(p): i for i, p in enumerate(z["pages"])}
        r = json.loads(str(z["meta"]))["result"]
        lists = []
        for k, (a, n) in enumerate(r["subs"]):
            b = b"".join(d[at[p]].tobytes() for p in range(a // page, (a + 4 * n - 1) // page + 1))
            lists.append(OUT / f"{fn.stem}_{k}.bin")
            lists[-1].write_bytes(b[a % page:a % page + 4 * n])
        got = subprocess.run([str(exe), *map(str, lists)], capture_output=True, text=True, check=True).stdout.strip()
        want = [c["t"][0] for c in r["cand"] if c["t"][1:3] == [5, 4]]
        print(f"D {fn.stem}: {got}")
        assert got.startswith(f"{want[0]:010x} ") if want else got == "none", (fn.stem, want, got)


def main() -> int:
    exe = build("real")
    r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    print(r.stdout[-3000:], end="")
    ok = r.returncode == 0
    for i, e in enumerate(BROKEN):
        try:
            rc = subprocess.run([str(build(f"broken{i}", [e]))], capture_output=True, timeout=20).returncode
        except subprocess.TimeoutExpired:
            rc = 1
        if rc == 0:
            print(f"FAIL: broken copy '{e[1]}' passes")
            ok = False
    import test_scene_size as sz
    row = sz.MAIN[sz.MAIN.index("static row_t Row("):sz.MAIN.index("// a scene of w x h in pitch")]
    keep = sz.MAIN[sz.MAIN.index("#define GMAIN "):sz.MAIN.index("// the size changes in the running game")]
    frames = json.loads(sz.FRAMES.read_text(encoding="utf-8"))[:1]
    print(sz.driver(ROOT, "velfind", sz.c_frames(frames) + sz.FEED + row + keep + GV_MAIN).strip()[-900:])
    recorded(exe)
    print("test_velfind:", f"OK, {len(BROKEN)} broken copies fail" if ok else "FAIL")
    return not ok


if __name__ == "__main__":
    sys.exit(main())
