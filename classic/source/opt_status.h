// Effective state of the player-facing options (pure, no console API).
// Compiled into main.c and, unchanged, into the host tests (tools/tests/test_menu_status.py).
//
// Two questions, two rules:
//  * which rows the in-game menu shows: a row whose setting cannot act under the other settings is hidden
//    (opt_row_visible). Below 30 FPS needs FG on, a mode other than Fast and no fps_lock = 20; Mode, Game vectors and
//    HUD protection need FG on; Low latency needs FG on and no fps_lock = 20; Force FG needs FG on. The app applies the
//    same rule.
//  * what a shown option does right now: off, active (acting now), ready (applies, waits for the game), inert (on
//    but cannot act in this game or state) or limited (acts, without part of what it does), with a short reason
//    (opt_*). The menu draws the state next to the value and the reason of the selected row in the header; probe.log
//    gets one "options effective:" line per change.
//  * the 2nd generated-frame buffer: on the CUSA18723 family it exists only when the game started in a mode that shows
//    2 generated frames per pair, Fast or below30 = 1 (main.c s14_decide: shave14 gives it). So a start with neither
//    limits Fast chosen later to 1 generated frame per pair and leaves below30 turned on later inert, both until the
//    next start; and below30 turned off and saved outside Fast drops the buffer at the next start. Each of these is
//    said in the menu and in the log.
// The status never feeds back into a decision: main.c only copies the values its decisions already computed.
#pragma once
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "pace_policy.h"

// Names (since 2.38-beta5): the player reads "FG mode: Quality / Performance", "Upscaling" and "Upscale filter". Up to 2.38-beta3 these were
// "FG version: L3 / 2.37", "Render scale" and "Upscaler", and the log, the report and the comments of this code keep the old words: the reasons
// of the states (OptStat.why) go to the log as they are, and opt_new_words turns them round for the screen.
enum { OPT_ROW_FG, OPT_ROW_FG_VER, OPT_ROW_HZ, OPT_ROW_MULT, OPT_ROW_MODE, OPT_ROW_SHARP, OPT_ROW_AA, OPT_ROW_COUNTER,
       OPT_ROW_GV, OPT_ROW_HUD, OPT_ROW_LOCK, OPT_ROW_FORCE, OPT_ROW_B30, OPT_ROW_SHQ, OPT_ROW_OPACITY, OPT_ROW_N };
// "Render scale": not one of the fixed rows, it is there only for a title that can do it (opt_menu_add_render)
#define OPT_ROW_RENDER OPT_ROW_N
#define OPT_RENDER_LABEL "Upscaling"
// "Unlock FPS": the same, on a base console only (opt_menu_add_uncap)
#define OPT_ROW_UNCAP (OPT_ROW_RENDER + 1)
#define OPT_UNCAP_LABEL "Unlock FPS"
// "Upscaler": in every game (opt_menu_add_upscaler)
#define OPT_ROW_UPSCALER (OPT_ROW_UNCAP + 1)
#define OPT_UPSCALER_LABEL "Upscale filter"

static inline int opt_row_visible(int row, int framegen, int preset, int fps_lock)
{
    (void)preset;
    (void)fps_lock;
    switch (row) {
    case OPT_ROW_MODE: case OPT_ROW_SHARP: case OPT_ROW_AA:
    case OPT_ROW_B30: case OPT_ROW_SHQ: return 0;
    case OPT_ROW_FG_VER: case OPT_ROW_MULT:
    case OPT_ROW_GV: case OPT_ROW_HUD: case OPT_ROW_FORCE: return framegen != 0;
    default: return row >= 0 && row < OPT_ROW_N;
    }
}
// Visible rows in menu order into ids[OPT_ROW_N]; returns how many.
static inline int opt_menu_rows(int framegen, int preset, int fps_lock, int *ids)
{
    int n = 0;
    for (int r = 0; r < OPT_ROW_N; r++) if (opt_row_visible(r, framegen, preset, fps_lock)) ids[n++] = r;
    return n;
}
// Both Canvas and Classic show the exact same active rows (dead SLIM options hidden everywhere).
static inline int opt_menu_rows_cv(int framegen, int preset, int fps_lock, int canvas, int *ids)
{
    (void)canvas;
    return opt_menu_rows(framegen, preset, fps_lock, ids);
}
// The state of "Render scale" (main.c rm_row, render_mode.h). 0 = the row is not shown.
enum { OPT_ML_NONE, OPT_ML_WAIT, OPT_ML_NOMEM, OPT_ML_RESTART, OPT_ML_GAME };   // OptState.ml: mids_live.h, buffers for x3 / x4
enum { OPT_RM_HIDDEN,   // a PS4 Pro, or tried without a result and switched off
       OPT_RM_OPEN,     // not tried yet
       OPT_RM_TRY,      // this start tries a place in the game that nobody has proven yet
       OPT_RM_ON,       // the game renders at the size of this start
       OPT_RM_NOMEM,    // ... but there was no memory for the upscaler
       OPT_RM_NEXT,     // this start's place had no effect, there is another one
       OPT_RM_NOSIZE,   // not at this size
       OPT_RM_NONE,     // everything tried
       OPT_RM_CRASHED,  // not everything, but the game crashed twice while sizes were tried
       OPT_RM_WAIT, OPT_RM_LIVE,   // Unreal Engine 4: its variable not found yet / held
       OPT_RM_FILE,     // the test file LOG_DIR/render_scale decides
       OPT_RM_STEP, OPT_RM_NOHALF,     // Ultra Performance: this start ran at 1280x720 and the next one can go to half / half is not possible
       OPT_RM_SOON,     // chosen in the running game, which takes it without a new start in a moment
       OPT_RM_UNSEEN,   // the game's code has the size, but no scene of that size has been seen: this start goes on looking
       OPT_RM_BACK,     // the game puts its own render rate back each time, so nothing is written any more: until another choice
       OPT_RM_LOOK,     // picked in the menu, and nobody has looked yet whether the running game takes it
       OPT_RM_PICK };   // picked in the menu, not in force yet: the running game gets it when the row rests, or cross
// post_only (main.c): Sharpness and Anti-aliasing act on the game's own frame, so they are back, in front of the last row.
static inline int opt_menu_add_post(int *ids, int n, int on)
{
    if (!on || n < 1 || n + 2 > OPT_ROW_N) return n;
    ids[n + 1] = ids[n - 1];
    ids[n - 1] = OPT_ROW_SHARP;
    ids[n] = OPT_ROW_AA;
    return n + 2;
}
// "Render scale" goes in front of the last row (Opacity).
static inline int opt_menu_add_render(int *ids, int n, int rm)
{
    if (rm == OPT_RM_HIDDEN || n < 1 || n >= OPT_ROW_N) return n;
    ids[n] = ids[n - 1];
    ids[n - 1] = OPT_ROW_RENDER;
    return n + 1;
}
// The state of "Unlock FPS" (main.c ua_row, uncap_auto.h). 0 = the row is not shown.
enum { OPT_UC_HIDDEN,   // a PS4 Pro, or known to be of no use and switched off
       OPT_UC_OPEN,     // not looked at yet
       OPT_UC_REF,      // this start measures what the game does by itself
       OPT_UC_HELD,     // ... and cannot: the pairs hold the game at 30 (60 Hz output, x4)
       OPT_UC_LOCK,     // ... and cannot: the player's FPS lock does
       OPT_UC_TRY,      // this start tries a place in the game that nobody has proven yet
       OPT_UC_NEXT,     // the next start tries (another) one
       OPT_UC_HZ,       // ... and cannot: the output at 60 Hz with a flip rate of the game's own does, generation is off
       OPT_UC_FULL,     // ... and the game is at 30 now because the GPU is full
       OPT_UC_ON,       // the limit is off
       OPT_UC_ON_FULL,  // ... and the game is at 30 all the same: the GPU is full
       OPT_UC_FREE,     // the game runs above 30 by itself and was never held there so far
       OPT_UC_NONE,     // everything tried, or nothing to try
       OPT_UC_WAIT,     // this start tries a render size
       OPT_UC_FILE,     // a test file (LOG_DIR/uncap, neomap) decides
       OPT_UC_SEEK,     // as OPT_UC_REF, and the engine's variables are not found yet (uncap.h looks for them for 120 s)
       OPT_UC_STAY };   // the flip rate the game asked VideoOut for is lifted, and it stays at 30 all the same
