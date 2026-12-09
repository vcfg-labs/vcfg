#!/usr/bin/env python3
"""FORCEFG (main.c "forcefg core", force_fg in config-<CUSA>.ini, the "Force FG" menu row), compiled on the host.

force_fg = 1: frame generation also on a game that runs a stable native 60. The game is paced to 30 by the player's
fps_lock = 30 path and FG generates up to 60; the native-60 decisions leave FG on; the safety exits still win.

1. parse / save: the real cfg_defaults + parse_ini_file_ex (default 0, 0/1, title over global), and the save line of
   cfg_save_game_ini read back by the parser.
2. fg60: a native 60 fps game with FG set up LEAVEs without force_fg; with it fg60 never HOLDs or LEAVEs; with FG
   turned off by a safety exit (fg_off) the override is gone and fg60 LEAVEs again.
3. safety: early_crashes >= 2 in adapt-<CUSA>.ini (framegen = 0) ends the override and leaves the lock alone.
4. lock: force_fg maps the lock to 30 (auto / 30 / 60) and keeps 20; nothing without FG.
5. menu: the Force FG row only with framegen on (classic and canvas); status texts say FG is forced.
6. static: each native-60 site of tick is gated (the late60 strike-write failure is not), the ladder's native_60fps
   steps still need g_detected_60fps, the safety lines of cfg_apply_live come first, plugin_load takes the player's
   lock path, the FORCEFG log line, the menu row, the launcher keeps force_fg = 1.
"""
import json
import pathlib
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
SRC = ROOT / "classic" / "source"
LLVM = pathlib.Path(cfg["llvm_bin"])
OUT = ROOT / "build" / "tests" / "forcefg"
MAIN_C = (SRC / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
LMAIN = (ROOT / "launcher" / "src" / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL:", what)


def function(name):
    start = re.search(r"^static [^\n]+\b" + name + r"\([^\n]*\)\n\{", MAIN_C, re.M).start()
    end, depth = MAIN_C.index("{", start) + 1, 1
    while depth:
        depth += (MAIN_C[end] == "{") - (MAIN_C[end] == "}")
        end += 1
    return MAIN_C[start:end]


def between(a, b):
    i = MAIN_C.index(a)
    return MAIN_C[i:MAIN_C.index(b, i) + len(b)]


def save_line():
    """cfg_save_game_ini's force_fg line, writing into a buffer instead of the file."""
    m = re.search(r'^\s*fprintf\(f, ("force_fg = %d\\n"), c\.force_fg\);$', function("cfg_save_game_ini"), re.M)
    check(m is not None, "save: cfg_save_game_ini writes force_fg = %d")
    fmt = m.group(1) if m else '"?"'
    return f"static void save_force_fg(char *b, size_t cap, fg_config_t c) {{ size_t k = strlen(b); snprintf(b + k, cap - k, {fmt}, c.force_fg); }}\n"


STRUCT = re.search(r"typedef struct \{.*?\} fg_config_t;", MAIN_C, re.S)[0]
FAMILIES = (ROOT / "overlay" / "title_families.h").read_text(encoding="utf-8").replace("#pragma once", "")

PROG = r"""
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#include "menu_combo.h"
#include "ini_kv.h"
#include "opt_status.h"
extern void exit(int);
#define ASSERT(c) do { if (!(c)) { printf("ASSERT FAILED line %d: %s\n", __LINE__, #c); exit(1); } } while (0)
""" + FAMILIES + r"""
static int g_known_game = 1, g_detected_60fps, g_tile_override = -1, g_tile_sweep, g_t6_bit_override = -1, g_adapt_early_crashes;
static int g_is_neo = 0;
static char g_title_id[16] = "CUSA00265";
static char g_family_id[16] = "CUSA00265";
static void tile_load(int idx) { (void)idx; }
static const char *input;
static int sceKernelOpen(const char *p, int f, int m) { (void)p; (void)f; (void)m; return input ? 1 : -1; }
static long sceKernelRead(int fd, void *p, size_t n) { (void)fd; size_t k = strlen(input); if (k > n) k = n; memcpy(p, input, k); return (long)k; }
static int sceKernelClose(int fd) { (void)fd; return 0; }
@STRUCT@
@FUNCS@
@SAVE@
@FG60@
@FORCEFG@
/* tick's fg60 call for one window sequence: returns the first LEAVE window (-1 none), counts HOLDs */
static int fg60_run(const uint32_t *w, int n, int force_fg, int fg_off, int *holds)
{
    fg60_t s; memset(&s, 0, sizeof(s));
    *holds = 0;
    for (int i = 0; i < n; i++) {
        int setup = forcefg_fg60_setup(1, forcefg_active(force_fg, fg_off));   /* FG set up on the canvas */
        int a = fg60_step(&s, setup, w[i], w[i]);
        if (a == FG60_HOLD) (*holds)++;
        if (a == FG60_LEAVE) return i;
    }
    return -1;
}
static void fg_on(OptState *s) { memset(s, 0, sizeof(*s)); s->framegen = 1; s->fps_lock = 30; s->started = 1; s->fg_path = 1; s->mode8 = 1; }
int main(void)
{
    fg_config_t c;
    /* 1. parse / save */
    cfg_defaults(&c); ASSERT(c.force_fg == 0);
    input = "[bb_probe]\nframegen = 1\nforce_fg = 1\n"; ASSERT(parse_ini_file("title", &c, 0)); ASSERT(c.force_fg == 1);
    input = "force_fg=0\n"; parse_ini_file("title", &c, 0); ASSERT(c.force_fg == 0);
    input = "force_fg=7\r\n"; parse_ini_file("title", &c, 0); ASSERT(c.force_fg == 1);
    input = "preset=0\n"; parse_ini_file("title", &c, 0); ASSERT(c.force_fg == 1);   /* a file without the key keeps it */
    for (int v = 0; v < 2; v++) {
        fg_config_t w; cfg_defaults(&w); w.force_fg = v;
        char buf[256] = "[bb_probe]\n; per-game profile for CUSA00265 (saved from L3+R3 menu)\nframegen = 1\n";
        save_force_fg(buf, sizeof(buf), w);
        fg_config_t r; cfg_defaults(&r); r.force_fg = !v;
        input = buf; parse_ini_file("title", &r, 0);
        ASSERT(r.force_fg == v);
    }
    printf("1 parse/save: default 0, force_fg = 0/1 read, kept without the key, the save line reads back\n");

    /* 2. fg60 on a native 60 fps game with FG set up: 59.9 fps windows */
    uint32_t w60[40]; for (int i = 0; i < 40; i++) w60[i] = 599u;
    int holds;
    ASSERT(fg60_run(w60, 40, 0, 0, &holds) == FG60_WINS - 1 && holds > 0);
    ASSERT(fg60_run(w60, 40, 1, 0, &holds) == -1 && holds == 0);
    ASSERT(fg60_run(w60, 40, 1, 1, &holds) == FG60_WINS - 1);   /* FG off by a safety exit: no override */
    printf("2 fg60: native 60 LEAVEs without force_fg; with it no HOLD, no LEAVE; FG off -> LEAVE again\n");

    /* 3. safety: early_crashes >= 2 (adapt file) turns FG off and so the override */
    cfg_defaults(&c);
    input = "framegen=1\nforce_fg=1\nfps_lock=60\n"; parse_ini_file("title", &c, 0);
    ASSERT(forcefg_active(c.force_fg, !c.framegen) && forcefg_lock(c.force_fg, c.framegen, c.fps_lock) == 30);
    input = "adapt_ver=237\nearly_crashes=2\n"; parse_ini_file_ex("adapt", &c, 0, 1);
    ASSERT(c.framegen == 0 && g_adapt_early_crashes == 2 && c.force_fg == 1);
    ASSERT(!forcefg_active(c.force_fg, !c.framegen) && forcefg_lock(c.force_fg, c.framegen, c.fps_lock) == 60);
    cfg_defaults(&c); input = "framegen=1\nforce_fg=1\n"; parse_ini_file("title", &c, 0);
    input = "adapt_ver=237\nearly_crashes=1\n"; parse_ini_file_ex("adapt", &c, 0, 1);
    ASSERT(c.framegen == 1 && forcefg_active(c.force_fg, !c.framegen));
    printf("3 safety: early_crashes=2 -> framegen 0, override off, lock untouched; early_crashes=1 keeps it\n");

    /* 4. lock */
    ASSERT(forcefg_lock(1, 1, 0) == 30 && forcefg_lock(1, 1, 30) == 30 && forcefg_lock(1, 1, 60) == 30);
    ASSERT(forcefg_lock(1, 1, 20) == 20 && forcefg_lock(0, 1, 60) == 60 && forcefg_lock(0, 1, 0) == 0 && forcefg_lock(1, 0, 60) == 60);
    printf("4 lock: auto/30/60 -> 30, 20 stays, nothing without force_fg or FG\n");

    /* 5. menu */
    int ids[OPT_ROW_N];
    ASSERT(opt_row_visible(OPT_ROW_FORCE, 1, 0, 30) && !opt_row_visible(OPT_ROW_FORCE, 0, 0, 30));
    ASSERT(opt_menu_index_of(ids, opt_menu_rows(1, 0, 30, ids), OPT_ROW_FORCE) == OPT_ROW_FORCE);
    ASSERT(opt_menu_index_of(ids, opt_menu_rows(0, 0, 30, ids), OPT_ROW_FORCE) < 0);
    ASSERT(opt_menu_index_of(ids, opt_menu_rows_cv(1, 0, 30, 1, ids), OPT_ROW_FORCE) >= 0);
    ASSERT(opt_menu_index_of(ids, opt_menu_rows_cv(0, 0, 30, 1, ids), OPT_ROW_FORCE) < 0);
    ASSERT(opt_menu_index_of(ids, opt_menu_rows(1, 0, 20, ids), OPT_ROW_FORCE) >= 0);
    OptState s; char d[64], line[400];
    fg_on(&s); ASSERT(opt_force(&s).st == OPT_OFF && strcmp(opt_fg(&s).why, "") == 0);
    opt_format(line, sizeof(line), &s); ASSERT(!strstr(line, "force_fg"));
    fg_on(&s); s.force_fg = 1; ASSERT(opt_force(&s).st == OPT_ACTIVE && strcmp(opt_force(&s).why, "fg forced") == 0);
    s.forced60 = 1;
    ASSERT(opt_force(&s).st == OPT_ACTIVE && strcmp(opt_force(&s).why, "60 fps game: fg forced") == 0);
    ASSERT(opt_fg(&s).st == OPT_ACTIVE && strcmp(opt_fg(&s).why, "forced on 60 fps game") == 0);
    ASSERT(opt_row_detail(d, sizeof(d), OPT_ROW_FORCE, opt_row_stat(&s, OPT_ROW_FORCE)) && strcmp(d, "FORCE FG: 60 fps game: fg forced") == 0 && strlen(d) <= 38);
    ASSERT(opt_row_detail(d, sizeof(d), OPT_ROW_FG, opt_row_stat(&s, OPT_ROW_FG)) && strcmp(d, "FG: forced on 60 fps game") == 0);
    opt_format(line, sizeof(line), &s);
    ASSERT(strstr(line, "framegen=on(active: forced on 60 fps game)") && strstr(line, "force_fg=on(active: 60 fps game: fg forced)"));
    s.framegen = 0; ASSERT(opt_force(&s).st == OPT_INERT && strcmp(opt_force(&s).why, "fg off") == 0);
    fg_on(&s); s.force_fg = 1; s.started = 0; ASSERT(opt_force(&s).st == OPT_READY);
    OptState a, b; fg_on(&a); a.force_fg = 1; b = a; b.framegen = 0; ASSERT(opt_changes(line, sizeof(line), &a, &b) && strstr(line, "force_fg active->inert"));
    printf("5 menu: Force FG row only with FG on (classic, canvas); \"%s\"; status says forced\n", d);
    return 0;
}
"""


def compile_run(text: str) -> str:
    OUT.mkdir(parents=True, exist_ok=True)
    src, bc = OUT / "forcefg.c", OUT / "forcefg.bc"
    src.write_text(text, encoding="utf-8", newline="\n")
    r = subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-fno-builtin", "-w",
                        "-I", str(SRC), "-I", str(ROOT / "overlay"), "-emit-llvm", "-c", str(src), "-o", str(bc)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr[-3000:])
        fails.append("compile failed")
        return ""
    r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True)
    out = r.stdout.decode("utf-8", "replace")
    if r.returncode != 0:
        fails.append(f"host program exit {r.returncode}")
    return out


