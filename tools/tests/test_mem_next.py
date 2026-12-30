#!/usr/bin/env python3
"""mem_next (main.c): a player whose start was refused for want of memory is told which of the two cases it is: one more start, or never.

In the players' reports of 2.38 generation ran in 50 of 139 starts right behind a first refusal and in 4 of 35 behind a second one, and every first refusal read
like the last word. The real rule on files in memory, over a series of starts, with every place that speaks about it: the notification (vnotify.c), the row of the
menu and its offer of a restart (opt_status.h), the line next= of last-<TITLE>.txt (last_run.h) and the sentence of CHECK-UP (launcher/src/checkup.h).
The lines that the log and the session record had stay as they are. Broken copies fail."""
import pathlib
import re
import subprocess
import sys

import host_cc

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "mem_next"


def read(p: pathlib.Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


MAIN, LAST, MEMO, CANVRES = read(SRC / "main.c"), read(SRC / "last_run.h"), read(SRC / "busy_memo.h"), read(SRC / "canvas_reserve.h")
LMAIN = read(ROOT / "launcher" / "src" / "main.c")
FS = (HERE / "test_start_mark.py").read_text(encoding="utf-8")
FS = FS[FS.index('PRE = r"""') + 10:FS.index("static char g_said[600];")]


def fn(s: str, head: str) -> str:
    i = s.index(head)
    return s[i:s.index("\n}\n", i) + 3]


def cut(s: str, a: str, b: str) -> str:
    i = s.index(a)
    return s[i:s.index(b, i)]


C = r"""
#define VN_HOST 1
#include "vnotify.c"
#include "opt_status.h"
@WHY@
#include "checkup.h"
uint64_t vn_now(void) { return 1; }
void vn_host_send(const char *t) { (void)t; }
int vn_host_flag(char *b, int cap) { (void)b; (void)cap; return -1; }
static char g_ver[16] = "9.9";
#define VCFG_TRACE_VERSION g_ver
#define VCFG_NETPOOL 1
static char g_said[400];
#define STAGE(...) snprintf(g_said, sizeof(g_said), __VA_ARGS__)
static const char *g_title_id = "CUSA00001";
static int g_ladder_wrote_memo, g_memo_boots, g_cr_next, g_ss_refused = -1, g_ss_enabled = 1, g_canvas_mode = 1, g_bench_enabled, g_memo_canvas_next, g_early, g_nopool;
static struct { int shave_mode, reg_mode, render_mode, fg_mult, target_hz; } g_cfg = { .fg_mult = 2, .target_hz = 60 };
static int g_full;                                    /* no room on the disk */
static struct { int forced; } g_np;
static const char *g_ladder_tag_last = "none";
static int ss_memo_read(void) { return g_early; }
static int np_strike_read(void) { return g_nopool; }
static char g_toast[160];
static void say(uint32_t k, uint32_t a, uint32_t b, const char *s) { vn_format(g_toast, sizeof(g_toast), k, a, b, s); }
#define vn_event_full say
@REAL@
static int bad;
#define CHECK(c, ...) do { if (!(c)) { bad++; printf("FAIL line %d: %s: ", __LINE__, #c); printf(__VA_ARGS__); printf("\n"); } } while (0)
static CuOut g_cu;
/* what the player sees after a refusal. 1: one more start, in every place; 0: never, in every place; else they do not agree */
static int told(int detected60)
{
    OptState s; CuIn in; LastRun r; char d[80];
    memset(&s, 0, sizeof(s)); memset(&in, 0, sizeof(in)); memset(&r, 0, sizeof(r));
    s.framegen = s.started = 1; s.fps_lock = 60; s.target_hz = s.out_hz = 60; s.mem_next = g_mem_next == 1;
    opt_norm_reason(s.fg_why, sizeof(s.fg_why), "INERT: SAFE CANVAS LOWMEM");
    const OptStat row = opt_row_stat(&s, OPT_ROW_FG);
    opt_row_detail(d, sizeof(d), OPT_ROW_FG, row);
    struct { int next; } x;
    s.detected_60fps = detected60;
    @NEXT@
    r.have = 1; r.next = x.next; r.hz = 60; r.own = r.shown = 300; r.secs = 60; r.play = 100; r.lock = 60; r.pct = r.all = 0; snprintf(r.why, sizeof(r.why), "%s", lr_why_word(opt_fg(&s).why));
    in.last = r; in.fg = 1; in.fg_ver = 1; in.hz = in.lock = 60;
    cu_judge(&in, &g_cu);
    const int note = strcmp(g_toast, VN_MEM_NEXT) ? strcmp(g_toast, VN_MEM_NONE) ? 9 : 0 : 1;
    const int menu = !strcmp(d, "FG: low memory, restart the game") && opt_wants_restart(row) ? 1 : !strcmp(d, "FG: no free memory in this game") && !opt_wants_restart(row) ? 0 : 9;
    const int app = strstr(g_cu.say, "One more start is needed") && strstr(g_cu.note, "frames are expected") ? 1 : !strcmp(g_cu.say, "This game leaves no memory for generated frames.") && !strstr(g_cu.note, "start") ? 0 : 9;
    CHECK(!strcmp(opt_fg(&s).why, "safe canvas lowmem"), "the log keeps its word: %s", opt_fg(&s).why);
    if (note != menu || menu != app) { printf("  '%s' | '%s' | '%s'\n", g_toast, d, g_cu.say); return 9; }
    return note;
}
static void start(void) { g_mem_next = -1; g_ss_refused = -1; g_ladder_wrote_memo = g_cr_next = g_early = g_nopool = g_np.forced = 0; g_toast[0] = 0; g_ladder_tag_last = "scan_only"; }
enum { NOTHING, EARLY, CANVRES, MEMO_, NOPOOL, WAYS };
static void leave(int way)     /* what the refusal has written */
{
    if (way == EARLY) { g_early = 1; g_ss_refused = 1; }
    if (way == CANVRES) { g_cr_next = 1; g_ss_refused = 1; }
    if (way == MEMO_) { g_ladder_wrote_memo = g_memo_boots = 1; g_ladder_tag_last = "classic_memo"; }
    if (way == NOPOOL) { g_np.forced = 1; g_nopool = 1; }
}
static int refuse(int way)     /* a start that is refused at frame 120, as ladder_finish_frame120 says it */
{
    start(); leave(way);
    if (way == MEMO_) memo_next_notice(131u, 0x80000000u, "CANVAS LOWMEM");
    else { char cfr[80]; snprintf(cfr, sizeof(cfr), "%s%s", "CANVAS LOWMEM", mem_next(mem_left()) ? " RESTART" : ""); vn_event_full(VN_LADDER_SCAN_ONLY, 131u, 0x80000000u, cfr); }
    return told(0);
}
static void fresh(void) { memset(g_fs, 0, sizeof(g_fs)); start(); }
int main(void)
{
    /* the first refusal: one more start wherever it has left something, else never */
    for (int w = 0; w < WAYS; w++) { fresh(); CHECK(refuse(w) == (w != NOTHING), "way %d: %s", w, g_toast); CHECK(find("/d/lowmem-CUSA00001.txt") != 0, "noted"); }
    /* the second in a row: never, whatever that one has left; and so the third */
    for (int w = 1; w < WAYS; w++) for (int v = 0; v < WAYS; v++) { fresh(); CHECK(refuse(w) == 1 && refuse(v) == 0 && refuse(w) == 0, "%d then %d: %s", w, v, g_toast); }
    /* the console's CUSA17419: refused, then it runs. A refusal weeks later is a first one again */
    fresh(); CHECK(refuse(CANVRES) == 1, "1"); start(); mem_next_over(); CHECK(!find("/d/lowmem-CUSA00001.txt") && g_mem_next == -1, "forgotten"); CHECK(refuse(EARLY) == 1, "a first one again");
    /* a mark of another version is no second start */
    fresh(); refuse(MEMO_); strcpy(g_ver, "9.10"); CHECK(refuse(CANVRES) == 1, "another version: %s", g_toast); CHECK(refuse(CANVRES) == 0, "%s", g_toast);
    /* with another Upscaling, multiplier or output rate a refusal is a first one again: twice short with x3 says nothing about x2. Back to the old set: the same */
    for (int k = 0; k < 3; k++) {
        int *v = k == 0 ? &g_cfg.render_mode : k == 1 ? &g_cfg.fg_mult : &g_cfg.target_hz, keep = *v;
        fresh(); *v = k == 2 ? 120 : 3; CHECK(refuse(MEMO_) == 1 && refuse(CANVRES) == 0, "setting %d: %s", k, g_toast); *v = keep; CHECK(refuse(EARLY) == 1, "setting %d changed: %s", k, g_toast); CHECK(refuse(EARLY) == 0, "%s", g_toast);
    }
    /* it cannot be noted: nothing is promised, or every start would promise it */
    fresh(); g_full = 1; for (int k = 0; k < 3; k++) CHECK(refuse(MEMO_) == 0, "disk full: %s", g_toast); g_full = 0;
    /* CHECK-UP: the last word goes when Upscaling or the rate has changed in the app since */
    { CuIn in; memset(&in, 0, sizeof(in)); in.last.have = in.fg = in.fg_ver = 1; in.last.hz = 120; in.last.own = 300; in.last.secs = in.last.play = 60; in.last.ups = in.ups = 2; in.last.lock = in.lock = 60; in.hz = 120; strcpy(in.last.why, "memory");
      cu_judge(&in, &g_cu); CHECK(!strcmp(g_cu.say, "This game leaves no memory for generated frames."), "%s", g_cu.say);
      in.ups = 0; cu_judge(&in, &g_cu); CHECK(strstr(g_cu.say, "start the game once more"), "%s", g_cu.say); in.ups = 2; in.hz = 60; cu_judge(&in, &g_cu); CHECK(strstr(g_cu.say, "start the game once more"), "%s", g_cu.say); }
    /* one start, one word: refused at frame 120 and again when the game drops to 30 */
    fresh(); refuse(MEMO_); CHECK(mem_next(1) == 1 && mem_next(0) == 1, "the same start"); fresh(); refuse(NOTHING); CHECK(mem_next(1) == 0, "the same start");
    /* the lesson is of no use to the next start: the memo that nobody reads (FG path NEW), the reserve that this profile does not take */
    fresh(); start(); leave(MEMO_); g_memo_boots = 0; CHECK(!mem_left(), "FG path NEW"); start(); leave(EARLY); g_cfg.shave_mode = 2; CHECK(!mem_left(), "profile"); g_cfg.shave_mode = 0; CHECK(mem_left(), "profile");
    start(); g_ss_refused = 1; CHECK(!mem_left(), "the file could not be written"); start(); g_early = 1; CHECK(!mem_left(), "the reserve of an earlier start");
    /* a refusal for something else keeps its own words, and next= its old meaning */
    fresh(); start(); g_memo_boots = g_ladder_wrote_memo = 1; memo_next_notice(0u, 0x80000000u, "CANVAS GPU BUSY"); CHECK(strstr(g_toast, "GPU too busy - restart the game") && g_mem_next == -1 && !find("/d/lowmem-CUSA00001.txt"), "%s", g_toast);
    { OptState s; struct { int next; } x; memset(&s, 0, sizeof(s)); g_ladder_tag_last = "classic_memo"; @NEXT@ CHECK(x.next == 1, "busy"); g_ladder_tag_last = "scan_only"; @NEXT@ CHECK(x.next == 0, "none"); }
    puts(bad ? "FAILED" : "ok");
    return bad != 0;
}
"""


def real(main: str) -> str:
    rule = cut(main, "static int g_mem_next = -1;", "// BETAFIX4 A (busy_memo.h gbm_late_decide)")
    want = fn(main, "static int ss_want(int flag, int canvas,")
    text = fn(main, "static int flag_fd_text(") + "#define sceKernelWrite(fd, b, n) (g_full ? -1 : sceKernelWrite(fd, b, n))\n"
    nxt = cut(LAST, "    x.next = ", "\n")
    why = fn(LAST, "static inline const char *lr_why_word(")
    return FS + C.replace("@REAL@", text + want + rule).replace("@NEXT@", nxt).replace("@WHY@", why)


def run(name: str, main: str) -> tuple[int, str]:
    OUT.mkdir(parents=True, exist_ok=True)
    c, exe = OUT / f"{name}.c", OUT / f"{name}.exe"
    c.write_text(real(main), encoding="utf-8", newline="\n")
    subprocess.run(host_cc.cmd("-std=gnu11", "-O1", "-w", "-I", str(SRC), "-I", str(ROOT / "launcher" / "src"), str(c), "-o", str(exe)), check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout


BROKEN = (
    ("the second time invites too", "g_mem_next = left && !again && noted;", "g_mem_next = left && noted;"),
    ("nothing left invites", "g_mem_next = left && !again && noted;", "g_mem_next = !again && noted;"),
    ("no mark", "&& (long)sceKernelWrite(fd, now, (size_t)n) == n;", ";"),
    ("promised without a mark", "left && !again && noted;", "left && !again;"),
    ("only the version", "&& !strcmp(t, now);", "&& strstr(t, \" v=9.9\") != 0;"),
    ("no Upscaling in it", "g_cfg.render_mode, g_cfg.fg_mult, g_cfg.target_hz, VCFG_TRACE_VERSION);\n    const int again", "0, g_cfg.fg_mult, g_cfg.target_hz, VCFG_TRACE_VERSION);\n    const int again"),
    ("never forgotten", "    sceKernelUnlink(p);\n    g_mem_next = -1;", "    g_mem_next = -1;"),
    ("asked twice", "    if (g_mem_next >= 0) return g_mem_next;   // one start, one word\n", ""),
    ("the canvas reserve is no lesson", " || g_cr_next) return 1;", ") return 1;"),
    ("a title without its pool", "    if (g_np.forced && np_strike_read()) return 1;\n", ""),
    ("a memo that nobody reads", "(g_ladder_wrote_memo && g_memo_boots) || g_cr_next", "g_ladder_wrote_memo || g_cr_next"),
)


def main() -> int:
    rc, out = run("ok", MAIN)
    print(out.strip()[-2500:])
    assert rc == 0
    for name, a, b in BROKEN:
        assert MAIN.count(a) == 1, (name, MAIN.count(a))
        rc, out = run("broken", MAIN.replace(a, b))
        assert rc == 1, f"not caught: {name}"
    print(len(BROKEN), "broken copies")
    # where it is asked: both refusals of the ladder and the classic one, and forgotten when generation runs
    lad = fn(MAIN, "static void ladder_finish_frame120(uint32_t handle)\n{")
    assert "if (fg_live) mem_next_over();" in lad and lad.count("mem_next(mem_left())") == 2 and "memo_next_notice(" in lad
    assert "s->mem_next = g_mem_next == 1;" in MAIN and "fg = opt_fg_row(&os);" in MAIN
    pr = fn(CANVRES, "static void pr_on_refuse(int fits)\n{")
    assert "if ((g_cr_next = cr_save(&m)) != 0)" in pr and "st == CR_WAIT" in pr   # a PS4 Pro learns on the classic path
    # the words that the log and the record had, read on the server
    for line in ('snprintf(g_inert_reason, sizeof(g_inert_reason), "INERT: SAFE %s", why);', 'STAGE("safe mode frame %u: refused (%s) -> the game stays native", g_flips, why);',
                 '"%s (%s: need=0x%zx free=0x%zx short=0x%zx %u.%uMB, fmt=0x%x) -> native + scan-only%s"', '"canvas failed (%s: need=0x%zx free=0x%zx short=0x%zx %u.%uMB, fmt=0x%x) -> classic-%s.auto written; native + "',
                 '"classic 2.36 from plugin_load also refused (%s) -> native + scan-only"', 'STAGE("LADDER step %d (%s): %s%s | DM free 64K=0x%zx 2M=0x%zx ours=0x%zx flex=0x%zx pool=%uMB fmt=0x%x",'):
        assert MAIN.count(line) == 1, line
    assert '"lowmem-%s.txt" };' in LMAIN[LMAIN.index("static void do_retry_game(App *a)"):][:1500]   # RETRY starts anew
    # nobody else calls the first refusal the last word, or invites after the last one
    for f in ("vnotify.c", "opt_status.h"):
        assert not re.search(r'"VCFG: [^"]*low memory[^"]*restart', read(SRC / f)), f
    print("test_mem_next: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
