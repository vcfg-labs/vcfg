#!/usr/bin/env python3
"""scan_heavy: the light walk of a heavy frame and the velocity in a four-channel target (pm4scan.c, gv.c).

The frame of CUSA10249 in play, as a synthetic one of the same shape: 2400 draws, 100 dispatches, 160k dwords in about 170
chained buffers that are cut at other packets in every frame, the draw counts drift, the velocity is slot 3 of a G-buffer of
six colour targets and Z, one compute dispatch near the end reads it. A model clock charges the console's rates (0.032 us a
dword, 2.5 us an event, 19 us a table, 0.5 us a memory check).

A. pm4scan.c
   A1 the scan of today (jump resume by buffer number) does not get through, nearly always 'frame structure changed'
   A2 the light walk ends DONE in a few pieces, no piece over the budget of today, the velocity found in every run; the list
      at the top, as a nested list beside another one, in the second submit call, as one buffer of 160k dwords
   A3 what looks alike is refused; a two-channel velocity in the event leaves it to the detector of before; a resolve draw
   A7 a 16_16 velocity whose memory another target uses too: whole at the end only when nothing is written over it behind the pass
   A8 the looks along the list at the start and the end of a piece have a time of their own
   A9 the size of a target: windows and single smaller draws do not change it, dynamic resolution does
   A4 a frame of another kind at the resume: the scan starts over and ends
   A5 the switches off: the walk is the one of before, row by row and in its cost
   A6 broken copies of pm4scan.c, each caught by A2 / A3
B. gv.c, whole: probe_tick, the walk at the flip, the candidates, the pick (driver of test_searchmode)
   (H1) a heavy title: normal scan, light walk in the pause after it, TRY of the 16_16_16_16 target with the usual decodes
   (H2) the file scan_heavy 'off': none of it
   B3 a title with a 16_16 velocity: the log and the decisions with and without the file are the same
   (H4) a 16_16 candidate that comes later takes the trial from the four-channel one at once, the scans keep their pace
   (H5) every decode of the four-channel target fails: no give-up, no ban in gvcache, the search goes on
   (H7, H8) ALIASED: overwritten behind the temporal pass = a line and no candidate, only before it = a candidate
   (H9) overwritten since its own last draw = refused; the last of two targets at one address counts
   (HA) no light walk where a normal scan has a candidate; (HB) an address that never stays gets no trial
   (HC) a search that ran out twice in play is over for this version, one in a menu does not count
   (H6) its address moves: the next light walk follows; the decode proven before is tried first
C. the recorded frame itself, when VCFG_FRAME_DUMP names the folder that holds it
"""
import importlib.util
import os
import pathlib
import re
import subprocess

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "scan_heavy"


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


taa = load("test_taa")
taa.OUT = OUT

