// osd_game.h: the upper line of the DETAIL counter: what the game itself makes, at what size it draws its scene, and what enlarges it.
//   GAME 30 · 980P → 1080P          the game draws smaller and enlarges the picture by itself: how, nobody has told us
//   GAME 40 · 720P → 1080P SHARP    our Upscaling at work, with its filter
//   GAME 30 · 1080P                 no difference
//   GAME 30                         the size has not been measured: no line for what is not known
// The size is that of the target with the most depth tested draws (gv.c gv_scene_target), from the scanner or, once that rests, from one
// frame every OGL_LOOK_US (gvlook.h, io thread), and only while DETAIL is on the screen.
#pragma once
#define OSD_GAME_LINE 1         // a host harness that cuts the counter out of main.c does without it
#include <stdint.h>
#include <stdio.h>

/* osd game line core (tools/tests/test_osd_game.py) */
#define OGL_LOOK_US  5000000u   // one frame is looked at so often
#define OGL_FLIPS    900u       // not before (as RM_FLIPS of render_mode.h)
#define OGL_DRAWS    64u        // depth tested draws that make a scene: a menu with one turning thing in it says nothing
#define OGL_GLYPHS   29         // as wide as "PERFORMANCE X4 120HZ · 10.2 MS", the longest line below it
enum { OGL_GAME, OGL_SOFT, OGL_SHARP };   // who enlarges: the game (or nobody), our filter

typedef struct { uint32_t scans, mode, wh, none; } OglSize;   // io thread: frames seen at the last change; the render mode then; what is shown; frames without a scene since
// Every io turn that DETAIL is on. scans, w, h, zdraws: gv_target_scans, gv_scene_target. mode: the render mode of now. Returns width << 16 | height, 0 = not known
static inline uint32_t ogl_size(OglSize *s, uint32_t scans, uint32_t w, uint32_t h, uint32_t zdraws, uint32_t mode)
{
    if (mode != s->mode) { s->mode = mode; s->scans = scans; s->wh = 0; }   // another size was asked for: the old frames do not count
    if (scans == s->scans) return s->wh;
    s->scans = scans;
    if (zdraws >= OGL_DRAWS && w >= 320u && h >= 180u && w <= 0x7FFFu && h <= 0x7FFFu) { s->wh = w << 16 | h; s->none = 0; }
    else if (++s->none >= 2u) s->wh = 0;   // a film or a flat menu: the size of the game before it is not that of now
    return s->wh;
}
static inline void ogl_dim(char *b, size_t n, uint32_t w, uint32_t h)   // 16:9 by its height, as everybody calls it
{
    const uint32_t a = w * 9u, c = h * 16u;
    if ((a > c ? a - c : c - a) <= 16u * 9u) snprintf(b, n, "%uP", (unsigned)h); else snprintf(b, n, "%uX%u", (unsigned)w, (unsigned)h);
}
// own_x10: the game's own frames, 0 = they are the ones shown. scene: width << 16 | height, 0 = not known. ow x oh: the picture the game shows
static inline void ogl_line(char *out, size_t cap, uint32_t own_x10, uint32_t scene, uint32_t ow, uint32_t oh, int by)
{
    char g[16] = "", a[16] = "", z[16] = "";
    const uint32_t w = scene >> 16, h = scene & 0xFFFFu;
    if (own_x10) snprintf(g, sizeof(g), "GAME %u", (unsigned)(own_x10 + 5u) / 10u);
    if (scene) ogl_dim(a, sizeof(a), w, h);
    if (scene && !(w + 16u - ow <= 32u && h + 16u - oh <= 32u)) ogl_dim(z, sizeof(z), ow, oh);
    const char *f = !z[0] || by == OGL_GAME ? "" : by == OGL_SHARP ? " SHARP" : " SOFT";
    const int len = (int)strlen(g) + (g[0] && a[0] ? 3 : 0) + (int)strlen(a) + (z[0] ? 3 + (int)strlen(z) : 0);
    if (len + (int)strlen(f) > OGL_GLYPHS) f = "";
    if (len > OGL_GLYPHS) z[0] = 0;        // two sizes that are not 16:9: the game's own is the one nobody else says
    snprintf(out, cap, "%s%s%s%s%s%s", g, g[0] && a[0] ? " \xc2\xb7 " : "", a, z[0] ? " \xe2\x86\x92 " : "", z, f);
}
/* end osd game line core */
