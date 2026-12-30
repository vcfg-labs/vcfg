#!/usr/bin/env python3
"""search_mark.h: a crash in the search for a game's vectors ends the search in this version, never the generation of frames.

The real header, crash branch and io step on one file in memory, start after start: a crash inside a walk; an early one while the search runs; the start
after it, without a search, that crashes too; one behind a refused allocation, one in the middle of the game; games that are closed, that end without a word
once and twice, a console that stands still; another version. Then the order in the crash handler and the names the app knows. Broken copies fail."""
import pathlib
import subprocess
import sys

import host_cc

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "search_mark"


def read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


MARK, MAIN, HOOKS, BUSY = read("search_mark.h"), read("main.c"), read("debug_hooks.h"), read("busy_memo.h")

PRE = r"""
#include <stdint.h>
#include <stddef.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include "start_mark.h"
#define LOG_DIR "/d"
#define VCFG_TRACE_VERSION "2.38-beta5"
static char file[256]; static int there, writes;
static char g_title_id[12] = "CUSA00001";
static int sceKernelOpen(const char *p, int fl, int mode) { (void)mode; if (strcmp(p, "/d/search-CUSA00001.lost")) return -1; if (fl) { there = 1; file[0] = 0; writes++; return 5; } return there ? 4 : -1; }
static long sceKernelWrite(int fd, const void *b, size_t n) { (void)fd; memcpy(file, b, n); file[n] = 0; return (long)n; }
static int sceKernelFsync(int fd) { return fd - fd; }
static int sceKernelClose(int fd) { return fd - fd; }
static int sceKernelUnlink(const char *p) { (void)p; there = 0; file[0] = 0; return 0; }
static int flag_fd_text(int fd, char *t, size_t cap) { if (fd < 0) return 0; snprintf(t, cap, "%s", file); for (char *c = t; *c; c++) if (*c == '\n') *c = 0; return 1; }
#define STAGE(...) ((void)0)
static unsigned run = 0xffffb000u;
static unsigned start_run(void) { return run; }
static char front = SM_IN_FRONT;
static char pro_front_look(SmLook *l, uint64_t now) { (void)l; (void)now; return front; }
static volatile int g_search_closed;
static char said[400]; static int lines;
static void lg(const char *f, ...) { va_list a; va_start(a, f); vsnprintf(said, sizeof(said), f, a); va_end(a); lines++; }
static int g_in_crash, closed, searching = 1, in_walk;
static void gv_search_close(void) { closed = 1; }
static int gv_searching(void) { return searching && !closed; }
static int gv_in_walk(uintptr_t sp) { return in_walk && sp == 77u; }
static uint32_t g_dbg_alloc_fail; static int g_crash_game_oom;
#define RM_TRYING 0
#define UA_TRYING 0
#define CR_TRYING 0
#define XL_TRYING 0
"""

