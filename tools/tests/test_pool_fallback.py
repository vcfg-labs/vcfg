#!/usr/bin/env python3
"""pool_fallback (/data/bb_probe/pool_fallback): the canvas asks every memory source before it refuses a start.

Real functions, host stubs around them: the netpool service of netpool.h on the fake world of test_netpool.py; from main.c
np_auto_arm, np_auto_defer_go, np_auto_step2_defer, mem_pool_step2, np_loader_gone, canvas_np_choose with its helpers and the
classic_memo_* functions; mp_place of sysflex.h; gbm_memo_retry of busy_memo.h.
  A  the service: a creator that was not sent ends it at once with the flag, after 6 s without it; np_lost() / np_rearm().
  B  the frame-120 decision on the 28 LOWMEM refusals of the beta20 / 21 packs (free memory as logged): before / after.
  C  the memo: pool=0 is retried once when sysflex.ok says PASS, every way out of that start is safe.
  D  flag off: the same decisions, the same memo line as before.
  E  memo_retry: classic for N starts after GPU BUSY (4) / LOWMEM (8), then one start tries again; the pause doubles to 64.
"""
from __future__ import annotations
import json
import pathlib
import re
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_netpool as NPT  # noqa: E402

ROOT = HERE.parents[1]
SRC = ROOT / "classic" / "source"


