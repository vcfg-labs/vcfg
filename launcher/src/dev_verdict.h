// VCFG launcher: decides how a game's failure notes are shown. Pure functions, no IO, host-testable.
#pragma once
#include <stdlib.h>
#include <string.h>

enum { DV_NONE, DV_CRASH, DV_HINT, DV_NEWVER };

typedef struct {
    int has_crash;        // crash-<id>.txt exists
    long crash_t;         // its mtime, 0 = unknown
    long proof_t;         // mtime of a current boot/trace log that shows a start past frame 120, 0 = none
    int safe_state;       // safe-<id>.state, 0..2
    int fail_memo;        // strike / nopool / state-ini / adapt "FG off" failure memo present
    int hint_diag;        // diagnosis is a memory refusal, 2-buffer need or pacing stall
    const char *crash_ver; // plugin version in the crash file ("" if none)
    const char *game_ver;  // vcfg_ver_<id> ("" if none)
    const char *inst_ver;  // installed plugin version ("" if unknown)
} DevVerdictIn;

typedef struct { int crash_live; int state; int can_retry; } DevVerdict;

// "" and "dev" mean the version is not known
static inline int dv_ver_known(const char *v) { return v && v[0] && strcmp(v, "dev") != 0; }

// 1 when plugin version a ("2.37-beta21", "2.38") is newer than b. A release is newer than its own betas.
static inline int dv_ver_newer(const char *a, const char *b)
{
    for (int i = 0; i < 2; i++) {
        char *ea, *eb;
        long x = strtol(a, &ea, 10), y = strtol(b, &eb, 10);
        if (x != y) return x > y;
        a = *ea == '.' ? ea + 1 : ea;
        b = *eb == '.' ? eb + 1 : eb;
    }
    const char *ba = strstr(a, "beta"), *bb = strstr(b, "beta");
    if (!ba || !bb) return !ba && bb;
    return strtol(ba + 4, NULL, 10) > strtol(bb + 4, NULL, 10);
}

// A crash file is old news only when a later log proves a start past frame 120. Unknown times keep the crash.
// The crash handler flushes the same start's trace right after the report, so a log a few seconds newer proves
// nothing; a later start needs longer than DV_PROOF_GAP_S to boot and show 120 frames.
#define DV_PROOF_GAP_S 10
static inline int dv_crash_superseded(long crash_t, long proof_t) { return crash_t > 0 && proof_t > crash_t + DV_PROOF_GAP_S; }

static inline DevVerdict dev_verdict(const DevVerdictIn *in)
{
    DevVerdict v;
    v.crash_live = in->has_crash && !dv_crash_superseded(in->crash_t, in->proof_t);
    int failed = v.crash_live || in->safe_state > 0 || in->fail_memo;
    const char *fv = (v.crash_live && dv_ver_known(in->crash_ver)) ? in->crash_ver : in->game_ver;
    int newver = failed && dv_ver_known(fv) && dv_ver_known(in->inst_ver) && dv_ver_newer(in->inst_ver, fv);
    v.state = newver ? DV_NEWVER : v.crash_live ? DV_CRASH : (in->safe_state > 0 || in->hint_diag) ? DV_HINT : DV_NONE;
    v.can_retry = failed || in->has_crash;   // a diagnosis alone is read from the logs: nothing to forget, the button would do nothing
    return v;
}

// Highest frame stamp " f:N]" in a log, -1 if none
static inline long dv_max_flips(const char *s)
{
    long best = -1;
    for (const char *p = s; p && (p = strstr(p, " f:")) != NULL; p += 3) {
        long n = 0; int digits = 0;
        const char *q = p + 3;
        while (*q >= '0' && *q <= '9' && digits < 9) { n = n * 10 + (*q - '0'); q++; digits++; }
        if (digits && *q == ']' && n > best) best = n;
    }
    return best;
}

// 1 when a log text shows the start got past frame 120
static inline int dv_log_proves_start(const char *s)
{
    return s && (dv_max_flips(s) >= 120 || strstr(s, "LADDER step ") != NULL);
}
