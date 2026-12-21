#!/usr/bin/env python3
"""depthfix: the game depth target must not flap (wave5 console run 13.11, logs E:/ngfg/port/scan/wave5).

Runs the real gv.c pieces (decls, gvcache block, depthfix helpers z_pick / z_rev_of / z_evidence / zp_tick /
zp_rearm, gv_zfg_target / gv_zfg_invalid, mv_confirmed_holding) and the real canvas_live.h cv_zcheck on the host
(clang -> lli, harness of test_gvcache) and replays the patterns of the run:

 A. CUSA13323 / CUSA00207: a target plausible for 90 frames, then a 60-frame menu (implausible): kept (before: dropped
    after 30, 24 drops in 60 s); dropped only after 900 implausible frames in a row; a new target still after 30.
 B. CUSA13323: 1504a08000 written by one ALWAYS draw in the menu: reversed Z from gvcache kept (before: 'normal Z',
    stored to gvcache at 37.67 s, seeded 'normal' at 44.72 s) and not taken as a target (no z-tested draw); decided
    once from 527 GEQUAL draws, a later frame with 2 LEQUAL draws does not flip it.
 C. the depth the TAA pass reads (GV TAA pass depth=1504a08000) wins over a better scored 1525478000; without a TAA
    pass the geometry pass (380 LEQUAL draws) wins over a 20-draw copy pass with a higher score (CUSA00207).
 D. CUSA08519: two counted failures of the seeded depth in a long loading screen drop the depth entry only; the
    velocity entry and the file stay (before: 'gvcache dropped ... seeded targets failed the canvas check 2 times').
    A seeded depth that was plausible for 30 frames since the seed: the failure is not counted.
 F. DEPTHFIX-b: a proven target implausible for 90 frames (level change while LOCKED) allows a slow depth rescan
    (mv_confirmed_holding 0, target kept); 30 plausible frames or another generation end it; MSAA geometry not picked.
 E. CUSA08519: a seeded depth failing in each of its 12 menu seeds (one per 10 s, 120 s) is never counted; the file,
    the velocity and the depth stay, LOCK holds once gameplay starts (before: file dropped at the 5th failure).
 H. rev22 round 4, the whole real gv.c (driver of test_searchmode: PM4 frames -> gv_rewrite -> gv_io_tick); each case is
    its own run of the driver:
    locked: LOCKED at 1080p, 600 frames / 20 s, the last 10 s a menu without the scene depth: no scan starts, the
            target, its generation and 'proven' stay.
    tsharp: a complete scan where the game binds the same 1920x1080 depth through a T# with another pitch / tile: kept.
    drs:    another size in each of 3 complete scans: dropped once and not taken again (scanner, gvcache) until two
            scans in a row show the same size; two scans with one new size take it in place.
"""
import pathlib
import re
import shutil
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_gvcache as tg  # noqa: E402  (harness, LLVM paths, gv.c slicers)
import test_searchmode as sm  # noqa: E402  (driver around the whole gv.c)

CL = (tg.SRC / "canvas_live.h").read_text(encoding="utf-8")
OUT = tg.ROOT / "build" / "tests" / "depthflap"


def cl_fn(name: str) -> str:
    m = re.search(r"^static\s+[^\n(]+\b" + name + r"\([^)]*\)\n\{", CL, re.M)
    assert m, f"{name} not in canvas_live.h (depthfix not applied)"
    pos = CL.index("{", m.start())
    depth, end = 1, pos + 1
    while depth:
        depth += (CL[end] == "{") - (CL[end] == "}")
        end += 1
    return CL[m.start():end] + "\n"


def cl_defines() -> str:
    out = [ln for ln in CL.splitlines() if re.match(r"#define CV_Z_(BAD_NEW|PROVEN|STALE|FRESH)\b", ln)]
    assert len(out) == 4, "CV_Z_* hysteresis / stale constants not in canvas_live.h (DEPTHFIX-b not applied)"
    return ("\n".join(out) + "\nstatic uint32_t cv_zbad, cv_zgood_gen, cv_zbad_gen = 0xffffffffu;\n"
            "static uint32_t cv_zstale, cv_zfresh, cv_zstale_gen = 0xffffffffu;\n")


