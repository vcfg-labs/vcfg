#!/usr/bin/env python3
"""The menu as the player sees it: the real main.c osd_build_slot, opt_status.h and overlay/vov.c draw every row with every value and
state, and every piece of text that is drawn is looked at.

1. 200000 menus of settings and states at random: no text is cut (by a copy, by the panel's edge, by the text beside it), no character
   is missing in the font, the line above the rows and the bottom line belong to the selected row, and the rows stand where they
   stood whatever row is selected.
2. Cases by hand: the bottom line while a restart or a new output rate is asked about, a message in the open menu and its end, a
   message without the menu, a game that sees the buttons, one number when nothing is generated, long names of games, why frame
   generation is off in the player's words, for a row that has nothing to say itself too.
3. A row of no use stays until the menu is closed. The buffers for messages are as long as the longest one.
4. The FPS counter with every badge ("QUALITY X4 120HZ"), at 1280x720 and 1920x1080, in all four corners: whole, and on the screen.
Nowhere a word of the old names (L3, 2.37, Render scale, Upscaler, FG version): they are for the log.
Broken copies fail.
"""
import pathlib
import re
import subprocess
import sys
import tempfile
import json

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC, OVL = ROOT / "classic" / "source", ROOT / "overlay"
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
MAIN = (SRC / "main.c").read_text(encoding="utf-8", errors="replace")
OPT = (SRC / "opt_status.h").read_text(encoding="utf-8")
VOV = (OVL / "vov.c").read_text(encoding="utf-8")
OUT = ROOT / "build" / "tests" / "menu_draw"


def fn(t: str, sig: str) -> str:
    i = t.index(sig)
    return t[i:t.index("\n}\n", i) + 3]


def vov_c(t: str) -> str:   # the same drawing, and every text() is told to see()
    t = t.replace("static int text(Canvas *c,", "static int text_drawn(Canvas *c,", 1)
    a = "static uint32_t hash(const void *p"
    assert t.count(a) == 1
    return t.replace(a, "static void see(const VovFont *f, int x, int y, const char *s, int track, int max_x, unsigned w);\n"
                     "static int text(Canvas *c, const VovFont *f, int x, int y, const char *s, int fg, int bg, int track, int max_x)\n"
                     "{ see(f, x, y, s, track, max_x, c->w); return text_drawn(c, f, x, y, s, fg, bg, track, max_x); }\n" + a)


