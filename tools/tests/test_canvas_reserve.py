#!/usr/bin/env python3
"""A canvas start without memory teaches the next one (main.c "canvas reserve core", canvres-<title>.txt).

A game that asks how much DirectMemory is free and takes all of it leaves 8 MB, what the plugin had taken off the answer. The next start takes the whole
canvas off it (CV_BOOT_RESERVE), as CUSA05571 always gets it. A small model of such games runs start after start on the real functions:
 1. LOWMEM, then the canvas from the second start on, for good; no classic memo in between;
 2. a game that does not ask learns nothing; one that asks but does not go by the answer gets one try, then the old way, until another version;
 3. a crash with the reserve ends it at once, a silent end only when it comes twice in a row (the player may have closed the game);
 4. off with scanout_share off and on a PS4 Pro; a power cut or a full disk leaves no half memo that counts.
The wiring: the refusal of frame 120, the late start of a 60 fps game, the hook's answer, RETRY in the launcher.
"""
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
OUT = ROOT / "build" / "tests" / "canvas_reserve"


def read(p) -> str:
    return p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


MAIN, HOOKS, BUSY, APP = read(SRC / "main.c"), read(SRC / "debug_hooks.h"), read(SRC / "busy_memo.h"), read(ROOT / "launcher" / "src" / "main.c")


def fn(s: str, head: str) -> str:
    a = s.index(head)
    return s[a:s.index("\n}\n", a) + 3]


CORE = MAIN[MAIN.index("/* canvas reserve core */"):MAIN.index("/* safe_refuse / ladder_memo_classic_step4, once per launch: 1 = scanout-<title>.early written")]
C = r"""
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <stddef.h>
#define LOG_DIR "/data"
#define CV_BOOT_RESERVE 0x2000000u
static const char *g_ver = "2.38"; 
#define VCFG_TRACE_VERSION g_ver
static char g_title_id[16] = "CUSA00001";
static int g_ss_enabled = 1, g_canvas_mode = 1, g_is_neo = 0, g_cv_res_memo, g_ss_prev_fail, bad, crashed, full;
static uint32_t g_flips = 120, g_avail_reserve_n, g_cv_boot_reserve_n;
typedef struct { char name[64], text[128]; int on; } F;
static F fs[8]; static int cur;
static F *find(const char *n) { for (int i = 0; i < 8; i++) if (fs[i].on && !strcmp(fs[i].name, n)) return &fs[i]; return 0; }
static int sceKernelOpen(const char *p, int fl, int m)
{
    (void)m; F *f = find(p);
    if (!(fl & 0x200)) { if (!f) return -1; cur = 0; return 3 + (int)(f - fs); }
    for (int i = 0; !f && i < 8; i++) if (!fs[i].on) { f = &fs[i]; f->on = 1; snprintf(f->name, sizeof(f->name), "%s", p); }
    f->text[0] = 0; return 3 + (int)(f - fs);
}
static long sceKernelRead(int fd, void *b, size_t n) { F *f = &fs[fd - 3]; size_t l = strlen(f->text) - (size_t)cur; if (l > n) l = n; memcpy(b, f->text + cur, l); cur += (int)l; return (long)l; }
static long sceKernelWrite(int fd, const void *b, size_t n) { if (full) n = 0; memcpy(fs[fd - 3].text, b, n); fs[fd - 3].text[n] = 0; return (long)n; }
static int sceKernelClose(int fd) { (void)fd; return 0; }
static int sceKernelUnlink(const char *p) { F *f = find(p); if (f) f->on = 0; return 0; }
static int ss_prev_crash_read(void) { return crashed; }
#define STAGE(...) ((void)0)
@BODY@
#define CHECK(c, ...) do { if (!(c)) { bad++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)
enum { OBEYS, DEAF, SILENT };       /* goes by the free size it is told; asks and takes what it wants; never asks */
enum { PLAYED, CRASH, QUIT };       /* how a start with the canvas or without it ends */
static int classic;                 /* a classic memo: no canvas start any more in this version */
static int start(int game, int how) /* 1 = the canvas ran */
{
    if (classic) return 0;
    g_cv_res_memo = 0; g_avail_reserve_n = g_cv_boot_reserve_n = 0;
    cr_boot();
    if (game != SILENT) { if (g_cv_res_memo) g_cv_boot_reserve_n++; else g_avail_reserve_n++; }
    crashed = 0; g_ss_prev_fail = 0;
    if (how == QUIT || (how == CRASH && g_cv_res_memo)) { crashed = how == CRASH; g_ss_prev_fail = 1; return 0; }
    if (game == OBEYS && g_cv_res_memo) return 1;
    if (!cr_on_refuse("CANVAS LOWMEM")) classic = 1;
    return 0;
}
static void clean(void) { memset(fs, 0, sizeof(fs)); classic = crashed = g_ss_prev_fail = full = 0; g_ver = "2.38"; g_ss_enabled = 1; g_is_neo = 0; }
int main(void)
{
    clean(); CHECK(!start(OBEYS, PLAYED) && !classic, "the first start only learns");
    for (int i = 0; i < 5; i++) CHECK(start(OBEYS, PLAYED), "start %d", i + 2);
    clean(); CHECK(!start(SILENT, PLAYED) && classic && !cr_read(), "a game that never asks: the old way");
    clean(); start(DEAF, PLAYED); CHECK(!classic && cr_read() == 1, "one that asks"); start(DEAF, PLAYED); CHECK(classic && !cr_read() && cr_lost_read(), "but goes its own way: one try");
    classic = 0; start(DEAF, PLAYED); CHECK(classic && !cr_read(), "not again in this version"); classic = 0; g_ver = "2.39"; start(DEAF, PLAYED); CHECK(!classic && cr_read(), "another version asks again");
    clean(); start(OBEYS, PLAYED); start(OBEYS, CRASH); start(OBEYS, PLAYED); CHECK(classic && !cr_read() && cr_lost_read(), "a crash with it: over");
    clean(); start(OBEYS, PLAYED); start(OBEYS, QUIT); CHECK(start(OBEYS, PLAYED), "closed once"); CHECK(start(OBEYS, PLAYED) && cr_read() == 1, "forgotten when it runs");
    start(OBEYS, QUIT); start(OBEYS, QUIT); start(OBEYS, PLAYED); CHECK(classic && cr_lost_read(), "twice in a row: over");
    clean(); g_ss_enabled = 0; start(OBEYS, PLAYED); CHECK(classic && !cr_read(), "scanout_share off");
    clean(); g_is_neo = 1; start(OBEYS, PLAYED); CHECK(classic && !cr_read(), "a Pro");
    clean(); full = 1; start(OBEYS, PLAYED); CHECK(classic, "nothing on the disk: nothing learned"); full = 0; classic = 0; start(OBEYS, PLAYED); CHECK(!g_cv_res_memo, "an empty file is no memo");
    clean(); CHECK(!cr_on_refuse("CANVAS FORMAT") && !cr_on_refuse(0), "another reason is no lesson");
    printf("%d failures\n", bad);
    return bad != 0;
}
"""


