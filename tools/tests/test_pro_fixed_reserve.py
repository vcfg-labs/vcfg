#!/usr/bin/env python3
"""PS4 Pro: the 10 MB of the display reserve (canvas_reserve.h) for a title whose reserve is 8 MB from the start (CUSA10249) and for a start that holds none.
Two starts of one title: the first is refused at frame 120 because 8 MB hold no tiled 1920x1080 picture (0x900000), the second has to get it. What runs is the
reserve block of plugin_load, the line behind cr_boot, canvas_reserve.h, reserve8_no_use and mid1080_in_reserve as they stand in the source; the game between
them takes what is left. Before 2026-12-28 the second start took 8 MB again, because the size was fixed before the file was read."""
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
OUT = ROOT / "build" / "tests" / "pro_fixed_reserve"


def read(n: str) -> str:
    return (SRC / n).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


def cut(s: str, a: str, b: str) -> str:
    i = s.index(a)
    return s[i:s.index(b, i) + len(b)]


def fn(s: str, head: str) -> str:
    return cut(s, head, "\n}\n")


MAIN, HOOKS, BUSY, CR = read("main.c"), read("debug_hooks.h"), read("busy_memo.h"), read("canvas_reserve.h")
LOAD = MAIN[MAIN.index("plugin_load(s32 argc"):]
LATE = cut(LOAD, "        if (late_alloc) {\n", "\n        }\n")
RESERVE = cut(LOAD, "        if ((m == 4 || m >= 6) && !g_bench_enabled && !late_alloc) {\n", "            if (start_ti == 0) ef_start();\n        }\n")
BEHIND = "".join(re.findall(r"    cr_boot\(\);[^\n]*\n(    if \(g_pre_mem && g_pre_size == PRE_FLOOR_PRO[^\n]*\n)", LOAD))
C = r"""
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <stddef.h>
#define LOG_DIR "/data"
#define CV_BOOT_RESERVE 0x2000000u
#define PRE_FLOOR_PRO 0xA00000u
#define VCFG_TRACE_VERSION "2.38"
#define INJECT_AFTER_FLIPS 120
#define STAGE(...) do { if (say) { printf("  "); printf(__VA_ARGS__); printf("\n"); } } while (0)
#define lg(...) ((void)0)
#define klog(...) ((void)0)
static size_t g_pre_floor, g_pre_size; static void *g_pre_mem; static long g_pre_mem_phys;
static char g_title_id[16] = "CUSA10249";
static int say, bad, g_ss_enabled, g_canvas_mode, g_is_neo, g_t_is_neo, g_cv_res_memo, g_rm_blamed, g_rm_trying, g_ua_trying, g_cr_trying, g_bench_enabled, g_mid1080_on = 1, g_scan_lin, g_cv_720, g_pro_res_gt1080, fixed8;
static uint32_t g_flips, g_vo_submit_flips, g_avail_reserve_n, g_cv_boot_reserve_n, g_bw, g_bh;
static struct { int shave_mode, reg_mode; } g_cfg;
typedef struct { struct { long long tv_sec; } st_mtim; long long st_size; } Ps4Stat;
static int ps4_stat(const char *p, Ps4Stat *st) { (void)p; memset(st, 0, sizeof(*st)); return -1; }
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
static long sceKernelWrite(int fd, const void *b, size_t n) { memcpy(fs[fd - 3].text, b, n); fs[fd - 3].text[n] = 0; return (long)n; }
static int sceKernelClose(int fd) { (void)fd; return 0; }
static int sceKernelFsync(int fd) { (void)fd; return 0; }
static int sceKernelUnlink(const char *p) { F *f = find(p); if (f) f->on = 0; return 0; }
static int sceKernelRename(const char *a, const char *b) { sceKernelUnlink(b); F *f = find(a); if (!f) return -1; snprintf(f->name, sizeof(f->name), "%s", b); return 0; }
/* the DirectMemory: one free block at the top */
#define POOL 0x15f200000ull
static size_t dm_free_b; static char page[64]; static int asked10, asked8;
static size_t sceKernelGetDirectMemorySize(void) { return (size_t)POOL; }
static int sceKernelAllocateDirectMemory(long s, long e, size_t n, size_t al, int ty, long *ph)
{
    (void)al; (void)ty; (void)s;
    if (n == PRE_FLOOR_PRO) asked10++; if (n == 0x800000u) asked8++;
    if (n > dm_free_b) return (int)0x80020023;
    dm_free_b -= n; *ph = (e & ~0x1FFFFFL) - (long)n; return 0;
}
static int sceKernelMapDirectMemory(void **a, size_t n, int pr, int fl, long ph, size_t al) { (void)n; (void)pr; (void)fl; (void)ph; (void)al; *a = page; return 0; }
static int sceKernelReleaseDirectMemory(long p, size_t n) { (void)p; dm_free_b += n; return 0; }
static size_t dm_avail(size_t al) { (void)al; return dm_free_b; }
static size_t scan_margin(void) { return 0x400000u; }
static size_t neo_tiled_scan_bytes(void) { return 0x900000u; }
static void own_alloc_inc(void) {} static void own_alloc_dec(void) {}
static int cusa10249_audio_fix(void) { return fixed8; } static int is_cusa06782(void) { return 0; }
static void ef_start(void) {}
static void shrink_early_mem_to_ex(size_t keep, int tight) { (void)tight; if (g_pre_mem && g_pre_size > keep) { dm_free_b += g_pre_size - keep; g_pre_mem_phys += (long)(g_pre_size - keep); g_pre_size = keep; } }
#define memset(p, c, n) memset_(p, c, n)
static void *memset_(void *p, int c, size_t n) { return (n >= 0x800000u) ? p : (memset)(p, c, n); }   /* the reserve is a page here */
@BODY@
static void rm_blame(void) {}
#define CHECK(c, ...) do { if (!(c)) { bad++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf(" (reserve 0x%zx, floor 0x%zx)\n", g_pre_size, g_pre_floor); } } while (0)
static uint64_t now;
static void plugin_load_part(int late_alloc)
{
    const int m = 8, lean_early = 0, stream_3buf_early = 0;
@LATE@
@RESERVE@
    cr_boot();
@BEHIND@
}
/* one start. canvas: it began as a canvas try and went to classic for its size. leaves: what the game leaves of the pool. 1 = it has its picture at frame 120 */
static int start(int canvas, uint32_t w, uint32_t h, size_t one, size_t pool)
{
    memset(&g_cr, 0, sizeof(g_cr)); g_pre_floor = 0x800000u; g_pr_short = g_cr_may = g_cr_over = g_cv_res_memo = g_cr_trying = g_rm_blamed = 0; g_flips = 0; g_pre_mem = 0; g_pre_size = 0;
    asked10 = asked8 = 0; dm_free_b = pool; g_bw = g_bh = 0; g_t_is_neo = g_is_neo > 0;
    cr_last_start(); g_cr_may = 1; g_cr_pro = g_is_neo > 0; g_canvas_mode = canvas;
    plugin_load_part(canvas || g_cfg.shave_mode == 2 || (g_cfg.shave_mode == 1 && g_cfg.reg_mode == 2));
    /* the game: late_alloc's claim (claim_late_pre_mem_8mb), then all the rest of the pool */
    g_bw = w; g_bh = h; g_canvas_mode = 0;
    if (!g_pre_mem && g_cfg.shave_mode == 2 && !reserve8_no_use((size_t)POOL)) { g_pre_mem = page; g_pre_size = g_pre_floor; }
    dm_free_b = 0x1f0000u; g_flips = 120;
    /* frame 120: safe_try_activate */
    int ran = g_pre_mem && g_pre_size >= one;
    if (!ran && mid1080_in_reserve(one)) ran = 1;
    if (!ran) {
        if (g_pre_mem && g_t_is_neo) { if (g_pre_size < PRE_FLOOR_PRO) g_pr_short = 1; g_pre_mem = 0; }
        pr_on_refuse(one <= PRE_FLOOR_PRO || mid1080_fit(g_bw, g_bh));
    }
    for (int i = 0; i < 100; i++) { now += 1000000; g_flips += 60; cr_io(now); }
    return ran;
}
static void clean(void) { memset(fs, 0, sizeof(fs)); g_is_neo = 1; fixed8 = 1; g_rm_trying = g_ua_trying = 0; g_cfg.shave_mode = g_cfg.reg_mode = 0; }
#define BIG 0x15f000000ull
int main(int argc, char **argv)
{
    (void)argv; say = argc > 1;
    /* CUSA10249 in the testers' logs: 2560x1440 (0xf00000) and 1920x1080 tiled (0x900000), a reserve of 8 MB from the start */
    clean(); CHECK(!start(0, 2560, 1440, 0xF00000u, BIG) && asked8 && !asked10 && cr_read(), "1440p: 8 MB, refused, learned");
    CHECK(start(0, 2560, 1440, 0xF00000u, BIG) && asked10 && g_pre_size == 0xA00000u && !cr_lost_read(), "1440p: the second start has its picture"); CHECK(start(0, 2560, 1440, 0xF00000u, BIG) && g_cr.ok, "and the third");
    clean(); CHECK(!start(0, 1920, 1080, 0x900000u, BIG), "1080p"); CHECK(start(0, 1920, 1080, 0x900000u, BIG) && g_pre_size == 0xA00000u, "1080p: the second start");
    /* no room for 10 MB: the 8 MB as before, and the lesson is given up after it */
    clean(); start(0, 2560, 1440, 0xF00000u, BIG); CHECK(!start(0, 2560, 1440, 0xF00000u, 0x900000u) && asked10 && asked8 && cr_lost_read(), "9 MB free: 8 MB"); CHECK(!start(0, 2560, 1440, 0xF00000u, BIG) && !asked10, "not again");
    /* a render size is on trial: this start does without, with 8 MB as ever, and the next one has the 10 */
    clean(); start(0, 2560, 1440, 0xF00000u, BIG); g_rm_trying = 1; CHECK(!start(0, 2560, 1440, 0xF00000u, BIG) && g_pre_floor == 0x800000u && g_cr.open == 0 && cr_read(), "it waits"); g_rm_trying = 0;
    clean(); start(0, 2560, 1440, 0xF00000u, BIG); g_rm_trying = 1; memset(&g_cr, 0, sizeof(g_cr)); g_pre_mem = 0; g_pre_size = 0; g_pre_floor = 0x800000u; g_cv_res_memo = 0; dm_free_b = BIG; g_cr_pro = 1; g_canvas_mode = 0; plugin_load_part(0);
    CHECK(g_pre_mem && g_pre_size == 0x800000u && dm_free_b == BIG - 0x800000u, "and gives the 2 MB back before the game starts"); g_rm_trying = 0;
    /* a title that takes 32 MB first: nothing changes for it */
    clean(); fixed8 = 0; start(0, 2560, 1440, 0xF00000u, BIG); CHECK(!asked10 && !asked8, "32 MB first");
    /* no reserve at all: shave_mode 2 above 1080p (CUSA13323 at 2880x1620), a canvas try that went to classic (CUSA17416 at 4K) */
    clean(); fixed8 = 0; g_cfg.shave_mode = g_cfg.reg_mode = 2; CHECK(!start(0, 2880, 1620, 0x1380000u, BIG) && cr_read(), "none held: learned"); CHECK(start(0, 2880, 1620, 0x1380000u, BIG) && g_pre_size == 0xA00000u, "none held: the second start");
    clean(); fixed8 = 0; CHECK(!start(1, 3840, 2160, 0x2000000u, BIG) && cr_read(), "a canvas try: learned"); start(0, 3840, 2160, 0x2000000u, BIG); CHECK(g_pre_floor == 0xA00000u, "a canvas try: the second start");
    clean(); g_cfg.shave_mode = 1; g_cfg.reg_mode = 2; start(0, 2560, 1440, 0xF00000u, BIG); CHECK(!cr_read(), "shave_mode 1: the next start would hold none either");
    /* a base PS4 */
    clean(); g_is_neo = 0; start(0, 1920, 1080, 0x900000u, BIG); CHECK(!asked10 && !cr_read(), "base"); start(1, 1920, 1080, 0x900000u, BIG); CHECK(!cr_read() && !g_pr_short, "base, canvas"); start(0, 1920, 1080, 0x900000u, BIG); CHECK(!asked10, "base again");
    printf("%d failures\n", bad);
    return bad != 0;
}
"""


