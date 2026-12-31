#!/usr/bin/env python3
"""The menu saves itself (main.c menu_save_io).

The real pad code, config reader and writer, and the output rate's question run around a small console: a folder, a
clock, a display. A press is a pad packet; the io thread's part runs between the packets.
A. closing writes what was changed, once, by circle, options and the hotkey, and when the overlay is lost; the same again
   after a start. Nothing changed, or changed and back: no write.
B. triangle writes at once, and closing after it writes nothing more. A menu that came and went while the io thread was held up is written too.
C. an open menu nobody touches for 1 s writes too: a game can be ended with the menu open.
D. the output rate: picked, applied, waiting, kept, taken back, run out, refused; from closing, cross and triangle.
E. a write that fails at any of its steps says so, leaves the old file alone and is made up for by the next closing.
F. "Frame gen" that the plugin switched off by itself does not get into the file; what the player set does.
G. square loads the defaults and leaves the cursor on its row, whichever it is; it does not switch frame generation off.
Then the same program with broken copies of main.c has to fail.
"""
import concurrent.futures
import pathlib
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_audio_fix_flip_guard import FAMILIES, MAIN, SAVE  # noqa: E402
from test_pace_policy import ROOT, extract_function  # noqa: E402

import json  # noqa: E402

LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
OUT = ROOT / "build" / "tests" / "menu_close_save"

FNS = (
    "static void cfg_apply_title_defaults(fg_config_t *c)", "static void cfg_defaults(fg_config_t *c)",
    "static int parse_ini_file_ex(", "static int parse_ini_file(", "static int load_adapt_ini(", "static void apply_adapt_ini(",
    "static void beta_ini_commit(const fg_config_t *c)", "static void cfg_slim(fg_config_t *c)",
    "static void adapt_audio_fix_latch(fg_config_t *c)", "static void cfg_apply_live(", "static void cfg_reload_from_disk(int force)",
    "static int hz_is_confirmed(", "static int hz_confirmed_any(", "static void hz_confirm_save(",
    "static void hz_confirm_accept(", "static void hz_confirm_cancel_pad(", "static void hz_confirm_timeout_io(", "static void hz_flush_confirm_save_io(",
    "static void hz_io_tick(uint64_t now)", "static void cfg_save_game_ini(void)", "static int cfg_file_framegen(void)",
    "static int menu_save_io(uint64_t now)", "static void menu_adjust_row(", "static void pad_menu_real(")

STUBS = r"""
#include <stdlib.h>
#ifndef _WIN32
#include <unistd.h>
#define _write write
#endif
#include "opt_status.h"
typedef struct { uint32_t buttons; uint8_t lx, ly, rx, ry, l2, r2, connected; uint64_t timestamp; } PadDataRaw;
#define PAD_L3       0x0002u
#define PAD_R3       0x0004u
#define PAD_OPTIONS  0x0008u
#define PAD_UP       0x0010u
#define PAD_RIGHT    0x0020u
#define PAD_DOWN     0x0040u
#define PAD_LEFT     0x0080u
#define PAD_TRIANGLE 0x1000u
#define PAD_CIRCLE   0x2000u
#define PAD_CROSS    0x4000u
#define COMBO (PAD_L3 | PAD_R3)
#define INJECT_AFTER_FLIPS 120
#define STAGE(...) ((void)0)
static uint64_t g_now = 5000000;
static uint64_t g_combo_t, g_pad_last_ts, g_pad_rep_t;
static volatile uint64_t g_pad_answer_until, g_pad_menu_t;
static volatile uint32_t g_menu_drawn, g_menu_shows; static volatile uint64_t g_pad_game_t;
static int g_no_ts;   /* a pad without time stamps */
static uint64_t g_same_ts;   /* a pad that sends nothing new while its buttons are held */
#define HZ_ASKED 4
#define HZ_NOT_HERE 2
static int g_hz_has_saved;
static int hz_try_hung(uint32_t crc, int hz) { (void)crc; (void)hz; return 0; }   /* the mark of a console that stood still: test_hz_safety.py */
static void hz_try_over(uint64_t now) { (void)now; }
static void hz_try_clear(void) {}
static void hz_died_drop(void) {}
static void hz_init_edid(void);
static uint32_t g_pad_prev_nav, g_pad_last_raw, g_flips = 1000, g_vo_submit_flips, cv_last_used_c236;
static int g_combo_fired, g_handle = 1, g_is_game_proc = 1, g_bench_enabled, g_safe, g_safe_done, g_hz_vo_mod;
static volatile int g_cfg_save_req, g_slotplan, g_hz_priv_broken, g_hz_confirm_sec_shown, g_hz_mon_pend, g_hz_mon_cnt;
static volatile uint32_t g_pad_calls[2];
static int g_overlay_ok = 1, g_refuse, g_modes, g_reverts, g_no_edid;   /* the display refuses 100 / 120 Hz; mode switches; it does not tell what it is */
static uint64_t sceKernelGetProcessTime(void) { return g_now; }
static void menu_combo_name(uint32_t c, char *o, size_t n) { (void)c; snprintf(o, n, "L3+R3"); }
static void tile_hotkey(int d) { (void)d; }
static int cv_osd_pipeline_ok(void) { return g_overlay_ok; }
static int menu_gv_canvas(void) { return g_canvas_mode; }   /* not a start with FG off in the file */
static int cv_menu_can_open(int *w) { (void)w; return 1; }
static int g_stopped; static int fg_stopped(void) { return g_stopped; }   /* the canvas has stopped for the session */
static int osd_alone(void) { return 0; }   /* MENU: frames are generated (the other starts: test_menu_always.py) */
static volatile int g_fg_decided = 1;
static volatile uint64_t g_menu_ask;
static volatile int g_menu_seen;
static void menu_none(void) {}
static void menu_short_press(uint32_t c, uint64_t h, uint64_t n) { (void)c; (void)h; (void)n; }
static int fg_next_start(void) { return 0; }
static volatile int g_vov_state = 1, g_vov_req;
static int g_live;   /* the running game takes a size of "Render scale" at once */
static int rm_waits(int want);
static int rm_looks(int want);
static int g_us;   /* "Upscaler": hidden, as long as no picture is enlarged */
static void opt_state_now(const fg_config_t *c, OptState *s) { memset(s, 0, sizeof(*s)); (void)c; s->rm = OPT_RM_OPEN; s->uc = OPT_UC_OPEN; s->us = g_us; }
/* the disk */
static int g_saves, g_fail;                                  /* writes of the profile; which step of one fails */
static FILE *t_fopen(const char *p, const char *m)
{
    if (*m == 'w') { g_saves++; if (g_fail == 1) return 0; }
    return fopen(p, m);
}
static int t_fflush(FILE *f) { int r = fflush(f); return g_fail == 2 ? -1 : r; }
static int t_fclose(FILE *f) { int r = fclose(f); return g_fail == 3 ? -1 : r; }
static int t_rename(const char *a, const char *b) { if (g_fail == 4 && strstr(b, "config-")) return -1; remove(b); return rename(a, b); }
static int sceKernelUnlink(const char *p) { return remove(p); }
static long sceKernelWrite(int fd, const void *b, size_t n) { return (long)_write(fd, b, (unsigned)n); }
#define fopen t_fopen
#define fflush t_fflush
#define fclose t_fclose
#define rename t_rename
/* the display */
static void hz_live_marker_clear(void) {}
static int hz_vo_mod_only(void) { return 0; }
static int hz_query_active(int v) { (void)v; return g_out_hz; }
static void hz_init_edid(void) { g_edid_crc = g_no_edid ? 0u : 0xCAFEBABEu; }
static void hz_revert(void) { g_out_hz = 60; g_reverts++; }
static void hz_sync_fg_ver(void) {}
static void hz_sync_flip_rate_hw(void) {}
static void hz_monitor_step(int hz) { (void)hz; }
static int hz_apply_mode(unsigned code, int ask)
{ g_hz_confirm_until = 0;
    g_modes++; g_hz_last_err = 0;
    if (code != 3u && g_refuse) { g_hz_last_err = 1; snprintf(g_osd_toast, sizeof(g_osd_toast), "ERR: REFUSED"); return -1; }
    g_out_hz = code == 13u ? 120 : code == 12u ? 100 : 60;
    if (ask) g_hz_confirm_until = g_now + 15000000ull;
    return 0;
}
"""

