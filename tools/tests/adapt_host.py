"""Product text shared by the harnesses that load / write the adaptation profile (adapt-<TITLE>.ini) on the host.

parse_ini_file_ex / load_adapt_ini / save_adapt_ini (main.c) and the crash handler's SELF-ADAPT block (debug_hooks.h)
gained state over 2.37: OOMADAPT, GAME OOM, the beta defaults, force_fg. Everything here is cut from the sources as it
stands, so a renamed or removed variable breaks the suites at the extraction, never silently.
"""
import re

import test_auto_canvas as ac

MAIN_C = (ac.ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8")
HOOKS_H = (ac.ROOT / "classic" / "source" / "debug_hooks.h").read_text(encoding="utf-8")
KV_H = (ac.ROOT / "classic" / "source" / "ini_kv.h").read_text(encoding="utf-8")

# OOMADAPT / GAME OOM state of the crash block, with the limits beside it
OOM_STATE = "".join(ac.define_line(HOOKS_H, n) for n in
                    ("GAME_OOM_KEEP2_WINDOW_US", "OOM_ADAPT_WINDOW_US", "OOM_ADAPT_MIN_BIG_FAILS", "GAME_OOM_MIN_LEN")) + "".join(
    re.search(rf"^static [^\n]*\b{n}\b[^\n]*;[^\n]*\n", HOOKS_H, re.M)[0] for n in
    ("g_oom_adapt_on", "g_oom_big_fail", "g_oom_big_us", "g_game_oom_us", "g_game_oom_len", "g_game_oom_flips",
     "g_crash_game_oom", "g_af_preshave_len", "g_af_preshave_us"))

# the adapt keys and beta defaults the ini reader and writer use
ADAPT_STATE = "".join(
    re.search(rf"^static [^\n]*\b{n}\b[^\n]*;[^\n]*\n", MAIN_C, re.M)[0] for n in
    ("g_adapt_oom_fg_off", "g_adapt_oom_safe_prev", "g_safe_st_boot", "g_beta_ini_set", "g_ov_only", "g_boot_fg_off")) + ac.define_line(MAIN_C, "ADAPT_OOM_FG_OFF_KEYS")

# force_fg stays off in these harnesses: its sync has nothing to do then (test_forcefg.py covers it)
FORCEFG_STUB = "static void forcefg_sync_boot(int plock, int proute) { (void)plock; (void)proute; }\n"


def adapt_fns() -> str:
    """adapt_fg_forced_off, ini_parse_kv_int, beta_default (a release build: no beta default) and beta_ini_commit."""
    beta = MAIN_C[MAIN_C.index("static int g_beta_exp_off = 0;"):MAIN_C.index("// the effective on/off of a flag: t =")]
    return ('#define VCFG_IS_BETA 0   /* the release rules; test_beta_defaults.py covers the beta ones */\n'
            + ac.fn(MAIN_C, "static inline __attribute__((unused)) int adapt_fg_forced_off(void)")
            + ac.fn(KV_H, "static int ini_parse_kv_int(") + beta)


BETA_INI_COMMIT = ac.fn(MAIN_C, "static void beta_ini_commit(")
SIG_NAME = ac.fn(HOOKS_H, "static const char *sig_name_str(")
