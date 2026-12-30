#!/usr/bin/env python3
"""velfind.h, a velocity packed into 2_10_10_10 UNORM: roots of the two axes, signs in the alpha (CUSA09171, CUSA33388).

A. pm4scan.c: the pixel shader says what a 2_10_10_10 target is. Both layouts of the channels; not without two roots, without the thirds, into another
   target, unpacked, or behind the end of the code; none of our own shaders is taken for one. In a frame's lists: normals of the G-buffer (also with that very shader), HDR
   colour with depth, one that writes the depth and a display buffer are none; objects drawn into it later belong to it. The search tells it
   from a display buffer of the same format, pitch and size by the tile mode, and from any other target of the kind by the shader of the draw
B. the whole gv.c: nothing is offered before the canvas has its memory, nothing at all when there is none; the layout of the shader first, then the
   other; the T# hands sqv8 root x, root y, signs in this order; the address is that of the frame; proven, stored by its name, seeded in the next
   start (not before the memory is there); the search and the looks at odds: out. The fit speaks for the layout in use and proposes nothing
C. sqv8 on the host, through the T# gv.c makes: a camera's motion packed as the games pack it comes back, both layouts, all signs, several sizes; its texels are the
   ones gmv_splat_w and pc_vcopy would read; normals give no motion of the picture
D. canvas_live.h: without such a target the command list and its tables are word for word those of a canvas without the feature; with one there is one dispatch
   more, in front, and the T# of the canvas is 960x540 FLOAT
E. recorded frames, when VCFG_ATLAS_DUMP names the folders of their .npz files (needs numpy): the look finds the target and nothing else, the search the same
   address, past another target of the kind; the unpacked vectors take the picture before to the one shown, in the order the fences of the frames give
Broken copies of A, B and C fail."""
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

import host_cc
import test_scene_rect as sr
import test_velfind as tv

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC, SH = ROOT / "classic" / "source", ROOT / "classic" / "shaders"
OUT = ROOT / "build" / "tests" / "velsqrt"

# the instructions of such a shader's end, put together here: v_sqrt_f32, v_cvt_pkrtz_f16_f32, exp
ASM = r"""
#define V1(op, d, s)     (0x7E000000u | (uint32_t)(d) << 17 | (uint32_t)(op) << 9 | (uint32_t)(s))
#define SQRT(d, s)       V1(0x33, d, 256u + (s))
#define SQRT_ABS(d, s)   0xD2000000u | (0x180u + 0x33u) << 17 | 1u << 8 | (d), 256u + (s)
#define LIT(d, v)        V1(1, d, 255u), v
#define PACK(d, s0, s1)  (0x2Fu << 25 | (uint32_t)(d) << 17 | (uint32_t)(s1) << 9 | (uint32_t)(s0))
#define PACK_E64(d, s0, s1) 0xD2000000u | (0x100u + 0x2Fu) << 17 | (d), (uint32_t)(s0) | (256u + (s1)) << 9
#define EXP(tgt, compr, a, b) 0xF8000000u | 1u << 11 | 1u << 12 | (compr) << 10 | (uint32_t)(tgt) << 4 | 15u, (uint32_t)(a) | (uint32_t)(b) << 8
#define ENDPGM           0xBF810000u
#define ONE              242u
#define THIRD            0x3EAAAA3Bu
#define THIRDS2          0x3F2AAAE3u
#define LOAD16(d, b)     0xC0000000u | 4u << 22 | (d) << 15 | (b) / 2u << 9 | 1u << 8 | 56u
#define IMAGE            0xF0000100u, 0x00000400u
"""

