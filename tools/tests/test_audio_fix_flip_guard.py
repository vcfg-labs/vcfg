#!/usr/bin/env python3
"""Compiled harness: CUSA07820 audio_fix default, the adapt audio_fix_off latch (crash gate + boot latch), and the
SetFlipRate bad-rate guard. The real code is extracted from classic/source/main.c and debug_hooks.h and compiled with
the host compiler (config.json llvm_bin, else host clang/cc), as test_shave14.py does."""
from __future__ import annotations

import sys
import unittest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
from test_pace_policy import MAIN_C, ROOT, compile_and_run, extract_function  # noqa: E402

HOOKS_H = (ROOT / "classic" / "source" / "debug_hooks.h").read_text(encoding="utf-8", errors="replace")
MAIN = MAIN_C.replace("\r\n", "\n")
FAMILIES = (ROOT / "overlay" / "title_families.h").read_text(encoding="utf-8").replace("#pragma once", "")


def between(src: str, start: str, end: str) -> str:
    i = src.index(start)
    return src[i:src.index(end, i)]


def braced_block(src: str, start: str) -> str:
    """`start` up to the brace closing the first `{` after it."""
    i = src.index(start)
    pos = src.index("{", i)
    end, depth = pos + 1, 1
    while depth:
        depth += (src[end] == "{") - (src[end] == "}")
        end += 1
    return src[i:end]


PRELUDE = r"""
#include <stdio.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
__FAMILIES__
typedef struct { int audio_fix, present_copy, two_buffer, shave_mode, reg_mode, pace_order, fps_lock, post_mid, game_vectors, audio_fix_ini; } fg_config_t;
static char g_title_id[16];
static int g_is_neo;
static fg_config_t g_cfg;
static void set_title(const char *t) { snprintf(g_title_id, sizeof(g_title_id), "%s", t); }
"""

