#!/usr/bin/env python3
"""Real-C verification of the unified GPU budget governor (classic/source/canvas_live.h cv_gov_*).

Compiles the real C implementation of canvas_live.h (canvas_build + canvas_harvest + cv_gov_*) with clang and verifies:
  1. Native period inference from the flip stream: 30 fps (~33.37 ms) vs 60 fps (~16.68 ms) via p25.
  2. <= 1 s reaction (24 frames = 0.8 s at 30 fps, 0.4 s at 60 fps): the measurement of whose load it is starts;
     every step down {FULL -> LITE -> CHEAP -> OFF} after it is one window.
  3. Robustness: isolated 50 ms spikes (< 6/24 frames), > 100 ms asset stalls, cold frames, GPU reset!=0 copy-B
     frames, and CPU-bound frames with >= 5 ms WaitFlipDone GPU slack never trigger false step-downs.
  4. Exponential probe backoff (15 -> 30 -> 60 -> 120 -> 240 s) and cold-free gather <-> pcnet transitions.
  5. beta13: the measure is the share of late frames in the window (27 fps under vsync = 33/33/50 ms steps down, the
     median would not); a return to the vectors after a fallback / copy frame never changes the tier; on any tier a
     late window is answered by one window without FG (the game's own load -> the tier stays, then one tier up on
     trial; our cost -> one tier down, judged by its first window), repeated only after a doubling pause.
  6. Console FTRACE replay (standalone embedded F1/F2 slices + full beta9run/beta10run/beta11run logs when present):
     - F1 (CUSA00207, beta11): steps down at +0.83 s after pcnet turns on at 99.71 s (100.55 s vs 153.52 s in beta11).
     - F2 (CUSA08519, beta11): 0 false triggers at 30.0 flips/s (including 145.3..147.2 s where pcfps falsely fired).
  7. Console 2026-11-20 (13-17): no step down before it is measured that generation is the cause - the game late by
     itself stays on FULL; a real cost descends one measured tier at a time; no ping-pong when the load changes
     hands; the first measurement is not held back by the pause; an uncalibrated GPU-time estimate never steps.
"""
from __future__ import annotations
import json
import os
import pathlib
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = pathlib.Path(os.environ.get("VCFG_TEST_ROOT", str(HERE.parents[1]))).resolve()
SRC = ROOT / "classic" / "source"
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
OUT = pathlib.Path(os.environ.get("VCFG_TEST_OUT", str(ROOT / "build" / "tests" / "gpu_governor"))).resolve()
SCAN_DIR = pathlib.Path("E:/ngfg/port/scan")

sys.path.insert(0, str(HERE))
import test_keepvec as KV  # noqa: E402

C_TEST = r"""
#ifdef _WIN32
void *__stdcall VirtualAlloc(void *, size_t, uint32_t, uint32_t);
static uint8_t *fixed_alloc(uint64_t want, size_t n)
{
    void *p = VirtualAlloc((void *)(uintptr_t)want, n, 0x3000u, 0x04u);
    if (!p) p = VirtualAlloc(0, n, 0x3000u, 0x04u);
    ASSERT(p != 0);
    return (uint8_t *)p;
}
#else
#include <stdlib.h>
static uint8_t *fixed_alloc(uint64_t want, size_t n) { (void)want; uint8_t *p = calloc(1, n); ASSERT(p); return p; }
#endif

static uint8_t *egoflex;
static size_t flex_avail = 64u << 20;
static int sceKernelAvailableFlexibleMemorySize(size_t *out) { *out = flex_avail; return 0; }
static void *alloc_flex_gpu(size_t bytes, size_t align) { (void)bytes; (void)align; return egoflex; }

#define XCAM8_RSRC1 0x1111u
#define XCAM8_RSRC2 0x2222u
#define EGOMO_PYR_RSRC1 0x3101u
#define EGOMO_PYR_RSRC2 0x3102u
#define EGOMO_BM_RSRC1  0x3201u
#define EGOMO_BM_RSRC2  0x3202u
#define EGOMO_SOLVE_RSRC1 0x3301u
#define EGOMO_SOLVE_NWORDS 6144   /* c236tier.h copies it into the tier's work (ZCAM) */
#define EGOMO_SOLVE_RSRC2 0x3302u
#define EGOMO_VEC_RSRC1 0x3401u
#define EGOMO_VEC_RSRC2 0x3402u
#define EGOMO_REF_RSRC1 0x3501u
#define EGOMO_REF_RSRC2 0x3502u
static const uint32_t egomo_pyr_code[4] = { 1 }, egomo_bm_code[4] = { 2 }, egomo_solve_code[EGOMO_SOLVE_NWORDS] = { 3 },
                      egomo_vec_code[4] = { 4 }, egomo_ref_code[4] = { 5 };
static uint32_t g_xcam_off = 0;
int gv_cam_mv_on(void) { return 0; }
int gv_cam_mv_capture(uint32_t s, float h[16]) { (void)s; (void)h; return 0; }
void gv_cam_mv_confirm(int c) { (void)c; }
uint32_t gv_cam_mv_static(void) { return 0; }
static int ego_on = 0;
int gv_egomo_on(void) { return ego_on; }
void gv_egomo_fx_fy(float *fx, float *fy) { *fx = 1.3f; *fy = 2.3f; }
void gv_egomo_submit_samples(const void *s, uint32_t q) { (void)s; (void)q; }
void gv_egomo_confirm(int c) { (void)c; }
void gv_egomo_cpu_stats(uint32_t *a, uint32_t *m, uint32_t *n) { *a = 400u; *m = 500u; *n = 8u; }

#define CV_CAMMV 1
#define CV_EGOMO 1
"""

