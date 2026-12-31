#!/usr/bin/env python3
"""velfind.h, FLOAT targets: a velocity that lies at another address in every frame goes by a name, never by an address (CUSA10249).

A. pm4_find_cb in a chain of small buffers: from the front, from a place in the middle, from behind the pass; the time limit says where it stopped; the
   depth target by its size; a second target of the slot with another pitch is another one
B. the whole gv.c. A target that lies still: no name, no search in the lists, the scanner's candidate stays. One that changes places from look to look, and
   one that changes between two of them from frame to frame: the name comes first with the decode 'uv', the scanner's candidate, the target in the check
   and the record are out and do not come back with the next scan. Four channels only with the word of the pass detector. Two of a kind in a frame: none.
   The canvas gets the address of the frame at hand, over a pass that moves in the list; stored and used in the next start; the depth target the same way
C. recorded frames, when VCFG_ATLAS_DUMP names the folder with their .npz files (needs numpy): the look finds the target and nothing else of its kind,
   and the search finds the same one and the scene's depth from every place it may start at; its dwords and its time
Broken copies fail A or B."""
import json
import os
import pathlib
import re
import subprocess
import sys

import host_cc
import test_velfind as tv

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "velfloat"

A = tv.C[:tv.C.index("static pm4_find_t key(void)")].replace("static uint32_t m[1 << 20], at;", "static uint32_t m[1 << 20], at;") + r"""
#define VEL 0x130e320000ull
#define DEP 0x1313580000ull
static void put(uint32_t slot, uint64_t b, uint32_t pitch, uint32_t rows)
{
    const uint32_t v[14] = { (uint32_t)(b >> 8), (pitch / 8u - 1u) * 0x100001u, pitch * rows / 64u - 1u, 0, info(12, 7), 14u };
    ctxn(0x318u + 15u * slot, v, 14);
}
static uint32_t *head, hn, place;
static void next_buf(uint32_t **patch)   /* the buffer at hand ends with the packet that leads to the next one */
{
    m[at] = 0xC0023F00u; m[at + 1] = (uint32_t)(uintptr_t)(m + at + 4); m[at + 2] = (uint32_t)((uint64_t)(uintptr_t)(m + at + 4) >> 32); m[at + 3] = 0x01900000u;
    if (*patch) **patch |= (uint32_t)(m + at + 4 - (*patch + 1)); else hn = at + 4u;
    *patch = m + at + 3; at += 4u;
}
/* 60 buffers of about 1500 dwords; the depth target in the first, the pass from buffer v on (0: none), once more four buffers later, another target of the slot at the end */
static void chain(uint32_t v, uint64_t vel, uint64_t dep)
{
    uint32_t *patch = NULL, total = 0;
    at = 0; head = m; place = 0;
    for (uint32_t b = 0; b < 60u; b++) {
        const uint32_t s = at;
        nop(3);
        if (!b) { ctx(0x010, 3u); ctx(0x014, 0x13000000u); ctx(0x016, (1024u / 8u - 1u) | (1024u / 8u - 1u) << 11); zb(dep, 1); }
        for (uint32_t q = 0; q < 40u + b % 7u; q++) { nop(30); draw(); }
        if (v && (b == v || b == v + 4u)) { put(0, 0x1318f90000ull, 1920, 1088); put(3, vel, 1920, 1088); if (b == v) place = total + at - s; draw(); }
        if (b == 57u) put(3, 0x1308d20000ull, 512, 512);
        nop(9);
        if (b < 59u) next_buf(&patch); else *patch |= (uint32_t)(m + at - (patch + 1));
        total += at - s;
    }
}
static pm4_find_t vkey(void) { pm4_find_t k; memset(&k, 0, sizeof(k)); k.slot = 3; k.fmt = 12; k.num = 7; k.pitch = 239; k.slice = 1920u * 1088u / 64u - 1u; k.readable = rd; k.clock = clk; return k; }
static pm4_find_t zkey(void) { pm4_find_t k; memset(&k, 0, sizeof(k)); k.slot = PM4_FIND_Z; k.fmt = 3; k.pitch = (PITCH / 8u - 1u) | (ROWS / 8u - 1u) << 11; k.readable = rd; k.clock = clk; return k; }
static void part_a(void)
{
    pm4_find_t k;
    chain(30, VEL, DEP);
    k = vkey(); OK(pm4_find_cb(&k, head, hn) == 1 && k.base == VEL && k.at == place && k.dw == place);
    const uint32_t full = k.dw;
    for (uint32_t back = 1; back < full; back += 777u) { k = vkey(); k.skip = place - back; OK(pm4_find_cb(&k, head, hn) == 1 && k.base == VEL && k.at == place && k.dw < back + 1700u); }
    k = vkey(); k.skip = place + 2000u; OK(pm4_find_cb(&k, head, hn) == 1 && k.base == VEL && k.at > place);          /* the second pass of the frame binds the same one */
    k = vkey(); k.skip = place + 9000u; OK(!pm4_find_cb(&k, head, hn) && !k.late);
    k = vkey(); k.stop = place - 5000u; OK(!pm4_find_cb(&k, head, hn) && k.dw < place - 3000u);
    k = vkey(); k.skip = 1u << 30; OK(!pm4_find_cb(&k, head, hn));
    k = zkey(); OK(pm4_find_cb(&k, head, hn) == 1 && k.base == DEP && k.dw < 200u);
    k = vkey(); step = 1; k.until = now_us + 3; OK(!pm4_find_cb(&k, head, hn) && k.late == 1 && k.at > 5000u && k.at <= k.dw); step = 0;
}
"""

