#!/usr/bin/env python3
"""C236T step 1: the classic 2.36 frame generation as a flag-gated canvas tier (classic/source/c236tier.h).

Flag /data/bb_probe/c236tier (list of CUSA ids or "all", read once by plugin_load). Compiles the real canvas_live.h
(canvas_build + canvas_harvest + the governor) with the real c236tier.h, the real fill_table8_wh of fg8_table.h and the
gv.c slices of test_keepvec / test_gpu_governor, and checks:
  1. flag absent = unchanged: the same session (own flow, trusted game vectors, vectors lost and back) gives the same
     canvas DCB words, canvas table bytes and log in a build without the tier (CV_C236 0) and in a build with it and
     the flag off (g_cv_c236 0); the 2.36 table area of the slot page stays untouched.
  2. flag + no game vectors: the 2.36 tier is chosen; its passes pyr8 me3 me2 gm8 fgs8 me1 mf8 | WaitFlipDone(mid) |
     phase8 warp8 [rcas8] read the 2.36 table in the slot page, then retain_b on the canvas table; every work V# of the
     table lies in the tier's own 0x190000 bytes (alloc_flex_gpu, once), never in g_work (the net's pool scratch); P is
     the canvas history (B on a cold frame), C = B, the output = the canvas scanout (mid); the first frame repeats P
     (flags bit 1), the next ones are warm (FG8_FLAG_PYR_WARM, parity alternating); the governor is not sampled and its
     tier is kept also through gpu_busy_skips of a 2.36 frame (control: the own flow steps down there); one set-up line
     and a 'C236 ms:' line every 20 s; the canvas total of the PASSES line counts the 2.36 frames.
  3. flag + trusted game vectors: the vector order, never the tier; vectors lost mid-session -> the tier at once,
     vectors back -> the vector order with one cold frame; every switch is logged with its frame number.
  4. allocation failure: the flag is ignored with one log line, the own flow runs, no second try.
  5. the flag parser: "all" / "1" / "*" / the listed CUSA; absent, empty, "0" first, another title -> off.
  6. static: build_dcb_flow8 (the classic emitter) is byte-identical to 59459d3 and still passes g_work and its own P;
     fg8_c236_flags is the same expression as its base_flags; c236tier.h never names g_work; main.c builds the tier
     (CV_C236 1 before canvas_live.h) and plugin_load reads the flag with raw kernel IO.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC = ROOT / "classic" / "source"
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
OUT = ROOT / "build" / "tests" / "c236tier"
MAIN_C = (SRC / "main.c").read_text(encoding="utf-8")
DESC = (SRC / "fg8_table.h").read_text(encoding="utf-8")

sys.path.insert(0, str(HERE))
import test_keepvec as KV  # noqa: E402
import test_gpu_governor as GOV  # noqa: E402

FLOW8_SHA_59459D3 = "251aba87383816a5d9a6bba6857c12e61aeeda40478206e1733f0d5c0323f148"

C236_PRE = r"""
static uint8_t *c236buf;
static int c236_fail = 0, c236_allocs = 0;
#if C236_ON
#define CV_C236 1
static int g_sh8_ok = 1;
/* code offsets in g_gpu: pyr8 me3 me2 me1 phase8 warp8 dump8 gm8 fgs8 mf8 gv8 gvc8 warp8g gvz8 rcas8 osd8 pcopy8 */
static uint32_t g_sh8_off[17] = { 0x8000u, 0x8400u, 0x8800u, 0x8C00u, 0x9000u, 0x9400u, 0x9800u, 0x9C00u, 0xA000u,
                                  0xA400u, 0u, 0u, 0u, 0u, 0xA800u, 0xAC00u, 0xB000u };
