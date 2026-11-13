#!/usr/bin/env python3
"""camlive gate (CAMLIVE_OPUS.md): why the camera never got trusted on the console in night10 (wave7) and the fixes.

 A. cam_refind2: a per-dispatch table holds the camera at another offset in frame T-1's copy than in T's (CUSA00207
    cs:2 ring SRT: +72 / +104 dw in the log): each copy gives its own offset (same intrinsics, a world matrix first);
    another camera FOV or a copy without the camera -> nothing.
 B. The real gvcam_scan / rebuild_watch / cand_prio / note_empty / note_unseen: watched bindings that never give a
    CB copy in both frames of a probe (wave7: CUSA05571 probes 498 / evaluations 26, CUSA00207 2435 / 36) now count
    (4 probes = 1 empty check) and give their slot away: the camera binding is watched (before: never).
 C. Static: without depth_fg / mv_fg, cam_mv arms the scanner's depth target itself (g_zfg_cam) and depth_mbs stays off
    (gv_zfg_mbs 0); the depth is not dropped for cam_mv after a velocity give-up.
"""
import importlib.util
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("test_camtrust", HERE / "test_camtrust.py")
CT = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(CT)
T = CT.T
SRC = T.SRC
INC = CT.INC

A_MAIN = CT.A_MAIN[:CT.A_MAIN.index("int main(void)")] + r"""
int main(void)
{
    static uint32_t w0[256], w1[256];
    uint32_t o1 = 0, o0 = 0; uint8_t lay = 9;
    memset(w0, 0, sizeof(w0)); memset(w1, 0, sizeof(w1));
    put_vp(w0, 72, 1.427989, 2.538648, 0.30, 0, 0.05);      /* T-1: the camera at +72 */
    put_vp(w1, 0, 1.427989, 2.538648, 0.32, 1, 0.05);       /* T: a camera-relative copy at +0 ... */
    put_vp(w1, 104, 1.427989, 2.538648, 0.32, 0, 0.05);     /* ... and the world camera at +104 */
    cam_vp_t h[CAM_MAX_HITS];
    int nh = cam_detect_vp(w1, 256, h, CAM_MAX_HITS);
    ASSERT(nh >= 2);
    uint8_t zm = h[0].zmode;
    ASSERT(!cam_refind(w0, 256, w1, 256, 1.427989, 2.538648, zm, &o1, &lay));   /* the old one-offset refind: lost */
    ASSERT(cam_refind2(w0, 256, w1, 256, 1.427989, 2.538648, zm, &o1, &o0, &lay) && o1 == 104 && o0 == 72 && lay == 0);
    ASSERT(!cam_refind2(w0, 256, w1, 256, 0.974278, 1.732050, zm, &o1, &o0, &lay));   /* another FOV */
    memset(w0, 0, sizeof(w0));
    ASSERT(!cam_refind2(w0, 256, w1, 256, 1.427989, 2.538648, zm, &o1, &o0, &lay));   /* T-1 without the camera */
    printf("A refind2: the camera at +72 in T-1 and +104 in T is found in both copies (world before camera-relative)\n");
    printf("DRIVER OK\n");
    return 0;
}
"""

