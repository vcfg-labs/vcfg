// VCFG in-game overlay renderer (see vov.h). Layout follows the approved in-game menu design.
#include "vov.h"
#include "vov_fonts.h"
#include "season.h"

// Palette: 0 transparent, 1..7 solid colours, 16.. text blends (16 coverage levels per fg/bg pair).
enum { C_NONE, C_CREAM, C_INK, C_YELLOW, C_RED, C_BLUE, C_GREY, C_SEL, C_N };
static const uint32_t k_rgb[C_N] = { 0, 0xefeee8, 0x0b0b0b, 0xf5d23a, 0xf2502e, 0x4f86e6, 0x8c8a82, 0xe2e0d6 };
#if VCFG_NEW_YEAR
#include "newyear_menu.h"   // k_rgb means the table of what is drawn: the menu's festive one, or the one above for the counter
#endif

typedef struct { uint8_t *pix; uint32_t *pal; unsigned w, h; int npairs; uint8_t pf[15], pb[15]; } Canvas;

static uint8_t *g_mem;
static unsigned g_cnt_w[2];            // the widest counter so far: SMALL, DETAIL
static size_t g_buf_sz = VOV_BUF_SZ;   // bytes per buffer
static unsigned g_nbuf = VOV_NBUF, g_max_h = VOV_MAX_H;
static int g_cur;                 // buffer drawn last
static uint32_t g_hash[VOV_NBUF]; // content hash per buffer (0 = empty)
static uint32_t g_used[VOV_NBUF]; // pick() tick of the last use per buffer (least recently used is redrawn)
static uint32_t g_tick;

static void bset(void *d, int v, size_t n) { uint8_t *p = (uint8_t *)d; while (n--) *p++ = (uint8_t)v; }
static size_t slen(const char *s) { size_t n = 0; while (s[n]) n++; return n; }

// osd8 writes byte 0 of an entry to component 0 of the picture. Most VideoOut formats keep blue there (A8R8G8B8 0x80000000, the 10-bit
// A2R10G10B10 0x88000000 / 0x88060000 / 0x88740000): an entry is B, G, R, A. The 0x2200 ones (A8B8G8R8 0x80002200) keep red there: R, G, B, A.
#define VOV_FMT_PQ(f)      ((f) == 0x88740000u)
#define VOV_FMT_RED_LOW(f) (((f) & 0xFF00u) == 0x2200u)
static uint32_t g_fmt_want;       // the game's thread (RegisterBuffers) writes it, the drawing thread takes it (fmt_sync)
static int g_hdr, g_red_low;      // what the bitmaps are drawn for
// ---- HDR10 output (scanout 0x88740000: BT.2020 primaries, PQ): palette colours are re-encoded on the CPU ----
static float vf_log2(float x)          // x > 0; ~1e-4 accuracy is plenty for 8-bit palette entries
{
    union { float f; uint32_t u; } v = { x };
    float e = (float)((int)((v.u >> 23) & 255) - 127);
    v.u = (v.u & 0x007FFFFFu) | 0x3F800000u;                        // mantissa in [1, 2)
    float m = v.f, t = (m - 1.0f) / (m + 1.0f), t2 = t * t;
    return e + 2.8853900817779268f * t * (1.0f + t2 * (0.33333333f + t2 * (0.2f + t2 * (0.14285714f + t2 * 0.11111111f))));
}
static float vf_exp2(float x)
{
    if (x < -126.0f) return 0.0f;
    if (x > 127.0f) x = 127.0f;
    int i = (int)x; if ((float)i > x) i--;
    float f = x - (float)i, p = 1.0f, term = 1.0f;
    for (int k = 1; k < 9; k++) { term *= f * 0.69314718f / (float)k; p += term; }
    union { float f; uint32_t u; } v; v.u = (uint32_t)(i + 127) << 23;
    return p * v.f;
}
static float vf_pow(float b, float e) { return b <= 0.0f ? 0.0f : vf_exp2(e * vf_log2(b)); }
static float srgb_to_lin(float c) { return c <= 0.04045f ? c / 12.92f : vf_pow((c + 0.055f) / 1.055f, 2.4f); }
static float pq_encode(float nits)
{
    float y = vf_pow(nits / 10000.0f, 0.1593017578125f);
    return vf_pow((0.8359375f + 18.8515625f * y) / (1.0f + 18.6875f * y), 78.84375f);
}
static uint32_t to_hdr(uint32_t rgb)   // sRGB (BT.709) -> BT.2020 linear, UI white at 203 nits -> PQ
{
    float r = srgb_to_lin((float)(rgb >> 16 & 255) / 255.0f), g = srgb_to_lin((float)(rgb >> 8 & 255) / 255.0f),
          b = srgb_to_lin((float)(rgb & 255) / 255.0f);
    float o[3] = { 0.6274f * r + 0.3293f * g + 0.0433f * b, 0.0691f * r + 0.9195f * g + 0.0114f * b,
                   0.0164f * r + 0.0880f * g + 0.8956f * b };
    uint32_t out = 0;
    for (int k = 0; k < 3; k++) {
        float v = pq_encode(o[k] * 203.0f) * 255.0f + 0.5f;
        unsigned u = v < 0.0f ? 0u : v > 255.0f ? 255u : (unsigned)v;
        out |= u << (16 - 8 * k);
    }
    return out;
}
void vov_set_format(uint32_t scanout_fmt) { __atomic_store_n(&g_fmt_want, scanout_fmt, __ATOMIC_RELEASE); }
static void fmt_sync(void)   // first thing in vov_menu / vov_counter: another colour coding draws every bitmap anew
{
    uint32_t f = __atomic_load_n(&g_fmt_want, __ATOMIC_ACQUIRE);
    if (VOV_FMT_PQ(f) == g_hdr && VOV_FMT_RED_LOW(f) == g_red_low) return;
    g_hdr = VOV_FMT_PQ(f); g_red_low = VOV_FMT_RED_LOW(f);
    for (unsigned i = 0; i < VOV_NBUF; i++) g_hash[i] = 0;
}

