// load_pause.h: the canvas work pool goes back to the game while it shows a loading screen (flag LOG_DIR/load_pause,
// a beta default). A level load is when a game asks for the most memory, and there is nothing worth generating then.
// The IO thread watches the loading detector (gv_loading_now) and runs the memory valve's own hibernation, only before
// the game's allocation fails instead of after it. Scanout buffers stay registered and mapped.
//
// Only DirectMemory is worth this: a pool in the netpool or in system flexible memory is not something the game can
// take. The canvas history and the present-copy buffer stay ours: the recovery has no path that makes them again.
// The part up to LP_CORE_ONLY has no SDK calls; host-tested by tools/tests/test_load_pause.py.
#pragma once
#include <stdint.h>
#include <stddef.h>

#define LP_LOAD_FLIPS    60u          // loading for so many flips in a row: a real loading screen, not a dark frame
#define LP_END_FLIPS     120u         // the game must be out of it for so long before the memory is taken again
#define LP_FIRST_FLIPS   (120u + 600u)   // INJECT_AFTER_FLIPS + 600: the steady mark of the beta defaults
#define LP_WAIT_FLIPS    600u         // after the load: no longer than this for the free memory to come back
#define LP_SETTLE_FLIPS  600u         // after the resume: a crash up to here is blamed on this item
#define LP_CHECK_FLIPS   15u          // flips between two looks at the free memory
#define LP_GAP_US        30000000ull  // at most one pause in 30 s
#define LP_MIN_BYTES     ((size_t)8u << 20)    // a smaller block is no help to a level load
#define LP_ENOUGH_BYTES  ((size_t)64u << 20)   // so much is free already: a release would only fragment the memory
#define LP_MARGIN_BYTES  ((size_t)32u << 20)   // MF_DM_MARGIN, what new blocks leave the game after its start

enum { LP_IDLE, LP_PAUSED, LP_ENDING, LP_SETTLING };
enum { LP_DO_NOTHING, LP_DO_PAUSE, LP_DO_HOLD, LP_DO_ENDED, LP_DO_CHECK, LP_DO_RESUME, LP_DO_DISARM };

typedef struct {
    int st;
    int loading, answered;     // in a load now; this load already had its answer (paused or skipped)
    uint32_t load_flip;        // the first flip of the load
    uint32_t mark_flip;        // ENDING: the first flip after it; SETTLING: the flip of the resume
    uint32_t check_flip;
    uint64_t pause_us;         // the last pause, 0 = none yet
} LpState;

// One step of the IO thread. gated = FG is still hibernating. The caller runs the returned action:
// DO_PAUSE (then lp_paused or lp_skipped), DO_HOLD (keep the recovery away), DO_ENDED (log it, keep holding),
// DO_CHECK (is there room? then lp_resumed, otherwise hold), DO_RESUME (waited long enough), DO_DISARM (no crash).
static inline int lp_step(LpState *s, uint64_t now_us, uint32_t flips, int loading, int gated)
{
    if (!loading) {
        s->loading = 0;
        s->answered = 0;
    } else if (!s->loading) {
        s->loading = 1;
        s->load_flip = flips;
    }
    switch (s->st) {
    case LP_PAUSED:
        if (!gated) { s->st = LP_SETTLING; s->mark_flip = flips; return LP_DO_NOTHING; }   // someone else lifted the gate
        if (loading) return LP_DO_HOLD;
        s->st = LP_ENDING;
        s->mark_flip = s->check_flip = flips;
        return LP_DO_ENDED;
    case LP_ENDING:
        if (!gated) { s->st = LP_SETTLING; s->mark_flip = flips; return LP_DO_NOTHING; }
        if (loading) { s->st = LP_PAUSED; return LP_DO_HOLD; }   // the next stage of the same load
        if (flips - s->mark_flip >= LP_WAIT_FLIPS) return LP_DO_RESUME;
        if (flips - s->mark_flip < LP_END_FLIPS || flips - s->check_flip < LP_CHECK_FLIPS) return LP_DO_HOLD;
        s->check_flip = flips;
        return LP_DO_CHECK;
    case LP_SETTLING:
        if (flips - s->mark_flip < LP_SETTLE_FLIPS) return LP_DO_NOTHING;
        s->st = LP_IDLE;
        return LP_DO_DISARM;
    default:
        if (!loading || s->answered || flips < LP_FIRST_FLIPS || flips - s->load_flip < LP_LOAD_FLIPS) return LP_DO_NOTHING;
        if (s->pause_us && now_us - s->pause_us < LP_GAP_US) return LP_DO_NOTHING;
        s->answered = 1;
        return LP_DO_PAUSE;
    }
}
static inline void lp_paused(LpState *s, uint64_t now_us) { s->st = LP_PAUSED; s->pause_us = now_us ? now_us : 1u; }
static inline void lp_resumed(LpState *s, uint32_t flips) { s->st = LP_SETTLING; s->mark_flip = flips; }

