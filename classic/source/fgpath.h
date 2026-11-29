// fgpath.h - ENGSEL (2026-11-29): the player's choice of the frame-generation path (launcher 06 BETA, R2), read once
// in plugin_load from config-<CUSA>.ini key fg_path (0 AUTO, 1 NEW, 2 CLASSIC). Pure helpers, no console API:
// compiled into main.c (plugin_load, the IO thread) and, unchanged, into tools/tests/test_engsel.py.
//
// AUTO    today's start decision, byte for byte: classic-<title>.auto (canvas failures: LOWMEM, GPU BUSY ...),
//         netpool-<title>.nopool and the cv_classic_title list decide.
// NEW     the canvas path on every start: classic-<title>.auto is not read, .nopool does not stop the forced pool of a
//         listed title, a listed title starts on the canvas also without a pool; the busy rule writes no memo. The
//         frame-120 checks still decide: a CANVAS LOWMEM refusal ends native + scan-only for that start (its memo is
//         written as before - AUTO reads it later - but NEW never does).
// CLASSIC classic 2.36 from plugin_load, as a memo start: no canvas, no netpool, no late60. Classic still refuses
//         at frame 120 what it always refused (60 fps native, memory, format): then the game runs native.
// Not honoured (fgp_effective -> AUTO, one log line): a PS4 Pro (its own policy, prodiag.h), the bench build, a start
// without the mode 8 pipeline (framegen off, mode != 8, safe state 2, two early crashes in adapt-<title>.ini).
#pragma once

enum { FGP_AUTO = 0, FGP_NEW = 1, FGP_CLASSIC = 2 };

static inline const char *fgp_name(int v)
{
    return v == FGP_NEW ? "NEW" : v == FGP_CLASSIC ? "CLASSIC" : "AUTO";
}

// the value this start uses; *why = the reason it is not the one asked for (NULL when honoured / AUTO asked)
static inline int fgp_effective(int want, int neo, int m, int bench, const char **why)
{
    const char *w = 0;
    if (want != FGP_NEW && want != FGP_CLASSIC) want = FGP_AUTO;
    else if (neo > 0) w = "PS4 Pro";
    else if (bench) w = "bench";
    else if (m != 8) w = "no FG pipeline this start";
    if (why) *why = w;
    return w ? FGP_AUTO : want;
}

// plugin_load, in its order. AUTO gives the expressions of 2983c40 (test_engsel.py proves it on every input).
static inline int fgp_np_install_ok(int m, int bench, int fp) { return m == 8 && !bench && fp != FGP_CLASSIC; }
static inline int fgp_canvas_mode(int m, int bench, int cls_title, int np_canvas, int fp)
{
    return m == 8 && !bench && fp != FGP_CLASSIC && (!cls_title || np_canvas || fp == FGP_NEW);
}
static inline int fgp_force_pool(int neo, int m, int bench, int np_canvas, int auto_canvas, int cls_title,
                                 int pool_present, int nopool, int fp)
{
    return fp != FGP_CLASSIC && neo <= 0 && m == 8 && !bench && !np_canvas && auto_canvas && cls_title &&
           pool_present && (fp == FGP_NEW || !nopool);
}
static inline int fgp_memo_boots(int base_boots, int fp) { return fp == FGP_AUTO && base_boots; }
