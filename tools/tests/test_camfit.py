#!/usr/bin/env python3
"""camfit: gvcam's camera matrix judged by a fit of its predicted flow against the canvas own flow (camfit.h).

 A. Units: cell positions (gmv.py grid), the packed B offset (gmv_resolve block 2 word 3) and the B point, camfit_own on
    a gmv_stats frame (B offsets, the raw value at the B point), camfit_depth_at, camfit_skip reasons, the lag pick
    (camfit_pick_lag / camfit_lag_verdict), the pair store (camfit_judge_pair), camfit_judge_own (no later pair, only bad
    pairs, the depth of a stand-in frame against the grid), cam_trust_apply == cam_trust_step, camfit_raw_line.
 B. Synthetic scenes, written as 'CAMFIT raw' records (the field log format: hdr, own0-7, b0-7, z0-3, L<lag>p/c) and judged
    by one C harness that parses them. The own flow uses the shader's B point (cell + 4 fB, fB not own / 2):
      lag0 / lag1 / lag2  the matrices of the own flow's frame are 0 / 1 / 2 frames older, the yaw rate varies
                          -> that lag picked (never another), proven; lag1 trusted after 30 proven frames
      constant            a constant turn: every lag sees the same motion -> no lag picked, proven by agreement
      slowpan             a slow steady pan, flow spread under CAMFIT_MOVE -> no lag picked, undecided on every lag
      hero                lag 1, 15 % of the cells a moving hero        -> lag 1 picked, proven
      wrong               own flow of a yaw turn, matrices of a pitch turn -> refused
      late4 / late4_rand  matrices 4 frames late (out of the lags searched), smooth / random yaw -> never proven
      still / still_hero  a camera that does not move (30 % of the cells moving) -> undecided
      broken              torn, NaN and non-consecutive pairs, records without pairs -> skipped, never judged
 C. Replay: the C harness formats a scene's records with camfit_raw_line, Python parses them back and the harness judges
    the parsed copy: the same verdict. A field log replays the same way: python3 test_camfit.py --replay LOG
 D. Canvas (canvas_live.h, the test_canvas_runtime harness): the camfit depth stand-in. With no vector target and gv
    wanting it, a shadow frame carries the depth T# in the velocity slot; its stats go to gv_camfit_z_stats, never to the
    vector path (no vtgt, no mvmode / shadow published, no fit frame, no wide decode pending). Not wanted: no stand-in.
"""
import importlib.util
import json
import math
import pathlib
import subprocess
import sys

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("test_cam_cb", HERE / "test_cam_cb.py")
T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(T)
T.own_out("camfit")

W, H = 1920, 1080
HDR_N = 14   # has_z, cand, bank, zmode, zrev, layout, gw, gh, why lag 0..2 (-1: no pair), dprev lag 0..2

