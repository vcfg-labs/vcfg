#!/usr/bin/env python3
"""Regression tests: adaptive rollback loop, unsupported launcher titles, false classic demotion.

1. debug_hooks.h crash SELF-ADAPT:
   - CUSA13323 crashes at f:0 under shave_mode=0 (alloc_fail>0, BatchMap shave-straddle rf=0x80020016): the
     "never roll back to shave_mode=0" branch covers it through the CUSA11456 family (overlay/title_families.h).
   - CUSA10237 crashed 7 starts in a row oscillating shave 2 -> 0 -> 2: a shave_mode=2 start that failed with
     ENOMEM (g_dbg_alloc_fail > 0) keeps shave_mode=2 / reg_mode=2 (no shave2_failed), counts early_crashes and
     writes framegen = 0 at 2 consecutive failures. A non-ENOMEM shave-2 failure still rolls back.
   Behavioural part: the real crash body + parse_ini_file_ex / load_adapt_ini compiled with the host C compiler
   (gcc / cc / clang on PATH; skipped with a message when none).
2. launcher/src/main.c k_sup: CUSA10237 and CUSA19035 carry testing = 1 (no plugin line, FG forced off); docs say so.
3. main.c plugin_load SS_DROP_CLASSIC: without crash-<title>.txt from the previous start (a user quit looks the
   same: CUSA02299 12-04) only scanout-<title>.early is dropped; classic_memo_write / np_strike_write only with it.
   A crash file older than the previous start's safe-<title>.boot marker is stale and is no evidence.
   A late ENOMEM crash under shave 2 keeps 2/2 and leaves early_crashes unchanged (no framegen = 0).
"""
from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
MAIN_C = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8")
KV_H = (ROOT / "classic" / "source" / "ini_kv.h").read_text(encoding="utf-8")
HOOKS_H = (ROOT / "classic" / "source" / "debug_hooks.h").read_text(encoding="utf-8")
LAUNCHER_C = (ROOT / "launcher" / "src" / "main.c").read_text(encoding="utf-8")


def between(src: str, a: str, b: str) -> str:
    s = src.find(a)
    assert s >= 0, f"start marker not found: {a}"
    e = src.find(b, s + len(a))
    assert e > s, f"end marker not found: {b}"
    return src[s:e]


def c_function(text: str, name: str) -> str:
    m = re.search(r"^static [^\n]+\b" + re.escape(name) + r"\([^\n]*\)\r?\n\{", text, re.M)
    assert m, f"function {name} not found"
    pos = text.index("{", m.start())
    depth, end = 1, pos + 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[m.start():end]


# ---------------------------------------------------------------- 1. static
def check_fix1_static() -> None:
    body = between(HOOKS_H, 'snprintf(apath, sizeof(apath), LOG_DIR "/adapt-%s.ini", g_title_id);',
                   '"=== END CRASH REPORT ===\\n"')
    first = body[:body.find("{")]
    assert 'vcfg_in_family(g_title_id, "CUSA11456")' in first, \
        "the CUSA11456 family (incl. CUSA13323) must take the never-roll-back-to-shave0 branch"
    gen = between(body, "int rollback_shave2 = 0;", "crash_write_both(")
    enomem = gen.find("g_cfg.shave_mode == 2 && g_dbg_alloc_fail > 0")
    rollback = gen.find("rollback_shave2 = 1;")
    assert 0 < enomem < rollback, "ENOMEM shave-2 case must be decided before the 2->0 rollback"
    blk = between(gen, "g_cfg.shave_mode == 2 && g_dbg_alloc_fail > 0", "} else if (g_cfg.shave_mode == 2)")
    assert "next_shave = 0" not in blk and "rollback_shave2 = 1" not in blk and "g_adapt_shave2_failed = 1" not in blk
    assert '"framegen = 0\\n"' in gen and "ec >= 2" in gen, "framegen = 0 after 2 consecutive ENOMEM failures"
    assert '"early_crashes = %d\\n' in gen, "consecutive-failure counter persisted (adapt file key early_crashes)"
    assert gen.count("adapt_ver = 234") == 1, "adapt file format unchanged"
    print("fix1 static: passed")