B_MAIN = r"""
#define NB 16
#define CAMB 9
static pm4_frame_t f;
static void make_scan(int rot)
{
    memset(&f, 0, sizeof(f));
    f.draws = 1195;
    for (int i = 0; i < NB; i++) {
        int k = (i + rot) % NB;
        pm4_cam_cb_t *c = &f.cam_cb[i];
        c->base = 0x0201a00000ull + 0x1000u * (uint64_t)k;
        c->bytes = 256; c->flags = PM4_CAMF_VSHARP | PM4_CAMF_VS | PM4_CAMF_RING; c->stage = 0; c->ud_slot = (uint8_t)(k % 15);
        c->tbl_dw = (uint16_t)k; c->zdraws = 200; c->score = 150 - 5 * k;
    }
    f.ncam_cb = NB;
}
static int watched_cam(void)
{
    const gvcam_plan_t *pl = &g_cam_plans[g_cam_plan_i];
    for (int w = 0; w < pl->nwatch; w++) if (GCAM.cand[pl->watch_idx[w]].tbl_dw == CAMB) return 1;
    return 0;
}
int main(void)
{
    memset(&GCAM, 0, sizeof(GCAM));
    int found = -1, probes = 0;
    for (int s = 0; s < 40 && found < 0; s++) {
        make_scan(s * 3);
        gvcam_scan(&f, (uint32_t)s + 11u);
        for (int p = 0; p < 3 && found < 0; p++) {   /* wave7: many probes per scan, no snapshot pair for the watched */
            probes++;
            if (watched_cam()) { found = probes; break; }
            const gvcam_plan_t *pl = &g_cam_plans[g_cam_plan_i];
            int idx[PM4_MAX_CAM_WATCH], nw = pl->nwatch;
            for (int w = 0; w < nw; w++) idx[w] = pl->watch_idx[w];
            for (int w = 0; w < nw; w++) gvcam_note_unseen(&GCAM.cand[idx[w]]);
            gvcam_rebuild_watch();
        }
    }
    ASSERT(found > 0 && found <= 40);
    ASSERT(GCAM.unseen_checks > 0);
    printf("B watched bindings without snapshot pairs give their slots away: the camera binding is watched after %d probes "
           "(%u unseen checks)\n", found, GCAM.unseen_checks);
    printf("DRIVER OK\n");
    return 0;
}
"""


def part_a() -> None:
    out = T.run_c("camlive_a", INC + '#include "camcb.c"\n' + A_MAIN)
    print([x for x in out.splitlines() if x.startswith("A ")][0])


def part_b() -> None:
    g = (SRC / "gvcam.h").read_text(encoding="utf-8")
    head = g[g.index("#define GVCAM_CTL_SZ"):g.index("static void gvcam_say(")]
    fns = "".join(T.cut_fn(g, h) for h in ("static void gvcam_plan_publish(", "static void gvcam_note_empty(",
                                            "static void gvcam_moved(", "static void gvcam_note_unseen(",
                                            "static int gvcam_cand_prio(", "static int gvcam_camz_age(",
                                            "static void gvcam_rebuild_watch(", "static void gvcam_scan("))
    drv = (INC + '#include "pm4scan.h"\n#include "pm4scan.c"\n#include "camcb.c"\n' + CT.B_PRE + head +
           "#define GVCAM_CAMZ_EXPIRE 3u\n#define GVCAM_UNSEEN_MAX 4u\n" + fns + B_MAIN)
    out = T.run_c("camlive_b", drv)
    print([x for x in out.splitlines() if x.startswith("B ")][0])


def part_c() -> None:
    gv = (SRC / "gv.c").read_text(encoding="utf-8")
    cf = (SRC / "camfollow.h").read_text(encoding="utf-8")
    cl = (SRC / "canvas_live.h").read_text(encoding="utf-8")
    assert "int gv_zfg_mbs(void) { return g_scan_mbs && !g_zfg_cam; }" in gv
    assert "if (g_gvscan && !g_scan_mbs && !g_cammv && __atomic_load_n(&g_mv_done" in gv
    i = cf.index("if (g_cammv && !g_zfg) {")
    assert "g_zfg = 1;" in cf[i:i + 300] and "g_zfg_cam = 1;" in cf[i:i + 300]
    assert "if (!gv_zfg_mbs()) zf[1] = 0u;" in cl, "depth_mbs must exit when gv_zfg_mbs is 0"
    assert "gv_cam_mv_capture(seq, camh) && zread" in cl
    print("C static: cam_mv arms the depth target without depth_fg, depth_mbs off (gv_zfg_mbs 0), kept after a give-up")


def main() -> None:
    part_a()
    part_b()
    part_c()
    print("test_camlive: OK")


if __name__ == "__main__":
    main()
