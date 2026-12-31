// sysflex.h: beta21 items 1b / 1c / 4 (BETA21_MEMORY_DESIGN 0.3) for the canvas: where the FG work buffers go when
// game DirectMemory is short at the frame-120 canvas decision.
// Order: game DirectMemory -> the external physhm pool (the creator's) -> a physhm pool of the title's own process, when its
// FlexibleMemory has the room (own_room) -> system flexible memory, only when asked for by name -> a lower generated-frame tier
// (res_plan: 720p, the only lower tier with a canvas layout) -> the refusal as before.
// Measured on the console, 2026-12-24: retain_b 0.18 ms on the own pool, 0.20 on the creator's, 1.6 on system flexible memory
// (mapped coherent; the system refuses to change its type). A pair took 17 ms there instead of 5 to 9: more than half of the
// 33 ms of a 30 fps title, which such a title does not have to spare. So that memory carries the net only with the word "slow"
// in LOG_DIR/sysflex; without a fast pool the title gets what it got before (720p in its own memory, or classic).
// A scanout (VideoOut display buffer) is never placed in a pool: DirectMemory or a lower tier only (VideoOut refuses
// pool memory as a display buffer, 0x80290013 on the console).
// The core above "end mem place core" is pure and host-tested (tools/tests/test_sysflex_pool.py, MP_HOST_ONLY).
#pragma once
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include "mem_fit.h"

enum { MP_DM = 1, MP_SYSFLEX, MP_PHYSHM, MP_OWN, MP_TIER, MP_REFUSE };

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
    int own_on;       /* the own pool is allowed (pool_fallback, no .nopool, not struck) */
    int slow_ok;      /* LOG_DIR/sysflex says "slow" */
    uint64_t own_spare; /* what has to stay beside an own pool, when the title's note knows better (x3_least.h); 0 = MP_OWN_SPARE */
} MpIn;

/* own pool: FlexibleMemory that stays free for the title. From frame 120 on titles took up to 131 MB more, those with less than
   100 MB up to 49 MB. 215 of 393 starts (107 titles) have 32 + 48 MB at frame 120, and none of them would have run out later; with
   24 MB to spare one would have, with 32 none, for three titles more (tester logs, sessions up to 3 h) */
#define MP_OWN_SPARE 0x3000000ull
static inline int own_room_by(int64_t flex, uint64_t need, uint64_t spare) { return flex >= 0 && (uint64_t)flex >= need + (spare ? spare : MP_OWN_SPARE); }
static inline int own_room(int64_t flex, uint64_t need) { return own_room_by(flex, need, 0u); }
/* own pool held: the title runs out. The pool goes back and this start is native from then on; the next ones do without it (own_watch).
   None of the 215 starts above would have come under 24 MB */
#define MP_OWN_LOW 0x1000000ull
static inline int own_low(int64_t flex) { return flex >= 0 && (uint64_t)flex < MP_OWN_LOW; }

typedef struct { int where; const char *why; } MpOut;

static inline MpOut mp_place(const MpIn *in)
{
    MpOut o = { MP_REFUSE, "none fits" };
    if (in->dm_fits) { o.where = MP_DM; o.why = "dm fits"; return o; }
    if (!in->scanout) {
        if (in->physhm) { o.where = MP_PHYSHM; o.why = "dm short, the creator's pool"; return o; }
        if (in->own_on && own_room_by(in->avail.flex, in->need, in->own_spare)) {
            o.where = MP_OWN; o.why = "dm short, no creator, room in FlexibleMemory";
            return o;
        }
        if (in->slow_ok && in->sf_on && in->sf_pass && mf_fit_sys(&in->avail, in->need)) {
            o.where = MP_SYSFLEX; o.why = "dm short, sysflex PASS";
            return o;
        }
    }
    if (in->rp_on && in->tier_fits) { o.where = MP_TIER; o.why = "dm short, no pool: 720p tier"; return o; }
    if (in->scanout) o.why = "scanout: DirectMemory only";
    return o;
}