A = tv.C[:tv.C.index("static pm4_find_t key(void)")] + ASM + r"""
#include "shaders.h"
#define N_ALB 0x2005a00000ull
#define N_NRM 0x2008be0000ull
#define VELT  0x20451e0000ull
#define DISPB 0x2048ff0000ull
#define HDR   0x2046000000ull
#define DEP   0x2043970000ull
static uint32_t code[32][64] __attribute__((aligned(256)));
static int ncode;
static uint64_t ps(const uint32_t *w, uint32_t n) { uint32_t *c = code[ncode++]; for (uint32_t i = 0; i < 64; i++) c[i] = i < n ? w[i] : ENDPGM; return (uint64_t)(uintptr_t)c; }
#define PS(...) ({ static const uint32_t w_[] = { __VA_ARGS__ }; ps(w_, sizeof(w_) / 4u); })
#define IS(...) ({ static const uint32_t w_[] = { __VA_ARGS__ }; pm4_sq_shader(w_, sizeof(w_) / 4u); })
static int rda(const void *p, size_t n, void *u) { return rd(p, n, u) || ((const char *)p >= (const char *)code && (const char *)p < (const char *)code + sizeof(code)); }
static void shp(uint64_t pc) { m[at++] = P3(0x76, 2); m[at++] = 0x008; m[at++] = (uint32_t)(pc >> 8); m[at++] = (uint32_t)(pc >> 40); }
static void tgt(uint32_t slot, uint64_t b, uint32_t f, uint32_t n, uint32_t tile) { uint32_t v[14] = { (uint32_t)(b >> 8), 239u, 1920u * 1088u / 64u - 1u, 0, info(f, n), tile }; ctxn(0x318u + 15u * slot, v, 14); }
static void mask(uint32_t s) { ctx(0x202, 1u << 4); ctx(0x08E, s); ctx(0x08F, s); }
static void depth(int on, int wr) { ctx(0x010, on ? 3u : 0u); ctx(0x014, (uint32_t)(DEP >> 8)); ctx(0x016, 255u | 143u << 11); ctx(0x200, on ? 2u | (wr ? 4u : 0u) | 6u << 4 : 0u); }
static pm4_frame_t f;
static void look(void)
{
    memset(&f, 0, sizeof(f));
    f.mode = PM4_SIZES; f.uv_on = 1; f.pic_w = 1920; f.pic_h = 1080; f.readable = rda; f.readable_fresh = rda; f.clock = clk; f.max_dwords = 8u << 20;
    pm4_frame_begin(&f); pm4_call_begin(&f); OK(pm4_walk_entry(&f, m, at, 0) == 0);
}
static uint32_t nsq(void) { uint32_t n = 0; for (uint32_t i = 0; i < f.nuv; i++) n += f.uv[i].sq != 0; return n; }
int main(void)
{
    /* the shader */
    OK(IS(LIT(2, THIRD), LIT(1, THIRDS2), SQRT_ABS(0, 0), SQRT_ABS(2, 3), PACK(0, 256, 1), PACK(1, ONE, 2), EXP(0, 1, 1, 0), ENDPGM) == PM4_SQ_YZ);
    OK(IS(LIT(2, THIRD), LIT(1, THIRDS2), SQRT_ABS(2, 3), SQRT_ABS(0, 0), PACK(1, ONE, 1), PACK(0, 258, 0), EXP(0, 1, 0, 1), ENDPGM) == PM4_SQ_XY);
    OK(IS(LOAD16(0, 16), IMAGE, LIT(2, 0x3EAAAAABu), LIT(1, 0x3F2AAAABu), SQRT(2, 3), SQRT(0, 0), PACK_E64(1, ONE, 1), PACK(0, 258, 0), EXP(0, 1, 0, 1), ENDPGM) == PM4_SQ_XY);
    OK(IS(LIT(2, THIRD), LIT(1, THIRDS2), SQRT(2, 3), SQRT(0, 0), PACK(1, 260, 1), PACK(0, 258, 0), EXP(0, 1, 0, 1), ENDPGM) == PM4_SQ_YZ);      /* no constant */
    OK(!IS(LIT(2, THIRD), LIT(1, THIRDS2), SQRT(2, 3), PACK(1, ONE, 1), PACK(0, 258, 0), EXP(0, 1, 0, 1), ENDPGM));                              /* one root */
    OK(!IS(LIT(2, THIRD), SQRT(2, 3), SQRT(0, 0), PACK(1, ONE, 1), PACK(0, 258, 0), EXP(0, 1, 0, 1), ENDPGM));                                   /* one third */
    OK(!IS(LIT(2, 0x3E999999u), LIT(1, 0x3F19999Au), SQRT(2, 3), SQRT(0, 0), PACK(1, ONE, 1), PACK(0, 258, 0), EXP(0, 1, 0, 1), ENDPGM));        /* .3 and .6: a shader for grey */
    OK(!IS(LIT(2, THIRD), LIT(1, THIRDS2), SQRT(2, 3), SQRT(0, 0), PACK(1, ONE, 1), PACK(0, 258, 0), EXP(1, 1, 0, 1), ENDPGM));                  /* colour 1 */
    OK(!IS(LIT(2, THIRD), LIT(1, THIRDS2), SQRT(2, 3), SQRT(0, 0), PACK(1, ONE, 1), PACK(0, 258, 0), EXP(0, 0, 0, 1), ENDPGM));                  /* four floats */
    OK(!IS(LIT(2, THIRD), LIT(1, THIRDS2), SQRT(2, 3), ENDPGM, SQRT(0, 0), PACK(1, ONE, 1), PACK(0, 258, 0), EXP(0, 1, 0, 1), ENDPGM));          /* another program behind it */
    OK(!IS(0x7E000000u | 1u << 17 | 1u << 9 | 255u, SQRT(1, 1), SQRT(0, 0), LIT(2, THIRD), LIT(1, THIRDS2), PACK(1, ONE, 1), EXP(0, 1, 0, 1)));  /* a literal that looks like a root is a literal */
    OK(!pm4_sq_shader(NULL, 0)); { const uint32_t cut[] = { LIT(2, THIRD), 0xF8000000u }; OK(!pm4_sq_shader(cut, 3)); OK(!pm4_sq_shader(cut, 1)); }
    #define OURS(c) OK(!pm4_sq_shader(c, sizeof(c) / 4u))
    OURS(rin8_code); OURS(rout8_code); OURS(sqv8_code); OURS(warp8_code); OURS(gvc8_code); OURS(ups4_code); OURS(me1_code); OURS(rcas8_code);

    /* the frame */
    const uint64_t vel = PS(LIT(2, THIRD), LIT(1, THIRDS2), SQRT_ABS(0, 0), SQRT_ABS(2, 3), PACK(0, 256, 1), PACK(1, ONE, 2), EXP(0, 1, 1, 0), ENDPGM),
                   vxy = PS(LIT(2, THIRD), LIT(1, THIRDS2), SQRT(2, 3), SQRT(0, 0), PACK(1, ONE, 1), PACK(0, 258, 0), EXP(0, 1, 0, 1), ENDPGM),
                   mat = PS(LIT(2, THIRD), SQRT(0, 0), EXP(0, 1, 0, 1), EXP(1, 1, 0, 1), EXP(2, 1, 0, 1), ENDPGM), col = PS(SQRT(0, 0), SQRT(1, 1), PACK(0, 256, 1), EXP(0, 1, 0, 0), ENDPGM);
    for (int k = 0; k < 8; k++) {
        at = 0; vp(1920, 1080);
        mask(0xF00u); tgt(2, 0x20449e8000ull, 9, 0, 14); depth(1, 1);                                                /* another pass has bound such a target to colour 2 */
        depth(1, 1); mask(0xFFFu); tgt(0, N_ALB, 6, 7, 14); tgt(1, 0x20083e8000ull, 10, 1, 14); tgt(2, N_NRM, 9, 0, 14); shp(k == 1 ? vel : mat); for (int i = 0; i < 40; i++) { nop(9); draw(); }
        depth(1, k == 5); mask(0xFu); tgt(0, VELT, k == 6 ? 9 : 9, k == 6 ? 7 : 0, 14); shp(k == 2 ? col : k == 7 ? vxy : vel); if (k == 4) depth(0, 0);
        if (k != 3) { draw(); }
        shp(mat); for (int i = 0; i < (k == 3 ? 0 : 5); i++) draw();                                                /* what moves is drawn into it with its own shaders */
        mask(0xFFu); tgt(0, N_ALB, 6, 7, 14); tgt(1, VELT, 9, 0, 14); if (k != 3) draw();                          /* .. or beside a colour */
        depth(1, 0); mask(0xFu); tgt(0, HDR, 9, 0, 14); shp(col); draw(); draw();
        depth(0, 0); tgt(0, DISPB, 9, 0, 10); shp(col); draw();
        look();
        const int is = k == 0 || k == 1 || k == 7;
        OK(nsq() == (uint32_t)is && f.nuvq == (uint32_t)is); if (bad) { printf("frame %d: %u\n", k, nsq()); break; }
        if (is) { const pm4_uv_t *u = NULL; for (uint32_t i = 0; i < f.nuv; i++) if (f.uv[i].sq) u = &f.uv[i];
            OK(u->base == VELT && u->pc == (k == 7 ? vxy : vel) && u->sq == (k == 7 ? PM4_SQ_XY : PM4_SQ_YZ) && u->draws == 7u && !u->slot && !u->by_draw && u->w == 1920u && u->h == 1080u && u->d.tile == 14u && u->d.alloc_h == 1088u); }
        /* the search: a display buffer in front of it (the end of the frame before, in the list where it begins) has the same key but for the tile mode */
        const uint32_t end = at; at = end; tgt(0, DISPB, 9, 0, 10); draw(); tgt(0, VELT, 9, 0, 14);
        pm4_find_t q; memset(&q, 0, sizeof(q)); q.fmt = 9; q.pitch = 239; q.slice = 1920u * 1088u / 64u - 1u; q.readable = rda; q.clock = clk; q.tile1 = 15;
        OK(pm4_find_cb(&q, m + end, at - end) == 1 && q.base == VELT); q.have = 0; q.tile1 = 0; OK(pm4_find_cb(&q, m + end, at - end) == 1 && q.base == DISPB); q.have = 0; q.tile1 = 9; OK(!pm4_find_cb(&q, m + end, at - end));
    }
    /* another target of the kind in front of it, in colour 0 beside three more (CUSA33388): the shader of the draw tells, wherever it is set */
    for (int k = 0; k < 7; k++) {
        #define DECOY 0x2007bf0000ull
        at = 0; vp(1920, 1080); depth(1, 1); mask(0xFFFFu); shp(mat);
        for (int i = 0; i < 30; i++) { tgt(0, DECOY, 9, 0, 14); tgt(1, N_ALB, 6, 7, 14); nop(9); draw(); }
        if (k == 1) shp(vel);                                  /* the shader first, then the target */
        depth(1, 0); mask(0xFu); tgt(0, VELT, 9, 0, 14); if (k == 2) { shp(mat); draw(); }   /* cleared by another shader before */
        if (k != 1) shp(k == 3 ? col : vel);
        if (k == 4) { ctx(0x200, 0u); tgt(0, HDR, 9, 7, 14); draw(); tgt(0, VELT, 9, 0, 14); }   /* the same shader into another kind of target */
        nop(20); if (k != 5) draw(); shp(mat); if (k == 6) { tgt(0, DECOY, 9, 0, 14); } draw();
        pm4_find_t q; memset(&q, 0, sizeof(q)); q.fmt = 9; q.pitch = 239; q.slice = 1920u * 1088u / 64u - 1u; q.readable = rda; q.clock = clk; q.tile1 = 15; q.pc = vel;
        const int got = pm4_find_cb(&q, m, at), want = k != 3 && k != 5;
        OK(got == want && (!got || q.base == VELT));
        if (got) { const uint32_t place = q.at; q.have = 0; q.dw = 0; q.skip = 0; q.pc = 0; OK(pm4_find_cb(&q, m, at) == 1 && q.base == DECOY && q.at < place); }
    }
    printf("%s\n", bad ? "FAIL" : "ok");
    return bad != 0;
}
"""

A_BROKEN = [
    ("one root is enough", "if (roots < 2u || third != 3u", "if (roots < 1u || third != 3u"),
    ("no thirds", "if (roots < 2u || third != 3u", "if (roots < 2u"),
    ("any colour", "if (e == 0x3Eu && !(x >> 4 & 63u)) {", "if (e == 0x3Eu) {"),
    ("the layout is not read", "if (one[j] == (y >> 8 & 255u)) how = PM4_SQ_XY;", "{}"),
    ("literals are read as code", "k += lit;\n            if (op == 0x3Fu)", "\n            if (op == 0x3Fu)"),
    ("the shader is not asked", "&& (!sq || (how = uv_sq(f)) != 0u)) {", "&& (!sq || (how = 1u) != 0u)) {"),
    ("beside others too", "f->nuvq < PM4_MAX_UVQ && n == 1 && !t[i].slot", "f->nuvq < PM4_MAX_UVQ"),
    ("the tile mode is not looked at", "&& (!k->tile1 || (k->reg[CB_ATTRIB] & 0x1Fu) + 1u == k->tile1)", ""),
    ("the shader of the draw is not asked", "if (find_draw(PKT_OP(h)) && ((uint64_t)(k->ps[1] & 0xFFu) << 40 | (uint64_t)k->ps[0] << 8) == k->pc && find_is", "if (find_draw(PKT_OP(h)) && find_is"),
    ("the write is the hit", "if (k->pc || !find_is(k, need)) continue;", "if (!find_is(k, need)) continue;"),
]

