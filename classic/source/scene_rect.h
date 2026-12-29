// scene_rect.h - the rectangle of the picture the game's scene is shown in (CUSA08609: 1742x980 in 1728x972 at (96, 54) of 1920x1080, its
// "screen size" setting). Part of gv.c. The canvas lays velocity and depth over the whole picture; where the scene does not fill it, both have to go
// through this rectangle (canvas_live.h CV_RECT, rin8.ll, rout8.ll).
//
// It is read from the frame: a draw without depth onto a target of the size of the picture (a display buffer, or a last one before it) that samples a
// texture of the size of the SCENE (the depth target with the most depth tested draws), through a viewport that is smaller than the picture, in its
// middle and of the shape of that texture (pm4scan.c blit_*). The HUD goes through the same viewport in some games, but it samples pictures of its own:
// letters, icons, never a texture of the size of the scene. A menu or a map without the scene has no such draw and says nothing.
// Bars that are made by the corners of a quad, with a viewport over all of the picture, are not seen here: such a frame says "whole picture".
//
// Three whole looks (gvlook.h) that agree settle it; a stored one (gvcache) needs one. While a settled rectangle is in use and a look says something
// else, there are no vectors until three looks agree again: no pair is made of two layouts.
#pragma once
#define SR_NEED 3u
enum { SR_NONE, SR_SET, SR_MOVES };
static struct {
    volatile uint32_t xy, wh, ser;               // settled: x << 16 | y, w << 16 | h; wh 0 = the whole picture. ser goes up with every change
    volatile int st, ready;                      // SR_*; ready: the canvas has its memory for it
    uint32_t cxy, cwh, n;                        // IO thread: what the last looks said, and how many in a row
    uint32_t looks; int dirty;
} g_sr;

static int sr_known(void) { return g_sr.st != SR_NONE && g_sr.wh; }
// a scene of this size fills the rectangle: its shape, half to twice its size
static int sr_size(uint32_t w, uint32_t h)
{
    const uint32_t rw = g_sr.wh >> 16, rh = g_sr.wh & 0xFFFFu;
    if (!sr_known() || !w || !h) return 0;
    const uint64_t a = (uint64_t)w * rh, b = (uint64_t)h * rw;
    return (a > b ? a - b : b - a) * 50u <= b && 2u * w >= rw && w <= 2u * rw;
}
static int sr_near(uint32_t a, uint32_t b)       // one pixel of rounding is no other place
{
    const int dx = (int)(a >> 16) - (int)(b >> 16), dy = (int)(a & 0xFFFFu) - (int)(b & 0xFFFFu);
    return dx <= 1 && dx >= -1 && dy <= 1 && dy >= -1;
}
// 1 = another rectangle is settled now
static int sr_vote(uint32_t xy, uint32_t wh)
{
    if (g_sr.st != SR_NONE && sr_near(xy, g_sr.xy) && sr_near(wh, g_sr.wh)) { g_sr.st = SR_SET; g_sr.n = 0; return 0; }
    if (g_sr.n && sr_near(xy, g_sr.cxy) && sr_near(wh, g_sr.cwh)) g_sr.n++;
    else { g_sr.cxy = xy; g_sr.cwh = wh; g_sr.n = 1; }
    if (g_sr.n < SR_NEED) { if (g_sr.st == SR_SET && g_sr.wh) g_sr.st = SR_MOVES; return 0; }
    g_sr.st = SR_MOVES;
    __atomic_thread_fence(__ATOMIC_RELEASE);
    g_sr.xy = xy; g_sr.wh = wh; g_sr.ser++; g_sr.n = 0; g_sr.dirty = 1;
    __atomic_store_n(&g_sr.st, SR_SET, __ATOMIC_RELEASE);
    return 1;
}
static void sr_stored(uint32_t xy, uint32_t wh)  // gvcache: one look has to agree
{
    if (g_sr.st != SR_NONE || !wh) return;
    g_sr.cxy = xy; g_sr.cwh = wh; g_sr.n = SR_NEED - 1u;
}
// what one frame says. 0 nothing, 1 xy / wh (wh 0: the whole picture)
static int sr_read(const pm4_frame_t *f, uint32_t *xy, uint32_t *wh)
{
    int got = 0;
    for (uint32_t i = 0; i < f->nblit && i < PM4_MAX_BLIT; i++) {
        const pm4_blit_t *b = &f->blit[i];
        if (!b->scene) continue;
        if (b->w + 4 >= (int)f->pic_w && b->h + 4 >= (int)f->pic_h) { if (!got) { *xy = *wh = 0; got = 1; } continue; }
        const int ex = 2 * b->x + b->w - (int)f->pic_w, ey = 2 * b->y + b->h - (int)f->pic_h;
        const uint64_t p = (uint64_t)b->w * b->tex_h, q = (uint64_t)b->h * b->tex_w;
        if (b->x < 0 || b->y < 0 || ex > 4 || ex < -4 || ey > 4 || ey < -4 || (p > q ? p - q : q - p) * 50u > q) continue;
        if (b->w * 10 < (int)f->pic_w * 6 || b->h * 10 < (int)f->pic_h * 6) continue;
        *xy = (uint32_t)b->x << 16 | (uint32_t)b->y; *wh = (uint32_t)b->w << 16 | (uint32_t)b->h;
        got = 1;   // the last one: what comes in front of it goes on to it
    }
    return got;
}
