#!/usr/bin/env python3
"""camlive gate (CAMLIVE_CARBON.md): why the camera never got trusted on the console in night10 (wave7) and the fixes.

 A. camcb + V# 44-bit VA: cam_refind2 finds ViewProj at distinct offsets in T-1 and T (CUSA00207 +72/+104/+0xf0 dw),
    cam_refind_at finds ViewProj in a single SRT copy for cam_mv follow, and GNM V# word-1 bits 15:12 (MTYPE metadata,
    e.g. 0x3009... / 0x7008...) are masked to 44-bit GPU VA in pm4_vsharp_cb and cam_vsharp_cb.
 B. gvcam watch rotation + cam_mv stage priority: watched bindings without snapshot pairs rotate out after 4 probes
    (gvcam_note_unseen), and CPU-readable VS / PS bindings outrank CS TAA ties when GVCAM_SPLIT_ON() (g_cammv) is active.
 C. cam_mv without depth_fg: cam_mv arms g_zfg_cam while gv_zfg_mbs() stays 0 ("squares" off), gv_zfg_target stops on
    CF.dead, and probe_tick uses GVS_CAM_ONLY_US (2.5 s) instead of ZFG_REFRESH_US (120 s) until gvcam sees gameplay/CBs.
 D. pm4scan EUD cache overflow + partial-pass camera CBs: >32 shared EUD tables (PM4_CAM_TBL_EXT) and >210 shadow EUD
    tables saturating seen_tbl[256] before geometry-pass ring SRTs (CUSA00207: 0 ranked -> ranked 405/405 zdraws), plus
    part_ok >= 10% && >= 16 zdraws so CUSA05571's 14..18% vs:4 256B camera V# is ranked.
 E. SRT full-copy CPU snapshot + cam_mv SRT refind: gvcam_snap_cpu_slot keeps the full <= 2 KB SRT copy when vp_known==1
    (while CAM_KIND_VSHARP stays 64 B) so cam_refind2 reaches 30/30 across shifting SRT offsets, and gv_cam_mv_capture
    skips a CS slot for a trusted VS slot and tracks shifting SRT offsets via cam_refind_at.
 F. evpack 5.8 KB truncation fix: gvevpack.h passes rounds_done=0 on EVP_WAIT -> EVP_A before evp_open_part('A') maps
    g_evp_blk (so EVP_SUB_ROUNDS is not skipped), and evp_wants_scan() keeps gvp_scan active during g_cam_only_scan.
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
    /* single-copy SRT refind for cam_mv follow: picks world (+104) ahead of camera-relative (+0) */
    uint32_t oa = 0; uint8_t la = 9;
    ASSERT(cam_refind_at(w1, 256, 1.427989, 2.538648, zm, &oa, &la) && oa == 104 && la == 0);
    /* GNM V# word-1 bits 15:12 hold MTYPE metadata (0x3008... / 0x7008...): mask to 44-bit GPU VA */
    uint32_t vs[4] = { 0xc6c48710u, 0x00103008u, 26u, 0x00074facu };   /* stride=16, num_records=26 (416 B), MTYPE=3 */
    uint64_t vb1 = 0, vb2 = 0; uint32_t vsz1 = 0, vcp1 = 0, vsz2 = 0;
    ASSERT(cam_vsharp_cb(vs, &vb1, &vsz1, &vcp1) && vb1 == 0x08c6c48710ull && vsz1 == 416u && vcp1 == 416u);
    ASSERT(pm4_vsharp_cb(vs, &vb2, &vsz2) && vb2 == 0x08c6c48710ull && vsz2 == 416u);
    printf("A refind2 + refind_at + 44-bit V# VA: +72/+104 found (world first), MTYPE bits 15:12 stripped\n");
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
    /* With cam_mv (GVCAM_SPLIT_ON == 1), CPU-readable VS/PS bindings outrank CS TAA ties (120+25 > 140) */
    gvcam_cand_t cs_c, vs_c;
    memset(&cs_c, 0, sizeof(cs_c)); memset(&vs_c, 0, sizeof(vs_c));
    cs_c.used = 1; cs_c.stage = CAM_STAGE_CS; cs_c.flags = PM4_CAMF_CS | PM4_CAMF_SRT; cs_c.prefer_gpu = 1; cs_c.score = 140;
    vs_c.used = 1; vs_c.stage = CAM_STAGE_VS; vs_c.flags = PM4_CAMF_VS | PM4_CAMF_SRT; vs_c.prefer_gpu = 0; vs_c.score = 120;
    g_split_on = 0;
    ASSERT(gvcam_cand_prio(&cs_c) > gvcam_cand_prio(&vs_c));
    g_split_on = 1;
    ASSERT(gvcam_cand_prio(&vs_c) > gvcam_cand_prio(&cs_c));
    printf("B unseen rotation + cam_mv VS/PS priority: watched after %d probes (%u unseen checks), VS 120 beats CS 140\n",
           found, GCAM.unseen_checks);
    printf("DRIVER OK\n");
    return 0;
}
"""

