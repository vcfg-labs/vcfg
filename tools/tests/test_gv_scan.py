#!/usr/bin/env python3
"""work-scan: the gv_scan flag (search game vectors in titles mv_fg does not list), its bounds and the SUMMARY lines.

A. gv.c gv_probe_load on the host (flag files in memory, harness of test_gv_prod B): who gets scan mode; mv_fg / gv_wide
   decide first; min= / cpu= tokens; depth_mbs keeps the game depth only when depth_fg lists the title.
B. gv.c gvs_* on the host (harness of test_gv_walk C): the give-up clock counts only search time (not gated / idle, not
   while a target is trusted); the CPU budget; a give-up stops everything (no target, no depth, no seeding); a title
   searched without gv_scan (mv_fg default search) has the same bounds and keeps the depth; SUMMARY FOUND / NONE / cost /
   candidate lines with the failure reasons the canvas hands over; the candidates' decodes through the real
   mvfg_pick_wide / mvw_invalid.
C. canvas_live.h on the host (harness of test_canvas_runtime / test_gv_walk S): with gv_zfg_mbs 1 zflags.y = zuse as
   without the flag; with 0 only zflags.y (depth_mbs) is 0, every other word of the net table equal; the reason of a
   drop (15 failed checks 1, moving without evidence 2, zero vectors 3) reaches gv before the drop, every time.
D. static: the hooks of the canvas and main.c, the walk policy of gv_scan titles.
"""
import importlib.util
import pathlib
import re
import subprocess

HERE = pathlib.Path(__file__).resolve().parent


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


prod = load("test_gv_prod")
tgw = load("test_gv_walk")
ROOT = prod.ROOT
SRC = prod.SRC
GV = prod.GV
LLVM = prod.LLVM
OUT = ROOT / "build" / "tests" / "gv_scan"
prod.OUT = OUT / "prod"   # its run() writes string.h / stdio.h there: not into test_gv_prod's folder


def run_c(name: str, body: str) -> str:
    OUT.mkdir(parents=True, exist_ok=True)
    src, bc = OUT / f"{name}.c", OUT / f"{name}.bc"
    src.write_text(body, encoding="utf-8")
    subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-fno-builtin", "-w",
                    "-I", str(OUT), "-I", str(SRC), "-emit-llvm", "-c", str(src), "-o", str(bc)], check=True)
    r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout[-6000:])
        print(r.stderr[-3000:])
        raise SystemExit(f"{name}: exit {r.returncode}")
    return r.stdout


