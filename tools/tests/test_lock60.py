#!/usr/bin/env python3
"""LOCK60: the row "FPS lock", "the game makes at most this many frames of its own".

1. The functions of main.c as they are (the program of test_forcefg.py: config, menu row, Force FG, the frame-120 decision,
   the flip hook's want_fg) with lock60_sync: the steps and ends of the row, files of today and of before, and who gives a
   native 60 fps game its generated frames: the lock, the FG path, Force FG, the safety blocks, in the boot and in the
   running game, with the canvas set up and without.
2. opt_status.h: what the row says at every output rate and multiplier, and that it is the number of fps_own_max.
3. The launcher: the same list and default, the same reading of old files, the key of the new ones.
4. The virtual console of cadence_rig.py: the average is right with every value, the gaps between the game's frames are the
   two whole numbers of refreshes next to it, the default holds nobody, no value makes a game faster, both flip paths.
Then broken copies have to fail.
"""
import collections
import concurrent.futures
import pathlib
import random
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cadence_rig as rig       # noqa: E402
import test_forcefg as F        # noqa: E402

ROOT, SRC, MAIN = F.ROOT, F.SRC, F.MAIN_C
LAUNCHER = [(ROOT / "launcher" / "src" / n).read_text(encoding="utf-8").replace("\r\n", "\n") for n in ("main.c", "app.c")]