// "Unlock FPS" goes in front of the last row (Opacity) too, behind "Render scale".
static inline int opt_menu_add_uncap(int *ids, int n, int uc)
{
    if (uc == OPT_UC_HIDDEN || n < 1 || n >= OPT_ROW_N) return n;
    ids[n] = ids[n - 1];
    ids[n - 1] = OPT_ROW_UNCAP;
    return n + 1;
}
// The state of "Upscaler" (upscale.h ups_row). The row is there in every game: where it cannot act it says why.
enum { OPT_US_SCALE,    // "Render scale" is off: the game draws every pixel
       OPT_US_ON,       // it can act on this picture
       OPT_US_CHECK,    // the game enlarges its picture itself: not looked at yet
       OPT_US_REST,     // ... and what it shows now is not enlarged (a menu)
       OPT_US_LATER,    // the display enlarges the game's own picture: "Sharp" does not act there (UPS_PRE_ROW 0)
       OPT_US_SIZE,     // ... and this is not 1280x720
       OPT_US_NONE,     // not possible in this game
       OPT_US_RESTART,  // "Render scale" was chosen after the start
       OPT_US_WAIT,     // ... and is on trial, or takes hold in a moment
       OPT_US_NOSCALE,  // ... and does not work in this game
       OPT_US_NOMEM,    // no memory for buffers of ours
       OPT_US_PRO,      // a PS4 Pro that puts out more than 1080p
       OPT_US_FILE };   // a test file (LOG_DIR/upscale, unscale) decides
// "Upscaler" goes in front of the last row (Opacity) too, behind the two above.
static inline int opt_menu_add_upscaler(int *ids, int n, int us)
{
    (void)us;
    if (n < 1 || n >= OPT_ROW_N) return n;
    ids[n] = ids[n - 1];
    ids[n - 1] = OPT_ROW_UPSCALER;
    return n + 1;
}
// Position of row in ids (the menu index), -1 when hidden.
static inline int opt_menu_index_of(const int *ids, int n, int row)
{
    for (int i = 0; i < n; i++) if (ids[i] == row) return i;
    return -1;
}

enum { OPT_OFF, OPT_ACTIVE, OPT_READY, OPT_INERT, OPT_LIMITED };
// buf2_boot: how the 2nd generated-frame buffer was decided at game start
enum { OPT_BUF2_NA,            // not tied to below30 for this title (mode-8 allocation)
       OPT_BUF2_ON,            // shave14 gave it (the game started in Fast or with below30 = 1)
       OPT_BUF2_OFF_B30,       // none: the game started with neither (restart in Fast or with below30 = 1 to get it)
       OPT_BUF2_OFF_OTHER };   // none: shave14 refused for another reason
typedef struct { int st; const char *why; } OptStat;   // why: short lowercase reason, "" when none

typedef struct {
    // settings (g_cfg)
    int framegen, preset, sharpness, upscale, hud_protect, game_vectors, fps_lock, below30, shallow_queue, post_mid,
        present_copy, force_fg, fg_ver, target_hz, fg_mult;   // fg_mult: 2..4, FG_MULT_AUTO
    // state the plugin's own decisions already computed (main.c copies them, never the other way round)
    int started;         // frame generation reached its first injected frame (flip 120)
    int stopped;         // the canvas makes no frame any more in this session: 1 = a fault, 2 = the title was given its memory back
    int crisis_native;   // a memory-valve crisis released the mid reserve this session (g_work == NULL): FG cannot
                         // run again until the next start, whatever the config says
    int fg_path;         // last real frame: 0 not generated, 1 SubmitAndFlip path, 2 VideoOutSubmitFlip path
    char fg_why[32];     // g_inert_reason, normalized (opt_norm_reason), "" when none
    int detected_60fps, mode8, nmid, ml, mem_tight_b30, mem_tight, pace_timer, b30_on, shq_on, rcas_shader, mid_only,
        real_aa, gv_active, hud_rect, pcopy_on, mid_lru, buf2_boot,
        fast_pace,       // LOG_DIR/fastpace_<TITLE> read at start (FG Fast 3rd-slot cut and phases)
        canvas_mode,     // canvas engine active: 2.36-only rows (mode/sharp/aa/b30/shq) are inert
        native60,        // a native 60 fps game that gets no generated frames (main.c native60_blocks_fg)
        fg_next,         // the game was started with frame generation off: it comes with the next start (main.c fg_next_start). 2 = the
                         // crash guard had switched it off, and lifts that when this start has run for a while, 3 = it does not any more (early-<TITLE>.strike)
        mem_next,        // refused for want of memory, and the next start can do better (main.c mem_next)
        memo_next,       // taken for a game of 60, slow all the same, and classic is noted for the next start (busy_memo.h, fast menu)
        fg_retry,        // two starts did not arrive with it, so it is no longer tried: the restart of the menu tries once more
        forced60,        // force_fg or a lock below 60 overrode a native-60 decision this boot (main.c g_forcefg_seen)
        hz_live,         // 1: this start began below 100 Hz, so frame 120 refused a 60 fps game that the output rate of now allows. 2: and its generated
                         // frames start by themselves in a moment (main.c lock60_sync; not on a PS4 Pro)
        lock_late,       // the lock holds a native 60 game at 30 until frame generation starts late (main.c lock60_sync)
        active_ver,      // 1 = L3 neural canvas, 2 = 2.37 motion-compensated tier / classic
        out_hz,          // live HDMI output rate: 60, 100 or 120 (0 -> 60 in host tests)
        eff_mult,        // effective generated multiplier: 2, 3 or 4
        hz_pending,      // menu edit differs from live HDMI rate (applies when the row rests, or X)
        hz_err,          // 1: the display refused the 100/120 Hz mode, 2: this start did not ask it (another display, or the last time failed)
        hz_confirm_s,    // seconds left in 15s HDMI confirmation window (0 = confirmed / 60 Hz)
        gv_closed,       // search_mark.h: no search in this version
        cv_gv_state,     // Canvas GV state: 0 none/not found, 1 searching, 2 verifying, 3 locked, 4 camera vectors
        c236_oom,        // 1: 2.36 tier FlexibleMemory alloc failed (menu shows 2.37 unavailable -> l3)
        c236_st,         // g_cv_c236: 1 / 3 the 2.37 tier may run and has no memory yet
        gov_tier,        // cv_gov_tier: 0 the canvas runs its full tier, more = a cheaper one
        neo,             // a PS4 Pro
        slotplan,        // the slot planner's flag file: 0 absent, else the largest multiplier it allows
        free60,          // 60 Hz: 1 the game may keep its own rate (free60.h), 2 and that is 60 now; f60_text says what is shown
        rest,            // Force FG at 60 Hz (free60.h f60_rest): 1 the game makes 60 by itself and gets no generated frames, 2 it is looked at, 3 it makes 45 and more, and that is better than with them (from60.h)
        full,            // FPS lock 120 (full_rate.h): 1 the game makes the display's rate by itself and gets no generated frames, 2 it is looked at
        asks30,          // the game asked VideoOut for 30 and "Unlock FPS" is off: 120 is 60 there (main.c player_lock)
        gov_off,         // the budget governor has switched generation off: 1 a pair costs more than it shows here, else 1 + CV_GOV_WHY_: 2 the game's own frames were under 25 with FG, 3 all pairs were copies, 4 the game alone shows more
        vo_late,         // vout_letgo.h: the game flips by VideoOut and generated frames were never ready for it: 1 none for a while, then another try, 2 none in this start any more (each held the game for half a second)
        mult_cap,        // the governor lets x3 / x4 run as x2 (cv_gov_nm_cap)
        auto_want, room, // auto_mult.h: what Auto asks for, 2..4; the smaller multiplier the game has room for, 0 none
        render_mode,     // "Render scale" as set: 0 off, 1..4
        post,            // main.c post_only acts in this start: the Sharpness and AA rows are there
        rm, rm_boot,     // OPT_RM_*; the mode this start was made with
        uncap_auto,      // "Unlock FPS" as set
        uc, uc_boot,     // OPT_UC_*; what this start was made with
        upscaler, us,    // "Upscaler" as set: 1 Sharp, 0 Soft; OPT_US_*
        lock_off,        // the last start stopped under the lock, so this one runs without it (submit_hold.h, 2)
        small,           // the generated frame is 1280x720, there was no memory for a full one (g_cv_720)
        ask;             // menu_restart.h: 0 no restart from the menu, 1 there is one, 2 its question is on the bottom line
    char rm_text[40];    // Render scale in a game that is not 1920x1080 (PS4 Pro): what the row says with the real sizes, "" = the words below
    char f60_text[40];   // Multiplier: the real and the generated frames that are shown now, "" = pairs of 30 + 30
} OptState;
#define FG_MULT_AUTO 5   // as main.c: auto_mult.h chooses (with the flag file: the slot planner, per frame)

