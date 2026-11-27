#!/usr/bin/env python3
"""CAMPROD (CAMCAP round 9): the camera on the normal (non-camcap) path of a title without game vectors.

 A. The watchdog (camcb.c cam_cap_vote + cam_wd_vote) on real self-checks (camcb.c cam_cap_check on the ZCAM-like samples
    of test_camcap part B, an infinite reversed-Z camera, 0.3 px noise, 6 % moving-object outliers):
      - a correct moving camera for 60 checks, every 3rd one with 70 % object outliers (a check that fails): never trips;
      - then the followed buffer holds ANOTHER camera (turning the other way): dropped within CAM_WD_FAIL moving checks;
      - a frozen matrix (the buffer stopped updating) while the game camera moves: dropped within CAM_WD_FAIL checks;
      - a still camera for 300 checks (right or frozen matrix): never trips (still checks do not vote).
 B. Wiring (read in the sources): camcap's camera rules apply on the normal path only in the no-vector state
    (gvcam_novec: not searched for vectors, or the search gave up), so a title with game vectors keeps the old rules
    until its search ends; the follow's copy rules only with the self-check (camcap / CAMPROD), cam_mv keeps its own; the follow for camvec runs only with the camvec file at load, without camcap and cam_mv,
    trusted (30/30) only, never read by the canvas; the production LOCK rule is untouched (no LOCK vote from CAMPROD);
    the watchdog kills the follow (camfol_die) so camvec gets no pairs; the self-check gets the pair also when the canvas
    build captured (round 7's camvec starved it); dev-only arming.
 D. R10 CAMTRUST: the trust state machine (camcb.c cam_ts_vote: K passes in a row, a fail resets, M fails switch the
    candidate, then the watchdog), candidates by buffer + offset (cam_same_buffer), the pixel vote (cam_vote_pair) on
    synthetic fields, and the wiring (vote-only cv8 frames, the harvest mailbox, LOCK). The camraw proof itself:
    camcap/r10/camvote_offline.py + parity.py (C == Python on 9 real pairs).
 C. R9b memory (the real gv.c gvcam_map_block / gvcam_unmap_block on stubs): enough FlexibleMemory -> FlexibleMemory as
    today; below need + 16 MB on the no-vector path -> DirectMemory (main.c alloc_gv_dm_only: its 256 MB margin, no
    FlexibleMemory fallback), kept mapped and reused; refused -> NULL and 'not mapped' (the camera stays off); a title
    with vectors, camcap or no helper -> today's refusal.
"""
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_cammv as T    # noqa: E402
import test_camcap as C   # noqa: E402  (the camera construction and the ZCAM-like samples of its part B)

SRC = T.SRC