D_MAIN = r"""
#define ASSERT(c) do { if (!(c)) { printf("ASSERT FAILED %d: %s\n", __LINE__, #c); exit(1); } } while (0)
#define PKT3(op, n, p) ((3u << 30) | (((uint32_t)(n) - 1u) << 16) | ((uint32_t)(op) << 8) | ((uint32_t)(p) & 1u))
static uint64_t g_rd[64][2]; static int g_nrd = 0;
static int rd_cb(const void *p, size_t n, void *u)
{
    (void)u; uint64_t a = (uint64_t)(uintptr_t)p;
    for (int i = 0; i < g_nrd; i++) if (a >= g_rd[i][0] && a + n <= g_rd[i][0] + g_rd[i][1]) return 1;
    return 0;
}
static uint64_t clk_cb(void *u) { (void)u; static uint64_t t = 100; return t += 1; }
static uint32_t *emit_z(uint32_t *p, uint64_t zb, uint32_t w, uint32_t h)
{
    uint32_t pitch_tm = w / 8u - 1u, height_tm = h / 8u - 1u, slice_tm = (w * h) / 64u - 1u;
    *p++ = PKT3(0x69, 2, 0); *p++ = CTX_DB_RENDER_CONTROL; *p++ = 0u;
    *p++ = PKT3(0x69, 2, 0); *p++ = CTX_PA_SC_SCREEN_SCISSOR_BR; *p++ = (h << 16) | w;
    *p++ = PKT3(0x69, 2, 0); *p++ = CTX_PA_SC_WINDOW_SCISSOR_BR; *p++ = (h << 16) | w;
    *p++ = PKT3(0x69, 2, 0); *p++ = CTX_PA_SC_GENERIC_SCISSOR_BR; *p++ = (h << 16) | w;
    *p++ = PKT3(0x69, 2, 0); *p++ = CTX_PA_SC_MODE_CNTL_0; *p++ = 0u;
    *p++ = PKT3(0x69, 2, 0); *p++ = CTX_CB_COLOR_CONTROL; *p++ = 0u;
    *p++ = PKT3(0x69, 2, 0); *p++ = CTX_CB_TARGET_MASK; *p++ = 0u;
    *p++ = PKT3(0x69, 2, 0); *p++ = CTX_DB_DEPTH_CONTROL; *p++ = (1u << 1) | (1u << 2) | (4u << 4);
    *p++ = PKT3(0x69, 10, 0); *p++ = CTX_DB_DEPTH_INFO;
    *p++ = 0u; *p++ = 3u | (6u << 20); *p++ = 0u;
    *p++ = (uint32_t)(zb >> 8); *p++ = 0u; *p++ = (uint32_t)(zb >> 8); *p++ = 0u;
    *p++ = pitch_tm | (height_tm << 11); *p++ = slice_tm;
    return p;
}
static uint32_t *emit_vs_ptr(uint32_t *p, uint32_t slot, uint64_t ptr)
{
    *p++ = PKT3(0x76, 3, 0); *p++ = SH_USER_DATA_VS_0 + slot;
    *p++ = (uint32_t)ptr; *p++ = (uint32_t)(ptr >> 32);
    return p;
}
static uint32_t *emit_vs_vsharp(uint32_t *p, uint32_t slot, uint64_t cb_va, uint32_t bytes)
{
    *p++ = PKT3(0x76, 5, 0); *p++ = SH_USER_DATA_VS_0 + slot;
    *p++ = (uint32_t)cb_va;
    *p++ = ((uint32_t)(cb_va >> 32) & 0xFFFu) | (16u << 16);
    *p++ = bytes / 16u;
    *p++ = (4u << 12) | (14u << 15);
    return p;
}
static uint32_t *emit_draw(uint32_t *p)
{
    *p++ = PKT3(0x2D, 2, 0); *p++ = 3u; *p++ = 0u;
    return p;
}
int main(void)
{
    /* Allocate aligned backing memory for EUD tables, camera CBs, and command buffer */
    uint8_t * raw_mem = (uint8_t *)malloc((4u << 20) + 256u);
    uint8_t * mem = (uint8_t *)(((uintptr_t)raw_mem + 255u) & ~(uintptr_t)255u);
    memset(mem, 0, 4u << 20);
    g_rd[0][0] = (uint64_t)(uintptr_t)mem; g_rd[0][1] = 4u << 20; g_nrd = 1;
    uint8_t *srt_pool = mem;                       /* 512 B * 1024 = 512 KB */
    uint8_t *cb_pool  = mem + (512u << 10);        /* 256 B camera V#s */
    uint32_t *dcb     = (uint32_t *)(mem + (1u << 20));

    /* Case 1 (CUSA00207 shape): 220 shadow draws on shadow Z (1024x1024) with 220 distinct EUD SRTs at VS ud=2,
       saturating both cam_tbl_ptr[32] and seen_tbl[256]; then 200 geometry draws on main Z (1920x1080) with fresh
       ring SRTs at VS ud=2 every draw. Before CAMLIVE: 0 geometry zdraws credited -> VS ud=2 SRT not ranked! */
    uint32_t *p = dcb;
    p = emit_z(p, 0x0890000000ull, 1024u, 1024u);
    for (uint32_t d = 0; d < 220u; d++) {
        uint64_t srt = (uint64_t)(uintptr_t)(srt_pool + d * 512u);
        p = emit_vs_ptr(p, 2u, srt);
        p = emit_draw(p);
    }
    p = emit_z(p, 0x08d05f0000ull, 1920u, 1080u);
    for (uint32_t d = 0; d < 200u; d++) {
        uint64_t srt = (uint64_t)(uintptr_t)(srt_pool + (300u + d) * 512u);
        p = emit_vs_ptr(p, 2u, srt);
        if (d < 30u) {   /* Case 2 (CUSA05571 shape): vs:4 256B camera V# bound on 30/200 (15%) of main-Z draws */
            uint64_t cb = (uint64_t)(uintptr_t)(cb_pool + 0u);
            p = emit_vs_vsharp(p, 4u, cb, 256u);
        } else {
            uint64_t cb_other = (uint64_t)(uintptr_t)(cb_pool + 512u);
            p = emit_vs_vsharp(p, 4u, cb_other, 512u);
        }
        p = emit_draw(p);
    }
    static pm4_frame_t f;
    memset(&f, 0, sizeof(f));
    f.mode = PM4_FULL; f.cam_on = 1; f.readable = rd_cb; f.clock = clk_cb; f.max_dwords = 1u << 20;
    pm4_frame_begin(&f);
    pm4_call_begin(&f);
    pm4_walk_entry(&f, dcb, (uint32_t)(p - dcb), 0);
    pm4_rank(&f, 1920u, 1080u);
    ASSERT(f.cam_main_ok && f.cam_main_zdraws == 200u);
    int got_srt = 0, got_vs4 = 0;
    for (uint32_t i = 0; i < f.ncam_cb; i++) {
        const pm4_cam_cb_t *c = &f.cam_cb[i];
        if ((c->flags & PM4_CAMF_SRT) && c->stage == 0u && c->ud_slot == 2u && c->zdraws == 200u) got_srt = 1;
        if ((c->flags & PM4_CAMF_VSHARP) && c->stage == 0u && c->ud_slot == 4u && c->bytes == 256u && c->zdraws == 30u) got_vs4 = 1;
    }
    ASSERT(got_srt && got_vs4);
    free(raw_mem);
    printf("D pm4scan: ring SRT after 220 shadow EUD tables credited 200/200 main-Z draws; 15%% (30/200) vs:4 256B V# ranked\n");
    printf("DRIVER OK\n");
    return 0;
}
"""

