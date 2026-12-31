#include "app.h"
#include "../../overlay/menu_combo.h"
#include "../../overlay/season.h"

// Palette (approved design: variant 2 colours, horizontal card row + dark theme).
#define CREAM 0xFFEFEEE8u
#define INK   0xFF0B0B0Bu
#define RED   0xFFF2502Eu
#define YEL   0xFFF5D23Au
#define BLUE  0xFF4F86E6u
#define DIM   0xFF6E6C66u

#define M 77            // outer margin
#define FOOT 72         // footer height
static const uint32_t k_card[4] = { YEL, BLUE, RED, CREAM };

typedef struct {
    uint32_t bg, panel, card_off, ink, dim, div, tab_bg, tab_fg, foot_bg, foot_fg, head_bg;
} Theme;

static Theme theme_of(const App *a)
{
    if (a->dark_theme) {
        return (Theme){
            0xFF0E1014u, // bg
            0xFF171A22u, // panel
            0xFF13161Du, // card_off
            0xFFF0EFEAu, // ink
            0xFF8C93A4u, // dim
            0xFF282D3Au, // div
            YEL,         // tab_bg
            INK,         // tab_fg
            0xFF181C24u, // foot_bg
            0xFFF0EFEAu, // foot_fg
            0xFF202532u  // head_bg
        };
    }
    return (Theme){
        CREAM, CREAM, CREAM, INK, DIM, INK, INK, CREAM, INK, CREAM, YEL
    };
}

#if VCFG_NEW_YEAR
#include "newyear.h"   // the colours above, theme_of and the drawing calls mean the theme's from here on
#endif

static void itoa_(int v, char *o) { char t[12]; int n = 0, neg = v < 0; if (neg) v = -v; do { t[n++] = (char)('0' + v % 10); v /= 10; } while (v); int k = 0; if (neg) o[k++] = '-'; while (n) o[k++] = t[--n]; o[k] = 0; }
static void cat(char *d, const char *s) { while (*d) d++; while (*s) *d++ = *s++; *d = 0; }
static int starts_(const char *s, const char *p) { while (*p) { if (*s++ != *p++) return 0; } return 1; }

static const char *mode_name(int p) { return p == 1 ? "FAST" : p == 2 ? "SHARP" : "QUALITY"; }   // preset 0 / 1 / 2, as the plugin
static const char *aa_name(int e) { return e == 2 ? "STRONG" : e == 1 ? "LIGHT" : "OFF"; }
// fg_ver 1 / 2 are "L3" and "2.37" in the log and in versions up to 2.38-beta3, render_mode was the row "Render scale" (classic/source/opt_status.h)
static const char *fg_mode_name(int v) { return v == 2 ? "PERFORMANCE" : "QUALITY"; }
static const char *hz_name(int h) { return h == 120 ? "120 HZ" : h == 100 ? "100 HZ" : "60 HZ"; }
static const char *mult_name(int m) { return m == MULT_AUTO ? "AUTO" : m == 4 ? "X4" : m == 3 ? "X3" : "X2"; }
static const char *target_fps_str(const Settings *s, int fg_on)
{
    int hz = (s->target_hz == 100 || s->target_hz == 120) ? s->target_hz : 60;
    if (!fg_on) return "30";
    int m = s->fg_mult == MULT_AUTO ? 4 : (s->fg_mult >= 3 && s->fg_mult <= 4) ? s->fg_mult : 2;   // AUTO: up to the output rate
    if (hz < 100) return "60";
    if (hz == 100) return m >= 3 ? "100" : "60";
    return m == 4 ? "120" : (m == 3 ? "90" : "60");
}
// FG off: 30 stands for "what the game makes"; a game let free to the output (FPS lock 120, 100 / 120 Hz) makes up to that rate
static const char *native_fps_str(const Settings *s, int fps_lock, int plugin)
{
    if (!plugin || fps_lock != LOCK_FREE) return "30";
    return s->target_hz == 120 ? "120" : s->target_hz == 100 ? "100" : "30";
}
static int native_plugin(const App *a, const Game *g) { return g->installed && !a->turned_off && !g->testing; }   // the card and the game's page: the same rule
static const char *corner_name(int ov)
{
    static const char *n[9] = { "OFF", "SMALL TL", "DETAIL TL", "SMALL TR", "DETAIL TR", "SMALL BR", "DETAIL BR", "SMALL BL", "DETAIL BL" };
    return (ov >= 0 && ov <= 8) ? n[ov] : "OFF";
}
static const char *fps_lock_name(int v)
{
    static const char *n[LOCK_FREE + 1] = { "60 FPS", "20 FPS", "25 FPS", "30 FPS", "35 FPS", "40 FPS", "45 FPS", "50 FPS", "55 FPS", "120 FPS" };   // k_dev_locks
    return (v >= 0 && v <= LOCK_FREE) ? n[v] : n[0];
}
static int lock_shown(int v, const Settings *s) { return v == LOCK_FREE && s->target_hz < 100 ? 0 : v; }   // 120 is 60 there, and it stays chosen for 100 / 120 Hz
// ---- header: logo plate, subtitle, tabs ----
static int draw_header(Canvas *c, App *a)
{
    Theme th = theme_of(a);
    Fonts *f = a->f;
    int top = 58, cap = (int)(f->logo.px * 0.727f);
    int lw = text_width(&f->logo, "VCFG", -6);
    int ph = cap + 17 + 12;
    fill_rect(c, M, top, lw + 56, ph, RED);
    draw_text(c, &f->logo, M + 28, top + 17 + cap, "VCFG", INK, -6);
    int bottom = top + ph;
    if (a->version[0]) { char v[24] = "V"; cat(v, a->version); draw_text(c, &f->mono, M + lw + 56 + 34, bottom - 82, v, th.dim, 1); }
    draw_text(c, &f->mono, M + lw + 56 + 34, bottom - 46, "VIBE CODED", th.ink, 1);
    draw_text(c, &f->mono, M + lw + 56 + 34, bottom - 10, "FRAME GENERATOR", th.ink, 1);
    if (a->console_id[0]) {   // testers paste this id in Discord; lookup.py --cid finds their sessions and crash files
        static const char *hint = "Paste this ID in Discord when you report a problem";
        char id[24] = "VCFG ID: "; cat(id, a->console_id);
        draw_text(c, &f->mono, c->w - M - text_width(&f->mono, id, 1), bottom - 82, id, th.ink, 1);
        draw_text(c, &f->mono, c->w - M - text_width(&f->mono, hint, 1), bottom - 50, hint, th.dim, 1);
    }
    static const char *tabs[TAB_COUNT] = { "01 GAMES", "02 DEFAULTS", "03 OVERLAY", "04 PLUGIN", "05 CHECK-UP", "06 BETA" };
    int x = c->w - M;
    for (int i = TAB_COUNT - 1; i >= 0; i--) {
        int w = text_width(&f->mono, tabs[i], 1);
        x -= w;
        if (i == a->tab) { fill_rect(c, x - 14, bottom - 40, w + 28, 50, th.tab_bg); draw_text(c, &f->mono, x, bottom - 6, tabs[i], th.tab_fg, 1); }
        else draw_text(c, &f->mono, x, bottom - 6, tabs[i], th.ink, 1);
        x -= 32;
    }
    if (a->turned_off) {
        int by = bottom + 8, bh = 40, bw = c->w - 2 * M;
        fill_round(c, M, by, bw, bh, 10, RED);
        draw_button(c, BTN_CROSS, M + 26, by + bh / 2, 22, YEL);
        draw_text(c, &f->mono, M + 52, by + 28, "VCFG IS TURNED OFF - PRESS CROSS ON 04 PLUGIN TO ENABLE", CREAM, 1);
    }
    return bottom;
}

// ---- footer: pixel strip + black hint bar ----
typedef struct { int btn; const char *label; } Hint;
#define BTN_R3 100   // app-local footer key: the stick click, drawn as a text box like R2 / L2
// The note under a game card / on its detail page. NULL = nothing to say.
static const char *cu_note(const Game *g, int detail)
{
    if (g->dev.has_crash) return detail ? "IT CRASHED: TRIANGLE SAYS MORE" : "CRASHED: 05 CHECK-UP";
    if (!(g->cu.in.paused & (CUP_START | CUP_PART))) return NULL;
    if (g->dev.dv_state == DV_NEWVER) return detail ? "NEW VERSION: TRY AGAIN (TRIANGLE, THEN R3)" : "NEW VERSION: TRY AGAIN";
    return detail ? "HELD BACK AFTER A FAILURE: TRIANGLE" : "PAUSED: 05 CHECK-UP";
}
static void draw_footer(Canvas *c, App *a, const Hint *h, int n)
{
    Theme th = theme_of(a);
    Fonts *f = a->f;
    int y = c->h - FOOT, bw = 60;
    for (int i = 0; i < n; i++) bw += 44 + text_width(&f->mono, h[i].label, 1) + 40;
    int bx = c->w - bw;
    fill_rect(c, bx, y, bw, FOOT, th.foot_bg);
    int x = bx + 40;
    for (int i = 0; i < n; i++) {
        if (h[i].btn == BTN_R2) {
            fill_round(c, x - 4, y + FOOT / 2 - 16, 40, 32, 8, YEL);
            draw_text(c, &f->mono, x + 2, y + FOOT / 2 + 9, "R2", INK, 0);
        } else if (h[i].btn == BTN_R3) {
            fill_round(c, x - 4, y + FOOT / 2 - 16, 40, 32, 8, YEL);
            draw_text(c, &f->mono, x + 2, y + FOOT / 2 + 9, "R3", INK, 0);
        } else if (h[i].btn == BTN_L2) {
            fill_round(c, x - 4, y + FOOT / 2 - 16, 40, 32, 8, YEL);
            draw_text(c, &f->mono, x + 2, y + FOOT / 2 + 9, "L2", INK, 0);
        } else {
            draw_button(c, h[i].btn, x, y + FOOT / 2, 30, YEL);
        }
        x += 44;
        x += draw_text(c, &f->mono, x, y + FOOT / 2 + 10, h[i].label, th.foot_fg, 1) + 40;
    }
    // Pixel strip: two rows of 36 px cells, sparse top row, dense bottom row (deterministic pattern).
    static const uint32_t pal[4] = { RED, YEL, BLUE, BLUE };
    int cell = 36;
    for (int col = 0; col * cell < bx; col++) {
        unsigned hsh = (unsigned)(col * 2654435761u);
        if ((hsh >> 7) % 3 == 0) fill_rect(c, col * cell, y, cell, cell, pal[(hsh >> 11) % 3]);
        fill_rect(c, col * cell, y + cell, cell, cell, (hsh >> 13) % 4 == 0 ? pal[(hsh >> 17) % 2] : BLUE);
    }
}

// Word wrap a title into at most two lines that fit width w (second line is shortened with "..").
static void wrap2(Face *f, const char *s, int w, char *l1, char *l2)
{
    int n = 0, cut = -1; l1[0] = l2[0] = 0;
    for (int i = 0; s[i] && i < 62; i++) {
        l1[i] = s[i]; l1[i + 1] = 0; n = i + 1;
        if (s[i] == ' ') cut = i;
        if (text_width(f, l1, 0) > w) {
            if (cut > 0) { l1[cut] = 0; s += cut + 1; } else { l1[i] = 0; s += i; }
            int k = 0;
            for (; s[k] && k < 60; k++) {
                l2[k] = s[k]; l2[k + 1] = 0;
                if (text_width(f, l2, 0) > w) { while (k > 0 && text_width(f, l2, 0) > w - text_width(f, "..", 0)) l2[k--] = 0; l2[k] = 0; cat(l2, ".."); break; }
            }
            return;
        }
    }
    (void)n;
}