B = tv.GV_MAIN[:tv.GV_MAIN.index("int main(")] + r"""
#define VA 0x0a10000000ull
#define NM UV_NAMEF(0u, 0u, 9u)
#define PC0 0x203cb2eb00ull
static uint64_t g_shp = PC0, g_shp_l = PC0;     // where the look sees the shader; where the lists bind it
static uint32_t g_front = 60;
static void x_draw(uint64_t pc) { xm[xn++] = 3u << 30 | 2u << 16 | 0x76u << 8; xm[xn++] = 8u; xm[xn++] = (uint32_t)(pc >> 8); xm[xn++] = (uint32_t)(pc >> 40); xm[xn++] = 3u << 30 | 1u << 16 | 0x2Du << 8; xm[xn++] = 3u; xm[xn++] = 2u; }
// first: another target of the same kind in front, by another shader. same: by that very shader
static int g_same;
static void qlists(uint64_t vel, uint64_t first)
{
    void *l[1]; uint32_t z[1];
    xn = 0; l[0] = xm; for (uint32_t q = 0; q < g_front; q++) x_nop(20);
    for (int k = 0; k < 3; k++) {     // a display buffer, another target like it, the velocity
        const uint64_t b = k == 0 ? 0x2048ff0000ull : k == 1 ? first : vel;
        const uint32_t v[14] = { (uint32_t)(b >> 8), PITCH / 8u - 1u, PITCH * ROWS / 64u - 1u, 0, 9u << 2, k ? 14u : 10u };
        if (b) { x_ctx(0x318u, v, 14); x_nop(20); x_draw(k == 2 || (k == 1 && g_same) ? g_shp_l : 0x209edf7600ull); }
    }
    z[0] = xn * 4u; vf_submit(1, l, z);
}
static void qlook(uint64_t vel, uint32_t how, uint32_t draws, int over, int whole)
{
    memset(&g_lf, 0, sizeof(g_lf));
    g_lf.draws = draws;
    if (vel) {
        pm4_uv_t *u = &g_lf.uv[g_lf.nuv++]; g_lf.nuvq++;
        u->base = vel; u->size = (uint64_t)PITCH * ROWS * 4u; u->d.fmt = 9; u->d.pitch = PITCH; u->d.alloc_h = ROWS; u->d.tile = 14; u->w = 1742; u->h = 980; u->ncol = 1;
        u->cb_pitch = PITCH / 8u - 1u; u->cb_slice = PITCH * ROWS / 64u - 1u; u->draws = 1; u->last = 30; u->sq = how; u->pc = g_shp; if (over) { u->by = vel; u->by_draw = 80; u->by_kind = 10; }
    }
    g_now += 100000u;
    vf_look(&g_lf, 1, g_vf.seq, whole);
    (void)vf_io(g_now);
}
static void qfresh(int mem) { g_shp = g_shp_l = PC0; g_same = 0; g_front = 60; fresh("CUSA00001\n"); memset(&g_sqv, 0, sizeof(g_sqv)); g_uv_fails = 0; memset(g_fv, 0, sizeof(g_fv)); g_fv_trial = -1; memset(&g_gvf, 0, sizeof(g_gvf)); memset(g_gvf_ord, 0, sizeof(g_gvf_ord)); g_gvf_addr = 0; g_gvf_box.full = 0; g_gvf_bk = 0; g_gvf_bk_gen = ~0u; if (mem) gv_packed_ready(mem); }
static int in_mvc(uint64_t a) { for (int k = 0; k < g_mvc_n; k++) if (g_mvc[k].base == a) return 1; return 0; }
static void goods40(void) { for (int i = 0; i < 40; i++) { (void)gv_mvfg_trusted(V.gen); gv_mvfg_good(); } }
static uint32_t g_rs = 1;
static float rnd(void) { g_rs = g_rs * 1664525u + 1013904223u; return (float)(g_rs >> 8) / 16777216.f - .5f; }
static void fitted(int n, float ax, float ay)      // the own flow = a * what the canvas reads
{
    static float st[GVF_STATS_FLOATS];
    while (n--) {
        const float cx = 60.f * rnd(), cy = 40.f * rnd();
        memset(st, 0, sizeof(st));
        for (int j = 0; j < 64; j++) {
            const float mx = cx + 12.f * rnd(), my = cy + 10.f * rnd();
            st[4 * j] = .02f; st[4 * j + 1] = .1f; st[4 * j + 2] = 5.f; st[4 * j + 3] = .5f;
            st[GVF_B1 + 4 * j] = mx + rnd(); st[GVF_B1 + 4 * j + 1] = my + rnd(); st[GVF_B1 + 4 * j + 2] = mx / ax; st[GVF_B1 + 4 * j + 3] = my / ay; st[GVF_B2 + 4 * j] = .02f;
        }
        g_now += 33333u; gv_mvfg_fit(st, V.gen); gvf_tick();
    }
}
int main(int argc, char **argv)
{
    uint64_t a; uint32_t t[8]; float d[4];
    snprintf(g_bb_dir, sizeof(g_bb_dir), "%s", argv[1]);
    // no memory yet: asked for, nothing in the check; there it is: at once
    qfresh(0); scene(0); ASSERT(!V.ok && !gv_packed_wanted());
    qlook(VA, PM4_SQ_YZ, 230, 0, 1); ASSERT(gv_packed_wanted() && !V.ok && !g_mvc_n && log_seen("VELSQRT look 0"));
    qlook(VA, PM4_SQ_YZ, 230, 0, 1); ASSERT(!V.ok);
    gv_packed_ready(1); ASSERT(!gv_packed_wanted()); (void)vf_io(g_now);
    ASSERT(V.ok && V.addr == NM && V.wide && V.weak && V.d.fmt == 9u && !strcmp(V.dec.name, "sq-yz") && V.nhyp == 2 && V.dec.ax == 960.f && V.dec.ay == -540.f && !V.dec.bx && !V.dec.by);
    // the T#: root x, root y, signs; the address of the frame at hand, past the display buffer
    qlists(VA + 0x100000u, 0); ASSERT(target(&a, t, d) && a == VA + 0x100000u && gv_mvfg_packed() && ((t[1] >> 20) & 63u) == 9u && !(t[1] >> 26 & 15u) && (t[3] & 0xFFFu) == (5u | 6u << 3 | 7u << 6 | 1u << 9));
    ASSERT(d[0] == 960.f && d[1] == -540.f && (gv_mvfg_wide_strict() & 18) == 18 && !gv_mvfg_wide_px()); gv_frame_end();
    qlists(0, 0); ASSERT(!target(&a, t, d)); gv_frame_end();          // not in this frame
    // no scan takes its place, and it is not in the way of one
    { const uint32_t gen = V.gen; scene(0); ASSERT(V.addr == NM && V.gen == gen); }
    // the fit: it speaks for the layout in use; another line proposes nothing
    { const uint32_t gen = V.gen; fitted(12, 960.f, -540.f); ASSERT(g_gvf_bk == 2u && V.gen == gen && log_seen("the fit names the current decode")); qlists(VA, 0); ASSERT(target(&a, t, d) && (gv_mvfg_wide_strict() & 8)); gv_frame_end(); }
    // it fails: the other layout, its fit from the start; then none, and after the second time never again
    FAIL_ONE(); ASSERT(V.ok && V.addr == NM && !strcmp(V.dec.name, "sq-xy"));
    qlists(VA, 0); ASSERT(target(&a, t, d) && (t[3] & 0xFFFu) == (4u | 5u << 3 | 7u << 6 | 1u << 9)); gv_frame_end();
    { const uint32_t gen = V.gen; fitted(40, -960.f, 540.f); ASSERT(V.gen == gen && !g_gvf_bk && g_gvf_num == 0x92u); }
    FAIL_ONE(); ASSERT(!V.ok && !in_mvc(NM)); qlook(VA, PM4_SQ_YZ, 230, 0, 1); ASSERT(!V.ok);
    g_now += 130000000u; qlook(VA, PM4_SQ_YZ, 230, 0, 1); ASSERT(V.ok && !strcmp(V.dec.name, "sq-yz")); FAIL_ONE(); FAIL_ONE(); g_now += 400000000u; qlook(VA, PM4_SQ_YZ, 230, 0, 1); ASSERT(!V.ok);
    // the layout the shader shows comes first
    qfresh(1); scene(0); qlook(VA, PM4_SQ_XY, 230, 0, 1); ASSERT(V.ok && !strcmp(V.dec.name, "sq-xy")); FAIL_ONE(); ASSERT(V.ok && !strcmp(V.dec.name, "sq-yz"));
    // a menu, half a frame, one that is written over: nothing
    qfresh(1); scene(0); qlook(VA, PM4_SQ_YZ, 90, 0, 1); qlook(VA, PM4_SQ_YZ, 230, 0, 0); qlook(VA, PM4_SQ_YZ, 230, 1, 1); ASSERT(!V.ok && !g_mvc_n);
    // a title with 16_16 targets of its own: they have their turn first
    qfresh(1); scene(1); ASSERT(V.ok && V.addr == 0x0a08000000ull); { const uint32_t gen = V.gen; qlook(VA, PM4_SQ_YZ, 230, 0, 1); ASSERT(V.gen == gen && V.addr == 0x0a08000000ull); }
    // .. and once one is proven nothing is looked for
    goods40(); ASSERT(gv_mvfg_trusted(V.gen)); { const uint32_t gen = V.gen; for (int i = 0; i < 5; i++) qlook(VA, PM4_SQ_YZ, 230, 0, 1); ASSERT(V.gen == gen); }
    // no memory to be had
    qfresh(-1); scene(0); qlook(VA, PM4_SQ_YZ, 230, 0, 1); qlook(VA, PM4_SQ_YZ, 230, 0, 1); ASSERT(!V.ok && !g_mvc_n && log_seen("no memory to unpack"));
    // proven: stored by its name with its layout, there in the next start as soon as the memory is
    qfresh(1); scene(0); qlook(VA, PM4_SQ_YZ, 230, 0, 1); goods(); goods40(); idle();
    ASSERT(gv_mvfg_trusted(V.gen) && has(GMAIN, "mv e0000090000 fmt 9 num 0 w 1742 h 980") && has(GMAIN, "dn sq-yz"));
    { static char first[1024]; snprintf(first, sizeof(first), "%s", text_of(GMAIN)); strcpy(g_keep_p[0], GMAIN); strcpy(g_keep_t[0], first); qfresh(0); memset(g_keep_p, 0, sizeof(g_keep_p)); }
    idle(); ASSERT(GC.v.ok && !V.ok && gv_packed_wanted()); qlook(VA, PM4_SQ_YZ, 230, 0, 1); ASSERT(!V.ok);
    gv_packed_ready(1); idle(); (void)vf_io(g_now); ASSERT(V.ok && V.seeded && V.addr == NM && !strcmp(V.dec.name, "sq-yz") && g_vf.on && g_vf.k.tile1 == 15u);
    qlists(VA, 0); ASSERT(target(&a, t, d) && a == VA && (gv_mvfg_wide_strict() & 4)); gv_frame_end();
    // records that are none
    { gvc_ent_t e; gvc_ent_parse("mv e0000090000 fmt 9 num 0 w 1742 h 980 pitch 1792 alloch 1024 tile 14 score 40 src CB dec 960:-540:0:0 dn sq-xy weak 1", 0, &e); ASSERT(e.ok);
      gvc_ent_parse("mv 0a10000000 fmt 9 num 0 w 1742 h 980 pitch 1792 alloch 1024 tile 14 score 40 src CB dec 960:-540:0:0 dn sq-xy weak 1", 0, &e); ASSERT(!e.ok);
      gvc_ent_parse("mv e0000090000 fmt 9 num 0 w 1742 h 980 pitch 1792 alloch 1024 tile 14 score 40 src CB dec 960:-540:0:0 dn uv weak 1", 0, &e); ASSERT(!e.ok);
      gvc_ent_parse("mv e0000090000 fmt 9 num 7 w 1742 h 980 pitch 1792 alloch 1024 tile 14 score 40 src CB dec 960:-540:0:0 dn sq-xy weak 1", 0, &e); ASSERT(!e.ok); }
    // another target of that kind stands first in every frame (CUSA33388): it is never handed out
    qfresh(1); scene(0); qlook(VA, PM4_SQ_YZ, 230, 0, 1); ASSERT(V.ok && g_vf.k.pc == PC0);
    for (int i = 0; i < 60; i++) { g_front = 60u + (uint32_t)(i * 13 % 400); qlists(VA, 0x0a30000000ull); ASSERT(target(&a, t, d) && a == VA); gv_frame_end(); if (i % 6 == 5) { qlook(VA, PM4_SQ_YZ, 230, 0, 1); ASSERT(V.ok && !g_sqv.other); } }
    // the level is another one and its shader lies elsewhere: no address, no wrong one, looks two seconds apart until one says where; the target stays
    { const uint32_t gen = V.gen; goods40(); ASSERT(gv_mvfg_trusted(gen)); ASSERT(vf_io(g_now) == VF_WATCH); g_shp_l = 0x2040000000ull;
      for (int i = 0; i < 31; i++) { qlists(VA, 0x0a30000000ull); ASSERT(!target(&a, t, d)); gv_frame_end(); }
      ASSERT(vf_io(g_now) == 2000000u); g_shp = g_shp_l; qlook(VA, PM4_SQ_YZ, 230, 0, 1); ASSERT(log_seen("the search goes on with that one"));
      qlists(VA, 0x0a30000000ull); ASSERT(target(&a, t, d) && a == VA); gv_frame_end(); ASSERT(vf_io(g_now) == VF_WATCH && V.gen == gen && gv_mvfg_trusted(gen));
      // a film without the pass: the looks that come sooner do not end it, and they do not go on for ever
      for (int i = 0; i < 40; i++) { qlists(0, 0); gv_frame_end(); }
      for (int i = 0; i < 9; i++) { ASSERT(vf_io(g_now) == 2000000u); g_now += 2000000u; qlook(0, 0, 230, 0, 1); ASSERT(V.ok && V.gen == gen); } g_now += 2000000u; qlook(0, 0, 230, 0, 1); ASSERT(vf_io(g_now) == VF_LOOK && V.gen == gen); }
    // a record is not seeded before a look has named the shader: the search would have nothing to go by
    qfresh(1); scene(0); qlook(VA, PM4_SQ_YZ, 230, 0, 1); goods(); goods40(); idle(); { static char first[1024]; snprintf(first, sizeof(first), "%s", text_of(GMAIN)); strcpy(g_keep_p[0], GMAIN); strcpy(g_keep_t[0], first); qfresh(1); memset(g_keep_p, 0, sizeof(g_keep_p)); }
    idle(); ASSERT(GC.v.ok && !V.ok && vf_io(g_now) == 2000000u); qlook(VA, PM4_SQ_YZ, 230, 0, 1); ASSERT(V.ok && V.seeded); qlists(VA, 0x0a30000000ull); ASSERT(target(&a, t, d) && a == VA); gv_frame_end();
    // two targets by that very shader: twice at odds with the look, and it is out; once both agree again, twice, it is back
    qfresh(1); scene(0); qlook(VA, PM4_SQ_YZ, 230, 0, 1); ASSERT(V.ok); g_same = 1;
    qlists(VA, 0); gv_frame_end(); qlook(VA, PM4_SQ_YZ, 230, 0, 1); ASSERT(V.ok && !g_sqv.other);
    for (int i = 0; i < 2; i++) { ASSERT(V.ok); qlists(VA, 0x0a30000000ull); gv_frame_end(); qlook(VA, PM4_SQ_YZ, 230, 0, 1); }
    ASSERT(!V.ok && g_sqv.out && !in_mvc(NM)); for (int i = 0; i < 4; i++) { qlists(VA, 0x0a30000000ull); gv_frame_end(); qlook(VA, PM4_SQ_YZ, 230, 0, 1); ASSERT(!V.ok && g_vf.on); }
    g_same = 0; qlists(VA, 0x0a30000000ull); gv_frame_end(); qlook(VA, PM4_SQ_YZ, 230, 0, 1); ASSERT(!V.ok);
    qlists(VA, 0x0a30000000ull); gv_frame_end(); qlook(VA, PM4_SQ_YZ, 230, 0, 1); ASSERT(V.ok && V.addr == NM && !g_sqv.out && log_seen("agree again"));
    // gone from three looks a while apart: dropped
    qfresh(1); scene(0); qlook(VA, PM4_SQ_YZ, 230, 0, 1); ASSERT(V.ok); for (int i = 0; i < 3; i++) { ASSERT(V.ok); g_now += 16000000u; qlook(0, 0, 230, 0, 1); } ASSERT(!V.ok && log_seen("was in none of the last three looks"));
    printf("all checks passed\n");
    return 0;
}
""".replace("int main(int argc", tv.GV_MAIN[tv.GV_MAIN.index("    #define FAIL_ONE()"):].split("\n")[0].strip() + "\nint main(int argc", 1)

