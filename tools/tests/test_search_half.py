#!/usr/bin/env python3
"""A search that has only seen the front of the frame does not decide (CUSA10213: 120 s and longer without another look at the frame).

A. pm4scan.c, a frame whose list is cut into linked buffers of its own length in every frame. A scan goes on in a later frame at the place where it
   stopped. The first buffer of that frame was a quarter shorter, the scaled place of its link fell inside the link, and the scan ended as 'no progress'
   although the piece had cost nothing. Now the link is followed. A scene that has gone still ends it.
B. The real gv.c (gv_wide, gvfit) and canvas_live.h, as test_velturn.py. The scans of the log: the first is cut short and knows a normals target of the
   G-buffer alone, a later one reads the frame to its end and finds the 16_16 FLOAT target drawn last.
   1. the old way: six decodes of the wrong one, the give-up, two minutes to the next scan. Now: scanned on, and the wrong one steps aside as soon as the fit
      has 120 frames of motion.
   2. a frame that no scan gets through does not keep the search open: after GVS_CUT_MAX scans the give-up comes as before.
   3. the right target in the cut scan is trusted in as many frames as before.
   4. a candidate found while the others wait for their retry round is tried at once; a refuted target that is alone asks for a scan.
   5. two wrong ones in front of a velocity at half the size (what the raw values in the profiles of CUSA10213 show) take 120 frames of motion each.
"""
import importlib.util
import pathlib

HERE = pathlib.Path(__file__).resolve().parent


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


W4 = load("test_gv_walk4")
W4.tgw.OUT = W4.tgw.OUT.with_name("search_half")
TT = load("test_velturn")
KV, VT = TT.KV, TT.VT
VT.OUT = HERE.parents[1] / "build" / "tests" / "search_half"

A_BODY = r"""
/* one list in linked buffers: colour target k is drawn in block k of 10 draws; buffer 0 holds first draws, the others 60 */
#define NB 24
static uint32_t B[NB][8192], bn[NB]; static int nb, gone;
static void build_chain(uint32_t ndraw, uint32_t first)
{
    uint32_t d = 0; nb = 0;
    while (d < ndraw) {
        uint32_t end = nb ? d + 60u : first; if (end > ndraw) end = ndraw;
        ncmd = 0;
        for (int fresh = 1; d < end; d++, fresh = 0) {
            if (fresh || d % 10u == 0u) { bind_db(Z, 1); bind_cb((gone ? 0x1700000000ull : 0x1600000000ull) + ((uint64_t)(d / 10u) << 24), 5, 7, 1088); }
            nop(); nop(); draw();
        }
        memcpy(B[nb], cmd, ncmd * 4u); bn[nb++] = ncmd;
    }
    for (int k = 0; k + 1 < nb; k++) {
        const uint64_t a = (uint64_t)(uintptr_t)B[k + 1]; uint32_t *l = B[k] + bn[k];
        l[0] = 0xC0023F00u; l[1] = (uint32_t)a; l[2] = (uint32_t)(a >> 32); l[3] = (1u << 20) | (bn[k + 1] + (k + 2 < nb ? 4u : 0u));
        bn[k] += 4u;
    }
}
static pm4_frame_t f, acc;
static uint64_t dwclock(void *u) { (void)u; return clk++ + f.dwords / 4u; }   /* reading the list is what costs */
/* first[]: draws in the first buffer, frame by frame. Returns the end of the scan */
static int scan_chain(const uint32_t *first, int nf, uint32_t budget, int *pieces, int gone_at)
{
    pm4_resume_t rs; memset(&rs, 0, sizeof(rs)); memset(&f, 0, sizeof(f));
    pm4_resume_policy(&rs, 64, 1); pm4_resume_policy_x(&rs, 1, 1, 1); pm4_resume_policy_j(&rs, 1);
    for (*pieces = 0; *pieces < 100;) {
        gone = gone_at && *pieces >= gone_at;
        build_chain(gone ? 40u : 600u, first[*pieces % nf]);
        frame(&f, budget); f.clock = dwclock; f.budget_fine = 1; pm4_resume_arm(&rs, &f); pm4_frame_begin(&f); pm4_call_begin(&f);
        pm4_walk_entry(&f, B[0], bn[0], 0); ++*pieces;
        if (pm4_resume_step(&rs, &f, &acc)) return rs.result;
    }
    return -1;
}
int main(void)
{
    static const char *res[] = { "ONE", "DONE", "LIMIT", "STUCK", "CHANGED", "OTHER" };
    static const uint32_t cuts[4][3] = { { 60, 60, 60 }, { 60, 40, 60 }, { 60, 20, 50 }, { 80, 30, 55 } };
    int bad = 0, n;
    RD(B, sizeof(B));
    for (int c = 0; c < 4; c++) for (uint32_t us = 200; us <= 800; us += 150) {
        const int r = scan_chain(cuts[c], 3, us, &n, 0); uint32_t got = 0;
        for (uint32_t k = 0; k < 60u; k++) got += row(&acc, 0x1600000000ull + ((uint64_t)k << 24), 5) != NULL;
        const int last = row(&acc, 0x1600000000ull + (59ull << 24), 5) != NULL;
        printf("A first buffer %u %u %u draws, %u us a piece: %s, %d pieces, %u of 60 targets, the last one %s\n", cuts[c][0], cuts[c][1], cuts[c][2], us, res[r], n, got, last ? "seen" : "NOT SEEN");
        bad += r == PM4_RS_STUCK || (c < 2 && (r != PM4_RS_DONE || !last));   /* buffers of another length altogether: another frame, as before */
    }
    printf("BAD %d\n", bad);
    if (!OLD) { const int r = scan_chain(cuts[0], 3, 200, &n, 4); printf("A another scene from piece 4 on: %s, %d pieces, %u draws\n", res[r], n, acc.draws); ASSERT(r == PM4_RS_DONE || r == PM4_RS_ONE || r == PM4_RS_CHANGED); ASSERT(n < 12 && acc.draws == 40u); }
    return 0;
}
"""