REC = r"""
/* ---- recorded: the pages where they lay ---- */
#ifdef _WIN32
#include <windows.h>
static int map_at(uint64_t a, size_t n) { return VirtualAlloc((void *)(uintptr_t)(a & ~0xFFFFull), n + (a & 0xFFFFu), MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE) != NULL || VirtualAlloc((void *)(uintptr_t)a, n, MEM_COMMIT, PAGE_READWRITE) != NULL; }
static double wall(void) { LARGE_INTEGER f, c; QueryPerformanceFrequency(&f); QueryPerformanceCounter(&c); return 1e6 * (double)c.QuadPart / (double)f.QuadPart; }
#else
#include <sys/mman.h>
#include <time.h>
static int map_at(uint64_t a, size_t n) { return mmap((void *)(uintptr_t)a, n, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED, -1, 0) != MAP_FAILED; }
static double wall(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return 1e6 * (double)t.tv_sec + 1e-3 * (double)t.tv_nsec; }
#endif
static uint64_t pg[8192]; static uint32_t npg;
static int has(uint64_t p) { uint32_t a = 0, b = npg; while (a < b) { const uint32_t c = (a + b) / 2u; if (pg[c] < p) a = c + 1u; else b = c; } return a < npg && pg[a] == p; }
static int rrd(const void *p, size_t n, void *u) { (void)u; if (!n) return 1; for (uint64_t q = (uint64_t)(uintptr_t)p >> 14; q <= ((uint64_t)(uintptr_t)p + n - 1u) >> 14; q++) if (!has(q)) return 0; return 1; }
static pm4_frame_t fr;
static int recorded(const char *fn, uint64_t want, uint64_t dep, uint32_t fmt)
{
    static uint8_t b[16384];
    uint64_t hd[3];
    FILE *f = fopen(fn, "rb");
    if (!f || fread(hd, 8, 3, f) != 3) return 1;
    npg = (uint32_t)hd[2];
    if (npg > 8192u || fread(pg, 8, npg, f) != npg) return 1;
    for (uint32_t i = 0; i < npg; i++) { if (((i == 0 || pg[i - 1] >> 2 != pg[i] >> 2)) && !map_at(pg[i] >> 2 << 16, 65536)) { printf("no room at %llx\n", (unsigned long long)pg[i] << 14); return 2; } }
    for (uint32_t i = 0; i < npg; i++) { if (fread(b, 1, 16384, f) != 16384) return 1; memcpy((void *)(uintptr_t)(pg[i] << 14), b, 16384); }
    fclose(f);
    const uint32_t *l = (const uint32_t *)(uintptr_t)hd[0], n = (uint32_t)hd[1];
    memset(&fr, 0, sizeof(fr));
    fr.mode = PM4_SIZES; fr.readable = rrd; fr.uv_on = 1; fr.pic_w = 1920; fr.pic_h = 1080; fr.max_dwords = 8u << 20;
    pm4_frame_begin(&fr); pm4_call_begin(&fr); pm4_walk_entry(&fr, l, n, 0);
    const pm4_uv_t *u = NULL; int two = 0;
    for (uint32_t i = 0; i < fr.nuv; i++) {
        const pm4_uv_t *x = &fr.uv[i];
        printf("  look: colour %u %s %s %ux%u %010llx, %u draws%s, first at dword %u\n", x->slot, pm4_fmt_name(0, x->d.fmt), pm4_num_name(x->d.num), x->w, x->h, (unsigned long long)x->base, x->draws, x->by_draw ? ", overwritten" : "", x->dw);
        if (x->slot == 3u && x->d.fmt == fmt && x->d.num == 7u && x->w == 1920u) { two += u != NULL; if (!u) u = x; }
    }
    OK(!fr.abort && u && !two && u->base == want && !u->by_draw && u->draws >= 8u);
    if (!u) return 1;
    pm4_find_t k; memset(&k, 0, sizeof(k)); k.slot = 3; k.fmt = fmt; k.num = 7; k.pitch = u->cb_pitch; k.slice = u->cb_slice; k.readable = rrd;
    const pm4_find_t k0 = k;
    double t = wall(); OK(pm4_find_cb(&k, l, n) == 1 && k.base == want); t = wall() - t;
    const uint32_t at0 = k.at; printf("  search: from the front %u dwords, %.0f us here", k.dw, t);
    uint32_t dm = 0, miss = 0; double tm = 0;
    for (int d = -60000; d <= 60000; d += 1500) {      /* the pass lay so far from there in the frame before */
        if ((int)at0 + d < 0) continue;
        k = k0; k.skip = (uint32_t)((int)at0 + d) > 8192u ? (uint32_t)((int)at0 + d) - 4096u : 0u;
        t = wall(); const int got = pm4_find_cb(&k, l, n); t = wall() - t;
        OK(!got || k.base == want); miss += !got;
        if (d >= -3000 && d <= 3000) { OK(got); if (k.dw > dm) dm = k.dw; if (t > tm) tm = t; }
    }
    printf(" | from the last place (+- 3000 dwords) at most %u dwords, %.0f us here | not behind the start: %u of 81 places\n", dm, tm, miss);
    memset(&k, 0, sizeof(k)); k.slot = PM4_FIND_Z; k.fmt = 3; k.pitch = 255u | 143u << 11; k.readable = rrd;
    const pm4_rt_t *z = NULL;
    for (uint32_t i = 0; i < fr.nrt; i++) if (fr.rt[i].d.depth && fr.rt[i].w == 1920u && fr.rt[i].h == 1080u && (!z || fr.rt[i].zdraws > z->zdraws)) z = &fr.rt[i];
    OK(pm4_find_cb(&k, l, n) == 1 && z);
    if (z) printf("  depth: the scene's %010llx (%u draws), the search finds %010llx behind %u dwords%s\n", (unsigned long long)z->base, z->zdraws, (unsigned long long)k.base, k.dw, z->base == k.base ? "" : ": another one, the look says no");
    if (fmt == 12u) OK(z && k.base == dep && z->base == dep);
    return 0;
}
int main(int argc, char **argv)
{
    if (argc > 4) { const int r = recorded(argv[1], strtoull(argv[2], NULL, 16), strtoull(argv[3], NULL, 16), (uint32_t)atoi(argv[4])); if (r) printf("not read: %d\n", r); return r || bad; }
    part_a();
    printf("%s\n", bad ? "FAIL" : "ok");
    return bad != 0;
}
"""