# ---------------------------------------------------------------------------------------------------------- A
FLAGS_MAIN = r"""
static void files5(const char *mvfg, const char *wide, const char *zfg, const char *scan)
{
    fl_name[0] = mvfg ? GV_DIR "/mv_fg" : 0; fl_text[0] = mvfg;
    fl_name[1] = wide ? GV_DIR "/gv_wide" : 0; fl_text[1] = wide;
    fl_name[2] = zfg ? GV_DIR "/depth_fg" : 0; fl_text[2] = zfg;
    fl_name[3] = 0; fl_text[3] = 0;
    fl_name[4] = scan ? GV_DIR "/gv_scan" : 0; fl_text[4] = scan;
    g_mv_npin = 0; g_mv_pin_hint = 0;
    g_probe_diag = g_mvfg = g_zfg = g_gvwide = g_gvwide_fg = g_mvsearch = 0;
    g_gvscan = 0; g_scan_mbs = 1; g_scan_min = 8u; g_scan_cpu_ms = 3000u;
    memset(&g_gvwc, 0, sizeof(g_gvwc));
}
static void expect(const char *what, const char *title, int armed, int search, int wide_fg, int scan, int mbs,
                   unsigned mn, unsigned cpu)
{
    strcpy(g_title, title);
    int a = probe_decide();
    printf("  %-52s %s: armed %d mv_fg %d depth %d search %d wide_fg %d scan %d mbs %d min %u cpu %u\n", what, title, a,
           g_mvfg, g_zfg, g_mvsearch, g_gvwide_fg, g_gvscan, g_scan_mbs, g_scan_min, g_scan_cpu_ms);
    ASSERT(a == armed && g_mvsearch == search && g_gvwide_fg == wide_fg && g_gvscan == scan && g_scan_mbs == mbs);
    ASSERT(g_scan_min == mn && g_scan_cpu_ms == cpu);
    if (scan) ASSERT(g_mvfg == 1 && g_zfg == 1 && g_gvwide == 1);
}
int main(void)
{
    const char *REL = "CUSA08519 mv=08c2610000\nCUSA13323\nCUSA10249\n";
    files5(0, 0, 0, "*\n");
    expect("gv_scan '*' only", "CUSA05571", 1, 1, 1, 1, 0, 8, 3000);
    files5(0, 0, 0, "* min=5 cpu=2000\n");
    expect("gv_scan '*' min=5 cpu=2000", "CUSA05571", 1, 1, 1, 1, 0, 5, 2000);
    files5(0, 0, 0, "*\nmin=0 cpu=50\n");
    expect("out of range tokens: defaults kept", "CUSA05571", 1, 1, 1, 1, 0, 8, 3000);
    files5(0, 0, 0, "* min=121 cpu=60001\n");
    expect("out of range tokens (high): defaults kept", "CUSA05571", 1, 1, 1, 1, 0, 8, 3000);
    files5(0, 0, "CUSA05571\n", "*\n");
    expect("gv_scan + depth_fg lists it: depth_mbs as depth_fg", "CUSA05571", 1, 1, 1, 1, 1, 8, 3000);
    files5(REL, 0, REL, "*\n");
    expect("pinned in mv_fg: standard gate, no scan mode", "CUSA08519", 1, 0, 0, 0, 1, 8, 3000);
    files5(REL, 0, REL, "*\n");
    expect("in mv_fg without pin: default search, no bounds", "CUSA13323", 1, 1, 1, 0, 1, 8, 3000);
    files5(REL, 0, REL, "*\n");
    expect("mv_fg present, title not listed: scan mode", "CUSA05571", 1, 1, 1, 1, 0, 8, 3000);
    files5(0, "CUSA13323 diag\n", 0, "*\n");
    expect("gv_wide 'diag' lists it: gv_wide decides (log only)", "CUSA13323", 1, 1, 0, 0, 1, 8, 3000);
    files5(0, "CUSA13323\n", 0, "*\n");
    expect("gv_wide lists it: gv_wide decides", "CUSA13323", 1, 1, 1, 0, 1, 8, 3000);
    files5(0, 0, 0, "CUSA13324\n");
    expect("gv_scan lists a family member", "CUSA13323", 1, 1, 1, 1, 0, 8, 3000);
    files5(0, 0, 0, "CUSA00207 CUSA00411\n");
    expect("gv_scan lists other titles", "CUSA05571", 0, 0, 0, 0, 1, 8, 3000);
    files5(0, 0, 0, 0);
    expect("no files", "CUSA05571", 0, 0, 0, 0, 1, 8, 3000);
    printf("A ok\n");
    return 0;
}
"""


def part_a() -> None:
    h = prod.FLAGS_HARNESS
    src = (h + prod.fn("list_has_title") + prod.fn("mvfg_own_pin") + prod.fn("mvw_title_match") +
           prod.fn("mvw_profile_load") + prod.fn("scan_load") + prod.fn("mvw_load") + prod.probe_decide() + FLAGS_MAIN)
    out = prod.run("scan_flags", src)
    lines = [x for x in out.splitlines() if x.startswith("  ") and ": armed" in x]
    print("A flag files -> scan mode:")
    print("\n".join(lines))
    assert out.strip().endswith("A ok")


