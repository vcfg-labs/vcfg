#!/usr/bin/env python3
"""scene_rect.h, rin8.ll, rout8.ll and CV_RECT in canvas_live.h: a scene that fills a rectangle of the picture only.

A. the rectangle out of a frame's command list (pm4scan.c blit_*, scene_rect.h): the draw that samples a texture of the size of the scene through a smaller
   viewport; HUD, bloom, a picture in a corner, bars made by a quad's corners, a menu; three looks settle it, one confirms a stored one, a change in play
   takes the vectors away until three agree
B. the two shaders, compiled for the host from their .ll: velocity and depth of a synthetic scene at the right places, bits unchanged, the nearest depth of the
   2x2, no motion outside; the generated frame: border from the real frame, nothing of it inside, standing pixels stay, everything else untouched
C. canvas_live.h: without a rectangle the command list and its tables are word for word those of a canvas without the feature; with one two passes are added and
   nothing else changes but the two T#s, the decode and what follows from the size
D. recorded pictures and velocity, when VCFG_ATLAS_DUMP names their folder (drive1_uv.npz, numpy): the warp error with the rectangle against without
Broken copies of A and B fail."""
import importlib.util
import os
import pathlib
import re
import subprocess
import sys

import host_cc

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC, SH = ROOT / "classic" / "source", ROOT / "classic" / "shaders"
OUT = ROOT / "build" / "tests" / "scene_rect"