E_MAIN = CT.A_MAIN[:CT.A_MAIN.index("int main(void)")] + r"""
int main(void)
{
    static gvcam_cpu_t cpu_blk;
    static camfol_mem_t cfm_blk;
    memset(&cpu_blk, 0, sizeof(cpu_blk));
    memset(&cfm_blk, 0, sizeof(cfm_blk));
    memset(&GCAM, 0, sizeof(GCAM));
    memset(&CF, 0, sizeof(CF));
    g_gcc = &cpu_blk;
    g_cfm = &cfm_blk;
    g_cammv = 1;

    /* Prepare a 512B SRT buffer and a 512B V# buffer in readable host memory */
    static uint32_t srt_buf[128], vsh_buf[128];
    memset(srt_buf, 0, sizeof(srt_buf));
    memset(vsh_buf, 0, sizeof(vsh_buf));
    put_vp(srt_buf, 104, 1.427989, 2.538648, 0.25, 0, 0.05);   /* ViewProj moved from off_dw=72 to +104 in this SRT! */
    put_vp(vsh_buf, 16, 1.427989, 2.538648, 0.25, 0, 0.05);

    gvcam_plan_t pl;
    memset(&pl, 0, sizeof(pl));
    pl.nwatch = 2;
    /* Slot 0: CAM_KIND_SRT with vp_known=1 at old off_dw=72 -> must STILL copy full 512 B so cam_refind2 sees +104! */
    pl.watch[0].kind = CAM_KIND_SRT; pl.watch[0].stage = CAM_STAGE_VS;
    pl.vp_known[0] = 1; pl.off_dw[0] = 72; pl.prev_dw[0] = -1; pl.bytes[0] = 512;
    /* Slot 1: CAM_KIND_VSHARP with vp_known=1 at off_dw=16 -> keeps fast 64 B slice copy */
    pl.watch[1].kind = CAM_KIND_VSHARP; pl.watch[1].stage = CAM_STAGE_VS;
    pl.vp_known[1] = 1; pl.off_dw[1] = 16; pl.prev_dw[1] = -1; pl.bytes[1] = 512;

    GCAM.slot_nwatch[0][0] = 2;
    GCAM.slot_va[0][0][0] = (uint64_t)(uintptr_t)srt_buf; GCAM.slot_bytes[0][0][0] = 512;
    GCAM.slot_va[0][0][1] = (uint64_t)(uintptr_t)vsh_buf; GCAM.slot_bytes[0][0][1] = 512;
    gvcam_snap_cpu_slot(0, 0, &pl);
    ASSERT(GCAM.slot_cpu_copied[0][0][0] == 512u && GCAM.slot_cpu_bytes[0][0][0] == 512u);
    ASSERT(GCAM.slot_cpu_copied[0][0][1] == 64u);

    /* gv_cam_mv_capture: slot 0 is a trusted CS candidate, slot 1 is a trusted VS SRT candidate whose ViewProj
       shifts from +72 (frame 10) to +104 (frame 11). Must skip CS without dying and produce valid h[16]! */
    memset(&pl, 0, sizeof(pl));
    pl.nwatch = 2;
    pl.watch_idx[0] = 0; pl.vp_known[0] = 1; pl.flags[0] = PM4_CAMF_CS | PM4_CAMF_SRT;
    pl.watch[0].stage = CAM_STAGE_CS; pl.watch[0].kind = CAM_KIND_SRT; pl.prefer_gpu[0] = 1;
    GCAM.cand[0].used = 1; GCAM.cand[0].tr.trusted = 1;

    pl.watch_idx[1] = 1; pl.vp_known[1] = 1; pl.flags[1] = PM4_CAMF_VS | PM4_CAMF_SRT;
    pl.watch[1].stage = CAM_STAGE_VS; pl.watch[1].kind = CAM_KIND_SRT;
    pl.base[1] = (uint64_t)(uintptr_t)srt_buf; pl.bytes[1] = 512; pl.off_dw[1] = 72; pl.prev_dw[1] = -1;
    GCAM.cand[1].used = 1; GCAM.cand[1].tr.trusted = 1;
    GCAM.cand[1].fx = 1.427989f; GCAM.cand[1].fy = 2.538648f;

    cam_vp_t h0[CAM_MAX_HITS];
    int nh0 = cam_detect_vp(srt_buf, 128, h0, CAM_MAX_HITS);
    ASSERT(nh0 >= 1);
    GCAM.cand[1].zmode = h0[0].zmode;
    GCAM.trusted_any = 1;
    g_cam_plans[0] = pl; g_cam_plans[1] = pl; g_cam_plan_i = 0;

    memset(srt_buf, 0, sizeof(srt_buf));
    put_vp(srt_buf, 72, 1.427989, 2.538648, 0.20, 0, 0.05);    /* seq 10: ViewProj at +72 */
    float hom[16] = {0};
    ASSERT(!gv_cam_mv_capture(10u, hom) && !CF.dead && CF.ok == 1);   /* first frame primes CF.vp */
    memset(srt_buf, 0, sizeof(srt_buf));
    put_vp(srt_buf, 104, 1.427989, 2.538648, 0.25, 0, 0.05);   /* seq 11: ViewProj shifted to +104! */
    ASSERT(gv_cam_mv_capture(11u, hom) == 1 && !CF.dead && CF.used == 1);
    printf("E SRT full 512B CPU snapshot (V# stays 64B) + cam_mv skips CS slot and follows +72 -> +104 SRT shift\n");
    printf("DRIVER OK\n");
    return 0;
}
"""


