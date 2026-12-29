// New Year theme (overlay/season.h): colours and decoration of the app's screens. Included once, by app.c, behind its colours and theme_of().
// app.c goes on drawing its own layout with its own names: they are redefined below, so its code has no other change.
//   colours        CREAM INK RED YEL BLUE k_card theme_of() and the few literal ones (ny_col): the festive ones, dark and light
//   fill_rect      the background becomes the gradient with the garland; the logo gets snow; the pixel strip gets presents and firs
//   fill_round     snow lies on every big panel (all of them, and nothing else, have the radius 22)
//   draw_text      red, green and white text gets the shade that can be read on what is under it; draw_button: the same for gold
//   dashed_rect, stroke_rect   the snow of a panel lies on top of its frame
#pragma once
#include "newyear_snow.h"

#undef CREAM
#undef INK
#undef RED
#undef YEL
#undef BLUE
#undef DIM
#define CREAM 0xFFF4F9FDu   // snow
#define INK   0xFF0B1020u   // night
#define RED   0xFFE84C50u   // bauble red
#define YEL   0xFFF4C551u   // garland gold
#define BLUE  0xFF58BC8Cu   // fir green: what was blue is green now, "good" and "on" with it
#define DIM   0xFF44546Du
static const uint32_t ny_card[sizeof(k_card) / sizeof(k_card[0])] = { YEL, BLUE, RED, CREAM };
#define k_card ny_card

static int ny_dark = 1;   // the theme of the picture that is being drawn
static Theme ny_theme(const App *a)
{
    ny_dark = a->dark_theme != 0;
    if (ny_dark) return (Theme){ ny_bg(1, 0), 0xFF192850u, 0xFF141F3Eu, 0xFFF6F2E8u, 0xFFA3B2D0u, 0xFF33457Au, YEL, INK, 0xFF16244Au, 0xFFF6F2E8u, 0xFF21346Au };
    return (Theme){ ny_bg(0, 0), 0xFFFBFDFFu, CREAM, INK, DIM, 0xFF9DB4CBu, 0xFF17573Du, CREAM, 0xFF134632u, CREAM, YEL };
}
#define theme_of(a) ny_theme(a)

static uint32_t ny_col(uint32_t c)   // the colours app.c writes as numbers
{
    switch (c) {
    case 0xFF1F2430u: return 0xFF21346Au;                 // the chosen card
    case 0xFF282D3Au: return 0xFF33457Au;                 // OFF
    case 0xFF11141Bu: return 0xFF111B38u;                 // boxes in a panel, dark
    case 0xFFE4E2DAu: return 0xFFE4EEF7u;                 // and light
    default: return c;
    }
}
static int ny_luma(uint32_t c)       // relative luminance, 0..1000 (gamma 2 instead of sRGB's: near enough to choose a shade)
{
    const int r = (int)(c >> 16 & 255u), g = (int)(c >> 8 & 255u), b = (int)(c & 255u);
    return (213 * r * r + 715 * g * g + 72 * b * b) / 65025;
}
static uint32_t ny_text_col(uint32_t c, uint32_t under)
{
    const int l = ny_luma(under), mid = l >= 130 && l < 700;
    if (c == RED) return l < 130 ? 0xFFFF8580u : mid ? INK : 0xFFA91C28u;
    if (c == BLUE) return l < 130 ? BLUE : mid ? INK : 0xFF17633Fu;
    if (c == CREAM && mid) return INK;
    return c;
}
static void ny_draw_button(Canvas *c, int kind, int x, int cy, int size, uint32_t col)
{
    const uint32_t under = x >= 0 && x < c->w && cy >= 0 && cy < c->h ? c->px[(size_t)cy * c->pitch + x] : INK;
    draw_button(c, kind, x, cy, size, col == YEL && ny_luma(under) >= 130 ? INK : col);   // gold on snow or on red cannot be seen
}
static int ny_draw_text(Canvas *c, Face *f, int x, int base, const char *s, uint32_t col, int tracking)
{
    const int px = x < 0 ? 0 : x >= c->w ? c->w - 1 : x, py = base < 0 ? 0 : base >= c->h ? c->h - 1 : base;
    return draw_text(c, f, x, base, s, ny_text_col(col, c->px[(size_t)py * c->pitch + px]), tracking);
}

