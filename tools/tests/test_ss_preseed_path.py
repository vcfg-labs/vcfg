#!/usr/bin/env python3
"""scanout_share in plugin_load against the FG path of the start: first-start preseed and the memo step.

The preseed (scanout-<title>.early + the one-shot scanout-<title>.seeded stamp, CUSA18723 family, issue #81) is for the
canvas path only, so the path must be decided before the preseed. Owner 2026-12-22 (every title is AUTO): the family has no
built-in classic default any more, AUTO is a canvas start as NEW is. The code of plugin_load is compiled here unchanged on files held in memory: the boot marker step, the
block from the path decision to the end of the memo step, and the reserve step. Only the canvas choice between the last
two is a model: CLASSIC = no canvas, NEW and AUTO without a memo = canvas (a Pro start: no reserve).

  base PS4 CLASSIC          no .early, no .seeded, no reserved start
  base PS4 AUTO / NEW       preseed as before, once; not after a failed start, in safe state 2 or with the flag off
  PS4 Pro (every FG PATH)   never a preseed
  .early after a failed start, base PS4: dropped only when the failed start had taken the reserve (safe-<title>.boot says
  'R'), whatever path the current start has; on a Pro every failed start counts, as before
"""
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "ss_preseed_path"
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
MAIN = (SRC / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
HOOKS = (SRC / "debug_hooks.h").read_text(encoding="utf-8").replace("\r\n", "\n")
BUSY = (SRC / "busy_memo.h").read_text(encoding="utf-8")


def cut(text, a, b):
    i = text.index(a)
    return text[i:text.index(b, i)]


def func(text, head):
    return cut(text, head, "\n}\n") + "\n}\n"


PRELUDE = r"""
#include <stdarg.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include "../../../overlay/title_families.h"
#include "fgpath.h"
#define LOG_DIR "/data/bb_probe"
#define SS_FILE LOG_DIR "/scanout_share"
#define INJECT_AFTER_FLIPS 120
#define VCFG_NETPOOL 1
static char logbuf[16384];
static void STAGE(const char *f, ...)
{
    size_t n = strlen(logbuf);
    va_list ap;
    va_start(ap, f);
    vsnprintf(logbuf + n, sizeof(logbuf) - n, f, ap);
    va_end(ap);
}
/* the files: their text, mtime = the clock at the write */
static struct { char path[64]; char c, s[96]; int64_t t; int used; } vf[16];
static int64_t now;
static int deny_stamp;
typedef struct { struct { int64_t tv_sec, tv_nsec; } st_mtim; int64_t st_size; } Ps4Stat;
static int vf_find(const char *p) { for (int i = 0; i < 16; i++) if (vf[i].used && !strcmp(vf[i].path, p)) return i; return -1; }
static int sceKernelOpen(const char *p, int fl, int mode)
{
    (void)mode;
    int i = vf_find(p);
    if (!fl) return i;
    if (deny_stamp && strstr(p, ".seeded")) return -1;
    for (int k = 0; i < 0 && k < 16; k++) if (!vf[k].used) i = k;
    vf[i].used = 1; vf[i].c = 0; memset(vf[i].s, 0, sizeof(vf[i].s)); vf[i].t = ++now; snprintf(vf[i].path, sizeof(vf[i].path), "%s", p);
    return i;
}
static long sceKernelWrite(int fd, const void *b, size_t n) { if (n && !vf[fd].c) { vf[fd].c = *(const char *)b; memcpy(vf[fd].s, b, n < 95u ? n : 95u); } return (long)n; }
static long sceKernelRead(int fd, void *b, size_t n) { size_t k = strlen(vf[fd].s); if (!n || !vf[fd].c) return 0; if (k > n) k = n; memcpy(b, vf[fd].s, k); return (long)k; }
static int sceKernelClose(int fd) { (void)fd; return 0; }
static int sceKernelUnlink(const char *p) { int i = vf_find(p); if (i < 0) return -1; vf[i].used = 0; return 0; }
static int ps4_stat(const char *p, Ps4Stat *st) { int i = vf_find(p); if (i < 0) return -1; st->st_mtim.tv_sec = vf[i].t; return 0; }

static const char *g_title_id = "";
static struct { int fg_path, reg_mode, shave_mode, fg_ver, target_hz, fg_mult; } g_cfg;
static int g_is_neo, g_bench_enabled, g_safe, g_safe_never, g_safe_early, g_safe_st_boot, g_canvas_mode;
static int g_ss_enabled, g_ss_prev_fail, g_ss_prev_took, g_ss_memo_boot, g_ss_miss_new, g_ss_held, g_ss_load_measured;
static int g_adapt_early_crashes, g_adapt_oom_fg_off;
static int g_ov_only, g_vq_on;   /* issue #41 overlay only (main.c): off here, as before the port */
static int64_t g_ss_prev_boot_sec, g_ss_prev_boot_nsec;
static size_t g_ss_load_free_2m;
static void *g_pre_mem;
static char g_cv_fail_tag[64];
static int flag_on = 1, seen_fp, reserve_ok = 1;
static const char *ver = "2.37";
#define VCFG_TRACE_VERSION ver
#define SS_RESERVE 0x800000u
#define PRE_FLOOR_PRO 0xA00000u
static size_t g_pre_floor = 0x800000u;
static int g_cv_res_memo, g_rm_blamed, g_rm_trying, g_ua_trying, g_cr_trying; static uint32_t g_avail_reserve_n, g_cv_boot_reserve_n;   /* its own test: test_canvas_reserve.py */
static int sceKernelFsync(int fd) { (void)fd; return 0; }
static uint32_t g_vo_submit_flips; static void rm_blame(void) {} static long long beta_crash_sig(int p, long long s, long long z) { return p ? s : 0; }
#define lg(...) ((void)0)
static int sceKernelRename(const char *a, const char *b) { (void)a; (void)b; return -1; }
#define CV_BOOT_RESERVE 0x2000000u
static int g_cv_720, g_ss_scan_short, g_ss_asked, g_ss_refused; static uint32_t g_flips = 120;
static int pool = 1; static int np_there(void) { return pool; }   /* the whole canvas pool */
static size_t dm_avail(size_t a) { (void)a; return 0x800000u; }
static int ss_flag_read(void) { return flag_on; }
static int ss_load_measured(int32_t rc) { return rc == 0; }
static size_t sceKernelGetDirectMemorySize(void) { return 0x100000000ull; }
static int32_t dm_avail_query(long s, long e, size_t a, long *p, size_t *z) { (void)s; (void)e; (void)a; (void)p; *z = 0x1000000; return 0; }
static void ss_take_reserve(void) { if (reserve_ok) g_ss_held = 1; }
static void mlr_take(void) {}   /* X3 RESERVE: test_x3_reserve.py */
static void xl_ready(void) {}   /* test_x3_least.py */
#define SS_MEMO_STEPS 1
static void put(const char *fmt) { char p[64]; snprintf(p, sizeof(p), fmt, g_title_id); sceKernelWrite(sceKernelOpen(p, 1, 0), "x", 1); }
static void classic_memo_write(const char *t, int f) { (void)t; (void)f; put(LOG_DIR "/classic-%s.auto"); }
static void np_strike_write(const char *t) { (void)t; put(LOG_DIR "/netpool-%s.nopool"); }
"""

TAIL = r"""
static int fails;
static int has(const char *fmt) { char p[64]; snprintf(p, sizeof(p), fmt, g_title_id); return vf_find(p) >= 0; }
#define EARLY has(LOG_DIR "/scanout-%s.early")
#define STAMP has(LOG_DIR "/scanout-%s.seeded")
#define MISS has(LOG_DIR "/scanout-%s.miss")
#define LOST has(LOG_DIR "/scanout-%s.lost")
#define AUTOMEMO has(LOG_DIR "/classic-%s.auto")
#define NOPOOL has(LOG_DIR "/netpool-%s.nopool")
#define CHECK(c) do { if (!(c)) { fails++; printf("FAIL line %d: %s: title %s neo %d fg_path %d early %d stamp %d miss %d auto %d " \
        "nopool %d fp %d held %d\n%s", __LINE__, #c, g_title_id, g_is_neo, g_cfg.fg_path, EARLY, STAMP, MISS, AUTOMEMO, NOPOOL, \
        seen_fp, g_ss_held, logbuf); } } while (0)
enum { OK, SILENT, CRASH };
static void fresh(const char *title, int neo, int early)
{
    memset(vf, 0, sizeof(vf));
    g_title_id = title; g_is_neo = neo;
    if (early) put(LOG_DIR "/scanout-%s.early");
}
/* one start of the title on the FG PATH of the launcher, and how it ends */
static void start(int fg_path, int end)
{
    g_cfg.fg_path = fg_path;
    g_safe = g_safe_never = g_safe_early = g_ss_enabled = g_ss_prev_fail = g_ss_prev_took = g_ss_memo_boot = 0;
    g_ss_miss_new = g_ss_held = g_ss_asked = g_canvas_mode = 0; g_ss_prev_boot_sec = -1; logbuf[0] = 0; seen_fp = -1;
    boot(8);
    if (end == OK && g_safe_early) { safe_marker(2); safe_arrived(); if (!g_ss_miss_new) ss_miss_drop(); }   /* frame 120 */
    if (end == CRASH) put(LOG_DIR "/crash-%s.txt");
}
/* the player closes the game on its logos: now and then it costs nothing, only two starts in a row that did not arrive end FG */
static void quits(void)
{
    fresh("CUSA99999", 0, 0);
    for (int i = 0; i < 4; i++) {
        start(FGP_CLASSIC, SILENT);
        CHECK(!g_safe_never);
        for (int k = 0; k < 3; k++) { start(FGP_CLASSIC, OK); CHECK(!g_safe_never && safe_state_read() == 1); }
    }
    start(FGP_CLASSIC, SILENT);
    start(FGP_CLASSIC, SILENT); CHECK(!g_safe_never);
    start(FGP_CLASSIC, OK); CHECK(g_safe_never && safe_state_read() == 2);
    start(FGP_CLASSIC, OK); CHECK(g_safe_never);
    fresh("CUSA99999", 0, 0);                       /* a game that never arrives: off at the third start, as before */
    start(FGP_CLASSIC, SILENT); start(FGP_CLASSIC, SILENT); CHECK(!g_safe_never);
    start(FGP_CLASSIC, SILENT); CHECK(g_safe_never);
}
static void preseed(const char *title, int cv)   /* cv: the canvas path, NEW or AUTO */
{
    fresh(title, 0, 0);
    start(FGP_CLASSIC, OK);
    CHECK(seen_fp == FGP_CLASSIC && !EARLY && !STAMP && !g_ss_memo_boot && !g_ss_held);
    start(cv, OK);   /* the stamp is still unused when the player leaves CLASSIC */
    CHECK(seen_fp == cv && EARLY && STAMP && g_ss_held);
    ss_memo_drop(); start(cv, OK);
    CHECK(!EARLY && STAMP && !g_ss_held);    /* once only */
    fresh(title, 0, 0);
    start(FGP_CLASSIC, SILENT); start(cv, OK);
    CHECK(!EARLY && !STAMP && !g_ss_held);   /* not after a failed start ... */
    start(cv, OK);
    CHECK(EARLY && STAMP && g_ss_held);      /* ... but the next one */
    fresh(title, 0, 0);
    safe_state_write(2); start(cv, OK);
    CHECK(g_safe_never && !EARLY && !STAMP);
    fresh(title, 0, 0);
    deny_stamp = 1; start(cv, OK); deny_stamp = 0;
    CHECK(!EARLY && !g_ss_held);
    flag_on = 0; start(cv, OK); flag_on = 1;
    CHECK(!EARLY && !STAMP && !g_ss_held);
    for (int path = FGP_AUTO; path <= FGP_CLASSIC; path++) {
        fresh(title, 1, 0);
        start(path, OK);
        CHECK(seen_fp == path && !EARLY && !STAMP);
    }
}
static void memo_step(const char *title)
{
    static const int ends[] = { SILENT, CRASH };
    for (int i = 0; i < 2; i++) {
        int end = ends[i];
        /* CLASSIC fails, then CLASSIC: .early stays, nothing is demoted, no reserve is claimed */
        fresh(title, 0, 1);
        start(FGP_CLASSIC, end);
        CHECK(!g_ss_memo_boot && !strstr(logbuf, "early display reserve if") && strstr(logbuf, "kept for a canvas start"));
        start(FGP_CLASSIC, end);
        CHECK(EARLY && !MISS && !AUTOMEMO && !NOPOOL && !g_ss_held);
        /* a second failure in a row: the passive start (safe state 2) keeps .early as well */
        start(FGP_CLASSIC, OK);
        CHECK(g_safe_never && EARLY && !MISS && !AUTOMEMO && !NOPOOL && !g_ss_held);
        /* CLASSIC fails, then NEW: the reserve is taken */
        fresh(title, 0, 1);
        start(FGP_CLASSIC, end); start(FGP_NEW, OK);
        CHECK(EARLY && !MISS && !AUTOMEMO && !NOPOOL && g_ss_held);
        /* a NEW start that could not take the reserve proves nothing about it */
        fresh(title, 0, 1);
        reserve_ok = 0; start(FGP_NEW, end); reserve_ok = 1;
        CHECK(!g_ss_held);
        start(FGP_NEW, OK);
        CHECK(EARLY && !MISS && !AUTOMEMO && !NOPOOL && g_ss_held);
        /* NEW with the reserve fails, then NEW or CLASSIC: the evidence is used at once, on either path */
        for (int path = FGP_NEW; path <= FGP_CLASSIC; path++) {
            fresh(title, 0, 1);
            start(FGP_NEW, end);
            CHECK(g_ss_held);
            start(path, OK);
            CHECK(!EARLY && !g_ss_held && MISS == (end == SILENT) && AUTOMEMO == (end == CRASH) && NOPOOL == (end == CRASH));
        }
        /* the passive start after a failed NEW: the file steps still run */
        fresh(title, 0, 1);
        g_safe_missed = 1; safe_state_write(1);   /* the start before it did not arrive either (state 1 alone is no longer enough) */
        start(FGP_NEW, end);
        CHECK(g_ss_held);
        start(FGP_NEW, OK);
        CHECK(g_safe_never && !EARLY && !g_ss_held && MISS == (end == SILENT) && AUTOMEMO == (end == CRASH));
        /* Pro: never a reserve, a failed start counts on every path, as before */
        for (int path = FGP_AUTO; path <= FGP_CLASSIC; path++) {
            fresh(title, 1, 1);
            start(path, end);
            CHECK(EARLY && !g_ss_held);
            start(path, OK);
            CHECK(!EARLY && !g_ss_held && MISS == (end == SILENT) && AUTOMEMO == (end == CRASH));
        }
    }
    /* a good start between a failed CLASSIC one and NEW, and a good reserved start: nothing is remembered */
    fresh(title, 0, 1);
    start(FGP_CLASSIC, SILENT); start(FGP_CLASSIC, OK); start(FGP_NEW, OK); start(FGP_CLASSIC, SILENT); start(FGP_NEW, OK);
    CHECK(EARLY && !MISS && !AUTOMEMO && (g_ss_held || g_safe_never));
    /* the second silent end of a reserved start demotes; a silent CLASSIC end in between is not the second one */
    fresh(title, 0, 1);
    start(FGP_NEW, SILENT); start(FGP_CLASSIC, SILENT);
    CHECK(MISS && !AUTOMEMO);
    safe_state_write(0); put(LOG_DIR "/scanout-%s.early"); start(FGP_NEW, SILENT);
    CHECK(MISS && !AUTOMEMO && g_ss_held);
    start(FGP_NEW, OK);
    CHECK(!EARLY && !MISS && AUTOMEMO && NOPOOL);
}
/* review 14, 2: a first start that ran with the 720p frame asks for the reserve once in a version. frame120(kept): the canvas runs, at 1080p
   when the reserve is still there, else at 720p; kept = the title did not push the reserve out */
static void frame120(int kept)
{
    if (!kept) g_ss_held = 0;
    g_cv_720 = !g_ss_held; g_ss_scan_short = !g_ss_held;
    ss_on_720();
}
/* review 15, 3: one start without a creator, with HDR, over the GPU's budget or with developer settings that take no reserve cost the 1080p
   frame for the whole version */
static void only_a_shortage(const char *title, int path)
{
    static const char *const why[] = { "CANVAS HDR PQ", "GPU TOO BUSY", "CANVAS LOWMEM", "CANVAS LOWMEM" };
    for (int k = 0; k < 4; k++) {   /* refused: another reason; without the pool; the memory is short with all of it */
        fresh(title, 0, 1); pool = k != 2;
        start(path, OK); CHECK(g_ss_held && g_ss_asked);
        g_ss_refused = -1; ss_on_refuse(why[k]);
        CHECK(!EARLY && LOST == (k == 3)); pool = 1;
        /* a good start later: asked for once more, unless it was a real shortage */
        start(path, OK); frame120(0); CHECK(EARLY == (k != 3));
    }
    fresh(title, 0, 1); pool = 0;   /* the 720p frame without the pool */
    start(path, OK); frame120(0); CHECK(EARLY && !LOST); pool = 1;
    for (int k = 0; k < 2; k++) {   /* settings that take no reserve: not asked */
        fresh(title, 0, 1); g_cfg.shave_mode = k ? 1 : 2; g_cfg.reg_mode = k ? 2 : 0;
        start(path, OK); CHECK(!g_ss_held && !g_ss_asked); frame120(0); CHECK(EARLY && !LOST);
        g_cfg.shave_mode = g_cfg.reg_mode = 0;
        start(path, OK); CHECK(g_ss_held); frame120(1); CHECK(EARLY && !LOST && !g_cv_720);
    }
    /* asked for and not to be had: every start would ask in vain */
    fresh(title, 0, 1); reserve_ok = 0; start(path, OK); frame120(0); reserve_ok = 1; CHECK(!EARLY && LOST);
}
static void one_try(const char *title, int path)
{
    /* asked for, taken, kept: stays so */
    fresh(title, 0, 0);
    start(path, OK); CHECK(!EARLY && !g_ss_held); frame120(1); CHECK(EARLY && !LOST);
    for (int i = 0; i < 3; i++) { start(path, OK); CHECK(g_ss_held); frame120(1); CHECK(EARLY && !LOST && !g_cv_720); }
    /* the title pushes it out: the memo goes, and no start takes it again; another version may */
    start(path, OK); CHECK(g_ss_held); frame120(0); CHECK(!EARLY && LOST);
    for (int i = 0; i < 3; i++) { start(path, OK); CHECK(!g_ss_held); frame120(1); CHECK(!EARLY && LOST && g_cv_720); }
    ver = "2.38"; start(path, OK); frame120(1); CHECK(EARLY); ver = "2.37";
    /* the start with it crashes: with NEW, which reads no classic memo, it came back every second time */
    fresh(title, 0, 0);
    start(path, OK); frame120(1); CHECK(EARLY);
    start(path, CRASH); CHECK(g_ss_held);
    int crashes = 0;
    for (int i = 0; i < 6; i++) { start(path, OK); crashes += g_ss_held; if (!g_safe_never && g_canvas_mode) frame120(1); }
    CHECK(!crashes && LOST && !EARLY);
    /* a silent end may be the player leaving: one more, then the same */
    fresh(title, 0, 0);
    start(path, OK); frame120(1);
    int taken = 0;
    for (int i = 0; i < 8; i++) { start(path, SILENT); taken += g_ss_held; safe_state_write(0); start(path, OK); taken += g_ss_held; if (!g_safe_never && g_canvas_mode) frame120(1); }
    CHECK(taken <= 4 && !EARLY);
}
int main(void)
{
    one_try("CUSA08519", FGP_NEW);
    one_try("CUSA08519", FGP_AUTO);
    only_a_shortage("CUSA00000", FGP_NEW);
    only_a_shortage("CUSA00000", FGP_AUTO);
    static const char *const fam[] = { "CUSA18723", "CUSA18742", "CUSA28863" };
    for (unsigned i = 0; i < sizeof(fam) / sizeof(fam[0]); i++) { preseed(fam[i], FGP_NEW); preseed(fam[i], FGP_AUTO); memo_step(fam[i]); }
    memo_step("CUSA08519");   /* the memo step is for every title, the preseed is not */
    for (int path = FGP_AUTO; path <= FGP_CLASSIC; path++) {
        fresh("CUSA08519", 0, 0);
        start(path, OK);
        CHECK(!EARLY && !STAMP);
    }
    quits();
    printf(fails ? "ss_preseed_path: FAILED\n" : "ss_preseed_path: OK\n");
    return fails != 0;
}
"""


def main():
    pl = MAIN[MAIN.index("plugin_load(s32 argc"):]
    assert "safe_marker(2);\n        safe_arrived();" in MAIN, "frame 120"
    marker = cut(pl, "            int st = safe_state_read();", "        }\n        g_auto_canvas = ")
    block = cut(pl, "const char *fgp_why = 0, *fgp_pin_why = 0;", "        g_fgp_want = fg_want;")
    reserve = cut(pl, "        {\n            int ss_flag = ", "#ifdef PRODIAG_ENABLED")
    assert pl.index("g_is_neo = sceKernelIsNeoMode()") < pl.index(block), "the console model is known before the path"
    assert pl.index(marker) < pl.index(block) < pl.index(reserve)
    # the canvas choice of the model: on a Pro each path clears g_ss_memo_boot, so no start takes the reserve
    pro = cut(pl, "            if (g_pro_try) {\n", "        if (g_auto_canvas && m == 8 && !g_bench_enabled) {")
    assert pro.count("g_ss_memo_boot = 0;") == 3 and pro.count("g_canvas_mode = ") == 3
    src = (PRELUDE + cut(MAIN, "static int ss_want(", "#define SS_MEMO_STEPS") + cut(MAIN, "enum { SS_NONE = 0,", "/* frame-120 refusal:")
           + cut(MAIN, "static int ss_boot_demote(", "\n") + "\n" + '#define ISSUE81_FAMILY "CUSA18723"\n'
           + func(HOOKS, "static inline int __attribute__((unused)) cv_pro_classic_pin_title(void)")
           + BUSY[BUSY.index("/* mark core"):BUSY.index("/* end mark core */")] + func(MAIN, "static int flag_fd_text(int fd, char *t, size_t cap)")
           + cut(MAIN, "static int ss_refuse_step(", "\n}\n") + "\n}\n" + cut(MAIN, "static int ss_early_hopeless(", "\n") + "\n"
           + cut(MAIN, "static void ss_memo_path(", "/* safe_refuse / ladder_memo_classic_step4, once per launch")
           + cut(MAIN, "static void safe_path(", "\n// adapt ini line l sets key") + func(MAIN, "static int ss_on_refuse(const char *why)") + func(MAIN, "static void ss_on_720(void)")
           + "static void boot(int m)\n{\n        const int m_cfg = m;\n        {\n" + marker + "        }\n        " + block
           + "        seen_fp = fp;\n        if (g_is_neo > 0) g_ss_memo_boot = 0;\n"
           + "        g_canvas_mode = m == 8 && fp != FGP_CLASSIC;\n" + reserve + "}\n" + TAIL)
    OUT.mkdir(parents=True, exist_ok=True)
    c, bc = OUT / "t.c", OUT / "t.bc"
    c.write_text(src, encoding="utf-8", newline="\n")
    subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-fno-builtin", "-w", "-I", str(SRC),
                    "-emit-llvm", "-c", str(c), "-o", str(bc)], check=True)
    r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True, text=True)
    print(r.stdout, end="")
    if r.returncode != 0 or "ss_preseed_path: OK" not in r.stdout:
        sys.exit(1)


if __name__ == "__main__":
    main()