static uint32_t pack(uint32_t rgb, unsigned a)
{
    if (g_hdr) rgb = to_hdr(rgb);
    if (g_red_low) rgb = (rgb & 0x00FF00u) | (rgb >> 16 & 255u) | (rgb & 255u) << 16;
    return (rgb & 0xFFFFFFu) | (uint32_t)a << 24;
}

static uint32_t mix(uint32_t a, uint32_t b, unsigned t) // t 0..15
{
    uint32_t r = 0;
    for (int s = 0; s < 24; s += 8) {
        unsigned x = a >> s & 255, y = b >> s & 255;
        r |= ((x * (15 - t) + y * t + 7) / 15) << s;
    }
    return r;
}

// Drawing happens in CPU memory (g_scratch); vov_commit then writes only the bytes that differ into the GPU buffer,
// each straight to its final value. The GPU may be reading that buffer (one buffer on small memory), and it never
// sees a half-drawn state (a row filled but its text not drawn yet).
static uint32_t g_scratch_pal[256];
static uint8_t g_scratch_pix[VOV_W * VOV_MAX_H];
static void canvas_begin(Canvas *c, int buf, unsigned w, unsigned h)
{
    (void)buf;
    c->pal = g_scratch_pal; c->pix = g_scratch_pix; c->w = w; c->h = h; c->npairs = 0;
    bset(c->pal, 0, VOV_PAL_SZ);
    for (int i = 1; i < C_N; i++) c->pal[i] = pack(k_rgb[i], 255);
    bset(c->pix, C_NONE, (size_t)w * h);
}
static void vov_commit(const Canvas *c, int buf)
{
    uint8_t *base = g_mem + (size_t)buf * g_buf_sz;
    volatile uint32_t *pal = (volatile uint32_t *)base;
    for (int i = 0; i < 256; i++) if (pal[i] != c->pal[i]) pal[i] = c->pal[i];
    volatile uint64_t *d = (volatile uint64_t *)(base + VOV_PAL_SZ);
    const uint64_t *s = (const uint64_t *)c->pix;
    size_t n = ((size_t)c->w * c->h + 7) / 8;
    for (size_t i = 0; i < n; i++) if (d[i] != s[i]) d[i] = s[i];
}