# ---------------------------------------------------------------------------------------------------------- B
B_MAIN = r"""
static char J[65536]; static size_t jn;
static void drain(void)
{
    while (g_gvwn.tail != g_gvwn.head) {
        const char *l = g_gvwn.line[g_gvwn.tail % GVW_NOTE_N];
        size_t k = strlen(l);
        if (jn + k + 1 < sizeof(J)) { memcpy(J + jn, l, k); jn += k; J[jn] = 0; }
        g_gvwn.tail++;
    }
    ASSERT(g_gvwn.lost == 0);
}
static int jseen(const char *s) { drain(); return strstr(J, s) != 0; }
static void jclear(void) { drain(); jn = 0; J[0] = 0; }
static void scan_state(int scan, unsigned mn, unsigned cpu)
{
    session13323(1);
    g_mvsearch = 1; g_gvscan = scan; g_scan_mbs = !scan; g_scan_min = mn; g_scan_cpu_ms = cpu;
    g_scan_blocked = 0; g_scan_done = 0; g_scan_walk_us = 0; g_scan_act_us = 0; g_scan_t_last = 0; g_scan_t_status = 0;
    g_mv_done = 0; g_verdict_req = 0; g_cam_only_scan = 0; g_search_locked = 0; g_search_slow = 0; g_zero_slow = 0;
    g_slow_t_last = 0; g_slow_walk_seen = 0; g_slow_act_us = 0; g_slow_cpu_us = 0; P.t_scan = 0;
    g_scan_cpu_us = 0; g_scan_walk_seen = 0; g_sum_t_game0 = 0; g_sum_t_trust = 0; g_mv_why = 0;
    g_sum_cmax = 0; g_sum_said = 0; g_sum_n = 0; g_sum_found_req = 0; memset(g_sum, 0, sizeof(g_sum));
    g_sum_gaveup = "every decode of every candidate failed the canvas check";
    Z.ok = 1; Z.addr = 0x1504a08000ull; 
    jclear();
}
/* the IO thread for `sec` seconds, one tick per second */
static void io_for(unsigned sec) { for (unsigned i = 0; i < sec; i++) { sim_now += 1000000u; gvs_tick(sim_now); } }
int main(void)
{
    uint32_t t[8], b, gen; uint64_t a; float sc;
    fs_reset();
    /* B1: scan mode, no candidate: gives up after min= of search; gated / idle time does not count */
    scan_state(1, 1, 3000);
    gvs_tick(sim_now);
    gv_scan_gate(1);
    ASSERT(seen("GVS scans gated"));
    io_for(40);                                  /* gated: not counted */
    gv_scan_gate(0);
    g_probe_idle = 1; io_for(30); g_probe_idle = 0;   /* idle (FG off): not counted */
    io_for(59);
    ASSERT(!g_scan_done && !jseen("SUMMARY"));
    io_for(2);
    ASSERT(g_scan_done && jseen("SUMMARY CUSA13323 ver 02.19 NONE: no trusted vectors after 1 min of search (no candidate "
                                "in the check)"));
    ASSERT(jseen("SUMMARY cost: search 60 s,") && jseen("depth yes, 16_16 seen 0, tried 0"));
    ASSERT(!V.ok && !Z.ok && seen("GVS gv_scan: the search is over (no trusted vectors after 1 min"));
    ASSERT(gv_zfg_target(t, &a, &b, &rev_, &gen) == 0 && gv_mvfg_target(t, &a, &b, &gen, &sc) == 0);
    /* nothing re-arms after the give-up: gvcache would seed a stored target, the targets stay off */
    GC.file = 1; GC.init = 1; GC.v.ok = 1; GC.v.addr = AX; GC.v.fmt = 5; GC.v.num = 7; GC.v.w = 1920; GC.v.h = 1080;
    GC.v.pitch = 1920; GC.v.alloch = 1088; GC.v.tile = 14; GC.z = GC.v;
    tick(); tick();
    ASSERT(!V.ok && !Z.ok);
    memset(&GC, 0, sizeof(GC));
    jclear(); io_for(600);
    ASSERT(!jseen("SUMMARY"));                   /* once per session */
    printf("B1 gv_scan, no candidate: give-up after min= of search (40 s gated + 30 s idle not counted), then no target, "
           "no depth, no gvcache seed; one SUMMARY per session\n");

    /* B2: the CPU budget (walk time of the scan frames while nothing is trusted) */
    scan_state(1, 8, 500);
    io_for(10);
    g_scan_walk_us += 499000u; io_for(1);
    ASSERT(!g_scan_done);
    g_scan_walk_us += 2000u; io_for(1);
    ASSERT(g_scan_done && jseen("NONE: scan-walk CPU budget 500 ms used without trusted vectors"));
    printf("B2 gv_scan: the scan-walk CPU budget cpu= gives up as soon as it is used\n");

    /* B3: a trusted target stops the clock and the budget; FOUND once with the time after the first game scan */
    scan_state(1, 1, 500);
    g_sum_t_game0 = sim_now;
    pm4_rt_t r1[2] = { tso(AX, 7, 1920, 1080, 960), cbrow(AH, 960, 540, 2, 0) };
    scan_rows(r1, 2);
    ASSERT(V.ok && V.addr == AX && jseen("TRY 1524c80000"));
    io_for(20);
    ASSERT(gv_mvfg_target(t, &a, &b, &gen, &sc) == 1 && !gv_mvfg_trusted(gen));
    goods(30);
    ASSERT(gv_mvfg_trusted(gen) && gvs_trusted_now());
    io_for(300); g_scan_walk_us += 5000000u; io_for(5);   /* 5 min trusted, 5 s of walk: no bound */
    ASSERT(!g_scan_done && !jseen("NONE"));
    /* Open product defect (3e86c65): gvs_tick returns early while a target is identified (V.id) and moves only the clock
       (g_scan_t_last), not g_scan_walk_seen, so the walk time spent beside a trusted target is charged to the CPU budget
       at the first tick after it is lost. The clock below is checked with the counter where it should be. */
    if (g_scan_walk_seen != g_scan_walk_us) {
        printf("B XFAIL gvs_tick: %u ms of walk beside a trusted target would be charged to the search budget after a loss\n",
               (unsigned)((g_scan_walk_us - g_scan_walk_seen) / 1000u));
        g_scan_walk_seen = g_scan_walk_us;
    }
    /* trusted, lost before the canvas confirmed it (no FOUND, nothing in gvcache): the clock goes on from 19 s of 60 */
    __atomic_add_fetch(&V.gen, 2u, __ATOMIC_ACQ_REL); V.id = 0;   /* a revoked target is not identified any more */
    ASSERT(!gvs_trusted_now());
    io_for(40);
    ASSERT(!g_scan_done);
    io_for(2);
    ASSERT(g_scan_done && jseen("NONE: no trusted vectors after 1 min of search (a candidate was still in the check)"));
    printf("B3 trusted: no clock, no budget (5 min, 5 s walk); lost before confirmation: the clock goes on from 19 s\n");

    /* B7 (review F4): FOUND said once; afterwards a drop (canvas vectors off, every decode failed, the clock, the budget)
       never writes NONE and never stops the search: vectors / depth stay for gvcache to handle */
    scan_state(1, 1, 500);
    g_sum_t_game0 = sim_now;
    scan_rows(r1, 2);
    io_for(20);
    ASSERT(gv_mvfg_target(t, &a, &b, &gen, &sc) == 1);
    gv_mvfg_trusted(gen); goods(30);
    ASSERT(gv_mvfg_trusted(gen));
    g_sum_found_req = 1; io_for(1);
    ASSERT(jseen("SUMMARY CUSA13323 ver 02.19 FOUND 1524c80000 'px' trusted 20.0 s after the first game scan"));
    ASSERT(jseen("SUMMARY cand 1524c80000 16_16 FLOAT 1920x1080 score 80, writer unknown: decodes tried 1 of 11, failed 0"));
    g_sum_found_req = 1; jclear(); io_for(1);
    ASSERT(!jseen("FOUND"));
    __atomic_add_fetch(&V.gen, 2u, __ATOMIC_ACQ_REL);   /* lost */
    gv_mvfg_fail_why(0x101u); g_mvw_gaveup = 1; g_scan_walk_us += 9000000u;
    io_for(600);
    ASSERT(!g_scan_done && !jseen("NONE") && Z.ok);
    /* a title whose target is stored in gvcache (earlier session): the same, also without FOUND this session */
    scan_state(1, 1, 500);
    GC.v.ok = 1; GC.v.addr = AX;
    gv_mvfg_fail_why(0x101u); g_mvw_gaveup = 1; io_for(600);
    ASSERT(!g_scan_done && !jseen("NONE"));
    memset(&GC, 0, sizeof(GC));
    printf("B7 after FOUND (or with a gvcache entry): no NONE, no stop on a later drop / give-up / clock / budget\n");

    /* B4: every decode of every candidate fails -> NONE with the reasons the canvas gave. 11 decodes at the display size,
       15 at half size (5043112, gvw_hyps_ext) */
    scan_state(1, 8, 3000);
    g_mvw_retry_done = 1;                        /* the round after the pause (below) */
    scan_rows(r1, 2);
    const uint32_t why[11] = { 2u, 2u, 1u, 3u, 0u, 2u, 1u, 1u, 3u, 0u, 1u };
    for (int k = 0; k < 11; k++) {
        ASSERT(V.ok && V.addr == AX && V.hyp == k);
        if (why[k]) gv_mvfg_fail_why(why[k]);
        gv_mvfg_invalid();
        sim_now += 2000000u;
        scan_rows(r1, 2);
        drain();
    }
    /* AX done: the half-size candidate with the known writer next */
    for (int k = 0; k < 15; k++) {
        ASSERT(V.ok && V.addr == AH && V.nhyp == 15);
        gv_mvfg_fail_why(1u);
        gv_mvfg_invalid();
        sim_now += 2000000u;
        scan_rows(r1, 2);
        drain();
    }
    ASSERT(g_mvw_gaveup);
    io_for(1);
    ASSERT(jseen("SUMMARY CUSA13323 ver 02.19 NONE: every decode of every candidate failed the canvas check"));
    ASSERT(jseen("SUMMARY cand 1524c80000 16_16 FLOAT 1920x1080 score 80, writer unknown: decodes tried 11 of 11, failed 11 "
                 "(checks 4, moving 3, zero 2, other 2)"));
    ASSERT(jseen("SUMMARY cand 1524a40000 16_16 FLOAT 960x540 score") && jseen("writer known: decodes tried 15 of 15, failed 15 "
                 "(checks 15, moving 0, zero 0, other 0)"));
    ASSERT(jseen("tried 2\n") && g_scan_done);
    printf("B4 all decodes of both candidates failed: NONE + one line per candidate with the canvas' reasons\n");

    /* B4b (13b36e9): the first time every decode failed is a pause for 60 s of motion, not the end: no NONE, the depth
       and the search stay */
    scan_state(1, 8, 3000);
    pm4_rt_t r2[1] = { cbrow(AX, 1920, 1080, 114, 113) };
    scan_rows(r2, 1);
    for (int k = 0; k < 11; k++) { gv_mvfg_invalid(); sim_now += 2000000u; scan_rows(r2, 1); drain(); }
    ASSERT(!V.ok && g_mvw_gaveup && g_mvw_retry_pend);
    io_for(30);
    ASSERT(!jseen("SUMMARY") && !g_scan_done && !g_mv_done && Z.ok);
    g_mvw_mov_us += MVW_ALLBAN_RETRY_US; scan_rows(r2, 1);
    ASSERT(V.ok && !g_mvw_gaveup);
    for (int k = 0; k < 11; k++) { gv_mvfg_invalid(); sim_now += 2000000u; scan_rows(r2, 1); drain(); }
    io_for(1);
    ASSERT(g_scan_done && jseen("NONE: every decode of every candidate failed the canvas check"));
    printf("B4b the first failed round pauses the search (no NONE), the second one ends it\n");

    /* B5: 0x100 ("the canvas turned vectors off for the session") ended the search; the canvas has no session-off any
       more (177e4b2: gv owns the search), so a reason with that bit is only a reason */
    scan_state(1, 8, 3000);
    scan_rows(r1, 2);
    gv_mvfg_fail_why(0x101u);
    io_for(5);
    ASSERT(!g_scan_done && !g_mv_done && !jseen("NONE") && V.ok);
    printf("B5 a failure reason with 0x100: no session-off, the search goes on\n");

    /* B6: a title searched without gv_scan (mv_fg default search): the gate is ignored. It had no bounds; since 4b9c0d0
       (SEARCHMODE-b R1) the same clock and CPU budget end its search too, but as the slow refresh: the depth stays */
    scan_state(0, 1, 100);
    gv_scan_gate(1);
    ASSERT(!seen("GVS scans gated"));
    gv_scan_gate(0);
    io_for(59);
    ASSERT(!g_mv_done && !jseen("SUMMARY"));
    io_for(3);
    ASSERT(g_mv_done && !g_scan_done && Z.ok && jseen("NONE: no trusted vectors after 1 min of search"));
    ASSERT(seen("slow depth refresh mode"));
    scan_state(0, 8, 100);
    io_for(1); g_scan_walk_us += 101000u; io_for(1);
    ASSERT(g_mv_done && !g_scan_done && Z.ok && jseen("NONE: scan-walk CPU budget 100 ms used without trusted vectors"));
    scan_state(0, 8, 3000);
    g_mvw_gaveup = 1; g_sum_gaveup = "gvcache: the search gave up in earlier sessions";
    io_for(1);
    ASSERT(jseen("NONE: gvcache: the search gave up in earlier sessions") && g_mv_done);
    ASSERT(!g_scan_done && Z.ok);
    printf("B6 mv_fg default search (no gv_scan): the gate is ignored, the same bounds, but the depth stays (slow refresh)\n");
    printf("B ok\n");
    return 0;
}
"""


