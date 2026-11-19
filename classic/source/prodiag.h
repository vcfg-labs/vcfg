// prodiag.h - PS4 Pro (g_is_neo > 0) read-only diagnostics and safe opt-in trial (/data/bb_probe/pro_try) with watchdog.
// Pure C helpers (host-testable); on a base PS4 (g_is_neo == 0) no function in this file is called at runtime.
#pragma once
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#define PRODIAG_ENABLED 1
#define PRO_TRY_FILE "/data/bb_probe/pro_try"

// Watchdog thresholds for pro_try (classic 2.36 late-alloc conservative path on PS4 Pro)
#define PRO_WD_LUMA_MIN       64800u  // mean L3 luma >= 2/255 across 240x135 = 32,400 pixels -> non-black input
#define PRO_WD_BLACK_CONSEC   8u      // consecutive non-black-input + all-zero-output FG frames -> trip black_frame
#define PRO_WD_ALLZERO_CONSEC 600u    // ~20 s continuously all-zero with 0 healthy frames ever seen -> trip black_allzero
#define PRO_WD_HANG_CONSEC    10u     // consecutive FG frames whose previous GPU slot did not finish -> trip gpu_timeout
#define PRO_WD_GOOD_CLEAR     180u    // healthy non-black FG frames before clearing the pre-armed startup strike
#define PRO_WD_SAMPLES        16u     // scattered pixel probes across our own mid buffer (64 bytes read)

enum {
    PRO_WD_NONE         = 0,
    PRO_WD_CLEAR_ARMED  = 1,
    PRO_WD_TRIP_BLACK   = 2,
    PRO_WD_TRIP_ALLZERO = 3,
    PRO_WD_TRIP_HANG    = 4,
};

// Mirrors OrbisVideoOutResolutionStatus (48 bytes on x86_64) from OpenOrbis orbis/_types/video.h
typedef struct {
    uint32_t width;
    uint32_t height;
    uint32_t paneWidth;
    uint32_t paneHeight;
    uint64_t refreshRate;
    float    screenSize;
    uint16_t flags;
    uint16_t reserved0;
    uint32_t reserved1[3];
} VoResStatus;
_Static_assert(sizeof(VoResStatus) == 48u, "VoResStatus must match OrbisVideoOutResolutionStatus");

typedef struct {
    uint32_t wins;
    uint32_t le35;
    uint32_t mid;
    uint32_t ge48;
    uint32_t min_x10;
    uint32_t max_x10;
    uint32_t last_log_sec;
} ProFpsStats;

typedef struct {
    size_t surf1_2m;
    size_t need_cls1;
    size_t need_cls2;
    int    fits_cv;
    int    fits_cls1;
    int    fits_cls2;
} ProMemFit;

typedef struct {
    uint32_t good_frames;
    uint32_t black_consec;
    uint32_t allzero_consec;
    uint32_t hang_consec;
    uint8_t  ever_good;
    uint8_t  armed_cleared;
    uint8_t  tripped;
} ProWdState;

static inline int pro_title_token_match(const char *s, uint32_t n, const char *title)
{
    uint32_t i = 0;
    while (i < n && title[i] == s[i]) i++;
    if (i == n && title[i] == 0) return 1;
#ifdef VCFG_TITLE_FAMILIES
    if (n == 9u && s[0] == 'C' && s[1] == 'U' && s[2] == 'S' && s[3] == 'A') {
        char id[10];
        memcpy(id, s, 9);
        id[9] = 0;
        return strcmp(vcfg_title_family(id), vcfg_title_family(title)) == 0;
    }
#endif
    return 0;
}

// Parse /data/bb_probe/pro_try text: NULL -> 0 (off by default); '0' -> 0; empty/'1'/'*' -> 1;
// else space/comma/newline-separated CUSAxxxxx title list (regional family aware).
static inline int pro_try_decide(const char *text, const char *title)
{
    if (!text) return 0;
    int any = 0;
    for (const char *p = text; *p;) {
        while (*p == ' ' || *p == ',' || *p == '\t' || *p == '\r' || *p == '\n') p++;
        if (!*p) break;
        const char *s = p;
        while (*p && *p != ' ' && *p != ',' && *p != '\t' && *p != '\r' && *p != '\n') p++;
        uint32_t n = (uint32_t)(p - s);
        if (!any && n == 1u && s[0] == '0') return 0;
        if (n == 1u && (s[0] == '1' || s[0] == '*')) return 1;
        if (title && title[0] && pro_title_token_match(s, n, title)) return 1;
        any = 1;
    }
    return !any;
}