C_BODY = r"""
static uint32_t run_one(uint32_t dt_us, uint32_t gpu_us, uint32_t slack_us, float reset)
{
    sim_now += dt_us;
    fill_plausible_depth();
    uint32_t n = canvas_build(&dcb, B_ADDR, MID_ADDR, 1920, 8, seq % 4u, seq, dt_us, 1, 1, 15, tail);
    if (!n) { seq++; return 0u; }
    volatile uint64_t *t = (volatile uint64_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES + CV_STAMPS);
    /* Rate calibrated to 1000 ticks/ms -> 1 tick == 1 us! */
    uint64_t base = sim_now;
    for (unsigned i = 0; i <= cv_pend_count; i++) t[i] = base + (uint64_t)gpu_us * i / (cv_pend_count ? cv_pend_count : 1u);
    t[cv_pend_wait] = base + gpu_us / 2u;
    t[CV_COUNT + 1u] = t[cv_pend_wait] + slack_us;
    t[cv_pend_count] = base + gpu_us + slack_us;
    if (cv_ego_pend) {
        volatile uint64_t *es = (volatile uint64_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES + CV_EGO_STAMP);
        es[0] = base; es[1] = base + 10u;
    }
    float *st = (float *)(g_work + CV_GMV_STATS_OFFSET);
    for (unsigned j = 0; j < 64u; j++) {
        st[4 * j] = 0.02f; st[4 * j + 1] = 0.10f; st[4 * j + 2] = 2.0f; st[4 * j + 3] = 0.5f;
        st[512 + 4 * j + 1] = 0.10f;
    }
    *(float *)(g_work + CV_RESET_OFFSET) = reset;
    *cv_label = seq;
    canvas_harvest();
    seq++;
    return n;
}

/* A cost model per tier: the period of a frame with generation on FULL / LITE / CHEAP and without it (OFF), and how
   many frames of every 24 are 50 ms hitches there. run_cost() picks the period of the tier the frame is built on and
   counts what the governor did: frames without FG, measurements (and the shortest gap between two), tier changes,
   late frames, the first frame on LITE / CHEAP and whether LITE was reached before any measurement */
static uint32_t gc_dt[4], gc_hitch[4], gc_i;
static uint64_t gs_frames, gs_off, gs_meas, gs_changes, gs_late, gs_lite_at, gs_cheap_at, gs_meas_gap, gs_last_meas, gs_trig;
static uint32_t gs_seen, gs_lite_unmeasured;
static void gov_cost(uint32_t full, uint32_t lite, uint32_t cheap, uint32_t off)
{
    gc_dt[0] = full; gc_dt[1] = lite; gc_dt[2] = cheap; gc_dt[3] = off;
    gc_hitch[0] = gc_hitch[1] = gc_hitch[2] = gc_hitch[3] = 0u;
}
static void gs_clear(void)
{
    gs_frames = gs_off = gs_meas = gs_changes = gs_late = gs_lite_at = gs_cheap_at = gs_last_meas = gs_trig = 0ull;
    gs_meas_gap = ~0ull; gs_seen = 1u << cv_gov_tier; gs_lite_unmeasured = 0u;
}
static uint32_t run_cost(void)
{
    static const uint32_t gpu_by_tier[4] = { 5500u, 2800u, 1500u, 0u };
    uint32_t t = cv_gov_tier, m0 = cv_gov_meas, dt = (gc_i++ % 24u) < gc_hitch[t] ? 50050u : gc_dt[t];
    uint32_t n = run_one(dt, gpu_by_tier[t], 10u, 0.f);
    gs_frames++;
    if (t == CV_GOV_OFF) gs_off++;
    if (dt > 2u * CV_GOV_VB_US + (CV_GOV_VB_US >> 3)) gs_late++;
    if (!m0 && cv_gov_meas) {
        if (gs_meas && sim_now - gs_last_meas < gs_meas_gap) gs_meas_gap = sim_now - gs_last_meas;
        gs_meas++; gs_last_meas = sim_now;
    }
    if (cv_gov_tier != t && !gs_changes++) gs_trig = gs_frames;   /* the first reaction to the load */
    if (cv_gov_tier == CV_GOV_LITE && !gs_lite_at) { gs_lite_at = gs_frames; if (!gs_meas) gs_lite_unmeasured = 1u; }
    if (cv_gov_tier == CV_GOV_CHEAP && !gs_cheap_at) gs_cheap_at = gs_frames;
    gs_seen |= 1u << cv_gov_tier;
    return n;
}
static void run_cost_for(uint64_t us) { uint64_t t0 = sim_now; while (sim_now - t0 < us) run_cost(); }

static void arm_std_mv(void)
{
    reset_session("01.32", 0);
    strcpy(g_title, "CUSA08519"); strcpy(g_title_id, "CUSA08519");
    arm_z_direct();
    g_scan.nrt = 1u; g_scan.draws = 1200u;
    memset(&g_scan.rt[0], 0, sizeof(g_scan.rt[0]));
    g_scan.rt[0].base = AV_MAIN; g_scan.rt[0].w = 1920u; g_scan.rt[0].h = 1080u;
    g_scan.rt[0].d.fmt = 5u; g_scan.rt[0].d.num = 7u; g_scan.rt[0].d.pitch = 1920u;
    g_scan.rt[0].d.alloc_h = 1088u; g_scan.rt[0].d.tile = 14u;
    g_scan.rt[0].draws = g_scan.rt[0].zdraws = 600u; g_scan.rt[0].flags = 0x501u;
    g_scan.rt[0].slot_mask = 1u; g_scan.rt[0].samp_ps = 2u;
    P.scans++;
    mv_collect(&g_scan);
    mvfg_pick();
    ASSERT(V.ok && !V.wide);
    for (int i = 0; i < 95; i++) run_one(33367u, 5300u, 8000u, 0.f);
    ASSERT(gv_mvfg_trusted(V.gen) && cv_rate >= 950u && cv_rate <= 1050u && cv_gov_tier == CV_GOV_FULL);
}

static void arm_ownflow(void)
{
    reset_session("01.00", 0);
    strcpy(g_title, "CUSA05571"); strcpy(g_title_id, "CUSA05571");
    arm_z_direct();
    V.ok = 0;   /* pure own-flow: no game motion vectors */
    for (int i = 0; i < 95; i++) run_one(33367u, 5500u, 6000u, 0.f);
    ASSERT(cv_rate >= 950u && cv_rate <= 1050u && cv_gov_tier == CV_GOV_FULL);
    ASSERT(cv_pend_order == NULL && cv_pend_count == CV_BASE_COUNT && cv_pend_wait == CV_WAIT_PASS);
}

static uint32_t count_pm4_dispatches(const uint32_t *p, uint32_t words)
{
    uint32_t disp = 0u, k = 0u;
    while (k < words) {
        uint32_t hdr = p[k];
        ASSERT((hdr >> 30) == 3u);
        uint32_t op = (hdr >> 8) & 0xFFu, cnt = ((hdr >> 16) & 0x3FFFu) + 1u;
        if (op == 0x15u) disp++;
        k += 1u + cnt;
    }
    ASSERT(k == words);
    return disp;
}

/* Embedded real FTRACE dh_us slices from beta11run:
   1) F1 CUSA00207 right at seq=2693 (99.71 s, pcnet vq on): first 30 frames (99.71..100.77 s) */
static const uint32_t f1_pcnet_open[] = {
    35682, 36235, 34574, 35800, 36405, 35293, 34552, 36110, 35420, 34910, 36512, 35108,
    34620, 35980, 36310, 35210, 34490, 35770, 36190, 35050, 34880, 35600, 36020, 35310,
    33780, 34197, 33557, 33610, 33890, 33420
};
/* 2) F2 CUSA08519 at 145.3..147.2 s (STAT gnm: 30.0 flips/s, right where beta11 pcfps falsely fired!) */
static const uint32_t f2_steady_30[] = {
    33129, 32458, 33512, 33193, 33371, 33387, 33275, 33490, 33243, 33392, 33536, 33315,
    33418, 33398, 33380, 33372, 33253, 33330, 33584, 33310, 33532, 33373, 33348, 33410,
    33303, 33517, 33224, 33360, 33400, 33355, 33006, 33395, 33689, 33468, 33283, 33366,
    33675, 32796, 33609, 33469, 33026, 33378, 33676, 33325, 33515, 33370, 33244, 33411
};

int main(int argc, char **argv)
{
    work = fixed_alloc(0x3000000000ull, CV_POOL_BYTES);
    gpu = fixed_alloc(0x3100000000ull, GPU_SZ);
    ctl = fixed_alloc(0x3200000000ull, 0x20000u);
    egoflex = fixed_alloc(0x3300000000ull, 0x180000u);
    g_gpu = gpu; g_work = work; g_pre_work = work;
    tail[0] = PKT3(0x10, 63, 0);

    /* Optional CLI replay mode: governor_bin --stdin -> reads FTRACE rows from stdin */
    if (argc == 2) {
        extern int scanf(const char *, ...);
        arm_std_mv();
        cv_gov_reset();
        unsigned t_ms = 0, dt = 0, gpu_u = 0, slk_u = 0, copy = 0;
        uint32_t prev_tier = cv_gov_tier, prev_bound = cv_gov_bound;
        while (scanf("%u %u %u %u %u", &t_ms, &dt, &gpu_u, &slk_u, &copy) == 5) {
            sim_now = (uint64_t)t_ms * 1000ull;
            if (!copy) cv_gov_sample(sim_now, dt, gpu_u, slk_u);
            if (cv_gov_tier != prev_tier || cv_gov_bound != prev_bound) {
                printf("EV %u tier=%u->%u bound=%u\n", t_ms, prev_tier, cv_gov_tier, cv_gov_bound);
                prev_tier = cv_gov_tier; prev_bound = cv_gov_bound;
            }
        }
        return 0;
    }

    /* 1. Embedded F1 CUSA00207 pcnet opening: the first late window starts the measurement within the first 24 frames
       (~0.85 s, the bound the blind step had); without generation the title runs 33.4 ms as before pcnet turned on ->
       our cost: LITE one window without FG later (was: LITE at once, no measurement) */
    fs_reset();
    arm_std_mv();
    ASSERT(cv_pend_order == cv_pc_order && cv_gov_tier == CV_GOV_FULL);
    uint64_t t0 = sim_now;
    uint64_t down_us = 0, meas_us = 0;
    for (unsigned i = 0; i < sizeof(f1_pcnet_open) / sizeof(f1_pcnet_open[0]); i++) {
        run_one(cv_gov_tier == CV_GOV_OFF ? 33367u : f1_pcnet_open[i], 5500u, 5u, 0.f);
        if (cv_gov_meas && !meas_us) meas_us = sim_now - t0;
    }
    ASSERT(meas_us > 0 && meas_us <= 1000000ull);   /* <= 1.0 s reaction: the measurement starts */
    { int k = 0; while (cv_gov_meas) { ASSERT(++k <= 24); run_one(33367u, 5500u, 5u, 0.f); } }
    down_us = sim_now - t0;
    ASSERT(cv_gov_tier == CV_GOV_LITE && down_us <= 1000000ull + 24u * 33367u);
    ASSERT(run_one(33367u, 2800u, 5u, 0.f) > 0u && cv_pend_order == cv_mv_order);

    /* 2. Embedded F2 CUSA08519 30.0 flips/s window + preceding CPU-slack / copy-B frames: NEVER fires */
    canvas_forget_pool();
    arm_std_mv();
    /* CPU-bound frames with >= 5 ms WaitFlipDone slack do NOT step down */
    for (int i = 0; i < 30; i++) run_one(37400u, 5300u, 8500u, 0.f);
    ASSERT(cv_gov_tier == CV_GOV_FULL && cv_pend_order == cv_pc_order);
    /* Copy-B static loading frames (reset = 1.f) do NOT step down */
    for (int i = 0; i < 60; i++) run_one(38500u, 2900u, 10000u, 1.f);
    ASSERT(cv_gov_tier == CV_GOV_FULL && cv_pend_order == cv_pc_order);
    /* Steady 30.0 flips/s FTRACE slice: stays FULL */
    for (unsigned i = 0; i < sizeof(f2_steady_30) / sizeof(f2_steady_30[0]); i++)
        run_one(f2_steady_30[i], 5400u, 9000u, 0.f);
    ASSERT(cv_gov_tier == CV_GOV_FULL && cv_pend_order == cv_pc_order);

    /* 3. 60 fps native title inference (16.68 ms) -> FULL -> LITE -> CHEAP -> OFF -> probe recovery */
    canvas_forget_pool();
    arm_std_mv();
    for (int i = 0; i < 24; i++) run_one(16683u, 1800u, 2000u, 0.f);
    ASSERT(cv_gov_is60 == 1u && cv_gov_tier == CV_GOV_FULL);
    /* Isolated 50 ms & 120 ms spikes on 60 fps do NOT step down */
    for (int i = 0; i < 4; i++) {
        run_one(50000u, 5200u, 10u, 0.f);
        run_one(120000u, 5200u, 10u, 0.f);
        for (int j = 0; j < 5; j++) run_one(16683u, 5200u, 1000u, 0.f);
    }
    ASSERT(cv_gov_tier == CV_GOV_FULL);
    /* Sustained 20.5 ms on FULL (5.2 ms GPU pushed 60 fps down to 48.8 fps), 19.5 ms on LITE, 19.2 ms on CHEAP, on time
       without FG: FULL is measured -> our cost; LITE and CHEAP are each judged by their first window against that window
       without FG -> 3 (OFF, passthrough!). Was: blind steps 0 -> 1 -> 2 -> 3, one per window; now one window without
       FG first, then the same one step per window */
    gov_cost(20500u, 19500u, 19200u, 16683u);
    gs_clear();
    { int k = 0; while (cv_gov_tier != CV_GOV_OFF || cv_gov_meas) { ASSERT(++k <= 4 * 24); run_cost(); } }
    ASSERT(cv_gov_tier == CV_GOV_OFF && cv_gov_bound == 2u && gs_meas == 1u && (gs_seen & 6u) == 6u);
    /* On CV_GOV_OFF, canvas_build returns 0 (zero GPU cost!), then probes 3 -> 2 after 15 s of healthy 16.68 ms */
    ASSERT(run_one(16683u, 1800u, 2000u, 0.f) == 0u);
    sim_now += 16000000ull;
    for (int i = 0; i < 72; i++) run_one(16683u, 1800u, 2000u, 0.f);
    ASSERT(cv_gov_tier == CV_GOV_CHEAP);
    ASSERT(run_one(16683u, 1800u, 2000u, 0.f) > 0u);

    /* 4. gpu_busy_skips saturation: 4 consecutive busy skips step down immediately */
    canvas_forget_pool();
    arm_std_mv();
    fill_plausible_depth();
    ASSERT(canvas_build(&dcb, B_ADDR, MID_ADDR, 1920, 8, seq % 4u, seq, 33367u, 1, 1, 15, tail) > 0u);
    /* Leave *cv_label != seq so GPU is still busy across 4 flips */
    for (int k = 1; k <= 4; k++) {
        sim_now += 33367u;
        ASSERT(canvas_build(&dcb, B_ADDR, MID_ADDR, 1920, 8, (seq + k) % 4u, seq + k, 33367u, 1, 1, 15, tail) == 0u);
    }
    ASSERT(cv_gov_tier == CV_GOV_LITE);
    *cv_label = seq;
    seq += 5u;

    /* 5. beta12 D2: vsync 33.3 / 33.3 / 50 ms (27 fps): a third of the frames is late, the median stays 33.3 ms */
    canvas_forget_pool();
    arm_std_mv();
    /* the late share starts the measurement (was: the step to LITE); on time without FG -> our cost -> LITE */
    { int i = 0; while (!cv_gov_meas) { ASSERT(i < 24); run_one(i % 3 == 2 ? 50050u : 33367u, 5600u, 10u, 0.f); i++; } }
    ASSERT(cv_gov_meas_tier == CV_GOV_FULL);
    { int k = 0; while (cv_gov_meas) { ASSERT(++k <= 24); run_one(33367u, 5600u, 10u, 0.f); } }
    ASSERT(cv_gov_tier == CV_GOV_LITE);
    /* one 50 ms and one 100 ms hitch every 2 s at 30 fps: no step */
    canvas_forget_pool();
    arm_std_mv();
    for (int i = 0; i < 240; i++) run_one(i % 60 == 20 ? 50050u : i % 60 == 40 ? 100000u : 33367u, 5600u, 10u, 0.f);
    ASSERT(cv_gov_tier == CV_GOV_FULL);

    /* 6. beta12 D1: a copy frame and the return to the vectors after it do not change the tier */
    canvas_forget_pool();
    arm_std_mv();
    /* LITE is reached by a measurement now (our cost: on time without FG), not by a blind step */
    { int i = 0; while (!cv_gov_meas) { ASSERT(++i <= 24); run_one(42000u, 5600u, 10u, 0.f); } }
    { int k = 0; while (cv_gov_meas) { ASSERT(++k <= 24); run_one(33367u, 2000u, 10u, 0.f); } }
    ASSERT(cv_gov_tier == CV_GOV_LITE && cv_gov_trial == 2u);
    run_one(33367u, 2000u, 10u, 1.f);
    for (int i = 0; i < 6; i++) run_one(33367u, 2000u, 10u, 0.f);
    ASSERT(cv_gov_tier == CV_GOV_LITE && cv_pend_order == cv_mv_order);

    /* 7. beta12 D3: late on the cheapest tier (where gpu_busy skips or an earlier verdict left it) -> one window
       without FG measures whose load it is. Starts from a fresh session on CHEAP: the blind steps that used to bring it
       there are gone */
#define RUN_UNTIL(cond, dt, max) do { int k_ = 0; while (!(cond)) { ASSERT(++k_ <= (max)); run_one((dt), 2100u, 10u, 0.f); } } while (0)
    canvas_forget_pool();
    arm_std_mv();
    (void)cv_gov_down(CV_GOV_CHEAP, sim_now);   /* the step the gpu_busy rule takes */
    RUN_UNTIL(cv_gov_tier == CV_GOV_OFF && cv_gov_meas == 1u, 42000u, 30);
    {
        int k = 0;
        while (cv_gov_meas) {   /* real frames only while it measures; late without us too: the game */
            ASSERT(++k <= 24);
            uint32_t r = run_one(42000u, 2100u, 10u, 0.f);
            ASSERT(r == 0u || !cv_gov_meas);
        }
        /* the cheapest tier adds nothing measurable: the game's own load; the tier is checked by its own full window
           (was: LITE at once), then one tier up is tried (not full at once) */
        ASSERT(k == 24 && cv_gov_tier == CV_GOV_CHEAP && cv_gov_bound == 1u && cv_gov_trial == 3u);
        for (int i = 0; i < 24; i++) run_one(42000u, 2100u, 10u, 0.f);
        ASSERT(cv_gov_tier == CV_GOV_LITE && cv_gov_bound == 1u && cv_gov_trial == 1u);
    }
    for (int i = 0; i < 72; i++) run_one(42000u, 5600u, 10u, 0.f);
    ASSERT(cv_gov_tier == CV_GOV_LITE && cv_gov_bound == 1u);                  /* no steps while it is the game */
    for (int i = 0; i < 30; i++) run_one(33367u, 5600u, 10u, 0.f);
    ASSERT(cv_gov_tier == CV_GOV_LITE && cv_gov_bound == 0u);                  /* recovered */
    /* late again inside the pause: LITE was measured as adding nothing a few seconds ago - presumed the game's own
       load, no step (was: a blind step to CHEAP, the 02:36:06 case of the console log 2026-11-20) */
    RUN_UNTIL(cv_gov_bound == 3u, 42000u, 60);
    ASSERT(cv_gov_tier == CV_GOV_LITE);
    for (int i = 0; i < 48; i++) run_one(42000u, 2100u, 10u, 0.f);
    ASSERT(cv_gov_tier == CV_GOV_LITE && !cv_gov_meas);  /* the next measurement waits: 15 s gap, here the 30 s pause */
    sim_now += 31000000ull;
    RUN_UNTIL(cv_gov_tier == CV_GOV_OFF && cv_gov_meas == 1u, 42000u, 30);
    ASSERT(cv_gov_meas_tier == CV_GOV_LITE);
    {
        int k = 0;
        while (cv_gov_meas) { ASSERT(++k <= 24); run_one(33367u, 2100u, 10u, 0.f); }   /* on time without us */
        /* our cost on LITE: CHEAP, judged by its first window (was: measured on CHEAP, bound 2 at once) */
        ASSERT(k == 24 && cv_gov_tier == CV_GOV_CHEAP && cv_gov_bound == 0u && cv_gov_trial == 2u);
    }
    for (int i = 0; i < 72; i++) run_one(42000u, 2100u, 10u, 0.f);
    ASSERT(cv_gov_tier == CV_GOV_CHEAP && cv_gov_bound == 2u && !cv_gov_meas); /* a 30 fps title is never switched off */
    /* review 5: "our cost" is measured again too while the game stays late. The load has moved to the game (late
       without us, generation adds nothing): the verdict changes; the tier is checked by its own window, then the tier
       above is tried */
    sim_now += 61000000ull;
    RUN_UNTIL(cv_gov_tier == CV_GOV_OFF && cv_gov_meas == 1u, 42000u, 30);
    { int k = 0; while (cv_gov_meas) { ASSERT(++k <= 24); run_one(42000u, 2100u, 10u, 0.f); } }
    ASSERT(cv_gov_tier == CV_GOV_CHEAP && cv_gov_bound == 1u && cv_gov_trial == 3u && cv_gov_base == 42000u);
    for (int i = 0; i < 24; i++) run_one(42000u, 2100u, 10u, 0.f);
    ASSERT(cv_gov_tier == CV_GOV_LITE && cv_gov_bound == 1u && cv_gov_trial == 1u && cv_gov_base == 42000u);
    for (int i = 0; i < 30; i++) run_one(42000u, 2100u, 10u, 0.f);              /* the trial window: adds nothing */
    ASSERT(cv_gov_tier == CV_GOV_LITE && cv_gov_bound == 1u && !cv_gov_trial);

    /* 8. beta13 CUSA08519: "the game's own load" is measured again while the game stays late; on time without us
       then -> our cost at full quality: one tier down, the normal steps again */
    canvas_forget_pool();
    arm_std_mv();
    /* the first measurement is on FULL now and keeps it (was: blind steps to CHEAP, measured there, LITE on trial) */
    RUN_UNTIL(cv_gov_tier == CV_GOV_OFF && cv_gov_meas == 1u, 42000u, 90);
    ASSERT(cv_gov_meas_tier == CV_GOV_FULL);
    { int k = 0; while (cv_gov_meas) { ASSERT(++k <= 24); run_one(42000u, 2100u, 10u, 0.f); } }
    ASSERT(cv_gov_tier == CV_GOV_FULL && cv_gov_bound == 1u);
    for (int i = 0; i < 120; i++) run_one(42000u, 5600u, 10u, 0.f);
    ASSERT(cv_gov_tier == CV_GOV_FULL && cv_gov_bound == 1u && !cv_gov_meas);   /* the pause (30 s) is not over */
    sim_now += 31000000ull;
    RUN_UNTIL(cv_gov_tier == CV_GOV_OFF && cv_gov_meas == 1u, 42000u, 30);
    ASSERT(cv_gov_meas_tier == CV_GOV_FULL);
    { int k = 0; while (cv_gov_meas) { ASSERT(++k <= 24); run_one(33367u, 2100u, 10u, 0.f); } }
    /* our cost at full quality: one tier down, judged by its first window (was: CHEAP, from LITE) */
    ASSERT(cv_gov_tier == CV_GOV_LITE && cv_gov_bound == 0u && cv_gov_trial == 2u);
    sim_now += 61000000ull;                                                     /* late without us again: the game */
    RUN_UNTIL(cv_gov_tier == CV_GOV_OFF && cv_gov_meas == 1u, 42000u, 90);
    { int k = 0; while (cv_gov_meas) { ASSERT(++k <= 24); run_one(42000u, 2100u, 10u, 0.f); } }
    ASSERT(cv_gov_tier == CV_GOV_CHEAP && cv_gov_bound == 1u && cv_gov_trial == 3u);
    for (int i = 0; i < 24; i++) run_one(42000u, 2100u, 10u, 0.f);            /* CHEAP checked by its own window */
    ASSERT(cv_gov_tier == CV_GOV_LITE && cv_gov_bound == 1u && cv_gov_trial == 1u);
    /* the tier on trial makes the frames 4 ms later than without generation: its first full window sends it back,
       no second window without generation and no minutes on the dear tier */
    { int k = 0; while (cv_gov_trial) { ASSERT(++k <= 30); run_one(46000u, 5600u, 10u, 0.f); } }
    ASSERT(cv_gov_tier == CV_GOV_CHEAP && cv_gov_bound == 1u && !cv_gov_meas);

    /* 9. review 4: the game is late on its own (36 ms) and generation adds 9 ms on top (45 ms): late 24/24 both
       with and without it, but the medians differ by more than the lateness tolerance -> our cost, down to the
       cheapest tier, which stays (the count of late frames alone said "the game" and put full quality back). Was:
       measured on CHEAP after blind steps; now measured on FULL, LITE and CHEAP judged by their first windows */
    canvas_forget_pool();
    arm_std_mv();
    RUN_UNTIL(cv_gov_tier == CV_GOV_OFF && cv_gov_meas == 1u, 45000u, 90);
    ASSERT(cv_gov_meas_tier == CV_GOV_FULL);
    { int k = 0; while (cv_gov_meas) { ASSERT(++k <= 24); run_one(36000u, 2100u, 10u, 0.f); } }
    { int k = 0; while (cv_gov_trial) { ASSERT(++k <= 4 * 24); run_one(45000u, 2100u, 10u, 0.f); } }
    ASSERT(cv_gov_tier == CV_GOV_CHEAP && cv_gov_bound == 2u && !cv_gov_meas);
    /* 9b. the same, but the late window that starts the measurement holds only 5 late frames among on-time ones (low
       slack before it): its median is on time, so the measurement alone says "the game"; the tier's own full window
       (checked after it) sees the 9 ms and steps down - no second window without FG */
    canvas_forget_pool();
    arm_std_mv();
    for (int i = 0; i < 24; i++) run_one(33367u, 5500u, 10u, 0.f);
    { int i = 0; while (!cv_gov_meas) { ASSERT(++i <= 5); run_one(45000u, 5500u, 10u, 0.f); } }
    ASSERT(cv_gov_meas_late == 5u && cv_gov_meas_med == 33367u);
    { int k = 0; while (cv_gov_meas) { ASSERT(++k <= 24); run_one(36000u, 2100u, 10u, 0.f); } }
    ASSERT(cv_gov_tier == CV_GOV_FULL && cv_gov_trial == 3u && cv_gov_bound == 1u);
    for (int i = 0; i < 24; i++) run_one(45000u, 5500u, 10u, 0.f);
    ASSERT(cv_gov_tier == CV_GOV_LITE && cv_gov_trial == 2u && !cv_gov_meas);

    /* 10. review: the game's own rate changes while the window without generation is collected (a 60 fps scene):
       the measurement is cancelled and the tier it started from works again - not off until the rate settles, and no
       verdict from periods of two rates */
    canvas_forget_pool();
    arm_std_mv();
    RUN_UNTIL(cv_gov_tier == CV_GOV_OFF && cv_gov_meas == 1u, 36700u, 90);
    for (int i = 0; i < 24; i++) run_one(16683u, 2100u, 10u, 0.f);
    /* back on the tier it started from: FULL now (was CHEAP: the measurement started there after blind steps) */
    ASSERT(!cv_gov_meas && cv_gov_tier == CV_GOV_FULL && cv_gov_is60 == 1u && cv_gov_bound == 0u);

    /* 11. review: one list of tiers for every step down. pc-lite has full and off only; a 30 fps title on the normal
       path is never switched off; a 60 fps game is */
    {
        int lite0 = g_cv_lite; uint32_t is60_0 = cv_gov_is60;
        g_cv_lite = 3; cv_gov_is60 = 0u;
        ASSERT(cv_gov_cheaper(CV_GOV_FULL) == CV_GOV_OFF && cv_gov_cheaper(CV_GOV_OFF) == CV_GOV_OFF);
        g_cv_lite = 0;
        ASSERT(cv_gov_cheaper(CV_GOV_FULL) == CV_GOV_LITE && cv_gov_cheaper(CV_GOV_LITE) == CV_GOV_CHEAP);
        ASSERT(cv_gov_cheaper(CV_GOV_CHEAP) == CV_GOV_CHEAP);
        cv_gov_is60 = 1u;
        ASSERT(cv_gov_cheaper(CV_GOV_CHEAP) == CV_GOV_OFF);
        g_cv_lite = lite0; cv_gov_is60 = is60_0;
    }

    /* 12. review (beta 15): a trial ends when the tier is stepped down from outside it (gpu_busy) or when the motion
       source of the frames changes - its window must not judge another tier or another source */
    {
        cv_gov_tier = CV_GOV_LITE; cv_gov_trial = 1u; cv_gov_trial_from = CV_GOV_CHEAP; cv_gov_base = 36000u;
        (void)cv_gov_down(CV_GOV_CHEAP, sim_now);
        ASSERT(!cv_gov_trial && cv_gov_tier == CV_GOV_CHEAP);
        cv_gov_tier = CV_GOV_LITE; cv_gov_trial = 1u; cv_gov_trial_from = CV_GOV_CHEAP;
        cv_gov_route(cv_gov_route_id);                       /* the same source: the trial goes on */
        ASSERT(cv_gov_trial == 1u && cv_gov_tier == CV_GOV_LITE);
        cv_gov_route(cv_gov_route_id ^ 1u);                  /* another source: back to the tier it started from */
        ASSERT(!cv_gov_trial && cv_gov_tier == CV_GOV_CHEAP);
        cv_gov_route(cv_gov_route_id ^ 1u);
    }

    /* 13. Console 2026-11-20 (klog-20261120 lines 1311-1414): the game itself is late, 42 ms with generation and
       41.8 ms without it. The first late window is measured on the tier it is on - FULL - at once (the pause does not
       hold back the first measurement), and the verdict keeps FULL: LITE and CHEAP never run. While the game stays
       late the measurement repeats only with the doubling pause (>= 30 s apart) */
    canvas_forget_pool();
    arm_std_mv();
    ASSERT(!cv_gov_meas_t && !cv_gov_meas);
    gov_cost(42000u, 42000u, 42000u, 41800u);
    gs_clear();
    while (!cv_gov_meas) { ASSERT(gs_frames < 24u && cv_gov_tier == CV_GOV_FULL); run_cost(); }
    ASSERT(cv_gov_meas_tier == CV_GOV_FULL && gs_trig == gs_frames);
    while (cv_gov_meas) { ASSERT(gs_off < 24u); run_cost(); }
    ASSERT(gs_off == 24u && cv_gov_tier == CV_GOV_FULL && cv_gov_bound == 1u && !(gs_seen & 6u));
    run_cost_for(300000000ull);
    ASSERT(cv_gov_tier == CV_GOV_FULL && !(gs_seen & 6u) && gs_meas <= 4u && gs_meas_gap >= 30000000ull);
    printf("gov 13: the game late by itself on FULL: measured on FULL at its first late window, FULL kept; %llu measurements "
           "in 300 s (%llu frames without FG), LITE/CHEAP never\n", gs_meas, gs_off);
    /* the game recovers; later windows with 5/24 late frames (02:36:06 in the same log: LITE -> CHEAP at 5/24) come
       within the pause after the last measurement: the measured "game's own load" holds - no step. (After the fix:
       a presumed verdict that stays late one more window is measured, >= 15 s after the last measurement) */
    gov_cost(33367u, 33367u, 33367u, 33367u);
    for (int i = 0; i < 60; i++) run_cost();
    ASSERT(cv_gov_tier == CV_GOV_FULL && cv_gov_bound == 0u);
    gs_clear();
    gc_hitch[0] = gc_hitch[1] = gc_hitch[2] = gc_hitch[3] = 5u;
    for (int i = 0; i < 24; i++) run_cost();
    ASSERT(cv_gov_tier == CV_GOV_FULL && !gs_meas && cv_gov_bound == 3u && !(gs_seen & 6u));
    for (int i = 0; i < 96; i++) run_cost();
    ASSERT(cv_gov_tier == CV_GOV_FULL && gs_meas == 1u && cv_gov_bound == 1u && !(gs_seen & 6u));

    /* 13b. 5/24 late with generation and 3/24 (the game's own hitches) without it: two frames are noise, not a measured
       cost - FULL stays (the old rule "on time without FG" took 3/24 for on time) */
    canvas_forget_pool();
    arm_std_mv();
    gov_cost(33367u, 33367u, 33367u, 33367u);
    gc_hitch[0] = gc_hitch[1] = gc_hitch[2] = 5u; gc_hitch[3] = 3u;
    gs_clear();
    for (int i = 0; i < 96; i++) run_cost();
    ASSERT(gs_meas == 1u && cv_gov_tier == CV_GOV_FULL && cv_gov_bound == 1u && !(gs_seen & 6u));

    /* 14. Generation really costs the game its period: 42 ms on FULL, 38 ms on LITE, 33.4 ms on CHEAP and without
       generation. FULL is measured (one window without FG) -> our cost -> LITE, judged by its first full window against
       the period without FG just measured -> our cost -> CHEAP; no second window without FG. Before: LITE after 24
       frames and CHEAP after 48 with no measurement at all */
    canvas_forget_pool();
    arm_std_mv();
    gov_cost(42000u, 38000u, 33367u, 33367u);
    gs_clear();
    while (cv_gov_tier != CV_GOV_CHEAP) { ASSERT(gs_frames < 200u); run_cost(); }
    printf("gov 14: our cost on FULL and LITE: first reaction at frame %llu, LITE %llu and CHEAP %llu frames after it "
           "(%llu frames without FG, %llu late frames)\n", gs_trig, gs_lite_at - gs_trig, gs_cheap_at - gs_trig, gs_off,
           gs_late);
    ASSERT(!gs_lite_unmeasured && gs_meas == 1u && gs_off == 24u);
    ASSERT(gs_trig <= 24u && gs_lite_at - gs_trig == 24u && gs_cheap_at - gs_trig == 48u);
    for (int i = 0; i < 300; i++) run_cost();
    ASSERT(cv_gov_tier == CV_GOV_CHEAP && gs_meas == 1u && gs_changes == 3u);
    /* 14b. only FULL is too dear: LITE after the one measurement, kept (its first window is on time), never CHEAP */
    canvas_forget_pool();
    arm_std_mv();
    gov_cost(42000u, 33367u, 33367u, 33367u);
    gs_clear();
    for (int i = 0; i < 400; i++) run_cost();
    ASSERT(cv_gov_tier == CV_GOV_LITE && gs_meas == 1u && !(gs_seen & 4u) && gs_lite_at - gs_trig == 24u &&
           !gs_lite_unmeasured);

    /* 15. No ping-pong: for 10 minutes the load changes hands every 20 s - our cost on FULL only (LITE fits), the game's
       own load (42 ms on every tier and 41.8 ms without FG), calm. CHEAP is never needed and never runs; two windows
       without FG are never closer than 15 s; at most one measurement per change of the load, bounded tier changes */
    canvas_forget_pool();
    arm_std_mv();
    gs_clear();
    {
        uint64_t late_ours = 0ull;
        for (int c = 0; c < 10; c++) {
            uint64_t l0 = gs_late;
            gov_cost(42000u, 33367u, 33367u, 33367u); run_cost_for(20000000ull);
            late_ours += gs_late - l0;
            gov_cost(42000u, 42000u, 42000u, 41800u); run_cost_for(20000000ull);
            gov_cost(33367u, 33367u, 33367u, 33367u); run_cost_for(20000000ull);
        }
        printf("gov 15: 10 min, load changing hands every 20 s: %llu measurements (shortest gap %.1f s), %llu frames "
               "without FG, %llu tier changes, %llu late frames in the 10 phases of our cost\n", gs_meas,
               (double)gs_meas_gap / 1e6, gs_off, gs_changes, late_ours);
        ASSERT(!(gs_seen & 4u) && gs_meas_gap >= 15000000ull && gs_meas <= 21u && gs_changes <= 80u);
        ASSERT(late_ours <= 10u * 72u);
    }

    /* 16. Before the timestamp calibration (cv_rate 0) the GPU time is an estimate (5500 / 2800 / 1500 us) and the
       slack is unknown (0): a late window is answered by a measurement, never by a step taken on the estimate */
    canvas_forget_pool();
    arm_std_mv();
    cv_rate = 0u; cv_samples = 0u;
    gov_cost(42000u, 42000u, 42000u, 41800u);
    gs_clear();
    for (int i = 0; i < 60; i++) run_cost();
    ASSERT(cv_rate == 0u && gs_meas == 1u && cv_gov_tier == CV_GOV_FULL && !(gs_seen & 6u));

    /* 17. A trial one tier DOWN (after "our cost") that ends on a change of the motion source stays on the cheaper
       tier: the tier it started from was measured too dear (a trial UP goes back, test 12) */
    cv_gov_tier = CV_GOV_LITE; cv_gov_trial = 2u; cv_gov_trial_from = CV_GOV_FULL;
    cv_gov_route(cv_gov_route_id ^ 1u);
    ASSERT(!cv_gov_trial && cv_gov_tier == CV_GOV_LITE);
    cv_gov_route(cv_gov_route_id ^ 1u);

    /* 9. Own-flow tier 0 / 1 / 2 dispatch orders, PM4 packet counts, shadow orders, and pc-lite isolation */
    canvas_forget_pool();
    arm_ownflow();
    ASSERT(CV_CHEAP_COUNT < CV_LITE_COUNT && CV_LITE_COUNT < CV_BASE_COUNT);
    ASSERT(cv_lite_order[CV_LITE_COUNT - 1u] == CV_RETAIN_PASS && cv_cheap_order[CV_CHEAP_COUNT - 1u] == CV_RETAIN_PASS);
    {
        uint32_t n0 = run_one(33367u, 5500u, 6000u, 0.f);
        ASSERT(n0 > 0u && cv_pend_order == NULL && cv_pend_count == CV_BASE_COUNT && count_pm4_dispatches(dcb, n0) == CV_BASE_COUNT);
        cv_gov_tier = CV_GOV_LITE;
        uint32_t n1 = run_one(33367u, 2800u, 6000u, 0.f);
        ASSERT(n1 > 0u && n1 < n0 && cv_pend_order == cv_lite_order && cv_pend_count == CV_LITE_COUNT &&
               cv_pend_wait == CV_LITE_WAIT && count_pm4_dispatches(dcb, n1) == CV_LITE_COUNT);
        cv_gov_tier = CV_GOV_CHEAP;
        uint32_t n2 = run_one(33367u, 1500u, 6000u, 0.f);
        ASSERT(n2 > 0u && n2 < n1 && cv_pend_order == cv_cheap_order && cv_pend_count == CV_CHEAP_COUNT &&
               cv_pend_wait == CV_CHEAP_WAIT && count_pm4_dispatches(dcb, n2) == CV_CHEAP_COUNT);
    }

    /* 10. Seamless warm own-flow tier transitions 0 -> 1 -> 2 -> 1 -> 0 and 2 -> 0: ZERO copy-B frames */
    canvas_forget_pool();
    arm_ownflow();
    {
        uint32_t copies_before = cv_copies;
        /* Warm tier 0 baseline */
        ASSERT(run_one(33367u, 5500u, 6000u, 0.f) > 0u);
        uint32_t *t = (uint32_t *)(cv_ctl + ((seq - 1u) % 4u) * CV_SLOT_BYTES);
        ASSERT(t[60] == 0u && t[61] == 0u && t[62] == 0u);

        /* 0 -> 1 (FULL -> LITE): encode_0_3_float already valid from FULL -> t[60]=0, t[62]=0, oflags={1,0} */
        cv_gov_tier = CV_GOV_LITE;
        ASSERT(run_one(33367u, 2800u, 6000u, 0.f) > 0u);
        t = (uint32_t *)(cv_ctl + ((seq - 1u) % 4u) * CV_SLOT_BYTES);
        uint32_t *of = t + CV_OTABLE / 4u;
        ASSERT(t[60] == 0u && t[61] == 0u && t[62] == 0u && of[0] == 1u && of[1] == 0u);

        /* 1 -> 2 (LITE -> CHEAP): pyr_prev valid from LITE -> t[60]=0, t[62]=0, oflags={2,1} */
        cv_gov_tier = CV_GOV_CHEAP;
        ASSERT(run_one(33367u, 1500u, 6000u, 0.f) > 0u);
        t = (uint32_t *)(cv_ctl + ((seq - 1u) % 4u) * CV_SLOT_BYTES);
        of = t + CV_OTABLE / 4u;
        ASSERT(t[60] == 0u && t[61] == 0u && t[62] == 0u && of[0] == 2u && of[1] == 1u);

        /* 2 -> 1 (CHEAP -> LITE): CHEAP skipped RIFE -> t[62]=1 (enc_stale), ZERO copy-B (t[60]=0), oflags={1,1} */
        cv_gov_tier = CV_GOV_LITE;
        ASSERT(run_one(33367u, 2800u, 6000u, 0.f) > 0u);
        t = (uint32_t *)(cv_ctl + ((seq - 1u) % 4u) * CV_SLOT_BYTES);
        of = t + CV_OTABLE / 4u;
        ASSERT(t[60] == 0u && t[61] == 0u && t[62] == 1u && of[0] == 1u && of[1] == 1u);

        /* 1 -> 0 (LITE -> FULL): LITE skipped zero_q -> t[62]=2 (zev_stale), ZERO copy-B (t[60]=0) */
        cv_gov_tier = CV_GOV_FULL;
        ASSERT(run_one(33367u, 5500u, 6000u, 0.f) > 0u);
        t = (uint32_t *)(cv_ctl + ((seq - 1u) % 4u) * CV_SLOT_BYTES);
        ASSERT(t[60] == 0u && t[61] == 0u && t[62] == 2u);

        /* Direct 2 -> 0 (CHEAP -> FULL): both enc_stale and zev_stale -> t[62]=3, ZERO copy-B (t[60]=0) */
        cv_gov_tier = CV_GOV_CHEAP;
        ASSERT(run_one(33367u, 1500u, 6000u, 0.f) > 0u);
        cv_gov_tier = CV_GOV_FULL;
        ASSERT(run_one(33367u, 5500u, 6000u, 0.f) > 0u);
        t = (uint32_t *)(cv_ctl + ((seq - 1u) % 4u) * CV_SLOT_BYTES);
        ASSERT(t[60] == 0u && t[61] == 0u && t[62] == 3u);
        ASSERT(cv_copies == copies_before);

        /* Skipped seq (history holds older frame): cold copy-B IS triggered as required */
        seq++;
        ASSERT(run_one(33367u, 5500u, 6000u, 1.f) > 0u);
        t = (uint32_t *)(cv_ctl + ((seq - 1u) % 4u) * CV_SLOT_BYTES);
        ASSERT(t[60] == 1u && t[61] == 1u);
    }

    /* 11. Closed-loop governor on a 36-37 ms own-flow stream at 5.5 ms GPU cost: steps down until cost fits target.
       Off (the window without FG, 1.5 ms row = on time) builds no frame: run_one returns 0 there */
    /* 11a. LITE (2.8 ms <= 3.0 ms) fits target -> measured, then 0 -> 1 and stabilizes at 33.37 ms, 0 copy-B frames */
    canvas_forget_pool();
    arm_ownflow();
    {
        uint32_t copies0 = cv_copies;
        for (int i = 0; i < 96; i++) {
            uint32_t cur_gpu = cv_gov_tier == CV_GOV_FULL ? 5500u : (cv_gov_tier == CV_GOV_LITE ? 2800u : 1500u);
            uint32_t cur_dt  = cur_gpu > 3000u ? (36200u + (uint32_t)(i % 3) * 350u) : 33367u;
            uint32_t cur_slk = cur_gpu > 3000u ? 10u : 3100u, off = cv_gov_tier == CV_GOV_OFF;
            ASSERT(run_one(cur_dt, cur_gpu, cur_slk, 0.f) > 0u || off);
        }
        ASSERT(cv_gov_tier == CV_GOV_LITE && cv_pend_order == cv_lite_order && cv_copies == copies0);
    }
    /* 11b. Tighter budget where LITE (2.8 ms) is still 36.1 ms and CHEAP (1.5 ms <= 1.8 ms) fits -> measured, 0 -> 1 -> 2 */
    canvas_forget_pool();
    arm_ownflow();
    {
        uint32_t copies0 = cv_copies;
        for (int i = 0; i < 96; i++) {
            uint32_t cur_gpu = cv_gov_tier == CV_GOV_FULL ? 5500u : (cv_gov_tier == CV_GOV_LITE ? 2800u : 1500u);
            uint32_t cur_dt  = cur_gpu > 1800u ? (36100u + (uint32_t)(i % 3) * 400u) : 33367u;
            uint32_t cur_slk = cur_gpu > 1800u ? 10u : 2200u, off = cv_gov_tier == CV_GOV_OFF;
            ASSERT(run_one(cur_dt, cur_gpu, cur_slk, 0.f) > 0u || off);
        }
        ASSERT(cv_gov_tier == CV_GOV_CHEAP && cv_pend_order == cv_cheap_order && cv_copies == copies0);
    }
    /* 11c. Shadow game-vector checking (CUSA13323 pre-confirmation): steps 0 -> 1 -> 2 on cv_sh_*_order while checking V */
    canvas_forget_pool();
    reset_session("02.19", 0);
    arm_z_direct();
    for (int i = 0; i < 92; i++) run_one(33367u, 5500u, 6000u, 0.f);
    cv_gov_clear_win();
    scan_cusa13323(1);
    ASSERT(V.ok && !gv_mvfg_trusted(V.gen));
    /* Shadow frames at 36.5 ms (5.8 ms FULL shadow) until the late window starts the measurement; on time without FG ->
       our cost -> cv_sh_lite_order (< cv_sh_count), V still unconfirmed (was: a blind step after 24 frames) */
    for (int i = 0; !cv_gov_meas; i++) {
        ASSERT(i < 24);
        /* Neutral check (r=0: still screen) keeps V unconfirmed in shadow while governor steps down */
        sim_now += 36500u;
        fill_plausible_depth();
        uint32_t n = canvas_build(&dcb, B_ADDR, MID_ADDR, 1920, 8, seq % 4u, seq, 36500u, 1, 1, 15, tail);
        ASSERT(n > 0u && cv_pend_order == cv_sh_order && cv_pend_count == cv_sh_count);
        volatile uint64_t *ts = (volatile uint64_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES + CV_STAMPS);
        uint64_t b0 = sim_now;
        for (unsigned k = 0; k <= cv_pend_count; k++) ts[k] = b0 + 5800ull * k / cv_pend_count;
        ts[cv_pend_wait] = b0 + 2900ull; ts[CV_COUNT + 1u] = ts[cv_pend_wait] + 10ull; ts[cv_pend_count] = b0 + 5810ull;
        memset(g_work + CV_GMV_STATS_OFFSET, 0, CV_GMV_STATS_BYTES);
        *(float *)(g_work + CV_RESET_OFFSET) = 0.f;
        *cv_label = seq;
        canvas_harvest();
        seq++;
    }
    { int k = 0; while (cv_gov_meas) { ASSERT(++k <= 24); run_one(33367u, 1500u, 3500u, 0.f); } }
    ASSERT(cv_gov_tier == CV_GOV_LITE && !gv_mvfg_trusted(V.gen));
    ASSERT(run_one(33367u, 2950u, 3500u, 0.f) > 0u);
    ASSERT(cv_pend_order == cv_sh_lite_order && cv_pend_count == cv_sh_lite_count && cv_sh_lite_count < cv_sh_count);
    cv_gov_tier = CV_GOV_CHEAP;
    ASSERT(run_one(33367u, 1650u, 3500u, 0.f) > 0u);
    ASSERT(cv_pend_order == cv_sh_cheap_order && cv_pend_count == cv_sh_cheap_count && cv_sh_cheap_count < cv_sh_lite_count);

    /* pc-lite (g_cv_lite == 3) stays completely isolated from own-flow tier orders */
    canvas_forget_pool();
    arm_std_mv();
    g_cv_lite = 3; g_pre_work_sz = CV_PCL_POOL_HY;
    canvas_forget_pool();
    for (int i = 0; i < 4; i++) ASSERT(run_one(33367u, 4500u, 6000u, 0.f) > 0u && cv_pend_order == cv_pc_order);
    g_cv_lite = 0; g_pre_work_sz = CV_POOL_BYTES;

    printf("C governor unit, own-flow tiers (FULL/LITE/CHEAP), warm transitions & F1/F2 checks passed (F1: measurement "
           "after %.2f s, LITE after %.2f s)\n", (double)meas_us / 1e6, (double)down_us / 1e6);
    return 0;
}
"""


