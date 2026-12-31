// FGSTATE: whether generated frames really reach the screen, and why not. No console API here: compiled into main.c
// (flip hooks note the reason, the monitor thread judges each 2 s LATENCY window) and, unchanged, into
// tools/tests/test_fg_state.py.
//
// Issue #13 (CUSA04841, Slim): generation stopped at ~209 s (CADENCE "mid 0", pending max 1) while the LATENCY line
// kept printing "FG on preset 1": that token came from the settings and the frame-120 set-up, not from the frames
// generated. Now "on" means generated frames were on screen in the window; otherwise "paused (<reason>)", with one
// "FGSTATE" line per change between the two.
#pragma once
#include <stdint.h>
#include <stdio.h>

// Why a real frame went out without a generated frame. The flip hooks keep the latest one (FGW_NONE: generated).
enum {
    FGW_NONE = 0,
    FGW_HIBERNATION,    // loading hibernation gate: the work memory is given back, native flips
    FGW_SAFE_MODE,      // g_inert_reason "INERT: SAFE ..." (safe mode refused at frame 120)
    FGW_INERT,          // any other g_inert_reason
    FGW_CONFIG_OFF,     // framegen = 0 in the settings
    FGW_FG_OFF,         // g_fg_off with framegen = 1 (switched off at run time)
    FGW_GAME_60FPS,     // the game runs 60 fps by itself
    FGW_FG60_HOLD,      // fg60 hold: the game's own rate is being watched
    FGW_NOT_MODE8,      // g_inject_on != 8
    FGW_NO_WORK,        // no work memory
    FGW_SHADER,         // the mode-8 shaders did not load
    FGW_FORMAT,         // scanout format not supported
    FGW_RESOLUTION,     // scanout size not supported
    FGW_BUFFER_INDEX,   // this flip or the previous one was not a game buffer
    FGW_MID_BUFFERS,    // the generated-frame buffers are not ready
    FGW_GOV_BUSY,       // canvas: the budget governor is on OFF (GPU busy rule)
    FGW_CANVAS_FAULT,   // canvas: submit failure, native for now or for the session
    FGW_CANVAS_STOP,    // canvas: scanout changed / pool not ready (cv_stop_why)
    FGW_CANVAS_SKIP,    // canvas: built nothing this frame for another reason (previous frame still on the GPU, ...)
    FGW_TOO_MANY_DCB,   // more command buffers in one flip than the flip path takes
    FGW_NO_SCRATCH,     // too many for the usual list, and every large list is taken by another flip
    FGW_BAD_DCB,        // the game's command buffer list is empty, or one of them cannot be read
    FGW_NO_FLIP_PACKET, // no flip packet at the end of the last command buffer
    FGW_GPU_NOT_READY,  // our GPU block is not set up (gpu_init not run yet, or it failed)
    FGW_UPSCALE_PASS,   // front upscale: its pass did not get into this frame
    FGW_NO_ROOM,        // built, not sent: no place in the flip queue, or the work memory is being given back
    FGW_NATIVE_PATH,    // real frames flipped but none reached the FG decision, and no exit above took them
    FGW_NO_FLIPS,       // the game did not flip in the window
    FGW_NOT_SHOWN,      // the hooks generated, but no generated frame was seen on screen
    FGW_VOUT_LATE,      // vout_letgo.h: generated frames were never ready for their VideoOut flip, a pause
    FGW_UNSEEN,         // too few of the window's refreshes were seen to say FGW_NOT_SHOWN
    FGW_N
};

static inline const char *fgs_why_name(uint32_t w)
{
    static const char *const k[FGW_N] = {
        "none", "hibernation", "safe_mode", "inert", "config_off", "fg_off", "game_60fps", "fg60_hold", "not_mode8",
        "no_work", "shader", "format", "resolution", "buffer_index", "mid_buffers", "gov_busy", "canvas_fault",
        "canvas_stop", "canvas_skip", "too_many_dcb", "no_scratch", "bad_dcb", "no_flip_packet", "gpu_not_ready", "upscale_pass",
        "no_room", "native_path", "no_flips", "not_shown", "vout_late", "unseen" };
    return w < FGW_N ? k[w] : "?";
}

