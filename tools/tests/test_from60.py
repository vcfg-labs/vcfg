#!/usr/bin/env python3
"""FROM60 (classic/source/from60.h, flag file LOG_DIR/from60, off without it): a game whose menu makes 60 and that plays at 35 to 51 fps.

The real code in a loop of rate windows of 0.5 s: lock60_sync, the rate part of main.c's tick (frame-120 detection, free60_rest, fg60, the rate class, the
late start, from60_tick), cls60_tick, the late set-up with its strike file and the set-up at frame 120, in the harness of test_late60.py. A model game makes
its own rate; with pairs 30, with the free way what the cadence rig gave for such a game (test_free60.py is about the free way itself).
No memory for the second buffer, so pairs:
 1. play at 44: without the file nothing for the whole start, with it pairs after 8 s, and they stay
 2. a game of 60 whose menu, loads and cuts are slow for less than 8 s: nothing, ever
 3. a game of 60 with one heavy scene: pairs in it, and at most two minutes behind it it is a 60 again. Without the file it stays at 30 + 30
 4. a row is broken by one window at 54, not by one at 50; and a game of 50 gets no pairs
 5. what the pauses cost: a second each, one in 2 minutes at most for a game that stays at 44, 10 in the first hour for a limiter of 30
 6. the way back from native 60 (fg60) and the classic engine
 7. a game left alone before its 600 generated frames leaves no strike file; one that ends with pairs does
 8. at 120 Hz, under Force FG or a lock and for a game that asks VideoOut for 30 nothing changes
With it, the free way:
 9. play at 44 and at 51 keeps its own frames after 8 s, not one pair before; at 54 nothing is set up at all
10. a game of 60 is never held at 30, whatever its scenes do, and is left alone again. Also one near its GPU limit, which makes 51 with a canvas in every frame, and one with
    two buffers, whose gaps stay open; the real governor beside it (canvas_live.h cv_gov_sample), whose own window without FG does not tell
11. it has to pay: a game with two buffers or an averaged clock goes on alone from 45 on
12. the buffer goes back to the game: pairs under 45, a native 60 over it; generation switched off and on by the player
13. the crash marks of the late start and of the camera path: away while the game is left alone, back with the first generated frames
14. a true 60 that has the canvas set up is not asked for a second buffer
Broken copies of the rules fail.
"""
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_late60 as L  # noqa: E402

ROOT = HERE.parents[1]
MAIN = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")

