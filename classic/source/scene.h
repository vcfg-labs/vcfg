// scene.h: the size the game draws its scene at, next to the size it scans out (gv.c g_dw x g_dh). A game that draws
// its scene at 1280x720 and scales it up to a 1920x1080 scan-out itself has depth and velocity targets of 1280x720.
// The size is read from the scanned frame alone (no setting, no title): the depth target with the most z-tested draws
// and the colour target with the most draws under a depth test have to agree on it, and no larger target of the
// screen's shape may take a real part of the scene. A size alone never says it: many titles keep 960x540 helper
// targets (depth and velocity) next to a full 1920x1080 scene.
// Pure C: runs in gv.c (IO thread) and on a PC in tools/tests/test_scene_size.py.
#pragma once
#include <stdint.h>
#include "pm4scan.h"

enum {
    SCENE_NONE = 0,   // the frame does not tell (menu, loading, 2D, a partial walk): what was known stays
    SCENE_FULL,       // the scan-out size
    SCENE_PART,       // a smaller part of targets that hold the scan-out (dynamic resolution): read as the full size
    SCENE_SCALED,     // targets of another size, 1/2 .. 2 x the scan-out, scaled to it by the game
    SCENE_HALFW,      // half the width of the shape (checkerboard): not supported
    SCENE_ODD         // outside 1/2 .. 2 x the scan-out: not supported
};
typedef struct { int kind; uint32_t w, h, pitch, alloc_h, zn, cn; } scene_t;   // zn / cn: the draws that say it

#define SCENE_TOL   16u   // px: the same size (a viewport a few px smaller than its target)
#define SCENE_DRAWS 16u   // draws a main target needs

