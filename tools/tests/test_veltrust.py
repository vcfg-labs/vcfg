#!/usr/bin/env python3
"""What has been proven is not forgotten for a scene that moves in another way (gv.h GV_HAS_HEAR).

The real gv.c (gvcache, gv_wide, gvfit) and canvas_live.h (build + harvest), as test_gvtrust.py, with stats frames that carry the own flow and the raw
values too, so the fit works. The same scenes run on a build without the rule (GV_HAS_HEAR undefined): there the replay loses target and record.
 1. The check windows of a console log (a boat on the open sea, a target that goes by its name, right decode): it is paused, comes back by itself, the record,
    the generation and the lock of the search stay, and no other target is tried. When the sea is over the vectors make the frame within a second.
 2. The next start begins on that sea: seeded, never dropped, nothing counted in the record, trusted when the picture allows it.
 3. Counter cases. A wrong decode that was never proven goes as fast as before. A proven one that becomes wrong for good goes, whatever the way: other
    units, values that have nothing to do with the motion, one value everywhere; twice, and the record is gone. A target known by an address whose
    memory is another one now goes as fast as before.
 4. Still water under a still camera, rain, a buffer without a word while the picture moves: no word against a proven one.
"""
import importlib.util
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE.parents[1] / "build" / "tests" / "veltrust"
spec = importlib.util.spec_from_file_location("test_keepvec", HERE / "test_keepvec.py")
KV = importlib.util.module_from_spec(spec)
spec.loader.exec_module(KV)

