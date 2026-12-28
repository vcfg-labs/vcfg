#!/usr/bin/env python3
"""FROM60 (classic/source/from60.h, flag file LOG_DIR/from60, off without it): a game whose menu makes 60 and that plays at 40 to 47 fps.

The real code in a loop of rate windows of 0.5 s: the rate part of main.c's tick (frame-120 detection, fg60, the rate class, the late start), cls60_tick,
the late set-up with its strike file and the set-up at frame 120, in the harness of test_late60.py. A model game makes its own rate, and 30 while it has pairs.
 1. play at 44: without the file nothing for the whole start, with it pairs after 8 s, and they stay
 2. a game of 60 whose menu, loads and cuts are slow for less than 8 s: nothing, ever
 3. a game of 60 with one heavy scene: pairs in it, and at most two minutes behind it it is a 60 again. Without the file it stays at 30 + 30
 4. a row is broken by one window at 53, not by one at 50
 5. what the pauses cost: a second each, one in 2 minutes at most for a game that stays at 44, 10 in the first hour for a limiter of 30
 6. the way back from native 60 (fg60) and the classic engine have the same line
 7. a game left alone before its 600 generated frames leaves no strike file; one that ends with pairs does
 8. at 120 Hz, under Force FG or a lock and for a game that asks VideoOut for 30 nothing changes
Broken copies of the rule fail.
"""
import pathlib
import re
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_late60 as L  # noqa: E402

ROOT = HERE.parents[1]
MAIN = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8")