#define PYR8_RSRC1 0xA001u
#define PYR8_RSRC2 0xA002u
#define ME3_RSRC1 0xA011u
#define ME3_RSRC2 0xA012u
#define ME2_RSRC1 0xA021u
#define ME2_RSRC2 0xA022u
#define ME1_RSRC1 0xA031u
#define ME1_RSRC2 0xA032u
#define PHASE8_RSRC1 0xA041u
#define PHASE8_RSRC2 0xA042u
#define WARP8_RSRC1 0xA051u
#define WARP8_RSRC2 0xA052u
#define GM8_RSRC1 0xA071u
#define GM8_RSRC2 0xA072u
#define FGS8_RSRC1 0xA081u
#define FGS8_RSRC2 0xA082u
#define MF8_RSRC1 0xA091u
#define MF8_RSRC2 0xA092u
#define RCAS8_RSRC1 0xA0E1u
#define RCAS8_RSRC2 0xA0E2u
#define STATS_OFF 0x960u
static volatile uint32_t *g_mon;
static int g_t_prev_half16 = 0;
#include "fg_res.h"
@FG8_SLICE@
/* main.c helpers (the real ones read g_opt_* / g_cfg; checked against build_dcb_flow8 by the static part) */
static uint32_t st_rcas = 0u, st_flags_calls = 0u;
static uint32_t fg8_c236_flags(int pyr_warm, int force_repeat)
{
    st_flags_calls++;
    return (pyr_warm ? FG8_FLAG_PYR_WARM : 0u) | (force_repeat ? 2u : 0u) | (700u << 16);
}
static uint32_t fg8_c236_post(uint32_t *tb, uint8_t *slotb)
{
    (void)slotb;
    tb[136] = 0u; tb[137] = st_rcas; tb[138] = tb[139] = 0u;
    return st_rcas;
}
#endif
"""

C_BODY = r"""
static uint64_t fnv(uint64_t h, const void *p, size_t n)
{
    const uint8_t *b = (const uint8_t *)p;
    for (size_t i = 0; i < n; i++) { h ^= b[i]; h *= 0x100000001b3ull; }
    return h;
}
static uint64_t scen_h = 0xcbf29ce484222325ull;
static uint32_t scen_frames = 0;

static void stamp_and_harvest(uint32_t gpu_us, uint32_t slack_us, float reset)
{
    volatile uint64_t *t = (volatile uint64_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES + CV_STAMPS);
    /* one monotone timeline (1 tick = 1 us): the passes share gpu_us, the wait before pass cv_pend_wait takes slack_us */
    uint64_t base = sim_now, n = cv_pend_count ? cv_pend_count : 1u;
    for (unsigned i = 0; i <= cv_pend_count; i++)
        t[i] = base + (uint64_t)gpu_us * i / n + (i > cv_pend_wait ? slack_us : 0u);
    t[CV_COUNT + 1u] = t[cv_pend_wait] + slack_us;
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
    *cv_label = cv_pending_seq;
    canvas_harvest();
}

static uint32_t last_n = 0, last_slot = 0, last_seq = 0;
static uint32_t build_only(uint32_t dt_us)
{
    sim_now += dt_us;
    fill_plausible_depth();
    last_slot = seq % 4u; last_seq = seq;
    uint32_t n = canvas_build(&dcb, B_ADDR, MID_ADDR, 1920, 8, last_slot, seq, dt_us, 1, 1, 15, tail);
    seq++;
    last_n = n;
    if (n) {
        scen_h = fnv(scen_h, dcb, n * 4u);
        scen_h = fnv(scen_h, cv_ctl + cv_pending_slot * CV_SLOT_BYTES, 0xE00u);
        scen_frames++;
    }
    return n;
}
static uint32_t run_one(uint32_t dt_us, uint32_t gpu_us, uint32_t slack_us, float reset)
{
    uint32_t n = build_only(dt_us);
    if (n) stamp_and_harvest(gpu_us, slack_us, reset);
    return n;
}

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
    ASSERT(gv_mvfg_trusted(V.gen) && cv_rate >= 950u && cv_rate <= 1050u);
}
static void arm_ownflow(void)
{
    reset_session("01.00", 0);
    strcpy(g_title, "CUSA05571"); strcpy(g_title_id, "CUSA05571");
    arm_z_direct();
    V.ok = 0;
    for (int i = 0; i < 95; i++) run_one(33367u, 5500u, 6000u, 0.f);
    ASSERT(cv_rate >= 950u && cv_rate <= 1050u && cv_gov_tier == CV_GOV_FULL);
}