A_MAIN = r"""
static int wd_run(cam_wd_t *wd, const proj_t *pr, const pose_t *game0, const pose_t *game1, const pose_t *fol0,
                  const pose_t *fol1, double outl)
{
    double M0[16], M1[16];
    cam_vp_t v0, v1;
    cam_cap_check_t k;
    make_samples(pr, game0, game1, 0.3, outl);
    vp_of(pr, fol0, M0, &v0); vp_of(pr, fol1, M1, &v1);
    int st = cam_cap_check(&v0, &v1, samp, 3600, 80, 24.f, 1, 1920, 1080, &k);
    int vote = cam_cap_vote(st, &k);
    return cam_wd_vote(wd, vote) ? 100 + vote : vote;
}
static pose_t pose_at(int k)
{   /* a walk with turns: yaw rate changes sign every 9 frames, forward motion 0.2 m per frame */
    pose_t p = { 0.1, 0.02, { 10, 1.7, -4 } };
    double yaw = 0.1;
    for (int i = 0; i < k; i++) { yaw += ((i / 9) % 2 ? -0.03 : 0.035); p.c[0] += 0.2 * dsin(yaw); p.c[2] += 0.2 * dcos(yaw); }
    p.yaw = yaw; p.pitch = 0.02 + 0.002 * (double)(k % 10);   /* (the Taylor dsin of test_camcap has no range reduction) */
    return p;
}
int main(void)
{
    proj_t inf = { 0.8552, 0.8552 * 16.0 / 9.0, 0, 0.2, 1 };
    cam_wd_t wd;
    memset(&wd, 0, sizeof(wd));
    int fails_ok = 0, trip_at = -1;
    for (int k = 1; k <= 60; k++) {
        pose_t a = pose_at(k - 1), b = pose_at(k);
        int r = wd_run(&wd, &inf, &a, &b, &a, &b, (k % 3) == 0 ? 0.7 : 0.06);
        if (r >= 100) trip_at = k;
        if (r % 100 == CAM_VOTE_FAIL) fails_ok++;
    }
    printf("A correct moving camera: 60 checks, pass %u fail %u still %u none %u (every 3rd with 70 %% object outliers), tripped %d\n",
           wd.pass, wd.fail, wd.still, wd.none, wd.tripped);
    ASSERT(!wd.tripped && trip_at < 0 && wd.pass >= 35u && fails_ok >= 15);
    /* the followed buffer now holds another camera: it turns the other way and stands elsewhere */
    int n_after = 0;
    for (int k = 61; k <= 80 && !wd.tripped; k++) {
        pose_t a = pose_at(k - 1), b = pose_at(k);
        pose_t oa = a, ob = b;
        oa.yaw = -a.yaw + 0.4; ob.yaw = -b.yaw + 0.4; oa.c[0] += 30; ob.c[0] += 30;
        int r = wd_run(&wd, &inf, &a, &b, &oa, &ob, 0.06);
        n_after++;
        if (r >= 100) trip_at = k;
    }
    printf("A another camera from check 61: tripped after %d moving checks (CAM_WD_FAIL %u, window %u)\n", n_after, CAM_WD_FAIL,
           CAM_WD_WIN);
    ASSERT(wd.tripped && n_after <= (int)CAM_WD_FAIL);
    /* a frozen matrix while the game camera moves */
    memset(&wd, 0, sizeof(wd));
    for (int k = 1; k <= 20; k++) { pose_t a = pose_at(k - 1), b = pose_at(k); (void)wd_run(&wd, &inf, &a, &b, &a, &b, 0.06); }
    ASSERT(!wd.tripped);
    n_after = 0;
    pose_t fz = pose_at(20);
    for (int k = 21; k <= 40 && !wd.tripped; k++) {
        pose_t a = pose_at(k - 1), b = pose_at(k);
        (void)wd_run(&wd, &inf, &a, &b, &fz, &fz, 0.06);
        n_after++;
    }
    printf("A frozen matrix from check 21 while the game moves: tripped after %d moving checks\n", n_after);
    ASSERT(wd.tripped && n_after <= (int)CAM_WD_FAIL);
    /* a still camera: right matrix, then a frozen (equally still) one */
    memset(&wd, 0, sizeof(wd));
    pose_t s = pose_at(5);
    for (int k = 0; k < 300; k++) (void)wd_run(&wd, &inf, &s, &s, &s, &s, k % 2 ? 0.06 : 0.0);
    printf("A still camera: 300 checks, still %u pass %u fail %u none %u, tripped %d\n", wd.still, wd.pass, wd.fail, wd.none,
           wd.tripped);
    ASSERT(!wd.tripped && wd.fail == 0u && wd.still >= 250u);
    /* the vote rule is camcap's (round 3): the thresholds */
    cam_cap_check_t k0;
    memset(&k0, 0, sizeof(k0));
    k0.n_far = 63; ASSERT(cam_cap_vote(CAM_HOM_OK, &k0) == CAM_VOTE_NONE);
    k0.n_far = 64; k0.med_cam_far = 0.9f; k0.med_zero_far = 0.9f; ASSERT(cam_cap_vote(CAM_HOM_OK, &k0) == CAM_VOTE_STILL);
    k0.med_cam_far = 5.f; k0.med_far = 2.0f; k0.in2_far = 0.5f; ASSERT(cam_cap_vote(CAM_HOM_OK, &k0) == CAM_VOTE_PASS);
    k0.in2_far = 0.49f; ASSERT(cam_cap_vote(CAM_HOM_OK, &k0) == CAM_VOTE_FAIL);
    ASSERT(cam_cap_vote(CAM_HOM_CUT, &k0) == CAM_VOTE_NONE);
    printf("A vote thresholds = camcap round 3 (64 far samples, still < 1 px, pass <= 2 px with >= 50 %% within 2 px)\n");
    return 0;
}
"""