static int pair(Canvas *c, int fg, int bg)
{
    for (int i = 0; i < c->npairs; i++) if (c->pf[i] == fg && c->pb[i] == bg) return i;
    if (c->npairs == 15) return 0;
    int i = c->npairs++; c->pf[i] = (uint8_t)fg; c->pb[i] = (uint8_t)bg;
    uint32_t ink = k_rgb[fg];
#if VCFG_NEW_YEAR
    ink = ny_ink(fg, bg);
#endif
    for (unsigned t = 0; t < 16; t++) c->pal[16 + i * 16 + t] = pack(mix(k_rgb[bg], ink, t), 255);
    return i;
}

static void rect(Canvas *c, int x, int y, int w, int h, int col)
{
    if (x < 0) { w += x; x = 0; } if (y < 0) { h += y; y = 0; }
    if (x + w > (int)c->w) w = (int)c->w - x; if (y + h > (int)c->h) h = (int)c->h - y;
    for (int j = 0; j < h; j++) bset(c->pix + (size_t)(y + j) * c->w + x, col, (size_t)(w > 0 ? w : 0));
}

static void frame(Canvas *c, int x, int y, int w, int h, int t, int col)
{
    rect(c, x, y, w, t, col); rect(c, x, y + h - t, w, t, col); rect(c, x, y, t, h, col); rect(c, x + w - t, y, t, h, col);
}

// Cuts rounded corners out of the rectangle [x, x+w) x [y, y+h) (the area outside the radius becomes transparent).
static void round_corners(Canvas *c, int x, int y, int w, int h, int r)
{
    for (int j = 0; j < r; j++) for (int i = 0; i < r; i++) {
        int dx = r - i, dy = r - j;
        if (dx * dx + dy * dy <= r * r) continue;
        int xs[2] = { x + i, x + w - 1 - i }, ys[2] = { y + j, y + h - 1 - j };
        for (int a = 0; a < 2; a++) for (int b = 0; b < 2; b++)
            if (xs[a] >= 0 && ys[b] >= 0 && xs[a] < (int)c->w && ys[b] < (int)c->h) c->pix[(size_t)ys[b] * c->w + xs[a]] = C_NONE;
    }
}

static const VovGlyph *glyph(const VovFont *f, int cp)
{
    for (int i = 0; i < f->n; i++) if (f->g[i].cp == cp) return &f->g[i];
    return 0;
}

static int next_cp(const char **ps)
{
    const uint8_t *s = (const uint8_t *)*ps;
    int cp = *s;
    if (!cp) return 0;
    s++;
    if (cp >= 0xF0) {
        if (!s[0] || !s[1] || !s[2]) { *ps = (const char *)s; return 0xFFFD; }
        cp = (cp & 7) << 18 | (s[0] & 63) << 12 | (s[1] & 63) << 6 | (s[2] & 63); s += 3;
    } else if (cp >= 0xE0) {
        if (!s[0] || !s[1]) { *ps = (const char *)s; return 0xFFFD; }
        cp = (cp & 15) << 12 | (s[0] & 63) << 6 | (s[1] & 63); s += 2;
    } else if (cp >= 0xC0) {
        if (!s[0]) { *ps = (const char *)s; return 0xFFFD; }
        cp = (cp & 31) << 6 | (s[0] & 63); s += 1;
    }
    *ps = (const char *)s; return cp;
}

static int text_w(const VovFont *f, const char *s, int track)
{
    int w = 0;
    while (*s) { const VovGlyph *g = glyph(f, next_cp(&s)); if (g) w += g->adv + track; }
    return w > 0 ? w - track : 0;
}