def run(name: str, body: str, late: str, reserve: str, behind: str) -> tuple[int, str]:
    OUT.mkdir(parents=True, exist_ok=True)
    c, bc = OUT / f"{name}.c", OUT / f"{name}.bc"
    c.write_text(C.replace("@BODY@", body).replace("@LATE@", late).replace("@RESERVE@", reserve).replace("@BEHIND@", behind), encoding="utf-8", newline="\n")
    r = subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-w", "-emit-llvm", "-c", str(c), "-o", str(bc)], capture_output=True, text=True, timeout=60)
    if r.returncode:
        return 2, r.stderr[:2000]
    try:
        r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return 3, "no end within 60 s"
    return r.returncode, r.stdout + r.stderr[-400:]


def main() -> int:
    core = CR.replace("    static uint64_t next, t0;\n    static uint32_t last;\n", "    static uint64_t next, t0;\n    static uint32_t last;\n    if (g_flips <= 180u) { next = 0; t0 = 0; last = 0; }   // a new process\n")
    assert core != CR
    body = (fn(MAIN, "static int flag_fd_text(") + fn(BUSY, "static inline int mark_holds(") + fn(MAIN, "static long long beta_crash_sig(") + core
            + fn(HOOKS, "static int reserve8_no_use(") + fn(MAIN, "static int mid1080_fit(") + re.search(r"static uint32_t mid1080_pitch\([^\n]*\n", MAIN)[0]
            + fn(MAIN, "static size_t mid1080_stride(") + fn(MAIN, "static size_t mid1080_in_reserve("))
    rc, out = run("t", body, LATE, RESERVE, BEHIND)
    print(out)
    fail = rc != 0
    if not fail:
        for name, part, a, b in (("asks", "body", "&& !g_canvas_mode && cr_read(); }", "&& 0; }"), ("size", "reserve", "pro10 && ti == 2 ? PRE_FLOOR_PRO : try_sz[ti]", "try_sz[ti]"),
                                 ("back", "reserve", "{ pro10 = 0; ti--; }", "{ }"), ("turn", "behind", BEHIND, ""), ("none", "late", "g_pr_short = 1;", ";"), ("shave1", "late", "g_cfg.shave_mode != 1 && ", ""),
                                 ("neo", "late", "g_is_neo > 0 && ", "")):
            p = {"body": body, "late": LATE, "reserve": RESERVE, "behind": BEHIND}
            assert p[part].count(a) == 1, name
            p[part] = p[part].replace(a, b)
            rc, out = run("m_" + name, **p)
            if rc != 1:
                print(f"FAIL: the copy without \"{name}\" gives {rc}\n{out[-400:]}")
                fail = True
    for ok, what in ((LOAD.index("            g_cr_pro = !ss_passive && g_is_neo > 0;\n") < LOAD.index("int start_ti = ") < LOAD.index("    cr_boot(); "), "the file is read when it is known that the start is not passive"),
                     (LOAD.index("    cr_last_start(); ") < LOAD.index("int start_ti = "), "and after the last start was judged"),
                     ("shrink_early_mem_to(0x800000u);\n            sr = HOOK_CONTINUE(" in HOOKS, "the sound of CUSA10249 before the 2 MB more")):
        if not ok:
            print("FAIL: wiring:", what)
            fail = True
    print("test_pro_fixed_reserve:", "FAIL" if fail else "OK")
    return int(bool(fail))


if __name__ == "__main__":
    sys.exit(main())
