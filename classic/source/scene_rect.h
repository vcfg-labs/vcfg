// scene_rect.h - the rectangle of the picture the game's scene is shown in (CUSA08609: 1742x980 in 1728x972 at (96, 54) of 1920x1080, its
// "screen size" setting). Part of gv.c. The canvas lays velocity and depth over the whole picture; where the scene does not fill it, both have to go
// through this rectangle (canvas_live.h CV_RECT, rin8.ll, rout8.ll).
//
// It is read from the frame, backwards from the display buffer: a triangle or a quad on it that samples a target of the size of the picture, or the scene
// itself; then what made that target, down to the draw that samples a texture of the size of the SCENE (the depth target with the most depth tested
// draws, no shadow map). The viewports of the steps are put into one another (sr_follow). The HUD goes through the same viewport in some games, but it
// samples pictures of its own, letters and icons. A menu or a map without the scene has no such way and says nothing.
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

// The render mode asks (render_mode.h): it has made the scene smaller, and the display buffer is as large as ever. Does the game enlarge the scene for it?
static struct { volatile int ask, said, via; uint32_t n, looks; } g_sr_small;   // said: 0 not known, 1 = the picture is small on the screen, 2 = it fills it. via: see sr_corner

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
static int sr_16(uint32_t a, uint32_t b) { return a + 16u - b <= 32u; }
// The picture is followed backwards from a display buffer: the draw i samples a target, the draw before it that made this target samples another .. to the
// one that samples the scene. xy / wh: where that one puts it, in the target's pixels, through all the steps. A step that does not tell its source (39.2 of
// CUSA08609: its table is not read) ends the way too, if it covers all of a target of the picture's size and the scene has been put up before it
static int sr_follow(const pm4_frame_t *f, uint32_t i, float r[4], const pm4_blit_t **scene)
{
    r[0] = r[1] = 0.f; r[2] = (float)f->pic_w; r[3] = (float)f->pic_h;
    for (uint32_t steps = 0; steps < PM4_MAX_BLIT; steps++) {
        const pm4_blit_t *b = &f->blit[i];
        // what this step fills of its target, seen through the ones behind it
        const float kx = r[2] / (float)f->pic_w, ky = r[3] / (float)f->pic_h;
        r[0] += (float)b->x * kx; r[1] += (float)b->y * ky; r[2] = (float)b->w * kx; r[3] = (float)b->h * ky;
        if (b->scene) { *scene = b; return 1; }
        uint32_t k = i;
        if (b->tex_w) {
            if (!sr_16(b->tex_w, f->pic_w) || !sr_16(b->tex_h, f->pic_h)) return 0;   // an atlas, a level of a bloom
            while (k && f->blit[k - 1u].base != b->tex) k--;
            if (!k) return 0;                                                         // nobody has made it in this frame
            i = k - 1u;
            continue;
        }
        if (!steps || b->x > 1 || b->y > 1 || b->x < -1 || b->y < -1 || b->w + 4 < (int)f->pic_w || b->h + 4 < (int)f->pic_h) return 0;
        while (k && !f->blit[k - 1u].scene) k--;
        if (!k) return 0;
        i = k - 1u;
    }
    return 0;
}
// what one frame says. 0 nothing, 1 xy / wh (wh 0: the whole picture)
static int sr_read(const pm4_frame_t *f, uint32_t *xy, uint32_t *wh)
{
    for (uint32_t i = 0; i < f->nblit && i < PM4_MAX_BLIT; i++) {
        const pm4_blit_t *s = NULL;
        float r[4];
        if (!f->blit[i].disp || !sr_follow(f, i, r, &s)) continue;   // the first one that leads to the scene: a HUD of its own comes on top of it
        const int x = (int)(r[0] + .5f), y = (int)(r[1] + .5f), w = (int)(r[2] + .5f), h = (int)(r[3] + .5f);
        if (w + 4 >= (int)f->pic_w && h + 4 >= (int)f->pic_h) { *xy = *wh = 0; return 1; }
        const int ex = 2 * x + w - (int)f->pic_w, ey = 2 * y + h - (int)f->pic_h;
        const uint64_t p = (uint64_t)w * s->tex_h, q = (uint64_t)h * s->tex_w;
        if (r[0] < 0.f || r[1] < 0.f || ex > 4 || ex < -4 || ey > 4 || ey < -4 || (p > q ? p - q : q - p) * 50u > q) continue;
        if (w * 10 < (int)f->pic_w * 6 || h * 10 < (int)f->pic_h * 6) continue;
        *xy = (uint32_t)x << 16 | (uint32_t)y; *wh = (uint32_t)w << 16 | (uint32_t)h;
        return 1;
    }
    return 0;
}
// what one frame says of that: 1 = the only way from the display to the scene puts it into the corner at its own size, 2 = one fills the screen, 0 nothing.
// A second scene beside it is a split screen: nothing. g_sr_via: there is a target in between, and the step that reads that one may enlarge by the corners
// of its texture, which nobody sees here
static int g_sr_via;
static int sr_corner(const pm4_frame_t *f)
{
    int small = 0, beside = 0;
    g_sr_via = 0;
    for (uint32_t i = 0; i < f->nblit && i < PM4_MAX_BLIT; i++) {
        const pm4_blit_t *s = NULL;
        float r[4];
        if (!f->blit[i].disp || !sr_follow(f, i, r, &s)) continue;
        const int x = (int)(r[0] + (r[0] < 0.f ? -.5f : .5f)), y = (int)(r[1] + (r[1] < 0.f ? -.5f : .5f)), w = (int)(r[2] + .5f), h = (int)(r[3] + .5f);
        if (w + 4 >= (int)f->pic_w && h + 4 >= (int)f->pic_h) return 2;
        const int dw = w - (int)s->tex_w, dh = h - (int)s->tex_h;
        beside |= x > 1 || y > 1;
        if (x > 1 || x < -1 || y > 1 || y < -1 || dw > 2 || dw < -2 || dh > 2 || dh < -2 || w * 10 >= (int)f->pic_w * 9 || h * 10 >= (int)f->pic_h * 9) continue;
        small = 1;
        g_sr_via |= s != &f->blit[i];
    }
    return small && !beside;
}
static void sr_corner_look(const pm4_frame_t *f, int whole)   // three whole looks that agree; one that fills the screen ends it
{
    if (!g_sr_small.ask || g_sr_small.said == 2) return;
    const int c = sr_corner(f);
    g_sr_small.looks++;
    if (c == 2) { g_sr_small.n = 0; g_sr_small.said = 2; }
    else if (c == 1 && whole) {
        g_sr_small.via |= g_sr_via;
        if (++g_sr_small.n >= SR_NEED) g_sr_small.said = 1;
    }
}