/* one session, the same in every build: own flow, trusted vectors, vectors lost and back */
static void scenario(void)
{
    arm_ownflow();
    for (int i = 0; i < 40; i++) run_one(33367u, 5500u, 6000u, 0.f);
    arm_std_mv();
    for (int i = 0; i < 40; i++) run_one(33367u, 5300u, 8000u, 0.f);
    V.ok = 0;
    for (int i = 0; i < 20; i++) run_one(33367u, 5500u, 6000u, 0.f);
    V.ok = 1;
    for (int i = 0; i < 20; i++) run_one(33367u, 5300u, 8000u, 0.f);
    uint8_t zero[0x400];
    memset(zero, 0, sizeof(zero));
    for (uint32_t s = 0; s < 4u; s++)   /* the 2.36 table area of every slot page is never written */
        ASSERT(memcmp(g_gpu + SLOT0 + s * SLOT_SZ + 0xB00u, zero, 0x400u) == 0);
    printf("SCENARIO frames %u dcb %016llx log %016llx\n", scen_frames, (unsigned long long)scen_h,
           (unsigned long long)fnv(0xcbf29ce484222325ull, logbuf, logn));
}

#if C236_ON
/* ---- PM4 walk of the last canvas DCB ---- */
typedef struct { uint64_t code, table; uint32_t gx, gy, wait; } Disp;
static Disp dl[64];
static uint32_t dn = 0;
static void walk(const uint32_t *p, uint32_t words)
{
    uint64_t code = 0, table = 0;
    uint32_t k = 0;
    dn = 0;
    while (k < words) {
        uint32_t hdr = p[k];
        ASSERT((hdr >> 30) == 3u);
        uint32_t op = (hdr >> 8) & 0xFFu, cnt = ((hdr >> 16) & 0x3FFFu) + 1u;
        if (op == 0x76u && p[k + 1] == 0x20Cu) code = ((uint64_t)p[k + 2] << 8) | ((uint64_t)p[k + 3] << 40);
        if (op == 0x76u && p[k + 1] == 0x240u) table = (uint64_t)p[k + 2] | ((uint64_t)p[k + 3] << 32);
        if (op == 0x15u) { ASSERT(dn < 64u); dl[dn].code = code; dl[dn].table = table; dl[dn].gx = p[k + 1]; dl[dn].gy = p[k + 2]; dl[dn].wait = 0; dn++; }
        if (op == 0x10u && cnt == 6u) { ASSERT(dn < 64u); memset(&dl[dn], 0, sizeof(dl[dn])); dl[dn].wait = 1; dn++; }
        k += 1u + cnt;
    }
    ASSERT(k == words);
}
static uint64_t t_addr(const uint32_t *t) { return ((uint64_t)t[0] << 8) | ((uint64_t)(t[1] & 0xFFu) << 40); }
static uint64_t v_addr(const uint32_t *v) { return (uint64_t)v[0] | ((uint64_t)(v[1] & 0xFFFFu) << 32); }
static int in_range(uint64_t a, const uint8_t *b, size_t n) { return a >= (uint64_t)(uintptr_t)b && a < (uint64_t)(uintptr_t)b + n; }
static uint64_t sh(uint32_t i) { return (uint64_t)(uintptr_t)g_gpu + g_sh8_off[i]; }