A_C = r"""
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#include "pm4scan.c"
#include "scene_rect.h"
static int bad;
#define OK(c) do { if (!(c)) { bad++; printf("line %d: %s\n", __LINE__, #c); } } while (0)
#define P3(op, n) ((3u << 30) | ((((uint32_t)(n)) & 0x3FFFu) << 16) | ((uint32_t)(op) << 8))
static uint32_t m[1 << 16], at;
static int rd(const void *p, size_t n, void *u) { (void)u; return (const char *)p >= (const char *)m && (const char *)p + n <= (const char *)m + sizeof(m); }
static uint64_t clk(void *u) { (void)u; return 1000u; }
static void ctx(uint32_t r, uint32_t v) { m[at++] = P3(0x69, 1); m[at++] = r; m[at++] = v; }
static uint32_t fl(float f) { union { float f; uint32_t u; } x = { f }; return x.u; }
static void vp(float x, float y, float w, float h) { ctx(0x10F, fl(w * .5f)); ctx(0x110, fl(x + w * .5f)); ctx(0x111, fl(-h * .5f)); ctx(0x112, fl(y + h * .5f)); }
static void cb(uint64_t b, uint32_t pitch, uint32_t rows) { ctx(0x202, 1u << 4); ctx(0x08E, 0xF); ctx(0x08F, 0xF); ctx(0x318, (uint32_t)(b >> 8)); ctx(0x319, pitch / 8u - 1u); ctx(0x31A, pitch * rows / 64u - 1u); ctx(0x31C, 10u << 2); ctx(0x31D, 10u); }
static void zb(int on, uint32_t pitch, uint32_t rows) { ctx(0x010, on ? 3u : 0u); ctx(0x014, 0x1000000u); ctx(0x016, (pitch / 8u - 1u) | (rows / 8u - 1u) << 11); ctx(0x200, on ? 2u | 4u | 6u << 4 : 0u); }
static void tex(uint64_t b, uint32_t w, uint32_t h, uint32_t pitch)
{
    const uint32_t t[8] = { (uint32_t)(b >> 8), (uint32_t)(b >> 40) | 10u << 20, (w - 1u) | (h - 1u) << 14, 14u << 20 | 9u << 28, (pitch - 1u) << 13, 0, 0, 0 };
    m[at++] = P3(0x76, 8); m[at++] = 0x00C; for (int i = 0; i < 8; i++) m[at++] = t[i];
}
static void no_tex(void) { m[at++] = P3(0x76, 8); m[at++] = 0x00C; for (int i = 0; i < 8; i++) m[at++] = 0; }
static void draw(uint32_t n) { m[at++] = P3(0x2D, 1); m[at++] = n; m[at++] = 2; }
#define DISP  0x8d4900000ull
#define SCENE 0x8d7000000ull
#define ATLAS 0x900000000ull
static uint32_t sw, sh, sp, sr;
static void scene(void) { zb(1, sp, sr); cb(SCENE, sp, sr); vp(0, 0, (float)sw, (float)sh); for (int i = 0; i < 100; i++) draw(300); zb(0, sp, sr); }
static void hud(float x, float y, float w, float h) { cb(DISP, 1920, 1088); vp(x, y, w, h); for (int i = 0; i < 40; i++) { tex(ATLAS + ((uint64_t)i << 20), 1024, 1024, 1024); draw(6); } }
static pm4_frame_t f;
static int look(uint32_t *xy, uint32_t *wh)
{
    memset(&f, 0, sizeof(f));
    f.mode = PM4_SIZES; f.pic_w = 1920; f.pic_h = 1080; f.ndisplay = 1; f.display[0] = DISP; f.readable = rd; f.readable_fresh = rd; f.clock = clk; f.budget_us = 1000000u; f.max_dwords = 8u << 20;
    pm4_frame_begin(&f); pm4_call_begin(&f); OK(pm4_walk_entry(&f, m, at, 0) == 0);
    *xy = *wh = 0;
    return sr_read(&f, xy, wh);
}
#define XY(x, y) ((uint32_t)(x) << 16 | (uint32_t)(y))
int main(void)
{
    uint32_t xy, wh;
    /* CUSA08609: HUD and scene through the same viewport */
    sw = 1742; sh = 980; sp = 1792; sr = 1024;
    at = 0; scene(); cb(DISP, 1920, 1088); vp(96, 54, 1728, 972); tex(SCENE, sw, sh, sp); draw(3); hud(96, 54, 1728, 972);
    OK(look(&xy, &wh) == 1 && xy == XY(96, 54) && wh == XY(1728, 972)); OK(f.nblit >= 2 && f.blit[0].scene && f.blit[0].disp && f.blit[0].verts == 3 && !f.blit[1].scene);
    /* the whole allocation is bound */
    at = 0; scene(); cb(DISP, 1920, 1088); vp(96, 54, 1728, 972); tex(SCENE, sp, sr, sp); draw(3); OK(look(&xy, &wh) == 1 && wh == XY(1728, 972));
    /* as it is in the game: into a target as large as the screen, a second one, post passes whose tables nobody reads, then the display buffer */
    #define T1 0x8db2b0000ull
    #define T2 0x8df130000ull
    #define T3 0x8df930000ull
    #define T4 0x8d71a0000ull
    #define STEP(to, from, w, h, n) do { cb(to, 1920, 1088); vp(0, 0, 1920, 1080); tex(from, w, h, w); draw(n); } while (0)
    #define BLIND(to, n) do { cb(to, 1920, 1088); vp(0, 0, 1920, 1080); no_tex(); draw(n); } while (0)
    for (int k = 0; k < 6; k++) {
        at = 0;
        if (k == 4) { zb(1, 1024, 1024); cb(0x8e8000000ull, 1024, 1024); vp(0, 0, 1024, 1024); for (int i = 0; i < 300; i++) draw(300); }   /* a shadow map with more draws than the scene */
        scene();
        if (k != 1) STEP(T1, SCENE, sw, sh, 3);
        STEP(T2, k == 1 ? ATLAS : T1, 1920, 1080, 3);
        if (k == 5) { STEP(T3, T2, 1920, 1080, 4); } else { BLIND(T3, 4); BLIND(T4, 4); }
        cb(DISP, 1920, 1088); vp(96, 54, 1728, 972); if (k == 2) tex(ATLAS, 1024, 1024, 1024); else tex(k == 3 ? 0x8e2000000ull : T3, 1920, 1080, 1920); draw(3);
        no_tex(); draw(570); hud(96, 54, 1728, 972);
        const int got = look(&xy, &wh);
        if (k == 0 || k >= 4) OK(got == 1 && xy == XY(96, 54) && wh == XY(1728, 972));
        else OK(!got);     /* 1: nothing has put the scene up; 2: an atlas on the display; 3: a target that nobody has made in this frame */
    }
    /* the steps are put into one another: a scene with bars, shown through the smaller viewport */
    sw = 1920; sh = 810; sp = 1920; sr = 832;
    at = 0; scene(); cb(T1, 1920, 1088); vp(0, 135, 1920, 810); tex(SCENE, sw, sh, sp); draw(3); cb(DISP, 1920, 1088); vp(96, 54, 1728, 972); tex(T1, 1920, 1080, 1920); draw(4); hud(96, 54, 1728, 972);
    OK(look(&xy, &wh) == 1 && xy == XY(96, 176) && wh == XY(1728, 729));
    /* a HUD in a target of its own behind it says nothing about the scene */
    sw = 1742; sh = 980; sp = 1792; sr = 1024;
    at = 0; scene(); STEP(T1, SCENE, sw, sh, 3); cb(DISP, 1920, 1088); vp(96, 54, 1728, 972); tex(T1, 1920, 1080, 1920); draw(3); BLIND(T4, 4); STEP(DISP, T4, 1920, 1080, 3);
    OK(look(&xy, &wh) == 1 && wh == XY(1728, 972));
    /* only the HUD, a menu, a map */
    at = 0; hud(96, 54, 1728, 972); OK(!look(&xy, &wh)); at = 0; scene(); hud(96, 54, 1728, 972); OK(!look(&xy, &wh));
    /* a letterboxed one by its viewport, through a picture in between that is as large as the screen */
    sw = 1920; sh = 817; sp = 1920; sr = 832;
    at = 0; scene(); cb(0x8e0000000ull, 1920, 1088); vp(0, 131, 1920, 817); tex(SCENE, sw, sh, sp); draw(3); cb(DISP, 1920, 1088); vp(0, 0, 1920, 1080); tex(0x8e0000000ull, 1920, 1080, 1920); draw(3); hud(0, 0, 1920, 1080);
    OK(look(&xy, &wh) == 1 && xy == XY(0, 131) && wh == XY(1920, 817));
    /* by the corners of its quad: the viewport says all of the picture */
    at = 0; scene(); cb(DISP, 1920, 1088); vp(0, 0, 1920, 1080); tex(SCENE, sw, sh, sp); draw(4); OK(look(&xy, &wh) == 1 && !wh);
    /* a full scene: bloom into a corner of a target as large as the screen, a picture in the picture, one that is not in the middle, one of another shape */
    sw = 1920; sh = 1080; sp = 1920; sr = 1088;
    at = 0; scene(); cb(0x8e0000000ull, 1920, 1088); vp(0, 0, 960, 540); tex(SCENE, sw, sh, sp); draw(3); cb(DISP, 1920, 1088); vp(0, 0, 1920, 1080); tex(SCENE, sw, sh, sp); draw(3); OK(look(&xy, &wh) == 1 && !wh);
    at = 0; scene(); cb(DISP, 1920, 1088); vp(480, 270, 960, 540); tex(SCENE, sw, sh, sp); draw(3); OK(!look(&xy, &wh));
    at = 0; scene(); cb(DISP, 1920, 1088); vp(0, 0, 1728, 972); tex(SCENE, sw, sh, sp); draw(3); OK(!look(&xy, &wh));
    at = 0; scene(); cb(DISP, 1920, 1088); vp(260, 0, 1400, 1080); tex(SCENE, sw, sh, sp); draw(3); OK(!look(&xy, &wh));
    at = 0; scene(); cb(DISP, 1920, 1088); vp(96, 54, 1728, 972); tex(SCENE, sw, sh, sp); draw(3); OK(look(&xy, &wh) == 1 && wh == XY(1728, 972));

    /* made smaller, and is it enlarged? In the corner at its own size, also through a target in between; three whole looks */
    sw = 1280; sh = 720; sp = 1280; sr = 768;
    at = 0; scene(); cb(DISP, 1920, 1088); vp(0, 0, 1280, 720); tex(SCENE, sw, sh, sp); draw(3); hud(0, 0, 1920, 1080); OK(!look(&xy, &wh) && sr_corner(&f) == 1);
    sr_corner_look(&f, 1); OK(!g_sr_small.looks); g_sr_small.ask = 1; sr_corner_look(&f, 1); sr_corner_look(&f, 0); sr_corner_look(&f, 1); OK(!g_sr_small.said); sr_corner_look(&f, 1); OK(g_sr_small.said == 1);
    at = 0; scene(); STEP(T1, SCENE, sw, sh, 3); cb(DISP, 1920, 1088); vp(0, 0, 1920, 1080); tex(T1, 1920, 1080, 1920); draw(3); look(&xy, &wh); OK(sr_corner(&f) == 2);
    sr_corner_look(&f, 1); OK(g_sr_small.said == 2); at = 0; scene(); cb(DISP, 1920, 1088); vp(0, 0, 1280, 720); tex(SCENE, sw, sh, sp); draw(3); look(&xy, &wh); for (int i = 0; i < 9; i++) sr_corner_look(&f, 1); OK(g_sr_small.said == 2);   /* a loading picture later */
    at = 0; scene(); cb(T1, 1920, 1088); vp(0, 0, 1280, 720); tex(SCENE, sw, sh, sp); draw(3); cb(DISP, 1920, 1088); vp(0, 0, 1920, 1080); tex(T1, 1920, 1080, 1920); draw(3); look(&xy, &wh); OK(sr_corner(&f) == 1);
    at = 0; scene(); cb(DISP, 1920, 1088); vp(0, 0, 1920, 1080); tex(SCENE, sw, sh, sp); draw(3); vp(0, 0, 1280, 720); tex(SCENE, sw, sh, sp); draw(3); look(&xy, &wh); OK(sr_corner(&f) == 2);   /* a picture in the picture on top */
    at = 0; scene(); cb(DISP, 1920, 1088); vp(320, 180, 1280, 720); tex(SCENE, sw, sh, sp); draw(3); look(&xy, &wh); OK(sr_corner(&f) == 0);
    at = 0; scene(); hud(0, 0, 1920, 1080); look(&xy, &wh); OK(sr_corner(&f) == 0);
    /* does the draw on the display buffer itself say so? A step in between may enlarge by the corners of its texture */
    for (int k = 0; k < 2; k++) {
        memset((void *)&g_sr_small, 0, sizeof(g_sr_small)); g_sr_small.ask = 1;
        at = 0; scene(); if (k) { cb(T1, 1920, 1088); vp(0, 0, 1280, 720); tex(SCENE, sw, sh, sp); draw(3); } cb(DISP, 1920, 1088); vp(0, 0, k ? 1920 : 1280, k ? 1080 : 720); if (k) tex(T1, 1920, 1080, 1920); else tex(SCENE, sw, sh, sp); draw(3); hud(0, 0, 1920, 1080);
        look(&xy, &wh); for (int i = 0; i < 3; i++) { OK(!g_sr_small.said); sr_corner_look(&f, 1); } OK(g_sr_small.said == 1 && g_sr_small.via == k);
    }
    /* four players: a scene of its own in every quarter, the first one in the corner */
    sw = 960; sh = 540; sp = 1024; sr = 576;
    at = 0; scene(); cb(DISP, 1920, 1088); for (int i = 0; i < 4; i++) { vp(i & 1 ? 960 : 0, i & 2 ? 540 : 0, 960, 540); tex(SCENE, sw, sh, sp); draw(3); } look(&xy, &wh); OK(sr_corner(&f) == 0);
    at = 0; scene(); cb(DISP, 1920, 1088); vp(0, 0, 960, 540); tex(SCENE, sw, sh, sp); draw(3); look(&xy, &wh); OK(sr_corner(&f) == 1);
    /* 75 percent, as on the player's photo */
    sw = 1440; sh = 810; sp = 1536; sr = 832;
    at = 0; scene(); cb(DISP, 1920, 1088); vp(0, 0, 1440, 810); tex(SCENE, sw, sh, sp); draw(3); hud(0, 0, 1920, 1080); look(&xy, &wh); OK(sr_corner(&f) == 1 && !g_sr_via);
    /* votes */
    const uint32_t A = XY(96, 54), a = XY(1728, 972), B = XY(48, 27), b = XY(1824, 1026);
    OK(!sr_known() && !sr_size(1742, 980)); OK(!sr_vote(A, a) && !sr_vote(A, a) && g_sr.st == SR_NONE); OK(sr_vote(A, a) == 1 && g_sr.st == SR_SET && g_sr.ser == 1 && g_sr.dirty);
    OK(sr_size(1742, 980) && sr_size(1920, 1080) && sr_size(960, 540) && !sr_size(1920, 817) && !sr_size(1024, 1024) && !sr_size(640, 360));
    OK(!sr_vote(XY(97, 54), XY(1727, 972)) && g_sr.st == SR_SET && g_sr.wh == a);
    OK(!sr_vote(B, b) && g_sr.st == SR_MOVES); OK(!sr_vote(A, a) && g_sr.st == SR_SET);                 /* one odd look */
    OK(!sr_vote(B, b) && !sr_vote(B, b) && g_sr.st == SR_MOVES && g_sr.wh == a); OK(sr_vote(B, b) && g_sr.st == SR_SET && g_sr.wh == b && g_sr.ser == 2);
    OK(!sr_vote(0, 0) && g_sr.st == SR_MOVES); OK(!sr_vote(0, 0)); OK(sr_vote(0, 0) && g_sr.st == SR_SET && !g_sr.wh && !sr_known());
    OK(!sr_vote(A, a) && g_sr.st == SR_SET && !g_sr.wh);                                                  /* the whole picture: nothing is taken away for a look */
    memset(&g_sr, 0, sizeof(g_sr)); sr_stored(A, a); OK(!sr_known()); OK(sr_vote(A, a) && g_sr.wh == a);
    memset(&g_sr, 0, sizeof(g_sr)); sr_stored(A, a); OK(!sr_vote(B, b) && !sr_known()); OK(!sr_vote(A, a) && !sr_vote(A, a) && sr_vote(A, a));
    sw = 1920; sh = 817; memset(&g_sr, 0, sizeof(g_sr)); for (int i = 0; i < 3; i++) sr_vote(XY(0, 131), XY(1920, 817)); OK(sr_size(1920, 817) && !sr_size(1920, 1080));
    printf("%s\n", bad ? "FAIL" : "ok"); return bad != 0;
}
"""