LOOP = r"""
static int g_wins, g_pair_wins, g_true60_held, g_free_wins, t_ml, t_avg, t_two, t_near, t_ml_left, t_on, t_room, t_row;
static uint32_t g_prev10, g_real_sum;
static int pairs(void) { return g_inject_on == 8 && g_mbuf_state == 1 && !g_fg_off && !native60_blocks_fg() && !g_fg60_hold; }
/* the game's frames x 10 under the free way: a game held by its GPU with a canvas of 5.7 ms (cadence rig) */
static uint32_t way(uint32_t own)
{
    static const uint32_t at[][2] = { { 0, 0 }, { 330, 300 }, { 400, 336 }, { 440, 373 }, { 480, 416 }, { 520, 451 }, { 570, 452 }, { 595, 595 }, { 9999, 9999 } };
    if (t_two && (own < 590u || t_near)) return own * 68u / 100u;
    if (t_near && own >= 520u) return own < 585u ? 452u : 511u;               /* GPU 16 ms */
    for (int i = 1; ; i++) if (own <= at[i][0]) return at[i - 1][1] + (own - at[i - 1][0]) * (at[i][1] - at[i - 1][1]) / (at[i][0] - at[i - 1][0]);
}
/* f60_regime as far as the windows see it: under 34 fps there is no room for it, a second with room behind that and it runs; an engine with an averaged clock is found out after 4 s,
   and its pairs ask for a look when a scene has been an eighth lighter for 4 s */
static void regime(uint32_t own10)
{
    if (!g_f60.on) {
        const int seen = g_f60.seen != 0u, over = g_f60.known == 2u && g_f60.back >= 2u; g_f60.seen = 0u; g_f60.per_us = 33366u; g_f60.est_us = 10000000u / own10;
        if (seen) { t_room = own10 < 340u ? 0 : 2; t_row = 0; if (over) g_f60.next_us = g_sim_now + 120000000ull; }
        if (over) { if (++t_row == 8) g_f60.lim_us = g_f60.est_us - g_f60.est_us / 8u; g_f60.light = t_row >= 8 && g_f60.est_us <= g_f60.lim_us ? g_f60.light + 15u : 0u; return; }
        t_room = own10 < 340u ? 0 : t_room + 1;
        if (t_room < 2 || g_sim_now < g_f60.next_us) return;
        g_f60.on = 1; g_f60.asks = 1; t_on = 0;
    }
    if (t_avg && ++t_on > 8) { g_f60.on = 0; g_f60.known = 2u; g_f60.next_us = g_sim_now + (++g_f60.back < 2u ? 60000000ull : 120000000ull); }
}
/* one window of a game that makes own10 / 10 fps by itself */
static void window(uint32_t own10)
{
    const int up = g_inject_on == 8 && g_mbuf_state == 1;
    if (!up) t_ml_left = 3;
    else if (free60_may() && g_nmid < 2) { g_ml_row = t_ml ? OPT_ML_WAIT : OPT_ML_NOMEM; if (t_ml && --t_ml_left <= 0) { g_nmid = 2; g_ml_row = OPT_ML_NONE; } }
    const int fg = pairs();
    int fr = fg && free60_run() && own10 >= 120u;
    if (fr) { regime(own10); fr = g_f60.on; }
    uint32_t raw = fr ? way(own10) : fg && own10 > 300u ? 300u : own10, sm = g_prev10 ? (g_prev10 + raw) / 2u : raw;
    if (fr) g_f60_gens += t_two ? own10 * 11u / 2000u : raw < 600u ? (600u - raw) / 20u : 0u;
    g_st_fg_on = fg; g_prev10 = sm; g_flips += raw / 20u; g_wins++; g_real_sum += raw; g_free_wins += fr; g_pair_wins += fg && !fr; g_true60_held += fg && !fr && own10 >= 570u;
    for (uint32_t i = 0; fg && i < raw / 20u; i++) late60_note_good_fg_frame();
    __atomic_store_n(&g_osd_real_fps_x10, sm, __ATOMIC_RELEASE);
    g_sim_now += 500000ull;
    real_window(g_flips, sm, raw);
    sim_gnm_flip_hook(1u);
}
static void play(int secs, uint32_t own10) { for (int i = 0; i < 2 * secs; i++) window(own10); }
/* a start whose menu makes 60, refused at frame 120. ml: is there memory for the second buffer */
static void start_at(int file, int classic, int ml, uint32_t menu)
{
    vfs_clear(); vfs_set(LOG_DIR "/config-CUSA34386.ini", "framegen=1 fps_lock=60");
    reset_session("CUSA34386", 0x80000000u, 10u, 0x10000000ull, classic);
    static cls60_t zero; g_c60 = zero; static Free60 f; g_f60 = f; static F60Rest r; g_f60_rest = r; static Fr60Pay p; t_pay = p; static Fr60Again ag; t_again = ag; t_cam = g_camvec_strike_armed = 0; t_costs = t_ask = 0; t_fails = 0u;
    g_from60 = file; g_cls60 = 0; g_cls60_native = 0; g_fg60_hold = 0; g_fg60_left = 0; g_prev10 = 0; g_wins = g_pair_wins = g_true60_held = g_free_wins = 0; g_cpu_ema_us = 9000u; g_real_sum = 0u;
    g_fr60_wait = g_fr60_none = g_ml_row = t_room = t_row = t_owed = t_was = t_avg = t_two = t_near = g_submit_free = 0; g_nmid = 1; t_ml = ml; g_f60_gens = 0u; g_forcefg_seen = 0u; t_lock = 60;
    g_cls_auto = classic; g_menu_open = 0; g_out_hz = 60; g_cfg.target_hz = 0; g_forced = 0; g_late60_strike_armed = 0; g_late60_30_wins = 0; g_late60_last_alloc_us = 0;
    for (int i = 0; i < 4; i++) { g_flips = 60u + 15u * i; __atomic_store_n(&g_osd_real_fps_x10, menu, __ATOMIC_RELEASE); real_window(g_flips, menu, menu); }
    g_prev10 = menu; g_flips = 120; sim_gnm_flip_hook(1u);
}
static void start(int file, int classic) { start_at(file, classic, 0, 599u); ASSERT(g_detected_60fps && !pairs() && (classic || g_inject_on == 0)); }
static void start2(void) { start_at(1, 0, 1, 599u); ASSERT(g_detected_60fps && !pairs() && g_inject_on == 0); }
static int cam_mark(void) { return vfs_find(LOG_DIR "/camvec-CUSA34386.strike") != NULL; }
static int strike(void) { return vfs_find(LOG_DIR "/late60-CUSA34386.strike") != NULL; }
@MORE@
int main(void)
{
    @FIRST@
    /* 1 */
    start(0, 0); play(5, 599u); play(600, 440u); ASSERT(!g_pair_wins && g_inject_on == 0);
    start(1, 0); play(5, 599u); play(7, 440u); ASSERT(!g_pair_wins); play(4, 440u); ASSERT(pairs());
    play(590, 440u); ASSERT(pairs() && g_pair_wins > 1150 && !strike());
    printf("1 play at 44 for 10 minutes: pairs in %d of %d windows with the file, 0 without\n", g_pair_wins, g_wins);
    /* 2 */
    start(1, 0); for (int i = 0; i < 200; i++) { play(20, 599u); play(6, i & 1 ? 420u : 80u); play(1, 1200u); } ASSERT(!g_pair_wins && g_inject_on == 0);
    /* 3 */
    for (int f = 0; f < 2; f++) for (int heavy = 330; heavy <= 440; heavy += 110) {
        start(f, 0); play(30, 599u); play(20, heavy); play(600, 599u);
        printf("3 a scene of 20 s at %d.0, then 10 minutes at 60, file %d: %d s of the 60 held at 30\n", heavy / 10, f, g_true60_held / 2);
        if (f) ASSERT(g_pair_wins && !pairs() && g_detected_60fps && g_true60_held <= 2 * 60 && !strike());
        else ASSERT(heavy > 400 ? !g_pair_wins : g_true60_held > 2 * 590);          /* as it was: kept at 30 for good, or no pairs at all */
    }
    /* 3b: scenes of 43 and of 60 in turn, 30 s to 4 minutes each: a scene of 60 is not held for more than 2 minutes and a pause; with the free way not at all */
    for (int ml = 0; ml < 2; ml++) {
        uint32_t rnd = 7u, held = 0, light = 0, worst = 0, filled = 0;
        for (int seed = 0; seed < 8; seed++) {
            start_at(1, 0, ml, 599u);
            for (int i = 0; i < 24; i++) {
                rnd = rnd * 1103515245u + 12345u; int s = 30 + (int)((rnd >> 16 & 0x7fffu) % 210u);
                int h0 = g_true60_held, f0 = g_free_wins; play(s, i & 1 ? 599u : 430u); uint32_t h = (uint32_t)(g_true60_held - h0) / 2u;
                if (i & 1) { held += h; light += s; if (h > worst) worst = h; } else filled += (g_free_wins - f0) * 100 / (2 * s) > 80;
            }
        }
        printf("3 scenes of 43 and 60 in turn, %u s of 60, second buffer %d: %u s held at 30, %u s in one scene at most, %u scenes of 43 filled\n", light, ml, held, worst, filled);
        if (ml) ASSERT(!held && filled >= 8 * 11); else ASSERT(worst <= 126u && held * 2u < light);
    }
    /* 4 */
    start(1, 0); for (int i = 0; i < 40; i++) { for (int k = 0; k < 13; k++) window(410u); window(540u); } ASSERT(!g_pair_wins);
    start(1, 0); for (int i = 0; i < 3; i++) { for (int k = 0; k < 13; k++) window(440u); window(500u); } ASSERT(g_pair_wins);
    start(1, 0); play(1200, 505u); ASSERT(!g_pair_wins && g_detected_60fps && g_fg60_left && g_fr60_none && !strncmp(g_inert_reason, "60FPS NATIVE", 12) && !strike()); play(10, 440u); ASSERT(pairs());
    /* 5 */
    start(1, 0); play(3600, 440u); int off = g_wins - g_pair_wins - 18;
    printf("5 an hour at 44: %d windows of 0.5 s without pairs behind the start\n", off); ASSERT(off > 4 && off <= 70);
    start(1, 0); play(3600, 300u); off = g_wins - g_pair_wins - 18;
    printf("5 an hour at a limiter of 30: %d\n", off); ASSERT(off > 4 && off <= 24);
    start(1, 0); g_cpu_ema_us = 33000u; play(600, 300u); ASSERT(g_wins - g_pair_wins <= 18);      /* a limiter of 30 inside the frame: never asked */
    /* 6 */
    start(1, 0); play(11, 320u); ASSERT(pairs()); play(120, 599u); ASSERT(!pairs() && g_fg60_left); int p0 = g_pair_wins; play(7, 440u); ASSERT(g_pair_wins == p0); play(3, 440u); ASSERT(pairs());
    for (int f = 0; f < 2; f++) { start(f, 1); play(10, 599u); play(60, 440u); ASSERT((g_pair_wins > 0) == f); play(200, 599u); ASSERT(pairs() == 0); }
    start(0, 1); play(20, 330u); ASSERT(pairs());                                                 /* under 40 as ever */
    /* 7 */
    start(1, 0); play(9, 440u); ASSERT(strike()); while (!g_detected_60fps && g_wins < 60) window(599u); ASSERT(g_detected_60fps && !strike() && !g_late60_strike_armed && g_pair_wins < 40);
    start(1, 0); play(12, 440u); ASSERT(strike() && pairs());
    /* 8 */
    start_at(1, 0, 1, 599u); g_out_hz = 120; play(100, 440u); ASSERT(!g_pair_wins && !g_free_wins && !g_late60_req && g_inject_on == 0);
    for (int ml = 0; ml < 2; ml++) {
        start_at(1, 0, ml, 599u); play(20, 440u); g_game_flip_rate = 1; int o = g_wins - g_pair_wins; play(600, 440u); ASSERT(g_wins - g_pair_wins - o <= 1); g_game_flip_rate = 0;
        start_at(1, 0, ml, 599u); play(20, 440u); t_lock = 30; o = g_wins - g_pair_wins; play(600, 440u); ASSERT(g_wins - g_pair_wins - o <= 1);
    }
    start(1, 0); play(12, 440u); g_forced = 1; int o = g_wins - g_pair_wins; play(600, 440u); ASSERT(g_wins - g_pair_wins == o);
    /* 9 */
    start2(); play(5, 599u); play(8, 440u); ASSERT(!g_free_wins && !g_pair_wins); play(6, 440u); ASSERT(g_free_wins && !g_pair_wins && g_nmid == 2); play(600, 440u); ASSERT(!g_pair_wins && g_wins - g_free_wins < 40 && !strike());
    printf("9 play at 44 for 10 minutes: its own frames and the gaps filled in %d of %d windows, no pairs\n", g_free_wins, g_wins);
    start2(); g_logn = 0; play(600, 510u); ASSERT(!g_pair_wins && g_wins - g_free_wins < 30 && !strstr(g_logbuf, "fg60:") && !strstr(g_logbuf, "cls60:"));   /* one asks, not three */
    start2(); play(600, 540u); ASSERT(!g_pair_wins && !g_free_wins && g_inject_on == 0 && !g_late60_req && !(g_cls60 & 4));
    /* 10 */
    for (int heavy = 330; heavy <= 510; heavy += 60) {
        start2(); play(30, 599u); play(20, heavy); play(3, 599u); ASSERT(!pairs() && free60_rests()); int f0 = g_free_wins; play(600, 599u);
        ASSERT((heavy < 340 ? g_true60_held <= 2 : !g_pair_wins) && g_free_wins == f0 && !g_detected_60fps && !strike());
    }
    for (int two = 0; two < 2; two++) for (int secs = 14; secs <= 62; secs += 16) {                /* near its GPU limit: back at 60 within 20 s of the scene's end, and it stays there */
        start2(); t_near = 1; t_two = two; play(30, 599u); play(secs, 440u); int f1 = g_free_wins; ASSERT(f1); play(20, 599u); ASSERT(free60_rests() && !pairs()); f1 = g_free_wins; play(600, 599u); ASSERT(g_free_wins == f1);
    }
    start2(); int w0 = g_wins; play(3600, 505u); w0 = g_wins - w0 - g_free_wins; start2(); int w1 = g_wins; play(3600, 440u); w1 = g_wins - w1 - g_free_wins;
    printf("10 left alone at 60; an hour at 50 / at 44: %d / %d windows without the free way behind the start\n", w0 - 24, w1 - 24); ASSERT(w0 < 30 && w1 < 30);   /* no looks where it runs well */
    start2(); play(20, 440u); int f0 = g_free_wins; play(600, 540u); printf("10 behind a scene of 44 a 54 keeps the free way for %d of 1200 windows\n", g_free_wins - f0);   /* 45 + 15, as a 51 makes: nothing tells */
    /* 11 */
    start2(); t_two = 1; play(600, 510u); printf("11 two buffers, 51 alone: the free way for %d of %d windows, %u.%u fps of its own on average\n", g_free_wins, g_wins, g_real_sum / g_wins / 10, g_real_sum / g_wins % 10);
    ASSERT(g_free_wins < 20 && !g_pair_wins && free60_rests() && g_f60_rest.line == FR60_LINE_X10); play(20, 440u); ASSERT(pairs());
    start2(); t_avg = 1; play(600, 505u); printf("11 an averaged clock, 50 alone: the free way %d, pairs %d of %d windows\n", g_free_wins, g_pair_wins, g_wins); ASSERT(g_free_wins <= 20 && g_pair_wins <= 6 && free60_rests());
    start2(); t_avg = 1; play(600, 440u); printf("11 an averaged clock, 44 alone: the free way %d, pairs %d of %d windows\n", g_free_wins, g_pair_wins, g_wins); ASSERT(g_pair_wins > 1100);
    start2(); play(600, 510u); ASSERT(g_free_wins > 1100);                                        /* and one that pays stays */
    /* 12 */
    start2(); play(30, 510u); ASSERT(g_f60.on && pairs()); g_nmid = 1; t_ml = 0; play(2, 510u); ASSERT(!pairs() && g_detected_60fps); int p1 = g_pair_wins; ASSERT(p1 <= 1); play(60, 510u); ASSERT(g_pair_wins == p1); t_ml = 1; play(1, 440u); play(20, 440u); ASSERT(pairs());
    start2(); play(30, 440u); g_nmid = 1; t_ml = 0; play(2, 440u); ASSERT(pairs() && g_pair_wins && !g_detected_60fps); play(100, 440u); t_ml = 1; t_ml_left = 3; play(10, 440u); ASSERT(g_f60.on && g_nmid == 2);
    start2(); play(30, 510u); g_fg_off = 1; g_cfg.framegen = 0; play(10, 510u); ASSERT(!pairs() && !g_detected_60fps); g_fg_off = 0; g_cfg.framegen = 1; play(10, 510u); ASSERT(pairs() && g_f60.on && !g_pair_wins && g_auto_route);
    /* 13 */
    start2(); play(10, 440u); ASSERT(strike()); play(20, 599u); ASSERT(free60_rests() && !strike() && !g_late60_strike_armed); play(5, 440u); ASSERT(strike() && g_late60_strike_armed); play(40, 440u); ASSERT(!strike());
    start2(); play(20, 440u); ASSERT(vstrike_write("camvec", 1)); g_camvec_strike_armed = 1; play(10, 599u); ASSERT(free60_rests() && !cam_mark() && !g_camvec_strike_armed); play(5, 440u); ASSERT(cam_mark() && g_camvec_strike_armed);
    g_camvec_strike_armed = 0; vstrike_clear("camvec"); play(10, 599u); play(5, 440u); ASSERT(!cam_mark());   /* the guard has had its 600 frames */
    /* 14 */
    start_at(1, 0, 1, 330u); ASSERT(pairs()); for (int i = 0; i < 30; i++) { g_flips += 30u; g_sim_now += 500000ull; real_window(g_flips, 599u, 599u); }   /* nothing held it for 15 s */
    ASSERT(!pairs() && g_fg60_left && g_detected_60fps); play(300, 599u); ASSERT(!free60_may() && g_nmid == 1 && !(g_cls60 & 4));
    play(20, 440u); ASSERT(g_nmid == 2 && g_f60.on && pairs()); play(10, 599u); ASSERT(free60_rests() && !g_detected_60fps);
    printf("test_from60: PASS\n");
    return 0;
}
"""