MAIN = r"""
#define F13323 "/data/bb_probe/gvcache-CUSA13323.txt"
#define F08519 "/data/bb_probe/gvcache-CUSA08519.txt"
static void session(const char *title, const char *ver)
{
    memset((void *)&V, 0, sizeof(V)); memset((void *)&Z, 0, sizeof(Z)); memset(&GC, 0, sizeof(GC));
    memset(&ZP, 0, sizeof(ZP)); memset(ZR, 0, sizeof(ZR)); g_zr_next = 0;
    memset(g_mvc, 0, sizeof(g_mvc)); g_mvc_n = 0;
    memset(g_mvban, 0, sizeof(g_mvban)); g_mvban_req = 0;
    g_gvc_req = 0; g_gvc_vgood = g_gvc_zgood = 0; g_taa_depth = 0;
    strcpy(g_title, title); strcpy(g_appver, ver);
    g_mvfg = 1; g_zfg = 1; g_probe_idle = 0; sim_unmapped = 0;
    sim_now += 1000000u;
    log_clear();
}
static void tick(int game) { gvc_tick(sim_now); if (game) g_gvc_game_n++; sim_now += 10000u; }
static pm4_rt_t *zrt(pm4_frame_t *f, uint64_t base, uint32_t pitch, uint32_t tile, uint32_t always, uint32_t gequal,
                     uint32_t lequal, int score)
{
    pm4_rt_t *r = &f->rt[f->nrt++];
    memset(r, 0, sizeof(*r));
    r->base = base; r->d.depth = 1; r->d.fmt = 3; r->d.num = 7; r->d.pitch = pitch; r->d.alloc_h = 1152; r->d.tile = tile;
    r->w = 1920; r->h = 1080; r->zfunc[7] = always; r->zfunc[6] = gequal; r->zfunc[3] = lequal;
    r->draws = r->zdraws = always + gequal + lequal; r->score = score;
    return r;
}
int main(void)
{
    /* A. canvas hysteresis */
    uint32_t drop = 0, at = 0;
    for (int i = 0; i < 90; i++) ASSERT(cv_zcheck(1, 2u) == 0);
    for (int i = 1; i <= 60; i++) if (cv_zcheck(0, 2u)) { drop = 1; at = (uint32_t)i; }
    ASSERT(!drop);                                   /* before: dropped at frame 30 of the menu */
    ASSERT(cv_zcheck(1, 2u) == 0);                   /* gameplay again: the run is over */
    for (int i = 1; i <= 900 && !drop; i++) if ((drop = cv_zcheck(0, 2u)) != 0) at = (uint32_t)i;
    ASSERT(drop == 0u);                                      /* 3e86c653: proven depth never dropped by cv_zcheck (stale handles it) */
    drop = 0;
    for (int i = 1; i <= 30 && !drop; i++) if (cv_zcheck(0, 4u)) { drop = 1; at = (uint32_t)i; }
    ASSERT(drop && at == 30u);                       /* a new generation (new / seeded target): 30 as before */
    for (int i = 0; i < 29; i++) ASSERT(cv_zcheck(1, 6u) == 0);
    for (int i = 1; i <= 30; i++) { uint32_t r = cv_zcheck(0, 6u); ASSERT(i < 30 ? r == 0 : r == 30u); }
    printf("A canvas: proven target (>= 30 plausible) kept through 60- and 900-frame runs (3e86c653); new target after 30\n");

    /* B. reversed Z from a menu frame; not taken; decided once */
    tg_reset_fs();
    fs_put(F13323, "gvcache 2\ntitle CUSA13323\nver 02.19\nfails 0\n"
                   "z 1504a08000 fmt 3 num 7 w 1920 h 1080 pitch 2048 alloch 1080 tile 0 zrev 1\n");
    session("CUSA13323", "02.19");
    tick(0);
    ASSERT(Z.ok && Z.seeded && Z.zrev == 1 && GC.z.ok && GC.z.zrev == 1);
    gv_zfg_invalid(Z.gen); tick(0);                       /* the seed dropped in the menu */
    ASSERT(!Z.ok);
    pm4_frame_t *f = &g_scan;
    memset(f, 0, sizeof(*f));
    pm4_rt_t *m = zrt(f, 0x1504a08000ull, 2048, 0, 1, 0, 0, 90);   /* menu: draws 1, always 1 */
    ASSERT(z_pick(f) == 0 && !z_evidence(m));
    ASSERT(z_rev_of(m) == 1);                        /* before: 'normal Z' (no Z.ok, ZC another address) */
    memset(f, 0, sizeof(*f));
    pm4_rt_t *g = zrt(f, 0x1504a08000ull, 2048, 0, 3, 527, 0, 100);   /* gameplay scan 32 */
    ASSERT(z_evidence(g) && z_rev_of(g) == 1);
    memset(f, 0, sizeof(*f));
    pm4_rt_t *o = zrt(f, 0x1504a08000ull, 2048, 0, 0, 0, 2, 100);     /* an odd frame: 2 LEQUAL draws */
    ASSERT(z_rev_of(o) == 1);
    memset(f, 0, sizeof(*f));
    pm4_rt_t *n = zrt(f, 0x8d05f0000ull, 2048, 0, 0, 0, 380, 80);     /* a normal-Z title: decided from evidence */
    ASSERT(z_rev_of(n) == 0);
    printf("B zrev: menu frame keeps reversed from gvcache, not taken (no z-tested draw); decided once, no flip\n");

    /* C. target choice */
    memset(f, 0, sizeof(*f));
    zrt(f, 0x1525478000ull, 1920, 14, 0, 20, 0, 95);
    zrt(f, 0x1504a08000ull, 2048, 0, 3, 527, 0, 70);
    g_taa_depth = 0x1504a08000ull;
    ASSERT(z_pick(f) == 1);
    g_taa_depth = 0;
    memset(f, 0, sizeof(*f));
    zrt(f, 0x8eb1d0000ull, 2048, 0, 0, 20, 0, 90);                  /* copy pass, higher score */
    zrt(f, 0x8d05f0000ull, 2048, 0, 0, 0, 380, 80);                 /* geometry pass */
    ASSERT(z_pick(f) == 1);
    memset(f, 0, sizeof(*f));
    zrt(f, 0x8eb1d0000ull, 2048, 0, 0, 200, 0, 90);
    zrt(f, 0x8d05f0000ull, 2048, 0, 0, 0, 380, 80);                 /* < 4x: the score decides as before */
    ASSERT(z_pick(f) == 0);
    memset(f, 0, sizeof(*f));                                          /* D1: an MSAA geometry pass is not capturable */
    zrt(f, 0x8eb1d0000ull, 2048, 0, 0, 20, 0, 90);
    pm4_rt_t *ms = zrt(f, 0x8d05f0000ull, 2048, 0, 0, 0, 380, 80); ms->flags |= PM4RT_MSAA;
    ASSERT(z_pick(f) == 0);
    printf("C pick: TAA-read depth first; geometry pass over a 20-draw copy pass; otherwise the score as before\n");

    /* D. gvcache: depth failures do not drop the velocity entry */
    const char *both = "gvcache 2\ntitle CUSA08519\nver 01.32\nfails 0\n"
                       "mv 08c2610000 fmt 5 num 7 w 1920 h 1080 pitch 1920 alloch 1088 tile 14 score 1080 src CB\n"
                       "z 08a2710000 fmt 3 num 7 w 1920 h 1080 pitch 2048 alloch 1152 tile 0 zrev 1\n";
    tg_reset_fs(); fs_put(F08519, both);
    session("CUSA08519", "01.32");
    tick(1);
    ASSERT(V.seeded && Z.seeded);
    for (int k = 0; k < 2; k++) {
        tick(1);                                     /* a game scan after the seed: the failure counts */
        gv_zfg_invalid(Z.gen); tick(1);
        ASSERT(!Z.ok && GC.fails == 0);
        sim_now += 61000000u; tick(1);
        if (k == 0) ASSERT(Z.ok && Z.seeded && GC.zfails == 1);
    }
    ASSERT(fs_unlinks == 0 && fs_get(F08519) && strstr(fs_get(F08519), "mv 08c2610000 ") && !strstr(fs_get(F08519), "\nz "));
    ASSERT(V.ok && V.seeded && !Z.ok && GC.v.ok && !GC.z.ok && !seen("gvcache dropped"));
    ASSERT(seen("the depth entry is dropped, the velocity entry stays"));
    tg_reset_fs(); fs_put(F08519, both);
    session("CUSA08519", "01.32");
    tick(1);
    for (int i = 0; i < 30; i++) gv_zfg_good();
    tick(1);
    gv_zfg_invalid(Z.gen); tick(1);
    ASSERT(GC.fails == 0 && GC.zfails == 0 && seen("failure not counted"));
    printf("D gvcache: two depth failures drop the depth entry only (file and velocity stay); plausible depth not counted\n");

    /* E. CUSA08519 replay: 120 s of loading (scans see <= 15 draws: no game scan), the seeded depth implausible every
       time it is seeded. Before: 3 not counted, the 4th (46.82 s) and 5th (108.09 s) counted -> file dropped, the
       velocity entry with it, LOCK at 132 s after the scanner found both again. */
    tg_reset_fs(); fs_put(F08519, both);
    session("CUSA08519", "01.32");
    int episodes = 0;
    for (int i = 0; i < 120; i++) {                  /* 120 x 1 s */
        tick(0);
        if (Z.ok && Z.seeded) { gv_zfg_invalid(Z.gen); tick(0); episodes++; }
        sim_now += 1000000u;
    }
    ASSERT(episodes >= 10 && GC.fails == 0 && GC.zfails == 0 && fs_unlinks == 0 && !seen("gvcache dropped"));
    ASSERT(GC.v.ok && GC.z.ok && V.ok && V.seeded && strstr(fs_get(F08519), "\nz 08a2710000 "));
    sim_now += 11000000u; tick(1);                   /* gameplay: the depth seeded again within 10 s */
    ASSERT(Z.ok && Z.seeded && Z.zrev == 1);
    for (int i = 0; i < 30; i++) { gv_mvfg_good(); gv_zfg_good(); }
    tick(1);
    ASSERT(mv_confirmed_holding() == 1);             /* LOCK right away, with the cached targets */
    zp_tick(); for (int i = 0; i < 30; i++) gv_zfg_good(); zp_tick();
    ASSERT(ZP.ok && ZP.addr == 0x8a2710000ull && ZP.zrev == 1 && seen("GVZ depth target 08a2710000 proven"));
    printf("E CUSA08519 loading replay: %d menu failures of the seeded depth not counted, file + velocity kept, "
           "LOCK holds once gameplay starts\n", episodes);
    /* F. DEPTHFIX-b (review D2): a proven target implausible while LOCKED (level change) */
    for (int i = 0; i < 40; i++) { cv_zcheck(1, 8u); ASSERT(cv_zstale_step(1, 8u) == 0); }
    int ev = 0, evat = 0;
    for (int i = 1; i <= 120; i++) { ASSERT(cv_zcheck(0, 8u) == 0); int e = cv_zstale_step(0, 8u); if (e) { ev = e; evat = i; } }
    ASSERT(ev == 1 && evat == 90);                   /* stale after 90, once (not each frame) */
    for (int i = 1; i <= 29; i++) { cv_zcheck(1, 8u); ASSERT(cv_zstale_step(1, 8u) == 0); }
    cv_zcheck(0, 8u); ASSERT(cv_zstale_step(0, 8u) == 0);   /* a bad frame restarts the fresh run, still stale */
    for (int i = 1; i <= 30; i++) { cv_zcheck(1, 8u); int e = cv_zstale_step(1, 8u); ASSERT(i < 30 ? e == 0 : e == -1); }
    for (int i = 0; i < 89; i++) { cv_zcheck(0, 10u); ASSERT(cv_zstale_step(0, 10u) == 0); }   /* new gen: never stale */
    tg_reset_fs(); fs_put(F08519, both);
    session("CUSA08519", "01.32");
    tick(1);
    for (int i = 0; i < 30; i++) { gv_mvfg_good(); gv_zfg_good(); }
    tick(1);
    ASSERT(mv_confirmed_holding() == 1 && !z_stale_now());
    gv_zfg_stale(Z.gen, 1);
    ASSERT(z_stale_now() && Z.ok && mv_confirmed_holding() == 0);   /* unlock: depth rescan; the target is kept */
    ASSERT(seen("GVZ proven depth implausible for 90 frames"));
    gv_zfg_stale(Z.gen, 0);
    ASSERT(!z_stale_now() && mv_confirmed_holding() == 1);           /* plausible again: LOCKED again */
    gv_zfg_stale(Z.gen, 1);
    Z.gen += 2u;                                     /* the rescan cached another depth with z-tested draws */
    ASSERT(!z_stale_now() && mv_confirmed_holding() == 1);
    printf("F stale: proven target implausible 90 frames -> rescan allowed (target kept), 30 plausible end it; "
           "another generation clears it; MSAA geometry pass not picked\n");
    /* G. A.7: DRS 2-scan hysteresis, exact-match priority (no flap), CV_Z_PROVEN kept (Z.gen unchanged),
       and format/tile/MSAA mismatch drop */
    log_clear();
    Z.ok = 1; Z.id = 1; Z.addr = 0x8a2710000ull; Z.w = 1920u; Z.h = 1080u; Z.zrev = 1;
    Z.d.depth = 1; Z.d.fmt = 3u; Z.d.pitch = 1920u; Z.d.tile = 0u; Z.id_miss = 1u;
    Z.drs_w = 0u; Z.drs_h = 0u; Z.drs_n = 0u;
    uint32_t g0 = Z.gen, ds0 = Z.drs_seq;
    for (int i = 0; i < 35; i++) ASSERT(cv_zcheck(1, g0) == 0);
    ASSERT(cv_zgood_gen >= CV_Z_PROVEN);
    pm4_frame_t df;
    memset(&df, 0, sizeof(df));
    df.nrt = 1u;
    df.rt[0].base = Z.addr; df.rt[0].w = 1728u; df.rt[0].h = 972u;
    df.rt[0].d = Z.d;
    df.rt[0].zfunc[6] = 10u; /* GEQUAL z-tested draws */
    /* 1st scan at 1728x972 must NOT resize yet */
    gvz_check_identity(&df, 1);
    ASSERT(Z.ok == 1 && Z.w == 1920u && Z.h == 1080u && Z.drs_n == 1u && Z.id_miss == 0u && Z.gen == g0 && Z.drs_seq == ds0);
    ASSERT(!seen("DRS resized in place"));
    /* 2nd consecutive scan at 1728x972 resizes via Z.drs_seq, keeps Z.gen (CV_Z_PROVEN stays intact), clears Z.id */
    gvz_check_identity(&df, 1);
    ASSERT(Z.ok == 1 && Z.id == 0 && Z.w == 1728u && Z.h == 972u && Z.id_miss == 0u && Z.gen == g0 && Z.drs_seq == ds0 + 2u);
    ASSERT(cv_zcheck(0, Z.gen) == 0 && cv_zgood_gen >= CV_Z_PROVEN);
    ASSERT(seen("DRS resized in place") && !seen("lost identity"));
    /* Same-frame dual-size bind (1728x972 + 1280x720) must keep 1728x972 without resizing or flapping */
    log_clear();
    df.nrt = 2u;
    df.rt[1] = df.rt[0]; df.rt[1].w = 1280u; df.rt[1].h = 720u;
    gvz_check_identity(&df, 1);
    gvz_check_identity(&df, 1);
    ASSERT(Z.ok == 1 && Z.w == 1728u && Z.h == 972u && Z.drs_n == 0u && Z.gen == g0 && Z.drs_seq == ds0 + 2u);
    ASSERT(!seen("DRS resized in place") && !seen("lost identity"));
    /* Format mismatch at exact address drops identity */
    log_clear();
    df.nrt = 1u;
    df.rt[0].d.fmt = 1u;
    gvz_check_identity(&df, 1);
    ASSERT(Z.ok == 0 && Z.id == 0 && seen("lost identity"));
    /* MSAA mismatch at same address drops identity */
    log_clear();
    Z.ok = 1; Z.id = 1; Z.d.fmt = 3u; Z.w = 1728u; Z.h = 972u;
    df.rt[0].d.fmt = 3u; df.rt[0].flags = PM4RT_MSAA;
    gvz_check_identity(&df, 1);
    ASSERT(Z.ok == 0 && Z.id == 0 && seen("lost identity"));
    printf("G DRS resize: 2-scan hysteresis, exact-match dual-size safe, Z.gen/CV_Z_PROVEN kept, fmt/MSAA drop identity\n");
    printf("test_depthflap: all checks passed\n");
    return 0;
}
"""