GV_BROKEN = [
    ("velfind.h", "offered without the memory", "if (g_sqv.ready > 0) { uv_candidate(u, f->draws); return; }", "{ uv_candidate(u, f->draws); return; }"),
    ("velfind.h", "the search is not compared", "if (b && whole) g_sqv.other = b == u->base ? 0u : g_sqv.other + 1u;", ""),
    ("velfind.h", "any tile mode", "V.d.fmt == 9u ? V.d.tile + 1u : 0u, V.d.fmt == 9u ? g_sqv.pc : 0u);", "0u, V.d.fmt == 9u ? g_sqv.pc : 0u);"),
    ("velfind.h", "any shader", "V.d.fmt == 9u ? V.d.tile + 1u : 0u, V.d.fmt == 9u ? g_sqv.pc : 0u);", "V.d.fmt == 9u ? V.d.tile + 1u : 0u, 0u);"),
    ("velfind.h", "the shader of the first look stays", "g_sqv.pc = u->pc; g_sqv.other = 0;", "if (!g_sqv.pc) g_sqv.pc = u->pc;"),
    ("velfind.h", "out for good", "if (g_sqv.agree < 2u) return;", "return;"),
    ("gv.c", "one layout for both", "(strcmp(dec->name, \"sq-xy\") != 0 ? 5u | 6u << 3 : 4u | 5u << 3)", "(5u | 6u << 3)"),
    ("gv.c", "the shader's layout is not heard", "if (c->d.fmt == 9u) sq_order(h, nh);", ""),
    ("gv.c", "seeded without the memory", "(GC.v.fmt != 9u || (g_sqv.ready > 0 && g_sqv.pc && !g_sqv.out)) &&", ""),
    ("gv.c", "the points of the other layout stay", "!strcmp(V.dec.name, \"sq-xy\") ? 0x92u : 0x91u;", "0x91u;"),
]

