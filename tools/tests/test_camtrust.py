#!/usr/bin/env python3
"""camtrust gate (CAMTRUST_OPUS.md): the live camera search reaches the binding that holds the ViewProj.

 A. camcb.c: binding keys, the ban list (empty checks counted across pool evictions, banned at 4, forget on a hit,
    replacement when full), cam_pick_hit (a world matrix before a camera-relative one, scene Z mode first),
    cam_refind (the matrix moved inside a per-shader buffer: same intrinsics at one offset of both copies; another FOV,
    a matrix in one copy only -> not found).
 B. The real gvcam_scan / gvcam_rebuild_watch / gvcam_cand_prio / gvcam_note_empty from gvcam.h on the wave4-wave6 shape
    of CUSA05571: every scan ranks 16 bindings, the pool holds 8, gvcam watches 4, the ViewProj sits in the 10th ranked
    binding. Each probe gives the watched bindings without a ViewProj an empty check. The camera binding must be watched
    within 12 probes and stay in the pool (before: the 8-entry pool was refilled by every scan, the empties of an evicted
    binding were lost, the same 4 bindings without a camera kept the slots: 'no ViewProj in the watched CBs', dead 0).
    All bindings banned -> the ban list is cleared, scanning goes on.
"""
import importlib.util
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("test_cam_cb", HERE / "test_cam_cb.py")
T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(T)
SRC = T.SRC
INC = "#include <stdint.h>\n#include <stdio.h>\n#include <stdlib.h>\n#include <string.h>\n"

A_MAIN = r"""
#define ASSERT(c) do { if (!(c)) { printf("ASSERT FAILED %d: %s\n", __LINE__, #c); exit(1); } } while (0)
static void put_vp(uint32_t *w, uint32_t off, double fx, double fy, double yaw, int camrel, double near_)
{
    double cy = cos(yaw), sy = sin(yaw);
    double V[16] = { cy, 0, -sy, 0,  0, 1, 0, 0,  sy, 0, cy, 0,  0, 0, 0, 1 };
    if (!camrel) { V[3] = -12.5; V[7] = -3.25; V[11] = 40.0; }
    double P[16] = { fx, 0, 0, 0,  0, fy, 0, 0,  0, 0, 0, near_,  0, 0, 1, 0 };
    for (int i = 0; i < 4; i++)
        for (int j = 0; j < 4; j++) {
            double s = 0; for (int k = 0; k < 4; k++) s += P[i * 4 + k] * V[k * 4 + j];
            float f = (float)s; memcpy(&w[off + i * 4 + j], &f, 4);
        }
}
int main(void)
{
    /* keys */
    uint32_t k1 = cam_bind_key(0, 0, 4, 0xFFFF, 784), k2 = cam_bind_key(0, 0, 4, 0xFFFF, 256), k3 = cam_bind_key(2, 1, 2, 0xFFFF, 512);
    ASSERT(k1 != k2 && k1 != k3 && k2 != k3 && cam_bind_key(0, 0, 4, 28, 256) != k2);
    /* ban list */
    static cam_ban_t b;
    memset(&b, 0, sizeof(b));
    ASSERT(cam_ban_add(&b, k1, 3) == 3 && !cam_ban_is(&b, k1));
    ASSERT(cam_ban_add(&b, k1, 1) == 4 && cam_ban_is(&b, k1) && !cam_ban_is(&b, k2));
    cam_ban_forget(&b, k1);
    ASSERT(!cam_ban_is(&b, k1) && b.n == 0);
    for (uint32_t i = 0; i < CAM_BAN_MAX; i++) cam_ban_add(&b, 1000u + i, i < 5u ? 1u : 6u);
    ASSERT(b.n == CAM_BAN_MAX);
    cam_ban_add(&b, k3, 4);           /* full: replaces one of the weakest (1 empty), keeps the banned ones */
    ASSERT(b.n == CAM_BAN_MAX && cam_ban_is(&b, k3) && cam_ban_is(&b, 1031u));
    cam_ban_clear(&b);
    ASSERT(b.n == 0 && b.clears == 1 && !cam_ban_is(&b, k3));
    /* pick: world before camera-relative (00207: +0x0 world, +0x1b0 camrel in other dispatches) */
    static uint32_t w0[256], w1[256];
    memset(w0, 0, sizeof(w0)); memset(w1, 0, sizeof(w1));
    put_vp(w1, 0, 1.427989, 2.538648, 0.3, 1, 0.05);
    put_vp(w1, 108, 1.427989, 2.538648, 0.3, 0, 0.05);
    cam_vp_t hits[CAM_MAX_HITS];
    int nh = cam_detect_vp(w1, 256, hits, CAM_MAX_HITS);
    ASSERT(nh >= 2);
    int best = cam_pick_hit(hits, nh, 1);
    ASSERT(hits[best].off_dw == 108 && !hits[best].cam_rel);
    /* refind: the matrix moved to +108 in both copies */
    memset(w0, 0, sizeof(w0)); memset(w1, 0, sizeof(w1));
    put_vp(w0, 108, 1.427989, 2.538648, 0.30, 0, 0.05);
    put_vp(w1, 108, 1.427989, 2.538648, 0.32, 0, 0.05);
    uint32_t off = 0; uint8_t lay = 9;
    ASSERT(cam_refind(w0, 256, w1, 256, 1.427989, 2.538648, hits[best].zmode, &off, &lay) && off == 108 && lay == 0);
    ASSERT(!cam_refind(w0, 256, w1, 256, 0.974278, 1.732050, hits[best].zmode, &off, &lay));   /* another camera FOV */
    memset(w0, 0, sizeof(w0));
    ASSERT(!cam_refind(w0, 256, w1, 256, 1.427989, 2.538648, hits[best].zmode, &off, &lay));   /* only in one copy */
    printf("A keys, ban list (4 empties, forget, full, clear), world before camera-relative, refind of a moved matrix: OK\n");
    printf("DRIVER OK\n");
    return 0;
}
"""