def part_a():
    pre = C.B_MAIN.split('int main(void)')[0]
    out = T.run_c('camprod_a', T.PRE + '#include <string.h>\n' + pre + A_MAIN)
    print(out, end='')


def part_b():
    gv = (SRC / 'gv.c').read_text(encoding='utf-8')
    cc = (SRC / 'camcap.h').read_text(encoding='utf-8')
    cf = (SRC / 'camfollow.h').read_text(encoding='utf-8')
    ct = (SRC / 'c236tier.h').read_text(encoding='utf-8')
    gc = (SRC / 'gvcam.h').read_text(encoding='utf-8')
    # the no-vector state and the rules
    nv = gv[gv.index('static int gvcam_novec(void)\n{'):]
    nv = nv[:nv.index('\n}\n')]
    assert 'return !g_mvfg || __atomic_load_n(&g_mvw_gaveup, __ATOMIC_RELAXED) || __atomic_load_n(&g_mv_done, __ATOMIC_RELAXED);' in nv
    assert '#define GVCAM_RULES() (g_camcap ? !g_camcap_r2 : gvcam_novec())' in gv
    for m in ('#define CF_CPU_NEED (CF_RULES() ? PROT_CPU_READ : (PROT_CPU_READ | MEM_WB_ONION))',
              '#define CF_RULES() (g_camcap ? !g_camcap_r2 : (g_camrun && !g_cammv && gvcam_novec()))',
              '#define CF_GPU_ONLY(flags, stage, prefer) (CF_RULES() ? \\',
              '#define GVCAM_STUCK_RETRY(st0, st1, d0, d1) (GVCAM_RULES() && camcap_stuck_retry((st0), (st1), (d0), (d1)))',
              '#define GVCAM_STRICT_WATCH() (GVCAM_RULES())',
              '#define CF_RUN() (g_cammv || (g_camrun && gvcam_novec()))'):
        assert m in gv, m
    # the old branch of every rule is the default of gvcam.h / camfollow.h (a title with vectors keeps it)
    assert '(((flags) & PM4_CAMF_CS) || (stage) == CAM_STAGE_CS || (prefer)))' in gv
    assert '#define GVCAM_STRICT_WATCH() 0' in gc and '#define GVCAM_STUCK_RETRY(st0, st1, d0, d1) 0' in gc
    assert '#define CF_CPU_NEED (PROT_CPU_READ | MEM_WB_ONION)' in cf and '#define CF_RUN() (g_cammv)' in cf
    # margins and the untrusted follow stay camcap-only
    assert '#define GVCAM_MAP_MARGIN() (g_camcap ? (2u << 20) : (16u << 20))' in gv
    # R10: CAMPROD follows the voted candidate before trust (read-only); camcap / cam_mv as before (part D)
    assert '(GCAM.trusted_any || (g_camcap && !g_camcap_r2 && camcap_untrusted_ok()))' in gv
    # the follow's gates
    assert 'return CF_RUN() && g_camcb && !g_scan_only && CF_FOLLOW_ARMED() && !CF.dead;' in cf
    assert 'g_cammv' not in cf[cf.index('static int camfol_on(void)'):cf.index('int gv_cam_mv_capture(')].replace(
        'g_cammv_conf', ''), 'every follow gate goes through CF_RUN()'
    assert 'int gv_cam_mv_on(void) { return g_cammv && !g_camcap; }' in gv, 'the canvas reads cam_mv only'
    # arming: dev build, the camvec file at load, no camcap, no cam_mv; LOCK rule untouched (only camcap votes)
    ld = cc[cc.index('static void camprod_load(void)'):cc.index('void gv_camcap_load(void)')]
    assert '#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE' in ld and 'GV_DIR "/camvec"' in ld
    assert ld.index('if (fd < 0) return;') < ld.index('g_camrun = 1;') and ld.index('if (g_cammv) {') < ld.index('g_camrun = 1;')
    assert 'if (g_camcap || !g_camcb || g_scan_only) return;' in ld
    for s in ('g_mvfg', 'g_egomo', 'g_cammv = 1', 'MARGIN'):
        assert s not in ld.replace('if (g_cammv) {', ''), s
    ck = cc[cc.index('void gv_camcap_check('):cc.index('static const char *camcap_state(void)')]
    assert ck.index('if (g_camrun) {') < ck.index('gv_cam_mv_confirm(conf)') and 'return;\n    }\n    // the vote for SEARCH' in ck
    assert 'camfol_die("CAMPROD watchdog: the followed camera failed the self-check");' in ck
    assert 'cam_wd_vote(&CC.wd, vote)' in ck and 'cam_cap_vote(a.status, &a)' in ck and '(ha && GCAM.trusted_any)' in ck
    # the self-check's pair when the canvas build captured
    vp = cc[cc.index('int gv_camvec_pair('):cc.index('static int camcap_ring_get(')]
    assert 'camcap_note(fs, got, &old, old_ok);' in vp and 'uint32_t fs = CC.seq + 1u;' in vp and \
        'if (!(g_camcap || g_camrun) || !g_cfm || !camfol_on()) return 0;' in vp
    # camvec on the tier: camcap or CAMPROD
    assert ct.count('gv_camvec_allowed()') == 3 and 'gv_camcap_on()' not in ct
    assert 'int gv_camvec_allowed(void) { return g_camcap || g_camrun; }' in cc
    # the 20 s line
    assert '"CAMPROD %s | cand #%d %010llx +%u dw fx %.3f' in cc and 'CAMPROD watchdog tripped' in cc   # R10 line
    print('B wiring: rules only in the no-vector state (vector titles keep the old rules), follow for camvec trusted-only, '
          'no canvas use, no LOCK vote, watchdog -> camfol_die, self-check pair from the build, dev-only arming')