C = r"""
#include <stdint.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <immintrin.h>
typedef int32_t i4 __attribute__((vector_size(16)));
typedef float f4 __attribute__((vector_size(16)));
typedef int32_t i8 __attribute__((vector_size(32)));
static uint32_t *img, *out; static int iw, ih;
/* image_load through a T#: 2_10_10_10 UNORM, the channel order of its word 3 */
void h_loadf(f4 *r, int x, int y, const i8 *t)
{
    const uint32_t *w = (const uint32_t *)t; float c[8] = { 0, 1 }, o[4];
    if ((w[1] >> 20 & 63u) != 9u || (w[1] >> 26 & 15u)) { printf("not that format\n"); exit(3); }
    if (x < 0 || y < 0 || x >= iw || y >= ih || (int)(w[2] & 16383u) + 1 != iw || (int)(w[2] >> 14 & 16383u) + 1 != ih) { printf("load outside %d %d of %dx%d\n", x, y, iw, ih); exit(3); }
    const uint32_t v = img[y * iw + x];
    c[4] = (float)(v & 1023u) / 1023.f; c[5] = (float)(v >> 10 & 1023u) / 1023.f; c[6] = (float)(v >> 20 & 1023u) / 1023.f; c[7] = (float)(v >> 30) / 3.f;
    for (int i = 0; i < 4; i++) o[i] = c[w[3] >> 3 * i & 7u];
    memcpy(r, o, 16);
}
void h_loadi(void) {} void h_gather(void) {} void h_sample(void) {} void h_store(void) {}
void h_bstore(int v, const i4 *d, int off) { (void)d; if (off < 0 || off >= 960 * 540 * 4) { printf("buffer outside\n"); exit(3); } out[off / 4] = (uint32_t)v; }
void sqv8_main(const void *t, int gx, int gy, int tid);
static void unpack(int xy)     /* the table as canvas_live.h fills it, the T# as gv.c does */
{
    static uint32_t tab[64] __attribute__((aligned(64)));
    const float k[2] = { (float)iw * (1.f / 1920.f), (float)ih * (1.f / 1080.f) };
    memset(tab, 0, sizeof(tab));
    tab[1] = 9u << 20; tab[2] = (uint32_t)(iw - 1) | (uint32_t)(ih - 1) << 14;
    tab[3] = 4u | 5u << 3 | 6u << 6 | 7u << 9;
    { uint32_t *t = tab; struct { char name[12]; } dec_, *dec = &dec_; strcpy(dec->name, xy ? "sq-xy" : "sq-yz"); @SWIZZLE@ }
    memcpy(tab + 12, k, 8); tab[14] = (uint32_t)iw - 1u; tab[15] = (uint32_t)ih - 1u;
    for (int gy = 0; gy < 68; gy++) for (int gx = 0; gx < 120; gx++) for (int i = 0; i < 64; i++) sqv8_main(tab, gx, gy, i);
}
static void got(int x, int y, float v[2]) { const uint32_t w = out[y * 960 + x]; v[0] = _cvtsh_ss((unsigned short)w); v[1] = _cvtsh_ss((unsigned short)(w >> 16)); }
/* dx, dy in pixels of the picture from the new place to the old one -> the word: minus by bit 0 for x, plus by bit 1 for y, y down */
static uint32_t u10(float q) { q = q < 0.f ? 0.f : q > 1.f ? 1.f : q; return (uint32_t)(q * 1023.f + .5f); }
static uint32_t pack(float dx, float dy, int xy, uint32_t other)
{
    const float nx = dx / 960.f, ny = dy / 540.f; const uint32_t a = (nx < 0.f ? 1u : 0u) | (ny > 0.f ? 2u : 0u), qx = u10(sqrtf(fabsf(nx))), qy = u10(sqrtf(fabsf(ny)));
    return xy ? qx | qy << 10 | 1023u << 20 | a << 30 : other | qx << 10 | qy << 20 | a << 30;
}
static int bad;
#define OK(c) do { if (!(c)) { bad++; printf("line %d: %s\n", __LINE__, #c); } } while (0)
static void motion(int x, int y, float *dx, float *dy)   /* a camera that turns and rolls about the middle, and a block that moves by itself */
{
    const float X = ((float)x + .5f) / (float)iw * 1920.f - 960.f, Y = ((float)y + .5f) / (float)ih * 1080.f - 540.f;
    *dx = .06f * X - .02f * Y + 4.f; *dy = .02f * X + .06f * Y - 3.f;
    if (X > 100.f && X < 300.f && Y > -200.f && Y < 50.f) { *dx = -70.f; *dy = 45.f; }
}
int main(int argc, char **argv)
{
    static const int size[4][2] = { { 1920, 1080 }, { 1600, 900 }, { 1280, 720 }, { 1742, 980 } };
    img = malloc(1920 * 1080 * 4); out = malloc(960 * 540 * 4);
    if (argc > 4) {   /* recorded: raw words w x h, layout -> the unpacked texels */
        iw = atoi(argv[2]); ih = atoi(argv[3]); FILE *f = fopen(argv[1], "rb"); if (!f || fread(img, 4, (size_t)iw * ih, f) != (size_t)iw * ih) return 2; fclose(f);
        unpack(atoi(argv[4])); f = fopen(argv[1], "wb"); fwrite(out, 4, 960 * 540, f); fclose(f); return 0;
    }
    for (int s = 0; s < 4; s++) for (int xy = 0; xy < 2; xy++) {
        iw = size[s][0]; ih = size[s][1];
        for (int y = 0; y < ih; y++) for (int x = 0; x < iw; x++) { float dx, dy; motion(x, y, &dx, &dy); img[y * iw + x] = pack(dx, dy, xy, (uint32_t)(x * 7 + y) & 1023u); }
        memset(out, 0xFF, 960 * 540 * 4); unpack(xy);
        float most = 0.f; uint32_t seen = 0;
        for (int y = 0; y < 540; y++) for (int x = 0; x < 960; x++) {
            /* what gmv.py gmv_splat_w reads of the game's target for the pixel (2x + 1, 2y + 1), and pcnet._texel */
            int tx = (int)floorf(((float)(2 * x + 1) + .5f) * ((float)iw * (1.f / 1920.f))), ty = (int)floorf(((float)(2 * y + 1) + .5f) * ((float)ih * (1.f / 1080.f)));
            tx = tx < iw ? tx : iw - 1; ty = ty < ih ? ty : ih - 1;
            float dx, dy, v[2]; motion(tx, ty, &dx, &dy); got(x, y, v);
            const float ex = fabsf(960.f * v[0] - dx), ey = fabsf(-540.f * v[1] - dy), tol = .03f + .0012f * sqrtf(960.f * (fabsf(dx) + fabsf(dy)));
            if (ex > tol || ey > tol) { if (bad++ < 3) printf("%dx%d %s at %d %d: %g %g, not %g %g\n", iw, ih, xy ? "xy" : "yz", x, y, 960. * v[0], -540. * v[1], dx, dy); }
            most = fmaxf(most, fmaxf(ex, ey)); seen |= 1u << ((dx < 0.f) | (dy < 0.f) << 1);
        }
        OK(seen == 15u);
        printf("C %dx%d channels %s: off by at most %.3f px, all four signs\n", iw, ih, xy ? "x, y" : "y, z", most);
        /* the other layout is another motion */
        unpack(!xy); double e = 0; for (int y = 0; y < 540; y += 7) for (int x = 0; x < 960; x += 7) { float v[2], dx, dy; got(x, y, v); motion(x * iw / 960, y * ih / 540, &dx, &dy); e += fabsf(960.f * v[0] - dx) + fabsf(-540.f * v[1] - dy); } e /= 78. * 138.;
        OK(e > 40.);
    }
    /* what the canvas reads of a half-size target for the pixels 1 | 3 of a cell is the texel made for that very pixel */
    for (int p = 0; p < 1920; p++) if (p % 4 == 1 || p % 4 == 3) { const int tx = (int)floorf(((float)p + .5f) * (960.f * (1.f / 1920.f))); OK(2 * tx + 1 == p); }
    /* a still picture is exactly still; the largest value stays finite */
    iw = 1920; ih = 1080; for (int i = 0; i < iw * ih; i++) img[i] = 0; unpack(0); { float v[2]; got(480, 270, v); OK(v[0] == 0.f && v[1] == 0.f); }
    for (int i = 0; i < iw * ih; i++) img[i] = ~0u; unpack(0); { float v[2]; got(480, 270, v); OK(v[0] == -1.f && v[1] == -1.f); }
    /* normals and roughness: hundreds of pixels everywhere, whatever the layout */
    for (int y = 0; y < ih; y++) for (int x = 0; x < iw; x++) { const float a = (float)x * .013f, b = (float)y * .017f; img[y * iw + x] = u10(.5f + .5f * sinf(a) * cosf(b)) | u10(.5f + .5f * sinf(b)) << 10 | u10(.5f + .5f * cosf(a) * cosf(b)) << 20 | (uint32_t)(x >> 6 & 3) << 30; }
    for (int xy = 0; xy < 2; xy++) { unpack(xy); double e = 0; for (int i = 0; i < 960 * 540; i++) { float v[2]; got(i % 960, i / 960, v); e += fabsf(960.f * v[0]) + fabsf(540.f * v[1]); } e /= 960. * 540.; printf("C normals read as motion, %s: %.0f px on average\n", xy ? "x, y" : "y, z", e); OK(e > 150.); }
    printf("%s\n", bad ? "FAIL" : "ok");
    return bad != 0;
}
"""
C_BROKEN = [
    ("no signs", "%ox = or i32 %kx, %gxs", "%ox = or i32 %kx, 0"),
    ("the signs are swapped", "%b0 = and i32 %ai, 1", "%b0 = and i32 %ai, 2"),
    ("the root is not undone", "%ax = fmul float %qx, %qx", "%ax = fmul float %qx, 1.0"),
    ("the first pixel of the two", "%xc = fadd float %xf, 1.5", "%xc = fadd float %xf, 0.5"),
]