static int draw_text_clip(Canvas *c, Face *f, int x, int base, int max_w, const char *s, uint32_t col, int tracking)
{
    if (!s || !*s || max_w <= 0) return 0;
    if (text_width(f, s, tracking) <= max_w) return draw_text(c, f, x, base, s, col, tracking);
    char buf[160];
    int k = 0;
    for (; s[k] && k < (int)sizeof(buf) - 4; k++) buf[k] = s[k];
    buf[k] = 0;
    int dots_w = text_width(f, "..", tracking);
    while (k > 0 && text_width(f, buf, tracking) + dots_w > max_w) buf[--k] = 0;
    cat(buf, "..");
    return draw_text(c, f, x, base, buf, col, tracking);
}

static int draw_wrapped(Canvas *c, Face *f, int x, int y0, int line_h, int max_w, int max_lines,
                        const char *s, uint32_t col, int tracking)
{
    if (!s || !*s || max_w <= 0 || max_lines <= 0) return 0;
    int line = 0;
    while (*s && line < max_lines) {
        while (*s == ' ') s++;
        if (!*s) break;
        if (line + 1 == max_lines) {
            draw_text_clip(c, f, x, y0 + line * line_h, max_w, s, col, tracking);
            line++;
            break;
        }
        char buf[160];
        int i = 0, last_space = -1;
        for (; s[i] && i < (int)sizeof(buf) - 2; i++) {
            buf[i] = s[i];
            buf[i + 1] = 0;
            if (s[i] == ' ') last_space = i;
            if (text_width(f, buf, tracking) > max_w) {
                if (last_space > 0) {
                    buf[last_space] = 0;
                    s += last_space + 1;
                } else {
                    buf[i] = 0;
                    s += i;
                }
                goto draw_it;
            }
        }
        s += i;
    draw_it:
        draw_text(c, f, x, y0 + line * line_h, buf, col, tracking);
        line++;
    }
    return line;
}

// ---- games: horizontal card row ----
static void draw_card(Canvas *c, App *a, Game *g, int idx, int x, int y, int w, int h, int sel)
{
    Theme th = theme_of(a);
    Fonts *f = a->f;
    uint32_t accent = k_card[idx % 3];
    int fg_on = !a->turned_off && g->installed && !g->testing && g->s.fg;   // a testing title shows no generated frames, whatever framegen says
    int active_fg = !a->turned_off && g->installed && !testing_blocks(g->testing) && (!g->experimental || g->s.fg);
    uint32_t bg, fg_ink, sub_ink, bar_col, num_col;
    if (a->dark_theme) {
        bg = active_fg ? (sel ? 0xFF1F2430u : th.panel) : th.card_off;
        fg_ink = th.ink;
        sub_ink = active_fg ? accent : th.dim;
        bar_col = fg_on ? accent : th.div;
        num_col = fg_on ? accent : RED;
        if (sel) { fill_round(c, x, y, w, h, 22, active_fg ? accent : YEL); fill_round(c, x + 7, y + 7, w - 14, h - 14, 16, bg); }
        else fill_round(c, x, y, w, h, 22, bg);
        if (!sel && (a->turned_off || testing_blocks(g->testing) || !g->installed || g->experimental)) dashed_rect(c, x, y, w, h, 4, 14, th.div);
    } else {
        bg = (a->turned_off || testing_blocks(g->testing)) ? CREAM : accent;
        if (!g->installed || (g->experimental && !g->s.fg)) bg = CREAM;
        fg_ink = INK;
        sub_ink = INK;
        bar_col = INK;
        num_col = fg_on ? INK : RED;
        if (sel) { fill_round(c, x, y, w, h, 22, INK); fill_round(c, x + 8, y + 8, w - 16, h - 16, 15, bg); }
        else fill_round(c, x, y, w, h, 22, bg);
        if (!sel && (a->turned_off || testing_blocks(g->testing) || !g->installed || g->experimental)) dashed_rect(c, x, y, w, h, 4, 14, INK);
    }
    int p = 22, isz = w - 2 * p;
    if (g->icon) blit_scaled(c, g->icon, g->iw, g->ih, x + p, y + p, isz, isz, 11);
    else hatch(c, x + p, y + p, isz, isz, 11, INK, 0xFF232323u, 34);
    char l1[64], l2[64]; wrap2(&f->title, g->title[0] ? g->title : g->id, isz, l1, l2);
    int ty = y + p + isz + 50;
    draw_text(c, &f->title, x + p, ty, l1, fg_ink, 0);
    if (l2[0]) draw_text(c, &f->title, x + p, ty + 44, l2, fg_ink, 0);
    draw_text(c, &f->mono, x + p, ty + (l2[0] ? 92 : 48), g->id, sub_ink, 1);
    int ry = y + h - 98;
    const char *note = cu_note(g, 0);
    if (note) draw_text(c, &f->mono, x + p, ry - 14, note, g->dev.has_crash ? RED : sub_ink, 1);
    fill_rect(c, x + p, ry, isz, 4, bar_col);
    char lab[48] = "";
    if (!g->installed) cat(lab, "NOT INSTALLED");
    else if (a->turned_off) cat(lab, "VCFG TURNED OFF");
    else if (g->testing == TESTING_NO_MEMORY) cat(lab, no_memory_text(NM_CARD));   // the game takes the whole DirectMemory pool
    else if (g->testing) cat(lab, "UNSTABLE, OFF");
    else if (!g->s.fg && a->post_only && (g->s.sharp > 0 || g->s.enhance > 0)) cat(lab, "FG OFF/SHARPEN");   // main.c post_only
    else if (!g->s.fg && a->overlay_only && g->s.overlay > 0) cat(lab, "OVERLAY ONLY");   // main.c ov_only: classic, counter only
    else if (!g->s.fg && (g->s.target_hz == 100 || g->s.target_hz == 120)) cat(lab, g->s.target_hz == 120 ? "120 HZ IN GAME" : "100 HZ IN GAME");
    else if (!g->s.fg && g->menu_off) cat(lab, "FG OFF/PLUGIN ON");
    else if (!g->s.fg) cat(lab, "FG OFF/NO PLUGIN");   // FG off unmaps the title in plugins.ini (main.c build_map)
    else if (g->experimental) cat(lab, "EXPERIMENTAL");
    else if (uses_vcfg_ini(g)) cat(lab, "NEW ENGINE");
    else {
        cat(lab, g->s.fg_ver == 2 ? "PERF" : "QUALITY");   // as on the FPS counter: the number of the card stands beside it
        if (g->s.target_hz == 100 || g->s.target_hz == 120) { cat(lab, "/"); cat(lab, hz_name(g->s.target_hz)); }
    }
    draw_text(c, &f->mono, x + p, y + h - 30, lab, fg_ink, 1);
    const char *num = (uses_vcfg_ini(g) && fg_on) ? "60" : !fg_on ? native_fps_str(&g->s, g->dev.fps_lock, native_plugin(a, g)) : target_fps_str(&g->s, fg_on);
    int nw = text_width(&f->num, num, -3);
    draw_text(c, &f->num, x + w - p - nw, y + h - 26, num, num_col, -3);
}
static void draw_games(Canvas *c, App *a, int top)
{
    Theme th = theme_of(a);
    int y = top + 58, h = c->h - FOOT - 58 - y, w = 403, gap = 46;
    if (!a->ngames) { draw_text(c, &a->f->title, M, y + 60, "No supported games found on this console.", th.ink, 0); return; }
    int visible_w = c->w - M;
    int first = 0;   // scroll so the selected card is fully visible with the next one peeking
    while (M + (a->sel - first) * (w + gap) + w > visible_w - 120 && first < a->sel) first++;
    for (int i = first; i < a->ngames; i++) {
        int x = M + (i - first) * (w + gap);
        if (x > c->w) break;
        draw_card(c, a, &a->games[i], i, x, y, w, h, i == a->sel);
    }
    if (M + (a->ngames - first) * (w + gap) - gap > c->w) {       // more cards to the right
        fill_rect(c, c->w - 70, y + h / 2 - 40, 70, 80, th.foot_bg);
        draw_button(c, BTN_RIGHT, c->w - 54, y + h / 2, 40, YEL);
    }
    if (first > 0) { fill_rect(c, 0, y + h / 2 - 40, 50, 80, th.foot_bg); }
}