# part H: after the helpers of test_searchmode's driver (memory, files, log, emit_*, reset_runtime)
H_MAIN = r"""
#define H_PITCH 2048u
#define H_ALLOC 1152u
static uint32_t h_dcb[8192], h_ndw;
static uint32_t h_count(const char *s)
{
    uint32_t n = 0;
    for (const char *p = g_log; (p = strstr(p, s)) != NULL; p++) n++;
    return n;
}
/* one game frame: depth w x h (0 = none) in a 2048x1152 allocation + 16_16 FLOAT velocity, 140 GREATER draws, then a
   colour pass that samples both; tpitch / ttile: the T# the depth is sampled through (0 = not sampled) */
static void h_build(uint32_t w, uint32_t h, uint32_t tpitch, uint32_t ttile)
{
    uint32_t n = 0;
    for (uint32_t s = 0x00Cu; s <= 0x014u; s += 8u) {   /* user data of the frame before: no T# */
        emit_tsharp_sample(h_dcb, &n, s, 0u, 1u, 1u);
        memset(h_dcb + n - 8u, 0, 8u * sizeof(uint32_t));
    }
    if (w) {
        emit_ctx(h_dcb, &n, CTX_DB_Z_INFO, 3u);
        emit_ctx(h_dcb, &n, CTX_DB_Z_READ_BASE, (uint32_t)(SIM_Z_ADDR >> 8));
        emit_ctx(h_dcb, &n, CTX_DB_Z_WRITE_BASE, (uint32_t)(SIM_Z_ADDR >> 8));
        emit_ctx(h_dcb, &n, CTX_DB_DEPTH_SIZE, (H_PITCH / 8u - 1u) | ((H_ALLOC / 8u - 1u) << 11));
        emit_ctx(h_dcb, &n, CTX_DB_DEPTH_SIZE + 1u, H_PITCH * H_ALLOC / 64u - 1u);
        emit_ctx(h_dcb, &n, CTX_PA_SC_SCREEN_SCISSOR_BR, w | (h << 16));
        emit_ctx(h_dcb, &n, CTX_DB_DEPTH_CONTROL, (1u << 1) | (1u << 2) | (4u << 4));
        emit_draws(h_dcb, &n, 70);
        emit_cb0(h_dcb, &n, SIM_VEL_ADDR, 1920u, 1080u, 5u, 7u);
        emit_draws(h_dcb, &n, 70);
        emit_ctx(h_dcb, &n, CTX_DB_DEPTH_CONTROL, 0u);
    }
    emit_ctx(h_dcb, &n, CTX_PA_SC_SCREEN_SCISSOR_BR, 1920u | (1080u << 16));
    emit_cb0(h_dcb, &n, SIM_COL_ADDR, 1920u, 1080u, 10u, 4u);
    if (w) emit_tsharp_sample(h_dcb, &n, 0x00Cu, SIM_VEL_ADDR, 1920u, 1080u);
    if (tpitch) {
        emit_tsharp_sample(h_dcb, &n, 0x014u, SIM_Z_ADDR, w, h);
        uint32_t *t = h_dcb + n - 8u;
        t[1] = (t[1] & 0x3Fu) | (4u << 20) | (7u << 26);
        t[3] = (9u << 28) | (ttile << 20);
        t[4] = (tpitch - 1u) << 13;
    }
    emit_draws(h_dcb, &n, w ? 10 : 200);
    ASSERT(n < 8192u);
    h_ndw = n;
}
static void h_submit(void)
{
    void *od[GV_MAXE]; uint32_t os[GV_MAXE]; void *oc[GV_MAXE]; uint32_t ocs[GV_MAXE];
    void *dcbs[1] = { h_dcb };
    uint32_t szs[1] = { h_ndw * 4u };
    gv_rewrite(1u, dcbs, szs, NULL, NULL, od, os, oc, ocs, 1);
    gv_frame_end();
}
/* one complete scan of the frame, judged by the IO thread */
static void h_scan(uint32_t w, uint32_t h, uint32_t tpitch, uint32_t ttile)
{
    uint32_t scans = P.scans;
    h_build(w, h, tpitch, ttile);
    g_now += 2500000u;
    g_scan_state = 1;
    h_submit();
    ASSERT(g_scan_state == 2 && g_scan_rs.result <= 1 && !g_scan.abort && g_scan.draws >= GVW_GAME_DRAWS);
    g_now += 10000u;
    gv_io_tick();
    ASSERT(P.scans == scans + 1u);
}
static int h_zread(uint32_t *w, uint32_t *h, uint32_t *gen)   /* what the canvas gets */
{
    uint32_t t[8], b; uint64_t a; int rev;
    if (!gv_zfg_target(t, &a, &b, &rev, gen)) return 0;
    ASSERT(a == SIM_Z_ADDR);
    *w = (t[2] & 0x3FFFu) + 1u; *h = ((t[2] >> 14) & 0x3FFFu) + 1u;
    return 1;
}
/* 1920x1080 depth found by a scan and proven by the canvas (30 plausible frames; it is then in gvcache too) */
static void h_start(void)
{
    uint32_t w, h, gen;
    reset_runtime("CUSA13323", "02.19", NULL, "CUSA13323\n", NULL);
    ASSERT(g_zfg == 1 && g_mvfg == 1 && g_mvsearch == 1);
    h_scan(1920u, 1080u, H_PITCH, 0u);
    ASSERT(Z.ok == 1 && Z.addr == SIM_Z_ADDR && Z.w == 1920u && Z.h == 1080u && Z.d.pitch == H_PITCH && Z.d.tile == 0u);
    g_now += 10000u; gv_io_tick();
    ASSERT(h_zread(&w, &h, &gen) && w == 1920u && h == 1080u);
    for (int i = 0; i < 30; i++) gv_zfg_good();
    g_now += 10000u; gv_io_tick(); g_now += 10000u; gv_io_tick();
    ASSERT(Z.id == 1 && ZP.ok && GC.z.ok && !gv_search_locked());
}

static void h_locked(void)
{
    uint32_t w, h, gen, bad = 0;
    h_start();
    ASSERT(V.ok == 1 && V.addr == SIM_VEL_ADDR);
    for (int i = 0; i < 30; i++) { gv_mvfg_good(); gv_zfg_good(); }
    g_now += 10000u; gv_io_tick();
    ASSERT(gv_search_locked() == 1 && g_scan_state == 0);
    uint32_t zgen = Z.gen, seq = Z.drs_seq, scans = P.scans, walked = R.walked;
    log_clear();
    for (int f = 0; f < 600; f++) {
        if (f == 0) h_build(1920u, 1080u, H_PITCH, 0u);
        if (f == 300) h_build(0u, 0u, 0u, 0u);       /* a menu / map: 200 draws, no scene depth */
        h_submit();
        if (h_zread(&w, &h, &gen) && f < 300) gv_zfg_good();
        g_now += 33333u;
        gv_io_tick();
        if (g_scan_state != 0 && !bad++)
            printf("locked: a scan was started %u ms after LOCKED (frame %d)\n", (unsigned)((f + 1) * 33333u / 1000u), f);
    }
    ASSERT(bad == 0);
    ASSERT(gv_search_locked() == 1 && P.scans == scans && R.walked == walked);
    ASSERT(Z.ok == 1 && Z.id == 1 && ZP.ok && Z.gen == zgen && Z.drs_seq == seq && Z.w == 1920u && Z.h == 1080u);
    ASSERT(!log_seen("lost identity") && !log_seen("LOCKED -> SEARCH"));
    printf("H locked: 600 frames / 20 s LOCKED (10 s of it a menu without the depth): no scan started, target and proven kept\n");
}

static void h_tsharp(void)
{
    static const uint32_t pt[3][2] = { { 6152u, 0u }, { H_PITCH, 14u }, { 6152u, 14u } };
    for (int k = 0; k < 3; k++) {
        uint32_t w, h, gen, tile = 0, pitch = 0;
        h_start();
        uint32_t zgen = Z.gen, seq = Z.drs_seq;
        log_clear();
        h_scan(1920u, 1080u, pt[k][0], pt[k][1]);
        const pm4_rt_t *r = NULL;
        for (uint32_t i = 0; i < g_scan.nrt; i++) if (g_scan.rt[i].base == SIM_Z_ADDR) r = &g_scan.rt[i];
        ASSERT(r && r->w == 1920u && r->h == 1080u && r->d.pitch == H_PITCH && !(r->flags & PM4RT_MSAA));
        ASSERT(pm4_rt_game_tsharp(r, &tile, &pitch) == 1 && pitch == pt[k][0] && tile == pt[k][1]);
        ASSERT(!log_seen("lost identity"));
        ASSERT(Z.ok == 1 && Z.id == 1 && Z.gen == zgen && Z.drs_seq == seq && Z.d.pitch == H_PITCH && Z.d.tile == 0u);
        ASSERT(h_zread(&w, &h, &gen) && w == 1920u && h == 1080u && gen == zgen);
    }
    printf("H tsharp: T# pitch 6152 / tile 14 over the same 1920x1080 depth in one complete scan: target kept, same generation\n");
}

static void h_drs(void)
{
    static const uint32_t sz[5][2] = { { 1728u, 972u }, { 1600u, 900u }, { 1792u, 1008u }, { 1664u, 936u }, { 1536u, 864u } };
    uint32_t w, h, gen;
    h_start();
    uint32_t zgen = Z.gen, lost = Z.lost;
    log_clear();
    for (int k = 0; k < 2; k++) {                    /* two sizes in two scans: nothing is decided yet */
        h_scan(sz[k][0], sz[k][1], H_PITCH, 0u);
        ASSERT(Z.ok == 1 && Z.gen == zgen && Z.w == 1920u && Z.h == 1080u && !log_seen("lost identity"));
    }
    h_scan(sz[2][0], sz[2][1], H_PITCH, 0u);         /* the third: dropped, not taken again by the same scan */
    ASSERT(Z.ok == 0 && Z.id == 0 && !ZP.ok && Z.lost == lost + 1u && !h_zread(&w, &h, &gen));
    for (int k = 3; k < 7; k++) {                    /* it goes on: the canvas stays without the depth */
        h_scan(sz[k % 5][0], sz[k % 5][1], H_PITCH, 0u);
        for (int i = 0; i < 100; i++) { g_now += 10000u; gv_io_tick(); ASSERT(!Z.ok && !h_zread(&w, &h, &gen)); }
    }
    ASSERT(Z.lost == lost + 1u && h_count("lost identity") == 1u);
    ASSERT(h_count("lost identity (another size in each of 3 game scans)") == 1u);
    h_scan(1472u, 828u, H_PITCH, 0u);                /* the size settles: taken in the second scan that shows it */
    ASSERT(!Z.ok);
    h_scan(1472u, 828u, H_PITCH, 0u);
    ASSERT(Z.ok == 1 && Z.drs_n == 0u && h_zread(&w, &h, &gen) && w == 1472u && h == 828u);
    /* two scans with one new size: resized in place, same generation (the rule before this case) */
    h_start();
    zgen = Z.gen;
    uint32_t seq = Z.drs_seq;
    log_clear();
    h_scan(1728u, 972u, H_PITCH, 0u);
    ASSERT(Z.ok == 1 && Z.w == 1920u && Z.gen == zgen && Z.drs_seq == seq);
    h_scan(1728u, 972u, H_PITCH, 0u);
    ASSERT(Z.ok == 1 && Z.w == 1728u && Z.h == 972u && Z.gen == zgen && Z.drs_seq == seq + 2u);
    ASSERT(h_count("DRS resized in place") == 1u && !log_seen("lost identity"));
    printf("H drs: another size in each of 3 scans -> dropped once, not taken again until two scans agree; one new size "
           "in two scans -> resized in place\n");
}

int main(int argc, char **argv)
{
    if (argc > 1) snprintf(g_bb_dir, sizeof(g_bb_dir), "%s", argv[1]);
    ASSERT(argc > 2);
    g_host_lo1 = (uintptr_t)h_dcb; g_host_hi1 = g_host_lo1 + sizeof(h_dcb);
    if (!strcmp(argv[2], "locked")) h_locked();
    else if (!strcmp(argv[2], "tsharp")) h_tsharp();
    else if (!strcmp(argv[2], "drs")) h_drs();
    else ASSERT(0 && "unknown case");
    return 0;
}
"""