A_BROKEN = [
    ("pm4scan.c", "a shadow map is the scene", "|| !pm4_picture(r->w, r->h)) continue;\n", ") continue;\n"),
    ("scene_rect.h", "a step without a source ends it", "        while (k && !f->blit[k - 1u].scene) k--;\n", "        k = 0;\n"),
    ("scene_rect.h", "the last step alone counts", "r[0] += (float)b->x * kx; r[1] += (float)b->y * ky; r[2] = (float)b->w * kx; r[3] = (float)b->h * ky;", "if (!steps) { r[0] = (float)b->x; r[1] = (float)b->y; r[2] = (float)b->w; r[3] = (float)b->h; }"),
    ("pm4scan.c", "any texture is the scene", "    b->tex = base; b->tex_w = w; b->tex_h = h; b->scene = s;", "    b->tex = base; b->tex_w = w; b->tex_h = h; b->scene = 1;"),
    ("scene_rect.h", "anywhere in the picture", "ex > 4 || ex < -4 || ey > 4 || ey < -4 ||", ""),
    ("scene_rect.h", "one look is enough", "#define SR_NEED 3u", "#define SR_NEED 1u"),
    ("scene_rect.h", "the old one goes on while it moves", "if (g_sr.st == SR_SET && g_sr.wh) g_sr.st = SR_MOVES; return 0;", "return 0;"),
    ("scene_rect.h", "a target in between is the same", "        g_sr_via |= s != &f->blit[i];\n", ""),
    ("scene_rect.h", "a split screen is a small picture", "return small && !beside;", "return small;"),
]

