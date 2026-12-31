#!/usr/bin/env python3
"""Whose turn is it? The first search of a title with a named integer velocity beside a by-address target full of other data (CUSA08609, 308 s to the trust).

The real gv.c (gv_wide, gvfit) and canvas_live.h as in test_veltrust.py. The stats of a frame follow from the decode in the check: the raw values of the target
that is in it, the motion of the picture, and what the decode makes of the two.
 1. The sequence of the log: a picture that stands, a menu whose picture moves while the integer target rests on 32767 / 32768, then driving. The integer keeps
    its first decode through the menu, the other one gives way after 120 frames of motion (60 with cells that are no number), and the vectors are trusted within
    seconds of the drive, wherever the menu has left the trial. Copies with the old limit, or the old order, take their minutes.
 2. No more risk than before: ids or masks in an integer target are never trusted and no decode of theirs is taken; the right by-address target beside such an
    integer one is trusted as fast as with the code before (the same number of frames in the copies).
 3. canvas_mv_raw_silent by the kind of number: two steps are rest, 8 cells elsewhere are motion, FLOAT has its old limit.
"""
import importlib.util
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("test_veltrust", HERE / "test_veltrust.py")
VT = importlib.util.module_from_spec(spec)
spec.loader.exec_module(VT)
VT.OUT = HERE.parents[1] / "build" / "tests" / "velturn"
KV = VT.KV