// Draws text with its baseline at y; bg is the colour under the text (for antialiasing). Returns the end x.
static int text(Canvas *c, const VovFont *f, int x, int y, const char *s, int fg, int bg, int track, int max_x)
{
    int base = 16 + pair(c, fg, bg) * 16;
    while (*s) {
        const VovGlyph *g = glyph(f, next_cp(&s));
        if (!g) continue;
        if (max_x && x + g->adv > max_x) break;
        const uint8_t *b = f->bits + g->off;
        for (int j = 0; j < g->h; j++) {
            int py = y + g->y + j; if (py < 0 || py >= (int)c->h) continue;
            for (int i = 0; i < g->w; i++) {
                int px = x + g->x + i; if (px < 0 || px >= (int)c->w) continue;
                unsigned v = b[j * g->w + i] >> 4;
                if (v) c->pix[(size_t)py * c->w + px] = (uint8_t)(base + v);
            }
        }
        x += g->adv + track;
    }
    return x;
}

static void fmt_x10(char *o, unsigned v, int frac)   // "60" or "24.1"
{
    char t[12]; int n = 0; unsigned w = v / 10;
    do { t[n++] = (char)('0' + w % 10); w /= 10; } while (w && n < 10);
    while (n) *o++ = t[--n];
    if (frac) { *o++ = '.'; *o++ = (char)('0' + v % 10); }
    *o = 0;
}

static uint32_t hash(const void *p, size_t n)
{
    const uint8_t *b = (const uint8_t *)p; uint32_t h = 2166136261u;
    while (n--) { h ^= *b++; h *= 16777619u; }
    return h ? h : 1;
}

static const uint8_t *g_last;
void vov_init(uint8_t *mem)
{
    g_cnt_w[0] = g_cnt_w[1] = 0;
    g_mem = mem; g_buf_sz = VOV_BUF_SZ; g_nbuf = VOV_NBUF; g_max_h = VOV_MAX_H; g_cur = 0; g_tick = 0; g_last = 0;
    for (unsigned i = 0; i < VOV_NBUF; i++) { g_hash[i] = 0; g_used[i] = 0; }
}
void vov_init_size(uint8_t *mem, size_t size)
{
    if (size >= VOV_MEM_SZ) { vov_init(mem); return; }
    vov_init(mem);
    if (size >= 2u * VOV_BUF_SZ) { g_nbuf = (unsigned)(size / VOV_BUF_SZ); return; }   // fewer full buffers (less margin against a deep queue)
    g_nbuf = 1; g_buf_sz = size;
    size_t h = (size - VOV_PAL_SZ) / VOV_W;
    g_max_h = (unsigned)(h > VOV_MAX_H ? VOV_MAX_H : h) & ~15u;
}
const uint8_t *vov_pal_ptr(void) { return g_last; }
const uint8_t *vov_pix_ptr(void) { return g_last ? g_last + VOV_PAL_SZ : 0; }

static int pick(uint32_t h)  // returns buffer to use; draws needed when its hash is 0 (a recycled, least recently used buffer)
{
    if (g_nbuf <= 1) { if (g_hash[g_cur] == h) return g_cur; g_hash[g_cur] = 0; return g_cur; }
    g_tick++;
    for (unsigned i = 0; i < g_nbuf; i++) if (g_hash[i] == h) { g_used[i] = g_tick; g_cur = (int)i; return g_cur; }
    unsigned v = 0;
    for (unsigned i = 1; i < g_nbuf; i++) if (g_used[i] < g_used[v]) v = i;
    g_cur = (int)v; g_hash[v] = 0; g_used[v] = g_tick; return g_cur;
}

// Small pixel mark from the launcher (top right of the header).
static void mark(Canvas *c, int x, int y, int s)
{
    rect(c, x, y, s, s, C_RED); rect(c, x + s, y, s, s, C_INK); rect(c, x + 3 * s, y, s, s, C_RED);
    rect(c, x + s, y + s, s, s, C_INK); rect(c, x + 2 * s, y + s, s, s, C_RED); rect(c, x + 3 * s, y + s, s, s, C_RED);
}

static void upper(char *d, const char *s, size_t cap)
{
    size_t i = 0;
    while (*s && i + 1 < cap) {
        unsigned char ch = (unsigned char)*s++;
        if (ch >= 0x80) continue;                    // drop non-ASCII (trademark signs, accents)
        d[i++] = (char)(ch >= 'a' && ch <= 'z' ? ch - 32 : ch);
    }
    d[i] = 0;
}