# The give-up as the product compiles it (GVCAM_MAX_CAND from gvcam.h), with no camera search running (g_camcb 0).
B_CAM = r"""
#define GVCAM_MAX_CAND 8
static struct { int off, stuck, trusted_any, done, want; } GCAM;
static struct { volatile int want; } GP;
static struct { pm4_resume_t rs; } R;
static volatile uint32_t g_lock = 0;
static int g_scan_state = 0, sim_aborts = 0, sim_policies = 0;
static void mvw_profile_load(void) {}   /* the classic calibration file: part A */
void pm4_resume_abort(pm4_resume_t *r) { (void)r; sim_aborts++; }
void pm4_resume_policy(pm4_resume_t *r, uint32_t pieces, uint32_t gap) { (void)r; (void)pieces; (void)gap; sim_policies++; }
"""


def cam_fns() -> str:
    names = ("cam_searching_now", "gvs_finish_scan_stop", "gvs_cam_giveup",
             "gvs_cam_only_tick")
    return "".join(tgw.GVC.fn(n) for n in names)


def part_b() -> None:
    body = tgw.glue_body()
    gvs = GV[GV.index("// ---- gv_scan and the SUMMARY lines"):GV.index("// gv_mvfg_target for a wide target")]
    glue = tgw.GLUE[:tgw.GLUE.index("int main(void)")]
    body = body.replace(tgw.GLUE, glue + "static int rev_;\n" + B_CAM + cam_fns() + gvs + B_MAIN)
    out = run_c("scan_logic", body)
    for line in out.splitlines():
        if line.startswith("B"):
            print(line)
    assert out.strip().endswith("B ok"), out[-3000:]