// ---- settings panel (game detail, defaults) ----
typedef struct { const char *name; char value[36]; int kind; int level; } Row;   // kind 0 text, 1 pill on/off, 2 blocks, 3 recommended fix, 4 auto-dimmed
static void draw_rows(Canvas *c, App *a, int x, int y, int w, const char *head, const char *bignum, const char *bigsub,
                      Row *r, int n, int sel_i)
{
    Theme th = theme_of(a);
    Fonts *f = a->f;
    int slim = n > 9;   // a game's full list: up to 14 rows between the tabs and the footer
    int up = n > 13 ? 2 : 0;   // the 14th row makes each one 3 px lower, the contents go up with it
    int hh = slim ? 142 : (n > 7 ? 214 : (n > 6 ? 236 : 250));
    int rh = slim ? (up ? 43 : 46) : (n > 8 ? 56  : (n > 7 ? 64  : (n > 6 ? 70  : (n > 5 ? 80 : 92))));
    int ty_off = slim ? 37 - up : (rh <= 56 ? 41 : (rh <= 64 ? 45 : (rh <= 72 ? 50 : 60)));
    int pill_y = rh <= 56 ? 7 - up : (rh <= 64 ? 11 : (rh <= 72 ? 15 : 26));
    int pill_h = slim ? 36 : (rh <= 64 ? 42 : 48);
    int pill_ty = slim ? 27 : (rh <= 64 ? 30 : 34);
    int blk_y  = slim ? 14 - up : (rh <= 56 ? 17 : (rh <= 64 ? 21 : (rh <= 72 ? 26 : 36)));
    fill_round(c, x, y, w, hh + rh * n + (slim ? 20 : 30), 22, th.panel);
    fill_round(c, x, y, w, hh + 22, 22, th.head_bg);
    fill_rect(c, x, y + hh, w, 22, th.panel);
    if (a->dark_theme) fill_rect(c, x, y + hh - 4, w, 4, YEL);
    const int low = !slim && n > 7;   // the big word is 112 high: in the low header the line above it goes up, or they touch
    draw_text(c, &f->mono, x + 34, y + (slim ? 44 : low ? 46 : 60), head, a->dark_theme ? YEL : INK, 1);
    int bw = slim ? draw_text(c, &f->num, x + 34, y + hh - 18, bignum, th.ink, -3) : draw_text(c, &f->big, x + 34, y + hh - (low ? 28 : 34), bignum, th.ink, -6);
    draw_text(c, &f->mono, x + 34 + bw + 22, y + hh - (slim ? 22 : low ? 34 : 40), bigsub, a->dark_theme ? th.dim : INK, 1);
    int ry = y + hh;
    for (int i = 0; i < n; i++) {
        int yy = ry + i * rh;
        if (i) fill_rect(c, x + 34, yy, w - 68, 4, th.div);
        int sel = i == sel_i;
        if (sel) fill_rect(c, x, yy + 4, 12, rh - 4, a->dark_theme ? YEL : INK);
        uint32_t ncol = r[i].kind == 3 ? (a->dark_theme ? YEL : RED) : (r[i].kind == 4 ? th.dim : th.ink);
        draw_text(c, &f->title, x + 34, yy + ty_off, r[i].name, ncol, 0);
        if (sel) draw_text(c, &f->title, x + 34 + text_width(&f->title, r[i].name, 0) + 14, yy + ty_off, "<  >", th.dim, 0);
        if (r[i].kind == 1) {
            int on = r[i].level, vw = text_width(&f->mono, r[i].value, 1);
            fill_round(c, x + w - 34 - vw - 40, yy + pill_y, vw + 40, pill_h, pill_h / 2, on ? RED : (a->dark_theme ? 0xFF282D3Au : INK));
            draw_text(c, &f->mono, x + w - 34 - vw - 20, yy + pill_y + pill_ty, r[i].value, on ? INK : CREAM, 1);
        } else if (r[i].kind == 2) {
            for (int k = 0; k < 10; k++) {
                int bx = x + w - 34 - (10 - k) * 30;
                if (k < r[i].level) fill_rect(c, bx, yy + blk_y, 22, 22, BLUE); else stroke_rect(c, bx, yy + blk_y, 22, 22, 3, th.div);
            }
        } else {
            int vw = text_width(&f->mono, r[i].value, 1);
            uint32_t vcol = r[i].kind == 3 ? (a->dark_theme ? YEL : RED) : (r[i].kind == 4 ? th.dim : th.ink);
            draw_text(c, &f->mono, x + w - 34 - vw, yy + ty_off, r[i].value, vcol, 1);
        }
    }
}
// Rows 0..9 of the settings panel, plus Row 10 (Theme, in the defaults). SLIM keeps Mode (1), Sharpness (2),
// Anti-aliasing (3), Below 30 FPS (5) and Low latency (6) hidden and fixed off, but 2 and 3 with ROWS_POST and FG off. FG mode (7) and Multiplier (9)
// appear when FG is on; Refresh rate (8, applied inside launched games only) is always shown.
// Rows 11..17 are a game's own (GameOpt), as in the menu in the game: 11 FPS lock, 12 Upscaling, 13 Upscale filter (with Upscaling on),
// 14 Unlock FPS; with FG on 15 HUD protection, 16 Game vectors (FG mode Quality), 17 Force FG. Not in the defaults and not for the new engine.
enum { ROWS_DEFAULTS = 4, ROWS_NO_SCALE = 8, ROWS_POST = 16 };   // lock20 flags: the panel has no game; Upscaling is off; With FG off = SHARPEN
static const int k_row_order[] = { 0, 7, 8, 9, 1, 2, 3, 4, 16, 15, 11, 17, 18, 5, 6, 12, 14, 13, 10 };   // as the menu in the game, which has no 18
#define ROWS_ALL ((int)(sizeof(k_row_order) / sizeof(k_row_order[0])))
static int settings_row_visible(const Settings *s, int lock20, int row)
{
    if ((lock20 & 2) && row >= 7 && row <= 9) return 0;
    if (row >= 11) {
        if (lock20 & (2 | ROWS_DEFAULTS)) return 0;
        if (row == 13) return !(lock20 & ROWS_NO_SCALE);
        return row == 16 ? s->fg && s->fg_ver != 2 : row <= 14 || s->fg;
    }
    if (row == 7 || row == 9) return s->fg != 0;
    if (row == 2 || row == 3) return (lock20 & ROWS_POST) && !s->fg;
    return row == 0 || row == 4 || row == 8 || (row == 10 && (lock20 & ROWS_DEFAULTS));
}
static int settings_lock20(const App *a, const Game *g)
{
    int flags = 0;
    if (a->tab == TAB_GAMES && g && uses_vcfg_ini(g)) flags |= 2;
    if (a->tab != TAB_GAMES || !g) flags |= ROWS_DEFAULTS;
    else if (!g->opt.rscale) flags |= ROWS_NO_SCALE;
    if (a->post_only) flags |= ROWS_POST;
    return flags;
}
// Next visible row from row in direction dir (wraps, in the order they are drawn).
static int settings_row_step(const Settings *s, int lock20, int row, int dir)
{
    int at = 0;
    while (at < ROWS_ALL - 1 && k_row_order[at] != row) at++;
    for (int k = 0; k < ROWS_ALL; k++) {
        at = (at + dir + ROWS_ALL) % ROWS_ALL;
        if (settings_row_visible(s, lock20, k_row_order[at])) return k_row_order[at];
    }
    return 0;
}
static const char *rscale_name(int v)   // opt_status.h opt_render_name
{
    static const char *n[5] = { "OFF", "QUALITY", "BALANCED", "PERFORMANCE", "ULTRA PERF." };
    return (v >= 0 && v <= 4) ? n[v] : n[0];
}
static int opt_works_alone(const Game *g) { return g->opt.rscale > 0 || g->opt.uncap || (g->dev.fps_lock > 0 && g->dev.fps_lock != LOCK_FREE); }   // these act with FG off too; 120 FPS takes no lock of ours, the output rate loads the plugin
// Visible rows into r; ids[i] = the row number of r[i]. g: the game of the panel, 0 in the defaults.
static int settings_rows(const App *a, Settings *s, const Game *g, int lock20, Row *r, int *ids)
{
    static const char *const fgp_name[3] = { "AUTO", "NEW", "CLASSIC 2.36" };
    Row all[19] = { { "", "", 0, 0 } };
    all[0] = (Row){ "Frame generation", "", 1, s->fg }; cat(all[0].value, s->fg ? "ON" : "OFF");
    all[1] = (Row){ "Classic mode", "", 0, 0 }; cat(all[1].value, mode_name(s->preset));
    all[2] = (Row){ "Sharpness", "", 2, s->sharp / 10 };
    all[3] = (Row){ "Anti-aliasing", "", 0, 0 }; cat(all[3].value, aa_name(s->enhance));
    all[4] = (Row){ "Performance overlay", "", 0, 0 }; cat(all[4].value, corner_name(s->overlay));
    all[5] = (Row){ "Below 30 FPS", "", 1, s->b30 }; cat(all[5].value, s->b30 ? "ON" : "OFF");
    all[6] = (Row){ "Low latency", "", 1, s->shq }; cat(all[6].value, s->shq ? "ON" : "OFF");
    all[7] = (Row){ "FG mode", "", 0, 0 }; cat(all[7].value, fg_mode_name(s->fg_ver));
    all[8] = (Row){ "Refresh rate", "", 0, 0 }; cat(all[8].value, hz_name(s->target_hz));
    all[9] = (Row){ "Multiplier", "", 0, 0 }; cat(all[9].value, mult_name(s->fg_mult));
    if (g) {
        const GameOpt *o = &g->opt;
        all[11] = (Row){ "FPS lock", "", 0, 0 }; cat(all[11].value, fps_lock_name(lock_shown(g->dev.fps_lock, s)));
        all[12] = (Row){ "Upscaling", "", 0, 0 }; cat(all[12].value, rscale_name(o->rscale));
        all[13] = (Row){ "Upscale filter", "", 0, 0 }; cat(all[13].value, o->ups ? "SHARP" : "SOFT");
        all[14] = (Row){ "Unlock FPS", "", 1, o->uncap }; cat(all[14].value, o->uncap ? "ON" : "OFF");
        all[15] = (Row){ "HUD protection", "", 1, o->hud }; cat(all[15].value, o->hud ? "ON" : "OFF");
        all[16] = (Row){ "Game vectors", "", 1, o->gv }; cat(all[16].value, o->gv ? "ON" : "OFF");
        all[17] = (Row){ "Force FG", "", 1, o->force }; cat(all[17].value, o->force ? "ON" : "OFF");
        all[18] = (Row){ "FG path", "", 0, 0 };
        if (g->fgp_sel == FGS_GLOBAL) cat(all[18].value, "06 BETA: ");
        cat(all[18].value, fgp_name[game_fg_path(a, g)]);
    }
    int n = 0;
    for (int k = 0; k < ROWS_ALL; k++) {
        int i = k_row_order[k];
        if (i != 10 && settings_row_visible(s, lock20, i)) { r[n] = all[i]; ids[n++] = i; }
    }
    return n;
}
// one-line help for the selected row of the settings panel (game detail and defaults)
static const char *settings_row_guide(int row)
{
    switch (row) {
    case 0: return "FRAME GENERATION: generates intermediate frames between game frames (30 -> 60/90/100/120 FPS).";
    case 1: return "CLASSIC MODE: QUALITY best image, SHARP crisper, FAST: Lower input lag, holds 60 below 30 FPS.";
    case 2: return "SHARPNESS: 0 = off. Without FG it needs 03 OVERLAY > With FG off > SHARPEN.";
    case 3: return "ANTI-ALIASING: smooths jagged edges. OFF, LIGHT or STRONG.";
    case 4: return "PERFORMANCE OVERLAY: FPS counter and its corner.";
    case 5: return "BELOW 30 FPS: two generated frames when the game drops under 30 FPS (Classic mode QUALITY or SHARP, needs spare memory).";
    case 6: return "LOW LATENCY: a shorter frame queue while the game has spare time.";
    case 7: return "FG MODE: QUALITY = big neural network, best picture. PERFORMANCE = light, less GPU load. It takes over by itself where QUALITY cannot run.";
    case 8: return "REFRESH RATE: 60, 100 or 120 Hz HDMI output. Applied in game only (15 s auto-revert if unsupported).";
    case 9: return "MULTIPLIER: X2 (60), X3 (90/100), X4 (120 FPS) or AUTO. X3 and X4 always run in FG mode QUALITY.";
    case 11: return "FPS LOCK: the most frames the game may make itself, FG on or off. 120 (100 / 120 Hz only) = no limit. Game too fast? Set 60, or 60 Hz.";
    case 12: return "UPSCALING: the game draws a smaller picture, it is enlarged to full size, like DLSS or FSR on PC. More real FPS. From the next game start.";
    case 13: return "UPSCALE FILTER: how Upscaling fills the screen. SHARP = more detail, SOFT = without it.";
    case 14: return "UNLOCK FPS: a game that holds itself at 30 may run faster, with FG on or off. From the next game start.";
    case 15: return "HUD PROTECTION: keeps text, bars and the compass still in generated frames.";
    case 16: return "GAME VECTORS: FG mode QUALITY takes the motion from the game itself when it can. Cleaner frames.";
    case 17: return "FORCE FG: generates in a 60 FPS game too. At 60 Hz it fills the frames the game misses.";
    case 18: return "FG PATH: for this game only, or as on 06 BETA. Broken picture: CLASSIC 2.36. From the next game start.";
    default: return "THEME: dark or light app theme.";
    }
}
static void draw_detail(Canvas *c, App *a, int top, Game *g, Settings *s, const char *head)
{
    Theme th = theme_of(a);
    Fonts *f = a->f;
    int y = top + 58, left = 520;
    if (g) {
        char l1[64], l2[64]; wrap2(&f->title, g->title[0] ? g->title : g->id, left - 60, l1, l2);
        const int isz = left - 60 - (l2[0] ? 44 : 0);   // a title of two lines takes its second one from the picture: below it the help text begins
        if (g->icon) blit_scaled(c, g->icon, g->iw, g->ih, M, y, isz, isz, 18);
        else hatch(c, M, y, isz, isz, 18, INK, 0xFF232323u, 40);
        draw_text(c, &f->title, M, y + isz + 54, l1, th.ink, 0);
        if (l2[0]) draw_text(c, &f->title, M, y + isz + 98, l2, th.ink, 0);
        int ty = y + isz + (l2[0] ? 146 : 102);
        draw_text_clip(c, &f->mono, M, ty, left - 60, g->id, th.dim, 0);
        if (cu_note(g, 1)) draw_text_clip(c, &f->mono, M, ty + 38, left - 60, cu_note(g, 1), g->dev.has_crash ? RED : (a->dark_theme ? YEL : INK), 0);
    }
    Row r[ROWS_ALL + 1]; int ids[ROWS_ALL + 1]; int lock20 = settings_lock20(a, g), n = settings_rows(a, s, g, lock20, r, ids);
    if (!g) {
        r[n] = (Row){ "Theme", "", 1, a->dark_theme };
        cat(r[n].value, a->dark_theme ? "DARK" : "LIGHT");
        ids[n++] = 10;
    }
    int sel_i = 0;   // a->row is a row number: highlight where it is drawn
    for (int i = 0; i < n; i++) if (ids[i] == a->row) sel_i = i;
    int ovo = g && !g->testing && !s->fg && a->overlay_only && s->overlay > 0;   // main.c ov_only: mapped, counter only
    int pso = g && !g->testing && !s->fg && a->post_only && (s->sharp > 0 || s->enhance > 0);   // main.c post_only: mapped, the game's frame sharpened
    int hzo = g && !g->testing && !s->fg && (s->target_hz == 100 || s->target_hz == 120);
    int alone = g && !g->testing && !s->fg && g->menu_off;   // FG off, the plugin stays for the game's menu and the rows that work without FG
    int noplug = g && g->installed && (testing_blocks(g->testing) || !s->fg) && !ovo && !pso && !hzo && !alone;   // the card's rule: plugins.ini maps no plugin for it
    int nm = g && g->installed && g->testing == TESTING_NO_MEMORY;
    const char *hz_sub = s->target_hz == 120 ? (s->fg ? "IF THE GAME MAKES 30 (120 HZ IN GAME)" : "NATIVE, 120 HZ IN GAME")
                       : s->target_hz == 100 ? (s->fg ? "IF THE GAME MAKES 30 (100 HZ IN GAME)" : "NATIVE, 100 HZ IN GAME")
                       : (s->fg ? "IF THE GAME MAKES 30" : pso ? "NATIVE, SHARPENED" : ovo ? "NATIVE, OVERLAY ONLY" : alone ? "FG OFF, PLUGIN ON" : "NATIVE");
    const char *sub = nm ? no_memory_text(NM_SUB) : noplug ? "NATIVE, PLUGIN NOT LOADED" : hz_sub;
    draw_rows(c, a, M + left, y, c->w - 2 * M - left, head, (g && uses_vcfg_ini(g) && s->fg && !noplug && !nm) ? "60" : (g && !s->fg) ? native_fps_str(s, g->dev.fps_lock, !noplug && native_plugin(a, g)) : target_fps_str(s, s->fg && !noplug && !nm), sub, r, n, sel_i);
    int crash = g && cu_note(g, 1);   // its line uses that space
    const char *guide = nm ? no_memory_text(NM_GUIDE) : settings_row_guide(a->row);
    if (!crash) draw_wrapped(c, &f->mono, M, c->h - FOOT - 156, 34, left - 60, 5, guide, th.dim, 0);
}

