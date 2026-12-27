// Game icons are kept in memory for the whole session, one per game. A 512x512 icon is 1 MB as RGBA, so a library of
// several hundred games can use up the app's memory before the first screen (public issue #54).
#pragma once
#include <stdint.h>
#include <stdlib.h>

// Longest side kept, in pixels. The large view draws an icon at 460, so 256 looks softer there: only a library whose
// icons already take ICON_FULL_BYTES gets it. 512 games then need 200 MB, and that is ICON_MAX_BYTES: a title after it is
// drawn with the placeholder, so a longer list needs no more icon memory than 512 games did.
#define ICON_FULL 512
#define ICON_SMALL 256
#define ICON_FULL_BYTES (96u << 20)
#define ICON_MAX_BYTES (200u << 20)
static int icon_side(size_t held) { return held < ICON_FULL_BYTES ? ICON_FULL : ICON_SMALL; }
static int icon_room(size_t held) { return held + (size_t)ICON_SMALL * ICON_SMALL * 4 <= ICON_MAX_BYTES; }

// Takes a malloc'ed RGBA8 picture and returns it with the longest side at most keep (area average).
// The input is freed when a smaller copy is returned. Without memory for the copy the input comes back unchanged.
static unsigned char *icon_fit(unsigned char *src, int *w, int *h, int keep)
{
    const int sw = *w, sh = *h, side = sw > sh ? sw : sh;
    if (!src || sw <= 0 || sh <= 0 || side <= keep) return src;
    int dw = (int)((int64_t)sw * keep / side), dh = (int)((int64_t)sh * keep / side);
    if (dw < 1) dw = 1;
    if (dh < 1) dh = 1;
    unsigned char *dst = malloc((size_t)dw * dh * 4);
    if (!dst) return src;
    for (int y = 0; y < dh; y++) {
        const int y0 = (int)((int64_t)y * sh / dh), y1 = (int)((int64_t)(y + 1) * sh / dh);
        for (int x = 0; x < dw; x++) {
            const int x0 = (int)((int64_t)x * sw / dw), x1 = (int)((int64_t)(x + 1) * sw / dw);
            uint64_t s[4] = { 0, 0, 0, 0 };
            for (int j = y0; j < y1; j++) {
                const unsigned char *p = src + ((size_t)j * sw + x0) * 4;
                for (int i = x0; i < x1; i++, p += 4) for (int k = 0; k < 4; k++) s[k] += p[k];
            }
            const uint64_t n = (uint64_t)(y1 - y0) * (x1 - x0);
            for (int k = 0; k < 4; k++) dst[((size_t)y * dw + x) * 4 + k] = (unsigned char)((s[k] + n / 2) / n);
        }
    }
    free(src);
    *w = dw; *h = dh;
    return dst;
}

// Fits a decoded icon and adds it to *held. NULL (the picture is freed) when it would pass ICON_MAX_BYTES.
static unsigned char *icon_take(unsigned char *src, int *w, int *h, size_t *held)
{
    unsigned char *img = icon_fit(src, w, h, icon_side(*held));
    const size_t n = (size_t)*w * *h * 4;
    if (img && *held + n > ICON_MAX_BYTES) { free(img); return NULL; }
    if (img) *held += n;
    return img;
}