AUDIO = PRELUDE + r"""
#define LOG_DIR "/data/bb_probe"
#define INJECT_AFTER_FLIPS 120
static volatile int g_adapt_audio_fix_off;
static int g_af_adapt_overridden;
static size_t g_af_preshave_len;
static uint64_t g_af_preshave_us = 10000000, us = 10040000;   /* field: crash ~40 ms after the pre-shave */
static uint32_t g_flips, g_vo_submit_flips, g_dbg_alloc_fail;
static int g_crash_game_oom;
static int sig = 10;   /* the crash handler's signal: SIGBUS, as in the field crashes */
/* vfs: one adapt file, append-only open as the crash handler uses it */
static char vfs[512]; static int vfs_opens, vfs_flags;
static int sceKernelOpen(const char *p, int f, int m) { (void)p; (void)m; vfs_opens++; vfs_flags = f; if (!(f & 0x8)) vfs[0] = 0; return 3; }
static long sceKernelWrite(int fd, const void *b, size_t n) { (void)fd; strncat(vfs, (const char *)b, n); return (long)n; }
static int sceKernelClose(int fd) { (void)fd; return 0; }
static int crash_lines;
static void crash_write_both(int a, int b, const char *f, ...) { (void)a; (void)b; (void)f; crash_lines++; }

__TITLE_DEFAULTS__
__AUDIO_FNS__

static void boot_latch(void)
{
    fg_config_t c = g_cfg;
    adapt_audio_fix_latch(&c);
    g_cfg.audio_fix = c.audio_fix;
}

/* the crash handler's audio_fix_off rule; adapt_written: whether an O_TRUNC rule above already rewrote the file */
static void crash(int adapt_written_in)
{
    int fd_c = -1, fd_b = -1;
    char apath[64];
    snprintf(apath, sizeof(apath), LOG_DIR "/adapt-%s.ini", g_title_id);
__GATE__
    adapt_written = adapt_written_in;
    (void)afoff;
__APPEND__
}

static int title_default(const char *t, int neo)
{
    fg_config_t c; memset(&c, 0, sizeof(c));
    set_title(t); g_is_neo = neo;
    cfg_apply_title_defaults(&c);
    return c.audio_fix;
}

/* boot: title default, then an ini audio_fix (-1: none; set: the user's, audio_fix_ini), then the adapt latch */
static int boot(const char *t, int ini_af, int latch)
{
    g_cfg.audio_fix = title_default(t, 0); g_cfg.audio_fix_ini = 0;
    if (ini_af >= 0) { g_cfg.audio_fix = ini_af; g_cfg.audio_fix_ini = 1; }
    g_adapt_audio_fix_off = latch; g_af_adapt_overridden = 0;
    boot_latch();
    return cusa04529_audio_fix();
}

int main(void)
{
    printf("def_07820 %d\n", title_default("CUSA07820", 0));
    printf("def_00341 %d\n", title_default("CUSA00341", 0));
    printf("def_00341_pro %d\n", title_default("CUSA00341", 1));
    printf("def_10249 %d\n", title_default("CUSA10249", 0));
    printf("boot_00341_nolatch %d\n", boot("CUSA00341", -1, 0));
    { int v = boot("CUSA00341", -1, 1); printf("boot_00341_latch %d %d\n", v, g_af_adapt_overridden); }
    printf("boot_07820_ini1_nolatch %d\n", boot("CUSA07820", 1, 0));
    { int v = boot("CUSA07820", 1, 1); printf("boot_07820_ini1_latch %d %d\n", v, g_af_adapt_overridden); }
    { int v = boot("CUSA07820", 2, 1); printf("boot_07820_ini2_latch %d %d\n", v, g_af_adapt_overridden); }
    { int v = boot("CUSA00341", 1, 1); printf("boot_00341_ini1_latch %d %d\n", v, g_af_adapt_overridden); }
    { int v = boot("CUSA10249", -1, 1); printf("boot_10249_latch %d %d\n", v, g_af_adapt_overridden); }

    /* crash gate */
    set_title("CUSA07820"); g_adapt_audio_fix_off = 0; g_af_preshave_len = 0x15800000u; g_flips = 0; g_vo_submit_flips = 0;
    strcpy(vfs, "adapt_ver = 234\nshave2_failed = 1\nshave_mode = 0\n"); vfs_opens = 0;
    crash(0);
    printf("gate_early %d opens=%d append=%d keep=%d has=%d\n", (int)g_adapt_audio_fix_off, vfs_opens, (vfs_flags & 0x8) != 0,
           strstr(vfs, "shave2_failed = 1\n") != NULL, strstr(vfs, "audio_fix_off = 1\n") != NULL);
    /* an O_TRUNC rule above already wrote the file (with afoff): no second write */
    g_adapt_audio_fix_off = 0; vfs_opens = 0; crash(1);
    printf("gate_written %d opens=%d\n", (int)g_adapt_audio_fix_off, vfs_opens);
    /* already latched: no new write */
    vfs_opens = 0; crash(0);
    printf("gate_already %d opens=%d\n", (int)g_adapt_audio_fix_off, vfs_opens);
    /* crash at or after FG injection (INJECT_AFTER_FLIPS), by either flip counter */
    g_adapt_audio_fix_off = 0; g_flips = INJECT_AFTER_FLIPS; vfs_opens = 0; crash(0);
    printf("gate_late %d opens=%d\n", (int)g_adapt_audio_fix_off, vfs_opens);
    g_flips = 0; g_vo_submit_flips = INJECT_AFTER_FLIPS; vfs_opens = 0; crash(0);
    printf("gate_late_vo %d opens=%d\n", (int)g_adapt_audio_fix_off, vfs_opens);
    g_vo_submit_flips = 0;
    /* game OOM: not a pre-shave crash */
    g_crash_game_oom = 1; vfs_opens = 0; crash(0);
    printf("gate_oom %d opens=%d\n", (int)g_adapt_audio_fix_off, vfs_opens);
    g_crash_game_oom = 0;
    /* a refused game allocation this boot (alloc_fail > 0): an out-of-memory crash, not the pre-shave's */
    g_dbg_alloc_fail = 1; vfs_opens = 0; crash(0);
    printf("gate_allocfail %d opens=%d\n", (int)g_adapt_audio_fix_off, vfs_opens);
    g_dbg_alloc_fail = 0;
    /* not the field signal (SIGBUS): SIGSEGV, SIGABRT, SIGILL */
    sig = 11; vfs_opens = 0; crash(0);
    printf("gate_sigsegv %d opens=%d\n", (int)g_adapt_audio_fix_off, vfs_opens);
    sig = 6; vfs_opens = 0; crash(0);
    printf("gate_sigabrt %d opens=%d\n", (int)g_adapt_audio_fix_off, vfs_opens);
    sig = 4; vfs_opens = 0; crash(0);
    printf("gate_sigill %d opens=%d\n", (int)g_adapt_audio_fix_off, vfs_opens);
    sig = 10;
    /* crash more than 2 s after the pre-shave: unrelated to it */
    us = g_af_preshave_us + 2000001ull; vfs_opens = 0; crash(0);
    printf("gate_stale %d opens=%d\n", (int)g_adapt_audio_fix_off, vfs_opens);
    us = g_af_preshave_us + 40000ull;
    /* no pre-shave this boot */
    g_af_preshave_len = 0; vfs_opens = 0; crash(0);
    printf("gate_nopre %d opens=%d\n", (int)g_adapt_audio_fix_off, vfs_opens);
    g_af_preshave_len = 0x15800000u;
    /* CUSA10249: excluded */
    set_title("CUSA10249"); vfs_opens = 0; crash(0);
    printf("gate_10249 %d opens=%d\n", (int)g_adapt_audio_fix_off, vfs_opens);
    /* a title outside the family */
    set_title("CUSA00265"); vfs_opens = 0; crash(0);
    printf("gate_other %d opens=%d\n", (int)g_adapt_audio_fix_off, vfs_opens);
    return 0;
}
"""