# ---- D: the canvas of test_gvtrust with and without the feature, as test_scene_rect has it
D_PRE = r"""
#define CV_SQV 1
static const uint32_t sqv8_code[128];
#define SQV8_RSRC1 0x33333331u
#define SQV8_RSRC2 0x33333332u
static uint8_t sqv_block[0x210000 + 65536];
static int t_pack;
#define sceKernelAvailableFlexibleMemorySize t_no_flex
static int t_no_flex(size_t *n) { *n = 0; return 0; }
static void *alloc_flex_gpu(size_t a, size_t b) { (void)a; (void)b; return 0; }
static void *alloc_gv_dm_only(size_t a, size_t b, int c) { (void)a; (void)b; (void)c; return 0; }
static int gv_mvfg_packed(void) { return t_pack; }
static int gv_packed_wanted(void) { return 0; }
static void gv_packed_ready(int r) { (void)r; }
"""
D_MAIN = r"""
static uint64_t hv; static uint32_t hn, sq_n, sq_first, disp_n;
static void see(const uint32_t *p, uint32_t n)
{
    const uint32_t *t = (const uint32_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES);
    for (uint32_t i = 0; i < n; i++) hv = (hv ^ p[i]) * 0x100000001B3ull;
    for (uint32_t i = 0; i < 0xE80u / 4u; i++) hv = (hv ^ t[i]) * 0x100000001B3ull;
    hn++; sq_n = disp_n = sq_first = 0;
    for (uint32_t i = 0; i < n; ) {
        const uint32_t c = ((p[i] >> 16) & 0x3FFFu) + 2u, op = (p[i] >> 8) & 255u;
        if (op == 0x76u && p[i + 1] == 0x212u && p[i + 2] == SQV8_RSRC1) { sq_n++; sq_first = !disp_n; }
        disp_n += op == 0x15u; i += c;
    }
}
static uint64_t play(void)
{
    hv = 0xcbf29ce484222325ull; hn = 0; seq = 1000u; cv_zpar = 0u;
    fs_reset(); reset_gvtrust("02.19", 1); arm_z_direct(); scan_cusa13323(1); io_tick();
    for (int i = 0; i < 20; i++) run_frame_ex(0, 0, 0.f);
    for (int i = 0; i < 45; i++) run_frame_ex(1, 1, 0.f);
    ASSERT(gv_mvfg_trusted(V.gen) == 1);
    for (int i = 0; i < 6; i++) run_frame_ex(i % 3 ? 1 : -1, 1, 0.f);
    return hv;
}
int main(void)
{
    tail[0] = PKT3(0x10, 63, 0);
    uint8_t *mem = (uint8_t *)(((uintptr_t)sqv_block + 65535u) & ~(uintptr_t)65535u);
    (void)play();
    cv_sqv_mem = 0; const uint64_t a = play(); const uint32_t da = disp_n;
    cv_sqv_mem = mem; const uint64_t b = play();
    printf("D %u frames: list and tables without a packed velocity %s\n", hn, a == b ? "word for word the same" : "DIFFER");
    ASSERT(a == b && !sq_n);
    t_pack = 1; (void)play();
    printf("D with one: %u pass of ours, %u dispatches in place of %u\n", sq_n, disp_n, da);
    ASSERT(sq_n == 1 && sq_first && disp_n == da + 1u);
    const uint32_t *t = (const uint32_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES), *v = t + (CV_GTABLE + 32u) / 4u, *st = (const uint32_t *)(mem + (cv_pending_slot & 7u) * 0x100u);
    const uint64_t va = (uint64_t)(uintptr_t)mem + CV_SQV_V;
    ASSERT((v[2] & 0xFFFFFFFu) == (959u | 539u << 14) && ((v[1] >> 20) & 63u) == 5u && ((v[1] >> 26) & 15u) == 7u && v[0] == (uint32_t)(va >> 8));
    ASSERT((st[2] & 0xFFFFFFFu) == (1919u | 1079u << 14) && *(const float *)&st[12] == 1.f && st[14] == 1919u && st[15] == 1079u && st[8] == (uint32_t)va && st[10] == 960u * 540u * 4u);
    ASSERT(((const float *)(t + CV_PTABLE / 4u))[2] == .5f || !t[CV_PTABLE / 4u]);
    { volatile uint64_t *q = (volatile uint64_t *)(mem + 0x2C0u); q[0] = 1000u; q[1] = 9000u; ASSERT(canvas_sqv_time(2) == 8000u && !canvas_sqv_time(2) && !canvas_sqv_time(3)); }
    /* the memory is not there: no vectors in that frame, and no T# of the packed target for the canvas */
    cv_sqv_mem = 0; run_frame_ex(1, 1, 0.f); ASSERT(!sq_n && !cv_mv_pend);
    printf("ok\n");
    return 0;
}
"""


def part_d() -> bool:
    spec = importlib.util.spec_from_file_location("test_gvtrust", HERE / "test_gvtrust.py")
    g = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(g)
    g.OUT = OUT / "canvas"
    run = g.TEST_BODY[:g.TEST_BODY.index("int main(void)")].replace("    ASSERT(n > 0u);\n", "    ASSERT(n > 0u);\n    see(dcb, n);\n", 1)
    assert "see(dcb, n);" in run
    head, tail = D_MAIN.split("static uint64_t play(void)", 1)
    inc = '#include "canvas_live.h"'
    if inc in g.DRIVER_PRE:
        g.DRIVER_PRE = g.DRIVER_PRE.replace(inc, D_PRE + inc)
    else:
        g.KV.HARNESS = g.KV.HARNESS.replace(inc, D_PRE + inc)
    g.TEST_BODY = head + run + "static uint64_t play(void)" + tail
    try:
        g.main()
    except SystemExit as e:
        print("FAIL D:", e)
        return False
    return True


def build_a(name: str, body: str = A, edit=None) -> pathlib.Path:
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    t = (SRC / "pm4scan.c").read_text(encoding="utf-8", errors="replace")
    if edit:
        assert t.count(edit[1]) == 1, (edit[0], t.count(edit[1]))
        t = t.replace(edit[1], edit[2])
    (d / "pm4scan.c").write_text(t, encoding="utf-8")
    (d / "t.c").write_text("#include <stdarg.h>\n" + body, encoding="utf-8")
    exe = d / "t.exe"
    subprocess.run(host_cc.cmd("-O1", "-w", "-I", str(d), "-I", str(SRC), str(d / "t.c"), "-o", str(exe)), check=True)
    return exe


def build_c(name: str, edit=None) -> pathlib.Path:
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    t = (SH / "sqv8.ll").read_text(encoding="utf-8")
    if edit:
        assert t.count(edit[1]) == 1, edit
        t = t.replace(edit[1], edit[2])
    (d / "sqv8.ll").write_text(sr.host_ll("sqv8", t).replace("{ nounwind }", '{ nounwind "target-features"="+f16c,+avx" }'), encoding="utf-8")
    sw = re.search(r"if \(g_mvw_sq\) (t\[3\] = [^;]*;)", (SRC / "gv.c").read_text(encoding="utf-8"))[1]
    (d / "t.c").write_text(C.replace("@SWIZZLE@", sw), encoding="utf-8")
    exe = d / "t.exe"
    subprocess.run(host_cc.cmd("-O2", "-mf16c", "-Wno-psabi", "-Wno-override-module", "-w", str(d / "t.c"), str(d / "sqv8.ll"), "-o", str(exe)), check=True)
    return exe