// g_inert_reason ("INERT: RES 1280x720", "60FPS NATIVE (FG OFF)") -> "res 1280x720", "60fps native (fg off)".
static inline void opt_norm_reason(char *out, size_t cap, const char *in)
{
    if (!cap) return;
    if (!in) in = "";
    const char *p = in;
    if (p[0] == 'I' && p[1] == 'N' && p[2] == 'E' && p[3] == 'R' && p[4] == 'T' && p[5] == ':') { p += 6; while (*p == ' ') p++; }
    size_t i = 0;
    for (; *p && i + 1 < cap; p++) out[i++] = (char)(*p >= 'A' && *p <= 'Z' ? *p + 32 : *p);
    out[i] = 0;
}

static inline OptStat opt_stat(int st, const char *why) { OptStat s; s.st = st; s.why = why ? why : ""; return s; }

// OptState.stopped in words, one text for each case ("crisis": opt_fg_plain); the menu and the session summary say the same.
static inline const char *opt_stopped(int stopped) { return stopped == 2 ? "crisis" : stopped ? "stopped, restart the game" : ""; }

// Frame generation itself.
static inline OptStat opt_fg(const OptState *s)
{
    int hfr_ok = s->out_hz >= 100;
    if (!s->framegen) return opt_stat(OPT_OFF, (s->detected_60fps && !hfr_ok) ? "60 fps game" : "");
    if (strstr(s->fg_why, "flip count")) return opt_stat(OPT_INERT, s->fg_why);   // flip_args.h: no restart and no other setting brings it
    if (s->fg_next && s->detected_60fps && !hfr_ok && s->target_hz < 100 && s->fps_lock >= FPS_LOCK_MAX) return opt_stat(OPT_INERT, "60 fps game, set 120 Hz first");
    if (s->fg_next == 3) return opt_stat(OPT_INERT, "crashed again: RETRY in the app");
    if (s->fg_next) return opt_stat(OPT_READY, s->fg_next == 2 ? "crashed before, play on a minute" : "restart the game to use it");
    if (s->fg_retry) return opt_stat(OPT_LIMITED, "failed twice, restart to try again");
    if (s->lock_late) return opt_stat(OPT_READY, "starts in about 10 seconds");
    if (s->full) return opt_stat(OPT_READY, s->full == 2 ? "looking at the game's own rate" : s->out_hz >= 120 ? "not needed, the game makes 120" : "not needed, the game makes 100");
    if (s->memo_next) return opt_stat(OPT_READY, "restart the game to use it");
    if (strstr(s->fg_why, "60fps native")) {   // refused at frame 120, or taken later
        if (hfr_ok && s->hz_live) return opt_stat(OPT_READY, s->hz_live == 2 ? "starts in about 10 seconds" : "restart the game to use it");
        return opt_stat(OPT_INERT, hfr_ok ? "60 fps game" : "60 fps game: set 120 Hz");
    }
    if (s->fg_why[0]) return opt_stat(OPT_INERT, s->fg_why);
    if (s->stopped) return opt_stat(OPT_INERT, opt_stopped(s->stopped));
    if (s->crisis_native) return opt_stat(OPT_OFF, "native: memory crisis");
    if (s->native60) return opt_stat(OPT_INERT, "60 fps game: set 120 Hz");
    if (!s->started) return opt_stat(OPT_READY, "starting");
    if (s->gov_off) return opt_stat(OPT_READY, s->free60 == 2 ? "not needed, the game makes 60" : s->gov_off == 2 ? "paused, own fps under 25" :
                                               s->gov_off == 3 ? "paused, no GPU time for a picture" : s->gov_off == 4 ? "paused, the game alone shows more" : "paused, the GPU is full here");
    if (s->rest) return opt_stat(OPT_READY, s->rest == 2 ? "looking at the game's rate" : s->rest == 3 ? "paused, the game does better alone" : "not needed, the game makes 60");
    if (s->vo_late) return s->vo_late == 2 ? opt_stat(OPT_INERT, "off till restart: the game stalled") : opt_stat(OPT_READY, "paused, frames come too late here");
    if (!s->fg_path) return opt_stat(OPT_READY, "waiting for buffers");
    if (s->detected_60fps && hfr_ok && s->fps_lock >= FPS_LOCK_MAX) return opt_stat(OPT_ACTIVE, s->out_hz >= 120 ? "60 -> 120 fps" : "50 -> 100 fps");
    return opt_stat(OPT_ACTIVE, !s->forced60 || s->free60 ? s->small ? "720p frames, low memory" : "" : s->force_fg ? "forced on 60 fps game" : "60 fps game held for pairs");
}
// The same on the screen: after a refusal for memory that the next start can do without, the row says so and the menu offers that start. The log keeps the
// plugin's own word.
static inline OptStat opt_fg_row(const OptState *s)
{
    OptStat f = opt_fg(s);
    if (s->mem_next && f.st == OPT_INERT && f.why == s->fg_why) f.why = "low memory, restart the game";
    return f;
}
static inline int opt_fg_running(const OptState *s) { return opt_fg(s).st == OPT_ACTIVE; }
static inline const char *opt_fg_word(const OptState *s, OptStat fg) { return fg.st != OPT_READY ? "fg inert" : s->gov_off || s->rest || s->full || s->vo_late ? "fg paused" : "fg starting"; }   // for the rows that need it

// Mode: Fast shows the number of generated frames per pair it can show (2 needs the 2nd buffer); Sharp is active while FG runs.
static inline OptStat opt_mode(const OptState *s)
{
    if (s->canvas_mode) return opt_stat(OPT_INERT, "canvas mode");
    if (!opt_fg_running(s)) return opt_stat(OPT_OFF, "");
    if (s->preset == 2) return opt_stat(OPT_ACTIVE, "sharp");
    if (s->preset != 1) return opt_stat(OPT_OFF, "");
    if (s->nmid >= 2) return opt_stat(OPT_ACTIVE, "up to 2 generated");
    // A start in Fast gets the buffer (shave14): limited by the start only when it was in neither Fast nor below30.
    return opt_stat(OPT_LIMITED, s->buf2_boot == OPT_BUF2_OFF_B30 ? "1 gen/pair: save, restart" : "1 gen/pair: no 2nd buffer");
}

// Below 30 FPS: the regime of 3-slot pairs. Ready/active exactly where b30_available() lets it run.
static inline OptStat opt_b30(const OptState *s)
{
    if (s->canvas_mode) return opt_stat(OPT_INERT, "canvas mode");
    // Saving below30 = 0 drops the buffer at the next start only outside Fast (Fast asks for it by itself).
    if (!s->below30) return opt_stat(OPT_OFF, s->buf2_boot == OPT_BUF2_ON && s->preset != 1 ? "save drops 2nd buffer" : "");
    if (!s->framegen) return opt_stat(OPT_INERT, "fg off");
    if (s->preset == 1) return opt_stat(OPT_INERT, "fast mode");
    if (s->fps_lock == 20) return opt_stat(OPT_INERT, "fps lock 20");
    if (!s->mode8) return opt_stat(OPT_INERT, "fg mode not 8");
    if (s->nmid < 2) return opt_stat(OPT_INERT, s->buf2_boot == OPT_BUF2_OFF_B30 ? "no 2nd buf, restart" : "no 2nd buffer");
    if (s->mem_tight_b30) return opt_stat(OPT_INERT, "memory tight");
    OptStat f = opt_fg(s);   // the rest is known once frames are generated (the hook copies the pacing and the path)
    if (f.st != OPT_ACTIVE) return opt_stat(f.st == OPT_READY ? OPT_READY : OPT_INERT, opt_fg_word(s, f));
    if (s->fg_path == 2) return opt_stat(OPT_INERT, "videoout flip path");
    if (!s->pace_timer) return opt_stat(OPT_INERT, "no timer pacing");
    return s->b30_on ? opt_stat(OPT_ACTIVE, "game under 30 fps") : opt_stat(OPT_READY, "game at 30 fps");
}

