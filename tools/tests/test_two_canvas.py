#!/usr/bin/env python3
"""TWO CANVASES (two_canvas.h, canvas_live.h cv_two_*; flag LOG_DIR/two_canvas "1"): a canvas behind one that still waits on the GPU.

  - the rule by itself (two_canvas.h);
  - on the cadence rig, a 30 fps game with a thread of its own for the submits, GPU 26 to 31 of 33 ms: no pair is missing any more, a game
    with time to spare is as early on the screen as without the flag, a full GPU shows more real pictures than with one at a time;
  - the real canvas_build / canvas_harvest with a GPU that runs the lists packet by packet, in order: every wait in a list is fulfilled when it
    is reached, and a canvas that has begun has already written over what the one before left in the pool. Two in flight in order, what the
    harvest reads is its own frame's, the net / the tiers / the 2.36 passes go on as with one at a time, a lost label, a pair never sent,
    the memory gate with two in flight, the governor (waiting is no load; a full GPU: test_two_canvas_gov.py);
  - without the flag nothing is added to a list; with it only the copies at its end.
"""
import pathlib
import random
import re
import statistics
import subprocess
import tempfile
import unittest

import cadence_rig as rig
import test_c236tier as C2

SRC = rig.ROOT / "classic" / "source"
MAIN = (SRC / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
LIVE = (SRC / "canvas_live.h").read_text(encoding="utf-8")

CORE = r"""
#include <stdio.h>
#include <string.h>
#include "two_canvas.h"
#define CHECK(c) do { if (!(c)) { printf("line %d: %s\n", __LINE__, #c); return 1; } } while (0)
#define PAIR 33366u
int main(void)
{
    TwoCanvas d; memset(&d, 0, sizeof(d));
    uint64_t t = 1000000;
    CHECK(tc_ask(&d, t, PAIR) == TC_GO && d.sent == 1u);
    /* a queue too long: 60 in a row behind one, the GPU waited every time */
    for (int i = 0; i < 59; i++) { tc_done(&d, 1u, 4000u, 33366u); CHECK(tc_ask(&d, t += 33366, PAIR) == TC_GO); }
    tc_done(&d, 1u, 900u, 33366u);                                             /* once it hardly did: this backlog is of use */
    for (int i = 0; i < 59; i++) { tc_done(&d, 1u, 4000u, 33366u); CHECK(tc_ask(&d, t += 33366, PAIR) == TC_GO); }
    tc_done(&d, 1u, 4000u, 33366u);
    CHECK(tc_ask(&d, t += 33366, PAIR) == TC_LEAVE && d.left == 1u);
    /* it comes back at once: the next one takes twice as long, and so on */
    static const uint32_t want[8] = { 60u, 120u, 240u, 480u, 960u, 1920u, 2048u, 2048u };
    for (int k = 0; k < 8; k++) {
        uint32_t c = 0u;
        do { tc_done(&d, 1u, 4000u, 33366u); c++; } while (tc_ask(&d, t += 33366, PAIR) == TC_GO);
        CHECK(c == want[k] && d.left == 2u + (uint32_t)k);
    }
    for (int i = 0; i < 6000; i++) { tc_done(&d, 0u, 0u, 33366u); }            /* a long time without one: sooner again */
    for (int i = 0; i < 2048; i++) { tc_done(&d, 1u, 4000u, 33366u); CHECK(tc_ask(&d, t += 33366, PAIR) == (i < 2047 ? TC_GO : TC_LEAVE)); }
    CHECK(d.need == 1024u);
    /* a canvas with nothing in front of it ends the row */
    memset(&d, 0, sizeof(d));
    for (int i = 0; i < 1000; i++) { tc_done(&d, i % 40 != 0, 4000u, 33366u); CHECK(tc_ask(&d, t += 33366, PAIR) == TC_GO); }
    /* full: the GPU never waits and the frames are late. Counted, and no canvas is held back for it (there was a pause of 8 to 64 s here) */
    memset(&d, 0, sizeof(d));
    int n = 0;
    do { tc_done(&d, 1u, 50u, 35000u); n++; CHECK(tc_ask(&d, t += 35000, PAIR) == TC_GO); } while (!d.full);
    CHECK(n == (int)TC_WIN && d.full == 1u);
    for (n = 0; n < 480; n++) { tc_done(&d, 1u, 50u, 35000u); CHECK(tc_ask(&d, t += 35000, PAIR) == TC_GO); }
    CHECK(d.full == 11u && !d.left);
    for (n = 0; n < 400; n++) { tc_done(&d, 1u, 50u, 33366u); CHECK(tc_ask(&d, t += 33366, PAIR) == TC_GO); }   /* no wait, but on time: not full */
    CHECK(d.full == 11u);
    tc_again(&d);                                                             /* another tier: looked at anew */
    CHECK(!d.n && !d.run && tc_ask(&d, t + 2, PAIR) == TC_GO);
    memset(&d, 0, sizeof(d));                                                 /* late, but the GPU waits: the game's own load */
    for (n = 0; n < 200; n++) { tc_done(&d, 1u, n % 2 ? 6000u : 0u, 36000u); CHECK(tc_ask(&d, t += 36000, PAIR) == TC_GO); }
    for (n = 0; n < 200; n++) { tc_done(&d, 1u, 0u, 380000u); CHECK(tc_ask(&d, t += 36000, PAIR) == TC_GO); }    /* stalls say nothing */
    return 0;
}
"""

GPU = r"""
/* ---- the GPU: a ring of lists, packet by packet, nothing out of order ---- */
typedef struct { uint32_t *p, n, at, seq, slot; } Job;
static Job rg[8];
static uint32_t rr, rw;
static uint64_t gpu_t = 5000000ull;
static uint32_t pass_us = 40u, flip_wait_us = 3000u;     /* a dispatch, the wait for the generated buffer */
static int8_t f_kind[1024], f_depth[1024];               /* per frame: the vector check 1 good, 0 nothing, -1 bad; its depth 1 plausible, 0 not */
static float f_reset[1024];
static int lost_label = 0;                               /* this frame's labels at the end never come */
static uint32_t copies_seen, copy_bytes;
static void write_stats(int kind, float reset)
{
    float *st = (float *)(g_work + CV_GMV_STATS_OFFSET);
    for (unsigned j = 0; j < 64u; j++) {
        st[4 * j] = kind > 0 ? .02f : kind < 0 ? .10f : 0.f; st[4 * j + 1] = kind ? .10f : 0.f;
        st[4 * j + 2] = kind ? 2.f : .1f; st[4 * j + 3] = .5f; st[512 + 4 * j + 1] = .10f;
    }
    *(float *)(g_work + CV_RESET_OFFSET) = reset;
}
static uint32_t name_at(uint64_t code)
{
    uint64_t c = cv_addr(CV_CODE_OFFSET);
    for (uint32_t i = 0; i < CV_COUNT; i++) if (c + cv_pass[i].offset == code) return i;
    return CV_COUNT;
}
/* the list at the head of the ring: up to `stop` dispatches of it (0: all) */
static void gpu_list(uint32_t stop)
{
    ASSERT(rr != rw);
    Job *j = &rg[rr & 7u];
    static uint64_t code, table;
    static uint32_t nd;
    if (!j->at) { code = table = 0ull; nd = 0u; }
    while (j->at < j->n - 64u) {
        uint32_t *p = j->p + j->at, hdr = p[0], op = (hdr >> 8) & 255u;
        ASSERT((hdr >> 30) == 3u);
        if (op == 0x76u && p[1] == 0x20Cu) code = ((uint64_t)p[2] << 8) | ((uint64_t)p[3] << 40);
        if (op == 0x76u && p[1] == 0x240u) table = (uint64_t)p[2] | ((uint64_t)p[3] << 32);
        if (op == 0x47u) {
            uint64_t a = (uint64_t)p[2] | ((uint64_t)(p[3] & 0xffffu) << 32);
            int end = a == (uint64_t)(uintptr_t)(g_gpu + SLOT0 + j->slot * SLOT_SZ + 0x900u);
            if (!(end && lost_label == (int)j->seq)) *(uint64_t *)(uintptr_t)a = (p[3] >> 29) == 3u ? gpu_t : p[4];
            else { j->at = j->n - 64u; break; }          /* the wait behind it would never end: the packet is skipped */
        }
        if (op == 0x3Cu) ASSERT(*(uint32_t *)(uintptr_t)((uint64_t)p[2] | ((uint64_t)p[3] << 32)) == p[4]);
        if (op == 0x10u) gpu_t += flip_wait_us;
        if (op == 0x50u) {
            uint64_t a = (uint64_t)p[4] | ((uint64_t)p[5] << 32);
            uint32_t n = p[6] & 0x1FFFFFu;
            if (p[1] >> 30 == 3u) memset((void *)(uintptr_t)a, 0, n);
            else {
                uint64_t f = (uint64_t)p[2] | ((uint64_t)p[3] << 32);
                ASSERT((f >= (uint64_t)(uintptr_t)g_work && f + n <= (uint64_t)(uintptr_t)g_work + CV_POOL_BYTES) ||
                       (cv_c236_work && f >= (uint64_t)(uintptr_t)cv_c236_work && f + n <= (uint64_t)(uintptr_t)cv_c236_work + CV_C236_WORK_BYTES));
                memcpy((void *)(uintptr_t)a, (void *)(uintptr_t)((uint64_t)p[2] | ((uint64_t)p[3] << 32)), n); copies_seen++; copy_bytes += n; }
        }
        if (op == 0x15u) {
            uint32_t i = name_at(code);
            if (!nd++) { write_stats(-1, 3.f); if (cv_c236_work) memset(cv_c236_work + CV_C236_ZCM, 0xff, 64u); }   /* begun: what the frame before left is gone */
            if (i < CV_COUNT && !strcmp(cv_pass[i].name, "depth_near")) {
                const uint32_t *t = (const uint32_t *)(uintptr_t)table;
                uint16_t *z = (uint16_t *)(uintptr_t)(((uint64_t)t[CV_BUFFER_BASE / 4u + CV_DEPTH_B_INDEX * 4u]) | ((uint64_t)(t[CV_BUFFER_BASE / 4u + CV_DEPTH_B_INDEX * 4u + 1u] & 0xffffu) << 32));
                for (uint32_t k = 0; k < 480u * 270u; k++) z[k] = f_depth[j->seq & 1023u] ? (uint16_t)(0x3000u + (k & 7u) * 0x100u) : 0u;
            }
            write_stats(-1, 3.f);
            /* every pass may be the last that writes them: the frame's own values stand from the last dispatch on */
            uint32_t q = j->at + ((hdr >> 16) & 0x3fffu) + 2u;
            while (q < j->n - 64u && ((j->p[q] >> 8) & 255u) != 0x15u) q += ((j->p[q] >> 16) & 0x3fffu) + 2u;
            if (q >= j->n - 64u) {
                write_stats(f_kind[j->seq & 1023u], f_reset[j->seq & 1023u]);
                if (cv_c236_work) { float *zm = (float *)(cv_c236_work + CV_C236_ZCM); for (int k = 0; k < 16; k++) zm[k] = 0.f; zm[13] = .8f; zm[14] = 1.f; }
            }
            gpu_t += pass_us;
        }
        j->at += ((hdr >> 16) & 0x3fffu) + 2u;
        if (op == 0x15u && stop && nd >= stop) return;
    }
    rr++;
}
static void gpu_all(void) { while (rr != rw) gpu_list(0u); }
static uint32_t last_slot, last_seq, last_n;
static uint32_t frame_as(uint32_t dt, int kind, float reset, int depth)
{
    sim_now += dt;
    last_slot = seq & 3u; last_seq = seq;
    f_kind[seq & 1023u] = (int8_t)kind; f_reset[seq & 1023u] = reset; f_depth[seq & 1023u] = (int8_t)depth;
    dcb = 0;
    last_n = canvas_build(&dcb, B_ADDR, MID_ADDR, 1920, 8, last_slot, seq, dt, 1, 1, 15, tail);
    if (last_n) {
        for (uint32_t q = rr; q != rw; q++) ASSERT(rg[q & 7u].slot != last_slot);   /* never into tables the GPU still reads */
        Job *j = &rg[rw++ & 7u];
        j->p = dcb; j->n = last_n; j->at = 0u; j->seq = seq; j->slot = last_slot;
        ASSERT(rw - rr <= 2u);
    }
    seq++;
    return last_n;
}
static uint32_t frame(void) { return frame_as(33333u, 1, 0.f, 1); }
static const uint32_t *tab(void) { return (const uint32_t *)(cv_ctl + last_slot * CV_SLOT_BYTES); }
/* the game's own work in front of a canvas, then the canvas */
static void gpu_game(void) { if (!rg[rr & 7u].at) gpu_t = gpu_t + 28000u > sim_now ? gpu_t + 28000u : sim_now; }
static void gpu_frame(void) { gpu_game(); gpu_list(0u); }
static void gpu_begin(void) { gpu_game(); gpu_list(3u); }            /* three passes of the next canvas */
/* n frames, each of them sent while the one before still waits: the older is run, the newer has begun when the next is built */
static uint32_t behind(uint32_t n, int begun)
{
    uint32_t built = 0u;
    if (rr == rw) built += frame() != 0u;
    for (uint32_t i = 0; i < n; i++) {
        built += frame() != 0u;
        gpu_frame();
        if (begun) gpu_begin();
    }
    return built;
}
static void quiet(void) { gpu_all(); canvas_harvest_two(); ASSERT(!cv_pending_seq && !cv_next_seq && !canvas_release_blocked()); }
static void calm(void)      /* a session of its own: nothing in flight, the rate known, no verdicts */
{
    quiet();
    for (int i = 0; i < 100; i++) { frame(); gpu_frame(); }
    quiet();
    cv_want_idle = 0u; memset(&cv_tc, 0, sizeof(cv_tc)); cv_tc_tier = cv_gov_tier;
    ASSERT(cv_rate > 900u && cv_rate < 1100u);
}
static void vectors(void)   /* the net on trusted vectors */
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
    calm();
    ASSERT(gv_mvfg_trusted(V.gen));
}
static void ownflow(void)
{
    reset_session("01.00", 0);
    strcpy(g_title, "CUSA05571"); strcpy(g_title_id, "CUSA05571");
    arm_z_direct();
    V.ok = 0;
    calm();
    ASSERT(cv_gov_tier == CV_GOV_FULL);
}
static uint64_t fnv(uint64_t h, const void *p, size_t n)
{
    const uint8_t *b = (const uint8_t *)p;
    for (size_t i = 0; i < n; i++) { h ^= b[i]; h *= 0x100000001b3ull; }
    return h;
}

static void t_order(void)
{
    cv_two_on = 1;
    ownflow();
    uint32_t s0 = cv_samples, sent = cv_tc.sent;
    ASSERT(frame() && cv_pending_seq == last_seq && !cv_next_seq);
    uint32_t a = last_seq;
    ASSERT(frame() && cv_pending_seq == a && cv_next_seq == a + 1u && cv_tc.sent == sent + 1u);
    ASSERT(tab()[60] == 0u && tab()[61] == 0u);                      /* warm: the history is the older one's B when it runs */
    ASSERT(!frame() && cv_pending_seq == a && cv_next_seq == a + 1u);/* never a third */
    ASSERT(canvas_slot_open(a & 3u) && canvas_slot_open((a + 1u) & 3u) && !canvas_slot_open((a + 2u) & 3u));
    gpu_frame();
    ASSERT(!canvas_slot_open(a & 3u) && canvas_slot_open((a + 1u) & 3u));   /* through, though nobody harvested it */
    ASSERT(frame() && cv_pending_seq == a + 1u && cv_next_seq == a + 3u && cv_samples == s0 + 1u);
    ASSERT(tab()[61] == 1u);                                         /* behind the native frame: cold, as today */
    gpu_all(); canvas_harvest_two();
    ASSERT(cv_samples == s0 + 3u && !cv_pending_seq && !cv_next_seq);
    /* 60 in a row, the next one always begun: each is built on the one before, each is harvested once with its own times */
    calm();
    uint32_t skips = cv_busy_skips, cop = cv_copies;
    flip_wait_us = 500u;
    ASSERT(behind(60u, 1) == 61u);
    ASSERT(cv_busy_skips - skips == 0u && cv_copies == cop && cv_tc.sent >= 60u);
    ASSERT(cv_lp_frame_us >= (CV_BASE_COUNT - 1u) * pass_us && cv_lp_frame_us <= (CV_BASE_COUNT + 9u) * pass_us && cv_lp_fence_us > 450u && cv_lp_fence_us < 550u);
    quiet();
    flip_wait_us = 3000u;
}

static void t_net(void)
{
    cv_two_on = 1;
    vectors();
    flip_wait_us = 500u;
    uint32_t g0 = 0, net = 0, frames = 0;
    behind(3u, 1);
    g0 = cv_mvn_good;
    for (int i = 0; i < 40; i++) {
        ASSERT(frame() && cv_next_seq == last_seq);
        net += tab()[CV_PTABLE / 4u]; frames++;
        gpu_frame(); gpu_begin();                                   /* the newer one has begun: the pool holds "bad vectors, cold" */
    }
    ASSERT(net == frames);                                           /* the net every time: the depth of the frame before counts */
    ASSERT(cv_mvn_bad == 0u && cv_mvn_good - g0 == 40u && !cv_mv_fb && copies_seen > 0u);
    /* a bad check is this frame's, seen when it is harvested */
    ASSERT(frame_as(33333u, -1, 0.f, 1)); gpu_frame(); gpu_begin();
    ASSERT(cv_mvn_bad == 0u);
    ASSERT(frame()); gpu_frame(); gpu_begin();
    ASSERT(frame() && cv_mvn_bad == 1u); gpu_frame(); gpu_begin();
    ASSERT(frame() && cv_mvn_bad == 1u); gpu_frame(); gpu_begin();
    /* depth that is none: found out one frame later than with one at a time, and only then the net has to go */
    behind(4u, 1);
    ASSERT(frame_as(33333u, 1, 0.f, 0) && tab()[CV_PTABLE / 4u] == 1u); uint32_t bad = last_seq;
    gpu_frame(); gpu_begin();
    ASSERT(frame() && tab()[CV_PTABLE / 4u] == 1u && cv_zok_seq == bad);   /* taken as good */
    gpu_frame(); gpu_begin();
    ASSERT(frame() && cv_zok_seq != bad && cv_zok_seq != bad + 1u && tab()[CV_PTABLE / 4u] == 0u);
    gpu_frame(); gpu_begin();
    ASSERT(frame()); gpu_frame(); gpu_begin();
    ASSERT(frame() && tab()[CV_PTABLE / 4u] == 1u);
    quiet();
    flip_wait_us = 3000u;
}

/* the same frames with one at a time and with two: the same tables but for what is said not to be known yet */
static uint32_t tier_tab[8][8];
static void t_tiers(void)
{
    static const uint32_t tier[8] = { 0u, 0u, 2u, 2u, 1u, 1u, 0u, 0u };
    for (int two = 0; two < 2; two++) {
        cv_two_on = two;
        ownflow();
        if (two) frame();
        else { frame(); gpu_frame(); }
        for (int i = 0; i < 8; i++) {
            cv_gov_tier = tier[i];
            ASSERT(frame());
            const uint32_t *t = tab();
            ASSERT((cv_next_seq != 0u) == (two != 0));
            if (!two) { tier_tab[i][0] = t[60]; tier_tab[i][1] = t[61]; tier_tab[i][2] = t[62]; tier_tab[i][3] = t[CV_OTABLE / 4u]; }
            else ASSERT(tier_tab[i][0] == t[60] && tier_tab[i][1] == t[61] && tier_tab[i][2] == t[62] && tier_tab[i][3] == t[CV_OTABLE / 4u] &&
                        (!t[CV_OTABLE / 4u] || t[CV_OTABLE / 4u + 1u] == 0u));   /* no pyramid is taken over unseen */
            gpu_frame();
            if (two) gpu_begin();
        }
        cv_gov_tier = 0u;
        quiet();
    }
}

/* frame times of all kinds: the same frames are copies of the real one, whether the frame before is harvested or not */
static uint8_t was60[400], was61[400];
static void t_hitch(void)
{
    static const uint32_t dts[10] = { 33333u, 33333u, 33333u, 33333u, 16683u, 50050u, 66733u, 100100u, 23000u, 43000u };
    uint32_t copies = 0u;
    for (int two = 0; two < 2; two++) {
        cv_two_on = two;
        ownflow();
        uint32_t r = 7u;
        cv_gov_pin = 1u;                                             /* only the pictures are looked at here */
        frame(); if (!two) gpu_frame();
        for (int i = 0; i < 400; i++) {
            r = r * 1103515245u + 12345u;
            if (i % 50 == 49) canvas_invalidate();
            ASSERT(frame_as(dts[(r >> 16) % 10u], 1, 0.f, 1) && (cv_next_seq != 0u) == (two != 0));
            f_reset[last_seq & 1023u] = tab()[60] ? 3.f : 0.f;       /* cut_pause: a copy when the CPU says so */
            if (!two) { was60[i] = (uint8_t)tab()[60]; was61[i] = (uint8_t)tab()[61]; copies += tab()[60]; }
            else ASSERT(was60[i] == tab()[60] && was61[i] == tab()[61]);
            gpu_frame(); if (two) gpu_begin();
            cv_tc.run = cv_tc.n = 0u;
        }
        quiet();
        cv_gov_pin = 0u;
    }
    ASSERT(copies > 60u && copies < 300u);
}

/* egomo's targets are cleared by the CPU when the source of the vectors changes: never under a canvas that reads them */
static void t_ego(void)
{
    cv_two_on = 1;
    ownflow();
    ego_on = 1;
    uint32_t out = 0u, mark = 0u, runs = 0u, src = 0u;
    for (int i = 0; i < 200; i++) {
        int open = rr != rw;
        uint32_t *e = (uint32_t *)egoflex;
        if (cv_ego_buf) *e = ++mark;
        out += !frame();
        ASSERT(!open || !cv_ego_buf || *e == mark);
        runs += open && last_n; src += cv_ego_last_src == 3u;
        if (rw - rr == 2u || !last_n) gpu_frame();
    }
    ASSERT(cv_ego_frames + cv_ego_used + cv_ego_shadow_n > 0u && src >= 4u && out >= 2u && out < 40u && runs > 120u);
    ego_on = 0;
    gpu_all(); quiet();
}

static void t_c236(void)
{
    cv_two_on = 1;
    ownflow();
    g_cv_c236 = 1; cv_c236_alloc("test"); ASSERT(cv_c236_work && __atomic_load_n(&g_cv_c236, __ATOMIC_ACQUIRE) == 2);
    calm();
    flip_wait_us = 500u;
    uint32_t n0, par = 0u, in = cv_c236_on_n;
    ASSERT(cv_last_used_c236);
    behind(3u, 1);
    n0 = cv_c236_n; in = cv_c236_on_n;
    for (int i = 0; i < 30; i++) {
        uint32_t was = cv_c236_par;
        ASSERT(frame() && cv_next_seq == last_seq && cv_next.cv_pend_c236 == 1u);
        ASSERT(cv_c236_par == (was ^ 1u)); par++;                    /* its own pyramid goes on, warm */
        gpu_frame(); gpu_begin();
    }
    ASSERT(cv_c236_on_n == in && cv_c236_n + 0u >= n0 + 25u);        /* never a second entry */
    /* ZCAM: the camera model of a frame is judged by its own numbers, the next frame has begun and written over them */
    cv_c236_zc = 2u;
    behind(4u, 1);
    uint32_t ok = cv_c236_zc_okn, all = cv_c236_zc_n;
    for (int i = 0; i < 20; i++) { ASSERT(frame() && cv_next_seq == last_seq && cv_next.cv_c236_zcp >= 2u && cv_c236_zc_okprev); gpu_frame(); gpu_begin(); }
    ASSERT(cv_c236_zc_n == all + 20u && cv_c236_zc_okn == ok + 20u);
    /* a build that gives up on the way (WaitFlipDone says no to buffer 14), the tier's passes half written: the older one is as it was */
    gpu_all(); frame();
    if (cv_next_seq) { gpu_all(); canvas_harvest_two(); frame(); }
    uint32_t a = cv_pending_seq;
    ASSERT(a == last_seq && !cv_next_seq && cv_c236_zcp == 3u);
    CvPend was; memset(&was, 0, sizeof(was)); cv_pend_save(&was);
    dcb = 0; sim_now += 33333u;
    ASSERT(!canvas_build(&dcb, B_ADDR, MID_ADDR, 1920, 8, seq & 3u, seq, 33333u, 1, 1, 14, tail)); seq++;
    CvPend is; memset(&is, 0, sizeof(is)); cv_pend_save(&is);
    ASSERT(cv_fault == 1 && cv_pending_seq == a && !cv_next_seq && !memcmp(&was, &is, sizeof(is)));
    cv_fault = 0;
    cv_c236_zc = 0u;
    quiet();
    flip_wait_us = 3000u;
    cv_c236_release("test"); g_cv_c236 = 0;
    ASSERT(!cv_c236_work && behind(6u, 1) == 7u);                    /* nothing is copied out of memory that went back */
    quiet();
}

static void t_lost(void)
{
    cv_two_on = 1;
    ownflow();
    frame(); lost_label = (int)last_seq;
    uint32_t a = last_seq;
    ASSERT(frame() && cv_next_seq == a + 1u);
    gpu_frame();
    ASSERT(!frame() && cv_pending_seq == a);                         /* the newer one is not through: nobody can know */
    gpu_all();
    ASSERT(!canvas_release_blocked());                               /* the ring is in order: past both */
    ASSERT(frame() && cv_tc.lost == 1u && tab()[61] == 1u && !cv_next_seq);
    ASSERT(seen("never reported back, the one behind it"));
    gpu_frame();
    ASSERT(frame() && tab()[60] == 0u);
    quiet();
    /* the newer one is lost: the one after it tells */
    lost_label = (int)seq + 1;
    frame(); frame(); a = last_seq;
    gpu_all();
    ASSERT(frame() && cv_pending_seq == a && cv_next_seq == last_seq);
    gpu_all();
    ASSERT(frame() && cv_tc.lost == 2u && !cv_fault);
    lost_label = 0;
    quiet();
    /* no label comes at all: given up as today, once the GPU was seen past them. Both */
    frame(); frame();
    rr = rw;
    uint32_t n = 0u;
    while (cv_pending_seq && n < 400u) { ASSERT(!frame() || !cv_next_seq); if (last_n) break; n++; cv_gpu_passed++; }
    ASSERT(n >= CV_STUCK_FRAMES && n < CV_STUCK_FRAMES + 5u && !cv_next_seq);
    gpu_all();
    calm();
}

static void t_gate(void)
{
    cv_two_on = 1;
    ownflow();
    frame(); frame();
    ASSERT(canvas_release_blocked());
    g_mem_hibernating = 1;
    ASSERT(!frame() && cv_pending_seq && cv_next_seq);               /* the gate is closed: nothing is harvested, nothing forgotten */
    gpu_frame();
    ASSERT(canvas_release_blocked());                                /* one of two is through: the other reads and writes the pool */
    uint8_t *ctl_was = cv_ctl;
    canvas_close();
    ASSERT(cv_ctl == ctl_was && cv_next_seq);
    gpu_frame();
    ASSERT(!canvas_release_blocked());
    canvas_forget_pool();
    ASSERT(!cv_pending_seq && !cv_next_seq && !canvas_release_blocked());
    g_mem_hibernating = 0;
    ASSERT(frame() && tab()[61] == 1u);
    gpu_frame();
    quiet();
    /* the newer one is never sent (its buffer went back to the game, the queue was full): the older is on the GPU all the same */
    calm();
    frame(); uint32_t a = last_seq;
    ASSERT(frame() && cv_next_seq); rw--;
    canvas_submit_error(0);
    ASSERT(cv_pending_seq == a && !cv_next_seq && canvas_release_blocked() && !cv_fault);
    uint32_t s = cv_samples;
    gpu_frame();
    ASSERT(!canvas_release_blocked() && frame() && cv_samples == s + 1u && tab()[61] == 1u);
    gpu_frame();
    quiet();
    /* the submit failed and nobody knows whether it was sent: a retry only when the newer one is through */
    frame(); frame();
    canvas_submit_error((int32_t)0x80000001);
    ASSERT(cv_fault == 2);
    gpu_frame();
    sim_now += 20000000ull;
    int ok = canvas_build(&dcb, B_ADDR, MID_ADDR, 1920, 8, seq & 3u, seq, 33333u, 1, 1, 15, tail) != 0; seq++;
    ASSERT(!ok && cv_fault == 1);
    cv_fault = 0; cv_retries = 0u;
    gpu_all(); quiet();
    /* a build that gives up on the way leaves the older one as it was */
    calm();
    frame(); a = last_seq;
    CvPend was; memset(&was, 0, sizeof(was)); cv_pend_save(&was);
    dcb = 0; sim_now += 33333u;
    ASSERT(!canvas_build(&dcb, B_ADDR, MID_ADDR, 1920, 8, seq & 3u, seq, 33333u, 1, 1, 14 /* WaitFlipDone says no */, tail)); seq++;
    CvPend is; memset(&is, 0, sizeof(is)); cv_pend_save(&is);
    ASSERT(cv_pending_seq == a && !cv_next_seq && !memcmp(&was, &is, sizeof(is)));
    cv_fault = 0;
    gpu_all(); quiet();
    /* somebody waits for a quiet GPU without closing the gate: one at a time until it has seen one */
    calm();
    frame(); ASSERT(canvas_release_blocked());
    ASSERT(!frame() && !frame());
    gpu_all();
    ASSERT(!canvas_release_blocked());
    ASSERT(frame() && frame() && cv_next_seq);
    gpu_all(); quiet();
}

static uint32_t gb_max;   /* the most the governor counted against the tier */
/* a GPU that takes 40 ms for a frame of 33 with time to spare in it, or one that is full */
static uint32_t play(uint32_t n, uint32_t dt, uint32_t wait)
{
    uint32_t built = 0u;
    flip_wait_us = wait;
    for (uint32_t i = 0; i < n; i++) {
        uint32_t b = frame_as(dt, 1, 0.f, 1) != 0u;
        built += b;
        if (rw - rr >= 2u || (!cv_two_on && !b)) gpu_frame();        /* one is always waiting when the next frame comes */
        else if (!b && rr != rw) gpu_frame();
        gb_max = cv_gov_busy > gb_max ? cv_gov_busy : gb_max;
    }
    flip_wait_us = 3000u;
    return built;
}
static void t_gov(void)
{
    __atomic_store_n(&cv_gov_depth_on, 0, __ATOMIC_RELAXED);         /* every skip counts */
    cv_two_on = 0;
    ownflow(); gb_max = 0u;
    uint32_t b0 = play(400u, 33333u, 500u);
    ASSERT(gb_max >= 7u && seen("4 gpu_busy_skips: tier 0 -> 1"));   /* today: waiting is taken for load */
    gpu_all(); quiet(); log_clear();
    cv_two_on = 1;
    ownflow(); gb_max = 0u;
    uint32_t b1 = play(400u, 33333u, 500u);
    ASSERT(b0 < 260u && b1 == 400u);
    ASSERT(gb_max == 0u && cv_gov_tier == CV_GOV_FULL && !seen("gpu_busy_skips: tier"));
    gpu_all(); quiet(); log_clear();
    /* full: no wait anywhere and the game's frames are late: every frame has its canvas, no skip is made for the busy rule. The lateness is there to see */
    ownflow(); gb_max = 0u;
    uint32_t b3 = 0u, n3 = 0u;
    while (!seen("one window without FG to measure whose load it is")) { ASSERT(n3 < 160u); b3 += play(1u, 36000u, 0u); n3++; }
    ASSERT(b3 + 1u == n3 && cv_tc.full >= 1u && gb_max <= 2u && !seen("gpu_busy_skips: tier"));   /* the one: the frame FG goes off on */
    gpu_all(); quiet(); cv_gov_reset(); cv_need_cold = 1; log_clear();
    /* the queue is one too long and the GPU has time: one pair is left out, that is no sign of load either */
    ownflow(); gb_max = 0u;
    uint32_t b2 = play(TC_RUN + 30u, 33333u, 4000u);
    ASSERT(cv_tc.left == 1u && b2 == TC_RUN + 29u && gb_max == 0u && cv_gov_tier == CV_GOV_FULL);
    gpu_all(); quiet();
    /* where one at a time is asked for: flips of the CPU, 120 Hz, a planner, FREE60, a game that is held */
    for (int k = 0; k < 5; k++) {
        calm();
        frame();
        if (k == 4) cv_two_free = 0;
        if (k == 1) cv_gov_vb_us = 8342u;
        if (k == 2) cv_plan_multi = 1u;
        if (k == 3) cv_fill60 = 1u;
        dcb = 0; sim_now += 33333u;
        uint32_t n = canvas_build(&dcb, B_ADDR, MID_ADDR, 1920, 8, seq & 3u, seq, 33333u, k ? 1u : 2u, 1, 15, tail); seq++;
        ASSERT(!n && !cv_next_seq);
        cv_gov_vb_us = 16683u; cv_plan_multi = cv_fill60 = 0u; cv_two_free = 1;
        gpu_all(); quiet();
    }
}

/* every list of a session: with the flag the copies at the end are taken out again, they stand right in front of the last stamp */
static uint64_t sh_h = 0xcbf29ce484222325ull;
static uint32_t sh_n, sh_max, sh_kept;
static void list_in(void)
{
    if (!last_n) { sh_h = fnv(sh_h, "-", 1u); return; }
    uint32_t e = last_n - 84u, at = 0u, q = 0u, cut = e;
    while (q < e) { at = q; if (dcb[q] == PKT3(0x50, 6, 0) && dcb[q + 1u] == 0x80000000u && cut == e) cut = q - 7u; q += ((dcb[q] >> 16) & 0x3fffu) + 2u; }
    (void)at;
    ASSERT(q == e && (cv_two_on || cut == e));
    if (cv_two_on) { ASSERT(cut < e && dcb[cut + 1u] == 0x80c40000u && last_n * 4u + 132u * 4u + CV_DCB <= CV_EV_OFF); sh_kept++; }
    if (last_n > sh_max) sh_max = last_n;
    sh_h = fnv(sh_h, dcb, cut * 4u);
    sh_h = fnv(sh_h, dcb + e, 84u * 4u);
    sh_h = fnv(sh_h, tab(), 0xE00u);
    sh_n++;
}
static void one(uint32_t dt, float reset) { frame_as(dt, 1, reset, 1); list_in(); if (rr != rw) gpu_frame(); }
static void multi(uint32_t n)                                    /* x3 / x4 */
{
    const uint64_t mid[3] = { MID_ADDR, MID_ADDR + 0x1000000ull, MID_ADDR + 0x2000000ull };
    const uint32_t idx[3] = { 15u, 15u, 15u };
    sim_now += 33333u; last_slot = seq & 3u; dcb = 0;
    last_n = canvas_build_multi(&dcb, B_ADDR, mid, n, 1920, 8, last_slot, seq, 33333u, 1, 1, idx, tail);
    ASSERT(last_n && (!cv_two_on || cv_pend_alone));
    Job *j = &rg[rw++ & 7u];
    j->p = dcb; j->n = last_n; j->at = 0u; j->seq = seq; j->slot = last_slot;
    f_kind[seq & 1023u] = 1; f_reset[seq & 1023u] = 0.f; seq++;
    list_in(); gpu_frame();
}
static void t_stream(int two)
{
    cv_two_on = two;
    ownflow();
    for (int i = 0; i < 30; i++) one(33333u, i % 9 == 4 ? 1.f : 0.f);
    for (uint32_t t = 0; t < 3u; t++) { cv_gov_tier = t; for (int i = 0; i < 6; i++) one(33333u, 0.f); }
    cv_gov_tier = 0u;
    one(90000u, 0.f); one(33333u, 0.f); one(33333u, 0.f);
    ego_on = 1; for (int i = 0; i < 40; i++) one(33333u, 0.f);
    ego_on = 0; for (int i = 0; i < 4; i++) one(33333u, 0.f);
    vectors();
    for (int i = 0; i < 30; i++) one(33333u, 0.f);
    for (uint32_t i = 0; i < 12u; i++) multi(2u + i / 6u);
    V.ok = 0; for (int i = 0; i < 8; i++) one(33333u, 0.f);
    for (uint32_t i = 0; i < 12u; i++) multi(2u + i / 6u);
    V.ok = 1; for (int i = 0; i < 8; i++) one(33333u, 0.f);
    for (int i = 0; i < 30; i++) {                                   /* one at a time, and it is late every third time */
        cv_want_idle = 100u;
        frame_as(33333u, 1, 0.f, 1); list_in();
        if (i % 3 && rr != rw) gpu_frame();
    }
    gpu_all(); quiet();
    ownflow();
    g_cv_c236 = 1; cv_c236_alloc("test");
    for (int i = 0; i < 30; i++) one(33333u, 0.f);
    printf("STREAM lists %u longest %u dwords, %u with copies: %016llx\n", sh_n, sh_max, sh_kept, (unsigned long long)sh_h);
}

int main(int argc, char **argv)
{
    work = fixed_alloc(0x2010000000ull, CV_POOL_BYTES); gpu = fixed_alloc(0x2030000000ull, GPU_SZ); ctl = fixed_alloc(0x2031000000ull, 0x20000u);
    egoflex = fixed_alloc(0x2032000000ull, 0x200000u); c236buf = fixed_alloc(0x2033000000ull, CV_C236_WORK_BYTES);
    g_gpu = gpu; g_work = work; g_pre_work = work;
    for (int i = 0; i < 1024; i++) f_depth[i] = 1;
    cv_two_free = 1;
    const char *w = argc > 1 ? argv[1] : "";
    static const struct { const char *name; void (*fn)(void); } t[] = { { "order", t_order }, { "net", t_net }, { "tiers", t_tiers }, { "hitch", t_hitch }, { "ego", t_ego }, { "c236", t_c236 },
                                                                       { "lost", t_lost }, { "gate", t_gate }, { "gov", t_gov } };
    if (!strcmp(w, "stream0") || !strcmp(w, "stream1")) { t_stream(w[6] == '1'); return 0; }
    for (unsigned i = 0; i < sizeof(t) / sizeof(t[0]); i++) if (!strcmp(w, t[i].name)) { t[i].fn(); printf("%s ok\n", w); return 0; }
    printf("no such test: %s\n", w);
    return 1;
}
"""


class TestTwoCanvas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = rig.build()
        C2.C_BODY, C2.OUT = GPU, C2.ROOT / "build" / "tests" / "two_canvas"
        cls.bc = C2.build(1)

    def real(self, name):
        out = C2.run(self.bc, [name])
        self.assertIn(name + " ok", out)

    def test_two_in_order(self): self.real("order")
    def test_the_net_and_its_evidence(self): self.real("net")
    def test_the_own_flow_tiers(self): self.real("tiers")
    def test_frame_times(self): self.real("hitch")
    def test_egomo_cleared_when_idle(self): self.real("ego")
    def test_the_236_tier(self): self.real("c236")
    def test_a_lost_label(self): self.real("lost")
    def test_the_gate_and_lists_never_sent(self): self.real("gate")
    def test_the_governor(self): self.real("gov")

    def test_the_same_lists(self):
        a, b = (C2.run(self.bc, [f"stream{q}"]).strip() for q in (0, 1))
        m = [re.fullmatch(r"STREAM lists (\d+) longest \d+ dwords, (\d+) with copies: (\w+)", x) for x in (a, b)]
        self.assertTrue(all(m), (a, b))
        self.assertGreater(int(m[0][1]), 200)
        self.assertEqual((m[0][1], m[0][3]), (m[1][1], m[1][3]))
        self.assertEqual((int(m[0][2]), m[1][2]), (0, m[1][1]))

    def test_core(self):
        with tempfile.TemporaryDirectory() as td:
            c, exe = pathlib.Path(td) / "core.c", pathlib.Path(td) / "core.exe"
            c.write_text(CORE, encoding="utf-8")
            subprocess.run(["clang", "-O1", "-Wall", "-Werror", "-Wno-unknown-warning-option", "-Wno-unused-function", "-D_CRT_SECURE_NO_WARNINGS", f"-I{SRC}", str(c), "-o", str(exe)], check=True)
            p = subprocess.run([str(exe)], capture_output=True, text=True, timeout=20)
            self.assertEqual(p.returncode, 0, p.stdout)

    def play(self, gpu, jitter, two, cost=1240, seed=1, frames=900, **kw):
        rnd = random.Random(seed)
        tr = [(1e3 * max(.3, rnd.gauss(12, 1)), 1e3 * max(1, rnd.gauss(gpu, jitter))) for _ in range(frames)]
        r = rig.run(self.exe, 60, tr, **{**dict(sub=1, depth=3, inject=120, fg_from=120, stall_at=120, stall_us=380000, mult=2, nmid=1, limit_us=33366.7, submit_own=1, c1=cost, two=two), **kw})
        r.m = rig.metrics(r, 300, frames - 20)
        ps = rig.pairs(r, 300, frames - 20)
        r.missing = sum(not m for _, m in ps) / len(ps)
        return r

    def test_rig_no_pair_is_missing(self):
        """The game of CUSA04529: 26 to 30 ms of GPU work in 33.4, three frames deep."""
        was, now = [], []
        for gpu in (26.0, 28.0, 30.0):
            for jitter in (1.0, 2.0, 4.0):
                for seed in (1, 2):
                    a, b = (self.play(gpu, jitter, q, seed=seed) for q in (0, 1))
                    what = (gpu, jitter, seed, a.end, b.end)
                    was.append(a.missing); now.append(b.missing)
                    self.assertEqual((b.end["busy"], b.end["full"], b.end["over"], b.end["lost"]), (0, 0, 0, 0), what)
                    self.assertLess(b.missing, .02, what)
                    self.assertGreater(b.m["fps"], 29.9, what)
                    self.assertLessEqual(b.m["step"], a.m["step"] + .5, what)
                    self.assertLess(b.m["lat"], a.m["lat"] + 21.0, what)                   # one refresh is the price of every pair, and not more
        self.assertGreater(statistics.mean(was), .08)
        self.assertLess(statistics.mean(now), .004)

    def test_rig_time_to_spare_costs_nothing(self):
        """A stall leaves the queue one refresh too long: one pair, and the picture is as early as without the flag."""
        for gpu in (24.0, 26.0, 28.0):
            a, b = self.play(gpu, .5, 0), self.play(gpu, .5, 1)
            self.assertEqual(b.end["left"], 1, (gpu, b.end))
            self.assertAlmostEqual(a.m["lat"], b.m["lat"], delta=1.0, msg=str(gpu))
            self.assertGreater(b.m["pics"], 59.8)

    def test_rig_a_full_gpu(self):
        """The canvases cost the game 1 to 2 frames a second and bring 11 to 13 real pictures (copies are none), at more even distances."""
        for gpu in (30.0, 32.0):
            a, b = (self.play(gpu, 1.0, q, cost=5200, frames=1500, copy=1.5) for q in (0, 1))
            self.assertGreaterEqual(b.end["full"], 2, (gpu, b.end))
            self.assertGreater(b.m["fps"], a.m["fps"] - 2.6, (gpu, a.m, b.m))
            self.assertGreaterEqual(b.m["pics"], a.m["pics"] - .2, (gpu, a.m, b.m))
            real = [r.m["fps"] * (2 - r.missing - r.end["copies"] / 1380) for r in (a, b)]
            self.assertGreater(real[1], real[0] + 6, (gpu, real))
            self.assertLess(b.m["step"], a.m["step"] - 2, (gpu, a.m, b.m))

    def test_rig_elsewhere_nothing_changes(self):
        """A held game, 120 Hz, x3, VideoOut's own flips: the same output line for line, on a GPU with time to spare and on a full one."""
        for hz, kw in ((60, {}), (60, dict(sub=1, stall_at=120, stall_us=380000)), (120, dict(submit_own=1)), (120, dict(mult=3, nmid=2)), (60, dict(submit_own=1, vout=1))):
            for gpu in (14, 24, 30):
                rnd = random.Random(5)
                tr = [(1e3 * max(.3, rnd.gauss(8, 1)), 1e3 * max(1, rnd.gauss(gpu, 1))) for _ in range(500)]
                a, b = (rig.run(self.exe, hz, tr, **{**dict(mult=2, nmid=1, limit_us=33366.7, two=q), **kw}) for q in (0, 1))
                self.assertEqual((a.shown, a.game), (b.shown, b.game), (hz, gpu, kw))

    def test_wiring(self):
        # a beta default on a base console ("0" = off); a PS4 Pro has to ask for it
        self.assertIn('const int two = flag_fd_text(sceKernelOpen(LOG_DIR "/two_canvas", 0, 0), t, sizeof(t));', MAIN)
        self.assertIn('cv_two_on = beta_flag_eff(two ? t : NULL, g_is_neo <= 0 && beta_default("two_canvas"), 1);', MAIN)
        self.assertEqual(len(re.findall(r"\bcv_two_on = ", MAIN + LIVE)), 1)
        # said before the canvas of each frame is built, in the only hook that uses it (route 1)
        self.assertRegex(MAIN, r"cv_two_free = g_submit_free != 0 && !g_own_pace\.go;[^\n]*\s+if \(alone\) n = 0u;\s+else if \(nm_out > 1u\)\s+n = canvas_build_multi\(&mine, g_buf\[index\]")
        self.assertEqual(MAIN.count("cv_two_free = "), 1)
        # who looks at a canvas in flight looks at both
        self.assertIn("if (canvas_slot_open(osd_slot)) continue;", MAIN)
        self.assertNotRegex(re.sub(r"//.*", "", MAIN), r"cv_pending_slot|cv_label != ")
        # every static that a build leaves for its harvest is in the record: a new cv_*pend* one has to go there too
        fields = set(re.findall(r"X\((cv_\w+)\)", LIVE[LIVE.index("#define CV_PEND_CORE"):LIVE.index("#define CV_PEND_ALL")]))
        tier = (SRC / "c236tier.h").read_text(encoding="utf-8")
        left = set()
        for line in re.findall(r"^static [^(\n]*;", LIVE + tier, re.M):
            left |= {n for n in re.findall(r"\b(cv_\w*pend\w*)\b", line.split("/*")[0])}
        # (the first two are kept apart, other threads read them; the third is about the target of the vectors, not about a canvas)
        self.assertEqual(left - fields - {"cv_pending_seq", "cv_pending_slot", "cv_gov_vpend"}, set())


if __name__ == "__main__":
    unittest.main()