HEAD = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "camcb.c"
#include "gvwide.c"
#include "gvfit.c"
#include "camfit.c"
#define ASSERT(c) do { if (!(c)) { printf("ASSERT FAILED %d: %s\n", __LINE__, #c); exit(1); } } while (0)
"""

UNITS = HEAD + r"""
static float qnan(void) { uint32_t u = 0x7FC00000u; float x; memcpy(&x, &u, 4); return x; }
static void mk_vp(cam_vp_t *v, double fx, double fy, int zmode)
{
    memset(v, 0, sizeof(*v));
    v->fx = fx; v->fy = fy; v->zmode = (uint8_t)zmode;
    for (int i = 0; i < 16; i++) v->m_raw[i] = (i % 5) ? 0.0 : 1.0;
}
static void boff_rt(float x, float y, float ex, float ey)
{
    const float in[2] = { x, y };
    float o[2];
    camfit_unpack_boff(camfit_pack_boff(in), o);
    ASSERT(o[0] == ex && o[1] == ey);
}
int main(void)
{
    float x, y;
    camfit_cell_px(0, &x, &y); ASSERT(x == 30.0f && y == 22.0f);            /* 4 * 7 + 2, 4 * 5 + 2 */
    camfit_cell_px(63, &x, &y); ASSERT(x == 1682.0f && y == 946.0f);        /* 4 * (7 + 413) + 2, 4 * (5 + 231) + 2 */
    camfit_cell_px(9, &x, &y); ASSERT(x == 266.0f && y == 154.0f);
    const float o[2] = { 10.0f, -4.0f };
    camfit_bpoint(9, o, &x, &y); ASSERT(x == 276.0f && y == 150.0f);        /* cell + 4 fB */

    /* the shader's q16: 1/16 px, toward zero, clamped to +-32000 / 16 */
    boff_rt(10.0f, -4.0f, 10.0f, -4.0f);
    boff_rt(1.03f, -1.03f, 1.0f, -1.0f);
    boff_rt(-0.0624f, 0.0624f, 0.0f, 0.0f);
    boff_rt(-7.5625f, 3.3125f, -7.5625f, 3.3125f);
    boff_rt(3000.0f, -3000.0f, 2000.0f, -2000.0f);

    /* camfit_own: block 0 {ev, e0, mag, m}, block 1 {own x, own y, raw x, raw y}, block 2 {eown, es, f, packed boff} */
    static float st[GVF_STATS_FLOATS];
    const float bo[2] = { 1.5f, -0.75f };
    for (int j = 0; j < 64; j++) {
        st[4 * j + 1] = 0.5f; st[GVF_B1 + 4 * j] = 3.0f; st[GVF_B1 + 4 * j + 1] = -2.0f; st[GVF_B2 + 4 * j] = 0.1f;
        st[GVF_B1 + 4 * j + 2] = 0.25f + 0.001f * (float)j;
        st[GVF_B2 + 4 * j + 3] = camfit_pack_boff(bo);
    }
    st[1] = 0.01f;                  /* cell 0: does not change */
    st[GVF_B2 + 4] = 0.4f;          /* cell 1: own flow does not explain it */
    st[GVF_B1 + 8] = 200.0f;        /* cell 2: beyond 160 px */
    st[GVF_B1 + 13] = qnan();       /* cell 3: NaN */
    st[GVF_B1 + 4 * 6 + 2] = qnan();   /* cell 6: no depth (still usable own flow) */
    float own[64][2], boff[64][2], z[64]; uint64_t m = 0;
    ASSERT(camfit_own(st, own, boff, z, &m) == 60u);
    ASSERT((m & 15u) == 0u && (m >> 4 & 1u) && (m >> 6 & 1u));
    ASSERT(own[4][0] == 3.0f && own[4][1] == -2.0f && own[0][0] != own[0][0]);
    ASSERT(boff[5][0] == 1.5f && boff[5][1] == -0.75f && boff[0][0] == 1.5f);
    ASSERT(z[5] == st[GVF_B1 + 22] && z[6] != z[6]);
    ASSERT(camfit_own(st, own, boff, NULL, &m) == 60u);   /* a frame without a stand-in depth */

    /* depth grid 4 x 2 over the screen, {min, max} */
    float g[4 * 2 * 2];
    for (int i = 0; i < 8; i++) { g[2 * i] = 0.1f * (float)i; g[2 * i + 1] = 0.1f * (float)i + 0.05f; }
    ASSERT(camfit_depth_at(g, 2, 0, 4, 2, 1500.0f, 800.0f) == g[2 * 7]);
    ASSERT(camfit_depth_at(g, 2, 1, 4, 2, 1500.0f, 800.0f) == g[2 * 7 + 1]);
    ASSERT(camfit_depth_at(g, 2, 1, 4, 2, 10.0f, 10.0f) == g[1]);
    float d = camfit_depth_at(g, 2, 0, 4, 2, 1921.0f, 10.0f); ASSERT(d != d);

    /* skip reasons */
    cam_vp_t a, b;
    mk_vp(&a, 1.4, 2.5, CAM_Z_REV); mk_vp(&b, 1.4, 2.5, CAM_Z_REV);
    ASSERT(camfit_skip(&a, &b, CAM_HOM_OK, 10, 11) == CAMFIT_OK);
    ASSERT(camfit_skip(&a, &b, CAM_HOM_BAD, 10, 11) == CAMFIT_SKIP_HOM);
    ASSERT(camfit_skip(&a, &b, CAM_HOM_OK, 9, 11) == CAMFIT_SKIP_SERIAL);
    b.fx = 1.45;  ASSERT(camfit_skip(&a, &b, CAM_HOM_OK, 10, 11) == CAMFIT_SKIP_TORN);
    b.fx = 1.4; b.zmode = CAM_Z_STD; ASSERT(camfit_skip(&a, &b, CAM_HOM_OK, 10, 11) == CAMFIT_SKIP_TORN);
    b.zmode = CAM_Z_REV; b.m_raw[7] = (double)qnan(); ASSERT(camfit_skip(&a, &b, CAM_HOM_OK, 10, 11) == CAMFIT_SKIP_NAN);

    /* the lag pick: under 1/4 of every other lag with points */
    camfit_t L[3];
    for (int l = 0; l < 3; l++) { camfit_reset(&L[l]); L[l].npts = 200u; L[l].verdict = CAMFIT_PROVEN; }
    L[0].err = 0.4f; L[1].err = 3.0f; L[2].err = 5.0f; ASSERT(camfit_pick_lag(L) == 0);
    L[0].err = 3.0f; L[1].err = 5.0f; L[2].err = 0.4f; ASSERT(camfit_pick_lag(L) == 2);
    L[0].err = 2.0f; L[1].err = 0.4f; L[2].err = 1.0f; ASSERT(camfit_pick_lag(L) == -1);   /* 0.4 is not under 1/4 of 1.0 */
    L[0].err = 1.0f; L[1].err = 1.1f; L[2].err = 0.9f; ASSERT(camfit_pick_lag(L) == -1);   /* the same motion at every lag */
    {   /* the same matrices in the same frame while the camera turns: the points go over; at rest, in another frame, with another matrix or fewer points: not */
        static camfit_judge_t A, B, B0; cam_vp_t v0, v1; cam_hom_t hh; memset(&hh, 0, sizeof(hh)); memset(&v0, 0, sizeof(v0)); memset(&v1, 0, sizeof(v1));
        for (int i = 0; i < 16; i++) { v0.m_raw[i] = i % 5 == 0; v1.m_raw[i] = v0.m_raw[i]; }
        camfit_judge_reset(&A); camfit_judge_reset(&B); A.lag[1].npts = 88u; A.done_f = 41u; A.have_done = 1;
        camfit_judge_pair(&A, 40u, 39u, CAMFIT_OK, &hh, &v0, &v1); camfit_judge_pair(&B, 40u, 39u, CAMFIT_OK, &hh, &v0, &v1);
        ASSERT(!camfit_judge_share(&B, &A));                                  /* at rest */
        v1.m_raw[2] = .001; camfit_judge_pair(&A, 44u, 43u, CAMFIT_OK, &hh, &v0, &v1); camfit_judge_pair(&B, 44u, 43u, CAMFIT_OK, &hh, &v0, &v1);
        ASSERT(!camfit_judge_share(&B, &A));                                  /* the jitter of an antialiased frame is no turn */
        v1.m_raw[2] = .1; camfit_judge_pair(&A, 52u, 51u, CAMFIT_OK, &hh, &v0, &v1);
        camfit_judge_pair(&B, 56u, 55u, CAMFIT_OK, &hh, &v0, &v1); ASSERT(!camfit_judge_share(&B, &A));   /* not the same frame */
        v1.m_raw[2] = .11; camfit_judge_pair(&B, 52u, 51u, CAMFIT_OK, &hh, &v0, &v1); ASSERT(!camfit_judge_share(&B, &A));   /* not the same matrix */
        v1.m_raw[2] = .1; camfit_judge_reset(&B); camfit_judge_pair(&B, 52u, 50u, CAMFIT_OK, &hh, &v0, &v1); ASSERT(!camfit_judge_share(&B, &A));   /* two frames apart */
        camfit_judge_reset(&B); camfit_judge_pair(&B, 52u, 51u, CAMFIT_OK, &hh, &v0, &v1); B0 = B;
        B.lag[0].npts = 81u; ASSERT(!camfit_judge_share(&B, &A)); B = B0;     /* 7 points more are no reason */
        ASSERT(camfit_points(&B) == 0u && camfit_judge_share(&B, &A) && camfit_points(&B) == 88u && B.done_f == 41u && !camfit_judge_share(&B, &A) && !camfit_judge_share(&A, &B));
        v0.m_raw[1] = v0.m_raw[1] / 0.0; B = B0; memset(B.pr, 0, sizeof(B.pr)); camfit_judge_pair(&B, 52u, 51u, CAMFIT_OK, &hh, &v0, &v1); ASSERT(!camfit_judge_share(&B, &A));   /* NaN */
    }
    {   /* too few points for a verdict: one frame in four counts, so 45 checks are 180 such frames; with enough points, or a verdict, every one */
        static camfit_judge_t few; uint32_t n = 0, c = 0;
        few.lag[0].npts = 60u; few.lag[1].npts = 53u; few.lag[2].npts = CAMFIT_MIN_PTS - 1u;
        for (int i = 0; i < 179; i++) c += (uint32_t)camfit_counts(&few, CAMFIT_UNDECIDED, &n);
        ASSERT(c == 44u && camfit_counts(&few, CAMFIT_UNDECIDED, &n) == 1);
        ASSERT(camfit_counts(&few, CAMFIT_REFUSED, &n) && camfit_counts(&few, CAMFIT_PROVEN, &n));
        few.lag[2].npts = CAMFIT_MIN_PTS;
        few.lag[2].fresh = 1u; for (int i = 0; i < 10; i++) ASSERT(camfit_counts(&few, CAMFIT_UNDECIDED, &n) == 1);
        few.lag[2].verdict = CAMFIT_PROVEN; c = 0; for (int i = 0; i < 40; i++) c += (uint32_t)camfit_counts(&few, CAMFIT_UNDECIDED, &n);
        ASSERT(c == 10u);                                   /* on the line, but nothing to compare its lag with yet */
        few.lag[2].verdict = CAMFIT_UNDECIDED; few.lag[2].fresh = 0u; c = 0; for (int i = 0; i < 40; i++) c += (uint32_t)camfit_counts(&few, CAMFIT_UNDECIDED, &n);
        ASSERT(c == 10u);                                   /* the frame was not kept: nothing new */
    }
    ASSERT(!camfit_trust(4u, 5u, 0u) && !camfit_trust(30u, 2u, 0u) && !camfit_trust(12u, 4u, 1u) && camfit_trust(5u, 3u, 0u));   /* the search ends */
    L[0].err = 0.4f; L[1].err = 0.1f; L[1].npts = CAMFIT_CMP_PTS - 1u; L[2].err = 5.0f; ASSERT(camfit_pick_lag(L) == 0);   /* lag 1 too few */
    L[2].npts = CAMFIT_CMP_PTS; ASSERT(camfit_pick_lag(L) == 0);   /* half the points are enough to compare with */
    L[2].npts = CAMFIT_CMP_PTS - 1u; ASSERT(camfit_pick_lag(L) == -1);   /* no other lag to compare with */
    for (int l = 0; l < 3; l++) L[l].npts = 200u;
    ASSERT(camfit_lag_verdict(L, -1) == CAMFIT_PROVEN);   /* all agree */
    L[2].verdict = CAMFIT_REFUSED;
    ASSERT(camfit_lag_verdict(L, -1) == CAMFIT_UNDECIDED && camfit_lag_verdict(L, 2) == CAMFIT_REFUSED);
    ASSERT(camfit_lag_verdict(L, 0) == CAMFIT_PROVEN);
    /* none picked, a lag short of points: the other two decide a proof, never a refusal */
    L[2].verdict = CAMFIT_PROVEN; L[1].npts = CAMFIT_MIN_PTS - 1u; L[1].verdict = CAMFIT_UNDECIDED;
    ASSERT(camfit_lag_verdict(L, -1) == CAMFIT_PROVEN);
    /* one undecided: the best lag's proof counts when the open one is twice as far off (session 342), not when it is near, not when the
       open one fits best */
    L[2].verdict = CAMFIT_UNDECIDED; L[0].err = 3.7f; L[2].err = 14.3f; ASSERT(camfit_lag_verdict(L, -1) == CAMFIT_PROVEN);
    L[2].err = 7.0f; ASSERT(camfit_lag_verdict(L, -1) == CAMFIT_UNDECIDED);
    L[2].err = 1.0f; ASSERT(camfit_lag_verdict(L, -1) == CAMFIT_UNDECIDED);
    L[0].err = 0.4f; L[2].err = 5.0f;
    L[2].verdict = CAMFIT_REFUSED; ASSERT(camfit_lag_verdict(L, -1) == CAMFIT_UNDECIDED);     /* one refused */
    L[0].verdict = CAMFIT_REFUSED; ASSERT(camfit_lag_verdict(L, -1) == CAMFIT_UNDECIDED);     /* 2 of 3: no refusal */
    L[1].npts = 200u; L[1].verdict = CAMFIT_REFUSED; ASSERT(camfit_lag_verdict(L, -1) == CAMFIT_REFUSED);   /* all 3 */
    L[1].verdict = CAMFIT_PROVEN; ASSERT(camfit_lag_verdict(L, -1) == CAMFIT_UNDECIDED);
    for (int l = 0; l < 3; l++) L[l].verdict = CAMFIT_PROVEN;
    L[0].npts = CAMFIT_MIN_PTS - 50u; L[2].npts = CAMFIT_MIN_PTS - 50u; ASSERT(camfit_lag_verdict(L, -1) == CAMFIT_UNDECIDED);   /* one lag alone */

    /* a frame that adds nothing gives no verdict again: a still camera had one proof counted ten times (1/30 -> 11/30, session 337) */
    {
        static camfit_t s; float pr[CAMFIT_CELLS][2], ow[CAMFIT_CELLS][2];
        camfit_reset(&s);
        int v = 0;
        for (int f = 0; f < 6; f++) {
            for (uint32_t j = 0; j < CAMFIT_CELLS; j++) { pr[j][0] = (float)(j % 8u) * 3.f + (float)f; pr[j][1] = (float)(j / 8u) * 2.f - (float)f; ow[j][0] = pr[j][0]; ow[j][1] = pr[j][1]; }
            v = camfit_add(&s, pr, ow, ~0ull);
        }
        ASSERT(v == CAMFIT_PROVEN && s.npts >= CAMFIT_MIN_PTS);
        ASSERT(camfit_add(&s, pr, ow, 0ull) == CAMFIT_UNDECIDED && camfit_add(&s, pr, ow, 0x7full) == CAMFIT_UNDECIDED);
        ASSERT(camfit_add(&s, pr, ow, 0xffull) == CAMFIT_PROVEN);
    }

    /* the pair store: the first copy of a frame wins, the oldest is replaced */
    static camfit_judge_t jd;
    camfit_judge_reset(&jd);
    ASSERT(jd.picked == -1 && camfit_judge_newest(&jd) == 0u);
    camfit_judge_pair(&jd, 5u, 4u, CAMFIT_OK, NULL, NULL, NULL);
    camfit_judge_pair(&jd, 5u, 4u, CAMFIT_SKIP_TORN, NULL, NULL, NULL);
    ASSERT(camfit_judge_pair_of(&jd, 5u)->why == CAMFIT_OK && camfit_judge_pair_of(&jd, 5u)->dprev == 1u);
    for (uint32_t f = 1; f <= 6; f++) if (f != 5u) camfit_judge_pair(&jd, f, f - 2u, CAMFIT_SKIP_SERIAL, NULL, NULL, NULL);
    ASSERT(camfit_judge_newest(&jd) == 6u && camfit_judge_pair_of(&jd, 1u)->dprev == 2u);
    camfit_judge_pair(&jd, 7u, 6u, CAMFIT_OK, NULL, NULL, NULL);
    ASSERT(!camfit_judge_pair_of(&jd, 1u) && camfit_judge_pair_of(&jd, 2u) && camfit_judge_newest(&jd) == 7u);

    /* camfit_judge_own */
    static camfit_ownf_t of;
    memset(&of, 0, sizeof(of));
    for (int j = 0; j < 64; j++) { of.own[j][0] = 1.0f; of.own[j][1] = 0.0f; of.z[j] = 0.3f; }
    of.mask = 0x3FFull;
    float zuse[64]; int why; uint32_t lm;
    camfit_judge_reset(&jd);
    camfit_judge_pair(&jd, 8u, 7u, CAMFIT_SKIP_TORN, NULL, NULL, NULL);
    camfit_judge_pair(&jd, 9u, 7u, CAMFIT_SKIP_SERIAL, NULL, NULL, NULL);
    camfit_judge_pair(&jd, 10u, 9u, CAMFIT_SKIP_HOM, NULL, NULL, NULL);
    of.frame = 11u; ASSERT(camfit_judge_own(&jd, &of, g, 0, 4, 2, zuse, &why, &lm) == -2);   /* no pair of 11 or later */
    ASSERT(jd.judged == 0u && jd.skips[CAMFIT_SKIP_OWN] == 0u);
    of.frame = 10u; ASSERT(camfit_judge_own(&jd, &of, g, 0, 4, 2, zuse, &why, &lm) == -3);
    ASSERT(why == CAMFIT_SKIP_SERIAL && lm == 0u && jd.skips[CAMFIT_SKIP_SERIAL] == 1u && jd.judged == 0u);   /* lag 1's reason */
    of.frame = 12u; camfit_judge_pair(&jd, 12u, 11u, CAMFIT_SKIP_NAN, NULL, NULL, NULL);
    ASSERT(camfit_judge_own(&jd, &of, g, 0, 4, 2, zuse, &why, &lm) == -3 && why == CAMFIT_SKIP_NAN);   /* lag 0's: no lag 1 pair */
    /* a usable pair (the homography is not needed for the ring to count the frame) */
    camfit_judge_reset(&jd);
    cam_hom_t hz; memset(&hz, 0, sizeof(hz));
    camfit_judge_pair(&jd, 20u, 19u, CAMFIT_OK, &hz, NULL, NULL);
    camfit_judge_pair(&jd, 18u, 17u, CAMFIT_OK, &hz, NULL, NULL);
    float gnan[16]; for (int i = 0; i < 16; i++) gnan[i] = qnan();
    of.frame = 20u; of.has_z = 1;
    ASSERT(camfit_judge_own(&jd, &of, gnan, 0, 4, 2, zuse, &why, &lm) == CAMFIT_UNDECIDED);
    ASSERT(lm == 5u && why == CAMFIT_OK && jd.judged == 1u);   /* lag 0 (20) and lag 2 (18); no 19 */
    ASSERT(zuse[3] == 0.3f && zuse[20] != zuse[20]);           /* the stand-in depth, not the grid */
    of.has_z = 0;
    ASSERT(camfit_judge_own(&jd, &of, g, 1, 4, 2, zuse, &why, &lm) == CAMFIT_UNDECIDED && lm == 5u);
    camfit_bpoint(0, of.boff[0], &x, &y);
    ASSERT(zuse[0] == camfit_depth_at(g, 2, 1, 4, 2, x, y) && zuse[0] == zuse[0]);   /* the grid at the B point */

    /* the split trust step is the old one */
    cam_trust_t t1, t2; memset(&t1, 0, sizeof(t1)); memset(&t2, 0, sizeof(t2));
    uint32_t r = 12345u;
    for (int i = 0; i < 4000; i++) {
        r = r * 1103515245u + 12345u;
        cam_eval_t ev; memset(&ev, 0, sizeof(ev));
        ev.informative = (r >> 8) % 7u != 0u;
        ev.sv_s0 = 0.7f + 0.6f * (float)((r >> 12) % 1000u) / 1000.0f;
        ev.match_frac = (float)((r >> 20) % 1000u) / 1000.0f;
        int s1 = cam_trust_step(&t1, &ev), s2 = cam_trust_apply(&t2, cam_trust_class(&ev));
        ASSERT(s1 == s2 && memcmp(&t1, &t2, sizeof(t1)) == 0);
    }

    char line[384];
    const float v[3] = { 1.0f / 3.0f, -1234567.0f, qnan() };
    ASSERT(camfit_raw_line(line, sizeof(line), 77u, "z0", v, 3));
    ASSERT(strcmp(line, "CAMFIT raw 77 z0 0.333333 -1.23457e+06 nan") == 0);
    ASSERT(!camfit_raw_line(line, sizeof(line), 77u, "z0", v, 17));
    printf("DRIVER OK\n");
    return 0;
}
"""

HARNESS = HEAD + r"""