static inline const char *mp_name(int where)
{
    return where == MP_DM ? "dm" : where == MP_SYSFLEX ? "sysflex" : where == MP_PHYSHM ? "physhm" : where == MP_OWN ? "own" :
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
    int src;              /* 1: this launch's g_np pool is made in this process (cleared when sfp_open fails) */
    int own;              /* 1: of physhm, paid by the title's FlexibleMemory; 0: of system flexible memory */
    int tried;            /* a pool of this process was asked for in this launch */
    int can_back;         /* own: its memory can go back to the title while the addresses stay (sff_spare_make) */
    int back;             /* own: it went back; every address shows the spare piece from then on */
    int unused;           /* own: frame generation was refused after the pool had been taken */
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
/* LOG_DIR/sysflex holds the word "slow": the net may run in memory the GPU reaches slowly (tests; three times the GPU time) */
static int sfp_slow_asked(void)
{
    char t[32];
    return ph_ps4_read_text(LOG_DIR "/sysflex", t, (int)sizeof(t)) > 0 && strstr(t, "slow") != NULL;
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
    if (!g_sfp.own && !g_sf_map_fn && !o->resolve(&rc)) { snprintf(fail, fail_n, "resolve rc=0x%08x", (unsigned)rc); return 0; }
    uint64_t top = sf_gpu_top(o);
    uint64_t hint = sf_hint(o, top, SFP_BYTES);   // held to the end of the session: the game must never grow into it
    int64_t f0 = o->flex_av(), d0 = o->dm_av();
    void *va = NULL;
    mem_arm(MEM_SYSFLEX);
    int fast, seen = 0;
    if (g_sfp.own) {   // the room was seen at the decision; sff_get asks again
        rc = sff_get(&g_sff_ops, SFF_OWN, &va, SFP_BYTES, 0, &seen);
        fast = SFF_OWN;
        if (!rc && !seen) {   // another type than the creator's: not known to be fast
            o->unmap(va, SFP_BYTES);
            va = NULL;
            rc = -4;
        }
    } else {
        fast = sff_pool(&va, SFP_BYTES, hint);   // -1: off, or no way worked
        rc = fast >= 0 ? 0 : sf_map_gpu(o, &va, SFP_BYTES, hint, &via, &rc2);
    }
    const int paid = fast == SFF_OWN;            // out of the title's FlexibleMemory, on purpose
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
    snprintf(g_mem_plan_str, sizeof(g_mem_plan_str), "%s", paid ? "own" : "sysflex");
    if (paid)
        np_logf("MEMPLAN canvas where=own why=dm short, no creator need=0x%llx FlexibleMemory of the title %lldK -> %lldK",
                (unsigned long long)SFP_BYTES, (long long)(f0 >> 10), (long long)(f1 >> 10));
    else
    np_logf("MEMPLAN canvas where=sysflex why=dm short, sysflex PASS need=0x%llx sysflex=%zuK",
            (unsigned long long)SFP_BYTES, sfp_avail() >> 10);
    if (paid) g_sfp.can_back = sff_spare_make();   // before the pool is there for anybody: own_watch reads the answer
    __atomic_store_n(&n->st, NP_READY, __ATOMIC_RELEASE);
    return 1;
}

static void own_mark_path(char *p, size_t n) { snprintf(p, n, LOG_DIR "/ownpool-%s.low", g_title_id); }
static int own_marked(void)   // an earlier start ran low; holds for the version that wrote it (busy_memo.h, mark_holds)
{
    char p[80], t[96];
    own_mark_path(p, sizeof(p));
    return ph_ps4_read_text(p, t, (int)sizeof(t)) > 0 && mark_holds(t, VCFG_TRACE_VERSION);
}
// Does nothing of ours read or write the pool, on the CPU's way to the GPU or on the GPU? The one place that knows who uses an own pool: the
// canvas with its 2.36 tier (their frames end with the canvas label), the submitters, and the upscaler's picture, which is in every real
// frame. The motion pairs never get the tail of an own pool (main.c, gv_pairs_set_pool): they write from the title's own submits.
static int own_quiet(void)
{
    return !canvas_release_blocked() && !__atomic_load_n(&g_fg_submitting, __ATOMIC_SEQ_CST) && !__atomic_load_n(&g_ups_pool_va, __ATOMIC_ACQUIRE);
}
// The title's memory goes back, step by step (io thread, own_watch): 0 = go on next time, 1 = over. The canvas stops for the session (cv_fault
// 1, as after a frame the GPU never finished); a second later at the earliest, when the pool is quiet, views of the spare piece take its place
// (sf_fast.h, sff_lay). No memory is asked of the system for that, and the addresses stay valid for whatever still reads them. What the system
// refuses is asked for again for five seconds; then the pool stays, whole, and frame generation stays off.
static volatile int g_own_stops;   // main.c fg_stopped
static int own_give_back(uint64_t now)
{
    static uint64_t stopped, at;
    static int tries;
    Np *n = &g_np;
    if (!stopped) {
        if (!__atomic_load_n(&n->decided, __ATOMIC_ACQUIRE)) return 0;   // who gets a part of the pool is not settled yet
        if (!g_sfp.can_back || g_ups_pool_va) {
            STAGE("own pool: it cannot go back (%s), frame generation goes on", g_sfp.can_back ? "the upscaler uses it" : "this system does not let its memory go");
            return 1;
        }
        stopped = now;
        g_own_stops = 1;
        __atomic_store_n(&cv_fault, 1, __ATOMIC_RELEASE);
        STAGE("own pool: frame generation stops for this session, the title gets its %u MB back", (unsigned)(SFP_BYTES >> 20));
        return 0;
    }
    if (now - stopped < 1000000ull || !own_quiet()) return 0;
    int64_t f0 = ph_ps4_flex();
    int rc = sff_lay(&g_sff_ops, g_sff_spare, n->vg, SFP_BYTES, &at);
    if (rc && ++tries < 10) return 0;
    if (rc == 0) g_sfp.back = 1;
    sff_spare_close();
    STAGE("own pool: %s at 0x%llx of 0x%llx (0x%08x), FlexibleMemory of the title %lld -> %lld KB", rc ? "refused, it stays, frame generation stays off"
          : "its memory went back", (unsigned long long)at, (unsigned long long)SFP_BYTES, (unsigned)rc, (long long)(f0 >> 10), (long long)(ph_ps4_flex() >> 10));
    return 1;
}
// safe_refuse: the pool was taken from the title and then something else was missing (a display buffer, the control block, VideoOut said
// no). Nothing of ours has used it or will: it goes back now, not when the title runs low.
static void own_unused(void)
{
    if (!g_sfp.src || !g_sfp.own) return;
    g_sfp.unused = 1;
    __atomic_store_n(&g_np.decided, 1, __ATOMIC_RELEASE);
}
// io thread, right before the program is replaced by its next start (menu_restart.h): no fd of ours goes along. The pool cannot go back after that,
// which matters only when the system refuses the start.
static void own_restarts(void)
{
    g_sfp.can_back = 0;
    sff_spare_close();
}
// io thread, twice a second while an own pool is held: the least FlexibleMemory the title has left beside it.
static void own_watch(uint64_t now)
{
    static uint64_t next;
    static int64_t least = INT64_MAX;
    static int low;   // 1 = it goes back, 2 = that is over
    if (!g_sfp.src || !g_sfp.own || now < next || __atomic_load_n(&g_np.st, __ATOMIC_ACQUIRE) != NP_READY) return;
    next = now + 500000ull;
    if (!low && g_sfp.unused) {
        STAGE("own pool: frame generation was refused, nobody uses it");
        low = 1;
    }
    int64_t f = ph_ps4_flex();
#if VCFG_DEV_REMOTE
    char w[8];   // dev builds: "1" in LOG_DIR/own_low_test = the title runs out now, so the whole give-back can be tried on any title
    if (!low && flag_fd_text(sceKernelOpen(LOG_DIR "/own_low_test", 0, 0), w, sizeof(w)) && w[0] == '1') f = (int64_t)MP_OWN_LOW - 1;
#endif
    if (f >= 0 && f < least) {
        if (least == INT64_MAX || f / 0x800000 != least / 0x800000)
            np_logf("own pool: the title has %lld MB of FlexibleMemory left, the least so far (frame %u)", (long long)(f >> 20), g_flips);
        least = f;
        if (!low && own_low(f)) {
            char p[80], t[96];
            own_mark_path(p, sizeof(p));
            snprintf(t, sizeof(t), "own pool: %lld KB of FlexibleMemory left at frame %u v=%s\n", (long long)(f >> 10), g_flips, VCFG_TRACE_VERSION);
            low = 1;
            int rc = ph_ps4_write_text(p, t);
            STAGE("own pool: %s has only %lld KB of FlexibleMemory left at frame %u -> no own pool from the next start on%s", g_title_id,
                  (long long)(f >> 10), g_flips, rc ? " (the mark could not be written)" : "");
        }
    }
    if (low == 1 && own_give_back(now)) low = 2;
}

static void *sfp_thread(void *arg)
{
    char fail[128];
    fail[0] = 0;
    if (sfp_open(fail, sizeof(fail))) return NULL;
    g_sfp.src = 0;   // no sysflex pool in this launch: poolbig and the plan strings as for physhm
    if (g_sfp.physhm_after) {   // the proven pool: the bb_np thread goes on as the physhm service
        snprintf(g_mem_plan_str, sizeof(g_mem_plan_str), "physhm");
        np_logf("MEMPLAN canvas where=physhm why=%s refused: %s", g_sfp.own ? "own" : "sysflex", fail);
        return np_thread(arg);
    }
    snprintf(g_mem_plan_str, sizeof(g_mem_plan_str), "none");
    np_logf("MEMPLAN canvas where=none why=%s refused: %s, no physhm pool", g_sfp.own ? "own" : "sysflex", fail);
    g_np.phase = NP_P_END;
    __atomic_store_n(&g_np.st, NP_FAILED, __ATOMIC_RELEASE);
    return NULL;
}
#else
static size_t sfp_avail(void) { return 0; }   /* no netpool build: no sysflex pool */
#endif /* VCFG_NETPOOL */
#endif /* MP_HOST_ONLY */