/* the last built frame is a 2.36 frame: passes, tables, buffers */
static void check_c236_frame(int expect_rcas, int expect_cold, int expect_rep)
{
    walk(dcb, last_n);
    uint64_t tbl = (uint64_t)(uintptr_t)(g_gpu + SLOT0 + last_slot * SLOT_SZ + 0xB00u);
    uint64_t ctab = (uint64_t)(uintptr_t)(cv_ctl + last_slot * CV_SLOT_BYTES);
    static const uint32_t idx[9] = { 0u, 1u, 2u, 7u, 8u, 3u, 9u, 4u, 5u };
    static const uint32_t gx[9] = { 30u, 30u, 15u, 1u, 32u, 30u, 30u, 1u, 240u }, gy[9] = { 68u, 17u, 34u, 1u, 1u, 68u, 68u, 1u, 135u };
    uint32_t want = 9u + 1u + (expect_rcas ? 1u : 0u) + 1u;   /* + the wait, [+ rcas8], + retain_b */
    if (dn != want) printf("dispatches %u, want %u\n", dn, want);
    ASSERT(dn == want);
    for (uint32_t j = 0, d = 0; j < 9u; j++, d++) {
        if (j == 7u) { ASSERT(dl[d].wait); d++; }   /* WaitFlipDone(mid) between mf8 and phase8 */
        ASSERT(!dl[d].wait && dl[d].code == sh(idx[j]) && dl[d].table == tbl && dl[d].gx == gx[j] && dl[d].gy == gy[j]);
    }
    if (expect_rcas) ASSERT(dl[10].code == sh(14u) && dl[10].table == tbl && dl[10].gx == 240u && dl[10].gy == 135u);
    Disp *rb = &dl[dn - 1u];
    ASSERT(rb->code == cv_addr(CV_CODE_OFFSET) + cv_pass[CV_RETAIN_PASS].offset && rb->table == ctab);
    ASSERT(rb->gx == cv_pass[CV_RETAIN_PASS].gx && rb->gy == cv_pass[CV_RETAIN_PASS].gy);
    const uint32_t *tb = (const uint32_t *)(uintptr_t)tbl;
    /* P = the canvas history (B when cold), C = B, out = the scanout */
    ASSERT(t_addr(tb + 0) == (expect_cold ? B_ADDR : cv_addr(CV_HISTORY_OFFSET)));
    ASSERT(t_addr(tb + 8) == B_ADDR && t_addr(tb + 16) == MID_ADDR);
    if (!expect_cold) ASSERT((((tb[4] >> 13) & 0x3FFFu) + 1u) == 1920u && ((tb[3] >> 20) & 31u) == 8u);   /* history: its own T# */
    /* every work V# in the tier's own memory, none in g_work (the net's scratch) */
    static const uint32_t vofs[14] = { 32, 36, 40, 44, 48, 52, 56, 60, 64, 68, 72, 80, 84, 96 };
    for (uint32_t i = 0; i < 14u; i++) {
        uint64_t a = v_addr(tb + vofs[i]);
        ASSERT(in_range(a, c236buf, 0x190000u));
        ASSERT(!in_range(a, g_work, CV_POOL_BYTES));
    }
    ASSERT(cv_c236_work == c236buf);
    ASSERT(cv_pend_c236 == (expect_rep ? 2u : 1u) && cv_pend_order == 0 && cv_pend_count == CV_C236_N && cv_pend_wait == CV_C236_WAIT);
}

static void test_parser(void)
{
    ASSERT(!cv_c236_listed(0, "CUSA08519"));
    ASSERT(!cv_c236_listed("", "CUSA08519"));
    ASSERT(cv_c236_listed("all", "CUSA08519"));
    ASSERT(cv_c236_listed("all\n", "CUSA00207"));
    ASSERT(cv_c236_listed("1", "CUSA08519") && cv_c236_listed("*", "CUSA08519"));
    ASSERT(cv_c236_listed("CUSA08519", "CUSA08519"));
    ASSERT(cv_c236_listed("CUSA00207, CUSA08519\r\n", "CUSA08519"));
    ASSERT(!cv_c236_listed("CUSA00207", "CUSA08519"));
    ASSERT(!cv_c236_listed("0 CUSA08519", "CUSA08519"));
    ASSERT(!cv_c236_listed("CUSA085190", "CUSA08519"));
    printf("C236 parser: ok\n");
}