DRIVER = r"""
static int bad;
#define OK(c) do { if (!(c)) { bad++; printf("line %d: %s  (file '%s')\n", __LINE__, #c, file); } } while (0)
static uint64_t now;
static void boot(void) { memset(&g_smk, 0, sizeof(g_smk)); closed = 0; searching = 1; in_walk = 0; g_dbg_alloc_fail = 0; front = SM_IN_FRONT; search_mark_load(); now += 1000000u; search_mark_io(now); }
static void play(char f) { front = f; now += 300000u; search_mark_io(now); }
static int crash(int walk, int early) { uint64_t u[40] = { 0 }; u[31] = 77u; in_walk = walk; return search_crashed(u, early); }
static void fresh(void) { there = 0; file[0] = 0; }
int main(void)
{
    /* in a walk, however late: no search in this version, and the crash is not counted elsewhere */
    fresh(); boot(); OK(there && !strncmp(file, "armed:", 6) && !closed);
    OK(crash(1, 0) == 1 && mark_holds(file, "2.38-beta5"));
    for (int i = 0; i < 5; i++) { boot(); OK(closed && there); }
    OK(!mark_holds(file, "2.38-beta6"));
    /* early, while it searches */
    fresh(); boot(); OK(crash(0, 1) == 1); boot(); OK(closed);
    /* the start without a search dies too: it was not the search, and that crash counts; from then on early ones count, the search goes on, a walk still answers */
    OK(crash(0, 1) == 0 && !strncmp(file, "cleared", 7));
    boot(); OK(!closed && crash(0, 1) == 0); boot(); OK(!closed && crash(1, 1) == 1); boot(); OK(closed);
    /* a crash in a walk clears nothing, also where no walk should have been: that one counts, and the search stays off */
    fresh(); boot(); crash(1, 0); boot(); OK(closed && crash(1, 1) == 0 && mark_holds(file, "2.38-beta5") && strncmp(file, "cleared", 7)); boot(); OK(closed);
    /* ... but not a later crash of it */
    fresh(); boot(); crash(0, 1); boot(); OK(crash(0, 0) == 0); boot(); OK(closed);
    /* memory was refused, or the game runs for long, or the search is over: not ours, and no mark stays that would count */
    fresh(); boot(); g_dbg_alloc_fail = 1; OK(crash(0, 1) == 0 && !there);
    fresh(); boot(); OK(crash(0, 0) == 0 && !there);
    fresh(); boot(); searching = 0; play(SM_IN_FRONT); OK(!there); OK(crash(0, 1) == 0); boot(); OK(!closed);
    /* closed by the player, ten times */
    fresh(); for (int i = 0; i < 10; i++) { boot(); play(SM_LEFT); OK(!closed); if (i == 5) run += 0x100000u; }
    /* at 120 Hz nobody knows who was in front, also when the console was off since */
    fresh(); for (int i = 0; i < 10; i++) { boot(); play(SM_NOT_KNOWN); OK(!closed); run += 0x100000u; }
    /* gone without a word: once is forgiven, twice in a row counts; with one good end between them not */
    fresh(); boot(); boot(); OK(!closed); boot(); OK(closed && mark_holds(file, "2.38-beta5"));
    fresh(); boot(); boot(); searching = 0; play(SM_IN_FRONT); boot(); boot(); OK(!closed);
    /* the player asks for a new start in the menu, ten times; one that is refused is guarded again */
    fresh(); for (int i = 0; i < 10; i++) { boot(); search_wanted(1); play(SM_IN_FRONT); OK(!there && !closed); }
    boot(); search_wanted(1); search_wanted(0); play(SM_IN_FRONT); OK(there);
    /* the console stood still with the game in front, or its plug was pulled: the second time in a row */
    fresh(); boot(); run += 0x100000u; boot(); OK(!closed); run += 0x100000u; boot(); OK(closed);
    /* a kill from outside (the game in front, the same run of the console), and then a stand-still: two ends without a word. A good end between them: none */
    fresh(); boot(); boot(); OK(!closed); run += 0x100000u; boot(); OK(closed && strstr(file, "two starts in a row") && g_search_closed);
    fresh(); boot(); run += 0x100000u; boot(); searching = 0; play(SM_IN_FRONT); run += 0x100000u; boot(); run += 0x100000u; boot(); OK(!closed);
    /* a mark of another version says nothing */
    fresh(); boot(); boot(); OK(!closed); { char *v = strstr(file, "beta5"); OK(v != NULL); if (v) v[4] = '4'; } run += 0x100000u; boot(); OK(!closed);
    fresh(); there = 1; strcpy(file, "a walk of the game's lists crashed v=2.38-beta4\n"); boot(); OK(!closed);
    /* a closed search says so, with the file and the reason, once a start */
    fresh(); boot(); crash(1, 0); said[0] = 0; lines = 0; boot(); play(SM_IN_FRONT); play(SM_IN_FRONT);
    OK(closed && strstr(said, "SEARCH CLOSED by /d/search-CUSA00001.lost: a walk of the game's lists crashed") && strstr(said, "RETRY in the app"));
    OK(lines == 1);
    /* the disk is written on a change only */
    fresh(); boot(); { const int w = writes; for (int i = 0; i < 50; i++) play(SM_IN_FRONT); OK(writes == w); play(SM_LEFT); OK(writes == w + 1); }
    printf("%s\n", bad ? "FAIL" : "ok");
    return bad != 0;
}
"""