typedef struct {
    int fg_on, gated, mids_ok;   // FG runs; it hibernates already; the scanout buffers are there and ours to go on with
    int in_dm;                   // the work pool is a DirectMemory block of ours
    int has_pbuf;                // the present-copy buffer would go with the pool
    size_t work_sz, dm2m;        // the pool; the largest free 2 MB aligned range
} LpIn;
// NULL = release it, otherwise why not
static inline const char *lp_refuse(const LpIn *in)
{
    if (!in->fg_on) return "FG does not run";
    if (in->gated) return "the memory valve has paused FG already";
    if (!in->mids_ok) return "no display buffers of ours that outlive it";
    if (!in->in_dm) return "the work memory is not DirectMemory, the game could not use it";
    if (in->has_pbuf) return "the present-copy buffer would go with it";
    if (in->work_sz < LP_MIN_BYTES) return "the work memory is too small to help";
    if (in->dm2m >= LP_ENOUGH_BYTES) return "enough DirectMemory is free";
    return NULL;
}
// what must be free before the pool is taken again: the pool and a margin. A game that had less than the margin left
// before the pause gets that much, not more (it ran like that).
static inline size_t lp_room(size_t work_sz, size_t free_before)
{
    size_t m = free_before < LP_MARGIN_BYTES ? free_before : LP_MARGIN_BYTES;
    return ((work_sz + 0x1FFFFFu) & ~(size_t)0x1FFFFFu) + m;
}

// The pool lies between other blocks of ours, so its hole does not join the free memory (CUSA02010: 46 MB in one block
// before and after the release) and one block for both never comes. The hole itself and the margin beside it are as good.
static inline int lp_ready(size_t dm2m, size_t hole, size_t work_sz, size_t free_before)
{
    size_t m = free_before < LP_MARGIN_BYTES ? free_before : LP_MARGIN_BYTES;
    return dm2m >= lp_room(work_sz, free_before) || (work_sz && hole >= work_sz && dm2m >= m);
}

#ifndef LP_CORE_ONLY
static LpState g_ldp;
static size_t g_ldp_free_before;
static long g_ldp_phys;      // where the pool was

// The recovery (try_recover_hibernated_work_at) waits 180 flips from this stamp, so moving it along keeps FG paused.
// If the IO thread hangs, the recovery simply comes back by itself.
static void lp_hold(uint32_t flips) { __atomic_store_n(&g_hibernated_at_flip, flips, __ATOMIC_RELEASE); }
static void lp_release_hold(uint32_t flips)
{
    __atomic_store_n(&g_hibernated_at_flip, flips - 360u, __ATOMIC_RELEASE);
    lp_resumed(&g_ldp, flips);
}