A_C = r"""
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#include "pm4scan.c"
extern void exit(int);
#define ASSERT(c) do { if (!(c)) { printf("ASSERT FAILED line %d: %s\n", __LINE__, #c); exit(1); } } while (0)
#define P3(op, n) ((3u << 30) | ((((uint32_t)(n)) & 0x3FFFu) << 16) | ((uint32_t)(op) << 8))
#define NLIN (1u << 18)
static uint32_t lin[NLIN], nlin, pk[1 << 16], npk;          /* the packets of the frame in order */
static uint32_t arena[NLIN + 65536], top[256], side[256];   /* ... and cut into buffers */
static uint32_t tb[4000 * 128], ntb;
static pm4_frame_t F, G, ACC;
static pm4_frame_t *cur = &F;
static uint64_t ntab, nchk;
static int in(const void *p, size_t n, const void *a, size_t an) { return (const char *)p >= (const char *)a && (const char *)p + n <= (const char *)a + an; }
static int rd(const void *p, size_t n, void *u)
{
    (void)u; nchk++;
    return in(p, n, lin, sizeof(lin)) || in(p, n, arena, sizeof(arena)) || in(p, n, top, sizeof(top)) || in(p, n, side, sizeof(side)) || in(p, n, tb, sizeof(tb));
}
static int fresh(const void *p, size_t n, void *u) { ntab++; return rd(p, n, u); }
static uint64_t clk(void *u)
{
    (void)u;
    uint32_t ev = cur->draws + cur->dispatches - (cur->jumped ? cur->rs_jd + cur->rs_jdisp : 0u);
    return 1000u + (cur->dwords * 32u + ev * 2500u + (uint32_t)ntab * 19000u + (uint32_t)nchk * 500u) / 1000u;
}
static uint32_t sd = 1;
static uint32_t rnd(uint32_t n) { sd = sd * 1103515245u + 12345u; return n ? ((sd >> 16) & 0x7FFFu) % n : 0u; }
static void pkt(void) { pk[npk++] = nlin; }
static void ctx(uint32_t r, uint32_t v) { pkt(); lin[nlin++] = P3(0x69, 1); lin[nlin++] = r; lin[nlin++] = v; }
static void nop(uint32_t body) { pkt(); lin[nlin++] = P3(0x10, body - 1u); for (uint32_t i = 0; i < body; i++) lin[nlin++] = 0; }
static void ud(uint32_t r, const uint32_t *t)
{
    uint64_t a = (uint64_t)(uintptr_t)t;
    pkt(); lin[nlin++] = P3(0x76, 2); lin[nlin++] = r; lin[nlin++] = (uint32_t)a; lin[nlin++] = (uint32_t)(a >> 32);
}
static void draw(void) { pkt(); lin[nlin++] = P3(0x2D, 1); lin[nlin++] = 3; lin[nlin++] = 2; }
static void disp(void) { pkt(); lin[nlin++] = P3(0x15, 3); lin[nlin++] = 240; lin[nlin++] = 135; lin[nlin++] = 1; lin[nlin++] = 1; }
static void cb(int s, uint64_t b, uint32_t f, uint32_t n)
{
    uint32_t o = 0x318u + 15u * (uint32_t)s;
    ctx(o, (uint32_t)(b >> 8)); ctx(o + 1, 239u); ctx(o + 2, 1920u * 1088u / 64u - 1u); ctx(o + 4, (f << 2) | (n << 8)); ctx(o + 5, 14u);
}
static int once = 0;   /* CB_COLOR_CONTROL at the start of the frame only */
static void mask(uint32_t m) { if (!once || !nlin) ctx(0x202, 1u << 4); ctx(0x08E, m); ctx(0x08F, m); }
static void zb(uint64_t b, int test, int write, uint32_t pitch)
{
    ctx(0x010, test ? 3u : 0u); ctx(0x014, (uint32_t)(b >> 8)); ctx(0x016, (pitch / 8u - 1u) | (135u << 11)); ctx(0x200, (test ? 2u | (3u << 4) : 0u) | (write ? 4u : 0u));
}
static uint32_t *table(void) { uint32_t *t = &tb[128u * ntb++]; ASSERT(ntb <= 4000u); memset(t, 0, 512); return t; }
static void ts(uint32_t *t, uint64_t b, uint32_t f, uint32_t n, uint32_t w, uint32_t h)
{
    t[0] = (uint32_t)(b >> 8); t[1] = (uint32_t)((b >> 40) & 0x3Fu) | (f << 20) | (n << 26);
    t[2] = (w - 1u) | ((h - 1u) << 14); t[3] = (14u << 20) | (9u << 28); t[4] = (w - 1u) << 13;
}
#define A_(k)  (0x1300000000ull + ((uint64_t)(k) << 24))
#define Z0     A_(1)
#define SHADOW A_(2)
#define GB(s)  A_(3 + (s))    /* slot 3 = the velocity */
#define VEL4   GB(3)
#define COL    A_(12)
#define H0     A_(13)
#define H1     A_(14)
#define UIT    A_(15)
#define VEL2   A_(16)
#define MATT   A_(17)
enum { TRUE_ = 0, TWO_G, HIST_LATER, NO_Z, Z_HALF, ONE_HIST, HIST_SMALL, TWO_CT, NO_ZTEST, FEW, WITH_2CH, GB_EVENT, PS_RESOLVE, NKIND };
static const char *kname[NKIND] = { "the frame", "two four-channel G-buffer targets in the event", "a draw writes the history later",
    "no depth in the event", "depth of another size", "one history", "histories smaller than the target", "written with two colour targets",
    "written without a depth test", "written by four draws", "a 16_16 velocity in the event", "read by a G-buffer draw only", "a resolve draw" };
static int kind = 0, drift = 0;
/* who else uses the memory of the 16_16 velocity, and when: before the G-buffer, behind the temporal pass, there a DMA; the velocity is drawn first and
   overwritten before the pass, which still has it in its table; it is drawn last, after the other one */
enum { O_NONE = 0, O_BEFORE, O_BEHIND, O_DMA, O_STALE, O_DRAWN, NOVER };
static int over = 0;
static uint32_t cnt(uint32_t n) { uint32_t k = drift ? n / (uint32_t)drift : 0u; return n - k + rnd(2u * k); }   /* n -+ 1 / drift */
static void mat(uint32_t r) { uint32_t *t = table(); ts(t, MATT + ((uint64_t)ntb << 16), 10, 0, 1024, 1024); ts(t + 8, MATT + ((uint64_t)ntb << 16) + 0x8000, 10, 0, 1024, 1024); ud(r, t); }
static void frame(void)
{
    uint32_t n;
    nlin = npk = ntb = 0;
    mask(0); zb(Z0, 1, 1, 1920);
    n = cnt(380); for (uint32_t i = 0; i < n; i++) { mat(0x0C); nop(40); draw(); }
    zb(SHADOW, 1, 1, 1536);
    n = cnt(1370); for (uint32_t i = 0; i < n; i++) { if (i % 3u == 0u) mat(0x0C); nop(44); draw(); }
    for (int i = 0; i < 40; i++) { mat(0x240); nop(60); disp(); }
    zb(Z0, 0, 0, 1920); mask(0xF); cb(0, COL, 12, 7); { uint32_t *t = table(); ts(t, Z0, 4, 7, 1920, 1080); ud(0x0C, t); } draw();
    if (over) { uint32_t *q = table(); ts(q, VEL2, 5, 7, 1920, 1080); ud(0x240, q); disp();   /* the frame before is read here: the row is there before the overwrite */
        if (over == O_STALE) { zb(Z0, 0, 0, 1920); mask(0xF); cb(0, VEL2, 5, 7); mat(0x0C); draw(); draw(); }
        zb(Z0, 0, 0, 1920); mask(0xF); cb(0, VEL2 + (over == O_DRAWN ? 0 : 0x100000), over == O_DRAWN ? 5 : 10, 0); mat(0x0C); draw(); draw();
        if (over == O_DRAWN) { cb(0, VEL2 + 0x100000, 10, 0); mat(0x0C); draw(); cb(0, VEL2, 5, 7); mat(0x0C); draw(); draw(); } }
    /* the G-buffer */
    mask(kind == TWO_CT ? 0xF00Fu : 0xFFFFFF);
    cb(0, GB(0), 12, 4); cb(1, GB(1), 12, 4); cb(2, GB(2), 1, 4); cb(3, VEL4, 12, 7); cb(4, GB(4), kind == TWO_G ? 12 : 6, 7); cb(5, GB(5), 6, 7);
    zb(Z0, kind != NO_ZTEST, 0, 1920);
    n = kind == FEW ? 4u : cnt(370); for (uint32_t i = 0; i < n; i++) {
        if (i % 40u == 0u) { ctx(0x318u + 45u, (uint32_t)(VEL4 >> 8)); }   /* some buffers set it again, most do not */
        mat(0x0C); nop(90); draw(); }
    uint32_t *t = table();
    ts(t + 16, H1, 12, 7, 1920, 1080); ts(t + 24, COL, 12, 7, 1920, 1080); ts(t + 32, COL + 0x800000, 6, 7, 1920, 1080);
    ts(t + 40, Z0, 4, 7, 1920, 1080); ts(t + 48, Z0 + 0x800000, 4, 7, 1920, 1080); ts(t + 56, GB(2), 1, 4, 1920, 1080);
    ts(t + 64, H0, 12, 7, 1920, 1080); ts(t + 72, VEL4, 12, 7, 1920, 1080);
    if (kind == TWO_G) ts(t + 80, GB(4), 12, 7, 1920, 1080);
    if (kind == NO_Z) { memset(t + 40, 0, 64); }
    if (kind == Z_HALF) { ts(t + 40, Z0, 4, 7, 960, 540); ts(t + 48, Z0 + 0x800000, 4, 7, 960, 540); }
    if (kind == ONE_HIST) memset(t + 64, 0, 32);
    if (kind == HIST_SMALL) { ts(t + 16, H1, 12, 7, 960, 540); ts(t + 64, H0, 12, 7, 960, 540); }
    if (kind == WITH_2CH) ts(t + 80, VEL2, 5, 7, 1920, 1080);
    if (kind == GB_EVENT) { ud(0x0C, t); draw(); }
    zb(Z0, 0, 0, 1920); mask(0xF); cb(0, COL + 0x400000, 6, 7);
    for (int i = 0; i < 30; i++) { mat(0x240); nop(60); disp(); mat(0x0C); nop(20); draw(); }
    if (kind == PS_RESOLVE) { cb(0, UIT, 10, 0); ud(0x0C, t); draw(); }
    else if (kind != GB_EVENT) { ud(0x240, t); disp(); }
    mask(0xFF); cb(0, COL, 12, 7); cb(1, VEL4, 12, 7); zb(Z0, 1, 0, 1920);
    for (int i = 0; i < 7; i++) { mat(0x0C); nop(40); draw(); }
    if (kind == HIST_LATER) { zb(Z0, 0, 0, 1920); mask(0xF); cb(0, H0, 12, 7); mat(0x0C); draw(); }
    if (over == O_BEHIND) { zb(Z0, 0, 0, 1920); mask(0xF); cb(0, VEL2 + 0x100000, 10, 0); mat(0x0C); draw(); }
    if (over == O_DMA) { uint64_t d = VEL2 + 0x200000; pkt(); lin[nlin++] = P3(0x50, 5); lin[nlin++] = 2u << 29; lin[nlin++] = 0; lin[nlin++] = 0; lin[nlin++] = (uint32_t)d; lin[nlin++] = (uint32_t)(d >> 32); lin[nlin++] = 0x40000u; }
    zb(Z0, 0, 0, 1920); mask(0xF); cb(0, UIT, 10, 0);
    { uint32_t *q = table(); ts(q, VEL4, 12, 7, 1920, 1080); ts(q + 8, Z0, 4, 7, 1920, 1080); ts(q + 16, H0, 12, 7, 1920, 1080); ud(0x0C, q); draw(); }   /* motion blur */
    n = cnt(90); for (uint32_t i = 0; i < n; i++) { nop(30); draw(); }
    pk[npk] = nlin;
    ASSERT(nlin < NLIN && npk < (1u << 16));
}
static uint32_t nbuf, lead, call2;
static void ib(uint32_t *o, const uint32_t *b, uint32_t n, int chain) { uint64_t a = (uint64_t)(uintptr_t)b; o[0] = 0xC0023F00u; o[1] = (uint32_t)a; o[2] = (uint32_t)(a >> 32); o[3] = n | (chain ? 0x01900000u : 0x01800000u); }
/* cut the packets into buffers, other cuts in every call. whole: one buffer */
static uint32_t cut(int whole)
{
    uint32_t i = 0, o = 0, first = 0, *lnk = NULL;
    nbuf = 0;
    while (i < npk) {
        uint32_t s = o, want = whole ? NLIN : 16u + (rnd(100) < 3u ? rnd(9000) : rnd(1250));
        while (i < npk && o - s < want) { memcpy(arena + o, lin + pk[i], 4u * (pk[i + 1] - pk[i])); o += pk[i + 1] - pk[i]; i++; }
        uint32_t n = o - s + (i < npk ? 4u : 0u);
        if (lnk) ib(lnk, arena + s, n, 1); else first = n;
        if (i < npk) { lnk = arena + o; o += 4; }
        o += 2u * rnd(8);
        nbuf++;
    }
    return first;
}
enum { TOP = 0, NESTED, CALL2, ONE_BUF, NSHAPE };
static const char *sname[NSHAPE] = { "a chain at the top", "a nested chain beside another list", "in the second submit call", "one buffer" };
static int walk(pm4_frame_t *f, uint32_t budget, int shape, const pm4_frame_t *acc)
{
    cur = f; ntab = nchk = 0;
    frame();
    uint32_t first = cut(shape == ONE_BUF);
    f->mode = PM4_FULL; f->readable = rd; f->readable_fresh = fresh; f->clock = clk; f->budget_us = budget; f->max_dwords = 8u << 20;
    f->taa_sw = 1920; f->taa_sh = 1080;
    pm4_frame_begin(f);
    if (f->v4_on && f->rs_on && acc) pm4_v4_carry(f, acc);
    if (shape == CALL2) { pm4_call_begin(f); side[0] = P3(0x2D, 1); side[1] = 3; side[2] = 2; pm4_walk_entry(f, side, 3, 0); }
    pm4_call_begin(f);
    if (shape == TOP || shape == ONE_BUF || shape == CALL2) return pm4_walk_entry(f, arena, first, 0);
    /* two nested lists and packets of its own around them; how many stand before the calls changes too */
    uint32_t n = 0, pad = 1u + rnd(6);
    for (int i = 0; i < 20; i++) { side[3 * i] = P3(0x2D, 1); side[3 * i + 1] = 3; side[3 * i + 2] = 2; }
    for (uint32_t i = 0; i < pad; i++) { top[n++] = P3(0x10, 3); n += 4; }
    ib(top + n, side, 60, 0); n += 4;
    ib(top + n, arena, first, 0); n += 4;
    ib(top + n, side, 30, 0); n += 4;
    return pm4_walk_entry(f, top, n, 0);
}
typedef struct { int res; uint32_t pieces, frames, maxus, restarts; int best; } run_t;
static run_t scan(int light, int shape, int broken_frame)
{
    static pm4_resume_t rs;
    run_t o; memset(&o, 0, sizeof(o)); o.res = -1; o.best = -1;
    memset(&rs, 0, sizeof(rs)); pm4_resume_policy(&rs, 64, 1); rs.xcall = rs.weak = rs.fine = rs.jump = 1; rs.light = (uint32_t)light;
    memset(&F, 0, sizeof(F));
    for (o.frames = 1; o.frames < 600u; o.frames++) {
        if (rs.wait) { rs.wait--; continue; }
        F.taa_on = 1; F.v4_on = (uint32_t)light; F.cam_on = !light;
        pm4_resume_arm(&rs, &F);
        int k = kind;
        if (broken_frame && o.pieces == 1u) {   /* a menu: another, much shorter list */
            cur = &F; ntab = nchk = 0; pm4_frame_begin(&F); pm4_v4_carry(&F, &ACC); pm4_call_begin(&F);
            for (int i = 0; i < 20; i++) { side[3 * i] = P3(0x2D, 1); side[3 * i + 1] = 3; side[3 * i + 2] = 2; }
            pm4_walk_entry(&F, side, 60, 0);
        } else walk(&F, 5000, shape, &ACC);
        kind = k;
        o.pieces++;
        if (F.us > o.maxus) o.maxus = F.us;
        if (pm4_resume_step(&rs, &F, &ACC)) { o.res = rs.result; o.restarts = rs.restarts; o.best = light ? pm4_v4_pick(&ACC, 0) : -1; return o; }
    }
    return o;
}
static int skip_vel(uint64_t b) { return b == VEL4; }
int main(int argc, char **argv)
{
    const char *part = argc > 1 ? argv[1] : "";
    int bad = 0;
    drift = 30;
    if (!strcmp(part, "A1")) {
        uint32_t n[6] = { 0 }, seen = 0;
        for (int i = 0; i < 25; i++) {
            sd = 77u * (uint32_t)i + 5u;
            run_t r = scan(0, NESTED, 0);
            ASSERT(r.res >= 0 && r.res < 6);
            n[r.res]++; if (ACC.draws + ACC.dispatches > seen) seen = ACC.draws + ACC.dispatches;
        }
        printf("A1 today's scan of a frame of %u dwords in %u buffers, 25 times: complete %u, no progress %u, structure changed %u, another end %u; "
               "at most %u events seen\n", nlin, nbuf, n[PM4_RS_ONE] + n[PM4_RS_DONE], n[PM4_RS_STUCK], n[PM4_RS_CHANGED], n[PM4_RS_LIMIT] + n[PM4_RS_OTHER], seen);
        ASSERT(n[PM4_RS_ONE] + n[PM4_RS_DONE] == 0u && n[PM4_RS_CHANGED] >= 15u);
        return 0;
    }
    if (!strcmp(part, "A2")) {
        for (int s = 0; s <= NSHAPE; s++) {
            uint32_t mp = 0, mu = 0, mf = 0, rst = 0; int miss = 0;
            for (int i = 0; i < 25; i++) {
                sd = 1000u * (uint32_t)s + 77u * (uint32_t)i + 5u;
                drift = s < NSHAPE ? 30 : 12;
                run_t r = scan(1, s % NSHAPE, 0);
                int ok = r.res == PM4_RS_DONE && r.best >= 0 && ACC.v4[r.best].vel == VEL4 && ACC.v4[r.best].depth == Z0;
                if (!ok) miss++;
                if (r.pieces > mp) mp = r.pieces;
                if (r.maxus > mu) mu = r.maxus;
                if (r.frames > mf) mf = r.frames;
                rst += r.restarts;
            }
            printf("A2 light walk, %s, draws -+ 1/%d: 25 scans, %d without the velocity, at most %u pieces / %u frames, %u us a piece, %u restarts\n", sname[s % NSHAPE], drift, miss, mp, mf, mu, rst);
            bad += s < NSHAPE ? miss : miss > 3;   /* a frame that changes that much can lose the event between two pieces: the next scan has it */
            ASSERT(mu <= 5000u + 100u); ASSERT(mp <= 12u);
        }
        ASSERT(!bad);
        drift = 30; kind = TRUE_; scan(1, TOP, 0);
        ASSERT(pm4_v4_pick(&ACC, skip_vel) < 0);
        const pm4_rt_t *v = NULL;
        for (uint32_t i = 0; i < ACC.nrt; i++) if (ACC.rt[i].base == VEL4 && ACC.rt[i].d.fmt == 12u) v = &ACC.rt[i];
        ASSERT(v && v->wzdraws >= 300u && v->samp_cs && (v->flags & PM4RT_SAMPLED) && !(v->flags & PM4RT_ALIASED) && v->w == 1920u && v->h == 1080u);
        return 0;
    }
    if (!strcmp(part, "A3")) {
        for (kind = 0; kind < NKIND; kind++) {
            int yes = 0, ntaa = 0;
            drift = kind == GB_EVENT ? 0 : 30;   /* the same draws, other cuts: the registers of the last piece are the question here */
            for (int i = 0; i < 6; i++) {
                sd = 31u * (uint32_t)i + 7u;
                run_t r = scan(1, TOP, 0);
                ASSERT(r.res == PM4_RS_DONE);
                yes += r.best >= 0; ntaa += ACC.ntaa > 0u;
            }
            int want = kind == TRUE_ || kind == PS_RESOLVE ? 6 : 0;
            printf("A3 %s: taken in %d of 6\n", kname[kind], yes);
            bad += yes != want;
            if (kind == WITH_2CH) bad += ntaa != 6;
        }
        ASSERT(!bad);
        return 0;
    }
    if (!strcmp(part, "A7")) {
        static const int want[NOVER] = { 1, 1, 0, 0, 0, 1 };
        static const char *on[NOVER] = { "nobody", "a target before the G-buffer", "a target behind the temporal pass", "a DMA behind it" };
        kind = WITH_2CH;
        for (over = 0; over < O_STALE; over++) {                 /* the two others need the table of targets: part B, H9 */
            int yes[2] = { 0, 0 };
            for (int i = 0; i < 6; i++) {
                sd = 31u * (uint32_t)i + 7u;
                for (int whole = 0; whole < 2; whole++) {   /* in pieces, and one walk of everything */
                    if (whole) { memset(&ACC, 0, sizeof(ACC)); ACC.taa_on = ACC.v4_on = 1; walk(&ACC, 0, TOP, 0); }
                    else { run_t r = scan(1, TOP, 0); ASSERT(r.res == PM4_RS_DONE); }
                    int b = pm4_taa_finalize(&ACC); ASSERT(b >= 0 && ACC.taa[b].vel == VEL2);
                    yes[whole] += pm4_whole(&ACC, VEL2, 1920ull * 1080u * 4u, ACC.taa[b].ev_d, NULL) == 1;
                }
            }
            printf("A7 the memory of the 16_16 velocity is also used by %s: whole at the end in %d and %d of 6\n", on[over], yes[0], yes[1]);
            bad += yes[0] != 6 * want[over] || yes[1] != 6 * want[over];
        }
        ASSERT(!bad);
        return 0;
    }
    if (!strcmp(part, "A8")) {
        /* looks along the list have a time of their own: 400 nested lists of 32 buffers each, the link not in the last dwords */
        uint32_t *big = arena, *sub = arena + 2000;
        for (int i = 0; i < 32; i++) {
            uint32_t *b = sub + 100 * i;
            for (int k = 0; k < 100; k++) b[k] = 0xFFFF1000u;
            if (i < 31) ib(b + 50, sub + 100 * (i + 1), 100, 1);
        }
        for (int i = 0; i < 400; i++) ib(big + 4 * i, sub, 100, 0);
        memset(&F, 0, sizeof(F)); cur = &F;
        F.mode = PM4_FULL; F.readable = rd; F.clock = clk; F.budget_us = 5000; F.light = 1;
        for (int stop = 0; stop < 2; stop++) {
            ntab = nchk = 0;
            uint64_t t0 = clk(NULL);
            lt_time(&F, stop ? PM4_LT_END_US : F.budget_us / 2u);
            lt_buf_t o = { big, 1600, 1600, 0 };
            uint32_t at = stop ? lt_total(&F, big, 1600, 0) : lt_call(&F, &o, 1590, 800);
            uint32_t us = (uint32_t)(clk(NULL) - t0);
            printf("A8 400 nested lists of 32 buffers, %s: %u us, out of time %u\n", stop ? "the length at the stop" : "the call to go on in", us, F.lt_out);
            ASSERT(us <= (stop ? PM4_LT_END_US : 2500u) + 50u && (stop || F.lt_out)); (void)at;
        }
        ASSERT(lt_alike(77, 0) && lt_place(500, 0, 9000) == 500u);   /* a length nobody had the time for is no reason to start over */
        return 0;
    }
    if (!strcmp(part, "A9")) {
        /* the size of a target: what most of its draws have */
        typedef struct { uint32_t w, h, sw, sh; int n; } dr_t;   /* viewport, the window cut into it (0 none), draws */
        static const struct { const char *what; uint32_t pitch, ah; dr_t d[5]; uint32_t w, h; } c[] = {
            { "a letterboxed scene, lights through windows, the last one 1882x627", 1920, 832, { { 1920, 832, 0, 0, 1 }, { 1920, 817, 0, 0, 30 }, { 1920, 817, 1788, 773, 3 }, { 1920, 817, 1882, 627, 5 } }, 1920, 817 },
            { "nearly every draw through some window", 1920, 832, { { 1920, 817, 0, 0, 3 }, { 1920, 817, 1788, 773, 20 }, { 1920, 817, 1882, 627, 25 } }, 1920, 817 },
            { "the same with viewports of that size", 1920, 832, { { 1920, 832, 0, 0, 1 }, { 1920, 817, 0, 0, 30 }, { 1788, 773, 0, 0, 3 }, { 1882, 627, 0, 0, 5 } }, 1920, 817 },
            { "a full scene, the last draw 1920x965", 1920, 1088, { { 1920, 1080, 0, 0, 60 }, { 1920, 965, 0, 0, 1 } }, 1920, 1080 },
            { "dynamic resolution behind a clear of the whole target", 1920, 1088, { { 1920, 1080, 0, 0, 2 }, { 1768, 992, 0, 0, 90 } }, 1768, 992 },
            { "one clear and one draw of dynamic resolution", 1920, 1088, { { 1920, 1080, 0, 0, 1 }, { 1688, 952, 0, 0, 1 } }, 1688, 952 },
            { "dynamic resolution, then one draw over all of it", 1920, 1088, { { 1688, 952, 0, 0, 1 }, { 1920, 1080, 0, 0, 1 } }, 1688, 952 },
            { "a full scene, then 162 lights of as many sizes", 1920, 1088, { { 1920, 1080, 0, 0, 80 }, { 400, 300, 0, 0, -162 } }, 1920, 1080 },
            { "the same behind dynamic resolution", 1920, 1088, { { 1920, 1080, 0, 0, 1 }, { 1600, 900, 0, 0, 80 }, { 400, 300, 0, 0, -162 } }, 1600, 900 },
            { "small draws only behind the scene", 1920, 1088, { { 1920, 1080, 0, 0, 40 }, { 256, 256, 0, 0, 300 } }, 1920, 1080 },
        };
        for (unsigned k = 0; k < sizeof(c) / sizeof(c[0]); k++)
            for (int split = 0; split < 2; split++) {            /* one walk, and two pieces put together behind the second group */
                static pm4_frame_t a, b;
                memset(&a, 0, sizeof(a)); memset(&b, 0, sizeof(b));
                pm4_frame_t *f = &a;
                for (int i = 0; i < 5; i++) {
                    const dr_t *d = &c[k].d[i];
                    if (split && i == 2) f = &b;
                    for (int n = 0; n < (d->n < 0 ? -d->n : d->n); n++) {   /* below 0: every one of another size */
                        const uint32_t grow = d->n < 0 ? 2u * (uint32_t)n : 0u;
                        union { float f; uint32_t u; } x = { (d->w + grow) * .5f }, y = { (d->h + grow) * .5f };
                        memset(f->ctx, 0, sizeof(f->ctx));
                        f->ctx[0x10F] = f->ctx[0x110] = x.u; f->ctx[0x111] = f->ctx[0x112] = y.u;
                        if (d->sw) { f->ctx[CTX_PA_SC_MODE_CNTL_0] = 2u; f->ctx[CTX_PA_SC_VPORT_SCISSOR_0_BR] = d->sw | d->sh << 16; }
                        tgt_t t; memset(&t, 0, sizeof(t)); t.base = VEL2; t.d.fmt = 5; t.d.num = 7; t.d.pitch = c[k].pitch; t.d.alloc_h = c[k].ah; t.bpp = 4;
                        t.size = (uint64_t)t.d.pitch * t.d.alloc_h * 4u;
                        active_area(f, t.d.pitch, t.d.alloc_h, &t.w, &t.h);
                        f->draws++;
                        pm4_rt_t *r = find_rt(f, &t, 1); r->draws++; r->wdraws++; r->last_draw = f->draws; rt_area(r, &t);
                    }
                }
                if (split && b.nrt) pm4_merge_add(&b, &a); else if (split) continue;
                const pm4_rt_t *r = split ? &b.rt[0] : &a.rt[0];
                int ok = r->w == c[k].w && r->h == c[k].h;
                printf("A9 %s%s: %ux%u%s\n", c[k].what, split ? ", in two pieces" : "", r->w, r->h, ok ? "" : "  WRONG");
                bad += !ok;
            }
        {   /* a small draw behind the scene in the next piece, the target sampled there; and a T# that says less than the draws */
            static pm4_frame_t a, b;
            tgt_t t; memset(&t, 0, sizeof(t)); t.base = VEL2; t.d.fmt = 5; t.d.num = 7; t.d.pitch = 2048; t.d.alloc_h = 1152; t.bpp = 4; t.size = 2048u * 1152u * 4u;
            for (int ts_ = 0; ts_ < 2; ts_++) {
                memset(&a, 0, sizeof(a)); memset(&b, 0, sizeof(b));
                t.w = 1920; t.h = 1080; for (int n = 0; n < 70; n++) { pm4_rt_t *r = find_rt(&a, &t, 1); r->draws++; r->wdraws++; rt_area(r, &t); }
                t.w = 375; t.h = 1027; for (int n = 0; n < 3; n++) { pm4_rt_t *r = find_rt(&b, &t, 1); r->draws++; r->wdraws++; rt_area(r, &t); }
                if (ts_) { uint32_t q[8] = { 0 }; ts(q, VEL2, 5, 7, 1600, 900); q[4] = 2047u << 13; t.w = 1920; t.h = 1080; rt_area(&b.rt[0], &t); rt_area(&b.rt[0], &t); rt_area(&b.rt[0], &t); rt_area(&b.rt[0], &t); tsharp_match(&b, q, 0); }
                b.rt[0].flags |= PM4RT_SAMPLED;
                pm4_merge_add(&b, &a);
                printf("A9 a piece with small draws only%s: %ux%u\n", ts_ ? ", and the game's T# says 1600x900" : "", b.rt[0].w, b.rt[0].h);
                bad += b.rt[0].w != (ts_ ? 1600u : 1920u);
            }
        }
        ASSERT(!bad);
        return 0;
    }
    if (!strcmp(part, "AA")) {
        /* a register the frame sets once, at its start: the pieces go on with the registers of the place they stopped at */
        int miss = 0; uint32_t mp = 0;
        for (int i = 0; i < 25; i++) {
            once = 1; sd = 77u * (uint32_t)i + 5u;
            run_t r = scan(1, i % 2 ? NESTED : TOP, 0);
            miss += !(r.res == PM4_RS_DONE && r.best >= 0 && ACC.v4[r.best].vel == VEL4);
            if (r.pieces > mp) mp = r.pieces;
        }
        printf("AA CB_COLOR_CONTROL only at the start of the frame, %u pieces: 25 scans, %d without the velocity\n", mp, miss);
        ASSERT(!miss && mp >= 2u);
        return 0;
    }
    if (!strcmp(part, "A4")) {
        run_t r = scan(1, TOP, 1);
        printf("A4 a menu frame in the middle: result %d, %u pieces, %u restarts, found %d\n", r.res, r.pieces, r.restarts, r.best >= 0);
        ASSERT(r.res == PM4_RS_DONE && r.restarts == 1u && r.best >= 0);
        return 0;
    }
    if (!strcmp(part, "A5")) {
        for (kind = 0; kind < NKIND; kind++) {
            memset(&F, 0, sizeof(F)); memset(&G, 0, sizeof(G));
            F.taa_on = G.taa_on = 1; F.cam_on = G.cam_on = 1; F.v4_on = 1;
            sd = 3; walk(&F, 0, TOP, 0); uint64_t t0 = ntab, c0 = nchk;
            sd = 3; walk(&G, 0, TOP, 0);
            ASSERT(t0 == ntab && c0 == nchk && F.nrt == G.nrt && F.draws == G.draws && F.ntaa == G.ntaa && F.us == G.us);
            ASSERT(!memcmp(F.rt, G.rt, sizeof(F.rt[0]) * F.nrt) && !memcmp(F.taa, G.taa, sizeof(F.taa[0]) * F.ntaa));
            ASSERT(!memcmp(F.cam_cb, G.cam_cb, sizeof(F.cam_cb[0]) * F.ncam_cb) && F.ncam_cb == G.ncam_cb && G.nv4 == 0u && G.v4_nwr == 0u);
        }
        printf("A5 the recogniser on and off: the same rows, detector records, camera bindings and cost on %d frames\n", NKIND);
        return 0;
    }
    return 2;
}
"""