BROKEN = [
    ("a walk is no reason", "return in_walk || (searching && early && !refused);", "return searching && early && !refused;"),
    ("refused memory is the search's fault", "(searching && early && !refused)", "(searching && early)"),
    ("the start without a search clears nothing", 'if (early && !walk) sh_put("cleared', 'if (0) sh_put("cleared'),
    ("a walk clears the mark", "if (early && !walk) sh_put", "if (early) sh_put"),
    ("a closed game counts", "j == SM_VERDICT || j == SM_CLOSED ||", "j == SM_VERDICT ||"),
    ("nobody knows who was in front, and it counts", "b[SM_FRONT_AT] == SM_NOT_KNOWN", "0"),
    ("a cut of the power counts at once", "return missed ? SH_COUNT : SH_AGAIN;\n    if (strlen", "return SH_COUNT;\n    if (strlen"),
    ("the first end without a word counts", "return missed ? SH_COUNT : SH_AGAIN;\n}", "return SH_COUNT;\n}"),
    ("the mark of another version counts", "|| !strstr(b, ver)) return SH_NONE;", ") return SH_NONE;"),
    ("a restart from the menu leaves the mark", "if (on && g_smk.armed) {", "if (0) {"),
    ("the mark stays when the search is over", "g_smk.missed = 0; sh_drop(); } return; }", "g_smk.missed = 0; } return; }"),
]


def run(name: str, mark: str) -> subprocess.CompletedProcess:
    OUT.mkdir(parents=True, exist_ok=True)
    i = BUSY.index("/* mark core")
    src = PRE + BUSY[i:BUSY.index("/* end mark core */")] + mark.replace("#pragma once", "") + DRIVER
    c, exe = OUT / f"{name}.c", OUT / f"{name}.exe"
    c.write_text(src, encoding="utf-8")
    subprocess.run(host_cc.cmd("-O1", "-Wall", "-Wno-unused-function", "-I", str(SRC), str(c), "-o", str(exe)), check=True)
    return subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)


def main() -> int:
    r = run("mark", MARK)
    print(r.stdout, end="")
    bad = [] if r.returncode == 0 else ["the rules"]
    for i, (what, old, new) in enumerate(BROKEN):
        assert MARK.count(old) == 1, (what, MARK.count(old))
        if run(f"broken{i}", MARK.replace(old, new)).returncode == 0:
            bad.append(f"broken copy '{what}' passes")
    # the handler asks before it charges the late start, the Pro try and the crash count
    at = [HOOKS.index(x) for x in ("    SEARCH_CRASHED(uctx,", "if (g_late60_strike_armed && !SEARCH_HIT", "    } else if (SEARCH_HIT) {", '} else if (strncmp(g_title_id, "CUSA", 4) == 0) {')]
    if at != sorted(at) or "&& !SEARCH_HIT && !spare_hit" not in HOOKS:
        bad.append("debug_hooks.h: the crash is charged to something else first")
    # the mark is there before the first walk, and read before the search can start
    if not MAIN.index("search_mark_io(sceKernelGetProcessTime());") < MAIN.index("            gv_io_tick();\n"):
        bad.append("main.c: a walk may run before its mark is written")
    if not MAIN.index("gv_probe_load(alloc_gv_dm); gv_cam_load") < MAIN.index("g_pro_try)) search_mark_load();") < MAIN.index("camvec_boot();   // CAMPUB"):
        bad.append("main.c: the mark is read at the wrong place")
    # a classic start walks the same lists: its mark is read before gv_load arms them, and nothing else arms them past gv_search_close
    if not MAIN.index("!g_pro_cls_off) search_mark_load();") < MAIN.index("!g_pro_try && !g_pro_cls_off) gv_load(alloc_gv_dm);"):
        bad.append("main.c: a classic start does not read the mark")
    if "    search_wanted(on);\n" not in read("start_wanted.h"):
        bad.append("start_wanted.h: a restart from the menu leaves the mark")
    if '"search-%s.lost"' not in (ROOT / "launcher" / "src" / "main.c").read_text(encoding="utf-8"):
        bad.append("the app does not know the mark")
    for b in bad:
        print("FAIL:", b)
    print("test_search_mark:", "FAIL" if bad else f"OK, {len(BROKEN)} broken copies fail")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