REC = r"""
static uint64_t pg[24576]; static uint8_t *data; static uint32_t npg;
@MAP@
static int has(uint64_t p) { uint32_t a = 0, b = npg; while (a < b) { const uint32_t c = (a + b) / 2u; if (pg[c] < p) a = c + 1u; else b = c; } return a < npg && pg[a] == p; }
static int rrd(const void *p, size_t n, void *u) { (void)u; if (!n) return 1; for (uint64_t q = (uint64_t)(uintptr_t)p >> 14; q <= ((uint64_t)(uintptr_t)p + n - 1u) >> 14; q++) if (!has(q)) return 0; return 1; }
int main(int argc, char **argv)     /* lists (address, dwords), then the pages where they lay */
{
    static uint8_t b[16384]; uint64_t hd[2], l[64][2]; static pm4_frame_t f;
    FILE *h = fopen(argv[1], "rb");
    if (!h || fread(hd, 8, 2, h) != 2 || hd[0] > 64u || hd[1] > 24576u || fread(l, 16, hd[0], h) != hd[0]) return 1;
    npg = (uint32_t)hd[1]; if (fread(pg, 8, npg, h) != npg) return 1;
    for (uint32_t i = 0; i < npg; i++) if ((!i || pg[i - 1] >> 2 != pg[i] >> 2) && !map_at(pg[i] >> 2 << 16, 65536)) { printf("no room at %llx\n", (unsigned long long)pg[i] << 14); return 2; }
    for (uint32_t i = 0; i < npg; i++) { if (fread(b, 1, 16384, h) != 16384) return 1; memcpy((void *)(uintptr_t)(pg[i] << 14), b, 16384); }
    f.mode = PM4_SIZES; f.uv_on = 1; f.pic_w = 1920; f.pic_h = 1080; f.readable = rrd; f.max_dwords = 8u << 20;
    f.ctx[CTX_CB_COLOR_CONTROL] = 0xCC0010u;   /* the lists were found in memory, not in their order: the one that switches colour on may come behind */
    pm4_frame_begin(&f); pm4_call_begin(&f);
    for (uint64_t i = 0; i < hd[0]; i++) { pm4_walk_entry(&f, (const uint32_t *)(uintptr_t)l[i][0], (uint32_t)l[i][1], (int32_t)i); f.abort = 0; }
    printf("%u draws\n", f.draws);
    for (uint32_t i = 0; i < f.nuv; i++) if (f.uv[i].sq) printf("PS %llx\n", (unsigned long long)f.uv[i].pc);
    for (uint32_t i = 0; i < f.nuv; i++) {
        const pm4_uv_t *u = &f.uv[i]; if (!u->sq) continue;
        pm4_find_t k; memset(&k, 0, sizeof(k)); k.fmt = 9; k.pitch = u->cb_pitch; k.slice = u->cb_slice; k.tile1 = u->d.tile + 1u; k.pc = u->pc; k.readable = rrd;
        int got = 0; for (uint64_t q = 0; q < hd[0] && !got; q++) { k.have = 0; got = pm4_find_cb(&k, (const uint32_t *)(uintptr_t)l[q][0], (uint32_t)l[q][1]); }
        printf("VEL %llx %s %u %u %u %u %u %u %s %llx\n", (unsigned long long)u->base, u->sq == PM4_SQ_XY ? "xy" : "yz", u->w, u->h, u->d.pitch, u->d.alloc_h, u->d.tile, u->draws, u->by_draw ? "over" : "whole", (unsigned long long)(got ? k.base : 0));
        /* every place of the recorded command memory where colour 0 is set to a target of this key: from there on the search finds the velocity or nothing */
        uint32_t own = 0, hit = 0, other = 0, wrong = 0, bare = 0;
        for (uint32_t i = 0; i < npg; i++) for (const uint32_t *p = (const uint32_t *)(uintptr_t)(pg[i] << 14), *e = p + 4096 - 16; p < e; p++) {
            if (p[0] != 0xC00E6900u || (p[1] & 0xFFFFu) != 0x318u || (p[6] >> 2 & 31u) != 9u || (p[6] >> 8 & 7u) || ((p[3] ^ u->cb_pitch) & 0x7FFu) || ((p[4] ^ u->cb_slice) & 0x3FFFFFu) || (p[7] & 31u) != u->d.tile) continue;
            uint32_t j = i; while (j + 1u < npg && pg[j + 1u] == pg[j] + 1u && j - i < 3u) j++;
            const uint64_t b = (uint64_t)p[2] << 8; const uint32_t n = (uint32_t)((const uint32_t *)(uintptr_t)((pg[j] + 1u) << 14) - p);
            k.have = 0; k.dw = 0; const int g = pm4_find_cb(&k, p, n); wrong += g && k.base != u->base;
            if (b == u->base) { own++; hit += g && k.dw < 400u; } else other++;
            k.pc = 0; k.have = 0; bare += pm4_find_cb(&k, p, n) && k.base != u->base; k.pc = u->pc;
        }
        printf("MEM %u %u %u %u %u\n", own, hit, other, wrong, bare);
    }
    return 0;
}
"""