static void lp_pause(uint64_t now_us, uint32_t flips)
{
    LpIn in;
    in.fg_on = g_inject_on == 8 && __atomic_load_n(&g_work, __ATOMIC_ACQUIRE) != NULL;
    in.gated = __atomic_load_n(&g_mem_hibernating, __ATOMIC_ACQUIRE);
#ifdef VCFG_NP_STATE_DEFINED
    in.mids_ok = g_mbuf_state == 1 && (g_pre_mem || g_np_mem);
    in.in_dm = g_pre_work && g_pre_work_phys >= 0 && !g_np_work;
#else
    in.mids_ok = g_mbuf_state == 1 && g_pre_mem;
    in.in_dm = g_pre_work && g_pre_work_phys >= 0;
#endif
    in.has_pbuf = g_pbuf != NULL;
    in.work_sz = g_pre_work_sz;
    in.dm2m = dm_avail(0x200000u);
    const char *no = lp_refuse(&in);
    if (no) {
        STAGE("load_pause: loading for %u flips at flip %u -> nothing released (%s; work=0x%zx dm2m=0x%zx)",
              LP_LOAD_FLIPS, flips, no, in.work_sz, in.dm2m);
        return;
    }
    g_ldp_phys = g_pre_work_phys;
    mem_arm(MEM_LOAD_PAUSE);
    if (!hibernate_work_dm(0, (long)sceKernelGetDirectMemorySize(), 0x10000u)) {   // FG is gated, the usual recovery lifts it
        mem_disarm(MEM_LOAD_PAUSE);
        STAGE("load_pause: loading for %u flips at flip %u -> the GPU or a submit is busy, nothing released, next try at "
              "the next load", LP_LOAD_FLIPS, flips);
        return;
    }
    __atomic_add_fetch(&g_lp_pauses, 1u, __ATOMIC_ACQ_REL);
    g_ldp_free_before = in.dm2m;
    lp_paused(&g_ldp, now_us);
    lp_hold(g_flips + g_vo_submit_flips);
    STAGE("load_pause: loading for %u flips at flip %u -> FG paused, freed the work pool (0x%zx DM, dm2m 0x%zx -> 0x%zx)",
          LP_LOAD_FLIPS, flips, in.work_sz, in.dm2m, dm_avail(0x200000u));
}

static void lp_io_tick(uint64_t now_us)   // IO thread
{
    if (!mem_on(MEM_LOAD_PAUSE)) return;
    uint32_t flips = g_flips + g_vo_submit_flips;
    switch (lp_step(&g_ldp, now_us, flips, gv_loading_now(), __atomic_load_n(&g_mem_hibernating, __ATOMIC_ACQUIRE))) {
    case LP_DO_PAUSE: lp_pause(now_us, flips); break;
    case LP_DO_ENDED:
        STAGE("load_pause: loading ended at flip %u -> resume pending (dm2m=0x%zx)", flips, dm_avail(0x200000u));
        /* fallthrough */
    case LP_DO_HOLD: lp_hold(flips); break;
    case LP_DO_CHECK: {
        size_t dm2m = dm_avail(0x200000u), sz = g_hibernated_work_sz;
        size_t hole = dm_avail_range(g_ldp_phys, g_ldp_phys + (long)sz, 0x10000u, NULL);
        if (!lp_ready(dm2m, hole, sz, g_ldp_free_before)) { lp_hold(flips); break; }
        STAGE("load_pause: resume at flip %u (dm2m=0x%zx, hole=0x%zx of 0x%zx)", flips, dm2m, hole, sz);
        lp_release_hold(flips);
        break;
    }
    case LP_DO_RESUME:
        STAGE("load_pause: resume at flip %u after %u flips without the margin (dm2m=0x%zx)", flips, LP_WAIT_FLIPS,
              dm_avail(0x200000u));
        lp_release_hold(flips);
        break;
    case LP_DO_DISARM:
        mem_disarm(MEM_LOAD_PAUSE);
        if (__atomic_load_n(&g_mem_hibernating, __ATOMIC_ACQUIRE)) {   // else every later start loses FG at its first load
            STAGE("load_pause: FG still waits for memory %u flips after the resume (dm2m=0x%zx): the game kept it, off for this title",
                  LP_SETTLE_FLIPS, dm_avail(0x200000u));
            mem_strike_kept(MEM_LOAD_PAUSE);
        }
        break;
    default: break;
    }
}
#endif
