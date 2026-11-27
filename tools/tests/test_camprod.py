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
    nv = gv[gv.index('static int gvcam_novec(void)'):]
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
    assert '#define CF_FOLLOW_ARMED() (GCAM.trusted_any || (g_camcap && !g_camcap_r2 && camcap_untrusted_ok()))' in gv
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
    assert 'camcap_note(seq, got, &old, old_ok);' in vp and 'if (!(g_camcap || g_camrun) || !g_cfm || !camfol_on()) return 0;' in vp
    # camvec on the tier: camcap or CAMPROD
    assert ct.count('gv_camvec_allowed()') == 3 and 'gv_camcap_on()' not in ct
    assert 'int gv_camvec_allowed(void) { return g_camcap || g_camrun; }' in cc
    # the 20 s line
    assert '"CAMPROD %s | %s %u/%u | follow frames' in cc and 'CAMPROD watchdog tripped' in cc
    print('B wiring: rules only in the no-vector state (vector titles keep the old rules), follow for camvec trusted-only, '
          'no canvas use, no LOCK vote, watchdog -> camfol_die, self-check pair from the build, dev-only arming')


def main():
    part_a()
    part_b()
    print('test_camprod: all checks passed')


if __name__ == '__main__':
    main()
