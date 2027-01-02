#!/usr/bin/env python3
"""The guards of a late start (late60-<T>.strike) and of the camera path (camvec-<T>.strike): a game the player closes in the PS menu says nothing.

CUSA09171 ran without generation in every start of the version: two starts were closed soon behind the late start, and the guard took them for two crashes.
The real strikes, guards_rest_io, the look of start_mark.h, from60_mark and the crash handler's part of main.c / debug_hooks.h, on files in memory with a PS
menu, a flip queue and pairs: closed many times, crashes, ends nobody can explain, a picture that stood still, the way back from the menu, both guards at
once, a game that is left at 60 while the menu is open, 120 Hz, an update. Broken copies fail."""
import subprocess

import test_start_mark as S

MAIN, HOOKS, fn, cut = S.MAIN, S.HOOKS, S.fn, S.cut
OUT = S.ROOT / "build" / "tests" / "guard_rest"

STUB = r"""
#undef lg
static void lg(const char *f, ...) { (void)f; }
static int g_alone; static int full_state(void) { return g_alone; } static struct { int rest, look; } g_f60_rest;
static int g_off; static int fg_live_now(void) { return !g_off; }
static volatile int g_mem_hibernating, cv_fault; static int g_canvas_mode = 1, g_inject_on = 8, g_fg60_hold;
static volatile int g_late60_strike_armed; static volatile uint32_t g_late60_fg_good;
static uint32_t g_bw = 1920u, g_bh = 1080u, g_t_dfmt = 10u, g_cv_scanout_fmt; static int g_fmt_supported = 1; static struct { uint32_t format; } g_attr;
static int late60_scope_ok(int a, uint32_t b, uint32_t c, int d, uint32_t e, uint32_t f) { return 1; } static int late60_decide(const char *a, const char *b) { return 1; }
#define LATE60_FORCED 2
#define LATE60_GOOD_FG_FRAMES 600u
"""