#define HAVE_CORE 0x1FFFFFu   /* hdr, own0-7, b0-7, z0-3 */
typedef struct {
    uint32_t serial, have;
    float hdr[16], own[64][2], boff[64][2], z[64], L[3][2][16];
} fr_t;
static fr_t FR[2048];
static int NF;
static fr_t *frame_of(uint32_t serial)
{
    if (NF && FR[NF - 1].serial == serial) return &FR[NF - 1];
    if (NF >= 2048) return NULL;
    memset(&FR[NF], 0, sizeof(FR[NF]));
    FR[NF].serial = serial;
    return &FR[NF++];
}
static int load(const char *path)
{
    FILE *fp = fopen(path, "r");
    if (!fp) return 0;
    char ln[2048];
    NF = 0;
    while (fgets(ln, sizeof(ln), fp)) {
        char *p = strstr(ln, "CAMFIT raw ");
        if (!p) continue;
        p += 11;
        char *e;
        uint32_t serial = (uint32_t)strtoul(p, &e, 10);
        if (e == p) continue;
        while (*e == ' ') e++;
        char tag[16]; int k = 0;
        while (*e && *e != ' ' && *e != '\n' && k < 15) tag[k++] = *e++;
        tag[k] = 0;
        float v[16]; int n = 0;
        while (n < 16) {
            char *q;
            float f = strtof(e, &q);
            if (q == e) break;
            v[n++] = f; e = q;
        }
        fr_t *f = frame_of(serial);
        if (!f) break;
        if (!strcmp(tag, "hdr") && n == 14) { memcpy(f->hdr, v, sizeof(float) * 14u); f->have |= 1u; }
        else if (!strncmp(tag, "own", 3) && n == 16 && tag[3] >= '0' && tag[3] <= '7' && !tag[4]) {
            memcpy(&f->own[8 * (tag[3] - '0')][0], v, sizeof(v)); f->have |= 2u << (tag[3] - '0');
        } else if (tag[0] == 'b' && n == 16 && tag[1] >= '0' && tag[1] <= '7' && !tag[2]) {
            memcpy(&f->boff[8 * (tag[1] - '0')][0], v, sizeof(v)); f->have |= 0x200u << (tag[1] - '0');
        } else if (tag[0] == 'z' && n == 16 && tag[1] >= '0' && tag[1] <= '3' && !tag[2]) {
            memcpy(f->z + 16 * (tag[1] - '0'), v, sizeof(v)); f->have |= 0x20000u << (tag[1] - '0');
        } else if (tag[0] == 'L' && n == 16 && tag[1] >= '0' && tag[1] <= '2' && (tag[2] == 'p' || tag[2] == 'c') && !tag[3]) {
            const int l = tag[1] - '0', c = tag[2] == 'c';
            memcpy(f->L[l][c], v, sizeof(v)); f->have |= 0x200000u << (2 * l + c);
        }
    }
    fclose(fp);
    return NF;
}
static int vp_of(const float *m, cam_vp_t *vp)
{
    uint32_t w[16];
    memcpy(w, m, sizeof(w));
    return cam_extract_vp_at(w, 16, 0, CAM_LAYOUT_ROW, vp);   /* the pair stores m_raw: row-major M */
}
/* gvcam_fit_step without the gvcam plumbing: per record F, its pairs F - l (as logged) into the store, then the own flow
   of F with the depth it was judged with (z lines) */