B = tv.GV_MAIN[:tv.GV_MAIN.index("int main(")] + r"""
#define VA 0x0a08000000ull
#define NM UV_NAMEF(0u, 7u, 5u)
// two lists; the pass stands `front` blocks of 21 dwords into the second, the scene's depth target near its beginning
static void flists(uint64_t vel, uint64_t dep, uint32_t slot, uint32_t fmt, uint32_t front)
{
    void *l[2]; uint32_t z[2];
    xn = 0; l[0] = xm; for (int q = 0; q < 50; q++) x_nop(20); z[0] = xn * 4u;
    const uint32_t s = xn; l[1] = xm + xn; x_nop(20);
    if (dep) { const uint32_t v[7] = { 3u, 0, (uint32_t)(dep >> 8), 0, (uint32_t)(dep >> 8), 0, (PITCH / 8u - 1u) | (ROWS / 8u - 1u) << 11 }; x_ctx(0x010u, v, 7); }
    for (uint32_t q = 0; q < front; q++) x_nop(20);
    if (vel) { const uint32_t v[14] = { (uint32_t)(vel >> 8), PITCH / 8u - 1u, PITCH * ROWS / 64u - 1u, 0, fmt << 2 | 7u << 8, 14u }; x_ctx(0x318u + 15u * slot, v, 14); }
    for (uint32_t q = 0; q < 300u; q++) x_nop(20);
    z[1] = (xn - s) * 4u;
    vf_submit(2, l, z);
}
static void flook(uint64_t vel, uint64_t dep, uint32_t slot, uint32_t fmt, uint64_t second)
{
    memset(&g_lf, 0, sizeof(g_lf));
    g_lf.draws = 2200;
    for (int i = 0; i < 2; i++) if (i ? second : vel) {
        pm4_uv_t *u = &g_lf.uv[g_lf.nuv++]; g_lf.nuvf++;
        u->base = i ? second : vel; u->size = (uint64_t)PITCH * ROWS * 4u; u->d.fmt = fmt; u->d.num = 7; u->d.pitch = PITCH; u->d.alloc_h = ROWS; u->d.tile = 0; u->w = 1742; u->h = 980;   // as Row() makes the scanner's
        u->slot = slot; u->ncol = 4; u->cb_pitch = PITCH / 8u - 1u; u->cb_slice = PITCH * ROWS / 64u - 1u; u->draws = 142; u->last = 900;
    }
    if (dep) {
        pm4_rt_t *r = &g_lf.rt[g_lf.nrt++]; r->base = dep; r->d = Z.d; r->d.depth = 1; r->d.pitch = PITCH; r->d.alloc_h = ROWS; r->w = 1742; r->h = 980; r->draws = r->zdraws = 600;
        r = &g_lf.rt[g_lf.nrt++]; *r = r[-1]; r->base = dep + 0x4000000u; r->zdraws = 20;    // the readable copy
    }
    g_now += 100000u;
    vf_look(&g_lf, 2, g_vf.seq, 1);
    (void)vf_io(g_now);
}
static void ffresh(void) { fresh("CUSA00001\n"); memset(g_gvf_ord, 0, sizeof(g_gvf_ord)); memset(g_fv, 0, sizeof(g_fv)); memset(g_fv_ev, 0, sizeof(g_fv_ev)); g_fv_trial = -1; g_fv_again = g_fv_after = 0; memset(&g_zv, 0, sizeof(g_zv)); g_uv_znow = NULL; }
static int in_mvc(uint64_t a) { for (int k = 0; k < g_mvc_n; k++) if (g_mvc[k].base == a) return 1; return 0; }
// one frame of the shadow check: 64 cells with a motion of their own around a camera's, dec of the raw value = that motion, or raw that has nothing to do with it
static float g_st[GVF_STATS_FLOATS], g_mot[64][2]; static int g_flat;   // the camera turns to the side alone
static uint32_t g_rs = 1;
static float rnd(void) { g_rs = g_rs * 1664525u + 1013904223u; return (float)(g_rs >> 8) / 16777216.f - .5f; }
enum { RIGHT, FOREIGN, LATE };
static void motion(int kind, int t)
{
    float was[64][2]; memcpy(was, g_mot, sizeof(was));
    const float cx = 60.f * rnd(), cy = 40.f * rnd();
    memset(g_st, 0, sizeof(g_st));
    for (int j = 0; j < 64; j++) {
        g_mot[j][0] = cx + 12.f * rnd(); g_mot[j][1] = g_flat ? rnd() : cy + 10.f * rnd();
        const float *m = kind == LATE ? was[j] : g_mot[j];
        g_st[4 * j] = .02f; g_st[4 * j + 1] = .1f; g_st[4 * j + 2] = 5.f; g_st[4 * j + 3] = .5f;
        g_st[GVF_B1 + 4 * j] = g_mot[j][0] + rnd(); g_st[GVF_B1 + 4 * j + 1] = g_mot[j][1] + rnd();
        g_st[GVF_B1 + 4 * j + 2] = kind == FOREIGN ? .05f * rnd() : m[0] / 1920.f; g_st[GVF_B1 + 4 * j + 3] = kind == FOREIGN ? .05f * rnd() : m[1] / 1080.f;
        g_st[GVF_B2 + 4 * j] = .02f;
    }
    (void)t;
}
static void fitted(int n, int kind) { for (int i = 0; i < n; i++) { motion(kind, i); g_now += 33333u; gv_mvfg_fit(g_st, V.gen); gvf_tick(); } }
static int strict_bits(void) { uint64_t a; uint32_t t[8], b, g; float s; flists(VA, 0, 0, 5, 40); const int ok = gv_mvfg_target(t, &a, &b, &g, &s); const int r = ok ? gv_mvfg_wide_strict() : -1; gv_frame_end(); return r; }
static void named(void) { ffresh(); scene(0); memset(&g_gvf, 0, sizeof(g_gvf)); memset(g_gvf_ord, 0, sizeof(g_gvf_ord)); g_gvf_addr = 0; g_gvf_box.full = 0; g_gvf_bk = 0; g_gvf_bk_gen = ~0u;
    for (int i = 0; i < 3; i++) flook(VA + (uint64_t)i * 0x200000u, 0, 0, 5, 0); }
// checks until the trust: of every `of` one has failed, sure or not, with what the fit makes of the frames; -1: not within n
static int early(int of, int sure, int kind, int n, float dx, float dy)
{
    for (int i = 0; i < n; i++) {
        if (gv_mvfg_trusted(V.gen)) return i;
        motion(kind, i); for (int j = 0; j < 64; j++) { g_st[GVF_B1 + 4 * j + 2] *= 1920.f / dx; g_st[GVF_B1 + 4 * j + 3] *= 1080.f / dy; }
        g_now += 33333u; gv_mvfg_fit(g_st, V.gen); gvf_tick();
        if (of && i % of == of - 1) gv_mvfg_bad(); else { gv_mvfg_good(); if (sure) gv_mvfg_sure(); }
    }
    return gv_mvfg_trusted(V.gen) ? n : -1;
}
static int trust_with(int good_in, int of, int n) { for (int i = 0; i < n; i++) { (void)gv_mvfg_trusted(V.gen); if (i % of < good_in) gv_mvfg_good(); else gv_mvfg_bad(); } return gv_mvfg_trusted(V.gen); }
// what the temporal pass reads, no writer seen, half the size: score 970 (CUSA04529)
#define HALF 0x130a5c8000ull
static void half_size(void)
{
    mv_cand_t *c = &g_mvc[g_mvc_n++];
    memset(c, 0, sizeof(*c));
    c->base = HALF; c->d.fmt = 5; c->d.num = 7; c->d.pitch = 1024; c->d.alloc_h = 544; c->d.tile = 14; c->cap = c->d; c->w = 960; c->h = 540; c->draws = c->zdraws = 20; c->fdraws = 900;
    c->taa = 1; c->late = 1; c->tok = 1; c->score = 970; c->flags = PM4RT_SAMPLED;
    g_taa_boost = 1;
    mvfg_pick();
}
// the first search as it goes: 30 frames a second, a look whenever vf_io asks for one, the check of the canvas on the address and the decode it is given. dx, dy: what the
// raw values are shares of; moves: the target lies elsewhere in every frame of the play. Returns the frames of play until the trust
static uint64_t g_look_at; static uint32_t g_bad_run; static float g_dx = 1920.f, g_dy = 1080.f;
static void sim_frame(uint64_t base, uint32_t fmt, int play)
{
    uint64_t a = 0; uint32_t t[8], b, g; float s;
    flists(base, 0, 3, fmt, 40);
    const int got = gv_mvfg_target(t, &a, &b, &g, &s);
    if (got && play) {
        const int there = a == base && g_dx != 0.f;            // 0: normals, or light, whatever the address
        motion(there ? RIGHT : FOREIGN, 0);
        if (there) for (int j = 0; j < 64; j++) { g_st[GVF_B1 + 4 * j + 2] *= 1920.f / g_dx; g_st[GVF_B1 + 4 * j + 3] *= 1080.f / g_dy; }
        const float ex = V.dec.ax / g_dx - 1.f, ey = V.dec.ay / g_dy - 1.f;
        const int good = there && ex < .3f && ex > -.3f && ey < .3f && ey > -.3f;
        (void)gv_mvfg_trusted(g);
        if (good) { gv_mvfg_good(); g_bad_run = 0; } else { gv_mvfg_bad(); g_bad_run++; }
        if (!gv_mvfg_trusted(g)) gv_mvfg_fit(g_st, g);
        gvf_tick();
        if (g_bad_run >= 15u) { g_bad_run = 0; g_mv_why = 1u | 0x8000u | 600u << 16; gv_mvfg_invalid_gen(g); gv_io_tick(); g_scan_state = 0; }
    }
    gv_frame_end();
    g_now += 33333u;
    const uint32_t every = vf_io(g_now);
    if (every && g_now - g_look_at >= every) { g_look_at = g_now; const uint64_t was = g_now; flook(base, 0, 3, fmt, 0); g_now = was; }
}
static int first_search(uint32_t fmt, int menu, int moves, float dx, float dy)
{
    ffresh(); scene(0); memset(&g_gvf, 0, sizeof(g_gvf)); g_gvf_addr = 0; g_gvf_box.full = 0; g_gvf_bk = 0; g_gvf_bk_gen = ~0u; g_look_at = g_now; g_bad_run = 0; g_dx = dx; g_dy = dy; g_heavy = 1;
    mv_cand_t *c = &g_mvc[g_mvc_n++]; memset(c, 0, sizeof(*c));      // what the scanner took it for in the menu, or in the first frame of the play
    c->base = VA; c->d.fmt = fmt; c->d.num = 7; c->d.pitch = PITCH; c->d.alloc_h = ROWS; c->cap = c->d; c->w = 1742; c->h = 980; c->draws = c->zdraws = c->wdraws = 22; c->fdraws = 900; c->slots = 8; c->score = 40;
    c->taa = fmt == 12u ? V4_TAA : 0; c->flags = PM4RT_SAMPLED; c->samp_ps = 1; if (fmt == 5u) c->score = 100;
    if (fmt == 12u) { pm4_rt_t r; memset(&r, 0, sizeof(r)); r.d.fmt = 12; r.d.num = 7; r.d.pitch = PITCH; r.d.alloc_h = ROWS; r.slot_mask = 0x00Bu; fv_evid(&r); }
    mvfg_pick(); ASSERT(V.ok && V.addr == VA);
    for (int i = 0; i < menu; i++) sim_frame(VA, fmt, 0);
    for (int i = 0; i < 3000; i++) { if (V.ok && gv_mvfg_trusted(V.gen) && uv_is(V.addr)) return i; sim_frame(moves ? VA + (uint64_t)(i % 7 + 1) * 0x200000u : VA, fmt, 1); }
    return -1;
}
int main(int argc, char **argv)
{
    uint64_t a; uint32_t t[8]; float d[4];
    static char keep[1024], first[1024];
    snprintf(g_bb_dir, sizeof(g_bb_dir), "%s", argv[1]);
    // it lies still, tried by its address: a second after the first look the search has found it there too, and it goes by its name. Same memory, same decode
    #define FRAMES_AT(v, n) do { for (int i_ = 0; i_ < (n); i_++) { flists(v, 0, 0, 5, 40); gv_frame_end(); } } while (0)
    #define IS_NAME (V.ok && V.addr == NM && V.wide && V.weak)
    ffresh(); scene(1); ASSERT(V.ok && V.addr == VA && !uv_is(V.addr) && strcmp(V.dec.name, "uv"));
    uint32_t gen = V.gen;
    flook(VA, 0, 0, 5, 0); ASSERT(V.addr == VA && V.gen == gen && g_fv_trial >= 0 && g_vf.on && vf_io(g_now) == 700000u);
    flook(VA, 0, 0, 5, 0); ASSERT(V.addr == VA);                                  // the search has not said anything yet
    FRAMES_AT(VA, 5); flook(VA, 0, 0, 5, 0); ASSERT(IS_NAME && V.gen == gen && !strcmp(V.dec.name, "px*s") && !in_mvc(VA) && in_mvc(NM) && !log_seen("MOVES"));
    flists(VA, 0, 0, 5, 40); ASSERT(target(&a, t, d) && a == VA); gv_frame_end(); scene(1); scene(1); ASSERT(IS_NAME && !in_mvc(VA) && V.gen == gen);
    FAIL_ONE(); ASSERT(IS_NAME && !strcmp(V.dec.name, "uv"));                      // and behind that one the shares of the picture
    // proven at the address before the name was known: the proof, the decode, the generation and the record go along, no frame without it
    ffresh(); scene(1); goods(); for (int i = 0; i < 40; i++) { (void)gv_mvfg_trusted(V.gen); gv_mvfg_good(); } idle();
    ASSERT(gv_mvfg_trusted(V.gen) && V.id && V.addr == VA && has(GMAIN, "mv 0a08000000 fmt 5")); gen = V.gen;
    { const gvw_dec_t was = V.dec; int got0 = 0;
      flook(VA, 0, 0, 5, 0); for (int i = 0; i < 6; i++) { flists(VA, 0, 0, 5, 40); got0 += target(&a, t, d) && a == VA; gv_frame_end(); }
      flook(VA, 0, 0, 5, 0); ASSERT(IS_NAME && V.gen == gen && gv_mvfg_trusted(gen) && V.id && !memcmp(&V.dec, &was, sizeof(was)) && g_vf.fix == VA && has(GMAIN, "mv e0000007000 fmt 5") && !has(GMAIN, "0a08000000 fmt 5"));
      for (int i = 0; i < 20; i++) { flists(VA, 0, 0, 5, 1000); g_clock_step_per_pkt = i % 5 == 3 ? 600 : 0; got0 += target(&a, t, d) && a == VA; g_clock_step_per_pkt = 0; gv_frame_end(); if (i % 7 == 6) scene(1); }
      ASSERT(got0 == 26 && g_vf.late >= 4u && IS_NAME && V.gen == gen);
      // the play begins and it moves: the proof goes on, at the address of each frame, and there is no old one any more
      for (int i = 1; i < 60; i++) { const uint64_t at = VA + (uint64_t)(i % 3 + 1) * 0x200000u; flists(at, 0, 0, 5, 40); ASSERT(target(&a, t, d) && a == at); (void)gv_mvfg_trusted(V.gen); gv_mvfg_good(); gv_frame_end(); if (i % 20 == 0) { flook(at, 0, 0, 5, 0); idle(); } }
      ASSERT(IS_NAME && V.gen == gen && gv_mvfg_trusted(gen) && !g_vf.fix && !V.lost);
      flists(VA, 0, 0, 5, 1000); g_clock_step_per_pkt = 600; ASSERT(!target(&a, t, d)); g_clock_step_per_pkt = 0; gv_frame_end(); }
    // the next start of a record that still has the address: seeded there, lifted with its decode, nothing is searched
    { snprintf(first, sizeof(first), "%s", text_of(GMAIN)); snprintf(keep, sizeof(keep), "%s", first); memcpy(strstr(keep, "mv e0000007000"), "mv 0a08000000", 13);
      memmove(strstr(keep, "mv 0a08000000") + 13, strstr(keep, "mv 0a08000000") + 14, strlen(strstr(keep, "mv 0a08000000") + 14) + 1u);
      strcpy(g_keep_p[0], GMAIN); strcpy(g_keep_t[0], keep); ffresh(); memset(g_keep_p, 0, sizeof(g_keep_p)); idle(); ASSERT(V.ok && V.seeded == 1 && V.addr == VA); gen = V.gen;
      const gvw_dec_t was = V.dec; flook(VA, 0, 0, 5, 0); FRAMES_AT(VA, 5); flook(VA, 0, 0, 5, 0);
      ASSERT(IS_NAME && V.gen == gen && V.seeded == 1 && gv_mvfg_known(gen) && V.dec.ax == was.ax && V.dec.ay == was.ay && has(GMAIN, "mv e0000007000 fmt 5") && !GC.fails); }
    // a look has seen it there and the next one sees it elsewhere: the address is stale at once, also when it was proven there. Its decode is the first one of the name
    ffresh(); scene(1); for (int i = 0; i < 3; i++) FAIL_ONE(); ASSERT(V.addr == VA && V.hyp == 3); { const gvw_dec_t was = V.dec;
      goods(); for (int i = 0; i < 40; i++) { (void)gv_mvfg_trusted(V.gen); gv_mvfg_good(); } idle(); ASSERT(V.id && gv_mvfg_trusted(V.gen)); gen = V.gen;
      flook(VA, 0, 0, 5, 0); flook(VA + 0x200000u, 0, 0, 5, 0); ASSERT(IS_NAME && V.gen != gen && !gv_mvfg_trusted(V.gen) && V.dec.ax == was.ax && V.dec.ay == was.ay && !in_mvc(VA)); }
    // two of its key in a frame, or the search finds another one than the looks: the address stays the way
    ffresh(); scene(1); gen = V.gen; for (int i = 0; i < 4; i++) { FRAMES_AT(VA, 5); flook(VA, 0, 0, 5, VA + 0x3000000u); } ASSERT(V.ok && V.addr == VA && V.gen == gen);
    ffresh(); scene(1); gen = V.gen; for (int i = 0; i < 6; i++) { FRAMES_AT(VA + 0x3000000u, 5); flook(VA, 0, 0, 5, 0); } ASSERT(V.ok && V.addr == VA && V.gen == gen);
    // a target of another size, or overwritten behind its last draw, is not that one
    ffresh(); scene(1); g_mvc[0].w = g_mvc[0].h = 0; V.w = 871; gen = V.gen; for (int i = 0; i < 4; i++) { FRAMES_AT(VA, 5); flook(VA, 0, 0, 5, 0); } ASSERT(V.addr != NM || V.gen != gen);
    // CUSA10249 at 120 Hz: taken by its address in the menu, 45 s of old addresses in the play and two proofs that did not last. And without a menu, lying still, and the
    // shares of the height that only the fit knows (CUSA13801, CUSA18723)
    for (int fmt = 5; fmt <= 12; fmt += 7) for (int menu = 0; menu <= 900; menu += 300) for (int mv = 0; mv < 2; mv++) for (int h = 0; h < 2; h++) {
        const int n = first_search((uint32_t)fmt, menu, mv, h ? -1080.f : 1920.f, h ? -1080.f : 1080.f);
        printf("first search: %s, %2d s of menu, %s, %s: trusted by its name %d frames into the play, '%s'\n", fmt == 5 ? "16_16" : "16_16_16_16", menu / 30, mv ? "moves" : "lies still", h ? "height" : "uv", n, V.dec.name);
        ASSERT(n > 0 && n <= (menu ? 45 : 100) && !strcmp(V.dec.name, h ? "-h" : "uv"));
    }
    for (int mv = 0; mv < 2; mv++) { const int n = first_search(5u, 300, mv, 0.f, 0.f); ASSERT(n < 0 && !has(GMAIN, "mv e0000")); }   // a colour target that holds something else gets a name, and no proof
    // gv.h GV_HAS_SURE: 10 sure checks when the fit speaks strongly for the decode, 30 without that, without sure ones, or with more failed ones than one for three
    { int n;
      named(); idle(); n = early(0, 1, RIGHT, 60, 1920.f, 1080.f); ASSERT(n == 10 && g_tr_fast == 1 && log_seen("and the fit speaks strongly") && !has(GMAIN, "mv e0000"));
      idle(); ASSERT(!has(GMAIN, "mv e0000")); for (int i = 0; i < 20; i++) { gv_mvfg_good(); (void)gv_mvfg_trusted(V.gen); } idle(); ASSERT(has(GMAIN, "mv e0000007000") && !g_tr_fast && gv_mvfg_trusted(V.gen));   // the record waits for the 30th
      named(); n = early(0, 0, RIGHT, 60, 1920.f, 1080.f); ASSERT(n == 30 && !g_tr_fast);
      named(); n = early(0, 1, FOREIGN, 60, 1920.f, 1080.f); ASSERT(n == 30);
      named(); n = early(4, 1, RIGHT, 60, 1920.f, 1080.f); ASSERT(n >= 13 && n <= 14 && g_tr_fast == 1);
      named(); n = early(3, 1, RIGHT, 60, 1920.f, 1080.f); ASSERT(n < 0 || n >= 30);
      // half of the width for the height (CUSA13801, CUSA18723): what moves sideways passes every check, sure ones too. The fit does not speak for it
      for (int k = 0; k < 2; k++) {
          named(); V.dec.ax = -960.f; V.dec.ay = -540.f; strcpy(V.dec.name, "-ndc"); g_flat = k; const uint32_t g0 = V.gen;
          for (int i = 0; i < 29 && V.gen == g0; i++) { ASSERT(!gv_mvfg_trusted(g0)); ASSERT(early(0, 1, RIGHT, 1, -1080.f, -1080.f) < 0 || V.gen != g0); ASSERT(g_gvf_bk < 2u || V.gen != g0); }
          ASSERT(V.gen == g0 || !strcmp(V.dec.name, "-h")); g_flat = 0;
      }
      // too early after all: failed checks count until the 30th good one. Back into the shadow, and then it takes the whole 30
      named(); ASSERT(early(0, 1, RIGHT, 60, 1920.f, 1080.f) == 10 && V.id); gen = V.gen; for (n = 0; n < 40 && gv_mvfg_trusted(gen); n++) gv_mvfg_late_bad();
      ASSERT(n >= 5 && n <= 7 && !V.id && V.gen == gen && g_tr_fast == 2 && log_seen("back into the shadow")); gv_mvfg_late_bad(); ASSERT(early(0, 1, RIGHT, 19, 1920.f, 1080.f) < 0 && early(0, 1, RIGHT, 60, 1920.f, 1080.f) >= 0 && !g_tr_fast);
      gv_mvfg_late_bad(); ASSERT(gv_mvfg_trusted(gen));
      // by an address: only when a look has just seen the game draw there
      for (int k = 0; k < 3; k++) {
          ffresh(); scene(1); memset(&g_gvf, 0, sizeof(g_gvf)); g_gvf_addr = 0; g_gvf_bk = 0; g_gvf_bk_gen = ~0u; V.dec.ax = 1920.f; V.dec.ay = 1080.f; ASSERT(V.addr == VA); g_v_seen_a = 0;
          if (k) { flook(0, 0, 0, 5, 0); pm4_rt_t *r = &g_lf.rt[g_lf.nrt++]; memset(r, 0, sizeof(*r)); r->base = VA; r->d.fmt = 5; r->d.num = 7; r->d.pitch = PITCH; r->d.alloc_h = ROWS; r->w = 1742; r->h = 980; vf_look(&g_lf, 2, g_vf.seq, 1); ASSERT(g_v_seen_a == VA); }
          if (k == 2) g_now += 5000000u;
          n = early(0, 1, RIGHT, 60, 1920.f, 1080.f); ASSERT(n == (k == 1 ? 10 : 30));
      }
      // the io thread was away for some frames: they wait
      named(); g_gvf_busy = 0; for (int i = 0; i < 6; i++) { motion(RIGHT, i); gv_mvfg_fit(g_st, V.gen); } const uint32_t s0 = g_gvf_seen; gvf_tick(); ASSERT(g_gvf_busy == 1u && (g_gvf_seen == s0 + 5u || g_gvf_seen == 5u) && !g_gvf_box.full);
    }
    // three places in three looks: by its name, 'uv' first. What was known by an address is out and no scan brings it back
    ffresh(); scene(1); ASSERT(V.addr == VA && !strstr(V.dec.name, "uv"));
    flook(VA, 0, 0, 5, 0); flook(VA + 0x200000u, 0, 0, 5, 0); flook(VA + 0x400000u, 0, 0, 5, 0);
    ASSERT(V.ok && V.addr == NM && V.wide && V.weak && !strcmp(V.dec.name, "uv") && !in_mvc(VA) && log_seen("by its name from here on"));
    scene(1); scene(1); ASSERT(V.addr == NM && !in_mvc(VA));
    ASSERT(!target(&a, t, d));
    // the address of the frame at hand, the pass wanders through the list, and once jumps far away
    gen = V.gen;
    int got = 0;
    for (int i = 0; i < 300; i++) {
        const uint64_t uv = VA + (uint64_t)(i % 5) * 0x200000u;
        flists(uv, 0, 0, 5, i < 150 ? 1000u + (uint32_t)(i * 7) : 1400u - (uint32_t)(i * 3));
        if (target(&a, t, d)) { got++; ASSERT(a == uv && t[0] == (uint32_t)(uv >> 8) && ((t[1] >> 26) & 15u) == 7u && d[0] == 1920.f && d[1] == 1080.f && d[2] == 0.f); }
        gv_frame_end();
    }
    ASSERT(got == 300 && V.gen == gen);
    // every decode in shares of the picture stands in front of every one in pixels
    { int px = 0; char seen[300] = ""; for (int k = 0; k < 40 && V.ok && V.addr == NM; k++) { strcat(seen, " "); strcat(seen, V.dec.name); if (strstr(V.dec.name, "px")) px = 1; else ASSERT(!px); FAIL_ONE(); } printf("decodes:%s\n", seen); ASSERT(px); }
    // two places in turn, frame by frame: the looks alone would never say it
    ffresh(); scene(0); flook(VA, 0, 0, 5, 0); flook(VA + 0x200000u, 0, 0, 5, 0); ASSERT(g_fv_trial >= 0 && !V.ok);
    for (int i = 0; i < 45; i++) { flists(VA + (i & 1 ? 0x200000u : 0u), 0, 0, 5, 40); gv_frame_end(); }
    flook(VA, 0, 0, 5, 0); ASSERT(V.addr == NM && !in_mvc(VA));
    // proven, stored by its name, there at once in the next start
    goods(); for (int i = 0; i < 40; i++) { (void)gv_mvfg_trusted(V.gen); gv_mvfg_good(); } idle();
    ASSERT(V.addr == NM && has(GMAIN, "mv e0000007000 fmt 5 num 7 w 1742 h 980"));
    snprintf(first, sizeof(first), "%s", text_of(GMAIN));
    strcpy(g_keep_p[0], GMAIN); strcpy(g_keep_t[0], first); ffresh(); memset(g_keep_p, 0, sizeof(g_keep_p)); idle(); (void)vf_io(g_now);
    ASSERT(V.ok && V.seeded && V.addr == NM && g_vf.on); flists(VA + 0x600000u, 0, 0, 5, 40); ASSERT(target(&a, t, d) && a == VA + 0x600000u); gv_frame_end();
    // the record holds it by an address, as older ones do: by its name with the second look, in the file too
    snprintf(keep, sizeof(keep), "%s", first); memcpy(strstr(keep, "mv e0000007000"), "mv 0a08000000", 13);
    memmove(strstr(keep, "mv 0a08000000") + 13, strstr(keep, "mv 0a08000000") + 14, strlen(strstr(keep, "mv 0a08000000") + 14) + 1u);
    strcpy(g_keep_p[0], GMAIN); strcpy(g_keep_t[0], keep); ffresh(); memset(g_keep_p, 0, sizeof(g_keep_p)); idle();
    ASSERT(V.ok && V.seeded && V.addr == VA);
    flook(VA, 0, 0, 5, 0); flook(VA + 0x200000u, 0, 0, 5, 0); flook(VA + 0x400000u, 0, 0, 5, 0);
    ASSERT(V.ok && V.addr == NM && V.seeded && GC.v.ok && GC.v.addr == NM && has(GMAIN, "mv e0000007000 fmt 5") && !has(GMAIN, "0a08000000 fmt 5"));
    // proven at an address although it moves (the memory held the right picture for a while): the looks behind it say so
    ffresh(); scene(1); for (int i = 0; i < 40; i++) { (void)gv_mvfg_trusted(V.gen); gv_mvfg_good(); } ASSERT(V.id && V.addr == VA);
    ASSERT(vf_io(g_now) == 200000u); flook(VA, 0, 0, 5, 0); flook(VA + 0x200000u, 0, 0, 5, 0); flook(VA + 0x400000u, 0, 0, 5, 0);
    ASSERT(V.addr == NM && !gv_mvfg_trusted(V.gen));
    // four channels are colour until the pass detector has named one of that slot
    ffresh(); scene(0); for (int i = 0; i < 5; i++) flook(VA + (uint64_t)i * 0x200000u, 0, 3, 12, 0); ASSERT(!V.ok && !g_mvc_n);
    { pm4_rt_t r; memset(&r, 0, sizeof(r)); r.d.fmt = 12; r.d.num = 7; r.d.pitch = PITCH; r.d.alloc_h = ROWS; r.slot_mask = 0x00Bu; fv_evid(&r); }
    flook(VA, 0, 3, 12, 0); ASSERT(V.ok && V.addr == UV_NAMEF(3u, 7u, 12u) && V.d.fmt == 12u && !strcmp(V.dec.name, "uv"));
    flists(VA + 0x800000u, 0, 3, 12, 900); { uint32_t b, g; float s; ASSERT(gv_mvfg_target(t, &a, &b, &g, &s) && a == VA + 0x800000u && b == PITCH * ROWS * 8u && ((t[1] >> 20) & 63u) == 12u); } gv_frame_end();
    // the order: it takes the trial from a candidate with any score, at once, and no later pick gives it back; a target that is proven stays
    ffresh(); scene(0); half_size(); ASSERT(V.ok && V.addr == HALF && !V.id);
    for (int i = 0; i < 3; i++) flook(VA + (uint64_t)i * 0x200000u, 0, 0, 5, 0);
    ASSERT(V.ok && V.addr == NM && !strcmp(V.dec.name, "uv") && in_mvc(HALF));
    gen = V.gen; for (int i = 0; i < 3; i++) { g_now += 30000000u; mvfg_pick(); ASSERT(V.addr == NM && V.gen == gen); }
    ffresh(); scene(0); half_size(); ASSERT(V.addr == HALF); for (int i = 0; i < 40; i++) { (void)gv_mvfg_trusted(V.gen); gv_mvfg_good(); } ASSERT(V.id);
    for (int i = 0; i < 5; i++) flook(VA + (uint64_t)i * 0x200000u, 0, 0, 5, 0); ASSERT(V.addr == HALF && gv_mvfg_trusted(V.gen));
    // values that have nothing to do with the motion: the trial goes to another one that waits, the decode is kept; with none waiting, or a line that explains something, it goes on
    ffresh(); scene(0); half_size(); ASSERT(V.addr == HALF);
    g_gvf_addr = V.addr; g_gvf.inf = 150u; g_gvf.npts = 400u; g_gvf.r2[0] = .01f; g_gvf.r2[1] = .02f;
    ASSERT(!gvf_nothing() && V.ok);
    ffresh(); scene(1); half_size(); ASSERT(V.ok); { const uint64_t was = V.addr; mvw_set_hyp(was, 2); g_gvf_addr = was; g_gvf.inf = 150u; g_gvf.npts = 400u;
        g_gvf.r2[0] = .01f; g_gvf.r2[1] = .06f; ASSERT(!gvf_nothing()); g_gvf.r2[1] = .02f; g_gvf.inf = 119u; ASSERT(!gvf_nothing()); g_gvf.inf = 120u;
        ASSERT(gvf_nothing() && !V.ok); mvfg_pick(); ASSERT(V.ok && V.addr != was && mvw_hyp(was) == 2 && in_mvc(was) && !mvw_dead(was));
        // and round again when the other one has nothing to say either
        g_gvf_addr = V.addr; g_gvf.inf = 150u; g_gvf.npts = 400u; g_gvf.r2[0] = g_gvf.r2[1] = 0.f; ASSERT(!gvf_nothing()); g_now += 61000000u; ASSERT(gvf_nothing()); mvfg_pick(); ASSERT(V.addr == was && V.hyp == 2); }
    // the time is up in one frame: no address there, the target and its proof stay, and the next frame has it again
    ffresh(); scene(1); for (int i = 0; i < 3; i++) flook(VA + (uint64_t)i * 0x200000u, 0, 0, 5, 0); ASSERT(V.addr == NM);
    for (int i = 0; i < 40; i++) { (void)gv_mvfg_trusted(V.gen); gv_mvfg_good(); } ASSERT(gv_mvfg_trusted(V.gen)); gen = V.gen;
    for (int i = 0; i < 20; i++) {
        flists(VA + (uint64_t)i * 0x100000u, 0, 0, 5, 1000); g_clock_step_per_pkt = i % 5 == 3 ? 600 : 0;
        const int have = target(&a, t, d); g_clock_step_per_pkt = 0;
        ASSERT(have == (i % 5 != 3) && (!have || a == VA + (uint64_t)i * 0x100000u)); gv_frame_end();
    }
    ASSERT(g_vf.late == 4u && V.gen == gen && gv_mvfg_trusted(gen) && !g_vf.nohit);
    // the fit speaks for a decode: the canvas is told, and two good checks for a bad one are trust; without it they are not, nor is one for one
    named(); ASSERT(V.addr == NM && !strcmp(V.dec.name, "uv") && strict_bits() == (2 | 16)); ASSERT(!trust_with(3, 4, 80));
    named(); fitted(12, RIGHT); ASSERT(g_gvf_bk == 2u && g_gvf_bk_gen == V.gen && strict_bits() == (2 | 8 | 16) && !strcmp(V.dec.name, "uv")); ASSERT(trust_with(3, 4, 80));
    named(); fitted(12, RIGHT); ASSERT(!trust_with(1, 2, 200));
    ASSERT(g_gvf_lag.n >= 32u && g_gvf_lag.e[0] * 4. < g_gvf_lag.e[1] && g_gvf_lag.e[0] * 4. < g_gvf_lag.e[2]);       // the vectors of the same frame
    // values that have nothing to do with the motion never get its word, and a target whose memory changes loses it within 32 frames
    named(); fitted(200, FOREIGN); ASSERT(g_gvf_bk == 0u && strict_bits() == (2 | 16));
    named(); fitted(40, RIGHT); ASSERT(g_gvf_bk == 2u); fitted(32, FOREIGN); ASSERT(!g_gvf_bk && !(strict_bits() & 8));
    named(); fitted(40, RIGHT); ASSERT(g_gvf_bk == 2u); memset(g_st, 0, sizeof(g_st)); for (int i = 0; i < 240; i++) { gv_mvfg_fit(g_st, V.gen); gvf_tick(); } ASSERT(g_gvf_bk == 2u); gv_mvfg_fit(g_st, V.gen); gvf_tick(); ASSERT(!g_gvf_bk);
    // vectors of the frame before: said by the line for it
    named(); fitted(12, RIGHT); { const uint32_t g0 = V.gen; memset(&g_gvf_lag, 0, sizeof(g_gvf_lag)); for (int i = 0; i < 6; i++) { motion(LATE, i); gvf_lag(g_st, 100u + (uint32_t)i); } ASSERT(V.gen == g0); }
    ASSERT(g_gvf_lag.n >= 32u && g_gvf_lag.e[1] * 4. < g_gvf_lag.e[0]);
    // ended before the fit knew it: back, once. Ended with the fit behind it: it stays out
    named(); ASSERT(!strcmp(V.dec.name, "uv")); FAIL_ONE(); ASSERT(V.addr == NM && !strcmp(V.dec.name, "-uv"));
    fitted(1, RIGHT); ASSERT(g_gvf_addr == NM && g_gvf.excl); fitted(12, RIGHT); ASSERT(V.ok && V.addr == NM && !strcmp(V.dec.name, "uv") && g_gvf_bk == 2u);
    FAIL_ONE(); ASSERT(V.ok && strcmp(V.dec.name, "uv")); { const uint32_t g0 = V.gen; fitted(60, RIGHT); ASSERT(V.gen == g0 && strcmp(V.dec.name, "uv")); }
    // by an address never again: with the rows of its T#, or known in the slot of a later pass alone, also when every decode of the name has failed
    named(); for (int k = 0; k < 40 && V.ok && V.addr == NM; k++) FAIL_ONE(); ASSERT(!in_mvc(NM));
    for (int kind = 0; kind < 3; kind++) {
        frame_new(900u, 40u);
        row_t z = Row(0x0a00000000ull, 1, 3, 7, 1742u, 980u, PITCH, ROWS, 300u, PM4RT_SAMPLED), v = Row(VA + (uint64_t)kind * 0x200000u, 0, 5, 7, 1742u, 980u, PITCH, kind ? ROWS : ROWS - 44u, 300u, PM4RT_SAMPLED);
        if (kind == 0) v.flags |= PM4RT_TSONLY; else v.slots = 1u << kind;
        one_row(&z, 940u); one_row(&v, 940u); scan_done();
        ASSERT(!in_mvc(v.base) && (!V.ok || V.addr != v.base));
    }
    { pm4_desc_t e; memset(&e, 0, sizeof(e)); e.fmt = 5; e.num = 7; e.pitch = PITCH; e.alloc_h = ROWS; ASSERT(!fv_fixed(0x0b00000000ull, &e, 2u)); e.pitch = 1024; ASSERT(!fv_fixed(VA, &e, 0u)); }   // another target is
    // one like the moving target that lies still in another slot: in the check it is judged as among the candidates, so it is not thrown out of the check
    // and picked again for good (CUSA10213). Seen as a texture only, it goes out of both
    for (int tex = 0; tex < 2; tex++) {
        ffresh(); scene(1); for (int i = 0; i < 5; i++) flook(VA + (uint64_t)i * 0x200000u, 0, 0, 5, 0); ASSERT(V.addr == NM && g_mvc_n > 0 && g_mvc_n < MV_NC);
        const uint64_t still = 0x0c00000000ull; const int k = g_mvc_n++;
        g_mvc[k] = g_mvc[0]; g_mvc[k].base = still; g_mvc[k].d.fmt = 5; g_mvc[k].d.num = 7; g_mvc[k].d.pitch = PITCH; g_mvc[k].d.alloc_h = ROWS;
        g_mvc[k].slots = tex ? 0u : 1u << 1; g_mvc[k].wdraws = tex ? 0u : 300u;
        V.d = g_mvc[k].d; V.addr = still; V.ok = 1; const uint32_t g0 = V.gen;
        for (int i = 0; i < 3; i++) fv_drop_fixed();
        ASSERT(in_mvc(still) == !tex && V.ok == !tex && (tex || V.gen == g0));
    }
    // two of one kind in a frame: which one the search would find is not known
    ffresh(); scene(0); for (int i = 0; i < 6; i++) flook(VA + (uint64_t)i * 0x200000u, 0, 0, 5, VA + 0x3000000u); ASSERT(!V.ok);
    // the depth target of the same frames
    ffresh(); scene(1); ASSERT(Z.ok && Z.w == 1742u);
    const uint64_t za = Z.addr; uint32_t zb, zg; int zr; uint32_t zgen = Z.gen;
    flists(VA, za + 0x500000u, 0, 5, 300); ASSERT(gv_zfg_target(t, &a, &zb, &zr, &zg) && a == za); gv_frame_end();
    for (int i = 0; i < 3; i++) flook(VA + (uint64_t)i * 0x200000u, za + (uint64_t)i * 0x40000u, 0, 5, 0);
    ASSERT(!g_zv.on && g_zv.trial && log_seen("DEPTHFIND the depth target 1742x980"));
    flists(VA, za + 0x500000u, 0, 5, 300); ASSERT(gv_zfg_target(t, &a, &zb, &zr, &zg) && a == za); gv_frame_end();      // not before a look agrees
    flook(VA, za + 0x500000u, 0, 5, 0); ASSERT(g_zv.on && !g_zv.trial);
    for (int i = 0; i < 20; i++) { flists(VA, za + (uint64_t)i * 0x80000u, 0, 5, 300); ASSERT(gv_zfg_target(t, &a, &zb, &zr, &zg) && a == za + (uint64_t)i * 0x80000u && t[0] == (uint32_t)(a >> 8)); gv_frame_end(); }
    flists(VA, 0, 0, 5, 300); ASSERT(!gv_zfg_target(t, &a, &zb, &zr, &zg)); gv_frame_end();          // not in this frame: no depth, not that of another
    ASSERT(Z.gen == zgen && Z.addr == za);
    // the search finds another one than the scene's: it stays with the address
    ffresh(); scene(1);
    for (int i = 0; i < 3; i++) flook(VA + (uint64_t)i * 0x200000u, za + (uint64_t)i * 0x40000u, 0, 5, 0);
    for (int i = 0; i < 2; i++) { flists(VA, za + 0x900000u, 0, 5, 300); gv_frame_end(); flook(VA, za + 0x500000u, 0, 5, 0); }
    ASSERT(!g_zv.on && !g_zv.trial && !g_vf.zon && log_seen("DEPTHFIND off")); flists(VA, za + 0x500000u, 0, 5, 300); ASSERT(gv_zfg_target(t, &a, &zb, &zr, &zg) && a == za); gv_frame_end();
    printf("all checks passed\n");
    return 0;
}
""".replace("int main(int argc", tv.GV_MAIN[tv.GV_MAIN.index("    #define FAIL_ONE()"):].split("\n")[0].strip() + "\nint main(int argc", 1)