def detile(np, raw, w, h, pitch, tile):
    """a 32-bit surface of the base PS4 (8 pipes, 16 banks), thin 2D tiles; 10: the display's order inside a tile"""
    y, x = np.mgrid[0:h, 0:w].astype(np.int64)
    bit = lambda v, k: v >> k & 1  # noqa: E731
    seq = [(x, 0), (x, 1), (y, 0), (x, 2), (y, 1), (y, 2)] if tile == 10 else [(x, 0), (y, 0), (x, 1), (y, 1), (x, 2), (y, 2)]
    e = sum(bit(v, k) << i for i, (v, k) in enumerate(seq)) * 4
    pipe = bit(x, 3) ^ bit(y, 3) ^ bit(x, 4) | (bit(x, 4) ^ bit(y, 4)) << 1 | (bit(x, 5) ^ bit(y, 5)) << 2
    tx, ty = x >> 6, y >> 3
    bank = (bit(ty, 3) ^ bit(tx, 0)) | (bit(ty, 2) ^ bit(ty, 3) ^ bit(tx, 1)) << 1 | (bit(ty, 1) ^ bit(tx, 2)) << 2 | (bit(ty, 0) ^ bit(tx, 3)) << 3
    o = ((y // 64) * (pitch // 128) + x // 128) * 256 + e   # a macro tile of 128x64 pixels
    o = (o & 255) | pipe << 8 | bank << 11 | (o >> 8) << 15
    return raw[o >> 2]


def shown_order(np, z, bufs):
    """the display buffers in the order of the frames: every frame ends with a fence whose value counts them, behind the pass that draws the buffer"""
    import collections
    o = np.argsort(z["pages"])
    pages, data = z["pages"][o], z["data"].reshape(-1, 16384)[o]
    fence, drawn = [], []
    for run in np.split(np.arange(len(pages)), np.nonzero(np.diff(pages) != 1)[0] + 1):
        w, a = data[run].reshape(-1).view("<u4"), int(pages[run[0]]) << 14
        for k in np.nonzero((w[:-8] == 0xC0044700) & ((w[1:-7] & 0xFFFF) == 0x504) & (w[3:-5] >> 29 == 1) & (w[5:-3] == 0))[0]:
            fence.append((a + 4 * int(k), int(w[k + 2]) | (int(w[k + 3]) & 0xFFFF) << 32, int(w[k + 4])))
        for k in np.nonzero((w[:-16] == 0xC00E6900) & ((w[1:-15] & 0xFFFF) == 0x318))[0]:
            if int(w[k + 2]) << 8 in bufs:
                drawn.append((a + 4 * int(k), int(w[k + 2]) << 8))
    seen = collections.defaultdict(set)
    for _, a, v in fence:
        seen[a].add(v)
    if not seen or len(bufs) != 3:
        return []
    label = max(seen, key=lambda a: len(seen[a]))
    votes = collections.defaultdict(collections.Counter)
    for at, a, v in fence:
        before = [b for p, b in drawn if 0 < at - p < 0x3000]
        if a == label and before:
            votes[before[-1]][v % 3] += 1
    first = {b: c.most_common(1)[0] for b, c in votes.items()}
    if sorted(n for n, _ in first.values()) != [0, 1, 2] or any(c * 2 <= sum(votes[b].values()) for b, (_, c) in first.items()):
        return []
    return sorted(first, key=lambda b: first[b][0])


def recorded(shader: pathlib.Path) -> bool:
    where = os.environ.get("VCFG_ATLAS_DUMP", "")
    try:
        import numpy as np
    except ImportError:
        np = None
    files = [f for d in where.split(os.pathsep) if d for f in sorted(pathlib.Path(d).glob("*.npz"))]
    if not files or np is None:
        print("SKIPPED: the recorded frames, needs numpy and their folder in VCFG_ATLAS_DUMP")
        return True
    import test_velfloat as vt
    mp = vt.REC[vt.REC.index("#ifdef _WIN32"):vt.REC.index("#endif") + 6]
    exe, ok = build_a("rec", tv.C[:tv.C.index("static pm4_find_t key(void)")] + REC.replace("@MAP@", mp)), True
    shader_page = {}   # by folder: the page of the shader, for a record made behind it in the same run that left it out
    for fn in files:
        z = np.load(fn)
        r = json.loads(str(z["meta"]))["result"] if "meta" in z.files else {}
        if not r.get("subs"):
            continue
        extra = fn.with_suffix(".all.json")
        more = json.loads(extra.read_text(encoding="utf-8")) if extra.exists() else {}
        o = np.argsort(z["pages"])
        o = o[(z["pages"][o] < 1 << 29) & (z["pages"][o] >= 1 << 10)]
        pages, data = z["pages"][o], z["data"].reshape(-1, 16384)
        lists = [s for s in r["subs"] if s[1]]
        lent = shader_page.get(fn.parent)
        if lent and lent[0] not in set(pages.tolist()):
            k = int(np.searchsorted(pages, lent[0]))
            pages, data, o = np.insert(pages, k, lent[0]), np.concatenate([data, lent[1][None]]), np.insert(o, k, len(data))
        else:
            lent = None
        f = OUT / f"{fn.stem}.bin"
        with open(f, "wb") as h:
            np.array([len(lists), len(o)], "<u8").tofile(h)
            np.array(lists, "<u8").tofile(h)
            pages.astype("<u8").tofile(h)
            data[o].tofile(h)
        p = subprocess.run([str(exe), str(f)], capture_output=True, text=True, timeout=120)
        f.unlink()
        vel = re.findall(r"^VEL (\w+) (\w+) (\d+) (\d+) (\d+) (\d+) (\d+) (\d+) (\w+) (\w+)$", p.stdout, flags=re.M)
        print(f"E {fn.parent.name} {fn.stem}: {p.stdout.splitlines()[0] if p.stdout else 'not read'}, {len(vel)} of the kind {vel}")
        mm = re.search(r"^MEM (\d+) (\d+) (\d+) (\d+) (\d+)$", p.stdout, flags=re.M)
        if mm:
            own, hit, other, wrong, bare = map(int, mm.groups())
            print(f"  its command memory: {own} settings of colour 0 to it, the search finds it from {hit}; {other} to another target of the same key, taken {wrong} times (without the shader {bare})")
            ok &= hit * 10 >= own * 8 and not wrong and bare == other
        for q in re.findall(r"^PS (\w+)$", p.stdout, flags=re.M):
            if lent:
                print("  the page of the pixel shader is that of the record before")
            n = int(q, 16) >> 14
            shader_page[fn.parent] = n, data[o[int(np.searchsorted(pages, n))]].copy()
        if p.returncode:
            ok = False
            continue
        cand = [c for c in more.get("cand", []) if c["t"][1:3] == [9, 0] and "over" in c]
        if not vel and fn.parent.name == "CUSA09171" and cand:
            c = cand[0]
            print("  the page of the pixel shader is not in the record: the debugger's word for the target")
            vel = [tuple(str(q) for q in (f"{c['t'][0]:x}", "yz", c["t"][3], c["t"][4], c["t"][5], c["rows"], c["t"][6], 1, "whole", f"{c['t'][0]:x}"))]
        if not vel:
            continue
        base, how, w, h, pitch, rows, tile, _, _, found = vel[0]
        ok &= len(vel) == 1 and found == base
        w, h, pitch, rows, tile = map(int, (w, h, pitch, rows, tile))
        at = {int(p): i for i, p in zip(o, pages)}

        def surface(a, w, h, pitch, rows, tile):
            n = pitch * ((rows + 127) // 128 * 128) * 4
            ps = [at.get(q) for q in range(a >> 14, (a + n + 16383) >> 14)]
            blank = np.zeros(16384, np.uint8)
            raw = np.concatenate([data[i] if i is not None else blank for i in ps])[a & 16383:]
            return detile(np, raw[:len(raw) // 4 * 4].view("<u4"), w, h, pitch, tile), sum(i is not None for i in ps) / len(ps)
        img, there = surface(int(base, 16), w, h, pitch, rows, tile)
        if there < .95:
            print(f"  the pages of the target are not in the record ({there:.2f})")
            continue
        b = OUT / "img.bin"
        img.astype("<u4").tofile(b)
        subprocess.run([str(shader), str(b), str(w), str(h), str(int(how == "xy"))], check=True)
        v = np.fromfile(b, "<f2").reshape(540, 960, 2).astype(np.float32)
        ty, tx = np.minimum(((np.arange(540) * 2 + 1.5) * h / 1080).astype(int), h - 1), np.minimum(((np.arange(960) * 2 + 1.5) * w / 1920).astype(int), w - 1)
        q = img[np.ix_(ty, tx)]
        ch = [(q >> 10 * k & 1023) / 1023. for k in range(3)]
        rx, ry = (ch[0], ch[1]) if how == "xy" else (ch[1], ch[2])
        ref = np.stack([rx ** 2 * np.where(q >> 30 & 1, -1, 1) * 960, ry ** 2 * np.where(q >> 31 & 1, 1, -1) * 540], -1)
        d = v * np.float32([960, -540])
        e = float(np.abs(d - ref).max())
        print(f"  {how}, unpacked against the formula: off by at most {e:.3f} px; motion median {np.median(np.hypot(*np.moveaxis(d, -1, 0))):.2f} px, 99 % {np.percentile(np.hypot(*np.moveaxis(d, -1, 0)), 99):.2f} px")
        ok &= e < .5
        pics = {t[0]: t for pair in more.get("pics") or r.get("pics") or [] for t in pair if t[1:5] == [9, 0, 1920, 1080] and t[6] == 10}
        grey = {a: np.log2(np.maximum((surface(a, 1920, 1080, t[5], 1088, 10)[0] >> 10 & 1023) / 1023., 2. ** -10)).astype(np.float32) for a, t in pics.items()}
        order = shown_order(np, z, sorted(grey))
        if len(order) != 3 or np.median(np.hypot(*np.moveaxis(d, -1, 0))) < 1:
            print("  the display buffers: " + ("hardly any motion" if len(order) == 3 else "which one comes after which is not in the record"))
            continue
        # The fence at the end of a frame says which buffer follows which. Three buffers hold three frames in a row: two of the steps go one frame on, the third leads
        # from the newest one back to the oldest, twice as far the other way
        y, x = np.mgrid[0:540, 0:960] * 2 + 1
        steps = []
        for k in range(3):
            old, new = order[k], order[(k + 1) % 3]
            err = {}
            for by in (-2, -1, 0, 1, 2):
                px, py = x + np.rint(by * d[..., 0]).astype(int), y + np.rint(by * d[..., 1]).astype(int)
                m = (px >= 0) & (px < 1920) & (py >= 0) & (py < 1080)
                err[by] = float(np.abs(grey[new][y, x] - grey[old][py.clip(0, 1079), px.clip(0, 1919)])[m].mean())
            steps.append(1 if min(err[1], err[2]) < min(err[-1], err[-2]) else -1)
            print(f"  {old:x}, a frame later {new:x}: " + ", ".join(f"{by:+d} x v {e:.3f}" for by, e in err.items()))
        ok &= sorted(steps) == [-1, 1, 1]
    return ok


def main() -> int:
    ok = True
    for what, make, broken in (("A", build_a, A_BROKEN), ("C", build_c, C_BROKEN)):
        exe = make(f"real{what}")
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=120)
        print(what, r.stdout[-2500:], end="")
        ok &= r.returncode == 0
        for i, e in enumerate(broken):
            exe = build_a(f"brokenA{i}", edit=e) if what == "A" else build_c(f"brokenC{i}", e)
            try:
                rc = subprocess.run([str(exe)], capture_output=True, timeout=60).returncode
            except subprocess.TimeoutExpired:
                rc = 1
            if rc == 0:
                print(f"FAIL: broken copy '{e[0]}' passes")
                ok = False
    import test_scene_size as sz
    row = sz.MAIN[sz.MAIN.index("static row_t Row("):sz.MAIN.index("// a scene of w x h in pitch")]
    keep = sz.MAIN[sz.MAIN.index("#define GMAIN "):sz.MAIN.index("// the size changes in the running game")]
    body = sz.c_frames(json.loads(sz.FRAMES.read_text(encoding="utf-8"))[:1]) + sz.FEED + row + keep + B
    print("B", sz.driver(ROOT, "velsqrt", body).strip()[-300:])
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
            with contextlib.redirect_stdout(io.StringIO()):
                sz.driver(tree, f"velsqrt_broken{i}", body)
            print(f"FAIL: broken copy '{what}' passes")
            ok = False
        except (SystemExit, AssertionError, subprocess.CalledProcessError):
            pass
        shutil.rmtree(tree, ignore_errors=True)
    ok &= part_d()
    ok &= recorded(OUT / "realC" / "t.exe")
    print("test_velsqrt:", f"OK, {len(A_BROKEN) + len(GV_BROKEN) + len(C_BROKEN)} broken copies fail" if ok else "FAIL")
    return not ok


if __name__ == "__main__":
    sys.exit(main())