# ---------------------------------------------------------------- 1. behavioural
HARNESS = r"""
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include "menu_combo.h"
#include "title_families.h"
#define LOG_DIR "/data/bb_probe"
#define INJECT_AFTER_FLIPS 120
#define ASSERT(c) do { if (!(c)) { printf("ASSERT FAILED line %d: %s\nadapt=[%s]\n", __LINE__, #c, vfs_adapt); exit(1); } } while (0)
__STRUCT__
static char g_title_id[16] = "CUSA10237";
static fg_config_t g_cfg;
static int g_tile_override = -1, g_tile_sweep = 0, g_t6_bit_override = -1, g_ngame = 3, g_last_pace_pre = 0;
static volatile int g_adapt_shave2_failed = 0, g_adapt_early_crashes = 0, g_gv_cal_winner = -1;
static uint32_t g_flips = 0, g_vo_submit_flips = 0, g_dbg_alloc_fail = 0;
static int g_crash_game_oom = 0;   /* debug_hooks.h GAME OOM classification (set before the block) */
static char vfs_adapt[1024], vfs_state[16];
static int sceKernelOpen(const char *p, int flags, int mode) {
    (void)mode;
    if (strstr(p, "adapt-")) { if (flags) vfs_adapt[0] = 0; else if (!vfs_adapt[0]) return -1; return 10; }
    if (strstr(p, ".state")) { if (flags) vfs_state[0] = 0; return 13; }
    return -1;
}
static long sceKernelRead(int fd, void *b, size_t n) {
    const char *s = fd == 10 ? vfs_adapt : ""; size_t l = strlen(s); if (l > n) l = n; memcpy(b, s, l); return (long)l;
}
static long sceKernelWrite(int fd, const void *b, size_t n) {
    char *d = fd == 10 ? vfs_adapt : (fd == 13 ? vfs_state : NULL);
    size_t cap = fd == 10 ? sizeof(vfs_adapt) : sizeof(vfs_state);
    if (!d) return -1; if (n >= cap) n = cap - 1; memcpy(d, b, n); d[n] = 0; return (long)n;
}
static int sceKernelClose(int fd) { (void)fd; return 0; }
static int sceKernelUnlink(const char *p) { (void)p; return 0; }
static void crash_write_both(int a, int b, const char *f, ...) { (void)a; (void)b; (void)f; }
static int crash_resolve_third_party_mod(uintptr_t a, char *o, size_t n) { (void)a; (void)o; (void)n; return 0; }
__FUNCS__
static void sim_crash(void) {
    int fd_c = -1, fd_b = -1, sig = 11; const void *uctx = NULL; uintptr_t si_addr = 0; (void)sig;
    __CRASH__
}
/* next start: load the adapt file into a default config (shave/reg 0, FG on) */
static void boot(void) {
    memset(&g_cfg, 0, sizeof(g_cfg)); g_cfg.framegen = 1; g_cfg.mode = 8; g_cfg.gv_conv = -1;
    g_adapt_shave2_failed = 0; g_adapt_early_crashes = 0;
    load_adapt_ini(&g_cfg, NULL);
}
int main(void) {
    /* CUSA10237: shave 2 / reg 2, ENOMEM before frame 120 -> keep 2/2, no rollback, count 1 */
    snprintf(vfs_adapt, sizeof(vfs_adapt), "adapt_ver = 234\nshave_mode = 2\nreg_mode = 2\n");
    boot(); ASSERT(g_cfg.shave_mode == 2 && g_cfg.reg_mode == 2 && g_cfg.framegen);
    g_flips = 0; g_dbg_alloc_fail = 3; sim_crash();
    ASSERT(!strstr(vfs_adapt, "shave2_failed") && strstr(vfs_adapt, "early_crashes = 1\n") && !strstr(vfs_adapt, "framegen"));
    boot(); ASSERT(g_cfg.shave_mode == 2 && g_cfg.reg_mode == 2 && g_cfg.framegen && !g_adapt_shave2_failed);
    /* late ENOMEM (healthy session, far past frame INJECT_AFTER_FLIPS + 600): keep 2/2, early_crashes unchanged */
    g_flips = 5000; g_vo_submit_flips = 0; g_dbg_alloc_fail = 1; sim_crash();
    ASSERT(!strstr(vfs_adapt, "shave2_failed") && strstr(vfs_adapt, "shave_mode = 2\n") && strstr(vfs_adapt, "reg_mode = 2\n"));
    ASSERT(strstr(vfs_adapt, "early_crashes = 1\n") && !strstr(vfs_adapt, "framegen") && g_adapt_early_crashes == 1);
    boot(); ASSERT(g_cfg.shave_mode == 2 && g_cfg.reg_mode == 2 && g_cfg.framegen && g_adapt_early_crashes == 1);
    /* a second late one does not reach framegen = 0 either */
    sim_crash(); ASSERT(strstr(vfs_adapt, "early_crashes = 1\n") && !strstr(vfs_adapt, "framegen"));
    boot(); ASSERT(g_cfg.framegen && g_adapt_early_crashes == 1);
    /* second ENOMEM in a row -> still 2/2, framegen = 0 */
    g_flips = 5; g_dbg_alloc_fail = 1; sim_crash();
    ASSERT(!strstr(vfs_adapt, "shave2_failed") && strstr(vfs_adapt, "early_crashes = 2\n") && strstr(vfs_adapt, "framegen = 0\n"));
    boot(); ASSERT(g_cfg.shave_mode == 2 && g_cfg.reg_mode == 2 && !g_cfg.framegen && g_adapt_early_crashes == 2);
    /* the third one does not oscillate either */
    sim_crash(); boot(); ASSERT(g_cfg.shave_mode == 2 && !g_cfg.framegen);
    /* non-ENOMEM shave-2 failure before frame 120: rollback kept (shave2_failed = 1 -> shave 0) */
    snprintf(vfs_adapt, sizeof(vfs_adapt), "adapt_ver = 234\nshave_mode = 2\nreg_mode = 2\n");
    boot(); g_flips = 10; g_dbg_alloc_fail = 0; sim_crash();
    ASSERT(strstr(vfs_adapt, "shave2_failed = 1\n") && strstr(vfs_adapt, "shave_mode = 0\n"));
    boot(); ASSERT(g_cfg.shave_mode == 0 && g_adapt_shave2_failed);
    /* CUSA13323 at f:0 with alloc_fail > 0 under shave 0: next start shave 2 / reg 2 */
    snprintf(g_title_id, sizeof(g_title_id), "CUSA13323"); vfs_adapt[0] = 0;
    boot(); ASSERT(g_cfg.shave_mode == 0);
    g_flips = 0; g_dbg_alloc_fail = 2; sim_crash();
    boot(); ASSERT(g_cfg.shave_mode == 2 && g_cfg.reg_mode == 2 && !g_adapt_shave2_failed);
    printf("fix1 behaviour: passed\n");
    return 0;
}
"""