def build(main: str, hdr: str, more: str = "", first: str = "") -> str:
    # the harness reads the tree by itself; the parts of this test come from `main`
    prefix, _ = L.build_common_harness(ROOT)
    cut = lambda sig: L.extract_fn(main, "^" + re.escape(sig).replace("\\\n", "\n"))
    for a, b in (("static int fg_forced(void) { return 0; }", "static int g_forced;\nstatic int fg_forced(void) { return g_forced; }"),
                 ("static int lock_keeps60(uint32_t b) { return 0; }", "static int lock_keeps60(uint32_t b);"),
                 ("static void lock60_sync(void) {}", ""), ("static void free60_rest(uint32_t raw, uint32_t n) {}", "static void free60_rest(uint32_t raw, uint32_t n);")):
        assert prefix.count(a) == 1, a
        prefix = prefix.replace(a, b)
    prefix = re.sub(r"^#include \"from60\.h\"[^\n]*\n", "", prefix, flags=re.M)
    prefix = re.sub(r"^static int from60_on\(void\)[^\n]*\n", "", prefix, flags=re.M)
    core = L.between(main, "#define FG60_START_X10", "/* end fg60 core */")
    assert core.split("\n")[0] in prefix, "the harness has the fg60 core"
    static = lambda f, names: [f := f.replace(a, "") for a in names][-1]     # statics a new start has to clear stand outside
    glue = L.between(main, "#define C60_HOLD_BIT 4", "static void tick(uint32_t n,").replace("static int g_fr60_none;    // there was no memory for the second buffer\n", "")
    glue = static(glue, ("    static cls60_t s;\n", "    static int owed, cam;\n")).replace("static void cls60_tick(", "static cls60_t g_c60;\n#define s g_c60\nstatic void cls60_tick(", 1) + "#undef s\n"
    glue = "#define owed t_owed\n#define cam t_cam\n" + glue + "#undef owed\n#undef cam\n"
    rest = L.between(main, "#define F60_HOLD_BIT 8", "static void free60_rest(") + static(cut("static void free60_rest(uint32_t raw10, uint32_t n)\n{"), (
        "    static uint32_t fails;                                 // FROM60: tries that have brought nothing,\n",
        "    static int ask, costs;                                 // and one more is there, not looked at yet; it runs and does not pay\n", "    static Fr60Pay pay;\n", "    static Fr60Again again;\n"))
    rest = "#define fails t_fails\n#define ask t_ask\n#define costs t_costs\n#define pay t_pay\n#define again t_again\n" + rest + "#undef again\n#undef fails\n#undef ask\n#undef costs\n#undef pay\n"
    seen = ("""/* native60_take, as main.c without a force or a lock */
static int native60_take(void) { uint32_t x = g_forcefg_seen; g_forcefg_seen = 0u; if (!x || g_detected_60fps) return 0; g_detected_60fps = 1;
 if (!g_inert_reason[0]) snprintf(g_inert_reason, sizeof(g_inert_reason), "60FPS NATIVE (FG OFF)");
 if (x & 4u) { g_fg60_left = 1; g_late60_30_wins = 0; __atomic_fetch_and(&g_fg60_hold, ~1, __ATOMIC_ACQ_REL); } return 1; }
static uint32_t g_cpu_ema_us; static void hz_sync_flip_rate_hw(void) {}
static int t_lock = 60, t_owed, t_cam, t_was, t_ask, t_costs, g_fr60_none, g_fr60_wait, g_submit_free, g_sh_stop, g_ml_row, g_f60_time;
static uint32_t t_fails, g_f60_gens, cv_gov_nofg_us; static uint64_t cv_gov_nofg_t;
static int player_lock(void) { return t_lock; }
static int forcefg_free(void) { return !g_fg_off && g_cfg.framegen && g_mbuf_state == 1 && strncmp(g_inert_reason, "INERT", 5) != 0; }
static int gv_loading_now(void) { return 0; } static uint32_t vblank_period_us(void) { return 16683u; }
enum { T_ML_NONE, OPT_ML_WAIT, OPT_ML_NOMEM, OPT_ML_RESTART, OPT_ML_GAME };
#define OPT_ML_NONE 0
#include "free60.h"
static volatile int g_free60 = -1; static Free60 g_f60; static F60Rest g_f60_rest;
""" + hdr + "static Fr60Pay t_pay; static Fr60Again t_again;\n" + "\n".join(cut(f"static int {x}(void)\n{{") if y else L.between(main, f"static int {x}(void) {{", "\n") + "\n" for x, y in (
        ("from60_free", 0), ("free60_sw", 1), ("free60_want", 0), ("free60_may", 0), ("free60_run", 1))) + cut("static int lock_keeps60(uint32_t bit)\n{") + rest)
    sync = L.between(cut("static void lock60_sync(void)\n{"), "    // FROM60: 2.", "    uint32_t lf = ")
    sync = "static void lock60_sync(void)\n{\n#define was t_was\n" + sync + "#undef was\n}\n"
    win = L.between(main, "// 1.4: Auto-detect 60 fps games during warmup", "        g_fps_win_n = 0;\n")
    real = ("static void real_window(uint32_t n, uint32_t sm_rfps, uint32_t cur_rfps)\n{\n    double rfps = (double)cur_rfps / 10.0;\n"
            "    uint32_t handle = 1u; uint64_t now = g_sim_now, g_fps_win_t = 0; (void)g_fps_win_t;\n    lock60_sync();\n    {\n" + win + "    }\n}\n")
    # cls60_tick and from60 stand in front of tick in main.c, the slice of test_late60 behind them
    at = prefix.index("static void sim_tick_win(")
    decl = "" if "g_from60" in prefix[:at] else "static int g_from60, g_cls60;\n"
    return prefix[:at] + decl + seen + sync + glue + prefix[at:] + real + LOOP.replace("@MORE@", more).replace("@FIRST@", first)


