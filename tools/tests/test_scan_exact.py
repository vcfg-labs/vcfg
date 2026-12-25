#!/usr/bin/env python3
"""scan_exact: a scanout that fits beside the pool only to the byte is taken, on the 64 KB grid and without a margin.

The real block of canvas_np_choose and the real fit (netpool.h) run on the free memory of refused starts from the testers' boot
logs. 1. What fits now and what still does not. 2. Nothing changes where the old rule already fits, with a reserve, for the 720p
frame and with the flag off. 3. Without np_slim (a release build) control + base go to FlexibleMemory too when it holds them."""
import pathlib
import re
import subprocess
import sys

import host_cc

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "scan_exact"
MAIN = (SRC / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
NP = (SRC / "netpool.h").read_text(encoding="utf-8")
LIVE = (SRC / "canvas_live.h").read_text(encoding="utf-8")


def cut(t: str, a: str, b: str) -> str:
    i = t.index(a)
    return t[i:t.index(b, i)]


def define(t: str, name: str) -> str:
    return re.search(rf"^#define {name} .*$", t, re.M).group(0) + "\n"


BLOCK = cut(MAIN, "        if (form == NP_FIT_NONE && g_scan_exact &&", "        // poolbig: the scanout into the pool too")
C = (
    "#include <stdio.h>\n#include <stdint.h>\n#include <stddef.h>\n"
    + define(LIVE, "CV_CTL_BYTES") + define(MAIN, "GPU_SZ_BASE") + define(MAIN, "NP_SLIM_MARGIN") + define(LIVE, "CV_720_SURFACE")
    + define(MAIN, "CV_LITE_FLEX_MARGIN") + define(MAIN, "SCAN_EXACT_FLEX") + cut(NP, "#define NP_NG 5", "#define NP_ALIGN") + cut(NP, "typedef struct {\n    uint32_t mask;", "} NpPlan;") + "} NpPlan;\n"
    + cut(NP, "typedef struct {\n    uint64_t scan;", "/* the rule of main.c canvas_dm_fits")
    + cut(NP, "static int np_dm_fits(", "\n}\n") + "\n}\n" + cut(NP, "static int np_fit(", "\n}\n") + "\n}\n"
    + r"""
#define np_logf(...) do { } while (0)
static int tail_on(void) { return 0; } static uint64_t tail_find(size_t one) { (void)one; return 0; } static void tail_lost(const char *why) { (void)why; } __attribute__((unused)) static int g_tail_scan; __attribute__((unused)) static int g_mem_tight; __attribute__((unused)) static uint64_t g_cv_np_scan;   /* tail_scan.h, its own test */
static int g_is_neo, g_scan_exact = 1, g_scan_ex, g_np_slim_own_flex; static uint32_t g_flips = 120;
static void *np_slim_ctl_flex(size_t a, size_t b) { (void)a; (void)b; return 0; }
static void *(*cv_ctl_flex_fn)(size_t, size_t);
/* canvas_np_choose up to the block, the block, and what is left: the form. *old = the form without the block */
static int choose(size_t one, uint64_t k64, uint64_t m2, uint64_t flex, int slim, int reserve, int *old)
{
    static const NpPlan plan = { .mask = NP_ALL }; const NpPlan *pl = &plan;
    NpFitIn in = { 0 };
    g_scan_ex = 0; g_np_slim_own_flex = 0; cv_ctl_flex_fn = slim ? np_slim_ctl_flex : 0;
    in.scan = ((uint64_t)one + 0x1FFFFFu) & ~(uint64_t)0x1FFFFFu;
    in.dm_big = m2; in.dm_64k = k64; in.flex = flex; in.own = CV_CTL_BYTES + GPU_SZ_BASE; in.have_reserve = reserve;
    in.margin = slim ? NP_SLIM_MARGIN : 0u;
    if (slim && flex >= in.own + CV_LITE_FLEX_MARGIN) { g_np_slim_own_flex = 1; in.own = 0; }
    int form = np_fit(pl, &in);
    *old = form;
@BLOCK@
    return form;
}
#define MB 0x100000ull
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); return 1; } } while (0)
int main(void)
{
    const size_t one = 0x800000u; int old, f;
    /* starts of the logs: largest free block on 64 KB, on 2 MB, FlexibleMemory */
    static const struct { uint64_t k64, m2, flex; int fits; } s[] = {
        { 0x800000, 0x800000, 132 * MB, 1 }, { 0x800000, 0x800000, 60 * MB, 1 }, { 0x800000, 0x7e0000, 13 * MB, 1 }, { 0x900000, 0x800000, 316 * MB, 1 },
        { 0x7e0000, 0x600000, 122 * MB, 0 }, { 0x7f0000, 0x600000, 122 * MB, 0 }, { 0x1f0000, 0, 4 * MB, 0 }, { 0, 0, 265 * MB, 0 },
        { 0x800000, 0x800000, 5 * MB, 1 }, { 0x800000, 0x800000, 0x440000, 1 },   /* the title of the console run; the least that does */
        { 0x800000, 0x800000, 0x43c000, 0 }, { 0x840000, 0x800000, 4 * MB, 1 } };   /* FlexibleMemory does not hold control + base: 0x40000 more */
    for (int slim = 0; slim < 2; slim++)
        for (unsigned i = 0; i < sizeof(s) / sizeof(s[0]); i++) {
            f = choose(one, s[i].k64, s[i].m2, s[i].flex, slim, 0, &old);
            if (f != (s[i].fits ? NP_FIT_ALL : NP_FIT_NONE) || old != NP_FIT_NONE || g_scan_ex != s[i].fits) { printf("start %u slim %d: form %d old %d\n", i, slim, f, old); return 1; }
            if (s[i].fits) CHECK(g_np_slim_own_flex == (s[i].flex >= 0x440000u) && (!g_np_slim_own_flex || cv_ctl_flex_fn));
        }
    /* where the old rule fits, the old way stays */
    for (int slim = 0; slim < 2; slim++) { f = choose(one, 64 * MB, 64 * MB, 100 * MB, slim, 0, &old); CHECK(f == NP_FIT_ALL && old == f && !g_scan_ex); }
    f = choose(one, 0x1d0000, 0, 4 * MB, 1, 1, &old); CHECK(f == NP_FIT_ALL && old == f && !g_scan_ex);          /* the reserve holds the scanout */
    f = choose(one, 0x10000, 0, 4 * MB, 1, 1, &old); CHECK(f == NP_FIT_NONE && !g_scan_ex);                       /* a reserve, but no room for the rest */
    f = choose(CV_720_SURFACE, 0x388000, 0x388000, 100 * MB, 0, 0, &old); CHECK(f == NP_FIT_NONE && !g_scan_ex);
    g_scan_exact = 0; f = choose(one, 0x800000, 0x800000, 132 * MB, 1, 0, &old); CHECK(f == NP_FIT_NONE && !g_scan_ex);
    puts("ok");
    return 0;
}
""").replace("@BLOCK@", BLOCK)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    c, exe = OUT / "t.c", OUT / "t.exe"
    c.write_text(C, encoding="utf-8")
    subprocess.run(host_cc.cmd("-std=gnu11", "-O1", "-Wall", "-Wno-unused-variable", "-Wno-unused-function", "-Werror", str(c), "-o", str(exe)), check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout
    print("the fit on the starts of the logs:", r.stdout.strip())
    act = cut(MAIN, "static void safe_try_activate(uint32_t handle)\n{", "static uint64_t g_pace_next = 0;")
    take = cut(act, "    if (!m && g_scan_ex && !g_pre_mem) {", "    for (int n = want; !m && n >= 1;")
    assert "need, 0x10000u, 3 /*WC_GARLIC*/, &ph);" in take and "g_dm_no_flex = 1;" in take and "nm = 1;" in take
    assert "g_pre_mem = m; g_pre_size = need; g_pre_mem_phys = ph;" in take, "the block is known to the valve and to the release guard"
    assert act.count("(g_np_slim || g_scan_ex) && g_cv_np && g_np_slim_own_flex") == 2, "control + base: both places that ask"
    ch = cut(MAIN, "static int canvas_np_choose(size_t one)\n{", "\n}\n")
    # in is filled field by field on the stack: every field of the struct has to be written before the first fit (exact was not)
    fields = re.findall(r"^    (?:uint64_t|int) (\w+);", cut(NP, "typedef struct {\n    uint64_t scan;", "} NpFitIn;"), re.M)
    head = ch[ch.index("NpFitIn in;"):ch.index("form = np_fit(pl, &in);")]
    assert "exact" in fields and not [f for f in fields if f"in.{f} =" not in head], [f for f in fields if f"in.{f} =" not in head]
    assert ch.index("g_ss_scan_short = form") < ch.index("g_scan_exact") < ch.index("np_fit_scan(") < ch.index("NETPOOL 720 rung"), "before the 720p frame"
    rd = cut(MAIN, 'LOG_DIR "/scan_exact", 0, 0)', "}")
    assert "static int g_scan_exact __attribute__((unused)) = 0;" in MAIN and "g_scan_exact = beta_flag_eff(has ? t : NULL, 0, 1);" in rd, "off without a file"
    assert "g_mem_tight = 1;" in take, "the overlay takes less FlexibleMemory (vov_ready)"
    print("test_scan_exact: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