# ---- B: the shaders on the host
RT = r"""
#include <stdint.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
typedef int32_t i4 __attribute__((vector_size(16)));
typedef float f4 __attribute__((vector_size(16)));
typedef int32_t i8 __attribute__((vector_size(32)));
/* a T# here: {index of the image} */
typedef struct { int w, h, c, kind; void *p; } img_t;    /* kind 0 float, 1 uint16 pairs */
static img_t im[8];
static void px(const img_t *g, int x, int y, float o[4]) { x = x < 0 ? 0 : x >= g->w ? g->w - 1 : x; y = y < 0 ? 0 : y >= g->h ? g->h - 1 : y; o[0] = o[1] = o[2] = o[3] = 0; for (int i = 0; i < g->c; i++) o[i] = g->kind ? ((uint16_t *)g->p)[(y * g->w + x) * g->c + i] / 65535.f : ((float *)g->p)[(y * g->w + x) * g->c + i]; }
void h_loadf(f4 *r, int x, int y, const i8 *t) { float o[4]; const img_t *g = &im[(*t)[0]]; if (x < 0 || y < 0 || x >= g->w || y >= g->h) { printf("load outside %d %d of %dx%d\n", x, y, g->w, g->h); exit(3); } px(g, x, y, o); memcpy(r, o, 16); }
void h_loadi(i4 *r, int x, int y, const i8 *t) { const img_t *g = &im[(*t)[0]]; if (x < 0 || y < 0 || x >= g->w || y >= g->h) { printf("load outside %d %d of %dx%d\n", x, y, g->w, g->h); exit(3); } int o[4] = { ((uint16_t *)g->p)[(y * g->w + x) * 2], ((uint16_t *)g->p)[(y * g->w + x) * 2 + 1], 0, 0 }; memcpy(r, o, 16); }
void h_gather(f4 *r, float u, float v, const i8 *t) { const img_t *g = &im[(*t)[0]]; int x = (int)floorf(u * g->w - .5f), y = (int)floorf(v * g->h - .5f); float a[4], b[4], c[4], d[4]; px(g, x, y + 1, a); px(g, x + 1, y + 1, b); px(g, x + 1, y, c); px(g, x, y, d); float o[4] = { a[0], b[0], c[0], d[0] }; memcpy(r, o, 16); }
void h_sample(f4 *r, float u, float v, const i8 *t) { const img_t *g = &im[(*t)[0]]; float X = u * g->w - .5f, Y = v * g->h - .5f; int x = (int)floorf(X), y = (int)floorf(Y); float fx = X - x, fy = Y - y, a[4], b[4], c[4], d[4], o[4]; px(g, x, y, a); px(g, x + 1, y, b); px(g, x, y + 1, c); px(g, x + 1, y + 1, d);
    for (int i = 0; i < 4; i++) o[i] = (a[i] * (1 - fx) + b[i] * fx) * (1 - fy) + (c[i] * (1 - fx) + d[i] * fx) * fy; memcpy(r, o, 16); }
void h_store(const f4 *c, int x, int y, const i8 *t) { img_t *g = &im[(*t)[0]]; if (x < 0 || y < 0 || x >= g->w || y >= g->h) { printf("store outside\n"); exit(3); } memcpy((float *)g->p + (y * g->w + x) * 4, c, 16); }
static uint32_t *buf[2];
void h_bstore(int v, const i4 *d, int off) { if (off < 0 || off >= 960 * 540 * 4) { printf("buffer outside\n"); exit(3); } buf[(*d)[0]][off / 4] = (uint32_t)v; }
void rin8_main(const void *t, int gx, int gy, int tid);
void rout8_main(const void *t, int ox, int oy, int gx, int gy, int tid);
"""
B_C = RT + r"""
static int bad;
#define OK(c) do { if (!(c)) { bad++; printf("line %d: %s\n", __LINE__, #c); } } while (0)
static uint32_t tab[64] __attribute__((aligned(64)));
static void tf(int i, float v) { memcpy(&tab[i], &v, 4); }
static void rin(float x, float y, float w, float h, int zread, int rev, uint32_t none)
{
    memset(tab, 0, sizeof(tab)); tab[0] = 0; tab[8] = 1; tab[16] = 0; tab[20] = 1;
    tf(24, x); tf(25, y); tf(26, 1.f / w); tf(27, 1.f / h); tab[28] = (uint32_t)(zread | rev << 1); tab[29] = none; tf(30, rev ? 0.f : 1.f);
    tf(36, (float)im[0].w); tf(37, (float)im[0].h); tf(38, (float)im[1].w); tf(39, (float)im[1].h); tf(40, 1.f / (float)im[0].w); tf(41, 1.f / (float)im[0].h);
    for (int gy = 0; gy < 68; gy++) for (int gx = 0; gx < 120; gx++) for (int i = 0; i < 64; i++) rin8_main(tab, gx, gy, i);
}
static uint16_t *vel; static float *z, *A, *B, *M;
static void build(int w, int h, int rev)       /* velocity: the texel's own place as its bits; depth: far, near bars two texels wide */
{
    im[0] = (img_t){ w, h, 1, 0, z }; im[1] = (img_t){ w, h, 2, 1, vel };
    for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) { vel[(y * w + x) * 2] = (uint16_t)x; vel[(y * w + x) * 2 + 1] = (uint16_t)y; const int near = x % 10 < 2; z[y * w + x] = rev ? (near ? .5f : .01f) : (near ? .5f : .99f); }
}
static void check_in(int w, int h, float x0, float y0, float rw, float rh, int rev, int zread)
{
    build(w, h, rev); rin(x0, y0, rw, rh, zread, rev, 0x7FFF7FFFu);
    int wrong = 0, out = 0, far_off = 0;
    for (int y = 0; y < 540; y++) for (int x = 0; x < 960; x++) {
        const float px = 2.f * x + 1.f, py = 2.f * y + 1.f, u = (px - x0) / rw, v = (py - y0) / rh;
        const uint32_t got = buf[1][y * 960 + x]; float gz; memcpy(&gz, &buf[0][y * 960 + x], 4);
        if (u < 0.f || v < 0.f || u >= 1.f || v >= 1.f) { out++; wrong += got != 0x7FFF7FFFu || gz != (rev ? 0.f : 1.f); continue; }
        const float tx = (float)(got & 0xFFFFu) + .5f, ty = (float)(got >> 16) + .5f;      /* the texel that was taken, within the four around the place */
        if (fabsf(tx - u * w) > 1.51f || fabsf(ty - v * h) > 1.51f) far_off++;
        if (zread) {
            const int i0 = (int)floorf(u * w - .5f), n = ((i0 < 0 ? 0 : i0) % 10 < 2) || ((i0 + 1 >= w ? w - 1 : i0 + 1) % 10 < 2);
            wrong += gz != (n ? .5f : rev ? .01f : .99f); wrong += n != ((got & 0xFFFFu) % 10u < 2u);   /* near wins, and the vector is the near one's */
        }
    }
    OK(!wrong); OK(!far_off); OK(out == 0 || rw < 1919.f || rh < 1079.f);
    printf("B rin8 %dx%d in %gx%g at (%g, %g), %s: %d of 518400 texels outside, wrong %d\n", w, h, rw, rh, x0, y0, zread ? rev ? "reversed Z" : "normal Z" : "no depth", out, wrong + far_off);
}
static void rout(const float r[4], float vx, float vy, float t, int flags, int band)
{
    memset(tab, 0, sizeof(tab)); tab[0] = 2; tab[8] = 3; tab[16] = 4; tab[24] = 5;
    static float V[960 * 540 * 2]; for (int i = 0; i < 960 * 540; i++) { V[2 * i] = vx; V[2 * i + 1] = vy; }
    for (int y = 0; y < 540; y++) for (int x = 0; x < 960; x++) { const float px = 2.f * x + 1.f, py = 2.f * y + 1.f; if (px < r[0] || py < r[1] || px >= r[0] + r[2] || py >= r[1] + r[3]) V[(y * 960 + x) * 2] = V[(y * 960 + x) * 2 + 1] = 0.f; }
    im[5] = (img_t){ 960, 540, 2, 0, V };
    tf(32, 1.f); tf(33, 1.f); tf(36, r[0]); tf(37, r[1]); tf(38, r[0] + r[2]); tf(39, r[1] + r[3]); tf(40, t); tab[41] = (uint32_t)flags;
    uint32_t st[4][4]; const uint32_t n = cv_rect_strips(r, band, st);
    int px = 0;
    for (uint32_t i = 0; i < n; i++) { px += (int)(st[i][2] * st[i][3] * 64u); for (uint32_t gy = 0; gy < st[i][3]; gy++) for (uint32_t gx = 0; gx < st[i][2]; gx++) for (int k = 0; k < 64; k++) rout8_main(tab, (int)st[i][0], (int)st[i][1], (int)gx, (int)gy, k); }
    printf("B rout8 over %u strips, %d thousand pixels\n", n, px / 1000);
}
#define SIGN(x, y) (k == 0 && (x) >= 130 && (x) < 150 && (y) >= 500 && (y) < 560)
static float tex_(float x, float y) { return .5f + .2f * sinf(x * .05f) + .2f * sinf(y * .07f); }
int main(void)
{
    vel = malloc(2048 * 2048 * 4); z = malloc(2048 * 2048 * 4); buf[0] = malloc(960 * 540 * 4); buf[1] = malloc(960 * 540 * 4);
    A = malloc(1920 * 1080 * 16); B = malloc(1920 * 1080 * 16); M = malloc(1920 * 1080 * 16);
    check_in(1742, 980, 96, 54, 1728, 972, 1, 1); check_in(1742, 980, 96, 54, 1728, 972, 0, 1); check_in(1920, 817, 0, 131, 1920, 817, 1, 1); check_in(1742, 980, 96, 54, 1728, 972, 1, 0); check_in(1280, 720, 48, 27, 1824, 1026, 1, 1);
    im[2] = (img_t){ 1920, 1080, 4, 0, A }; im[3] = (img_t){ 1920, 1080, 4, 0, B }; im[4] = (img_t){ 1920, 1080, 4, 0, M };
    static const float R[2][4] = { { 96, 54, 1728, 972 }, { 0, 131, 1920, 817 } };
    for (int k = 0; k < 2; k++) for (int ph = 0; ph < 3; ph++) for (int cold = 0; cold < 2; cold++) {
        const float *r = R[k], vx = 60.f, vy = -34.f, t = ph == 0 ? .5f : ph == 1 ? 1.f / 3.f : 2.f / 3.f;   /* the place in A is that in B + v */
        for (int y = 0; y < 1080; y++) for (int x = 0; x < 1920; x++) {
            const float X = x + .5f, Y = y + .5f; const int in = X >= r[0] && Y >= r[1] && X < r[0] + r[2] && Y < r[1] + r[3], hud = in && y < (int)r[1] + 20 && x > 300 && x < 400, bar = !in && x > 500 && x < 520;
            float *a = A + (y * 1920 + x) * 4, *b = B + (y * 1920 + x) * 4, *m = M + (y * 1920 + x) * 4;
            b[0] = in ? tex_(X, Y) : 0.f; a[0] = in ? tex_(X - vx, Y - vy) : 0.f;
            if (hud) a[0] = b[0] = 1.f;
            if (SIGN(x, y)) a[0] = b[0] = (x >> 2) & 1 ? 1.2f : .2f;   /* a sign near the left edge */
            if (bar) { a[0] = .3f; b[0] = .6f; }   /* something in the border that changes */
            for (int i = 1; i < 4; i++) { a[i] = a[0]; b[i] = b[0]; }
            m[0] = m[1] = m[2] = m[3] = -7.f;                                                             /* what the net made: must stay where it may */
        }
        rout(r, vx, vy, t, (cold ? 0 : 1) | 2, 64);
        int border = 0, touched = 0, dark = 0, off = 0, hudbad = 0, copy = 0, missed = 0, mended = 0;
        for (int y = 0; y < 1080; y++) for (int x = 0; x < 1920; x++) {
            const float X = x + .5f, Y = y + .5f, g = M[(y * 1920 + x) * 4]; const int in = X >= r[0] && Y >= r[1] && X < r[0] + r[2] && Y < r[1] + r[3];
            if (!in) { border += g != B[(y * 1920 + x) * 4]; continue; }
            const float ax = X + t * vx, ay = Y + t * vy, bx = X - (1 - t) * vx, by = Y - (1 - t) * vy;
            const int ai = ax >= r[0] && ay >= r[1] && ax < r[0] + r[2] && ay < r[1] + r[3], bi = bx >= r[0] && by >= r[1] && bx < r[0] + r[2] && by < r[1] + r[3];
            if (ai && bi) { touched += g != -7.f; continue; }
            if (g == -7.f) { missed += r[0] > 0.f || ay < r[1] || ay >= r[1] + r[3] || by < r[1] || by >= r[1] + r[3]; continue; }   /* past the edge of the screen: the passes in front of this one see to that */
            mended++;
            if (y < (int)r[1] + 20 && x > 300 && x < 400) { hudbad += !cold && g != 1.f; continue; }
            if (y >= 440 && y < 620 && x < 260) { copy += !cold && g > 1.f && !SIGN(x, y); continue; }
            if (g < .09f) dark++;
            if ((bi || (ai && !cold)) && x > 520 && fabsf(g - tex_(bx, by)) > .02f && !(y < (int)r[1] + 60)) off++;   /* the picture between the two */
        }
        OK(!border); OK(!touched); OK(!dark); OK(off * 100 < mended);   /* A = B by chance in this smooth picture */
        OK(hudbad <= 4);   /* the corners of the block */
        if (off * 100 >= mended) printf("off %d of %d\n", off, mended);
        OK(!missed);
        OK(copy <= 60);    /* of 300 to 600 light pixels: the sign is not seen a second time beside itself */
        if (copy > 60) printf("copy %d\n", copy);
    }
    printf("%s\n", bad ? "FAIL" : "ok"); return bad != 0;
}
"""
D_C = RT + r"""
int main(int argc, char **argv)     /* velocity file (w h then uint16 pairs), out: two files of 960x540 pairs */
{
    int wh[2]; FILE *f = fopen(argv[1], "rb"); fread(wh, 4, 2, f); im[1] = (img_t){ wh[0], wh[1], 2, 1, malloc((size_t)wh[0] * wh[1] * 4) }; fread(im[1].p, 4, (size_t)wh[0] * wh[1], f); fclose(f);
    im[0] = im[1]; buf[0] = malloc(960 * 540 * 4); buf[1] = malloc(960 * 540 * 4);
    static const float R[2][4] = { { 0, 0, 1920, 1080 }, { 96, 54, 1728, 972 } };
    for (int k = 0; k < 2; k++) {
        static uint32_t tab[64] __attribute__((aligned(64))); const float c[4] = { R[k][0], R[k][1], 1.f / R[k][2], 1.f / R[k][3] }, s[4] = { 1, 1, (float)wh[0], (float)wh[1] };
        tab[8] = 1; tab[20] = 1; memcpy(tab + 24, c, 16); tab[29] = 0x7FFF7FFFu; memcpy(tab + 36, s, 16);
        for (int gy = 0; gy < 68; gy++) for (int gx = 0; gx < 120; gx++) for (int i = 0; i < 64; i++) rin8_main(tab, gx, gy, i);
        f = fopen(argv[2 + k], "wb"); fwrite(buf[1], 4, 960 * 540, f); fclose(f);
    }
    return 0;
}
"""