def part_a() -> None:
    out = T.run_c("camlive_a", INC + '#include "pm4scan.h"\n#include "pm4scan.c"\n#include "camcb.c"\n' + A_MAIN)
    print([x for x in out.splitlines() if x.startswith("A ")][0])


def part_b() -> None:
    g = (SRC / "gvcam.h").read_text(encoding="utf-8")
    head = g[g.index("#define GVCAM_CTL_SZ"):g.index("static void gvcam_say(")]
    fns = "".join(T.cut_fn(g, h) for h in ("static void gvcam_plan_publish(", "static void gvcam_note_empty(",
                                            "static void gvcam_moved(", "static void gvcam_note_unseen(",
                                            "static int gvcam_cand_prio(", "static int gvcam_camz_age(",
                                            "static void gvcam_rebuild_watch(", "static void gvcam_scan("))
    drv = (INC + '#include "pm4scan.h"\n#include "pm4scan.c"\n#include "camcb.c"\n' + CT.B_PRE +
           "static int g_split_on = 0;\n#define GVCAM_SPLIT_ON() g_split_on\n" + head +
           "#define GVCAM_CAMZ_EXPIRE 3u\n#define GVCAM_UNSEEN_MAX 4u\n" + fns + B_MAIN)
    out = T.run_c("camlive_b", drv)
    print([x for x in out.splitlines() if x.startswith("B ")][0])