static int scene_near(uint32_t a, uint32_t b) { return a + SCENE_TOL - b <= 2u * SCENE_TOL; }
static uint32_t scene_rect_wh;   // scene_rect.h: the rectangle of the picture the scene fills, w << 16 | h, 0 = all of it: its shape is one too
// 1 = the shape of the scan-out (10 %), 2 = half its width, 0 = another one (a shadow map, a post-process level)
static int scene_shape(uint32_t w, uint32_t h, uint32_t dw, uint32_t dh)
{
    uint64_t x = (uint64_t)w * dh, y = (uint64_t)h * dw;
    if (w < 320u || h < 180u) return 0;
    if (scene_rect_wh) {
        const uint64_t p = (uint64_t)w * (scene_rect_wh & 0xFFFFu), q = (uint64_t)h * (scene_rect_wh >> 16);
        if ((p > q ? p - q : q - p) * 50u <= q) return 1;
    }
    if ((x > y ? x - y : y - x) * 10u <= y) return 1;
    return (2u * x > y ? 2u * x - y : y - 2u * x) * 10u <= y ? 2 : 0;
}
// draws of the scene on a target: z-tested ones of a depth target, those under a depth test of a colour target.
// 0 for a target known from a T# only and for a scan-out buffer (the finished picture, not the scene)
static uint32_t scene_draws(const pm4_rt_t *r)
{
    if (r->flags & (PM4RT_TSONLY | PM4RT_DISPLAY)) return 0u;
    return r->d.depth ? r->zfunc[1] + r->zfunc[3] + r->zfunc[4] + r->zfunc[6] : r->zdraws;
}
// the scene of one complete game frame (the caller checks that it is one) -> o->kind
static int scene_read(const pm4_frame_t *f, uint32_t dw, uint32_t dh, scene_t *o)
{
    const pm4_rt_t *z = NULL, *c = NULL;
    uint32_t zn = 0, cn = 0;
    memset(o, 0, sizeof(*o));
    if (!dw || !dh) return SCENE_NONE;
    for (uint32_t i = 0; i < f->nrt; i++) {
        const pm4_rt_t *r = &f->rt[i];
        uint32_t n = scene_draws(r);
        if (!n || !scene_shape(r->w, r->h, dw, dh)) continue;
        if (r->d.depth) { if (n > zn) { z = r; zn = n; } }
        else if (n > cn) { c = r; cn = n; }
    }
    if (!zn || cn < SCENE_DRAWS || !scene_near(z->w, c->w) || !scene_near(z->h, c->h)) return SCENE_NONE;
    // a depth target written by a few draws only (a depth pass first, then draws that test and do not write) is the main
    // one when many draws of the colour target ran under the depth test
    int half = scene_shape(z->w, z->h, dw, dh) == 1 && 2u * z->w <= dw + SCENE_TOL;
    if (zn < SCENE_DRAWS && (half || cn < 4u * SCENE_DRAWS)) return SCENE_NONE;
    // a larger target of the screen's shape in the frame: with more than 1/8 of the draws the frame has two scenes. For
    // a scene of half the scan-out or less any draw is enough: that is what a helper target next to the scene looks like
    for (uint32_t i = 0; i < f->nrt; i++) {
        const pm4_rt_t *r = &f->rt[i];
        uint32_t n = scene_draws(r);
        if (!n || (!r->d.depth && !half) || !scene_shape(r->w, r->h, dw, dh)) continue;
        if (r->w <= z->w + SCENE_TOL && r->h <= z->h + SCENE_TOL) continue;
        if (half || n * 8u > zn) return SCENE_NONE;
    }
    // a scene smaller than the scan-out under a picture that is mostly drawn without a depth test at a larger size: a menu
    // with a 3D view of an item in it. In a game that scales its scene up the HUD is a small part (up to 24 draws to 375)
    if (z->w + SCENE_TOL < dw)
        for (uint32_t i = 0; i < f->nrt; i++) {
            const pm4_rt_t *r = &f->rt[i];
            if (r->d.depth || (r->flags & PM4RT_TSONLY) || r->draws < r->zdraws || scene_shape(r->w, r->h, dw, dh) != 1) continue;
            if (r->w > z->w + SCENE_TOL && r->draws - r->zdraws > cn) return SCENE_NONE;
        }
    o->w = z->w; o->h = z->h; o->pitch = z->d.pitch; o->alloc_h = z->d.alloc_h; o->zn = zn; o->cn = cn;
    if (scene_shape(z->w, z->h, dw, dh) == 2) o->kind = SCENE_HALFW;
    else if (scene_near(z->w, dw) && scene_near(z->h, dh)) o->kind = SCENE_FULL;
    else if (z->w < dw && z->d.pitch >= dw && z->d.alloc_h >= dh) o->kind = SCENE_PART;
    else if (2u * z->w + SCENE_TOL < dw || z->w > 2u * dw + SCENE_TOL) o->kind = SCENE_ODD;
    else o->kind = SCENE_SCALED;
    return o->kind;
}
// the same scene for the targets: the scan-out size and a part of it are one, a scaled one is its allocation (the size
// inside it may move from frame to frame)
static int scene_same(const scene_t *a, const scene_t *b)
{
    int fa = a->kind == SCENE_FULL || a->kind == SCENE_PART, fb = b->kind == SCENE_FULL || b->kind == SCENE_PART;
    if (fa || fb) return fa && fb;
    return a->kind == b->kind && (a->pitch == b->pitch || (scene_near(a->w, b->w) && scene_near(a->h, b->h)));
}
// one more complete game frame: 1 = *cur changed to another scene. The first one is taken at once, another one after two
// frames in a row; a frame that does not tell changes nothing
static int scene_step(scene_t *cur, scene_t *next, const scene_t *now)
{
    if (now->kind == SCENE_NONE) return 0;
    if (cur->kind != SCENE_NONE && scene_same(cur, now)) { *cur = *now; next->kind = SCENE_NONE; return 0; }
    if (cur->kind != SCENE_NONE && !(next->kind != SCENE_NONE && scene_same(next, now))) { *next = *now; return 0; }
    *cur = *now; next->kind = SCENE_NONE;
    return 1;
}