B_BODY = r"""
#define NORM 0x08c7d58000ull
#define VELO 0x08ca778000ull
static uint64_t t_scan; static int nscan, whole_at, right_early, no_velo;
static void obs(uint64_t base, uint32_t num, int score)
{
    for (int k = 0; k < g_mvc_n; k++) if (g_mvc[k].base == base) { g_mvc[k].scan = P.scans; return; }
    cand(base, num, score, 0);
}
/* probe_tick: when, probe_scan: what */
static void scan(void)
{
    P.scans++; nscan++; t_scan = sim_now;
    const int whole = whole_at && nscan >= whole_at;
#if !OLD
    if (whole) g_seen_whole++; else g_seen_cut++;
#endif
    if (right_early) obs(VELO, 7u, 80); else obs(NORM, 0u, 85);
    if (whole && !no_velo) obs(VELO, 7u, 80);
    mvfg_pick();
}
static void step(int phase)
{
    frame(phase);
    int due = (!V.ok || (V.want_scan && !V.id)) && !g_mvw_gaveup;
#if !OLD
    due |= v_half() && !g_mvw_gaveup;
#endif
    if (!V.id && sim_now - t_scan > (due ? 2000000u : 120000000u)) scan();
}
static void begin(int whole, int right, int none)
{
    start(0, 0); nscan = 0; whole_at = whole; right_early = right; no_velo = none; g_mvw_dead_gvc = 0; g_mvw_ndead = 0; g_mvw_gaveup = 0; g_mvw_lent = 0;
#if !OLD
    g_seen_whole = g_seen_cut = 0; g_put_off = 0;
#endif
    scan();
}
static int trust(int phase, int max) { int n = 0; for (; n < max; n++) { if (V.ok && gv_mvfg_trusted(V.gen)) return n; step(phase); } return -1; }

int main(void)
{
    tail[0] = PKT3(0x10, 63, 0);
    /* 1 */
    int worst = 0;
    for (int w = 2; w <= 8; w += 2) for (int stand = 0; stand <= 600; stand += 200) {
        begin(w, 0, 0); ASSERT(V.ok && V.addr == NORM);
        for (int i = 0; i < stand; i++) step(STANDS);
        const int n = trust(DRIVE, 12000);
        ASSERT(OLD || (n > 0 && V.addr == VELO && !strcmp(V.dec.name, "uv")));
        if (n < 0 || n > worst) worst = n < 0 ? 12000 : n;
        if (stand == 0) printf("1 the whole frame read by scan %d: %s after %d frames (%.0f s), %d scans\n", w, n < 0 ? "NOT trusted" : "trusted", n < 0 ? 12000 : n, (n < 0 ? 12000 : n) / 30., nscan);
    }
    if (OLD) ASSERT(worst > 1800); else ASSERT(worst < 700);
    /* 2 */
    begin(0, 0, 0); int n = 0;
    for (; n < 12000 && !g_mvw_gaveup; n++) step(DRIVE);
    printf("2 no scan gets through: the give-up after %d frames (%.0f s), %d scans\n", n, n / 30., nscan);
    ASSERT(g_mvw_gaveup && g_mvw_retry_pend && n < 2400);
    /* 3 */
    begin(0, 1, 0); n = trust(DRIVE, 3000); printf("3 the right one in a cut scan: %d frames, %d scans\n", n, nscan); ASSERT(n > 0 && n <= 60 && V.addr == VELO);
    begin(0, 1, 0); for (int i = 0; i < 300; i++) step(STANDS); n = trust(DRIVE, 3000); ASSERT(n > 0 && n <= 60);
#if !OLD
    /* 4 */
    begin(1, 0, 1); for (n = 0; n < 12000 && !g_mvw_gaveup; n++) step(DRIVE);
    printf("4 a whole frame without it: the give-up after %d frames, %d scans\n", n, nscan); ASSERT(g_mvw_gaveup && nscan >= 3 && n < 2400);
    const uint64_t mov0 = g_mvw_retry_mov0;
    for (int i = 0; i < 90; i++) step(DRIVE);
    ASSERT(g_mvw_gaveup && !V.ok); obs(VELO, 7u, 80); mvfg_pick(); ASSERT(V.ok && V.addr == VELO && !g_mvw_gaveup && g_mvw_retry_pend && g_mvw_retry_mov0 == mov0);
    n = trust(DRIVE, 600); printf("4 found in the pause: trusted after %d frames\n", n); ASSERT(n > 0);
    /* 5: three in a whole frame, as the raw values of the targets say: normals, a FLOAT one that goes by its name (first, and no velocity), the velocity at half the size */
    begin(1, 0, 1); g_mvc_n = 0; V.ok = 0; obs(NORM, 0u, 985); obs(0x08d6650000ull, 7u, 70); g_mvc[1].w = 960; g_mvc[1].h = 540; g_mvc[1].d.pitch = g_mvc[1].cap.pitch = 1024;
    cand(UV_NAMEF(1u, 7u, 5u), 7u, 40, UV_TAA); mvfg_pick(); ASSERT(V.addr == UV_NAMEF(1u, 7u, 5u)); whole_at = 1000;
    n = trust(DRIVE, 6000); printf("5 normals, a named FLOAT one and the velocity at 960x540: trusted after %d frames (%.0f s), '%s'\n", n, n / 30., V.dec.name);
    ASSERT(n > 0 && n < 900 && V.addr == 0x08d6650000ull && !strcmp(V.dec.name, "uv"));
#endif
    printf("test_search_half: %s\n", OLD ? "the old way takes its minutes" : "OK");
    return 0;
}
"""