// Drops words from the end until s is w wide, and what then stands there alone ("-", ":").
static void fit_words(char *s, int w)
{
    size_t n = slen(s);
    while (n && text_w(&vov_mono20, s, 1) > w) {
        size_t k = n;
        while (k && s[k - 1] != ' ') k--;
        if (!k) k = n;   // one long word: a letter less
        s[--k] = 0;
        while (k && (s[k - 1] == ' ' || s[k - 1] == '-' || s[k - 1] == ':' || s[k - 1] == ',')) s[--k] = 0;
        n = k;
    }
}

// Left edge of a row's value (pill, squares or right-aligned text), as drawn by vov_menu.
static int row_value_x(const VovRow *r, int W, int PAD)
{
    if (r->kind == VOV_TOGGLE) return W - PAD - (text_w(&vov_mono20, r->on ? "ON" : "OFF", 1) + 28);
    if (r->kind == VOV_SEGMENTS) return W - PAD - (6 * 16 + 5 * 4);
    char v[28]; upper(v, r->value, sizeof(v));
    return W - PAD - text_w(&vov_mono20, v, 1);
}

int vov_menu(const VovMenu *m, const uint8_t **pal, const uint8_t **pix, unsigned *w, unsigned *h)
{
    if (!g_mem) return 0;
    fmt_sync();
#if VCFG_NEW_YEAR
    ny_rgb = ny_menu_rgb;
#endif
    const int W = (int)VOV_W, PAD = 24, HEAD = m->status[0] || m->nrows ? 168 : 152 /* the rows of a menu stay where they are, whatever its line says */, FOOT = m->note[0] ? 84 : 56;
    int total = m->nrows > 16 ? 16 : m->nrows;
    int nrows = total, ROW = 58;
    if (nrows && HEAD + nrows * ROW + FOOT > (int)g_max_h) {   // 11+ rows, or small overlay memory: shorter rows
        int min_row = nrows > 11 ? 32 : 40;
        ROW = ((int)g_max_h - HEAD - FOOT) / nrows;
        if (ROW < min_row) { ROW = min_row; nrows = ((int)g_max_h - HEAD - FOOT) / ROW; }
    }
    int first = 0;
    if (total > nrows && nrows > 0) {
        first = m->sel - nrows / 2;
        if (first < 0) first = 0;
        if (first > total - nrows) first = total - nrows;
    }
    unsigned H = (unsigned)(HEAD + nrows * ROW + FOOT);
    H = (H + 15u) & ~15u; if (H > g_max_h) H = g_max_h;
    static VovMenu key; key = *m;   // only what is shown: the fps numbers are drawn rounded to 10
    key.out_fps_x10 = (m->out_fps_x10 + 5) / 10 * 10; key.game_fps_x10 = (m->game_fps_x10 + 5) / 10 * 10;
    uint32_t hs = hash(&key, sizeof(key)) ^ 0x4D454E55u;
    int buf = pick(hs);
    Canvas c; c.w = W; c.h = H;
    if (!g_hash[buf]) {
        canvas_begin(&c, buf, (unsigned)W, H);
        int bottom = HEAD + nrows * ROW + FOOT;
        rect(&c, 0, 0, W, HEAD, C_YELLOW);
        char line[64], t[44];
        upper(t, m->title[0] ? m->title : "GAME", sizeof(t));
        const int room = W - 2 * PAD - 70, lead = text_w(&vov_mono20, "VCFG · ", 1) + 1;
        int x = PAD;
        if (lead + text_w(&vov_mono20, t, 1) <= room) x = text(&c, &vov_mono20, PAD, 40, "VCFG · ", C_INK, C_YELLOW, 1, 0);
        else fit_words(t, room);   // the game's name alone, as many words of it as there is room for
        text(&c, &vov_mono20, x, 40, t, C_INK, C_YELLOW, 1, W - PAD - 70);
        mark(&c, W - PAD - 56, 22, 14);
#if VCFG_NEW_YEAR
        NY_FIR(&c, W - PAD - 56, 64);
#endif
        fmt_x10(line, (m->out_fps_x10 + 5) / 10 * 10, 0);
        x = text(&c, &vov_big84, PAD - 4, 134, line, C_INK, C_YELLOW, -2, 0);
        char from[24] = "FROM "; fmt_x10(from + 5, (m->game_fps_x10 + 5) / 10 * 10, 0);
        if (key.out_fps_x10 != key.game_fps_x10) text(&c, &vov_mono20, x + 12, 130, from, C_INK, C_YELLOW, 1, 0);   // nothing is generated: one number
        if (m->status[0]) { upper(t, m->status, sizeof(t)); text(&c, &vov_mono20, PAD, 158, t, C_INK, C_YELLOW, 0, W - PAD); }
        for (int i = 0; i < nrows; i++) {
            int ri = first + i;
            const VovRow *r = &m->rows[ri];
            int y = HEAD + i * ROW, sel = ri == m->sel, bg = sel ? C_SEL : C_CREAM;
            rect(&c, 0, y, W, ROW, bg);
            if (sel) rect(&c, 0, y, 6, ROW, C_INK);
            int ty = y + ROW / 2 + 9;
            int bx = text(&c, &vov_text25, PAD, ty, sel ? "› " : "", C_INK, bg, 0, 0);
            int lmax = W / 2 + 40;
            if (r->tag > VOV_TAG_NONE && r->tag <= VOV_TAG_LIMITED) {   // state word, right-aligned 12 px left of the value
                static const char *const words[5] = { "", "ACTIVE", "READY", "INERT", "LIMITED" };
                static const int cols[5] = { C_INK, C_BLUE, C_INK, C_RED, C_RED };
                const char *w = words[r->tag];
                int tx = row_value_x(r, W, PAD) - 12 - text_w(&vov_mono20, w, 1);
                text(&c, &vov_mono20, tx, ty - 1, w, cols[r->tag], bg, 1, 0);
                lmax = tx - 8;
            }
            text(&c, &vov_text25, bx, ty, r->label, C_INK, bg, 0, lmax);
            if (r->kind == VOV_TOGGLE) {
                const char *v = r->on ? "ON" : "OFF";
                int tw = text_w(&vov_mono20, v, 1), pw = tw + 28, px = W - PAD - pw, py = y + (ROW - 30) / 2;
                rect(&c, px, py, pw, 30, r->on ? C_RED : C_GREY); round_corners(&c, px, py, pw, 30, 15);
                for (int j = py; j < py + 30; j++) for (int k = px; k < px + pw; k++)   // corners show the row colour
                    if (c.pix[(size_t)j * c.w + k] == C_NONE) c.pix[(size_t)j * c.w + k] = (uint8_t)bg;
                text(&c, &vov_mono20, px + 14, py + 22, v, r->on ? C_INK : C_CREAM, r->on ? C_RED : C_GREY, 1, 0);
            } else if (r->kind == VOV_SEGMENTS) {
                int n = (r->pct * 6 + 50) / 100, s = 16, gap = 4, x0 = W - PAD - (6 * s + 5 * gap);
                for (int k = 0; k < 6; k++) {
                    int sx = x0 + k * (s + gap), sy = y + (ROW - s) / 2;
                    if (k < n) rect(&c, sx, sy, s, s, C_BLUE); else frame(&c, sx, sy, s, s, 2, C_INK);
                }
            } else {
                char v[28]; upper(v, r->value, sizeof(v));
                int tw = text_w(&vov_mono20, v, 1);
                text(&c, &vov_mono20, W - PAD - tw, ty - 1, v, C_INK, bg, 1, 0);
            }
            if (i + 1 < nrows && !sel && (ri + 1) != m->sel) rect(&c, PAD, y + ROW - 2, W - 2 * PAD, 2, C_INK);
        }
        int fy = HEAD + nrows * ROW;
        rect(&c, 0, fy, W, (int)H - fy, C_INK);
        text(&c, &vov_mono20, PAD, fy + 35, m->hints, C_CREAM, C_INK, 1, W - PAD);
        if (m->note[0]) { upper(t, m->note, sizeof(t)); text(&c, &vov_mono20, PAD, fy + 67, t, C_YELLOW, C_INK, 0, W - PAD); }
        if ((int)H > bottom) rect(&c, 0, bottom, W, (int)H - bottom, C_INK);
        round_corners(&c, 0, 0, W, (int)H, 12);
        vov_commit(&c, buf);
        g_hash[buf] = hs;
    }
    uint8_t *base = g_mem + (size_t)buf * g_buf_sz;
    g_last = base; *pal = base; *pix = base + VOV_PAL_SZ; *w = (unsigned)W; *h = H;
    return 1;
}

