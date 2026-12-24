// sysflex.h: beta21 items 1b / 1c / 4 (BETA21_MEMORY_DESIGN 0.3) for the canvas: where the FG work buffers go when
// game DirectMemory is short at the frame-120 canvas decision.
// Order: game DirectMemory -> system flexible memory (sysflex.ok says PASS with gpu=0) -> the external physhm pool ->
// a lower generated-frame tier (res_plan: 720p, the only lower tier with a canvas layout) -> the refusal as before.
// A scanout (VideoOut display buffer) is never placed in a pool: DirectMemory or a lower tier only (VideoOut refuses
// pool memory as a display buffer, 0x80290013 on the console).
// The core above "end mem place core" is pure and host-tested (tools/tests/test_sysflex_pool.py, MP_HOST_ONLY).
#pragma once
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include "mem_fit.h"

enum { MP_DM = 1, MP_SYSFLEX, MP_PHYSHM, MP_TIER, MP_REFUSE };

typedef struct {
    int scanout;      /* a VideoOut display buffer */
    int dm_fits;      /* fits in game DirectMemory (the caller's own fit test) */
    int sf_on;        /* mem_on(MEM_SYSFLEX) and no .nopool for the title */
    int sf_pass;      /* sysflex.ok: PASS with gpu=0 */
    int physhm;       /* the physhm pool / creator is installed and allowed for this title */
    int rp_on;        /* mem_on(MEM_RES_PLAN) */
    int tier_fits;    /* the lower tier (720p) fits in game DirectMemory */
    size_t need;      /* bytes for the pool */
    MemAvail avail;   /* .sysflex: the budget left */
} MpIn;

typedef struct { int where; const char *why; } MpOut;

static inline MpOut mp_place(const MpIn *in)
{
    MpOut o = { MP_REFUSE, "none fits" };
    if (in->dm_fits) { o.where = MP_DM; o.why = "dm fits"; return o; }
    if (!in->scanout) {
        if (in->sf_on && in->sf_pass && mf_fit_sys(&in->avail, in->need)) {
            o.where = MP_SYSFLEX; o.why = "dm short, sysflex PASS";
            return o;
        }
        if (in->physhm) {
            o.where = MP_PHYSHM;
            o.why = !in->sf_on ? "dm short, sysflex off" : !in->sf_pass ? "dm short, sysflex not PASS" :
                                                          "dm short, sysflex budget short";
            return o;
        }
    }
    if (in->rp_on && in->tier_fits) { o.where = MP_TIER; o.why = "dm short, no pool: 720p tier"; return o; }
    if (in->scanout) o.why = "scanout: DirectMemory only";
    return o;
}

static inline const char *mp_name(int where)
{
    return where == MP_DM ? "dm" : where == MP_SYSFLEX ? "sysflex" : where == MP_PHYSHM ? "physhm" :
           where == MP_TIER ? "720p" : "none";
}

/* poolbig (the scanout in the pool, np_fit_scan): the physhm pool as before, never a sysflex pool (VideoOut 0x80290013) */
static inline int mp_scan_pool_ok(int src_sysflex) { return !src_sysflex; }

/* sysflex.ok text: 1 when it is a PASS with gpu=0; *budget = best=<N>M in bytes (0 when absent) */
static inline int sf_ok_pass(const char *t, size_t *budget)
{
    *budget = 0;
    if (!t || strncmp(t, "PASS", 4) != 0 || (t[4] != ' ' && t[4] != 0)) return 0;
    const char *g = strstr(t, " gpu=0");
    if (!g || (g[6] != ' ' && g[6] != 0 && g[6] != '\n' && g[6] != '\r')) return 0;
    const char *b = strstr(t, " best=");
    if (b) {
        size_t mb = 0;
        for (b += 6; *b >= '0' && *b <= '9' && mb < 0x100000u; b++) mb = mb * 10u + (size_t)(*b - '0');
        if (*b == 'M') *budget = mb << 20;
    }
    return *budget != 0;
}
/* end mem place core */

#ifndef MP_HOST_ONLY
#ifdef VCFG_NETPOOL
// ---- PS4 side: the sysflex source of the canvas pool (netpool consumer, in-process, no creator) ----
#include "sf_fast.h"   // flag file sysflex_fast: the same pool in memory the GPU reaches at full speed
#define SFP_BYTES 0x2000000ull   /* the physhm creator's size: the same canvas groups, poolbig never */

static struct {
    int src;              /* 1: this launch's g_np pool is sysflex (cleared when sfp_open fails) */
    int physhm_after;     /* the physhm pool is the fallback when the sysflex map fails */
    int ok_read;          /* sysflex.ok read once */
    int pass;
    size_t budget;        /* best=<N>M of sysflex.ok, bytes */
} g_sfp;

static int sfp_ok_read(void)
{
    if (!g_sfp.ok_read) {
        char t[96];
        int n = ph_ps4_read_text(LOG_DIR "/sysflex.ok", t, (int)sizeof(t) - 1);
        t[n > 0 ? (n < (int)sizeof(t) ? n : (int)sizeof(t) - 1) : 0] = 0;
        g_sfp.pass = n > 0 && sf_ok_pass(t, &g_sfp.budget);
        g_sfp.ok_read = 1;
    }
    return g_sfp.pass;
}
static size_t sfp_avail(void)
{
    size_t held = g_sf_kb > 0 ? (size_t)g_sf_kb << 10 : 0u;
    return g_sfp.budget > held ? g_sfp.budget - held : 0u;
}