// Low latency (shallow flip queue).
static inline OptStat opt_shq(const OptState *s)
{
    if (s->canvas_mode) return opt_stat(OPT_INERT, "canvas mode");
    int want = s->shallow_queue || (s->preset == 1 && !s->fast_pace);
    if (!want) return opt_stat(OPT_OFF, "");
    if (!s->framegen) return opt_stat(OPT_INERT, "fg off");
    if (s->fps_lock == 20) return opt_stat(OPT_INERT, "fps lock 20");
    if (!s->mode8) return opt_stat(OPT_INERT, "fg mode not 8");
    OptStat f = opt_fg(s);
    if (f.st != OPT_ACTIVE) return opt_stat(f.st == OPT_READY ? OPT_READY : OPT_INERT, opt_fg_word(s, f));
    if (s->fg_path == 2) return opt_stat(OPT_INERT, "videoout flip path");
    if (!s->pace_timer) return opt_stat(OPT_INERT, "no timer pacing");
    if (s->b30_on) return opt_stat(OPT_READY, "paused by below 30");
    return s->shq_on ? opt_stat(OPT_ACTIVE, (!s->shallow_queue && s->preset == 1) ? "fast mode" : "")
                     : opt_stat(OPT_READY, "needs game < 30 ms");
}

// Which frames the post pass (rcas8) touches while frames are generated.
static inline const char *opt_post_target(const OptState *s, int aa)
{
    if (aa && s->real_aa) return "generated+real";
    return s->mid_only ? "generated" : "generated+real";
}
// Sharpness (rcas8 contrast). With frame generation on and memory tight, the first generated frame is sharpened only
// when Anti-aliasing is on (build_dcb_flow8: !g_mem_tight || upscale > 0); the 2nd generated frame of a 3-slot pair
// (Fast with 2 buffers, the below-30 regime) has no such gate and is sharpened anyway.
static inline int opt_eff_sharp(const OptState *s)
{
    int sh = s->sharpness;
    if (s->preset == 2) sh = (sh > 0) ? (sh + 35 > 100 ? 100 : sh + 35) : 50;
    return sh > 100 ? 100 : (sh < 0 ? 0 : sh);
}
static inline OptStat opt_sharp(const OptState *s)
{
    if (s->canvas_mode) return opt_stat(OPT_INERT, "canvas mode");
    if (opt_eff_sharp(s) <= 0) return opt_stat(OPT_OFF, "");
    if (!s->rcas_shader) return opt_stat(OPT_INERT, "no post shader");
    if (!opt_fg_running(s)) return opt_stat(OPT_ACTIVE, "real");
    if (s->mem_tight && s->upscale <= 0)
        return ((s->preset == 1 && s->nmid >= 2) || s->b30_on) ? opt_stat(OPT_LIMITED, "memory: 2nd gen frame only")
                                                                : opt_stat(OPT_INERT, "memory, needs aa");
    return opt_stat(OPT_ACTIVE, opt_post_target(s, 0));
}
static inline OptStat opt_aa(const OptState *s)
{
    if (s->canvas_mode) return opt_stat(OPT_INERT, "canvas mode");
    if (s->upscale <= 0) return opt_stat(OPT_OFF, "");
    if (!s->rcas_shader) return opt_stat(OPT_INERT, "no post shader");
    if (!opt_fg_running(s)) return opt_stat(OPT_ACTIVE, "real");
    return opt_stat(OPT_ACTIVE, opt_post_target(s, 1));
}
static inline OptStat opt_gv(const OptState *s)
{
    if (!s->game_vectors) return opt_stat(OPT_OFF, "");
    if (!s->framegen) return opt_stat(OPT_INERT, "fg off");
    if (s->native60) return opt_stat(OPT_INERT, "60 fps game");
    OptStat f = opt_fg(s);
    if (f.st != OPT_ACTIVE) return opt_stat(f.st == OPT_READY ? OPT_READY : OPT_INERT, opt_fg_word(s, f));
    if (s->canvas_mode) {
        if (s->cv_gv_state == 3) return opt_stat(OPT_ACTIVE, "locked");
        if (s->cv_gv_state == 4) return opt_stat(OPT_ACTIVE, "camera vectors");
        if (s->cv_gv_state == 2) return opt_stat(OPT_READY, "verifying");
        if (s->cv_gv_state == 1) return opt_stat(OPT_READY, "searching");
        return opt_stat(OPT_INERT, s->gv_closed ? "search closed: RETRY in the app" : "not found");
    }
    return s->gv_active ? opt_stat(OPT_ACTIVE, "") : opt_stat(OPT_READY, "calibrating");
}
// HUD protection: ON enables static UI / HUD guard (+ hud_<TITLE> rect when present); OFF disables it live.
// The canvas reads the switch in the frames that are made from game vectors and in the 2.37 tier. Its own flow has a guard for
// still pixels that is always on (canvas_live.h gflags2): there On and Off are the same picture.
static inline OptStat opt_hud(const OptState *s)
{
    if (s->hud_protect <= 0) return opt_stat(OPT_OFF, "");
    OptStat f = opt_fg(s);
    if (f.st != OPT_ACTIVE) return opt_stat(f.st == OPT_READY ? OPT_READY : OPT_INERT, opt_fg_word(s, f));
    if (s->canvas_mode && s->active_ver != 2 && s->cv_gv_state < 3)
        return s->game_vectors && s->cv_gv_state ? opt_stat(OPT_READY, "acts once game vectors are found") : opt_stat(OPT_INERT, "works only with game vectors");
    return opt_stat(OPT_ACTIVE, s->hud_rect ? "static + hud rect" : "static ui guard");
}
// Force FG (force_fg): FG also on a game that runs a native 60. At 60 Hz it keeps its own rate and FG fills the frames it misses, one that misses
// none is left alone; where that cannot run (free60.h) it is paced to 30. Active: FG runs; "60 fps game: fg forced" once a native-60 decision was overridden.
static inline OptStat opt_force(const OptState *s)
{
    if (!s->force_fg) return opt_stat(OPT_OFF, "");
    if (!s->framegen) return opt_stat(OPT_INERT, "fg off");
    OptStat f = opt_fg(s);
    if (s->rest && f.st == OPT_READY) return s->rest == 2 ? f : opt_stat(OPT_READY, "not needed, game makes 60");   // 38 letters with the name
    if (f.st != OPT_ACTIVE) return opt_stat(f.st == OPT_READY ? OPT_READY : OPT_INERT, opt_fg_word(s, f));
    return opt_stat(OPT_ACTIVE, s->f60_text[0] ? "fills the game's rate to 60" : s->forced60 ? "60 fps game: fg forced" : "fg forced");
}
// FPS lock: the most frames the game makes itself. While frames are generated the display can ask for fewer (output rate /
// multiplier), and the row says the number that counts. 120 is there with an output of 100 / 120 Hz only, and the row says what
// it can do to a game: one that takes each frame for 1/60 s runs too fast. Nothing the plugin sees tells such a game from another.
static inline int opt_lock_hfr(const OptState *s) { return s->target_hz >= 100 || s->out_hz >= 100; }
static inline OptStat opt_lock(const OptState *s)
{
    static const char *const now[3][3] = { { "30 now: 60 Hz with x2" },   // no x3 / x4 there
                                           { "50 now: 100 Hz with x2", "33 now: 100 Hz with x3", "25 now: 100 Hz with x4" },
                                           { "60 now: 120 Hz with x2", "40 now: 120 Hz with x3", "30 now: 120 Hz with x4" } };
    static const uint32_t hz[3] = { 60u, 100u, 120u };
    int o = s->out_hz >= 120 ? 2 : s->out_hz >= 100, m = !o || s->eff_mult < 2 ? 2 : s->eff_mult > 4 ? 4 : s->eff_mult;
    if (s->slotplan && s->fg_mult == FG_MULT_AUTO) m = 2;   // the planner takes fewer generated frames for a faster game
    const int lock = s->fps_lock > FPS_LOCK_MAX && (!o || s->asks30) ? FPS_LOCK_MAX : s->fps_lock;   // as main.c player_lock
    if (s->lock_off && lock < FPS_LOCK_MAX) return opt_stat(OPT_INERT, "crashed with it: RETRY in the app");
    if (s->lock_late) return opt_stat(OPT_READY, "30 now, until FG starts");
    if (!s->free60 && opt_fg_running(s) && (int)fps_own_max(hz[o], (uint32_t)m, 0) < lock) return opt_stat(OPT_LIMITED, now[o][m - 2]);
    if (lock < FPS_LOCK_MAX) return opt_stat(OPT_ACTIVE, "limits the game's own frames");
    if (lock > FPS_LOCK_MAX) return opt_stat(OPT_ACTIVE, "no limit. Too fast? Set 60");
    if (s->fps_lock > FPS_LOCK_MAX && o) return opt_stat(OPT_LIMITED, "60 here: needs Unlock FPS");
    if (s->fps_lock > FPS_LOCK_MAX && s->target_hz >= 100) return opt_stat(OPT_READY, "60 now, the output is 60 Hz");
    return o && !opt_fg_running(s) ? opt_stat(OPT_ACTIVE, "caps the game at 60") : opt_stat(OPT_OFF, "");   // the display would show more (main.c lock_hold)
}