// ---- install tab ----
static void draw_install(Canvas *c, App *a, int top)
{
    Theme th = theme_of(a);
    Fonts *f = a->f;
    int y = top + 58, w = c->w - 2 * M, gap = 24;
    static const char *states[5] = { "NOT INSTALLED", "UP TO DATE", "NEEDS UPDATE", "NOT MAPPED", "NOT CHECKED" };
    int dw = 390, tw = 450, pw = w - dw - tw - 2 * gap;
    fill_round(c, M, y, pw, 230, 22, (!a->turned_off && a->plugin_state == 1) ? YEL : RED);
    draw_text(c, &f->mono, M + 30, y + 46, "PLUGIN ON THIS CONSOLE", INK, 1);
    const char *st_txt = a->turned_off ? "TURNED OFF" : states[a->plugin_state % 5];
    Face *st_face = text_width(&f->big, st_txt, -6) <= pw - 50 ? &f->big : &f->logo;
    draw_text_clip(c, st_face, M + 30, y + 190, pw - 50, st_txt, INK, -6);

    int dx = M + pw + gap;   // debug log switch
    if (a->debug_log) fill_round(c, dx, y, dw, 230, 22, BLUE);
    else { fill_round(c, dx, y, dw, 230, 22, th.panel); dashed_rect(c, dx, y, dw, 230, 4, 14, th.div); }
    draw_text(c, &f->mono, dx + 30, y + 46, "DEBUG LOG [TRIANGLE]", a->debug_log ? INK : th.ink, 1);
    draw_text(c, &f->big, dx + 30, y + 190, a->debug_log ? "ON" : "OFF", a->debug_log ? INK : th.ink, -6);

    int nx = dx + dw + gap;  // network crash auto-send switch
    int net_on = a->net_telemetry;
    if (net_on) fill_round(c, nx, y, tw, 230, 22, BLUE);
    else { fill_round(c, nx, y, tw, 230, 22, th.panel); dashed_rect(c, nx, y, tw, 230, 4, 14, th.div); }
    draw_text(c, &f->mono, nx + 30, y + 46, "NET CRASH SEND [L2]", net_on ? INK : th.ink, 1);
    draw_text(c, &f->big, nx + 30, y + 178, net_on ? "ON" : "OFF", net_on ? INK : th.ink, -6);
    char ep[224] = "VPS: ";
    const char *thost = a->telemetry_host[0] ? a->telemetry_host : "62.60.230.108";
    cat(ep, thost);
    char pb[16]; itoa_(a->telemetry_port > 0 ? a->telemetry_port : 8765, pb);
    cat(ep, ":"); cat(ep, pb);
    draw_text_clip(c, &f->mono, nx + 30, y + 212, tw - 50, ep, net_on ? INK : th.dim, 0);

    int ly = y + 292;
    draw_text(c, &f->title, M, ly, "The app installs and updates the plugin automatically on startup. Cross repeats that if needed.", th.ink, 0);
    draw_text(c, &f->title, M, ly + 50, "Triangle: toggle full boot/API debug log. L2: toggle automatic network crash report upload to VPS.", th.ink, 0);
    draw_text(c, &f->title, M, ly + 100, "Circle: save /data/vcfg_report.txt and upload it to VPS (shows a 6-character #ID on screen).", th.ink, 0);
    draw_text(c, &f->title, M, ly + 150, "Square twice: turn VCFG off, settings and logs stay. R2 twice: delete VCFG, settings and logs.", th.ink, 0);
    for (int i = 0; i < a->nlog; i++) draw_text(c, &f->mono, M, ly + 212 + i * 40, a->log[i], th.dim, 1);
    if (a->status[0]) draw_text(c, &f->mono, M, c->h - FOOT - 40, a->status, a->dark_theme ? YEL : INK, 1);
}

// ---- beta tab: one-button /data/bb_probe log archive upload ----
static void draw_beta(Canvas *c, App *a, int top)
{
    Theme th = theme_of(a);
    Fonts *f = a->f;
    int y = top + 58, w = c->w - 2 * M, gap = 24;
    int bw = 820, sw = w - bw - gap;

    fill_round(c, M, y, bw, 230, 22, YEL);
    draw_button(c, BTN_CROSS, M + 36, y + 52, 34, INK);
    draw_text(c, &f->mono, M + 84, y + 62, "PRESS CROSS TO PACK & UPLOAD", INK, 1);
    Face *bt_face = text_width(&f->logo, "BETA: SEND LOGS", -6) <= bw - 60 ? &f->logo : &f->title;
    draw_text_clip(c, bt_face, M + 30, y + 188, bw - 60, "BETA: SEND LOGS", INK, -4);

    int sx = M + bw + gap;
    uint32_t sbg = a->beta_state > 0 ? BLUE : (a->beta_state < 0 ? RED : th.panel);
    uint32_t sfg = a->beta_state != 0 ? (a->beta_state > 0 ? INK : CREAM) : th.ink;
    fill_round(c, sx, y, sw, 230, 22, sbg);
    if (a->beta_state == 0) dashed_rect(c, sx, y, sw, 230, 4, 14, th.div);
    draw_text(c, &f->mono, sx + 30, y + 46, "UPLOAD STATUS", sfg, 1);
    const char *idle_st = (a->beta_msg[0] && (starts_(a->beta_msg, "SENDING") || starts_(a->beta_msg, "PACKING")))
                          ? a->beta_msg : "READY";
    const char *big_st = a->beta_state > 0 ? "SENT OK" : (a->beta_state < 0 ? "ERROR" : idle_st);
    Face *sf = text_width(&f->big, big_st, -6) <= sw - 60 ? &f->big : &f->logo;
    draw_text_clip(c, sf, sx + 30, y + 176, sw - 60, big_st, sfg, -6);

    char ep[224] = "VPS: ";
    const char *thost = a->telemetry_host[0] ? a->telemetry_host : "62.60.230.108";
    cat(ep, thost);
    char pb[16]; itoa_(a->telemetry_port > 0 ? a->telemetry_port : 8765, pb);
    cat(ep, ":"); cat(ep, pb);
    if (a->beta_msg[0]) { cat(ep, "  |  "); cat(ep, a->beta_msg); }
    draw_text_clip(c, &f->mono, sx + 30, y + 212, sw - 60, ep, a->beta_state != 0 ? sfg : th.dim, 0);

    int ly = y + 292;
    draw_text(c, &f->title, M, ly, "Packs /data/bb_probe logs into a single .zip archive and sends it directly to the beta server.", th.ink, 0);
    draw_text(c, &f->title, M, ly + 42, "Includes: txt, scan, trace, boot, netpool, gvcache, gvw, evpack-*.bin, latest profile-*.bin.", th.ink, 0);
    draw_text(c, &f->title, M, ly + 84, "Excludes: pairs-*.bin, old profile-*.bin, .old / .prev / duplicate files, and any personal data.", th.ink, 0);
    draw_text(c, &f->title, M, ly + 126, "Shortcut: press L2 on 01 GAMES or CROSS here after closing a tested game.", th.ink, 0);

    // Beta plugin self-update status bar (Triangle: check now, Circle: restore previous, Square: toggle never check)
    int uy = ly + 150;
    fill_round(c, M, uy, w, 122, 16, th.panel);
    stroke_rect(c, M, uy, w, 122, 2, th.div);
    const char *u_hdr = a->lang
        ? (a->update_never_check ? "ОБНОВЛЕНИЯ ПЛАГИНА  |  АВТОПРОВЕРКА: НИКОГДА [SQUARE]"
                                 : "ОБНОВЛЕНИЯ ПЛАГИНА  |  АВТОПРОВЕРКА: ВКЛ [SQUARE]")
        : (a->update_never_check ? "PLUGIN UPDATES  |  AUTO-CHECK: NEVER [SQUARE]"
                                 : "PLUGIN UPDATES  |  AUTO-CHECK: ON [SQUARE]");
    draw_text_clip(c, &f->mono, M + 22, uy + 32, w - 44, u_hdr, a->dark_theme ? YEL : INK, 1);

    // One line showing installed plugin version and previous version (+ manual rollback cue when .old exists)
    char vline[192] = "";
    const char *inst_v = a->upd_cur_ver[0] ? a->upd_cur_ver : (a->version[0] ? a->version : "?");
    const char *prev_v = (a->upd_can_rollback && a->upd_prev_ver[0]) ? a->upd_prev_ver : (a->lang ? "НЕТ" : "NONE");
    cat(vline, a->lang ? "УСТАНОВЛЕНО: " : "INSTALLED: ");
    cat(vline, inst_v);
    cat(vline, a->lang ? "  |  ПРЕДЫДУЩАЯ: " : "  |  PREVIOUS: ");
    cat(vline, prev_v);
    if (a->upd_can_rollback) {
        cat(vline, a->lang ? "  |  [CIRCLE] ВЕРНУТЬ ПРЕДЫДУЩУЮ ВЕРСИЮ" : "  |  [CIRCLE] RESTORE PREVIOUS VERSION");
    }
    draw_text_clip(c, &f->mono, M + 22, uy + 68, w - 44, vline, th.ink, 1);

    const char *u_def = a->lang
        ? "Нажмите TRIANGLE для проверки обновлений вручную. Установка только с подтверждением."
        : "Press TRIANGLE to check for beta plugin updates now. Installs only after you confirm.";
    draw_text_clip(c, &f->mono, M + 22, uy + 104, w - 44, a->upd_msg[0] ? a->upd_msg : u_def, th.dim, 0);

    // ENGSEL: the FG path (R2 here); the plugin reads fg_path from config-<CUSA>.ini once at the game start. PROPATH:
    // the PS4 Pro follows the same setting (the old L2 Pro item is gone; pro_try in old files is ignored)
    static const char *const fgp_line[3] = {
        "[R2] FG PATH: AUTO  -  the plugin picks per game (new canvas path, classic 2.36 after a canvas failure)",
        "[R2] FG PATH: NEW  -  the new canvas path; classic 2.36 only on a Pro above 1080p (low memory: FG off)",
        "[R2] FG PATH: CLASSIC 2.36  -  classic 2.36 on every game where it can start" };
    int fgp = (a->fg_path >= 0 && a->fg_path <= 2) ? a->fg_path : 0;
    draw_text_clip(c, &f->mono, M, uy + 158, w, fgp_line[fgp], fgp ? (a->dark_theme ? YEL : RED) : th.dim, 1);
    draw_text_clip(c, &f->mono, M, uy + 192, w,
                   "R2 changes it from the next game start and clears paused PS4 Pro games. A game's own FG path (01 GAMES) wins.", th.dim, 0);
    draw_text_clip(c, &f->mono, M, uy + 226, w,
                   "PS4 Pro (experimental): AUTO tries NEW, then CLASSIC 2.36 by itself. Broken picture on Pro: choose CLASSIC 2.36.", th.dim, 0);
    for (int i = 0; i < a->nlog && i < 2; i++) draw_text(c, &f->mono, M, uy + 272 + i * 34, a->log[i], th.dim, 1);
    if (a->status[0]) draw_text(c, &f->mono, M, c->h - FOOT - 40, a->status, a->beta_state < 0 ? RED : (a->dark_theme ? YEL : INK), 1);
}

