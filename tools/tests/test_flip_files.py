#!/usr/bin/env python3
"""The files that the game's flip thread used to write or take away itself, now on the io thread (main.c MARK_LATER / STEADY_LATER, netpool.h np_log_io,
slow_file.h). A create, a truncate or an unlink waits behind the game's loading: up to 7.9 s of a picture that stands still.

A. marks of the crash guards: with the io thread running the 600th good frame touches no file; the io thread takes the mark away; the crash handler does it
   when the io thread has not come to it yet; a guard that is armed again meanwhile keeps its file, whichever of the two comes first.
B. INJECT_AFTER_FLIPS + 600: no file on the flip thread, everything once on the io thread, in the same order, for both flip counters; without an io thread at once.
C. the pool's log: no file call in np_ps4_log; the io thread writes all lines in order, the first time into a new file; lines without room are counted.
D. slow_file.h: under 0.5 s nothing, the worst one is kept until it is told.
E. setup_gate.h: no answer = the set-up waits, 30 s at most; an answer or no thread = it runs at once; the thread asks with a read, a create, an unlink and the list of modules.
Broken copies fail."""
import pathlib
import re
import subprocess
import tempfile

import host_cc

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
MAIN = (SRC / "main.c").read_text(encoding="utf-8")
NP = (SRC / "netpool.h").read_text(encoding="utf-8")
GATE = (SRC / "setup_gate.h").read_text(encoding="utf-8").replace("#pragma once\n", "")
SLOW = (SRC / "slow_file.h").read_text(encoding="utf-8").replace("#pragma once\n", "")


def fn(text: str, head: str) -> str:
    i = text.index(head)
    return text[i:text.index("\n}\n", i) + 3]


def between(text: str, a: str, b: str) -> str:
    i = text.index(a)
    return text[i:text.index(b, i)]