// FG version (1 = L3 neural canvas, the default; 2 = 2.37 motion-search tier / classic).
static inline OptStat opt_fg_ver(const OptState *s)
{
    if (!s->framegen) return opt_stat(OPT_INERT, "fg off");
    OptStat f = opt_fg(s);
    if (f.st != OPT_ACTIVE) return opt_stat(f.st == OPT_READY ? OPT_READY : OPT_INERT, opt_fg_word(s, f));
    if (!s->canvas_mode)
        return s->fg_ver == 2 ? opt_stat(OPT_ACTIVE, "2.37") : opt_stat(OPT_LIMITED, "l3 cannot run here -> 2.37");
    int av = s->active_ver == 2 ? 2 : 1;
    if (s->fg_ver != 2) return av == 1 ? opt_stat(OPT_ACTIVE, "l3 neural") : opt_stat(OPT_LIMITED, "governor -> 2.37");
    if (av == 2) return opt_stat(OPT_ACTIVE, "2.37 fast");
    if (s->eff_mult >= 3) return opt_stat(OPT_LIMITED, "x3/x4 -> l3");
    // 2.37 was chosen and the frame came from L3: the first condition of the tier (canvas_live.h c236_ladder) that does not hold
    if (s->neo) return opt_stat(OPT_LIMITED, "not on a PS4 Pro -> l3");
    if (s->c236_oom) return opt_stat(OPT_LIMITED, "2.37 unavailable -> l3");
    if (s->cv_gv_state >= 2) return opt_stat(OPT_LIMITED, "game vectors in use -> l3");
    if (s->gov_tier > 0) return opt_stat(OPT_LIMITED, "gpu budget -> l3");
    if (s->c236_st == 1 || s->c236_st == 3) return opt_stat(OPT_READY, "switching to 2.37");
    return opt_stat(OPT_LIMITED, "layout -> l3");
}
// HDMI refresh rate (60, 100 or 120 Hz): deferred to game active; unconfirmed 100/120 Hz holds a 15s revert timer.
static inline OptStat opt_hz(const OptState *s)
{
    int thz = s->target_hz > 0 ? s->target_hz : 60;
    int ohz = s->out_hz > 0 ? s->out_hz : 60;
    if (s->hz_confirm_s > 0) return opt_stat(OPT_READY, "x keep / o 60 hz");
    if (s->hz_pending && (thz > 60 || ohz > 60)) return opt_stat(OPT_READY, "switches in a moment");   // 60 on a display that runs 60: there is nothing to switch
    if (thz <= 60) return opt_stat(OPT_OFF, ohz > 60 ? "press x for 60 hz" : "");
    if (s->hz_err == 2) return opt_stat(OPT_READY, "not set at start, x tries it");
    if (s->hz_err) return opt_stat(OPT_INERT, "display refused, x asks again");
    if (!s->started) return opt_stat(OPT_READY, "applies in game");
    if (ohz == thz) return opt_stat(OPT_ACTIVE, ohz == 120 ? "120 hz rgb 24b" : "100 hz rgb 24b");
    return opt_stat(OPT_READY, "press x to switch");
}
// Frame generation multiplier (2 = x2, 3 = x3, 4 = x4). Its texts stand alone in the header line (opt_row_detail) and say what runs: frames
// of the game + generated ones.
// Fewer generated-frame buffers than the multiplier needs: what mids_live.h does about it; x is what runs meanwhile.
static inline OptStat opt_mult_few(const OptState *s, int x)
{
    switch (s->ml) {
    case OPT_ML_WAIT: return opt_stat(OPT_READY, x == 3 ? "x3 runs, getting memory for x4" : "x2 runs, getting memory for more");
    case OPT_ML_NOMEM: return opt_stat(OPT_LIMITED, x == 3 ? "x3 runs, no free memory for x4" : "x2 runs, no free memory for more");
    case OPT_ML_RESTART: return opt_stat(OPT_LIMITED, x == 3 ? "x3 runs, restart the game for x4" : "x2 runs, restart the game for more");
    case OPT_ML_GAME: return opt_stat(OPT_LIMITED, x == 3 ? "x3 runs, the game took the memory" : "x2 runs, the game took the memory");
    default: return opt_stat(OPT_LIMITED, x == 3 ? "x3 runs, no buffer for x4 here" : "x2 runs, no buffers for more here");
    }
}
static inline OptStat opt_mult(const OptState *s)
{
    static const char *const most[2][3] = { { "x2: up to 50 + 50 fps", "x3: up to 33 + 67 fps", "x3: up to 33 + 67 fps" },
                                            { "x2: up to 60 + 60 fps", "x3: up to 40 + 80 fps", "x4: up to 30 + 90 fps" } },
                      *const less[2][3] = { { "", "33 + 67 now, x2 can give 50 + 50", "33 + 67 now, x2 can give 50 + 50" },   // a game fast enough for x2
                                            { "", "40 + 80 now, x2 can give 60 + 60", "30 + 90 now, x2 can give 60 + 60" } },
                      *const autom[2][3] = { { "Auto: x2 now, up to 50 + 50 fps", "Auto: x3 now, up to 33 + 67 fps", "Auto: x3 now, up to 33 + 67 fps" },
                                             { "Auto: x2 now, up to 60 + 60 fps", "Auto: x3 now, up to 40 + 80 fps", "Auto: x4 now, up to 30 + 90 fps" } };
    int m = s->fg_mult >= 2 ? s->fg_mult : 2;
    int ohz = s->out_hz > 0 ? s->out_hz : 60;
    int em = s->eff_mult >= 2 ? s->eff_mult : 2;
    if (m == FG_MULT_AUTO && s->framegen && opt_fg(s).st == OPT_ACTIVE) {
        if (ohz < 100) return opt_stat(OPT_LIMITED, "60 hz -> x2 max");
        if (!s->canvas_mode) return opt_stat(OPT_LIMITED, "classic -> x2 max");
        if (s->slotplan) return s->nmid < 3 ? opt_mult_few(s, 2) : opt_stat(OPT_ACTIVE, em >= 4 ? "auto: up to x4 now" : em == 3 ? "auto: up to x3 now" : "auto: x2 now");
        if (s->auto_want > em) return s->mult_cap ? opt_stat(OPT_LIMITED, "x2 runs, more is too much for the GPU") : opt_mult_few(s, em);
        return opt_stat(OPT_ACTIVE, autom[ohz >= 120][em > 4 ? 2 : em - 2]);
    }
    if (m <= 2) {
        if (!opt_fg_running(s)) return opt_stat(OPT_OFF, "");
        return opt_stat(OPT_ACTIVE, ohz < 100 ? (s->f60_text[0] ? s->f60_text : "x2: up to 30 + 30 fps") : most[ohz >= 120][em > 4 ? 2 : em - 2]);
    }
    if (!s->framegen) return opt_stat(OPT_INERT, "fg off");
    OptStat f = opt_fg(s);
    if (f.st != OPT_ACTIVE) return opt_stat(f.st == OPT_READY ? OPT_READY : OPT_INERT, opt_fg_word(s, f));
    if (ohz < 100) return opt_stat(OPT_LIMITED, "60 hz -> x2 max");
    if (!s->canvas_mode) return opt_stat(OPT_LIMITED, "classic -> x2 max");
    if (ohz == 100 && em == 3 && m == 4) return opt_stat(OPT_LIMITED, "100 hz -> x3 max");
    if (em < m) return s->mult_cap ? opt_stat(OPT_LIMITED, m == 3 ? "x2 runs, x3 is too much for the GPU" : "x2 runs, x4 is too much for the GPU") : opt_mult_few(s, em);
    if (s->room == 3 && em >= 4) return opt_stat(OPT_ACTIVE, "30 + 90 now, x3 can give 40 + 80");
    return opt_stat(OPT_ACTIVE, (s->room == 2 ? less : most)[ohz >= 120][em > 4 ? 2 : em - 2]);
}
// The next two say whether the row works in this game and what the player can do next, without the row's name in front of it
// (opt_row_detail). A text with "restart" in it is what menu_restart.h goes by.
// Render scale: a change needs a new start, except in Unreal Engine 4.
static inline const char *opt_render_name(int m) { return m == 1 ? "Quality" : m == 2 ? "Balanced" : m == 3 ? "Performance" : m == 4 ? "Ultra Perf." : "Off"; }
static inline OptStat opt_render(const OptState *s)
{
    static const char *const size[5] = { "", "it works: the game draws 1600x900", "it works: the game draws 1440x810", "it works: the game draws 1280x720",
                                         "it works: the game draws 960x540" },
                      *const pct[5] = { "", "it works: the game draws at 83 percent", "it works: the game draws at 75 percent", "it works: the game draws at 67 percent",
                                        "it works: the game draws at 50 percent" };
    int m = s->render_mode >= 0 && s->render_mode <= 4 ? s->render_mode : 0;
    if (s->rm == OPT_RM_HIDDEN) return opt_stat(OPT_OFF, "");
    if (s->rm == OPT_RM_FILE) return opt_stat(OPT_INERT, "set by a test file, not by this row");
    if (s->rm == OPT_RM_LIVE) return m ? opt_stat(OPT_ACTIVE, pct[m]) : opt_stat(OPT_OFF, "");
    if (s->rm == OPT_RM_WAIT) return m ? opt_stat(OPT_READY, "switched on, waiting for the game") : opt_stat(OPT_OFF, "");
    if (s->rm == OPT_RM_SOON) return opt_stat(OPT_READY, "changes in the running game");
    if (s->rm == OPT_RM_LOOK) return opt_stat(OPT_READY, "one moment, looking at the game");
    if (s->rm == OPT_RM_PICK) return opt_stat(OPT_READY, m ? "changes in a moment" : "goes off in a moment");
    if (m && s->rm == OPT_RM_NONE) return opt_stat(OPT_INERT, "does not work in this game, set Off");
    if (m && s->rm == OPT_RM_CRASHED) return opt_stat(OPT_INERT, "off: the game crashed twice in tests");
    if (m != s->rm_boot) return opt_stat(OPT_READY, m ? s->rm_text[0] ? s->rm_text : "restart the game to use it" : "restart the game to switch it off");
    if (!m) return opt_stat(OPT_OFF, "");
    switch (s->rm) {
    case OPT_RM_TRY: return opt_stat(OPT_READY, "testing, play on for about a minute");
    case OPT_RM_NEXT: return opt_stat(OPT_LIMITED, "no effect yet, restart to try again");
    case OPT_RM_NOSIZE: return opt_stat(OPT_INERT, "not at this size, choose another one");
    case OPT_RM_NOMEM: return opt_stat(OPT_LIMITED, "works, but no memory for a sharp image");
    case OPT_RM_ON: return opt_stat(OPT_ACTIVE, s->rm_text[0] ? s->rm_text : size[m]);
    case OPT_RM_STEP: return opt_stat(OPT_READY, "1280x720 works, restart for 960x540");
    case OPT_RM_UNSEEN: return opt_stat(OPT_LIMITED, "no effect so far, play on or set Off");
    case OPT_RM_BACK: return opt_stat(OPT_INERT, "the game changes it back, try another");
    case OPT_RM_NOHALF: return opt_stat(OPT_LIMITED, "960x540 not possible, draws 1280x720");
    default: return opt_stat(OPT_READY, "restart the game to use it");
    }
}
// Unlock FPS: a new start, but for an engine's variable and the flip rate (uncap_auto.h ua_row gives uc_boot).
static inline OptStat opt_uncap(const OptState *s)
{
    int on = s->uncap_auto != 0;
    if (s->uc == OPT_UC_HIDDEN) return opt_stat(OPT_OFF, "");
    if (s->uc == OPT_UC_FILE) return opt_stat(OPT_INERT, "set by a test file, not by this row");
    if (on && s->uc == OPT_UC_NONE) return opt_stat(OPT_INERT, "does not work in this game, set Off");
    if (on && s->uc == OPT_UC_FREE) return opt_stat(OPT_INERT, "no 30 fps limit seen, nothing to do");
    if (on != (s->uc_boot != 0)) return opt_stat(OPT_READY, on ? "restart the game to use it" : "restart the game to switch it off");
    if (!on) return opt_stat(OPT_OFF, "");
    switch (s->uc) {
    case OPT_UC_REF: return opt_stat(OPT_READY, "measuring the game, play on a minute");
    case OPT_UC_SEEK: return opt_stat(OPT_READY, "searching the limit, up to 2 minutes");
    case OPT_UC_HELD: return opt_stat(OPT_LIMITED, "set 120 Hz and x2");
    case OPT_UC_LOCK: return opt_stat(OPT_LIMITED, "set the FPS lock to 60");
    case OPT_UC_HZ: return opt_stat(OPT_LIMITED, "set the output to 120 Hz");
    case OPT_UC_TRY: return opt_stat(OPT_READY, "testing, play on for about a minute");
    case OPT_UC_NEXT: return opt_stat(OPT_READY, "restart the game for the next test");
    case OPT_UC_WAIT: return opt_stat(OPT_READY, "waits for the Render scale test");
    case OPT_UC_FULL: return opt_stat(OPT_READY, "GPU is full: try a lower Render scale");
    case OPT_UC_ON: return opt_stat(OPT_ACTIVE, s->fps_lock > FPS_LOCK_MAX && s->out_hz >= 100 ? "it works: the limit is off" : "it works: the limit is now 60 fps");
    case OPT_UC_ON_FULL: return opt_stat(OPT_LIMITED, "limit is off, but now the GPU is full");
    case OPT_UC_STAY: return opt_stat(OPT_LIMITED, "limit is off, the game stays at 30");
    default: return opt_stat(OPT_READY, "restart the game to use it");
    }
}
// Upscaler: acts in the running game. Soft is the picture without it.
static inline OptStat opt_upscaler(const OptState *s)
{
    if (s->us == OPT_US_FILE) return opt_stat(OPT_INERT, "set by a test file, not by this row");
    if (!s->upscaler) return opt_stat(OPT_OFF, "the picture without extra detail");
    switch (s->us) {
    case OPT_US_SCALE: return opt_stat(OPT_READY, "choose a Render scale first");
    case OPT_US_RESTART: return opt_stat(OPT_READY, "restart the game to use it");
    case OPT_US_WAIT: return opt_stat(OPT_READY, "waits for the Render scale test");
    case OPT_US_NOSCALE: return opt_stat(OPT_INERT, "no Render scale in this game");
    case OPT_US_NOMEM: return opt_stat(OPT_INERT, "no free memory in this game");
    case OPT_US_PRO: return opt_stat(OPT_INERT, "does nothing on a PS4 Pro");
    case OPT_US_ON: return opt_stat(OPT_ACTIVE, "it works: more detail in the picture");
    case OPT_US_CHECK: return opt_stat(OPT_READY, "checking the picture of the game");
    case OPT_US_REST: return opt_stat(OPT_READY, "nothing to do for this picture");
    case OPT_US_LATER: return opt_stat(OPT_INERT, "does nothing in this game yet");
    case OPT_US_SIZE: return opt_stat(OPT_INERT, "only if the game draws 1280x720");
    default: return opt_stat(OPT_INERT, "not possible in this game");
    }
}
// A row whose text asks for a new start of the game: menu_restart.h offers one there.
static inline int opt_wants_restart(OptStat t)
{
    static const char k[] = "restart";
    for (const char *p = t.why; p && *p; p++) {
        int i = 0;
        while (k[i] && p[i] == k[i]) i++;
        if (!k[i]) return 1;
    }
    return 0;
}
// The footer (35 characters are drawn), and the header line while the restart is asked about.
#define OPT_HINTS "\xe2\x86\x95 \xe2\x86\x90 \xe2\x86\x92  \xc3\x97 APPLY  \xe2\x96\xa1 RESET  \xe2\x97\x8b SAVE"   // closing saves; so does triangle
#define OPT_HINTS_RESTART "\xe2\x86\x95 \xe2\x86\x90 \xe2\x86\x92  \xc3\x97 RESTART THE GAME  \xe2\x97\x8b SAVE"
#define OPT_HINTS_ASK "\xc3\x97 RESTART, UNSAVED LOST   \xe2\x97\x8b LATER"
#define OPT_ASK "restart now? unsaved progress is lost"
#define OPT_NOTE_PAD "The game sees these buttons too"   // pad_keep.h has no hook in this game
static inline const char *opt_hints(int ask, OptStat sel)
{
    if (!ask || !opt_wants_restart(sel)) return OPT_HINTS;
    return ask == 1 ? OPT_HINTS_RESTART : OPT_HINTS_ASK;
}
// ... while a new output rate asks to be kept (hz: what the row Refresh rate says, out: what the display runs).
static inline const char *opt_hints_hz(int hz, int out)
{
    if (hz != out) return "\xc3\x97 APPLY   \xe2\x97\x8b BACK TO 60 HZ";
    return out == 100 ? "\xc3\x97 KEEP 100 HZ   \xe2\x97\x8b BACK TO 60 HZ" : "\xc3\x97 KEEP 120 HZ   \xe2\x97\x8b BACK TO 60 HZ";
}
static inline const char *opt_fg_ver_name(int v) { return v == 2 ? "2.37" : "l3"; }           // the log
static inline const char *opt_fg_mode_name(int v) { return v == 2 ? "Performance" : "Quality"; }   // the screen
static inline const char *opt_fg_mode_badge(int v) { return v == 2 ? "PERF" : "QUALITY"; }         // ... where there is little room: the FPS counter