def check_fix1_behaviour() -> int:
    cc = next((c for c in ("gcc", "cc", "clang") if shutil.which(c)), None)
    if not cc:
        print("fix1 behaviour: SKIPPED (no host C compiler on PATH)")
        return 0
    sm = re.search(r"typedef struct \{.*?\} fg_config_t;", MAIN_C, re.S)
    assert sm, "fg_config_t not found"
    struct = sm.group(0)
    funcs = "\n".join(c_function(KV_H if n == "ini_parse_kv_int" else MAIN_C, n) for n in ("fnv1a_bytes", "ini_parse_kv_int", "parse_ini_file_ex", "load_adapt_ini"))
    cm = re.search(r"(char tp_mod\[64\] = \"\";.*?)\n    crash_write_both\(fd_c, fd_b, \"=== END CRASH REPORT ===\\n\"\);",
                   HOOKS_H, re.S)
    assert cm, "crash SELF-ADAPT body not found"
    crash = cm.group(1)
    src = HARNESS.replace("__STRUCT__", struct).replace("__FUNCS__", funcs).replace("__CRASH__", crash)
    out = pathlib.Path(tempfile.mkdtemp(prefix="adapt_rollback_"))
    (out / "t.c").write_text(src, encoding="utf-8")
    subprocess.run([cc, "-std=gnu11", "-O0", "-w", "-I", str(ROOT / "overlay"), str(out / "t.c"), "-o", str(out / "t")],
                   check=True)
    r = subprocess.run([str(out / "t")], capture_output=True, text=True)
    print(r.stdout, end="")
    return r.returncode


# ---------------------------------------------------------------- 2. launcher
def check_fix2() -> None:
    rows = dict(re.findall(r'\{ "(CUSA\d{5})", "[^"]+", ENGINE_\w+, (\d) \}', between(LAUNCHER_C, "k_sup[] = {", "};")))
    for t in ("CUSA10237", "CUSA19035"):
        assert rows.get(t) == "1", f"{t} must be in k_sup with testing = 1 (no plugin line, FG off)"
    bm = between(LAUNCHER_C, "static void build_map(const App *a)", "/* ini state core */")
    assert bm.count("testing ||") >= 2 and "!g->testing" in bm, "testing titles get no plugin line"
    for doc in ("README.md", "README_RU.md", "docs/COMPATIBILITY.md"):
        text = (ROOT / doc).read_text(encoding="utf-8")
        assert "CUSA10237" in text and "CUSA19035" in text, f"{doc} must list CUSA10237 and CUSA19035 as unsupported"
    assert re.search(r"^\| CUSA19035 \| \*\*UNSUPPORTED\*\*", (ROOT / "docs/COMPATIBILITY.md").read_text(encoding="utf-8"), re.M)
    print("fix2 launcher: passed")