PROGRAM = r"""
#define CHECK(c) do { if (!(c)) { printf("FAIL %s line %d: %s\n", g_part, __LINE__, #c); return 1; } } while (0)
static const char *g_part = "";
static int g_look;   /* nobody has looked yet whether it does */
static int rm_waits(int want) { return g_live && want != g_cfg.render_mode; }
static int rm_looks(int want) { return g_look && rm_waits(want); }
static void io(int ms)
{
    for (; ms > 0; ms -= 10) {   /* the order of main.c io_thread, checked below */
        g_now += 10000ull;
        hz_flush_confirm_save_io();
        hz_io_tick(g_now);
        menu_save_io(g_now);
    }
}
static uint32_t pad(uint32_t b)
{
    PadDataRaw p; memset(&p, 0, sizeof(p));
    p.buttons = b; p.lx = p.ly = p.rx = p.ry = 0x80; p.timestamp = ++g_now; if (g_no_ts) p.timestamp = 0; if (g_same_ts) p.timestamp = g_same_ts;
    g_pad_menu_t = g_now; pad_menu_real(&p);
    return p.buttons;
}
static void press(uint32_t b) { pad(b); io(60); pad(b); io(40); pad(0); io(100); }
static void open_menu(void) { pad(COMBO); for (int i = 0; i < 32; i++) { io(100); pad(COMBO); } g_menu_seen = 1; g_menu_drawn = g_flips; pad(0); io(300); }   /* and a frame shows it */
static void go(int row) { for (int i = 0; i < 20 && g_menu_row != row; i++) press(PAD_DOWN); }
static void put_file(const char *name, const char *text)
{
    char p[128]; snprintf(p, sizeof(p), LOG_DIR "/%s", name);
#undef fopen
#undef fclose
    if (!text) { remove(p); return; }
    FILE *f = fopen(p, "wb"); fputs(text, f); fclose(f);
}
static int key(const char *k)      /* the value in the title's file, -1: no such line, -2: no file */
{
    char p[128], ln[128], w[64]; int v = -1;
    snprintf(p, sizeof(p), LOG_DIR "/config-%s.ini", g_title_id);
    FILE *f = fopen(p, "r");
    if (!f) return -2;
    snprintf(w, sizeof(w), "%s = %%d", k);
    while (fgets(ln, sizeof(ln), f)) if (sscanf(ln, w, &v) == 1) break;
    fclose(f);
    return v;
}
#define PROFILE "[bb_probe]\nframegen=1\nmode=8\nfps_lock=0\noverlay=2\nmenu_opacity=80\ntarget_hz=60\nfg_mult=2\n"
static void start(const char *profile)      /* a start of the game */
{
    for (int i = 0; g_menu_open && i < 3; i++) { pad(PAD_CIRCLE); pad(0); }   /* the first one may only take back a question */
    pad(0); g_fail = 0; io(100); g_now += 20000000ull; io(100);
    snprintf(g_title_id, sizeof(g_title_id), "TITLE00001");
    put_file("config-TITLE00001.ini", profile);
    put_file("adapt-TITLE00001.ini", 0);
    g_out_hz = 60; g_edid_crc = 0; g_refuse = 0; g_hz_confirm_until = 0; g_detected_60fps = 0; g_adapt_early_crashes = 0; g_adapt_oom_fg_off = 0;
    g_canvas_mode = 0; g_overlay_ok = 1; g_osd_toast[0] = 0;
    g_last_disk_hash = 0;
    cfg_reload_from_disk(1);
    io(100);
    g_saves = g_modes = g_reverts = 0;
}
static int part_a(void)
{
    static const uint32_t how[3] = { PAD_CIRCLE, PAD_OPTIONS, COMBO };
    g_part = "A";
    for (int k = 0; k < 4; k++) {
        start(PROFILE);
        if (k == 3) g_canvas_mode = 1;
        open_menu();
        CHECK(g_menu_open && !g_saves);
        go(OPT_ROW_RENDER); press(PAD_RIGHT); press(PAD_RIGHT); press(PAD_RIGHT);
        go(OPT_ROW_UNCAP); press(PAD_RIGHT);
        CHECK(!g_saves && key("render_mode") == -1);
        if (k < 3) press(how[k]); else { g_overlay_ok = 0; press(PAD_UP); }
        CHECK(!g_menu_open && g_saves == 1);
        CHECK(key("render_mode") == 3 && key("uncap_auto") == 1 && key("framegen") == 1 && key("overlay") == 2 && key("fps_lock") == 60 && key("lock_rule") == 1);
        CHECK(!strncmp(g_osd_toast, "SAVED CONFIG-", 13) && g_osd_toast_until > g_now);
        g_overlay_ok = 1; io(9000);
        CHECK(g_saves == 1);
        g_last_disk_hash = 0; cfg_reload_from_disk(1);           /* the next start */
        CHECK(g_cfg.render_mode == 3 && g_cfg.uncap_auto == 1);
        open_menu(); press(PAD_DOWN); press(how[k % 3]); io(4000);
        CHECK(!g_menu_open && g_saves == 1);                      /* opened, looked at, closed */
        open_menu(); go(OPT_ROW_COUNTER); press(PAD_RIGHT); press(PAD_LEFT); press(how[k % 3]); io(4000);
        CHECK(g_saves == 1 && key("overlay") == 2);               /* there and back */
        open_menu(); go(OPT_ROW_COUNTER); press(PAD_RIGHT); press(how[k % 3]);
        CHECK(g_saves == 2 && key("overlay") == 3 && key("render_mode") == 3);
    }
    start(0);                                                     /* a title without a file */
    open_menu(); press(PAD_CIRCLE); io(4000);
    CHECK(!g_saves && key("overlay") == -2);
    open_menu(); go(OPT_ROW_OPACITY); press(PAD_LEFT); press(PAD_CIRCLE);
    CHECK(g_saves == 1 && key("menu_opacity") == 75 && key("framegen") == 1);
    return 0;
}
static int part_b(void)
{
    g_part = "B";
    start(PROFILE);
    open_menu(); go(OPT_ROW_RENDER); press(PAD_RIGHT); press(PAD_TRIANGLE);
    CHECK(g_menu_open && g_saves == 1 && key("render_mode") == 1);
    io(9000); press(PAD_CIRCLE); io(4000);
    CHECK(g_saves == 1);
    open_menu(); press(PAD_TRIANGLE);                             /* asked for: written, changed or not */
    CHECK(g_saves == 2);
    go(OPT_ROW_RENDER); press(PAD_RIGHT); press(PAD_CIRCLE); io(4000);
    CHECK(g_saves == 3 && key("render_mode") == 2);
    /* triangle and circle in one go: the change after the write is not lost */
    open_menu(); go(OPT_ROW_RENDER); pad(PAD_TRIANGLE); pad(0); pad(PAD_RIGHT); pad(0); pad(PAD_CIRCLE); io(4000);
    CHECK(key("render_mode") == 3 && !g_menu_open);
    /* opened, changed and closed while the io thread did something else */
    #define TAP(b) do { pad(b); g_now += 50000ull; pad(0); g_now += 50000ull; } while (0)
    for (int k = 0; k < 3; k++) {
        put_file("hz_confirmed.ini", 0); start(PROFILE);
        pad(COMBO); for (int i = 0; i < 32; i++) { g_now += 100000ull; pad(COMBO); } g_menu_seen = 1; g_menu_drawn = g_flips; pad(0); CHECK(g_menu_open);
        const int row = k == 1 ? OPT_ROW_HZ : OPT_ROW_COUNTER;
        for (int i = 0; i < 20 && g_menu_row != row; i++) TAP(PAD_DOWN);
        if (k < 2) TAP(k ? PAD_LEFT : PAD_RIGHT);
        TAP(PAD_CIRCLE); CHECK(!g_menu_open && !g_saves); io(1000);
        if (k == 1) { CHECK(g_out_hz == 120 && g_hz_confirm_until && !g_saves); io(1600); press(PAD_CROSS); CHECK(key("target_hz") == 120); }
        CHECK(g_saves == (k < 2) && key("overlay") == (k ? 2 : 3)); io(9000); CHECK(g_saves == (k < 2));
    }
    put_file("hz_confirmed.ini", 0);
    return 0;
}
static int part_c(void)
{
    g_part = "C";
    start(PROFILE);
    open_menu(); go(OPT_ROW_RENDER); press(PAD_RIGHT);
    io(700); CHECK(!g_saves);
    press(PAD_RIGHT); io(700); CHECK(!g_saves);                   /* 1 s after the last press; 3 s until 24.12.2026, and a game closed with the PS button within them lost it */
    io(300);
    CHECK(g_menu_open && g_saves == 1 && key("render_mode") == 2 && g_menu_edit.render_mode == 2 && g_cfg.render_mode == 2);
    io(30000); CHECK(g_saves == 1);
    press(PAD_CIRCLE); io(4000); CHECK(g_saves == 1);
    start(PROFILE);
    open_menu(); io(30000); CHECK(g_menu_open && !g_saves);
    /* a rate that was picked is applied when its row has rested for 1 s, not at each step on the way, and asks as after cross */
    go(OPT_ROW_HZ); press(PAD_RIGHT); io(500); press(PAD_RIGHT); io(600);
    CHECK(!g_modes && g_out_hz == 60 && g_menu_edit.target_hz == 120);
    io(500); CHECK(g_modes == 1 && g_out_hz == 120 && g_hz_confirm_until && !g_saves && g_menu_open);
    press(PAD_CROSS); CHECK(g_hz_confirm_until && g_out_hz == 120);   /* meant for the row, before anybody saw a picture: keeps nothing */
    io(2000); press(PAD_CROSS); io(1000); CHECK(!g_hz_confirm_until && g_saves == 1 && key("target_hz") == 120 && g_modes == 1);
    io(30000); CHECK(g_saves == 1 && g_modes == 1 && g_out_hz == 120);
    /* known here now: no question; down to 60 by itself too */
    press(PAD_RIGHT); io(3000); CHECK(g_menu_edit.target_hz == 60 && g_out_hz == 60 && key("target_hz") == 60 && !g_hz_confirm_until); press(PAD_CIRCLE);
    /* nobody answers: 60 again, and it stays there */
    put_file("hz_confirmed.ini", 0); start(PROFILE); open_menu(); go(OPT_ROW_HZ); press(PAD_LEFT); io(2000); CHECK(g_out_hz == 120 && g_hz_confirm_until);
    io(16000); CHECK(g_out_hz == 60 && g_menu_edit.target_hz == 60 && g_modes == 1); io(30000); CHECK(g_modes == 1 && key("target_hz") == 60);
    /* another rate while the question is open takes its place; 60 answers it */
    press(PAD_LEFT); io(2000); CHECK(g_out_hz == 120 && g_hz_confirm_until); press(PAD_LEFT); io(1500); CHECK(g_menu_edit.target_hz == 100 && g_out_hz == 100 && g_hz_confirm_until && g_cfg.target_hz == 100);
    press(PAD_LEFT); io(1500); CHECK(g_out_hz == 60 && !g_hz_confirm_until); io(30000); CHECK(g_out_hz == 60 && g_menu_edit.target_hz == 60 && key("target_hz") == 60); press(PAD_CIRCLE);
    /* refused: asked once */
    start(PROFILE); g_refuse = 1; open_menu(); go(OPT_ROW_HZ); press(PAD_LEFT); io(30000); CHECK(g_modes == 1 && g_hz_last_err && g_out_hz == 60 && g_menu_open);
    go(OPT_ROW_COUNTER); press(PAD_RIGHT); io(9000); CHECK(g_modes == 1 && g_saves == 1 && key("target_hz") == 60 && g_menu_edit.target_hz == 60);   /* a save of another row does not ask again, and the row says what runs */
    press(PAD_CIRCLE); io(9000); CHECK(g_modes == 1 && g_out_hz == 60); g_refuse = 0;   /* nor does closing */
    open_menu(); go(OPT_ROW_HZ); press(PAD_LEFT); press(PAD_CIRCLE); io(1000); CHECK(g_modes == 2 && g_out_hz == 120); io(16000); CHECK(g_out_hz == 60);   /* a new pick does */
    put_file("hz_confirmed.ini", 0);
    return 0;
}
static int part_d(void)
{
    g_part = "D";
    for (int how = 0; how < 3; how++) for (int answer = 0; answer < 3; answer++) {
        put_file("hz_confirmed.ini", 0);
        start(PROFILE);
        open_menu(); go(OPT_ROW_RENDER); press(PAD_RIGHT);
        go(OPT_ROW_HZ); press(PAD_LEFT);
        CHECK(g_menu_edit.target_hz == 120 && !g_modes);
        if (how == 1) press(PAD_CROSS);
        if (how == 2) press(PAD_TRIANGLE);
        if (how < 2) press(PAD_OPTIONS);
        CHECK(g_out_hz == 120 && g_modes == 1 && g_hz_confirm_until);
        CHECK(key("target_hz") == 60);                            /* waiting: not in the file */
        io(5000);
        CHECK(g_out_hz == 120 && key("target_hz") == 60 && g_cfg.target_hz == 120);
        if (answer == 0) press(PAD_CROSS); else if (answer == 1) press(PAD_CIRCLE); else io(12000);
        io(1000);
        const int hz = answer ? 60 : 120;
        CHECK(g_out_hz == hz && !g_hz_confirm_until && key("target_hz") == hz && key("render_mode") == 1);
        CHECK(g_menu_open == (how == 2));
        if (how == 2) press(PAD_CIRCLE);
        const int n = g_saves, m = g_modes;
        io(9000);
        CHECK(g_saves == n && g_modes == m && g_out_hz == hz && key("target_hz") == hz);   /* and it stays at that */
        if (answer) continue;
        start(PROFILE);                                           /* known to work here: no question any more */
        open_menu(); go(OPT_ROW_HZ); press(PAD_LEFT); press(PAD_CIRCLE); io(1000);
        CHECK(g_out_hz == 120 && !g_hz_confirm_until && key("target_hz") == 120 && g_modes == 1 && g_saves == 1);
        open_menu(); go(OPT_ROW_HZ); press(PAD_RIGHT); press(PAD_CIRCLE); io(1000);
        CHECK(g_out_hz == 60 && key("target_hz") == 60 && g_saves == 2);
    }
    /* taken back with circle in the open menu, then closed */
    put_file("hz_confirmed.ini", 0);
    start(PROFILE);
    open_menu(); go(OPT_ROW_HZ); press(PAD_LEFT); press(PAD_CROSS); press(PAD_CIRCLE);
    CHECK(g_menu_open && g_out_hz == 60);
    press(PAD_CIRCLE); io(9000);
    CHECK(!g_menu_open && key("target_hz") == 60 && g_out_hz == 60);
    /* the display refuses: said once, not tried again and again, not saved; the other row is */
    start(PROFILE); g_refuse = 1;
    open_menu(); go(OPT_ROW_HZ); press(PAD_LEFT); go(OPT_ROW_RENDER); CHECK(!strcmp(g_osd_toast, "ERR: REFUSED")); press(PAD_RIGHT); press(PAD_CIRCLE); io(9000);
    CHECK(g_modes == 1 && key("target_hz") == 60 && key("render_mode") == 1 && g_saves == 1);
    /* refused, and then other rows are changed: the display is left alone. X on the rate asks it once more */
    start(PROFILE); g_refuse = 1; g_canvas_mode = 1;
    open_menu(); go(OPT_ROW_HZ); press(PAD_LEFT); press(PAD_CROSS); CHECK(g_modes == 1 && g_hz_last_err && g_out_hz == 60);
    go(OPT_ROW_MULT); press(PAD_RIGHT); go(OPT_ROW_FG); press(PAD_RIGHT); press(PAD_RIGHT); CHECK(g_modes == 1 && g_hz_last_err);
    go(OPT_ROW_HZ); press(PAD_CROSS); CHECK(g_modes == 2 && g_hz_last_err); g_refuse = 0; press(PAD_CROSS); CHECK(g_modes == 3 && g_out_hz == 120 && !g_hz_last_err);
    press(PAD_CIRCLE); press(PAD_CIRCLE);
    put_file("hz_confirmed.ini", "cafebabe:120\n"); start(PROFILE); g_refuse = 1; g_canvas_mode = 1;      /* also where the rate was kept before */
    open_menu(); go(OPT_ROW_HZ); press(PAD_LEFT); press(PAD_CROSS); CHECK(g_modes == 1 && g_hz_last_err == 1);
    go(OPT_ROW_MULT); press(PAD_RIGHT); press(PAD_CROSS); go(OPT_ROW_FG); press(PAD_RIGHT); press(PAD_RIGHT); CHECK(g_modes == 1 && g_hz_last_err == 1); press(PAD_CIRCLE);
    /* a display that does not tell what it is: kept with X it stays and is saved. The next start used to switch and ask again; since a console
       stood still after a change of the rate at a start, a start asks no display it was not kept on: 60 Hz, and X on the row asks */
    for (int how = 0; how < 3; how++) {
        put_file("hz_confirmed.ini", 0); g_no_edid = 1; start(PROFILE);
        open_menu(); go(OPT_ROW_HZ); press(PAD_LEFT); if (how == 1) press(PAD_CROSS); if (how == 2) press(PAD_TRIANGLE); if (how < 2) press(PAD_OPTIONS);
        CHECK(g_out_hz == 120 && g_hz_confirm_until && key("target_hz") == 60);
        io(1600); press(PAD_CROSS); io(20000); CHECK(g_out_hz == 120 && !g_hz_confirm_until && key("target_hz") == 120 && g_cfg.target_hz == 120 && g_modes == 1);
        if (!g_menu_open) open_menu(); go(OPT_ROW_COUNTER); press(PAD_RIGHT); press(PAD_CIRCLE); io(9000); CHECK(key("overlay") == 3 && key("target_hz") == 120 && g_out_hz == 120 && g_modes == 1);
        g_out_hz = 60; g_edid_crc = 0; g_last_disk_hash = 0; cfg_reload_from_disk(1); io(12000);         /* the next start: no display is on the list, so none is asked for its name */
        CHECK(g_out_hz == 60 && !g_hz_confirm_until && g_modes == 1 && g_hz_last_err == 2 && !strcmp(g_osd_toast, "120 HZ: PICK IT IN GAME MENU")); io(20000); CHECK(key("target_hz") == 120);
        open_menu(); go(OPT_ROW_COUNTER); press(PAD_RIGHT); press(PAD_CROSS); press(PAD_CIRCLE); io(9000); CHECK(g_modes == 1 && key("overlay") == 4 && key("target_hz") == 120);   /* another row: not asked, and the file keeps the rate */
        open_menu(); go(OPT_ROW_HZ); press(PAD_CROSS); CHECK(g_modes == 2 && g_out_hz == 120 && g_hz_confirm_until); io(20000); CHECK(g_out_hz == 60); press(PAD_CIRCLE); io(1000); CHECK(key("target_hz") == 60);
        g_no_edid = 0;
    }
    /* another row is saved while a start still looks for the display's name: the rate stays in the file */
    put_file("hz_confirmed.ini", "cafebabe:120\n");   // it looks for the name only where some display was kept at the rate
    g_no_edid = 1; start("[bb_probe]\nframegen=1\nmode=8\nfps_lock=0\noverlay=2\nmenu_opacity=80\ntarget_hz=120\nfg_mult=2\n"); g_last_disk_hash = 0; cfg_reload_from_disk(1); io(1000);
    open_menu(); go(OPT_ROW_COUNTER); press(PAD_RIGHT); press(PAD_CIRCLE); io(200); CHECK(!g_hz_last_err && g_out_hz == 60 && key("overlay") == 3 && key("target_hz") == 120); g_no_edid = 0;
    return 0;
}
static int part_e(void)
{
    g_part = "E";
    for (int how = 1; how <= 4; how++) {
        start(PROFILE);
        open_menu(); go(OPT_ROW_RENDER); press(PAD_RIGHT);
        g_fail = how;
        press(PAD_CIRCLE);
        CHECK(!g_menu_open && !strncmp(g_osd_toast, "NOT SAVED", 9) && g_osd_toast_until > g_now + 3000000ull);
        CHECK(key("render_mode") == -1 && key("overlay") == 2 && g_saves == 1);
        CHECK(g_cfg.render_mode == 1);                            /* this start keeps it */
        io(9000); CHECK(g_saves == 1);
        g_fail = 0;
        open_menu(); press(PAD_CIRCLE);                           /* the next closing makes up for it */
        CHECK(g_saves == 2 && key("render_mode") == 1 && !strncmp(g_osd_toast, "SAVED", 5));
        /* the open menu: one try, then at closing */
        open_menu(); go(OPT_ROW_RENDER); press(PAD_RIGHT); g_fail = how; io(20000);
        CHECK(g_saves == 3 && key("render_mode") == 1);
        g_fail = 0; press(PAD_CIRCLE);
        CHECK(g_saves == 4 && key("render_mode") == 2);
    }
    return 0;
}
static int part_f(void)
{
    g_part = "F";
    start(PROFILE);
    put_file("adapt-TITLE00001.ini", "adapt_ver = 234\noom_fg_off = 1\n");
    g_last_disk_hash = 0; cfg_reload_from_disk(1); io(100);
    CHECK(!g_cfg.framegen && g_fg_off);                           /* the guard after a crash */
    open_menu(); go(OPT_ROW_COUNTER); press(PAD_RIGHT); press(PAD_CIRCLE); io(1000);
    CHECK(key("overlay") == 3 && key("framegen") == 1 && !g_cfg.framegen && g_fg_off);
    open_menu(); go(OPT_ROW_COUNTER); press(PAD_RIGHT); g_fail = 1; press(PAD_CIRCLE); io(1000);
    CHECK(!g_cfg.framegen && g_fg_off);
    g_fail = 0; open_menu(); press(PAD_CIRCLE);
    CHECK(key("overlay") == 4 && key("framegen") == 1 && g_fg_off);
    start(PROFILE);                                               /* the player's own Off */
    open_menu(); go(OPT_ROW_FG); press(PAD_RIGHT); press(PAD_CIRCLE);
    CHECK(key("framegen") == 0 && g_fg_off);
    open_menu(); go(OPT_ROW_COUNTER); press(PAD_RIGHT); press(PAD_CIRCLE);
    CHECK(key("framegen") == 0 && key("overlay") == 3);
    /* seen at 60 in its own menu, without a file: off now, but that is not what the next start should read */
    start(0); g_detected_60fps = 1; g_last_disk_hash = 0; cfg_reload_from_disk(1); io(100);
    CHECK(!g_cfg.framegen);
    open_menu(); go(OPT_ROW_OPACITY); press(PAD_LEFT); press(PAD_CIRCLE);
    CHECK(key("framegen") == 1 && key("menu_opacity") == 75);
    /* a game nobody knows, without a file: on, as any other (was: off until the player says so - the owner wants frame
       generation in every game that can run it, no lists of titles; 2026-12-24) */
    start(0); g_known_game = 0; g_last_disk_hash = 0; cfg_reload_from_disk(1); io(100);
    CHECK(g_cfg.framegen);
    open_menu(); go(OPT_ROW_OPACITY); press(PAD_LEFT); press(PAD_CIRCLE);
    CHECK(key("framegen") == 1 && key("menu_opacity") == 75);
    g_known_game = 1;
    return 0;
}
static int part_g(void)
{
    g_part = "U";   /* the row "Upscaler": Sharp unless told otherwise, at work without a new start */
    start(PROFILE); CHECK(g_cfg.upscaler == 1 && key("upscaler") == -1);
    g_us = OPT_US_ON; open_menu(); go(OPT_ROW_UPSCALER); CHECK(g_menu_edit.upscaler == 1); press(PAD_RIGHT); CHECK(!g_menu_edit.upscaler); press(PAD_LEFT); CHECK(g_menu_edit.upscaler == 1); press(PAD_LEFT);
    press(PAD_CIRCLE); io(4000); CHECK(g_saves == 1 && !g_menu_open && key("upscaler") == 0 && g_cfg.upscaler == 0);
    g_last_disk_hash = 0; g_cfg.upscaler = 1; cfg_reload_from_disk(1); CHECK(g_cfg.upscaler == 0);
    /* the default is written too since review 4 (14 a), it was left out until then: config.ini for all games may say something else */
    open_menu(); go(OPT_ROW_UPSCALER); press(PAD_RIGHT); press(PAD_CIRCLE); io(4000); CHECK(key("upscaler") == 1 && g_cfg.upscaler == 1);
    put_file("config.ini", "[bb_probe]\nrender_mode=1\nuncap_auto=1\nupscaler=0\n");
    start(PROFILE); CHECK(g_cfg.render_mode == 1 && g_cfg.uncap_auto == 1 && !g_cfg.upscaler);
    open_menu(); go(OPT_ROW_RENDER); press(PAD_LEFT); go(OPT_ROW_UNCAP); press(PAD_RIGHT); go(OPT_ROW_UPSCALER); press(PAD_RIGHT); press(PAD_CIRCLE); io(4000);
    CHECK(!g_cfg.render_mode && !g_cfg.uncap_auto && g_cfg.upscaler == 1 && !key("render_mode") && !key("uncap_auto") && key("upscaler") == 1);
    g_last_disk_hash = 0; cfg_reload_from_disk(1); CHECK(!g_cfg.render_mode && !g_cfg.uncap_auto && g_cfg.upscaler == 1);   /* the next start */
    put_file("config.ini", 0);
    g_us = OPT_US_SCALE;   /* was "hidden": the row is in every menu now, so the lists below count it */
    g_part = "G";
    for (int cv = 0; cv < 2; cv++) for (int down = 0; down < 13 + cv; down++) {
        start(PROFILE); g_canvas_mode = cv;
        open_menu();
        for (int i = 0; i < down; i++) press(PAD_DOWN);
        int vis[OPT_ROW_N + 4], n = opt_menu_rows_cv(g_menu_edit.framegen, g_menu_edit.preset, g_menu_edit.fps_lock, cv, vis);
        n = opt_menu_add_upscaler(vis, opt_menu_add_uncap(vis, opt_menu_add_render(vis, n, OPT_RM_OPEN), OPT_UC_OPEN), g_us);
        const int row = vis[g_menu_sel];
        CHECK(down % n == g_menu_sel);
        press(PAD_SQUARE);
        n = opt_menu_rows_cv(g_menu_edit.framegen, g_menu_edit.preset, g_menu_edit.fps_lock, cv, vis);
        n = opt_menu_add_upscaler(vis, opt_menu_add_uncap(vis, opt_menu_add_render(vis, n, OPT_RM_OPEN), OPT_UC_OPEN), g_us);
        CHECK(g_menu_sel < n && vis[g_menu_sel] == row && !g_menu_edit.render_mode && !g_menu_edit.uncap_auto);
        press(PAD_CIRCLE);
    }
    g_canvas_mode = 0;
    /* RESET leaves frame generation on: a title outside the list, and one that is listed and runs at 60 in its own menu. Until 24.12.2026 it
       went off at once and framegen = 0 into the file. And what the launcher wrote and no row shows is not thrown away */
    #define HIDDEN "pro_try=1\nfg_path=2\nmenu_hold_ms=1500\nmanual_mode=1\ntwo_buffer=1\nshave_mode=1\nreg_mode=2\npace_order=3\npost_mid=1\n"
    for (int k = 0; k < 4; k++) {
        start(k == 3 ? "[bb_probe]\nframegen=0\noverlay=2\noverlay_only=1\n" : PROFILE HIDDEN); g_known_game = k == 1;
        if (k == 1) g_detected_60fps = 1;
        g_last_disk_hash = 0; cfg_reload_from_disk(1); io(100); CHECK(g_cfg.framegen == (k != 3));
        fg_config_t def; cfg_defaults(&def); const int on = k < 2 || def.framegen;   /* on stays on; a switch that is off takes the default, whatever that is */
        open_menu(); if (k == 2) { go(OPT_ROW_FG); press(PAD_RIGHT); }
        go(OPT_ROW_COUNTER); press(PAD_RIGHT); press(PAD_SQUARE);
        CHECK(g_menu_edit.framegen == on && g_cfg.framegen == on && g_fg_off == !on && !g_cfg.overlay);
        press(PAD_CIRCLE); io(4000); CHECK(key("framegen") == on && !key("overlay") && g_cfg.framegen == on);
        if (k == 3) { CHECK(key("overlay_only") == 1); continue; }
        CHECK(key("pro_try") == 1 && key("fg_path") == 2 && key("menu_hold_ms") == 1500 && key("manual_mode") == 1 && key("two_buffer") == 1);
        CHECK(key("shave_mode") == 1 && key("reg_mode") == 2 && key("pace_order") == 3 && key("post_mid") == 1);
    }
    g_known_game = 1; g_detected_60fps = 0;
    return 0;
}
static int part_h(void)
{
    /* "Render scale" where the running game takes it: Left / Right pick, cross gives it to the game, and so does the closing. Before
       2026-12-23 every step on the way was given to the game */
    g_part = "H"; g_live = 1;
    start(PROFILE); open_menu(); go(OPT_ROW_RENDER); press(PAD_RIGHT); press(PAD_RIGHT); CHECK(g_menu_edit.render_mode == 2 && !g_cfg.render_mode);
    g_look = 1; io(9000); CHECK(!g_saves && !g_cfg.render_mode && g_menu_edit.render_mode == 2);   /* as long as nobody knows whether it takes it */
    go(OPT_ROW_COUNTER); press(PAD_RIGHT); CHECK(g_cfg.overlay == 3 && !g_cfg.render_mode);  /* another row does not take it along */
    io(4000); CHECK(g_saves == 1 && key("overlay") == 3 && !key("render_mode") && !g_cfg.render_mode && g_menu_edit.render_mode == 2);
    go(OPT_ROW_RENDER); press(PAD_CROSS); CHECK(g_cfg.render_mode == 2 && g_menu_open); io(4000); CHECK(g_saves == 2 && key("render_mode") == 2);
    press(PAD_RIGHT); CHECK(g_cfg.render_mode == 2); press(PAD_CIRCLE); io(1000); CHECK(g_cfg.render_mode == 3 && g_saves == 3 && key("render_mode") == 3);
    open_menu(); go(OPT_ROW_RENDER); press(PAD_RIGHT); press(PAD_LEFT); press(PAD_CIRCLE); io(1000); CHECK(g_cfg.render_mode == 3 && g_saves == 3);
    open_menu(); go(OPT_ROW_RENDER); press(PAD_LEFT); press(PAD_TRIANGLE); io(100); CHECK(g_cfg.render_mode == 2 && g_saves == 4 && key("render_mode") == 2);
    if (g_menu_open) press(PAD_CIRCLE);
    g_look = 0; start(PROFILE); open_menu(); go(OPT_ROW_RENDER); press(PAD_RIGHT); io(600); press(PAD_RIGHT); io(600); CHECK(!g_saves && !g_cfg.render_mode);
    io(500); CHECK(g_saves == 1 && g_cfg.render_mode == 2 && key("render_mode") == 2 && g_menu_open); io(20000); CHECK(g_saves == 1);   /* 1 s of rest gives it to the game */
    g_look = 1; press(PAD_RIGHT); go(OPT_ROW_HZ); press(PAD_LEFT); io(2000); CHECK(g_out_hz == 120 && g_cfg.render_mode == 2); io(16000); press(PAD_CIRCLE);   /* the rate does not take the size along */
    g_look = 0; g_live = 0;
    return 0;
}
static int part_i(void)
{
    /* messages: each has its time, in the open menu too (main.c osd_build_slot), and what the menu does by itself is not said over the row's own line */
    g_part = "I1"; start(PROFILE); pad(0); io(100); g_same_ts = ++g_now; pad(COMBO); for (int i = 0; i < 28; i++) { io(100); pad(COMBO); CHECK(!g_menu_open); } for (int i = 0; i < 4; i++) { io(100); pad(COMBO); }
    CHECK(g_menu_open); g_same_ts = 0; pad(0);       /* a pad that sends nothing new while the buttons are held */
    g_part = "I0"; start(PROFILE); pad(COMBO); for (int i = 0; i < 32; i++) { io(100); pad(COMBO); } pad(0); CHECK(g_menu_open && !g_menu_seen);       /* no frame has shown it yet */
    press(PAD_RIGHT); press(PAD_CROSS); press(PAD_SQUARE); press(PAD_DOWN); CHECK(g_menu_open && g_menu_edit.framegen == g_cfg.framegen && g_cfg.framegen && !g_menu_sel);
    pad(PAD_RIGHT); g_menu_seen = 1; g_menu_drawn = g_flips; pad(PAD_RIGHT); CHECK(g_cfg.framegen); pad(0); press(PAD_RIGHT); CHECK(!g_cfg.framegen);          /* held since before: no press either */
    #define LEFT ((long long)g_osd_toast_until - (long long)g_now)
    g_part = "I";
    start(PROFILE); g_osd_toast_until = g_now + 60000000ull; open_menu(); CHECK(LEFT <= 0);                   /* an old one does not go on in the menu */
    go(OPT_ROW_COUNTER); press(PAD_RIGHT); CHECK(LEFT <= 0); press(PAD_CROSS); CHECK(LEFT <= 0);
    io(4000); CHECK(g_saves == 1 && LEFT <= 0);                                                               /* saved by itself */
    press(PAD_TRIANGLE); CHECK(g_saves == 2 && !strncmp(g_osd_toast, "SAVED", 5) && LEFT > 2000000 && LEFT <= 2500000);
    io(3000); press(PAD_SQUARE); CHECK(!strcmp(g_osd_toast, "DEFAULTS LOADED") && LEFT > 2000000 && LEFT <= 2500000);
    io(1200); CHECK(g_saves == 3 && !strcmp(g_osd_toast, "DEFAULTS LOADED") && LEFT > 800000);                /* the save behind it does not cut it short */
    go(OPT_ROW_COUNTER); press(PAD_RIGHT); g_fail = 1; io(1500); CHECK(g_saves == 4 && !strncmp(g_osd_toast, "NOT SAVED", 9) && LEFT > 2000000); g_fail = 0;      /* that is said */
    press(PAD_CIRCLE); CHECK(!g_menu_open && LEFT > 2000000);
    start(PROFILE); open_menu(); press(PAD_CIRCLE); CHECK(!g_menu_open && !strncmp(g_osd_toast, "FG:", 3) && LEFT > 2000000 && LEFT <= 2500000);
    for (g_stopped = 2; g_stopped >= 0; g_stopped--) { start(PROFILE); open_menu(); press(PAD_CIRCLE); CHECK(!strcmp(g_osd_toast, g_stopped ? "FG: NOT RUNNING" : "FG:Performance X2 60HZ")); } g_stopped = 0;
    return 0;
}
int main(void) { return part_i() || part_h() || part_a() || part_b() || part_c() || part_d() || part_e() || part_f() || part_g(); }
"""