BODY = r"""
#ifdef GV_HAS_HEAR
#define NEW 1
#else
#define NEW 0
#endif
static uint32_t rs = 1;
static float rnd(void) { rs = rs * 1664525u + 1013904223u; return (float)(rs >> 8) / 16777216.f - .5f; }
/* GOOD: everything follows. SEA: 24 cells of water do not, the own flow does. STILL: nothing moves. LEAVES: the picture moves, the values stand still.
   RAIN: nobody explains it. NEG: the values have another sign. ODD: they have nothing to do with the motion. ONE: one value everywhere */
enum { GOOD, SEA, STILL, LEAVES, RAIN, NEG, ODD, ONE };
static float SX = 1920.f, SY = 1080.f;
static void frame(int kind)
{
    sim_now += 33333u;
    fill_plausible_depth();
    ASSERT(canvas_build(&dcb, B_ADDR, MID_ADDR, 1920, 8, seq % 4u, seq, 33333, 1, 1, 15, tail) > 0u);
    volatile uint64_t *t = (volatile uint64_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES + CV_STAMPS);
    for (unsigned i = 0; i <= CV_COUNT; i++) t[i] = 1000000ull * seq + 100u * i;
    t[CV_COUNT + 1u] = t[CV_WAIT_PASS] + 10u;
    float *st = (float *)(g_work + CV_GMV_STATS_OFFSET);
    memset(st, 0, CV_GMV_STATS_BYTES);
    const float cx = 40.f * rnd(), cy = 30.f * rnd();
    for (unsigned j = 0; j < 64u; j++) {
        const float mx = cx + 12.f * rnd(), my = cy + 10.f * rnd();
        const int water = kind == SEA && j % 8u < 3u, off = water || kind == RAIN || kind >= NEG;
        float *s = st + 4 * j, *f = st + 256 + 4 * j;
        s[0] = kind == STILL ? 0.f : water ? .30f : off || kind == LEAVES ? .12f : .02f; s[1] = kind == STILL ? 0.f : .10f; s[3] = .5f;
        s[2] = kind == STILL || kind == LEAVES ? .1f : 5.f;
        f[0] = mx + (water ? 30.f * rnd() : rnd()); f[1] = my + (water ? 30.f * rnd() : rnd());
        f[2] = kind == STILL || kind == LEAVES ? 0.f : kind == ODD ? .05f * rnd() : kind == ONE ? .01f : (kind == NEG ? -mx : mx) / SX;
        f[3] = kind == STILL || kind == LEAVES ? 0.f : kind == ODD ? .05f * rnd() : kind == ONE ? .01f : (kind == NEG ? -my : my) / SY;
        st[512 + 4 * j] = kind == RAIN ? .09f : .02f;
    }
    *(float *)(g_work + CV_RESET_OFFSET) = 0.f;
    *cv_label = seq;
    canvas_harvest();
    seq++;
    io_tick(); gvf_tick(); io_tick();
}
static void frames(int n, int kind) { while (n--) frame(kind); }
/* a window of the log: so many checks good, without evidence and failed, mixed */
static void window(int good, int none, int bad)
{
    int g = 0, b = 0, z = 0, n = good + none + bad;
    for (int i = 1; i <= n; i++) {
        if (g * n < good * i && g < good) { g++; frame(GOOD); }
        else if (b * n < bad * i && b < bad) { b++; frame(SEA); }
        else if (z < none) { z++; frame(STILL); }
        else if (g < good) { g++; frame(GOOD); }
        else { b++; frame(SEA); }
    }
}
#define NAME 0xe0000007300ull
#define REC(a, dec) "gvcache 2\ntitle CUSA13323\nver 02.19\nfails 0\nmv " a " fmt 5 num 7 w 1920 h 1080 pitch 1920 alloch 1088 tile 14 score 100 src CB dec " dec "\n" \
    "z 1504a08000 fmt 3 num 7 w 1920 h 1080 pitch 2048 alloch 1152 tile 0 zrev 1\n"
static void start(const char *rec)
{
    memset(&g_gvf_box, 0, sizeof(g_gvf_box)); g_gvf_bk = 0; g_gvf_bk_gen = ~0u; g_tr_hist = 0; g_tr_inf = 0; g_tr_inf0 = 0; g_gvc_vbad = 0; g_search_locked = 0;
#if NEW
    g_hear_gen = ~0u; g_hear_req = 0; g_gvf_say.gen = ~0u;
#endif
    g_uv_now = uv_here; g_uv_gone = 0; rs = 1; SX = 1920.f; SY = 1080.f;
    if (rec != fs_get(FCACHE)) { fs_reset(); if (rec) fs_put(FCACHE, rec); }
    reset_session("02.19", 0); io_tick(); arm_z_direct(); g_gvc_game_n++;
}
static int until_gone(int max, int kind) { const uint32_t g = V.gen; int n = 0; for (; n < max && V.ok && V.gen == g; n++) frame(kind); return n; }
/* trusted / paused windows of the log up to the first drop, then those of the second trial */
static const int sea[][3] = { { 13, 41, 3 }, { 11, 52, 8 }, { 16, 45, 13 }, { 1, 70, 5 }, { 17, 47, 9 }, { 7, 63, 5 }, { 7, 59, 10 }, { 13, 54, 7 }, { 3, 70, 2 }, { 3, 62, 7 },
    { 1, 72, 9 }, { 5, 64, 2 }, { 2, 67, 5 }, { 15, 50, 7 }, { 4, 63, 13 }, { 4, 49, 14 }, { 5, 65, 5 }, { 10, 56, 8 }, { 4, 59, 8 }, { 11, 56, 1 }, { 10, 52, 7 } };

int main(void)
{
    tail[0] = PKT3(0x10, 63, 0);
    const char *R = REC("e0000007300", "1920:1080:0:0 dn uv");

    /* 1 */
    start(R);
    ASSERT(V.ok && V.seeded == 1 && V.addr == NAME && gv_mvfg_known(V.gen) && !strcmp(V.dec.name, "uv"));
    frames(40, GOOD); ASSERT(gv_mvfg_trusted(V.gen) && V.id); g_search_locked = 1;
    const uint32_t gen = V.gen, scans = P.scans;
    int paused = 0, back = 0, lost = 0, was = 0, most = 0, now = 0;
    log_clear();
    for (int round = 0; round < 6; round++) for (unsigned w = 0; w < sizeof(sea) / sizeof(sea[0]); w++) {
        if (w == 8 && !round) cv_mv_id_good = cv_mv_id_bad = 0u;   /* as in the log: its count began here (33 good, 57 failed at the drop) */
        window(sea[w][0], sea[w][1], sea[w][2]);
        if (w == 14 && !round) ASSERT(!lost);
        if (w == 15 && !round) { ASSERT(seen(NEW ? "failed): paused, own flow" : "over 90 checks (good ")); printf("1 window 15: %.150s\n", strstr(logbuf, NEW ? "the picture moves in" : "identified game vectors incompat")); }
        lost += !(V.ok && V.gen == gen);
#if NEW
        if (cv_mv_hearing) paused++; if (was && !cv_mv_hearing) back++; was = (int)cv_mv_hearing; now = was ? now + 1 : 0; if (now > most) most = now;
#endif
        if (!NEW && lost) break;
    }
#if NEW
    printf("1 the sea of the log six times over (%u windows): lost %d, windows that end in a pause %d, came back %d, longest %d windows\n", 6u * (unsigned)(sizeof(sea) / sizeof(sea[0])), lost, paused, back, most);
    ASSERT(!lost && paused && back && most < 8 && gv_mvfg_trusted(V.gen) && V.addr == NAME && V.lost == 0u && P.scans == scans && !V.want_scan && !v_stale_now());
    ASSERT(GC.fails == 0u && fs_unlinks == 0 && strstr(fs_get(FCACHE), "mv e0000007300 ") && strstr(fs_get(FCACHE), "fails 0\n") && vn_ev_n[VN_LOST] == 0);
    ASSERT(seen("paused, own flow") && seen("explain the picture again") && !seen("own flow 4294967295"));
    { int n = 0; while (!cv_mv_hearing && n++ < 6000) frame(SEA); ASSERT(cv_mv_hearing); frames(300, SEA); ASSERT(cv_mv_hearing && V.gen == gen && g_gvf_say.gen == gen && g_gvf_seen > 100u);
      const uint32_t u = cv_mvn_used; n = 0; while (cv_mv_hearing && n++ < 100) frame(GOOD); frames(3, GOOD);
      printf("1 the sea is over: the vectors make the frame again after %d checks\n", n); ASSERT(n <= 16 && cv_mv_prev); (void)u; }
#else
    printf("1 without the rule: dropped, fails %u\n", GC.fails); ASSERT(lost && GC.fails == 1u && vn_ev_n[VN_LOST] == 1);
#endif

    /* 2 */
    start(R); { const uint32_t g0 = V.gen; int drops = 0;
        for (int i = 0; i < 3000; i++) { frame(i % 13 < 4 ? GOOD : i % 13 < 12 ? SEA : STILL); drops += !(V.ok && V.gen == g0); if (drops && !NEW) break; }
        if (NEW) { ASSERT(!drops && !gv_mvfg_trusted(V.gen) && GC.fails == 0u && fs_unlinks == 0 && strstr(fs_get(FCACHE), "fails 0\n")); int n = 0; while (!gv_mvfg_trusted(V.gen) && n < 200) { n++; frame(GOOD); }
            printf("2 a start on the sea: 3000 frames, kept, trusted %d checks behind it\n", n); ASSERT(n <= 40); }
        else { printf("2 without the rule: dropped, fails %u\n", GC.fails); ASSERT(drops && GC.fails == 1u); } }

    /* 3: never proven */
    start(NULL); g_mvc_n = 0; ASSERT(!V.ok);
    { pm4_uv_t d; (void)d; __atomic_add_fetch(&V.gen, 2u, __ATOMIC_ACQ_REL); memset(&V.d, 0, sizeof(V.d)); V.d.fmt = 5; V.d.num = 7; V.d.pitch = 1920; V.d.alloc_h = 1088; V.d.tile = 14; V.addr = NAME; V.w = 1920; V.h = 1080;
      V.wide = 1; V.weak = 1; V.hyp = 0; V.nhyp = 15; memset(&V.dec, 0, sizeof(V.dec)); V.dec.ax = 1920.f; V.dec.ay = 1080.f; strcpy(V.dec.name, "uv"); V.ok = 1; v_arm_state(0, 0); }
    { const int n = until_gone(2000, ODD); printf("3 never proven, wrong: out after %d frames\n", n); ASSERT(n <= 16); }

    /* 3: proven, and wrong for good from now on */
    static const char *how[] = { "another sign", "values without a sense", "one value everywhere" };
    for (int k = NEG; k <= ONE; k++) {
        start(R); frames(40, GOOD); ASSERT(gv_mvfg_trusted(V.gen)); g_search_locked = 1;
        const int n = until_gone(6000, k); const uint32_t f1 = GC.fails;
        printf("3 proven, then %s: out after %d frames, fails %u\n", how[k - NEG], n, f1);
        ASSERT(!(V.ok && V.addr == NAME) && n < 1200 && f1 == 1u && vn_ev_n[VN_LOST] == 1);
        g_search_locked = 0; sim_now += 61000000u; frame(k); ASSERT(V.ok && V.seeded == 2 && V.addr == NAME); g_gvc_game_n++;
        const int m = until_gone(6000, k); printf("  seeded again: out after %d, record %s\n", m, fs_get(FCACHE) ? "there" : "gone"); ASSERT(m < 1200 && !fs_get(FCACHE));
    }

    /* 3: by an address, and other values lie there now */
    for (int k = NEG; k <= ONE; k++) {
        start(REC("1524c80000", "1920:1080:0:0 dn uv")); ASSERT(V.ok && V.seeded == 1 && V.addr == AV_MAIN); frames(40, GOOD); ASSERT(gv_mvfg_trusted(V.gen));
        const int n = until_gone(6000, k); start(REC("1524c80000", "1920:1080:0:0 dn uv")); const int m = until_gone(6000, k);
        printf("3 by an address, then %s: out after %d frames; from the start of a session after %d\n", how[k - NEG], n, m); ASSERT(n <= 400 && m <= 40);
    }

    /* 4 */
    static const int quiet[3] = { LEAVES, STILL, RAIN };
    for (int k = 0; k < 3; k++) {
        start(R); { const uint32_t g0 = V.gen; frames(1500, quiet[k]); const int kept = V.ok && V.gen == g0 && GC.fails == 0u && V.addr == NAME; printf("4 a start, 1500 frames of kind %d: %s\n", quiet[k], kept ? "kept" : "dropped"); ASSERT(kept || !NEW); }
        if (!NEW) continue;
        frames(40, GOOD); ASSERT(gv_mvfg_trusted(V.gen)); { const uint32_t g0 = V.gen; frames(1500, quiet[k]); ASSERT(V.ok && V.gen == g0 && GC.fails == 0u); frames(20, GOOD); ASSERT(cv_mv_prev); }
    }
    printf("test_veltrust: %s\n", NEW ? "with the rule: OK" : "without it: loses the sea as in the log");
    return 0;
}
"""