# a place in pm4scan.c, what a broken copy has there instead, and the part that must fail with it
BROKEN = [
    ("the place counted from the front only", "return e < pos ? e : pos;", "return pos;", "A2"),
    ("pieces that do not hand on what they saw", "    cur->v4_nrt = acc->v4_nrt; cur->v4_nwr", "    return;\n    cur->v4_nrt = acc->v4_nrt; cur->v4_nwr", "A2"),
    ("tables of every draw", "if (lt_stale(f, LT_SET_PS) || ncb < 1 || ncb > 2 || ncb != n || (zon && zfunc != 7u)) return;", "if (lt_stale(f, LT_SET_PS)) return;", "A2"),
    ("the registers of the last place in the part before it", "return f->dwords <= f->lt_until && (f->lt_set & bits) != bits;", "return 0;", "A3"),
    ("the nearest nested list, whatever its length", "+ lt_diff(len, was);\n                if (f->lt_out) return ~0u;\n                if (lt_alike(len, was) && df < bd)", ";\n                if (df < bd)", "A2"),
    ("no packet start inside one long buffer", "want > o.at + LT_FAR ?", "0 ?", "A2"),
    ("two colour targets are enough", "if (ncb >= 3 && zon)", "if (ncb >= 2 && zon)", "A3"),
    ("no depth test asked", "if (ncb >= 3 && zon)", "if (ncb >= 3)", "A3"),
    ("histories a draw writes later", "&& !v4_written(f, a->hist[0]) && !v4_written(f, a->hist[1])", "", "A3"),
    ("histories of any size", "|| x->w < v->w || x->h < v->h ||", "||", "A3"),
    ("depth of any size", "== TAA_DEPTH && f->taa_ev[i].w == v->w && f->taa_ev[i].h == v->h", "== TAA_DEPTH", "A3"),
    ("the first of two targets", "if (vi >= 0) return;  ", "if (vi >= 0) continue;", "A3"),
    ("an overwrite behind the pass is not seen", "if (w->last <= evd ||", "if (w->last <= evd + 100000u ||", "A7"),
    ("any overwrite counts", "if (w->last <= evd ||", "if (", "A7"),
    ("a DMA is no write", "v4_wrote(f, dst, nbytes, ~0u);", "(void)0;", "A7"),
    ("the last draw says the size", "    if (r->vote2 < r->vote || (", "    if (0 && (", "A9"),
    ("boxes of many sizes wear the true one down", "    else if (r->vote2 > 1u) { r->vote2--; return; }", "    else if (r->vote > 1u) { r->vote--; return; }", "A9"),
    ("the registers of the last piece are lost", "    f->lt_until = f->lt_set = 0;", "    f->lt_until = f->lt_set = 0; if (f->light) f->ctx[CTX_CB_COLOR_CONTROL] = 0;", "AA"),
    ("a window in the viewport is the size", "if (i == 3 && (vp || !", "if (i == 3 && (!", "A9"),
    ("looks along the list without an end", "f->clock(f->user) - f->lt_t0 > f->lt_us) f->lt_out = 1u;", "0) f->lt_out = 1u;", "A8"),
    ("one draw is enough", "t->draws >= PM4_V4_DRAWS", "t->draws >= 1u", "A3"),
]