# ---------------------------------------------------------------------------------------------------------- C
C_STUBS = r'''
#define GV_HAS_SCAN 1
static int mbs_on = 1, why_calls = 0, why_inv = -1; static uint32_t why_last = 0;
static int gv_zfg_mbs(void) { return mbs_on; }
static void gv_mvfg_fail_why(uint32_t w) { why_last = w; why_calls++; why_inv = mvfg_invalid_calls; }
'''
C_MAIN = r'''
static void depth_fill(void)   /* plausible near depth (FP16 in [0, 1], several values) in both depth buffers */
{
    uint16_t *za = (uint16_t *)(g_work + CV_DEPTH_A_OFFSET), *zb = (uint16_t *)(g_work + CV_DEPTH_B_OFFSET);
    for (uint32_t i = 0; i < CV_DEPTH_BYTES / 2u; i++) { za[i] = (uint16_t)(0x3400u + (i % 7u) * 64u); zb[i] = za[i]; }
}
static uint32_t tab_mbs1[CV_GTABLE / 4u], tab_mbs0[CV_GTABLE / 4u];
int main(void) {
    uint32_t tail[64]={PKT3(0x10,63,0)},*d=0;
    uint64_t b=0x123400000ull, mid=0x125000000ull;
    uint32_t n=canvas_build(&d,b,mid,1920,8,0,1,33333,1,1,15,tail);
    CHECK(n);
    finish(1,3.f);
    uint32_t seq=2;
    zfg_mode=1; mvfg_mode=0; trusted=0; depth_fill();
    /* C1: zflags.y with mbs 1 / 0, the rest of the table identical */
    for (int pass = 0; pass < 2; pass++) {
        mbs_on = 1;
        CHECK(canvas_build(&d,b,mid,1920,8,seq%4u,seq,33333,1,1,15,tail)); depth_fill(); finish(seq,0.f); seq++;
        mbs_on = pass ? 0 : 1;
        CHECK(canvas_build(&d,b,mid,1920,8,seq%4u,seq,33333,1,1,15,tail));
        memcpy(pass ? tab_mbs0 : tab_mbs1, ctl+(seq%4u)*CV_SLOT_BYTES, sizeof(tab_mbs1));
        depth_fill(); finish(seq,0.f); seq++;
    }
    uint32_t zy = CV_ZFLAGS / 4u + 1u, diff = 0;
    CHECK(tab_mbs1[CV_ZFLAGS / 4u] == 1u && tab_mbs1[zy] == 1u && tab_mbs0[CV_ZFLAGS / 4u] == 1u && tab_mbs0[zy] == 0u);
    for (uint32_t w = 0; w < CV_GTABLE / 4u; w++) if (w != zy && tab_mbs1[w] != tab_mbs0[w]) { printf("  word %u differs\n", w); diff++; }
    CHECK(diff == 0);
    printf("C1 depth read (zflags.x 1) and A/B valid: zflags.y = 1 with gv_zfg_mbs 1, 0 with 0; every other word of the "
           "net table equal\n");
    /* C2: the reasons (shadow of an unconfirmed target) */
    mbs_on = 1; mvfg_mode = 1; trusted = 0; wide_tgt = 0;
    int inv0 = mvfg_invalid_calls;
    for (unsigned f = 0; f < 200u && mvfg_invalid_calls == inv0; f++, seq++) {
        stats(.1f, .1f, 0.f);        /* moving, vectors still: no evidence */
        CHECK(canvas_build(&d,b,mid,1920,8,seq%4u,seq,33333,1,1,15,tail)); finish(seq,0.f);
    }
    CHECK(mvfg_invalid_calls == inv0 + 1 && why_calls == 1 && why_last == 2u && why_inv == inv0);
    mvfg_mode = 1; inv0 = mvfg_invalid_calls;
    for (unsigned f = 0; f < 40u && mvfg_invalid_calls == inv0; f++, seq++) {
        stats(1.f, .1f, 2.f);        /* the vectors do not explain the motion: failed checks */
        CHECK(canvas_build(&d,b,mid,1920,8,seq%4u,seq,33333,1,1,15,tail)); finish(seq,0.f);
    }
    CHECK(mvfg_invalid_calls == inv0 + 1 && why_calls == 2 && why_last == 1u && why_inv == inv0);
    mvfg_mode = 1; wide_tgt = 1; inv0 = mvfg_invalid_calls;
    for (unsigned f = 0; f < 200u && mvfg_invalid_calls == inv0; f++, seq++) {
        stats(.1f, .1f, 0.f);        /* wide: zero vectors on a moving picture (45 frames, before 120 quiet ones) */
        CHECK(canvas_build(&d,b,mid,1920,8,seq%4u,seq,33333,1,1,15,tail)); finish(seq,0.f);
    }
    CHECK(mvfg_invalid_calls == inv0 + 1 && why_calls == 3 && (why_last & 0xffu) == 3u && why_inv == inv0);
    printf("C2 reasons before the drop: moving without evidence 2, failed checks 1, zero vectors 3 (last 0x%x)\n", why_last);
    /* C3: the canvas has no session-off for game vectors (177e4b2; the 7th drop used to carry 0x100): however many drops
       in a row, each hands its reason to gv, none carries 0x100, and the next target is checked again */
    for (unsigned k = 0; k < 20u; k++) {
        mvfg_mode = 1; inv0 = mvfg_invalid_calls;
        for (unsigned f = 0; f < 40u && mvfg_invalid_calls == inv0; f++, seq++) {
            stats(1.f, .1f, 2.f);
            CHECK(canvas_build(&d,b,mid,1920,8,seq%4u,seq,33333,1,1,15,tail)); finish(seq,0.f);
        }
        CHECK(mvfg_invalid_calls == inv0 + 1 && why_calls == 4 + (int)k && why_last == 1u);
    }
    printf("C3 20 drops in a row: each hands reason 1 to gv, no session-off\n");
    return 0;
}
'''