def swap(code: str, old: str, new: str) -> str:
    assert code.count(old) == 1, (code.count(old), old)
    return code.replace(old, new)


def part_a() -> None:
    pre = W4.tgw.PM4[:W4.tgw.PM4.index("/* a resumable scan as gv.c runs it")]
    out = W4.tgw.run("pm4_chain", pre + "#define OLD 0\n" + A_BODY)
    print(out, end="")
    assert "BAD 0\n" in out
    src = swap((W4.tgw.SRC / "pm4scan.c").read_text(encoding="utf-8"), "at = deep ? 0u : from < ndw", "at = from < ndw")
    src = swap(src, "if (at == ~0u) at = pm4_sync_level(dcb, ndw, f->rs_jdoff, f->rs_jesz, f->rs_jd_stk > 0u);", "")
    W4.tgw.OUT.mkdir(parents=True, exist_ok=True)
    (W4.tgw.OUT / "pm4scan_old.c").write_text(src, encoding="utf-8")
    out = W4.tgw.run("pm4_chain_old", swap(pre, '#include "pm4scan.c"', '#include "pm4scan_old.c"') + "#define OLD 1\n" + A_BODY)
    assert "STUCK" in out and "NOT SEEN" in out, out
    print("A a copy that looks for the place in the first buffer: " + str(out.count("STUCK")) + " of 20 scans end as 'no progress'")