static inline void pro_fps_record(ProFpsStats *s, uint32_t rfps_x10, uint32_t sec, int *should_log)
{
    if (should_log) *should_log = 0;
    if (!s || rfps_x10 == 0u || rfps_x10 > 2000u) return;
    s->wins++;
    if (rfps_x10 <= 350u) s->le35++;
    else if (rfps_x10 < 480u) s->mid++;
    else s->ge48++;
    if (s->min_x10 == 0u || rfps_x10 < s->min_x10) s->min_x10 = rfps_x10;
    if (rfps_x10 > s->max_x10) s->max_x10 = rfps_x10;
    if (should_log) {
        if ((s->last_log_sec == 0u && sec >= 15u) ||
            (s->last_log_sec < 60u && sec >= 60u) ||
            (s->last_log_sec >= 60u && sec >= s->last_log_sec + 60u)) {
            s->last_log_sec = sec;
            *should_log = 1;
        }
    }
}

static inline void pro_mem_forecast(size_t dm64, size_t dm2m, size_t flex, uint32_t pool_mb,
                                    size_t surf1, size_t cv_full_need, size_t cv_lite_need,
                                    size_t cls_work_need, uint32_t bw, uint32_t bh, ProMemFit *out)
{
    memset(out, 0, sizeof(*out));
    if (!surf1) return;
    size_t s1 = (surf1 + 0x1FFFFFu) & ~(size_t)0x1FFFFFu;
    size_t s2 = (surf1 * 2u + 0x1FFFFFu) & ~(size_t)0x1FFFFFu;
    out->surf1_2m = s1;
    out->need_cls1 = s1 + cls_work_need;
    out->need_cls2 = s2 + cls_work_need;
    // Matches safe_try_activate (main.c:3943-3944): n==1 needs +4 MB headroom, n>1 needs +128 MB headroom;
    // work+gpu can fall back to FlexibleMemory when >= cls_work_need + 8 MB free.
    int work_ok = (dm64 >= s1 + cls_work_need) || (flex >= cls_work_need + 0x800000u);
    out->fits_cls1 = (dm2m >= s1 + 0x400000u) && work_ok;
    out->fits_cls2 = (dm2m >= s2 + (128ull << 20)) && work_ok;
    // Canvas forecast: only 1080p today, either full/lite in DM or external 32 MB pool + 1080p scanout
    if (bw == 1920u && bh == 1080u) {
        int pool_ok = (pool_mb >= 32u) && (dm2m >= s1 + 0x400000u);
        int dm_ok = (dm2m >= s1 + 0x400000u) && (dm64 >= cv_full_need || dm64 >= cv_lite_need);
        out->fits_cv = (pool_ok || dm_ok) ? 1 : 0;
    }
}

static inline uint32_t pro_wd_sample_mid(const volatile uint32_t *base, size_t bytes, uint32_t dfmt)
{
    if (!base || bytes < 64u) return 0u;
    size_t words = bytes >> 2;
    size_t step = words / (PRO_WD_SAMPLES + 1u);
    if (step == 0u) step = 1u;
    uint32_t mask = (dfmt == 9u) ? 0x3FFFFFFFu : 0x00FFFFFFu;
    uint32_t nz = 0u;
    for (uint32_t i = 1u; i <= PRO_WD_SAMPLES; i++) {
        size_t idx = (size_t)i * step;
        if (idx >= words) break;
        if ((base[idx] & mask) != 0u) nz++;
    }
    return nz;
}

static inline int pro_wd_step(ProWdState *w, int completed, uint32_t input_luma, uint32_t mid_nz)
{
    if (!w || w->tripped) return PRO_WD_NONE;
    if (!completed) {
        w->hang_consec++;
        if (w->hang_consec >= PRO_WD_HANG_CONSEC) {
            w->tripped = 1;
            return PRO_WD_TRIP_HANG;
        }
        return PRO_WD_NONE;
    }
    w->hang_consec = 0u;
    if (mid_nz > 0u) {
        w->black_consec = 0u;
        w->allzero_consec = 0u;
        w->ever_good = 1u;
        w->good_frames++;
        if (!w->armed_cleared && w->good_frames >= PRO_WD_GOOD_CLEAR) {
            w->armed_cleared = 1u;
            return PRO_WD_CLEAR_ARMED;
        }
        return PRO_WD_NONE;
    }
    if (input_luma >= PRO_WD_LUMA_MIN) {
        w->black_consec++;
        w->allzero_consec = 0u;
        if (w->black_consec >= PRO_WD_BLACK_CONSEC) {
            w->tripped = 1;
            return PRO_WD_TRIP_BLACK;
        }
        return PRO_WD_NONE;
    }
    w->black_consec = 0u;
    if (!w->ever_good) {
        w->allzero_consec++;
        if (w->allzero_consec >= PRO_WD_ALLZERO_CONSEC) {
            w->tripped = 1;
            return PRO_WD_TRIP_ALLZERO;
        }
    }
    return PRO_WD_NONE;
}

static inline const char *pro_wd_reason(int code)
{
    switch (code) {
    case PRO_WD_TRIP_BLACK:   return "black_frame";
    case PRO_WD_TRIP_ALLZERO: return "black_allzero";
    case PRO_WD_TRIP_HANG:    return "gpu_timeout";
    default:                  return "none";
    }
}