// Status of a menu row (OPT_OFF without a reason for rows that have no live state).
static inline OptStat opt_row_stat(const OptState *s, int row)
{
    if (s->framegen && s->fg_next && row != OPT_ROW_FG && !opt_row_visible(row, 0, 0, 0) && opt_row_visible(row, 1, 0, 0)) {   // the rows that come with frame generation
        const int off = row == OPT_ROW_FORCE ? !s->force_fg : row == OPT_ROW_GV ? !s->game_vectors : row == OPT_ROW_HUD && s->hud_protect <= 0;
        const OptStat f = opt_fg(s);   // a restart is offered here only where it brings frame generation
        if (off) return opt_stat(OPT_OFF, "");
        return f.st != OPT_READY ? opt_stat(OPT_INERT, "fg inert") : opt_stat(OPT_READY, opt_wants_restart(f) ? "fg needs a restart" : "fg comes later");
    }
    switch (row) {
    case OPT_ROW_FG: return opt_fg_row(s);
    case OPT_ROW_FG_VER: return opt_fg_ver(s);
    case OPT_ROW_HZ: return opt_hz(s);
    case OPT_ROW_MULT: return opt_mult(s);
    case OPT_ROW_MODE: return opt_mode(s);
    case OPT_ROW_SHARP: return opt_sharp(s);
    case OPT_ROW_AA: return opt_aa(s);
    case OPT_ROW_GV: return opt_gv(s);
    case OPT_ROW_HUD: return opt_hud(s);
    case OPT_ROW_B30: return opt_b30(s);
    case OPT_ROW_SHQ: return opt_shq(s);
    case OPT_ROW_LOCK: return opt_lock(s);
    case OPT_ROW_FORCE: return opt_force(s);
    case OPT_ROW_RENDER: return opt_render(s);
    case OPT_ROW_UNCAP: return opt_uncap(s);
    case OPT_ROW_UPSCALER: return opt_upscaler(s);
    default: return opt_stat(OPT_OFF, "");
    }
}
// Short word drawn next to the value; NULL = nothing (off, or a row without live state).
static inline const char *opt_tag(OptStat t)
{
    return t.st == OPT_ACTIVE ? "ACTIVE" : t.st == OPT_READY ? "READY" : t.st == OPT_INERT ? "INERT" : t.st == OPT_LIMITED ? "LIMITED" : 0;
}
static inline const char *opt_word(OptStat t, int applied)
{
    return t.st == OPT_ACTIVE ? (applied ? "applied" : "active") : t.st == OPT_READY ? "ready" : t.st == OPT_INERT ? "inert"
         : t.st == OPT_LIMITED ? "limited" : "off";
}
// A refusal of frame generation in the player's words; the log keeps the plugin's own ("safe canvas lowmem"). Any other text as it is.
static inline const char *opt_fg_plain(const char *why)
{
    static const char *const k[][2] = {
        { "flip count", "not yet: this game would crash" }, { "crisis", "the game took its memory back" }, { "strike", "failed before: RETRY in the app" }, { "given up", "failed before: RETRY in the app" }, { "conflict", "two VCFG plugins, keep one" },
        { "88740000", "switch HDR off for this game" }, { "hdr pq", "switch HDR off for this game" }, { "lowmem", "no free memory in this game" }, { "play mem", "no free memory in this game" },
        { "work mem", "no free memory in this game" }, { "gpu mem", "no free memory in this game" }, { "budget", "no free memory in this game" },
        { "pool", "no free memory in this game" }, { "no mbuf", "no free memory in this game" }, { "gpu busy", "the GPU is full in this game" },
        { "fmt ", "not for this picture format" }, { "format", "not for this picture format" }, { "allocating", "the game was busy at the start" },
        { "hibernating", "the game was busy at the start" }, { "canvas res", "not for this picture size" }, { "no gnm", "not possible in this game" }, { "no flip", "not possible in this game" },
        { "indices", "not possible in this game" }, { "buffers", "not possible in this game" }, { "surface", "not possible in this game" },
        { "register", "not possible in this game" }, { "safe mode", "not possible in this game" }, { "res ", "not for this picture size" } };
    if (strstr(why, "waiting") == why) return why;   // "waiting for buffers" is no refusal
    for (unsigned i = 0; i < sizeof(k) / sizeof(k[0]); i++) if (strstr(why, k[i][0])) return k[i][1];
    return strstr(why, "safe ") == why ? why + 5 : why;
}
// The same for the rows with new names: the log's words on the left, the player's on the right. Any other text as it is.
static inline const char *opt_new_words(const char *why)
{
    static const char *const k[][2] = {
        { "l3 neural", "the big neural network, best picture" }, { "2.37 fast", "the light one, takes less of the GPU" }, { "2.37", "the light one, takes less of the GPU" },
        { "l3 cannot run here -> 2.37", "no Quality here, Performance runs" }, { "governor -> 2.37", "Performance runs at the moment" },
        { "x3/x4 -> l3", "x3 and x4 always run in Quality" }, { "not on a PS4 Pro -> l3", "not on a PS4 Pro, Quality runs" },
        { "2.37 unavailable -> l3", "no memory for it, Quality runs" }, { "game vectors in use -> l3", "game vectors in use, Quality runs" },
        { "gpu budget -> l3", "GPU is full, a lighter Quality runs" }, { "switching to 2.37", "changing to Performance" }, { "layout -> l3", "not possible now, Quality runs" },
        { "choose a Render scale first", "switch Upscaling on first" }, { "waits for the Render scale test", "waits for the Upscaling test" },
        { "no Render scale in this game", "no Upscaling in this game" }, { "GPU is full: try a lower Render scale", "GPU is full: try more Upscaling" } };
    for (unsigned i = 0; i < sizeof(k) / sizeof(k[0]); i++) if (!strcmp(why, k[i][0])) return k[i][1];
    return why;
}
// Header line of the selected row ("BELOW 30: MEMORY TIGHT" once upper-cased by the overlay); 0 when the row has
// nothing to say (off without a reason, no live state). The overlay shows 38 characters at most.
static inline int opt_row_detail(char *out, size_t cap, int row, OptStat t)
{
    static const char *const names[OPT_ROW_N] = { "FG", "FG MODE", "REFRESH", "MULTIPLIER", "FAST", "SHARPNESS", "AA",
                                                  "FPS COUNTER", "GAME VECTORS", "HUD", "FPS LOCK", "FORCE FG", "BELOW 30",
                                                  "LOW LATENCY", "OPACITY" };
    if (!cap) return 0;
    out[0] = 0;
    if (row < 0 || row > OPT_ROW_UPSCALER || (t.st == OPT_OFF && !t.why[0])) return 0;
    if (row == OPT_ROW_MODE && t.st == OPT_ACTIVE && t.why[0] == 'u') {
        int k = snprintf(out, cap, "Lower input lag, holds 60 below 30 FPS");
        return k > 0;
    }
    if (row == OPT_ROW_FG_VER || row == OPT_ROW_MULT || row == OPT_ROW_RENDER || row == OPT_ROW_UNCAP || row == OPT_ROW_UPSCALER) return snprintf(out, cap, "%s", opt_new_words(t.why)) > 0;
    const char *nm = (row == OPT_ROW_MODE && (t.why[0] == 's' || t.why[0] == 'c')) ? "CLASSIC MODE" : names[row];
    const char *why = row == OPT_ROW_FG && t.why[0] ? opt_fg_plain(t.why) : t.why[0] ? t.why : opt_word(t, 0);
    // the state word is on the row already: the header says the reason ("BELOW 30: MEMORY TIGHT"), or the word alone
    int k = snprintf(out, cap, "%s: %s", nm, why);
    return k > 0;
}

