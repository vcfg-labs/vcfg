// New Year theme (overlay/season.h): the falling snow of the app. Integers only, no memory of its own but NySnow, no calls: main.c does the flips.
//
// back = the finished picture (app_draw), never written here. fb = a display buffer: only written, never read (its memory is uncached, reads are slow).
// There are two display buffers, and a flake lies in each at another place. So each buffer has its own list of boxes: a step puts the picture back
// in the boxes of the buffer it draws into, then draws the flakes at their new places. Nothing else of the 8 MB is touched.
// A full redraw goes into one buffer only. The other one gets the picture in NY_BANDS parts, one for each turn of the loop, so that no turn is long.
// Where flakes may be: a pixel is painted only while the picture has the plain background there, and a flake melts away before it comes near
// anything else (free: the map of 8x8 squares that are nothing but background), so no text ever stands on snow.
#pragma once
#include <stdint.h>

enum { NY_W = 1920, NY_H = 1080, NY_FLAKES = 70, NY_CELL = 8, NY_BANDS = 9, NY_BAND = NY_H / NY_BANDS, NY_R = 7, NY_FADE = 8 };

// The background is a calm gradient, the same for app_draw and for the snow
static inline uint32_t ny_bg(int dark, int y)
{
    static const uint8_t k[2][2][3] = { { { 0xCF, 0xDF, 0xEE }, { 0xE3, 0xED, 0xF6 } }, { { 0x0A, 0x10, 0x26 }, { 0x13, 0x21, 0x42 } } };
    uint32_t c = 0xFF;
    if (y < 0) y = 0;
    if (y >= NY_H) y = NY_H - 1;
    for (int i = 0; i < 3; i++) c = c << 8 | (uint32_t)((k[dark][0][i] * (NY_H - 1 - y) + k[dark][1][i] * y) / (NY_H - 1));
    return c;
}
static inline uint32_t ny_hash(uint32_t v) { v ^= v >> 16; v *= 0x45D9F3Bu; v ^= v >> 16; v *= 0x45D9F3Bu; return v ^ v >> 16; }

typedef struct { int32_t x, y; int fade; uint32_t lap; } NyFlake;   // x, y in 1/16 pixel
typedef struct { int16_t x, y, w, h; } NyBox;
typedef struct {
    int dark, row;                                                   // row: lines of the other buffer that already have the picture
    uint32_t t;
    NyFlake f[NY_FLAKES];
    NyBox box[2][NY_FLAKES];
    uint8_t free_[NY_H / NY_CELL][NY_W / NY_CELL];
} NySnow;

static void ny_place(NySnow *s, int i)                               // a flake's column for its next fall
{
    NyFlake *f = &s->f[i];
    f->x = (int32_t)(ny_hash((uint32_t)i * 977u + f->lap * 131u + 5u) % (uint32_t)(NY_W * 16));
}
static void ny_start(NySnow *s)
{
    for (int i = 0; i < NY_FLAKES; i++) {
        s->f[i].lap = 0; s->f[i].fade = NY_FADE;
        s->f[i].y = (int32_t)(ny_hash((uint32_t)i * 7919u + 11u) % (uint32_t)((NY_H + 2 * NY_R) * 16)) - NY_R * 16;
        ny_place(s, i);
        s->box[0][i] = s->box[1][i] = (NyBox){ 0, 0, 0, 0 };
    }
    s->t = 0; s->row = 0;
}
static int ny_size(int i) { return i % 8 == 0 ? 2 : i % 8 < 4 ? 1 : 0; }     // 0 small and far, 1, 2 near
static int ny_wave(uint32_t p)                                        // a soft wave, -64..64, 256 steps long
{
    const int v = (int)(p & 127u), a = v * (128 - v) / 64;
    return p & 128u ? -a : a;
}
static void ny_move(NySnow *s)
{
    static const int fall[3] = { 13, 19, 27 };                        // 1/16 pixel a step: 24, 36 and 51 pixels a second
    s->t++;
    for (int i = 0; i < NY_FLAKES; i++) {
        NyFlake *f = &s->f[i];
        f->y += fall[ny_size(i)] + i % 5;
        if (f->y >= (NY_H + NY_R) * 16) { f->y = -NY_R * 16; f->lap++; ny_place(s, i); }
    }
}
static int ny_x(const NySnow *s, int i) { return s->f[i].x + ny_wave(s->t / (2u + (uint32_t)i % 3u) + (uint32_t)i * 37u) * (6 + i % 7) / 4; }

