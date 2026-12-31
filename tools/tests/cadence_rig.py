#!/usr/bin/env python3
"""A virtual console for the pacing code: the real functions of classic/source on a simulated clock.

What is real (extracted from the source text and compiled as is): the multiplier, flip-rate and pair-length decisions,
the vblank PLL, both pacers, the 60 -> 120 regime, tick()'s frame-time block, and, for both submit paths
(SubmitAndFlip and VideoOutSubmitFlip), the canvas branch that picks the generated-frame buffers and everything from
the pre-submit pacer to the last flip; from canvas_live.h the code that writes the phases into the canvas table.

What is simulated: VideoOut (a FIFO of flips, at most one latched per vblank, the hardware flip rate), the GPU (one
ring: the game's work, the wait for the generated buffers, our passes), the monitor thread (a 500 us poll) and a game
(CPU work, GPU work, its own limiter, 2 or 3 buffers, two frames in flight). With sub=1 the game has two threads: its main loop makes the
frames and hands them to a queue of `depth`, a thread of its own takes them out, works `own` us and flips. Run.lag then has, per frame in ms:
when the main loop began it, handed it over, when the thread took it, came to the hook, was back from it.
eop=1 (vout=1): the game a VideoOut title really is. Its main loop sends the GPU work of a frame and goes on, `depth` frames ahead at most (it
begins frame j when the flip call of frame j - depth has returned), and another thread flips a frame when the GPU is through with it: the next
frame's work can be in the ring by then, and ours lies behind it. plate: the counter is on, in us what its pass takes.
drv_hold (vout=1): the driver keeps a list of ours back until the GPU is idle, so many us at most, as in games that call SubmitDone in front of
their flip; drv_always=1: all of that time, an idle GPU too. pair236=1 (vout=1, canvas=0): pairs of the 2.36 engine without a present copy, which nobody waits for. gnm_from, gnm_to: between
these frames the game flips with SubmitAndFlip.

cpu_wait=1: the game waits for its picture buffer before it begins a frame. rate_from: the canvas's times are known from that frame on. hz50=1: refreshes
of 20 ms, and the plugin takes the output for 60 Hz. p60_mid: the file phase60 changes in the middle of that frame (p60_to). two_at: another thread is in PHASE60's hold.
mon_lag_in, mon_lag: one look of the monitor thread in so many comes up to that many us late. free_from, free_to: the governor lets the game go.
End of a run: hold_us the longest hold behind a hook, spin_us what the timed waits have spun, aside PHASE60 (how often, 9 for good).

eop=2 (vout=1): the order of CUSA00076 and CUSA08609. One thread: the CPU work of frame k + 1, a wait until the GPU is through with frame k, the list of
k + 1, and right behind it the flip of k. ahead=1: LOG_DIR/vout_ahead is there (vout_ahead.h), 2: "s". odd: in that frame the game shows its other buffer
(and the list sent with it waits for none), odd_lists: it sends its list in two, odd_handle, odd_thread, odd_work, odd_format, odd_hib, gnm_flip: another handle, a flip of another thread, new work memory, another scan-out format, the memory gate,
a SubmitAndFlip between list and flip, turn: from there on it sends a list, waits for the GPU and flips that very frame, other: another thread sends lists as well from there on; look: what a look at the list says (gv_look_pair_got). End of a run: ah_st the
state, ah_sent the hooks begun at a list, ah_shown and ah_late their pairs, wrong the
generated frames shown for another buffer than they were made of, flips of another buffer than the game's, and flips before the game called; stale the canvases begun
before their picture was drawn, held the lists behind which our submit section was still open, slots the stacks taken.

deep_at, deep: from that frame on the pacer is so many real frames behind, as hitches leave it: the flip queue stays that much fuller.

Used by test_cadence_table.py (the pinned default cadence) and test_slot_plan.py. `build(root)` takes another source
tree, so the same rig runs the code of an older commit.
"""
import dataclasses
import math
import os
import pathlib
import re
import shutil
import subprocess
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
VB_US = {60: 1e6 / 59.94, 100: 10000.0, 120: 1e6 / 119.88}