def build_bin() -> pathlib.Path:
    OUT.mkdir(parents=True, exist_ok=True)
    h = KV.HARNESS
    for a, b in (("static _Alignas(256) uint8_t work[CV_POOL_BYTES], gpu[GPU_SZ], ctl[0x20000];",
                  "static uint8_t *work, *gpu, *ctl;"),
                 ("static uint8_t *g_gpu = gpu, *g_work = work;", "static uint8_t *g_gpu, *g_work;"),
                 ("static void *g_pre_work = work;", "static void *g_pre_work;"),
                 ("return n == sizeof(ctl) ? ctl : 0;", "return n == 0x20000u ? ctl : 0;")):
        h = h.replace(a, b)
    tm = KV.TEST_MAIN[:KV.TEST_MAIN.index("int main(void)")].replace(
        "return CV_POOL_BYTES;", "return g_cv_lite == 3 ? CV_PCL_POOL_HY : CV_POOL_BYTES;"
    )
    decls = KV.between("#define PD_SLOTS", "// descriptors (same encodings")
    pstruct = KV.between("#define PD_DIR", "static const char *pdz_name")
    wide = KV.between("// ---- gv_wide: IO thread", "// ---- gv_wide end")
    gv_dfg = KV.between("// ---- depth_fg:", "void gv_scan_gate")
    gv_mfg = KV.between("int gv_mvfg_target(", "int gv_scan_only_on(")
    gvc_blk = KV.between("// ---- gvcache: IO thread", "// ---- gvcache end")
    dfix = KV.between("// ---- depthfix:", "// ---- depthfix end")
    fg_tbl = KV.DESC[KV.DESC.index("static inline void make_t_ex"):KV.DESC.index("static inline void fill_pcopy8_table")]
    funcs = KV.fn("mk_t_target") + KV.fn("mv_score") + KV.fn("mv_collect") + wide + KV.fn("mvfg_pick") + KV.fn("mvw_target")
    src = (KV.macro("PKT3") + h + fg_tbl + KV.macro("PASS_BARRIER") + KV.macro("SET_PASS") + decls + pstruct +
           funcs + gv_dfg + gv_mfg + gvc_blk + dfix + C_TEST + tm + C_BODY)
    c_path = OUT / "gov_test.c"
    bc_path = OUT / "gov_test.bc"
    c_path.write_text(src, encoding="utf-8")
    subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O1", "-fno-builtin", "-w",
                    "-I", str(SRC), "-emit-llvm", "-c", str(c_path), "-o", str(bc_path)], check=True)
    return bc_path


