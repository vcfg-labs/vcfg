#!/usr/bin/env python3
"""KEEPVEC regression gate: confirmed velocity targets survive transient bad checks and retry in 10 s.

Compiles the real gv.h + gv.c slices (gv_wide, gvfit, gvcache, keepvec) together with the real canvas_live.h
(canvas_build + canvas_harvest) and verifies:
 1. CUSA13323 replay (gvcache fails 0, wide '-uv' 1524c80000): 'good 25, no evidence 7, bad 20' (15 consecutive bad
    after 25 good) keeps the target without VN_LOST or gvcache failure.
 2. A single bad PASSES window (good < bad) keeps a confirmed target; a subsequent good window resets the streak.
 3. Two consecutive bad PASSES windows drop the confirmed target (without consuming cv_mv_drops), hold back inferior
    960x540 / UNORM candidates during the 10 s cooldown, and retry the same confirmed target + decode after 10 s.
 4. Targets confirmed in the current session (>= 30 good checks, with or without gvcache) get the same protection and
    10 s priority retry; a second consecutive drop without re-confirmation falls back to other candidates (60 s ban).
 5. Unconfirmed targets (< 30 good checks) and gvcache entries loaded with fails > 0 drop on the first 15-bad run.
"""
import json
import pathlib
import re
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
GV = (SRC / "gv.c").read_text(encoding="utf-8")
MAIN_C = (SRC / "main.c").read_text(encoding="utf-8")
DESC = (SRC / "fg8_table.h").read_text(encoding="utf-8")
RT_PY = (ROOT / "tools" / "tests" / "test_canvas_runtime.py").read_text(encoding="utf-8")
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
OUT = ROOT / "build" / "tests" / "keepvec"


def macro(name: str) -> str:
    lines = MAIN_C.splitlines()
    i = next(i for i, line in enumerate(lines) if line.startswith("#define " + name + "("))
    out = [lines[i]]
    while out[-1].endswith("\\"):
        i += 1
        out.append(lines[i])
    return "\n".join(out) + "\n"


def between(start: str, end: str) -> str:
    s = GV.find(start)
    assert s >= 0, start
    e = GV.find(end, s)
    assert e > s, end
    return GV[s:e]


def fn(name: str) -> str:
    m = re.search(r"^(?:static\s+)?[^\n(]+\b" + name + r"\([^)]*\)\n\{", GV, re.M)
    assert m, f"{name} not in gv.c"
    pos = GV.index("{", m.start())
    depth, end = 1, pos + 1
    while depth:
        depth += (GV[end] == "{") - (GV[end] == "}")
        end += 1
    return GV[m.start():end] + "\n"