// ---- self-update modal prompt & progress screen (EN / RU) ----
static void format_size_kb(uint32_t kb, char *out)
{
    char nb[16];
    out[0] = 0;
    if (kb >= 1024u) {
        uint32_t mb10 = (kb * 10u + 512u) / 1024u;
        itoa_((int)(mb10 / 10u), nb); cat(out, nb);
        cat(out, ".");
        itoa_((int)(mb10 % 10u), nb); cat(out, nb);
        cat(out, " MB (");
        itoa_((int)kb, nb); cat(out, nb);
        cat(out, " KB)");
    } else {
        itoa_((int)kb, nb); cat(out, nb);
        cat(out, " KB");
    }
}

static void draw_update_prompt(Canvas *c, App *a, int top)
{
    Theme th = theme_of(a);
    Fonts *f = a->f;
    int ru = a->lang != 0;
    int y = top + 58, w = c->w - 2 * M, h = c->h - FOOT - 58 - y;
    if (h < 520) h = 520;

    fill_round(c, M, y, w, h, 22, th.panel);
    fill_round(c, M, y, w, 96, 22, YEL);
    fill_rect(c, M, y + 74, w, 22, YEL);
    draw_text_clip(c, &f->title, M + 34, y + 62, w - 68,
                   ru ? "ДОСТУПНО ОБНОВЛЕНИЕ ПЛАГИНА (BETA)" : "BETA PLUGIN UPDATE AVAILABLE", INK, 0);

    int bx = M + 34, bw = w - 68;
    int col_w = (bw - 48) / 3;
    int cy = y + 128;
    uint32_t box_bg = a->dark_theme ? 0xFF11141Bu : 0xFFE4E2DAu;

    const char *cur_v = a->upd_cur_ver[0] ? a->upd_cur_ver : (a->version[0] ? a->version : "?");
    const char *new_v = a->upd_new_ver[0] ? a->upd_new_ver : "?";
    char sz_str[40]; format_size_kb(a->upd_size_kb, sz_str);

    // 3 info cards: Current Version, New Version, Download Size
    const char *lbl[3] = {
        ru ? "ТЕКУЩАЯ ВЕРСИЯ" : "CURRENT VERSION",
        ru ? "НОВАЯ ВЕРСИЯ"   : "NEW VERSION",
        ru ? "РАЗМЕР ЗАГРУЗКИ" : "DOWNLOAD SIZE"
    };
    const char *val[3] = { cur_v, new_v, sz_str };
    for (int i = 0; i < 3; i++) {
        int x = bx + i * (col_w + 24);
        fill_round(c, x, cy, col_w, 132, 16, box_bg);
        stroke_rect(c, x, cy, col_w, 132, 2, i == 1 ? YEL : th.div);
        draw_text_clip(c, &f->mono, x + 22, cy + 40, col_w - 44, lbl[i], th.dim, 1);
        draw_text_clip(c, &f->title, x + 22, cy + 98, col_w - 44, val[i], i == 1 ? (a->dark_theme ? YEL : RED) : th.ink, 0);
    }

    // Changelog box
    int ly = cy + 160;
    fill_round(c, bx, ly, bw, 156, 16, box_bg);
    stroke_rect(c, bx, ly, bw, 156, 2, th.div);
    draw_text_clip(c, &f->mono, bx + 22, ly + 38, bw - 44, ru ? "ИЗМЕНЕНИЯ:" : "CHANGES:", BLUE, 1);
    const char *cl = ru ? (a->upd_changelog_ru[0] ? a->upd_changelog_ru : a->upd_changelog_en)
                        : (a->upd_changelog_en[0] ? a->upd_changelog_en : a->upd_changelog_ru);
    draw_wrapped(c, &f->title, bx + 22, ly + 88, 44, bw - 44, 2,
                 (cl && cl[0]) ? cl : (ru ? "Обновление плагинов VCFG." : "VCFG plugin update."), th.ink, 0);

    // Trust / manual rollback assurance line
    int ny = ly + 186;
    draw_text_clip(c, &f->mono, bx, ny, bw,
                   ru ? "ПОДПИСАННОЕ ОБНОВЛЕНИЕ (ED25519 + SHA-256) - ОТКАТ ВРУЧНУЮ НА 06 BETA"
                      : "SIGNED UPDATE (ED25519 + SHA-256) - RESTORE PREVIOUS VERSION ON 06 BETA", th.dim, 1);

    // Three explicit action buttons on screen
    int ay = ny + 36;
    int btn_w = (bw - 48) / 3;
    int btn_k[3] = { BTN_CROSS, BTN_CIRCLE, BTN_SQUARE };
    uint32_t btn_bg[3] = { YEL, box_bg, box_bg };
    uint32_t btn_fg[3] = { INK, th.ink, th.ink };
    const char *btn_t[3] = {
        ru ? "УСТАНОВИТЬ"   : "INSTALL UPDATE",
        ru ? "ПОЗЖЕ"        : "LATER",
        ru ? "НЕ ПРОВЕРЯТЬ" : "NEVER CHECK"
    };
    for (int i = 0; i < 3; i++) {
        int x = bx + i * (btn_w + 24);
        fill_round(c, x, ay, btn_w, 72, 14, btn_bg[i]);
        if (i != 0) stroke_rect(c, x, ay, btn_w, 72, 2, th.div);
        draw_button(c, btn_k[i], x + 24, ay + 36, 30, i == 0 ? INK : YEL);
        draw_text_clip(c, &f->mono, x + 68, ay + 46, btn_w - 84, btn_t[i], btn_fg[i], 1);
    }

    Hint hh[] = {
        { BTN_CROSS,  ru ? "УСТАНОВИТЬ"   : "INSTALL" },
        { BTN_CIRCLE, ru ? "ПОЗЖЕ"        : "LATER" },
        { BTN_SQUARE, ru ? "НЕ ПРОВЕРЯТЬ" : "NEVER CHECK" }
    };
    draw_footer(c, a, hh, 3);
}

// Safety net after an update: a game did not start right on the new plugins -> the rollback is OFFERED here
// (CROSS restores the previous version, CIRCLE keeps the new one and is not asked again for this version + game).
static void draw_health_prompt(Canvas *c, App *a, int top)
{
    Theme th = theme_of(a);
    Fonts *f = a->f;
    int y = top + 120, w = c->w - 2 * M, h = 420;
    fill_round(c, M, y, w, h, 22, th.panel);
    stroke_rect(c, M, y, w, h, 3, RED);
    draw_text_clip(c, &f->title, M + 36, y + 72, w - 72, "THE UPDATED PLUGINS MAY HAVE BROKEN A GAME", a->dark_theme ? YEL : RED, 0);
    draw_wrapped(c, &f->title, M + 36, y + 140, 44, w - 72, 3, a->upd_changelog_en, th.ink, 0);
    char pv[96] = "PREVIOUS VERSION: ";
    cat(pv, a->upd_prev_ver[0] ? a->upd_prev_ver : "?");
    draw_text_clip(c, &f->mono, M + 36, y + 300, w - 72, pv, th.dim, 1);
    Hint hh[] = { { BTN_CROSS, "RESTORE PREVIOUS VERSION" }, { BTN_CIRCLE, "KEEP THE UPDATE" } };
    draw_footer(c, a, hh, 2);
}

// Over any tab when the app opens (owner, 2026-12-31: players do not know that switch). Older GoldHEN calls it BinLoader, newer Payload Server.
static void draw_bin_off(Canvas *c, App *a, int top)
{
    static const char *n[] = { "1. PS4 Settings > GoldHEN > Server Settings.", "2. Turn on \"Payload Server\" (old GoldHEN: \"BinLoader\").",
                               "3. It is on already? Turn it off and on again.", "Then come back here: this window closes by itself." };
    Theme th = theme_of(a);
    Fonts *f = a->f;
    const int w = 1240, h = 560, x = (c->w - w) / 2, y = top + 90;
    fill_round(c, x - 8, y - 8, w + 16, h + 16, 28, RED);
    fill_round(c, x, y, w, h, 22, th.panel);
    draw_text_clip(c, &f->num, x + 44, y + 100, w - 88, "BINLOADER IS OFF!", RED, -3);
    draw_text_clip(c, &f->mono, x + 44, y + 148, w - 88, "ALSO CALLED: PAYLOAD SERVER", a->dark_theme ? YEL : INK, 1);
    draw_wrapped(c, &f->title, x + 44, y + 208, 44, w - 88, 2, "VCFG gets memory through it. Without it frame generation may not start, or not work well.", th.ink, 0);
    for (int i = 0; i < 4; i++) draw_text_clip(c, &f->title, x + 44, y + 318 + i * 46, w - 88, n[i], i < 3 ? th.ink : th.dim, 0);
    draw_button(c, BTN_CROSS, x + 62, y + h - 40, 40, YEL);
    draw_text(c, &f->mono, x + 106, y + h - 31, "CLOSE", th.ink, 1);
}