BROKEN = [
    ("any size", "!((k->reg[CB_PITCH] ^ k->pitch) & 0x7FFu) &&\n           !((k->reg[CB_SLICE] ^ k->slice) & 0x3FFFFFu)", "1"),
    ("the place is that of the buffer alone", "#define FIND_AT() (was + (uint32_t)(st[0].p - seg))", "#define FIND_AT() ((uint32_t)(st[0].p - seg))"),
    ("nothing is left out", "if (sz < 4u || was + sz > k->skip) break;", "break;"),
    ("a hop too far", "was + sz > k->skip", "was > k->skip"),
    ("the stop is not kept", "if (k->stop && was >= k->stop) return 0;", ""),
    ("any depth target", "((k->reg[CTX_DB_DEPTH_SIZE - CTX_DB_Z_INFO] ^ k->pitch) & 0x3FFFFFu)", "0"),
]
GV_BROKEN = [
    ("velfind.h", "looks do not count", "if (!v->moves && d >= FV_MOVES) v->moves = 1;", ""),
    ("velfind.h", "two of a kind are taken", "if (two || v->other >= 2u) {", "if (0) {"),
    ("velfind.h", "any four channels", "    if (u->d.fmt == 5u) return 1;", "    return 1;"),
    ("gv.c", "early without the fit", "if (!whole && backed && V.wide", "if (!whole && V.wide"),
    ("gv.c", "early at any address", "        fast = uv_is(V.addr) ||", "        fast = 1 ||"),
    ("gv.c", "early whatever fails", "nsure >= GV_FAST_SURE && nbad * 3u <= ngood)", "nsure >= GV_FAST_SURE)"),
    ("gv.c", "early for good", "        if (nbad * 2u <= ngood) return 1;", "        return 1;"),
    ("gv.c", "unsure ones are enough", "nsure >= GV_FAST_SURE", "ngood >= GV_FAST_SURE"),
    ("velfind.h", "what lies still has no name", "if (((mine && b == u->base) || gone) && fv_lift(u, f->draws)) {", "if (0) {"),
    ("velfind.h", "named without the word of the search", "((mine && b == u->base) || gone)", "(mine || gone)"),
    ("velfind.h", "no address when the time is up", "? g_vf.fix : g_vf.now;", "? 0u : g_vf.now;"),
    ("velfind.h", "the old address when it has moved", "    if (hit && hit != g_vf.fix) g_vf.fix = 0;\n", ""),
    ("gv.c", "the proof is thrown away", "    const int here = old == u->base, id", "    const int here = 0, id"),
    ("gv.c", "a stale proof is kept", "    const int here = old == u->base, id", "    const int here = 1, id"),
    ("gv.c", "the record keeps the address", "        GC.v.addr = name; GC.v.alloch", "        GC.v.alloch"),
    ("gv.c", "scans bring the address back", "|| fv_fixed(r->base, &r->d, r->flags & PM4RT_TSONLY ? 0u : r->slot_mask)) continue;", ") continue;"),
    ("gv.c", "the check forgets the slot", "vs = g_mvc[k].slots;", "vs = 0u;"),
    ("gv.c", "a score comes first", "if (u >= 0 && !named && (b < 0", "if (u >= 0 && (b < 0"),
    ("velfind.h", "it waits for the trial of another", "if (!V.ok || u->d.num == 7u) mvfg_pick();", "if (!V.ok) mvfg_pick();"),
    ("gv.c", "the fit is not heard", "const uint32_t bk = g_gvf_seen - at > 240u ? 0u : (uint32_t)gvfit_backs(&g_gvf, &V.dec);", "const uint32_t bk = 0;"),
    ("gv.c", "no decode comes back", "else if (!r && !bk) r = gvfit_return(&g_gvf, &d);", ""),
    ("gvfit.c", "any line speaks for it", "if (!f->detx || !f->dety || f->nin[0] < GVF_MIN_PTS || f->nin[1] < GVF_MIN_PTS) return 0;", "return 2;"),
    ("gvfit.c", "one that failed with the fit comes back too", "|| (f->spent & (1u << i)) ||", "||"),
    ("gv.c", "the rows of the T# tell it apart", "> 64u || (v->name", "> 0u || (v->name"),
    ("gv.c", "pixels first", "if (c->taa == UV_TAA && c->d.num == 7u) fv_order(h, nh);", ""),
    ("gv.c", "the depth stays where it was", "if (zv_name(&d, w, h) && !(a = g_uv_znow ? g_uv_znow() : 0u)) return 0;", ""),
]


