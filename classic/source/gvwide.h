// gvwide: the wider game-vector gate of the canvas (mv_fg) for the titles /data/bb_probe/gv_wide lists (default off).
// Pure C (no PS4 calls): runs in gv.c (IO thread) and on a PC in tools/tests/test_gv_wide.py.
// The standard gate takes only a FLOAT 16_16 target of exactly the display size, value = display px current ->
// previous. gv_wide also takes 16_16 UNORM / SNORM / FLOAT targets of half to twice the display size and decodes them
// per axis like gvcal (flow = a * raw + b, display px, current -> previous): the decode comes from a 'dec=' token of
// the flag file, else from the classic calibration profile of the title (/data/bb_probe/profiles/<title>.ini, state
// accepted, same format), else from a short list of usual encodings tried one after another (the canvas photometric
// check drops a wrong one after 15 frames).
#pragma once
#include <stdint.h>

#define GVW_MAXH      6       // decode hypotheses per candidate
#define GVW_MIN_SCORE 40      // mv_score of a candidate (the standard gate: 90)

typedef struct { float ax, ay, bx, by; char name[12]; } gvw_dec_t;

typedef struct {
    int forced; gvw_dec_t force;                               // 'dec=ax:ay:bx:by' token
    int prof; uint32_t pfmt, pnum, ppitch; gvw_dec_t pdec;     // accepted classic profile (16_16, no swap / swizzle)
    uint32_t walk_ms;                                          // 'walk=<ms>' token: scan budget (0 = default)
    int diag;                                                  // 'diag' token: the log only, no wide target in the frame
} gvw_cfg_t;

enum { GVW_OK = 0, GVW_DEPTH, GVW_FMT, GVW_NUM, GVW_SMALL, GVW_BIG, GVW_SCORE, GVW_FLAGS };

// why the wide gate takes (GVW_OK) or refuses a colour target (flags: PM4RT_* bits; 0x20 ALIASED, 0x80 MSAA,
// 0x200 display: an aliased target holds other data when the canvas reads it after the frame)
int gvw_eligible(uint32_t depth, uint32_t fmt, uint32_t num, uint32_t w, uint32_t h, uint32_t flags, int score,
                 uint32_t dw, uint32_t dh);
const char *gvw_reason(int r);
// why the STANDARD gate (mvfg_pick) refuses it: diagnostics only ("" = it would take it)
const char *gvw_std_reason(uint32_t depth, uint32_t fmt, uint32_t num, uint32_t w, uint32_t h, int score,
                           uint32_t dw, uint32_t dh, int min_score);
// decode hypotheses for a candidate, best first; returns how many (1..max). The profile is used only for its
// format, number type and CB pitch (pitch = the candidate's CB pitch; 0 = any)
int gvw_hyps(const gvw_cfg_t *c, uint32_t fmt, uint32_t num, uint32_t pitch, uint32_t dw, uint32_t dh,
             gvw_dec_t *out, int max);
// one token of the flag file (not NUL terminated): 1 = understood ('dec=...', 'walk=...', 'diag'), 0 = not ours
int gvw_token(gvw_cfg_t *c, const char *tok, uint32_t len);
// text of a classic profile: 1 = accepted 16_16 profile stored in c (pfmt / pnum / ppitch / pdec)
int gvw_profile(gvw_cfg_t *c, const char *text);
// the T# the canvas may read for a wide target: 16_16 UNORM / SNORM / FLOAT colour, 1/2 .. 2 x display, sane size
int gvw_target_ok(uint32_t depth, uint32_t fmt, uint32_t num, uint32_t w, uint32_t h, uint32_t pitch, uint32_t alloc_h,
                  uint32_t dw, uint32_t dh);
// zero-vector test of a wide target on the 64 photometric cells of gmv_stats ({|A(x+fA)-B(x+fB)|, |A-B|, |v|, mask}
// x 64): 1 = fewer than 8 cells move while at least 40 of the 64 cells differ by more than 0.05 between A and B (the
// whole picture moves, the vectors say it does not). The canvas counts it only while the target has no 30 good
// checks yet and drops the target after 45 such frames in a row (a fade or a flash on a proven target never does).
int gvw_check(const float *st);