STUBS = r"""
extern int atoi(const char *);
static int g_inject_on, g_ladder_native60, g_t_late_ok, g_late60_flag, g_fmt_supported;
static uint32_t g_bw, g_bh, g_t_dfmt, g_cv_scanout_fmt;
static struct { uint32_t format; } g_attr;
static int late60_can_start(void) { return g_t_late_ok; }
static int late60_scope_ok(int a, uint32_t b, uint32_t c, int d, uint32_t e, uint32_t f) { return 1; }
static int late60_gate(int a, int b) { return b; }
#define LOCK_LATE_WINS 60
static volatile int g_lock_late, g_late_can, g_late60_done, g_late60_req, g_mem_hibernating, g_t_quiet = 1;
static volatile uint32_t g_osd_real_fps_x10;
static volatile uint64_t g_hz_confirm_until;
#define LATE60_MIN_30_WINS 16
#define STAGE(...) ((void)0)
static int late60_alloc_quiet_now(void) { return g_t_quiet; }
"""
TEST = r"""
static int wants(void)          /* the flip hook generates */
{
    @WANT@
    return want_fg;
}
static void put(int lock, int route)     /* a start: FG on, 60 Hz, the canvas set up, nothing decided yet */
{
    boot(lock, route, 1, ""); g_cfg.force_fg = 0; g_out_hz = 60; g_cfg.target_hz = 60; g_inject_on = 8; g_ladder_native60 = 0; g_t_late_ok = 0;
    forcefg_sync(); lock60_sync(); g_forcefg_seen = 0; g_detected_60fps = 0; g_inert_reason[0] = 0; g_lock_late = 0;
}
static void set(int lock) { fg_config_t e = menu_open(); e.fps_lock = lock; apply(e); lock60_sync(); }
static int file(const char *text) { fg_config_t c; cfg_defaults(&c); input = text; parse_ini_file("title", &c, 0); return c.fps_lock; }
int main(void)
{
    /* the row */
    fg_config_t c; cfg_defaults(&c); ASSERT(c.fps_lock == 60);
    for (int v = 60; v >= 20; v -= 5) { ASSERT(c.fps_lock == v); menu_adjust_row(&c, OPT_ROW_LOCK, -1); }
    ASSERT(c.fps_lock == 20); menu_adjust_row(&c, OPT_ROW_LOCK, -1); ASSERT(c.fps_lock == 20);
    for (int v = 20; v <= 60; v += 5) { ASSERT(c.fps_lock == v); menu_adjust_row(&c, OPT_ROW_LOCK, 1); }
    ASSERT(c.fps_lock == 60);
    c.fps_lock = 33; menu_adjust_row(&c, OPT_ROW_LOCK, 1); ASSERT(c.fps_lock == 35);
    c.fps_lock = 33; menu_adjust_row(&c, OPT_ROW_LOCK, -1); ASSERT(c.fps_lock == 30);
    printf("1 row: 20..60 in steps of 5, the ends stay\n");
    /* 120 is one step above 60, and there only with an output of 100 / 120 Hz, or one that is to be */
    for (int k = 0; k < 4; k++) {
        const int hz = k & 1 ? 120 : 100; c.target_hz = k < 2 ? hz : 60; g_out_hz = k < 2 ? 60 : hz; c.fps_lock = 55;
        menu_adjust_row(&c, OPT_ROW_LOCK, 1); ASSERT(c.fps_lock == 60); menu_adjust_row(&c, OPT_ROW_LOCK, 1); ASSERT(c.fps_lock == 120);
        menu_adjust_row(&c, OPT_ROW_LOCK, 1); ASSERT(c.fps_lock == 120); menu_adjust_row(&c, OPT_ROW_LOCK, -1); ASSERT(c.fps_lock == 60);
    }
    c.target_hz = g_out_hz = 60; c.fps_lock = 120;                      /* chosen, then back to 60 Hz: the row shows 60 and goes on from there, the choice stays */
    ASSERT(fps_lock_shown(120, 0) == 60 && fps_lock_shown(120, 1) == 120 && fps_lock_shown(45, 0) == 45 && fps_lock_shown(45, 1) == 45);
    menu_adjust_row(&c, OPT_ROW_LOCK, 1); ASSERT(c.fps_lock == 120); menu_adjust_row(&c, OPT_ROW_LOCK, -1); ASSERT(c.fps_lock == 55);
    printf("1b 120: behind 60 at 100 / 120 Hz, nowhere else\n");
    /* files */
    ASSERT(file("framegen = 1\n") == 60 && file("fps_lock = 0\n") == 60 && file("fps_lock = 30\n") == 60 && file("fps_lock = 20\n") == 20 && file("fps_lock = 60\n") == 60);
    ASSERT(file("fps_lock=30\nlock_rule=1\n") == 30 && file("lock_rule = 1\nfps_lock = 30\n") == 30 && file("fps_lock=0\nlock_rule=1\n") == 60);
    ASSERT(file("fps_lock=47\nlock_rule=1\n") == 47 && file("fps_lock=7\nlock_rule=1\n") == 20 && file("fps_lock=90\nlock_rule=1\n") == 60 && file("fps_lock=-5\n") == 60);
    for (int v = 20; v <= 60; v += 5) {      /* what the menu saves is read back */
        char b[96] = ""; snprintf(b, sizeof(b), @SAVED_LOCK@ @SAVED_RULE@, v); ASSERT(file(b) == v);
        snprintf(b, sizeof(b), "post_mid=0\n" @LAUNCHER_LOCK@ "tile_idx=-1\n", v); ASSERT(file(b) == v);
    }
    ASSERT(file("fps_lock=120\nlock_rule=1\n") == 120 && file("fps_lock = 120\n") == 120 && file("fps_lock=119\nlock_rule=1\n") == 60 && file("fps_lock=100\nlock_rule=1\n") == 60 && file("fps_lock=240\n") == 60);
    { char b[96] = ""; snprintf(b, sizeof(b), @SAVED_LOCK@ @SAVED_RULE@, 120); ASSERT(file(b) == 120); }
    cfg_defaults(&c); c.fps_lock = 45; input = "preset=0\n"; parse_ini_file("title", &c, 0); ASSERT(c.fps_lock == 45);   /* no key: the general file's stays */
    printf("2 files: an old 30 or 0 is the default, 20 stays, today's are read as they are\n");
    /* a game that makes 60 by itself, 60 Hz output, from the start */
    for (int lock = 20; lock <= 60; lock += 5) for (int route = 0; route < 2; route++) {
        put(lock, route); lock60_sync(); frame120(59.9, 100); lock60_sync();
        ASSERT(wants() == (lock < 60 || !route) && g_cfg.fps_lock == lock && g_auto_route == route);
        put(lock, route); g_fg_off = 1; g_cfg.framegen = 0; lock60_sync(); frame120(59.9, 100); ASSERT(!wants());   /* FG off: only the cap */
        put(lock, route); g_mbuf_state = -1; lock60_sync(); frame120(59.9, 100); ASSERT(g_detected_60fps == 1 && wants() == !route + (route && lock < 60));
    }
    /* 120: what the plugin goes by is 60 at 60 Hz, and in a game that asked VideoOut for 30 while "Unlock FPS" is off */
    for (int hz = 60; hz <= 120; hz += 20) for (int rate = -1; rate <= 2; rate++) for (int un = 0; un < 2; un++) for (int lock = 20; lock <= 120; lock += lock == 60 ? 60 : 5) {
        put(lock, 1); g_out_hz = hz; g_game_flip_rate = rate; g_cfg.uncap_auto = un;
        ASSERT(player_lock() == (lock < 120 ? lock : hz >= 100 && (rate < 1 || un) ? 120 : 60));
    }
    g_game_flip_rate = 0; g_cfg.uncap_auto = 0;
    for (int route = 0; route < 2; route++) {                            /* so a native 60 at 60 Hz is what it is with 60 */
        put(120, route); lock60_sync(); frame120(59.9, 100); lock60_sync(); ASSERT(wants() == !route && g_cfg.fps_lock == 120 && !g_lock_late);
    }
    put(60, 1); frame120(59.9, 100); set(120); ASSERT(!wants() && g_detected_60fps); set(45); ASSERT(wants()); set(120); ASSERT(!wants() && g_detected_60fps);
    printf("3 a native 60 at 60 Hz: pairs with a lock below 60 or a path chosen by hand, today's native 60 otherwise\n");
    /* live, the canvas still set up: 60 -> 45 -> 60 */
    put(60, 1); frame120(59.9, 100); lock60_sync(); ASSERT(!wants() && !strcmp(g_inert_reason, "60FPS NATIVE (FG OFF)"));
    set(45); ASSERT(wants() && !g_detected_60fps && !g_inert_reason[0] && !g_lock_late);
    for (int i = 0; i < 9; i++) { frame120(30.0, 400 + i); lock60_sync(); } ASSERT(wants());
    set(60); ASSERT(!wants() && g_detected_60fps && !strcmp(g_inert_reason, "60FPS NATIVE (FG OFF)") && g_fg60_left == 1);
    set(30); ASSERT(wants()); set(20); ASSERT(wants()); set(60); ASSERT(!wants());
    /* a safety block under a lock: the native 60 is back, and no pairs while it lasts */
    put(45, 1); frame120(59.9, 100); ASSERT(wants());
    strcpy(g_inert_reason, "INERT: SAFE CANVAS LOWMEM"); lock60_sync(); ASSERT(g_detected_60fps == 1 && !strcmp(g_inert_reason, "INERT: SAFE CANVAS LOWMEM"));
    put(45, 1); frame120(59.9, 100); cv_gov_off_all = 1u; frame120(59.9, 130); lock60_sync(); cv_gov_off_all = 0u; frame120(59.9, 140); lock60_sync(); ASSERT(g_detected_60fps == 1);   /* the governor's OFF is for the session */
    set(60); ASSERT(!g_ff.gov_end); set(45); ASSERT(wants());                                        /* and ends with the lock */
    /* a 30 fps game: a change of the lock never makes it a native 60 */
    put(60, 1); frame120(30.0, 100); set(45); set(60); ASSERT(wants() && !g_detected_60fps);
    printf("4 live: the pairs begin and end with the lock; safety blocks win\n");
    /* live, the memory was given back at frame 120: held at 30 for the late start, for a while */
    put(60, 1); frame120(59.9, 100); g_inject_on = 0; g_mbuf_state = 0; g_ladder_native60 = 1; g_t_late_ok = 1; strcpy(g_inert_reason, "INERT: SAFE 60FPS NATIVE"); lock60_sync(); ASSERT(!g_lock_late);   /* the reason as safe_refuse writes it */
    set(50); ASSERT(g_lock_late == 1 && g_detected_60fps); for (int i = 0; i < 80; i++) lock60_sync(); ASSERT(g_lock_late == LOCK_LATE_WINS);
    set(60); ASSERT(!g_lock_late && g_detected_60fps); set(50); ASSERT(g_lock_late == 1); g_cfg.framegen = 0; lock60_sync(); ASSERT(!g_lock_late); g_cfg.framegen = 1; lock60_sync(); ASSERT(g_lock_late == 1);
    g_ladder_native60 = 0; lock60_sync(); ASSERT(!g_lock_late); g_ladder_native60 = 1; lock60_sync(); ASSERT(g_lock_late == 1); g_t_late_ok = 0; lock60_sync(); ASSERT(!g_lock_late);
    printf("5 live without the canvas: 30 until the late start has come, 30 s at most\n");
    /* the late start waited for a game that would not stop allocating: once more when it has stopped, but only then */
    put(60, 1); frame120(59.9, 100); g_inject_on = 0; g_mbuf_state = 0; g_ladder_native60 = 1; g_t_late_ok = 1; strcpy(g_inert_reason, "INERT: SAFE 60FPS NATIVE");
    g_t_quiet = 0; set(45); for (int i = 0; i < 200; i++) lock60_sync(); ASSERT(g_lock_late == LOCK_LATE_WINS); g_t_quiet = 1; lock60_sync(); ASSERT(g_lock_late == 1);
    for (int i = 0; i < 200; i++) lock60_sync(); ASSERT(g_lock_late == LOCK_LATE_WINS); g_t_quiet = 0; lock60_sync(); g_t_quiet = 1; lock60_sync(); ASSERT(g_lock_late == LOCK_LATE_WINS);
    /* it comes, and the lock goes back to 60: the native 60 as well. Not when the start has failed */
    #define COME() (g_inject_on = 8, g_mbuf_state = 1, g_detected_60fps = 0, g_ladder_native60 = 0, g_t_late_ok = 0, g_inert_reason[0] = 0, g_forcefg_seen = 0)
    COME(); lock60_sync(); lock60_sync(); ASSERT(wants() && !g_lock_late && !g_detected_60fps); for (int i = 0; i < 9; i++) { frame120(30.0, 900 + i); lock60_sync(); } ASSERT(wants());
    set(60); ASSERT(!wants() && g_detected_60fps && g_fg60_left == 1); set(45); ASSERT(wants()); set(60); ASSERT(!wants());
    /* the output goes to 120 Hz under a native 60 that was refused: a late start after 8 quiet seconds at 60, nothing is held */
    for (int c = 0; c < 6; c++) {
        put(c == 5 ? 45 : 60, 1); frame120(59.9, 100); g_inject_on = 0; g_mbuf_state = 0; g_detected_60fps = 1; g_ladder_native60 = c != 1; g_t_late_ok = 1; g_late60_done = g_late60_req = 0; strcpy(g_inert_reason, "INERT: SAFE 60FPS NATIVE");
        g_osd_real_fps_x10 = 599; for (int i = 0; i < 99; i++) lock60_sync(); ASSERT(!g_late60_req);                   /* at 60 Hz: never */
        g_out_hz = g_cfg.target_hz = 120; g_hz_confirm_until = c == 2; g_t_quiet = c != 3; if (c == 4) g_osd_real_fps_x10 = 300;
        for (int i = 0; i < 15; i++) lock60_sync(); ASSERT(!g_late60_req && !g_lock_late); for (int i = 0; i < 9; i++) lock60_sync(); ASSERT(g_late60_req == (c == 0 || c == 5) && g_late60_done == g_late60_req && !g_lock_late);
        g_hz_confirm_until = 0; g_t_quiet = 1; if (!g_late60_req) continue;
        g_late60_req = 0; for (int i = 0; i < 99; i++) lock60_sync(); ASSERT(!g_late60_req);                            /* once */
        COME(); lock60_sync(); ASSERT(wants()); g_out_hz = g_cfg.target_hz = 60; lock60_sync(); ASSERT(wants() == (c == 5)); set(60); ASSERT(!wants() && g_detected_60fps);
    }
    /* with 120 nothing holds that game at 60 any more: the start comes for one that is slower than the display, whatever it makes, and not for one that makes its rate */
    for (int c = 0; c < 6; c++) {
        static const uint32_t own[6] = { 599, 900, 1010, 1030, 1190, 300 };
        put(120, 1); frame120(59.9, 100); g_inject_on = 0; g_mbuf_state = 0; g_detected_60fps = 1; g_ladder_native60 = 1; g_t_late_ok = 1; g_late60_done = g_late60_req = 0; strcpy(g_inert_reason, "INERT: SAFE 60FPS NATIVE");
        g_out_hz = g_cfg.target_hz = 120; g_osd_real_fps_x10 = own[c]; for (int i = 0; i < 40; i++) lock60_sync();
        ASSERT(g_late60_req == (c < 3) && !g_lock_late);
        g_cfg.force_fg = 1; g_late60_done = g_late60_req = 0; for (int i = 0; i < 40; i++) lock60_sync(); ASSERT(g_late60_req == (c < 5)); g_cfg.force_fg = 0;   /* Force FG: pairs for that one too */
        set(60); g_late60_done = g_late60_req = 0; for (int i = 0; i < 40; i++) lock60_sync(); ASSERT(g_late60_req == (c == 0));   /* 60: as it was */
    }
    printf("5b the late start: again after the game has gone quiet, the way back to 60, the output at 120 Hz\n");
    /* Force FG over a lock, and off again */
    put(45, 1); g_cfg.force_fg = 1; forcefg_sync(); lock60_sync(); ASSERT(g_ff.on && player_lock() == 45 && g_cfg.fps_lock == 30); frame120(59.9, 100); ASSERT(wants());
    g_cfg.force_fg = 0; forcefg_sync(); lock60_sync(); ASSERT(!g_ff.on && g_cfg.fps_lock == 45 && g_auto_route == 1 && wants() && !g_detected_60fps);
    set(60); ASSERT(!wants() && g_detected_60fps);
    put(60, 1); g_cfg.force_fg = 1; forcefg_sync(); lock60_sync(); frame120(59.9, 100); ASSERT(wants() && player_lock() == 60);
    set(40); ASSERT(wants() && player_lock() == 40); set(60); lock60_sync(); ASSERT(wants());            /* forced: the lock going back takes nothing */
    g_cfg.force_fg = 0; forcefg_sync(); ASSERT(!wants());
    /* switched on when the native 60 has been taken with the canvas set up (fg60's LEAVE): the pairs run, and nothing says "native 60" any more */
    put(60, 1); frame120(59.9, 100); g_fg60_left = 1; ASSERT(!wants() && g_inert_reason[0]);
    g_cfg.force_fg = 1; forcefg_sync(); lock60_sync(); ASSERT(wants() && !g_detected_60fps && !g_inert_reason[0] && !g_fg60_left && g_forcefg_seen);
    for (int i = 0; i < 9; i++) { frame120(30.0, 400 + i); lock60_sync(); } ASSERT(wants());
    g_cfg.force_fg = 0; forcefg_sync(); lock60_sync(); ASSERT(!wants() && g_detected_60fps && g_fg60_left == 1 && !strcmp(g_inert_reason, "60FPS NATIVE (FG OFF)"));
    put(60, 1); frame120(59.9, 100); strcpy(g_inert_reason, "INERT: SAFE CANVAS LOWMEM"); g_cfg.force_fg = 1; forcefg_sync(); lock60_sync(); ASSERT(!g_ff.on && g_detected_60fps && !strcmp(g_inert_reason, "INERT: SAFE CANVAS LOWMEM"));   /* a safety block wins */
    /* the governor's OFF under a lock below 60: a new choice in either row starts again, everything else does not */
    for (int c = 0; c < 4; c++) {
        put(45, 1); g_cfg.force_fg = c < 3; forcefg_sync(); frame120(59.9, 100); cv_gov_off_all = 1u; frame120(59.9, 130); lock60_sync(); cv_gov_off_all = 0u;
        ASSERT(g_ff.gov_end); set(45); ASSERT(g_ff.gov_end && !g_ff.on);                          /* the same again, as a reload of the file */
        fg_config_t e = menu_open();
        if (c < 2) { menu_row(&e, OPT_ROW_FORCE); lock60_sync(); ASSERT(!g_ff.gov_end); }
        if (c == 1) menu_row(&e, OPT_ROW_FORCE);
        if (c > 1) menu_row(&e, OPT_ROW_LOCK);
        lock60_sync(); ASSERT(!g_ff.gov_end && wants() && g_ff.on == (c == 1 || c == 2) && player_lock() == (c > 1 ? 50 : 45));
    }
    printf("6 Force FG: keeps the pairs whatever the lock does, the player's lock counts\n");
    /* FROM60: the lock stays at 60, there is no file, and the free way can run: no native 60 as long as it can. When it goes, what the game made alone decides */
    g_free60 = -1; put(60, 1); lock60_sync(); frame120(59.9, 100); lock60_sync(); ASSERT(!wants() && g_detected_60fps);          /* it cannot: as ever */
    for (int c = 0; c < 3; c++) {
        t_fill = 1; g_fg60_left = 1; lock60_sync(); ASSERT(wants() && !g_detected_60fps && !g_inert_reason[0] && !g_fg60_left);
        g_f60_rest.own10 = c == 1 ? 440u : 510u;
        if (c == 2) { fg_config_t e = menu_open(); e.framegen = 0; apply(e); lock60_sync(); ASSERT(!g_detected_60fps); e.framegen = 1; apply(e); lock60_sync(); ASSERT(wants() && g_auto_route == 1); }
        t_fill = 0; lock60_sync(); ASSERT(wants() == (c == 1) && g_detected_60fps == (c != 1) && g_fg60_left == (c != 1));
        if (c == 1) { g_detected_60fps = 1; snprintf(g_inert_reason, sizeof(g_inert_reason), "60FPS NATIVE (FG OFF)"); }
    }
    put(60, 1); g_f60_rest.own10 = 510u; t_fill = 1; lock60_sync(); ASSERT(wants()); t_fill = 0; lock60_sync(); ASSERT(!wants() && g_fg60_left);   /* a late start: nothing had been overridden */
    g_free60 = 1; g_f60_rest.own10 = 0; g_forcefg_seen = 0;
    printf("6 FROM60: no native 60 while the free way can run, one again when it goes and pairs are no good for the game\n");
    /* 120 Hz: a native 60 keeps its frames, nothing is taken for inert */
    put(45, 1); g_out_hz = g_cfg.target_hz = 120; frame120(59.9, 100); lock60_sync(); ASSERT(wants() && !g_detected_60fps);
    put(60, 1); g_out_hz = g_cfg.target_hz = 120; frame120(59.9, 100); lock60_sync(); ASSERT(wants() && g_detected_60fps && g_hfr_60_regime == 1);
    set(45); ASSERT(wants()); set(60); ASSERT(wants());
    printf("7 120 Hz: generation with every value\n");
    /* what the row says */
    static const int hz[3] = { 60, 100, 120 };
    for (int h = 0; h < 3; h++) for (int m = 2; m <= (h ? 4 : 2); m++) for (int lock = 20; lock <= 60; lock += 5) for (int fg = 0; fg < 2; fg++) {
        OptState s; fg_on(&s); s.framegen = fg; s.out_hz = hz[h]; s.eff_mult = m; s.fps_lock = lock; s.canvas_mode = 1;
        OptStat t = opt_lock(&s); int own = (int)fps_own_max((uint32_t)hz[h], fg ? (uint32_t)m : 1u, lock), says = atoi(t.why);
        ASSERT(own == (hz[h] / (fg ? m : 1) < lock ? hz[h] / (fg ? m : 1) : lock));
        /* 60 with generation off at 100 / 120 Hz: a faster game is held at 60 (lock_hold), so it is no longer "off" (review 4, 15) */
        ASSERT(own < lock ? t.st == OPT_LIMITED && says == own : says == 0 && t.st == (lock < 60 || (!fg && h) ? OPT_ACTIVE : OPT_OFF));
        char d[64]; if (own < lock) { snprintf(d, sizeof(d), "%d now: %d Hz with x%d", own, hz[h], m); ASSERT(!strcmp(d, t.why)); }
        if (opt_row_detail(d, sizeof(d), OPT_ROW_LOCK, t)) ASSERT(strlen(d) <= 38);
    }
    /* 120: what counts now, and what it can do to a game */
    static const struct { int out, target, fg, mult, asks30, full, st; const char *why; } t120[] = {
        { 120, 120, 0, 2, 0, 0, OPT_ACTIVE, "no limit. Too fast? Set 60" }, { 100, 100, 0, 2, 0, 0, OPT_ACTIVE, "no limit. Too fast? Set 60" },
        { 120, 120, 1, 2, 0, 0, OPT_LIMITED, "60 now: 120 Hz with x2" }, { 120, 120, 1, 3, 0, 0, OPT_LIMITED, "40 now: 120 Hz with x3" }, { 100, 100, 1, 2, 0, 0, OPT_LIMITED, "50 now: 100 Hz with x2" },
        { 120, 120, 1, 2, 0, 1, OPT_ACTIVE, "no limit. Too fast? Set 60" }, { 120, 120, 0, 2, 1, 0, OPT_LIMITED, "60 here: needs Unlock FPS" },
        { 60, 120, 0, 2, 0, 0, OPT_READY, "60 now, the output is 60 Hz" }, { 60, 120, 1, 2, 0, 0, OPT_LIMITED, "30 now: 60 Hz with x2" }, { 60, 60, 0, 2, 0, 0, OPT_OFF, "" }, { 60, 60, 1, 2, 0, 0, OPT_LIMITED, "30 now: 60 Hz with x2" } };
    for (int i = 0; i < 11; i++) {
        OptState s; fg_on(&s); s.framegen = t120[i].fg; s.out_hz = t120[i].out; s.target_hz = t120[i].target; s.eff_mult = t120[i].mult; s.fps_lock = 120; s.canvas_mode = 1; s.asks30 = t120[i].asks30; s.full = t120[i].full;
        const OptStat t = opt_lock(&s); char d[64]; ASSERT(t.st == t120[i].st && !strcmp(t.why, t120[i].why));
        ASSERT(!opt_row_detail(d, sizeof(d), OPT_ROW_LOCK, t) || strlen(d) <= 38);
    }
    OptState s; fg_on(&s); s.fps_lock = 45; s.lock_late = 1; ASSERT(atoi(opt_lock(&s).why) == 30 && opt_fg(&s).st == OPT_READY);
    /* the last start stopped under the lock: this one runs without it, and the row says so and what brings it back */
    fg_on(&s); s.fps_lock = 45; s.lock_off = 1; ASSERT(opt_lock(&s).st == OPT_INERT && strstr(opt_lock(&s).why, "RETRY")); s.fps_lock = 60; ASSERT(opt_lock(&s).st != OPT_INERT);
    /* frame 120 refused the game, then the output went to 120 Hz: what comes next (a tester, 2026-12-25) */
    for (int h = 0; h < 2; h++) for (int l = 0; l < 3; l++) {
        fg_on(&s); s.out_hz = h ? 120 : 60; s.hz_live = l; s.native60 = !h; s.fg_path = 0; strcpy(s.fg_why, "safe 60fps native"); const OptStat t = opt_fg(&s);
        ASSERT(!strcmp(t.why, !h ? "60 fps game: set 120 Hz" : l == 2 ? "starts in about 10 seconds" : l ? "restart the game to use it" : "60 fps game"));
        ASSERT(opt_wants_restart(t) == (h && l == 1) && t.st == (h && l ? OPT_READY : OPT_INERT));
    }
    fg_on(&s); s.native60 = s.memo_next = 1; s.fg_path = 0; strcpy(s.fg_why, "safe 60fps native"); ASSERT(opt_wants_restart(opt_fg(&s)));   /* classic is noted for the next start: the row says what the notice said */
    printf("8 texts: the number the game is held at, wherever it is not the one chosen\n");
    return 0;
}
"""
LAUNCH = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CHECK(c) do { if (!(c)) { printf("FAIL launcher line %d: %s\n", __LINE__, #c); return 1; } } while (0)
#define LOCK_FREE 9
typedef struct { int fps_lock; } DevCfg;
typedef struct { int target_hz; } Settings;
@FUNCS@
int main(void)
{
    static const struct { const char *t; int v; } f[] = { { "", 60 }, { "fps_lock=30\n", 60 }, { "fps_lock = 0\n", 60 }, { "fps_lock=20\n", 20 }, { "fps_lock=60\n", 60 },
        { "fps_lock=30\nlock_rule=1\n", 30 }, { "lock_rule = 1\nfps_lock = 45\n", 45 }, { "fps_lock=99\nlock_rule=1\n", 60 }, { "fps_lock=5\nlock_rule=1\n", 20 },
        { "fps_lock=120\nlock_rule=1\n", 120 }, { "fps_lock=121\nlock_rule=1\n", 60 } };
    for (int i = 0; i < 11; i++) CHECK(lock_from_ini(f[i].t) == f[i].v);
    CHECK(DEV_LOCKS == 10 && k_dev_locks[0] == 60 && k_dev_locks[LOCK_FREE] == 120 && lock_to_dev(120) == LOCK_FREE && !strcmp(fps_lock_name(LOCK_FREE), "120 FPS"));
    DevCfg d; memset(&d, 0, sizeof(d));
    int seen = 0, was = 0;
    for (int i = 0; i < DEV_LOCKS - 1; i++) {   /* an output of 60 Hz: the nine of before */
        const int hfr = 0; int v = k_dev_locks[d.fps_lock]; char want[16];
        seen |= 1 << (v / 5); CHECK(i == 0 ? v == 60 : v == was + 5 || (was == 60 && v == 20)); was = v;
        CHECK(lock_to_dev(v) == d.fps_lock && lock_to_dev(v - 3 < 20 ? 20 : v - 3) == (v == 20 ? 1 : d.fps_lock));
        sprintf(want, "%d FPS", v); CHECK(!strcmp(want, fps_lock_name(d.fps_lock)));
        @STEP@
    }
    CHECK(d.fps_lock == 0 && seen == 0x1FF0);
    for (int dir = 1; dir >= -1; dir -= 2) {   /* 100 / 120 Hz: 120 lies between 60 and 20, both ways round */
        const int up[10] = { 60, 120, 20, 25, 30, 35, 40, 45, 50, 55 };
        d.fps_lock = 0;
        for (int i = 0; i < 20; i++) { CHECK(k_dev_locks[d.fps_lock] == up[(dir * i + 20) % 10]); lock_step(&d.fps_lock, dir, 1); }
    }
    Settings s60 = { 60 }, s100 = { 100 };     /* chosen, and the output back at 60 Hz: shown as 60, and the row goes on from there */
    CHECK(lock_shown(LOCK_FREE, &s60) == 0 && lock_shown(LOCK_FREE, &s100) == LOCK_FREE && lock_shown(5, &s60) == 5);
    d.fps_lock = LOCK_FREE; lock_step(&d.fps_lock, 1, 0); CHECK(k_dev_locks[d.fps_lock] == 20); d.fps_lock = LOCK_FREE; lock_step(&d.fps_lock, -1, 0); CHECK(k_dev_locks[d.fps_lock] == 55);
    return 0;
}
"""


def want_fg() -> str:
    m = re.search(r"int want_fg = \(!g_fg_off.*?;", MAIN, re.S)
    return m[0]


def fmt(line_key: str) -> str:
    """the format string of the menu's save"""
    return re.search(r'fprintf\(f, ("%s = %%?\w\\n")' % line_key, F.function("cfg_save_game_ini"))[1]


def rules(main: str) -> str:
    old, F.MAIN_C = F.MAIN_C, main
    try:
        prog = F.program()
        sync = F.function("lock60_sync")
    finally:
        F.MAIN_C = old
    save = LAUNCHER[0]
    key = re.search(r"fps_lock=%d\\nlock_rule=1\\n", save)
    assert key, "the launcher writes the lock with its key"
    test = (TEST.replace("@WANT@", want_fg()).replace("@SAVED_LOCK@", fmt("fps_lock")).replace("@SAVED_RULE@", fmt("lock_rule"))
            .replace("@LAUNCHER_LOCK@", f'"{key[0]}"'))
    return prog[:prog.index("int main(void)\n{")].replace("static fg_config_t g_cfg;", "static fg_config_t g_cfg;" + STUBS, 1) + sync + test


def clang(name: str, text: str, inc: list) -> tuple[int, str]:
    out = ROOT / "build" / "tests" / "lock60"
    out.mkdir(parents=True, exist_ok=True)
    c, exe = out / f"{name}.c", out / f"{name}.exe"
    c.write_text(text, encoding="utf-8", newline="\n")
    r = subprocess.run([shutil.which("clang") or str(F.LLVM / "clang.exe"), "-O1", "-w", "-D_CRT_SECURE_NO_WARNINGS",
                        *(f"-I{i}" for i in inc), str(c), "-o", str(exe)], capture_output=True, text=True)
    if r.returncode:
        return 99, r.stderr[-3000:]
    r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout + r.stderr


def run_rules(name: str, text: str, headers: dict) -> tuple[int, str]:
    inc = [SRC, ROOT / "overlay"]
    if headers:
        d = ROOT / "build" / "tests" / "lock60" / f"inc_{name}"
        d.mkdir(parents=True, exist_ok=True)
        for h in ("pace_policy.h", "opt_status.h"):       # opt_status.h includes the copy beside it
            (d / h).write_text(headers.get(h) or (SRC / h).read_text(encoding="utf-8"), encoding="utf-8")
        inc = [d] + inc
    return clang(name, text, inc)


def launcher() -> None:
    m, a = LAUNCHER
    cut = lambda s, x, y: s[s.index(x):s.index(y, s.index(x))]          # noqa: E731
    f = "\n".join(cut(*x) for x in ((m, "static int ini_int(", "\nstatic void ini_str("), (m, "#define DEV_LOCKS 10", "// The lock a config file means"),
                                    (m, "static int lock_from_ini(", "// Finds key in t;"), (a, "static const char *fps_lock_name(", "// ---- header: logo plate"),
                                    (a, "static void lock_step(", "// Rows 11..17: the game's own.")))
    st = re.search(r"lock_step\(&g->dev\.fps_lock, dir, g->s\.target_hz >= 100\);", a)
    assert st, "the row of the launcher"
    rc, out = clang("launcher", LAUNCH.replace("@FUNCS@", f).replace("@STEP@", st[0].replace("g->dev.", "d.").replace("dir", "1").replace("g->s.target_hz >= 100", "hfr")), [])
    assert rc == 0, out
    assert "g->dev.fps_lock = lock_to_dev(lock_from_ini(s));" in m
    save = m[m.index("int lk = (g->opt.changed & OPTB_LOCK)"):][:300]
    assert ': lock_from_ini(cb ? (const char *)cb : "");' in save, "a value set in the game's menu is kept"
    print("9 launcher: the same values, default, files and key")


N, FIRST = 900, 300


def load(cpu: float, gpu: float, jc: float = 0, jg: float = 0) -> list:
    r = random.Random(5)
    return [(max(500.0, r.gauss(cpu, jc)), max(500.0, r.gauss(gpu, jg))) for _ in range(N)]


def gaps(r, last: int = N - 10) -> dict:
    """refreshes between one real frame of the game and the next: share of each length"""
    vb = {f: v for f, k, v, _ in r.shown if k == 0}
    c = collections.Counter(vb[f] - vb[f - 1] for f in range(FIRST, last) if f in vb and f - 1 in vb)
    return {k: v / sum(c.values()) for k, v in c.items()}


def pacing(exe: pathlib.Path, full: bool = True) -> list:
    bad = []
    def check(ok, what):                                                 # noqa: E306
        if not ok:
            bad.append(what)
    def go(hz, tr, **kw):                                                # noqa: E306
        r = rig.run(exe, hz, tr, nmid=4, c3=6650, **kw)
        return r, rig.metrics(r, FIRST, N - 10)["fps"]
    fast, mid = load(9000, 3000, 500, 500), load(22000, 9000, 600, 600)
    real = {60: 0.999, 100: 1.0, 120: 0.999}
    for hz in (60, 100, 120):
        for mult in (0, 2, 3) if hz > 60 else (0, 2):                    # 0: generation off
            for vout in (0, 1):
                free = 0.0                                               # what the game makes with the default: 60, or a little less
                for lock in range(60, 15, -5):
                    kw = dict(fps_lock=lock, vout=vout, **(dict(mult=mult) if mult else dict(fg=0)))
                    r, fps = go(hz, fast, **kw)
                    m = mult or 1                                        # x3 stays x3 in a 60 fps game too (it was x2 there: the player's choice counts)
                    top = min(lock, hz / m)
                    if lock == 60:
                        free = fps
                        check(free > top * 0.96, f"the default holds the game: {hz} Hz x{mult} vout {vout}: {free:.2f}")
                    if free < top * real[hz] + 1.0:
                        check(fps > free - 0.6, f"slower than with the default: {hz} Hz x{mult} vout {vout} lock {lock}: {fps:.2f}, {free:.2f}")
                        continue
                    what = f"{hz} Hz x{mult} vout {vout} lock {lock}: {fps:.2f} fps, {gaps(r)}"
                    check(abs(fps - top * real[hz]) < 0.25, "average, " + what)
                    n = hz / top
                    two = sum(v for k, v in gaps(r).items() if k in (int(n), int(n) + (n % 1 > 0.01)))
                    check(two > 0.95, "gaps, " + what)
                    if mult:
                        check(r.end["busy"] < 10, f"frames without a pair {r.end['busy']}, " + what)
    if not full:
        return bad
    for hz, mult, tr, own in ((60, 0, mid, 45.0), (120, 0, mid, 45.0), (120, 2, mid, 45.0), (120, 2, load(28500, 9000, 1500), 35.1), (120, 3, load(28500, 9000, 1500), 35.1)):
        kw = dict(mult=mult) if mult else dict(fg=0)
        for lock in (60, 55, 50):                                        # slower than the lock: as with none
            r, fps = go(hz, tr, fps_lock=lock, **kw)
            check(abs(fps - go(hz, tr, fps_lock=60, **kw)[1]) < 0.6 and abs(fps - own) < 0.8, f"a slower game is held: {hz} Hz x{mult} lock {lock}: {fps:.2f}")
    # an uneven game under a lock at 120 Hz: every pair as long as the other, whatever the place of the vblank
    for tr, least in ((load(10000, 10000, 1500, 1000), 0.98), (load(6000, 8000, 3000, 1000), 0.96), (load(10000, 16000, 2000, 2000), 0.90)):
        for phase in (0, 2000, 4000, 6000):
            r, fps = go(120, tr, fps_lock=30, mult=2, phase_us=phase)
            check(gaps(r).get(4, 0) > least, f"uneven game, phase {phase}: {gaps(r)}")
    # a slow frame now and then: the next ones make up for it
    r, fps = go(120, [(30000.0 if i % 4 == 0 else 16000.0, 5000.0) for i in range(N)], fps_lock=40, fg=0)
    check(abs(fps - 39.96) < 0.1, f"a frame of 30 ms in four: {fps:.2f}")
    # a load, or the console asleep: nothing of it stays. The next frames are as early on the screen as those before it
    for lock in (45, 30):
        tr = load(6000, 5000, 400, 400)
        tr[300] = (2000000.0, tr[300][1])
        r = rig.run(exe, 120, tr, mult=2, nmid=4, c3=6650, fps_lock=lock)
        lat = [rig.metrics(r, i, i + 60)["lat"] for i in (150, 220, *range(306, 640, 60))]
        check(max(lat) - min(lat) < 3.0, f"behind a freeze, lock {lock}: latency {lat}")
    # the hold for frames without a pair ends with the pairs
    r = rig.run(exe, 60, load(4000, 3000, 400, 400), mult=2, nmid=4, c3=6650, fps_lock=60)
    check(r.end["tight"] > 0 and r.end["busy"] < 10, f"a fast game at 60 Hz x2: {r.end}")
    r = rig.run(exe, 60, load(4000, 3000, 400, 400), mult=2, nmid=4, c3=6650, fps_lock=60, fg_until=300)
    check(r.end["tight"] == 0, f"generation off for {N - 300} frames: {r.end}")
    # a game with a limiter of its own beside the lock keeps its own pace: the lock gives way
    rnd = random.Random(5)
    r = rig.run(exe, 120, [(rnd.gauss(9000, 600), rnd.gauss(8000, 600)) for _ in range(1860)], mult=2, nmid=3, fps_lock=30, limit_us=33333.3)
    lat = [rig.metrics(r, i, i + 250)["lat"] for i in range(150, 1600, 250)]
    check(max(lat) - min(lat) < 2.0, f"own limiter 33.333 ms: latency {lat}")
    return bad


M = [   # broken copies: (name, file, what, instead)
    ("a lock does not keep fg", "main.c", "    return g_auto_route && !(g_cfg.fps_lock > 0 && g_cfg.fps_lock < 60);", "    return g_auto_route;"),
    ("nor in the running game", "main.c", "    if ((on || fg_forced()) && g_detected_60fps && g_inject_on == 8 &&", "    if (0 && g_inject_on == 8 &&"),
    ("forced, and still called a native 60", "main.c", "    if ((on || fg_forced()) && g_detected_60fps && g_inject_on == 8 &&", "    if (on && g_detected_60fps && g_inject_on == 8 &&"),
    ("off for the session whatever is chosen", "main.c", "    if (ask != g_ff.ask) {", "    if (0) {"),
    ("the off verdict ends by itself", "main.c", "    if (ask != g_ff.ask) {", "    if (1) {"),
    ("frame 120 decides", "main.c", "g_game_flip_rate <= 0 && !lock_keeps60(1u)) {", "g_game_flip_rate <= 0) {"),
    ("the native 60 is not taken again", "main.c", "    if (was && !on && !fg_forced() && (was < 2 ||", "    if (0 && (was < 2 ||"),
    ("FROM60: a game of 44 loses its pairs", "main.c", "g_cfg.framegen && g_f60_rest.own10 >= FR60_LINE_X10)", "g_cfg.framegen)"),
    ("FROM60: the player's own OFF is a verdict", "main.c", "(!g_fg_off && g_cfg.framegen && g_f60_rest.own10", "(g_f60_rest.own10"),
    ("FROM60: it stays a native 60", "main.c", "    if (on == 2) __atomic_fetch_or(&g_forcefg_seen, 4u, __ATOMIC_ACQ_REL);", ""),
    ("taken under force", "main.c", "    if (was && !on && !fg_forced() && (was < 2 || (!g_fg_off && g_cfg.framegen && g_f60_rest.own10 >= FR60_LINE_X10)) && native60_take())", "    if (was && !on && (g_forcefg_seen = g_forcefg_seen ? g_forcefg_seen : 1u, g_detected_60fps = 1))"),
    ("blocks do not count", "main.c", "    if ((player_lock() >= FPS_LOCK_MAX && (g_cfg.force_fg || !(g_free60 < 0 ? free60_run() : free60_want()))) || !forcefg_free()) return 0;", "    if (player_lock() >= FPS_LOCK_MAX && !free60_want()) return 0;"),
    ("the off verdict comes and goes", "main.c", "    if (!g_cfg.force_fg && (plk <= 0 || plk >= FPS_LOCK_MAX))", "    if (!g_cfg.force_fg)"),
    ("120 in a file is 60", "main.c", "raw_lock == 120 ? 120 : ", ""),
    ("120 at 60 Hz too", "main.c", "(__atomic_load_n(&g_out_hz, __ATOMIC_RELAXED) < 100 || (g_game_flip_rate >= 1 && !g_cfg.uncap_auto))) lock = FPS_LOCK_MAX;", "(g_game_flip_rate >= 1 && !g_cfg.uncap_auto)) lock = FPS_LOCK_MAX;"),
    ("a game of 30 at 120", "main.c", " || (g_game_flip_rate >= 1 && !g_cfg.uncap_auto))) lock = FPS_LOCK_MAX;", ")) lock = FPS_LOCK_MAX;"),
    ("no late start above 75", "main.c", "own <= most ? fast + 1 : 0;", "own <= 750u ? fast + 1 : 0;"),
    ("a late start for a game that needs none", "main.c", "own <= most ? fast + 1 : 0;", "own <= (most > 750u ? 9999u : most) ? fast + 1 : 0;"),
    ("the row offers 120 at 60 Hz", "pace_policy.h", "return hfr ? FPS_LOCK_FREE : v;", "return FPS_LOCK_FREE;"),
    ("no word about the speed", "opt_status.h", "    if (lock > FPS_LOCK_MAX) return opt_stat(OPT_ACTIVE, \"no limit. Too fast? Set 60\");\n", ""),
    ("an old 30 is a choice", "main.c", "(raw_lock == 30 && !lock_rule)", "0"),
    ("a new 30 is not", "main.c", "(raw_lock == 30 && !lock_rule)", "raw_lock == 30"),
    ("the refusal is a safety block", "main.c", "int late = can && player_lock() < FPS_LOCK_MAX &&", "int late = can && on &&"),
    ("held for ever", "main.c", "g_lock_late < LOCK_LATE_WINS ? g_lock_late + 1 : busy && quiet ? 1 : LOCK_LATE_WINS", "1"),
    ("never again", "main.c", ": busy && quiet ? 1 : LOCK_LATE_WINS", ": LOCK_LATE_WINS"),
    ("again and again", "main.c", ": busy && quiet ? 1 :", ": quiet ? 1 :"),
    ("no way back", "main.c", "else if (started && g_inject_on == 8", "else if (0 && g_inject_on == 8"),
    ("120 Hz not yet confirmed", "main.c", ">= 100 && !__atomic_load_n(&g_hz_confirm_until, __ATOMIC_ACQUIRE);\n    fast", ">= 100;\n    fast"),
    ("in the middle of a load", "main.c", "fast = hz && quiet &&", "fast = hz &&"),
    ("the ends go round", "pace_policy.h", "    return v < FPS_LOCK_MIN ? FPS_LOCK_MIN : v > FPS_LOCK_MAX", "    return v < FPS_LOCK_MIN ? FPS_LOCK_MAX : v > FPS_LOCK_MAX"),
    ("the row keeps quiet", "opt_status.h", "    if (!s->free60 && opt_fg_running(s) && (int)fps_own_max(", "    if (0 && (int)fps_own_max("),
]
P = [   # of the pacing
    ("a refresh is 1/60 s", "pace_policy.h", "    return freq * (uint64_t)out_hz * (uint64_t)period_q8 / (256000000ull * lock);", "    return freq / lock;"),
    ("every frame starts a new grid", "pace_policy.h", "    if (!due || now > due + period / 2u || due > now + 2u * period)", "    if (!due || now > due || due > now + 2u * period)"),
    ("the lock counts only without pairs", "main.c", "fits = lock * n >= ohz;", "fits = lock * n >= ohz || paired;"),
    ("for one second only", "main.c", "    if (fits && held > q8 >> 9) g_lk.tight = 60u;\n", ""),
    ("for ever", "main.c", "    else if (n == 1u && g_lk.tight) g_lk.tight--;   // no pairs are asked for: over after 60 frames\n", ""),
    ("a freeze is learnt", "main.c", "    if (own > g_lk.next - at) return;", ""),
    ("frames without a pair", "main.c", "    if (g_lk.want && !paired) g_lk.tight = 60u;\n", "    if (0) g_lk.tight = 60u;\n"),
    ("no place on the grid", "main.c", "        if (ready) move +=", "        if (0) move +="),
    ("an uneven game shows it", "main.c", "    if (own < e && at + e + e / 8u < g_lk.next) cc_wait_until(at + e);\n", ""),
    ("nothing gives way", "pace_policy.h", "    if (due > now && due - now < period / 16u) {", "    if (0) {"),
]


def places() -> list:
    """every way out of the three flip hooks goes through lock_hold"""
    bad = []
    for h in ("sceGnmSubmitAndFlipCommandBuffers_hook", "sceGnmSubmitAndFlipCommandBuffersForWorkload_hook"):
        i = MAIN.index(f" {h}(", MAIN.index("static int32_t flip_inner_ex("))
        if "    lock_hold((int32_t)handle, g_flips);\n    return rc;\n}" not in MAIN[i:MAIN.index("\n}\n", i) + 3]:
            bad.append(h)
    vo = MAIN[MAIN.index("on_sub_hibernation_gate(vf + g_flips)"):]
    vo = vo[:vo.index("\n}\n")]
    for m in re.finditer(r"\n *return vr\w*;", vo):
        if "lock_hold(handle, vf);" not in vo[max(0, m.start() - 160):m.start()]:
            bad.append("VideoOut: " + vo[m.start() - 60:m.end()])
    return bad


def broken_text(m) -> tuple:
    name, file, a, b = m
    src = MAIN if file == "main.c" else (SRC / file).read_text(encoding="utf-8")
    assert src.count(a) == 1, (name, src.count(a))
    bad = src.replace(a, b)
    return name, rules(bad if file == "main.c" else MAIN), {} if file == "main.c" else {file: bad}


def broken_rules(m) -> str:
    name, text, headers = m
    rc, out = run_rules("m_" + re.sub(r"\W", "_", name), text, headers)
    return "" if rc == 1 else f"the broken copy \"{name}\" gives {rc}\n{out[-500:]}"


def broken_pacing(m) -> str:
    name, file, a, b = m
    with tempfile.TemporaryDirectory(prefix="lock60_") as td:
        dst = pathlib.Path(td) / "classic" / "source"
        shutil.copytree(SRC, dst)
        s = (dst / file).read_bytes().decode("utf-8").replace("\r\n", "\n")
        assert s.count(a) == 1, (name, s.count(a))
        (dst / file).write_bytes(s.replace(a, b).encode("utf-8"))
        return "" if pacing(rig.build(pathlib.Path(td))) else f"the broken copy \"{name}\" passes"


def reload(name: str, main_c: str) -> list:
    """the config file is read again in every start that frame 120 has seen, with generation or without; before that it is not"""
    a = main_c.index("        if (cfg_due && g_inject_on == 8 && !g_bench_enabled) {\n")
    body = main_c[a:main_c.index("        if (g_dump_frame && ", a)]
    rc, out = clang(name, r"""
#include <stdio.h>
#include <stdint.h>
static int g_inject_on, g_bench_enabled, saves, reads;
static uint32_t g_last_disk_hash;
static void save_adapt_ini(void) { saves++; }
static void steady_io(void) {}
static void cfg_reload_from_disk(int force) { reads += force ? 100 : 1; }
int main(void)
{
    int bad = 0;
    for (int i = 0; i < 24; i++) {
        const int cfg_due = i & 1, mode = i / 8 == 0 ? 0 : i / 8 == 1 ? 8 : 3;
        g_last_disk_hash = i & 2 ? 0x8123u : 0; g_bench_enabled = i >> 2 & 1; g_inject_on = mode; saves = reads = 0;
""" + body + r"""
        const int on = cfg_due && !g_bench_enabled;
        if (saves != (on && mode == 8) || reads != (on && (mode == 8 || g_last_disk_hash))) bad = printf("reload: mode %d, due %d, read before %d, bench %d: %d reads, %d saves\\n", mode, cfg_due, !!g_last_disk_hash, g_bench_enabled, reads, saves);
    }
    return bad != 0;
}
""", [])
    return [] if rc == 0 else [out or f"reload: exit {rc}"]


def main() -> None:
    rc, out = run_rules("rules", rules(MAIN), {})
    print(out, end="")
    fails = [] if rc == 0 else [f"rules: exit {rc}"]
    launcher()
    fails += places() + reload("reload", MAIN)
    for i, (a, b) in enumerate((("g_inject_on != 8 && g_last_disk_hash &&", "0 &&"), ("g_inject_on != 8 && g_last_disk_hash &&", "g_inject_on != 8 &&"), ("g_inject_on != 8 && g_last_disk_hash &&", "g_last_disk_hash &&"))):
        assert MAIN.count(a) == 1, a
        if not reload(f"reload{i}", MAIN.replace(a, b)):
            fails.append(f"the broken copy {b!r} passes")
    exe = rig.build(ROOT)
    fails += pacing(exe)
    if not fails:
        print("10 pacing: the average is right with every value at 60, 100 and 120 Hz, without generation, x2 and x3, on both flip paths")
        with concurrent.futures.ThreadPoolExecutor(3) as ex:
            fails = [r for r in [*ex.map(broken_rules, [broken_text(m) for m in M]), *ex.map(broken_pacing, P)] if r]
        print(f"{len(M) + len(P)} broken copies")
    for f in fails[:20]:
        print("FAIL:", f)
    print("test_lock60:", "FAIL" if fails else "PASS")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