static camfit_judge_t JD;
static void run(const char *name, const char *path)
{
    ASSERT(load(path) > 0);
    camfit_judge_t *jd = &JD;
    camfit_judge_reset(jd);
    cam_trust_t tr; memset(&tr, 0, sizeof(tr));
    int skips[CAMFIT_SKIP_N] = { 0 }, judged = 0, ever_proven = 0, ever_refused = 0, v = 0, first_proven = -1, ntrust = -1;
    int pk_first = -1, pk_final = -1, pk_n = 0, pk_last = -2, pk_changes = 0, pk_seen[3] = { 0, 0, 0 };
    uint32_t far_max = 0;
    for (int i = 0; i < NF; i++) {
        fr_t *fr = &FR[i];
        if ((fr->have & HAVE_CORE) != HAVE_CORE) { skips[CAMFIT_SKIP_NAN]++; continue; }
        const uint32_t F = fr->serial;
        for (uint32_t l = 0; l < 3u; l++) {
            const uint32_t bits = 3u << (21u + 2u * l);
            if ((fr->have & bits) != bits) continue;
            const uint32_t f_curr = F - l;
            uint32_t dprev = (uint32_t)fr->hdr[11u + l];
            if (!dprev) dprev = 1u;
            cam_vp_t pv, cv;
            /* gvcam extracts both copies first: a matrix that fails cam_check_matrix never gets past it */
            if (!vp_of(fr->L[l][0], &pv) || !vp_of(fr->L[l][1], &cv)) {
                camfit_judge_pair(jd, f_curr, f_curr - dprev, CAMFIT_SKIP_NAN, NULL, NULL, NULL);
                continue;
            }
            cam_hom_t hom;
            const int hst = cam_homography(&pv, &cv, &hom);
            camfit_judge_pair(jd, f_curr, f_curr - dprev, camfit_skip(&pv, &cv, hst, f_curr - dprev, f_curr), &hom, &pv, &cv);
        }
        static camfit_ownf_t o;
        memset(&o, 0, sizeof(o));
        o.frame = F; o.has_z = 1;
        memcpy(o.own, fr->own, sizeof(o.own)); memcpy(o.boff, fr->boff, sizeof(o.boff)); memcpy(o.z, fr->z, sizeof(o.z));
        for (int j = 0; j < 64; j++) if (fr->own[j][0] == fr->own[j][0] && fr->own[j][1] == fr->own[j][1]) o.mask |= 1ull << j;
        float zuse[64]; int why; uint32_t lm;
        const uint32_t judged0 = jd->judged;
        const int r = camfit_judge_own(jd, &o, NULL, 0, 0, 0, zuse, &why, &lm);
        if (r == -2) { skips[CAMFIT_SKIP_OWN]++; continue; }   /* no pair of F or later: never judged */
        if (r == -3) continue;                                   /* counted in jd->skips */
        ASSERT(jd->judged == judged0 + 1u);
        for (int j = 0; j < 64; j++) ASSERT(!(o.mask >> j & 1u) || zuse[j] == o.z[j] || (zuse[j] != zuse[j] && o.z[j] != o.z[j]));
        v = r;
        judged++;
        cam_trust_apply(&tr, v);
        if (v > 0 && first_proven < 0) first_proven = judged;
        if (tr.trusted && ntrust < 0) ntrust = judged;
        ever_proven |= v > 0; ever_refused |= v < 0;
        if (jd->picked >= 0) { pk_n++; pk_seen[jd->picked]++; if (pk_first < 0) pk_first = jd->picked; }
        if (jd->picked != pk_last) { pk_changes++; pk_last = jd->picked; }
        pk_final = jd->picked;
        const camfit_t *f = &jd->lag[jd->picked >= 0 ? jd->picked : 1];
        printf("F %s %u v=%d pick=%d lv=%d/%d/%d lm=%u err=%.2f/%.2f/%.2f pts=%u/%u/%u a=%.3f/%.3f r2=%.3f/%.3f mov=%d/%d "
               "rs=%.2f/%.2f mp=%.2f/%.2f off=%.2f/%.2f far=%u\n",
               name, F, v, jd->picked, jd->lag[0].verdict, jd->lag[1].verdict, jd->lag[2].verdict, lm,
               jd->lag[0].err, jd->lag[1].err, jd->lag[2].err,
               jd->lag[0].npts, jd->lag[1].npts, jd->lag[2].npts, f->a[0], f->a[1], f->r2[0], f->r2[1],
               f->mov[0], f->mov[1], f->rs[0], f->rs[1], f->mp[0], f->mp[1], f->off[0], f->off[1], f->nfar);
        if (f->nfar > far_max) far_max = f->nfar;
    }
    for (int k = 0; k < CAMFIT_SKIP_N; k++) skips[k] += (int)jd->skips[k];
    printf("R %s final=%d judged=%d proven=%d refused=%d first_proven=%d trusted_at=%d good=%u pk_first=%d pk_final=%d "
           "pk_n=%d pk_seen=%d,%d,%d pk_changes=%d err=%.2f,%.2f,%.2f skip=%d,%d,%d,%d,%d,%d far=%u\n",
           name, v, judged, ever_proven, ever_refused, first_proven, ntrust, tr.good, pk_first, pk_final, pk_n,
           pk_seen[0], pk_seen[1], pk_seen[2], pk_changes, jd->lag[0].err, jd->lag[1].err, jd->lag[2].err,
           skips[0], skips[1], skips[2], skips[3], skips[4], skips[5], far_max);
}
@ECHO@
int main(void)
{
@RUNS@
    printf("DRIVER OK\n");
    return 0;
}
"""

# a scene's records formatted by camfit_raw_line (as gv.c writes them)
ECHO = r"""
static void echo(const char *path, const char *outp)
{
    ASSERT(load(path) > 0);
    FILE *o = fopen(outp, "w");
    ASSERT(o);
    char b[384];
    for (int i = 0; i < NF; i++) {
        fr_t *f = &FR[i];
        ASSERT(camfit_raw_line(b, sizeof(b), f->serial, "hdr", f->hdr, 14)); fprintf(o, "x: %s\n", b);
        for (int k = 0; k < 8; k++) {
            char t[8]; snprintf(t, sizeof(t), "own%d", k);
            ASSERT(camfit_raw_line(b, sizeof(b), f->serial, t, &f->own[8 * k][0], 16)); fprintf(o, "x: %s\n", b);
        }
        for (int k = 0; k < 8; k++) {
            char t[8]; snprintf(t, sizeof(t), "b%d", k);
            ASSERT(camfit_raw_line(b, sizeof(b), f->serial, t, &f->boff[8 * k][0], 16)); fprintf(o, "x: %s\n", b);
        }
        for (int k = 0; k < 4; k++) {
            char t[8]; snprintf(t, sizeof(t), "z%d", k);
            ASSERT(camfit_raw_line(b, sizeof(b), f->serial, t, f->z + 16 * k, 16)); fprintf(o, "x: %s\n", b);
        }
        for (int l = 0; l < 3; l++) for (int c = 0; c < 2; c++) {
            if (!(f->have >> (21 + 2 * l + c) & 1u)) continue;
            char t[8]; snprintf(t, sizeof(t), "L%d%c", l, c ? 'c' : 'p');
            ASSERT(camfit_raw_line(b, sizeof(b), f->serial, t, f->L[l][c], 16)); fprintf(o, "x: %s\n", b);
            ASSERT(strlen(b) < 384u);
        }
    }
    fclose(o);
}
"""


# ---------------------------------------------------------------------------------------------------------------------
# scenes
def cell_px(j):
    return 4 * (7 + 59 * (j % 8)) + 2, 4 * (5 + 33 * (j // 8)) + 2


def zab(zmode, near=0.1, far=1000.0):
    if zmode == 0:
        return far / (far - near), -near * far / (far - near)
    if zmode == 1:
        return -near / (far - near), near * far / (far - near)
    return 0.0, near


def view_depth(px, py):
    """a floor that recedes to the top, a wall band, some relief (view-space distance)"""
    return 2.5 + 40.0 * (1.0 - py / H) ** 3 + 1.5 * math.sin(px / 170.0) + (6.0 if 700 < px < 1100 else 0.0)


def flow_from(Mi, M_prev, zmode, bx, by):
    """B (frame T, display px) -> its point A at frame T-1: (A - B, depth buffer value at B)"""
    za, zb = zab(zmode)
    w = view_depth(bx, by)
    zn = za + zb / w
    nx, ny = bx / W * 2 - 1, 1 - 2 * by / H
    C = M_prev @ (Mi @ np.array([nx * w, ny * w, zn * w, w]))
    ax, ay = (C[0] / C[3] * 0.5 + 0.5) * W, (0.5 - C[1] / C[3] * 0.5) * H
    return np.array([ax - bx, ay - by]), zn


def q16(v):
    return math.trunc(max(-32000.0, min(32000.0, v * 16.0))) / 16.0


def true_cell(M_prev, M_curr, zmode, j):
    """own flow of cell j at gmv_resolve's B point: cell + 4 fB with an asymmetric split (corrected_flow: fB is not
    -own / 2); the offset is quantised as the shader packs it. Returns own, boff, depth at B"""
    cx, cy = cell_px(j)
    Mi = np.linalg.inv(M_curr)
    own = np.zeros(2)
    for _ in range(6):
        boff = -0.6 * own + np.array([1.5, -0.75])
        own, _z = flow_from(Mi, M_prev, zmode, cx + boff[0], cy + boff[1])
    boff = -0.6 * own + np.array([1.5, -0.75])
    boff = np.array([q16(boff[0]), q16(boff[1])])
    own, z = flow_from(Mi, M_prev, zmode, cx + boff[0], cy + boff[1])
    return own, boff, z


def g6(x):
    return "nan" if x != x else f"{x:.6g}"


def rec_lines(F, hdr, own, boff, z, L):
    out = [f"CAMFIT raw {F} hdr " + " ".join(g6(float(v)) for v in hdr)]
    for k in range(8):
        out.append(f"CAMFIT raw {F} own{k} " + " ".join(g6(float(v)) for v in own[8 * k:8 * k + 8].reshape(-1)))
    for k in range(8):
        out.append(f"CAMFIT raw {F} b{k} " + " ".join(g6(float(v)) for v in boff[8 * k:8 * k + 8].reshape(-1)))
    for k in range(4):
        out.append(f"CAMFIT raw {F} z{k} " + " ".join(g6(float(v)) for v in z[16 * k:16 * k + 16]))
    for l, (vp0, vp1) in sorted(L.items()):
        for c, m in (("p", vp0), ("c", vp1)):
            out.append(f"CAMFIT raw {F} L{l}{c} " + " ".join(g6(float(v)) for v in m.astype(np.float32).reshape(-1)))
    return out


def scene(n, pose, lag=0, zmode=2, flow_pose=None, hero=0.0, noise=0.3, seed=1, pair_mangle=None, drop=None, reach=None):
    """record F = 1000 + t: own flow of the camera move t - lag - 1 -> t - lag (flow_pose, default pose); its pairs
    l = 0..2 (R.frames F - l) hold the matrices of pose t - l - 1, t - l. pair_mangle(f_curr, vp0, vp1) -> vp0, vp1,
    dprev; drop(t): a record without pairs; reach: own flow beyond it on an axis under-reports (0.4 of the motion)"""
    rng = np.random.default_rng(seed)
    fp = flow_pose or pose
    mat = lambda p, t: T.build_vp_matrix(p(t)[0], p(t)[1], 0.0, p(t)[2], 70.0, 16.0 / 9.0, zmode, 0.1, 1000.0)
    heroes = set(rng.choice(64, int(round(hero * 64)), replace=False).tolist()) if hero else set()
    lines = []
    for t in range(1, n + 1):
        F = 1000 + t
        Mp, Mc = mat(fp, t - lag - 1), mat(fp, t - lag)
        own = np.zeros((64, 2)); boff = np.zeros((64, 2)); z = np.zeros(64)
        for j in range(64):
            o, bo, zz = true_cell(Mp, Mc, zmode, j)
            own[j] = o + rng.normal(0.0, noise, 2)
            if reach:
                own[j] = np.where(np.abs(o) > reach, 0.4 * o, own[j])
            boff[j] = bo; z[j] = zz
            if j in heroes:
                own[j] += np.array([25.0, -8.0])
        L, why, dprev = {}, [-1, -1, -1], [0, 0, 0]
        if not (drop and drop(t)):
            for l in range(3):
                vp0, vp1, dp = mat(pose, t - l - 1), mat(pose, t - l), 1
                if pair_mangle:
                    vp0, vp1, dp = pair_mangle(F - l, vp0, vp1)
                L[l] = (vp0, vp1)
                why[l], dprev[l] = 0, dp
        hdr = [1, 0, 0, zmode, 1 if zmode else 0, 0, 240, 136] + why + dprev
        lines += rec_lines(F, hdr, own, boff, z, L)
    return lines


C0 = (0.0, 1.7, 0.0)


def scenes():
    vary = lambda t: (6.0 * math.sin(t / 2.0), 0.0, C0)        # the yaw rate changes every frame
    S = {}
    for L in (0, 1, 2):
        S[f"lag{L}"] = scene(40, vary, lag=L, seed=10 + L, zmode=(2, 0, 1)[L])
    S["constant"] = scene(40, lambda t: (1.2 * t, 0.0, C0), lag=1, seed=2)
    # a slow steady pan (0.3 deg / frame, ~8 px at the centre): the predicted flow spreads under CAMFIT_MOVE on both
    # axes, so no axis has a line to prove on and every lag stays undecided (the identity within CAMFIT_PX_TOL alone
    # does not prove the scale) -> undecided, never refused
    S["slowpan"] = scene(40, lambda t: (0.3 * t, 0.0, C0), lag=1, seed=12)
    S["hero"] = scene(40, lambda t: (-6.0 * math.sin(t / 2.3), 2.0, C0), lag=1, hero=0.15, seed=3, zmode=1)
    S["wrong"] = scene(30, lambda t: (0.0, 1.0 * t, C0), flow_pose=lambda t: (1.2 * t, 0.0, C0), lag=1, seed=4)
    S["late4"] = scene(30, vary, lag=4, seed=5)
    rnd = np.cumsum(np.random.default_rng(77).uniform(-2.5, 2.5, 64))
    S["late4_rand"] = scene(30, lambda t: (float(rnd[t + 8]), 0.0, C0), lag=4, seed=6)
    # pans up to 8 deg / frame (~190 px at the centre, ~280 at the edges): the own flow breaks past 160 px (under the
    # camfit_own limit, so kept) -> those cells are left out (far), the rest prove the matrix
    pan = lambda t: 8.0 * (t / 2.0 - 1.5 * math.cos(t / 3.0))   # yaw rate 4 +- 4 deg / frame
    S["fastpan"] = scene(40, lambda t: (pan(t), 0.0, C0), lag=1, seed=11, reach=160.0)
    # the same with an own flow that breaks past 80 px, as on the console
    S["fastpan80"] = scene(40, lambda t: (pan(t), 0.0, C0), lag=1, seed=13, reach=80.0)
    S["still"] = scene(40, lambda t: (20.0, -2.0, C0), seed=7)
    S["still_hero"] = scene(40, lambda t: (20.0, -2.0, C0), hero=0.3, seed=9)   # objects move, camera not

    def mangle(f, vp0, vp1):
        k = f % 3
        if k == 0:   # torn: a valid matrix of another FOV (focal 2 % off: passes cam_check_matrix and cam_homography)
            t = f - 1000
            return T.build_vp_matrix(1.2 * (t - 1), 0.0, 0.0, C0, 71.5, 16.0 / 9.0, 2, 0.1, 1000.0), vp1, 1
        if k == 1:
            vp1 = vp1.copy(); vp1[1, 2] = float("nan")
            return vp0, vp1, 1
        return vp0, vp1, 2   # copies of non-consecutive frames
    S["broken"] = scene(40, lambda t: (1.2 * t, 0.0, C0), seed=8, pair_mangle=mangle, drop=lambda t: t % 4 == 0)
    return S


def parse_results(out):
    R = {}
    for ln in out.splitlines():
        if ln.startswith("R "):
            p = ln.split()
            R[p[1]] = dict(kv.split("=") for kv in p[2:])
    return R


def run_scenes(files, echo=None):
    runs = "\n".join(f'    run("{n}", "{p.as_posix()}");' for n, p in files.items())
    if echo:
        runs += "\n" + "\n".join(f'    echo("{a.as_posix()}", "{b.as_posix()}");' for a, b in echo)
    body = HARNESS.replace("@RUNS@", runs).replace("@ECHO@", ECHO)
    return T.run_c("camfit_harness", body, "-O1")


def part_a():
    T.run_c("camfit_units", UNITS, "-O1")
    print("A: cells, packed B offset, B point, own flow + raw depth, depth grid, skip reasons, lag pick and verdict, "
          "pair store, judge_own (no later pair / bad pairs / stand-in depth), split trust step, raw lines: OK")


CAMFIT_SKIP = {"ok": 0, "nan": 1, "hom": 2, "torn": 3, "serial": 4, "own": 5}


def part_bc():
    T.OUT.mkdir(parents=True, exist_ok=True)
    S = scenes()
    files = {}
    for n, lines in S.items():
        p = T.OUT / f"scene_{n}.log"
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        files[n] = p
    echo_out = T.OUT / "echo_lag1.log"
    out = run_scenes(files, echo=[(files["lag1"], echo_out)])
    (T.OUT / "harness.txt").write_text(out, encoding="utf-8")
    R = parse_results(out)
    for n in S:
        print(f"  {n:11s} {R[n]}")
    i = lambda n, k: int(R[n][k])
    for L in (0, 1, 2):
        n = f"lag{L}"
        assert i(n, "pk_first") == L and i(n, "pk_final") == L, f"{n}: lag {L} not picked"
        seen = [int(x) for x in R[n]["pk_seen"].split(",")]
        assert sum(seen) == seen[L] and seen[L] >= i(n, "judged") - 4, f"{n}: another lag picked or picked late: {seen}"
        # a frame at the turning points of the yaw has few cells or none that are slow enough: no verdict in it, so not the last one counts
        assert i(n, "good") >= 20 and i(n, "refused") == 0 and 0 < i(n, "first_proven") <= 6, f"{n}: not proven"
        err = [float(x) for x in R[n]["err"].split(",")]
        assert err[L] < 1.0, f"{n}: the B point / depth do not match the own flow: err {err}"
    assert i("constant", "pk_n") == 0 and i("constant", "pk_final") == -1, "constant turn: a lag picked"
    assert i("constant", "final") == 1 and i("constant", "refused") == 0, "constant turn: not proven by agreement"
    assert i("slowpan", "pk_n") == 0 and i("slowpan", "proven") == 0 and i("slowpan", "refused") == 0, \
        "slow pan: judged without a spread to prove the scale on"
    assert i("hero", "pk_final") == 1 and i("hero", "final") == 1 and i("hero", "refused") == 0, "hero: not proven"
    assert i("fastpan", "refused") == 0 and i("fastpan", "good") >= 8, \
        "fast pan: own flow past its reach judged"
    assert i("fastpan", "far") > 0, "fast pan: no far cell counted"
    assert i("fastpan80", "good") >= 8 and i("fastpan80", "refused") == 0, "fast pan, own flow good to 80 px: not proven"
    assert i("wrong", "final") == -1 and i("wrong", "proven") == 0, "wrong matrix not refused"
    for n in ("late4", "late4_rand"):
        assert i(n, "proven") == 0, f"{n}: matrices out of the lags searched proven"
    for n in ("still", "still_hero"):
        assert i(n, "final") == 0 and i(n, "proven") == 0 and i(n, "refused") == 0, f"{n}: still camera judged"
    assert i("broken", "judged") == 0 and i("broken", "good") == 0, "broken copies judged"
    sk = [int(x) for x in R["broken"]["skip"].split(",")]
    assert sum(sk) == 40 and sk[CAMFIT_SKIP["own"]] == 10, sk
    assert sk[CAMFIT_SKIP["serial"]] > 0 and sk[CAMFIT_SKIP["torn"]] > 0 and sk[CAMFIT_SKIP["nan"]] > 0, sk
    print("B: lag 0 / 1 / 2 each picked and proven, constant turn: none picked, proven by agreement; slow pan "
          "undecided; hero proven, "
          "wrong refused, 4 frames late never proven, still undecided, broken skipped")

    # C: the lines camfit_raw_line wrote, parsed back by Python, judged again
    rows = [ln.split("x: ", 1)[1] for ln in echo_out.read_text(encoding="utf-8").splitlines()]
    fr = parse_raw(rows)
    assert len(fr) == 40 and all(len(f) == 27 for f in fr.values()), {k: len(v) for k, v in fr.items()}
    rp = T.OUT / "replay_lag1.log"
    rp.write_text("\n".join(to_lines(fr)) + "\n", encoding="utf-8")
    R2 = parse_results(run_scenes({"replay": rp}))
    for k in ("final", "judged", "first_proven", "trusted_at", "pk_first", "pk_final", "pk_n"):
        assert R2["replay"][k] == R["lag1"][k], (k, R2["replay"], R["lag1"])
    print("C: replay of the formatted raw lines gives the same verdicts:", R2["replay"])


def parse_raw(lines):
    """'CAMFIT raw <serial> <tag> v..' lines (any prefix before) -> {serial: {tag: [floats]}}, in log order"""
    fr = {}
    for ln in lines:
        k = ln.find("CAMFIT raw ")
        if k < 0:
            continue
        p = ln[k + 11:].split()
        if len(p) < 2:
            continue
        try:
            fr.setdefault(int(p[0]), {})[p[1]] = [float(x) for x in p[2:]]
        except ValueError:
            continue
    return fr


def to_lines(fr):
    out = []
    for s, tags in fr.items():
        for t, v in tags.items():
            out.append(f"CAMFIT raw {s} {t} " + " ".join(g6(x) for x in v))
    return out


def replay(path):
    """judge a field log's CAMFIT raw records offline (lags searched as on the console)"""
    fr = parse_raw(pathlib.Path(path).read_text(encoding="utf-8", errors="replace").splitlines())
    p = T.OUT / "replay_field.log"
    T.OUT.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(to_lines(fr)) + "\n", encoding="utf-8")
    out = run_scenes({"field": p})
    print("\n".join(ln for ln in out.splitlines() if ln.startswith(("F ", "R "))))