def text(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8").replace("\r\n", "\n")


MAIN_C, NP_H, SF_H, BM_H = text("main.c"), text("netpool.h"), text("sysflex.h"), text("busy_memo.h")


def between_marks():   # busy_memo.h mark_holds is above (the whole file is included or cut below), the file read is netpool.h's
    return NP_H[NP_H.index("static int mark_on_disk("):NP_H.index("static void np_strike_path(")]


def fn(src: str, name: str) -> str:
    m = re.search(r"^static [^\n;]*\b" + re.escape(name) + r"\([^;{]*\)\s*\{", src, re.M)
    assert m, f"no function {name}"
    if "\n" not in src[m.start():src.index("}", m.start())]:
        return src[m.start():src.index("\n", m.start()) + 1]
    return src[m.start():src.index("\n}\n", m.start()) + 3]


# the refused starts of S/lowmem_cases.py: pool (0 not armed, 1 armed without a creator, 2 ready), free DirectMemory on the
# 2 MB and the 64 KB grid, free FlexibleMemory
CASES = r"""
    { 0, 0x0, 0x0, 0x3f00000 }, { 0, 0x0, 0x0, 0x9200000 }, { 1, 0x0, 0xd0000, 0x400000 }, { 1, 0x0, 0x0, 0xf600000 },
    { 1, 0x0, 0x1e0000, 0x6c00000 }, { 1, 0x0, 0x0, 0xeb00000 }, { 1, 0x400000, 0x500000, 0xeb00000 },
    { 1, 0x400000, 0x500000, 0xeb00000 }, { 1, 0x600000, 0x7e0000, 0x7a00000 }, { 1, 0x600000, 0x700000, 0x500000 },
    { 1, 0x800000, 0x800000, 0x7100000 }, { 1, 0x800000, 0x800000, 0x500000 }, { 1, 0x800000, 0x800000, 0x8200000 },
    { 1, 0x800000, 0x800000, 0x8100000 }, { 1, 0x900000, 0x9b0000, 0xd00000 }, { 1, 0x900000, 0x9b0000, 0xd00000 },
    { 1, 0x1a00000, 0x1a70000, 0x100000 }, { 2, 0x0, 0x0, 0xde00000 }, { 2, 0x0, 0x0, 0xc900000 },
    { 2, 0x0, 0xf0000, 0x10800000 }, { 2, 0x0, 0xf0000, 0x11d00000 }, { 2, 0x0, 0x0, 0x11800000 },
    { 2, 0x0, 0x0, 0x9200000 }, { 2, 0x0, 0x1a0000, 0xf300000 }, { 2, 0x600000, 0x600000, 0x1200000 },
    { 2, 0x600000, 0x600000, 0x3a00000 }, { 2, 0x7e0000, 0x800000, 0xd00000 }, { 2, 0x800000, 0x800000, 0x7400000 },
"""

STUBS = r"""
#define LOG_DIR "/data/bb_probe"
#define VCFG_NETPOOL 1
#define VCFG_TRACE_VERSION "2.37"
static int mark_holds(const char *content, const char *ver);   /* busy_memo.h, below */
#define CV_C236 1
#define CV_CTL_BYTES 0x20000u
#define GPU_SZ_BASE 0x20000u
#define CV_LITE_FLEX_MARGIN 0x400000u
#define CV_720_SURFACE ((1280u * 720u * 4u + 0x7FFFu) & ~0x7FFFu)
extern unsigned long long strlen(const char *);
extern int strncmp(const char *, const char *, size_t);
#ifdef _WIN32
extern int _snprintf(char *, size_t, const char *, ...);
#define snprintf _snprintf
#else
extern int snprintf(char *, size_t, const char *, ...);  // glibc has no _snprintf; the host shim retargets off _WIN32
#endif
typedef int OrbisPthread;
static char g_title_id[16] = "CUSA00001", g_cv_fail_tag[64], g_mem_plan_str[24];
static size_t g_cv_fail_need, g_cv_fail_free, g_cv_fail_short;
static uint32_t g_cv_short_10th_mb, g_flips = 120, g_bw = 1920, g_bh = 1080;
static volatile int g_is_neo;
static int g_auto_canvas = 1, g_canvas_mode = 1, g_safe_done, g_auto_np_tried, g_auto_np_waiting, g_np_slim = 1, g_np_slim_own_flex, g_scan_exact = 0 /* its own suite: test_scan_exact */, g_scan_ex,
           g_ss_scan_short, g_cv_720, g_safe_active, planner = 1, sysflex_on = 1, res_plan_on = 1, sf_pass_v = 1, scan_refused_v, stages;
static void *g_pre_mem; static size_t g_pre_size;
static void *np_slim_ctl_flex(size_t a, size_t b) { (void)a; (void)b; return 0; } static void *(*cv_ctl_flex_fn)(size_t, size_t);
static uint64_t g_cv_np_scan;
static int g_ups_pool_want; static uint64_t g_ups_pool_va;   // UPSCALE front, SHARED: test_upscale_stage.py part G
static uint64_t np_ups_place(const NpPlan *pl, uint64_t va, uint64_t size, uint64_t bytes) { (void)pl; (void)va; (void)size; (void)bytes; return 0; }
static size_t dm2m, dm64, flexav;
static size_t dm_avail(size_t al) { return al == 0x200000u ? dm2m : dm64; }
static size_t np_flex_avail(void) { return flexav; }
static void STAGE(const char *f, ...) { (void)f; stages++; }
static void lg(const char *f, ...) { (void)f; }
static int tail_on(void) { return 0; } static uint64_t tail_find(size_t one) { (void)one; return 0; } static void tail_lost(const char *why) { (void)why; } static int g_tail_scan; __attribute__((unused)) static int g_mem_tight;   /* tail_scan.h, its own test */
static void np_logf(const char *f, ...) { (void)f; }
static int vcfg_in_family(const char *a, const char *b) { (void)a; (void)b; return 0; }
static int np_720_flag(void) { return 1; }                 /* np720 is a beta default */
static int cv_720_can(void) { return 1; }
static int np_scan_refused(void) { return scan_refused_v; }
static int np_scan_claim(uint64_t end) { (void)end; return 1; }
static void canvas_np_c236(const NpPlan *pl, uint64_t va, uint64_t size) { (void)pl; (void)va; (void)size; }
enum { MEM_SYSFLEX, MEM_RES_PLAN };
static int mem_on(int i) { return i == MEM_SYSFLEX ? sysflex_on : res_plan_on; }
static void mem_arm(int i) { (void)i; }
static int mem_planner_on(void) { return planner; }
static void mem_plan_note(const char *w, const char *y, size_t n) { (void)w; (void)y; (void)n; }
static struct { int src, own, physhm_after, tried; } g_sfp;
static int slow_v; static uint32_t g_mem_struck;
static int sfp_slow_asked(void) { return slow_v; }
static int low_v; static int own_marked(void) { return low_v; }
static uint64_t xl_pool_spare(size_t flex) { (void)flex; return 0; }   /* x3_least.h, off: test_x3_least.py */
#define xl_pool_taken(in) ((void)(in), 1)
static int sfp_ok_read(void) { return sf_pass_v; }
static size_t sfp_avail(void) { return (size_t)96 << 20; }
/* one-directory file system: the memo, the strike and "the creator is installed" */
static char fs_memo[256]; static int fs_memo_on, fs_nopool, fs_creator = 1, fs_ro, fs_which;
static int sceKernelOpen(const char *p, int fl, int mode)
{
    (void)mode;
    int w = strstr(p, "/classic-") ? 1 : strstr(p, ".nopool") ? 2 : strstr(p, "physhm_creator.bin") ? 3 : 0;
    if (!w) return -1;
    if (fl && fs_ro) return -1;
    if (!fl && !(w == 1 ? fs_memo_on : w == 2 ? fs_nopool : fs_creator)) return -1;
    if (fl && w == 1) { fs_memo_on = 1; fs_memo[0] = 0; }
    fs_which = w;
    return w;
}
static long sceKernelRead(int fd, void *b, size_t n)
{
    if (fd == 2) { ASSERT(n > 16); memcpy(b, "CANVAS LOWMEM v=" VCFG_TRACE_VERSION, sizeof("CANVAS LOWMEM v=" VCFG_TRACE_VERSION)); return (long)sizeof("CANVAS LOWMEM v=" VCFG_TRACE_VERSION) - 1; }
    size_t k = strlen(fs_memo); ASSERT(fd == 1); if (k > n) k = n; memcpy(b, fs_memo, k); return (long)k; }
static long sceKernelWrite(int fd, const void *b, size_t n) { ASSERT(fd == 1); memcpy(fs_memo, b, n); fs_memo[n] = 0; return (long)n; }
static int sceKernelClose(int fd) { (void)fd; return 0; }
static int sceKernelUnlink(const char *p) { if (strstr(p, "/classic-")) fs_memo_on = 0; else if (strstr(p, ".nopool")) fs_nopool = 0; return 0; }
static uint64_t sceKernelGetProcessTime(void) { return T; }
/* threads: the service runs in the test's own loop; the in-process pool (sfp_open has its own test) opens or refuses */
static void *np_thread(void *a) { (void)a; return 0; }
static int sfp_works = 1, sfp_ran;
static void *sfp_thread(void *a)
{
    (void)a; sfp_ran++;
    ASSERT(st() == NP_PENDING && g_np.phase != NP_P_HOLD);
    if (!sfp_works) { g_sfp.src = 0; g_np.phase = NP_P_END; __atomic_store_n(&g_np.st, NP_FAILED, __ATOMIC_RELEASE); return 0; }
    g_np.vg = (void *)0x880000000ull; g_np.size = 32 * MB;
    np_plan_at(&g_np.plan, 0x880000000ull, 32 * MB, g_np.grp);
    __atomic_store_n(&g_np.st, NP_READY, __ATOMIC_RELEASE);
    return 0;
}
static void *(*g_np_thread_fn)(void *) = np_thread;
static uint64_t g_np_hold_t0; static int g_np_hold_over, g_np_deferred;
static void np_launch(void)   /* np_start's last lines */
{
    __atomic_store_n(&g_np.st, NP_PENDING, __ATOMIC_RELEASE);
    g_np_thread_fn(0);
}
"""

MAIN = r"""
typedef struct { int pool; size_t d2, d64, flex; } Case;
static const Case k_case[] = { CASES_HERE };
enum { R_REFUSED, R_1080, R_720, R_RESERVE };
static void start_state(int fb, int pool)
{
    static const World z = { 0 };
    World w = z; w.pool = 32 * MB; w.va_low = 0x8000; w.ready_delay = 300000; w.send_fail = pool == 1;
    reset(w);
    g_np_fb = fb; g_np_retry = 0; g_memo_retry = 0; g_sfp.src = g_sfp.own = g_sfp.tried = 0; g_np_thread_fn = np_thread; g_np_started = 1;
    g_auto_np_tried = g_auto_np_waiting = 0; g_cv_720 = 0; g_cv_np = 0; g_ss_scan_short = 0; g_np_deferred = 0; sfp_ran = 0;
    __atomic_store_n(&g_ph_d_noconn, 0, __ATOMIC_RELEASE);
    if (!pool) { np_reset_state(); g_np_started = 0; for (int g = 0; g < NP_NG; g++) g_np.grp[g] = GRP[g]; }
}
/* the memory part of safe_try_activate for a start whose own DirectMemory holds no canvas layout (that is what the log
   lines say): the pool first, then step 2, which sends the set-up round once more when the new pool is there */
static int decide(const Case *c, int fb, int *poolbig)
{
    start_state(fb, c->pool);
    dm2m = c->d2; dm64 = c->d64; flexav = c->flex;
    run_until(T + 2000000);   /* 2 s from the first flip to frame 120 */
    for (int pass = 0; pass < 2; pass++) {
        int f = g_np.on ? canvas_np_choose(0x800000u) : 0;
        if (f) {
            *poolbig = g_cv_np_scan != 0;
            if (*poolbig) return g_ss_scan_short ? R_RESERVE : R_REFUSED;   /* VideoOut refuses it (0x80290013), always */
            return g_cv_720 ? R_720 : R_1080;
        }
        if (!mem_pool_step2()) break;
        ASSERT(pass == 0 && g_np_deferred && np_loader_gone() == !sfp_works);   /* the wait for the new pool is not skipped */
    }
    return g_ss_scan_short ? R_RESERVE : R_REFUSED;
}
int main(void)
{
    { /* the creator .bin and .sig of the fake world */
        static const char tag[] = "....physhm-d.go....";
        for (int i = 0; i < 2048; i++) bin[i] = (uint8_t)(i * 7);
        memcpy(bin + 100, tag, sizeof(tag)); bin_n = 2048;
        uint8_t dg[32]; ph_sha256(bin, (uint32_t)bin_n, dg);
        char hex[65]; for (int i = 0; i < 32; i++) { hex[2 * i] = "0123456789abcdef"[dg[i] >> 4]; hex[2 * i + 1] = "0123456789abcdef"[dg[i] & 15]; }
        hex[64] = 0;
        ph_fmt(sig_text, sizeof(sig_text), "size %d\nsha256 %s\n", bin_n, hex);
    }
    /* A: the service */
    for (int fb = 0; fb < 2; fb++) {
        start_state(fb, 1);
        np_tick(&OPS, &XO, T);
        ASSERT(n_send == 1 && st() == (fb ? NP_FAILED : NP_PENDING) && np_lost() == fb);
        run_until(T + 7000000);
        ASSERT(st() == NP_FAILED && np_lost() && n_send == 1);
        start_state(fb, 1); W.no_bin = 1; W.send_fail = 0;
        np_tick(&OPS, &XO, T);
        ASSERT(n_send == 0 && st() == (fb ? NP_FAILED : NP_PENDING));
        start_state(fb, 2);
        run_until(T + 2000000);
        ASSERT(st() == NP_READY && !np_lost());
    }
    start_state(1, 1); np_tick(&OPS, &XO, T); g_np.decided = 1; np_rearm();
    ASSERT(g_np.phase == NP_P_END && !g_np.decided && !g_np_started);   /* the old thread can only leave its loop */
    int calls = n_calls; run_until(T + 1000000); ASSERT(n_calls == calls);
    printf("A service: OK\n");

    /* B: the refused starts of the packs */
    slow_v = 1;   /* the slow pool may carry the net ("slow" in LOG_DIR/sysflex): what the flag did until 2026-12-24 */
    int n[2][4] = { { 0 } }, big[2] = { 0, 0 };
    const int N = (int)(sizeof(k_case) / sizeof(k_case[0]));
    for (int fb = 0; fb < 2; fb++)
        for (int i = 0; i < N; i++) { int pb = 0, r = decide(&k_case[i], fb, &pb); n[fb][r]++; big[fb] += pb; }
    for (int fb = 0; fb < 2; fb++)
        printf("B pool_fallback %d: %d refused starts -> 1080p %d, 720p frame %d, refused (reserve at the next start) %d, refused %d; "
               "pool scanout tried %d\n", fb, N, n[fb][R_1080], n[fb][R_720], n[fb][R_RESERVE], n[fb][R_REFUSED], big[fb]);
    ASSERT(n[0][R_1080] == 0 && n[0][R_720] == 0);   /* that is what the logs say */
    ASSERT(n[1][R_1080] == 3 && n[1][R_720] == 12 && big[1] == 0);
    /* sysflex.ok not PASS, the item off, a strike on the disk, the map refused: as before the flag */
    for (int k = 0; k < 4; k++) {
        int pb = 0; Case c = k_case[6]; c.flex = 20 * MB;   /* no room for an own pool: the slow one is asked for */
        sf_pass_v = k != 0; sysflex_on = k != 1; fs_nopool = k == 2; sfp_works = k != 3;
        ASSERT(decide(&c, 1, &pb) == R_REFUSED && !sfp_ran == (k != 3));
        if (k == 3) ASSERT(np_loader_gone());   /* the player is told about BinLoader after all */
    }
    sf_pass_v = sysflex_on = sfp_works = 1; fs_nopool = 0;
    printf("B refusals of the in-process pool: OK\n");
    /* the rule since then: without the word only a fast pool. The creator's, or one the title's FlexibleMemory has 32 + 48 MB for */
    slow_v = 0;
    int o[4] = { 0 }, own = 0, room = 0;
    for (int i = 0; i < N; i++) {
        int pb = 0, r = decide(&k_case[i], 1, &pb); o[r]++;
        int fits = k_case[i].pool == 1 && k_case[i].flex >= 80 * MB; room += fits;   /* 0 not armed: the creator is sent now; 2 it is there */
        ASSERT(!pb && sfp_ran == fits && (!sfp_ran || g_sfp.own)); own += sfp_ran;
    }
    printf("B own pool: %d refused starts -> 1080p %d, 720p frame %d, reserve %d, refused %d; an own pool taken %d times (room %d)\n", N, o[R_1080], o[R_720],
           o[R_RESERVE], o[R_REFUSED], own, room);
    ASSERT(own == room);
    {   /* no creator, 8.25 MB of its own DirectMemory: the room decides, to the byte; a strike, a mark and a refused map end it */
        Case c = { 1, 0x840000, 0x840000, 80 * MB }; int pb = 0;
        ASSERT(decide(&c, 1, &pb) == R_1080 && g_sfp.own && sfp_ran == 1);
        c.flex--; ASSERT(decide(&c, 1, &pb) != R_1080 && !sfp_ran); c.flex++;
        g_mem_struck = 1u << MEM_SYSFLEX; ASSERT(decide(&c, 1, &pb) != R_1080 && !sfp_ran); g_mem_struck = 0;
        low_v = 1; ASSERT(decide(&c, 1, &pb) != R_1080 && !sfp_ran); low_v = 0;                /* an earlier start ran low with it */
        fs_nopool = 1; ASSERT(decide(&c, 1, &pb) != R_1080 && !sfp_ran); fs_nopool = 0;
        sfp_works = 0; ASSERT(decide(&c, 1, &pb) != R_1080 && sfp_ran == 1); sfp_works = 1;
        planner = 0; ASSERT(decide(&c, 1, &pb) == R_1080 && g_sfp.own); planner = 1;   /* a release build */
        ASSERT(decide(&c, 0, &pb) != R_1080 && !sfp_ran);                              /* switched off */
        c.pool = 2; ASSERT(decide(&c, 1, &pb) == R_1080 && !sfp_ran && !g_sfp.src);    /* the creator is there */
    }
    for (int k = 0; k < 4; k++) {   /* review 14, 3: not armed (no list), the creator's .bin on the disk, BinLoader off. 1 no room, 2 the map refused, 3 the flag off */
        start_state(k != 3, 0); W.send_fail = 1; sfp_works = k != 2;
        dm2m = dm64 = 0x840000; flexav = k == 1 ? 20 * MB : 200 * MB;
        ASSERT(!g_np.on && mem_pool_step2() && g_np.on && !g_sfp.src && !sfp_ran);   /* the creator is sent from here */
        run_until(T + 7000000);
        ASSERT(np_lost() && !canvas_np_choose(0x800000u));
        int again = mem_pool_step2();
        ASSERT(again == (k == 0 || k == 2) && sfp_ran == again);
        if (!k) ASSERT(g_sfp.own && st() == NP_READY && canvas_np_choose(0x800000u) && !g_cv_720);
        ASSERT(!mem_pool_step2() && sfp_ran == again);   /* once */
        sfp_works = 1;
    }
    printf("B own pool, the rule: OK\n");
    slow_v = 1;

    /* C: the memo */
    snprintf(g_cv_fail_tag, sizeof(g_cv_fail_tag), "CANVAS LOWMEM");
    char line[192], first[192];
    start_state(1, 1); run_until(T + 100000);
    classic_memo_write(g_cv_fail_tag, 0x80000000u);
    ASSERT(strstr(fs_memo, " pool=0 fmt=0x80000000 1920x1080 neo=0\n"));
    memcpy(first, fs_memo, sizeof(first));
    sf_pass_v = 0; classic_memo_retry_check(); ASSERT(!g_memo_retry && classic_memo_read(line, sizeof(line)));   /* no PASS: classic */
    sf_pass_v = 1; fs_ro = 1; classic_memo_retry_check(); ASSERT(!g_memo_retry); fs_ro = 0;   /* cannot be marked: classic */
    fs_nopool = 1;
    classic_memo_retry_check();
    ASSERT(g_memo_retry && !classic_memo_read(line, sizeof(line)) && !np_strike_read());   /* this start: the canvas */
    ASSERT(fs_memo_on && strstr(fs_memo, " pool=1 ") && fs_nopool);                        /* a crash now: classic next */
    g_memo_retry = g_np_retry = 0; classic_memo_retry_check(); ASSERT(!g_memo_retry && classic_memo_read(line, sizeof(line)));
    /* native 60 at frame 120: nothing was learned, the next start may retry */
    memcpy(fs_memo, first, sizeof(first)); classic_memo_retry_check(); ASSERT(g_memo_retry);
    ASSERT(classic_memo_mark('0') && !strncmp(fs_memo, first, strlen(fs_memo)) && strstr(fs_memo, " pool=0 "));
    /* refused again (late60): pool=1 although no pool came; the next start is classic */
    classic_memo_write(g_cv_fail_tag, 0x80000000u); ASSERT(strstr(fs_memo, " pool=1 "));
    /* the canvas runs: both files go */
    g_memo_retry = g_np_retry = 0; memcpy(fs_memo, first, sizeof(first)); classic_memo_retry_check(); ASSERT(g_memo_retry);
    classic_memo_retry_done(); ASSERT(!fs_memo_on && !fs_nopool && !g_memo_retry);
    classic_memo_retry_done();   /* nothing left to do */
    /* refused with the pool there: no retry. Other reasons and lines without the field: never */
    start_state(1, 2); run_until(T + 2000000); classic_memo_write(g_cv_fail_tag, 0x80000000u); ASSERT(strstr(fs_memo, " pool=1 "));
    ASSERT(!gbm_memo_retry("CANVAS GPU BUSY need=0x0 (0.0MB) pool=0 fmt=0x0 1920x1080 neo=0", 1));
    ASSERT(!gbm_memo_retry("CANVAS LOWMEM need=0x0 (0.0MB) fmt=0x0 1920x1080 neo=0", 1) && !gbm_memo_retry(0, 1));
    printf("C memo: OK\n");

    /* D: flag off */
    start_state(0, 1); run_until(T + 100000);
    g_cv_fail_need = 0x1310000; g_cv_fail_free = 0x800000; g_cv_fail_short = 0xb10000; g_cv_short_10th_mb = 111;
    classic_memo_write(g_cv_fail_tag, 0x88000000u);
    ASSERT(!strcmp(fs_memo, "CANVAS LOWMEM need=0x1310000 free=0x800000 short=0xb10000 (11.1MB) fmt=0x88000000 1920x1080 neo=0\n"));
    classic_memo_retry_check(); ASSERT(!g_memo_retry && fs_memo_on);
    ASSERT(!mem_pool_step2());   /* an armed pool: no step 2, as before */
    printf("D flag off: OK\n");

    /* D2: BinLoader off: the player is told to turn it on and restart, so the very next start tries the canvas; a second
       refusal keeps the doubled pause; other reasons and a reachable loader wait as before */
    for (int k = 0; k < 3; k++) {   /* 0: LOWMEM, no loader; 1: GPU BUSY, no loader; 2: LOWMEM, loader there */
        g_memo_wait = 1; g_memo_retry = g_np_retry = g_memo_busy_try = 0; g_ph_d_noconn = k != 2; g_sfp.src = 0;
        classic_memo_write(k == 1 ? "CANVAS GPU BUSY" : "CANVAS LOWMEM", 0x80000000u);
        ASSERT(strstr(fs_memo, k == 0 ? " left=0 next=8 " : k == 1 ? " left=4 next=4 " : " left=8 next=8 "));
        ASSERT(g_memo_canvas_next == (k == 0 ? 1 : -1));
        classic_memo_wait_check(); ASSERT(g_memo_retry == (k == 0 ? 2 : 0));
        if (k) continue;
        classic_memo_write("CANVAS LOWMEM", 0x80000000u); ASSERT(strstr(fs_memo, " left=16 next=16 ") && g_memo_canvas_next < 0);
        g_memo_retry = 0; classic_memo_wait_check(); ASSERT(!g_memo_retry);
    }
    /* the own-pool retry of such a memo puts the pause back before the start: a crash in it is not followed by another try */
    snprintf(g_memo_line, sizeof(g_memo_line), "CANVAS LOWMEM need=0x1 pool=0 left=0 next=8 fmt=0x80000000\n");
    g_np_fb = sysflex_on = slow_v = sf_pass_v = 1; g_memo_retry = 0; ASSERT(classic_memo_put());
    classic_memo_retry_check();
    ASSERT(g_memo_retry == 1 && strstr(fs_memo, " pool=1 left=8 next=8 "));
    g_np_fb = sysflex_on = slow_v = sf_pass_v = 0;
    g_ph_d_noconn = 0; g_memo_wait = 0; g_memo_retry = 0;
    printf("D2 BinLoader off: OK\n");

    /* E: memo_retry (pool_fallback off) */
    static const char *const why[2] = { "CANVAS GPU BUSY", "CANVAS LOWMEM" };
    for (int k = 0; k < 2; k++) {
        unsigned pause = k ? 8u : 4u; char want[40];
        g_memo_wait = 1; g_memo_retry = g_np_retry = g_memo_busy_try = 0; g_safe_active = 0; fs_nopool = !k;
        classic_memo_write(why[k], 0x80000000u);
        for (int round = 0; round < 6; round++) {
            int starts = 0;
            snprintf(want, sizeof(want), " left=%u next=%u fmt=", pause, pause); ASSERT(strstr(fs_memo, want));
            for (;;) {   /* plugin_load of one start after another */
                g_memo_retry = g_np_retry = g_memo_busy_try = 0;
                classic_memo_retry_check(); classic_memo_wait_check();
                if (g_memo_retry) break;
                ASSERT(classic_memo_read(line, sizeof(line)) && !strncmp(line, why[k], strlen(why[k])) && ++starts < 100);
            }
            ASSERT((unsigned)starts == pause && g_memo_retry == 2 && !classic_memo_read(line, sizeof(line)) && !np_strike_read());
            pause = pause * 2u > 64u ? 64u : pause * 2u;
            snprintf(want, sizeof(want), " left=%u next=%u fmt=", pause, pause); ASSERT(strstr(fs_memo, want));   /* a crash now: classic */
            if (round == 1) {   /* native 60 at frame 120: the next start tries again */
                classic_memo_retry_open(); ASSERT(strstr(fs_memo, " left=0 next="));
                g_memo_retry = g_np_retry = g_memo_busy_try = 0; classic_memo_wait_check(); ASSERT(g_memo_retry == 2);
                pause = pause * 2u > 64u ? 64u : pause * 2u;
            }
            classic_memo_write(why[k], 0x80000000u);   /* refused / busy again */
        }
        ASSERT(pause == 64u);
        do { g_memo_retry = g_np_retry = 0; classic_memo_wait_check(); } while (!g_memo_retry);
        g_safe_active = 1; classic_memo_retry_done();   /* the canvas is set up */
        ASSERT(fs_memo_on == !k);
        if (!k) {
            uint64_t t = 1000000; int i;
            for (i = 0; i < 50; i++) { classic_memo_busy_poll(t, 0u, 1); t += 2000000; }
            for (i = 0; i < 500; i++) { classic_memo_busy_poll(t, 0u, 0); t += 2000000; }   /* no generation: not counted */
            ASSERT(fs_memo_on && fs_nopool);
            for (i = 0; i < 45; i++) { classic_memo_busy_poll(t, 0u, 1); t += 2000000; }
            ASSERT(!fs_memo_on && !fs_nopool && !g_memo_retry);
        }
    }
    /* a memo of an older build gets the counters; busy again: the memo stays; a read-only disk: classic; other reasons: never */
    fs_memo_on = 1; g_safe_active = 0; g_memo_retry = g_memo_busy_try = 0;
    snprintf(fs_memo, sizeof(fs_memo), "CANVAS GPU BUSY need=0x0 free=0x0 short=0x0 (0.0MB) fmt=0x80000000 1920x1080 neo=0\n");
    classic_memo_wait_check();
    ASSERT(!g_memo_retry && !strcmp(fs_memo, "CANVAS GPU BUSY need=0x0 free=0x0 short=0x0 (0.0MB) left=3 next=4 fmt=0x80000000 1920x1080 neo=0"));
    for (int i = 0; i < 4; i++) classic_memo_wait_check();
    ASSERT(g_memo_retry == 2 && g_memo_busy_try);
    g_safe_active = 1; classic_memo_busy_poll(1, 1u, 1); classic_memo_retry_done();
    ASSERT(fs_memo_on && g_memo_busy_try < 0 && strstr(fs_memo, " left=8 next=8 "));
    fs_memo_on = 1; g_safe_active = 0; g_memo_retry = 0; snprintf(fs_memo, sizeof(fs_memo), "CANVAS LOWMEM left=0 next=8 fmt=0x0 1x1 neo=0");
    fs_ro = 1; classic_memo_wait_check(); ASSERT(!g_memo_retry && classic_memo_read(line, sizeof(line))); fs_ro = 0;
    snprintf(fs_memo, sizeof(fs_memo), "CANVAS RES left=0 next=8 fmt=0x0 1x1 neo=0"); classic_memo_wait_check(); ASSERT(!g_memo_retry);
    ASSERT(!gbm_wait_first("CANVAS FORMAT") && !gbm_wait_first("LATE60 LOWMEM") && !gbm_wait_first(0));
    g_memo_wait = 0; snprintf(fs_memo, sizeof(fs_memo), "CANVAS LOWMEM left=0 next=8 fmt=0x0 1x1 neo=0"); classic_memo_wait_check(); ASSERT(!g_memo_retry);
    printf("E memo_retry: OK\n");
    if (g_fail) return 1;
    printf("test_pool_fallback: OK\n");
    return 0;
}
"""


def main() -> None:
    # order in plugin_load and at frame 120
    load = MAIN_C[MAIN_C.index("plugin_load(s32 argc"):]
    # on in every build since 2026-12-24 (the pool of the title's own process is as fast as the creator's); "0" = off
    assert "g_np_fb = beta_flag_eff(has ? t : NULL, 1, 1);" in load
    assert load.index('LOG_DIR "/pool_fallback", 0, 0') < load.index("classic_memo_retry_check();") < load.index("classic_memo_read(0, 0)"), \
        "the flag, then the retry decision, then every reader of the memo"
    act = MAIN_C[MAIN_C.index("static void safe_try_activate(uint32_t handle)\n{"):]
    assert act.index("g_safe_active = 1;\n    if (g_canvas_mode && g_ss_memo_boot)") < act.index("if (g_canvas_mode) classic_memo_retry_done();"), \
        "the memo goes only after a complete set-up"
    assert act.index("classic_memo_retry_open();") < act.index('safe_refuse("60FPS NATIVE");')
    assert load.index('LOG_DIR "/memo_retry"') < load.index("classic_memo_retry_check(); classic_memo_wait_check(); }") < load.index("classic_memo_read(0, 0)")
    io = MAIN_C[MAIN_C.index("static void *io_thread"):]
    assert io.index("classic_memo_busy_poll(") < io.index("gbm_decide(")
    world = NPT.TESTS[:NPT.TESTS.index("int main(void)\n{")]
    world = world.replace("CV_NP_STATE_HERE", NPT.CV_NP_STATE).replace("CV_ADDR_HERE", NPT.CV_ADDR)
    body = STUBS
    body += "static int g_np_started, g_np_retry;\n" + fn(NP_H, "np_rearm") + between_marks() + fn(NP_H, "np_strike_path") + fn(NP_H, "np_strike_read")
    body += "static void np_start(void) { if (!g_np.on || g_np_started) return; g_np_started = 1; np_launch(); }\n"
    body += re.search(r"^#define SFP_BYTES .*$", SF_H, re.M)[0] + "\n"
    core = SF_H[SF_H.index("enum { MP_DM = 1"):SF_H.index("/* end mem place core */")]
    body += text("mem_fit.h").replace("#pragma once", "").replace("#include", "//") + core
    body += "\n".join(ln for ln in BM_H.split("\n") if not ln.startswith(("#include", "#pragma")))
    body += MAIN_C[MAIN_C.index("#define NP_FIT_SCAN 4"):MAIN_C.index("static uint64_t np_scan_bytes(")]
    for name in ("np_scan_bytes", "np_scan_at", "np_fit_scan", "np_loader_gone", "np_pool_present", "np_auto_arm",
                 "np_auto_defer_go", "np_auto_step2_defer", "mem_pool_step2", "np_slim_own_in_flex", "canvas_np_choose"):
        body += fn(MAIN_C, name)
    body += fn(MAIN_C, "classic_memo_path")
    a = MAIN_C.index("static int g_memo_retry = 0;")
    body += MAIN_C[a:MAIN_C.index("// Frame INJECT_AFTER_FLIPS on a Pro: a stale CANVAS RES memo", a)]
    m = re.search(r"^#define NP_SLIM_MARGIN .*$", MAIN_C, re.M)
    out = pathlib.Path(tempfile.mkdtemp(prefix="pool_fallback_"))
    src = out / "t.c"
    src.write_text(NPT.PRELUDE + NPT.PH_SHADER_H.replace("#pragma once", "") + NPT.PH_CORE + NPT.CV_DEFS + NPT.NP_CORE
                   + world + m[0] + "\n" + re.search(r"^#define SCAN_EXACT_FLEX .*$", MAIN_C, re.M)[0] + "\n" + body + MAIN.replace("CASES_HERE", CASES), encoding="utf-8")
    llvm = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
    bc = out / "t.bc"
    subprocess.run([str(llvm / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-w", "-fno-builtin", "-emit-llvm", "-c",
                    str(src), "-o", str(bc)], check=True)
    r = subprocess.run([str(llvm / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True)
    print(r.stdout.decode("utf-8", "replace"), end="")
    if r.returncode:
        print(r.stderr.decode("utf-8", "replace")[-3000:])
        raise SystemExit(f"test_pool_fallback: exit {r.returncode}")


if __name__ == "__main__":
    main()