// ---- snow that lies ----
// Hills, in 1/16 pixel: arcs of 60 to 187 pixels, up to `high` pixels
static int ny_hill(int x, uint32_t seed, int high)
{
    int at = -(int)(ny_hash(seed) % 90u), n = 0;
    for (;;) {
        const uint32_t h = ny_hash(seed + 31u * (uint32_t)++n);
        const int w = 60 + (int)(h % 128u);
        if (x < at + w) { const int t = x - at; return (int)(4 * t * (w - t) / w * (high * 16 / 2 + (int)(h >> 9) % (high * 16 / 2 + 1)) / w); }
        at += w;
    }
}
static void ny_dot(Canvas *c, int x, int y, uint32_t rgb, int a) { fill_rect(c, x, y, 1, 1, (uint32_t)a << 24 | (rgb & 0xFFFFFFu)); }
// Snow along the top edge y of something that is w wide with corners of radius r: up to `up` pixels above the edge, up to `down` below it
static void ny_cap(Canvas *c, int x, int y, int w, int r, int up, int down)
{
    const uint32_t snow = ny_dark ? 0xFFEAF2FBu : 0xFFFFFFFFu, shade = ny_dark ? 0xFFB4C8E4u : 0xFFBDD2E6u, seed = (uint32_t)(x * 7 + y * 131 + w);
    const int in = r / 3;                                         // begins where the corner is no longer steep
    for (int i = in; i < w - in; i++) {
        const int e = i < w - 1 - i ? i : w - 1 - i;              // distance to the nearer end
        int drop = 0;                                             // the corner's edge is lower
        if (e < r) while (drop < r && (r - e) * (r - e) + (r - drop) * (r - drop) > r * r) drop++;
        const int soft = e < 30 ? (e - in) * 16 / (30 - in) : 16; // thin at the ends
        const int hi = (40 + ny_hill(i, seed, up - 3)) * soft / 16, lo = (28 + ny_hill(i, seed + 77u, down - 2)) * soft / 16;
        const int top = y + drop, a = top - hi / 16, b = top + lo / 16;
        if (b - a < 2) continue;
        ny_dot(c, x + i, a - 1, snow, hi % 16 * 15);
        fill_rect(c, x + i, a, 1, b - a, snow);
        if (b - a > 4) fill_rect(c, x + i, b - 2, 1, 2, shade);
        ny_dot(c, x + i, b, shade, lo % 16 * 15);
    }
}

// ---- the garland along the upper edge of the screen ----
static void ny_ball(Canvas *c, int x, int y, int r, uint32_t col) { fill_round(c, x - r, y - r, 2 * r, 2 * r, r, col); }
static void ny_garland(Canvas *c)
{
    static const uint32_t lamp[4] = { YEL, RED, BLUE, 0xFF8CC8F2u };
    const uint32_t wire = ny_dark ? 0xFF3F6B5Cu : 0xFF17573Du;
    const int span = 240, sag = 22, y0 = 6;
    for (int x = 0; x < c->w; x++) {
        const int t = x % span, y16 = y0 * 16 + 4 * sag * 16 * t / span * (span - t) / span, y = y16 / 16;
        ny_dot(c, x, y, wire, 255 - y16 % 16 * 15); fill_rect(c, x, y + 1, 1, 1, wire); ny_dot(c, x, y + 2, wire, y16 % 16 * 15);
    }
    for (int x = 24, n = 0; x < c->w; x += 48, n++) {
        const int t = x % span, y = y0 + 4 * sag * t / span * (span - t) / span + 11;
        const uint32_t col = lamp[n % 4];
        if (ny_dark) { ny_ball(c, x, y, 15, 0x12000000u | (col & 0xFFFFFFu)); ny_ball(c, x, y, 10, 0x28000000u | (col & 0xFFFFFFu)); }
        fill_rect(c, x - 2, y - 9, 5, 5, wire);
        ny_ball(c, x, y, 6, col);
        ny_ball(c, x - 2, y - 2, 2, 0x90FFFFFFu);
    }
}