LOOP = r"""
static int g_wins, g_pair_wins, g_true60_held;
static uint32_t g_prev10;
static int pairs(void) { return g_inject_on == 8 && g_mbuf_state == 1 && !g_fg_off && !native60_blocks_fg() && !g_fg60_hold; }
/* one window of a game that makes own10 / 10 fps by itself */
static void window(uint32_t own10)
{
    const int fg = pairs();
    uint32_t raw = fg && own10 > 300u ? 300u : own10, sm = g_prev10 ? (g_prev10 + raw) / 2u : raw;
    g_st_fg_on = fg; g_prev10 = sm; g_flips += raw / 20u; g_wins++; g_pair_wins += fg; g_true60_held += fg && own10 >= 570u;
    for (uint32_t i = 0; fg && i < raw / 20u; i++) late60_note_good_fg_frame();
    __atomic_store_n(&g_osd_real_fps_x10, sm, __ATOMIC_RELEASE);
    g_sim_now += 500000ull;
    real_window(g_flips, sm, raw);
    sim_gnm_flip_hook(1u);
}
static void play(int secs, uint32_t own10) { for (int i = 0; i < 2 * secs; i++) window(own10); }
/* a start whose menu makes 60, refused at frame 120 */
static void start(int file, int classic)
{
    vfs_clear(); vfs_set(LOG_DIR "/config-CUSA34386.ini", "framegen=1 fps_lock=60");
    reset_session("CUSA34386", 0x80000000u, 10u, 0x10000000ull, classic);
    static cls60_t zero; g_c60 = zero;
    g_from60 = file; g_cls60 = 0; g_cls60_native = 0; g_fg60_hold = 0; g_fg60_left = 0; g_prev10 = 0; g_wins = g_pair_wins = g_true60_held = 0; g_cpu_ema_us = 9000u;
    g_cls_auto = classic; g_menu_open = 0; g_out_hz = 60; g_cfg.target_hz = 0; g_forced = g_locked = 0; g_late60_strike_armed = 0; g_late60_30_wins = 0; g_late60_last_alloc_us = 0;
    for (int i = 0; i < 4; i++) { g_flips = 60u + 15u * i; __atomic_store_n(&g_osd_real_fps_x10, 599u, __ATOMIC_RELEASE); real_window(g_flips, 599u, 599u); }
    g_prev10 = 599u; g_flips = 120; sim_gnm_flip_hook(1u);
    ASSERT(g_detected_60fps && !pairs() && (classic || g_inject_on == 0));
}
static int strike(void) { return vfs_find(LOG_DIR "/late60-CUSA34386.strike") != NULL; }
int main(void)
{
    /* 1 */
    start(0, 0); play(5, 599u); play(600, 440u); ASSERT(!g_pair_wins && g_inject_on == 0);
    start(1, 0); play(5, 599u); play(7, 440u); ASSERT(!g_pair_wins); play(3, 440u); ASSERT(pairs());
    play(590, 440u); ASSERT(pairs() && g_pair_wins > 1150 && !strike());
    printf("1 play at 44 for 10 minutes: pairs in %d of %d windows with the file, 0 without\n", g_pair_wins, g_wins);
    /* 2 */
    start(1, 0); for (int i = 0; i < 200; i++) { play(20, 599u); play(6, i & 1 ? 420u : 80u); play(1, 1200u); } ASSERT(!g_pair_wins);
    /* 3 */
    for (int f = 0; f < 2; f++) for (int heavy = 330; heavy <= 450; heavy += 120) {
        start(f, 0); play(30, 599u); play(20, heavy); play(600, 599u);
        printf("3 a scene of 20 s at %d.0, then 10 minutes at 60, file %d: %d s of the 60 held at 30\n", heavy / 10, f, g_true60_held / 2);
        if (f) ASSERT(g_pair_wins && !pairs() && g_detected_60fps && g_true60_held <= 2 * 60 && !strike());
        else ASSERT(heavy > 400 ? !g_pair_wins : g_true60_held > 2 * 590);          /* as it was: kept at 30 for good, or no pairs at all */
    }
    /* 3b: scenes of 43 and of 60 in turn, 30 s to 4 minutes each: a scene of 60 is not held for more than 2 minutes and a pause */
    uint32_t rnd = 7u, held = 0, light = 0, worst = 0;
    for (int seed = 0; seed < 8; seed++) {
        start(1, 0);
        for (int i = 0; i < 24; i++) {
            rnd = rnd * 1103515245u + 12345u; int s = 30 + (int)((rnd >> 16 & 0x7fffu) % 210u);
            int h0 = g_true60_held; play(s, i & 1 ? 599u : 430u); uint32_t h = (uint32_t)(g_true60_held - h0) / 2u;
            if (i & 1) { held += h; light += s; if (h > worst) worst = h; }
        }
    }
    printf("3 scenes of 43 and 60 in turn, %u s of 60: %u s held at 30, %u s in one scene at most\n", light, held, worst); ASSERT(worst <= 126u && held * 2u < light);
    /* 4 */
    start(1, 0); for (int i = 0; i < 40; i++) { for (int k = 0; k < 13; k++) window(410u); window(540u); } ASSERT(!g_pair_wins);
    start(1, 0); for (int i = 0; i < 3; i++) { for (int k = 0; k < 13; k++) window(440u); window(500u); } ASSERT(g_pair_wins);
    /* 5 */
    start(1, 0); play(3600, 440u); int off = g_wins - g_pair_wins - 17;
    printf("5 an hour at 44: %d windows of 0.5 s without pairs behind the start\n", off); ASSERT(off > 4 && off <= 70);
    start(1, 0); play(3600, 300u); off = g_wins - g_pair_wins - 17;
    printf("5 an hour at a limiter of 30: %d\n", off); ASSERT(off > 4 && off <= 24);
    start(1, 0); g_cpu_ema_us = 33000u; play(600, 300u); ASSERT(g_wins - g_pair_wins <= 17);      /* a limiter of 30 inside the frame: never asked */
    /* 6 */
    start(1, 0); play(10, 320u); ASSERT(pairs()); play(120, 599u); ASSERT(!pairs() && g_fg60_left); int p0 = g_pair_wins; play(7, 460u); ASSERT(g_pair_wins == p0); play(3, 460u); ASSERT(pairs());
    for (int f = 0; f < 2; f++) { start(f, 1); play(10, 599u); play(60, 450u); ASSERT((g_pair_wins > 0) == f); play(200, 599u); ASSERT(pairs() == 0); }
    start(0, 1); play(20, 330u); ASSERT(pairs());                                                 /* under 40 as ever */
    /* 7 */
    start(1, 0); play(9, 440u); ASSERT(strike()); while (!g_detected_60fps && g_wins < 60) window(599u); ASSERT(g_detected_60fps && !strike() && !g_late60_strike_armed && g_pair_wins < 40);
    start(1, 0); play(12, 440u); ASSERT(strike() && pairs());
    /* 8 */
    start(1, 0); g_out_hz = 120; play(100, 440u); ASSERT(!g_pair_wins && !g_late60_req && g_inject_on == 0);
    start(1, 0); play(20, 440u); g_game_flip_rate = 1; int o = g_wins - g_pair_wins; play(600, 440u); ASSERT(g_wins - g_pair_wins == o); g_game_flip_rate = 0;
    start(1, 0); play(10, 440u); g_forced = 1; o = g_wins - g_pair_wins; play(600, 440u); ASSERT(g_wins - g_pair_wins == o);
    start(1, 0); play(10, 440u); g_locked = 1; o = g_wins - g_pair_wins; play(600, 440u); ASSERT(g_wins - g_pair_wins == o);
    printf("test_from60: PASS\n");
    return 0;
}
"""