# the heavy frame inside the driver of gv.c: its generator from A_C under names of its own, the velocity at an address the
# simulated memory knows, and it can move
B_C = r"""
static uint64_t h_vel = SIM_VEL_ADDR;
/*FRAME*/
static uint32_t h_most = 0, h_mostl = 0;   /* the longest walk of one frame, of one frame of a light walk */
static int h_light = 0;           /* 1: a frame the normal scan gets through, with a 16_16 velocity */
static void h_run(int frames, int until_v)
{
    void *od[GV_MAXE]; uint32_t os[GV_MAXE]; void *oc[GV_MAXE]; uint32_t ocs[GV_MAXE];
    for (int i = 0; i < frames; i++) {
        uint32_t n;
        if (h_light) n = build_frame(h_arena, h_tb, 1, 0);
        else { h_frame(); n = h_cut(0); }
        void *d[1] = { h_arena }; uint32_t z[1] = { n * 4u };
        g_clock_step_per_pkt = 8;    /* the budget clock: read every 64 packets and at every table */
        gv_rewrite(1u, d, z, NULL, NULL, od, os, oc, ocs, 1);
        gv_frame_end();
        g_clock_step_per_pkt = 0;
        if (R.scan_us_max > h_most) h_most = R.scan_us_max;
        if (R.pf.light && R.scan_us_max > h_mostl) h_mostl = R.scan_us_max;
        __atomic_store_n(&g_flip_dt_us, 33333u, __ATOMIC_RELAXED);
        g_now += 33333u;
        gv_io_tick();
        if (until_v && V.ok) break;
    }
}
static void h_start(const char *heavy)
{
    uintptr_t a[4] = { (uintptr_t)h_arena, (uintptr_t)h_tb, (uintptr_t)h_lin, (uintptr_t)h_pk }, n[4] = { sizeof(h_arena), sizeof(h_tb), sizeof(h_lin), sizeof(h_pk) };
    g_host_lo1 = a[0]; g_host_hi1 = a[0] + n[0];
    for (int i = 1; i < 4; i++) { if (a[i] < g_host_lo1) g_host_lo1 = a[i]; if (a[i] + n[i] > g_host_hi1) g_host_hi1 = a[i] + n[i]; }
    g_heavy_txt = heavy;
    reset_runtime("CUSA10249", "01.09", "* min=30\n", NULL, NULL);
    memset((void *)&g_play_scans, 0, sizeof(g_play_scans)); h_over = 0;
    h_drift = 30; h_most = h_mostl = 0; g_flip_dt_us = 33333u; h_light = 0; h_kind = 0; h_vel = SIM_VEL_ADDR;
}
static void h_say(const char *name)
{
    printf("DECIDE %s: scans %u light %u V.ok %d V.addr %010llx fmt %u decode %d '%s' gaveup %d dead %u cands %d at %.2f s, longest walk %u us a frame, light %u us\n", name, P.scans, g_light_on, (int)V.ok,
           (unsigned long long)V.addr, V.d.fmt, V.hyp + 1, V.dec.name, (int)g_mvw_gaveup, g_mvw_ndead, g_mvc_n, (double)(g_now - 1000000u) / 1e6, h_most, h_mostl);
    printf("LOG-BEGIN %s\n%s\nLOG-END %s\n", name, g_log, name);
}
int main(int argc, char **argv)
{
    snprintf(g_bb_dir, sizeof(g_bb_dir), "%s", argv[1]);
    const char *only = argv[2];
    if (!strcmp(only, "H1")) {
        h_start(NULL);
        uint64_t t0 = g_now;
        h_run(600, 1);
        printf("H1 the target %.2f s after the first frame\n", (double)(g_now - t0) / 1e6);
        ASSERT(V.ok && V.wide && V.addr == SIM_VEL_ADDR && V.d.fmt == 12u && V.d.num == 7u && V.w == 1920u && V.h == 1080u && v4_trial());
        uint32_t t[8], bytes, gen; uint64_t a; float sc, dec[4];
        ASSERT(gv_mvfg_target(t, &a, &bytes, &gen, &sc) == 1 && gv_mvfg_wide(dec) == 1);
        ASSERT(a == SIM_VEL_ADDR && bytes == 1920u * 1088u * 8u && ((t[1] >> 20) & 0x3Fu) == 12u && ((t[1] >> 26) & 0xFu) == 7u && (t[3] & 0xFFFu) == 0xFACu);
        ASSERT(!g_search_locked && !V.id && !g_mvw_gaveup);
        ASSERT(h_mostl > 0u && h_mostl <= GVS_30FPS_WALK_US + 100u && h_mostl <= h_most);
        gv_mvfg_invalid_gen(V.gen); h_run(1, 0);
        ASSERT(V.ok && V.hyp == 1 && !strcmp(V.dec.name, "uv") && V.dec.ax == 1920.f && V.dec.ay == 1080.f && V.dec.bx == 0.f);
        uint32_t n0 = P.scans; h_run(300, 0);
        printf("H1 scans in the 10 s of a trial: %u\n", P.scans - n0);
        ASSERT(P.scans - n0 >= 4u);
    } else if (!strcmp(only, "H2")) {
        h_start("off\n");
        h_run(600, 1);
        ASSERT(!V.ok && !g_light_on && !g_mvc_n);
    } else if (!strcmp(only, "H4")) {
        h_start(NULL);
        h_run(600, 1); ASSERT(v4_trial());
        h_light = 1; uint64_t t0 = g_now;
        for (int i = 0; i < 600 && V.d.fmt != 5u; i++) h_run(1, 0);
        printf("H4 a 16_16 target takes over after %.2f s\n", (double)(g_now - t0) / 1e6);
        ASSERT(V.ok && V.d.fmt == 5u && V.hyp == 0);
    } else if (!strcmp(only, "H5")) {
        h_start(NULL);
        h_run(600, 1); ASSERT(v4_trial());
        int tried = 0;
        while (V.ok && tried < 40) { gv_mvfg_invalid_gen(V.gen); g_now += 1000u; gv_io_tick(); tried++; }
        printf("H5 %d decodes failed\n", tried);
        ASSERT(!V.ok && tried >= 11 && !g_mvw_gaveup && !g_mvw_ndead && !g_mv_done && !g_mvc_n && !(g_gvc_req & GVC_REQ_V_BAN) && !(g_gvc_req & GVC_REQ_V_GIVEUP));
        h_run(300, 0); ASSERT(!V.ok);          /* seen again and left alone */
        h_light = 1; h_run(600, 1);
        ASSERT(V.ok && V.d.fmt == 5u);         /* the search has not ended */
    } else if (!strcmp(only, "H6")) {
        h_start(NULL);
        h_run(600, 1); ASSERT(v4_trial());
        gv_mvfg_invalid_gen(V.gen); h_run(1, 0); ASSERT(!strcmp(V.dec.name, "uv"));
        /* what gvc_confirm keeps of a proven target */
        GC.v.ok = 1; GC.v.dec = 1; GC.v.fmt = 12u; GC.v.num = 7u; GC.v.w = 1920u; GC.v.h = 1080u; GC.v.dx[0] = 1920.f; GC.v.dx[1] = 1080.f; strcpy(GC.v.dname, "uv");
        gvc_v4_known();
        h_vel = SIM_VEL_ADDR + (10ull << 20); uint64_t t0 = g_now;
        for (int i = 0; i < 600 && V.addr != h_vel; i++) h_run(1, 0);
        printf("H6 at the new address after %.2f s\n", (double)(g_now - t0) / 1e6);
        ASSERT(V.ok && V.addr == h_vel && V.hyp == 0 && !strcmp(V.dec.name, "uv") && V.nhyp >= 11 && g_mvc_n == 1);
        gv_mvfg_invalid_gen(V.gen); h_run(1, 0); ASSERT(!strcmp(V.dec.name, "px"));
    } else if (!strcmp(only, "H7") || !strcmp(only, "H8")) {   /* a 16_16 velocity whose memory another target used before / behind the pass */
        h_start(NULL);
        h_kind = WITH_2CH; h_over = only[1] == '7' ? O_BEHIND : O_DMA;
        h_run(300, 0);
        ASSERT(!V.ok && !g_mvw_gaveup && strstr(g_log, "needs a copy right behind that pass, not taken") && (strstr(g_log, "a DMA to") != NULL) == (only[1] == '8'));
        log_clear();
        h_over = O_BEFORE; h_run(600, 1);
        ASSERT(V.ok && V.addr == VEL2 && V.d.fmt == 5u);
        int whole = 0; for (int k = 0; k < g_mvc_n; k++) whole |= g_mvc[k].base == VEL2 && g_mvc[k].whole;
        ASSERT(whole && v4_trial());
    }
    if (!strcmp(only, "H9")) {
        /* drawn, overwritten, and still in the table of the pass: not taken. Drawn last at an address another 16_16 target had before: taken */
        h_start(NULL);
        h_kind = WITH_2CH; h_over = O_STALE;
        h_run(300, 0);
        ASSERT(!V.ok && strstr(g_log, "written over after its own last draw"));
        h_over = O_DRAWN; h_run(600, 1);
        ASSERT(V.ok && V.addr == VEL2 && V.d.fmt == 5u);
    } else if (!strcmp(only, "HA")) {
        /* a normal scan has found a 16_16 candidate: no light walk, whatever came before */
        h_start(NULL);
        h_run(600, 1); ASSERT(v4_trial() && g_light_on);
        h_light = 1; h_run(120, 0); ASSERT(V.ok && V.d.fmt == 5u);
        __atomic_store_n(&V.ok, 0, __ATOMIC_RELEASE);
        g_scan.draws = 900u; g_scan.abort = PM4_ABORT_TIME; g_scan_state = 0;
        for (int k = 0; k < g_mvc_n; k++) g_mvc[k].scan = P.scans;
        ASSERT(!light_want() && !g_light_scan);
        /* one only a light walk has seen needs the next one too */
        for (int k = 0; k < g_mvc_n; k++) { g_mvc[k].scan = 0; g_mvc[k].norm = 0; }
        ASSERT(light_want() && g_light_scan); g_scan_state = 0; g_light_scan = 0;
    } else if (!strcmp(only, "HB")) {
        /* another address in every scan: no trial; one that stays: taken */
        h_start(NULL);
        uint32_t trials = 0;
        for (int i = 0; i < 900; i++) {
            static uint32_t at = ~0u;
            if (g_light_on != at) { at = g_light_on; h_vel = SIM_VEL_ADDR + ((uint64_t)(at % 7u) << 20); }
            uint64_t was = V.ok ? V.addr : 0;
            h_run(1, 0);
            if (i > 450 && V.ok && V.addr != was) trials++;
        }
        ASSERT(!trials && strstr(g_log, "lies at another address in every scan"));
        uint64_t stay = h_vel; h_run(300, 0);
        ASSERT(V.ok && V.addr == stay && V.d.fmt == 12u);
    } else if (!strcmp(only, "HC")) {
        /* a search that ran out in play counts, twice and it is over for this version; one that ran out in a menu does not */
        for (int s = 0; s < 4; s++) {
            char keep[1024]; const char *t = fs_get(GV_DIR "/gvcache-CUSA10249.txt"); snprintf(keep, sizeof(keep), "%s", t ? t : "");
            h_start(NULL);
            if (keep[0]) fs_set(GV_DIR "/gvcache-CUSA10249.txt", keep);
            GC.init = 0;
            h_light = 0; h_kind = NO_Z;                        /* a frame without anything to find */
            const uint32_t cut0 = g_cut_all; const uint64_t t0 = g_now; g_cut_all = 0;
            h_run(3, 0);
            ASSERT(!g_mvw_gaveup);                              /* the size is not known: 'none' may be of another one */
            for (int i = 0; s == 3 && i < 900 && !g_mvw_gaveup; i++) h_run(1, 0);
            if (s == 3) printf("HC start 4: the search ended after %.1f s, %u scans\n", (double)(g_now - t0) / 1e6, g_cut_all);
            g_cut_all += cut0;
            ASSERT(g_mvw_gaveup == (s == 3));
            if (s == 3) break;
            g_play_scans = s ? GVS_PLAY_SCANS : 2u;
            g_scan_act_us = (uint64_t)g_scan_min * 60000000u;
            h_run(3, 0);
            ASSERT(g_mv_done == 1);
            t = fs_get(GV_DIR "/gvcache-CUSA10249.txt");
            printf("HC start %d, %u scans in play: %s\n", s + 1, s ? GVS_PLAY_SCANS : 2u, t && strstr(t, "none ") ? strstr(t, "none 2") ? "none 2" : "none 1" : "nothing written");
            ASSERT((t && strstr(t, "none ")) == (s > 0));
        }
    }
    h_say(only);
    return 0;
}
"""