# ---------------------------------------------------------------- 3. demotion
def check_fix3() -> None:
    rd = c_function(MAIN_C, "ss_prev_crash_read")
    assert 'LOG_DIR "/crash-%s.txt"' in rd, "evidence = the crash report crash_sig_handler writes"
    assert 'LOG_DIR "/crash-%s.txt", g_title_id' in HOOKS_H.split("static void crash_sig_handler", 1)[1][:1200]
    pl = MAIN_C[MAIN_C.find("plugin_load(s32 argc"):]
    blk = between(pl, "int st = ss_boot_step(g_ss_enabled, memo, g_ss_prev_fail);", "} else if (st == SS_TAKE) {")
    no_ev = between(blk, "if (st == SS_DROP_CLASSIC && !ss_prev_crash_read()) {", "} else if (st == SS_DROP_CLASSIC) {")
    assert "ss_memo_drop();" in no_ev and "STAGE(" in no_ev, "no evidence: the early reserve is still dropped and logged"
    assert "classic_memo_write" not in no_ev and "np_strike_write" not in no_ev, "no evidence: no classic / netpool strike"
    ev = blk[blk.find("} else if (st == SS_DROP_CLASSIC) {"):]
    assert "ss_memo_drop();" in ev and "classic_memo_write(g_cv_fail_tag, 0);" in ev and 'np_strike_write("SCANOUT_SHARE BOOT FAIL")' in ev
    # the crash report survives to the next plugin_load unless the early start reached frame 120
    assert MAIN_C.count('LOG_DIR "/crash-%s.txt"') == 2
    # stale-file rule: the boot marker mtime is taken before safe_marker(2) deletes it, before the SS decision
    mark = between(pl, "if (safe_marker(0)) {", "safe_marker(2);")
    assert 'safe_path(bp, sizeof(bp), "boot");' in mark and "g_ss_prev_boot_sec = " in mark
    assert pl.find("g_ss_prev_boot_sec = ") < pl.find("ss_prev_crash_read()")
    assert "ss_crash_is_fresh(" in rd and "sceKernelStat(p, &st)" in rd
    print("fix3 demotion: passed")


STALE_HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define LOG_DIR "/data/bb_probe"
typedef struct { int64_t tv_sec; int64_t tv_nsec; } ts_t;
typedef struct { ts_t st_mtim; } OrbisKernelStat;
static char g_title_id[16] = "CUSA02299";
static int64_t g_ss_prev_boot_sec = -1, g_ss_prev_boot_nsec = 0;
static int crash_exists = 0; static ts_t crash_mt;
static int sceKernelStat(const char *p, OrbisKernelStat *st) {
    if (!strstr(p, "/crash-CUSA02299.txt") || !crash_exists) return -1;
    st->st_mtim = crash_mt; return 0;
}
__FUNCS__
#define CASE(ex, cs, cn, bs, bn, want) do { crash_exists = ex; crash_mt.tv_sec = cs; crash_mt.tv_nsec = cn; \
    g_ss_prev_boot_sec = bs; g_ss_prev_boot_nsec = bn; \
    if (ss_prev_crash_read() != (want)) { printf("ASSERT FAILED line %d\n", __LINE__); return 1; } } while (0)
int main(void) {
    CASE(0, 0, 0, 1000, 0, 0);        /* no crash file: no evidence */
    CASE(1, 900, 0, 1000, 0, 0);      /* crash file from an older start: stale, no evidence */
    CASE(1, 1000, 5, 1000, 9, 0);     /* same second, older nsec: stale */
    CASE(1, 1000, 9, 1000, 9, 1);     /* same instant: counts */
    CASE(1, 1010, 0, 1000, 0, 1);     /* the previous start crashed after its boot marker: evidence */
    CASE(1, 5, 0, -1, 0, 1);          /* marker mtime unknown: presence alone, as before */
    printf("fix3 stale crash file: passed\n");
    return 0;
}
"""


def check_fix3_stale() -> int:
    cc = next((c for c in ("gcc", "cc", "clang") if shutil.which(c)), None)
    if not cc:
        print("fix3 stale crash file: SKIPPED (no host C compiler on PATH)")
        return 0
    funcs = "\n".join(c_function(MAIN_C, n) for n in ("ss_crash_is_fresh", "ss_prev_crash_read"))
    out = pathlib.Path(tempfile.mkdtemp(prefix="ss_stale_"))
    (out / "s.c").write_text(STALE_HARNESS.replace("__FUNCS__", funcs), encoding="utf-8")
    subprocess.run([cc, "-std=gnu11", "-O0", "-w", str(out / "s.c"), "-o", str(out / "s")], check=True)
    r = subprocess.run([str(out / "s")], capture_output=True, text=True)
    print(r.stdout, end="")
    return r.returncode


def main() -> int:
    check_fix1_static()
    check_fix2()
    check_fix3()
    rc = check_fix1_behaviour()
    rc = check_fix3_stale() or rc
    print("adapt rollback / demotion: " + ("FAILED" if rc else "passed"))
    return rc


if __name__ == "__main__":
    sys.exit(main())