def part_h() -> None:
    cut = "static void run_t5_r1("
    assert sm.DRIVER_C.count(cut) == 1, "test_searchmode driver layout changed"
    out = OUT / "locked"
    (out / "inc").mkdir(parents=True, exist_ok=True)
    (out / "inc" / "Common.h").write_text(sm.COMMON_H, encoding="utf-8")
    src, bc = out / "driver.c", out / "driver.bc"
    src.write_text(sm.DRIVER_C[:sm.DRIVER_C.index(cut)] + H_MAIN, encoding="utf-8")
    # not sm.build_driver / invoke_driver: their 40 s limits fail on a busy machine
    subprocess.run([str(tg.LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O1", "-fno-builtin", "-w",
                    "-DGV_FIT=1", "-I", str(out / "inc"), "-I", str(tg.SRC), "-I", str(tg.ROOT / "overlay"),
                    "-emit-llvm", "-c", str(src), "-o", str(bc)], check=True)
    failed = []
    for case in ("locked", "tsharp", "drs"):
        bb = out / f"bb_{case}"
        shutil.rmtree(bb, ignore_errors=True)   # gvcache / gvw files of the run before
        bb.mkdir(parents=True)
        r = subprocess.run([str(tg.LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc), str(bb), case],
                           capture_output=True, text=True)
        print(f"-- H {case}: exit {r.returncode}\n{r.stdout[-3000:].rstrip()}")
        if r.returncode:
            print(r.stderr[-2000:])
            failed.append(case)
    assert not failed, f"depthflap part H failed: {', '.join(failed)}"


def main() -> None:
    decls = tg.between("#define PD_SLOTS", "// descriptors (same encodings")
    pstruct = tg.between("#define PD_DIR", "static const char *pdz_name")
    wide = tg.between("// ---- gv_wide: IO thread", "// ---- gv_wide end")
    block = tg.between("// ---- gvcache: IO thread", "// ---- gvcache end")
    s = tg.GV.find("// ---- depthfix: depth target choice")
    assert s >= 0, "depthfix helpers not in gv.c (z_pick / z_rev_of / zp_tick): the fix is not applied"
    dfix = tg.GV[s:tg.GV.index("// ---- depthfix end", s)]
    funcs = (tg.fn("mk_t_target") + tg.fn("mv_score") + tg.fn("mv_collect") + wide + tg.fn("mvfg_pick") +
             tg.fn("mvw_target") + tg.fn("gv_mvfg_target") + tg.fn("gv_zfg_target") + tg.fn("gv_mvfg_invalid") +
             tg.fn("gv_zfg_invalid") + tg.fn("gv_zfg_stale") + tg.one_line("gv_mvfg_good") + tg.one_line("gv_zfg_good") +
             tg.one_line("gv_mvfg_seeded"))
    harness = tg.HARNESS + "\nstatic void tg_reset_fs(void) { fs_reset(); }\n"
    body = (harness + decls + pstruct + funcs + block + dfix + tg.fn("mv_confirmed_holding") + cl_defines() +
            cl_fn("cv_zcheck") + cl_fn("cv_zstale_step") + MAIN)
    OUT.mkdir(parents=True, exist_ok=True)
    src, bc = OUT / "depthflap.c", OUT / "depthflap.bc"
    src.write_text(body, encoding="utf-8")
    subprocess.run([str(tg.LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-fno-builtin", "-w",
                    "-I", str(tg.SRC), "-emit-llvm", "-c", str(src), "-o", str(bc)], check=True)
    r = subprocess.run([str(tg.LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True, text=True)
    print(r.stdout[-6000:] if r.returncode else "\n".join(x for x in r.stdout.splitlines() if not x.startswith("  lg:")))
    if r.stderr:
        print(r.stderr[-3000:])
    assert r.returncode == 0, f"depthflap: exit {r.returncode}"
    part_h()
    print("test_depthflap: parts A-H passed")


if __name__ == "__main__":
    main()