def extract_pcnet_ftrace(log_path: pathlib.Path) -> tuple[float, list[tuple[int, int, int, int, int]]]:
    lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    t_wrap, last_u32, cur_t = 0, None, 0.0
    pc_t0 = None
    pending: list[tuple[int, int, int]] = []
    rows: list[tuple[int, int, int, int, int]] = []
    for ln in lines:
        if "pcnet vq on" in ln and cur_t > 5.0 and pc_t0 is None:
            pc_t0 = cur_t
            pending.clear()
        mp = re.search(r"PASSES ms:.*?canvas ([0-9.]+) fence ([0-9.]+).*?frames (\d+) real_copies (\d+)", ln)
        if mp and pc_t0 is not None:
            w_gpu = int(float(mp.group(1)) * 1000)
            w_slk = int(float(mp.group(2)) * 1000)
            w_n = max(1, int(mp.group(3)))
            w_rc = int(mp.group(4))
            # PASSES summarizes the preceding 90-frame window; first w_rc frames of a static/copy burst have reset != 0
            for k, (tms, dh, ng0) in enumerate(pending):
                is_copy = 1 if (ng0 or k < (len(pending) * w_rc) // w_n) else 0
                rows.append((tms, dh, w_gpu, w_slk, is_copy))
            pending.clear()
            continue
        m = re.match(r"^FTRACE\s+(\d+)\s+\|(.*)$", ln)
        if not m:
            continue
        u = int(m.group(1))
        if last_u32 is not None and u + (1 << 31) < last_u32:
            t_wrap += 1 << 32
        last_u32 = u
        t_acc = (t_wrap + u) / 1e6
        for idx, r in enumerate(m.group(2).strip().split(";")):
            p = r.strip().split(",")
            if len(p) != 6:
                continue
            dh, ng = int(p[0]), int(p[5])
            if idx > 0 and 0 < dh < 2_000_000:
                t_acc += dh / 1e6
            cur_t = t_acc
            if pc_t0 is not None:
                pending.append((int(cur_t * 1000), dh, 1 if ng == 0 else 0))
    for tms, dh, ng0 in pending:
        rows.append((tms, dh, 5500, 0, ng0))
    assert pc_t0 is not None and rows
    return pc_t0, rows


def run_lli(bc: pathlib.Path, args: list[str] | None = None, inp: str | None = None) -> str:
    cmd = [str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)] + (args or [])
    r = subprocess.run(cmd, input=inp, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout)
        print(r.stderr[-3000:])
        raise AssertionError(f"lli failed with {r.returncode}")
    return r.stdout