B_BROKEN = [
    ("rin8", "the offset is left out", "%dx = fsub float %xf, %x0", "%dx = fadd float %xf, 0.0"),
    ("rin8", "the first of the four depths wins", "%ic = select i1 %g3, float 1.0, float %ib", "%ic = fadd float 0.0, 0.0"),
    ("rin8", "motion in the border", "[ %none, %out ]", "[ 0, %out ]"),
    ("rout8", "the border is left as it is", "br i1 %inside, label %scene, label %real", "br i1 true, label %scene, label %real"),
    ("rout8", "the HUD is pulled along", "br i1 %st, label %put, label %place", "br i1 false, label %put, label %place"),
    ("rout8", "a HUD at the source counts as the picture", "%r = and i1 %a, %c", "%r = and i1 %a, false"),
    ("rout8", "a source in the border on the right counts", "%c = fcmp olt float %x, %x1", "%c = fcmp olt float %x, 4000.0"),
]


def host_ll(name: str, text: str) -> str:
    """the shader for this machine: the same instructions, the image and buffer accesses through functions that take pointers"""
    t = re.sub(r"target triple.*", 'target triple = "x86_64-pc-windows-msvc"' if os.name == "nt" else 'target triple = "x86_64-pc-linux-gnu"', text)
    t = t.replace("ptr addrspace(4)", "ptr").replace("amdgpu_cs void @main(", f"void @{name}_main(").replace(" inreg", "")
    t = re.sub(r"attributes #0 = .*", "attributes #0 = { nounwind }", t)
    t = re.sub(r"^declare .*amdgcn.*\n", "", t, flags=re.M)
    slots = ['  %h_r = alloca <4 x float>, align 16', '  %h_t = alloca <8 x i32>, align 32', '  %h_d = alloca <4 x i32>, align 16']
    out, n, fn_open = [], 0, False
    for line in t.splitlines():
        m = re.match(r"\s*(?:(%[\w.]+) = )?call (<4 x float>|<4 x i32>|void) @llvm\.amdgcn\.([\w.]+)\((.*)\)\s*$", line)
        if line.startswith("define"):
            fn_open = True
            out.append(line)
            if "@" + name + "_main" not in line and "{" in line:
                out += slots
                fn_open = False
            continue
        if fn_open and line.strip() == "entry:":
            out.append(line)
            out += slots
            fn_open = False
            continue
        if not m:
            out.append(line)
            continue
        dst, ty, op, args = m.groups()
        a = [x.strip() for x in re.split(r",\s*(?![^<]*>)", args)]
        n += 1
        if op.startswith("raw.buffer.store"):
            out += [f"  store {a[1]}, ptr %h_d", f"  call void @h_bstore({a[0]}, ptr %h_d, {a[2]})"]
        elif op.startswith("image.store"):
            out += [f"  store {a[0]}, ptr %h_r", f"  store {a[4]}, ptr %h_t", f"  call void @h_store(ptr %h_r, {a[2]}, {a[3]}, ptr %h_t)"]
        else:
            f = "h_gather" if "gather4" in op else "h_sample" if "sample" in op else "h_loadi" if ty == "<4 x i32>" else "h_loadf"
            out += [f"  store {a[3]}, ptr %h_t", f"  call void @{f}(ptr %h_r, {a[1]}, {a[2]}, ptr %h_t)", f"  {dst} = load {ty}, ptr %h_r"]
    decl = ["declare void @h_bstore(i32, ptr, i32)", "declare void @h_store(ptr, i32, i32, ptr)", "declare void @h_gather(ptr, float, float, ptr)",
            "declare void @h_sample(ptr, float, float, ptr)", "declare void @h_loadi(ptr, i32, i32, ptr)", "declare void @h_loadf(ptr, i32, i32, ptr)"]
    return "\n".join(out + decl) + "\n"