// Map, plan and stage the pool (bb_np thread, never the flip path). 1 = NP_READY. On failure nothing stays mapped:
// the GPU never saw the block (no command refers to it before NP_READY), so it is unmapped at once.
static int sfp_open(char *fail, size_t fail_n)
{
    Np *n = &g_np;
    const SfOps *o = &g_sf_ops;
    int rc = 0, via = 0, rc2 = 0;
    if (!g_sf_map_fn && !o->resolve(&rc)) { snprintf(fail, fail_n, "resolve rc=0x%08x", (unsigned)rc); return 0; }
    uint64_t top = sf_gpu_top(o);
    uint64_t hint = top ? ((top + SF_FAR + 0x1FFFFFull) & ~0x1FFFFFull) : 0;
    if (hint && hint + 0x10000000ull >= (1ull << 47)) hint = 0;
    int64_t f0 = o->flex_av(), d0 = o->dm_av();
    void *va = NULL;
    mem_arm(MEM_SYSFLEX);
    int fast = sff_pool(&va, SFP_BYTES, hint);   // -1: off, or no way worked
    const int paid = fast == SFF_OWN;            // out of the title's FlexibleMemory, on purpose
    rc = fast >= 0 ? 0 : sf_map_gpu(o, &va, SFP_BYTES, hint, &via, &rc2);
    if (rc || !va) {
        mem_disarm(MEM_SYSFLEX);
        snprintf(fail, fail_n, "map rc=0x%08x/0x%08x", (unsigned)rc, (unsigned)rc2);
        return 0;
    }
    int64_t f1 = o->flex_av(), d1 = o->dm_av();
    uint64_t g = (uint64_t)(uintptr_t)va;
    const char *bad = (!paid && f0 >= 0 && f1 >= 0 && f0 - f1 >= (int64_t)(SFP_BYTES / 2u)) ||
                      (d0 >= 0 && d1 >= 0 && d0 - d1 >= (int64_t)(SFP_BYTES / 2u)) ? "the game pays" :
                      ((g & (NP_MIN_ALIGN - 1u)) || ((g + SFP_BYTES - 1u) >> 48)) ? "va off the GPU grid" : NULL;
    if (!bad) np_plan_at(&n->plan, g, SFP_BYTES, n->grp);
    if (!bad && !n->plan.mask) bad = "too small";
    if (bad) {
        o->unmap(va, SFP_BYTES);
        memset(&n->plan, 0, sizeof(n->plan));
        mem_disarm(MEM_SYSFLEX);
        snprintf(fail, fail_n, "%s (va %p, flex %lld -> %lld, dm %lld -> %lld)", bad, va, (long long)f0, (long long)f1,
                 (long long)d0, (long long)d1);
        return 0;
    }
    g_sf_kb = paid ? 0 : (int)(SFP_BYTES >> 10);   // held until the game exits (never freed in the session)
    n->vg = va;
    n->size = SFP_BYTES;
    /* CPU-written groups: written once here, before any frame uses the pool. The netpool consumers also CPU-read the
       pool through this 0x33 view (g_work reset flag, GMV stats/ego, the C236 tail, gv pairs), as they do with physhm */
    uint8_t *w = (n->plan.mask & (1u << NP_G_WEIGHTS)) ? (uint8_t *)va + n->plan.off[NP_G_WEIGHTS] : 0;
    uint8_t *c = (n->plan.mask & (1u << NP_G_CODE)) ? (uint8_t *)va + n->plan.off[NP_G_CODE] : 0;
    if (w || c) {
        g_np_x.stage(w, c);
        if (w) o->cache_flush(w, n->plan.bytes[NP_G_WEIGHTS]);
        if (c) o->cache_flush(c, n->plan.bytes[NP_G_CODE]);
        n->staged = (w ? 1u << NP_G_WEIGHTS : 0u) | (c ? 1u << NP_G_CODE : 0u);
    }
    n->phase = NP_P_END;
    np_logf("sysflex: canvas pool 0x%llx -> %p (prot 0x33 %s, hint 0x%llx, groups 0x%02x, used %zuK of %zuK)",
            (unsigned long long)SFP_BYTES, va, fast >= 0 ? sff_name(fast) : via == 1 ? "direct" : "by mprotect", (unsigned long long)hint,
            n->plan.mask, (size_t)(SFP_BYTES >> 10), g_sfp.budget >> 10);
    snprintf(g_mem_plan_str, sizeof(g_mem_plan_str), "sysflex");
    np_logf("MEMPLAN canvas where=sysflex why=dm short, sysflex PASS need=0x%llx sysflex=%zuK",
            (unsigned long long)SFP_BYTES, sfp_avail() >> 10);
    __atomic_store_n(&n->st, NP_READY, __ATOMIC_RELEASE);
    return 1;
}

static void *sfp_thread(void *arg)
{
    char fail[128];
    fail[0] = 0;
    if (sfp_open(fail, sizeof(fail))) return NULL;
    g_sfp.src = 0;   // no sysflex pool in this launch: poolbig and the plan strings as for physhm
    if (g_sfp.physhm_after) {   // the proven pool: the bb_np thread goes on as the physhm service
        snprintf(g_mem_plan_str, sizeof(g_mem_plan_str), "physhm");
        np_logf("MEMPLAN canvas where=physhm why=sysflex refused: %s", fail);
        return np_thread(arg);
    }
    snprintf(g_mem_plan_str, sizeof(g_mem_plan_str), "none");
    np_logf("MEMPLAN canvas where=none why=sysflex refused: %s, no physhm pool", fail);
    g_np.phase = NP_P_END;
    __atomic_store_n(&g_np.st, NP_FAILED, __ATOMIC_RELEASE);
    return NULL;
}
#else
static size_t sfp_avail(void) { return 0; }   /* no netpool build: no sysflex pool */
#endif /* VCFG_NETPOOL */
#endif /* MP_HOST_ONLY */