def program(main: str, folder: str) -> str:
    cfg_t = main[main.index("typedef struct {\n    int framegen;"):]
    cfg_t = cfg_t[:cfg_t.index("} fg_config_t;") + len("} fg_config_t;")]
    defs = [next(ln for ln in main.splitlines() if ln.startswith(p)) for p in (
        "static int g_reg_deferred = 0", "static int g_af_adapt_overridden = 0", "static uint32_t g_last_disk_hash = 0",
        "#define MENU_SAVE_IDLE_US ", "#define MR_ASK_US ", "#define MR_READ_US ", "static volatile int g_mr_can, g_mr_press;", "static volatile uint64_t g_mr_until;")]
    head = SAVE[:SAVE.index("static void menu_defaults(void)")]
    for stub in ("static int hz_is_confirmed(uint32_t crc, int hz) { (void)crc; return hz <= 60; }\n",
                 "static void hz_flush_confirm_save_io(void) {}\n", "static uint64_t sceKernelGetProcessTime(void) { return 0; }\n"):
        assert head.count(stub) == 1, stub
        head = head.replace(stub, "")
    stub = "{ (void)f; (void)m; return open(p, O_RDONLY); }"   # it only reads
    assert head.count(stub) == 1
    head = head.replace(stub, "{ (void)m; return open(p, f ? O_WRONLY | O_CREAT | O_TRUNC | BIN : O_RDONLY, 0600); }")
    head = "#ifdef _WIN32\n#define BIN _O_BINARY\n#else\n#define BIN 0\n#endif\n" + head
    a = head.index("static int opt_menu_rows_cv(")
    head = head[:a] + head[head.index("\n", a) + 1:]
    head = head.replace("__FNS__", STUBS + "\n".join(defs + [extract_function(main, s) for s in FNS]))
    n60 = extract_function(main, "static inline int hfr_allows_60fps_fg(void)") + "\n" + extract_function(main, "static inline int native60_blocks_fg(void)")
    return (head.replace("__FAMILIES__", FAMILIES).replace("__CFG_T__", cfg_t).replace("__REAL_N60__", n60)
            .replace("__LOG_DIR__", folder) + PROGRAM)