def host_shaders(name: str, c: str, edits=()) -> pathlib.Path:
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    files = []
    for sh in ("rin8", "rout8"):
        t = (SH / f"{sh}.ll").read_text(encoding="utf-8")
        for s, _, old, new in edits:
            if s == sh:
                assert t.count(old) == 1, (old, t.count(old))
                t = t.replace(old, new)
        (d / f"{sh}.ll").write_text(host_ll(sh, t), encoding="utf-8")
        files.append(str(d / f"{sh}.ll"))
    live = (SRC / "canvas_live.h").read_text(encoding="utf-8")
    i = live.index("static uint32_t cv_rect_strips(")
    (d / "t.c").write_text(c.replace("static uint16_t *vel;", live[i:live.index("\n}\n", i) + 3] + "static uint16_t *vel;", 1), encoding="utf-8")
    exe = d / "t.exe"
    subprocess.run(host_cc.cmd("-O2", "-Wno-psabi", "-Wno-override-module", "-w", str(d / "t.c"), *files, "-o", str(exe)), check=True)
    return exe


def part_a(name: str, edits=()) -> subprocess.CompletedProcess:
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    for fn in ("pm4scan.c", "scene_rect.h"):
        t = (SRC / fn).read_text(encoding="utf-8")
        for f, _, old, new in edits:
            if f == fn:
                assert t.count(old) == 1, (old, t.count(old))
                t = t.replace(old, new)
        (d / fn).write_text(t, encoding="utf-8")
    (d / "a.c").write_text(A_C, encoding="utf-8")
    subprocess.run(host_cc.cmd("-O1", "-w", "-I", str(d), "-I", str(SRC), str(d / "a.c"), "-o", str(d / "a.exe")), check=True)
    return subprocess.run([str(d / "a.exe")], capture_output=True, text=True, timeout=60)