static void draw_update_busy(Canvas *c, App *a, int top)
{
    Theme th = theme_of(a);
    Fonts *f = a->f;
    int ru = a->lang != 0;
    int y = top + 140, w = c->w - 2 * M, h = 300;
    fill_round(c, M, y, w, h, 22, th.panel);
    stroke_rect(c, M, y, w, h, 3, YEL);
    draw_text_clip(c, &f->title, M + 36, y + 72, w - 72,
                   ru ? "ОБНОВЛЕНИЕ ПЛАГИНА..." : "UPDATING PLUGIN...", a->dark_theme ? YEL : INK, 0);
    draw_text_clip(c, &f->mono, M + 36, y + 132, w - 72,
                   a->upd_msg[0] ? a->upd_msg : (ru ? "ПОДОЖДИТЕ..." : "PLEASE WAIT..."), th.ink, 1);
    int pct = a->upd_pct < 0 ? 0 : (a->upd_pct > 100 ? 100 : a->upd_pct);
    int bx = M + 36, bw = w - 72, by = y + 186, bh = 36;
    fill_round(c, bx, by, bw, bh, 10, a->dark_theme ? 0xFF11141Bu : 0xFFE4E2DAu);
    if (pct > 0) fill_round(c, bx, by, (bw * pct) / 100, bh, 10, YEL);
    stroke_rect(c, bx, by, bw, bh, 2, th.div);
    draw_text_clip(c, &f->mono, M + 36, y + 264, w - 72,
                   ru ? "НЕ ВЫКЛЮЧАЙТЕ КОНСОЛЬ" : "DO NOT POWER OFF THE CONSOLE", th.dim, 1);
}

// ---- 05 CHECK-UP: what the last start of the chosen game did, at most one thing to change, RETRY, and what concerns the whole console ----
static void cat_kb(char *d, uint32_t kb)   // "214 KB", "11.4 MB"
{
    char nb[16];
    uint32_t mb10 = (kb * 10u + 512u) / 1024u;
    if (kb < 1024u) { itoa_((int)kb, nb); cat(d, nb); cat(d, " KB"); return; }
    itoa_((int)(mb10 / 10u), nb); cat(d, nb);
    if (mb10 < 1000u) { cat(d, "."); itoa_((int)(mb10 % 10u), nb); cat(d, nb); }
    cat(d, " MB");
}
static void cat_n(char *d, int n, const char *one, const char *many) { char nb[16]; itoa_(n, nb); cat(d, nb); cat(d, " "); cat(d, n == 1 ? one : many); }
static void draw_key(Canvas *c, App *a, int btn, int x, int cy)
{
    if (btn != BTN_R3) { draw_button(c, btn, x, cy, 34, a->dark_theme ? YEL : INK); return; }
    fill_round(c, x, cy - 18, 44, 36, 8, a->dark_theme ? YEL : INK);
    draw_text(c, &a->f->mono, x + 7, cy + 9, "R3", a->dark_theme ? INK : CREAM, 0);
}
// One sentence in one or two lines. Two: behind a colon, a full stop or a comma when both parts fit, else where the lines are most alike. Returns the lines.
static int draw_say(Canvas *c, Face *f, int x, int y, int lh, int w, const char *s, uint32_t col)
{
    char l1[128];
    int n = 0, at = -1, best = 0;
    if (text_width(f, s, -3) <= w) { draw_text(c, f, x, y, s, col, -3); return 1; }
    for (; s[n] && n < (int)sizeof(l1) - 1; n++) {
        l1[n] = s[n]; l1[n + 1] = 0;
        if (s[n + 1] != ' ' || !s[n + 2]) continue;
        const int a = text_width(f, l1, -3), b = text_width(f, s + n + 2, -3), stop = s[n] == ':' || s[n] == '.' || s[n] == ',';
        const int bad = (a > b ? a : b) - (stop ? w : 0);
        if (a > w || b > w) continue;
        if (at < 0 || bad < best) { at = n + 1; best = bad; }
    }
    if (at < 0) return draw_wrapped(c, f, x, y, lh, w, 2, s, col, -3);
    for (n = 0; n < at; n++) l1[n] = s[n];
    l1[at] = 0;
    draw_text(c, f, x, y, l1, col, -3);
    draw_text(c, f, x, y + lh, s + at + 1, col, -3);
    return 2;
}
#define CLEAN_LINES 11   // lines of the clean-up list on the screen
static void draw_clean(Canvas *c, App *a, int top)
{
    Theme th = theme_of(a);
    Fonts *f = a->f;
    const int y = top + 58, w = c->w - 2 * M;
    fill_round(c, M, y, w, 190, 22, th.head_bg);
    draw_text(c, &f->mono, M + 34, y + 46, "CLEAN-UP: FILES OF VCFG THAT NOTHING NEEDS ANY MORE", a->dark_theme ? YEL : INK, 1);
    char l[128] = "";
    if (a->clean_files) { cat_n(l, a->clean_files, "file", "files"); cat(l, ", "); cat_kb(l, a->clean_kb); }
    else cat(l, a->clean_msg[0] ? a->clean_msg : "Nothing to clean up.");
    draw_text_clip(c, &f->num, M + 34, y + 124, w - 68, l, th.ink, -3);
    draw_text_clip(c, &f->mono, M + 34, y + 168, w - 68, a->clean_state == CLEAN_NOT_SURE
                   ? "A FOLDER OR A DRIVE COULD NOT BE READ: GAMES THAT SEEM TO BE GONE ARE LEFT ALONE."
                   : "RECORDINGS AND LOGS ONLY. SETTINGS AND WHAT VCFG HAS LEARNED ABOUT A GAME STAY.", th.dim, 0);
    for (int i = 0; i < CLEAN_LINES && a->clean_top + i < a->nclean; i++) {
        const CleanRow *r = &a->clean[a->clean_top + i];
        const int ly = y + 236 + i * 44;
        const Game *g = 0;
        for (int k = 0; k < a->ngames && !g; k++) { int same = 1; for (int j = 0; j < 10 && same; j++) { same = a->games[k].id[j] == r->id[j]; if (!r->id[j]) break; } if (same) g = &a->games[k]; }
        draw_text(c, &f->mono, M + 34, ly, r->id, th.ink, 1);
        draw_text_clip(c, &f->mono, M + 250, ly, w - 860, r->gone ? "not on this console" : g && g->title[0] ? g->title : "an older version of the game", r->gone ? th.dim : th.ink, 0);
        char v[64] = ""; cat_n(v, r->files, "file", "files"); cat(v, r->gone ? "" : " of an older version");
        draw_text(c, &f->mono, M + w - 590, ly, v, th.dim, 0);
        char s[24] = ""; cat_kb(s, r->kb);
        draw_text(c, &f->mono, M + w - 34 - text_width(&f->mono, s, 0), ly, s, th.ink, 0);
    }
    if (a->nclean > CLEAN_LINES) { char m[48] = ""; cat_n(m, a->nclean, "game", "games"); cat(m, " IN ALL"); draw_text(c, &f->mono, M + 34, y + 236 + CLEAN_LINES * 44, m, th.dim, 1); }
    Hint h[] = { { BTN_CIRCLE, "BACK" }, { BTN_CROSS, "CLEAN UP" }, { BTN_UD, "SCROLL" } };
    draw_footer(c, a, h, !a->clean_files ? 1 : a->nclean > CLEAN_LINES ? 3 : 2);
}
static void draw_checkup(Canvas *c, App *a, int top)
{
    if (a->clean_open) { draw_clean(c, a, top); return; }
    Theme th = theme_of(a);
    Fonts *f = a->f;
    const int y = top + 58, w = c->w - 2 * M;
    const uint32_t hot = a->dark_theme ? YEL : RED;
    Hint h[7];
    int nh = 0;
    if (!a->ngames) draw_text(c, &f->title, M, y + 60, "No games found on this console.", th.ink, 0);
    else {
        const Game *g = &a->games[a->sel];
        const CuOut *o = &g->cu.out;
        // ---- 1. one sentence ----
        const int h1 = 344;
        fill_round(c, M, y, w, h1, 22, th.panel);
        fill_round(c, M, y, 18, h1, 9, o->kind == CUK_GOOD ? BLUE : o->kind == CUK_FULL ? YEL : o->kind == CUK_BAD ? RED : th.div);
        const int isz = 168, tx = M + 44 + isz + 34, tw = w - (tx - M) - 34;
        if (g->icon) blit_scaled(c, g->icon, g->iw, g->ih, M + 44, y + 30, isz, isz, 14);
        else hatch(c, M + 44, y + 30, isz, isz, 14, INK, 0xFF232323u, 34);
        char id[96] = ""; cat(id, g->id); cat(id, "  "); cat(id, g->title);
        draw_text_clip(c, &f->mono, tx, y + 46, tw, id, th.dim, 0);
        const int lines = draw_say(c, &f->num, tx, y + 130, 80, tw, o->say, th.ink);
        int ly = y + 130 + lines * 80 - 22;
        if (o->note[0]) draw_wrapped(c, &f->title, tx, ly, 44, tw, lines > 1 ? 1 : 2, o->note, th.ink, 0);
        if (o->small[0]) draw_text_clip(c, &f->mono, tx, y + h1 - 24, tw, o->small, th.dim, 0);
        // ---- 2. at most one thing to change ---- 3. RETRY, only when something is given up in this game; alone it has the place of the first
        const int done = g->cu.done != CUS_NONE, sug = done ? g->cu.done : o->sug, h2 = 128;
        int y3 = y + h1 + 16;
        const int calm = o->kind == CUK_GOOD || o->kind == CUK_FULL || (o->kind == CUK_IDLE && !o->note[0]);   // else the line under the sentence says what to do
        if (sug || (calm && !g->cu.in.paused)) {
            fill_round(c, M, y3, w, h2, 22, sug && !done ? YEL : th.panel);
            if (sug) {
                draw_button(c, BTN_CROSS, M + 44, y3 + h2 / 2, 46, done ? (a->dark_theme ? YEL : INK) : INK);
                draw_text_clip(c, &f->title, M + 124, y3 + 56, w - 158, cu_sug_say(sug, done ? 2 : 0), done ? th.ink : INK, 0);
                draw_text_clip(c, &f->mono, M + 124, y3 + 98, w - 158, done ? "FROM THE NEXT START OF THE GAME. CROSS TAKES IT BACK." : cu_sug_say(sug, 1), done ? th.dim : INK, 0);
                h[nh++] = (Hint){ BTN_CROSS, done ? "TAKE BACK" : "DO IT" };
            } else draw_text(c, &f->title, M + 44, y3 + h2 / 2 + 13, "NOTHING TO CHANGE", th.dim, 0);
            y3 += h2 + 16;
        }
        if (g->cu.in.paused) {
            fill_round(c, M, y3, w, h2, 22, th.panel);
            draw_key(c, a, BTN_R3, M + 44, y3 + h2 / 2);
            draw_text_clip(c, &f->title, M + 124, y3 + 56, w - 158, "RETRY: VCFG TRIES AGAIN AT THE NEXT START", hot, 0);
            draw_text_clip(c, &f->mono, M + 124, y3 + 98, w - 158, cu_paused_say(g->cu.in.paused), th.ink, 0);
            h[nh++] = (Hint){ BTN_R3, "RETRY" };
            y3 += h2 + 16;
        }
        // ---- 4. the console ----
        int cy = y3 + 30;
        draw_text(c, &f->mono, M, cy, "THIS CONSOLE", BLUE, 1); cy += 38;
        if (a->status[0]) { draw_text_clip(c, &f->mono, M, cy, w, a->status, hot, 0); cy += 34; }
        for (int i = 0; i < a->ninst && cy < c->h - FOOT - 50; i++) { draw_text_clip(c, &f->mono, M, cy, w, a->inst[i], a->inst_bad ? (a->dark_theme ? YEL : RED) : th.ink, 0); cy += 34; }
        if (a->old_recipes && cy < c->h - FOOT - 16) {
            char m[96] = ""; cat_n(m, a->old_recipes, "game was", "games were"); cat(m, " on old manual settings and "); cat(m, a->old_recipes == 1 ? "is" : "are"); cat(m, " automatic again.");
            draw_text_clip(c, &f->mono, M, cy, w, m, th.ink, 0); cy += 34;
        }
    }
    h[nh++] = (Hint){ BTN_TRIANGLE, "CLEAN-UP" };
    if (a->ngames) { h[nh++] = (Hint){ BTN_SQUARE, "LAUNCH GAME" }; h[nh++] = (Hint){ BTN_LR, "OTHER GAME" }; }
    draw_footer(c, a, h, nh);
}