TEST = r"""
static int bad;
#define CHECK(c, ...) do { if (!(c)) { bad++; printf("FAIL line %d: %s: ", __LINE__, #c); printf(__VA_ARGS__); printf("\n"); } } while (0)
static uint64_t g_now = 1000000;
#define L LOG_DIR "/late60-CUSA00001.strike"
#define C LOG_DIR "/camvec-CUSA00001.strike"
/* plugin_load; bit 0: the late start is off for the version, bit 1: the camera path */
static int start(void)
{
    g_late60_strike_armed = g_camvec_strike_armed = g_in_crash = g_menu = g_hidden = g_stands = g_queue = g_alone = g_off = 0; g_f60_rest.rest = g_f60_rest.look = 0; g_out_hz = 60;
    const int l = late60_strike_read(), c = vstrike_read("camvec");
    g_late60_leftover = l == 1; g_camvec_leftover = c >= 1;
    if (l < 2) { CHECK(late60_strike_write(), "l"); g_late60_fg_good = 0; g_late60_strike_armed = 1; }
    if (c < 2) CHECK(camvec_strike_arm(), "c");
    return (l >= 2) | (c >= 2) << 1;
}
static int g_dead_io;
static void run(double s) { for (uint64_t end = g_now + (uint64_t)(s * 1e6); g_now < end; g_now += 33333) { if (!g_stands) { g_flips++; if (!g_off && !g_alone) { g_vs.fg_hits++; late60_note_good_fg_frame(); camvec_note_good_fg_frame(); } } if (!g_dead_io) guards_rest_io(g_now); } }
static void menu(double s) { g_menu = 1; run(s); }
static void crash(void)
{
    const int left_alone = 0;
    g_in_crash = 1; camvec_crashed();
@CRASH@
    run(2);
}
static void fresh(void) { memset(g_fs, 0, sizeof(g_fs)); }
static int none(void) { return !find(L) && !find(C); }
int main(void)
{
    static const double at[] = { .5, 5, 12, 19 };
    /* closed in the menu, at any time before the 600 frames, as often as it happens; also when a start before had left a mark that nobody can explain: it stays as it was */
    for (int i = 0; i < 4; i++) {
        fresh(); for (int k = 0; k < 10; k++) { CHECK(!start(), "closed at %.1f s, %d", at[i], k); CHECK(!strcmp(text(L), "late60 1\n") && !strcmp(text(C), "camvec 1\n"), "%s%s", text(L), text(C)); run(at[i]); menu(1.4); CHECK(none(), "a mark is left"); }
        fresh(); start(); run(3); for (int k = 0; k < 10; k++) { CHECK(!start(), "behind one, %d", k); CHECK(!strcmp(text(L), "late60 2\n") && !strcmp(text(C), "camvec 2\n"), "%s", text(L)); run(at[i]); menu(1.4); CHECK(!strcmp(text(L), "late60 1\n") && !strcmp(text(C), "camvec 1\n"), "%s%s", text(L), text(C)); }
        start(); run(5); CHECK(start() == 3, "the second one nobody can explain");
    }
    /* in the background, and a minute behind the menu, moving or not */
    fresh(); for (int k = 0; k < 4; k++) { CHECK(!start(), "%d", k); run(5); g_hidden = 1; run(1.4); }
    fresh(); for (int k = 0; k < 4; k++) { CHECK(!start(), "rests, %d", k); run(5); g_menu = 1; g_stands = k & 1; run(60); }
    /* a crash: the late start is off at once, as ever, also behind the menu; the camera path behind the second one */
    for (int m = 0; m < 2; m++) { fresh(); start(); run(5); if (m) { menu(3); CHECK(none(), "away"); } crash(); CHECK(!strcmp(text(L), "late60 2\n") && !strcmp(text(C), "camvec 1\n"), "%s%s", text(L), text(C)); CHECK(start() == 1, "late"); run(5); if (m) menu(3); crash(); CHECK(start() == 3, "both"); }
    /* ends nobody can explain: in front, or the console does not answer, or 120 Hz: two in a row */
    for (int w = 0; w < 3; w++) { fresh(); for (int k = 0; k < 3; k++) { const int off = start(); CHECK(off == (k == 2 ? 3 : 0), "way %d, %d: %d", w, k, off); if (off) break; g_status_fails = w == 1; if (w == 2) g_out_hz = 120; run(6); if (w) menu(1.4); } g_status_fails = 0; g_out_hz = 60; }
    /* the picture stood still, then the player closed it: with flips in the queue behind 5 s, else behind 20; also when the menu was opened before that */
    for (int w = 0; w < 3; w++) { fresh(); for (int k = 0; k < 2; k++) { CHECK(!start(), "still %d", w); run(5); g_stands = 1; g_queue = w != 1; run(w == 0 ? 6 : w == 1 ? 21 : 2); menu(w == 2 ? 5 : 1.4); CHECK(find(L) && find(C), "way %d: no mark of a stand-still", w); } CHECK(start() == 3, "still %d twice", w); }
    /* a loading screen that is closed is none */
    fresh(); for (int k = 0; k < 4; k++) { CHECK(!start(), "loading %d", k); run(4); g_stands = 1; g_queue = 0; run(12); menu(1.4); }
    /* the io thread hangs with the game: the mark is there */
    fresh(); start(); run(5); g_dead_io = 1; g_stands = 1; menu(3); g_dead_io = 0; CHECK(find(L) && find(C), "hang");
    /* back in the game: guarded again within half a second, frames behind the menu do not count, and 600 of the others end it for good */
    fresh(); start(); run(5); const uint32_t n0 = g_late60_fg_good; menu(30); CHECK(none() && g_late60_fg_good <= n0 + 9u && g_camvec_fg_good == g_late60_fg_good, "%u of %u", g_late60_fg_good, n0);
    g_menu = 0; run(.5); CHECK(!strcmp(text(L), "late60 1\n") && !strcmp(text(C), "camvec 1\n") && g_late60_strike_armed == 1 && g_camvec_strike_armed == 1, "back");
    run(20); CHECK(none() && !g_late60_strike_armed && !g_camvec_strike_armed, "proven"); g_calls = 0; menu(5); g_menu = 0; run(5); CHECK(none() && !g_calls, "over, and nobody asks any more: %d", g_calls);
    /* switched off in the menu of ours meanwhile: no pairs, no mark; it comes with them */
    fresh(); start(); run(5); menu(2); g_off = 1; g_menu = 0; run(5); CHECK(none(), "off"); g_off = 0; run(.5); CHECK(find(L) && find(C), "on");
    /* FULL RATE: left alone, both */
    fresh(); start(); run(5); g_alone = 1; run(1); CHECK(none(), "alone"); g_alone = 2; run(1); CHECK(none(), "a look"); g_alone = 0; run(.5); CHECK(find(L) && find(C), "with the pairs");
    /* the flip thread leaves the game at 60 (from60_mark) while the menu is open, or before: one of the two brings the marks back, and none is lost */
    fresh(); start(); run(5); menu(1); from60_mark(1); CHECK(none(), "both away"); from60_mark(0); g_menu = 0; run(.5); CHECK(find(L) && find(C) && g_late60_strike_armed == 1 && g_camvec_strike_armed == 1, "the io thread's");
    fresh(); start(); run(5); from60_mark(1); menu(1); CHECK(none(), "both away"); g_menu = 0; run(.5); CHECK(none(), "its own"); from60_mark(0); CHECK(find(L) && find(C) && g_late60_strike_armed == 1 && g_camvec_strike_armed == 1, "the flip thread's");
    /* taken back while the menu is open: nothing comes back */
    fresh(); start(); run(5); menu(1); g_late60_strike_armed = 0; camvec_strike_drop(); g_menu = 0; run(2); CHECK(none(), "dropped");
    puts(bad ? "FAILED" : "ok");
    return bad != 0;
}
"""