# ---- C: the canvas of test_gvtrust with and without the feature
C_PRE = r"""
#define CV_RECT 1
static const uint32_t rin8_code[192], rout8_code[256];
#define RIN8_RSRC1 0x11111111u
#define RIN8_RSRC2 0x11111112u
#define ROUT8_RSRC1 0x22222221u
#define ROUT8_RSRC2 0x22222222u
static uint8_t rect_block[0x410000 + 65536];
static int t_rect; static float t_r[4]; static uint32_t t_ser = 1;
#define sceKernelAvailableFlexibleMemorySize t_no_flex
static int t_no_flex(size_t *n) { *n = 0; return 0; }
static void *alloc_flex_gpu(size_t a, size_t b) { (void)a; (void)b; return 0; }
static void *alloc_gv_dm_only(size_t a, size_t b, int c) { (void)a; (void)b; (void)c; return 0; }
static int gv_scene_rect(float r[4], uint32_t *ser) { if (t_rect > 0) { memcpy(r, t_r, 16); *ser = t_ser; } return t_rect; }
static int gv_scene_rect_wanted(void) { return 0; }
static void gv_scene_rect_ready(int on) { (void)on; }
static int gv_mvfg_wide_px(void) { return 0; }
"""
C_MAIN = r"""
static uint64_t hv; static uint32_t hn, in_n, out_n, disp_n; static uint32_t w_last[8192], w_n, s_mv, s_z;
static void see(const uint32_t *p, uint32_t n)
{
    const uint32_t *t = (const uint32_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES);
    for (uint32_t i = 0; i < n; i++) hv = (hv ^ p[i]) * 0x100000001B3ull;
    for (uint32_t i = 0; i < 0xE80u / 4u; i++) hv = (hv ^ t[i]) * 0x100000001B3ull;
    hn++; in_n = out_n = disp_n = 0;
    for (uint32_t i = 0; i < n; ) {
        const uint32_t c = ((p[i] >> 16) & 0x3FFFu) + 2u, op = (p[i] >> 8) & 255u;
        if (op == 0x76u && p[i + 1] == 0x212u) { in_n += p[i + 2] == RIN8_RSRC1; out_n += p[i + 2] == ROUT8_RSRC1; }
        disp_n += op == 0x15u; i += c;
    }
    s_mv = cv_mv_pend; s_z = cv_zpend_read; w_n = n; memcpy(w_last, p, n * 4u);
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
    uint8_t *mem = (uint8_t *)(((uintptr_t)rect_block + 65535u) & ~(uintptr_t)65535u);
    (void)play();                                                             /* what a process builds up once */
    cv_rect_mem = 0; const uint64_t a = play(); const uint32_t da = disp_n; static uint32_t wa[8192]; const uint32_t na = w_n; memcpy(wa, w_last, sizeof(wa));
    cv_rect_mem = mem; t_rect = 0; const uint64_t b = play();
    printf("C %u frames, trial, trusted, a bad check: list and tables without a rectangle %s\n", hn, a == b ? "word for word the same" : "DIFFER");
    ASSERT(a == b && !in_n && !out_n);
    t_rect = 1; t_r[0] = 96; t_r[1] = 54; t_r[2] = 1728; t_r[3] = 972;
    (void)play();
    printf("C with a rectangle: %u + %u passes of ours, %u dispatches in place of %u, %u dwords in place of %u\n", in_n, out_n, disp_n, da, w_n, na);
    ASSERT(in_n == 1 && out_n == 1 && disp_n == da + 1u + 4u);
    /* the list but for them is the same: take them out and compare the kinds of packets */
    uint32_t i = 0, j = 0;
    const uint32_t *t = (const uint32_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES);
    (void)i; (void)j;
    ASSERT((t[CV_ZTEX / 4u + 2u] & 0xFFFFFFFu) == (959u | 539u << 14) && (t[(CV_GTABLE + 32u) / 4u + 2u] & 0xFFFFFFFu) == (959u | 539u << 14));
    const uint32_t *rt = (const uint32_t *)(mem + (cv_pending_slot & 7u) * 0x400u);
    ASSERT(((rt[9] >> 26) & 15u) == 4u && *(const float *)&rt[24] == 96.f && *(const float *)&rt[36] == 1920.f);
    const float *wd = (const float *)(t + CV_GWIDE / 4u);
    printf("C decode x %.2f y %.2f (of 1920 and 1080 that is 0.9)\n", (double)wd[0], (double)wd[1]);
    ASSERT(fabs_(wd[0]) > 1727.f && fabs_(wd[0]) < 1729.f && fabs_(wd[1]) > 971.f && fabs_(wd[1]) < 973.f);
    /* gmv.py scene_word: the margin, and who makes the frame; the passes end at the edge themselves, so rout8 mends the border alone */
    ASSERT(t[CV_PTABLE / 4u] == 1u && t[CV_GFLAGS2 / 4u + 3u] == (7u | 96u << 8 | 54u << 20) && !(rt[64u + 41u] & 2u));
    const int tier = cv_gov_tier; cv_gov_tier = CV_GOV_FULL + 1;
    run_frame_ex(1, 1, 0.f); t = (const uint32_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES); rt = (const uint32_t *)(mem + (cv_pending_slot & 7u) * 0x400u);
    printf("C gather: scene word %08x, band %u\n", t[CV_GFLAGS2 / 4u + 3u], rt[64u + 41u] & 2u);
    ASSERT(!t[CV_PTABLE / 4u] && t[CV_GFLAGS2 / 4u + 3u] == (3u | 96u << 8 | 54u << 20) && !(rt[64u + 41u] & 2u));
    cv_gov_tier = tier;
    /* between two rectangles: no vectors, no depth; then the new one: A's vectors and depth of the old one are not used */
    t_rect = -1; run_frame_ex(1, 1, 0.f); ASSERT(!in_n && !out_n && !s_mv && !s_z);
    t_rect = 1; t_ser = 2; run_frame_ex(1, 1, 0.f); ASSERT(in_n == 1 && s_mv && s_z && !((const uint32_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES))[CV_ZFLAGS / 4u + 1u]);
    printf("ok\n");
    return 0;
}
"""