// The first false term of the flip hooks' want_fg, then can_fg8 (main.c), as one reason. inert: 0 none, 1 inert,
// 2 safe mode. fg_off_kept: g_fg_off && !(A/B 'x' outside the canvas), i.e. the term that makes want_fg false.
typedef struct {
    int inert, fg_off_kept, framegen, det60_kept, fg60_hold;
    int mode8, work, sh8, fmt, res, idx, mbufs;
    int vout_late;   // of the reasons in fg60_hold
} FgsGate;
static inline uint32_t fgs_gate_why(const FgsGate *g)
{
    if (g->inert == 2) return FGW_SAFE_MODE;
    if (g->inert) return FGW_INERT;
    if (g->fg_off_kept) return g->framegen ? FGW_FG_OFF : FGW_CONFIG_OFF;
    if (g->det60_kept) return FGW_GAME_60FPS;
    if (g->vout_late) return FGW_VOUT_LATE;
    if (g->fg60_hold) return FGW_FG60_HOLD;
    if (!g->mode8) return FGW_NOT_MODE8;
    if (!g->work) return FGW_NO_WORK;
    if (!g->sh8) return FGW_SHADER;
    if (!g->fmt) return FGW_FORMAT;
    if (!g->res) return FGW_RESOLUTION;
    if (!g->idx) return FGW_BUFFER_INDEX;
    if (!g->mbufs) return FGW_MID_BUFFERS;
    return FGW_NONE;
}

// Our GPU block is not up. What it brings (work memory, shaders, generated-frame buffers) is missing as a result, so only
// the terms that do not depend on it can be the cause.
static inline uint32_t fgs_gpu_why(FgsGate g)
{
    g.work = g.sh8 = g.mbufs = g.idx = 1;
    uint32_t w = fgs_gate_why(&g);
    return w ? w : FGW_GPU_NOT_READY;
}

// canvas_build returned 0 although the gate allowed generation
static inline uint32_t fgs_canvas_why(int hibernating, int fault, int gov_off, uint32_t stop_why)
{
    return hibernating ? FGW_HIBERNATION : fault ? FGW_CANVAS_FAULT : gov_off ? FGW_GOV_BUSY
         : stop_why ? FGW_CANVAS_STOP : FGW_CANVAS_SKIP;
}

// Refreshes the monitor slept through since its last look (vb: the driver's vblank count now). What was on screen then
// is not known: "unseen", never "missed" or "not shown".
static inline uint32_t fgs_vb_unseen(uint64_t *last, uint64_t vb)
{
    const uint64_t prev = *last;
    *last = vb;
    return prev && vb > prev + 1u ? (uint32_t)(vb - prev - 1u) : 0u;
}
// Flips that really got past a looking monitor: those in refreshes it slept through do not count.
static inline uint32_t fgs_missed(uint64_t flips_skipped, uint32_t unseen)
{
    return flips_skipped > unseen ? (uint32_t)(flips_skipped - unseen) : 0u;
}

// A hold is known only if the monitor saw the whole of it: not when the flip count jumped (flips > 1) across refreshes
// it slept through.
static inline int fgs_hold_seen(uint64_t flips, uint32_t unseen) { return flips <= 1u || !unseen; }

// A monitor that wakes only for every second refresh can be in step with the real frames and see no generated one. Below
// this share of the window's refreshes seen, "not shown" is not a finding.
#define FGW_SEEN_MIN_PCT 75u

// The reason for a window without generated frames on screen. noted: the hooks noted a decision in the window.
// FGW_UNSEEN: no verdict, too few of the window's refreshes (total, of which unseen) were seen to say "not shown".
static inline uint32_t fgs_window_why(uint32_t last_why, int flips_moved, int noted, uint64_t total, uint32_t unseen)
{
    if (!flips_moved) return FGW_NO_FLIPS;
    if (!noted) return FGW_NATIVE_PATH;
    if (last_why) return last_why;
    const uint64_t seen = total > unseen ? total - unseen : 0u;
    return seen * 100u >= total * FGW_SEEN_MIN_PCT ? FGW_NOT_SHOWN : FGW_UNSEEN;
}

// The LATENCY "FG" token: "on" with generated frames on screen; "off" when FG is not set up (the old test: framegen,
// not g_fg_off, format, buffers, no inert reason); set up but nothing shown: "paused (<reason>)", or "unseen" when the monitor saw too little to tell.
static inline const char *fgs_status(char *b, size_t n, int set_up, uint32_t mids_shown, uint32_t why)
{
    if (mids_shown) return "on";
    if (!set_up) return "off";
    if (why == FGW_UNSEEN) return "unseen";
    snprintf(b, n, "paused (%s)", fgs_why_name(why));
    return b;
}

// One step per window: 1 when a FGSTATE line is due (generating <-> not generating). The first line comes with the
// first window that generates, so a session that never generates writes none (its inert / refusal lines say why).
typedef struct { int on, seen_on; uint32_t n; } FgsTrack;
static inline int fgs_step(FgsTrack *t, int on)
{
    if (on == t->on || (!on && !t->seen_on)) return 0;
    t->on = on;
    if (on) t->seen_on = 1;
    t->n++;
    return 1;
}