def run(name: str, main: str) -> tuple[int, str]:
    OUT.mkdir(parents=True, exist_ok=True)
    c, exe = OUT / f"{name}.c", OUT / f"{name}.exe"
    with tempfile.TemporaryDirectory() as td:
        c.write_text(program(main, td.replace("\\", "/")), encoding="utf-8")
        r = subprocess.run([str(LLVM / "clang.exe"), "-O1", "-w", "-I", str(ROOT / "classic" / "source"), str(c), "-o", str(exe)],
                           capture_output=True, text=True)
        if r.returncode:
            return 99, r.stderr[-3000:]
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=300)
        return r.returncode, r.stdout + r.stderr


M = [
    ("a pad that is held still", " && (g_menu_open || !g_combo_t)) return;", ") return;"),
    ("nothing at closing", "(!open || (!owed && now - t_last >= idle))", "(open && (!owed && now - t_last >= idle))"),
    ("a refusal goes with the next save", "e.target_hz != hz ? 3000000ull : MENU_SAVE_IDLE_US;", "MENU_SAVE_IDLE_US;"),
    ("a menu the thread did not see", "const int missed = n != shows;", "const int missed = 0;"),
    ("only after 3 s", "#define MENU_SAVE_IDLE_US 1000000ull", "#define MENU_SAVE_IDLE_US 3000000ull"),
    ("nothing in the open menu", "(!owed && now - t_last >= idle)", "0"),
    ("at every press", "now - t_last >= idle", "1"),
    ("always at closing", "if (req || (memcmp(&e, &was, sizeof(e)) != 0 &&", "if (req || (1 &&"),
    ("a write is not remembered", "else { was = e; was.target_hz = g_cfg.target_hz; }", ""),
    ("does not wait for the answer", "    if (__atomic_load_n(&g_hz_confirm_until, __ATOMIC_ACQUIRE)) return 1;\n    e.target_hz", "    e.target_hz"),
    ("the picked rate is dropped", "if (pick != g_cfg.target_hz && pick != s_asked) {", "if (0) {"),
    ("a refused rate counts", "hz > 60 && hz != __atomic_load_n(&g_out_hz, __ATOMIC_ACQUIRE) ? was.target_hz : hz;", "hz;"),
    ("asked for with every row", "((req & HZ_ASKED) || s_hz_dumb || !__atomic_load_n(&g_hz_last_err, __ATOMIC_ACQUIRE))", "1"),
    ("a start asks a display nobody knows", "if (asked || (conf && !hung))", "if (1)"),
    ("a display that was not asked loses the rate", "&& __atomic_load_n(&g_hz_last_err, __ATOMIC_ACQUIRE) != 2", ""),
    ("X on another row asks", 'vis[g_menu_sel] == OPT_ROW_HZ ? "menu-rate" : "menu-apply"', '"menu-rate"'),
    ("X on the rate does not", 'vis[g_menu_sel] == OPT_ROW_HZ ? "menu-rate" : "menu-apply"', '"menu-apply"'),
    ("an unknown display loses the rate", "(save_hz != __atomic_load_n(&g_out_hz, __ATOMIC_ACQUIRE) &&\n                          (__atomic_load_n(&g_edid_crc, __ATOMIC_ACQUIRE) || __atomic_load_n(&g_hz_last_err, __ATOMIC_ACQUIRE)) &&", "(1 &&"),
    ("so does a start that still looks for its name", "(__atomic_load_n(&g_edid_crc, __ATOMIC_ACQUIRE) || __atomic_load_n(&g_hz_last_err, __ATOMIC_ACQUIRE)) &&", "1 &&"),
    ("a failed write is taken for done", "owed = !g_last_disk_hash;", "owed = 0;"),
    ("a failed write is forgotten", "        if (!owed) was = g_cfg; ", "        was = g_cfg; "),
    ("tries on and on", "(!owed && now - t_last", "(now - t_last"),
    ("write errors ignored", "if (bad || rename(tmp, path) != 0) {", "if (rename(tmp, path) != 0) {"),
    ("rename errors ignored", "if (bad || rename(tmp, path) != 0) {", "if (bad || (rename(tmp, path), 0)) {"),
    ("flush errors ignored", "int bad = fflush(f) != 0 || ferror(f);", "int bad = 0; fflush(f);"),
    ("the plugin's Off is saved", "if (!e.framegen && !was.framegen && cfg_file_framegen()) g_cfg.framegen = 1;", ""),
    ("the player's Off is not", "if (!e.framegen && !was.framegen && cfg_file_framegen())", "if (!e.framegen)"),
    ("On stays after a failed write", "{ g_last_disk_hash = h; g_cfg.framegen = e.framegen; }", "g_last_disk_hash = h;"),
    ("a game at 60 is off for good", "    c.framegen = 1;   // the files' word alone, whatever the game runs at\n", ""),
    ("chosen in a menu nobody sees", "    if (!open_said) return;   // no frame", "    // no frame"),
    ("said without being asked", "        if (open && !req && !owed) { g_osd_toast_until = told_until; memcpy(g_osd_toast, told, sizeof(told)); }   // by itself: what was said stays, then the row's line\n", ""),
    ("closing says that it runs", "} else if (g_cfg.framegen && fg_stopped()) {", "} else if (0) {"),
    ("the save cuts a message short", "{ g_osd_toast_until = told_until;", "{ g_osd_toast_until = 0;"),
    ("an old message in the menu", "                g_osd_toast_until = 0;\n", ""),
    ("every step goes to the game", "slim.render_mode = g_cfg.render_mode; }", "}"),
    ("a size nobody has looked at is given to the game", "    if (open && rm_looks(e.render_mode)) e.render_mode = g_cfg.render_mode;\n", ""),
    ("the rate waits for cross", "    if (open && now - t_pick >= MENU_SAVE_IDLE_US) {", "    if (0) {"),
    ("the row keeps the refused rate", "    if (open && pick == s_asked && pick != g_cfg.target_hz &&", "    if (0 &&"),
    ("closing asks it again", "if (pick != g_cfg.target_hz && pick != s_asked) {", "if (pick != g_cfg.target_hz) {"),
    ("the circle that closes the menu answers", "    hz_prev_btn = raw_btn;   // with the menu open too", "    if (!g_menu_open) hz_prev_btn = raw_btn;   // with the menu open too"),
    ("every step switches the display", "    if (open && now - t_pick >= MENU_SAVE_IDLE_US) {", "    if (open && pick != hz) {"),
    ("the rate takes the size along", "        if (rm_waits(e.render_mode)) e.render_mode = g_cfg.render_mode;", "        ;"),
    ("a picture nobody saw is kept", "> now + 13500000ull) return;", "> now + 15000000ull) return;"),
    ("the size waits for cross", "if (open && rm_looks(e.render_mode))", "if (open && rm_waits(e.render_mode))"),
    ("the size is not written", "        g_cfg.render_mode = e.render_mode;\n", ""),
    ("square switches it off", "        if (had.framegen) g_menu_edit.framegen = 1;\n", ""),
    ("square forgets the launcher's keys", "g_menu_edit.fg_path = had.fg_path;", ""),
    ("an unknown game is switched on", "    (void)parse_ini_file(path, &c, &h);\n    return c.framegen;", "    return 1;"),
]