def part_c() -> bool:
    spec = importlib.util.spec_from_file_location("test_gvtrust", HERE / "test_gvtrust.py")
    g = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(g)
    text = {}
    g.OUT = OUT / "canvas"
    run = g.TEST_BODY[g.TEST_BODY.index("static void run_frame_ex("):]
    run = g.TEST_BODY[:g.TEST_BODY.index("int main(void)")].replace("    ASSERT(n > 0u);\n", "    ASSERT(n > 0u);\n    see(dcb, n);\n", 1)
    assert "see(dcb, n);" in run
    main_c = C_MAIN.replace("static uint64_t play(void)", "@PLAY@", 1)
    head, tail = main_c.split("@PLAY@")
    pre = g.DRIVER_PRE
    inc = '#include "canvas_live.h"'
    assert pre.count(inc) + g.KV.HARNESS.count(inc) == 1
    if inc in pre:
        g.DRIVER_PRE = pre.replace(inc, C_PRE + inc)
    else:
        g.KV.HARNESS = g.KV.HARNESS.replace(inc, C_PRE + inc)
    g.TEST_BODY = head + run + "static uint64_t play(void)" + tail
    del text
    try:
        g.main()
    except SystemExit as e:
        print("FAIL C:", e)
        return False
    return True


def part_d() -> None:
    fn = pathlib.Path(os.environ.get("VCFG_ATLAS_DUMP", "") or ".") / "drive1_uv.npz"
    try:
        import numpy as np
    except ImportError:
        np = None
    if np is None or not os.environ.get("VCFG_ATLAS_DUMP") or not fn.exists():
        print("SKIPPED: the recorded pictures, needs numpy and their folder in VCFG_ATLAS_DUMP")
        return
    d = np.load(fn)
    a, b, v = d["A"].astype(np.float32).mean(2), d["B"].astype(np.float32).mean(2), d["v"]
    exe, w = host_shaders("rec", D_C), OUT / "vel.bin"
    w.write_bytes(np.array([v.shape[1], v.shape[0]], np.int32).tobytes() + v.astype(np.uint16).tobytes())
    subprocess.run([str(exe), str(w), str(OUT / "whole.bin"), str(OUT / "rect.bin")], check=True)
    y, x = np.mgrid[0:1080, 0:1920].astype(np.float32)
    x, y = x + .5, y + .5
    inside = (x >= 96) & (x < 1824) & (y >= 54) & (y < 1026)
    edge = inside & ~((x >= 256) & (x < 1664) & (y >= 194) & (y < 886))
    print(f"D the border of the pictures: mean {a[~inside].mean():.5f}, brightest {a[~inside].max():.3f}")

    def bil(img, px, py):
        px, py = np.clip(px - .5, 0, 1918.99), np.clip(py - .5, 0, 1078.99)
        i, j = px.astype(int), py.astype(int)
        fx, fy = px - i, py - j
        return (img[j, i] * (1 - fx) + img[j, i + 1] * fx) * (1 - fy) + (img[j + 1, i] * (1 - fx) + img[j + 1, i + 1] * fx) * fy
    res = {}
    for name, rw, rh in (("whole", 1920, 1080), ("rect", 1728, 972)):
        r = np.fromfile(OUT / f"{name}.bin", np.uint16).reshape(540, 960, 2).astype(np.float32)
        r = r.repeat(2, 0).repeat(2, 1)
        vx, vy = (r[..., 0] - 32767) / 32768 * rw, (r[..., 1] - 32767) / 32768 * rh
        e = np.abs(a - bil(b, x + vx, y + vy))                       # A is the newer one: its pixel lies at + v in B
        out = inside & ((x + vx < 96) | (x + vx >= 1824) | (y + vy < 54) | (y + vy >= 1026))
        res[name] = [float(e[m].mean()) * 1000 for m in (inside, edge, inside & ~edge)] + [float(np.median(e[edge])) * 1000, int(out.sum())]
        print(f"D {name:5}: warp error x 1000: scene {res[name][0]:.1f}, 160 px along its edges {res[name][1]:.1f}, middle {res[name][2]:.1f}; median at the edges {res[name][3]:.1f}; "
              f"{res[name][4]} pixels of the scene take the border as their source")
    print(f"D still (no vectors): scene {float(np.abs(a - b)[inside].mean()) * 1000:.1f}, edges {float(np.abs(a - b)[edge].mean()) * 1000:.1f}")
    assert all(res["rect"][i] < res["whole"][i] for i in range(3)), res


def main() -> int:
    bad = []
    r = part_a("a")
    print("A", r.stdout[-1500:], end="")
    bad += [] if r.returncode == 0 else ["A"]
    for i, e in enumerate(A_BROKEN):
        if part_a(f"a_broken{i}", [e]).returncode == 0:
            bad.append(f"A: broken copy '{e[1]}' passes")
    r = subprocess.run([str(host_shaders("b", B_C))], capture_output=True, text=True, timeout=300)
    print("\n".join(dict.fromkeys(r.stdout.splitlines())))
    bad += [] if r.returncode == 0 else ["B"]
    for i, e in enumerate(B_BROKEN):
        if subprocess.run([str(host_shaders(f"b_broken{i}", B_C, [e]))], capture_output=True, timeout=300).returncode == 0:
            bad.append(f"B: broken copy '{e[1]}' passes")
    if not part_c():
        bad.append("C")
    part_d()
    for b in bad:
        print("FAIL:", b)
    print("test_scene_rect:", "FAIL" if bad else f"OK, {len(A_BROKEN) + len(B_BROKEN)} broken copies fail")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