static inline const char *opt_preset_name(int p) { return p == 1 ? "fast" : p == 2 ? "sharp" : "quality"; }
static inline const char *opt_aa_name(int e) { return e >= 2 ? "strong" : e == 1 ? "light" : "off"; }

// " name=value(state: why)" appended at *pos; the state is omitted for off without a reason, and for an active value
// without a reason when bare (fps_lock=30). Returns 0 when the token does not fit: it is left out whole, and so is every
// token after it (the line keeps the most important ones, well formed).
static inline int opt_tok(char *out, size_t cap, size_t *pos, const char *name, const char *value, OptStat t, int applied)
{
    if (*pos + 1 >= cap) return 0;
    size_t room = cap - *pos;
    int k;
    if ((t.st == OPT_OFF || (applied < 0 && t.st == OPT_ACTIVE)) && !t.why[0]) k = snprintf(out + *pos, room, " %s=%s", name, value);
    else if (t.st == OPT_OFF) k = snprintf(out + *pos, room, " %s=%s(%s)", name, value, t.why);
    else if (t.why[0]) k = snprintf(out + *pos, room, " %s=%s(%s: %s)", name, value, opt_word(t, applied > 0), t.why);
    else k = snprintf(out + *pos, room, " %s=%s(%s)", name, value, opt_word(t, applied > 0));
    if (k > 0 && (size_t)k < room) { *pos += (size_t)k; return 1; }
    out[*pos] = 0;
    return 0;
}
// The tokens of the "options effective:" line (no prefix, no newline), most important first. Returns the length.
static inline size_t opt_format(char *out, size_t cap, const OptState *s)
{
    if (!cap) return 0;
    out[0] = 0;
    size_t pos = 0;
    char v[16];
    int ok = 1;
#define OPT_TOK(...) do { if (ok) ok = opt_tok(__VA_ARGS__); } while (0)
    OPT_TOK(out, cap, &pos, "framegen", s->framegen ? "on" : "off", opt_fg(s), 0);
    if (s->fg_mult > 2) {
        if (s->fg_mult == FG_MULT_AUTO) snprintf(v, sizeof(v), "auto"); else snprintf(v, sizeof(v), "x%d", s->fg_mult);
        OPT_TOK(out, cap, &pos, "fg_mult", v, opt_mult(s), 0);
    }
    OPT_TOK(out, cap, &pos, "preset", opt_preset_name(s->preset), opt_mode(s), 0);
    if (s->preset == 1 || s->fast_pace)   // the opt-in file acts only on FG Fast
        OPT_TOK(out, cap, &pos, "fast_pace", s->fast_pace ? "on" : "off", opt_stat(OPT_OFF, s->preset == 1 ? "" : "fast only"), 0);
    OPT_TOK(out, cap, &pos, "below30", s->below30 ? "on" : "off", opt_b30(s), 0);
    OPT_TOK(out, cap, &pos, "shallow_queue", s->shallow_queue ? "on" : "off", opt_shq(s), 0);
    snprintf(v, sizeof(v), "%d", opt_eff_sharp(s));
    OPT_TOK(out, cap, &pos, "sharpness", v, opt_sharp(s), 1);
    OPT_TOK(out, cap, &pos, "enhance", opt_aa_name(s->upscale), opt_aa(s), 1);
    snprintf(v, sizeof(v), "%d", s->nmid);
    OPT_TOK(out, cap, &pos, "gen_buffers", v, opt_stat(OPT_OFF, s->buf2_boot == OPT_BUF2_ON ? "fast or below30 at boot"
                                                     : s->buf2_boot == OPT_BUF2_OFF_B30 ? "no fast, below30=0 at boot"
                                                     : s->buf2_boot == OPT_BUF2_OFF_OTHER ? "shave14 off" : ""), 0);
    OPT_TOK(out, cap, &pos, "game_vectors", s->game_vectors ? "on" : "off", opt_gv(s), 0);
    snprintf(v, sizeof(v), "%d", s->hud_protect);
    OPT_TOK(out, cap, &pos, "hud_protect", v, opt_hud(s), 0);
    snprintf(v, sizeof(v), "%d", s->fps_lock);
    OPT_TOK(out, cap, &pos, "fps_lock", v, opt_lock(s), -1);
    if (s->force_fg) OPT_TOK(out, cap, &pos, "force_fg", "on", opt_force(s), 0);
    if (s->fg_ver == 2 || (s->framegen && !s->canvas_mode)) OPT_TOK(out, cap, &pos, "fg_ver", opt_fg_ver_name(s->fg_ver), opt_fg_ver(s), 0);
    if (s->target_hz > 60 || s->out_hz > 60) {
        snprintf(v, sizeof(v), "%d", s->target_hz > 0 ? s->target_hz : 60);
        OPT_TOK(out, cap, &pos, "target_hz", v, opt_hz(s), 0);
    }
    if (s->render_mode && s->rm != OPT_RM_HIDDEN) OPT_TOK(out, cap, &pos, "render_mode", s->render_mode == 4 ? "ultra" : opt_render_name(s->render_mode), opt_render(s), 0);
    if (s->uncap_auto && s->uc != OPT_UC_HIDDEN) OPT_TOK(out, cap, &pos, "uncap_auto", "on", opt_uncap(s), 0);
    if (s->us != OPT_US_SCALE) OPT_TOK(out, cap, &pos, "upscaler", s->upscaler ? "sharp" : "soft", opt_upscaler(s), 0);
    if (s->present_copy || s->pcopy_on)
        OPT_TOK(out, cap, &pos, "present_copy", s->present_copy == 1 ? "on" : s->present_copy == 2 ? "off" : "auto",
                opt_stat(OPT_OFF, s->pcopy_on ? "running" : "not running"), 0);
    if (s->post_mid) { snprintf(v, sizeof(v), "%d", s->post_mid); OPT_TOK(out, cap, &pos, "post_mid", v, opt_stat(OPT_OFF, ""), 0); }
    if (s->mid_lru) OPT_TOK(out, cap, &pos, "mid_order", "lru", opt_stat(OPT_OFF, ""), 0);   // below30=1 or Fast (main.c mid_lru_on)
#undef OPT_TOK
    if (pos && out[0] == ' ') { for (size_t i = 0; i < pos; i++) out[i] = out[i + 1]; pos--; }
    return pos;
}
// Signature of what the line says: settings and every state with its reason. A change of signature is a new line.
static inline uint32_t opt_signature(const OptState *s)
{
    char b[400];
    size_t n = opt_format(b, sizeof(b), s);
    uint32_t h = 2166136261u;
    for (size_t i = 0; i < n; i++) { h ^= (uint8_t)b[i]; h *= 16777619u; }
    return h;
}
// Names of the options whose state (not value) differs between two snapshots, for the runtime line ("below30 ready->active").
static inline size_t opt_changes(char *out, size_t cap, const OptState *a, const OptState *b)
{
    if (!cap) return 0;
    out[0] = 0;
    size_t pos = 0;
    const struct { const char *name; OptStat (*f)(const OptState *); } k[] = {
        { "framegen", opt_fg }, { "fg_ver", opt_fg_ver }, { "target_hz", opt_hz }, { "fg_mult", opt_mult },
        { "preset", opt_mode }, { "below30", opt_b30 }, { "shallow_queue", opt_shq }, { "sharpness", opt_sharp },
        { "enhance", opt_aa }, { "game_vectors", opt_gv }, { "hud_protect", opt_hud }, { "fps_lock", opt_lock },
        { "force_fg", opt_force }, { "render_mode", opt_render }, { "uncap_auto", opt_uncap }, { "upscaler", opt_upscaler } };
    for (size_t i = 0; i < sizeof(k) / sizeof(k[0]); i++) {
        OptStat x = k[i].f(a), y = k[i].f(b);
        if (x.st == y.st) continue;
        int m = snprintf(out + pos, cap - pos, "%s%s %s->%s", pos ? ", " : "", k[i].name, opt_word(x, 0), opt_word(y, 0));
        if (m <= 0 || (size_t)m >= cap - pos) break;
        pos += (size_t)m;
    }
    return pos;
}