def mutant(m: tuple) -> tuple[str, int, str]:
    name, a, b = m
    assert MAIN.count(a) == 1, (name, MAIN.count(a))
    return (name, *run("m_" + "".join(ch if ch.isalnum() else "_" for ch in name), MAIN.replace(a, b)))


fail = False
rc, out = run("menu", MAIN)
if rc:
    print(out)
    fail = True
elif len(sys.argv) == 1:
    with concurrent.futures.ThreadPoolExecutor(2) as ex:
        for name, rc, out in ex.map(mutant, M):
            if rc != 1:
                print(f"FAIL: the broken copy \"{name}\" gives {rc}\n{out[-600:]}")
                fail = True
    print(f"{len(M)} broken copies")
thread = extract_function(MAIN, "static void *io_thread(void *arg)")
order = [thread.index(x) for x in ("hz_flush_confirm_save_io();", "hz_io_tick(", "menu_save_io(")]
if order != sorted(order) or thread.count("menu_save_io(") != 1 or "cfg_save_game_ini(" in thread or MAIN.count("g_cfg_save_req, 0,") != 2:
    print("FAIL: io_thread: the output rate first, then the one place that writes the menu")
    fail = True
print("test_menu_close_save:", "FAIL" if fail else "PASS")
sys.exit(1 if fail else 0)