void app_draw(Canvas *c, App *a)
{
    Theme th = theme_of(a);
    fill_rect(c, 0, 0, c->w, c->h, th.bg);
    int top = draw_header(c, a);
    if (a->upd_busy) {
        draw_update_busy(c, a, top);
        return;
    }
    if (a->upd_prompt == 2) {
        draw_health_prompt(c, a, top);
        return;
    }
    if (a->upd_prompt) {
        draw_update_prompt(c, a, top);
        return;
    }
    if (a->tab == TAB_GAMES && !a->detail) {
        draw_games(c, a, top);
        Hint h[] = { { BTN_LR, "BROWSE" }, { BTN_CROSS, "TOGGLE" }, { BTN_TRIANGLE, "SETTINGS" }, { BTN_SQUARE, "LAUNCH GAME" }, { BTN_L2, "BETA: SEND LOGS" } };
        draw_footer(c, a, h, 5);
    } else if (a->tab == TAB_GAMES) {
        Game *g = &a->games[a->sel];
        char head[64] = "SETTINGS / "; cat(head, g->id);
        draw_detail(c, a, top, g, &g->s, head);
        Hint h[] = { { BTN_UD, "SELECT" }, { BTN_LR, "CHANGE" }, { BTN_TRIANGLE, "CHECK-UP" }, { BTN_SQUARE, "LAUNCH GAME" }, { BTN_CIRCLE, "BACK" } };
        draw_footer(c, a, h, 5);
    } else if (a->tab == TAB_DEFAULTS) {
        draw_detail(c, a, top, 0, &a->defaults, "DEFAULTS FOR EVERY GAME");
        Hint h[] = { { BTN_UD, "SELECT" }, { BTN_LR, "CHANGE" }, { BTN_CROSS, "APPLY TO ALL" } };
        draw_footer(c, a, h, 3);
    } else if (a->tab == TAB_OVERLAY) {
        Settings s = a->defaults;
        Row r[6];
        r[0] = (Row){ "Position", "", 0, 0 }; cat(r[0].value, corner_name(a->overlay_pos ? a->overlay_pos : 0));
        r[1] = (Row){ "Opacity", "", 2, a->overlay_opacity / 10 };
        r[2] = (Row){ "Shown in", "", 0, 0 }; cat(r[2].value, "ALL GAMES");
        r[3] = (Row){ "Menu hotkey", "", 0, 0 };
        if (a->rec) {   // live: the largest set held together so far
            if (!a->rec_peak) cat(r[3].value, "PRESS BUTTONS...");
            else for (int i = 0; i < 6; i++) if (a->rec_peak & k_menu_combo_bits[i]) { if (r[3].value[0]) cat(r[3].value, "+"); cat(r[3].value, k_menu_combo_btn[i]); }
        }
        else menu_combo_name(a->menu_combo, r[3].value, (int)sizeof(r[3].value));
        r[4] = (Row){ "With FG off", "", 0, 0 }; cat(r[4].value, a->post_only ? "SHARPEN" : a->overlay_only ? "OVERLAY ONLY" : "NO PLUGIN");
        r[5] = (Row){ "Notifications", "", 1, a->notify }; cat(r[5].value, a->notify ? "ON" : "OFF");
        (void)s;
        draw_rows(c, a, M + 520, top + 58, c->w - 2 * M - 520, "PERFORMANCE OVERLAY", "60", "GAME 30 / GPU 1.7 MS", r, 6, a->row);
        draw_text(c, &a->f->mono, M, top + 120, "SHOWS GAME FPS,", th.ink, 1);
        draw_text(c, &a->f->mono, M, top + 162, "FRAMES ON SCREEN", th.ink, 1);
        draw_text(c, &a->f->mono, M, top + 204, "AND GPU TIME", th.ink, 1);
        if (a->rec) {
            draw_text(c, &a->f->mono, M, top + 288, "PRESS YOUR BUTTONS TOGETHER", RED, 1);
            draw_text(c, &a->f->mono, M, top + 330, "(L1 R1 L2 R2 L3 R3), THEN CROSS", RED, 1);
            draw_text(c, &a->f->mono, M, top + 372, "TO SAVE. CIRCLE: CANCEL.", th.dim, 1);
        } else if (a->row == 5) {
            draw_text(c, &a->f->mono, M, top + 288, "NOTIFICATIONS: THE MESSAGES", th.ink, 1);
            draw_text(c, &a->f->mono, M, top + 330, "OF VCFG THAT COME UP IN", th.ink, 1);
            draw_text(c, &a->f->mono, M, top + 372, "A GAME. FOR ALL GAMES, FROM", th.ink, 1);
            draw_text(c, &a->f->mono, M, top + 414, "THE NEXT START OF THE GAME.", th.dim, 1);
        } else {
            draw_text(c, &a->f->mono, M, top + 288, "MENU HOTKEY: HOLD THE", th.ink, 1);
            draw_text(c, &a->f->mono, M, top + 330, "BUTTONS 3 SECONDS IN A GAME.", th.ink, 1);
            draw_text(c, &a->f->mono, M, top + 372, a->rec_msg[0] ? a->rec_msg : "APPLIES AT NEXT GAME START.", a->rec_msg[0] ? RED : th.dim, 1);
        }
        Hint h[] = { { BTN_UD, "SELECT" }, { BTN_LR, "CHANGE" }, { BTN_CROSS, a->rec ? "SAVE HOTKEY" : "RECORD HOTKEY" } };
        draw_footer(c, a, h, a->row == 3 ? 3 : 2);
    } else if (a->tab == TAB_CHECK) {
        draw_checkup(c, a, top);
    } else if (a->tab == TAB_BETA) {
        draw_beta(c, a, top);
        Hint h[7];
        int nh = 0;
        h[nh++] = (Hint){ BTN_CROSS, "BETA: SEND LOGS" };
        h[nh++] = (Hint){ BTN_TRIANGLE, a->lang ? "ПРОВЕРИТЬ ОБНОВЛЕНИЕ" : "CHECK UPDATE" };
        if (a->upd_can_rollback) {
            h[nh++] = (Hint){ BTN_CIRCLE, a->lang ? "ВЕРНУТЬ ПРЕДЫДУЩУЮ" : "RESTORE PREVIOUS" };
        }
        h[nh++] = (Hint){ BTN_SQUARE, a->lang ? (a->update_never_check ? "АВТОПРОВЕРКА: НЕТ" : "АВТОПРОВЕРКА: ВКЛ")
                                              : (a->update_never_check ? "AUTO-CHECK: NEVER" : "AUTO-CHECK: ON") };
        h[nh++] = (Hint){ BTN_R2, a->fg_path == 1 ? "FG PATH: NEW" : a->fg_path == 2 ? "FG PATH: CLASSIC" : "FG PATH: AUTO" };
        h[nh++] = (Hint){ BTN_LR, "TABS (L1/R1)" };
        draw_footer(c, a, h, nh);
    } else {
        draw_install(c, a, top);
        Hint h[] = { { BTN_CROSS, a->turned_off ? "TURN ON" : "INSTALL" }, { BTN_SQUARE, "TURN OFF" }, { BTN_R2, "WIPE ALL" }, { BTN_TRIANGLE, "DEBUG LOG" }, { BTN_L2, "NET SEND" }, { BTN_CIRCLE, "REPORT" } };
        draw_footer(c, a, h, 6);
    }
    if (a->bin_off) draw_bin_off(c, a, top);
}