def part_b() -> None:
    sm = load("test_searchmode")
    hook = 'fs_set(GV_DIR "/profile", "*\\n");'
    plain = sm.DRIVER_C
    assert plain.count(hook) == 1 and plain.count("static void reset_runtime(") == 1
    # B3: titles with a 16_16 velocity (the frames of test_taa) with the parts on and off
    on = taa.gv_driver(ROOT, True, sm, "gv_on")
    sm.DRIVER_C = plain.replace(hook, 'fs_set(GV_DIR "/scan_heavy", "off\\n"); ' + hook)
    off = taa.gv_driver(ROOT, True, sm, "gv_off")
    for sub in ("B1", "B3off", "B3on", "B5", "B7", "B8"):
        a, b = taa.gv_run(on, sub), taa.gv_run(off, sub)
        assert "LOG-BEGIN" in a and a == b, f"{sub}: another log or decision with scan_heavy"
        print(f"B3 {taa.split(a, sub)[0]}: the same with and without ({len(a.splitlines())} lines)")
    # the heavy title
    gen = A_C[A_C.index("#define P3("):A_C.index("typedef struct { int res")]
    for cut_out in (("static pm4_frame_t F, G, ACC;", "static uint32_t rnd("), ("static int walk(pm4_frame_t *f", None)):
        i = gen.index(cut_out[0])
        gen = gen[:i] + ("static uint32_t sd = 1;\n" + gen[gen.index(cut_out[1]):] if cut_out[1] else "")
    gen = gen.replace("#define VEL4   GB(3)", "#define VEL4   h_vel").replace("cb(0, GB(0)", "cb(0, GB(0)")
    for w in ("lin", "nlin", "pk", "npk", "arena", "top", "side", "tb", "ntb", "sd", "rnd", "pkt", "ctx", "nop", "ud", "draw", "disp", "cb", "mask", "zb",
              "table", "ts", "kname", "kind", "drift", "over", "cnt", "mat", "frame", "nbuf", "lead", "call2", "ib", "cut", "sname"):
        gen = re.sub(rf"\b{w}\b(?!\")", f"h_{w}", gen)
    main_c = taa.GV_MAIN[:taa.GV_MAIN.index("static void scans(")] + B_C.replace("/*FRAME*/", gen)
    sm.DRIVER_C = plain.replace(hook, hook + '\n    if (g_heavy_txt) fs_set(GV_DIR "/scan_heavy", g_heavy_txt);').replace(
        "static void reset_runtime(", "static const char *g_heavy_txt = NULL;\nstatic void reset_runtime(", 1)
    keep, taa.GV_MAIN = taa.GV_MAIN, main_c
    try:
        drv = taa.gv_driver(ROOT, True, sm, "gv_heavy")
    finally:
        taa.GV_MAIN = keep
    for sub in ("H1", "H2", "H4", "H5", "H6", "H7", "H8", "H9", "HA", "HB", "HC"):
        out = taa.gv_run(drv, sub)
        dec, log = taa.split(out, sub)
        print("B " + dec[7:])
        for x in out.splitlines():
            if x.startswith(sub + " "):
                print("    " + x)
        text = "\n".join(log)
        if sub in ("H9", "HA", "HB", "HC"):
            continue
        assert "GVS CUT: " in text or sub in ("H7", "H8"), f"{sub}: nothing says that scans were cut"
        if sub in ("H7", "H8"):
            assert "whole at the end of the frame, a candidate" in text and "aliased before the temporal pass only" in text, sub
        elif sub == "H2":
            assert "GVP light scan" not in text and "16_16_16_16 FLOAT 1920x1080 hist" not in text
        else:
            for want in ("GVS the scan does not get through this frame", "GVP light scan", "16_16_16_16 FLOAT 1920x1080 hist=", "| four-channel velocity"):
                assert want in text, f"{sub}: no '{want}' in the log"