HOST = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "vov_seen.c"
#include "opt_status.h"
@CFG_T@
@TOAST@
static fg_config_t g_cfg, g_menu_edit;
static OptState S;
static volatile int g_menu_open = 1, g_menu_sel, g_menu_row, g_menu_seen;
static volatile uint32_t g_menu_drawn, g_flips, g_vo_submit_flips;
static volatile uint64_t g_pad_game_t = 1, g_hz_confirm_until;
static int g_canvas_mode = 1, g_fg_off, g_vov_state = 1, g_vov_req, g_out_hz = 60, g_st_fg_on, cv_c236_user_off;
static uint32_t g_bw = 1920, g_bh = 1080, g_osd_real_fps_x10 = 401, g_osd_out_fps_x10 = 1200, g_last_gpu_ms_x100, cv_last_seq, cv_last_used_c236, g_cv_c236;
static uint64_t g_osd_toast_until;
static char g_inert_reason[32], g_vov_title[48] = "TITLE00001";
static const uint8_t *g_vov_pal, *g_vov_pix;
#define OSD_FLAG_DBG_MARK 0u
#define vov_wh(w, h, a, f) ((w) << 16 | (h))
static uint64_t sceKernelGetProcessTime(void) { return 1000; }
static int vov_ready(void) { return 1; }
static uint32_t g_em = 2; static uint32_t fg_eff_mult_now(void) { return g_em; }
static int menu_gv_canvas(void) { return 1; }
static int g_bad; static const char *g_part = "";
#define BAD(...) do { if (g_bad++ < 12) { printf("%s: ", g_part); printf(__VA_ARGS__); printf("\n"); } } while (0)
static int g_copy_title;
static void vov_cpy(char *d, const char *s, int n) { int i = 0; for (; s[i] && i < n - 1; i++) d[i] = s[i]; d[i] = 0; if (s[i] && s != g_vov_title) BAD("cut by a copy: %s", s); }
static void opt_state_now(const fg_config_t *c, OptState *s) { (void)c; *s = S; }
@FNS@
static uint8_t mem[VOV_MEM_SZ];
typedef struct { int x, y, x2; char s[80]; } Seen;
static Seen R[64]; static int nR;
static void see(const VovFont *f, int x, int y, const char *s, int track, int max_x, unsigned W)
{
    if (!*s) return;
    const int w = text_w(f, s, track), lim = max_x ? max_x : (int)W;
    for (const char *p = s; *p;) { const int cp = next_cp(&p); if (cp && !glyph(f, cp)) BAD("a character the font lacks: %s", s); }
    if (x + w > lim) BAD("cut by the panel: %s (%d of %d)", s, w, lim - x);
    for (int i = 0; i < nR; i++) if (R[i].y / 2 == y / 2 && x < R[i].x2 && R[i].x < x + w) BAD("one on the other: %s, %s", R[i].s, s);
    if (nR < 64) { R[nR].x = x; R[nR].y = y; R[nR].x2 = x + w; snprintf(R[nR++].s, 80, "%s", s); }
}
static unsigned g_h;
static uint32_t g_xy, g_w;
static void draw(void)
{
    static const char *const old[] = { "L3", "2.37", "Render scale", "RENDER SCALE", "FG version", "FG VERSION", "Upscaler", "UPSCALER" };
    uint32_t xy = 0, wh = 0; nR = 0; for (int i = 0; i < (int)VOV_NBUF; i++) g_hash[i] = 0; osd_build_slot(0, &xy, &wh, 3); g_h = wh & 0xFFFFu; g_w = wh >> 16; g_xy = xy;
    for (int i = 0; i < nR; i++) for (unsigned k = 0; k < sizeof(old) / sizeof(old[0]); k++) if (strstr(R[i].s, old[k])) BAD("an old name on the screen: %s", R[i].s);
}
static int has(const char *s) { for (int i = 0; i < nR; i++) if (!strcmp(R[i].s, s)) return 1; return 0; }
static int row_y(const char *label) { for (int i = 0; i < nR; i++) if (!strcmp(R[i].s, label)) return R[i].y; return -1; }
static void base(void)
{
    memset(&S, 0, sizeof(S)); memset(&g_menu_edit, 0, sizeof(g_menu_edit));
    S.framegen = S.started = S.fg_path = S.canvas_mode = S.active_ver = S.nmid = S.mode8 = S.upscaler = S.game_vectors = S.hud_protect = S.ask = 1;
    S.eff_mult = S.fg_mult = 2; S.fps_lock = S.out_hz = S.target_hz = 60; S.rm = OPT_RM_OPEN; S.uc = OPT_UC_OPEN; S.cv_gv_state = 3;
    g_out_hz = 60; g_pad_game_t = 1; g_osd_toast_until = g_hz_confirm_until = 0; g_menu_open = 1; g_osd_real_fps_x10 = 401; g_osd_out_fps_x10 = 1200;
}
static int g_vis[OPT_ROW_N], g_nvis;
static void rows(int row)      /* the rows show the edited settings, the states what the plugin knows */
{
    fg_config_t *e = &g_menu_edit;
    e->framegen = S.framegen; e->fg_ver = S.fg_ver; e->target_hz = S.target_hz; e->fg_mult = S.fg_mult; e->cv_gv = S.game_vectors; e->hud_protect = S.hud_protect; e->fps_lock = S.fps_lock;
    e->force_fg = S.force_fg; e->render_mode = S.render_mode; e->uncap_auto = S.uncap_auto; e->upscaler = S.upscaler; e->menu_opacity = 80; g_cfg = *e;
    snprintf(g_inert_reason, sizeof(g_inert_reason), "%s", S.fg_why);
    g_nvis = opt_menu_rows_cv(S.framegen, 0, S.fps_lock, 1, g_vis); g_nvis = opt_menu_add_upscaler(g_vis, opt_menu_add_uncap(g_vis, opt_menu_add_render(g_vis, g_nvis, S.rm), S.uc), S.us);
    if (row >= 0) { g_menu_row = row; g_menu_sel = opt_menu_index_of(g_vis, g_nvis, row); }
}
static uint32_t rs = 12345; static int rn(int n) { rs ^= rs << 13; rs ^= rs >> 17; rs ^= rs << 5; return (int)(rs % (uint32_t)n); }
static const char *const why[] = { "", "", "", "", "", "", "SAFE CANVAS LOWMEM", "SAFE CANVAS FORMAT", "SAFE CANVAS RES", "SAFE CANVAS HDR PQ", "SAFE PRO HDR PQ", "SAFE CANVAS DISPLAY BUDGET", "SAFE CANVAS POOL", "SAFE NO DISPLAY MEM", "SAFE NO WORK MEM",
    "SAFE NO GPU MEM", "SAFE NO INDICES", "SAFE REGISTER FAILED", "SAFE GAME ALLOCATING", "SAFE MEM HIBERNATING", "SAFE MODE", "SAFE BUFFERS", "SAFE SURFACE SIZE", "SAFE PRO CLASSIC STRIKE",
    "SAFE PRO_TRY STRIKE IO", "SAFE FMT 0x88740000", "SAFE FMT 0x80020000", "SAFE RES 3840x2160", "SAFE GIVEN UP", "SAFE 60FPS NATIVE", "60FPS NATIVE (FG OFF)", "INERT: NO GNM FLIP", "INERT: NO FLIP TAIL",
    "INERT: HDR/FMT 0x88740000", "INERT: RES 3840x2160", "INERT: NO MBUF (3)", "FG OFF (CONFIG)", "OVERLAY ONLY", "INERT: DUAL PLUGIN CONFLICT" };
