#!/usr/bin/env python3
"""scanout_share first-start preseed (CUSA18723 family, issue #81) against the FG path of the start.

The preseed (scanout-<title>.early + the one-shot scanout-<title>.seeded stamp) is for the canvas path only. The base
PS4 default of the same family is CLASSIC (cv_base_classic_title), so the path must be decided before the preseed.
The block of plugin_load from the path decision to ss_boot_step is compiled here unchanged, with the two files mocked:

  base PS4 AUTO / CLASSIC   no .early, no .seeded, no reserved start
  base PS4 NEW              preseed as before, once; not after a failed start, in safe state 2 or with the flag off
  PS4 Pro (every FG PATH)   never a preseed
  .early from an earlier start is kept and read the same way on every path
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


def cut(text, a, b):
    i = text.index(a)
    return text[i:text.index(b, i)]


def func(text, head):
    return cut(text, head, "\n}\n") + "\n}\n"


PRELUDE = r"""
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include "../../../overlay/title_families.h"
#include "fgpath.h"
#define LOG_DIR "/data/bb_probe"
#define STAGE(...) ((void)0)
static const char *g_title_id = "";
static struct { int fg_path; } g_cfg;
static int g_is_neo, g_bench_enabled, g_safe_never, g_fgp_base, g_ss_enabled, g_ss_prev_fail, g_ss_load_measured;
static size_t g_ss_load_free_2m;
static int f_early, f_stamp, flag_on, stamp_ok;   /* the two files, the scanout_share flag, the stamp can be written */
static int n_early, n_stamp, seen_fp, seen_step;
static int ss_flag_read(void) { return flag_on; }
static int ss_load_measured(int32_t rc) { return rc == 0; }
static size_t sceKernelGetDirectMemorySize(void) { return 0x100000000ull; }
static int32_t dm_avail_query(long s, long e, size_t a, long *p, size_t *z) { (void)s; (void)e; (void)a; (void)p; *z = 0x1000000; return 0; }
static int ss_memo_read(void) { return f_early; }
static void ss_memo_write(const char *l) { (void)l; f_early = 1; n_early++; }
static int ss_seed_stamp_read(void) { return f_stamp; }
static int ss_seed_stamp_write(void) { if (!stamp_ok) return 0; f_stamp = 1; n_stamp++; return 1; }
"""

TAIL = r"""
static int fails;
#define CHECK(c, what) do { if (!(c)) { fails++; printf("FAIL %s: title %s neo %d fg_path %d early %d stamp %d fp %d step %d\n", \
        what, g_title_id, g_is_neo, g_cfg.fg_path, f_early, f_stamp, seen_fp, seen_step); } } while (0)
static void start(const char *title, int neo, int fg_path, int early, int stamp, int prev_fail, int m)
{
    g_title_id = title; g_is_neo = neo; g_cfg.fg_path = fg_path; f_early = early; f_stamp = stamp;
    g_ss_prev_fail = prev_fail; g_safe_never = m != 8; g_fgp_base = n_early = n_stamp = 0; seen_fp = seen_step = -1;
    boot(m, 8);
}
int main(void)
{
    static const char *const fam[] = { "CUSA18723", "CUSA18742", "CUSA28863" };
    flag_on = stamp_ok = 1;
    for (unsigned i = 0; i < sizeof(fam) / sizeof(fam[0]); i++) {
        start(fam[i], 0, FGP_AUTO, 0, 0, 0, 8);
        CHECK(seen_fp == FGP_CLASSIC && g_fgp_base, "base AUTO is CLASSIC");
        CHECK(!n_early && !n_stamp && seen_step == SS_NONE, "base AUTO: no preseed");
        start(fam[i], 0, FGP_CLASSIC, 0, 0, 0, 8);
        CHECK(seen_fp == FGP_CLASSIC && !n_early && !n_stamp && seen_step == SS_NONE, "base CLASSIC: no preseed");
        /* the stamp is still unused when the player picks NEW after AUTO starts */
        start(fam[i], 0, FGP_AUTO, 0, 0, 0, 8);
        start(fam[i], 0, FGP_NEW, f_early, f_stamp, 0, 8);
        CHECK(seen_fp == FGP_NEW && n_early == 1 && n_stamp == 1 && seen_step == SS_TAKE, "base NEW: preseed");
        start(fam[i], 0, FGP_NEW, 0, 1, 0, 8);
        CHECK(!n_early && !n_stamp && seen_step == SS_NONE, "base NEW: once only");
        start(fam[i], 0, FGP_NEW, 0, 0, 1, 8);
        CHECK(!n_early && !n_stamp && seen_step == SS_NONE, "base NEW: not after a failed start");
        start(fam[i], 0, FGP_NEW, 0, 0, 0, 0);
        CHECK(!n_early && !n_stamp, "base NEW: not in safe state 2");
        stamp_ok = 0;
        start(fam[i], 0, FGP_NEW, 0, 0, 0, 8);
        CHECK(!n_early && seen_step == SS_NONE, "base NEW: no .early without the stamp");
        stamp_ok = 1; flag_on = 0;
        start(fam[i], 0, FGP_NEW, 0, 0, 0, 8);
        CHECK(!n_early && !n_stamp && seen_step == SS_NONE, "base NEW: flag off");
        flag_on = 1;
        for (int path = FGP_AUTO; path <= FGP_CLASSIC; path++) {
            start(fam[i], 1, path, 0, 0, 0, 8);
            CHECK(seen_fp == path && !g_fgp_base && !n_early && !n_stamp && seen_step == SS_NONE, "Pro: no preseed, path unchanged");
            for (int neo = 0; neo < 2; neo++) {
                start(fam[i], neo, path, 1, 0, 0, 8);
                CHECK(f_early && !n_early && !n_stamp && seen_step == SS_TAKE, "an existing .early is read as before");
                start(fam[i], neo, path, 1, 1, 1, 8);
                CHECK(!n_early && !n_stamp && seen_step == SS_DROP_CLASSIC, "an existing .early after a failed start");
            }
        }
    }
    for (int path = FGP_AUTO; path <= FGP_CLASSIC; path++) {   /* a title outside the family: never */
        start("CUSA08519", 0, path, 0, 0, 0, 8);
        CHECK(!n_early && !n_stamp, "other title");
    }
    printf(fails ? "ss_preseed_path: FAILED\n" : "ss_preseed_path: OK\n");
    return fails != 0;
}
"""


def main():
    pl = MAIN[MAIN.index("plugin_load(s32 argc"):]
    block = cut(pl, "const char *fgp_why = 0, *fgp_pin_why = 0;", "            if (ss_passive) {\n                g_ss_enabled = 0;")
    assert pl.index("g_is_neo = sceKernelIsNeoMode()") < pl.index(block), "the console model is known before the path"
    src = (PRELUDE + cut(MAIN, "static int ss_seed_step(", "/* frame-120 refusal:") + '#define ISSUE81_FAMILY "CUSA18723"\n'
           + func(HOOKS, "static inline int __attribute__((unused)) cv_base_classic_title(void)")
           + func(HOOKS, "static inline int __attribute__((unused)) cv_pro_classic_pin_title(void)")
           + cut(MAIN, "static int ss_seed_title(void)", "\n") + "\n"
           + "static void boot(int m, int m_cfg)\n{\n        " + block
           + "            seen_step = st;\n        }\n        seen_fp = fp;\n}\n" + TAIL)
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