PRE = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#define OK(c) do { if (!(c)) { printf("line %d: %s\n", __LINE__, #c); exit(1); } } while (0)
#define LOG_DIR "/d"
#define INJECT_AFTER_FLIPS 120
#define PRODIAG_ENABLED 1
static int g_lg_async, g_in_crash; static uint32_t g_flips, g_vo_submit_flips; static char g_title_id[] = "CUSA00001";
static uint64_t now_us; static uint64_t sceKernelGetProcessTime(void) { return now_us; }
static void (*on_sleep)(void); static void sceKernelUsleep(uint32_t us) { now_us += us; if (on_sleep) on_sleep(); }
static char order[400]; static int files;                 /* what has touched the disk */
static void did(const char *s) { strcat(order, s); strcat(order, " "); files++; }
"""
A = r"""
static volatile int g_late60_strike_armed, g_camvec_strike_armed; static int g_camvec_leftover, l60_file, cam_file, pro_file;
static void late60_strike_clear(void) { did("l60-"); l60_file = 0; } static int late60_strike_write(void) { did("l60+"); l60_file = 1; return 1; }
static void vstrike_clear(const char *k) { did("cam-"); cam_file = 0; } static int vstrike_write(const char *k, int n) { did("cam+"); cam_file = n; return 1; }
static void pro_try_strike_clear(void) { did("pro-"); pro_file = 0; }
"""
A_MAIN = r"""
static void fresh(void) { order[0] = 0; files = 0; g_mark_gone = 0; l60_file = cam_file = pro_file = 1; }
static void part_a(void)
{
    fresh(); g_lg_async = 0; OK(!MARK_LATER(MG_LATE60) && !g_mark_gone);                               /* no io thread: the caller does it */
    g_lg_async = 1; OK(MARK_LATER(MG_LATE60) && MARK_LATER(MG_CAMVEC) && MARK_LATER(MG_PRO) && !files);
    marks_io(); OK(!l60_file && !cam_file && !pro_file && files == 3 && !g_mark_gone); marks_io(); OK(files == 3);
    fresh(); OK(MARK_LATER(MG_CAMVEC)); marks_crashed(); OK(!cam_file && l60_file && files == 1); marks_io(); OK(files == 1);   /* a crash in between */
    fresh(); OK(MARK_LATER(MG_LATE60)); late60_strike_write(); g_late60_strike_armed = 1; MARK_KEPT(MG_LATE60); marks_io(); OK(l60_file && files == 1);   /* armed again first */
    fresh(); g_in_crash = 1; OK(MARK_LATER(MG_LATE60)); marks_io(); OK(l60_file && g_mark_gone); marks_crashed(); OK(!l60_file); g_in_crash = 0;   /* a crash just before: its handler still has the bit */
    fresh(); g_late60_strike_armed = 0; OK(MARK_LATER(MG_LATE60)); g_late60_strike_armed = 1; marks_io(); OK(l60_file && !strcmp(order, "l60- l60+ "));       /* .. and while it is taken away */
    fresh(); g_camvec_strike_armed = 1; OK(MARK_LATER(MG_CAMVEC)); marks_io(); OK(cam_file == 1); g_late60_strike_armed = g_camvec_strike_armed = 0;
    fresh(); g_in_crash = 1; OK(MARK_LATER(MG_PRO)); marks_io(); OK(pro_file && !files); g_in_crash = 0;
}
"""
B = r"""
static int g_inject_on = 8, g_mbuf_state = 1, g_fg_off, g_adapt_early_crashes; static struct { int framegen; } g_cfg = { 1 };
static void safe_offer(void) { did("offer"); } static void safe_offer_done(void) { did("done"); } static void oom_fg_off_expire(void) { did("expire"); }
static void early_strike_path(char *p, size_t n) { snprintf(p, n, "e"); } static int sceKernelUnlink(const char *p) { did("unlink"); return 0; } static void beta_exp_steady(void) { did("steady"); }
"""
B_MAIN = r"""
static void part_b(void)
{
    order[0] = 0; files = 0; g_lg_async = 1; g_adapt_early_crashes = 1;
    for (uint32_t n = 1; n < 2000; n++) { oom_adapt_flip(n); OK(!files); }
    steady_io(); OK(!strcmp(order, "offer done expire unlink steady ")); steady_io(); OK(files == 5);
    order[0] = 0; oom_adapt_flip(720); OK(files == 5); steady_io(); OK(files == 5);   /* the other counter: nothing twice, and never on the flip thread */
    order[0] = 0; g_lg_async = 0; oom_adapt_flip(720); OK(!strcmp(order, "expire unlink steady "));
}
"""
C = r"""
static char file[40000]; static size_t file_n; static int opens, trunc_;
static int sceKernelOpen(const char *p, int f, int m) { files++; opens++; OK(!strcmp(p, "/d/netpool-CUSA00001.txt")); if (f == 0x601) { file_n = 0; trunc_++; } else OK(f == 0x209); return 5; }
static long sceKernelWrite(int fd, const void *b, size_t n) { memcpy(file + file_n, b, n); file_n += n; return (long)n; } static int sceKernelClose(int fd) { return 0; }
static void lg(const char *f, ...) { }
"""
C_MAIN = r"""
static void part_c(void)
{
    files = 0; np_log_io(); OK(!files);
    np_ps4_log("one"); now_us = 5836000u; np_ps4_log("two"); OK(!files && g_np_lines == 2);
    np_log_io(); file[file_n] = 0; OK(opens == 1 && trunc_ == 1 && strstr(file, "one\n") && strstr(file, "    5.836 f:0 two\n") && strstr(file, "one") < strstr(file, "two")); np_log_io(); OK(opens == 1);
    np_ps4_log("three"); np_log_io(); file[file_n] = 0; OK(opens == 2 && trunc_ == 1 && strstr(file, "one") && strstr(file, "three"));
    char big[300]; memset(big, 'x', 299); big[299] = 0; for (int i = 0; i < 60; i++) np_ps4_log(big);
    np_log_io(); file[file_n] = 0; OK(strstr(file, "lines lost, no room)")); np_ps4_log("after"); np_log_io(); file[file_n] = 0; OK(strstr(file, "after\n") && opens == 4);
    g_in_crash = 1; np_ps4_log("no"); np_log_io(); OK(opens == 4); g_in_crash = 0;
}
static void part_d(void)
{
    g_sf.ms = 0; uint64_t t = sf_begin(); now_us += 499999u; sf_end("a", t, 1); OK(!g_sf.ms);
    SLOW_FILE("b", now_us += 2000000u); OK(g_sf.ms == 2000u && !strcmp(g_sf.what, "b")); SLOW_FILE("c", now_us += 900000u); OK(!strcmp(g_sf.what, "b"));
    SLOW_FILE("d", now_us += 7900000u); OK(g_sf.ms == 7900u && !strcmp(g_sf.what, "d"));
}
static int g_late60_active, g_safe_early = 1, g_ss_miss_new; static int safe_marker(int op) { did(op == 2 ? "reached" : "?"); return 1; }
static void safe_arrived(void) { did("arrived"); } static void ss_miss_drop(void) { did("miss-"); }
static volatile int g_lg_early; static int n_drain, asks; static void lg_drain(void) { n_drain++; }
static int made; static void *(*thr)(void *); typedef int OrbisPthread;
static int scePthreadCreate(OrbisPthread *t, const void *a, void *(*f)(void *), void *x, const char *n) { thr = f; return made; }
static int d_open, d_read, d_unl, d_mods; static void crash_load_modules(void) { d_mods++; } static long sceKernelRead(int fd, void *b, size_t n) { d_read++; return 1; }
#define sceKernelOpen(p, f, m) (d_open++, now_us += 2100000u, 5)
#define sceKernelUnlink(p) (d_unl += !strcmp(p, "/d/gate.tmp"))
__GATE__
static int crash_rotate_stale(void) { did("rotate"); return 1; }
static void slept(void) { asks--; if (asks == 8) g_flips = 1; if (!asks) g_gate = GATE_ASKED; }
static void part_e(void)
{
    OK(!gate_busy(120)); made = -1; gate_park(); OK(g_gate == GATE_NONE && !gate_busy(120));       /* no thread: as it always has been */
    made = 0; gate_park(); OK(g_gate == GATE_PARKED); gate_park(); gate_ask(); OK(g_gate == GATE_ASKED && gate_busy(120));
    now_us += GATE_WAIT_US - 1u; OK(gate_busy(120)); now_us += 1u; OK(!gate_busy(120));             /* never longer */
    g_gate = GATE_PARKED; OK(gate_busy(120) && g_gate == GATE_ASKED); g_lg_early = 1; n_drain = 0; order[0] = 0; thr(NULL); OK(!g_lg_early && n_drain == 1 && !strcmp(order, "rotate reached arrived miss- "));
    order[0] = 0; g_ss_miss_new = 1; gate_marks(); g_safe_early = 0; gate_marks(); g_safe_early = g_late60_active = 1; gate_marks(); g_late60_active = g_ss_miss_new = 0; OK(!strcmp(order, "rotate reached arrived rotate rotate ")); OK(d_open == 2 && d_read == 1 && d_unl == 1 && d_mods == 1 && gate_done() && g_gate == GATE_FREE && !gate_busy(120)); gate_ask(); OK(!gate_busy(120));
    OK(GATE_ASK_AT < INJECT_AFTER_FLIPS);
    /* the lines of the first flips: none before flip 1, then the gate's thread writes them every 10 ms until it is asked */
    g_gate = GATE_PARKED; g_flips = 0; n_drain = 0; asks = 12; on_sleep = slept; thr(NULL); on_sleep = NULL; OK(n_drain == 10 && !g_lg_early); g_flips = 0;   /* 8 .. 0, and the last one */
    /* the frames behind a late set-up are counted from it: 720 comes once, 600 flips later, and nothing of 120 .. 719 before */
    g_gate_late = 0; OK(gate_flips(119) == 119 && gate_flips(720) == 720); g_gate = GATE_PARKED; now_us += 1000000u; int at = 0, n720 = 0;
    for (uint32_t n = 1; n <= 2000; n++) {
        const uint32_t g = gate_flips(n); OK(n >= 1000 || g <= INJECT_AFTER_FLIPS); if (g == 720) { n720++; at = (int)n; }
        if (n >= 120 && n < 1000) OK(gate_busy(n)); if (n == 1000) { g_gate = GATE_FREE; OK(!gate_busy(n)); }
    }
    OK(n720 == 1 && at == 1600); g_gate_late = 0;
}
int main(void) { part_a(); part_b(); part_c(); part_d(); part_e(); puts("ok"); return 0; }
"""


def source(main: str, np: str) -> str:
    macros = between(main, "enum { MG_LATE60 = 1", "static volatile int g_late60_strike_armed")
    marks = between(main, "static void marks_clear(int m)\n", "static void camvec_boot(void)")
    steady = between(main, "static volatile int g_steady_due", "#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE\n    if (g_oom_adapt_test") + "}\n" + fn(main, "static void steady_io(void)")
    log = between(np, "static uint32_t g_np_lines = 0;", "static void np_logf(")
    gate = between(main, "static volatile uint32_t g_gate_late;", "static int save_adapt_ini(void)")
    return PRE + gate + SLOW + A + macros + marks + A_MAIN + B + steady + B_MAIN + "#define NP_LINES_MAX 6000u\n" + C + log + C_MAIN.replace("__GATE__", GATE)


def run(src: str) -> bool:
    with tempfile.TemporaryDirectory() as d:
        c, exe = pathlib.Path(d) / "t.c", pathlib.Path(d) / "t.exe"
        c.write_text(src, encoding="utf-8", newline="\n")
        subprocess.run(host_cc.cmd("-std=gnu11", "-O1", "-w", str(c), "-o", str(exe)), check=True)
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
        return r.returncode == 0 and r.stdout.strip() == "ok" or (print(r.stdout.strip()[:200]), False)[1]


BROKEN = [
    ("the crash handler forgets it", "m", "static void __attribute__((unused)) marks_crashed(void) { marks_clear(__atomic_exchange_n(&g_mark_gone, 0, __ATOMIC_ACQ_REL)); }", "static void __attribute__((unused)) marks_crashed(void) { }"),
    ("a guard armed meanwhile loses its file", "m", "== 1) (void)late60_strike_write();", "== 9) (void)late60_strike_write();"),
    ("on the flip thread after all", "m", "    if (!g_lg_async) return 0;\n    __atomic_compare", "    return 0;\n    __atomic_compare"),
    ("the io thread puts it off as well", "m", "    if (n == STEADY_IO) n = INJECT_AFTER_FLIPS + 600;\n", ""),
    ("every pass makes the file new", "n", "made ? 0x209 : 0x601", "0x601"),
    ("lost lines are not told", "n", "if (lost) {", "if (0) {"),
]


def main() -> None:
    assert run(source(MAIN, NP))
    for name, where, a, b in BROKEN:
        t = MAIN if where == "m" else NP
        assert t.count(a) == 1, name
        assert not run(source(t.replace(a, b), NP) if where == "m" else source(MAIN, t.replace(a, b))), "NOT caught: " + name
    # both flip hooks ask, and both set-ups wait
    assert MAIN.count("== GATE_ASK_AT) gate_ask();") == 2 and MAIN.count("gate_busy(") == 2 and MAIN.count("        gate_park();") == 1
    assert "const int busy = gate_busy(g_flips);" in MAIN and "g_np_deferred = (NP_HOLD() && !np_loader_gone()) || busy;" in MAIN
    ctx = MAIN[MAIN.index("static void vout_fg_ctx_init(uint32_t handle, int from_vout)\n{"):]
    i = ctx.index("if (!gate_done()) {")
    assert i < ctx.index("safe_marker(2);") < ctx.index("ss_miss_drop();") < ctx.index("        }\n", i) < ctx.index("safe_try_activate(")   # never twice, and before the set-up
    io = fn(MAIN, "static void *io_thread(void *arg)")
    assert io.index("steady_io();") < io.index("marks_io();") < io.index("np_log_io();") < io.index("guards_rest_io(")
    assert "#define CAMVEC_CRASHED() do { marks_crashed(); camvec_crashed(); } while (0)" in MAIN
    for head, clear in (("late60", "late60_strike_clear();"), ("camvec", 'vstrike_clear("camvec");'), ("pro_cv", "pro_try_strike_clear();")):
        body = fn(MAIN, f"static void {head}_note_good_fg_frame(void)")
        assert re.search(r"if \(!MARK_LATER\(MG_\w+\)\) " + re.escape(clear), body), head
    print(f"test_flip_files: OK, {len(BROKEN)} broken copies fail")


if __name__ == "__main__":
    main()