def build(name: str, edit=None) -> pathlib.Path:
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    t = (SRC / "pm4scan.c").read_text(encoding="utf-8", errors="replace")
    if edit:
        assert t.count(edit[1]) == 1, edit
        t = t.replace(edit[1], edit[2])
    (d / "pm4scan.c").write_text(t, encoding="utf-8")
    (d / "t.c").write_text("#include <stdarg.h>\n" + A + REC, encoding="utf-8")
    exe = d / "t.exe"
    subprocess.run(host_cc.cmd("-O2", "-Wall", "-Wno-unused-function", "-Wno-unused-variable", "-I", str(d), "-I", str(SRC), str(d / "t.c"), "-o", str(exe)), check=True)
    return exe


def recorded(exe: pathlib.Path) -> bool:
    where = os.environ.get("VCFG_ATLAS_DUMP", "")
    try:
        import numpy as np
    except ImportError:
        np = None
    files = [f for d in where.split(os.pathsep) if d for f in sorted(pathlib.Path(d).glob("*.npz"))]
    if not files or np is None:
        print("SKIPPED: the recorded frames, needs numpy and their folder in VCFG_ATLAS_DUMP")
        return True
    ok = True
    for fn in files:
        z = np.load(fn)
        r = json.loads(str(z["meta"]))["result"] if "meta" in z.files else {}
        txt = fn.with_suffix(".txt")   # the passes of the frame as the debugger read them
        hit = re.search(r"@3 ([0-9a-f]+) (16_16(?:_16_16)?) FLOAT 1920x1080", txt.read_text(encoding="utf-8", errors="replace")) if txt.exists() else None
        if not hit or not r.get("depth") or len(r["subs"]) != 1:
            continue
        zd = r["depth"][0]
        want, dep, fmt = hit[1], zd if isinstance(zd, str) else f"{zd:x}", 12 if len(hit[2]) > 5 else 5
        o = np.argsort(z["pages"])
        o = o[z["pages"][o] < 1 << 29]   # a word that looked like a table's address
        f = OUT / f"{fn.stem}.bin"
        with open(f, "wb") as h:
            np.array([r["subs"][0][0], r["subs"][0][1], len(o)], "<u8").tofile(h)
            z["pages"][o].astype("<u8").tofile(h)
            z["data"].reshape(-1, 16384)[o].tofile(h)
        p = subprocess.run([str(exe), str(f), want, dep, str(fmt)], capture_output=True, text=True, timeout=120)
        print(f"C {fn.parent.name} {fn.stem}:\n{p.stdout.rstrip()}")
        ok &= p.returncode == 0
        f.unlink()
    return ok


