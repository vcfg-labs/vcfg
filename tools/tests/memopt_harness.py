"""The memory valve harness of test_lowmem_valve with the real early_first.h and gf_ladder.h in it (test_early_first,
test_gf_ladder). The whole legacy trace corpus runs first with both options off: nothing may change for it."""
from __future__ import annotations

import os
import subprocess

import host_cc
import test_lowmem_valve as lv

SRC = lv.ROOT / "classic" / "source"

DECLS = r"""
static void ef_game_dm(size_t len);
static size_t ef_keep(long s, long e, size_t len, size_t align);
static void ef_valve_ran(size_t had, size_t len);
static int gfl_free_for(long s, long e, size_t len, size_t align, int bundle);
static void gfl_result(size_t len, int type, int32_t r);
#define EF_GAME_DM(len) ef_game_dm(len)
#define EF_KEEP(s, e, len, al) ef_keep(s, e, len, al)
#define EF_VALVE_RAN(had, len) ef_valve_ran(had, len)
#define GFL_FREE_FOR(s, e, len, al, bundle) gfl_free_for(s, e, len, al, bundle)
#define GFL_RESULT(len, type, r) gfl_result(len, type, r)
"""

STUBS = r"""
#undef snprintf   /* the harness drops formatted text; the memo is formatted for real */
#undef memcpy
extern int snprintf(char *, size_t, const char *, ...);
extern size_t strlen(const char *);
extern void *memcpy(void *, const void *, size_t);
extern char *strchr(const char *, int);
extern int strcmp(const char *, const char *), strncmp(const char *, const char *, size_t);
extern char *strcpy(char *, const char *);
static int g_gf_rung = -1;
#define LOG_DIR "/log"
enum { MEM_EARLY_FIRST, MEM_GF_LADDER };
static int g_sim_on[2], g_sim_armed[2];
static int mem_on(int i) { return g_sim_on[i]; }
static void mem_arm(int i) { g_sim_armed[i] = 1; }
static void mem_disarm(int i) { g_sim_armed[i] = 0; }
static char g_sim_file[160];       /* reserve-<TITLE>.flag */
static int g_sim_writes, g_sim_open_fails;
static int mem_read_text(const char *p, char *t, size_t n)
{
    (void)p;
    size_t k = strlen(g_sim_file);
    if (!k) return 0;
    if (k >= n) k = n - 1;
    memcpy(t, g_sim_file, k);
    t[k] = 0;
    return 1;
}
static int sceKernelOpen(const char *p, int fl, int mode) { (void)p; (void)fl; (void)mode; return g_sim_open_fails ? -1 : 5; }
static long sceKernelWrite(int fd, const void *t, size_t n)
{
    (void)fd;
    memcpy(g_sim_file, t, n);
    g_sim_file[n] = 0;
    g_sim_writes++;
    return (long)n;
}
static int sceKernelClose(int fd) { (void)fd; return 0; }
"""


def run(name: str, tests_c: str, extra_stubs: str = "") -> None:
    assert lv.TESTS_MAIN_C.count("int main(void)") == 1
    legacy = lv.TESTS_MAIN_C.replace("int main(void)", "static int legacy_main(void)")
    full = "\n".join((
        lv.HARNESS_C,
        "static int g_canvas_mode, g_is_neo;\nstatic unsigned g_t_dfmt = 10;\nstatic int g_sim_release_blocked;",
        "static int g_valve_flex_work;\nstatic int g_sim_flag_at_release = -1;",
        "static int canvas_release_blocked(void) { g_sim_flag_at_release = g_valve_flex_work; return g_sim_release_blocked; }",
        "static void canvas_forget_pool(void) {}",
        lv.SIDE_STUBS,
        "#define CV_POOL_BYTES 0u\n#define CV_CTL_BYTES 0u\n#define CV_LIMIT (37u << 20)",
        DECLS,
        lv.LIVE_TENBIT, lv.HOOKS_DECLS, lv.HOOKS_VMAP, lv.MAIN_MID1080, lv.MAIN_ALLOC_PART1, lv.HOOKS_CORE,
        lv.SIM_BATCH + lv.HOOKS_BATCH, lv.HOOKS_VQUERY, lv.MAIN_ALLOC_PART2, lv.MAIN_SAFE_ACTIVATE,
        STUBS, extra_stubs,
        (SRC / "early_first.h").read_text(encoding="utf-8"),
        (SRC / "gf_ladder.h").read_text(encoding="utf-8"),
        legacy, tests_c,
    ))
    out = lv.ROOT / "build" / "tests"
    out.mkdir(parents=True, exist_ok=True)
    src = out / f"{name}.c"
    exe = out / name
    src.write_text(lv.host_text(full), encoding="utf-8")
    subprocess.run(host_cc.cmd("-O0", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-Wno-unused-variable",
                               "-Wno-unknown-warning-option", "-Wno-unused-but-set-global", "-fno-builtin", str(src), "-o", str(exe),
                               *(["-llegacy_stdio_definitions"] if os.name == "nt" else []),   # snprintf is declared by hand there
                               cc=host_cc.find("gcc", "cc", "clang")), check=True)
    subprocess.run([str(exe)], check=True)