B_PRE = r"""
#define ASSERT(c) do { if (!(c)) { printf("ASSERT FAILED %d: %s\n", __LINE__, #c); exit(1); } } while (0)
#define GVW_GAME_DRAWS 128u
static uint64_t sceKernelGetProcessTime(void) { static uint64_t t = 1000; return t += 33333; }
static int g_scan_only = 0, g_scan_done = 0, g_camcb = 1;
static char said[64][300]; static int nsaid = 0;
static void gvcam_say(const char *s) { if (nsaid < 64) { strncpy(said[nsaid], s, 299); nsaid++; } }
static int gvcam_active(void) { return 1; }
"""

B_MAIN = r"""
#define NB 16
#define CAMB 9       /* the binding with the ViewProj: 10th ranked */
static pm4_frame_t f;
static void make_scan(int rot)
{
    memset(&f, 0, sizeof(f));
    f.draws = 1195; f.cam_main_ok = 0;
    for (int i = 0; i < NB; i++) {
        int k = (i + rot) % NB;                       /* the ranking order varies scan to scan, the set does not */
        pm4_cam_cb_t *c = &f.cam_cb[i];
        c->base = 0x0201a00000ull + 0x1000u * (uint64_t)k + (uint64_t)(rot & 7) * 0x40u;   /* ring addresses */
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
static int run(int scans, int probes_per_scan)
{
    memset(&GCAM, 0, sizeof(GCAM));
    int probes = 0;
    for (int s = 0; s < scans; s++) {
        make_scan(s * 3);
        gvcam_scan(&f, (uint32_t)s + 11u);
        for (int p = 0; p < probes_per_scan; p++) {
            probes++;
            if (watched_cam()) return probes;
            const gvcam_plan_t *pl = &g_cam_plans[g_cam_plan_i];
            int idx[PM4_MAX_CAM_WATCH], nw = pl->nwatch;
            for (int w = 0; w < nw; w++) idx[w] = pl->watch_idx[w];
            for (int w = 0; w < nw; w++) gvcam_note_empty(&GCAM.cand[idx[w]]);   /* no ViewProj in the copies */
            gvcam_rebuild_watch();
        }
    }
    return -1;
}
int main(void)
{
    {   /* review C1: a moved matrix restarts the good-check count of an untrusted candidate */
        static gvcam_cand_t c;
        memset(&c, 0, sizeof(c));
        c.off_dw = 0; c.layout = 0; c.tr.good = 12; c.tr.bad = 2;
        gvcam_moved(&c, 0, 0);                       /* same place: the count stays */
        ASSERT(c.tr.good == 12 && c.prev_dw == -1);
        gvcam_moved(&c, 108, 0);                     /* another offset: from 0 */
        ASSERT(c.off_dw == 108 && c.tr.good == 0 && c.tr.bad == 0);
        c.tr.good = 30; c.tr.trusted = 1;
        gvcam_moved(&c, 4, 1);                       /* trusted: keeps 30/30 (the canvas check judges every frame) */
        ASSERT(c.off_dw == 4 && c.layout == 1 && c.tr.good == 30);
        printf("B moved matrix: an untrusted count restarts at another offset, kept at the same one / when trusted\n");
    }
    int n = run(20, 2);   /* wave6b CUSA05571: a scan every 2.5 s, a probe every ~1 s */
    ASSERT(n > 0 && n <= 12);
    int dead = 0;
    for (int i = 0; i < GCAM.ncand; i++) dead += GCAM.cand[i].dead;
    printf("B CUSA05571 shape (16 ranked, pool 8, watch 4, camera binding 10th): watched after %d probes, banned %u, "
           "dead in pool %d\n", n, GCAM.ban.n, dead);
    /* every binding without a camera: banned, then the list is cleared and scanning goes on */
    memset(&GCAM, 0, sizeof(GCAM));
    for (int s = 0; s < 40; s++) {
        make_scan(s);
        gvcam_scan(&f, (uint32_t)s + 11u);
        const gvcam_plan_t *pl = &g_cam_plans[g_cam_plan_i];
        int idx[PM4_MAX_CAM_WATCH], nw = pl->nwatch;
        for (int w = 0; w < nw; w++) idx[w] = pl->watch_idx[w];
        for (int w = 0; w < nw; w++) if (GCAM.cand[idx[w]].tbl_dw != CAMB || 1) gvcam_note_empty(&GCAM.cand[idx[w]]);
        gvcam_rebuild_watch();
    }
    ASSERT(GCAM.ban.clears >= 1);
    int cleared = 0;
    for (int i = 0; i < nsaid; i++) cleared |= strstr(said[i], "ban list cleared") != 0;
    ASSERT(cleared && GCAM.ncand > 0);
    printf("B no binding holds a camera: ban list cleared %u times, the search goes on\n", GCAM.ban.clears);
    printf("DRIVER OK\n");
    return 0;
}
"""


def part_a() -> None:
    out = T.run_c("camtrust_a", INC + "#include <math.h>\n#include \"camcb.c\"\n" + A_MAIN)
    print([x for x in out.splitlines() if x.startswith("A ")][0])


def part_b() -> None:
    g = (SRC / "gvcam.h").read_text(encoding="utf-8")
    head = g[g.index("#define GVCAM_CTL_SZ"):g.index("static void gvcam_say(")]
    fns = "".join(T.cut_fn(g, h) for h in ("static void gvcam_plan_publish(", "static void gvcam_note_empty(", "static void gvcam_moved(",
                                            "static int gvcam_cand_prio(", "static int gvcam_camz_age(",
                                            "static void gvcam_rebuild_watch(", "static void gvcam_scan("))
    drv = (INC + '#include "pm4scan.h"\n#include "pm4scan.c"\n#include "camcb.c"\n' + B_PRE + head +
           "#define GVCAM_CAMZ_EXPIRE 3u\n" + fns + B_MAIN)
    out = T.run_c("camtrust_b", drv)
    for x in out.splitlines():
        if x.startswith("B "):
            print(x)


def main() -> None:
    part_a()
    part_b()
    print("test_camtrust: OK")


if __name__ == "__main__":
    main()