def run(main: str, hdr: str, more: str = "", first: str = "") -> str:
    with tempfile.TemporaryDirectory() as d:
        return L.run_c(ROOT, pathlib.Path(d), "from60", build(main, hdr, more, first))


GOV = r"""
#include "free60.h"
@HDR@
static volatile int g_free60 = -1; static Free60 g_f60; static F60Rest g_f60_rest; static uint32_t g_f60_gens, g_looks;
static struct { int force_fg; } g_cfg; static int g_mbuf_state = 1, g_f60_time; static volatile int g_fg60_hold;
#define INJECT_AFTER_FLIPS 120u
#undef lg
#define lg(f, ...) (g_looks += strstr(f, "%s: %s (flip") != 0)
static int from60_free(void) { return 1; } static int free60_run(void) { return 1; } static int player_lock(void) { return 60; }
static uint32_t vblank_period_us(void) { return 16683u; }
#define FPS_LOCK_MAX 60
#define sceKernelGetProcessTime() sim_now
@REST@
#undef sceKernelGetProcessTime
/* a game of 60 that needs own_us of the GPU: alone it keeps its refreshes, with the free way a frame takes with_us and gens generated ones a second stand between them */
static double release(uint32_t route, uint32_t heavy_s, uint32_t alone_us, uint32_t with_us, uint32_t gens, uint32_t seed, uint32_t *told)
{
    fresh(1u, route, route ? 90u : 0u); cv_gov_vb_us = 16683u; cv_gov_pair_slots = 2u; cv_two_on = cv_two_was = 1; rnd = seed * 7919u; cv_fill60 = 1u;
    memset(&g_f60, 0, sizeof(g_f60)); memset(&g_f60_rest, 0, sizeof(g_f60_rest)); g_f60_gens = 0u; g_fg60_hold = 0; free60_rest(0u, 0u);
    uint64_t t0 = sim_now, win = sim_now, nt = cv_gov_nofg_t, end = t0 + heavy_s * 1000000ull, free_at = 0; uint32_t n = 0u, all = 200u; double g = 0.; *told = 0u;
    while (sim_now < end + 300000000ull) {
        const int heavy = sim_now < end, held = g_fg60_hold != 0, off = held || cv_gov_tier == CV_GOV_OFF;
        g_f60.on = !held;
        int32_t p = heavy ? off ? 22700 : 26800 : (int32_t)(off ? alone_us : with_us);
        rnd = rnd * 1103515245u + 12345u; if (heavy || !off) p += (int32_t)((rnd >> 16 & 0x7fffu) % 2001u) - 1000;
        sim_now += p; n++; all++;
        if (!off) g += p * (heavy ? 22.7 : gens) / 1e6;
        g_f60_gens = (uint32_t)g;
        if (!held) cv_gov_sample(sim_now, (uint32_t)p, off ? 0u : 5300u, 10u);        /* no canvas, no sample */
        if (cv_gov_nofg_t != nt) { nt = cv_gov_nofg_t; *told += cv_gov_nofg_us && cv_gov_nofg_us < 17400u; }
        if (sim_now - win >= 500000ull) { free60_rest((uint32_t)(n * 1e7 / (double)(sim_now - win) + .5), all); win = sim_now; n = 0u; }
        if (!heavy && free60_rests()) { if (!free_at) free_at = sim_now; } else free_at = 0;
    }
    cv_fill60 = 0u;
    return free_at ? (double)(free_at - end) / 1e6 : 1e9;
}
"""
GOV_MAIN = r"""
    static const struct { const char *name; uint32_t alone, with, gens; } c[] = { { "3 buffers, 16 ms", 16683u, 19600u, 9u }, { "2 buffers, 15 ms", 16683u, 24700u, 8u } };
    uint32_t told = 0u, n;
    for (int i = 0; i < 2; i++) for (uint32_t route = 0; route < 2u; route++) {
        double worst = 0.;
        for (uint32_t seed = 1; seed <= 3u; seed++) for (uint32_t s = 9; s <= 90u; s += 27u) { double d = release(route, s, c[i].alone, c[i].with, c[i].gens, seed, &n); told += n; if (d > worst) worst = d; }
        printf("GOV %s, vectors %u: alone again %.0f s behind the heavy scene at the latest\n", c[i].name, route, worst); ASSERT(worst < 20.);
    }
    printf("GOV the governor's own window without FG told it %u times\n", told); ASSERT(!told);
    return 0;
}
"""