// One flake into fb at (x16, y16): a soft disc. Returns the pixels looked at, and the box it covers.
static int ny_draw(uint32_t *fb, const uint32_t *back, int dark, int size, int x16, int y16, int fade, NyBox *b)
{
    static const int rad[3] = { 34, 56, 88 }, strong[2][3] = { { 170, 225, 255 }, { 95, 145, 205 } };   // radius in 1/16 pixel; opacity: the far ones are pale
    const int r = rad[size], r2 = r * r, full = strong[dark][size] * fade / NY_FADE;
    int x0 = (x16 - r) >> 4, y0 = (y16 - r) >> 4, x1 = ((x16 + r) >> 4) + 1, y1 = ((y16 + r) >> 4) + 1;
    if (x0 < 0) x0 = 0;
    if (y0 < 0) y0 = 0;
    if (x1 > NY_W) x1 = NY_W;
    if (y1 > NY_H) y1 = NY_H;
    *b = (NyBox){ 0, 0, 0, 0 };
    if (x0 >= x1 || y0 >= y1 || full <= 0) return 0;
    *b = (NyBox){ (int16_t)x0, (int16_t)y0, (int16_t)(x1 - x0), (int16_t)(y1 - y0) };
    for (int y = y0; y < y1; y++) {
        const uint32_t bg = ny_bg(dark, y), *q = back + (size_t)y * NY_W;
        uint32_t *p = fb + (size_t)y * NY_W;
        const int dy = y * 16 + 8 - y16;
        for (int x = x0; x < x1; x++) {
            const int dx = x * 16 + 8 - x16, in = r2 - dx * dx - dy * dy;
            if (in <= 0 || q[x] != bg) continue;                      // only where the picture is plain background
            int a = in * 512 / r2; if (a > 256) a = 256;              // solid to 0.7 of the radius, then soft
            a = a * full / 256;
            uint32_t o = 0xFF000000u;
            for (int k = 0; k < 24; k += 8) { const int c = (int)(bg >> k & 255u); o |= (uint32_t)(c + (255 - c) * a / 255) << k; }
            p[x] = o;
        }
    }
    return (x1 - x0) * (y1 - y0);
}
// 1 = the picture is nothing but background around the flake, and as far below as ny_step looks
static int ny_clear(const NySnow *s, const uint32_t *back, int x16, int y16)
{
    const int cx = x16 >> 4, cy = y16 >> 4, m = 20;
    for (int y = cy - 12; y <= cy + 30; y += 2) {
        if (y < 0 || y >= NY_H) continue;
        const uint32_t bg = ny_bg(s->dark, y), *q = back + (size_t)y * NY_W;
        for (int x = cx - m; x <= cx + m; x += 2) if (x >= 0 && x < NY_W && q[x] != bg) return 0;
    }
    return 1;
}
// The whole picture has just been copied into buffer n: the flakes stay where they were, but not where the new picture has something.
static void ny_full(NySnow *s, uint32_t *fb, const uint32_t *back, int n, int dark)
{
    s->dark = dark; s->row = 0;
    for (int i = 0; i < NY_FLAKES; i++) {
        const int x = ny_x(s, i), y = s->f[i].y;
        if (!ny_clear(s, back, x, y)) s->f[i].fade = 0;
        ny_draw(fb, back, dark, ny_size(i), x, y, s->f[i].fade, &s->box[n][i]);
    }
}
// The next part of the picture into the other buffer, and the map of the free squares with it. 1 = work done, 0 = both buffers have it all.
static int ny_band(NySnow *s, uint32_t *fb, const uint32_t *back, int n)
{
    if (s->row >= NY_H) return 0;
    if (!s->row) for (int i = 0; i < NY_FLAKES; i++) s->box[n][i] = (NyBox){ 0, 0, 0, 0 };
    for (int y = s->row; y < s->row + NY_BAND; y++) {
        const uint32_t bg = ny_bg(s->dark, y), *q = back + (size_t)y * NY_W;
        uint32_t *p = fb + (size_t)y * NY_W;
        uint8_t *m = s->free_[y / NY_CELL];
        for (int c = 0; c < NY_W / NY_CELL; c++, q += NY_CELL, p += NY_CELL) {
            uint32_t d = 0;
            for (int k = 0; k < NY_CELL; k++) { d |= q[k] ^ bg; p[k] = q[k]; }
            m[c] = (uint8_t)((y % NY_CELL ? m[c] : 1) & !d);
        }
    }
    s->row += NY_BAND;
    return 1;
}
// One step into buffer n, which nobody shows now. Both buffers have the picture (ny_band returned 0). Returns the pixels touched.
static int ny_step(NySnow *s, uint32_t *fb, const uint32_t *back, int n)
{
    int px = 0;
    for (int i = 0; i < NY_FLAKES; i++) {
        const NyBox *b = &s->box[n][i];
        for (int y = b->y; y < b->y + b->h; y++) for (int x = b->x; x < b->x + b->w; x++) fb[(size_t)y * NY_W + x] = back[(size_t)y * NY_W + x];
        px += b->w * b->h;
    }
    ny_move(s);
    for (int i = 0; i < NY_FLAKES; i++) {
        NyFlake *f = &s->f[i];
        const int x16 = ny_x(s, i), cx = x16 >> 4, cy = f->y >> 4;
        int ok = 1;
        for (int y = (cy - 8) / NY_CELL; ok && y <= (cy + 26) / NY_CELL; y++) for (int x = (cx - 20) / NY_CELL; x <= (cx + 20) / NY_CELL; x++)   // 26 pixels ahead: time to melt; 20 beside: a flake is no full stop
            if (y >= 0 && y < NY_H / NY_CELL && x >= 0 && x < NY_W / NY_CELL && !s->free_[y][x]) { ok = 0; break; }
        if (ok) { if (f->fade < NY_FADE) f->fade++; } else if (f->fade) f->fade--;
        px += ny_draw(fb, back, s->dark, ny_size(i), x16, f->y, f->fade, &s->box[n][i]);
    }
    return px;
}