C_MAIN = r"""
#include <stdio.h>
#include <string.h>
#include "camcb.c"
static size_t fake_flex = 0; static int fake_fq = 0, novec = 1, g_camcap = 0, dm_left = 2, flex_maps = 0, munmaps = 0;
static char lastsay[256];
static uint8_t arena[8][0x20000];
static int na = 0;
static int32_t sceKernelAvailableFlexibleMemorySize(size_t *o) { *o = fake_flex; return fake_fq ? 0 : -1; }
static void gvp_say(const char *s) { strncpy(lastsay, s, 255); }
static void *gvp_map(size_t sz, size_t margin, const char *what)
{   /* gvpairs.h: refuses below need + margin, logs it */
    if (!fake_fq || fake_flex < sz + margin) { snprintf(lastsay, 255, "PAIRS %s: ... not mapped", what); return NULL; }
    flex_maps++; return arena[na++];
}
static int sceKernelMunmap(void *p, size_t sz) { (void)p; (void)sz; munmaps++; return 0; }
static void *dm_only(size_t sz, size_t align, int type) { (void)sz; (void)align; ASSERT(type == 0); if (dm_left <= 0) return NULL; dm_left--; return arena[na++]; }
static int gvcam_novec(void) { return novec; }
@FNS@
int main(void)
{
    const size_t CPU = 0xc0000, M16 = 16u << 20;
    /* the pure rule */
    ASSERT(cam_mem_pick(1, CPU + M16, CPU, M16, 1) == CAM_MEM_FLEX);
    ASSERT(cam_mem_pick(1, CPU + M16 - 1, CPU, M16, 1) == CAM_MEM_DIRECT);
    ASSERT(cam_mem_pick(1, CPU + M16 - 1, CPU, M16, 0) == CAM_MEM_OFF);
    ASSERT(cam_mem_pick(0, 1u << 30, CPU, M16, 0) == CAM_MEM_OFF && cam_mem_pick(0, 1u << 30, CPU, M16, 1) == CAM_MEM_DIRECT);
    ASSERT(cam_mem_pick(1, 100, CPU, M16, 1) == CAM_MEM_DIRECT);   /* free < need: no unsigned wrap */
    /* the real gvcam_map_block / gvcam_unmap_block (gv.c) */
    g_gv_dm_only = dm_only;
    fake_fq = 1; fake_flex = 0x3600000;                     /* CUSA08519 at frame 120: enough FlexibleMemory */
    void *a = gvcam_map_block(CPU, M16, "cam_cb cpu");
    ASSERT(a && flex_maps == 1 && !gvdm_is(a));
    ASSERT(gvcam_unmap_block(a, CPU) == 0 && munmaps == 1);  /* FlexibleMemory: unmapped as before */
    fake_flex = 0xb00000;                                    /* 11 MB in gameplay (console 035439) */
    void *b = gvcam_map_block(CPU, M16, "cam_cb cpu");
    ASSERT(b && gvdm_is(b) && strstr(lastsay, "DirectMemory WB_ONION instead") && strstr(lastsay, "free 0xb00000"));
    ASSERT(gvcam_unmap_block(b, CPU) == 0 && munmaps == 1);  /* DirectMemory: kept mapped, not unmapped */
    void *b2 = gvcam_map_block(CPU, M16, "cam_cb cpu");
    ASSERT(b2 == b && strstr(lastsay, "reused") && dm_left == 1);   /* the kept block, no second allocation */
    void *c = gvcam_map_block(0x10000, M16, "cam_mv follow");
    ASSERT(c && gvdm_is(c) && dm_left == 0);
    void *d = gvcam_map_block(0x50000, M16, "cam_cb gpu");    /* DirectMemory refused too (its 256 MB margin) */
    ASSERT(!d && strstr(lastsay, "refused too") && strstr(lastsay, "not mapped"));
    novec = 0;                                               /* a title WITH vectors: exactly today's refusal */
    void *e = gvcam_map_block(CPU, M16, "cam_cb cpu");
    ASSERT(!e && strstr(lastsay, "PAIRS cam_cb cpu: ... not mapped") && !strstr(lastsay, "DirectMemory"));
    novec = 1; g_camcap = 1;                                 /* camcap keeps its own rule */
    ASSERT(!gvcam_map_block(CPU, M16, "cam_cb cpu") && !strstr(lastsay, "DirectMemory"));
    g_camcap = 0; g_gv_dm_only = NULL;                       /* no helper (host / scan-only): off */
    ASSERT(!gvcam_map_block(CPU, M16, "cam_cb cpu"));
    printf("C memory: enough FlexibleMemory -> FlexibleMemory (unmapped as before); 11 MB free on the no-vector path -> "
           "DirectMemory WB_ONION, kept and reused after an unmap; DirectMemory refused -> NULL + 'not mapped'; a title with "
           "vectors / camcap / no helper -> today's refusal\n");
    return 0;
}
"""