static void test_ownflow_tier(void)
{
    arm_ownflow();
    for (int i = 0; i < 5; i++) run_one(33367u, 5500u, 6000u, 0.f);
    ASSERT(cv_pend_order == NULL && cv_pend_c236 == 0u);
    log_clear();
    g_cv_c236 = 1;
    uint32_t tier0 = cv_gov_tier, hold0 = cv_gov_hold, pos0 = cv_gov_pos, allocs0 = c236_allocs;
    /* first frame: set-up (one line), the tier on, a repeat of P (the previous real frame: the history) */
    ASSERT(run_one(33367u, 3000u, 6000u, 0.f) > 0u);
    ASSERT(g_cv_c236 == 2 && cv_c236_work == c236buf && c236_allocs == allocs0 + 1);
    ASSERT(seen("C236: tier armed") && seen("0x190000") && seen("alloc_flex_gpu"));
    printf("  log: %s", logbuf);
    {
        char want[64];
        snprintf(want, sizeof(want), "C236: seq %u: tier on", last_seq);
        ASSERT(seen(want));
    }
    check_c236_frame(0, 0, 1);
    const uint32_t *tb = (const uint32_t *)(uintptr_t)(g_gpu + SLOT0 + last_slot * SLOT_SZ + 0xB00u);
    ASSERT((tb[30] & 2u) && !(tb[30] & FG8_FLAG_PYR_WARM) && tb[28] == 0u);   /* entry: repeat, cold pyramid */
    uint32_t par = tb[28];
    /* warm frames: the pyramid parity alternates, P = history */
    for (int i = 0; i < 6; i++) {
        ASSERT(run_one(33367u, 3000u, 6000u, 0.f) > 0u);
        check_c236_frame(0, 0, 0);
        tb = (const uint32_t *)(uintptr_t)(g_gpu + SLOT0 + last_slot * SLOT_SZ + 0xB00u);
        ASSERT(!(tb[30] & 2u) && (tb[30] & FG8_FLAG_PYR_WARM) && tb[28] == (par ^ 1u));
        par = tb[28];
    }
    /* rcas8 on the mid when the post-process is on */
    st_rcas = 1u;
    ASSERT(run_one(33367u, 3000u, 6000u, 0.f) > 0u);
    check_c236_frame(1, 0, 0);
    st_rcas = 0u;
    /* a period > 66.7 ms: the classic repeat guard (the mid is P = the history), the pyramid stays warm */
    ASSERT(run_one(70000u, 3000u, 6000u, 0.f) > 0u);
    check_c236_frame(0, 0, 1);
    tb = (const uint32_t *)(uintptr_t)(g_gpu + SLOT0 + last_slot * SLOT_SZ + 0xB00u);
    ASSERT((tb[30] & 2u) && (tb[30] & FG8_FLAG_PYR_WARM));
    /* a cold canvas frame (no valid history): P = B, repeat, cold pyramid; the next one is warm again */
    __atomic_store_n(&cv_need_cold, 1, __ATOMIC_RELEASE);
    ASSERT(run_one(33367u, 3000u, 6000u, 0.f) > 0u);
    check_c236_frame(0, 1, 1);
    tb = (const uint32_t *)(uintptr_t)(g_gpu + SLOT0 + last_slot * SLOT_SZ + 0xB00u);
    ASSERT((tb[30] & 2u) && !(tb[30] & FG8_FLAG_PYR_WARM) && tb[28] == 0u);
    ASSERT(run_one(33367u, 3000u, 6000u, 0.f) > 0u);
    check_c236_frame(0, 0, 0);
    tb = (const uint32_t *)(uintptr_t)(g_gpu + SLOT0 + last_slot * SLOT_SZ + 0xB00u);
    ASSERT(!(tb[30] & 2u) && (tb[30] & FG8_FLAG_PYR_WARM) && tb[28] == 1u);
    /* the governor is not sampled on 2.36 frames: window and tier as before */
    ASSERT(cv_gov_tier == tier0 && cv_gov_hold == hold0 && cv_gov_pos == pos0);
    ASSERT(c236_allocs == allocs0 + 1);   /* once */
    /* 20 s of frames: the 'C236 ms:' line, PASSES counts the 2.36 frames in its canvas total */
    log_clear();
    for (int i = 0; i < 640; i++) run_one(33367u, 3000u, 6000u, 0.f);
    ASSERT(seen("C236 ms: pyr8 ") && seen(" retain_b ") && seen("canvas total"));
    {
        extern char *strchr(const char *, int);
        const char *cl = strstr(logbuf, "C236 ms:"), *ce = strchr(cl, '\n');
        printf("  log: %.*s\n", (int)(ce - cl), cl);
    }
    {
        const char *pl = strstr(logbuf, "PASSES ms: mode full canvas ");
        ASSERT(pl);
        float c = 0.f;
        extern int sscanf(const char *, const char *, ...);
        ASSERT(sscanf(pl, "PASSES ms: mode full canvas %f", &c) == 1 && c > 2.5f && c < 3.5f);
    }
    ASSERT(cv_gov_tier == tier0 && cv_gov_hold == hold0);
    /* gpu_busy_skips of a 2.36 frame: the tier is kept and it is logged */
    log_clear();
    ASSERT(build_only(33367u) > 0u && cv_pend_c236);
    for (int i = 0; i < 6; i++) ASSERT(build_only(33367u) == 0u);
    ASSERT(cv_gov_tier == tier0 && seen("C236: budget governor holds tier"));
    stamp_and_harvest(3000u, 6000u, 0.f);
    printf("C236 own-flow title: tier on, own work, warm parity, governor held: ok\n");

    /* control: the same busy skips on the own flow step the governor down (unchanged rule) */
    g_cv_c236 = 0;
    for (int i = 0; i < 3; i++) run_one(33367u, 5500u, 6000u, 0.f);
    ASSERT(cv_pend_c236 == 0u && cv_pend_order == NULL);
    uint32_t t1 = cv_gov_tier;
    ASSERT(build_only(33367u) > 0u);
    for (int i = 0; i < 6; i++) build_only(33367u);
    ASSERT(cv_gov_tier != t1);
    stamp_and_harvest(5500u, 6000u, 0.f);
    printf("C236 control: own-flow busy skips still step the governor: ok\n");
    g_cv_c236 = 2;
}