def real(main: str) -> str:
    a = HOOKS.index("    if (g_late60_strike_armed && !SEARCH_HIT")
    handler = "#define SEARCH_HIT 0\n" + HOOKS[a:HOOKS.index("#ifndef PRO_END_KNOWN", a)]
    cute = "static void __attribute__((unused)) "
    body = STUB + "#define MARK_LATER(m) 0\n#define MARK_KEPT(m)\n" + cut(main, "static int g_late60_leftover = 0;", "\n") + "\n"
    body += "".join(fn(main, h) for h in ("static char start_front(", "static char pro_front_look(", cute + "late60_strike_path(", "static int __attribute__((unused)) late60_strike_read(",
                                          "static int __attribute__((unused)) late60_strike_write(", cute + "late60_strike_clear("))
    body += cut(main, "/* CAMPUB core */", "/* end CAMPUB core */") + fn(main, "static void late60_note_good_fg_frame(void)\n{") + fn(main, "static void from60_mark(int alone)\n{")
    return S.PRE + S.MARK.replace("#pragma once\n", "") + body + TEST.replace("@CRASH@", handler)


def run(name: str, main: str) -> tuple[int, str]:
    OUT.mkdir(parents=True, exist_ok=True)
    c, exe = OUT / f"{name}.c", OUT / f"{name}.exe"
    c.write_text(real(main), encoding="utf-8", newline="\n")
    subprocess.run(S.host_cc.cmd("-std=gnu11", "-O1", "-w", str(c), "-o", str(exe)), check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout


BROKEN = (
    ("the menu is not looked at", "away = alone || f == SM_LEFT;", "away = alone;"),
    ("a stand-still says nothing", "back = !away && !looks && (f == SM_STILL || fg_live_now() == 1);", "back = !away && !looks && f != SM_STILL && fg_live_now() == 1;"),
    ("it stays away", "    if (want == 2 && back && put()", "    if (0 && put()"),
    ("a closed game wipes the one before", 'if (g_late60_leftover) vstrike_write("late60", 1); else late60_strike_clear();', "late60_strike_clear();"),
    ("only the camera path's", "guard_rest(&g_late60_strike_armed, away, back, late60_strike_write, late60_found)", "0"),
    ("only the late start's", "guard_rest(&g_camvec_strike_armed, away, back, camvec_put, camvec_found)", "0"),
    ("the flip thread takes over what it has not taken", "if (__atomic_compare_exchange_n(&g_late60_strike_armed, &l, 0, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {", "if (__atomic_exchange_n(&g_late60_strike_armed, 0, __ATOMIC_ACQ_REL) == 1) {"),
    ("frames behind the menu count", "    if (__atomic_load_n(&g_late60_strike_armed, __ATOMIC_RELAXED) != 1) return;", "    if (!__atomic_load_n(&g_late60_strike_armed, __ATOMIC_RELAXED)) return;"),
    ("switched off counts", "|| fg_live_now() == 1);", "|| 1);"),
    ("a look for ever", "{ if (look.t) memset(&look, 0, sizeof(look)); return; }", "{ }"),
    ("a crash behind the menu says nothing", "== 2) vstrike_write(\"camvec\", g_camvec_leftover + 1);", "== 3) vstrike_write(\"camvec\", g_camvec_leftover + 1);"),
)


def main() -> None:
    rc, out = run("real", MAIN)
    print(out, end="")
    if rc:
        raise SystemExit("test_guard_rest: FAILED")
    for i, (name, a, b) in enumerate(BROKEN):
        assert MAIN.count(a) == 1, (name, MAIN.count(a))
        if run(f"broken{i}", MAIN.replace(a, b))[0] == 0:
            raise SystemExit(f"NOT caught: {name}")
    up = MAIN[MAIN.index("static void check_title_version_upgrade(void)"):]   # an update takes both away before they are read, also the ones of the old rule
    up = up[:up.index("\n}\n")]
    assert all(f'LOG_DIR "/{k}-%s.strike", g_title_id);' in up for k in ("late60", "camvec")) and "strcmp(buf, VCFG_TRACE_VERSION) == 0) return;" in up
    load = MAIN.index("\n    check_title_version_upgrade();")
    assert load < MAIN.index("late60_strike_read() : 0;") and load < MAIN.index("camvec_boot();   // CAMPUB")
    io = MAIN[MAIN.index("static void *io_thread(void *arg)\n{"):]
    assert io.index("__atomic_exchange_n(&g_io_gate, 1u") < io.index("guards_rest_io(")   # not while a late start is being set up
    print(f"test_guard_rest: OK, {len(BROKEN)} broken copies fail")


if __name__ == "__main__":
    main()