def part_b() -> None:
    b, f = KV.between, KV.fn
    fg_tbl = KV.DESC[KV.DESC.index("static uint64_t g_scan_lin_lo"):KV.DESC.index("static inline void fill_pcopy8_table")]
    pre = KV.TEST_MAIN[:KV.TEST_MAIN.index("int main(void)")]
    body = TT.BODY[:TT.BODY.index("static int until_trust(")]
    body = swap(body, "    if (seq % 60u == 0u) mvfg_pick();      /* a scan */\n", "")
    body = swap(body, "    if (uv_is(V.addr)) {\n", "    if (V.addr == 0x08c7d58000ull) { *x = .5f + rnd(); *y = .5f + rnd(); return; }\n    if (V.addr == UV_NAMEF(1u, 7u, 5u)) { *x = .3f + .5f * rnd(); *y = .02f * rnd(); return; }\n    g_right = 1;\n    if (uv_is(V.addr)) {\n")
    code = (KV.macro("PKT3") + KV.HARNESS + fg_tbl + KV.macro("PASS_BARRIER") + KV.macro("SET_PASS") + b("#define PD_SLOTS", "// descriptors (same encodings") +
            b("#define PD_DIR", "static const char *pdz_name") + f("mk_t_target") + f("mv_score") + f("mv_collect") + b("// ---- gv_wide: IO thread", "// ---- gv_wide end") +
            f("mvfg_pick") + f("mvw_target") + b("// ---- depth_fg:", "void gv_scan_gate") + b("int gv_mvfg_target(", "int gv_scan_only_on(") +
            b("// ---- gvcache: IO thread", "// ---- gvcache end") + b("// ---- depthfix:", "// ---- depthfix end") + pre + "#define OLD @OLD@\n" + body + B_BODY)
    VT.run("half", code.replace("@OLD@", "0"))
    old = swap(code, "static int search_half(void) { return ", "static int search_half(void) { return 0 && ")
    old = swap(old, "if (!other) { V.want_scan = 1; return 0; }", "if (!other) return 0;")
    VT.run("half_old", old.replace("@OLD@", "1"))


def part_static() -> None:
    gv = KV.GV if hasattr(KV, "GV") else (KV.SRC / "gv.c").read_text(encoding="utf-8")
    t = gv[gv.index("const int half = v_half();"):]
    t = t[:t.index("uint64_t small_pause")]
    assert "if (half) want = 1;" in t and "(V.want_scan || half)" in t and "&& !g_mvw_gaveup" in t
    s = gv[gv.index("    scene_note(f);\n") if "\r" not in gv else gv.index("    scene_note(f);"):]
    assert s.index("g_seen_whole++") < s.index("mv_collect(f)")
    print("C gv.c: probe_tick and probe_scan as part B plays them")


def main() -> None:
    part_a()
    part_b()
    part_static()
    print("test_search_half: OK")


if __name__ == "__main__":
    main()