static void test_vectors_and_switch(void)
{
    arm_std_mv();
    ASSERT(g_cv_c236 == 2);
    log_clear();
    for (int i = 0; i < 10; i++) {
        ASSERT(run_one(33367u, 5300u, 8000u, 0.f) > 0u);
        ASSERT(cv_pend_c236 == 0u && cv_pend_order != NULL && cv_pend_order != (const uint8_t *)0);
    }
    ASSERT(!seen("C236: seq"));
    /* vectors lost mid-session: the tier at once, logged with the frame number */
    V.ok = 0;
    ASSERT(run_one(33367u, 3000u, 6000u, 0.f) > 0u);
    {
        char want[64];
        snprintf(want, sizeof(want), "C236: seq %u: tier on", last_seq);
        ASSERT(seen(want));
    }
    ASSERT(cv_pend_c236 == 2u || cv_pend_c236 == 1u);
    for (int i = 0; i < 4; i++) { ASSERT(run_one(33367u, 3000u, 6000u, 0.f) > 0u); check_c236_frame(0, 0, 0); }
    /* vectors back: the vector order, one cold frame (the net / gather restart), logged */
    V.ok = 1;
    ASSERT(run_one(33367u, 5300u, 8000u, 0.f) > 0u);
    {
        char want[64];
        snprintf(want, sizeof(want), "C236: seq %u: tier off", last_seq);
        ASSERT(seen(want));
    }
    ASSERT(cv_pend_c236 == 0u && cv_pend_order != NULL && cv_gov_pend_cold == 1u);
    ASSERT(run_one(33367u, 5300u, 8000u, 0.f) > 0u && cv_pend_c236 == 0u && cv_gov_pend_cold == 0u);
    printf("C236 vector title: vector order kept, clean switches both ways: ok\n");
}