# ---------------------------------------------------------------- D: canvas depth stand-in (test_canvas_runtime harness)
D_MAIN = r'''
#define GV_HAS_WIDE 1
static int wide_on = 1, wide_calls = 0;
static int gv_wide_on(void) { return wide_on; }
static int gv_mvfg_wide(float d[4]) { wide_calls++; if (!mvfg_mode) return 0; d[0] = 1920.f; d[1] = 1080.f; d[2] = d[3] = 0.f; return 1; }
static uint32_t gv_mvfg_drop_limit(void) { return 12u; }
static int gv_mvfg_check_wide(const float *st) { (void)st; return 0; }
static void gv_mvfg_wide_note(uint32_t g, uint32_t n, uint32_t b) { (void)g; (void)n; (void)b; }
#define GV_HAS_TRUST 1
#define GV_MV_QUIET_MAX 120u
static int gv_mvfg_trusted(uint32_t g) { (void)g; return 0; }
static int gv_mvfg_moving(const float *st) { (void)st; return 0; }
static void gv_mvfg_window(uint32_t sh, uint32_t g, uint32_t n, uint32_t b, uint32_t q) { (void)sh; (void)g; (void)n; (void)b; (void)q; }
#define GV_HAS_FIT 1
static int fit_calls = 0;
static void gv_mvfg_fit(const float *st, uint32_t gen) { (void)st; (void)gen; fit_calls++; }
static void gv_mvfg_invalid_gen(uint32_t gen) { (void)gen; }
static int gv_mvfg_wide_strict(void) { return 0; }
#define GV_HAS_CAMFIT_Z 1
static int want_z = 0, z_calls = 0; static float z_raw = 0.f;
static int gv_camfit_want_z(void) { return want_z; }
static void gv_camfit_z_stats(const float *st) { z_calls++; z_raw = st[256 + 4 * 9 + 2]; }
#include "canvas_live.h"
#define CHECK(x) do { if (!(x)) { printf("camfit canvas check line %d failed\n",__LINE__); return __LINE__; } } while (0)
static size_t cv_pool_need(void) { return CV_POOL_BYTES; }
static void finish(uint32_t seq, float reset) {
    volatile uint64_t *t=(volatile uint64_t *)(cv_ctl+cv_pending_slot*CV_SLOT_BYTES+CV_STAMPS);
    for (unsigned i=0;i<=CV_COUNT;i++) t[i]=1000u+100u*i;
    t[CV_COUNT+1u]=t[CV_WAIT_PASS]+10u;
    *(float *)(g_work+CV_RESET_OFFSET)=reset;
    *cv_label=seq;
}
static void stats(void) {
    float *st = (float *)(g_work+CV_GMV_STATS_OFFSET);
    for (unsigned j=0;j<64u;j++) { st[4*j]=.05f; st[4*j+1]=.1f; st[4*j+2]=2.f; st[4*j+3]=.5f; st[256+4*j+2]=.25f+.001f*j; }
}
static uint32_t seq = 2, *d = 0, tail[64];
static uint64_t b = 0x123400000ull, mid = 0x125000000ull;
static int standin_slot = 0;   /* the last built frame was a stand-in with the depth T# in the velocity slot */
static int frame(void) {
    stats();
    const uint32_t n = cv_cfz_frames;
    if (!canvas_build(&d,b,mid,1920,8,seq%4u,seq,33333,1,1,15,tail)) return 0;
    const uint32_t *t = (const uint32_t *)(cv_ctl + cv_pending_slot*CV_SLOT_BYTES);
    standin_slot = cv_cfz_frames == n + 1u && t[CV_ZTEX/4u] == 0x5a000000u;   /* slots keep old words: count too */
    for (unsigned i=0;i<8u;i++) standin_slot &= t[(CV_GTABLE + 32u)/4u + i] == t[CV_ZTEX/4u + i];
    finish(seq,0.f); seq++;
    return 1;
}
int main(void) {
    tail[0] = PKT3(0x10,63,0);
    CHECK(canvas_build(&d,b,mid,1920,8,0,1,33333,1,1,15,tail)); finish(1,3.f);
    zfg_mode=1; mvfg_mode=0;
    /* D1: the depth read alone, gv not asking: no stand-in */
    for (int f = 0; f < 4; f++) { CHECK(frame()); CHECK(!standin_slot); }
    CHECK(cv_cfz_frames == 0u && z_calls == 0);
    /* D2: gv asks: shadow frames with the depth T# in the velocity slot, stats to gv_camfit_z_stats only */
    want_z = 1;
    int fc = fit_calls, wc = wide_calls;
    for (int f = 0; f < 6; f++) {
        CHECK(frame()); CHECK(standin_slot);
        CHECK(cv_mvg_vtgt == 0u && cv_mvg_mvmode == 0u && cv_mvg_shadow == 0u);
        CHECK(cv_mv_wpend == 0u && cv_mv_wide == 0u);
    }
    CHECK(cv_cfz_frames == 6u && z_calls >= 5 && z_raw == .25f + .001f*9);
    CHECK(fit_calls == fc && wide_calls == wc);
    CHECK(cv_mv_pend == 0u || cv_cfz_pend);
    /* D3: gv done (proven or refused): the stand-in stops */
    want_z = 0;
    uint32_t n0 = cv_cfz_frames; int z0 = z_calls;
    for (int f = 0; f < 4; f++) { CHECK(frame()); CHECK(!standin_slot); }
    CHECK(cv_cfz_frames == n0 && z_calls <= z0 + 1);
    /* D4: a vector target exists: never the stand-in, whatever gv asks */
    want_z = 1; mvfg_mode = 1;
    for (int f = 0; f < 4; f++) { CHECK(frame()); CHECK(!standin_slot); }
    CHECK(cv_cfz_frames == n0);
    printf("D canvas ok frames=%u z_calls=%d\n", cv_cfz_frames, z_calls);
    return 0;
}
'''