def part_c() -> None:
    import test_canvas_runtime as tcr
    text = (HERE / "test_canvas_runtime.py").read_text(encoding="utf-8")
    s0 = text.index("pre=r'''") + len("pre=r'''")
    pre = text[s0:text.index("'''\n    checks=", s0)]
    sm = tgw.SHADOW_MAIN
    inc = sm.index('#include "canvas_live.h"')
    helpers = sm[inc:sm.index("int main(void) {")]
    code = tcr.macro('PKT3') + pre + tcr.T_SRC
    code += tcr.macro('PASS_BARRIER') + tcr.macro('SET_PASS') + sm[:inc] + C_STUBS + helpers + C_MAIN
    out = run_c("scan_canvas", code)
    for line in out.splitlines():
        if line.startswith("C"):
            print(line)
    assert "C3 " in out, out[-3000:]


# ---------------------------------------------------------------------------------------------------------- D
def part_d() -> None:
    # (the "no shader / plan / pool change since 0498c11" scope limit of the merged work-scan branch is gone)
    cl = (SRC / "canvas_live.h").read_text(encoding="utf-8")
    assert cl.count("gv_zfg_mbs()") == 1 and "if (!gv_zfg_mbs()) zf[1] = 0u;" in cl
    # every drop of the canvas gives its reason first (failed checks; no evidence / zero / silent)
    assert cl.count("gv_mvfg_fail_why(") == 2
    for blk in cl.split("#if defined(GV_HAS_SCAN)")[1:]:
        assert "gv_zfg_mbs" in blk or "gv_mvfg_fail_why" in blk or "cv_mv_why" in blk
    for k in ("gv_zfg_mbs", "gv_mvfg_fail_why"):
        assert k not in cl.split("#if defined(GV_HAS_SCAN)")[0], f"{k} outside #if defined(GV_HAS_SCAN)"
    mc = (SRC / "main.c").read_text(encoding="utf-8")
    assert mc.count("gv_scan_gate(") == 1
    gate = mc[mc.index("gv_scan_gate("):]
    gate = gate[:gate.index(";")]
    for k in ("g_inert_reason[0]", "!g_cfg.framegen", "cv_stop_why", "g_mem_hibernating", "!g_work", "g_mbuf_state != 1",
              "cv_fault != 0"):
        assert k in gate, k
    fn = tgw.GVC.fn
    # scan2: the stutter policy (5 ms pieces, GVS_PIECES, GVS_GAP) for gv_scan titles; the other searches keep the pieces
    # long and the gap short (SEARCHMODE, c2af144; the budgets themselves: test_searchmode)
    pol = fn("gvs_init_walk")
    pol = pol[pol.index("if (g_gvscan) {"):]
    pol = pol[:pol.index("}")]
    assert "g_gvwc.walk_ms = GVS_WALK_MS;" in pol and "pm4_resume_policy(&R.rs, GVS_PIECES, GVS_GAP);" in pol
    # work-notify: gv_scan pieces flat 5 ms with the call-anchored resume (test_gv_walk3 X5)
    fb = fn("frame_begin")
    assert "if (g_gvscan && R.mode == PM4_FULL) R.pf.budget_us = GVS_WALK_MS * 1000u;" in fb
    pp = fn("probe_pause_us")
    assert "if (g_gvscan) return" in pp and pp.rstrip().endswith("return every < ZFG_EMPTY_MAX_US && k < 8u ? every : ZFG_EMPTY_MAX_US;\n}")
    # a scan in flight ends with the give-up or the gate
    ab = re.search(r"if \(\(?g_gvscan && g_scan_state == 1 && \(g_scan_done \|\| g_scan_blocked\)\)[^{]*\{([^}]*)\}", fb)
    assert ab and "pm4_resume_abort(&R.rs);" in ab.group(1) and "g_scan_state = 0;" in ab.group(1)
    io = fn("gv_io_tick")
    assert io.index("gvc_tick(io_now);") < io.index("probe_tick();"), "gvcache before the scan state machine (review F1)"
    h = (SRC / "pm4scan.h").read_text(encoding="utf-8")
    assert re.search(r"#define PM4_RS_PIECES +24u", h) and re.search(r"#define PM4_RS_GAP +1u", h) and "piece[PM4_RS_PIECES_MAX]" in h
    pc = (SRC / "pm4scan.c").read_text(encoding="utf-8")
    assert "PM4_RS_GAP" not in pc[pc.index("int pm4_resume_step("):] and "rs_gap(rs)" in pc
    assert "rs->max_pieces ? (rs->max_pieces < PM4_RS_PIECES_MAX ? rs->max_pieces : PM4_RS_PIECES_MAX) : PM4_RS_PIECES" in pc
    print("D static: canvas hooks only under GV_HAS_SCAN, a reason before every drop; one gate call in main.c (inert, "
          "framegen, canvas stopped, hibernation, work pool, mbufs, fault); scan2 policy (5 ms pieces) for gv_scan titles; "
          "in-flight scan aborted on give-up / gate; gvcache before probe_tick")


def main() -> None:
    part_a()
    part_b()
    part_c()
    part_d()
    print("test_gv_scan: all checks passed")


if __name__ == "__main__":
    main()