FLIP = PRELUDE + r"""
#include <stdarg.h>
static int g_dbg_hooks, g_bench_enabled, g_safe, g_safe_active, g_mode_raw = 8;
static int32_t g_game_flip_rate = -1;
static int kcalls, klast_rate, lg_bad;
static uint16_t k_stub_code = 0x25ff;
static struct { void *StubPtr; } Detour_sceVideoOutSetFlipRate = { &k_stub_code };
static void crash_handlers_install(void) {}
static int read_mode_raw(void) { return g_mode_raw; }
static void lg(const char *f, ...) { if (strstr(f, "SETFLIPRATE bad rate")) lg_bad++; }
#define STAGE(...) do { } while (0)
static int32_t k_set_flip_rate(int32_t h, int32_t r) { (void)h; kcalls++; klast_rate = r; return (r < 0 || r > 2) ? (int32_t)0x80290001u : 0; }
#define HOOK_CONTINUE(name, type, ...) ((type)k_set_flip_rate)(__VA_ARGS__)
__HOOK__

int main(void)
{
    set_title("CUSA00265");
    g_game_flip_rate = 1;
    int32_t r = sceVideoOutSetFlipRate_hook(0, 0x7fffffff);
    printf("bad r=%d kcalls=%d gfr=%d lg=%d\n", (int)r, kcalls, (int)g_game_flip_rate, lg_bad);
    r = sceVideoOutSetFlipRate_hook(0, -1);
    printf("neg r=%d kcalls=%d gfr=%d lg=%d\n", (int)r, kcalls, (int)g_game_flip_rate, lg_bad);
    g_bench_enabled = 1;
    r = sceVideoOutSetFlipRate_hook(0, 3);
    printf("bench_bad r=%d kcalls=%d gfr=%d lg=%d\n", (int)r, kcalls, (int)g_game_flip_rate, lg_bad);
    g_bench_enabled = 0;
    g_mode_raw = 0;
    r = sceVideoOutSetFlipRate_hook(0, 2);
    printf("valid r=%d kcalls=%d rate=%d gfr=%d\n", (int)r, kcalls, klast_rate, (int)g_game_flip_rate);
    g_mode_raw = 8;
    r = sceVideoOutSetFlipRate_hook(0, 1);
    printf("valid_m8 r=%d kcalls=%d rate=%d gfr=%d\n", (int)r, kcalls, klast_rate, (int)g_game_flip_rate);
    return 0;
}
"""


def rows(out: str) -> dict:
    return {ln.split()[0]: ln.split()[1:] for ln in out.splitlines() if ln.strip()}