# the recorded frame: its parts at the addresses they had, its packets cut anew for every frame, up to 600 of them left out
D_C = r"""
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#include "pm4scan.c"
extern void exit(int);
extern void *CreateFileA(const char *, uint32_t, uint32_t, void *, uint32_t, uint32_t, void *);
extern void *CreateFileMappingA(void *, void *, uint32_t, uint32_t, uint32_t, const char *);
extern void *MapViewOfFileEx(void *, uint32_t, uint32_t, uint32_t, size_t, void *);
extern uint32_t GetFileSize(void *, uint32_t *);
#define ASSERT(c) do { if (!(c)) { printf("ASSERT FAILED line %d: %s\n", __LINE__, #c); exit(1); } } while (0)
static struct { uint64_t b, n; } mp[8]; static int nmp;
static void part(const char *dir, const char *name, uint64_t at)
{
    char f[512]; snprintf(f, sizeof(f), "%s/%s", dir, name);
    void *h = CreateFileA(f, 0x80000000u, 1, 0, 3, 0, 0); uint32_t n = GetFileSize(h, 0);
    ASSERT((uint64_t)MapViewOfFileEx(CreateFileMappingA(h, 0, 2, 0, 0, 0), 4, 0, 0, 0, (void *)at) == at);
    mp[nmp].b = at; mp[nmp++].n = n;
}
static uint64_t ntab, nchk;
static pm4_frame_t F, ACC;
static int rd(const void *p, size_t n, void *u) { (void)u; nchk++; uint64_t a = (uint64_t)p; for (int i = 0; i < nmp; i++) if (a >= mp[i].b && a + n <= mp[i].b + mp[i].n) return 1; return 0; }
static int fresh(const void *p, size_t n, void *u) { ntab++; return rd(p, n, u); }
static uint64_t clk(void *u)
{
    (void)u;
    uint32_t ev = F.draws + F.dispatches - (F.jumped ? F.rs_jd + F.rs_jdisp : 0u);
    return 1000u + (F.dwords * 32ull + ev * 2500ull + ntab * 19000ull + nchk * 500ull) / 1000ull;
}
static uint32_t lin[400000], nlin, pk[200000], npk, arena[600000], top[4], sd = 1;
static uint32_t rnd(uint32_t n) { sd = sd * 1103515245u + 12345u; return ((sd >> 16) & 0x7FFFu) % n; }
static void linear(uint64_t a, uint32_t n)
{
    for (int more = 1; more; ) {
        const uint32_t *b = (const uint32_t *)a; more = 0;
        for (uint32_t q = 0; q < n; ) {
            uint32_t h = b[q], k = PKT_TYPE(h) == 2u || h == 0xFFFF1000u ? 1u : PKT_COUNT(h) + 2u;
            if ((h & 0xFFFFFF00u) == PKT3H_CHAIN && ((b[q + 3] >> 20) & 1u)) { a = b[q + 1] | (uint64_t)(b[q + 2] & 0xFFFFu) << 32; n = b[q + 3] & 0xFFFFFu; more = 1; break; }
            ASSERT(nlin + k < 400000u && npk + 1u < 200000u);
            pk[npk++] = nlin; memcpy(lin + nlin, b + q, 4u * k); nlin += k; q += k;
        }
    }
    pk[npk] = nlin;
}
static void cut(uint32_t s0, uint32_t s1)
{
    uint32_t i = 0, o = 0, *lnk = top;
    while (i < npk) {
        uint32_t s = o, want = 16u + (rnd(100) < 10u ? rnd(9000) : rnd(900));
        while (i < npk && o - s < want) { if (i < s0 || i >= s1) { memcpy(arena + o, lin + pk[i], 4u * (pk[i + 1] - pk[i])); o += pk[i + 1] - pk[i]; } i++; }
        uint64_t a = (uint64_t)(arena + s);
        lnk[0] = PKT3H_CHAIN; lnk[1] = (uint32_t)a; lnk[2] = (uint32_t)(a >> 32); lnk[3] = (o - s + (i < npk ? 4u : 0u)) | (lnk == top ? 0x01800000u : 0x01900000u);
        lnk = arena + o; o += 4u + 2u * rnd(8);
    }
}
int main(int argc, char **argv)
{
    (void)argc;
    part(argv[1], "fz_1600000000.bin", 0x1600000000ull); part(argv[1], "fz_1100000000.bin", 0x1100000000ull);
    part(argv[1], "sh.bin", 0x3900000000ull); part(argv[1], "fz_1308000000.bin", 0x1308000000ull);
    linear(0x160dddb204ull, 4u);
    mp[nmp].b = (uint64_t)arena; mp[nmp++].n = sizeof(arena); mp[nmp].b = (uint64_t)top; mp[nmp++].n = sizeof(top);
    for (int light = 0; light < 2; light++) {
        uint32_t good = 0, done = 0, mp_ = 0, mu = 0, sum = 0;
        for (uint32_t k = 0; k < 40u; k++) {
            static pm4_resume_t rs; memset(&rs, 0, sizeof(rs)); memset(&F, 0, sizeof(F));
            pm4_resume_policy(&rs, 64, 1); rs.xcall = rs.weak = rs.fine = rs.jump = 1; rs.light = (uint32_t)light;
            for (uint32_t fr = 0; fr < 600u; fr++) {
                if (rs.wait) { rs.wait--; continue; }
                sd = 1000u * k + fr; uint32_t s0 = rnd(30000); cut(s0, s0 + rnd(600));
                F.mode = PM4_FULL; F.readable = rd; F.readable_fresh = fresh; F.clock = clk; F.max_dwords = 8u << 20; F.budget_us = 5000;
                F.taa_on = 1; F.v4_on = (uint32_t)light; F.cam_on = !light; ntab = nchk = 0;
                pm4_resume_arm(&rs, &F); pm4_frame_begin(&F);
                if (F.v4_on && F.rs_on) pm4_v4_carry(&F, &ACC);
                pm4_call_begin(&F); pm4_walk_entry(&F, top, 4, 0);
                if (F.us > mu) mu = F.us;
                sum += F.us;
                if (pm4_resume_step(&rs, &F, &ACC)) break;
            }
            int b = light ? pm4_v4_pick(&ACC, 0) : -1;
            done += rs.result == PM4_RS_DONE; good += b >= 0 && ACC.v4[b].vel == 0x130c450000ull; if (rs.pieces > mp_) mp_ = rs.pieces;
        }
        printf("C %s, %u dwords, 40 times: complete %u, velocity %u, at most %u pieces, %u us a piece, %u us a scan\n", light ? "light walk" : "today's scan", nlin, done, good, mp_, mu, sum / 40u);
        ASSERT(light ? done == 40u && good == 40u && mu <= 5100u : done == 0u);
    }
    return 0;
}
"""