def part_c() -> None:
    gv = (SRC / "gv.c").read_text(encoding="utf-8")
    cf = (SRC / "camfollow.h").read_text(encoding="utf-8")
    cl = (SRC / "canvas_live.h").read_text(encoding="utf-8")
    assert "int gv_zfg_mbs(void) { return g_scan_mbs && !g_zfg_cam; }" in gv
    assert "if (g_gvscan && !g_scan_mbs && !g_cammv && __atomic_load_n(&g_mv_done" in gv
    assert "if (g_zfg_cam && CF.dead) return 0;" in gv
    assert "int cam_need = g_zfg_cam && g_camcb" in gv and "(g_cam_only_scan || cam_need) ? GVS_CAM_ONLY_US" in gv
    i = cf.index("if (g_cammv && !g_zfg) {")
    assert "g_zfg = 1;" in cf[i:i + 300] and "g_zfg_cam = 1;" in cf[i:i + 300]
    assert "if (!gv_zfg_mbs()) zf[1] = 0u;" in cl, "depth_mbs must exit when gv_zfg_mbs is 0"
    assert "gv_cam_mv_capture(seq, camh) && zread" in cl
    print("C cam_mv without depth_fg: depth_mbs off, CF.dead drops depth, cam_need avoids 120 s ZFG_REFRESH_US stall")


def part_d() -> None:
    out = T.run_c("camlive_d", INC + '#include "pm4scan.h"\n#include "pm4scan.c"\n' + D_MAIN)
    print([x for x in out.splitlines() if x.startswith("D ")][0])