BODY = r"""
static uint32_t rs = 1;
static float rnd(void) { rs = rs * 1664525u + 1013904223u; return (float)(rs >> 8) / 16777216.f - .5f; }
#define GARB 0x08d6fe0000ull
#define NAME UV_NAMEF(3u, 4u, 5u)
enum { STANDS, MENU, DRIVE };
static int g_ids, g_right, g_nan;      /* the integer target holds ids; the by-address one holds the velocity ('uv'); cells that are no number */
static float q16(float v) { return (float)(int)(v * 65535.f + .5f) / 65535.f; }
static void raw_of(int phase, uint32_t j, float mx, float my, float *x, float *y)
{
    if (uv_is(V.addr)) {
        if (g_ids) { *x = q16((float)(j * 7u % 5u) * .1f); *y = q16((float)(j % 3u) * .2f); return; }
        if (phase == DRIVE) { *x = q16((32767.f + 32768.f * mx / 1920.f) / 65535.f); *y = q16((32767.f + 32768.f * my / 1080.f) / 65535.f); return; }
        *x = (j & 1u ? 32768.f : 32767.f) / 65535.f; *y = (j & 2u ? 32768.f : 32767.f) / 65535.f; return;
    }
    if (g_right) { *x = phase == DRIVE ? mx / 1920.f : 0.f; *y = phase == DRIVE ? my / 1080.f : 0.f; return; }
    *x = 3000.f * rnd(); *y = 2.f * rnd();
    if (g_nan && (rs >> 9) % 60u == 0u) *x = __builtin_nanf("");
}
static void frame(int phase)
{
    sim_now += 33333u;
    fill_plausible_depth();
    ASSERT(canvas_build(&dcb, B_ADDR, MID_ADDR, 1920, 8, seq % 4u, seq, 33333, 1, 1, 15, tail) > 0u);
    volatile uint64_t *t = (volatile uint64_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES + CV_STAMPS);
    for (unsigned i = 0; i <= CV_COUNT; i++) t[i] = 1000000ull * seq + 100u * i;
    t[CV_COUNT + 1u] = t[CV_WAIT_PASS] + 10u;
    float *st = (float *)(g_work + CV_GMV_STATS_OFFSET);
    memset(st, 0, CV_GMV_STATS_BYTES);
    const float cx = 50.f * rnd(), cy = 20.f * rnd();
    for (uint32_t j = 0; j < 64u && V.ok; j++) {
        const int still = phase == STANDS || j % 8u < 3u;
        const float mx = still ? 0.f : cx + 14.f * rnd(), my = still ? 0.f : cy + 10.f * rnd();
        float x, y; raw_of(phase, j, mx, my, &x, &y);
        float vx = V.dec.ax * x + V.dec.bx, vy = V.dec.ay * y + V.dec.by;
        if (!(vx == vx)) vx = 0.f;
        float dx = vx - mx, dy = vy - my, m = vx * vx + vy * vy, *s = st + 4 * j, *f = st + 256 + 4 * j;
        if (m > 250.f * 250.f) { m = 0.f; dx = mx; dy = my; }       /* the canvas leaves such a cell without a vector */
        const float d2 = dx * dx + dy * dy;
        s[1] = still ? .004f : .10f; s[0] = still ? .004f : d2 < 2.f ? .02f : .11f; s[2] = m < .25f ? .1f : m < 9.f ? 2.f : 9.f; s[3] = still ? .9f : .5f;
        f[0] = mx + .5f * rnd(); f[1] = my + .5f * rnd(); f[2] = x; f[3] = y; st[512 + 4 * j] = still ? .004f : .02f;
    }
    *(float *)(g_work + CV_RESET_OFFSET) = 0.f;
    *cv_label = seq;
    canvas_harvest();
    seq++;
    mvinv_tick();
    if (__atomic_load_n(&g_mvw_next_req, __ATOMIC_ACQUIRE) || g_mvw_repick) { g_mvw_repick = 0; mvfg_pick(); }
    gvf_tick(); (void)mvw_all_banned_retry_tick();
    if (seq % 60u == 0u) mvfg_pick();      /* a scan */
}
static void cand(uint64_t base, uint32_t num, int score, int taa)
{
    mv_cand_t *c = &g_mvc[g_mvc_n++]; memset(c, 0, sizeof(*c));
    c->base = base; c->d.fmt = 5; c->d.num = num; c->d.pitch = 1920; c->d.alloc_h = 1088; c->d.tile = 14; c->cap = c->d; c->w = 1920; c->h = 1080;
    c->draws = c->zdraws = c->wdraws = 400; c->fdraws = 2000; c->slots = 8; c->seen = 5; c->samp_ps = 1; c->samp_cs = 9; c->flags = PM4RT_SAMPLED; c->score = score; c->taa = (uint32_t)taa;
}
static void start(int named, int addr)
{
    fs_reset(); memset(&g_gvf_box, 0, sizeof(g_gvf_box)); g_gvf_bk = 0; g_gvf_bk_gen = ~0u; g_tr_hist = 0; g_tr_inf = g_tr_inf0 = 0; g_gvc_vbad = 0; g_search_locked = 0; g_mvw_retry_pend = g_mvw_retry_done = 0; g_mvw_mov_us = 0;
    memset(g_v4_dead, 0, sizeof(g_v4_dead)); g_uv_fails = 0; g_uv_now = uv_here; g_uv_gone = 0; g_gvwide_ext = 1; rs = 1; g_ids = g_right = g_nan = 0;
    reset_session("02.19", 0); arm_z_direct(); g_gvc_game_n++;
    if (addr) cand(GARB, 7u, 1000, 0);
    if (named) cand(NAME, 4u, 40, UV_TAA);
    mvfg_pick();
}
static int until_trust(int phase, int max) { int n = 0; for (; n < max; n++) { if (V.ok && gv_mvfg_trusted(V.gen)) return n; frame(phase); } return -1; }
static void frames(int n, int phase) { while (n--) frame(phase); }

int main(void)
{
    tail[0] = PKT3(0x10, 63, 0);
    /* 1 */
    int worst = 0;
    for (int nan = 0; nan < 2; nan++) for (int menu = 0; menu <= 1200; menu += 75) {
        start(1, 1); g_nan = nan; ASSERT(V.ok && V.addr == GARB);
        frames(300, STANDS); frames(menu, MENU);
        ASSERT(!OLD ? mvw_hyp(NAME) == 0 && !g_mvw_gaveup && g_mvc_n == 2 : 1);
        const int n = until_trust(DRIVE, 12000);
        if (OLD) { if (n < 0 || n > worst) worst = n < 0 ? 12000 : n; continue; }
        if (n < 0 || n > 450 || V.addr != NAME || strcmp(V.dec.name, "i-uv")) { printf("menu %d nan %d: %d frames, %s of %llx\n", menu, nan, n, V.dec.name, (unsigned long long)V.addr); exit(1); }
        if (n > worst) worst = n;
    }
    printf("1 trusted at the latest %d frames (%.1f s) behind the start of the drive\n", worst, worst / 30.);
    if (OLD) ASSERT(worst > (OLD == 2 ? 200 : 900));
    /* the integer one alone: the menu does not end it */
    start(1, 0); frames(1500, MENU); { const int n = until_trust(DRIVE, 3000); printf("1 alone, 50 s of menu: %d frames\n", n); ASSERT(OLD || (n >= 10 && n <= 24));   /* 10 sure ones, the fit speaks strongly */ }
    /* 2 */
    for (int addr = 0; addr < 2; addr++) { start(1, addr); g_ids = 1; const int n = until_trust(DRIVE, 6000); ASSERT(n < 0); }
    start(1, 1); g_ids = 1; g_right = 1; { const int n = until_trust(DRIVE, 6000); printf("2 the right one is by address, ids beside it: %d frames, '%s'\n", n, V.dec.name); ASSERT(n > 0 && n < 200 && V.addr == GARB && !strcmp(V.dec.name, "uv")); }
    start(1, 1); g_ids = 1; g_right = 1; frames(900, MENU); { const int n = until_trust(DRIVE, 6000); printf("2 the same behind 30 s of menu: %d frames\n", n); ASSERT(n > 0 && n < 400 && V.addr == GARB); }
#if !OLD
    /* 3 */
    static float st[768]; float *f = st + 258;
    #define FILL(a, b) do { for (int j = 0; j < 64; j++) { f[4 * j] = (j & 1 ? (a) : (b)); f[4 * j + 1] = (j & 2 ? (a) : (b)); } } while (0)
    FILL(32767.f / 65535.f, 32768.f / 65535.f); ASSERT(canvas_mv_raw_silent(st, 32u) && canvas_mv_raw_silent(st, 64u) && !canvas_mv_raw_silent(st, 0u));
    FILL(0.f, 4.f / 65535.f); ASSERT(!canvas_mv_raw_silent(st, 32u) && canvas_mv_raw_silent(st, 64u)); FILL(0.f, 3.f / 32767.f); ASSERT(!canvas_mv_raw_silent(st, 64u));
    FILL(.5f, .5f); ASSERT(canvas_mv_raw_silent(st, 0u)); for (int j = 0; j < 7; j++) f[4 * j] = .6f; ASSERT(canvas_mv_raw_silent(st, 32u) && !canvas_mv_raw_silent(st, 0u)); f[28] = .6f; ASSERT(!canvas_mv_raw_silent(st, 32u));
    { uint64_t a; uint32_t t[8], b, g; float s; start(1, 0); ASSERT(gv_mvfg_target(t, &a, &b, &g, &s) && (gv_mvfg_wide_strict() & 96) == 32); start(0, 1); ASSERT(gv_mvfg_target(t, &a, &b, &g, &s) && !(gv_mvfg_wide_strict() & 96)); }
#endif
    printf("test_velturn: %s\n", OLD ? "the old way takes its minutes" : "OK");
    return 0;
}
"""