// ---- input ----
static void step(int *v, int dir, int lo, int hi, int wrap) { *v += dir; if (*v < lo) *v = wrap ? hi : lo; if (*v > hi) *v = wrap ? lo : hi; }
static void change(Settings *s, int row, int dir)
{
    switch (row) {
    case 0: s->fg = !s->fg; break;
    case 1: s->preset = (s->preset + (dir > 0 ? 1 : 2)) % 3; break;   // QUALITY -> FAST -> SHARP, as the in-game menu
    case 2: step(&s->sharp, dir * 10, 0, 100, 0); break;
    case 3: step(&s->enhance, dir, 0, 2, 1); break;
    case 4: step(&s->overlay, dir, 0, 8, 1); break;
    case 5: s->b30 = !s->b30; break;
    case 6: s->shq = !s->shq; break;
    case 7: s->fg_ver = s->fg_ver == 2 ? 1 : 2; break;
    case 8: {
        static const int hzs[3] = { 60, 100, 120 };
        int i = (s->target_hz == 120) ? 2 : (s->target_hz == 100 ? 1 : 0);
        s->target_hz = hzs[(i + (dir > 0 ? 1 : 2)) % 3];
        break;
    }
    case 9: {
        int m = s->fg_mult >= 3 && s->fg_mult <= MULT_AUTO ? s->fg_mult : 2;   // X2, X3, X4, AUTO, as the in-game menu
        s->fg_mult = dir > 0 ? (m == MULT_AUTO ? 2 : m + 1) : (m == 2 ? MULT_AUTO : m - 1);
        break;
    }
    }
}
// The FPS lock counts up from 20, and 120 comes behind 60 when the game gets 100 / 120 Hz
static void lock_step(int *v, int dir, int hfr)
{
    int n = hfr ? LOCK_FREE + 1 : LOCK_FREE, at = *v == LOCK_FREE && hfr ? LOCK_FREE : *v >= 1 && *v < LOCK_FREE ? *v - 1 : LOCK_FREE - 1;   // 0..7 = 20..55, 8 = 60, 9 = 120
    at = (at + dir + n) % n;
    *v = at == LOCK_FREE ? LOCK_FREE : at == LOCK_FREE - 1 ? 0 : at + 1;
}
// Rows 11..17: the game's own. With FG off the plugin is mapped as long as one of the rows that work without it is set.
static void change_opt(Game *g, int row, int dir)
{
    GameOpt *o = &g->opt;
    switch (row) {
    case 11: lock_step(&g->dev.fps_lock, dir, g->s.target_hz >= 100); o->changed |= OPTB_LOCK; break;
    case 12: step(&o->rscale, dir, 0, 4, 1); o->changed |= OPTB_RSCALE; break;
    case 13: o->ups = !o->ups; o->changed |= OPTB_UPS; break;
    case 14: o->uncap = !o->uncap; o->changed |= OPTB_UNCAP; break;
    case 15: o->hud = !o->hud; o->changed |= OPTB_HUD; break;
    case 16: o->gv = !o->gv; o->changed |= OPTB_GV; break;
    case 17: o->force = !o->force; o->changed |= OPTB_FORCE; break;
    case 18: g->fgp_sel = (g->fgp_sel + (dir > 0 ? 1 : FGS_COUNT - 1)) % FGS_COUNT; break;
    }
    if (!g->s.fg && row <= 14 && g->menu_off != 1) g->menu_off = opt_works_alone(g) ? 2 : 0;   // 1: the game's own menu said so
}
static void set_msg(App *a, const char *s) { a->rec_msg[0] = 0; cat(a->rec_msg, s); }
// Recording of the hotkey (Cross starts it, Cross saves): the largest set of L1 R1 L2 R2 L3 R3 held at the same moment during
// the latest press. Other buttons are ignored while recording, so Cross and Circle never end up in the combination.
int app_pad(App *a, uint32_t held)
{
    if (!a->rec) return 0;
    held &= MENU_COMBO_ALLOWED;
    int redraw = 0;
    if (held && !a->rec_prev) { a->rec_peak = held; redraw = 1; }   // a new press starts over
    else if (held && __builtin_popcount(held) > __builtin_popcount(a->rec_peak)) { a->rec_peak = held; redraw = 1; }
    a->rec_prev = held;
    return redraw;
}
static void rec_finish(App *a)
{
    uint32_t m = a->rec_peak;
    a->rec = 0; a->rec_peak = 0; a->rec_prev = 0;
    if (menu_combo_buttons(m) < 2) set_msg(a, "NOT SAVED: PRESS TWO BUTTONS OR MORE.");
    else { a->menu_combo = m; a->dirty = 1; set_msg(a, ""); }
}
// 05 CHECK-UP. CROSS does the one thing that is offered, or takes it back; the platform layer looks for the files (ACT_CLEAN_LOOK) and deletes them.
static int checkup_input(App *a, uint32_t b)
{
    if (a->clean_open) {
        if (b & PAD_UP && a->clean_top > 0) a->clean_top--;
        if (b & PAD_DOWN && a->clean_top + CLEAN_LINES < a->nclean) a->clean_top++;
        if (b & PAD_CIRCLE) a->clean_open = 0;
        return b & PAD_CROSS && a->clean_files ? ACT_CLEAN_OLD : ACT_NONE;
    }
    if (b & PAD_TRIANGLE) { a->clean_open = 1; a->clean_top = 0; a->clean_msg[0] = 0; return ACT_CLEAN_LOOK; }
    if (!a->ngames) return ACT_NONE;
    const Game *g = &a->games[a->sel];
    int dir = b & (PAD_RIGHT | PAD_L2) ? 1 : b & PAD_LEFT ? -1 : 0;
    if (dir) { step(&a->sel, dir, 0, a->ngames - 1, 1); a->status[0] = 0; return ACT_NONE; }
    if (b & PAD_R3 && g->cu.in.paused) return ACT_RETRY_GAME;
    if (b & PAD_CROSS && (g->cu.done || g->cu.out.sug)) return ACT_SUGGEST;
    return b & PAD_SQUARE ? ACT_LAUNCH : ACT_NONE;
}
int app_input(App *a, uint32_t b)
{
    int armed = a->clean_armed; a->clean_armed = 0;   // any other button cancels the delete confirmation
    if (a->upd_busy) return ACT_NONE;
    if (a->upd_prompt == 2) {   // safety net: the user decides, nothing is rolled back silently
        if (b & PAD_CROSS) { a->upd_prompt = 0; return ACT_UPDATE_ROLLBACK; }
        if (b & PAD_CIRCLE) { a->upd_prompt = 0; return ACT_UPDATE_HEALTH_KEEP; }
        return ACT_NONE;
    }
    if (a->upd_prompt) {   // modal update prompt: explicit user choice only (no silent install)
        if (b & PAD_CROSS) return ACT_UPDATE_INSTALL;
        if (b & PAD_CIRCLE) { a->upd_prompt = 0; return ACT_UPDATE_DECLINE; }
        if (b & PAD_SQUARE) { a->upd_prompt = 0; a->update_never_check = 1; return ACT_UPDATE_NEVER; }
        return ACT_NONE;
    }
    if (a->bin_off) {   // the first press only closes the window
        if (b & (PAD_CROSS | PAD_CIRCLE)) a->bin_off = 0;
        return b & PAD_OPTIONS ? ACT_SAVE_EXIT : ACT_NONE;
    }
    if (a->rec) {   // recording the hotkey: Cross saves, Circle cancels, the rest belongs to the recording
        if (b & PAD_CROSS) rec_finish(a);
        else if (b & PAD_CIRCLE) { a->rec = 0; a->rec_peak = 0; a->rec_prev = 0; set_msg(a, "CANCELLED."); }
        return ACT_NONE;
    }
    if (b & PAD_L1) { step(&a->tab, -1, 0, TAB_COUNT - 1, 1); a->detail = 0; a->clean_open = 0; a->row = 0; return ACT_NONE; }
    if (b & PAD_R1) { step(&a->tab, 1, 0, TAB_COUNT - 1, 1); a->detail = 0; a->clean_open = 0; a->row = 0; return ACT_NONE; }
    if (b & PAD_OPTIONS) return ACT_SAVE_EXIT;
    if (a->tab == TAB_GAMES && !a->detail) {
        if (b & PAD_LEFT && a->sel > 0) a->sel--;
        if (b & PAD_RIGHT && a->sel + 1 < a->ngames) a->sel++;
        if (b & PAD_CROSS && a->ngames && a->games[a->sel].installed && !fg_locked(a->games[a->sel].testing)) {
            a->games[a->sel].s.fg = !a->games[a->sel].s.fg;
            if (!a->games[a->sel].s.fg) a->games[a->sel].s.target_hz = 60;   // F4: turning FG off resets target_hz so plugin won't load & switch TV
            a->games[a->sel].menu_off = 0;   // on the card FG off means no plugin at all
            a->dirty = 1;
        }
        if (b & PAD_TRIANGLE && a->ngames) { a->detail = 1; a->row = 0; }
        if (b & PAD_L2) { a->tab = TAB_BETA; return ACT_BETA_SEND; }
        if (b & PAD_SQUARE) return a->ngames ? ACT_LAUNCH : ACT_SAVE_EXIT;
        return ACT_NONE;
    }
    if (a->tab == TAB_BETA) {
        if (b & PAD_CROSS) return ACT_BETA_SEND;
        if (b & PAD_TRIANGLE) return ACT_UPDATE_CHECK;
        if ((b & PAD_CIRCLE) && a->upd_can_rollback) return ACT_UPDATE_ROLLBACK;
        if (b & PAD_SQUARE) return ACT_UPDATE_TOGGLE_NEVER;
        if (b & PAD_R2) return ACT_FG_PATH_CYCLE;    // ENGSEL: FG path AUTO -> NEW -> CLASSIC 2.36
        return ACT_NONE;
    }
    Settings *s = a->tab == TAB_GAMES ? &a->games[a->sel].s : &a->defaults;
    int rows = 6;   // 03 OVERLAY; the settings panels go by settings_row_step
    if (a->tab == TAB_INSTALL) {
        if (b & PAD_R2) {
            if (armed == 1) { a->status[0] = 0; return ACT_CLEAN; }
            a->clean_armed = 1; a->status[0] = 0; cat(a->status, "PRESS R2 AGAIN TO DELETE EVERY VCFG FILE, SETTINGS AND LOGS TOO. ANY OTHER BUTTON CANCELS."); return ACT_NONE;
        }
        if (b & PAD_CROSS) return ACT_INSTALL;
        if (b & PAD_SQUARE) {   // SQUARE launches a game on the first tab: asked twice too
            if (a->turned_off) { a->status[0] = 0; cat(a->status, "VCFG IS ALREADY TURNED OFF. CROSS TURNS IT ON."); return ACT_NONE; }
            if (armed == 2) { a->status[0] = 0; return ACT_REMOVE; }
            a->clean_armed = 2; a->status[0] = 0; cat(a->status, "PRESS SQUARE AGAIN TO TURN VCFG OFF. SETTINGS AND LOGS STAY. ANY OTHER BUTTON CANCELS."); return ACT_NONE;
        }
        if (b & PAD_TRIANGLE) return ACT_DEBUG;
        if (b & PAD_L2) return ACT_TELEMETRY_TOGGLE;
        if (b & PAD_CIRCLE) return ACT_REPORT;
        return ACT_NONE;
    }
    if (a->tab == TAB_CHECK) return checkup_input(a, b);
    int settings_tab = a->tab == TAB_GAMES || a->tab == TAB_DEFAULTS;   // rows that do not apply are hidden and skipped
    int lock20 = settings_lock20(a, a->tab == TAB_GAMES ? &a->games[a->sel] : 0);
    if (settings_tab && !settings_row_visible(s, lock20, a->row)) a->row = settings_row_step(s, lock20, a->row, -1);
    if (b & PAD_UP) { if (settings_tab) a->row = settings_row_step(s, lock20, a->row, -1); else step(&a->row, -1, 0, rows - 1, 1); }
    if (b & PAD_DOWN) { if (settings_tab) a->row = settings_row_step(s, lock20, a->row, 1); else step(&a->row, 1, 0, rows - 1, 1); }
    int dir = (b & PAD_RIGHT) ? 1 : (b & PAD_LEFT) ? -1 : 0;
    if (dir) {
        if (a->tab == TAB_OVERLAY) {
            if (a->row == 0) {
                step(&a->overlay_pos, dir, 1, 8, 1);
                int corner = (a->overlay_pos - 1) / 2;
                if (a->defaults.overlay > 0) a->defaults.overlay = corner * 2 + ((a->defaults.overlay - 1) & 1) + 1;
                for (int i = 0; i < a->ngames; i++)
                    if (a->games[i].s.overlay > 0) a->games[i].s.overlay = corner * 2 + ((a->games[i].s.overlay - 1) & 1) + 1;
            }
            else if (a->row == 1) { step(&a->overlay_opacity, dir * 10, 20, 100, 0); a->opacity_dirty = 1; }
            else if (a->row == 4) {   // NO PLUGIN, OVERLAY ONLY (issue #41: FG-off games keep the counter), SHARPEN (that and the sharpening)
                int v = a->post_only ? 2 : a->overlay_only;
                step(&v, dir, 0, 2, 1);
                a->overlay_only = v > 0; a->post_only = v == 2;
            }
            else if (a->row == 5) a->notify = !a->notify;
            else if (a->row == 3) {   // presets; a recorded combination continues from the start / the end of the list
                int i = menu_combo_index(a->menu_combo); if (i < 0) i = dir > 0 ? -1 : MENU_COMBO_COUNT;
                step(&i, dir, 0, MENU_COMBO_COUNT - 1, 1); a->menu_combo = menu_combo_from_index(i); set_msg(a, "");
            }
        }
        else if (a->tab == TAB_DEFAULTS && a->row == 10) a->dark_theme = !a->dark_theme;
        else if (!(a->row == 0 && a->tab == TAB_GAMES && fg_locked(a->games[a->sel].testing))) {
            if (a->row >= 11) change_opt(&a->games[a->sel], a->row, dir);
            else change(s, a->row, dir);
            if (a->row == 0 && a->tab == TAB_GAMES) a->games[a->sel].menu_off = !s->fg && opt_works_alone(&a->games[a->sel]) ? 2 : 0;   // the player's own word here; the rows below it stay in force
        }
        a->dirty = 1;
    }
    if (a->tab == TAB_GAMES && (b & PAD_TRIANGLE)) {
        a->tab = TAB_CHECK; a->detail = 0; a->row = 0;
        return ACT_SAVE;
    }
    if (a->tab == TAB_GAMES && (b & PAD_SQUARE)) return ACT_LAUNCH;
    if (a->tab == TAB_OVERLAY && a->row == 3 && (b & PAD_CROSS)) { a->rec = 1; a->rec_prev = a->rec_peak = 0; set_msg(a, ""); }
    if (b & PAD_CIRCLE) { a->detail = 0; return ACT_SAVE; }
    if (a->tab == TAB_DEFAULTS && (b & PAD_CROSS)) {
        for (int i = 0; i < a->ngames; i++) if (!a->games[i].testing) {
            int keep_off_hz = (!a->games[i].s.fg && !a->defaults.fg) ? 60 : a->defaults.target_hz;
            a->games[i].s = a->defaults;
            if (!a->games[i].s.fg) a->games[i].s.target_hz = keep_off_hz > 60 && a->games[i].s.target_hz > 60 ? 60 : keep_off_hz;
        }
        a->dirty = 1;
    }
    return ACT_NONE;
}