def part_e() -> None:
    g = (SRC / "gvcam.h").read_text(encoding="utf-8")
    cf = (SRC / "camfollow.h").read_text(encoding="utf-8")
    head = g[g.index("#define GVCAM_CTL_SZ"):g.index("static void gvcam_say(")]
    snap_fn = T.cut_fn(g, "static void gvcam_snap_cpu_slot(")
    plan_rd = T.cut_fn(g, "static void gvcam_plan_read(")
    trk_fn = T.cut_fn(g, "static void gvcam_trk_pick(")
    cf_defs = cf[cf.index("#define CF_WALK_US"):cf.index("void gv_cam_mv_load(")]
    cf_fns = "".join(T.cut_fn(cf, h) for h in ("static void camfol_die(", "static int camfol_on(", "int gv_cam_mv_capture("))
    pre = r"""
#define PROT_CPU_READ 1u
#define MEM_WB_ONION  2u
static int g_cammv = 1, g_cammv_conf = 0, g_zfg = 1, g_zfg_cam = 1, g_scan_mbs = 0;
static uint32_t g_lock = 0;
static int mem_ok(uintptr_t a, size_t n, uint32_t flg) { (void)n; (void)flg; return a >= 0x10000u; }
static int pm4_readable(const void *p, size_t n, void *u) { (void)u; return mem_ok((uintptr_t)p, n, 0); }
static uint64_t pm4_clock(void *u) { (void)u; static uint64_t t = 10; return t++; }
static void lg(const char *fmt, ...) { (void)fmt; }
"""
    post = "static void gvcam_depth_snap(gvcam_zsnap_t *z) { memset(z, 0, sizeof(*z)); }\n"
    drv = (INC + '#include "pm4scan.h"\n#include "pm4scan.c"\n#include "camcb.c"\n' + CT.B_PRE + pre +
           head + post + plan_rd + trk_fn + snap_fn + cf_defs + cf_fns + E_MAIN)
    out = T.run_c("camlive_e", drv)
    print([x for x in out.splitlines() if x.startswith("E ")][0])


def part_f() -> None:
    ge = (SRC / "gvevpack.h").read_text(encoding="utf-8")
    gv = (SRC / "gv.c").read_text(encoding="utf-8")
    assert "static int evp_wants_scan(void)" in ge
    assert "if (!g_cam_only_scan || evp_wants_scan()) gvp_scan(f);" in gv
    # Compile the actual rounds_done expression from gvevpack.h against evpack.h and verify EVP_WAIT -> EVP_A
    rd_line = [ln.strip() for ln in ge.splitlines() if "in.rounds_done =" in ln][0]
    code = INC + '#include "evpack.h"\n' + f"""
#define ASSERT(c) do {{ if (!(c)) {{ printf("ASSERT FAILED %d: %s\\n", __LINE__, #c); exit(1); }} }} while (0)
typedef struct {{ int (*rounds_done)(void); }} fake_evo_t;
static int fake_rd(void) {{ return 0; }}
int main(void)
{{
    evp_t EVP; evp_in_t in;
    void *g_evp_blk = NULL;   /* NULL before evp_open_part('A') maps the writer block! */
    fake_evo_t evo = {{ fake_rd }}, *g_evo = &evo;
    evp_init(&EVP, 1, 0, 0);
    memset(&in, 0, sizeof(in));
    in.now = 5000000ull; in.gameplay = 1;
    {rd_line}
    uint32_t a = evp_step(&EVP, &in);
    ASSERT(a == (EVP_DO_OPEN_A | EVP_DO_ROUNDS) && EVP.st == EVP_A && EVP.sub == EVP_SUB_ROUNDS);
    printf("F evpack: EVP_WAIT -> EVP_A enters EVP_SUB_ROUNDS (no 5.8 KB skip), evp_wants_scan keeps gvp_scan live\\n");
    printf("DRIVER OK\\n");
    return 0;
}}
"""
    out = T.run_c("camlive_f", code)
    print([x for x in out.splitlines() if x.startswith("F ")][0])


def main() -> None:
    part_a()
    part_b()
    part_c()
    part_d()
    part_e()
    part_f()
    print("test_camlive: OK")


if __name__ == "__main__":
    main()
