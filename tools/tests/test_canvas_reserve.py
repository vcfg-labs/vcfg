#!/usr/bin/env python3
"""A canvas start without memory teaches the next one (canvas_reserve.h, canvres-<title>.txt).

A game that asks how much DirectMemory is free and takes all of it leaves 8 MB, what the plugin had taken off the answer. The next start takes the whole
canvas off it (CV_BOOT_RESERVE), as CUSA05571 always gets it. A small model of such games runs start after start on the real functions:
 1. LOWMEM, then the canvas from the second start on, for good; no classic memo in between;
 2. a game that does not ask learns nothing; one that asks but does not go by the answer gets one try, then the old way, until another version;
 3. on trial: a crash with it ends it at once, a silent end before frame 120 when it comes twice, one within the first minute after four times, each counted by
    itself; a game that stops showing frames has not worked. The safe mode and the other healers never hear of those starts. RETRY in the launcher moves the crash
    report to .prev: it is found there;
 4. where it has worked: a crash of a render size on trial, a single crash, a start with FG PATH CLASSIC cost nothing; two crashes in a row end it;
 5. the crash of the session that has only learned it is not held against it; while something else is on trial it waits, three starts at most;
 6. off with scanout_share off and on a PS4 Pro; a power cut or a full disk leaves no half memo that counts;
 7. a PS4 Pro on the classic path learns another lesson with the same file: refused at frame 120 because the 8 MB the valve had left of the display reserve hold no
    tiled picture (0x900000), the next start leaves 10 MB (g_pre_floor). The same trial, and 8 MB again when it ends badly.
The wiring: the refusal of frame 120, the late start of a 60 fps game, the hook's answer, the order in plugin_load, RETRY in the launcher.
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


CORE = read(SRC / "canvas_reserve.h")
RMODE = read(SRC / "render_mode.h")
C = r"""
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <stddef.h>
#define LOG_DIR "/data"
#define CV_BOOT_RESERVE 0x2000000u
#define PRE_FLOOR_PRO 0xA00000u
static size_t g_pre_floor;
static const char *g_ver = "2.38"; 
#define VCFG_TRACE_VERSION g_ver
static char g_title_id[16] = "CUSA00001";
#define INJECT_AFTER_FLIPS 120
static int g_ss_enabled, g_canvas_mode, g_is_neo, g_cv_res_memo, g_rm_blamed, g_rm_trying, g_ua_trying, g_cr_trying, bad, full, blamed;
static uint32_t g_flips, g_vo_submit_flips, g_avail_reserve_n, g_cv_boot_reserve_n;
static long long report, before, stamp = 100;    /* crash-<title>.txt and .prev.txt: 0 = not there */
typedef struct { struct { long long tv_sec; } st_mtim; long long st_size; } Ps4Stat;
static int ps4_stat(const char *p, Ps4Stat *st) { const long long t = strstr(p, ".prev.") ? before : report; memset(st, 0, sizeof(*st)); st->st_mtim.tv_sec = t; return t ? 0 : -1; }
typedef struct { char name[64], text[200]; int on; } F;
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
static int sceKernelFsync(int fd) { (void)fd; return 0; }
static int sceKernelUnlink(const char *p) { F *f = find(p); if (f) f->on = 0; return 0; }
static int sceKernelRename(const char *a, const char *b) { sceKernelUnlink(b); F *f = find(a); if (!f) return -1; snprintf(f->name, sizeof(f->name), "%s", b); return 0; }
#define STAGE(...) ((void)0)
#define lg(...) ((void)0)
@BODY@
static void rm_blame(void) { blamed++; }
#define CHECK(c, ...) do { if (!(c)) { bad++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)
enum { OBEYS, DEAF, SILENT };       /* goes by the free size it is told; asks and takes what it wants; never asks */
enum { PLAYED, CRASH, LATE, QUIT, SHORT, BADLY, LEVEL, HANG };
/* it plays on; crashes before frame 120 (BADLY: only with the reserve), or in the scene (LEVEL: only with it); closed before frame 120, or within a minute; stands still after 30 s */
static int classic, trying, path_classic, safe;  /* a classic memo; a render size on trial in this start; FG PATH CLASSIC; the safe mode's state */
static int marker;                               /* safe-<title>.boot */
static uint64_t now;
static int start(int game, int how)              /* 1 = the canvas ran */
{
    /* plugin_load: a new process */
    memset(&g_cr, 0, sizeof(g_cr)); g_pre_floor = 0x800000u; g_pr_short = g_cr_pro = 0; g_cr_may = g_cr_over = g_cv_res_memo = g_cr_trying = g_rm_blamed = 0; g_avail_reserve_n = g_cv_boot_reserve_n = g_flips = 0;
    if (trying == 2) { rm_blame(); g_rm_blamed = 1; marker = 0; trying = 0; }        /* the last start died of its render size */
    g_rm_trying = trying;
    blamed = 0; cr_last_start(); if (blamed) marker = 0;
    if (marker) { safe = safe < 2 ? safe + 1 : 2; }
    marker = 1;
    if (safe == 2) { marker = 0; g_cr_may = 0; g_canvas_mode = 1; cr_boot(); return 0; }   /* passive */
    const int canvas = !classic && !path_classic;
    g_cr_may = !path_classic; g_canvas_mode = canvas;
    cr_boot();
    if (game != SILENT && canvas) { if (g_cv_res_memo) g_cv_boot_reserve_n++; else g_avail_reserve_n++; }
    if (how == BADLY) how = g_cv_res_memo ? CRASH : PLAYED;
    if (how == LEVEL) how = g_cv_res_memo ? LATE : PLAYED;
    if (how == CRASH) { report = ++stamp; if (trying) trying = 2; return 0; }
    if (how == QUIT) return 0;
    marker = 0; g_flips = 120;
    int ran = canvas && game == OBEYS && g_cv_res_memo;
    if (canvas && !ran && !cr_on_refuse("CANVAS LOWMEM")) classic = 1;
    io_begins();
    if (report) { before = report; report = 0; }          /* crash_rotate_stale */
    for (int i = 0; i < (how == SHORT ? 40 : 100); i++) { now += 1000000; if (how != HANG || i < 30) g_flips += 60; cr_io(now); cr_io(now + 5); }
    if (how == LATE) { report = ++stamp; if (trying) trying = 2; }
    return ran;
}
/* a Pro on the classic path. need: the picture's bytes; fits: 10 MB hold one of the title's pictures. 1 = it has display memory at frame 120 */
static int pro_start(size_t need, int how, int canvas, int passive)
{
    memset(&g_cr, 0, sizeof(g_cr)); g_pre_floor = 0x800000u; g_pr_short = g_cr_may = g_cr_over = g_cv_res_memo = g_cr_trying = g_rm_blamed = g_rm_trying = 0; g_flips = 0;
    g_cr_next = 0; g_is_neo = 1; cr_last_start(); g_cr_may = g_cr_pro = !passive; g_canvas_mode = canvas; cr_boot();
    if (how == CRASH) { report = ++stamp; return 0; }
    if (how == QUIT) return 0;
    g_flips = 120;
    const int ran = g_pre_floor >= need;
    if (!ran) { if (g_pre_floor < PRE_FLOOR_PRO) g_pr_short = 1; pr_on_refuse(need <= PRE_FLOOR_PRO); }
    io_begins();
    if (report) { before = report; report = 0; }
    for (int i = 0; i < (how == SHORT ? 40 : 100); i++) { now += 1000000; g_flips += 60; cr_io(now); }
    if (how == LATE) report = ++stamp;
    return ran;
}
#define P(how) pro_start(0x900000u, how, 0, 0)
static void retry(void) { safe = marker = classic = 0; if (report) before = report; report = 0; F *f = find("/data/canvres-CUSA00001.lost"); if (f) f->on = 0; }
static void clean(void) { memset(fs, 0, sizeof(fs)); classic = trying = path_classic = safe = marker = full = 0; report = before = 0; g_ver = "2.38"; g_ss_enabled = 1; g_is_neo = 0; g_ua_trying = 0; }
static CrMemo memo(void) { CrMemo m; cr_load(&m); return m; }
static void works(void) { clean(); start(OBEYS, PLAYED); CHECK(start(OBEYS, PLAYED) && memo().ok, "it works"); }
int main(void)
{
    clean(); CHECK(!start(OBEYS, PLAYED) && !classic && cr_read() && !memo().open, "the first start only learns");
    for (int i = 0; i < 5; i++) CHECK(start(OBEYS, PLAYED) && memo().ok && !g_cr_trying, "start %d", i + 2);
    clean(); CHECK(!start(SILENT, PLAYED) && classic && !cr_read(), "a game that never asks: the old way");
    clean(); start(DEAF, PLAYED); CHECK(!classic && cr_read(), "one that asks"); start(DEAF, PLAYED); CHECK(classic && !cr_read() && cr_lost_read(), "but goes its own way: one try");
    classic = 0; start(DEAF, PLAYED); CHECK(classic && !cr_read(), "not again in this version"); classic = 0; g_ver = "2.39"; start(DEAF, PLAYED); CHECK(!classic && cr_read(), "another version asks again");
    /* on trial */
    clean(); start(OBEYS, PLAYED); start(OBEYS, CRASH); CHECK(g_cr_trying && cr_read(), "on trial"); start(OBEYS, PLAYED); CHECK(classic && !cr_read() && cr_lost_read() && !safe, "a crash with it: over");
    clean(); start(OBEYS, PLAYED); start(OBEYS, LATE); CHECK(memo().ok, "a crash after the minute"); 
    clean(); start(OBEYS, PLAYED); start(OBEYS, QUIT); CHECK(start(OBEYS, PLAYED) && memo().ok, "closed once");
    clean(); start(OBEYS, PLAYED); start(OBEYS, QUIT); start(OBEYS, QUIT); start(OBEYS, PLAYED); CHECK(classic && cr_lost_read() && !safe, "twice: over, and frame generation stays on: safe %d", safe);
    clean(); start(OBEYS, PLAYED); for (int i = 0; i < 4; i++) CHECK(start(OBEYS, SHORT) && !memo().ok, "closed within the minute, %d", i); start(OBEYS, PLAYED); CHECK(classic && cr_lost_read() && !safe, "four times: over");
    clean(); start(OBEYS, PLAYED); for (int i = 0; i < 3; i++) start(OBEYS, SHORT); CHECK(start(OBEYS, PLAYED) && memo().ok && !memo().shorts, "three times, then played");
    clean(); start(OBEYS, PLAYED); int died = 0; for (int i = 0; i < 9 && !classic; i++) { retry(); start(OBEYS, BADLY); died += g_cv_res_memo; } CHECK(died == 1 && classic && cr_lost_read(), "RETRY after every crash: %d", died);
    clean(); start(OBEYS, PLAYED); died = 0; for (int i = 0; i < 9 && !classic; i++) { start(OBEYS, LEVEL); died += g_cv_res_memo; if (!classic) retry(); } CHECK(died == 2, "RETRY after every crash of a level: %d", died);
    clean(); before = ++stamp; report = ++stamp; start(OBEYS, PLAYED); before = 101; report = ++stamp; start(OBEYS, QUIT); report = 0; CHECK(start(OBEYS, PLAYED) && memo().ok, "AUTO in the launcher deletes the report, an older one is left: %s", find("/data/canvres-CUSA00001.lost") ? "lost" : "kept");
    clean(); start(OBEYS, PLAYED); for (int i = 0; i < 6; i++) { start(OBEYS, SHORT); cr_wanted(1); CHECK(!memo().open, "restarted from the menu"); } start(OBEYS, SHORT); cr_wanted(1); cr_wanted(0); CHECK(memo().open && !memo().shorts, "refused by the system"); CHECK(start(OBEYS, PLAYED) && memo().ok, "six restarts from the menu cost nothing");
    clean(); start(OBEYS, PLAYED); start(OBEYS, SHORT); start(OBEYS, QUIT); CHECK(start(OBEYS, PLAYED) && memo().ok, "one of each");
    clean(); start(OBEYS, PLAYED); died = 0; for (int i = 0; i < 9 && !classic; i++) { start(OBEYS, g_cr_may && cr_read() ? HANG : PLAYED); died += g_cv_res_memo; } CHECK(died == 4 && classic && !safe, "a game that hangs with it: %d", died);
    /* it has worked */
    works(); report = ++stamp; CHECK(start(OBEYS, PLAYED) && memo().ok && memo().bad == 1, "one crash"); CHECK(start(OBEYS, PLAYED) && !memo().bad, "forgotten after a good start");
    works(); start(OBEYS, LATE); start(OBEYS, LATE); CHECK(!start(OBEYS, PLAYED) && classic && cr_lost_read(), "two in a row: over");
    works(); trying = 1; start(OBEYS, CRASH); CHECK(start(OBEYS, PLAYED) && !memo().bad, "the crash of a render size on trial");
    works(); trying = 1; start(OBEYS, CRASH); trying = 2; start(OBEYS, LATE); CHECK(start(OBEYS, PLAYED) && memo().bad == 1, "and one of its own");
    works(); path_classic = 1; start(OBEYS, LATE); start(OBEYS, LATE); CHECK(memo().ok && !memo().open && !memo().bad, "FG PATH CLASSIC does not use it"); path_classic = 0; CHECK(start(OBEYS, PLAYED), "back");
    works(); safe = 2; start(OBEYS, PLAYED); start(OBEYS, PLAYED); CHECK(!g_cv_res_memo && memo().ok, "a passive start does without"); safe = 0;
    works(); path_classic = 1; start(OBEYS, CRASH); start(OBEYS, CRASH); start(OBEYS, CRASH); CHECK(memo().ok && !memo().bad, "nor do its early crashes count"); safe = 0;
    clean(); start(OBEYS, PLAYED); path_classic = 1; start(OBEYS, QUIT); start(OBEYS, PLAYED); CHECK(!blamed && safe == 1, "a start that did not use it is judged by the safe mode");
    works(); for (int i = 0; i < 3; i++) start(OBEYS, QUIT); CHECK(memo().ok && !cr_lost_read(), "closed early where it has worked: %d", safe);
    works(); start(SILENT, PLAYED); CHECK(!cr_read() && cr_lost_read(), "the game asks no more and there is no room");
    /* the session that learned it */
    clean(); start(OBEYS, LATE); CHECK(start(OBEYS, PLAYED) && memo().ok, "the crash of the start that only learned it");
    clean(); start(OBEYS, PLAYED); classic = 1; start(OBEYS, PLAYED); CHECK(cr_read() && !memo().open && !memo().early && !memo().shorts && !g_cr_trying, "a classic start tells the game nothing"); classic = 0; CHECK(start(OBEYS, PLAYED), "and costs no try");
    clean(); start(OBEYS, PLAYED); for (int i = 0; i < 2; i++) { trying = 1; CHECK(!start(OBEYS, PLAYED) && !classic && !memo().early, "it waits for the render size"); } trying = 0; CHECK(start(OBEYS, PLAYED) && memo().ok && !memo().waits, "its turn");
    clean(); start(OBEYS, PLAYED); for (int i = 0; i < 3; i++) { trying = 1; CHECK(!start(OBEYS, PLAYED) && !classic, "it waits"); } trying = 1; CHECK(start(OBEYS, PLAYED) && memo().ok, "three starts at most");
    clean(); start(OBEYS, PLAYED); for (int i = 0; i < 3; i++) { trying = 1; start(OBEYS, PLAYED); } trying = 1; start(OBEYS, CRASH); CHECK(start(OBEYS, PLAYED) && memo().ok, "both on trial, and the size crashed");
    clean(); start(OBEYS, PLAYED); g_ua_trying = 1; CHECK(!start(OBEYS, PLAYED) && !classic, "and for the frame limit"); g_ua_trying = 0;
    works(); trying = 1; CHECK(start(OBEYS, PLAYED), "where it has worked it does not wait");
    /* off, and the disk */
    clean(); g_ss_enabled = 0; start(OBEYS, PLAYED); CHECK(classic && !cr_read(), "scanout_share off");
    clean(); g_is_neo = 1; start(OBEYS, PLAYED); CHECK(classic && !cr_read(), "a Pro");
    clean(); full = 1; start(OBEYS, PLAYED); CHECK(classic && !cr_read(), "nothing on the disk: nothing learned"); full = 0; classic = 0; start(OBEYS, PLAYED); CHECK(!g_cv_res_memo, "an empty file is no memo");
    clean(); start(OBEYS, PLAYED); full = 1; start(OBEYS, PLAYED); CHECK(!g_cv_res_memo && cr_read(), "no mark, no change"); full = 0; CHECK(start(OBEYS, PLAYED), "the disk has room again");
    works(); full = 1; start(OBEYS, PLAYED); CHECK(memo().ok, "a full disk keeps the old memo"); full = 0;
    clean(); g_canvas_mode = 1; g_avail_reserve_n = 1; g_cv_res_memo = 0; CHECK(!cr_on_refuse("CANVAS FORMAT") && !cr_on_refuse(0) && !cr_read(), "another reason is no lesson");
    /* a Pro, classic */
    clean(); CHECK(!P(PLAYED) && g_pre_floor == 0x800000u && cr_read() && g_cr_next, "pro: the refused start learns, and the player is told of the next one (main.c mem_left)");
    CHECK(P(PLAYED) && g_pre_floor == 0xA00000u && g_cr_trying == 0 && memo().ok, "pro: 10 MB, a minute of frames"); CHECK(P(PLAYED) && P(PLAYED), "pro: for good");
    P(LATE); CHECK(P(LATE) && memo().ok, "pro: one crash where it worked"); CHECK(!P(PLAYED) && g_pre_floor == 0x800000u && cr_lost_read(), "pro: two in a row: 8 MB");
    clean(); P(PLAYED); P(CRASH); CHECK(g_pre_floor == 0xA00000u && g_cr_trying, "pro: on trial");
    CHECK(!P(PLAYED) && g_pre_floor == 0x800000u && !cr_read() && cr_lost_read(), "pro: a crash at start: 8 MB by itself"); P(PLAYED); CHECK(g_pre_floor == 0x800000u && !cr_read(), "pro: and not learned again");
    retry(); P(PLAYED); CHECK(cr_read() && P(PLAYED), "pro: RETRY allows it again");
    clean(); P(PLAYED); P(QUIT); P(QUIT); P(PLAYED); CHECK(g_pre_floor == 0x800000u && cr_lost_read(), "pro: two silent ends");
    clean(); P(PLAYED); for (int i = 0; i < 4; i++) CHECK(P(SHORT), "pro: short %d", i); CHECK(!P(PLAYED) && cr_lost_read(), "pro: four short ones");
    clean(); pro_start(0xC00000u, PLAYED, 0, 0); CHECK(!cr_read() && !g_cr_next, "pro: 10 MB would not hold the picture");
    clean(); g_cr_pro = 1; g_canvas_mode = g_cv_res_memo = g_pr_short = 0; g_is_neo = 1; pr_on_refuse(1); CHECK(!cr_read(), "pro: no reserve was given back as too small");
    clean(); P(PLAYED); pro_start(0xC00000u, PLAYED, 0, 0); CHECK(!cr_read() && cr_lost_read() && !g_cr_next, "pro: refused with 10 MB too");
    clean(); P(PLAYED); pro_start(0x900000u, PLAYED, 0, 1); CHECK(g_pre_floor == 0x800000u && cr_read(), "pro: a passive start does without");
    clean(); P(PLAYED); pro_start(0x800000u, PLAYED, 1, 0); CHECK(g_pre_floor == 0x800000u && cr_read(), "pro: nor a canvas start");
    works(); CHECK(g_pre_floor == 0x800000u, "a base PS4 keeps 8 MB"); g_canvas_mode = 0; g_pr_short = 1; g_cv_res_memo = 0; clean(); g_pr_short = 1; pr_on_refuse(1); CHECK(!cr_read(), "nor does its classic path learn");
    printf("%d failures\n", bad);
    return bad != 0;
}
"""


def run(name: str, core: str) -> tuple[int, str]:
    OUT.mkdir(parents=True, exist_ok=True)
    c, bc = OUT / f"{name}.c", OUT / f"{name}.bc"
    c.write_text(C.replace("@BODY@", fn(MAIN, "static int flag_fd_text(") + fn(BUSY, "static inline int mark_holds(") + fn(MAIN, "static long long beta_crash_sig(") + core.replace("    static uint64_t next, t0;\n    static uint32_t last;\n", "").replace("static void cr_io(", "static uint64_t next, t0; static uint32_t last;\nstatic void io_begins(void) { next = t0 = 0; last = 0; }\nstatic void cr_io(")), encoding="utf-8", newline="\n")
    r = subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-w", "-emit-llvm", "-c", str(c), "-o", str(bc)], capture_output=True, text=True)
    if r.returncode:
        return 2, r.stderr[:2000]
    r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr[-400:]


rc, out = run("t", CORE)
print(out)
fail = rc != 0
for name, a, b in (("ever", "return had ? CR_DROP :", "return had ? CR_NONE :"), ("lost", "asked && !lost ?", "asked ?"), ("asks", "asked && !lost ?", "!lost ?"),
                   ("wait", "there ? CR_WAIT :", ""), ("crash", "    if (crash) return 1;\n", ""), ("minute", "++m->shorts >= 4", "++m->shorts >= 2"), ("ever_short", "++m->shorts >= 4", "0"),
                   ("ever_early", "++m->early >= 2", "0"), ("once", "++m->early >= 2", "1"), ("excused", "    if (excused) return 0;\n", ""), ("row", "return m->bad >= 2;", "return m->bad >= 1;"),
                   ("worked", "    if (m->ok) {", "    if (0) {"), ("blame", "if (tried && !g_rm_blamed && (crash || !seen)) rm_blame();", ""), ("open", "|| !g_cr.open) return;", ") return;"),
                   ("other", "(g_rm_trying || g_ua_trying)", "0"), ("waits", "m.waits < CR_WAITS && ", ""), ("mark", "if (!cr_save(&m)) { STAGE", "cr_save(&m); if (0) { STAGE"),
                   ("sig", "m.crash = cr_sig();", ""), ("menu", "    g_cr.open = !on;\n", ""), ("newer", "(uint32_t)sig > (uint32_t)g_cr.crash", "sig && sig != g_cr.crash"), ("prev", "for (int i = 0; i < 2; i++) {\n        char p[64];", "for (int i = 0; i < 1; i++) {\n        char p[64];"),
                   ("whole", "kept && w == n && sceKernelRename", "kept && sceKernelRename"), ("reason", 'why && strstr(why, "LOWMEM") != NULL', "1"), ("path", "!g_cr_may || !g_canvas_mode ||", "!g_canvas_mode ||"), ("pro_passive", "!g_cr_pro || g_canvas_mode", "g_canvas_mode"), ("pro_canvas", "!g_cr_pro || g_canvas_mode", "!g_cr_pro"),
                   ("pro_base", "g_is_neo > 0 && !g_canvas_mode, 1", "!g_canvas_mode, 1"), ("pro_short", "g_pr_short && fits", "fits"), ("pro_fits", "g_pr_short && fits", "g_pr_short"),
                   ("pro_floor", "    if (pro) g_pre_floor = PRE_FLOOR_PRO;\n", ""),
                   ("sure", "g_cr = (CrMemo){ .ok = 1,", "g_cr = (CrMemo){ .ok = 0,"), ("stop", "if (n < CR_FLIPS_S) t0 = now;", ""), ("pro", "g_ss_enabled && g_canvas_mode && g_is_neo <= 0", "g_ss_enabled && g_canvas_mode")):
    assert CORE.count(a) == 1, name
    rc, out = run("m_" + name, CORE.replace(a, b))
    if rc != 1:
        print(f"FAIL: the copy without \"{name}\" gives {rc}\n{out[-300:]}")
        fail = True
for ok, what in (
        ("            g_cr_pro = !ss_passive && g_is_neo > 0;\n" in MAIN and MAIN.index("g_cr_pro = !ss_passive") < MAIN.index("    cr_boot(); "), "a Pro start that is not passive"),
        (MAIN.count("if (g_pre_size < PRE_FLOOR_PRO) g_pr_short = 1;\n") == 2 and MAIN.count("        pr_on_refuse(one <= PRE_FLOOR_PRO || ") == 1, "both releases of a small reserve, one refusal"),
        ("static size_t g_pre_floor = 0x800000u;\n" in HOOKS and MAIN.count("g_pre_floor = ") + HOOKS.count("g_pre_floor = ") == 1, "only cr_boot raises the floor"),
        ('return g_canvas_mode && (g_cv_res_memo || VCFG_TITLE_IS(g_title_id, "CUSA05571"));' in HOOKS, "the hook's answer"),
        ("if (st != SS_WRITE_EARLY && cr_on_refuse(why)) return g_ss_refused = 1;" in fn(MAIN, "static int ss_on_refuse("), "frame 120, behind the 8 MB lesson"),
        ("if (cr_on_refuse(g_cv_fail_tag)) return 1;" in fn(MAIN, "static int late60_fallback_write("), "a 60 fps game that starts late"),
        ("            g_cr_may = !ss_passive && fp != FGP_CLASSIC;\n" in MAIN and MAIN.index("    rs_boot(); ") < MAIN.index("    ua_boot(); ") < MAIN.index("    cr_boot(); "), "read at the end of plugin_load, when it is known what else is on trial"),
        (MAIN.index("    rm_last_start(); ") < MAIN.index("    cr_last_start(); ") < MAIN.index("    beta_exp_heal(); ") < MAIN.index("            if (safe_marker(0)) {\n"), "the last start is judged before the other healers"),
        ("    g_rm_blamed = 1;\n" in fn(RMODE, "static void rm_blame("), "who was on trial"),
        ("        cr_io(sceKernelGetProcessTime());" in MAIN and "#define CR_TRYING g_cr_trying\n" in MAIN and "} else if (CR_TRYING) {" in HOOKS, "the minute, the crash handler"),
        ('"canvres-%s.lost"' in fn(APP, "static void do_retry_game("), "RETRY forgets it"),
        ('"canvres-%s.lost"' in fn(APP, "static unsigned game_paused("), "RETRY is offered")):
    if not ok:
        print("FAIL: wiring:", what)
        fail = True
print("test_canvas_reserve:", "FAIL" if fail else "OK")
sys.exit(fail)