def part_c():
    import test_cammv as TM
    gv = (SRC / 'gv.c').read_text(encoding='utf-8')
    i = gv.index('static void *(*g_gv_dm_only)(size_t, size_t, int) = NULL;')
    j = gv.index('#define gvp_map(sz, margin, what) gvcam_map_block((sz), (margin), (what))')
    fns = gv[i:j].replace('static int gvcam_novec(void);\n', '')
    out = T.run_c('camprod_c', T.PRE + C_MAIN.replace('@FNS@', fns))
    print(out, end='')
    assert TM.cut(gv, 'static void *gvcam_map_block(').count('gvp_map(sz, margin, what)') == 1
    gc = (SRC / 'gvcam.h').read_text(encoding='utf-8')
    assert 'gvp_map(g_gcm_sz, GVCAM_MAP_MARGIN(), "cam_cb cpu")' in gc and 'gvp_map(g_gcg_sz, GVCAM_MAP_MARGIN(), "cam_cb gpu")' in gc
    k = gv.index('#include "gvcam.h"')
    assert j < k < gv.index('#undef gvp_map') < gv.index('#include "camcap.h"'), 'the routing covers gvcam.h + camfollow.h only'
    mc = (SRC / 'main.c').read_text(encoding='utf-8')
    dm = TM.cut(mc, 'static void *alloc_gv_dm_only(')
    assert 'dm_avail(0x200000) >= len + 0x10000000u' in dm and 'dm_sz > 0x100000000ULL' in dm
    assert 'alloc_dm_range(0x200000L, top_e,' in dm and 'alloc_flex' not in dm and 'alloc_dm(' not in dm
    assert 'gv_set_dm_only(alloc_gv_dm_only); gv_probe_load(alloc_gv_dm);' in mc
    print('C wiring: gvcam.h / camfollow.h keep their gvp_map calls (routed in gv.c), alloc_gv_dm_only = alloc_gv_dm\'s '
          'DirectMemory rule without a FlexibleMemory fallback')