def main() -> int:
    exe = build("real")
    r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    print(r.stdout[-2000:], end="")
    ok = r.returncode == 0
    for i, e in enumerate(BROKEN):
        try:
            rc = subprocess.run([str(build(f"broken{i}", e))], capture_output=True, timeout=20).returncode
        except subprocess.TimeoutExpired:
            rc = 1
        if rc == 0:
            print(f"FAIL: broken copy '{e[0]}' passes")
            ok = False
    import shutil
    import test_scene_size as sz
    row = sz.MAIN[sz.MAIN.index("static row_t Row("):sz.MAIN.index("// a scene of w x h in pitch")]
    keep = sz.MAIN[sz.MAIN.index("#define GMAIN "):sz.MAIN.index("// the size changes in the running game")]
    body = sz.c_frames(json.loads(sz.FRAMES.read_text(encoding="utf-8"))[:1]) + sz.FEED + row + keep + B
    print(sz.driver(ROOT, "velfloat", body).strip()[-400:])
    for i, (f, what, old, new) in enumerate(GV_BROKEN):
        tree = OUT / f"tree{i}"
        shutil.rmtree(tree, ignore_errors=True)
        shutil.copytree(SRC, tree / "classic" / "source")
        shutil.copytree(ROOT / "overlay", tree / "overlay")
        p = tree / "classic" / "source" / f
        t = p.read_bytes().decode("utf-8")
        assert t.count(old) == 1, (what, t.count(old))
        p.write_bytes(t.replace(old, new).encode("utf-8"))
        try:
            import contextlib
            import io
            with contextlib.redirect_stdout(io.StringIO()):
                sz.driver(tree, f"velfloat_broken{i}", body)
            print(f"FAIL: broken copy '{what}' passes")
            ok = False
        except (SystemExit, AssertionError, subprocess.CalledProcessError):
            pass
        shutil.rmtree(tree, ignore_errors=True)
    ok &= recorded(exe)
    print("test_velfloat:", f"OK, {len(BROKEN) + len(GV_BROKEN)} broken copies fail" if ok else "FAIL")
    return not ok


if __name__ == "__main__":
    sys.exit(main())