class AudioFixLatch(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        audio = "\n".join(extract_function(HOOKS_H, "static inline __attribute__((unused)) int %s(" % f)
                          for f in ("cusa04529_audio_title", "cusa04529_audio_fix"))
        latch = extract_function(MAIN, "static void adapt_audio_fix_latch(fg_config_t *c)")
        gate = between(HOOKS_H, "        int af_off_new =", "        if (vcfg_in_family(g_title_id, \"CUSA11456\") &&")
        append = braced_block(HOOKS_H, "        if (af_off_new) {")
        src = (AUDIO.replace("__FAMILIES__", FAMILIES)
               .replace("__TITLE_DEFAULTS__", extract_function(MAIN, "static void cfg_apply_title_defaults(fg_config_t *c)"))
               .replace("__AUDIO_FNS__", audio + "\n" + latch)
               .replace("__GATE__", gate).replace("__APPEND__", append))
        cls.r = rows(compile_and_run(src))

    def test_title_defaults(self) -> None:
        self.assertEqual(self.r["def_07820"], ["0"])
        self.assertEqual(self.r["def_00341"], ["1"])
        self.assertEqual(self.r["def_00341_pro"], ["0"])
        self.assertEqual(self.r["def_10249"], ["1"])

    def test_boot_latch(self) -> None:
        self.assertEqual(self.r["boot_00341_nolatch"], ["1"])
        self.assertEqual(self.r["boot_00341_latch"], ["0", "1"])
        # an explicit ini audio_fix=1/2 opts CUSA07820 in and wins over the adapt latch (fe270cc review, low 2)
        self.assertEqual(self.r["boot_07820_ini1_nolatch"], ["1"])
        self.assertEqual(self.r["boot_07820_ini1_latch"], ["1", "0"])
        self.assertEqual(self.r["boot_07820_ini2_latch"], ["2", "0"])
        self.assertEqual(self.r["boot_00341_ini1_latch"], ["1", "0"])
        # CUSA10249: its audio_fix also drives the boot budget, the latch does not apply
        self.assertEqual(self.r["boot_10249_latch"], ["1", "0"])

    def test_crash_gate(self) -> None:
        # early crash after the pre-shave, no other rule wrote the file: appended, the existing keys stay
        self.assertEqual(self.r["gate_early"], ["1", "opens=1", "append=1", "keep=1", "has=1"])
        self.assertEqual(self.r["gate_written"], ["1", "opens=0"])
        self.assertEqual(self.r["gate_already"], ["1", "opens=0"])
        # fe270cc review, low 1: only the field signature (SIGBUS, no refused game allocation) latches
        for k in ("gate_late", "gate_late_vo", "gate_oom", "gate_allocfail", "gate_sigsegv", "gate_sigabrt", "gate_sigill",
                  "gate_stale", "gate_nopre", "gate_10249", "gate_other"):
            self.assertEqual(self.r[k], ["0", "opens=0"], k)

    def test_every_adapt_writer_keeps_the_key(self) -> None:
        crash = between(HOOKS_H, 'snprintf(apath, sizeof(apath), LOG_DIR "/adapt-%s.ini", g_title_id);',
                        '"=== END CRASH REPORT ===\\n"')
        self.assertEqual(crash.count("sceKernelOpen(apath, 0x601 /*O_WRONLY|O_CREAT|O_TRUNC*/"), 3)
        self.assertEqual(crash.count("adapt_written = 1;"), 3)
        self.assertEqual(crash.count(", afoff,"), 3)
        save = extract_function(MAIN, "static int save_adapt_ini(void)")
        self.assertIn('"audio_fix_off = 1\\n"', save)
        self.assertIn("!af_off)", save)
        self.assertIn("sig = fnv1a_bytes(sig, &af_off, sizeof(af_off));", save)
        self.assertNotIn("g_adapt_audio_fix_off = 0", save)   # not reset after 600 flips
        parse = extract_function(MAIN, "static int parse_ini_file_ex(")
        self.assertIn('strcmp(key, "audio_fix_off") == 0', parse)
        # the user's audio_fix (config.ini / config-<TITLE>.ini, not the adapt file) is marked, cfg_defaults clears it
        self.assertIn("if (!is_adapt) c->audio_fix_ini = 1;", parse)
        self.assertIn("c->audio_fix_ini  = 0;", extract_function(MAIN, "static void cfg_defaults(fg_config_t *c)"))
        self.assertIn("g_adapt_audio_fix_off = raw_audio_fix_off;", between(parse, "if (is_adapt) {", "}"))


RELOAD = r"""
#include <stdio.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
__FAMILIES__
#define LOG_DIR "/data/bb_probe"
#define GVL_ON 0x01u
__CFG_T__
static volatile fg_config_t g_cfg;
static char g_title_id[16];
static int g_is_neo, g_boot_preset;
static volatile int g_adapt_audio_fix_off, g_adapt_shave2_failed, g_pro_try, g_pro_try_tripped, g_fg_off, g_detected_60fps;
static volatile int g_opt_fast, g_opt_sharp, g_opt_nostr, g_opt_nocf;
static uint32_t g_hud_packed, g_hud_file_packed;
static volatile uint32_t g_gv_letters_base;
static int g_ini_af, g_ini_user;   /* audio_fix every config file read gives; g_ini_user: the user's ini sets it (else title default) */
static void cfg_defaults(fg_config_t *c) { memset(c, 0, sizeof(*c)); }
static int parse_ini_file(const char *p, fg_config_t *c, uint32_t *h) { (void)p; (void)h; c->audio_fix = g_ini_af; c->audio_fix_ini = g_ini_user; return 1; }
static void apply_adapt_ini(fg_config_t *c, void *x) { (void)c; (void)x; }
static void forcefg_sync_ex(int a, int b, int w) { (void)a; (void)b; (void)w; }
static void gv_set_letters(uint32_t l) { (void)l; }
static void lg(const char *f, ...) { (void)f; }
static void opt_log_effective(const char *why) { (void)why; }
__FNS__

static void run(const char *t, int ini_af, int user, int latch)
{
    snprintf(g_title_id, sizeof(g_title_id), "%s", t);
    g_ini_af = ini_af; g_ini_user = user; g_adapt_audio_fix_off = latch; g_af_adapt_overridden = 0;
    load_early_adapt_cfg();
    int boot = g_cfg.audio_fix;
    fg_config_t c; cfg_defaults(&c); c.audio_fix = ini_af == 1 ? 2 : ini_af; c.audio_fix_ini = user;   /* reloaded file: a different value */
    cfg_apply_live(&c, NULL);   /* hot-reload / menu save */
    printf("%s_%d%s_%d %d %d %d\n", t, ini_af, user ? "u" : "", latch, boot, g_cfg.audio_fix, g_af_adapt_overridden);
}

int main(void)
{
    run("CUSA07820", 1, 0, 1);
    run("CUSA07820", 1, 0, 0);
    run("CUSA00341", 1, 0, 1);
    run("CUSA10249", 1, 0, 1);
    run("CUSA00265", 1, 0, 1);
    run("CUSA07820", 1, 1, 1);
    run("CUSA00341", 1, 1, 1);
    return 0;
}
"""


class AudioFixReload(unittest.TestCase):
    """load_early_adapt_cfg and cfg_apply_live both apply the latch: a config reload does not bring audio_fix back."""

    @classmethod
    def setUpClass(cls) -> None:
        cfg_t = MAIN[MAIN.index("typedef struct {\n    int framegen;"):]
        cfg_t = cfg_t[:cfg_t.index("} fg_config_t;") + len("} fg_config_t;")]
        regdef = next(ln for ln in MAIN.splitlines() if ln.startswith("static int g_reg_deferred = 0"))
        afdef = next(ln for ln in MAIN.splitlines() if ln.startswith("static int g_af_adapt_overridden = 0"))
        fns = "\n".join([regdef, afdef] + [extract_function(MAIN, sig) for sig in (
            "static void cfg_slim(fg_config_t *c)", "static void adapt_audio_fix_latch(fg_config_t *c)",
            "static void cfg_apply_live(", "static void load_early_adapt_cfg(")])
        src = RELOAD.replace("__FAMILIES__", FAMILIES).replace("__CFG_T__", cfg_t).replace("__FNS__", fns)
        cls.r = rows(compile_and_run(src))

    def test_latch_survives_reload(self) -> None:
        # boot value, value after cfg_apply_live, the ini value the latch overrode (first one kept for the STAGE log)
        self.assertEqual(self.r["CUSA07820_1_1"], ["0", "0", "1"])
        self.assertEqual(self.r["CUSA00341_1_1"], ["0", "0", "1"])

    def test_no_latch_or_excluded_title(self) -> None:
        self.assertEqual(self.r["CUSA07820_1_0"], ["1", "2", "0"])
        self.assertEqual(self.r["CUSA10249_1_1"], ["1", "2", "0"])
        self.assertEqual(self.r["CUSA00265_1_1"], ["1", "2", "0"])

    def test_user_ini_wins_over_latch(self) -> None:
        # audio_fix in the user's ini (audio_fix_ini): the latch keeps it at boot and on reload (fe270cc review, low 2)
        self.assertEqual(self.r["CUSA07820_1u_1"], ["1", "2", "0"])
        self.assertEqual(self.r["CUSA00341_1u_1"], ["1", "2", "0"])


class SetFlipRateGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        hook = extract_function(MAIN, "int32_t sceVideoOutSetFlipRate_hook(int32_t handle, int32_t rate)")
        cls.r = rows(compile_and_run(FLIP.replace("__FAMILIES__", FAMILIES).replace("__HOOK__", hook)))

    def test_bad_rate_ignored(self) -> None:
        self.assertEqual(self.r["bad"], ["r=0", "kcalls=0", "gfr=1", "lg=1"])
        self.assertEqual(self.r["neg"], ["r=0", "kcalls=0", "gfr=1", "lg=1"])   # logged once
        self.assertEqual(self.r["bench_bad"], ["r=0", "kcalls=0", "gfr=1", "lg=1"])

    def test_valid_rate_passes(self) -> None:
        self.assertEqual(self.r["valid"], ["r=0", "kcalls=1", "rate=2", "gfr=2"])
        self.assertEqual(self.r["valid_m8"], ["r=0", "kcalls=2", "rate=0", "gfr=1"])   # mode 8: 60 Hz output, as before


if __name__ == "__main__":
    unittest.main()