def governor(main: str, hdr: str) -> str:
    """The real cv_gov_sample and the real free60_rest side by side, frame by frame (the harness of test_gpu_governor.py)."""
    import test_gpu_governor as G   # noqa: E402
    import test_gov_picture as P   # noqa: E402
    body = G.C_BODY
    a, b = body.index("int main(int argc, char **argv)"), body.index("    /* Optional CLI replay mode")
    rest = L.between(main, "#define F60_HOLD_BIT 8", "static void free60_rest(") + L.extract_fn(main, r"^static void free60_rest\(uint32_t raw10, uint32_t n\)\n\{")
    G.OUT = pathlib.Path(tempfile.mkdtemp(prefix="from60_gov_"))
    try:
        G.C_BODY = body[:a] + P.HELP + GOV.replace("@HDR@", hdr).replace("@REST@", rest) + body[a:b] + GOV_MAIN
        r = subprocess.run([str(G.LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(G.build_bin())], capture_output=True, text=True, timeout=300)
    finally:
        G.C_BODY = body
        shutil.rmtree(G.OUT, ignore_errors=True)
    if r.returncode:
        raise AssertionError(r.stdout[-1500:] + r.stderr[-1500:])
    return "\n".join(x[4:] for x in r.stdout.splitlines() if x.startswith("GOV "))


def main() -> None:
    hdr = (ROOT / "classic" / "source" / "from60.h").read_text(encoding="utf-8")
    print(run(MAIN, hdr), end="")
    print(governor(MAIN, hdr))
    try:
        governor(MAIN.replace("        if (!in.skip) in.due |= fr60_again(", "        if (0) in.due |= fr60_again("), hdr)
    except AssertionError:
        pass
    else:
        raise SystemExit("a broken copy passes: the governor lets a 60 go by itself")
    for name, a, b, f in (
        ("the line at 40", "#define FR60_LINE_X10 450u", "#define FR60_LINE_X10 400u", 1),
        ("a window over the line does not break the row", "raw10 < top", "raw10 < 700u", 1),
        ("no line of its own for the free way", "from60_fills() ? FR60_FILL_X10 : FR60_LINE_X10", "FR60_LINE_X10", 0),
        ("no pauses on the canvas", "(g_cls60 & (g_canvas_mode ? 10 : 11))", "(!g_canvas_mode)", 0),
        ("the strike file stays", "{ late60_strike_clear(); owed = 1; }", "{ }", 0),
        ("and does not come back", "    if (owed && late60_strike_write()) __atomic_store_n(&g_late60_strike_armed, 1, __ATOMIC_RELEASE);\n", "", 0),
        ("at 120 Hz too", "return g_from60 && !hfr_allows_60fps_fg();", "return g_from60;", 0),
        ("pairs until the buffer is there", "    g_fr60_wait = FR60_WAIT_WINS;\n", "", 0),
        ("no second buffer, pairs at 50 too", "smooth10 < FR60_LINE_X10 ? FR60_PAIRS : FR60_ALONE", "smooth10 < FR60_FILL_X10 ? FR60_PAIRS : FR60_ALONE", 1),
        ("without the buffer nobody asks", "!(g_free60 < 0 ? free60_run() : free60_want())", "!free60_want()", 0),
        ("a true 60 gives memory for it", "    if (native60_blocks_fg()) g_cls60 |= 2;", "    if (native60_blocks_fg()) g_cls60 |= 6;", 0),
        ("fg60 asks while it waits", "g_auto_route && !g_fr60_wait && !lock_keeps60(0u)", "g_auto_route && !lock_keeps60(0u)", 0),
        ("it need not pay", "            if (p) costs = p < 0;\n            ask |= p < 0;\n", "", 0),
        ("no look behind a heavy scene", "        if (!in.skip) in.due |= fr60_again(", "        if (0) in.due |= fr60_again(", 0),
        ("open gaps are no sign", "(a->real < FR60_NEAR_X10 && a->all >= FR60_OPEN_X10)", "a->real < FR60_NEAR_X10", 1),
        ("a scene that has become light waits", "(ran < a->wait && a->real * 4u < a->low * 5u)", "ran < a->wait", 1),
        ("the camera path's mark stays", '{ vstrike_clear("camvec"); cam = 1; }', "{ }", 0),
        ("and that does not come back", "if (cam && !__atomic_load_n(&g_camvec_strike_armed", "if (0 && !__atomic_load_n(&g_camvec_strike_armed", 0),
        ("an averaged clock gets pairs at 50", "in.line10 = only || costs ?", "in.line10 = costs ?", 0),
    ):
        src = [MAIN, hdr]
        assert src[f].count(a) == 1, name
        src[f] = src[f].replace(a, b)
        try:
            sys.stderr = open("nul" if sys.platform == "win32" else "/dev/null", "w")
            run(*src)
        except AssertionError:
            continue
        finally:
            sys.stderr = sys.__stderr__
        raise SystemExit(f"a broken copy passes: {name}")
    assert MAIN.count('g_from60 = beta_flag_fd(sceKernelOpen(LOG_DIR "/from60", 0, 0), "from60", 1);') == 1
    assert MAIN.count("#define LEFT_ALONE() (full_state() == 1 || native60_blocks_fg() || free60_rests() || (vl_paused(&g_vl) && g_vl.dark))") == 1, "a crash of a game that is left alone says nothing about the late start"
    on = MAIN[MAIN.index("k_beta_on[] = {"):]
    assert '"from60"' not in on[:on.index("};")], "off until it has been seen on a console"
    print("broken copies fail")


if __name__ == "__main__":
    main()