def main() -> None:
    bc = build_bin()
    out = run_lli(bc)
    print(out, end="")

    f1_log = SCAN_DIR / "beta11run/probe.prev.log"
    f2_log = SCAN_DIR / "beta11run/probe.log"
    if f1_log.exists() and f2_log.exists():
        # Replay full F1 (CUSA00207) from pcnet activation (99.71 s)
        t0_f1, rows_f1 = extract_pcnet_ftrace(f1_log)
        payload_f1 = "\n".join(f"{a} {b} {c} {d} {e}" for a, b, c, d, e in rows_f1) + "\n"
        ev_f1 = run_lli(bc, ["--stdin"], inp=payload_f1).splitlines()
        assert ev_f1, "expected step-down on F1 CUSA00207"
        first_ms = int(ev_f1[0].split()[1])
        dt_s = first_ms / 1000.0 - t0_f1
        assert 0.0 < dt_s <= 1.2, f"F1 step-down too slow: +{dt_s:.2f}s ({ev_f1[0]})"
        print(f"F1 CUSA00207 FTRACE replay: pcnet on @{t0_f1:.2f}s -> first reaction {ev_f1[0].split(' ', 2)[2]} "
              f"@{first_ms/1000.0:.2f}s (+{dt_s:.2f}s, vs 153.52s in beta11)")

        # Replay full F2 (CUSA08519) from pcnet activation (117.61 s): 0 triggers at 30.0 flips/s (incl. 147.25s false pcfps)
        t0_f2, rows_f2 = extract_pcnet_ftrace(f2_log)
        payload_f2 = "\n".join(f"{a} {b} {c} {d} {e}" for a, b, c, d, e in rows_f2) + "\n"
        ev_f2 = run_lli(bc, ["--stdin"], inp=payload_f2).splitlines()
        for line in ev_f2:
            tms = int(line.split()[1]) / 1000.0
            ta, tb = (int(x) for x in re.search(r"tier=(\d)->(\d)", line).groups())
            assert not (tb > ta and (117.6 <= tms <= 140.0 or 145.3 <= tms <= 147.5)), f"False step down during 30.0 flips/s window in F2: {line}"
        print(f"F2 CUSA08519 FTRACE replay: 0 triggers across 117.6..140.0s & 145.3..147.5s (30.0 flips/s)")

    print("test_gpu_governor: all checks passed")


if __name__ == "__main__":
    main()