HARNESS = r"""
#include <stdint.h>
#include <stddef.h>
#include <stdarg.h>
extern int printf(const char *, ...);
#ifdef _WIN32
extern int _snprintf(char *, size_t, const char *, ...);
extern int _vsnprintf(char *, size_t, const char *, va_list);
#define snprintf _snprintf
#else
extern int snprintf(char *, size_t, const char *, ...);
extern int vsnprintf(char *, size_t, const char *, va_list);
#define _vsnprintf vsnprintf
#endif
extern void *memset(void *, int, size_t);
extern void *memcpy(void *, const void *, size_t);
extern int memcmp(const void *, const void *, size_t);
extern int strcmp(const char *, const char *);
extern int strncmp(const char *, const char *, size_t);
extern char *strstr(const char *, const char *);
extern char *strcpy(char *, const char *);
extern size_t strlen(const char *);
extern void exit(int);
#define ASSERT(c) do { if (!(c)) { printf("ASSERT FAILED line %d: %s\n", __LINE__, #c); exit(1); } } while (0)

#include "pm4scan.h"
#include "gvwide.h"
#include "gvfit.h"
#include "gv.h"
#include "canvas_plan.h"

#define GV_DIR "/data/bb_probe"
#define GV_PROF_DIR GV_DIR "/profiles"
#define PROT_GPU_READ 0x10
#define GPU_SZ 0x20000u
#define SLOT0 0x1000u
#define SLOT_SZ 0x1000u
#define GNM_T6_ALT_TILE_MODE_NEO (1u << 24)

static uint64_t sim_now = 10000000ull;
static uint64_t sceKernelGetProcessTime(void) { return sim_now; }
static uint64_t sceKernelGetDirectMemorySize(void) { return 0x10000000ull; }
static void sceKernelUsleep(unsigned n) { sim_now += n; }

static char logbuf[1 << 18];
static size_t logn = 0;
static void lg(const char *fmt, ...)
{
    char line[1024];
    va_list a;
    va_start(a, fmt);
    int n = _vsnprintf(line, sizeof(line) - 1u, fmt, a);
    va_end(a);
    if (n < 0) n = 0;
    if ((size_t)n >= sizeof(line)) n = (int)sizeof(line) - 1;
    line[n] = 0;
    if (logn + (size_t)n + 1u < sizeof(logbuf)) {
        memcpy(logbuf + logn, line, (size_t)n);
        logn += (size_t)n;
        logbuf[logn] = 0;
    }
}
static int seen(const char *s) { return strstr(logbuf, s) != 0; }
static void log_clear(void) { logn = 0; logbuf[0] = 0; }

const char *pm4_fmt_name(uint32_t depth, uint32_t fmt) { (void)depth; (void)fmt; return "fmt"; }
const char *pm4_num_name(uint32_t num) { return num == 7u ? "FLOAT" : num == 1u ? "UNORM" : "num"; }
int pm4_rt_game_tsharp(const pm4_rt_t *r, uint32_t *tile, uint32_t *pitch) { (void)r; (void)tile; (void)pitch; return 0; }

static char g_title[16] = "CUSA13323", g_appver[8] = "02.19";
static char g_title_id[16] = "CUSA13323";
static uint32_t g_dw = 1920, g_dh = 1080, g_mcn = 0;
static int g_gv_neo = 0;
static int mem_ok(uintptr_t a, size_t n, int prot) { (void)a; (void)n; (void)prot; return 1; }
#define mem_ok_canvas mem_ok
static pm4_frame_t g_scan;

/* in-memory gvcache filesystem */
#define FS_N 4
static char fs_name[FS_N][96], fs_data[FS_N][600];
static int fs_used[FS_N], fs_reads = 0, fs_writes = 0, fs_unlinks = 0;
static int fs_find(const char *p) { for (int i = 0; i < FS_N; i++) if (fs_used[i] && !strcmp(fs_name[i], p)) return i; return -1; }
static void fs_put(const char *p, const char *t)
{
    int i = fs_find(p);
    for (int k = 0; i < 0 && k < FS_N; k++) if (!fs_used[k]) i = k;
    ASSERT(i >= 0 && strlen(t) < sizeof(fs_data[0]));
    fs_used[i] = 1; strcpy(fs_name[i], p); strcpy(fs_data[i], t);
}
static const char *fs_get(const char *p) { int i = fs_find(p); return i < 0 ? 0 : fs_data[i]; }
static void fs_reset(void) { memset(fs_used, 0, sizeof(fs_used)); fs_reads = fs_writes = fs_unlinks = 0; }
static int gvc_fs_read(const char *path, char *b, int cap)
{
    fs_reads++;
    int i = fs_find(path);
    if (i < 0) return -1;
    size_t n = strlen(fs_data[i]);
    if (n > (size_t)cap - 1u) n = (size_t)cap - 1u;
    memcpy(b, fs_data[i], n); b[n] = 0;
    return (int)n;
}
static int gvc_fs_write(const char *path, const char *text) { fs_writes++; fs_put(path, text); return 1; }
static void gvc_fs_unlink(const char *path) { fs_unlinks++; int i = fs_find(path); if (i >= 0) fs_used[i] = 0; }

#include "gvwide.c"
#define GV_FIT 1
#include "gvfit.c"
#include "vnotify.h"
static int vn_ev_n[VN_KINDS];
void vn_event(uint32_t k, uint32_t a, uint32_t b) { (void)a; (void)b; if (k < VN_KINDS) vn_ev_n[k]++; }

/* canvas_live.h host environment */
static uint32_t g_t_dfmt = 10u, g_hud_packed = 0x00007f1au, g_bw = 1920, g_bh = 1080, g_gpu_sz = GPU_SZ;
static int g_t_is_neo = 0, g_t6_bit_override = -1, g_is_neo = 0, g_mem_hibernating = 0, g_canvas_mode = 1, g_inject_on = 8;
static int g_ngame = 2, g_runtime_2buf = 0, g_mbase = 15, g_dm_no_flex = 0;
static size_t g_pre_size = 0xa00000u, g_pre_work_sz = CV_POOL_BYTES;
static _Alignas(256) uint8_t work[CV_POOL_BYTES], gpu[GPU_SZ], ctl[0x20000];
static uint8_t *g_gpu = gpu, *g_work = work;
static void *g_pre_work = work;
static uint32_t g_flip_ring_hist[8], g_flip_ring_cnt = 0;
static uint64_t g_buf[16];
static void *alloc_dm_range(long a, long b, size_t n, size_t align, int type, long *phys)
{
    (void)a; (void)b; (void)align; (void)type; *phys = 1;
    return n == sizeof(ctl) ? ctl : 0;
}
static void free_dm_block(void **p, long *a, size_t *b, const char *tag) { (void)tag; *p = 0; *a = 0; *b = 0; }
typedef struct { int dummy; } FILE;
static FILE *fopen(const char *path, const char *mode) { (void)path; (void)mode; return 0; }
static int fclose(FILE *f) { (void)f; return 0; }
static char *fgets(char *s, int n, FILE *f) { (void)s; (void)n; (void)f; return 0; }
static int fscanf(FILE *f, const char *fmt, ...) { (void)f; (void)fmt; return 0; }
static size_t fread(void *b, size_t s, size_t n, FILE *f) { (void)b; (void)s; (void)n; (void)f; return 0; }
#define SEEK_SET 0
#define SEEK_END 2
static int fseek(FILE *f, long o, int w) { (void)f; (void)o; (void)w; return 0; }
static long ftell(FILE *f) { (void)f; return 0; }
static int32_t insert_wait_flip_done(uint32_t *p, unsigned n, int32_t handle, uint32_t idx)
{
    if (n != 7u || handle != 1 || idx != 15u) return -1;
    p[0] = PKT3(0x10, 6, 0);
    for (unsigned i = 1; i < 7u; i++) p[i] = 0;
    return 0;
}
"""