def part_d():
    tcr_spec = importlib.util.spec_from_file_location("test_canvas_runtime", HERE / "test_canvas_runtime.py")
    tcr = importlib.util.module_from_spec(tcr_spec)
    tcr_spec.loader.exec_module(tcr)
    text = (HERE / "test_canvas_runtime.py").read_text(encoding="utf-8")
    s0 = text.index("pre=r'''") + len("pre=r'''")
    pre = text[s0:text.index("'''\n    checks=", s0)]
    code = tcr.macro('PKT3') + pre + tcr.T_SRC + tcr.macro('PASS_BARRIER') + tcr.macro('SET_PASS') + D_MAIN
    root = HERE.parents[1]
    llvm = pathlib.Path(json.loads((root / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
    T.OUT.mkdir(parents=True, exist_ok=True)
    src, bc = T.OUT / "camfit_canvas.c", T.OUT / "camfit_canvas.bc"
    src.write_text(code, encoding="utf-8")
    subprocess.run([str(llvm / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-fno-builtin", "-w",
                    "-I", str(root / "classic" / "source"), "-emit-llvm", "-c", str(src), "-o", str(bc)], check=True)
    r = subprocess.run([str(llvm / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True, text=True)
    assert r.returncode == 0 and "D canvas ok" in r.stdout, (r.stdout[-3000:], r.stderr[-2000:])
    print("D canvas: no vector target + gv asking -> shadow frames with the depth T# in the velocity slot, stats to "
          "gv_camfit_z_stats only (no vtgt / mvmode / shadow published, no fit frame, no wide decode); not asked or a "
          "vector target present -> no stand-in;", r.stdout.strip().splitlines()[-1])


E_MAIN = r"""
static struct { volatile uint32_t frames; } R;
@RING@
int main(void)
{
    static float st[8192];
    static camfit_ownf_t out[CFO_N];
    for (uint32_t c = 0; c < 64u; c++) st[4u * c + 1u] = .1f;   /* cells that change: a frame without them is not kept */
    uint32_t done = 0;
    int have = 0, checked = 0;
    for (uint32_t f = 1; f <= 400; f++) {
        R.frames = f;
        if (f % 25u == 0u && (f / 25u) % 2u) camfit_copy_note(f);   // odd copies: the note before the own frame
        camfit_own_put(st, 0);
        if (f % 25u == 0u && !((f / 25u) % 2u)) camfit_copy_note(f);   // even copies: the own frame of T came first
        if (f % 25u == 3u && f > 50u) {   // an evaluation of the pair at T = f - 3, ~a frame later each time
            const uint32_t n = camfit_own_since(have, done, out);
            ASSERT(n > 0);
            for (uint32_t i = 1; i < n; i++) ASSERT((int32_t)(out[i].frame - out[i - 1].frame) > 0);
            for (uint32_t t = f - 28u; t <= f - 3u; t += 25u)   // this pair's frames and the last pair's
                for (uint32_t l = 0; l < CAMFIT_LAGS; l++) {
                    int got = 0;
                    for (uint32_t i = 0; i < n; i++) got |= out[i].frame == t + l;
                    if (!got) printf("missing own frame %u (pair %u, lag %u) at eval %u\n", t + l, t, l, f);
                    ASSERT(got);
                    checked++;
                }
            done = f - 28u; have = 1;
        }
    }
    /* depth stand-in frames every second frame: the frames between them have no depth of their own and are left out; 60 frames after the
       last one they count again (with both kinds the line bent: CUSA05571, slope 0.67 .. 0.94 in place of 0.98) */
    for (uint32_t f = 401; f <= 500; f++) { R.frames = f; camfit_own_put(st, f & 1u); }
    uint32_t n = camfit_own_since(1, 440u, out);
    ASSERT(n > 0u);
    for (uint32_t i = 0; i < n; i++) ASSERT(out[i].has_z && (out[i].frame & 1u));
    { static float still[8192]; const uint32_t w = g_cfo_w; R.frames = 500; camfit_own_put(still, 1); ASSERT(g_cfo_w == w); }   /* nothing changed in it */
    g_cf_z_f = 499u;
    for (uint32_t f = 501; f <= 570; f++) { R.frames = f; camfit_own_put(st, 0); }
    n = camfit_own_since(1, 500u, out);
    ASSERT(n > 0u);
    for (uint32_t i = 0; i < n; i++) ASSERT(!out[i].has_z && out[i].frame >= 560u);
    printf("E ring: %d own frames of pairs kept until their evaluation, without depth only while no stand-in frames come\nDRIVER OK\n", checked);
    return 0;
}
"""


def part_e():
    src = (HERE.parents[1] / "classic" / "source" / "gv.c").read_text(encoding="utf-8")
    i = src.index("#define CFO_N")
    ring = src[i:src.index("// per candidate: its fit key", i)]
    out = T.run_c("camfit_ring", HEAD + E_MAIN.replace("@RING@", ring), "-O1")
    print("E: own-flow ring keeps frames T .. T+2 of the last copies across ~25-frame evaluation gaps (either order of "
          "copy note and own frame):", out.strip().splitlines()[-2])


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--replay":
        replay(sys.argv[2])
        return
    part_a()
    part_bc()
    part_d()
    part_e()
    print("test_camfit: OK")


if __name__ == "__main__":
    main()