def build(main: str, hdr: str) -> str:
    # the harness reads the tree by itself; the parts of this test come from `main`
    prefix, _ = L.build_common_harness(ROOT)
    prefix = prefix.replace("static int fg_forced(void) { return 0; }", "static int g_forced, g_locked;\nstatic int fg_forced(void) { return g_forced; }")
    prefix = prefix.replace("static int lock_keeps60(uint32_t b) { return 0; }", "static int lock_keeps60(uint32_t b) { return g_locked; }")
    prefix = re.sub(r"^#include \"from60\.h\"[^\n]*\n", "", prefix, flags=re.M)
    prefix = re.sub(r"^static int from60_on\(void\)[^\n]*\n", "", prefix, flags=re.M)
    core = L.between(main, "#define FG60_START_X10", "/* end fg60 core */")
    assert core.split("\n")[0] in prefix, "the harness has the fg60 core"
    glue = L.between(main, "#define C60_HOLD_BIT 4", "static void tick(uint32_t n,").replace('#include "from60.h"\n', hdr)
    glue = glue.replace("    static cls60_t s;\n", "").replace("static void cls60_tick(", "static cls60_t g_c60;\n#define s g_c60\nstatic void cls60_tick(", 1) + "#undef s\n"
    seen = "/* native60_take, as main.c without a force or a lock */\n" \
           "static int native60_take(void) { uint32_t x = g_forcefg_seen; g_forcefg_seen = 0u; if (!x || g_detected_60fps) return 0; g_detected_60fps = 1;" \
           " if (!g_inert_reason[0]) snprintf(g_inert_reason, sizeof(g_inert_reason), \"60FPS NATIVE (FG OFF)\");" \
           " if (x & 4u) { g_fg60_left = 1; g_late60_30_wins = 0; __atomic_fetch_and(&g_fg60_hold, ~1, __ATOMIC_ACQ_REL); } return 1; }\n" \
           "static uint32_t g_cpu_ema_us; static void hz_sync_flip_rate_hw(void) {}\n"
    win = L.between(main, "// 1.4: Auto-detect 60 fps games during warmup", "        g_fps_win_n = 0;\n")
    real = ("static void real_window(uint32_t n, uint32_t sm_rfps, uint32_t cur_rfps)\n{\n    double rfps = (double)cur_rfps / 10.0;\n"
            "    uint32_t handle = 1u; uint64_t now = g_sim_now, g_fps_win_t = 0; (void)g_fps_win_t;\n    {\n" + win + "    }\n}\n")
    # cls60_tick and from60 stand in front of tick in main.c, the slice of test_late60 behind them
    at = prefix.index("static void sim_tick_win(")
    decl = "" if "g_from60" in prefix[:at] else "static int g_from60, g_cls60;\n"
    return prefix[:at] + decl + seen + glue + prefix[at:] + real + LOOP


def run(main: str, hdr: str) -> str:
    with tempfile.TemporaryDirectory() as d:
        return L.run_c(ROOT, pathlib.Path(d), "from60", build(main, hdr))


def main() -> None:
    hdr = (ROOT / "classic" / "source" / "from60.h").read_text(encoding="utf-8")
    print(run(MAIN, hdr), end="")
    for name, a, b, f in (
        ("the line at 40", "#define FR60_LINE_X10 480u", "#define FR60_LINE_X10 400u", 1),
        ("a window at 53 does not break the row", "raw10 < FG60_KEEP_X10", "raw10 < 700u", 1),
        ("no pauses on the canvas", "(!g_canvas_mode || (g_cls60 & 2))", "!g_canvas_mode", 0),
        ("the strike file stays", "    if (g_inject_on == 8 && __atomic_exchange_n(&g_late60_strike_armed, 0, __ATOMIC_ACQ_REL) == 1) late60_strike_clear();\n", "", 0),
        ("at 120 Hz too", "return g_from60 && !hfr_allows_60fps_fg();", "return g_from60;", 0),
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
    on = MAIN[MAIN.index("k_beta_on[] = {"):]
    assert '"from60"' not in on[:on.index("};")], "off until it has been seen on a console"
    print("broken copies fail")


if __name__ == "__main__":
    main()