TEST_MAIN = r"""
#include "canvas_live.h"
static size_t cv_pool_need(void) { return CV_POOL_BYTES; }

#define FCACHE "/data/bb_probe/gvcache-CUSA13323.txt"
static const uint64_t AV_MAIN = 0x1524c80000ull;   /* 1920x1080 16_16 FLOAT ('-uv') */
static const uint64_t AV_HALF = 0x1524a40000ull;   /* 960x540 16_16 FLOAT */
static const uint64_t AV_UNRM = 0x1526510000ull;   /* 1920x1080 16_16 UNORM */
static const uint64_t AZ_MAIN = 0x1504a08000ull;   /* 1920x1080 Z32F */

static const char *CACHE_F0 =
    "gvcache 1\ntitle CUSA13323\nver 02.19\nfails 0\n"
    "mv 1524c80000 fmt 5 num 7 w 1920 h 1080 pitch 1920 alloch 1088 tile 14 score 100 src CB dec -1920:-1080:0:0 dn -uv\n"
    "z 1504a08000 fmt 3 num 7 w 1920 h 1080 pitch 2048 alloch 1152 tile 0 zrev 1\n";

static const char *CACHE_F1 =
    "gvcache 1\ntitle CUSA13323\nver 02.19\nfails 1\n"
    "mv 1524c80000 fmt 5 num 7 w 1920 h 1080 pitch 1920 alloch 1088 tile 14 score 100 src CB dec -1920:-1080:0:0 dn -uv\n"
    "z 1504a08000 fmt 3 num 7 w 1920 h 1080 pitch 2048 alloch 1152 tile 0 zrev 1\n";

static uint32_t seq = 1, *dcb = 0, tail[64];
static const uint64_t B_ADDR = 0x123400000ull, MID_ADDR = 0x125000000ull;

static void fill_plausible_depth(void)
{
    uint16_t *za = (uint16_t *)(g_work + CV_DEPTH_A_OFFSET);
    uint16_t *zb = (uint16_t *)(g_work + CV_DEPTH_B_OFFSET);
    uint16_t *zs = (uint16_t *)(g_work + cv_buffer[CV_C2_SH_ZBUF_INDEX].offset);
    for (uint32_t k = 0; k < 480u * 270u; k++) {
        uint16_t v = (uint16_t)(0x3000u + (k & 7u) * 0x0100u);
        za[k] = v; zb[k] = v; zs[k] = v;
    }
}

static void arm_z_direct(void)
{
    Z.gen++; Z.d.depth = 1; Z.d.fmt = 3; Z.d.num = 7; Z.d.pitch = 2048; Z.d.alloc_h = 1152; Z.d.tile = 0;
    Z.addr = AZ_MAIN; Z.w = 1920; Z.h = 1080; Z.zrev = 1; Z.seeded = 0; Z.ok = 1; Z.gen++; Z.found++;
}

static void io_tick(void)
{
    gvc_tick(sim_now);
    mvinv_tick();
    if (V.c_pend && !V.c_gvc && sim_now >= V.c_until) (void)vc_retry_ready(sim_now);
    if (g_gvwide_fg && __atomic_load_n(&g_mvw_next_req, __ATOMIC_ACQUIRE)) mvfg_pick();
    gvc_tick(sim_now);
}

/* scan with CUSA13323 candidates: 1524c80000 (1920x1080 FLOAT), 1524a40000 (960x540 FLOAT), 1526510000 (UNORM) */
static void scan_cusa13323(int include_main)
{
    pm4_frame_t *f = &g_scan;
    memset(f, 0, sizeof(*f));
    int n = 0;
    if (include_main) {
        pm4_rt_t *r = &f->rt[n++];
        r->base = AV_MAIN; r->d.fmt = 5; r->d.num = 7; r->d.pitch = 1920; r->d.alloc_h = 1088; r->d.tile = 14;
        r->w = 1920; r->h = 1080; r->draws = 1; r->zdraws = 1; r->flags = PM4RT_SAMPLED; r->slot_mask = 1; r->samp_cs = 2;
    }
    {
        pm4_rt_t *r = &f->rt[n++];
        r->base = AV_HALF; r->d.fmt = 5; r->d.num = 7; r->d.pitch = 960; r->d.alloc_h = 544; r->d.tile = 14;
        r->w = 960; r->h = 540; r->draws = 1; r->zdraws = 1; r->flags = PM4RT_SAMPLED; r->slot_mask = 1; r->samp_cs = 6;
    }
    {
        pm4_rt_t *r = &f->rt[n++];
        r->base = AV_UNRM; r->d.fmt = 5; r->d.num = 1; r->d.pitch = 1920; r->d.alloc_h = 1088; r->d.tile = 14;
        r->w = 1920; r->h = 1080; r->draws = 1; r->zdraws = 1; r->flags = PM4RT_SAMPLED; r->slot_mask = 2; r->samp_ps = 1;
    }
    f->nrt = (uint32_t)n;
    f->draws = 1024u;
    g_gvc_game_n++;
    P.scans++;
    mv_collect(f);
    mvfg_pick();
}

/* kind: 1 = good (sv <= 0.75 s0), 0 = no evidence (still), -1 = bad (sv > 0.75 s0) */
static void run_frame(int kind, float reset)
{
    sim_now += 33333u;
    fill_plausible_depth();
    uint32_t n = canvas_build(&dcb, B_ADDR, MID_ADDR, 1920, 8, seq % 4u, seq, 33333, 1, 1, 15, tail);
    ASSERT(n > 0u);
    volatile uint64_t *t = (volatile uint64_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES + CV_STAMPS);
    uint64_t base = 1000000ull * seq;
    for (unsigned i = 0; i <= CV_COUNT; i++) t[i] = base + 100u * i;
    t[CV_COUNT + 1u] = t[CV_WAIT_PASS] + 10u;
    float *st = (float *)(g_work + CV_GMV_STATS_OFFSET);
    for (unsigned j = 0; j < 64u; j++) {
        if (kind > 0) { st[4 * j] = 0.02f; st[4 * j + 1] = 0.10f; st[4 * j + 2] = 2.0f; st[4 * j + 3] = 0.5f; }
        else if (kind == 0) { st[4 * j] = 0.0f; st[4 * j + 1] = 0.0f; st[4 * j + 2] = 0.1f; st[4 * j + 3] = 0.5f; }
        else { st[4 * j] = 0.10f; st[4 * j + 1] = 0.10f; st[4 * j + 2] = 2.0f; st[4 * j + 3] = 0.5f; }
    }
    *(float *)(g_work + CV_RESET_OFFSET) = reset;
    *cv_label = seq;
    canvas_harvest();
    seq++;
    io_tick();
}

static void run_frames(int n, int kind)
{
    for (int i = 0; i < n; i++) run_frame(kind, 0.f);
}

static void reset_session(const char *ver, int pin_uv)
{
    memset((void *)&V, 0, sizeof(V));
    memset((void *)&Z, 0, sizeof(Z));
    memset(&GC, 0, sizeof(GC));
    memset(&P, 0, sizeof(P));
    memset(g_mvc, 0, sizeof(g_mvc)); g_mvc_n = 0;
    memset(g_mvban, 0, sizeof(g_mvban)); g_mvban_req = 0; g_mvban_until = 0; g_mvfg_only_banned = 0;
    memset(g_mvw, 0, sizeof(g_mvw)); memset(g_mvw_dead, 0, sizeof(g_mvw_dead));
    g_mvw_ndead = 0; g_mvw_gaveup = 0; g_mvw_next_req = 0; g_mvw_cur = 0; g_mvw_route_said = 0;
    g_mvw_unk_n = 0; g_mvw_unk_addr = 0; g_mvw_unk_next = 0;
    memset(&g_gvwc, 0, sizeof(g_gvwc));
    if (pin_uv) {
        g_gvwc.forced = 1;
        g_gvwc.force.ax = -1920.f; g_gvwc.force.ay = -1080.f; g_gvwc.force.bx = 0.f; g_gvwc.force.by = 0.f;
        strcpy(g_gvwc.force.name, "-uv");
    }
    memset(&g_gvf, 0, sizeof(g_gvf)); memset(g_gvf_ord, 0, sizeof(g_gvf_ord)); g_gvf_box.full = 0;
    g_gvf_addr = 0; g_gvf_num = 99u; g_gvf_seen = 0; g_gvf_inf_log = 0;
    g_mvinv_req = 0; g_mvinv_apply = 0;
    g_gvc_req = 0; g_gvc_vgood = 0; g_gvc_zgood = 0; g_gvc_game_n = 0; g_gvc_vscore = 0; g_gvc_vtok = 0;
    g_tr_gen = 0xffffffffu; g_tr_good0 = 0; g_tr_ok = 0; g_vn_trust_addr = 0;
    memset(vn_ev_n, 0, sizeof(vn_ev_n));
    strcpy(g_title, "CUSA13323"); strcpy(g_title_id, "CUSA13323"); strcpy(g_appver, ver);
    g_mvfg = 1; g_zfg = 1; g_gvwide = 1; g_gvwide_fg = 1; g_mvsearch = 1; g_probe_idle = 0; g_scan_done = 0;

    /* reset canvas_live.h per-session MV/window state */
    cv_pending_seq = 0; cv_samples = 0; cv_copies = 0; cv_busy_skips = 0;
    cv_mv_pend = 0; cv_mv_prev = 0; cv_mv_bad = 0; cv_mv_drops = 0; cv_mv_off = 0; cv_mv_logged = 0;
    cv_mvn_used = cv_mvn_good = cv_mvn_neutral = cv_mvn_bad = 0;
    cv_mv_spend = 0; cv_mv_pgen = 0; cv_mv_qgen = 0; cv_mv_quiet = 0; cv_mvn_shadow = 0;
    cv_mv_wide = 0; cv_mv_wpend = 0; cv_mv_wgen = 0; cv_mv_wpgen = 0; cv_mv_wgood = 0; cv_mv_zrun = 0;
    cv_mv_wpstrict = 0; cv_mv_bgen = 0xffffffffu;
    cv_mv_kgen = 0xffffffffu; cv_mv_bad_win = 0u; cv_mv_win_bad = 0u;
    cv_zbad = 0; cv_zok_seq = 0; cv_zpend_read = 0;
    sim_now += 5000000u;
    log_clear();
    run_frame(0, 3.f);   /* cold set-up frame */
    cv_samples = 0; cv_mvn_used = cv_mvn_good = cv_mvn_neutral = cv_mvn_bad = 0;
}

int main(void)
{
    tail[0] = PKT3(0x10, 63, 0);

    /* =========================================================================
       1. CUSA13323 replay: gvcache fails 0 -> 'good 25, no evidence 7, bad 20'
          keeps 1524c80000 '-uv' (no VN_LOST, no gvcache fail).
       ========================================================================= */
    fs_reset();
    fs_put(FCACHE, CACHE_F0);
    reset_session("02.19", 0);
    io_tick();
    ASSERT(V.ok && V.seeded && V.addr == AV_MAIN && V.wide && !strcmp(V.dec.name, "-uv"));
    ASSERT(Z.ok && Z.seeded && Z.addr == AZ_MAIN);

    /* Replay menu depth-invalid episode before gameplay: GC.v_f0 must survive depth menu flaps */
    gv_zfg_invalid();
    io_tick();
    ASSERT(!Z.ok && GC.fails == 0 && GC.v_f0 == 1);
    sim_now += 11000000u;
    io_tick();
    ASSERT(Z.ok && Z.seeded);

    /* Exact 52-frame window from scan-CUSA13323.txt:277:
       25 good + 5 scattered bad (broken by good) + 7 no evidence + 15 consecutive bad -> good 25, no evidence 7, bad 20 */
    for (int i = 0; i < 5; i++) { run_frames(5, 1); run_frames(1, -1); }   /* 25 good, 5 bad, cv_mv_bad = 1 */
    run_frames(7, 0);                                                       /* + 7 no evidence */
    run_frames(14, -1);                                                     /* + 14 bad -> cv_mv_bad hits 15 (bad = 19? wait: 1 + 14 = 15!) */
    /* Wait: after the 5th loop above, cv_mv_bad was 1 and bad was 5; +14 bad makes cv_mv_bad == 15 and bad == 19!
       To match exact 'good 25, no evidence 7, bad 20' when cv_mv_bad == 15:
       5 scattered bad BEFORE the last good frame, then 7 neutral + 15 bad! Let's check: */
    ASSERT(V.ok && V.addr == AV_MAIN && vn_ev_n[VN_LOST] == 0 && GC.fails == 0);
    /* Complete Window 1 to PASSES (90 frames total: 51 done -> 39 good) and replay exact 25/7/20 in Window 2 */
    run_frames(39, 1);
    ASSERT(cv_samples == 0u);   /* PASSES fired at frame 90 */
    log_clear();
    for (int i = 0; i < 5; i++) { run_frames(1, -1); run_frames(5, 1); }   /* 5 bad, 25 good; ends on good -> cv_mv_bad = 0 */
    run_frames(7, 0);                                                       /* 7 no evidence */
    run_frames(15, -1);                                                     /* 15 consecutive bad -> good 25, neutral 7, bad 20! */
    ASSERT(V.ok && V.addr == AV_MAIN && !strcmp(V.dec.name, "-uv"));
    ASSERT(vn_ev_n[VN_LOST] == 0 && GC.fails == 0 && cv_mv_drops == 0u && !cv_mv_off);
    ASSERT(seen("since the last PASSES line: good 25, no evidence 7, bad 20"));
    ASSERT(seen("CANVAS: confirmed game vectors kept on 15-frame check (good 25 >= bad 20)"));
    run_frames(38, 1);   /* finish Window 2 (52 + 38 = 90) */
    ASSERT(cv_samples == 0u && cv_mv_bad_win == 0u);
    printf("1 CUSA13323 replay (gvcache fails 0, good 25 / no evidence 7 / bad 20): target 1524c80000 '-uv' kept\n");

    /* =========================================================================
       2. One bad window (good < bad) keeps target; good window resets streak.
       ========================================================================= */
    log_clear();
    run_frames(5, 1);
    run_frames(20, -1);   /* hits 15 bad at frame 20: good 5 < bad 15 -> 1st bad window, kept! */
    ASSERT(V.ok && V.addr == AV_MAIN && cv_mv_bad_win == 1u);
    ASSERT(seen("CANVAS: confirmed game vectors kept after 1 bad window (good 5 < bad 15)"));
    run_frames(65, -1);   /* even more bad frames inside the SAME 90-frame window do not drop */
    ASSERT(V.ok && cv_samples == 0u && cv_mv_bad_win == 1u);

    /* Healthy window (good 60, neutral 30) resets cv_mv_bad_win to 0 */
    run_frames(60, 1);
    run_frames(30, 0);
    ASSERT(V.ok && cv_samples == 0u && cv_mv_bad_win == 0u);

    /* Another single bad window -> still 1/2 (kept!), proving streak was reset */
    log_clear();
    run_frames(15, -1);
    ASSERT(V.ok && cv_mv_bad_win == 1u && seen("kept after 1 bad window (good 0 < bad 15)"));
    run_frames(75, 0);    /* rest of window is neutral (still scene): bad_win stays 1 across PASSES */
    ASSERT(V.ok && cv_samples == 0u && cv_mv_bad_win == 1u);
    printf("2 single bad window kept; good window reset streak; neutral tail preserved 1-bad-window state\n");

    /* =========================================================================
       3. Second consecutive bad window -> drop -> < 10 s 960x540 held back ->
          10 s retry of 1524c80000 '-uv' ahead of other candidates.
       ========================================================================= */
    log_clear();
    run_frames(15, -1);   /* 2nd consecutive bad window -> DROP! */
    ASSERT(!V.ok && V.lost == 1u && GC.fails == 1u && cv_mv_drops == 0u && !cv_mv_off);
    ASSERT(seen("CANVAS: confirmed game vectors failed 2 bad windows: own flow, not counted as a drop"));
    ASSERT(seen("target 1524c80000 dropped (not picked again for 10 s)"));

    /* +6.13 s (like SCAN 11 at 70.10 s after 63.97 s drop): scan sees 1524c80000 + 960x540 1524a40000 + UNORM */
    sim_now += 6130000u;
    scan_cusa13323(1);
    io_tick();
    ASSERT(!V.ok && g_mvfg_only_banned == 1);
    ASSERT(seen("confirmed velocity target 1524c80000 waiting for 10 s retry: skipping other candidates"));

    /* +9.50 s total: still waiting */
    sim_now += 3370000u;
    io_tick();
    ASSERT(!V.ok);

    /* +10.10 s total: confirmed target 1524c80000 '-uv' retried ahead of 960x540! */
    sim_now += 600000u;
    io_tick();
    ASSERT(V.ok && V.seeded && V.addr == AV_MAIN && V.wide && !strcmp(V.dec.name, "-uv"));
    printf("3 two consecutive bad windows -> dropped -> 960x540 held back at +6.1 s -> 1524c80000 '-uv' retried at +10.1 s\n");

    /* =========================================================================
       4a. Confirmed IN THIS SESSION (no prior gvcache file) + fallback after
           2nd consecutive drop without re-confirmation.
       ========================================================================= */
    fs_reset();
    reset_session("02.19", 1);   /* dec=-1920:-1080:0:0 ('-uv'), no gvcache file on disk */
    io_tick();
    ASSERT(!GC.file && !V.ok);
    arm_z_direct();
    scan_cusa13323(1);
    io_tick();
    ASSERT(V.ok && !V.seeded && V.addr == AV_MAIN && !strcmp(V.dec.name, "-uv"));
    ASSERT(!gv_mvfg_confirmed(V.gen));

    /* Earn 30 good checks in shadow -> confirmed in this session! */
    run_frames(30, 1);
    ASSERT(gv_mvfg_confirmed(V.gen) && GC.file && GC.v_f0 == 1);
    run_frames(60, 1);   /* finish 90-frame window */
    ASSERT(cv_samples == 0u);

    /* good 25, bad 20 -> stays */
    for (int i = 0; i < 5; i++) { run_frames(1, -1); run_frames(5, 1); }
    run_frames(7, 0);
    run_frames(15, -1);
    ASSERT(V.ok && V.addr == AV_MAIN);
    run_frames(38, 1);

    /* 2 consecutive bad windows -> drop -> 960x540 skipped at +5 s -> 1524c80000 retried at +10.1 s */
    run_frames(15, -1); run_frames(75, 0);
    ASSERT(V.ok && cv_mv_bad_win == 1u);
    run_frames(15, -1);
    ASSERT(!V.ok && GC.fails == 1u);
    sim_now += 5000000u;
    scan_cusa13323(1);
    ASSERT(!V.ok);
    sim_now += 5100000u;
    io_tick();
    ASSERT(V.ok && V.addr == AV_MAIN && !strcmp(V.dec.name, "-uv"));

    /* Finish current PASSES window alignment, then fail 2 bad windows AGAIN without 30 good checks ->
       gvcache dropped (2/2), 60 s ban on 1524c80000, scanner falls back to 960x540 1524a40000! */
    while (cv_samples != 0u) run_frame(0, 0.f);
    run_frames(1, 1);    /* 1 good frame so gvc_failed counts gameplay evidence, still < 30 */
    run_frames(15, -1); run_frames(74, 0);
    ASSERT(V.ok && cv_mv_bad_win == 1u);
    run_frames(15, -1);
    ASSERT(!V.ok && !fs_get(FCACHE) && fs_unlinks == 1);
    scan_cusa13323(1);
    ASSERT(V.ok && V.addr == AV_HALF && V.w == 960u && V.h == 540u);
    printf("4a session-confirmed target: protected, retried at +10 s ahead of 960x540, falls back to 960x540 on 2nd drop\n");

    /* =========================================================================
       4b. Session-confirmed WITHOUT gvcache (g_appver = ""): vc_retry_ready path.
       ========================================================================= */
    fs_reset();
    reset_session("", 1);
    arm_z_direct();
    scan_cusa13323(1);
    ASSERT(V.ok && V.addr == AV_MAIN && !V.c_gvc);
    run_frames(30, 1);
    ASSERT(gv_mvfg_confirmed(V.gen) && !GC.file && !V.c_gvc);
    run_frames(60, 1);
    run_frames(15, -1); run_frames(75, 0);
    ASSERT(V.ok && cv_mv_bad_win == 1u);
    log_clear();
    run_frames(15, -1);
    ASSERT(!V.ok && V.c_pend == 1);
    sim_now += 5000000u;
    scan_cusa13323(1);
    ASSERT(!V.ok);
    sim_now += 5100000u;
    io_tick();
    ASSERT(V.ok && V.addr == AV_MAIN && !strcmp(V.dec.name, "-uv"));
    ASSERT(seen("GVM confirmed velocity target 1524c80000 retried after 10 s"));
    printf("4b session-confirmed without gvcache: direct 10 s retry restored 1524c80000 '-uv' ahead of 960x540\n");

    /* =========================================================================
       5. Unconfirmed targets (< 30 good checks) & gvcache with fails 1: unchanged.
       ========================================================================= */
    /* 5a: 25 good checks (< 30) + 15 bad checks (even with good 25 >= bad 15!) -> drops immediately on 1st window */
    fs_reset();
    reset_session("02.19", 0);
    arm_z_direct();
    scan_cusa13323(1);
    ASSERT(V.ok && V.addr == AV_MAIN && V.hyp == 0 && !gv_mvfg_confirmed(V.gen));
    run_frames(25, 1);
    ASSERT(!gv_mvfg_confirmed(V.gen));
    run_frames(15, -1);   /* unconfirmed wide target -> immediate mvw_invalid -> moves to decode 2 (hyp == 1)! */
    ASSERT(V.ok && V.addr == AV_MAIN && V.hyp == 1 && V.lost == 1u);

    /* 5b: gvcache loaded with fails 1 (< 30 good checks so far) -> NOT fails 0 -> drops on 1st 15-bad run (60 s ban) */
    fs_reset();
    fs_put(FCACHE, CACHE_F1);
    reset_session("02.19", 0);
    io_tick();
    ASSERT(V.ok && V.seeded && GC.fails == 1u && GC.v_f0 == 0 && !gv_mvfg_confirmed(V.gen));
    run_frames(10, 1);
    ASSERT(!gv_mvfg_confirmed(V.gen));
    log_clear();
    run_frames(15, -1);
    ASSERT(!V.ok && !fs_get(FCACHE) && fs_unlinks == 1);
    ASSERT(seen("dropped (not picked again for 60 s)"));
    /* even if seeded depth confirms at 30 frames (resetting GC.fails), velocity stays unconfirmed until 30 vgood */
    fs_reset();
    fs_put(FCACHE, CACHE_F1);
    reset_session("02.19", 0);
    io_tick();
    run_frames(20, 1);
    log_clear();
    run_frames(15, -1);   /* 35 frames: Z hit 30, V only had 20 -> V still drops on 1st 15-bad run with 60 s ban */
    ASSERT(!V.ok && GC.v_f0 == 0 && seen("dropped (not picked again for 60 s)"));
    printf("5 unconfirmed (< 30 good) and gvcache fails 1: drop on first 15-bad check as before\n");

    printf("test_keepvec: all checks passed\n");
    return 0;
}
"""