D_MAIN = r"""
#include <string.h>
#include "camcb.c"
static int run(cam_ts_t *ts, const char *seq)   /* p pass, f fail, s still, n none; returns the last event */
{
    int ev = CAM_TS_EV_NONE;
    for (const char *q = seq; *q; q++) {
        int v = *q == 'p' ? CAM_VOTE_PASS : *q == 'f' ? CAM_VOTE_FAIL : *q == 's' ? CAM_VOTE_STILL : CAM_VOTE_NONE;
        int e = cam_ts_vote(ts, v);
        if (e != CAM_TS_EV_NONE) ev = e;
    }
    return ev;
}
int main(void)
{
    cam_ts_t ts;
    /* K passing moving pairs in a row = trusted; still / none in between do not break or count */
    memset(&ts, 0, sizeof(ts));
    ASSERT(run(&ts, "ppsspnnp") == CAM_TS_EV_NONE && ts.state == CAM_TS_SEARCH && ts.run == 4u);
    ASSERT(run(&ts, "p") == CAM_TS_EV_TRUSTED && ts.state == CAM_TS_TRUSTED);
    /* a fail resets the run: the offline 'one frame early' burst 2 sequence (none pass fail fail) never trusts */
    memset(&ts, 0, sizeof(ts));
    ASSERT(run(&ts, "ppppf") == CAM_TS_EV_NONE && ts.run == 0u && ts.state == CAM_TS_SEARCH);
    ASSERT(run(&ts, "npff") == CAM_TS_EV_NONE && ts.state == CAM_TS_SEARCH);
    /* M fails before trust = the next candidate (the counter restarts) */
    ASSERT(run(&ts, "f") == CAM_TS_EV_SWITCH && ts.switches == 1u && ts.cand_fail == 0u && ts.run == 0u);
    /* the camraw proof as a session: burst 1 right (pppp n), burst 2 right (ppp n p) -> trusted at the 5th pass */
    memset(&ts, 0, sizeof(ts));
    ASSERT(run(&ts, "ppppn") == CAM_TS_EV_NONE);
    ASSERT(run(&ts, "p") == CAM_TS_EV_TRUSTED);
    /* after trust the same vote is the watchdog: 5 of the last 6 moving votes failed = dropped; still never trips */
    ASSERT(run(&ts, "ssssssssssnnnn") == CAM_TS_EV_NONE && ts.state == CAM_TS_TRUSTED);
    ASSERT(run(&ts, "fpff") == CAM_TS_EV_NONE && ts.state == CAM_TS_TRUSTED);
    ASSERT(run(&ts, "ff") == CAM_TS_EV_DROPPED && ts.state == CAM_TS_DROPPED);
    ASSERT(run(&ts, "pppppp") == CAM_TS_EV_NONE && ts.state == CAM_TS_DROPPED);   /* for the session */
    /* a wrong candidate (every moving pair fails, the 'bind 3' hypotheses) is left after M moving pairs, still pairs
       do not count against it */
    memset(&ts, 0, sizeof(ts));
    ASSERT(run(&ts, "fsssff") == CAM_TS_EV_NONE && run(&ts, "f") == CAM_TS_EV_SWITCH);
    /* candidates by buffer + offset: the double buffer and another binding of it are one candidate */
    ASSERT(cam_same_buffer(0x08a065c180ull, 265, 0, 0x08a065ba00ull, 265, 0));     /* the two halves, 0x780 apart */
    ASSERT(cam_same_buffer(0x08a065c180ull, 265, 0, 0x08a065c180ull, 265, 0));     /* another binding, same buffer */
    ASSERT(!cam_same_buffer(0x08a065c180ull, 265, 0, 0x08a065c180ull, 281, 0));    /* another offset */
    ASSERT(!cam_same_buffer(0x08a065c180ull, 265, 0, 0x08a065c180ull, 265, 1));    /* another layout */
    ASSERT(!cam_same_buffer(0x08a065c180ull, 265, 0, 0x08a0700000ull, 265, 0));    /* another allocation */
    printf("D trust: %u passing moving pairs in a row (still / none neither count nor break, a fail resets), %u fails -> "
           "next candidate, then the same vote as the watchdog (%u of %u); one candidate per buffer + offset\n",
           CAM_TS_K, CAM_TS_M, CAM_WD_FAIL, CAM_WD_WIN);
    /* the vote itself on synthetic fields: F = a pan with perspective + noise, the right camera = F + 0.5 px, a wrong one =
       F shifted by 10 px, a still frame, and too few textured blocks */
    static float F[120 * 68 * 2], cam[120 * 68 * 2];
    static uint8_t l2[480 * 270];
    uint32_t r = 12345u;
    for (int i = 0; i < 480 * 270; i++) { r = r * 1664525u + 1013904223u; l2[i] = (uint8_t)(r >> 24); }
    for (int by = 0; by < 68; by++)
        for (int bx = 0; bx < 120; bx++) {
            float x = (bx - 60) / 60.f, y = (by - 34) / 34.f;
            F[2 * (by * 120 + bx)] = 30.f + 8.f * x * x; F[2 * (by * 120 + bx) + 1] = 3.f * x * y;
        }
    cam_pv_t o;
    for (int i = 0; i < 120 * 68 * 2; i++) cam[i] = F[i] + ((i & 1) ? 0.3f : -0.4f);
    ASSERT(cam_vote_pair(cam, F, l2, &o) == CAM_VOTE_PASS && o.cam_med < 0.6f && o.n > 6000u);
    float pass_med = o.cam_med;
    for (int i = 0; i < 120 * 68 * 2; i++) cam[i] = F[i] + ((i & 1) ? 0.f : 10.f);
    ASSERT(cam_vote_pair(cam, F, l2, &o) == CAM_VOTE_FAIL);
    for (int i = 0; i < 120 * 68 * 2; i++) cam[i] = 0.f;
    ASSERT(cam_vote_pair(cam, F, l2, &o) == CAM_VOTE_FAIL && o.cam_med > 25.f);   /* a frozen matrix while F moves */
    for (int i = 0; i < 120 * 68 * 2; i++) F[i] = cam[i] = 0.05f;
    ASSERT(cam_vote_pair(cam, F, l2, &o) == CAM_VOTE_STILL);
    memset(l2, 128, sizeof(l2));
    ASSERT(cam_vote_pair(cam, F, l2, &o) == CAM_VOTE_NONE && o.n == 0u);          /* no texture: no blocks */
    ASSERT(o.why == CAM_PV_WHY_BLOCKS);
    for (int i = 0; i < 480 * 270; i++) { r = r * 1664525u + 1013904223u; l2[i] = (uint8_t)(r >> 24); }
    for (int i = 0; i < 120 * 68 * 2; i++) { F[i] = (i & 1) ? 0.f : 120.f; cam[i] = F[i] + 1.0f; }
    ASSERT(cam_vote_pair(cam, F, l2, &o) == CAM_VOTE_NONE && o.why == CAM_PV_WHY_REACH);   /* |F| 120 > the reach */
    for (int by = 0; by < 68; by++)   /* a pan the single translation explains exactly: the camera cannot beat it */
        for (int bx = 0; bx < 120; bx++) { F[2 * (by * 120 + bx)] = 20.f; F[2 * (by * 120 + bx) + 1] = 0.f; }
    for (int i = 0; i < 120 * 68 * 2; i++) cam[i] = F[i] + ((i & 1) ? 0.f : 1.0f);   /* a right camera at 1 px: never a fail */
    ASSERT(cam_vote_pair(cam, F, l2, &o) == CAM_VOTE_NONE && o.why == CAM_PV_WHY_AMBIG);
    for (int i = 0; i < 120 * 68 * 2; i++) cam[i] = F[i] + ((i & 1) ? 0.f : 3.0f);   /* 3 px: > tol and worse than it */
    ASSERT(cam_vote_pair(cam, F, l2, &o) == CAM_VOTE_FAIL);
    printf("D vote: right camera pass (%.2f px), shifted 10 px fail, frozen matrix fail, still frame still, flat frame none\n",
           (double)pass_med);
    return 0;
}
"""