def _read(p: pathlib.Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


def func(src: str, sig: str) -> str:
    i = src.index(sig)
    b = src.index("{", src.index(")", i))
    depth, j = 1, b + 1
    while depth:
        depth += (src[j] == "{") - (src[j] == "}")
        j += 1
    return src[i:j]


def block(src: str, marker: str, start: int = 0) -> str:
    """The braces block that follows marker, marker included."""
    i = src.index(marker, start)
    j = src.index("{", i) + 1
    depth = 1
    while depth:
        depth += (src[j] == "{") - (src[j] == "}")
        j += 1
    return src[i:j]


def between(src: str, a: str, b: str, start: int = 0) -> str:
    i = src.index(a, start)
    return src[i:src.index(b, i)]


HARNESS = r"""
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "pace_policy.h"
#include "pace_resync.h"
@INCLUDES@

typedef void *OrbisPthread;
typedef struct { uint64_t count, processTime; } VoVblankStatus;
typedef struct { uint64_t count, processTime; int32_t currentBuffer, flipPendingNum, gcQueueNum; int64_t flipArg; } VoFlipStatus;
#define lg(...) @LG@
#define lgd(...) ((void)0)
static void say(const char *f, ...);

/* ---- the virtual clock, in ns ---- */
static int64_t T, vb_ns_num, vb_phase;       /* vblank n is at vb_phase + n * vb_ns_num / 1000 */
static int64_t vb_at(int64_t n) { return vb_phase + n * vb_ns_num / 1000; }
static int64_t vb_n;                         /* the last vblank that happened */
#include <stdarg.h>
static void say(const char *f, ...) { va_list a; va_start(a, f); fprintf(stderr, "%.3f ", (double)T / 1e9); vfprintf(stderr, f, a); va_end(a); }   /* build(say=True): the log, with the time */
static int hw_rate;                          /* sceVideoOutSetFlipRate: the last value asked for */
static int rate_works;                       /* 0, as every console trace at 120 Hz shows it: rate 1 changes nothing, a flip lasts one refresh */

/* ---- VideoOut ---- */
typedef struct { int buf, frame, kind, ready; uint32_t t_q16; int64_t at; } Flip;   /* kind: 1.. = generated frame, 0 = the real one */
#define QMAX 64
static Flip q[QMAX];
static int qn, qpeak;
static int on_screen = -1;
static int64_t last_flip_vb = -100, flip_count, flip_time;
static int64_t latch_ns;                     /* a flip has to be ready so long before its refresh; 0: right at it */
static int64_t still_t0 = -1, still_t1, still_gap;      /* the display stands still from .. to: nothing leaves the queue */
static int64_t hz2_t = -1;                   /* 120 -> 60 Hz from here on; the plugin notes it 300 ms later */
static volatile int g_fg_submitting, g_mem_hibernating;
static int64_t sect, sect_max;               /* the longest stay in the submit section: the memory valve gives up after 80 ms */

/* ---- GPU: one ring ---- */
static void rig_sent(void);
typedef struct { int frame, game_buf, nm, mids[3], stage, part, plate; int64_t game_ns, canvas_ns, write_ns, left, stall; volatile uint32_t *lbl; uint32_t seq; } Job;   /* write_ns: the passes that write the generated frames, the last ones */
#define JMAX 64
static Job jq[JMAX];
static int jr, jw;
static int64_t gpu_done_frame = -1, front_done = -1, canvas_begun = -1;
static uint32_t stale_n;                     /* canvases begun before the picture they are made of was drawn */
static int64_t done_t[1 << 16];
static uint32_t wait_us[1 << 16];            /* and how long its canvas waited for the generated buffers */
static uint64_t stall_ns;                    /* our WaitFlipDone held the ring */
static uint32_t cv_rate = 1u, cv_stop_why; static int cv_fault;
static volatile uint32_t cv_lp_frame_us, cv_lp_fence_us;   /* canvas_harvest: the last finished canvas frame */

static int buf_busy(int b, int frame)         /* WaitFlipDone in frame's DCB: only flips queued before it count */
{
    if (b == on_screen) return 1;
    for (int i = 0; i < qn; i++) if (q[i].buf == b && q[i].frame < frame) return 1;
    return 0;
}
static int eop, eop_depth, eop_next, eop_making, eop_frames, eop_flipped = -1, eop_done = -1, nbuf_game = 3;
static int64_t eop_ready_at, eop_lim, eop_grid, began[1 << 16], content[1 << 16];   /* when a frame of the game began, and the time its picture shows */
static double *eop_cpu, *eop_gpu;
static uint32_t osd_label, plate_late;       /* the counter's pass writes it; flips that went out before that */
static void eop_step(void)                   /* the game's main loop */
{
    while (eop == 1 && eop_next < eop_frames) {
        if (!eop_making) {
            if (eop_next - eop_depth > eop_flipped || (eop_lim && T < eop_grid + eop_lim)) return;
            eop_grid = eop_lim && T - (eop_grid + eop_lim) < 1000000 ? eop_grid + eop_lim : T;
            began[eop_next] = content[eop_next] = T; eop_ready_at = T + (int64_t)(eop_cpu[eop_next] * 1000); eop_making = 1;
        }
        if (T < eop_ready_at) return;
        Job *j = &jq[jw++ % JMAX];
        memset(j, 0, sizeof(*j));
        j->frame = eop_next; j->game_buf = eop_next % nbuf_game; j->part = 1; j->game_ns = (int64_t)(eop_gpu[eop_next] * 1000);
        eop_next++; eop_making = 0;
        @EOP_SENT@
    }
}
static void gpu_step(int64_t dt)
{
    while (dt > 0 && jr != jw) {
        Job *j = &jq[jr % JMAX];
        if (j->stage == 0) { if (j->part != 2 && buf_busy(j->game_buf, j->frame)) return; if (j->part == 2) { canvas_begun = j->frame; stale_n += eop == 2 && j->nm && eop_done < j->frame; } j->stage = 1; j->left = j->game_ns; }
        if (j->stage == 1) {
            int64_t u = j->left < dt ? j->left : dt;
            j->left -= u; dt -= u;
            if (j->left > 0) return;
            j->stage = 4; j->left = j->canvas_ns - j->write_ns;
        }
        if (j->stage == 4) {                     /* the passes before them wait for no buffer */
            int64_t u = j->left < dt ? j->left : dt;
            j->left -= u; dt -= u;
            if (j->left > 0) return;
            j->stage = 2;
        }
        if (j->stage == 2) {
            for (int i = 0; i < j->nm; i++) if (buf_busy(j->mids[i], j->frame)) { stall_ns += (uint64_t)dt; j->stall += dt; return; }
            j->stage = 3; j->left = j->write_ns;
        }
        if (j->stage == 3) {
            int64_t u = j->left < dt ? j->left : dt;
            j->left -= u; dt -= u;
            if (j->left > 0) return;
            if (j->part == 3) front_done = j->frame;
            if (j->part == 1) eop_done = j->frame;
            if (j->plate) osd_label = (uint32_t)j->frame + 1u;
            if (j->part == 1 || j->part == 3) { jr++; continue; }
            for (int i = 0; i < qn; i++) if (q[i].frame == j->frame) { q[i].ready = 1; q[i].at = T; }
            if (j->lbl) *j->lbl = j->seq;            /* the label behind the canvas */
            gpu_done_frame = j->frame;
            done_t[j->frame & 0xFFFF] = T;
            wait_us[j->frame & 0xFFFF] = (uint32_t)(j->stall / 1000);
            if (j->nm) { cv_lp_frame_us = (uint32_t)(j->canvas_ns / 1000); cv_lp_fence_us = cv_rate ? (uint32_t)(j->stall / 1000) : 0u; }
            jr++;
        }
    }
}

/* ---- state of main.c the extracted code reads ---- */
static struct { int framegen, force_fg, uncap_auto, fps_lock, fg_mult, target_hz, pace_order, dbg_rec_shift, present_copy, preset, render_mode, below30; } g_cfg;
static int rig_tid = 1;
static int g_submit_free;                    /* SUBMIT HOLD: 2 = nothing of ours waits on the thread that flips, 1 = not in this frame */
@OWN_PACE@
static uint64_t g_freq = 1000000000ull;
static volatile int g_out_hz = 60;
static struct { int on, lock, route; } g_ff;   /* Force FG: the lock is set for it, the player's own values are kept here */
static int g_fg_off, g_canvas_mode = 1, g_nmid = 1, g_ov_only, g_boot_fg_off, g_cls60_native, g_fg_inert_rate, g_auto_route = 1, g_mbase = 4, g_ngame = 3, g_nbuf = 16;
static volatile uint32_t g_eff_mult = 2u, g_last_sub_mult = 1u;
static volatile int g_hfr_60_regime;
static volatile uint32_t g_hfr_60_probe;
static int32_t g_game_flip_rate = 0; static int g_lock_rate, g_lock_rate_set; static volatile int32_t g_hw_flip_rate_applied = -1; static int32_t lock_flip_rate(void);
static volatile uint32_t g_vb_win_q8;
static volatile uint32_t g_last_hz_x10 = 599u;
static volatile uint64_t g_vblank_t_us, g_vblank_cnt, g_pll_phi_us, g_pll_vb_cnt, g_pll_last_real_vb_us;
static volatile uint32_t g_pll_period_q8 = (16683u << 8) | 85u, g_pll_t_interp_q16 = 32768u, g_pll_t2_q16 = 43690u;
static volatile uint32_t g_pair_slots = 2u, g_pll_t_permille = 500u, g_pll_lock;
static volatile uint32_t g_last_pace_us, g_unpaced_frame_us = 33366u, g_osd_frame_ms_x10;
/* REACH, flag hfr60_tier off in this rig: no x2 cap, the 30 fps lock stays */
static uint32_t g_flips;
static volatile uint32_t cv_gov_nm_cap;
static volatile uint32_t cv_gov_planned; static volatile uint64_t cv_rm_due[32];
static int free_from = -1, free_to;          /* the governor lets the game go in these frames (FREE30) */
static int cv_gov_lock_free(void) { return free_to && (int)g_flips - 1 >= free_from && (int)g_flips - 1 < free_to; }
static volatile uint32_t cv_gov_vb_us = 16683u, cv_gov_n_mids = 1u, cv_gov_pair_slots = 2u, cv_gov_hold_now;
static volatile int g_mon_fine;              /* PHASE60 */
static volatile int cv_gov_pace_ask, cv_gov_pace_can; static volatile uint64_t cv_gov_pace_t;
static volatile uint32_t cv_gov_own60;   /* HFR60T (canvas_live.h): the hooks tell the governor the 60 -> 120 regime */
static uint32_t g_pll_shortened, g_ema_frame_us = 33366u, g_cpu_ema_us, g_dt_ring[3] = { 33366u, 33366u, 33366u };
static uint64_t g_pair_next, g_pace_next, g_dbl_frames;
static int64_t g_pace_off;
static uint32_t g_pace_gap_run, g_pace_timeouts, g_pace_resync, g_pace_fix, g_vo_submit_flips;
static volatile uint64_t g_reals_shown, g_mids_shown, g_rel_t;
static volatile uint32_t g_cur_pending_flips;
static volatile int g_last_real_buf = -1;
static int g_mon_on = 1, g_opt_early, g_pacefix, g_handle = 1, g_pcopy_on, g_pcopy_k, g_rec_shift_applied, g_fast_pace;
static const char *g_rec_shift_reason;
static volatile int g_fg60_hold, g_mbuf_state = 1; static uint32_t cv_gov_nofg_us; static uint64_t cv_gov_nofg_t;   /* the holds of generation; the governor's last window without FG */
static size_t g_s14_tail_extra;
static char g_inert_reason[32];
static int g_inject_on = 8, g_is_neo, g_detected_60fps, pace_timer_cfg;
static uint64_t g_buf[16];
static uint32_t g_pitch = 1920u, g_bw = 1920u, g_bh = 1080u;
static uint32_t g_st_fg_hits; static int g_st_fg_path;
static uint8_t g_slot_three[4];
static void *g_log; static uint32_t g_ft[FT_N][3], g_ft_w, g_ft_slot[16];
static uint32_t *g_mon;
static uint64_t g_last_submit_enter_t, g_vo_last_submit_enter_t, g_injects;
static volatile uint32_t *g_done, *g_lt_done; static uint32_t g_last_seq, g_lt_last_seq;
static void fg_sent_undo(volatile uint32_t *done, uint32_t seq) { g_done = done; g_last_seq = seq; }
static void fg_slot_reused(uint32_t slot) { (void)slot; }
static uint32_t g_lt_n[4];
#define VCFG_2BUF_TEST 0
static uint32_t inject_at;                   /* so many flips before anything of ours counts */
#define INJECT_AFTER_FLIPS inject_at
#define SLOT0 0u
#define SLOT_SZ 0x1000u
#define SLOT_TB2_OFF 0x800u
#define SLOT_FB2_OFF 0x280u
#define DCB8_SZ 0x1000u
#define LT_DCB2_DW 0x200u
#define LT_LBL_OFF 0x9D8u
static uint32_t gpu_mem[0x8000 / 4];
static uint8_t *g_gpu = (uint8_t *)gpu_mem;
#define CC_MON_POLL_US 500u
#define PLL_LEAD_US  @PLL_LEAD@
#define PLL_LATCH_US @PLL_LATCH@

/* ---- the game that runs now ---- */
static int cur_frame, cur_nm, first_flip, cur_mid_buf[3];
static uint64_t made_of[1 << 16]; static uint32_t wrong_n;   /* the picture a canvas was made of; generated frames shown for another one */
static int64_t cur_game_ns, cost_ns[4], write_ns[4];

static int64_t tick_ns;                      /* what one look at the clock takes, 0: the time stands still in the code */
static void advance_to(int64_t t);
static uint64_t sceKernelGetProcessTime(void)
{
    static int in;                           /* the monitor's own looks are free */
    if (tick_ns && !in) { in = 1; advance_to(T + tick_ns); in = 0; }
    return (uint64_t)(T / 1000);
}
static uint64_t sceKernelGetProcessTimeCounter(void) { return (uint64_t)T; }

/* ---- what reached the screen ---- */
typedef struct { int frame, kind; int64_t vb; uint32_t t_q16; } Shown;
static Shown shown[1 << 17];
static int nshown;

static int is_mid(int b) { return b >= g_mbase; }
static volatile uint32_t cv_fill60;          /* FREE60 (free60.h): canvas_live.h's names */
static uint64_t mon_count; static int mon_last = -1, last_canvas = -1;
static int rig_polls(void);              /* the monitor thread polls to the end of this start: FREE60 has run */
static void vblank_pll_update(uint64_t vb_cnt, uint64_t vb_time_us);
static void rig_canvas_done(uint64_t done_us);
static void mon_poll(void)
{
    static int64_t seen = -1;
    if (gpu_done_frame > seen && ((!@EVENTS@ && !cv_fill60) || gpu_done_frame == last_canvas)) { seen = gpu_done_frame; rig_canvas_done((uint64_t)(T / 1000)); }   /* the thread knows the canvas frame that is under way */
    if (vb_n < 0) return;
    uint64_t vt = (uint64_t)(vb_at(vb_n) / 1000);
    g_vblank_t_us = vt; g_vblank_cnt = (uint64_t)vb_n;
    vblank_pll_update((uint64_t)vb_n, vt);
    g_cur_pending_flips = (uint32_t)qn;
    @QD_LOOK@
    if ((uint64_t)flip_count != mon_count) {
        if (is_mid(on_screen)) { if (mon_last < 0 || !is_mid(mon_last) || on_screen != mon_last) g_mids_shown++; }
        else { if (mon_last >= 0 && is_mid(mon_last)) g_reals_shown++; g_last_real_buf = on_screen; }
        mon_count = (uint64_t)flip_count; mon_last = on_screen;
    }
}
#define STEP_NS 10000
#define POLL_NS 500000
static int64_t next_poll = 130000, looks;
static int mon_lag_in; static int64_t mon_lag_ns, mon_until;     /* one look of the monitor in so many comes up to this late: the game has the cores */
static int mon_late(void)
{
    static uint32_t s = 7u;
    if (!mon_lag_in || mon_until) { if (T < mon_until) next_poll = mon_until; return T < mon_until; }
    s = s * 1103515245u + 12345u;
    mon_until = 1;
    if ((s >> 8) % (uint32_t)mon_lag_in) return 0;
    s = s * 1103515245u + 12345u;
    next_poll = mon_until = T + 1 + (int64_t)((s >> 8) % 1000u) * mon_lag_ns / 1000;
    return 1;
}
/* The monitor thread, main.c cc_mon_wait: with monev (the default since 2.38-beta2) it wakes at a vblank, when a canvas goes out and after the
   time of the real cc_mon_timeout_us, each a little late; without, every 500 us. RIG_MON=poll / events picks one, else what the tree does. */
#define WAKE_NS @WAKE@
static uint32_t refresh_period_q8(void);
@MON_DECL@
static int64_t mon_next(void)
{
    looks++;
    if (!@EVENTS@) return 130000 + ((next_poll - 130000) / POLL_NS + 1) * POLL_NS;   /* on its own beat, whenever it began to poll */
    @MON_NEXT@
}
static void cc_mon_kick(void) { if (@EVENTS@ && (g_out_hz >= 100 || g_mon_fine) && next_poll > T + 60000) next_poll = T + 60000; }
static void advance_to(int64_t t)
{
    while (T < t) {
        int64_t n = T + STEP_NS, v = vb_at(vb_n + 1);
        if (n > t) n = t;
        if (v > T && n > v) n = v;
        if (n > next_poll && next_poll > T) n = next_poll;
        int64_t dt = n - T;
        T = n;
        sect = g_fg_submitting ? sect + dt : 0;
        if (sect > sect_max) sect_max = sect;
        eop_step(); gpu_step(dt);
        if (hz2_t >= 0 && T >= hz2_t + 300000000) { g_out_hz = 60; g_last_hz_x10 = 599u; }
        if (T >= v) {
            vb_n++;
            if (@EVENTS@ && next_poll > T + WAKE_NS) next_poll = T + WAKE_NS;
            if (hz2_t >= 0 && T >= hz2_t && vb_ns_num < 12000000000ll) { vb_ns_num = 16683333333ll; vb_phase = T - vb_n * vb_ns_num / 1000; }
            int still = T >= still_t0 && T < still_t1;
            if (still && still_gap && T >= still_t0 + still_gap) { still = 0; still_gap = 0; }      /* one flip gets through */
            if (qn && q[0].ready && T - q[0].at >= latch_ns && !still && vb_n - last_flip_vb >= (rate_works ? hw_rate : 0) + 1) {
                int again = nshown && on_screen == q[0].buf && shown[nshown - 1].frame == q[0].frame;   /* the same picture: it stays */
                on_screen = q[0].buf; last_flip_vb = vb_n; flip_count++; flip_time = T;
                if (!again && nshown < (1 << 17)) { shown[nshown].frame = q[0].frame; shown[nshown].kind = q[0].kind;
                                          shown[nshown].vb = vb_n; shown[nshown].t_q16 = q[0].t_q16; nshown++; }
                memmove(q, q + 1, sizeof(q[0]) * (size_t)(--qn));
            }
        }
        if (T >= next_poll && !mon_late()) { mon_poll(); mon_until = 0; next_poll = mon_next(); }
    }
}
static void sceKernelUsleep(uint32_t us) { advance_to(T + (int64_t)us * 1000 + 20000); }
static int64_t spin_ns;                      /* what the real one does not sleep (cpu_cost.h cc_spin_sleep_us) */
static void cc_wait_until(uint64_t target)
{
    const int64_t d = (int64_t)target - T;
    if (d > 0) spin_ns += d > 1500000 ? 1000000 : d;
    advance_to((int64_t)target);
}
static int32_t sceVideoOutGetVblankStatus(int32_t h, VoVblankStatus *s)
{
    (void)h; s->count = (uint64_t)vb_n; s->processTime = (uint64_t)(vb_at(vb_n) / 1000); return 0;
}
static int mute_at = -1, ahead_at = -1;      /* VideoOut gives no status in this frame; its time is 0.3 s ahead */
static int32_t read_flip_status(int32_t h, VoFlipStatus *s)
{
    (void)h; memset(s, 0, sizeof(*s));
    s->count = (uint64_t)flip_count; s->processTime = (uint64_t)(flip_time / 1000);
    s->currentBuffer = on_screen; s->flipPendingNum = qn;
    if (cur_frame == mute_at) return -1;
    if (cur_frame == ahead_at) s->processTime += 300000u;
    return 0;
}
static uint32_t cc_pending_flips(void) { return @EVENTS@ ? (uint32_t)qn : g_cur_pending_flips; }
static int pace_timer_on(void) { return pace_timer_cfg; }
static void pace_hz(uint32_t hz);
static void pace_30(void) { pace_hz(30); }
static uint64_t g_cc_off_rel;
#define CV_GOV_FULL 0u
#define CV_GOV_CHEAP 2u
#define CV_GOV_OFF 3u
static volatile uint32_t cv_gov_more;        /* multiplier Auto to the governor */
static uint32_t cv_gov_tier, cv_gov_meas_backoff = 1u; static int cv_need_cold;   /* backoff: no cheaper tier to try; "lite" below has one */
static double lite;                          /* > 0: LITE costs this part of the canvas, and a small governor takes it when it is asked to */
static int cv_gov_c236_route(void) { return 0; }
static int net;                              /* 1: the net makes the pairs on tier FULL (the game's vectors), Auto asks for no cheaper tier */
static int cv_gov_net_lost(void) { return net; }
static void cv_gov_reset(void) { cv_gov_tier = 0u; }
static volatile uint32_t cv_plan_multi;
static int no_vec;                           /* 1: a title without game vectors */
static int cv_gov_no_vec(void) { return no_vec; }
/* FREE60: canvas_live.h's names, and the clock of the game */
static uint32_t cv_keep_only, cv_moved_seq, keep_n, cv_st_now;
static float cv_moved, move_px;              /* move: how much the picture changes per ms of the game's clock; 0: it stands still */
static int film_at, film_to;                 /* between these frames it changes by chance: cuts and flashes */
static int clock_lag, clock_mean;            /* the picture of frame n shows the time frame n - clock_lag began; or its clock is a mean of so many intervals */
static int gov_off; static uint32_t pend_bad;    /* pend_bad: the game was told another number of waiting flips than its own */
static MidLru g_mid_lru;

/* ---- the rest of the hook: nothing here decides about time ---- */
typedef struct { int busy; } Scr;
static Scr s_flip_scr[4];
static int fg_submit_try_enter(int a, int b) { (void)a; (void)b; g_fg_submitting++; return 1; }
static void fg_submit_leave(void) { g_fg_submitting--; }
static int spare_enter(void) { return 1; }   // spare.h, its own test
static void pyr_cache_invalidate(void) {}
static void lat_fifo_push(uint32_t b, int64_t a, uint64_t t, uint64_t s, uint64_t p) { (void)b; (void)a; (void)t; (void)s; (void)p; }
static void rec_shift_note_event(const char *w) { (void)w; }
static uint32_t fault_n;                     /* errors the canvas was told of: FG off for the session in the end */
static int last_canvas;
static void canvas_submit_error(int32_t rc) { fault_n += rc != 0; if (!rc) last_canvas = -1; }   /* never sent: nothing to wait for */
static void late60_note_good_fg_frame(void) {}
static void camvec_note_good_fg_frame(void) {}
static void pro_cv_note_good_fg_frame(void) {}
static int tb_title(void) { return 0; }
static int64_t tb_tag_real_arg(int64_t a) { return a; }
static void rig_track(uint32_t i); static void on_flip_2buf_track(uint32_t i) { rig_track(i); }
static uint32_t tile_idx_now(void) { return 0u; }
static void cvmap_note(uint32_t r, uint32_t i, uint32_t m, uint32_t t, uint32_t s, uint32_t n) { (void)r; (void)i; (void)m; (void)t; (void)s; (void)n; }
static int fgs_canvas_why_now(void) { return 0; }
static void fgs_note(int w) { (void)w; }
enum { FGW_NO_ROOM };
static void fgs_pass(int w, int vout, const char *what) { (void)w; (void)vout; (void)what; }
static int plate_us, plate_f = -1;           /* > 0: the counter is on; the last frame that had its pass */
static int cv_osd_pipeline_ok(void) { return plate_us > 0; }
static volatile uint32_t *g_osd_done; static uint32_t g_osd_done_seq;
static volatile int g_menu_open; static volatile uint64_t g_osd_toast_until, g_menu_ask;
typedef struct { uint64_t va; uint32_t w, h, pitch; } OsdPic;
static OsdPic osd_picture(int32_t handle, uint32_t idx) { (void)handle; (void)idx; OsdPic p = { 0 }; return p; }
static void osd_real_set(int32_t handle, uint32_t idx) { (void)handle; (void)idx; }
static void canvas_osd_unsent(void) {}
static uint32_t pic_flush_bytes(uint32_t p, uint32_t h, uint32_t t) { (void)t; return p * h * 4u; }
static uint64_t wd_mid; static size_t wd_bytes;
static void prodiag_wd_pair(int sent, uint64_t mid, uint32_t slot, uint32_t seq, size_t n) { (void)sent; (void)mid; (void)slot; (void)seq; (void)n; }
static uint32_t build_dcb_canvas_osd(uint32_t **m, uint64_t b, uint32_t w, uint32_t h, uint32_t p, uint32_t t, uint32_t s, uint32_t sl, uint32_t sq, const uint32_t *tail)
{ (void)m; (void)b; (void)w; (void)h; (void)p; (void)t; (void)s; (void)sl; (void)sq; (void)tail;
  if (plate_us <= 0) return 0u;
  plate_f = cur_frame; g_osd_done = &osd_label; g_osd_done_seq = (uint32_t)cur_frame + 1u; return 100u; }
static uint32_t cv_osd_splice_canvas_dcb(uint32_t *m, uint32_t n, uint64_t b, uint64_t mid, uint32_t p, uint32_t t, uint32_t s, uint32_t f)
{ (void)m; (void)b; (void)mid; (void)p; (void)t; (void)s; (void)f; return n; }
static uint32_t cv_osd_splice_canvas_dcb_multi(uint32_t *m, uint32_t n, uint64_t b, const uint64_t *mid, uint32_t nm, uint32_t p, uint32_t t, uint32_t s, uint32_t f)
{ (void)m; (void)b; (void)mid; (void)nm; (void)p; (void)t; (void)s; (void)f; return n; }
static void gv_frame_end(void) {}
static void gv_note_flip_dt(uint64_t t) { (void)t; }
static int g_vt_hooked; static uint32_t g_vt_n;
#define VT_N 1u
static void vt_dump(void) {}
static int vout_gpu_flip_title(void) { return 0; }
#ifndef STAGE
#define STAGE(...) ((void)0)
#endif
static void vout_prepare_flip_tail(uint32_t *t) { (void)t; }
static int32_t vout_submit_and_flip(uint32_t *m, uint32_t n, int32_t h, uint32_t i, uint32_t mode, int64_t a);
static const uint32_t k_nop64_pkt[64] = { 0xC03E1000u };
static uint32_t dummy_dcb[4096];             /* a list of ours: 100 dwords, with plate the last 64 are the place for a flip */

/* ---- the canvas table of a slot: which phase each generated frame is made for ---- */
#define CV_FT_CTRL @FT_CTRL@
#define CV_FT_MID0 @FT_MID0@
#define CV_FT_MID1 @FT_MID1@
#define CV_SLOT_BYTES 0x8000u
#define CV_SFENCE() ((void)0)
static uint8_t cv_ctl_mem[4 * CV_SLOT_BYTES];
static uint8_t *cv_ctl = cv_ctl_mem;
static int g_cv_720;
static uint64_t bound[4][CV_SLOT_BYTES / 4];   /* the address a T# of the slot's table points at */
static uint32_t slot_nm[4];
static int cur_cold, mid_f = -1;
static int cur_keep; static int64_t keep_ns;     /* FREE60: this frame only keeps the canvas going; what that costs */
static uint32_t again_n;                     /* a pair made for a frame whose generated frame is out already */
static uint32_t busy_skips, copies_n, last_canvas_seq;
@TWO_DECL@
@LIGHT_DECL@
static int64_t copy_ns;                      /* > 0: the canvas time of a hitch or cold pair (copies of the real frame); 0: hitches are not looked at */
static uint32_t cv_last_dt, cv_dt_seen[2];
@HITCH_FN@
static void bind_texture(uint32_t *t, uint64_t a)
{
    uint32_t off = (uint32_t)((uint8_t *)t - cv_ctl), s = off / CV_SLOT_BYTES;
    bound[s][(off % CV_SLOT_BYTES) / 4u] = a;
}
#define canvas_scene_texture(t, a, ...) bind_texture((t), (a))
#define CV_C236 1
static uint32_t cv_pend_c236, use_c236;      /* 1: the 2.36 tier made this frame (x2 only) */
static uint32_t c236_n, c236_in, c236_was;   /* its frames, its (cold) entries */
@PHASE_FUNCS@
static void canvas_phases_code(uint32_t *t, const uint64_t *mid_addrs, uint32_t n_mids_out, uint32_t slot)
{
    uint64_t mid = mid_addrs[0];
    const uint32_t ft_mode = 0u, sf_kind = 0u, ft_is_gv = 0u, pitch = 1920u, tile = 0u, dfmt = 10u;
    (void)mid; (void)ft_mode; (void)sf_kind; (void)ft_is_gv; (void)pitch; (void)tile; (void)dfmt; (void)slot;
    @NATIVE_MID@
    if (n_mids_out >= 2u) {
        @PHASE_CODE@
    }
}
/* the phase of a generated frame as the GPU will read it: 1/2 from the writer that has no phase input (x2), else ft_ctrl; the middle one of x4
   as the net's pc_out_t reads it (without the net it is made for 1/2) */
static uint32_t mid_phase(uint32_t slot, int buf)
{
    uint32_t *t = (uint32_t *)(cv_ctl + slot * CV_SLOT_BYTES);
    if (!g_canvas_mode || cv_pend_c236) {    /* phase8: the override, 0 = its own 1/2 */
        uint32_t o = ((uint32_t *)(g_gpu + SLOT0 + slot * SLOT_SZ + 0xB00))[29] >> 16;
        return o ? o : 32768u;
    }
    uint64_t a = g_buf[buf];
    if (slot_nm[slot] >= 2u) {
        if (bound[slot][CV_FT_MID0 / 4u] == a) return t[CV_FT_CTRL / 4u] & 0xFFFFu;
        if (bound[slot][CV_FT_MID1 / 4u] == a) return t[CV_FT_CTRL / 4u + 1u] & 0xFFFFu;
    }
    if (bound[slot][16] == a) return slot_nm[slot] == 3u ? t[CV_FT_CTRL / 4u + 2u] & 0xFFFFu : 32768u;
    printf("ERR no writer for buffer %d\n", buf);
    exit(3);
}
static int canvas_release_blocked(void) { return last_canvas >= 0 && gpu_done_frame < last_canvas; }
static uint32_t canvas_build_multi(uint32_t **out, uint64_t B, const uint64_t *mid_addrs, uint32_t n_mids_out,
                                   uint32_t pitch, uint32_t tile, uint32_t slot, uint32_t seq, uint32_t dt_us,
                                   uint32_t route, int32_t handle, const uint32_t *mid_indices, const uint32_t *tail)
{
    made_of[cur_frame & 0xFFFF] = B;
    (void)out; (void)pitch; (void)tile; (void)seq; (void)dt_us; (void)route; (void)handle; (void)tail;
    /* canvas_build_locked: the frame before is still on the GPU -> a native frame; the frame after a gap is cold (the
       generated frames are copies of the new real one) */
    @TWO@
    if (last_canvas >= 0 && gpu_done_frame < last_canvas) { @LIGHT_SKIP@ busy_skips++; return 0u; }
    @TWO_LABEL@
    if (gov_off) return 0u;                  /* off_from .. off_to: the governor is on tier OFF */
    @LIGHT@
    if (last_canvas > 0) {
        cv_moved = (float)((double)(content[last_canvas] - content[last_canvas - 1]) / 1e6 * move_px);
        if (last_canvas >= film_at && last_canvas < film_to) { static uint32_t s = 7u; s = s * 1103515245u + 12345u; cv_moved = (float)(s >> 16 & 1023u) / 1023.f; }
        cv_moved_seq = last_canvas_seq;
    }
    last_canvas_seq = seq;
    cur_cold = last_canvas != cur_frame - 1;
    again_n += mid_f == cur_frame;
    if (copy_ns) {
        @HITCH@
        cv_last_dt = dt_us;
        if (hitch || cur_cold) { cur_cold = 1; copies_n++; cv_last_dt = 0; }   /* canvas_harvest: a copy forgets it, before the next build */
    }
    last_canvas = cur_frame;
    @TWO_SENT@
    if (cv_keep_only) { keep_n++; cur_nm = 0; cur_keep = 1; return 100u; }
    slot_nm[slot] = n_mids_out;
    cv_pend_c236 = use_c236 && n_mids_out == 1u && !cv_plan_multi;
    c236_n += cv_pend_c236; c236_in += cv_pend_c236 && !c236_was; c236_was = cv_pend_c236;
    ((uint32_t *)(g_gpu + SLOT0 + slot * SLOT_SZ + 0xB00))[29] = mid_indices[0];
    canvas_phases_code((uint32_t *)(cv_ctl + slot * CV_SLOT_BYTES), mid_addrs, n_mids_out, slot);
    cur_nm = (int)n_mids_out;
    for (uint32_t i = 0; i < n_mids_out; i++) cur_mid_buf[i] = (int)mid_indices[i];
    return 100u;
}
static uint32_t canvas_build(uint32_t **out, uint64_t B, uint64_t mid, uint32_t pitch, uint32_t tile, uint32_t slot,
                             uint32_t seq, uint32_t dt_us, uint32_t route, int32_t handle, uint32_t mid_index,
                             const uint32_t *tail)
{
    return canvas_build_multi(out, B, &mid, 1u, pitch, tile, slot, seq, dt_us, route, handle, &mid_index, tail);
}
static int cur_buf;
@TRACK@
static int sent_f = -1;                      /* the last frame whose work the GPU has */
static uint32_t cur_slot;
static int early;                            /* 1: the game's own command buffers reach the GPU before the flip hook, 0: with the flip */
static void push_job(int game_buf)   /* cur_nm 0: a native frame */
{
    sent_f = cur_frame;                  /* taken: the game waits for no frame it gave up */
    Job *j = &jq[jw++ % JMAX];
    memset(j, 0, sizeof(*j));
    j->frame = cur_frame; j->game_buf = game_buf; j->nm = cur_nm;
    for (int i = 0; i < cur_nm; i++) j->mids[i] = cur_mid_buf[i];
    if (cur_nm) { j->lbl = g_done; j->seq = g_last_seq; }
    j->game_ns = cur_game_ns; j->canvas_ns = (int64_t)(cost_ns[cur_nm] * (lite > 0 && cv_gov_tier ? lite : 1.0));
    j->write_ns = write_ns[cur_nm] && write_ns[cur_nm] < j->canvas_ns ? write_ns[cur_nm] : j->canvas_ns;
    @LIGHT_COST@
    if (copy_ns && cur_nm && cur_cold) j->canvas_ns = j->write_ns = copy_ns;
    if (cur_keep) { j->canvas_ns = keep_ns; j->write_ns = 0; }
    if (plate_f == cur_frame && !cur_nm && !cur_keep) { j->plate = 1; j->canvas_ns = j->write_ns = (int64_t)plate_us * 1000; }
    if (early) { j->part = 2; j->game_ns = 0; }
}
static void push_game_job(int game_buf)
{
    Job *j = &jq[jw++ % JMAX];
    memset(j, 0, sizeof(*j));
    j->frame = cur_frame; j->game_buf = game_buf; j->part = 1; j->game_ns = cur_game_ns;
}
/* GPU work a game sends at the start of its frame (shadows, depth): behind the pair before in the ring, and the frame after waits for it */
static void push_front_job(int frame, int64_t ns)
{
    Job *j = &jq[jw++ % JMAX];
    memset(j, 0, sizeof(*j));
    j->frame = frame; j->game_buf = -2; j->part = 3; j->game_ns = ns;
}
static int list_free = -1;
static void push_list(int frame)             /* eop=2: the whole GPU work of a frame */
{
    Job *j = &jq[jw++ % JMAX];
    memset(j, 0, sizeof(*j));
    j->frame = frame; j->game_buf = frame == list_free ? -2 : frame % nbuf_game; j->part = 1; j->game_ns = (int64_t)(eop_gpu[frame] * 1000);
    rig_sent();
}
static int cur_kind;
static uint32_t over_n, lost_n, miss_n;      /* flips into a full queue; frames of the game not shown though the hook said yes; the vout wait for the canvas was too short */
static uint32_t twice_n, orphan_n;           /* the game's work sent a second time; flips of a frame whose work was refused */
static uint32_t blank_n;                     /* shown though its work never went to the GPU */
static uint32_t dup_n, given_n;              /* a frame of the game taken twice; frames it gave up after `tries` refusals */
static int64_t hook_max, hold_max;           /* the longest stay of the game's thread in one call, and in the hold behind it */
static int refused_f = -1, real_f = -1, game_rc;
static int dcb_mem_ok(uintptr_t a, size_t n) { (void)a; (void)n; return 1; }
#include "flip_stats.h"   /* the real counters of large flips */
static uint32_t game_list[64];               /* the game's command list: the same memory for every frame, other contents */
static int game_handle = 1;                  /* the one the game flips with now */
static int drop, drop_f = -1;                /* every so many frames the first flip is refused, once */
static int ups; static void ups_late(uint32_t i) { (void)i; }
static void **rig_own;                       /* the lists of the game as they came: a second call with them carries its work again */
static int push_flip(int buf, int ready)     /* a full queue refuses it */
{
    if (qn >= @FIFO@) { over_n++; return (int32_t)0x80290012; }      /* what VideoOut says then */
    orphan_n += refused_f == cur_frame;
    if (eop == 2) wrong_n += is_mid(buf) ? made_of[cur_frame & 0xFFFF] != g_buf[cur_buf] : buf != cur_buf;
    if (!is_mid(buf)) { dup_n += real_f == cur_frame; blank_n += sent_f != cur_frame; real_f = cur_frame; } else mid_f = cur_frame;
    Flip f; f.buf = buf; f.frame = cur_frame; f.ready = ready;
    f.kind = is_mid(buf) ? ++cur_kind : 0;
    f.t_q16 = is_mid(buf) && !cur_cold ? mid_phase(cur_slot, buf) : 65536u;
    f.at = T;
    q[qn++] = f;
    if (qn > qpeak) qpeak = qn;
    return 0;
}
@GUARD_DECL@
static int g_mid_last; static uint64_t g_pair_t;
static int32_t gnm_submit_and_flip_raw(int wl, uint32_t w, uint32_t c, void **d, uint32_t *s, void **cc, uint32_t *cs, uint32_t h, uint32_t index, uint32_t m, int64_t a)
{
    (void)wl; (void)w; (void)c; (void)d; (void)s; (void)cc; (void)cs; (void)h; (void)m; (void)a;
    @GUARD@
    if (first_flip || (d == rig_own && refused_f == cur_frame)) {
        first_flip = 0; refused_f = -1;
        if (drop && cur_frame % drop == 0 && drop_f != cur_frame) { drop_f = refused_f = cur_frame; return (int32_t)0x8029001c; }
        if (qn >= @FIFO@) { refused_f = cur_frame; over_n++; return (int32_t)0x80290012; }
        twice_n += sent_f == cur_frame; sent_f = cur_frame;
        push_job(cur_buf);
    }
    int32_t r = push_flip((int)index, gpu_done_frame >= cur_frame);
    @MID_LAST@
    return r;
}
static int64_t drv_hold; static int drv_always;
static int32_t vout_submit_dcb(uint32_t *m, uint32_t n)
{
    (void)m; (void)n;
    for (int64_t end = T + drv_hold; (jr != jw || drv_always) && T < end;) advance_to(T + STEP_NS);
    push_job(cur_buf); return 0;
}
static int g_ahead_front, g_ahead_ended; static uint64_t g_ahead_gap, g_last; static void ahead_gnm(void); static void ahead_raw(int32_t *index, uint32_t *mode, int64_t *arg);
static int32_t vo_submit_flip_raw(int32_t h, int32_t index, uint32_t mode, int64_t a)
{
    (void)mode; (void)a;
    @AHEAD_RAW@
    wrong_n += h != game_handle;
    wrong_n += g_ahead_front != 0;           /* the game has not called for a flip */
    @GUARD@
    if (drop && is_mid(index) && cur_frame % drop == 0) return -1;
    if (plate_f == cur_frame && !cur_nm && osd_label != (uint32_t)cur_frame + 1u) plate_late++;
    int32_t r = push_flip((int)index, 1); @MID_LAST@ return r;
}
static int32_t vout_submit_and_flip(uint32_t *m, uint32_t n, int32_t h, uint32_t i, uint32_t mode, int64_t a)   /* a flip of the GPU, behind our list in the ring */
{
    (void)m; (void)n; (void)h; (void)mode; (void)a;
    if (plate_us <= 0) return -1;
    if (qn >= @FIFO@) { over_n++; return (int32_t)0x80290012; }
    push_job(cur_buf);
    return push_flip((int)i, 0);
}
static int canvas_wait_screen(uint32_t slot, uint32_t seq)
{
    (void)slot; (void)seq;
    int64_t end = T + @WAIT_SCREEN@;
    while (gpu_done_frame < cur_frame && T < end) sceKernelUsleep(50);
    miss_n += gpu_done_frame < cur_frame;
    return gpu_done_frame >= cur_frame;
}

/* ---- main.c ---- */
static int32_t hfr_desired_flip_rate(void);
@VOUT_LETGO@
static void rig_sent(void) { @RIG_SENT@ }
@MAIN_FUNCS@
static void hz_sync_flip_rate_hw(void) { hw_rate = hfr_desired_flip_rate(); g_hw_flip_rate_applied = hw_rate; }
static void rig_canvas_done(uint64_t done_us) { (void)done_us; @CANVAS_DONE@ }
@MAIN_EXTRA@
static int rig_polls(void) { @POLLS@ }

static int fg_on = 1;                        /* 0: frame generation is off, the game's own frames only */
static uint64_t tick_last;
static void tick_block(uint32_t n)
{
    double dt = (double)(T - (int64_t)tick_last) / 1e6;
    tick_last = (uint64_t)T;
    @TICK@
    @FULL_TICK@
}

static void hook_gnm(uint32_t index, uint64_t raw_dt_us)
{
    uint64_t t_hook_in = sceKernelGetProcessTime();
    uint64_t dt_enter_us = g_last_submit_enter_t ? (t_hook_in - g_last_submit_enter_t) : 33366ull;
    static uint32_t prev = 0, prev2 = 0;
    @VL_GNM@
    const int has_wl = 0, can_fg8 = 1, want_fg = fg_on@MID_WANT@, hib_skip = 0, dcb8 = 1; const uint32_t workload = 0, count = 1, handle = 1, flipMode = 1;
    const int64_t flipArg = 0; const uint32_t tail_dw = 64; const uint32_t *tail64 = k_nop64_pkt, *tail = k_nop64_pkt;
    void *gl[1] = { game_list }; uint32_t gs[1] = { sizeof(game_list) };
    void **dcb = gl, **ccb = NULL, **d2 = NULL, **c2 = NULL; uint32_t *dcbSz = gs, *ccbSz = NULL, *s2 = NULL, *cs2 = NULL;
    void **own_d = dcb, **own_c = ccb; uint32_t *own_s = dcbSz, *own_cs = ccbSz; const uint32_t own_n = count; (void)own_d; (void)own_s; (void)own_n; (void)own_c; (void)own_cs;
    rig_own = own_d;
    game_list[1] = (uint32_t)cur_frame;
    @OWED_GNM@
    uint32_t *mine = dummy_dcb, *fb = dummy_dcb, *fb2 = dummy_dcb, *fb3 = dummy_dcb;
    uint32_t slot = g_flips & 3u, n = 0, flip_idx = index, show_idx = index, mid2_flip_idx = 0, mid3_flip_idx = 0, ncount = 1;
    int second_flip = 0, third_flip = 0, fourth_flip = 0, cv_built = 0, sp_on = 0, fr = -1, fss = -1; uint32_t fifo_wait_us = 0u;
    uint32_t hold_mid_us = 0; uint64_t shq_wait = 0, ft_own_us = 0;
    (void)ncount; (void)ft_own_us; (void)n;
    cur_slot = slot; first_flip = 1; cur_kind = 0; cur_nm = 0; cur_keep = 0;
    @GNM_CANVAS@
    }
    if (!g_canvas_mode && want_fg) {
        uint32_t mi1 = (uint32_t)g_mbase + g_flips % (uint32_t)g_nmid;
        const int two_mids = 0;
        __atomic_store_n(&g_pair_slots, 2u, __ATOMIC_RELEASE);
        ((uint32_t *)(g_gpu + SLOT0 + slot * SLOT_SZ + 0xB00))[29] = pll_predict_t_interp_q16((int32_t)handle, sceKernelGetProcessTime(), dt_enter_us, hold_mid_us) << 16;
        @GNM_CLASSIC_SLOTS@
        flip_idx = mi1; second_flip = 1; cur_nm = 1; cur_mid_buf[0] = (int)mi1;
    }
    int pace_p2 = (int)prev2, pace_p1 = (int)prev;
    prev2 = prev; prev = index;
    @GNM_NATIVE@
    static int last_show = -1;
    int pace_pre = (g_cfg.pace_order == 1) ? 1 : (g_cfg.pace_order == 2) ? 0 : pacefix_pre_auto();
    @GNM_TAIL@
                }
    game_rc = rc;
}

static int pair236;
static void hook_vout(uint32_t u_idx, uint64_t raw_dt_us)
{
    uint64_t t_hook_in = sceKernelGetProcessTime();
    uint64_t dt_enter_us = g_vo_last_submit_enter_t ? (t_hook_in - g_vo_last_submit_enter_t) : 33366ull;
    static uint32_t prev = 0, prev2 = 0;
    @VL_FLIP@
    const int can_fg8 = 1, want_fg = fg_on@MID_WANT@, fg_now = want_fg, hib_skip = 0, dcb8 = 1; const int32_t handle = game_handle; int32_t index = (int32_t)u_idx; uint32_t mode = 1;
    int64_t arg = 0;
    @OWED_VO@
    uint32_t vf = g_vo_submit_flips, slot = vf & 3u, n = 0, flip_idx = u_idx, show_idx = u_idx, mid2_flip_idx = 0, mid3_flip_idx = 0;
    uint32_t *mine = dummy_dcb;
    int second_flip = 0, third_flip = 0, fourth_flip = 0, cv_built = 0, sp_on = 0, fr = -1; uint32_t fifo_wait_us = 0u;
    uint32_t hold_mid_us = 0;
    cur_slot = slot; first_flip = 1; cur_kind = 0; cur_nm = 0; cur_keep = 0;
    @VO_CANVAS@
    }
    if (pair236 && !g_canvas_mode && want_fg) {
        flip_idx = (uint32_t)g_mbase + vf % (uint32_t)g_nmid; second_flip = 1; n = 36u;
        cur_nm = 1; cur_mid_buf[0] = (int)flip_idx;
    }
    int pace_p2 = (int)prev2, pace_p1 = (int)prev;
    prev2 = prev; prev = u_idx;
    if (n == 0 && (g_canvas_mode || !want_fg)) {   /* the end of the hook: the game's own flip */
        g_vo_last_submit_enter_t = sceKernelGetProcessTime();
        if (sent_f != cur_frame) push_job((int)u_idx);
        sent_f = cur_frame;
        @NATIVE_ROOM@
        game_rc = vo_submit_flip_raw(handle, index, mode, arg);
        @LOCK_VO@
        return;
    }
    static int vo_last_show = -1;
    int pace_pre = (g_cfg.pace_order == 1) ? 1 : (g_cfg.pace_order == 2) ? 0 : pacefix_pre_auto();
    @VO_TAIL@
    game_rc = vr1;
}

static int64_t last_flip_hook; static uint32_t begun_ahead, held_n, slots_n;
int32_t sceVideoOutSubmitFlip_hook(int32_t handle, int32_t index, uint32_t mode, int64_t arg)   /* eop=2 */
{
    @AHEAD_FLIP@
    game_rc = 0;
    g_vo_submit_flips++;
    tick_block(g_vo_submit_flips);
    uint64_t raw = last_flip_hook ? (uint64_t)(T - last_flip_hook) / 1000ull : 33366ull;
    last_flip_hook = T;
    @FIRST_LOOK@
    hook_vout((uint32_t)index, raw);
    return game_rc;
}
/* ---- the game ---- */
static double arg_d(int argc, char **argv, const char *k, double d)
{
    size_t n = strlen(k);
    for (int i = 1; i < argc; i++) if (!strncmp(argv[i], k, n) && argv[i][n] == '=') return atof(argv[i] + n + 1);
    return d;
}
#define A(k, d) arg_d(argc, argv, k, d)
int main(int argc, char **argv)
{
    int hz = (int)A("hz", 60), vout = (int)A("vout", 0), gnm_from = (int)A("gnm_from", -1), gnm_to = (int)A("gnm_to", -1), frames = (int)A("frames", 600);
    double vb_us = A("hz50", 0) ? 20000.0 : A("vb_us", 16683.333);
    vb_ns_num = (int64_t)(vb_us * 1e6 + 0.5);
    vb_phase = (int64_t)(A("phase_us", 3000) * 1000);
    vb_n = -1;
    g_out_hz = hz; g_last_hz_x10 = hz == 120 ? 1199u : hz == 100 ? 1000u : 599u;
    g_pll_period_q8 = hz == 120 ? ((8341u << 8) | 171u) : hz == 100 ? (10000u << 8) : ((16683u << 8) | 85u);
    g_vb_win_q8 = (uint32_t)(vb_us * 256.0 + 0.5);
    g_cfg.framegen = 1; g_cfg.fps_lock = (int)A("fps_lock", @LOCK_DEFAULT@); g_cfg.fg_mult = (int)A("mult", 2); g_cfg.target_hz = hz;
    g_auto_route = (int)A("auto", 1);
    if ((g_cfg.force_fg = (int)A("force_fg", 0)) != 0) { g_ff.on = 1; g_ff.lock = g_cfg.fps_lock; g_ff.route = g_auto_route; g_cfg.fps_lock = 30; g_auto_route = 0; }
    g_is_neo = (int)A("neo", 0); @LITE@
    g_nmid = (int)A("nmid", 1); g_canvas_mode = (int)A("canvas", 1);
    g_game_flip_rate = (int)A("game_rate", 0); g_lock_rate = (int)A("lock_rate", 0); pace_timer_cfg = (int)A("timer", 0); g_cfg.pace_order = (int)A("pace_order", 0);
    nbuf_game = g_ngame = (int)A("nbuf", 3);
    if (nbuf_game > g_mbase) g_mbase = nbuf_game;   /* ours lie behind the game's */
    int inflight = (int)A("inflight", 2);
    int64_t lim = (int64_t)(A("limit_us", 0) * 1000);
    const int fast_at = (int)A("fast_at", -1), fast_to = (int)A("fast_to", -1);   /* sub=1: a load or a menu without the limiter of the game */
    const int64_t lim_was = lim, fast_ns = (int64_t)(A("fast_us", 0) * 1000);
    const int64_t late_ok = (int64_t)(A("limit_catch", 1000) * 1000);   /* a frame up to this late keeps the limiter's beat: the next one catches up */
    cost_ns[1] = (int64_t)(A("c1", 5200) * 1000); cost_ns[2] = (int64_t)(A("c2", 4000) * 1000); cost_ns[3] = (int64_t)(A("c3", 8300) * 1000);
    /* w1..w3: how much of c1..c3 waits for the buffers; 0 = all of it */
    write_ns[1] = (int64_t)(A("w1", 0) * 1000); write_ns[2] = (int64_t)(A("w2", 0) * 1000); write_ns[3] = (int64_t)(A("w3", 0) * 1000);
    for (int i = 0; i < 16; i++) g_buf[i] = 0x100000ull * (uint64_t)(i + 1);
    @SETUP@
    g_submit_free = 2 * (int)A("submit_free", 0); g_submit_own = (int)A("submit_own", 0) & 1; @THERE@   /* 1: own pace, 3: and the wait for the display */
    g_pacefix = (int)A("pacefix", @WAY@);
    use_c236 = (uint32_t)A("c236", 0); latch_ns = (int64_t)(A("latch", 0) * 1000);
    @P60_ARG@
    if (A("hz50", 0)) g_pll_period_q8 = 20000u << 8;
    const int cpu_wait = (int)A("cpu_wait", 0), rate_from = (int)A("rate_from", 0);
    @TWO_ARG@
    @LIGHT_ARG@
    const int64_t front_ns = (int64_t)(A("front", 0) * 1000); copy_ns = (int64_t)(A("copy", 0) * 1000);
    no_vec = (int)A("no_vec", (double)use_c236);
    tick_ns = (int64_t)(A("tick_us", 0) * 1000);
    rate_works = (int)A("rate_works", 0);
    clock_lag = (int)A("clock_lag", 0); clock_mean = (int)A("clock_mean", 0); move_px = (float)A("move", 0); film_at = (int)A("film_at", 0); film_to = (int)A("film_to", 0); keep_ns = (int64_t)(A("keep", 0) * 1000);
    fg_on = (int)A("fg", 1);
    if (!fg_on) { g_cfg.framegen = 0; g_fg_off = 1; }
    int limit_from = (int)A("limit_from", 0);   /* the game's limiter begins at this frame */
    early = (int)A("early", 0); drop = (int)A("drop", 0); mute_at = (int)A("mute_at", -1); ahead_at = (int)A("ahead_at", -1);
    free_from = (int)A("free_from", -1); free_to = (int)A("free_to", 0); mon_lag_in = (int)A("mon_lag_in", 0); mon_lag_ns = (int64_t)(A("mon_lag", 0) * 1000);
    cv_gov_tier = (uint32_t)A("tier", 0);
    lite = A("lite", 0); net = (int)A("net", 0);
    if ((int)A("native60", 0)) { g_detected_60fps = 1; g_hfr_60_regime = hz >= 100; }   /* the frame-120 auto-detect */
    hz_sync_flip_rate_hw();
    static double cpu_us[1 << 16], gpu_us[1 << 16];
    if (frames > (1 << 16)) frames = 1 << 16;
    for (int i = 0; i < frames; i++) if (scanf("%lf %lf", &cpu_us[i], &gpu_us[i]) != 2) { printf("ERR trace\n"); return 2; }
    static int64_t handed[1 << 16];
    static uint32_t plan_log[1 << 16][3];
    static int64_t f60_log[1 << 16][2];          /* FREE60: runs, a frame's time to its refresh */
    static uint32_t in_log[1 << 16][5];          /* what its start is decided by: see Run.held */
    static uint64_t due_log[1 << 16];            /* ROOM60: the refresh the pair's first generated frame is planned for */
    int64_t grid = 0, last_hook = 0;
    uint32_t gov_seen[2] = { 0u, 0u }, gov_changes = 0u, reg_changes = 0u;
    int reg_seen = 0;
    const int fg_until = (int)A("fg_until", -1), fg_from = (int)A("fg_from", 0), still_at = (int)A("still_at", -1), hz2_at = (int)A("hz2_at", -1), tries = (int)A("tries", 100000);
    T = 1000000;
    eop = (int)A("eop", 0); eop_depth = (int)A("depth", 2); eop_cpu = cpu_us; eop_gpu = gpu_us; eop_frames = frames; eop_lim = lim;
    if (eop) early = 1;
    plate_us = (int)A("plate", 0); drv_hold = (int64_t)(A("drv_hold", 0) * 1000); drv_always = (int)A("drv_always", 0); pair236 = (int)A("pair236", 0);
    if (plate_us > 0) dummy_dcb[100 - 64] = k_nop64_pkt[0];
    static int64_t p_start[1 << 16], p_ready[1 << 16], took[1 << 16], h_end[1 << 16];
    const int sub = (int)A("sub", 0), depth = (int)A("depth", 3), place = (int)A("place", 0), stall_at = (int)A("stall_at", -1);
    const int64_t own_ns = (int64_t)(A("own", 400) * 1000), stall_ns_in = (int64_t)(A("stall_us", 0) * 1000);   /* one long stay in the hook: the set-up */
    inject_at = (uint32_t)A("inject", 0);
    const int other_from = (int)A("other", -1), turn_at = (int)A("turn", -1);
    @AHEAD_ARG@
    for (int k = 0; k < frames; k++) {
        rig_load = (int)A("load", 0) && k >= fast_at && k < fast_to;   /* that stretch is a loading screen */
        if (eop == 2) {
            static int64_t beat;
            if (!k) push_list(0);
            if (turn_at >= 0 && k > turn_at) { @AHEAD_LIST@ push_list(k); }
            const int next = k + 1 < frames;
            began[k] = content[k] = T;
            if (next) advance_to(T + (int64_t)(cpu_us[k + 1] * 1000));
            for (int64_t t0 = T; eop_done < k; advance_to(T + STEP_NS)) if (T - t0 > 2000000000) { printf("ERR the GPU hangs at frame %d\n", k); return 5; }
            if (lim) { if (T < beat + lim) advance_to(beat + lim); beat = T - (beat + lim) < 1000000 ? beat + lim : T; }
        } else if (eop) {                                                            /* the thread that flips */
            for (int64_t t0 = T; eop_done < k; advance_to(T + STEP_NS)) if (T - t0 > 2000000000) { printf("ERR the GPU hangs at frame %d\n", k); return 5; }
        } else if (sub) {
            int64_t s = k ? p_ready[k - 1] : T;
            if (k >= depth && h_end[k - depth] > s) s = h_end[k - depth];     /* the queue is full */
            while (k - inflight >= 0 && gpu_done_frame < (k - inflight > sent_f ? sent_f : k - inflight)) { advance_to(T + STEP_NS); if (T > s) s = T; }
            lim = k >= fast_at && k < fast_to ? fast_ns : lim_was;
            if (lim) { if (s < grid + lim) s = grid + lim; grid = (s - (grid + lim) < late_ok) ? grid + lim : s; }
            @PLACE@
            p_start[k] = began[k] = content[k] = s; p_ready[k] = s + (int64_t)(cpu_us[k] * 1000);
            if (T < p_ready[k]) advance_to(p_ready[k]);                       /* the thread waits for the frame, or the frame has waited for the thread */
            took[k] = T;
            advance_to(T + own_ns);
        } else {
        if (lim && k >= limit_from && k < (int)A("limit_to", 1 << 30)) { if (T < grid + lim) advance_to(grid + lim); grid = (T - (grid + lim) < late_ok) ? grid + lim : T; }
        for (int64_t t0 = T; k - inflight >= 0 && gpu_done_frame < (k - inflight > sent_f ? sent_f : k - inflight); advance_to(T + STEP_NS)) {   /* frames in flight */
            if (still_t1 - still_t0 > 500000000000ll && T - t0 > 60000000000ll) { frames = k; goto stopped; }   /* the display never moves again: the game waits for its GPU */
            if (T - t0 > 1000000000 + (still_t1 - still_t0)) { printf("ERR the GPU hangs at frame %d\n", k); return 5; }
        }
        cv_rate = k >= rate_from; cv_stop_why = k >= (int)A("stop_from", 1 << 30);
        while (cpu_wait && buf_busy(k % nbuf_game, k)) advance_to(T + STEP_NS);
        if (front_ns) {
            while (front_done < k - 1) advance_to(T + STEP_NS);
            push_front_job(k, front_ns);
        }
        began[k] = T;
        {   /* the engine's clock */
            int64_t s = began[k > clock_lag ? k - clock_lag : 0];
            int a = clock_mean < k ? clock_mean : k;
            content[k] = clock_mean && a ? content[k - 1] + (began[k] - began[k - a]) / a : s;
        }
        advance_to(T + (int64_t)(cpu_us[k] * 1000));
        }
        @F60_START@
        if (g_rel_t) {   /* flip_inner_ex: the game's own time release -> hand-over */
            uint64_t us = sceKernelGetProcessTime() - g_rel_t;
            g_rel_t = 0;
            @P60_OWN@
            g_cpu_ema_us = g_cpu_ema_us ? (g_cpu_ema_us * 7u + (uint32_t)us) / 8u : (uint32_t)us;
        }
        handed[k] = T;
        if (k == still_at) { still_t0 = T + (int64_t)(A("still_off", 0) * 1000); still_t1 = still_t0 + (int64_t)(A("still_us", 0) * 1000); still_gap = (int64_t)(A("still_gap", 0) * 1000); }
        if (k == hz2_at) hz2_t = T;
        @F60_SWITCH@
        if (k == (int)A("ff_on", -1) && !g_ff.on) { g_cfg.force_fg = g_ff.on = 1; g_ff.lock = g_cfg.fps_lock; g_ff.route = g_auto_route; g_cfg.fps_lock = 30; g_auto_route = 0; }   /* forcefg_sync: the menu row */
        if (k == (int)A("ff_off", -1) && g_ff.on) { g_cfg.force_fg = g_ff.on = 0; g_cfg.fps_lock = g_ff.lock; g_auto_route = g_ff.route; }
        @P60_SW@
        @P60_LATCH@
        if (k == (int)A("off_from", -1)) { gov_off = 1; cv_gov_tier = CV_GOV_OFF; }
        if (k == (int)A("off_to", -1)) { gov_off = 0; cv_gov_tier = 0u; if (k > 24) { cv_gov_nofg_us = (uint32_t)((T - handed[k - 24]) / 24000); cv_gov_nofg_t = (uint64_t)(T / 1000); } }
        if (k == (int)A("vout_at", -1)) vout = 1;                         /* the game goes on with VideoOut's own flips */
        if (k == (int)A("way_at", -1)) g_pacefix = (int)A("way_to", 0);   /* the file pacefix, while the game runs */
        if (k == (int)A("ask_at", -1)) cv_gov_pace_ask = 1;               /* the governor asks the pacer for its other way */
        if (fg_from > 0) fg_on = k >= fg_from;   /* off until this frame */
        if (k == (int)A("mult_at", -1)) g_cfg.fg_mult = (int)A("mult_to", 2);   /* the player picks another multiplier */
        if (k == fg_until) fg_on = 0;            /* generation goes off, the output and the lock stay */
        cur_buf = (int)((uint32_t)k - given_n) % nbuf_game;      /* the buffer of a frame it gave up is free again */
        cur_frame = k; cur_game_ns = (int64_t)(gpu_us[k] * 1000);
        in_log[k][0] = g_cpu_ema_us; in_log[k][1] = g_last_pace_us; in_log[k][2] = cv_lp_fence_us; in_log[k][4] = (uint32_t)qn;
        if (k == (int)A("deep_at", -1)) g_pace_off -= (int64_t)A("deep", 0);   /* hitches leave the pacer so: that many real frames more wait in the flip queue */
        if (early && !eop) push_game_job(cur_buf);
        if (k == gnm_from) vout = 0;
        if (k == gnm_to) vout = 1;
        if (eop == 2) {   /* the list of the next frame, then the flip of this one */
            const int64_t in = T;
            if (k == (int)A("odd", -1)) list_free = k + 1, cur_buf = (cur_buf + 1) % nbuf_game;
            const int turned = turn_at >= 0 && k >= turn_at;                    /* from here on: the list of a frame, a wait for the GPU, its flip */
            if (k + 1 < frames && !turned) {
                @AHEAD_LIST@
                held_n += g_fg_submitting != 0;                                /* the game has the thread again: the memory valve must not wait for us */
                if (k == (int)A("odd_lists", -1)) { @AHEAD_LIST@ }
                if (other_from >= 0 && k >= other_from) { rig_tid = 2; @AHEAD_LIST@ rig_tid = 1; }
                push_list(k + 1);
            }
            advance_to(T + 30000 + (A("odd_wait", -1) >= 0 && k >= (int)A("odd_wait", -1) && k < (int)A("odd_wait", -1) + (int)A("odd_waits", 1) ? (int64_t)(A("odd_wait_us", 5000) * 1000) : 0));
            @AHEAD_ODD@
            game_handle = k == (int)A("odd_handle", -1) ? 2 : 1;
            game_rc = sceVideoOutSubmitFlip_hook(game_handle, cur_buf, 1u, 0);
            slots_n = @SLOTS@;
            wrong_n += k == (int)A("odd_format", -1) && !@CANCELS@;            /* what was begun has to be forgotten */
            wrong_n += @LOOK_PAUSE@;                                           /* a look in a pause would see the next list */
            if (T - in > hook_max) hook_max = T - in;
            goto flipped;
        }
        if (vout) g_vo_submit_flips++; else g_flips++;
        tick_block((uint32_t)k + 1u);
        @F60_REST@
        uint64_t raw = last_hook ? (uint64_t)(T - last_hook) / 1000ull : 33366ull;
        last_hook = T;
        @FIRST_LOOK@
        for (int again = 0; again < tries; again++) {    /* refused, the game looks at its events and sends the frame again */
            if (again) advance_to(T + 16000000);
            game_rc = 0;
            int64_t in = T;
            if (k == stall_at) advance_to(T + stall_ns_in);
            if (vout) hook_vout((uint32_t)cur_buf, raw); else hook_gnm((uint32_t)cur_buf, raw);
            if (T - in > hook_max) hook_max = T - in;
            if (!game_rc) break;
        }
    flipped:
        eop_flipped = k;
        lost_n += !game_rc && real_f != k;
        given_n += game_rc != 0;
        @P60_MID@
        { const int64_t in = T; @LOCK_HOLD@ if (T - in > hold_max) hold_max = T - in; }
        h_end[k] = T;
        gov_changes += k && (gov_seen[0] != cv_gov_n_mids || gov_seen[1] != cv_gov_pair_slots);   /* cv_gov_sample: its windows start again */
        gov_seen[0] = cv_gov_n_mids; gov_seen[1] = cv_gov_pair_slots;
        reg_changes += k && reg_seen != g_hfr_60_regime; reg_seen = g_hfr_60_regime;
        plan_log[k][0] = g_eff_mult; plan_log[k][1] = g_pair_slots; plan_log[k][2] = (uint32_t)hw_rate;
        if (lite > 0) {
            static uint32_t asked; static int64_t up;
            cv_gov_meas_backoff = 0u;
            asked = cv_gov_more == 2u && !cv_gov_tier ? asked + 1u : 0u;
            if (asked >= 96u) { cv_gov_tier = 1u; up = T; }
            else if (cv_gov_tier && T - up > 15000000000ll) { up = T; cv_gov_tier = 0u; }   /* the probe */
        }
        @F60_LOG@
        @F60_READY@
        if (@P60_ON@) { @P60_LOG@ }
        due_log[k] = cur_nm ? cv_rm_due[cur_mid_buf[0] & 31] : 0;
    }
    advance_to((T > still_t1 ? T : still_t1) + 200000000);
stopped:
    for (int k = 0; sub && k < frames; k++) printf("L %lld %lld %lld %lld %lld\n", (long long)p_start[k], (long long)p_ready[k], (long long)took[k], (long long)handed[k], (long long)h_end[k]);
    for (int i = 0; i < nshown; i++)
        printf("S %d %d %lld %u\n", shown[i].frame, shown[i].kind, (long long)shown[i].vb, shown[i].t_q16);
    for (int k = 0; k < frames; k++)
        printf("G %d %lld %lld %lld %u %u %u %llu %lld %lld %u %u %u %u %u\n", k, (long long)content[k], (long long)handed[k], (long long)done_t[k],
               plan_log[k][0], plan_log[k][1], plan_log[k][2], (unsigned long long)due_log[k], (long long)f60_log[k][0], (long long)f60_log[k][1],
               in_log[k][0], in_log[k][1], in_log[k][2], in_log[k][3], in_log[k][4]);
    @LIGHT_OUT@
    printf("E stall_us %llu qpeak %d over %u regime %d busy %u c236 %u c236_in %u gov %u reg_changes %u sub %u tight %u lost %u miss %u section_us %u copies %u twice %u orphan %u fault %u again %u dup %u given %u hook_us %u blank %u keep %u lag %u known %u on %u gen10 %u pend_bad %u drained %u behind %u left %u full %u first %u plate_late %u letgo %u hold_us %u spin_us %u aside %u wrong %u ah_st %u ah_sent %u ah_shown %u ah_late %u stale %u held %u slots %u\n", (unsigned long long)(stall_ns / 1000), qpeak,
           over_n, g_hfr_60_regime, busy_skips, c236_n, c236_in, gov_changes, reg_changes, g_last_sub_mult, @TIGHT@, lost_n, miss_n, (uint32_t)(sect_max / 1000), copies_n, twice_n, orphan_n, fault_n, again_n, dup_n, given_n, (uint32_t)(hook_max / 1000), blank_n, keep_n, @F60_END@, @QD_N@, @TWO_N@, @FIRST@, plate_late, @VL_N@, (uint32_t)(hold_max / 1000), (uint32_t)(spin_ns / 1000), @P60_ASIDE@, wrong_n, @AHEAD_N@, stale_n, held_n, slots_n);
    return 0;
}
"""


AHEAD = r"""#include "vout_ahead.h"
static VoAhead g_va;
static volatile int cv_gov_step_ahead;
static uint32_t g_prev_idx; static uint64_t g_hook_enter_t, g_raw_acc_t, look_says;
#define OS_SLOT 0x40000u
static uint32_t slots_out;
static void os_caller(int slot, uintptr_t sp) { (void)slot; (void)sp; }
static void os_give(int slot) { (void)slot; slots_out--; }
static uint8_t *os_keep(int *slot) { static uint8_t room[2 * OS_SLOT]; *slot = 0; slots_out++; return (uint8_t *)(((uintptr_t)room + OS_SLOT) & ~(uintptr_t)15); }
static void canvas_invalidate(void) { last_canvas = -100; }
static uint32_t unshown, g_prev2_idx, g_t_dfmt, g_cv_scanout_fmt; static void canvas_unshown(void) { unshown++; }
static int mbufs_ready(uint32_t h) { (void)h; return 1; }
static uint32_t look_go = 0x500u, looking; static uint8_t *g_work;
static void gv_look_pair(const uint64_t *b, uint32_t n, uint32_t every) { (void)n; looking = b ? every : 0u; }
static uint32_t gv_look_pair_got(void) { return g_va.st == VA_GO ? look_go : (uint32_t)look_says; }
static const char *ahead_not(uint64_t now) { (void)now; return g_ngame != 2 ? "buffers" : g_fg_off || g_out_hz >= 100 || g_mid_last ? "off" : NULL; }
static int ahead_begun(uint32_t slot) { (void)slot; return canvas_begun >= cur_frame; }
static void ahead_paused(uint32_t slot);
"""


def _defs(src: str, name: str) -> str:
    return re.search(rf"^#define {name}\s+(\S+)", src, re.M).group(1)


def source(root: pathlib.Path = ROOT, say: bool = False) -> str:
    """The harness with the pacing code of the tree at root. say: what it logs comes out as Run.said."""
    s = root / "classic" / "source"
    m, cl, plan = _read(s / "main.c"), _read(s / "canvas_live.h"), _read(s / "canvas_plan.h")
    fi = m.index("static int32_t flip_inner_ex(int has_wl")
    fi = m.index("{\n    RS_HOOK_SCOPE(1);", fi)
    vo = m.index("int32_t sceVideoOutSubmitFlip_hook(")
    f60 = "static int free60_frame(" in m                                   # FREE60
    qd = "static int queue_drain(" in m                                      # QUEUE DRAIN
    p60 = "static int phase60_run(void)" in m                              # PHASE60
    two = (s / "two_canvas.h").exists()
    held = two and "th_ask(" in _read(s / "two_canvas.h")      # a held game (held=1, with two=1)
    ahead = (s / "vout_ahead_ps4.h").exists()
    light = (s / "light_pass.h").exists()                                    # LIGHT PASS
    letgo = "static void vout_letgo_pair(" in m                              # VOUT LETGO: pairs that are never in time stop
    names = ["static uint32_t refresh_period_q8(void)\n{", "static uint32_t fg_eff_mult_now(void)\n{",
             "static int uncap_flip(void)", *(x for x in ("static int32_t lock_flip_rate(void)\n{", "static int32_t native_flip_rate(void)\n{") if x in m), "static int32_t hfr_desired_flip_rate(void)\n{", "static uint32_t hfr_pair_nvb(uint32_t em)\n{",
             "static void vblank_pll_update(uint64_t vb_cnt, uint64_t vb_time_us)\n{",
             "static uint32_t vblank_period_us(void)\n{", "static uint32_t vblank_to_next_edge_us(",
             "static uint32_t pll_predict_t_interp_q16(", "static void pll_commit_frame_vblank(",
             "static uint32_t pll_adaptive_hold_us(", "static int pace_pcopy(void)\n{", "static void pace_hz(uint32_t hz)\n{",
             "static void pace_vblank_ex(", "static void pace_spare_sent(", "static void pace_pair_ex(", "static uint32_t med3_u32("]
    new = ["static uint64_t pll_first_mid_vb_us(", "static uint32_t pll_vb_p_to_m("]   # not in the trees before PRES-1
    names[names.index("static uint32_t pll_predict_t_interp_q16("):0] = [x for x in new if x in m]
    if "static uint32_t hfr_mid_refreshes(void)" in m:                     # PRES-5
        names.insert(names.index("static int32_t hfr_desired_flip_rate(void)\n{"), "static uint32_t hfr_mid_refreshes(void)\n{")
        if "static int hfr_x2_wide(void)" in m:
            names.insert(names.index("static uint32_t hfr_mid_refreshes(void)\n{"), "static int hfr_x2_wide(void)\n{")
    fns = [func(m, x) for x in names]
    if "static uint32_t g_x2_once;" in m:
        fns.insert(0, "static uint32_t g_x2_once;")
    canvas_pair = "static void pll_canvas_pair(" in m
    if canvas_pair:
        fns.append(between(m, "static volatile uint64_t g_cv_pair_sub_us;", "static void pll_canvas_pair("))
        fns.append(func(m, "static void pll_canvas_pair("))      # with it: hfr_fifo_wait
        planner = "static uint32_t slotplan_pair(" in m
    if canvas_pair and planner:
        fns.insert(fns.index(func(m, "static uint32_t fg_eff_mult_now(void)\n{")),
                   between(m, "// ---- slot planner (slot_plan.h) ----", "static uint32_t fg_eff_mult_now(void)\n{"))
        fns += [func(m, x) for x in ("static uint32_t slotplan_pair(", "static uint32_t slotplan_mid(",
                                     "static void slotplan_built(", "static void slotplan_pace(")]
    fns += [func(m, x) for x in ("static int pace_way(void)\n{", "static void pace_behind(void)\n{", "static void pace_held(") if x in m]   # SUBMIT FIRST
    fns.append(func(m, "static int pacefix_pre_auto(void)\n{"))
    fns.insert(0, "static int player_lock(void);")
    if p60:
        fns.insert(0, "static int phase60_run(void); static void phase60_sent(void); static void phase60_behind(void);")
    if f60:
        fns.insert(0, "static int free60_want(void);" + (" static int free60_may(void); static int free60_run(void); static int free60_trying(void);" if "static int free60_trying(void)" in m else ""))
    lock = "static void lock_hold(int32_t handle, uint32_t flips)" in m      # LOCK60: the player's FPS lock, at the end of both hooks
    if lock:
        fns.append(func(m, "static int player_lock(void)"))
        fns.insert(0, "static void lock_even(void);" if "static void lock_even(void)" in m else "")
        if "static void lock_phase(" in m:                               # PAIR PHASE
            fns.insert(0, func(m, "static void lock_phase(").split("{")[0] + ";")
        fns.append(between(m, "// The player's FPS lock (pace_policy.h), at the end of both flip hooks", '#include "mids_live.h"'))
    if "static void auto_mult_frame(" in m:                                 # multiplier Auto
        fns.append(func(m, "static void auto_mult_frame("))
    full = "static void full_rate_tick(" in m                                # FULL RATE: the game without pairs under the FPS lock 120
    if full:
        fns.append("#define FULL_HOLD_BIT 16\nstatic FullRate g_full;\n" + func(m, "static void full_rate_tick("))
    if f60:
        fns.insert(fns.index(func(m, "static uint32_t slotplan_mid(")), func(m, "static uint32_t slotplan_mid(").split("{")[0] + ";")
        i = fns.index(func(m, "static int player_lock(void)"))
        fns[i + 1:i + 1] = [func(m, f"static int {x}(void)" + chr(10)) if x == "free60_sw" else func(m, f"static int {x}(void)") for x in ("from60_free", "free60_sw", "free60_want", "free60_may") if f"static int {x}(void)" in m]
        fns.append(between(m, "// ---- FREE60 (free60.h)", "// Multiplier Auto: one real frame"))
    if p60:
        fns += [func(m, x) for x in ("static void phase60_sent(void)\n{", "static void phase60_behind(void)\n{")]
    fns.insert(0, between(m, "/* hfr60 regime core */", "/* end hfr60 regime core */"))
    gnm_canvas = between(m, "                if (g_canvas_mode) {\n                    if (can_fg8 && want_fg) {",
                         "                } else if (can_fg8 && want_fg) {", fi)
    vo_canvas = between(m, "            if (g_canvas_mode) {\n                if (can_fg8 && want_fg) {",
                        "            } else if (can_fg8 && want_fg) {", vo)
    gnm_tail = between(m, "                uint64_t t_p0 = sceKernelGetProcessTime(), t_p1 = t_p0;",
                       "                    if (a_n >= 60) {", fi).replace("return rc_hib;", "{ game_rc = rc_hib; return; }")
    vo_tail = between(m, "                uint64_t vo_t_p0 = sceKernelGetProcessTime(), vo_t_p1 = vo_t_p0;",
                      "                if (g_vt_hooked && g_vt_n >= VT_N) vt_dump();\n                return vr1;", vo)
    vo_tail = vo_tail.replace("return vr_hib;", "{ game_rc = vr_hib; return; }")
    tick = block(m, "    if (n > 2 && dt > 5.0 && dt < 200.0) {")
    classic_slots = between(m, "if (__atomic_load_n(&g_out_hz, __ATOMIC_RELAXED) >= 100 && !two_mids)", "\n\n", fi)
    tables = "".join(re.findall(r"^    static const uint32_t k_ft\w+\[2\] = .*?;\n", cl, re.M))
    phase = between(cl, "        uint32_t ft_fl = (ft_mode << 16)", "#endif", cl.index("#ifdef CV_FT_CTRL\n        uint32_t ft_fl"))
    native = between(cl, "canvas_scene_texture(t + 16, n_mids_out == 3u", ";") + ";"
    am = '#include "auto_mult.h"\n' if (s / "auto_mult.h").exists() else ""
    am += '#include "queue_drain.h"\nstatic QDrain g_qd;\nstatic uint32_t refresh_period_q8(void);\n' if qd else ""
    am += '#include "phase60.h"\n' if p60 else ""
    am += '#include "free60.h"\nstatic volatile int g_free60; static int g_cv_lite;\n' if f60 else ""
    am += "static Free60 g_f60; static int free60_on(void);\n" if f60 and "static int free60_on(void)" in m else ""
    am += "static F60Rest g_f60_rest;\n" if "static F60Rest g_f60_rest;" in m else ""
    f6 = "static int from60_free(void)" in m                              # FROM60: a native 60 that plays under it has the free way without Force FG
    am += '#include "from60.h"\nstatic int g_cls60;\nstatic volatile int g_out_hz;\nstatic int hfr_allows_60fps_fg(void) { return g_out_hz >= 100; }\n' if f6 else ""
    am += '#include "full_rate.h"\n' if full else ""
    cost = _read(s / "cpu_cost.h")
    has = "cc_mon_timeout_us(" in cost and canvas_pair                       # monev by default, with looks of its own at 100 Hz and more
    events = {"poll": False, "events": True}.get(os.environ.get("RIG_MON", ""), has)
    rep = {
        "@POLLS@": "static int polls; if (!polls) polls = g_flips > INJECT_AFTER_FLIPS && " + ("free60_times" if "static int free60_times(void)" in m else "free60_run") + "(); return polls;" if "static int free60_sw(void)" in m else "return 0;",   # cc_mon_wait
        "@LG@": "say(__VA_ARGS__)" if say else "((void)0)",
        "@EVENTS@": ("!rig_polls()" if "static int free60_sw(void)" in m else "!g_free60" if f60 else "1") if events else "0",   # FREE60 polls (cc_read_cuts)
         "@WAKE@": str(int(os.environ.get("RIG_LAT", "150")) * 1000),
        "@MON_DECL@": "" if not has else between(cost, "#define CC_MON_EV_TIMEOUT_US", "#define CC_IO_BUSY_US") + func(cost, "static inline uint32_t cc_mon_timeout_us(") +
                      "\nstatic uint64_t cc_mon_pair(uint32_t *ready_us);",
        "@MON_NEXT@": "return T + 20000000;" if not has else "uint32_t ready = 0u;\n    const int hz = g_mon_fine ? 100 : g_out_hz;\n    const uint64_t sub = hz >= 100 ? cc_mon_pair(&ready) : 0ull;\n"
                      "    return T + 1000ll * cc_mon_timeout_us(hz, (uint64_t)(T / 1000), g_vblank_t_us, (refresh_period_q8() + 128u) >> 8, sub, ready);",
        "@INCLUDES@": f'#include "slot_plan.h"\n{am}#define FG_MULT_AUTO {_defs(_read(s / "opt_status.h"), "FG_MULT_AUTO")}' if (s / "slot_plan.h").exists() else "",
        "@WAIT_SCREEN@": "(g_out_hz >= 100 ? 33366000 : 16683000)" if "< 12500u ? 33366u : 16683u" in cl else "16683000",
        "@PLL_LEAD@": _defs(m, "PLL_LEAD_US"), "@PLL_LATCH@": _defs(m, "PLL_LATCH_US"),
        "@FT_CTRL@": _defs(plan, "CV_FT_CTRL"), "@FT_MID0@": _defs(plan, "CV_FT_MID0"), "@FT_MID1@": _defs(plan, "CV_FT_MID1"),
        "@PHASE_FUNCS@": func(cl, "static void canvas_set_phases(") if canvas_pair else "",
        "@CANVAS_DONE@": "pll_canvas_done(done_us);" if canvas_pair else "", "@NATIVE_MID@": native, "@PHASE_CODE@": tables + phase,
        "@MAIN_FUNCS@": "\n".join(fns), "@MAIN_EXTRA@": "", "@TICK@": tick,
        "@SETUP@": ('g_slotplan = (int)A("slotplan", 0);' if canvas_pair and planner else "") + ((' g_free60 = (int)A("free60", -1);' if "static int free60_sw(void)" in m else ' g_free60 = (int)A("free60", 0);') if f60 else "") + (' if ((int)A("from60", 0)) g_cls60 = 6;' if f6 else ""),
        "@F60_SWITCH@": 'if (k == (int)A("sw_off", -1)) g_free60 = 0; if (k == (int)A("sw_on", -1)) g_free60 = (int)A("sw_to", 1);' if f60 else "",
        "@LITE@": 'g_cv_lite = (int)A("cv_lite", 0);' if f60 else "",
        "@F60_REST@": """{   /* tick(): the window of half a second */
            static int64_t t0; static uint32_t win; win++;
            if (!t0) t0 = T;
            if (T - t0 >= 500000000) { free60_rest((uint32_t)(win * 1e10 / (double)(T - t0) + .5), (uint32_t)k + 1u); t0 = T; win = 0; }
        }""" if "static void free60_rest(" in m else "",
        "@F60_START@": "free60_start((vout ? g_vo_submit_flips : g_flips) + 1u);" if f60 else "",
        "@F60_END@": "g_f60.lag, g_f60.known, (uint32_t)g_f60.on, g_f60_gen_x10, pend_bad" if f60 else "0u, 0u, 0u, 0u, 0u",
        "@F60_LOG@": """f60_log[k][0] = g_f60.on; f60_log[k][1] = g_f60.lat;
        if (cv_fill60) { int own = 0; for (int i = 0; i < qn; i++) own += !q[i].kind; pend_bad += free60_pending(qn, is_mid(on_screen)) != own - (is_mid(on_screen) && own); }""" if f60 else "",
        "@F60_READY@": "in_log[k][3] = g_cv_ready_us[1];" if canvas_pair else "",
        "@LOCK_DEFAULT@": "60" if lock else "30",             # what a config without the key means in that tree
        "@OWN_PACE@": '#include "submit_hold.h"\nstatic SubmitHold g_sh;\nstatic int scePthreadGetthreadid(void) { return rig_tid; }\nstatic int rig_load; static int gv_loading_now(void) { return rig_load; }' if (s / "submit_hold.h").exists() else "static int g_submit_own, rig_load;",
        "@THERE@": 'g_submit_there = (int)A("submit_own", 0) == 3;' if "g_submit_there" in m else "",
        "@PLACE@": """if (place) {   /* the main loop has just got an event of the display. 1: submit_hold_ps4.h holds it, 2: another thread that nobody waits for */
                uint64_t due = sh_wake(&g_sh, (uint64_t)s);
                g_sh.held_us = due > (uint64_t)s ? (uint32_t)((due - (uint64_t)s) / 1000u) : 0u;
                if (due > (uint64_t)s && place == 1) s = (int64_t)due;
            }""" if (s / "submit_hold.h").exists() else "",
        "@WAY@": "-1" if "static int pace_way(void)" in m else "0", "@FIRST@": "(uint32_t)g_pace_first.first" if "static int pace_way(void)" in m else "0u",
        "@FIRST_LOOK@": "pace_first_look(&g_pace_first, sceKernelGetProcessTime(), vblank_period_us());" if m.count("    pace_first_look(&g_pace_first, t_hook_in, vblank_period_us());\n") == 2 else "",
        "@P60_ARG@": 'g_phase60 = (int)A("phase60", 0); if (A("p60_run", 0)) g_p60.run = (uint32_t)A("p60_run", 0);' if p60 else "",
        "@P60_MID@": 'if (k == (int)A("p60_mid", -1)) g_phase60 = (int)A("p60_to", 1);' + (' if (k == (int)A("two_at", -1)) g_p60w.in = 1;' if "volatile int in;" in m else "") if p60 else "",
        "@P60_LATCH@": ('phase60_frame();' if "static void phase60_frame(void)" in m else "") if p60 else "",
        "@P60_ON@": "g_phase60 && g_p60.lead" if p60 else "0",
        "@P60_SW@": 'if (k == (int)A("p60_at", -1)) g_phase60 = (int)A("p60_to", 1);' if p60 else "",
        "@P60_OWN@": "g_p60w.us = (uint32_t)us;" if p60 and " slow, us;" in m else "",
        "@P60_ASIDE@": "g_p60.aside == ~0ull ? 9u : g_p60.tries" if p60 and "uint64_t aside;" in _read(s / "phase60.h") else "0u",
        "@P60_LOG@": "f60_log[k][0] = g_p60.lead; f60_log[k][1] = g_p60.fails;" if p60 else "",
        "@TIGHT@": "g_lk.tight" if lock and "tight" in m else "0u",
        "@LOCK_HOLD@": "if (!vout) lock_hold(1, g_flips);" if lock else "", "@LOCK_VO@": "lock_hold(handle, vf);" if lock else "",
        "@GNM_NATIVE@": "if (g_canvas_mode || !want_fg) {\n" + block(m, "                if (n == 0) {\n", fi).replace("return rc0;", "{ game_rc = rc0; return; }") + "\n    }",
        "@GNM_CANVAS@": gnm_canvas, "@GNM_CLASSIC_SLOTS@": classic_slots, "@GNM_TAIL@": gnm_tail,
        "@HITCH_FN@": "\n".join(func(cl, f"static int {f}(") for f in ("cv_dt_step", "cv_caught_up", "cv_hitch") if f"static int {f}(" in cl) if "static int cv_hitch(" in cl else "",
        "@HITCH@": "int hitch = cv_hitch(dt_us);" if "static int cv_hitch(" in cl else between(cl, "int hitch = dt_us > 66667u", ";") + ";",
        "@OWED_GNM@": block(m, "    if (owed_again((int32_t)handle").replace("return rc;", "game_rc = rc; return;") if "static int owed_again(" in m else "",
        "@OWED_VO@": block(m, "    if (owed_again(handle, index, arg").replace("return vr;", "game_rc = vr; return;") if "static int owed_again(" in m else "",
        "@NATIVE_ROOM@": "if (can_fg8 && want_fg) pair_room(handle);" if "static int pair_room(" in m else "",
        "@MID_LAST@": "if (r == 0) g_mid_last = 0;" if "static int g_mid_last;" in m else "", "@MID_WANT@": (" && !g_mid_last" if m.count("if (osd_only || g_mid_last) want_fg = 0;") == 2 else "") + " && !g_fg60_hold",
        "@FULL_TICK@": "{ static int64_t t0; static uint32_t c; if (!t0) t0 = T; c++; if (T - t0 >= 500000000) { full_rate_tick((uint32_t)(c * 1e10 / (double)(T - t0) + 0.5), n); t0 = T; c = 0u; } }" if full else "",
        "@QD_LOOK@": "{ uint32_t r = 0; for (int i = 0; i < qn; i++) r += q[i].ready != 0; qd_look(&g_qd, (uint64_t)vb_n, vt, (uint64_t)(T / 1000), (refresh_period_q8() + 128u) >> 8, r); }" if qd else "",
        "@QD_N@": "g_qd.dropped" if qd else "0u",
        # TWO CANVASES: canvas_live.h cv_two_ask, a canvas behind one that still waits (two=1)
        "@TWO_DECL@": """#include "two_canvas.h"
static uint32_t vblank_period_us(void);
static int two, two_behind, cv_two_free; static TwoCanvas tc; static struct { int64_t f; uint32_t behind, dt; } cvq[8]; static uint32_t cvq_r, cvq_w;""" + ("""
static TwoHeld th; static struct { int64_t f; uint32_t behind, kept, own; } thq[8]; static uint32_t thq_r, thq_w; static int cv_two_held;""" if held else "") if two else "",
        "@TWO@": ("""for (; thq_r != thq_w && thq[thq_r & 7u].f <= gpu_done_frame; thq_r++)   /* a held game: canvas_live.h cv_two_ask */
        th_done(&th, (uint32_t)thq[thq_r & 7u].f, (uint64_t)done_t[thq[thq_r & 7u].f & 0xFFFF] / 1000u, wait_us[thq[thq_r & 7u].f & 0xFFFF], thq[thq_r & 7u].own, (uint32_t)(write_ns[1] && write_ns[1] < cost_ns[1] ? write_ns[1] / 1000 : cost_ns[1] / 1000), thq[thq_r & 7u].behind != 0u, !thq[thq_r & 7u].kept, vblank_period_us());
    if (cv_two_held) cv_keep_only = 0u;
    """ if held else "") + """for (; cvq_r != cvq_w && cvq[cvq_r & 7u].f <= gpu_done_frame; cvq_r++) tc_done(&tc, cvq[cvq_r & 7u].behind, wait_us[cvq[cvq_r & 7u].f & 0xFFFF], cvq[cvq_r & 7u].dt);
    two_behind = 0;
    if (two && cvq_r != cvq_w) {
        int go = !cv_two_free || cvq_w - cvq_r > 1u || n_mids_out != 1u || route != 1u || g_out_hz >= 100 || cv_plan_multi || cv_fill60 || cv_keep_only ? TC_ONE : tc_ask(&tc, (uint64_t)(T / 1000), 2u * vblank_period_us());
        """ + ("""if (go == TC_LEAVE && cv_two_held) go = TC_KEEP;
        if (go == TC_GO && cv_two_free == 2) go = th_ask(&th, (uint32_t)cur_frame, thq[(thq_w - 1u) & 7u].kept != 0u, vblank_period_us());
        if (go == TC_KEEP) { cv_keep_only = 1u; two_behind = 1; goto sent; }
        """ if held else "") + """if (go == TC_LEAVE) return 0u;
        if (go == TC_GO) { two_behind = 1; goto sent; }
    }""" if two else "",
        # LIGHT PASS: canvas_live.h cv_light. light=1: the flag, cl: what the passes without the net take (us), step=1: late frames count (STEP)
        "@LIGHT_DECL@": """#include "light_pass.h"
static LightPass lt; static int light_on, light_step; static int64_t light_ns; static uint8_t light_of[1 << 16];
static void light_frame(uint32_t dt_us)
{
    if (!light_on) return;
    lt_frame(&lt, light_step && dt_us > vblank_period_us() * 5u / 2u && dt_us <= 100000u, last_canvas > 0 ? wait_us[last_canvas & 0xFFFF] : 0u);
    light_of[cur_frame & 0xFFFF] = (uint8_t)lt.light;
}""" if light else "",
        "@LIGHT_SKIP@": "lt.skipped |= dt_us <= 66667u;" if light else "", "@LIGHT@": "light_frame(dt_us);" if light else "",
        "@LIGHT_COST@": "if (light_on && lt.light && cur_nm == 1) j->canvas_ns = light_ns;" if light else "",
        "@LIGHT_ARG@": 'light_on = (int)A("light", 0); light_step = (int)A("step", 0); light_ns = (int64_t)(A("cl", 2500) * 1000);' if light else "",
        "@LIGHT_OUT@": 'if (light_on) for (int i = 0; i < frames; i++) if (light_of[i & 0xFFFF]) printf("N %d\\n", i);' if light else "",
        "@TWO_LABEL@": "sent:" if two else "",
        "@TWO_SENT@": "if (two) { cvq[cvq_w & 7u].f = cur_frame; cvq[cvq_w & 7u].dt = dt_us; cvq[cvq_w++ & 7u].behind = (uint32_t)two_behind; }" + (
            " { const uint32_t i = thq_w++ & 7u; thq[i].f = cur_frame; thq[i].behind = (uint32_t)two_behind; thq[i].kept = cv_keep_only; thq[i].own = (uint32_t)((cv_keep_only ? keep_ns : cost_ns[1]) / 1000); }" if held else "") if two else "",
        "@TWO_ARG@": 'two = (int)A("two", 0);' + (' cv_two_held = (int)A("held", 0);' if held else "") if two else "", "@TWO_N@": "tc.sent, tc.left, tc.full" if two else "0u, 0u, 0u",
        "@GUARD_DECL@": "static int flip_room(int32_t handle, int gen);" if "static uint64_t g_pair_t;" in m else "",
        "@GUARD@": "if (!g_fg_submitting && sceKernelGetProcessTime() - g_pair_t < 100000ull) flip_room((int32_t)h, 1);" if "static uint64_t g_pair_t;" in m else "(void)h;",
        "@EOP_SENT@": "rig_sent();" if letgo else "",
        "@RIG_SENT@": "g_vo_sub_ring[g_vo_sub_w++ % VO_SUB_RING_N].ts_us = (uint64_t)T / 1000;" if letgo else "",
        "@VL_N@": "g_vl_log.pauses" if letgo else "0u",
        "@VL_GNM@": "vout_letgo_gnm();" if "static void vout_letgo_gnm(" in m else "",
        "@VL_FLIP@": "vout_letgo_flip(g_vo_submit_flips, t_hook_in);" if letgo else "",
        "@AHEAD_RAW@": "if (g_ahead_front) ahead_raw(&index, &mode, &a);" if ahead else "",
        "@AHEAD_LIST@": "ahead_list();" if ahead else "",
        "@AHEAD_ODD@": """if (k == (int)A("odd_thread", -1)) { rig_tid = 2; const uint32_t n = g_vo_submit_flips, d = dup_n; const int f = real_f;   /* it goes to VideoOut as it is, not into the hook */
                sceVideoOutSubmitFlip_hook(1, cur_buf, 1u, 0); wrong_n += g_vo_submit_flips != n || g_ah.pending != 2; qn--; dup_n = d; real_f = f; rig_tid = 1; }
            if (k == (int)A("gnm_flip", -1)) { const uint32_t p = g_ah.was.prev, r = g_ah.was.ring, u = unshown; ahead_gnm();   /* all as if it had not begun, and nothing kept */
                wrong_n += g_ah.pending || g_ah.stack || slots_out || looking || cv_gov_step_ahead || g_prev_idx != p || g_flip_ring_cnt != r || g_vo_last_submit_enter_t != g_ah.was.enter || g_vo_last_submit_enter_t >= g_va.list_at || unshown != u + 1u; }
            if (k == (int)A("odd_work", -1)) g_work++;
            if (k == (int)A("odd_format", -1)) g_cv_scanout_fmt++;
            if (k == (int)A("odd_hib", -1)) g_mem_hibernating = 1; else if (k == (int)A("odd_hib", -1) + 1) g_mem_hibernating = 0;""" if ahead else "",
        "@TRACK@": "static uint32_t g_flip_ring_hist[8], g_flip_ring_cnt; static void rig_track(uint32_t i) { g_flip_ring_hist[g_flip_ring_cnt++ & 7u] = i; }",
        "@CANCELS@": "g_ah.cancels" if ahead else "1",
        "@LOOK_PAUSE@": "looking && g_va.st == VA_GO && vl_paused(&g_vl)" if ahead else "0u",
        "@SLOTS@": "slots_out" if ahead else "0u",
        "@AHEAD_FLIP@": "int32_t rc;\n    if (g_va.on && ahead_flip(handle, index, mode, arg, &rc)) return rc;\n    begun_ahead += ahead_here();" if ahead else "",
        "@AHEAD_ARG@": 'g_va.on = (int)A("ahead", 0); g_va.only_look = g_va.on == 2; look_says = (uint32_t)A("look", 3); look_go = (uint32_t)A("look_go", 0x500);' if ahead else "",
        "@AHEAD_N@": "(uint32_t)g_va.st, begun_ahead, g_ah.all_shown, g_ah.all_late" if ahead else "0u, 0u, 0u, 0u",
        "@VOUT_LETGO@": (AHEAD if ahead else "") + ('#include "vout_letgo.h"\n' + (f"#define VL_HOLD_BIT {_defs(m, 'VL_HOLD_BIT')}\n" + """#define VO_SUB_RING_N 8
static VoLetgo g_vl;
static volatile uint32_t g_vo_sub_w; static struct { uint64_t ts_us; } g_vo_sub_ring[VO_SUB_RING_N];
static int cv_no_wait;
static void cv_gov_not_ours(void) {}
static void hz_sync_flip_rate_hw(void);
""" if letgo else "")) + between(m, "#define OSD_VOUT_US", "\n// Full FrameGen + OSD/RCAS") if (s / "vout_letgo.h").exists() else "",
        "@VO_CANVAS@": vo_canvas, "@VO_TAIL@": vo_tail, "@FIFO@": "6",
    }
    out = HARNESS
    if qd:
        want = "fg_on@MID_WANT@"
        out = out.replace("want_fg = " + want, f"want_fg = !queue_drain(1, {want}) && {want}" if "queue_drain(int32_t handle, int pair)" in m
                          else f"want_fg = {want} && !queue_drain(1)")
    for k, v in rep.items():
        out = out.replace(k, v)
    return out


def build(root: pathlib.Path = ROOT, keep: pathlib.Path | None = None, say: bool = False) -> pathlib.Path:
    cc = shutil.which("clang") or shutil.which("cc")
    if cc is None:
        raise RuntimeError("no host C compiler (clang / cc)")
    td = keep or pathlib.Path(tempfile.mkdtemp(prefix="cadence_"))
    td.mkdir(parents=True, exist_ok=True)
    c, exe = td / "rig.c", td / "rig.exe"
    c.write_text(source(root, say), encoding="utf-8")
    subprocess.run([cc, "-O1", "-Wall", "-Wno-unused-variable", "-Wno-unused-function", "-Wno-unused-but-set-variable",
                    "-Wno-unused-const-variable", "-D_CRT_SECURE_NO_WARNINGS", "-Wno-unknown-warning-option", "-Wno-unused-but-set-global",
                    "-I" + str(root / "classic" / "source"), str(c), "-o", str(exe), *([] if os.name == "nt" else ["-lm"])],
                   check=True)
    return exe


@dataclasses.dataclass
class Run:
    shown: list       # (frame, kind, vblank, t)
    game: list        # per frame (content us, hand-over us, GPU done us, multiplier, pair length, flip rate)
    end: dict
    vb_us: float
    due: list         # per frame: the refresh its first generated frame is planned for, us (slot planner; else 0)
    free: list        # per frame, FREE60: (it runs, a frame's time to its refresh, us)
    lag: list = None  # per frame, sub=1: ms, see above
    held: list = None # per frame, us, at the hand-over: the game's time since its release (average), our hold and the canvas's wait in the frame before,
                      # submit -> finished (average, 0: not measured); and the flips waiting
    said: list = None # build(say=True): (seconds, line of the log)
    light: set = None # light=1: the frames whose canvas was made without the net


def run(exe: pathlib.Path, hz: int, trace, **kw) -> Run:
    """trace: per game frame (CPU us, GPU us)."""
    vb = VB_US[hz]
    args = [f"{k}={v}" for k, v in dict(hz=hz, vb_us=vb, frames=len(trace), **kw).items()]
    p = subprocess.run([str(exe), *args], input="\n".join(f"{c:.3f} {g:.3f}" for c, g in trace), text=True,
                       capture_output=True, check=True, timeout=120)
    out, said = p.stdout, [(float(x.split(" ", 1)[0]), x.split(" ", 1)[1]) for x in p.stderr.splitlines()]
    sh, ga, due, free, end, lag, held, light = [], [], [], [], {}, [], [], set()
    for line in out.splitlines():
        f = line.split()
        if f[0] == "S":
            sh.append((int(f[1]), int(f[2]), int(f[3]), int(f[4]) / 65536.0))
        elif f[0] == "G":
            ga.append((int(f[2]) / 1e3, int(f[3]) / 1e3, int(f[4]) / 1e3, int(f[5]), int(f[6]), int(f[7])))
            due.append(int(f[8]))
            free.append((int(f[9]), int(f[10])))
            held.append(tuple(int(x) for x in f[11:]))
        elif f[0] == "L":
            lag.append(tuple(int(x) / 1e6 for x in f[1:]))
        elif f[0] == "N":
            light.add(int(f[1]))
        elif f[0] == "E":
            end = {f[i]: int(f[i + 1]) for i in range(1, len(f), 2)}
        else:
            raise RuntimeError(line)
    return Run(sh, ga, end, vb, due, free, lag, held, said, light)


def pairs(r: Run, first: int, last: int) -> list:
    """Per real frame k: (refreshes since the real before, [(slot, t) of each generated frame])."""
    real, mids = {}, {}
    for fr, kind, vb, t in r.shown:
        if kind == 0:
            real[fr] = vb
        else:
            mids.setdefault(fr, []).append((vb, t))
    out = []
    for k in range(first, last):
        if k in real and k - 1 in real:
            out.append((real[k] - real[k - 1], [(vb - real[k - 1], t) for vb, t in mids.get(k, [])]))
    return out


def pattern_rows(ps: list) -> list:
    """Run lengths of equal pairs, one text row each: slot @ refresh t=phase the frame was made for (due: its slot)."""
    rows, i = [], 0
    while i < len(ps):
        j = i
        while j < len(ps) and ps[j] == ps[i]:
            j += 1
        n, ms = ps[i]
        cells = [f"mid{q + 1} @{s} t={t:.4f} due={s / n:.4f}" for q, (s, t) in enumerate(ms)]
        rows.append(f"  {j - i:4d} x  N={n} | " + " | ".join(cells + [f"real @{n}"]))
        i = j
    return rows


def metrics(r: Run, first: int, last: int) -> dict:
    """Presentation error of what was on screen: shown time - content time of the picture, ms.
    rms: around the mean of the run (constant latency, as pace_sim.py); loc: around a 0.5 s moving mean;
    step: rms of |screen step - content step| between consecutive pictures; fps: game; pics: distinct pictures / s."""
    pts = []
    for fr, kind, vb, t in r.shown:
        if fr < max(first, 1) or fr >= last:
            continue
        a, b = r.game[fr - 1][0], r.game[fr][0]
        pts.append((vb * r.vb_us / 1e3, (a + (b - a) * t) / 1e3 if kind else b / 1e3))
    e = [d - c for d, c in pts]
    m = sum(e) / len(e)
    lo = hi = 0
    acc, loc = 0.0, []
    for i, (d, _) in enumerate(pts):
        while hi < len(pts) and pts[hi][0] <= d + 250.0:
            acc += e[hi]; hi += 1
        while pts[lo][0] < d - 250.0:
            acc -= e[lo]; lo += 1
        loc.append(e[i] - acc / (hi - lo))
    st = [(pts[i][0] - pts[i - 1][0]) - (pts[i][1] - pts[i - 1][1]) for i in range(1, len(pts))]
    rms = lambda v: math.sqrt(sum(x * x for x in v) / len(v))
    dur = pts[-1][0] - pts[0][0]
    hold = [round((pts[i][0] - pts[i - 1][0]) * 1e3 / r.vb_us) for i in range(1, len(pts))]
    return dict(rms=rms([x - m for x in e]), loc=rms(loc), step=rms(st), lat=m, pics=(len(pts) - 1) / dur * 1e3,
                fps=(last - 1 - first) / (r.game[last - 1][0] - r.game[first][0]) * 1e6, maxhold=max(hold))