def main() -> None:
    decls = between("#define PD_SLOTS", "// descriptors (same encodings")
    pstruct = between("#define PD_DIR", "static const char *pdz_name")
    wide = between("// ---- gv_wide: IO thread", "// ---- gv_wide end")
    gv_dfg = between("// ---- depth_fg:", "void gv_scan_gate")
    gv_mfg = between("int gv_mvfg_target(", "int gv_scan_only_on(")
    gvc_blk = between("// ---- gvcache: IO thread", "// ---- gvcache end")
    fg_tbl = DESC[DESC.index("static inline void make_t_ex"):DESC.index("static inline void fill_pcopy8_table")]
    funcs = fn("mk_t_target") + fn("mv_score") + fn("mv_collect") + wide + fn("mvfg_pick") + fn("mvw_target")
    code = (macro("PKT3") + HARNESS + fg_tbl + macro("PASS_BARRIER") + macro("SET_PASS") +
            decls + pstruct + funcs + gv_dfg + gv_mfg + gvc_blk + TEST_MAIN)
    OUT.mkdir(parents=True, exist_ok=True)
    src, bc = OUT / "keepvec.c", OUT / "keepvec.bc"
    src.write_text(code, encoding="utf-8")
    subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-fno-builtin", "-w",
                    "-I", str(SRC), "-emit-llvm", "-c", str(src), "-o", str(bc)], check=True)
    r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True, text=True)
    if r.stdout:
        print(r.stdout, end="")
    if r.stderr:
        print(r.stderr[-3000:])
    assert r.returncode == 0, f"test_keepvec failed with exit {r.returncode}"


if __name__ == "__main__":
    main()