static void test_alloc_failure(void)
{
    g_cv_c236 = 1;
    cv_c236_work = 0;
    c236_fail = 1;
    arm_ownflow();   /* the first frame of it sets the tier up: refused */
    ASSERT(g_cv_c236 == 0 && cv_c236_work == 0 && c236_allocs == 1);
    ASSERT(seen("C236: c236tier flag ignored"));
    for (int i = 0; i < 10; i++) {
        ASSERT(run_one(33367u, 5500u, 6000u, 0.f) > 0u);
        ASSERT(cv_pend_c236 == 0u && cv_pend_order == NULL);
    }
    ASSERT(c236_allocs == 1);
    c236_fail = 0;
    printf("C236 allocation failure: flag ignored, own flow: ok\n");
}
#endif

int main(int argc, char **argv)
{
    (void)argv;
    work = fixed_alloc(0x3000000000ull, CV_POOL_BYTES);
    gpu = fixed_alloc(0x3100000000ull, GPU_SZ);
    ctl = fixed_alloc(0x3200000000ull, 0x20000u);
    egoflex = fixed_alloc(0x3300000000ull, 0x180000u);
    c236buf = fixed_alloc(0x3400000000ull, 0x190000u);
    g_gpu = gpu; g_work = work; g_pre_work = work;
#if C236_ON
    g_mon = (volatile uint32_t *)(gpu + 0xE00u);
#endif
    tail[0] = PKT3(0x10, 63, 0);
    if (argc == 2) {   /* the flag-absent session */
        scenario();
        return 0;
    }
#if C236_ON
    test_parser();
    test_alloc_failure();
    test_ownflow_tier();
    test_vectors_and_switch();
    printf("test_c236tier: all checks passed\n");
#endif
    return 0;
}
"""


def fn_text(src: str, sig: str) -> str:
    return src.split(sig, 1)[1].split("\n}\n", 1)[0]


def static_checks() -> None:
    flow8 = fn_text(MAIN_C, "static uint32_t build_dcb_flow8(")
    assert hashlib.sha256(flow8.encode()).hexdigest() == FLOW8_SHA_59459D3, "build_dcb_flow8 changed"
    assert "fill_table8_wh(tb, P, C, M1, g_bw, g_bh, pitch, tidx, r, mid1_packed, base_flags, g_work, g_mon, stats);" in flow8
    m = re.search(r"uint32_t base_flags = (.*?);\n", flow8, re.S)
    assert m, "base_flags expression"
    base = re.sub(r"\s+", "", m.group(1))
    helper = fn_text(MAIN_C, "static uint32_t fg8_c236_flags(int pyr_warm, int force_repeat)")
    m2 = re.search(r"return (.*?);\s*$", helper, re.S)
    assert m2, "fg8_c236_flags return"
    assert re.sub(r"\s+", "", m2.group(1)) == base, "fg8_c236_flags differs from build_dcb_flow8's base_flags"
    c236 = (SRC / "c236tier.h").read_text(encoding="utf-8")
    code = re.sub(r"/\*.*?\*/", "", c236, flags=re.S)
    code = re.sub(r"//[^\n]*", "", code)
    assert "g_work" not in code, "c236tier.h names g_work"
    assert "fill_table8_wh(" in code and "cv_c236_work" in code
    i_def, i_inc = MAIN_C.find("#define CV_C236 1"), MAIN_C.find('#include "canvas_live.h"')
    assert 0 <= i_def < i_inc, "main.c: CV_C236 1 before canvas_live.h"
    assert "sceKernelOpen(CV_C236_FILE" in MAIN_C and "cv_c236_listed(" in MAIN_C, "plugin_load reads the flag"
    live = (SRC / "canvas_live.h").read_text(encoding="utf-8")
    assert "#ifndef CV_C236\n#define CV_C236 0" in live
    print("C236 static: build_dcb_flow8 byte-identical to 59459d3 (g_work, own P), flags expression shared: ok")


def build(on: int) -> pathlib.Path:
    OUT.mkdir(parents=True, exist_ok=True)
    h = KV.HARNESS
    for a, b in (("static _Alignas(256) uint8_t work[CV_POOL_BYTES], gpu[GPU_SZ], ctl[0x20000];",
                  "static uint8_t *work, *gpu, *ctl;"),
                 ("static uint8_t *g_gpu = gpu, *g_work = work;", "static uint8_t *g_gpu, *g_work;"),
                 ("static void *g_pre_work = work;", "static void *g_pre_work;"),
                 ("return n == sizeof(ctl) ? ctl : 0;", "return n == 0x20000u ? ctl : 0;")):
        assert a in h, a
        h = h.replace(a, b)
    tm = KV.TEST_MAIN[:KV.TEST_MAIN.index("int main(void)")].replace(
        "return CV_POOL_BYTES;", "return g_cv_lite == 3 ? CV_PCL_POOL_HY : CV_POOL_BYTES;")
    gov = GOV.C_TEST
    old_alloc = "static void *alloc_flex_gpu(size_t bytes, size_t align) { (void)bytes; (void)align; return egoflex; }"
    assert old_alloc in gov
    gov = gov.replace(old_alloc, C236_PRE.replace("@FG8_SLICE@", fg8_slice()) +
                      "static void *alloc_flex_gpu(size_t bytes, size_t align)\n{\n    (void)align;\n"
                      "    if (bytes == 0x190000u) { c236_allocs++; return c236_fail ? 0 : c236buf; }\n"
                      "    return egoflex;\n}\n")
    decls = KV.between("#define PD_SLOTS", "// descriptors (same encodings")
    pstruct = KV.between("#define PD_DIR", "static const char *pdz_name")
    wide = KV.between("// ---- gv_wide: IO thread", "// ---- gv_wide end")
    gv_dfg = KV.between("// ---- depth_fg:", "void gv_scan_gate")
    gv_mfg = KV.between("int gv_mvfg_target(", "int gv_scan_only_on(")
    gvc_blk = KV.between("// ---- gvcache: IO thread", "// ---- gvcache end")
    dfix = KV.between("// ---- depthfix:", "// ---- depthfix end")
    fg_tbl = DESC[DESC.index("static inline void make_t_ex"):DESC.index("static inline void fill_pcopy8_table")]
    funcs = KV.fn("mk_t_target") + KV.fn("mv_score") + KV.fn("mv_collect") + wide + KV.fn("mvfg_pick") + KV.fn("mvw_target")
    src = (f"#define C236_ON {on}\n" + KV.macro("PKT3") + h + fg_tbl + KV.macro("PASS_BARRIER") + KV.macro("SET_PASS") +
           decls + pstruct + funcs + gv_dfg + gv_mfg + gvc_blk + dfix + gov + tm + C_BODY)
    c_path, bc_path = OUT / f"c236_{on}.c", OUT / f"c236_{on}.bc"
    c_path.write_text(src, encoding="utf-8")
    subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O1", "-fno-builtin", "-w",
                    "-I", str(SRC), "-emit-llvm", "-c", str(c_path), "-o", str(bc_path)], check=True)
    return bc_path


def fg8_slice() -> str:
    return DESC[DESC.index("// work memory layout of mode 8"):DESC.index("#undef WA") + len("#undef WA")] + "\n"


def run(bc: pathlib.Path, args: list[str]) -> str:
    r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)] + args, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout[-6000:])
        print(r.stderr[-3000:])
        raise SystemExit(f"test_c236tier: {bc.name} exit {r.returncode}")
    return r.stdout


def main() -> None:
    static_checks()
    off, on = build(0), build(1)
    s0, s1 = run(off, ["scenario"]).strip(), run(on, ["scenario"]).strip()
    print("without the tier:", s0)
    print("tier, flag off:  ", s1)
    assert s0.startswith("SCENARIO frames ") and s0 == s1, "flag absent must be byte-for-byte today's behaviour"
    print("C236 flag absent: identical DCBs, canvas tables and log: ok")
    print(run(on, []), end="")


if __name__ == "__main__":
    main()