def static_checks() -> None:
    tick = function("tick")
    check(MAIN_C.count("g_detected_60fps = 1;") == 5, "static: 5 native-60 sites (a new one needs its force_fg decision)")
    check('if (fg_forced()) forcefg_note(1u, "frame-120 auto-detect", rfps, n);\n            else {\n                g_detected_60fps = 1;' in tick,
          "static: frame-120 auto-detect gated")
    check('if (fg_forced()) forcefg_note(2u, "late60 at 60 class", rfps, n);\n                else {\n                    g_detected_60fps = 1;' in tick,
          "static: late60 60-class gated")
    i, j = tick.find("setup = forcefg_fg60_setup(setup, fg_forced());"), tick.find("fg60_step(&f60, setup, sm_rfps, cur_rfps)")
    check(0 <= i < j and MAIN_C.count("fg60_step(&f60,") == 1, "static: fg60 set-up gated before its only call (no LEAVE)")
    check("g_late60_test && n >= 60 && n <= INJECT_AFTER_FLIPS && !g_detected_60fps && !fg_forced()" in tick, "static: dev late60_test gated")
    sw = MAIN_C[MAIN_C.index("if (!late60_strike_write()) {"):]
    sw = sw[:sw.index("g_detected_60fps = 1;")]
    check("fg_forced" not in sw, "static: the late60 strike-write failure (safety) stays ungated")
    lad = function("ladder_finish_frame120")
    check("} else if (g_ladder_canvas_boot && g_adapt_early_crashes < 2 && g_detected_60fps &&" in lad and
          "} else if (g_detected_60fps) {" in lad, "static: the ladder's native_60fps steps need g_detected_60fps")
    live = function("cfg_apply_live")
    k = live.find("slim.fps_lock = forcefg_lock(slim.force_fg, slim.framegen, slim.fps_lock);")
    check(0 < k and live.rfind("slim.framegen = 0;") < k and live.find("g_fg_off = !c->framegen;") > k,
          "static: cfg_apply_live forces the lock after the safety lines, before g_fg_off")
    check("if (forcefg_active(slim.force_fg, !slim.framegen)) g_auto_route = 0;" in live, "static: cfg_apply_live takes the player's lock path")
    check("force_fg=%d\\n" in live and "c->shallow_queue, c->force_fg);" in live, "static: config log line has force_fg")
    early = function("load_early_adapt_cfg")
    check("g_cfg.force_fg     = c.force_fg;" in early and "forcefg_lock(c.force_fg, c.framegen, c.fps_lock)" in early, "static: early copy")
    check("c->force_fg       = 0;" in function("cfg_defaults"), "static: cfg_defaults")
    pl = MAIN_C[MAIN_C.index("g_auto_route = fp == FGP_AUTO && !g_cfg.manual_mode;"):][:300]
    check("if (fg_forced()) g_auto_route = 0;" in pl, "static: plugin_load takes the player's lock path")
    check('lg("FORCEFG: native 60 seen (%s, %.1f fps, flip %u), FG kept on (force_fg=1)\\n", what, rfps, n);' in MAIN_C,
          "static: FORCEFG log line")
    check("static int __attribute__((unused)) fg_forced(void) { return forcefg_active(g_cfg.force_fg, g_fg_off); }" in MAIN_C, "static: fg_forced on g_fg_off")
    check("#define MENU_NROWS 12" in MAIN_C, "static: MENU_NROWS")
    m = function("menu_adjust_row")
    check("case OPT_ROW_FORCE:" in m and "c->force_fg = !c->force_fg;" in m and not re.search(r"case \d+:", m), "static: menu row by enum")
    check('if (VIS(OPT_ROW_FORCE)) vov_row(&m, "Force FG", VOV_TOGGLE, c.force_fg, 0, "");' in MAIN_C, "static: menu draws the row")
    ss = LMAIN[LMAIN.index("static void save_settings(App *a)"):]
    ss = ss[:ss.index("\n}\n")]
    check('ff = ini_int((const char *)cb, "force_fg", 0) != 0;' in ss and '"force_fg=1\\n"' in ss, "static: launcher save keeps force_fg = 1")


def main() -> None:
    funcs = "\n".join(function(n) for n in ("fnv1a_bytes", "cfg_apply_title_defaults", "cfg_defaults", "parse_ini_file_ex", "parse_ini_file"))
    prog = (PROG.replace("@STRUCT@", STRUCT).replace("@FUNCS@", funcs).replace("@SAVE@", save_line())
            .replace("@FG60@", between("/* fg60 core", "/* end fg60 core */"))
            .replace("@FORCEFG@", between("/* forcefg core", "/* end forcefg core */")))
    print(compile_run(prog), end="")
    static_checks()
    if fails:
        print("test_forcefg: FAILED:", "; ".join(fails))
        sys.exit(1)
    print("test_forcefg: OK")


if __name__ == "__main__":
    main()