static const char *const label[] = { "Frame generation", "FG mode", "Refresh rate", "Multiplier", "Classic mode", "Sharpness", "Anti-aliasing", "FPS counter", "Game vectors", "HUD protection", "FPS lock", "Force FG",
    "Below 30 FPS", "Low latency", "Opacity", OPT_RENDER_LABEL, OPT_UNCAP_LABEL, OPT_UPSCALER_LABEL };
static int part_random(int n)
{
    static const int hz[3] = { 60, 100, 120 };
    static int at[2][OPT_ROW_N + 1];     /* where the rows stand, by their number and the note */
    g_part = "1 at random";
    while (n--) {
        base();
        S.framegen = rn(8) != 0; S.fg_ver = rn(3); S.target_hz = hz[rn(3)]; S.out_hz = rn(3) ? S.target_hz : hz[rn(3)]; S.fg_mult = 2 + rn(4); S.eff_mult = S.out_hz < 100 ? 2 : 2 + rn(3);
        S.game_vectors = rn(4) != 0; S.cv_gv_state = rn(5); S.hud_protect = rn(4) != 0; S.hud_rect = !rn(4); S.fps_lock = rn(2) ? 60 : 20 + 5 * rn(9); if (!rn(4)) S.fps_lock = 120; S.full = rn(8) ? 0 : 1 + rn(2); S.asks30 = !rn(8); S.force_fg = !rn(3); S.forced60 = !rn(3);
        S.render_mode = rn(5); S.rm = rn(OPT_RM_PICK + 1); S.rm_boot = rn(2) ? S.render_mode : rn(5); S.uncap_auto = rn(2); S.uc = rn(OPT_UC_SEEK + 1); S.uc_boot = rn(2); S.upscaler = rn(2); S.us = rn(OPT_US_FILE + 1); S.ask = rn(3);
        if (!rn(6)) snprintf(S.rm_text, sizeof(S.rm_text), S.render_mode == S.rm_boot ? "it works: 2880x1620 -> 4K" : "restart for 2560x1440 -> 4K");
        S.fg_next = rn(10) ? 0 : rn(4); S.fg_retry = !rn(12); S.lock_late = !rn(12); S.detected_60fps = !rn(4); S.native60 = !rn(10); S.crisis_native = !rn(12); S.started = rn(10) != 0; S.gov_off = !rn(10); S.fg_path = rn(10) != 0;
        S.active_ver = 1 + rn(2); S.canvas_mode = rn(8) != 0; S.slotplan = 0; S.ml = rn(5); S.nmid = 1 + rn(3); S.auto_want = 2 + rn(3); S.room = rn(2) ? 0 : 2 + rn(2); S.mult_cap = !rn(6);
        S.neo = !rn(6); S.c236_oom = !rn(8); S.c236_st = rn(4); S.gov_tier = rn(3); S.hz_err = !rn(8); S.hz_confirm_s = rn(12) ? 0 : 1 + rn(15); S.hz_pending = S.target_hz != S.out_hz;
        opt_norm_reason(S.fg_why, sizeof(S.fg_why), why[rn(sizeof(why) / sizeof(why[0]))]);
        g_pad_game_t = (uint64_t)rn(2);
        rows(-1); const int row = g_vis[rn(g_nvis)]; g_menu_edit.overlay = rn(9); g_menu_row = row; g_menu_sel = rn(g_nvis + 3);   /* the place may be an old one: the row counts */
        draw();
        const OptStat t = opt_row_stat(&S, row);
        char d[80], up[80]; const int own = opt_row_detail(d, sizeof(d), row, t);
        upper(up, d, sizeof(up));
        int y = row_y(label[row]), mark = row_y("\xe2\x80\xba ");
        if (y < 0 || mark != y) BAD("the mark is not on the row %s (%d, %d)", label[row], y, mark);
        if (S.ask == 2 && opt_wants_restart(t) ? !has("RESTART NOW? UNSAVED PROGRESS IS LOST") : own && !has(up)) BAD("%s: its line is not there: %s", label[row], up);
        const int first = row_y("Frame generation"), note = !g_pad_game_t;
        if (!at[note][g_nvis]) at[note][g_nvis] = first; else if (at[note][g_nvis] != first) BAD("the rows move: %s (%d rows, %d and %d)", up, g_nvis, first, at[note][g_nvis]);
        if (has("THE GAME SEES THESE BUTTONS TOO") != note) BAD("the note");
        const char *h = S.hz_confirm_s ? opt_hints_hz(S.target_hz, S.out_hz) : opt_hints(S.ask, t);
        if (!has(h)) BAD("the bottom line of %s", label[row]);
        if (strstr(h, "RESTART") && !(S.ask && opt_wants_restart(t))) BAD("a restart that is not offered: %s", label[row]);
        if (g_h > VOV_MAX_H) BAD("%u high", g_h);
    }
    return g_bad;
}
#define CK(c) do { if (!(c)) BAD("line %d: %s", __LINE__, #c); } while (0)
static void message(const char *s, uint64_t until) { vov_cpy(g_osd_toast, s, sizeof(g_osd_toast)); g_osd_toast_until = until; }
static int part_hand(void)
{
    g_part = "2 the bottom line";
    base(); S.render_mode = 3; rows(OPT_ROW_RENDER); draw(); CK(has("RESTART THE GAME TO USE IT") && has(OPT_HINTS_RESTART));
    S.ask = 2; draw(); CK(has("RESTART NOW? UNSAVED PROGRESS IS LOST") && has(OPT_HINTS_ASK)); g_menu_row = OPT_ROW_LOCK; draw(); CK(has(OPT_HINTS) && !has("RESTART NOW? UNSAVED PROGRESS IS LOST"));
    S.ask = 0; g_menu_row = OPT_ROW_RENDER; draw(); CK(has("RESTART THE GAME TO USE IT") && has(OPT_HINTS));               /* a game that cannot be started again from here */
    for (int row = 0; row < 2; row++) {
        base(); S.target_hz = S.out_hz = 120; S.hz_confirm_s = 9; S.render_mode = 3; rows(row ? OPT_ROW_RENDER : OPT_ROW_HZ); draw(); CK(has("\xc3\x97 KEEP 120 HZ   \xe2\x97\x8b BACK TO 60 HZ"));
        S.target_hz = 100; rows(-1); draw(); CK(has("\xc3\x97 APPLY   \xe2\x97\x8b BACK TO 60 HZ")); S.out_hz = 100; draw(); CK(has("\xc3\x97 KEEP 100 HZ   \xe2\x97\x8b BACK TO 60 HZ"));
    }
    g_part = "2 messages"; base(); S.render_mode = 3; rows(OPT_ROW_RENDER); message("NOT SAVED: CANNOT WRITE FILE", 1001); draw(); CK(has("NOT SAVED: CANNOT WRITE FILE") && !has("RESTART THE GAME TO USE IT") && row_y("Opacity") > 0);
    S.ask = 2; draw(); CK(has("RESTART NOW? UNSAVED PROGRESS IS LOST")); S.ask = 1; g_osd_toast_until = 1000; draw(); CK(has("RESTART THE GAME TO USE IT"));
    g_menu_open = 0; message("120HZ: [X] KEEP / [O] 60HZ (15S)", 1001); g_hz_confirm_until = 5000; g_out_hz = 120; draw(); CK(has("120HZ: [X] KEEP / [O] 60HZ (15S)") && has("\xc3\x97 KEEP 120 HZ   \xe2\x97\x8b BACK TO 60 HZ") && row_y("Opacity") < 0);
    g_hz_confirm_until = 0; message("RESTART REFUSED: CLOSE + START GAME", 1001); draw(); CK(has("RESTART REFUSED: CLOSE + START GAME") && !has(OPT_HINTS)); g_osd_toast_until = 1000; draw(); CK(!nR);
    g_menu_open = 2; message("RESTARTING THE GAME", 1001); draw(); CK(has("RESTARTING THE GAME") && !has(OPT_HINTS) && row_y("Opacity") < 0); g_menu_open = 0;   /* the program is about to end: the message in place of the menu */
    g_part = "2 one number"; base(); rows(OPT_ROW_LOCK); draw(); CK(has("120") && has("FROM 40")); g_osd_out_fps_x10 = g_osd_real_fps_x10 = 299; draw(); CK(has("30") && !has("FROM 30"));
    g_part = "2 FPS lock 120"; base(); S.fps_lock = 120; S.framegen = 0; rows(OPT_ROW_LOCK); draw(); CK(has("60") && !has("120"));      /* 60 Hz: it is 60, and the row says so */
    S.target_hz = S.out_hz = 120; rows(OPT_ROW_LOCK); draw(); CK(has("120") && has("FPS LOCK: NO LIMIT. TOO FAST? SET 60"));
    S.framegen = 1; S.full = 1; rows(OPT_ROW_FG); draw(); CK(has("FG: NOT NEEDED, THE GAME MAKES 120"));
    g_part = "2 the name";
    static const char *const nm[][2] = { { "Example Game", "EXAMPLE GAME" }, { "The Longest Road: Part Two - Complete Edition", "THE LONGEST ROAD: PART TWO" }, { "A Name With Just About Thirty Ch", "A NAME WITH JUST ABOUT THIRTY" }, { "Incomprehensibilitiesincomprehensibilities", "INCOMPREHENSIBILITIESINCOMPREH" } };
    for (int i = 0; i < 4; i++) { snprintf(g_vov_title, sizeof(g_vov_title), "%s", nm[i][0]); draw(); CK(has(nm[i][1]) && has("VCFG \xc2\xb7 ") == !i); }
    g_part = "2 why frame generation is off";
    static const char *const w[][2] = { { "SAFE CANVAS LOWMEM", "FG: NO FREE MEMORY IN THIS GAME" }, { "SAFE NO DISPLAY MEM", "FG: NO FREE MEMORY IN THIS GAME" }, { "INERT: NO MBUF (3)", "FG: NO FREE MEMORY IN THIS GAME" }, { "INERT: HDR/FMT 0x88740000", "FG: SWITCH HDR OFF FOR THIS GAME" },
        { "INERT: SAFE CANVAS HDR PQ", "FG: SWITCH HDR OFF FOR THIS GAME" }, { "INERT: SAFE PRO HDR PQ", "FG: SWITCH HDR OFF FOR THIS GAME" }, { "INERT: SAFE PRO RES HDR", "FG: NOT FOR THIS PICTURE SIZE" },
        { "SAFE FMT 0x80020000", "FG: NOT FOR THIS PICTURE FORMAT" }, { "SAFE RES 3840x2160", "FG: NOT FOR THIS PICTURE SIZE" }, { "SAFE GAME ALLOCATING", "FG: THE GAME WAS BUSY AT THE START" }, { "SAFE PRO CLASSIC STRIKE", "FG: FAILED BEFORE: RETRY IN THE APP" },
        { "INERT: DUAL PLUGIN CONFLICT", "FG: TWO VCFG PLUGINS, KEEP ONE" }, { "INERT: NO GNM FLIP", "FG: NOT POSSIBLE IN THIS GAME" }, { "60FPS NATIVE (FG OFF)", "FG: 60 FPS GAME: SET 120 HZ" } };
    for (int i = 0; i < 11; i++) for (int k = 0; k < 2; k++) { base(); opt_norm_reason(S.fg_why, sizeof(S.fg_why), w[i][0]); S.fg_path = 0; rows(k ? OPT_ROW_COUNTER : OPT_ROW_FG); draw(); CK(has(w[i][1])); if (!has(w[i][1])) printf("   %s\n", w[i][0]); }
    for (unsigned i = 0; i < sizeof(why) / sizeof(why[0]); i++) { char r[32]; opt_norm_reason(r, sizeof(r), why[i]); const char *p = opt_fg_plain(r); if (*r && (strstr(p, "0x") || strstr(p, "mem ") || strstr(p, "canvas") || !strncmp(p, "safe", 4))) BAD("not the player's words: %s", p); }
    for (int next = 0; next < 2; next++) for (int ask = 0; ask < 2; ask++) {   /* refused for memory: the last word, or one more start, which cross then offers */
        base(); opt_norm_reason(S.fg_why, sizeof(S.fg_why), "SAFE CANVAS LOWMEM"); S.fg_path = 0; S.mem_next = next; S.ask = ask; rows(OPT_ROW_FG); draw();
        CK(has("FG: LOW MEMORY, RESTART THE GAME") == next && has("FG: NO FREE MEMORY IN THIS GAME") == !next && has(OPT_HINTS_RESTART) == (next && ask) && !strcmp(opt_fg(&S).why, "safe canvas lowmem"));
    }
    CK(!strcmp(opt_fg_plain("waiting for buffers"), "waiting for buffers") && !strcmp(opt_fg_plain("60 fps game, set 120 Hz first"), "60 fps game, set 120 Hz first"));
    base(); S.fg_next = 1; S.fg_path = 0; rows(OPT_ROW_COUNTER); draw(); CK(!has("FG: RESTART THE GAME TO USE IT"));                      /* that is the row's own to say */
    return g_bad;
}
/* 3: the lines of opt_state_now that keep a row */
typedef struct { int rm, uc; } Two;
static void keep_rows(Two *s) {
@KEEP@
}
static int part_keep(void)
{
    g_part = "3 rows that stay"; Two t;
#define IS(o, r, u, r2, u2) do { g_menu_open = o; t.rm = r; t.uc = u; keep_rows(&t); CK(t.rm == r2 && t.uc == u2); } while (0)
    IS(0, OPT_RM_NONE, OPT_UC_NONE, OPT_RM_NONE, OPT_UC_NONE); IS(0, 0, 0, 0, 0); IS(1, 0, 0, 0, 0); IS(1, OPT_RM_NONE, 0, OPT_RM_NONE, 0); IS(1, 0, OPT_UC_ON, OPT_RM_OPEN, OPT_UC_ON); IS(1, 0, 0, OPT_RM_OPEN, OPT_UC_OPEN); IS(0, 0, 0, 0, 0); IS(1, 0, 0, 0, 0);
    return g_bad;
}
static int part_counter(void)
{
    static const uint32_t ms[] = { 81, 167, 1249, 999, 13370 }, fps[] = { 299, 600, 1200 }; static const int hz[] = { 60, 100, 120 };
    g_part = "4 the counter"; base(); g_menu_open = 0; g_cfg.framegen = 1; g_inert_reason[0] = 0; g_st_fg_on = 1; cv_last_seq = 1;
    for (int hd = 0; hd < 2; hd++) for (int corner = 0; corner < 4; corner++) for (int v = 1; v <= 2; v++) for (uint32_t em = 2; em <= 4; em++) for (int h = 0; h < 3; h++) for (int t = 0; t < 5; t++) for (int f = 0; f < 3; f++) {
        g_bw = hd ? 1280 : 1920; g_bh = hd ? 720 : 1080; g_cfg.overlay = 2 + 2 * corner; cv_last_used_c236 = v == 2; g_em = em; g_out_hz = hz[h]; g_last_gpu_ms_x100 = ms[t] * 10u; g_osd_out_fps_x10 = fps[f];
        char want[64], n[8]; int k = snprintf(want, sizeof(want), "%s", v == 2 ? "PERF" : "QUALITY");
        if (hz[h] > 60 || em > 2) k += snprintf(want + k, sizeof(want) - (size_t)k, " X%u %dHZ", em, hz[h]);
        snprintf(want + k, sizeof(want) - (size_t)k, " \xc2\xb7 %u.%u MS", ms[t] / 10u, ms[t] % 10u); snprintf(n, sizeof(n), "%u", (fps[f] + 5) / 10);
        draw(); if (!has(want) || !has(n) || nR != 2) BAD("%s | %s is not there", want, n);
        const uint32_t x = g_xy & 0xFFFu, y = g_xy >> 16; const int right = corner == 1 || corner == 2, low = corner >= 2;
        if (g_w > VOV_W || (right ? x + g_w + 32 != g_bw : x != 32) || (low ? y + g_h + 32 != g_bh : y != 32)) BAD("%s: %ux%u at %u, %u of %ux%u", want, g_w, g_h, x, y, g_bw, g_bh);
    }
    g_cfg.overlay = 2; g_canvas_mode = 0; cv_last_used_c236 = 0; g_em = 2; g_out_hz = 60; draw(); CK(has("PERF \xc2\xb7 1337.0 MS"));   /* the classic engine */
    return g_bad;
}
int main(int argc, char **argv) { vov_init(mem); return part_random(atoi(argv[1])) || part_hand() || part_keep() || part_counter() ? 1 : 0; }
"""


def run(name: str, main: str, opt: str, vov: str, n: int) -> tuple[int, str]:
    cfg = main[main.index("typedef struct {\n    int framegen;"):]
    cfg = cfg[:cfg.index("} fg_config_t;") + len("} fg_config_t;")]
    toast = next(ln for ln in main.splitlines() if ln.startswith("static char g_osd_toast["))
    keep = main[main.index("    static volatile int rm_there, uc_there;"):main.index("    s->ask = ")]
    c = (HOST.replace("@CFG_T@", cfg).replace("@TOAST@", toast).replace("@KEEP@", keep)
         .replace("@FNS@", "".join(fn(main, s) for s in ("static const char *overlay_label(int ov)", "static void vov_row(VovMenu *m,", "static void osd_build_slot("))))
    with tempfile.TemporaryDirectory() as td:
        t = pathlib.Path(td)
        (t / "opt_status.h").write_text(opt, encoding="utf-8")
        (t / "vov_seen.c").write_text(vov_c(vov), encoding="utf-8")
        (t / "m.c").write_text(c, encoding="utf-8")
        r = subprocess.run([str(LLVM / "clang.exe"), "-O1", "-w", "-I", str(t), "-I", str(OVL), "-I", str(SRC), str(t / "m.c"), "-o", str(t / "m.exe")], capture_output=True, text=True)
        if r.returncode:
            return 99, r.stderr[-3000:]
        r = subprocess.run([str(t / "m.exe"), str(n)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
        return r.returncode, r.stdout + r.stderr


M = [   # (name, file, old, new)
    ("messages of 31 characters", "m", "static char g_osd_toast[40]", "static char g_osd_toast[32]"),
    ("the place instead of the row", "m", "        m.sel = opt_menu_index_of(vis, nvis, g_menu_row);", "        m.sel = g_menu_sel;"),
    ("cross and circle say something else", "m", "os.hz_confirm_s > 0 ? opt_hints_hz(os.target_hz, os.out_hz) : opt_hints(os.ask, cur)", "opt_hints(os.ask, cur)"),
    ("the menu stays while the program ends", "m", "toast = g_menu_open != 1 && told;", "toast = !g_menu_open && told;"),
    ("no message in the menu", "m", "        if (told) vov_cpy(m.status, g_osd_toast, sizeof(m.status));\n", ""),
    ("the question behind a message", "m", "        if (os.ask == 2 && opt_wants_restart(cur)) vov_cpy(m.status, OPT_ASK, sizeof(m.status));\n", ""),
    ("no answers under the message", "m", "g_hz_confirm_until, __ATOMIC_ACQUIRE) > now) vov_cpy(m.hints,", "g_hz_confirm_until, __ATOMIC_ACQUIRE) > now + 9999999u) vov_cpy(m.hints,"),
    ("nothing about the buttons", "m", "        if (!g_pad_game_t) vov_cpy(m.note, OPT_NOTE_PAD, sizeof(m.note));\n", ""),
    ("frame generation is silent", "m", "if ((fg.st == OPT_INERT || fg.st == OPT_LIMITED) &&", "if (0 &&"),
    ("a row goes from under the cursor", "m", " else if (rm_there) s->rm = OPT_RM_OPEN;", ""),
    ("the plugin's own words", "o", "row == OPT_ROW_FG && t.why[0] ? opt_fg_plain(t.why) :", ""),
    ("a longer text", "o", '"restart now? unsaved progress is lost"', '"restart the game now? unsaved progress is lost"'),
    ("a longer bottom line", "o", "RESTART, UNSAVED LOST   ", "RESTART NOW, UNSAVED PROGRESS LOST   "),
    ("the rows move", "v", "m->status[0] || m->nrows ? 168 : 152", "m->status[0] ? 168 : 152"),
    ("a name is cut", "v", "        else fit_words(t, room);", "        else (void)0;"),
    ("the log's words on the screen", "o", "opt_new_words(t.why)", "t.why"),
    ("the old name on the counter", "o", '"PERF" : "QUALITY"', '"2.37" : "L3"'),
    ("a badge that is too long", "o", '"PERF" : "QUALITY"', '"PERFORMANCE" : "QUALITY"'),
    ("two numbers for one", "v", "if (key.out_fps_x10 != key.game_fps_x10) ", ""),
]
SETS = {"m": MAIN, "o": OPT, "v": VOV}
if __name__ == "__main__":
    fail = False
    rc, out = run("menu", MAIN, OPT, VOV, 200000)
    if rc:
        print(out)
        fail = True
    elif len(sys.argv) == 1:
        for name, f, a, b in M:
            assert SETS[f].count(a) == 1, (name, SETS[f].count(a))
            s = dict(SETS, **{f: SETS[f].replace(a, b)})
            rc, out = run("m", s["m"], s["o"], s["v"], 20000)
            if rc != 1:
                print(f"FAIL: the broken copy \"{name}\" gives {rc}\n{out[-600:]}")
                fail = True
        print(f"{len(M)} broken copies")
    said = re.findall(r'snprintf\(g_osd_toast, sizeof\(g_osd_toast\), ([^;]*)\);', MAIN) + re.findall(r'mr_say\((.*)\);', (SRC / "menu_restart.h").read_text(encoding="utf-8"))
    if len(said) < 12:
        print("FAIL: the messages are not found", said)
        fail = True
    for s in said:
        for p in (re.findall(r'"([^"]*)"', s) or [s]):
            if len(p.replace("%dHZ", "120HZ").replace("%dS", "15S").replace("%s", "TITLE00001")) > 38:
                print("FAIL: too long for its line:", p)
                fail = True
    print("test_menu_draw:", "FAIL" if fail else "PASS")
    sys.exit(1 if fail else 0)