def part_c() -> None:
    d = os.environ.get("VCFG_FRAME_DUMP", "")
    if os.name != "nt" or not d or not (pathlib.Path(d) / "fz_1600000000.bin").exists():
        print("SKIPPED: the recorded frame, needs its folder in VCFG_FRAME_DUMP (Windows)")
        return
    print(good(run(build("dump", D_C, [SRC]), d, libs=("kernel32.dll",))), end="")


def build(name: str, body: str, incs: list, defs: list | None = None) -> pathlib.Path:
    OUT.mkdir(parents=True, exist_ok=True)
    src, bc = OUT / f"{name}.c", OUT / f"{name}.bc"
    src.write_text(body, encoding="utf-8")
    inc = [x for i in incs for x in ("-I", str(i))]
    subprocess.run([str(taa.LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O1", "-fno-builtin", "-w", *(defs or []), *inc,
                    "-emit-llvm", "-c", str(src), "-o", str(bc)], check=True, timeout=300)
    return bc


def run(bc: pathlib.Path, *args: str, libs: tuple = ()) -> subprocess.CompletedProcess:
    return subprocess.run([str(taa.LLVM / "lli.exe"), "--dlopen=msvcrt.dll", *(f"--dlopen={x}" for x in libs), str(bc), *args],
                          capture_output=True, text=True, timeout=600)


def good(r: subprocess.CompletedProcess) -> str:
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-2000:]
    return r.stdout


def part_a() -> None:
    bc = build("pm4", A_C, [SRC])
    for p in ("A1", "A2", "A3", "A7", "A8", "A9", "AA", "A4", "A5"):
        print(good(run(bc, p)), end="")
    text = (SRC / "pm4scan.c").read_text(encoding="utf-8")
    for i, (what, old, new, part) in enumerate(BROKEN):
        assert text.count(old) == 1, f"{what}: {text.count(old)} places"
        d = OUT / f"broken{i}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "pm4scan.c").write_text(text.replace(old, new), encoding="utf-8")
        r = run(build(f"broken{i}", A_C, [d, SRC]), part)
        assert r.returncode, f"broken copy '{what}' passes {part}:\n{r.stdout}"
        print(f"A6 broken copy '{what}': {part} fails")


def main() -> None:
    part_a()
    part_b()
    part_c()
    print("test_scan_heavy: OK")


if __name__ == "__main__":
    main()