def part_d():
    out = T.run_c('camprod_d', T.PRE + D_MAIN)
    print(out, end='')
    gv = (SRC / 'gv.c').read_text(encoding='utf-8')
    cc = (SRC / 'camcap.h').read_text(encoding='utf-8')
    ct = (SRC / 'c236tier.h').read_text(encoding='utf-8')
    assert '#define CF_FOLLOW_ARMED() (g_camrun ? camtrust_armed() : (GCAM.trusted_any || (g_camcap && !g_camcap_r2 && camcap_untrusted_ok())))' in gv
    assert '#define CF_FOLLOW_CAND(c) (g_camrun ? camtrust_is_cand((const void *)(c)) : (c)->tr.trusted' in gv
    assert 'if (!g_camcb || !GCAM.trusted_any) return 0;' in gv   # LOCK as before ...
    vp = cc[cc.index('int gv_camvec_pair('):cc.index('uint32_t gv_camtrust_gen(void)')]
    assert 'return (g_camrun && !camprod_trusted()) ? 1 : 2;' in vp
    assert 'if (!g_camcap || !zs || !n) return;   // R10' in cc, 'no ZCAM check for CAMPROD'
    k = ct.index('if (cvpr == 2) {')
    assert 'cv_c236_cvv_seq = seq;' in ct[k:k + 600] and 'cv_c236_cv_pend = cvm == 1u' in ct[k:k + 200], \
        'vote-only frames leave cv_c236_cv_pend 0: me3 / me1 unchanged'
    assert 'gv_camtrust_harvest(cv_c236_cvv_gen, c1, fc, l2);' in ct
    io = cc[cc.index('static void camtrust_io(void)'):cc.index('// R7: the canvas build of seq')]
    assert 'if (g != __atomic_load_n(&CT.gen, __ATOMIC_ACQUIRE)) { CT.gen_drops++; return; }' in io and 'camtrust_pick();' in io
    assert 'camfol_die("CAMPROD watchdog: the trusted camera failed the pixel vote");' in io
    assert 'GCAM.trusted_any = 1;' in io, '... the vote trusts the camera for the search like 30/30 (cam-only end, LOCK)'
    fo = (SRC / 'camfollow.h').read_text(encoding='utf-8')
    assert 'int r = CF_FOLLOW_RANK(&GCAM.cand[c]);' in fo and 'if (r > w_rank) { w_rank = r; w = k; ci = c; }' in fo
    assert '#define CF_FOLLOW_RANK(c) 1' in fo and 'pf->budget_us = CF_WALK_BUDGET();' in fo, 'cam_mv: the first match, 2 ms'
    capdef = 'static int camcap_capture(uint32_t seq, cam_vp_t *prev_out, int *prev_ok)\n{'
    cp = cc[cc.index(capdef):cc.index('// ---- CAMTRUST')]
    assert 'if (g_cc_walk_fail >= CAMCAP_WALK_FAILS && (++g_cc_walk_n % CAMCAP_WALK_EVERY) != 0u)' in cp, 'bounded walks'
    assert 'if (was_recheck) {' in cp and 'if (camcap_cheap(seq)) return 1;' in cp
    ch = cc[cc.index('static int camcap_cheap(uint32_t seq)'):cc.index(capdef)]
    assert 'gap > CAMCAP_GAP_MAX' in ch and 'uint64_t va = (gap & 1u) ?' in ch
    print('D R10b: the follow reads the binding that resolves (rank / note), walks bounded after misses, cheap reads '
          'across gaps and failed re-checks, one seq space, none reasons')
    print('D wiring: untrusted read-only follow of the voted candidate, vote-only cv8 frames keep me3 / me1, the harvest '
          'hands CAM1 + F + L2 to the IO thread, the vote trusts / switches / drops, its trust resolves the camera search')


def main():
    part_a()
    part_b()
    part_c()
    part_d()
    print('test_camprod: all checks passed')


if __name__ == '__main__':
    main()