def run(name: str, core: str) -> tuple[int, str]:
    OUT.mkdir(parents=True, exist_ok=True)
    c, bc = OUT / f"{name}.c", OUT / f"{name}.bc"
    c.write_text(C.replace("@BODY@", fn(MAIN, "static int flag_fd_text(") + fn(BUSY, "static inline int mark_holds(") + core), encoding="utf-8", newline="\n")
    r = subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-w", "-emit-llvm", "-c", str(c), "-o", str(bc)], capture_output=True, text=True)
    if r.returncode:
        return 2, r.stderr[:2000]
    r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr[-400:]


rc, out = run("t", CORE)
print(out)
fail = rc != 0
for name, a, b in (("ever", "return had ? CR_DROP :", "return had ? CR_NONE :"), ("lost", "asked && !lost ?", "asked ?"), ("asks", "asked && !lost ?", "!lost ?"),
                   ("crash", "if (crash || (prev_fail", "if ((prev_fail"), ("twice", "(prev_fail && memo > 1)", "0"), ("once", "(prev_fail && memo > 1)", "prev_fail"),
                   ("counts", 'else if (cr_read() > 1) cr_write(0, "it runs with the reserve");', ""), ("reason", 'why && strstr(why, "LOWMEM") != NULL', "1"),
                   ("pro", "g_ss_enabled && g_canvas_mode && g_is_neo <= 0", "g_ss_enabled && g_canvas_mode")):
    assert CORE.count(a) == 1, name
    rc, out = run("m_" + name, CORE.replace(a, b))
    if rc != 1:
        print(f"FAIL: the copy without \"{name}\" gives {rc}\n{out[-300:]}")
        fail = True
for ok, what in (
        ('return g_canvas_mode && (g_cv_res_memo || VCFG_TITLE_IS(g_title_id, "CUSA05571"));' in HOOKS, "the hook's answer"),
        ("if (st != SS_WRITE_EARLY && cr_on_refuse(why)) return g_ss_refused = 1;" in fn(MAIN, "static int ss_on_refuse("), "frame 120, behind the 8 MB lesson"),
        ("if (cr_on_refuse(g_cv_fail_tag)) return 1;" in fn(MAIN, "static int late60_fallback_write("), "a 60 fps game that starts late"),
        (MAIN.index("            cr_boot();\n") < MAIN.index("            int memo = g_ss_enabled ? ss_memo_read() : 0;\n"), "read in plugin_load"),
        ('"canvres-%s.lost"' in fn(APP, "static void do_retry_game("), "RETRY forgets it"),
        ('"/canvres-%s.lost"' in fn(APP, "static int menu_row_gave_up("), "RETRY is offered")):
    if not ok:
        print("FAIL: wiring:", what)
        fail = True
print("test_canvas_reserve:", "FAIL" if fail else "OK")
sys.exit(fail)