def run(name: str, src: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    c, bc = OUT / f"{name}.c", OUT / f"{name}.bc"
    c.write_text(src, encoding="utf-8")
    subprocess.run([str(KV.LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O1", "-fno-builtin", "-w", "-I", str(KV.SRC),
                    "-emit-llvm", "-c", str(c), "-o", str(bc)], check=True)
    r = subprocess.run([str(KV.LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True, text=True)
    print(f"[{name}]\n{r.stdout}", end="")
    if r.returncode != 0:
        print(r.stderr[-3000:], file=sys.stderr)
        raise SystemExit(f"test_veltrust {name} failed with exit {r.returncode}")


def main() -> None:
    b, f = KV.between, KV.fn
    fg_tbl = KV.DESC[KV.DESC.index("static uint64_t g_scan_lin_lo"):KV.DESC.index("static inline void fill_pcopy8_table")]
    pre = KV.TEST_MAIN[:KV.TEST_MAIN.index("int main(void)")]
    code = (KV.macro("PKT3") + KV.HARNESS + fg_tbl + KV.macro("PASS_BARRIER") + KV.macro("SET_PASS") + b("#define PD_SLOTS", "// descriptors (same encodings") +
            b("#define PD_DIR", "static const char *pdz_name") + f("mk_t_target") + f("mv_score") + f("mv_collect") + b("// ---- gv_wide: IO thread", "// ---- gv_wide end") +
            f("mvfg_pick") + f("mvw_target") + b("// ---- depth_fg:", "void gv_scan_gate") + b("int gv_mvfg_target(", "int gv_scan_only_on(") +
            b("// ---- gvcache: IO thread", "// ---- gvcache end") + b("// ---- depthfix:", "// ---- depthfix end") + pre + BODY)
    assert '#include "gv.h"\n' in code
    run("rule", code)
    run("without", code.replace('#include "gv.h"\n', '#include "gv.h"\n#undef GV_HAS_HEAR\n', 1))
    print("test_veltrust: ALL PASSED")


if __name__ == "__main__":
    main()