// ---- the pixel strip at the bottom: presents and firs of 6 x 6 squares on snow ----
static void ny_cell(Canvas *c, int x, int y, int s, uint32_t col)
{
    static const char fir[7][7] = { "..oo..", "..##..", ".o##o.", ".####.", "o####o", "######", "..==.." }, box[7][7] = { ".r..r.", "..rr..", "##rr##", "##rr##", "rrrrrr", "##rr##", "##rr##" };
    if (y >= c->h - s) {   // the lower row: snow
        const uint32_t snow = ny_dark ? 0xFFE3EDF8u : 0xFFFFFFFFu, deep = ny_dark ? 0xFFB9CCE6u : 0xFFC9DBEBu;
        for (int i = 0; i < s; i++) {
            const int h = 32 + ny_hill(x + i, 2026u, 7), d = 14 + ny_hill(x + i, 5u, 9) / 16;
            ny_dot(c, x + i, y - h / 16 - 1, snow, h % 16 * 15);
            fill_rect(c, x + i, y - h / 16, 1, s + h / 16, snow);
            fill_rect(c, x + i, y + d, 1, s - d, deep);
        }
        return;
    }
    const uint32_t body = col == BLUE ? (ny_dark ? 0xFF2F8F66u : 0xFF1F7A54u) : col, trim = col == BLUE ? 0xFFF4F9FDu : col == RED ? YEL : RED;
    for (int j = 0; j < 7; j++) for (int i = 0; i < 6; i++) {
        const char k = col == BLUE ? fir[j][i] : box[j][i];
        if (k != '.') fill_rect(c, x + i * 6, y - 8 + j * 6, 6, 6, k == '#' ? body : k == '=' ? 0xFF7A4B32u : trim);
    }
}

static void ny_fill_rect(Canvas *c, int x, int y, int w, int h, uint32_t col)
{
    if (!x && !y && w == c->w && h == c->h) {
        for (int j = 0; j < h; j++) fill_rect(c, 0, j, w, 1, ny_bg(ny_dark, j));
        ny_garland(c);
    } else if (w == 36 && h == 36) ny_cell(c, x, y, 36, col);
    else {
        fill_rect(c, x, y, w, h, ny_col(col));
        if (col == RED && h > 100) ny_cap(c, x, y, w, 0, 11, 8);   // the plate of the logo
    }
}
static void ny_fill_round(Canvas *c, int x, int y, int w, int h, int r, uint32_t col)
{
    fill_round(c, x, y, w, h, r, ny_col(col));
    if (r == 22) ny_cap(c, x, y, w, r, 12, 9);
}
static void ny_dashed_rect(Canvas *c, int x, int y, int w, int h, int t, int dash, uint32_t col)
{
    dashed_rect(c, x, y, w, h, t, dash, col);
    ny_cap(c, x, y, w, 22, 12, 9);   // on top of the dashes
}
static void ny_stroke_rect(Canvas *c, int x, int y, int w, int h, int t, uint32_t col)
{
    stroke_rect(c, x, y, w, h, t, col);
    if (t == 3 && w > 300) ny_cap(c, x, y, w, 22, 12, 9);          // the frame of a big panel
}
#define draw_text ny_draw_text
#define draw_button ny_draw_button
#define stroke_rect ny_stroke_rect
#define fill_rect ny_fill_rect
#define fill_round ny_fill_round
#define dashed_rect ny_dashed_rect