def main() -> None:
    b, f = KV.between, KV.fn
    fg_tbl = KV.DESC[KV.DESC.index("static uint64_t g_scan_lin_lo"):KV.DESC.index("static inline void fill_pcopy8_table")]
    pre = KV.TEST_MAIN[:KV.TEST_MAIN.index("int main(void)")]
    code = (KV.macro("PKT3") + KV.HARNESS + fg_tbl + KV.macro("PASS_BARRIER") + KV.macro("SET_PASS") + b("#define PD_SLOTS", "// descriptors (same encodings") +
            b("#define PD_DIR", "static const char *pdz_name") + f("mk_t_target") + f("mv_score") + f("mv_collect") + b("// ---- gv_wide: IO thread", "// ---- gv_wide end") +
            f("mvfg_pick") + f("mvw_target") + b("// ---- depth_fg:", "void gv_scan_gate") + b("int gv_mvfg_target(", "int gv_scan_only_on(") +
            b("// ---- gvcache: IO thread", "// ---- gvcache end") + b("// ---- depthfix:", "// ---- depthfix end") + pre + "#define OLD @OLD@\n" + BODY)
    VT.run("turn", code.replace("@OLD@", "0"))
    canvas = '#include "canvas_live.h"\n'
    assert code.count(canvas) == 1
    limit = (KV.SRC / "canvas_live.h").read_text(encoding="utf-8")
    call = "canvas_mv_raw_silent(mst, cv_mv_wpstrict & 96u)"
    assert limit.count(call) == 1
    order = "mvw_banned(g_mvc[k].base, now) != 1) { (void)mvw_unpause(g_mvc[k].base); other = 1; }"
    assert code.count(order) == 1
    VT.OUT.mkdir(parents=True, exist_ok=True)
    (VT.OUT / "canvas_old.h").write_text(limit.replace(call, "canvas_mv_raw_silent(mst, 0u)"), encoding="utf-8")
    VT.run("old_limit", code.replace("@OLD@", "1").replace(canvas, '#include "canvas_old.h"\n'))
    VT.run("old_order", code.replace("@OLD@", "2").replace(order, "!mvw_banned(g_mvc[k].base, now)) other = 1;"))
    print("test_velturn: ALL PASSED")


if __name__ == "__main__":
    main()
