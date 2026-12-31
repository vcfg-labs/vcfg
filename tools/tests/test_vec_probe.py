#!/usr/bin/env python3
"""gvprobe.h, vecp8 and pm4_names_t: the candidates for the vectors measured together (flag file vec_probe).

A. pm4_names_t on small lists: named by a draw into it, with its format, number type, pitch and rows; not by a write of the slot without a draw, not with the mask
   off; overwritten behind it by a colour or a depth target or a DMA, whole again when it is drawn again; by slot and shape; lists in buffers, out of time, gone.
B. vecp8 on the host against a reference in C that maps the cells as gmv.py gmv_resolve does: sizes and formats, a target that is not in the mask is not touched,
   own flow that is no number stays inside.
C. The real gv.c (gv_wide, gvfit) and canvas_live.h, as test_search_half.py; the readings of vecp8 are made up from the candidates' content.
   1. the three wrong ones in front of the right one of CUSA10213, its decode and the figures of its fit: how long until the right one is in the check, and
      until it is trusted, without the probe, with it, and only measured (then every step is that of the search without it).
   2. a target that is not in the lists of a frame, or not readable, or another list than the one that was asked: no descriptor, no flush, no value.
   3. a pan to the side alone and a camera that stands: no word for anyone, and the order is that of today.
   4. what it says of a UNORM target with its 0.5, UINT, four channels, half the size, one written for moving objects alone, a constant one, 2_10_10_10.
   5. a wrong one whose values pass for a velocity goes in front once, fails, and the search goes on. One that has a word for it in the check is left there.
   6. off when a target is trusted, back with a new search; the lists of the canvas are those of a build without it while the flag is off.
D. velfind.h with the whole gv.c: the addresses come from the lists of the very frame, by address and by name, every third one, none when a list is lost.
Broken copies fail."""
import importlib.util
import pathlib
import re
import subprocess
import sys

import host_cc
import test_scene_rect as sr
import test_velfind as tv
import test_velfloat as tf

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC, SH = ROOT / "classic" / "source", ROOT / "classic" / "shaders"
OUT = ROOT / "build" / "tests" / "vec_probe"

A = tv.C[:tv.C.index("static pm4_find_t key(void)")] + r"""
#define N0 0x1524c80000ull
static pm4_names_t K;
static void one(uint64_t base, uint32_t slot, uint32_t fmt, uint32_t num)
{
    memset(&K, 0, sizeof(K)); K.n = 8; K.readable = rd; K.clock = clk;
    K.key[2].base = base; K.key[2].slot = slot; K.key[2].fmt = fmt; K.key[2].num = num; K.key[2].pitch = PITCH; K.key[2].rows = ROWS;
}
static int go(void) { pm4_names_begin(&K); pm4_names_list(&K, m, at); return K.st[2]; }
#define ALL() do { ctx(0x08E, ~0u); ctx(0x08F, ~0u); ctx(0x202, 0xCC0010u); } while (0)
int main(void)
{
    uint64_t want = N0;
    one(N0, 0, 5, 7);
    at = 0; ALL(); nop(9); cb(3, N0, 5, 7); OK(go() == 0); draw(); OK(go() == 1 && K.at[2] == N0 && K.dw == at && !K.gone);
    cb(3, 0x1600000000ull, 5, 7); draw(); OK(go() == 1);
    at = 0; cb(3, N0, 5, 7); draw(); OK(go() == 1);                                   /* no mask has been set in this frame: everything is written */
    /* another kind of target at that address */
    at = 0; cb(3, N0, 5, 0); draw(); OK(go() == 0); at = 0; cb(3, N0, 10, 7); draw(); OK(go() == 0);
    at = 0; cb(3, N0 + 0x100, 5, 7); draw(); OK(go() == 0);
    one(N0, 0, 5, 7); K.key[2].pitch = 1920; at = 0; cb(3, N0, 5, 7); draw(); OK(go() == 0);
    one(N0, 0, 5, 7); K.key[2].rows = ROWS + 8; OK(go() == 0); K.key[2].rows = ROWS - 8; OK(go() == 1);
    /* bound, but the draw does not write it */
    one(N0, 0, 5, 7);
    at = 0; ALL(); ctx(0x08E, 0x0FFFu); cb(3, N0, 5, 7); draw(); OK(go() == 0); ctx(0x08E, 0xF000u); draw(); OK(go() == 1);
    at = 0; ALL(); ctx(0x08F, 0x0FFFu); cb(3, N0, 5, 7); draw(); OK(go() == 0);
    at = 0; ALL(); ctx(0x202, 0); cb(3, N0, 5, 7); draw(); OK(go() == 0);
    /* overwritten, and drawn again */
    at = 0; ALL(); cb(0, N0, 5, 7); draw(); const uint32_t keep = at;
    cb(0, N0 + 0x100000, 10, 0); OK(go() == 1); draw(); OK(go() == 2); cb(0, N0, 5, 7); draw(); OK(go() == 1);
    at = keep; cb(0, N0 - 0x100000, 10, 0); draw(); OK(go() == 2);
    at = keep; cb(0, N0 - (uint64_t)PITCH * ROWS * 4u, 10, 0); draw(); OK(go() == 1);
    at = keep; cb(0, N0 + (uint64_t)PITCH * ROWS * 4u, 10, 0); draw(); OK(go() == 1);
    at = keep; zb(N0 + 0x200000, 1); draw(); OK(go() == 2); at = keep; zb(N0 + 0x200000, 0); draw(); OK(go() == 1);
    at = keep; ctx(0x014, (uint32_t)((N0 + 0x200000) >> 8)); ctx(0x010, 3u); ctx(0x200, 0); draw(); OK(go() == 1);   /* a depth target that is not written */
    { uint64_t d = N0 + 0x200000; at = keep; m[at++] = P3(0x50, 5); m[at++] = 2u << 29; m[at++] = 0; m[at++] = 0; m[at++] = (uint32_t)d; m[at++] = (uint32_t)(d >> 32); m[at++] = 0x40000; OK(go() == 2);
      draw(); OK(go() == 1); }
    /* what lies there first and is no velocity yet does not count against it */
    at = 0; ALL(); cb(0, N0 + 0x100000, 10, 0); draw(); cb(0, N0, 5, 7); draw(); OK(go() == 1);
    /* by slot and shape: the first one, and only that */
    one(0, 3, 5, 4); want = UV0;
    at = 0; ALL(); cb(2, UV0 + 0x4000000u, 5, 4); draw(); OK(go() == 0); cb(3, UV0, 5, 4); draw(); OK(go() == 1 && K.at[2] == want); cb(3, UV0 + 0x2000000u, 5, 4); draw(); OK(go() == 1 && K.at[2] == want);
    cb(3, UV0 + 0x100000, 5, 4); draw(); OK(go() == 2 && K.at[2] == want);
    /* the registers one by one; two lists of one frame; a frame begins anew */
    one(N0, 0, 5, 7);
    at = 0; ctx(0x345, N0 >> 8); ctx(0x349, info(5, 7)); ctx(0x347, PITCH * ROWS / 64u - 1u); draw(); OK(go() == 0); ctx(0x346, PITCH / 8u - 1u); draw(); OK(go() == 1);
    { const uint32_t n = at; at = 0; cb(1, N0, 5, 7); const uint32_t s = at; draw(); pm4_names_begin(&K); pm4_names_list(&K, m, s); OK(K.st[2] == 0); pm4_names_list(&K, m + s, at - s); OK(K.st[2] == 1); pm4_names_begin(&K); pm4_names_list(&K, m + s, at - s); OK(K.st[2] == 0); (void)n; }
    /* in a chained and a nested buffer; one that is gone, one that ends inside a packet, a chain to itself */
    at = 5000; cb(3, N0, 5, 7); draw(); { const uint32_t n = at - 5000;
      at = 0; nop(8); ib(m + 5000, n, 1); OK(go() == 1 && !K.gone); at = 0; ib(m + 5000, n, 0); nop(2); OK(go() == 1 && !K.gone); }
    at = 0; cb(3, N0, 5, 7); draw(); { const uint32_t n = at; ib((const uint32_t *)0x200000, 13, 0); OK(go() == 1 && K.gone == 1); at = n; nop(5); at--; OK(go() == 1 && K.gone == 1); }
    at = 0; nop(8); ib(m, 13, 1); go(); OK(K.late);
    pm4_names_begin(&K); pm4_names_list(&K, (const uint32_t *)0x200000, 9); OK(K.gone == 1); pm4_names_list(&K, 0, 9); OK(K.gone == 2);
    at = 0; for (int i = 0; i < 5000; i++) nop(4); K.until = now_us + 5u; step = 1; go(); OK(K.late && K.dw < 5000u * 5u); step = 0; K.until = 0;
    /* begun inside the frame: a slot that may be written and is not known makes a draw one into anything */
    #define PART() do { pm4_names_begin(&K); K.part = 1u; pm4_names_list(&K, m, at); } while (0)
    #define KNOWN() do { ctx(0x08E, 0xFu); ctx(0x08F, 0xFu); ctx(0x202, 0xCC0010u); ctx(0x200, 0); } while (0)
    one(N0, 0, 5, 7); K.until = 0;
    at = 0; KNOWN(); cb(0, N0, 5, 7); draw(); PART(); OK(K.st[2] == 1 && K.first[2] == at && K.top == at);
    at = 0; cb(0, N0, 5, 7); draw(); PART(); OK(K.st[2] == 0); KNOWN(); draw(); PART(); OK(K.st[2] == 1);          /* no mask since the beginning: slots 1 .. 7 may be written */
    at = 0; KNOWN(); ctx(0x08E, 0xF0Fu); ctx(0x08F, 0xF0Fu); cb(0, N0, 5, 7); draw(); PART(); OK(K.st[2] == 0); cb(2, 0x1700000000ull, 10, 0); draw(); PART(); OK(K.st[2] == 1);
    at = 0; KNOWN(); cb(0, N0, 5, 7); draw(); ctx(0x08E, 0xF0u); ctx(0x08F, 0xF0u); draw(); PART(); OK(K.st[2] == 2); go(); OK(K.st[2] == 1);   /* behind it: whole no more. In a whole walk the slot was never set */
    at = 0; KNOWN(); ctx(0x200, 6u); cb(0, N0, 5, 7); draw(); PART(); OK(K.st[2] == 0); zb(0x1700000000ull, 1); draw(); PART(); OK(K.st[2] == 1);
    at = 0; KNOWN(); ctx(0x200, 6u); ctx(0x010, 0); cb(0, N0, 5, 7); draw(); PART(); OK(K.st[2] == 1);
    /* the buffers of a chain */
    { const uint32_t *q; uint32_t n, len[3], f; static const uint32_t to[3] = { 0, 6000, 9000 };
      for (int i = 2; i >= 0; i--) { at = to[i]; nop(20 + 10 * i); if (i < 2) ib(m + to[i + 1], len[i + 1], 1); len[i] = at - to[i]; }
      f = pm4_chain_hop(rd, 0, m, len[0], ~0u, &q, &n); OK(f == len[0] + len[1] && n == len[2] && q == m + to[2]);
      f = pm4_chain_hop(rd, 0, m, len[0], 0, &q, &n); OK(!f && n == len[0] && q == m); f = pm4_chain_hop(rd, 0, m, len[0], len[0] - 1u, &q, &n); OK(!f && q == m);
      f = pm4_chain_hop(rd, 0, m, len[0], len[0], &q, &n); OK(f == len[0] && q == m + to[1]); f = pm4_chain_hop(rd, 0, m, len[0], len[0] + len[1] + 3u, &q, &n); OK(f == len[0] + len[1] && q == m + to[2]);
      f = pm4_chain_hop(rd, 0, (const uint32_t *)0x200000, 9, 0, &q, &n); OK(!f && !n);
      at = 0; nop(8); ib(m, 13, 1); f = pm4_chain_hop(rd, 0, m, at, ~0u, &q, &n); OK(f + n > 1000u); }              /* to itself: it ends */
    printf("A %s\n", bad ? "FAIL" : "ok");
    return bad != 0;
}
"""
A_BROKEN = [
    ("what is not known writes nothing", "if (blind) { for", "if (0) { for"),
    ("a depth target that is not known is none", "uint32_t blind = (k->dc & 6u) == 6u", "uint32_t blind = 0 && (k->dc & 6u) == 6u"),
    ("a buffer too far", "skip - front >= *n && front", "skip - front > *n && front"),
    ("named without a draw", "NAMES_REG(CTX_CB_TARGET_MASK, k->mask)\n", "NAMES_REG(CTX_CB_TARGET_MASK, k->mask)\n            names_draw(k);\n"),
    ("any number type", "n->num != num ||", ""),
    ("any rows", "|| (uint64_t)n->pitch * n->rows > texels", ""),
    ("the mask is not asked", "|| !(mask >> 4u * s & 15u)) continue;", ") continue;"),
    ("nothing overwrites", "k->at[i] < a + size) k->st[i] = 2u;", "k->at[i] < a + size) k->st[i] = 1u;"),
    ("a depth target that is off overwrites", "if ((k->dc & 6u) == 6u && ", "if ("),
    ("the last of the slot", "|| (k->at[i] && k->at[i] != a)) continue;", ") continue;"),
    ("a list that is gone is not said", "k->readable(dcb, (size_t)ndw * 4u, k->user)) { k->gone++; return; }", "k->readable(dcb, (size_t)ndw * 4u, k->user)) return;"),
]

B = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <immintrin.h>
typedef int32_t i4 __attribute__((vector_size(16)));
typedef float f4 __attribute__((vector_size(16)));
typedef int32_t i8 __attribute__((vector_size(32)));
static int tw, th, fmtk, touched; static float st[768]; static uint32_t out[512];
static uint32_t texel(int x, int y, int w) { return (uint32_t)(y * 16384 + x) * 2654435761u + (uint32_t)w * 77777u; }
static float two(int x, int y, int w) { return (float)(x * (w ? -1 : 1)) * .001f + (float)y * .25f; }
/* image_load through the T# gv.c makes: 32 UINT, 32_32 UINT or 32_32 FLOAT */
void h_loadf(f4 *r, int x, int y, const i8 *t)
{
    const uint32_t *w = (const uint32_t *)t, df = w[1] >> 20 & 63u, nf = w[1] >> 26 & 15u; uint32_t o[4] = { 0, 0, 0, 0 };
    if (df != (fmtk == 0 ? 4u : 11u) || nf != (fmtk == 2 ? 7u : 4u)) { printf("format %u %u\n", df, nf); exit(3); }
    if (x < 0 || y < 0 || x >= tw || y >= th || (int)(w[2] & 16383u) + 1 != tw || (int)(w[2] >> 14 & 16383u) + 1 != th) { printf("load outside %d %d of %dx%d\n", x, y, tw, th); exit(3); }
    if (fmtk == 2) { float f[2] = { two(x, y, 0), two(x, y, 1) }; memcpy(o, f, 8); } else { o[0] = texel(x, y, 0); if (fmtk) o[1] = texel(x, y, 1); }
    touched++; memcpy(r, o, 16);
}
void h_loadi(void) {} void h_gather(void) {} void h_sample(void) {} void h_store(void) {}
void h_bstore(int v, const i4 *d, int off) { if ((*d)[0] != 222) { printf("V# out\n"); exit(3); } if (off < 0 || off >= 2048 || off & 3) { printf("store outside\n"); exit(3); } out[off / 4] = (uint32_t)v; }
float h_bload(const i4 *d, int off) { if ((*d)[0] != 111 || off < 1024 || off >= 2048) { printf("load of the stats %d\n", off); exit(3); } return st[off / 4]; }
void vecp8_main(const void *t, int gx, int tid);
static int bad;
#define OK(c) do { if (!(c)) { bad++; if (bad < 9) printf("line %d: %s\n", __LINE__, #c); } } while (0)
int main(void)
{
    static const int size[6][2] = { { 1920, 1080 }, { 960, 540 }, { 1600, 900 }, { 1280, 720 }, { 1742, 980 }, { 3840, 2160 } };
    static uint32_t tab[96] __attribute__((aligned(64)));
    uint32_t rs = 7;
    for (int s = 0; s < 6; s++) for (fmtk = 0; fmtk < 3; fmtk++) {
        tw = size[s][0]; th = size[s][1];
        memset(tab, 0, sizeof(tab)); memset(out, 0xEE, sizeof(out));
        const uint32_t mask = 0xA6u;
        for (int k = 0; k < 8; k++) if (mask >> k & 1u) { tab[8 * k + 1] = fmtk == 0 ? 4u << 20 | 4u << 26 : fmtk == 1 ? 11u << 20 | 4u << 26 : 11u << 20 | 7u << 26; tab[8 * k + 2] = (uint32_t)(tw - 1) | (uint32_t)(th - 1) << 14; }
        tab[64] = 111; tab[68] = 222; tab[72] = mask; tab[76] = fmtk == 2 ? mask : 0u;
        for (int j = 0; j < 64; j++) for (int c = 0; c < 4; c++) { rs = rs * 1664525u + 1013904223u; st[256 + 4 * j + c] = ((float)(rs >> 8) / 16777216.f - .5f) * (j % 9 ? 90.f : 5000.f); }
        st[256 + 4 * 5] = NAN; st[257 + 4 * 6] = INFINITY; st[256 + 4 * 7] = -INFINITY;
        touched = 0;
        for (int gx = 0; gx < 8; gx++) for (int i = 0; i < 64; i++) vecp8_main(tab, gx, i);
        OK(touched == 4 * 64);
        for (int k = 0; k < 8; k++) for (int j = 0; j < 64; j++) {
            const uint32_t v = out[64 * k + j];
            if (!(mask >> k & 1u)) { OK(v == 0xEEEEEEEEu); continue; }
            if (j >= 5 && j <= 7) continue;
            /* gmv.py gmv_resolve: the middle of the cell in display px, from there to the new picture (half of the flow back), then the nearest texel */
            float px = (float)((7 + 59 * (j % 8)) * 4 + 2) - st[256 + 4 * j] * .5f, py = (float)((5 + 33 * (j / 8)) * 4 + 2) - st[257 + 4 * j] * .5f;
            px = px < -64.f ? -64.f : px > 1984.f ? 1984.f : px; py = py < -64.f ? -64.f : py > 1144.f ? 1144.f : py;
            int x = (int)floorf((px + .5f) * ((float)tw * (1.f / 1920.f))), y = (int)floorf((py + .5f) * ((float)th * (1.f / 1080.f)));
            x = x < 0 ? 0 : x > tw - 1 ? tw - 1 : x; y = y < 0 ? 0 : y > th - 1 ? th - 1 : y;
            OK(v == (fmtk == 2 ? (uint32_t)_cvtss_sh(two(x, y, 0), 0) | (uint32_t)_cvtss_sh(two(x, y, 1), 0) << 16 : texel(x, y, 0)));
        }
    }
    printf("B %s\n", bad ? "FAIL" : "vecp8 reads the texels gmv_resolve reads, 6 sizes, 3 kinds");
    return bad != 0;
}
"""
B_BROKEN = [
    ("the whole flow", "%hx = fmul float %ox, 0.5", "%hx = fmul float %ox, 1.0"),
    ("the other way", "%by = fsub float %my, %hy", "%by = fadd float %my, %hy"),
    ("the mask is not asked", "%on = icmp ne i32 %mine, 0", "%on = icmp ne i32 1, 0"),
    ("not clamped", "%tx = select i1 %qx, i32 %ix0, i32 %twm", "%tx = select i1 true, i32 %ix0, i32 %twm"),
    ("one word of two floats", "%two = icmp ne i32 %fb, 0", "%two = icmp ne i32 0, 0"),
]

C_BODY = r"""
#define NORM  0x08c7d58000ull
#define DEEP  0x08ca778000ull
#define HALF  0x08ceb30000ull
#define RIGHT 0x08d6650000ull
#define OTHER 0x08d6ad0000ull
#define THIRD 0x08cd0a0000ull
#define NAMED UV_NAMEF(1u, 7u, 5u)
#define PLACE 0x0911110000ull
static uint64_t uv_place(void) { return PLACE; }
static int g_phase; static uint64_t g_refuse;   /* the canvas check refuses this one, whatever it holds */
enum { TURN, SIDE, STANDS };
/* what lies in a target. VEL: the velocity in units of the target's own; CAMERA: x follows the depth; NOISE; MOVERS: zero but for some cells; CONST */
enum { VEL, CAMERA, NOISE, MOVERS, CONST };
static struct { uint64_t base; int kind; float ax, ay, bx, by; } T_in[8]; static int T_n;
static uint32_t mix(uint32_t a) { a ^= a >> 16; a *= 0x7feb352du; a ^= a >> 15; a *= 0x846ca68bu; return a ^ a >> 16; }
static float ran(uint32_t j, uint32_t salt) { return (float)(mix(seq * 9781u + j * 131u + salt * 7919u) >> 8) / 16777216.f - .5f; }
static float wave(float t) { t -= (float)(int)t; t = t < .5f ? 4.f * t - 1.f : 3.f - 4.f * t; return t * (1.5f - .5f * t * t); }   /* -1 .. 1 */
static void motion(int phase, uint32_t j, float *mx, float *my)   /* the turn of the runs V1a / V1b: 20 px to the side, the spread of its log (sd 4 and 2 px in 32 frames) */
{
    const float t = (float)seq / 30.f, X = (float)(j & 7u) / 3.5f - 1.f, Y = (float)(j >> 3) / 3.5f - 1.f;
    float vx = 20.f + 5.f * wave(t / 1.7f), vy = phase == TURN ? 3.2f * wave(t / 2.3f) : 0.f;
    if ((int)(t / 6.f) & 1) vx = -vx;
    *mx = vx * (1.f + .12f * X * X); *my = vy + (phase == TURN ? .05f * vx * X * Y : 0.f);
    if (phase == STANDS) *mx = *my = 0.f;
}
static void content(uint64_t base, uint32_t j, float mx, float my, float *x, float *y)
{
    int k = 0; while (k < T_n && T_in[k].base != base) k++;
    ASSERT(k < T_n);
    const uint32_t s = (uint32_t)(base >> 12);
    switch (T_in[k].kind) {
    case VEL: *x = (mx - T_in[k].bx) / T_in[k].ax; *y = (my - T_in[k].by) / T_in[k].ay; return;
    case CAMERA: *x = .4f + .3f * ran(j, s) - .006f * (mx < 0.f ? -mx : mx); *y = .0005f * ran(j, s + 1u); return;
    /* as much to do with the motion as the figures of the log say: R2 0 to 0.3 */
    case NOISE: *x = .5f + .8f * ran(j, s) + .03f * ((mx < 0.f ? -mx : mx) - 20.f); *y = .5f + .8f * ran(j, s + 1u) + .03f * my; return;
    case MOVERS: *x = *y = 0.f; if (j % 10u == 9u) { *x = mx / 1920.f + .02f * ran(j, s); *y = my / 1080.f + .02f * ran(j, s + 1u); } return;
    default: *x = *y = .25f; return;
    }
}
static uint32_t to_half(float f)
{
    uint32_t u; memcpy(&u, &f, 4); const uint32_t s = u >> 16 & 0x8000u; const int e = (int)(u >> 23 & 255u) - 112; uint32_t m = (u & 0x7FFFFFu) | 0x800000u;
    if (e >= 31) return s | 0x7C00u;
    if (e <= 0) { if (e < -10) return s; m >>= 1 - e; return s | (m + 0x1000u) >> 13; }
    return s | (((uint32_t)e << 10) + (((m & 0x7FFFFFu) + 0x1000u) >> 13));
}
static uint32_t bits(float v, uint32_t num)
{
    if (num == 7u) return to_half(v);
    if (num == 1u || num == 5u) return (uint32_t)(int)(v * 32767.f + (v < 0.f ? -.5f : .5f)) & 0xFFFFu;
    v = v < 0.f ? 0.f : v > 1.f ? 1.f : v; return (uint32_t)(v * 65535.f + .5f);
}
/* gvprobe.h's two ends in velfind.h, played: every fifth frame, all targets of the list but the one that is gone */
static pm4_name_t t_key[8]; static uint32_t t_set, t_calls, t_nkeys, t_reads; static uint64_t t_gone, t_unreadable; static int t_other_set;
static void t_keys(const pm4_name_t *k, uint32_t set) { memcpy(t_key, k, sizeof(t_key)); t_set = set; t_nkeys = 0; for (int i = 0; i < 8; i++) t_nkeys += k[i].fmt != 0u; }
static uint32_t t_named(uint64_t at[8], uint32_t *set)
{
    uint32_t m = 0;
    *set = t_set + (uint32_t)t_other_set;
    if (t_calls && seq - t_calls < 5u) return 0;           /* 0.9 ms a walk, VN_AVG a frame */
    t_calls = seq;
    for (uint32_t i = 0; i < 8u; i++) {
        at[i] = t_key[i].base ? t_key[i].base : PLACE;
        if (t_key[i].fmt && at[i] != t_gone) m |= 1u << i;
    }
    return m;
}
static uint64_t dcb_hash; static uint32_t t_dt = 33333u, t_built, t_study, t_study_last, t_two; static int t_ring, t_slow;
static uint32_t seen_reads, flushed_gone;
static void look_at_list(uint32_t n)
{
    const uint8_t *page = cv_ctl + cv_pending_slot * CV_SLOT_BYTES;
    for (uint32_t i = 0; i < n; i++) {
        dcb_hash = (dcb_hash ^ dcb[i]) * 0x100000001B3ull;
        if (t_gone && dcb[i] == (uint32_t)(t_gone >> 8) && !(V.ok && V.addr == t_gone)) flushed_gone++;
    }
    for (uint32_t i = 0; i < CV_TABLE_BYTES / 4u; i++) dcb_hash = (dcb_hash ^ ((const uint32_t *)page)[i]) * 0x100000001B3ull;
#ifdef CV_VPROBE
    const uint32_t *note = (const uint32_t *)(page + CV_VP_NOTE), *t = (const uint32_t *)(page + CV_VP_TAB);
    if (note[0] != seq) return;
    ASSERT(g_vp.mode && !memcmp(cv_ctl + CV_VP_CODE, vecp8_code, sizeof(vecp8_code)) && note[2] == g_vp.set && t[72] == note[1] && note[1]);
    ASSERT((t[64] | (uint64_t)(t[65] & 0xFFFFu) << 32) == (uint64_t)(uintptr_t)(g_work + CV_GMV_STATS_OFFSET) && (t[68] | (uint64_t)(t[69] & 0xFFFFu) << 32) == (uint64_t)(uintptr_t)(page + CV_VP_OUT));
    uint32_t found = 0; const uint64_t code = (uint64_t)(uintptr_t)(cv_ctl + CV_VP_CODE);
    for (uint32_t i = 0; i + 4u < n; i++) found += dcb[i] == PKT3(0x76, 3, 1) && dcb[i + 1] == 0x20Cu && dcb[i + 2] == (uint32_t)(code >> 8);
    ASSERT(found == 1u && !(code & 255u));
    seen_reads++;
    uint32_t *out = (uint32_t *)(page + CV_VP_OUT); uint64_t *ts = (uint64_t *)(page + CV_VP_TS);
    ts[0] = 1000u * seq; ts[1] = ts[0] + 800u;
    for (uint32_t k = 0; k < 8u; k++) {
        const vp_slot_t *s = &g_vp.s[k]; const uint64_t at = uv_is(s->name) ? PLACE : s->name;
        if (!(note[1] >> k & 1u)) { for (int i = 0; i < 8; i++) ASSERT(!t[8u * k + i]); for (uint32_t j = 0; j < 64u; j++) out[64u * k + j] = 0x3C003C00u; continue; }
        ASSERT(at != t_gone && at != t_unreadable && t[8u * k] == (uint32_t)(at >> 8) && (t[8u * k + 1u] >> 20 & 63u) == (s->d.fmt == 5u ? 4u : 11u) && (t[8u * k + 1u] >> 26 & 15u) == (s->d.fmt == 11u ? 7u : 4u) &&
               (t[8u * k + 2u] & 16383u) + 1u == s->w && (t[76] >> k & 1u) == (s->d.fmt == 11u));
        for (uint32_t j = 0; j < 64u; j++) {
            float mx, my, x, y; motion(g_phase, j, &mx, &my); content(s->name, j, mx, my, &x, &y);
            out[64u * k + j] = bits(x, s->d.fmt == 11u ? 7u : s->d.num) | bits(y, s->d.fmt == 11u ? 7u : s->d.num) << 16;
        }
    }
#endif
}
static uint64_t steps; static int cut_every;
static void gv_ticks(void);
static void frame(int phase)
{
    sim_now += 33333u; g_phase = phase;
    fill_plausible_depth();
    if (t_ring) { for (int i = 0; i < 3; i++) g_buf[i] = B_ADDR + 0x1000000ull * i; g_ngame = 3; g_flip_ring_hist[g_flip_ring_cnt++ & 7u] = seq % 3u; }
    const uint32_t n = canvas_build(&dcb, t_ring ? g_buf[seq % 3u] : B_ADDR, MID_ADDR, 1920, 8, seq % 4u, seq, t_dt, 1, 1, 15, tail);
    ASSERT(n > 0u || cv_gov_tier == CV_GOV_OFF);
    if (n) t_built++;
    if (!n) { gv_ticks(); return; }
    look_at_list(n);
#ifdef CV_VPROBE
    if (cv_st_now) {
        const uint32_t *tb = (const uint32_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES); uint32_t disp = 0;
        ASSERT(cv_gov_tier == CV_GOV_OFF && cv_keep_only && cv_pend_keep == 2u && (!t_study_last || seq - t_study_last >= 4u) && tb[0] == (uint32_t)(g_buf[(seq + 2u) % 3u] >> 8) && !tb[60] && !tb[61]);
        const uint32_t skip[3] = { cv_mv_order[4], CV_RETAIN_PASS, cv_sh_cheap_order[CV_CHEAP_WAIT] };      /* hud_anchor, retain_b, the pass that writes the picture */
        for (uint32_t i = 0; i + 2u < n; i++) if (dcb[i] == PKT3(0x76, 3, 1) && dcb[i + 1] == 0x20Cu) for (int k = 0; k < 3; k++) ASSERT(dcb[i + 2] != (uint32_t)((cv_addr(CV_CODE_OFFSET) + cv_pass[skip[k]].offset) >> 8));
        for (uint32_t i = 0; i < n; i++) disp += dcb[i] == PKT3(0x15, 4, 1);
        ASSERT(disp >= cv_sh_cheap_count - 3u && disp <= cv_sh_cheap_count - 2u);      /* the reading of the candidates is one more, in some of them */
        t_study++; t_study_last = seq;
    }
#endif
    volatile uint64_t *t = (volatile uint64_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES + CV_STAMPS);
    for (unsigned i = 0; i <= CV_COUNT; i++) t[i] = 1000000ull * seq + 100u * i;
    t[CV_COUNT + 1u] = t[CV_WAIT_PASS] + 10u;
    float *st = (float *)(g_work + CV_GMV_STATS_OFFSET);
    memset(st, 0, CV_GMV_STATS_BYTES);
    for (uint32_t j = 0; j < 64u && V.ok; j++) {
        const int still = phase == STANDS || mix(j) % 10u < 6u;    /* some 20 of 64 cells can be used, as in the log */
        float mx, my, x, y; motion(phase, j, &mx, &my); content(V.addr, j, mx, my, &x, &y);
        float vx = V.dec.ax * x + V.dec.bx, vy = V.dec.ay * y + V.dec.by, dx = vx - mx, dy = vy - my, m = vx * vx + vy * vy, *s = st + 4 * j, *f = st + 256 + 4 * j;
        if (m > 250.f * 250.f) { m = 0.f; dx = mx; dy = my; }
        const float d2 = V.addr == g_refuse ? 99.f : dx * dx + dy * dy;
        s[1] = still ? .004f : .10f; s[0] = still ? .004f : d2 < 2.f ? .02f : .11f; s[2] = m < .25f ? .1f : m < 9.f ? 2.f : 9.f; s[3] = still ? .9f : .5f;
        f[0] = mx + ran(j, 1u); f[1] = my + ran(j, 2u); f[2] = x; f[3] = y; st[512 + 4 * j] = still ? .004f : .02f;
    }
    *(float *)(g_work + CV_RESET_OFFSET) = 0.f;
    *cv_label = seq;
    canvas_harvest();
    gv_ticks();
}
static void gv_ticks(void)
{
    if (0) ;
    seq++;
    mvinv_tick();
    if (__atomic_load_n(&g_mvw_next_req, __ATOMIC_ACQUIRE) || g_mvw_repick) { g_mvw_repick = 0; mvfg_pick(); }
    gvf_tick(); (void)mvw_all_banned_retry_tick();
#ifdef GV_VPROBE
    vp_tick(); vp_tick(); vp_tick();                /* the io thread comes by some times a frame */
#endif
    if (seq % 60u == 0u) mvfg_pick();               /* a scan */
    steps = (steps ^ (V.ok ? V.addr : 0u) ^ (uint64_t)(uint32_t)V.hyp << 48) * 0x100000001B3ull;
}
static void cand(uint64_t base, uint32_t fmt, uint32_t num, uint32_t w, uint32_t h, int score, int taa, int kind, float ax, float ay, float bx, float by)
{
    mv_cand_t *c = &g_mvc[g_mvc_n++]; memset(c, 0, sizeof(*c));
    c->base = base; c->d.fmt = fmt; c->d.num = num; c->d.pitch = w == 1920u ? 1920u : (w + 127u) & ~63u; c->d.alloc_h = (h + 15u) & ~7u; c->d.tile = 14; c->cap = c->d; c->w = w; c->h = h;
    c->draws = c->zdraws = c->wdraws = 20; c->fdraws = 1200; c->slots = 2; c->seen = 5; c->samp_ps = 4; c->samp_cs = 1; c->flags = PM4RT_SAMPLED; c->score = score; c->taa = (uint32_t)taa;
    T_in[T_n].base = base; T_in[T_n].kind = kind; T_in[T_n].ax = ax; T_in[T_n].ay = ay; T_in[T_n].bx = bx; T_in[T_n].by = by; T_n++;
}
static void begin(int mode)
{
    fs_reset(); memset(&g_gvf_box, 0, sizeof(g_gvf_box)); g_gvf_in = g_gvf_out = 0; g_gvf_bk = 0; g_gvf_bk_gen = ~0u; g_tr_hist = 0; g_tr_inf = g_tr_inf0 = 0; g_gvc_vbad = 0; g_search_locked = 0; g_mvw_retry_pend = g_mvw_retry_done = 0; g_mvw_mov_us = 0;
    memset(g_v4_dead, 0, sizeof(g_v4_dead)); g_uv_fails = 0; g_uv_now = uv_place; g_uv_gone = 0; g_gvwide_ext = 1;
    reset_session("02.19", 0); arm_z_direct(); g_gvc_game_n++;
    g_seen_whole = 1; g_seen_cut = 0; g_put_off = 0; g_mvw_ndead = 0; g_mvw_dead_gvc = 0; g_mvw_gaveup = 0; g_mvw_lent = 0; memset(g_gvf_ord, 0, sizeof(g_gvf_ord)); g_gvf_addr = 0; memset(g_mvban, 0, sizeof(g_mvban)); memset(g_mvw, 0, sizeof(g_mvw));
    g_mvc_n = T_n = 0; V.id = 0; V.ok = 0; t_gone = t_unreadable = 0; t_other_set = 0; t_calls = 0; seen_reads = flushed_gone = 0; t_study = t_study_last = t_built = 0; t_dt = 33333u; t_ring = 0; g_ngame = 2; cv_gov_tier = 0; cv_gov_bound = 0; cv_gov_route_id = 0; canvas_invalidate(); steps = 14695981039346656037ull; log_clear();
#ifdef GV_VPROBE
    if (g_vp.on) { g_vp.on = 0; vp_clear(); }
    g_vp.mode = mode; g_vp_keys = t_keys; g_vp_named = t_named; g_vp.full = 0; g_vp.busy = 0;
#endif
}
static void horizon(int order)   /* the candidates of V1a (0) and V1b (1), with the scores of the log */
{
    cand(NORM, 5, 0, 1920, 1080, 985, 0, NOISE, 1, 1, 0, 0);
    cand(DEEP, 5, 7, 1920, 1080, 80, 0, CAMERA, 1, 1, 0, 0);
    cand(HALF, 5, 7, 960, 540, 70, 0, NOISE, 1, 1, 0, 0);
    cand(RIGHT, 5, 7, 960, 540, order ? 970 : 70, 0, VEL, -960.f, 540.f, 0, 0);
    cand(OTHER, 5, 7, 960, 540, 70, 0, NOISE, 1, 1, 0, 0);
    cand(THIRD, 5, 7, 960, 540, 70, 0, NOISE, 1, 1, 0, 0);
}
#ifdef GV_VPROBE
static uint32_t n_asked(void) { uint32_t n = 0; for (int k = 0; k < 8; k++) n += g_vp.s[k].name && g_vp.s[k].said != 2 && !g_vp.s[k].spent; return n; }
#endif
static int trusted(void) { return V.ok && gv_mvfg_trusted(V.gen); }
static int until_trust(int phase, int max, int *check) { int n = 0; if (check) *check = -1; for (; n < max; n++) { if (check && *check < 0 && V.ok && V.addr == RIGHT) *check = n; if (trusted()) return n; frame(phase); } return -1; }
"""
C_MAIN = r"""
int main(void)
{
    int chk;
    ASSERT(VirtualAlloc(t_work, CV_POOL_BYTES, 0x3000u, 4u) && VirtualAlloc(t_gpu, GPU_SZ, 0x3000u, 4u) && VirtualAlloc(t_ctl, 0x20000u, 0x3000u, 4u));
    tail[0] = PKT3(0x10, 63, 0);
    for (int order = 0; order < 2; order++) {
        uint64_t s0 = 0;
        for (int mode = 0; mode <= (PROBE ? 2 : 0); mode++) {
            begin(mode); horizon(order); mvfg_pick(); ASSERT(V.ok && V.addr == NORM);
            const uint32_t first_seq = seq = 1u; dcb_hash = 14695981039346656037ull; (void)first_seq;
            const int n = until_trust(TURN, 9000, &chk);
            ASSERT(n > 0 && V.addr == RIGHT && !strcmp(V.dec.name, "-ndc+"));
            printf("1 %s, %s: the right one of six is in the check after %d frames (%.1f s of motion), trusted after %d (%.1f s)\n", order ? "V1b" : "V1a",
                   mode == 0 ? "without the probe" : mode == 1 ? "measured only" : "ordered by it", chk, chk / 30., n, n / 30.);
            if (mode == 0) { s0 = steps; if (!order) printf("HASH %llx\n", (unsigned long long)dcb_hash); }
#if PROBE
            if (mode == 0) ASSERT(!seen_reads && !g_vp.on);
            if (mode == 1) ASSERT(steps == s0 && seen_reads > 20u && !g_vp.first && seen("VPROBE 3 08d6650000") && seen("names -ndc+"));
            if (mode == 2) {
                ASSERT(chk < 200 && n < 260 && seen("VPROBE FIRST 08d6650000 '-ndc+'") && !V.hyp);
                { const char *p = strstr(logbuf, "VPROBE FIRST"); printf("  %.*s\n", (int)(strchr(p, '\n') - p), p); }
            }
            if (mode) { frame(TURN); __atomic_store_n(&V.id, 1, __ATOMIC_RELEASE); frame(TURN); ASSERT(!g_vp.on && !t_nkeys && seen("VPROBE off: a target is trusted")); const uint32_t r = seen_reads; for (int i = 0; i < 9; i++) frame(TURN); ASSERT(seen_reads == r); }
#endif
        }
    }
#if PROBE
    /* 2: gone from the lists; not readable; another list */
    for (int how = 0; how < 4; how++) {
        begin(2); horizon(0); mvfg_pick(); seq = 1u;
        if (how == 0) t_gone = RIGHT; else if (how == 1) t_unreadable = RIGHT; else if (how == 2) t_other_set = 1;
        for (int i = 0; i < 240 && how < 3; i++) frame(TURN);
        if (how < 3) ASSERT(V.addr != RIGHT && !flushed_gone && !vp_of(RIGHT)->said && !vp_of(RIGHT)->reads && (how == 2 ? !seen_reads : seen_reads > 20u));
        if (how == 3) {   /* it goes and comes: what was read before stays good, and the values of the frames without it count for nothing */
            for (int i = 0; i < 400 && !trusted(); i++) { t_gone = i % 6 < 3 ? RIGHT : 0u; frame(TURN); ASSERT(!flushed_gone); }
            ASSERT(trusted() && V.addr == RIGHT);
        }
        /* the scans know it no more: its place is free, its bits are out of the ring */
        if (how == 0) { t_gone = 0; for (int i = 0; i < 30; i++) frame(TURN); ASSERT(vp_of(RIGHT)->frames); for (int k = 0; k < g_mvc_n; k++) if (g_mvc[k].base == RIGHT) { g_mvc[k] = g_mvc[--g_mvc_n]; break; }
            vp_tick(); ASSERT(!vp_of(RIGHT) && t_nkeys == n_asked() && t_nkeys && t_set == g_vp.set && g_vp.first != RIGHT); for (int i = 0; i < 16; i++) ASSERT(!(g_vpr->mask[i] & 8u));
            /* another size at the same address is another target */
            const uint32_t set = g_vp.set; g_mvc[2].w = 1600; g_mvc[2].h = 900; g_mvc[2].d.pitch = g_mvc[2].cap.pitch = 1664; g_mvc[2].d.alloc_h = g_mvc[2].cap.alloc_h = 960; vp_tick(); ASSERT(g_vp.set == set + 1u && !vp_of(g_mvc[2].base)->frames); }
    }
    printf("2 a target that is not in the frame's lists, not readable, or of another list is not touched\n");
    /* 3 */
    for (int phase = SIDE; phase <= STANDS; phase++) {
        uint64_t s0 = 0; uint32_t said = 0;
        for (int mode = 0; mode <= 2; mode += 2) {
            begin(mode); horizon(0); mvfg_pick(); seq = 1u; T_in[4].kind = VEL; T_in[4].ax = T_in[4].ay = -1080.f;   /* '-h': its x alone names it */
            for (int i = 0; i < 600; i++) { frame(phase); if (mode) for (int k = 0; k < 8; k++) said += g_vp.s[k].said != 0; }
            if (!mode) s0 = steps;
        }
        ASSERT(!said && steps == s0 && !seen("VPROBE FIRST") && !seen("VPROBE BEHIND") && (phase == STANDS ? !g_vp.moving : g_vp.moving > 100u));
        if (phase == SIDE) ASSERT(vp_of(RIGHT)->r2[0] > .9f);
        T_in[4].kind = NOISE;
        const int n = until_trust(TURN, 600, &chk); ASSERT(n > 0 && n < 260 && V.addr == RIGHT);   /* and as soon as it turns on both axes .. */
        printf("3 20 s of %s: no word, the order of today; then the turn: trusted after %d frames\n", phase == SIDE ? "a pan to the side alone" : "a camera that stands", n);
    }
    /* 4: slot by slot */
    begin(1); mvfg_pick(); T_n = 0;
    cand(NORM, 5, 0, 1920, 1080, 985, 0, VEL, 3840.f, 2160.f, -1920.f, -1080.f);        /* UNORM, 0.5 is rest */
    cand(DEEP, 12, 7, 1920, 1080, 80, V4_TAA, VEL, 1920.f, 1080.f, 0, 0);               /* four channels */
    cand(HALF, 5, 7, 1280, 720, 70, 0, VEL, -1.f, -1.f, 0, 0);
    cand(RIGHT, 5, 0, 1920, 1080, 70, 0, MOVERS, 1, 1, 0, 0);                           /* only what moves by itself is written */
    cand(OTHER, 5, 7, 960, 540, 70, 0, CONST, 1, 1, 0, 0);
    cand(NAMED, 5, 4, 1920, 1080, 40, UV_TAA, VEL, 1920.f * 65535.f / 32768.f, 1080.f * 65535.f / 32768.f, -1920.f * 32767.f / 32768.f, -1080.f * 32767.f / 32768.f);
    cand(THIRD, 9, 0, 1920, 1080, 60, UV_TAA, NOISE, 1, 1, 0, 0);                       /* 2_10_10_10 */
    cand(0x0922220000ull, 11, 7, 1920, 1080, 60, 1, VEL, 1920.f, 1080.f, 0, 0);         /* two 32 bit FLOATs */
    mvfg_pick(); ASSERT(V.ok); seq = 1u;
    for (int i = 0; i < 330; i++) { g_refuse = V.addr; memset(g_mvw, 0, sizeof(g_mvw)); g_mvw_ndead = 0; g_mvw_gaveup = 0; if (!V.ok) mvfg_pick(); frame(TURN); }   /* nobody is trusted meanwhile */
    g_refuse = 0;
    { static const struct { uint64_t b; int said; const char *dec; } w[7] = { { NORM, 1, "u-uv" }, { DEEP, 1, "uv" }, { HALF, 1, "-px" }, { RIGHT, 0, 0 }, { OTHER, 0, 0 }, { NAMED, 1, "i-uv" }, { 0x0922220000ull, 1, "uv" } };
      static const char *what[7] = { "UNORM", "four channels", "1280x720", "moving objects alone", "constant", "UINT by its name", "32_32 FLOAT" };
      for (int i = 0; i < 7; i++) { const vp_slot_t *s = vp_of(w[i].b); printf("4 %-22s %s %s (R2 %.3f %.3f, one value in %u %%)\n", what[i], g_vp_word[s->said], s->said == 1 ? s->dec.name : "", s->r2[0], s->r2[1], s->one);
          ASSERT(s->said == w[i].said && (!w[i].dec || !strcmp(s->dec.name, w[i].dec))); }
      ASSERT(!vp_of(THIRD) && t_nkeys == 7u); }
    ASSERT(g_vp.cmp > 500u && g_vp.same * 10u >= g_vp.cmp * 9u);                         /* both ways of reading the target in the check agree */
    /* 5: the values pass for a velocity, the canvas check refuses them */
    begin(2); horizon(0); mvfg_pick(); seq = 1u; T_in[1].kind = VEL; T_in[1].ax = 1920.f; T_in[1].ay = 1080.f; g_refuse = DEEP;
    for (int i = 0; i < 120 && V.addr != DEEP; i++) frame(TURN);
    ASSERT(V.addr == DEEP && g_vp.first == DEEP && seen("VPROBE FIRST 08ca778000 'uv'"));
    { const int n = until_trust(TURN, 3000, &chk); int firsts = 0; for (const char *p = logbuf; (p = strstr(p, "VPROBE FIRST")); p++) firsts++; printf("5 one that passes for a velocity goes first and fails: the right one is trusted after %d frames\n", n); ASSERT(n > 0 && n < 200 && V.addr == RIGHT && firsts <= 2 && g_vp.first != DEEP); }
    g_refuse = 0;
    begin(2); horizon(0); mvfg_pick(); seq = 1u; T_in[0].kind = VEL; T_in[0].ax = 3840.f; T_in[0].ay = 2160.f; T_in[0].bx = -1920.f; T_in[0].by = -1080.f;   /* the fit speaks for the one in the check */
    ASSERT(until_trust(TURN, 600, NULL) > 0 && V.addr == NORM && !seen("VPROBE FIRST"));
    /* 6: lost again, a new search */
    __atomic_store_n(&V.id, 1, __ATOMIC_RELEASE); vp_tick(); ASSERT(!g_vp.on); V.gen++; V.ok = 0; V.id = 0; V.gen++; T_in[0].kind = NOISE; g_tr_hist = 0; g_tr_inf = g_tr_inf0 = 0; g_mvw[0].hyp = 0;
    mvfg_pick(); { const uint32_t r = seen_reads; const int n = until_trust(TURN, 900, &chk); ASSERT(g_vp.on || trusted()); ASSERT(n > 0 && V.addr == RIGHT && seen_reads > r); printf("6 a new search: measured again, trusted after %d frames\n", n); }
    /* 7: the governor has FG off for the cost of the own flow. How long until the vectors are trusted, and FG is asked for again */
    for (int how = 0; how < 6; how++) {   /* 0 no probe, 1 measured only, 2 as it is, 3 the camera stands, 4 the game is late behind each such frame, 5 the try fails */
        begin(how < 2 ? how : 2); horizon(0); mvfg_pick(); t_ring = 1; seq = 1u;
        for (int i = 0; i < 40; i++) frame(STANDS);
        cv_gov_reset(); cv_gov_down(CV_GOV_OFF, sim_now); cv_gov_bound = 2u; cv_gov_backoff = 3u; cv_need_cold = 1; cv_gov_new = 0; memset(cv_gov_news, 0, sizeof(cv_gov_news)); cv_st_gap = CV_ST_GAP; cv_st_all = cv_st_last = cv_st_n = cv_st_near = cv_st_near_late = cv_st_far = cv_st_far_late = 0;
        t_built = 0; log_clear(); int n = 0, tr = -1; const uint32_t start = seq;
        for (; n < 1500 && cv_gov_tier == CV_GOV_OFF; n++) {
            t_dt = how == 4 && cv_st_last && seq - cv_st_last <= 1u ? 50000u : 33333u;
            frame(how == 3 ? STANDS : TURN);
            if (tr < 0 && V.ok && __atomic_load_n(&V.id, __ATOMIC_ACQUIRE)) tr = n;
        }
        printf("7 %s: %u frames of %d measured, trusted after %d, FG asked for after %d (%.1f s)\n", how == 0 ? "no probe" : how == 1 ? "measured only" : how == 2 ? "FG paused" : how == 3 ? "the camera stands" : how == 4 ? "the game is late behind each" : "the try fails", t_study, n, tr, n, n / 30.);
        if (how < 2) { ASSERT(!t_built && tr < 0 && n == 1500); continue; }
        if (how == 3) { ASSERT(tr < 0 && n == 1500 && t_study <= 1500u / 4u + 1u && !cv_gov_new); continue; }
        ASSERT((tr > 0 || how == 4) && seen("STUDY FG is paused") && t_built == t_study + (cv_gov_tier != CV_GOV_OFF && t_built > t_study));
        if (how == 4) { ASSERT(cv_st_gap >= 16u && seen(": less often")); continue; }
        ASSERT(n < 500 && n - tr < 130 && t_study * 4u <= (uint32_t)n + 4u && seen("pause 0 s): the game's vectors are proven") && cv_gov_probing && cv_gov_trial_from == CV_GOV_OFF);
        /* it fails: off again, and that target has had its try */
        cv_gov_down(CV_GOV_OFF, sim_now); cv_gov_bound = 2u; cv_gov_route_id = 0; const uint32_t b0 = cv_gov_backoff; log_clear();
        for (n = 0; n < 1400 && cv_gov_tier == CV_GOV_OFF; n++) frame(TURN);
        ASSERT(n == 1400 && !cv_gov_new && b0 >= 3u && !seen("are proven")); t_study = 0; for (int i = 0; i < 60; i++) frame(TURN); ASSERT(!t_study);
        (void)start;
    }
    /* a trust that is gone is no reason for a try, nor is one of before a new start of the governor */
    begin(2); horizon(0); mvfg_pick(); t_ring = 1; seq = 1u; for (int i = 0; i < 20; i++) frame(STANDS);
    cv_gov_new = RIGHT; cv_gov_reset(); ASSERT(!cv_gov_new);
    cv_gov_down(CV_GOV_OFF, sim_now); cv_gov_bound = 2u; cv_gov_backoff = 3u; cv_gov_new = RIGHT; log_clear(); for (int i = 0; i < 12; i++) frame(STANDS);
    ASSERT(!cv_gov_new && cv_gov_tier == CV_GOV_OFF && !seen("are proven")); cv_gov_reset(); cv_gov_tier = 0;
    /* no frame of a window without FG, none on another source, none when the ring is not known */
    for (int why = 0; why < 4; why++) {
        begin(2); horizon(0); mvfg_pick(); t_ring = 1; seq = 1u; for (int i = 0; i < 20; i++) frame(TURN);
        cv_gov_reset(); cv_gov_down(CV_GOV_OFF, sim_now); cv_gov_bound = 2u; cv_st_gap = CV_ST_GAP; t_study = 0;
        if (why == 0) cv_gov_meas = 1u; else if (why == 1) cv_gov_route_id = 1u; else if (why == 2) { t_ring = 0; g_flip_ring_cnt = 0; } else g_mvc_n = 0, V.ok = 0;
        for (int i = 0; i < 40; i++) frame(TURN);
        ASSERT(!t_study); cv_gov_reset(); cv_gov_tier = 0; cv_gov_route_id = 0;
    }
    /* the camera vote has had its memory back: what the ring held is gone, and no judgement is made of it */
    begin(1); horizon(0); mvfg_pick(); seq = 1u; for (int i = 0; i < 30; i++) frame(TURN); { uint32_t m = 0; for (int i = 0; i < 16; i++) m |= g_vpr->mask[i]; ASSERT(m); }
    memset(t_cam, 0x5A, sizeof(t_cam)); t_votes++; vp_tick(); for (int i = 0; i < 16; i++) ASSERT(!g_vpr->mask[i]);
    { uint64_t t0 = now_ns(), n = 0; begin(1); horizon(0); mvfg_pick(); seq = 1u; for (int i = 0; i < 60; i++) frame(TURN); t0 = now_ns(); for (; n < 2000; n++) vp_judge((uint32_t)(n % 6u)); const uint64_t j = now_ns() - t0;
      t0 = now_ns(); for (n = 0; n < 2000; n++) vp_take(); printf("COST judge %.1f us of %u points, take %.2f us\n", j / 2e6, g_vp.s[3].pts, (now_ns() - t0) / 2e6); }
#endif
    printf("C ok\n");
    return 0;
}
"""
C_BROKEN = [
    ("gvprobe.h", "x alone is enough", "else if (d >= 0 && d < f->nh && gvfit_backs(f, &f->h[d]) == 2) word = 1;", "else if (d >= 0 && d < f->nh) word = 1;"),
    ("gvprobe.h", "read whatever the lists say", "if (!(mask >> k & 1u) || !s->name || ", "if (!s->name || "),
    ("gvprobe.h", "not asked whether it is readable", "|| !mem_ok_canvas((uintptr_t)at[k], (size_t)size, PROT_GPU_READ)) continue;", ") continue;"),
    ("gvprobe.h", "the list is not compared", "if (g_vp.set != *set) mask = 0;", ""),
    ("gvprobe.h", "the bits of the one before stay", "g_vpr->mask[i] &= keep;", ";"),
    ("gvprobe.h", "measured only, ordered all the same", "if (g_vp.mode != 2) return;", ""),
    ("gvprobe.h", "put in front for good", "if (g_vp.first == base) g_vp.first = 0;", ""),
    ("gvprobe.h", "never off", "    if (!vp_active()) {", "    if (0) {"),
    ("gvprobe.h", "a vote is not noticed", "if (votes != g_vpr_votes) {", "if (0) {"),
    ("gvprobe.h", "looked for although it has its word", "return s->said != 2 && !s->spent; }", "return 1; }"),
    ("canvas_live.h", "studied in every frame", "seq - cv_st_last >= cv_st_gap", "1"),
    ("canvas_live.h", "studied whatever it costs the game", "if (a >= b + 8u) {", "if (0) {"),
    ("canvas_live.h", "one try after the other", "if (cv_gov_news[i] == name) return;", ""),
    ("canvas_live.h", "a try for a trust that is gone", "if (s == 2) cv_gov_proven(name); else cv_gov_new = 0ull;", "if (s == 2) cv_gov_proven(name);"),
    ("canvas_live.h", "the pause is waited for", "if (news) need = 0u;", ""),
    ("canvas_live.h", "studied in a window without FG", "if (cv_gov_meas || cv_gov_pin ||", "if (cv_gov_pin ||"),
    ("gvprobe.h", "one value everywhere is no matter", "if (one * 2u >= all) word = 0;", "if (0) word = 0;"),
]


D = tv.GV_MAIN[:tv.GV_MAIN.index("int main(")] + r"""
#define VA 0x0a08000000ull
#define VB 0x0a10000000ull
static void x_draw(void) { xm[xn++] = 3u << 30 | 1u << 16 | 0x2Du << 8; xm[xn++] = 3; xm[xn++] = 2; }
static void x_cb(uint32_t slot, uint64_t a, uint32_t fmt, uint32_t num) { const uint32_t v[14] = { (uint32_t)(a >> 8), PITCH / 8u - 1u, PITCH * ROWS / 64u - 1u, 0, fmt << 2 | num << 8, 14u }; x_ctx(0x318u + 15u * slot, v, 14); x_draw(); }
/* two lists: a in slot 0, the integer one in slot 3, then `over` over a */
static void plists(uint64_t a, uint64_t uv, uint64_t over)
{
    void *l[2]; uint32_t z[2];
    xn = 0; l[0] = xm; for (int q = 0; q < 50; q++) x_nop(20); if (a) x_cb(0, a, 5, 7); z[0] = xn * 4u;
    const uint32_t s = xn; l[1] = xm + xn; if (uv) x_cb(3, uv, 5, 4); if (over) x_cb(1, over, 10, 0); x_nop(20); z[1] = (xn - s) * 4u;
    vf_submit(2, l, z);
}
static uint32_t pt[64], pk[8], pb[8], pset; static uint64_t pa[8];
static uint32_t ask(void) { memset(pt, 0, sizeof(pt)); memset(pa, 0, sizeof(pa)); return gv_vprobe_targets(pt, pk, pa, pb, &pset); }
/* frames until one is read, at most four */
static uint32_t turn(uint64_t a, uint64_t uv, uint64_t over, int *nr) { uint32_t m = 0; for (*nr = 0; *nr < 4 && !m; ++*nr) { plists(a, uv, over); m = ask(); gv_frame_end(); } return m; }
int main(int argc, char **argv)
{
    int n; uint32_t m, ka, ku;
    snprintf(g_bb_dir, sizeof(g_bb_dir), "%s", argv[1]);
    memset(g_keep_p, 0, sizeof(g_keep_p));
    for (int mode = 0; mode <= 1; mode++) {
        fresh("CUSA00001\n"); vprobe_arm(mode); vp_clear(); scene(1); look(2200, 1, 0, 1); vp_tick();
        ASSERT(g_mvc_n == 2 && V.ok);
        if (!mode) { ASSERT(!g_vp.on && !g_vn_t.on && !gv_vprobe_on()); plists(VA, UV0, 0); ASSERT(!ask() && !g_vn_t.walks); gv_frame_end(); }
    }
    ASSERT(gv_vprobe_on() && g_vp.on && g_vn_t.on);
    ka = (uint32_t)(vp_of(VA) - g_vp.s); ku = (uint32_t)(vp_of(UV_NAME(3u, 4u)) - g_vp.s);
    /* the first frame is asked for, then every third one, and once a frame */
    (void)turn(VA, UV0, 0, &n);
    { uint32_t hits = 0; for (int i = 0; i < 30; i++) { plists(VA, i & 1 ? UV0 : UV1, 0); m = ask(); if (m) { hits++; ASSERT(m == (1u << ka | 1u << ku) && pa[ka] == VA && pa[ku] == (i & 1 ? UV0 : UV1) && pset == g_vp.set);
          ASSERT(pt[8 * ka] == (uint32_t)(VA >> 8) && (pt[8 * ka + 1] >> 20 & 63u) == 4u && (pt[8 * ka + 1] >> 26 & 15u) == 4u && (pt[8 * ka + 2] & 16383u) == 1741u && pt[8 * ka + 4] >> 13 == PITCH - 1u && pb[ka] == PITCH * ROWS * 4u && !pk[ka]); ASSERT(!ask()); } gv_frame_end(); }
      ASSERT(hits == 10u); }
    /* built behind the end of the frame (vout_ahead): nothing, the lists of that frame may be written again already; nor when the next one has only begun */
    for (int i = 0; i < 9; i++) { plists(VA, UV0, 0); gv_frame_end(); m = ask(); ASSERT(!m); }
    while (g_vn_t.wait) { plists(VA, UV0, 0); gv_frame_end(); } { void *l[1] = { xm }; uint32_t z[1] = { 21u * 4u }; vf_submit(1, l, z); ASSERT(!ask()); gv_frame_end(); }
    /* not in this frame, or something else over it */
    m = turn(0, UV0, 0, &n); ASSERT(m == 1u << ku); m = turn(VA, 0, 0, &n); ASSERT(m == 1u << ka); m = turn(VB, 0, 0, &n); ASSERT(!m && n == 4);
    m = turn(VA, UV0, VA + 0x80000u, &n); ASSERT(m == 1u << ku);
    /* a list that is lost or cannot be read: nothing at all */
    for (int i = 0; i < 6; i++) { plists(VA, UV0, 0); void *l[1] = { (void *)(uintptr_t)0x10ull }; uint32_t z[1] = { 40u }; vf_submit(1, l, z); ASSERT(!ask()); gv_frame_end(); } ASSERT(g_vn_t.broken);
    for (int i = 0; i < 6; i++) { for (int k = 0; k < 140; k++) plists(VA, UV0, 0); ASSERT(g_vf.lost && !ask()); gv_frame_end(); }
    m = turn(VA, UV0, 0, &n); ASSERT(m == (1u << ka | 1u << ku));
    log_clear(); g_now += 20000000u; (void)vf_io(g_now); ASSERT(log_seen("VPROBE lists:") && log_seen("us a frame"));
    /* it begins inside the frame: the end of it is enough, and what is missed there asks for a whole walk */
    { uint32_t whole = 0, part = 0, was = 0;
      for (int i = 0; i < 40; i++) {
          void *l[6]; uint32_t z[6]; const uint64_t v = i < 30 ? VA : 0; uint32_t s;
          xn = 0; for (int k = 0; k < 5; k++) { s = xn; l[k] = xm + s; if (!k && !v) x_cb(0, VA, 5, 7); for (int q = 0; q < 500; q++) x_nop(20); z[k] = (xn - s) * 4u; } s = xn; l[5] = xm + s;
          const uint32_t m0 = 0x0Fu, c0 = 0xCC0010u, d0 = 0; x_ctx(0x08Eu, &m0, 1); x_ctx(0x08Fu, &m0, 1); x_ctx(0x202u, &c0, 1); x_ctx(0x200u, &d0, 1);
          if (v) x_cb(0, v, 5, 7); for (int q = 0; q < 50; q++) x_nop(20); z[5] = (xn - s) * 4u;
          vf_submit(6, l, z); was = g_vn_t.k.dw; const uint32_t w = g_vn_t.walks; m = ask(); if (g_vn_t.walks != w) { if (g_vn_t.k.part) part++; else whole++; ASSERT(g_vn_t.k.part ? g_vn_t.k.dw < 24000u : g_vn_t.k.dw > 50000u); if (g_vn_t.k.part || v) ASSERT((m >> ka & 1u) == (v != 0)); } gv_frame_end();
      }
      printf("D walks: %u whole, %u from inside the frame\n", whole, part); ASSERT(whole >= 2u && whole <= 4u && part >= 8u); (void)was; }
    /* what a walk takes is spread over the frames behind it */
    g_vn_t.far = 0; while (g_vn_t.wait) { plists(VA, UV0, 0); gv_frame_end(); } plists(VA, UV0, 0); g_clock_step_per_pkt = 400u; m = ask(); g_clock_step_per_pkt = 0; ASSERT(m && g_vn_t.wait * VN_AVG >= g_vn_t.us_max && g_vn_t.wait > VN_EVERY); gv_frame_end();
    /* out of time: nothing is known of that frame, and it takes longer every time */
    { uint32_t w0 = 0; for (int i = 0; i < 3; i++) { while (g_vn_t.wait) { plists(VA, UV0, 0); gv_frame_end(); } xn = 0; for (int q = 0; q < 3000; q++) x_nop(20); void *l[1] = { xm }; uint32_t z[1] = { xn * 4u }; vf_submit(1, l, z); g_clock_step_per_pkt = 700u; m = ask(); g_clock_step_per_pkt = 0; ASSERT(!m && g_vn_t.k.late && g_vn_t.wait > w0); w0 = g_vn_t.wait; gv_frame_end(); } }
    /* trusted: over, and the lists are not kept for it any more */
    __atomic_store_n(&V.id, 1, __ATOMIC_RELEASE); vp_tick(); ASSERT(!g_vp.on && !g_vn_t.on); plists(VA, UV0, 0); ASSERT(!ask()); gv_frame_end();
    printf("D ok\n");
    return 0;
}
"""


def swap(code: str, old: str, new: str) -> str:
    assert code.count(old) == 1, (code.count(old), old)
    return code.replace(old, new)


def exe_a(name: str, edit=None) -> pathlib.Path:
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    t = (SRC / "pm4scan.c").read_text(encoding="utf-8", errors="replace")
    (d / "pm4scan.c").write_text(swap(t, *edit[1:]) if edit else t, encoding="utf-8")
    (d / "t.c").write_text("#include <stdarg.h>\n" + A, encoding="utf-8")
    subprocess.run(host_cc.cmd("-O1", "-w", "-I", str(d), "-I", str(SRC), str(d / "t.c"), "-o", str(d / "t.exe")), check=True)
    return d / "t.exe"


def exe_b(name: str, edit=None) -> pathlib.Path:
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    t = (SH / "vecp8.ll").read_text(encoding="utf-8")
    t = swap(t, *edit[1:]) if edit else t
    t, n = re.subn(r"(%o[xy]) = call float @llvm\.amdgcn\.raw\.buffer\.load\.f32\(<4 x i32> %sv, i32 %j16, i32 (\d+), i32 0\)",
                   r"\1o = add i32 %j16, \2\n  store <4 x i32> %sv, ptr %h_d\n  \1 = call float @h_bload(ptr %h_d, i32 \1o)", t)
    assert n == 2
    ll = sr.host_ll("vecp8", t).replace("{ nounwind }", '{ nounwind "target-features"="+f16c,+avx" }') + "declare float @h_bload(ptr, i32)\n"
    (d / "vecp8.ll").write_text(ll, encoding="utf-8")
    (d / "t.c").write_text(B, encoding="utf-8")
    subprocess.run(host_cc.cmd("-O2", "-mf16c", "-Wno-psabi", "-Wno-override-module", "-w", str(d / "t.c"), str(d / "vecp8.ll"), "-o", str(d / "t.exe")), check=True)
    return d / "t.exe"


def runs(exe: pathlib.Path) -> "tuple[int, str]":
    try:
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return 1, "timeout"
    return r.returncode, r.stdout


def code_c(probe: bool) -> str:
    spec = importlib.util.spec_from_file_location("test_velturn", HERE / "test_velturn.py")
    TT = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(TT)
    global KV
    KV = TT.KV
    b, f = KV.between, KV.fn
    fg_tbl = KV.DESC[KV.DESC.index("static uint64_t g_scan_lin_lo"):KV.DESC.index("static inline void fill_pcopy8_table")]
    pre = KV.TEST_MAIN[:KV.TEST_MAIN.index("int main(void)")]
    words = "".join(f"{0xBF810000 + i}u," for i in range(128))
    head = ("#define GV_VPROBE 1\n#define CV_VPROBE 1\n#define PROBE 1\n#include <stdint.h>\nstatic float t_cam[6][8160]; static uint32_t t_votes;\n"
            "void *cam_vote_memory(uint32_t bytes, uint32_t *votes) { *votes = t_votes; return bytes <= sizeof(t_cam) ? (void *)t_cam : 0; }\n" + f"static const uint32_t vecp8_code[128] = {{ {words} }};\n"
            "#define VECP8_RSRC1 0x002C00C1u\n#define VECP8_RSRC2 0x84u\n") if probe else "#define PROBE 0\n"
    harness = swap(KV.HARNESS, "#define mem_ok_canvas mem_ok\n", "static uint64_t t_unreadable_;\n#define t_unreadable t_unreadable_\n"
                   "static int mem_ok_canvas(uintptr_t a, size_t n, int prot) { (void)n; (void)prot; return !a || a != t_unreadable; }\n"
                   "extern int __stdcall QueryPerformanceCounter(long long *); extern int __stdcall QueryPerformanceFrequency(long long *);\n"
                   "static uint64_t now_ns(void) { long long c, q; QueryPerformanceCounter(&c); QueryPerformanceFrequency(&q); return (uint64_t)((double)c * 1e9 / (double)q); }\n")
    # at the same addresses in every build: they are in the lists and tables that are compared
    harness = re.sub(r"(?<![\w.>])(work|gpu|ctl)(?=[;,) ]|\[)(?!\[(?:CV|GPU|0x))", r"t_\1", harness)
    harness = swap(harness, "static _Alignas(256) uint8_t work[CV_POOL_BYTES], gpu[GPU_SZ], ctl[0x20000];",
                   "#define t_work (*(uint8_t (*)[CV_POOL_BYTES])0x20000000000ull)\n#define t_gpu (*(uint8_t (*)[GPU_SZ])0x28000000000ull)\n#define t_ctl (*(uint8_t (*)[0x20000])0x28001000000ull)\n"
                   "extern char *strchr(const char *, int); extern void *__stdcall VirtualAlloc(void *, size_t, unsigned long, unsigned long);")
    body = C_BODY.replace("static uint64_t t_gone, t_unreadable;", "static uint64_t t_gone;")
    return (head + KV.macro("PKT3") + harness + fg_tbl + KV.macro("PASS_BARRIER") + KV.macro("SET_PASS") + b("#define PD_SLOTS", "// descriptors (same encodings") +
            b("#define PD_DIR", "static const char *pdz_name") + f("mk_t_target") + f("mv_score") + f("mv_collect") + b("// ---- gv_wide: IO thread", "// ---- gv_wide end") + (f("gv_vprobe_on") if probe else "") +
            f("mvfg_pick") + f("mvw_target") + b("// ---- depth_fg:", "void gv_scan_gate") + b("int gv_mvfg_target(", "int gv_scan_only_on(") +
            b("// ---- gvcache: IO thread", "// ---- gvcache end") + b("// ---- depthfix:", "// ---- depthfix end") + pre + body + C_MAIN)


def run_c(name: str, code: str, edit=None) -> "tuple[int, str]":
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    inc = []
    if edit:
        (d / edit[0]).write_text(swap((SRC / edit[0]).read_text(encoding="utf-8"), *edit[2:]), encoding="utf-8")
        inc = ["-I", str(d)]
    (d / "t.c").write_text(code, encoding="utf-8")
    subprocess.run([str(KV.LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O1", "-fno-builtin", "-w", *inc, "-I", str(KV.SRC), "-emit-llvm", "-c", str(d / "t.c"), "-o", str(d / "t.bc")], check=True)
    r = subprocess.run([str(KV.LLVM / "lli.exe"), "--dlopen=msvcrt.dll", "--dlopen=kernel32.dll", str(d / "t.bc")], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr[-800:]


def static() -> None:
    gv, cv, mn = ((SRC / n).read_text(encoding="utf-8") for n in ("gv.c", "canvas_live.h", "main.c"))
    assert gv.index("gvf_tick();   // gvfit") < gv.index("vp_tick();   // the scan") and '"/vec_probe"' in gv
    assert "    if (fd < 0) { vprobe_arm(2); return; }   // no file: measure and order\n    long n = (long)sceKernelRead(fd, b, sizeof(b) - 1);\n    sceKernelClose(fd);\n    vprobe_arm(" in gv
    assert mn.index("#define CV_VPROBE 1") < mn.index('#include "canvas_live.h"')
    i = cv.index("    int vprobe = shadow && !v_id")
    assert cv.index("p = canvas_stamp(p, ts + (k + 1u) * 8u, 1, 0);\n    }\n") < i < cv.index("p = cv_two_keep(p, page, pool, stats, zcm, &kept);")
    print("E gv.c, main.c, canvas_live.h: off without the file, behind the passes, in front of the copies")


def main() -> int:
    ok = True
    for tag, make, broken in (("A", exe_a, A_BROKEN), ("B", exe_b, B_BROKEN)):
        rc, out = runs(make(tag))
        print(out, end="")
        ok &= rc == 0
        for i, e in enumerate(broken):
            if runs(make(f"{tag}{i}", e))[0] == 0:
                print(f"FAIL: broken copy '{e[0]}' passes")
                ok = False
    code = code_c(True)
    rc, out = run_c("C", code)
    print(out, end="")
    ok &= rc == 0
    rc, bare = run_c("C_bare", code_c(False))
    print(bare, end="")
    want = re.findall(r"HASH \w+", bare)
    ok &= rc == 0 and len(want) == 1 and want == re.findall(r"HASH \w+", out)
    print("C with the flag off: " + ("every list and table of the canvas is that of a build without the probe" if ok else "FAIL"))
    if ok:
        for i, e in enumerate(C_BROKEN):
            if run_c(f"C{i}", code, e)[0] == 0:
                print(f"FAIL: broken copy '{e[1]}' passes")
                ok = False
    import json

    import test_scene_size as sz
    row = sz.MAIN[sz.MAIN.index("static row_t Row("):sz.MAIN.index("// a scene of w x h in pitch")]
    keep = sz.MAIN[sz.MAIN.index("#define GMAIN "):sz.MAIN.index("// the size changes in the running game")]
    frames = json.loads(sz.FRAMES.read_text(encoding="utf-8"))[:1]
    sz.SM.DRIVER_C = "#define GV_VPROBE 1\n" + sz.SM.DRIVER_C
    print(sz.driver(ROOT, "vec_probe", sz.c_frames(frames) + sz.FEED + row + keep + D).strip()[-900:])
    static()
    print("test_vec_probe:", f"OK, {len(A_BROKEN) + len(B_BROKEN) + len(C_BROKEN)} broken copies fail" if ok else "FAIL")
    return not ok


if __name__ == "__main__":
    sys.exit(main())
