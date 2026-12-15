// res_plan.h: beta21 item 4, the resolution-aware planner for generated-frame buffers (Pro, 1440p, 4K).
// Pure, host-testable: no SDK include. The work block and canvas pool stay on the fixed 1080p grid; the plan only
// sizes the scanout-size (generated frame) buffers. Tiers, highest first: native, 1920x1080, 1600x900, 1280x720;
// per tier nbuf = 2 then 1. The first fit wins. 1280x720 x1 is the floor; below it the plan is "none fits".
#pragma once
#include <stdint.h>
#include <stddef.h>
#include "mem_fit.h"

enum { RP_NONE = 0, RP_RESERVE = 1, RP_DM = 2, RP_RELEASE_DM = 3 };
/* where: RP_RESERVE = the held early reserve is used as is; RP_DM = fresh DirectMemory (no reserve held);
          RP_RELEASE_DM = the reserve is too small: release it FIRST, then allocate total (no double allocation). */

typedef struct {
    uint16_t w, h;
    uint8_t nbuf, tiled;
    size_t buf_bytes, total;
    uint8_t where;
    const char *why;
} ResPlan;

/* Bytes of one scanout-size buffer, DirectMemory-rounded (2 MiB). Linear: pitch to 128 px, height as is. Neo tiled
   (as neo_tiled_scan_bytes in main.c): pitch to 256 px, height to 128 rows. 4 bytes per pixel, 64 KiB, then 2 MiB. */
static inline size_t rp_buf_bytes(uint32_t w, uint32_t h, int tiled)
{
    uint32_t pa = tiled ? 255u : 127u, ha = tiled ? 127u : 0u;
    size_t pitch = (size_t)((w + pa) & ~pa), rows = (size_t)((h + ha) & ~ha);
    return mf_r2m(mf_r64k(pitch * rows * 4u));
}

static inline ResPlan res_plan(uint32_t out_w, uint32_t out_h, int neo, int tiled,
                               const MemAvail *a, size_t reserve_held)
{
    static const uint16_t tw[3] = { 1920, 1600, 1280 }, th[3] = { 1080, 900, 720 };
    static const char *const tname[4] = { "native", "1080p", "900p", "720p" };
    ResPlan r = { 1280, 720, 0, 0, 0, 0, RP_NONE, "none fits" };
    int tl = (neo && tiled) ? 1 : 0;
    for (int t = 0; t < 4; t++) {
        uint32_t w = t == 0 ? out_w : tw[t - 1], h = t == 0 ? out_h : th[t - 1];
        if (t > 0 && (w >= out_w || h >= out_h)) continue;   /* only tiers strictly below native */
        if (w == 0 || h == 0 || w > 0xFFFFu || h > 0xFFFFu) continue;
        size_t one = rp_buf_bytes(w, h, tl);
        for (int n = 2; n >= 1; n--) {
            size_t total = one * (size_t)n;
            uint8_t where = RP_NONE;
            if (reserve_held >= total) where = RP_RESERVE;
            else {
                MemAvail b = *a;
                if (reserve_held > b.dm_big2m) b.dm_big2m = reserve_held;   /* released first; it need not merge with the largest free range */
                if (mf_fit_dm(&b, total)) where = reserve_held ? RP_RELEASE_DM : RP_DM;
            }
            if (where != RP_NONE) {
                r.w = (uint16_t)w; r.h = (uint16_t)h; r.nbuf = (uint8_t)n; r.tiled = (uint8_t)tl;
                r.buf_bytes = one; r.total = total; r.where = where; r.why = tname[t];
                return r;
            }
        }
    }
    return r;   /* nbuf 0, total 0: the caller refuses with "NO DISPLAY MEM (plan: none fits, big2m=...)" */
}

/* Invariant after RegisterBuffers: own scanout DirectMemory never exceeds the plan's total (no double allocation:
   a reserve plus the planned buffers at the same time would break it). */
static inline int rp_invariant_ok(const ResPlan *p, size_t own_scanout_dm) { return own_scanout_dm <= p->total; }