int vov_counter(const VovCounter *k, const uint8_t **pal, const uint8_t **pix, unsigned *w, unsigned *h)
{
    if (!g_mem) return 0;
    fmt_sync();
#if VCFG_NEW_YEAR
    ny_rgb = ny_plain_rgb;
#endif
    char num[12], raw_ms[16], ms[48];
    fmt_x10(num, (k->out_fps_x10 + 5) / 10 * 10, 0);
    fmt_x10(raw_ms, k->frame_ms_x10, 1);
    size_t rn = slen(raw_ms); raw_ms[rn] = ' '; raw_ms[rn + 1] = 'M'; raw_ms[rn + 2] = 'S'; raw_ms[rn + 3] = 0;
    if (k->detailed && k->badge[0]) {
        upper(ms, k->badge, 24);
        size_t bn = slen(ms);
        const char *sep = " · ";
        while (*sep && bn + 1 < sizeof(ms)) ms[bn++] = *sep++;
        for (size_t i = 0; raw_ms[i] && bn + 1 < sizeof(ms); i++) ms[bn++] = raw_ms[i];
        ms[bn] = 0;
    } else {
        size_t i = 0;
        for (; raw_ms[i] && i + 1 < sizeof(ms); i++) ms[i] = raw_ms[i];
        ms[i] = 0;
    }
    size_t n = slen(ms);
    const char *const game = k->game;
    const int gw = k->detailed && game[0] ? text_w(&vov_mono20, game, 1) : 0, sw = text_w(&vov_mono20, ms, 1);
    int nw = text_w(&vov_big40, num, -1) + 32, mw = k->detailed ? (gw > sw ? gw : sw) + 36 : 0;
    unsigned W = ((unsigned)(nw + mw) + 15u) & ~15u, H = 64;
    if (W > VOV_W) W = VOV_W;
    // Never narrower again: a game that does not clear the edge of its picture (CUSA08609, 5 % on each side) keeps what stood beside the new panel
    if (W < g_cnt_w[k->detailed != 0]) W = g_cnt_w[k->detailed != 0]; else g_cnt_w[k->detailed != 0] = W;
    if (!mw) nw = (int)W;
    VovCounter key = *k; key.out_fps_x10 = (k->out_fps_x10 + 5) / 10 * 10;
    uint32_t hs = hash(&key, sizeof(key)) ^ hash(ms, n) ^ 0x434E5452u ^ W << 8;
    int buf = pick(hs);
    if (!g_hash[buf]) {
        Canvas c; canvas_begin(&c, buf, W, H);
        int split = (int)W > nw ? (int)W - nw : 0;
        if (!mw) rect(&c, 0, 0, split, (int)H, C_NONE);
        if (mw) { rect(&c, 0, 0, split, (int)H, C_INK); text(&c, &vov_mono20, 18, gw ? 54 : 40, ms, C_YELLOW, C_INK, 1, split - 8); }
        if (gw) text(&c, &vov_mono20, 18, 27, game, C_CREAM, C_INK, 1, split - 8);
        rect(&c, split, 0, nw, (int)H, C_YELLOW);
        text(&c, &vov_big40, split + (mw ? 16 : (nw - text_w(&vov_big40, num, -1)) / 2), 47, num, C_INK, C_YELLOW, -1, 0);
        round_corners(&c, 0, 0, (int)W, (int)H, 10);
        vov_commit(&c, buf);
        g_hash[buf] = hs;
    }
    uint8_t *base = g_mem + (size_t)buf * g_buf_sz;
    g_last = base; *pal = base; *pix = base + VOV_PAL_SZ; *w = W; *h = H;
    return 1;
}
