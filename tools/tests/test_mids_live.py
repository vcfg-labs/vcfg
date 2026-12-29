#!/usr/bin/env python3
"""MIDS LIVE (classic/source/mids_live.h): more generated-frame buffers while the game runs.

The real code (mids_live.h, the AllocateDirectMemory hook with the memory valve, the hibernation gate, fg_eff_mult_now,
the slot planner's buffer choice, the ring of the flip hook and the RegisterBuffers hook) runs against a VideoOut and a
GPU of the host: attribute slots, 16 indices, a flip queue that waits for the GPU and moves one flip per refresh. That
VideoOut stops the test when a flip names an index nobody registered, when registered memory is unmapped or released,
and when a group is dropped while one of its buffers is shown or queued.
"""
import pathlib
import re
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import test_lowmem_valve as lv  # noqa: E402

ROOT = lv.ROOT
SRC = ROOT / "classic" / "source"
MAIN = lv.MAIN_C
LIVE = (SRC / "canvas_live.h").read_text(encoding="utf-8")
TABLE = (SRC / "fg8_table.h").read_text(encoding="utf-8")
PACE = (SRC / "pace_policy.h").read_text(encoding="utf-8")
ML = (SRC / "mids_live.h").read_text(encoding="utf-8")


def sub(text, a, b, n=1):
    assert text.count(a) >= 1, a[:80]
    return text.replace(a, b, n)


def fn(src, head):
    """One function: from head to its closing brace in the first column."""
    s = src.index(head)
    return src[s:src.index("\n}\n", s) + 3]


# ---- the host's VideoOut, GPU and clock in place of the simple ones of test_lowmem_valve ----
VIDEO = r"""
typedef struct { uint64_t count, processTime, tsc; int64_t flipArg; uint64_t submitTsc, reserved0;
                 int32_t gcQueueNum, flipPendingNum, currentBuffer; uint32_t reserved1; } VoFlipStatus;
typedef struct { int used, start, n; VoAttr at; } VoSlot;
static uint64_t T = 1000000;                 /* us */
static int g_submit_free;
static VoSlot vo_s[4];
static uint64_t vo_va[16]; static int vo_of[16];     /* index -> address and slot; 0 = free */
static struct { int idx; uint64_t gpu; } vo_q[64];
static int vo_qn, vo_cur = -1, vo_stuck, vo_refuse, vo_busy_left, vo_busy_slot = -1, vo_regs, vo_unregs;
static int vo_closed;
static uint64_t gpu_va[3];                           /* what the GPU writes until gpu_t */
static uint64_t vo_count, vo_next = 1000000 + 8333, vo_shown[16];
static uint64_t gpu_t;                               /* when the GPU is through with everything it was given */
static uint32_t gpu_label, cv_lab, gpu_seq, cv_seq_sent;
static void sim_reset_vo(void)
{
    memset(vo_s, 0, sizeof(vo_s)); memset(vo_va, 0, sizeof(vo_va)); memset(vo_shown, 0, sizeof(vo_shown));
    vo_qn = 0; vo_cur = -1; vo_stuck = vo_refuse = vo_busy_left = vo_regs = vo_unregs = 0; vo_busy_slot = -1; vo_closed = 0; memset(gpu_va, 0, sizeof(gpu_va));
    gpu_label = cv_lab = gpu_seq = cv_seq_sent = 0; gpu_t = T;
}
static void world(uint64_t us)                       /* time passes: the GPU finishes, VideoOut shows what is ready */
{
    uint64_t end = T + us;
    while (vo_next <= end) {
        T = vo_next; vo_next += 8333;
        if (gpu_t <= T) { gpu_label = gpu_seq; cv_lab = cv_seq_sent; }
        if (vo_qn && vo_q[0].gpu <= T && !vo_stuck) {
            vo_cur = vo_q[0].idx;
            ASSERT(vo_va[vo_cur]);                   /* shown: registered */
            vo_shown[vo_cur]++; vo_count++;
            for (int i = 1; i < vo_qn; i++) vo_q[i - 1] = vo_q[i];
            vo_qn--;
        }
    }
    T = end;
    if (gpu_t <= T) { gpu_label = gpu_seq; cv_lab = cv_seq_sent; }
}
static void vo_flip(uint32_t idx, uint64_t gpu)
{
    ASSERT(idx < 16u && vo_va[idx]);                 /* a flip of an index nobody registered */
    ASSERT(vo_qn < 64);
    vo_q[vo_qn].idx = (int)idx; vo_q[vo_qn++].gpu = gpu;
}
static int32_t raw_sceVideoOutRegisterBuffers(int32_t h, int32_t s, void *const *a, int32_t n, const VoAttr *at)
{
    ASSERT(h == 1 && at);
    vo_regs++;
    if (vo_refuse) return vo_refuse;
    ASSERT(s >= 0 && s + n <= 16);
    for (int i = 0; i < n; i++) if (vo_va[s + i]) return (int32_t)0x80290010;
    int sl = 0;
    while (sl < 4 && vo_s[sl].used) sl++;
    if (sl == 4) return (int32_t)0x8029000F;
    vo_s[sl].used = 1; vo_s[sl].start = s; vo_s[sl].n = n; vo_s[sl].at = *at;
    for (int i = 0; i < n; i++) { ASSERT(a[i] && !((uintptr_t)a[i] & 0x7FFFu)); vo_va[s + i] = (uint64_t)(uintptr_t)a[i]; vo_of[s + i] = sl; }
    return sl;
}
static int vo_in_use(int sl)
{
    if (vo_cur >= 0 && vo_va[vo_cur] && vo_of[vo_cur] == sl) return 1;
    for (int i = 0; i < vo_qn; i++) if (vo_of[vo_q[i].idx] == sl) return 1;
    return 0;
}
static int vo_unreg_in_use;                          /* asked to drop a group still in use: the plugin did not wait */
static int32_t sceVideoOutUnregisterBuffers(int32_t h, int32_t sl)
{
    ASSERT(h == 1 && sl >= 0 && sl < 4 && vo_s[sl].used);
    vo_unregs++;
    if (vo_in_use(sl)) { vo_unreg_in_use++; return (int32_t)0x80290009; }
    if (sl == vo_busy_slot && vo_busy_left) { vo_busy_left--; return (int32_t)0x80290009; }
    for (int i = 0; i < vo_s[sl].n; i++) vo_va[vo_s[sl].start + i] = 0;
    vo_s[sl].used = 0;
    return 0;
}
static int32_t read_flip_status(int32_t h, VoFlipStatus *st)
{
    ASSERT(h == 1);
    if (vo_closed) return (int32_t)0x8029000B;
    memset(st, 0, sizeof(*st));
    for (int i = 0; i < vo_qn; i++) { if (vo_q[i].gpu > T) st->gcQueueNum++; else st->flipPendingNum++; }
    st->currentBuffer = vo_cur; st->count = vo_count;
    return 0;
}
static int32_t raw_sceVideoOutClose(int32_t h)       /* every group and flip of the handle is gone */
{
    ASSERT(h == 1);
    memset(vo_s, 0, sizeof(vo_s)); memset(vo_va, 0, sizeof(vo_va)); vo_qn = 0; vo_cur = -1; vo_closed = 1;
    return 0;
}
static int32_t raw_sceVideoOutSubmitFlip(int32_t h, int32_t idx, uint32_t mode, int64_t arg) { (void)h; (void)mode; (void)arg; vo_flip((uint32_t)idx, T); return 0; }
static int og2_copy(void *dst, const void *src, size_t n) { (void)dst; (void)src; (void)n; return 0; }
static int32_t raw_sceVideoOutSetFlipRate(int32_t h, int32_t r) { (void)h; (void)r; return 0; }
"""


def harness():
    h = lv.HARNESS_C
    a = h.index("// VideoOut calls of safe_try_activate, recorded in order")
    b = h.index("#define lg(...) stage_nop(__VA_ARGS__)")
    h = h[:a] + VIDEO + h[b:]
    h = sub(h, "    int fg_mult;\n} fg_config_t;", "    int fg_mult, framegen, fps_lock;\n} fg_config_t;")
    h, n = re.subn(r'static char g_title_id\[16\] = "\w+";', 'static char g_title_id[16] = "TEST00000";', h)
    assert n == 1
    # memory that is registered must not go away
    h = sub(h, "static int32_t sceKernelMunmap(void *addr, size_t len)\n{\n",
            "static int32_t sceKernelMunmap(void *addr, size_t len)\n{\n    for (int i = 0; i < 16; i++) "
            "ASSERT(!(vo_va[i] >= (uint64_t)(uintptr_t)addr && vo_va[i] < (uint64_t)(uintptr_t)addr + len));\n"
            "    for (int i = 0; i < 3; i++) ASSERT(!(gpu_t > T && gpu_va[i] >= (uint64_t)(uintptr_t)addr && gpu_va[i] < (uint64_t)(uintptr_t)addr + len));\n")
    h = sub(h, "static int32_t raw_sceVideoOutClose(int32_t h) { (void)h; return 0; }\n", "")
    # a thread switch right behind a refused allocation
    a = h.index("static int32_t raw_sceKernelAllocateDirectMemory(")
    b = h.index("\n}\n", a)
    k = h.rindex("    return (int32_t)0x80020023u;", a, b)
    h = h[:a] + "static void (*g_sim_refused_cb)(void);\n" + h[a:k] + (
        "    if (g_sim_refused_cb) { void (*cb)(void) = g_sim_refused_cb; g_sim_refused_cb = NULL; cb(); }\n") + h[k:]
    h = sub(h, "    if (g_sim_usleep_cb) g_sim_usleep_cb(usec);\n", "    world(usec);\n    if (g_sim_usleep_cb) g_sim_usleep_cb(usec);\n")
    h = sub(h, "#define STAGE(...) stage_nop(__VA_ARGS__)",
            "static char g_said[400];\nextern int _snprintf(char *, size_t, const char *, ...);\n"
            "#define STAGE(f, ...) ((f)[0] == 'M' && (f)[5] == 'L' ? (void)_snprintf(g_said, sizeof(g_said) - 1, f, ##__VA_ARGS__) : stage_nop(f, ##__VA_ARGS__))")
    return h


def parts():
    ring = MAIN[MAIN.index("                        uint32_t em = fg_eff_mult_now();"):]
    ring = ring[:ring.index("                        uint32_t tidx = tile_idx_now();")]
    hook = fn(MAIN, "int32_t sceVideoOutRegisterBuffers_hook(int32_t handle")
    a = hook.index("    if (attr && startIndex == 0 && bufferNum >= 2 && bufferNum <= 8 && addresses && (g_mbuf_state >= 0")
    hook = hook[:a] + hook[hook.index("    int32_t rn = vo_register_raw("):]   # that branch is for !g_safe: the canvas starts late
    lin = TABLE[TABLE.index("static uint64_t g_scan_lin_add[2][2];"):TABLE.index("static inline void make_t(uint32_t *t")]
    lin = lin[:lin.index("static inline void make_t_ex")] + sub(lin[lin.index("static inline void make_t_ex"):], "(1u << g_t6_bit_override)", "1u")
    lru = PACE[PACE.index("#define MID_LRU_MAX 4u"):PACE.index("// The pair flipped a (and then b when two)")]
    safe = lv.MAIN_SAFE_ACTIVATE
    g = MAIN.find("for (uint32_t m = 0u; n && m < nm_out; ++m)")
    guard = "    " + MAIN[g:MAIN.index("\n", g)] if g >= 0 else ""
    return dict(ring=ring, hook=hook, lin=lin, lru=lru, safe=safe, guard=guard)


GLUE = r"""
static int g_hfr_60_regime, g_hfr_60_probe, cv_gov_nm_cap, g_eff_mult, cv_plan_multi, g_mid_ready;
static int plan_n = 3;
static uint32_t slotplan_pair(int32_t h) { (void)h; return (uint32_t)plan_n; }
static void (*g_in_fifo_wait)(void), (*g_before_build)(void);
static uint32_t hfr_fifo_wait(int32_t h, uint32_t n, int sp, int vout) { (void)h; (void)n; (void)sp; (void)vout; if (g_in_fifo_wait) g_in_fifo_wait(); return 0u; }
static int phase60_run(void) { return 0; }
static uint32_t phase60_room(void) { return 0u; }
static int phase60_alone(void) { return 0; }
"""

HOOK_STUBS = r"""
extern int strncmp(const char *, const char *, size_t);
static int g_dbg_hooks, g_bench_enabled, g_safe = 1, g_boot_preset, g_status_hooked, g_cv_720;
static uint32_t g_prev2_idx, g_cv_scanout_fmt;
static uint32_t g_prev_idx;
static uint16_t g_buf_pitch[16];
static struct { int mode; } g_rs_cmd;
static const VoAttr *rs_scanout_note(const VoAttr *a, VoAttr *f) { (void)f; return a; }
static void crash_handlers_install(void) {}
static void bw_start(void) {}
static void br_reg(int f, int n, void *const *v, const VoAttr *a) { (void)f; (void)n; (void)v; (void)a; }   // borrow.h
static void psp_note(int32_t h, int32_t n, const VoAttr *a) { (void)h; (void)n; (void)a; }
static int spare_rereg(void) { return 1; } static void spare_reg_end(int *on) { (void)on; }
static void ups_front_register(int32_t h, int32_t s, void *const **a, int32_t n, const VoAttr **at) { (void)h; (void)s; (void)a; (void)n; (void)at; }
#define vo_register_raw raw_sceVideoOutRegisterBuffers
#define rm_answer(rc, a) ((void)(rc), (void)(a))
static void vov_set_format(uint32_t f) { (void)f; }
static int read_present_copy_raw(void) { return 2; }
static int read_mode_raw(void) { return 8; }
static void gv_set_display(const uint64_t *b, int n, uint32_t w, uint32_t h) { (void)b; (void)n; (void)w; (void)h; }
"""

TESTS = r"""
#define ONE 0x7f8000u
static int dm_blocks(void) { int n = 0; for (int i = 0; i < MAX_DM_BLOCKS; i++) n += g_sim_dm[i].in_use; return n; }
static size_t dm_free(void) { return g_sim_dm_total - sim_dm_used_bytes(); }
static long hog;                                     /* the game's own memory */
static uint64_t game_va[8];
static VoAttr at1080 = { 0x80000000u, 1u, 0, 1920, 1080, 1920, 0, 0 };

/* A canvas start as safe_try_activate leaves it: the game's three buffers, nm of ours at the top of the 16 indices. */
static void start(int nm, size_t one, size_t free_mb)
{
    sim_reset(0x40000000u);
    sim_reset_vo();
    g_sim_usleep_cb = NULL;
    memset(&g_ml, 0, sizeof(g_ml)); memset((void *)g_buf, 0, sizeof(g_buf)); memset(g_scan_lin_add, 0, sizeof(g_scan_lin_add));
    g_ml_asked = 1; g_ml_n = g_ml_step = g_ml_lock = g_ml_row = g_ml_no = g_ml_backs = g_ml_add = 0; g_ml_at = g_ml_back_at = 0; g_ml_back_t = g_ml_look_t = 0; g_ml_waited = g_ml_f0_have = 0;
    g_canvas_mode = 1; g_cfg.framegen = 1; g_cfg.fg_mult = 2; g_cfg.fps_lock = 0; g_fg_off = 0; g_out_hz = 60; g_slotplan = 0;
    g_hfr_60_regime = 0; cv_gov_nm_cap = 0; g_mid_lru.n = 0; g_mem_hibernating = 0; g_fg_submitting = 0; g_hib_sub_vain = 0;
    g_handle = 1; g_ngame = 3; g_game_idx_hi = 3; g_og2_active = 0; g_safe_active = 1; g_gpu_state = 1; g_scan_lin = 0; g_scan_lin_lo = g_scan_lin_hi = 0;
    g_attr = at1080; g_flips = 200; g_vo_submit_flips = 0; g_mid1080 = 0; g_ext_one = one; g_ext_attr = at1080; g_done = &gpu_label; g_last_seq = 0;
    cv_label = &cv_lab; cv_pending_seq = 0; cv_busy = 0;
    void *g[3]; long p;
    ASSERT(raw_sceKernelAllocateDirectMemory(0, 0x40000000L, 0x1800000, 0x200000, 3, &p) == 0);
    for (int i = 0; i < 3; i++) { game_va[i] = 0x900000000ull + (uint64_t)i * 0x800000u; g[i] = (void *)(uintptr_t)game_va[i]; g_buf[i] = game_va[i]; }
    ASSERT(raw_sceVideoOutRegisterBuffers(1, 0, g, 3, &g_attr) == 0);
    size_t need = (one * (size_t)nm + 0x1FFFFFu) & ~(size_t)0x1FFFFFu;
    g_pre_mem = alloc_dm_range(0, 0x40000000L, need, 0x200000u, 3, &g_pre_mem_phys);
    g_pre_size = need;
    ASSERT(g_pre_mem);
    g_mbase = 16 - nm; g_nmid = g_ext_nm = nm; g_nbuf = 16; g_mbuf_state = 1;
    for (int i = 0; i < nm; i++) { g_ext_va[i] = (uint8_t *)g_pre_mem + (size_t)i * one; g_buf[g_mbase + i] = (uint64_t)(uintptr_t)g_ext_va[i]; }
    g_ext_attr_slot = raw_sceVideoOutRegisterBuffers(1, g_mbase, g_ext_va, nm, &g_ext_attr);
    ASSERT(g_ext_attr_slot == 1);
    g_sim_refused_cb = NULL; g_in_fifo_wait = g_before_build = NULL;
    g_pre_work = g_backing_buf; g_pre_work_phys = -1; g_pre_work_sz = 0x1000; g_work = (uint8_t *)g_pre_work;   /* the canvas pool outside game memory */
    ASSERT(raw_sceKernelAllocateDirectMemory(0, 0x40000000L, dm_free() - (free_mb << 20), 0x200000, 0, &hog) == 0);
    ASSERT(dm_avail(0x200000u) == free_mb << 20);
    vo_regs = vo_unregs = vo_unreg_in_use = 0;
    g_sim_flex_avail = 0;                            /* no arena shave: a failure stays a failure */
    g_dbg_releases++;                                /* the game was busy with its memory just now: quiet from here */
}

/* One game frame through the hook's own order (flip_inner_ex), in two halves: the pacer sits between them. */
static struct { int on, built, n; uint32_t idx, mids[3], seq; } F;
static void frame_build(void)
{
    uint32_t index = g_flips % 3u, handle = 1u;
    g_flips++;
    ml_flip((int32_t)handle);
    memset(&F, 0, sizeof(F));
    F.on = 1; F.idx = index; F.seq = g_flips;
    if (on_sub_hibernation_gate(g_flips)) return;
    if (cv_pending_seq && *cv_label == cv_pending_seq) cv_pending_seq = 0;   /* canvas_harvest */
    int sp_on, fr; uint32_t fifo_wait_us; const uint64_t raw_dt_us = 33333ull;
@RING@
    (void)fifo_wait_us;
    if (cv_pending_seq) return;                      /* the previous one is still on the GPU: native */
    for (uint32_t m = 0; m < nm_out; m++) {
        ASSERT(mids_i[m] >= (uint32_t)g_mbase && mids_i[m] < (uint32_t)g_nbuf && mids_va[m] && vo_va[mids_i[m]] == mids_va[m]);
        for (uint32_t k = 0; k < m; k++) ASSERT(mids_i[k] != mids_i[m]);
        F.mids[m] = mids_i[m];
    }
    if (g_before_build) g_before_build();
    if (g_mem_hibernating) return;                   /* canvas_build refuses while the gate is closed */
    uint32_t n = 1u;
    cv_pending_seq = g_flips;                        /* canvas_build holds the buffers from here on */
@GUARD@
    if (!n) return;
    F.n = (int)nm_out; F.built = 1;
    if (sp_on) slotplan_built(mids_i, nm_out);
}
static int frame_send(void)
{
    int n = 0;
    F.on = 0;
    if (F.built) {
        if (!fg_submit_try_enter(1, 0)) canvas_submit_error(0);
        else {
            gpu_t = (gpu_t > T ? gpu_t : T) + 6000; gpu_seq = cv_seq_sent = F.seq;
            g_last_seq = F.seq;
            for (int i = 0; i < 3; i++) gpu_va[i] = i < F.n ? vo_va[F.mids[i]] : 0;
            for (int i = 0; i < F.n; i++) vo_flip(F.mids[i], gpu_t + 700);   /* the flips follow the label */
            n = F.n;
        }
    }
    vo_flip(F.idx, gpu_t + 700);
    if (n) fg_submit_leave();
    return n;
}
static int frame(void) { frame_build(); int n = frame_send(); world(33333); return n; }
static int run(int k) { int n = 0; while (k--) n = frame(); return n; }
static void io(void) { ml_io_tick(T); }
/* seconds of play: the io thread looks now and then; returns the generated frames of the last pair */
static int play(int s) { int n = 0; for (int i = 0; i < s * 30; i++) { io(); n = frame(); } return n; }
static void ok(void)                                 /* every table agrees with what VideoOut has */
{
    ASSERT(g_ext_nm == g_nmid && g_mbase + g_nmid == 16 && g_nbuf == 16);
    for (int i = 0; i < g_nmid; i++) ASSERT(g_buf[g_mbase + i] == vo_va[g_mbase + i] && (uint64_t)(uintptr_t)g_ext_va[i] == vo_va[g_mbase + i] && vo_va[g_mbase + i]);
    for (int i = 3; i < g_mbase; i++) ASSERT(!vo_va[i] && !g_buf[i]);
    for (int i = 0; i < 3; i++) ASSERT(vo_va[i] == game_va[i] && g_buf[i] == game_va[i]);
    int a = 0;
    for (int i = 0; i < g_ml_n; i++) a += g_ml[i].n;
    ASSERT(a == g_ml_add);
}
static int32_t game_alloc(size_t len, long *p) { return sceKernelAllocateDirectMemory_hook(0, (long)g_sim_dm_total, len, 0x200000, 0, p); }

static void test_growth(void)
{
    /* the owner's case: started at 60 Hz with one buffer, 16 MB free; then 120 Hz, x3, x4 */
    start(1, ONE, 16);
    uint64_t first = g_buf[15];
    ASSERT(play(31) == 1 && g_nmid == 1 && vo_regs == 0);           /* 60 Hz, x2: nothing is taken */
    g_out_hz = 120;
    ASSERT(play(1) == 1 && g_nmid == 1 && vo_regs == 0 && dm_free() == 16u << 20);   /* x2 at 120 Hz: nothing either */
    g_cfg.fg_mult = 3;
    ASSERT(play(1) == 2 && g_nmid == 2 && g_mbase == 14 && vo_regs == 1 && g_ml_row == OPT_ML_NONE);
    ok();
    ASSERT(g_buf[15] == first && CV_PRE_BUDGET_BYTES() == g_pre_size && ml_bytes() == 0x800000u);
    ASSERT(strstr(g_said, "registered as slot 2") && strstr(g_said, "2 generated-frame buffer(s) from index 14"));
    g_cfg.fg_mult = 4;
    ASSERT(play(1) == 3 && g_nmid == 3 && g_mbase == 13 && vo_regs == 2 && dm_free() == 0);
    ok();
    ASSERT(g_buf[15] == first && ml_bytes() == 0x1000000u);
    uint64_t s0 = vo_shown[13], s1 = vo_shown[14], s2 = vo_shown[15];
    play(2);
    ASSERT(vo_shown[13] - s0 > 50 && vo_shown[14] - s1 > 50 && vo_shown[15] - s2 > 50);
    /* back to x2 and 60 Hz: kept for half a minute, and used by the ring */
    g_cfg.fg_mult = 2; g_out_hz = 60;
    ASSERT(play(25) == 1 && g_nmid == 3 && vo_unregs == 0);
    ok();
    /* both at once, in one block */
    start(1, ONE, 16);
    play(31);
    g_out_hz = 120; g_cfg.fg_mult = 4;
    ASSERT(play(1) == 3 && g_nmid == 3 && vo_regs == 1 && vo_s[2].n == 2 && vo_s[2].start == 13);
    ok();
    /* Auto: the slot planner, least recently shown buffer first */
    start(1, ONE, 64);
    play(1);
    g_slotplan = 4; g_cfg.fg_mult = FG_MULT_AUTO; g_out_hz = 120;
    ASSERT(play(2) == 3 && g_nmid == 3 && g_mid_lru.n == 3u);
    ok();
    /* from x2 to x4 by way of x3 in the menu: one step, one VideoOut group */
    start(1, ONE, 64);
    play(1);
    g_out_hz = 120; g_cfg.fg_mult = 3;
    for (int i = 0; i < 12; i++) { io(); frame(); }
    ASSERT(vo_regs == 0 && g_ml_row == OPT_ML_WAIT);
    g_cfg.fg_mult = 4;
    ASSERT(play(1) == 3 && vo_regs == 1 && vo_s[2].n == 2);
    /* a start with two (100 Hz): the third one below them; the budget counts the buffers of the start only */
    start(2, ONE, 64);
    play(1);
    g_out_hz = 120; g_cfg.fg_mult = 4;
    ASSERT(play(1) == 3 && g_nmid == 3 && g_mbase == 13 && g_ml_add == 1 && CV_PRE_BUDGET_BYTES() == g_pre_size / 2);
    ok();
    /* in the middle of a pair: built, not sent yet, when the memory arrives and when the pair is in the flip queue */
    start(1, ONE, 64);
    play(1);
    g_out_hz = 120; g_cfg.fg_mult = 4;
    while (g_ml_step != 1) { if (F.on) { frame_send(); world(33333); } frame_build(); io(); }
    ASSERT(g_nmid == 1 && F.n == 1);
    ASSERT(frame_send() == 1 && g_nmid == 1 && vo_qn == 2);         /* that pair goes out with the old buffer */
    ASSERT(frame() == 0 || g_nmid == 3);
    ASSERT(g_nmid == 3 && play(1) == 3);
    ok();
}

static void test_memory(void)
{
    /* not quiet yet: 8 MB stay free, so x4 gets one more buffer (x3); after 30 s without a request the rest */
    start(1, ONE, 16);
    g_out_hz = 120; g_cfg.fg_mult = 4;
    ASSERT(play(5) == 2 && g_nmid == 2 && dm_free() == 8u << 20 && g_ml_row == OPT_ML_WAIT);
    ok();
    long p;
    ASSERT(game_alloc(0x10000, &p) == 0);                            /* the game asks: 30 s from here */
    ASSERT(play(20) == 2 && g_nmid == 2);
    raw_sceKernelReleaseDirectMemory(p, 0x10000);
    ASSERT(play(15) == 3 && g_nmid == 3);
    /* no room at all */
    start(1, ONE, 6);
    g_out_hz = 120; g_cfg.fg_mult = 3;
    ASSERT(play(40) == 1 && g_nmid == 1 && g_ml_row == OPT_ML_NOMEM && vo_regs == 0 && dm_free() == 6u << 20);
    ASSERT(strstr(g_said, "no memory for more"));
    /* room for one: x4 runs as x3 and says so; Auto needs all three and takes none */
    start(1, ONE, 8);
    g_out_hz = 120; g_cfg.fg_mult = 4;
    ASSERT(play(40) == 2 && g_nmid == 2 && g_ml_row == OPT_ML_NOMEM);
    ok();
    start(1, ONE, 8);
    g_out_hz = 120; g_cfg.fg_mult = FG_MULT_AUTO; g_slotplan = 4;
    ASSERT(play(40) == 1 && g_nmid == 1 && g_ml_row == OPT_ML_NOMEM && dm_free() == 8u << 20);
    /* without the planner Auto asks for buffers when it wants more than x2, and runs with the one there is room for */
    start(1, ONE, 8);
    g_out_hz = 120; g_cfg.fg_mult = FG_MULT_AUTO; g_am.mult = g_am_most = 2u;
    ASSERT(play(5) == 1 && g_ml_row == OPT_ML_NONE && dm_free() == 8u << 20);
    g_am.mult = g_am_most = 4u;
    ASSERT(play(40) == 2 && g_nmid == 2 && g_ml_row == OPT_ML_NOMEM);
    ok();
    /* the allocation itself fails although the size looked free */
    start(1, ONE, 64);
    play(1); g_out_hz = 120; g_cfg.fg_mult = 3; g_sim_alloc_fail = 1; g_sim_flex_avail = 64u << 20;   /* a scan-out never goes to FlexibleMemory */
    while (g_sim_alloc_fail) { io(); world(100000); }
    ASSERT(g_ml_step == 0 && g_ml_row == OPT_ML_WAIT && g_nmid == 1);
    ASSERT(play(4) == 2);
}

static void test_refused(void)
{
    static const int32_t rc[3] = { (int32_t)0x80290013, (int32_t)0x80290010, (int32_t)0x8029000F };
    for (int k = 0; k < 3; k++) {
        start(1, ONE, 64);
        play(1);
        int blocks = dm_blocks();
        g_out_hz = 120; g_cfg.fg_mult = 4; vo_refuse = rc[k];
        ASSERT(play(3) == 1 && g_nmid == 1 && g_mbase == 15 && vo_regs == 1);   /* asked once, not every frame */
        ASSERT(g_ml_row == OPT_ML_RESTART && dm_blocks() == blocks && dm_free() == 64u << 20 && ml_bytes() == 0);
        ok();
    }
    /* refused, and the game asks before the io thread has freed the memory */
    long p;
    start(1, ONE, 16);
    play(31); g_out_hz = 120; g_cfg.fg_mult = 4; vo_refuse = rc[0];
    while (g_ml_step != 1) { io(); world(100000); }
    frame();
    ASSERT(g_ml_step == 2 && game_alloc(0x1000000, &p) == 0 && !g_mem_hibernating && g_nmid == 1); ok();
    /* two of four buffers are copies: only a start knows how to share them out */
    start(4, ONE, 64); g_nmid = 2; g_out_hz = 120; g_cfg.fg_mult = 4; play(3);
    ASSERT(g_nmid == 2 && vo_regs == 0 && g_ml_row == OPT_ML_RESTART);
    /* the game uses the indices below ours; ours in the game's own group; the start already has three */
    start(1, ONE, 64); g_game_idx_hi = 15; g_out_hz = 120; g_cfg.fg_mult = 3; play(3);
    ASSERT(g_nmid == 1 && vo_regs == 0 && dm_free() == 64u << 20);
    start(1, ONE, 64); g_buf[14] = 0xB00000000ull; g_out_hz = 120; g_cfg.fg_mult = 3; play(3);   /* another plane of the game */
    ASSERT(g_nmid == 1 && vo_regs == 0 && g_buf[14] == 0xB00000000ull);
    start(1, ONE, 64); g_ext_attr_slot = -1; g_out_hz = 120; g_cfg.fg_mult = 3; play(3);
    ASSERT(g_nmid == 1 && vo_regs == 0 && g_ml_row == OPT_ML_RESTART);
    g_ml_asked = 3; play(1); ASSERT(g_ml_row == OPT_ML_NONE);   /* this start was made for them: a restart gets no more, the row must not ask for one */
    start(4, ONE, 64); g_out_hz = 120; g_cfg.fg_mult = 4;
    ASSERT(play(3) == 3 && vo_regs == 0 && g_ml_row == OPT_ML_NONE);
}

static void grown(void)                              /* x4 with both steps taken, nothing left free */
{
    start(1, ONE, 16);
    play(31); g_out_hz = 120; g_cfg.fg_mult = 3; play(1); g_cfg.fg_mult = 4;
    ASSERT(play(1) == 3 && g_nmid == 3 && dm_free() == 0 && g_ml_n == 2);
}
static int t2_at, t2_n;
static void t2(uint32_t us) { (void)us; if (++t2_n == t2_at) { if (F.on) (void)frame_send(); } }   /* the flip thread goes on meanwhile */
static void t2_play(uint32_t us) { (void)us; if (++t2_n % 66 == 0) { frame_build(); (void)frame_send(); } }

static void t2_fast(uint32_t us) { (void)us; while (vo_qn < 3) vo_flip(g_flips++ % 3u, T); }
static void t2_unlock(uint32_t us) { (void)us; if (++t2_n == 60) g_ml_lock = 0; }

static void test_valve(void)
{
    long p = 0;
    /* the game wants all of it, on the thread that flips: every pending flip runs out first */
    grown();
    frame_build(); ASSERT(frame_send() == 3 && vo_qn >= 4);
    ASSERT(game_alloc(0x1000000, &p) == 0 && vo_unreg_in_use == 0);
    ASSERT(g_nmid == 1 && g_mbase == 15 && g_ml_n == 0 && ml_bytes() == 0 && dm_free() == 0 && g_mem_hibernating);
    ok();
    ASSERT(strstr(g_said, "2 of 2 added block(s) given back"));
    ASSERT(run(170) == 0 && run(20) == 1);                           /* native while the gate is closed, then x2 */
    ASSERT(play(2) == 1 && g_ml_row == OPT_ML_GAME);
    raw_sceKernelReleaseDirectMemory(p, 0x1000000);
    ASSERT(play(40) == 1 && g_nmid == 1);                            /* not again within a minute */
    ASSERT(play(40) == 3 && g_nmid == 3);
    ok();
    ASSERT(game_alloc(0x800000, &p) == 0 && g_nmid == 1);
    raw_sceKernelReleaseDirectMemory(p, 0x800000);
    ASSERT(play(120) == 1 && g_nmid == 1 && g_ml_row == OPT_ML_GAME);   /* the game needs it: not a third time */
    /* the flip thread sits in the pacer with a pair built on the added buffers, and goes on at any moment of the wait */
    for (int at = 1; at <= 60; at += 7) {
        grown();
        frame_build(); ASSERT(F.n == 3);
        t2_at = at; t2_n = 0; g_sim_usleep_cb = t2;
        ASSERT(game_alloc(0x1000000, &p) == 0 && g_nmid == 1 && vo_unreg_in_use == 0);
        g_sim_usleep_cb = NULL;
        ASSERT(!F.on && !cv_pending_seq);
        ok();
        ASSERT(run(190) == 1);                                       /* the canvas is not left waiting for a frame nobody sent */
    }
    /* another thread keeps flipping: the queue never empties, the count tells that ours are through */
    grown();
    frame_build(); frame_send(); g_sim_usleep_cb = t2_fast;
    ASSERT(game_alloc(0x1000000, &p) == 0 && g_nmid == 1 && vo_unreg_in_use == 0 && vo_qn >= 3);
    g_sim_usleep_cb = NULL; ok();
    /* the label is there, the flips behind it are not ready yet, and the buffer of the start comes first */
    grown();
    world(200000);
    vo_flip(15, T + 600); vo_flip(13, T + 600); vo_flip(14, T + 600); vo_flip(0, T + 600); g_sim_usleep_cb = t2_fast;
    ASSERT(game_alloc(0x1000000, &p) == 0 && g_nmid == 1 && vo_unreg_in_use == 0);
    g_sim_usleep_cb = NULL; ok();
    /* one of ours is on the screen and nothing follows: not even asked for */
    grown();
    world(200000); vo_cur = 13;
    ASSERT(game_alloc(0x1000000, &p) != 0 && g_nmid == 1 && vo_unregs == 0 && vo_va[13] && dm_free() == 0);
    grown();
    t2_n = 0; g_sim_usleep_cb = t2_play;
    ASSERT(game_alloc(0x1000000, &p) == 0 && g_nmid == 1 && vo_unreg_in_use == 0);
    g_sim_usleep_cb = NULL; ok();
    /* the pair is being sent right now */
    grown();
    g_fg_submitting = 1;
    ASSERT(game_alloc(0x1000000, &p) != 0 && g_nmid == 3 && vo_unregs == 0);
    ok();
    g_fg_submitting = 0;
    ASSERT(game_alloc(0x1000000, &p) == 0 && g_nmid == 1);
    ok();
    /* the screen does not move: nothing is freed, the game waits four times at most, and the memory goes back when the screen moves */
    grown();
    frame_build(); frame_send(); vo_stuck = 1;
    uint64_t t = T;
    ASSERT(game_alloc(0x1000000, &p) != 0 && T - t > 100000 && T - t < 300000 && g_nmid == 1 && dm_free() == 0 && vo_unregs == 0);
    t = T;
    for (int i = 0; i < 20; i++) { ASSERT(game_alloc(0x1000000, &p) != 0); io(); }
    ASSERT(T - t < 3 * 200000 && dm_free() == 0 && vo_unregs == 0);   /* three more wait, then the requests only look */
    t = T;
    for (int i = 0; i < 20; i++) ASSERT(game_alloc(0x1000000, &p) != 0);
    ASSERT(T == t);
    vo_stuck = 0; world(100000); io();
    ASSERT(dm_free() == 16u << 20 && g_ml_n == 0 && vo_unreg_in_use == 0 && strstr(g_said, "all added blocks freed")); ok();
    ASSERT(run(200) == 1);
    /* VideoOut refuses for a while (busy), then for longer on the older block: the newer one goes, the older one later */
    grown();
    vo_busy_slot = 3; vo_busy_left = 2;
    ASSERT(game_alloc(0x1000000, &p) == 0 && g_nmid == 1); ok();
    grown();
    vo_busy_slot = 2; vo_busy_left = 1000;
    ASSERT(game_alloc(0x800000, &p) == 0 && g_nmid == 1 && g_ml_n == 1 && g_mbase == 15 && ml_bytes() == 0x800000u && vo_va[14]);
    ASSERT(run(200) == 1 && g_ml_n == 1);
    vo_busy_left = 0; io();
    ASSERT(g_ml_n == 0 && ml_bytes() == 0); ok();
    /* taken but not registered yet: handed over without closing the gate */
    start(1, ONE, 16);
    play(31); g_out_hz = 120; g_cfg.fg_mult = 4;
    while (g_ml_step != 1) { io(); world(100000); }
    ASSERT(dm_free() == 0 && game_alloc(0x1000000, &p) == 0 && !g_mem_hibernating && g_ml_step == 0 && ml_bytes() == 0);
    ASSERT(frame() == 1); ok();
    /* one block in use and the next one just taken: the game gets both */
    start(1, ONE, 16);
    play(31); g_out_hz = 120; g_cfg.fg_mult = 3; play(1); g_cfg.fg_mult = 4;
    while (g_ml_step != 1) { io(); world(100000); }
    ASSERT(g_ml_n == 1 && game_alloc(0x1000000, &p) == 0 && g_nmid == 1 && ml_bytes() == 0); ok();
    /* the io thread is taking the memory at this moment: the game waits for it instead of failing */
    grown();
    g_ml_lock = 1; t2_n = 0; g_sim_usleep_cb = t2_unlock;
    ASSERT(game_alloc(0x1000000, &p) == 0 && g_nmid == 1 && !g_ml_lock); ok();
    g_sim_usleep_cb = NULL;
    /* our own failing allocation never takes them */
    grown();
    own_alloc_inc();
    ASSERT(game_alloc(0x800000, &p) != 0 && g_nmid == 3);
    own_alloc_dec();
    /* the dev flag asks from the io thread */
    grown();
    g_ml_back_at = g_flips + 30;
    ASSERT(play(1) == 3 && play(1) == 0 && g_nmid == 1 && g_ml_back_at == 0); ok();
}

static void test_registers_again(void)
{
    void *g[13];
    for (int i = 0; i < 13; i++) g[i] = (void *)(uintptr_t)(0xA00000000ull + (uint64_t)i * 0x800000u);
    /* the same three buffers again after a drop: all of ours stay, in order */
    grown();
    world(100000); vo_cur = -1;
    ASSERT(sceVideoOutUnregisterBuffers(1, 0) == 0);
    for (int i = 0; i < 3; i++) game_va[i] = (uint64_t)(uintptr_t)g[i];
    ASSERT(sceVideoOutRegisterBuffers_hook(1, 0, g, 3, &at1080) == 0);
    ASSERT(g_nmid == 3 && g_mbase == 13); ok();
    ASSERT(run(5) == 3);
    /* more buffers at 3..13: the added index is in the way and goes first; the one of the start stays */
    grown();
    ASSERT(sceVideoOutRegisterBuffers_hook(1, 3, g, 11, &at1080) >= 0);
    ASSERT(g_nmid == 1 && g_mbase == 15 && g_ml_n == 0 && g_mbuf_state == 1 && g_buf[15] == vo_va[15] && vo_va[13] == (uint64_t)(uintptr_t)g[10]);
    ASSERT(run(200) == 1);
    /* a second group in another format: ours are registered again as one group with it */
    VoAttr hdr = at1080; hdr.format = 0x88000000u;
    void *was[3] = { (void *)(uintptr_t)game_va[0], (void *)(uintptr_t)game_va[1], (void *)(uintptr_t)game_va[2] };
    grown();
    for (int i = 0; i < 3; i++) was[i] = (void *)(uintptr_t)game_va[i];
    world(100000); vo_cur = -1;
    ASSERT(sceVideoOutUnregisterBuffers(1, 0) == 0 && sceVideoOutRegisterBuffers_hook(1, 0, was, 3, &at1080) == 0 && g_nmid == 3);
    ASSERT(sceVideoOutRegisterBuffers_hook(1, 3, g, 2, &hdr) >= 0);
    ASSERT(g_nmid == 1 && g_ml_n == 0 && vo_va[15] == g_buf[15] && !vo_va[14] && !vo_va[13] && vo_s[vo_of[15]].at.format == 0x88000000u);
    ASSERT(vo_s[vo_of[15]].n == 1 && g_ext_attr.format == 0x88000000u);
    /* the same with a slot to spare: the format alone makes ours go first */
    start(1, ONE, 64);
    play(1); g_out_hz = 120; g_cfg.fg_mult = 4; ASSERT(play(1) == 3 && g_ml_n == 1);
    for (int i = 0; i < 3; i++) was[i] = (void *)(uintptr_t)game_va[i];
    world(100000); vo_cur = -1;
    ASSERT(sceVideoOutUnregisterBuffers(1, 0) == 0 && sceVideoOutRegisterBuffers_hook(1, 0, was, 3, &at1080) == 0 && g_nmid == 3);
    ASSERT(sceVideoOutRegisterBuffers_hook(1, 3, g, 2, &hdr) >= 0);
    ASSERT(g_nmid == 1 && g_ml_n == 0 && vo_va[15] == g_buf[15] && vo_s[vo_of[15]].at.format == 0x88000000u);
    /* HDR switched on in the game: its first group comes again in the other format. Ours follow it, the added ones go; back again too */
    start(1, ONE, 64);
    play(1); g_out_hz = 120; g_cfg.fg_mult = 4; ASSERT(play(1) == 3 && g_ml_n == 1);
    for (int i = 0; i < 3; i++) was[i] = (void *)(uintptr_t)game_va[i];
    for (int k = 0; k < 2; k++) {
        const VoAttr *to = k ? &at1080 : &hdr;
        world(100000); vo_cur = -1;
        ASSERT(sceVideoOutUnregisterBuffers(1, 0) == 0 && sceVideoOutRegisterBuffers_hook(1, 0, was, 3, to) == 0);
        ASSERT(g_mbuf_state == 1 && g_nmid == 1 && g_ml_n == 0 && vo_va[15] == g_buf[15] && vo_s[vo_of[15]].at.format == to->format && g_ext_attr.format == to->format);
        ASSERT(vo_s[vo_of[15]].at.width == 1920u && vo_s[vo_of[15]].n == 1);
    }
    /* memory taken and not registered yet when the game takes those indices: never registered over them */
    start(1, ONE, 64);
    play(1); g_out_hz = 120; g_cfg.fg_mult = 4;
    while (g_ml_step != 1) { io(); world(100000); }
    ASSERT(sceVideoOutRegisterBuffers_hook(1, 3, g, 11, &at1080) >= 0);
    g_ngame = 3;
    ASSERT(play(3) == 1 && g_nmid == 1 && g_mbase == 15 && dm_free() == 64u << 20);
}

static int tidx_of(uint64_t a) { uint32_t t[8]; make_t_ex(t, a, 1920, 1080, 1920, 10u, 1); return (int)((t[3] >> 20) & 31u); }
static void test_scan_kinds(void)
{
    /* linear scan-out of ours beside a tiled game: every added buffer is linear, the game's and the memory behind not */
    start(1, 0x7f8000, 64);
    g_scan_lin = 1; g_scan_lin_lo = g_buf[15]; g_scan_lin_hi = g_buf[15] + 0x7f8000u;
    play(1); g_out_hz = 120; g_cfg.fg_mult = 3; play(1); g_cfg.fg_mult = 4;
    ASSERT(play(1) == 3);
    for (int i = 13; i < 16; i++) ASSERT(tidx_of(g_buf[i]) == 8 && tidx_of(g_buf[i] + g_ext_one - 256) == 8);
    ASSERT(tidx_of(game_va[0]) == 10 && tidx_of(g_buf[13] + g_ext_one) == 10);
    uint64_t was = g_buf[13], was2 = g_buf[14];
    ml_make_room("test");
    ASSERT(g_nmid == 1 && tidx_of(was) == 10 && tidx_of(was2) == 10 && tidx_of(g_buf[15]) == 8);
    /* tiled: no range at all */
    start(1, ONE, 64); play(1); g_out_hz = 120; g_cfg.fg_mult = 4;
    ASSERT(play(1) == 3 && tidx_of(g_buf[13]) == 10 && !g_scan_lin_add[0][1]);
    /* a game that renders 1280x720 or 1440x810 behind our 1080p set, and a 720p scan-out of ours: size and attributes
       are those of the buffers of the start, whatever the game's say now */
    static const uint32_t W[3] = { 1280, 1440, 1280 }, H[3] = { 720, 810, 720 };
    for (int k = 0; k < 3; k++) {
        size_t one = k == 2 ? 0x384000u + 0x4000u : 0x7f8000u;
        start(1, one, 64);
        g_bw = W[k]; g_bh = H[k]; g_attr.width = W[k]; g_attr.height = H[k];
        if (k == 2) { g_ext_attr.width = 1280; g_ext_attr.height = 720; g_ext_attr.pitchInPixel = 1280; }
        play(1); g_out_hz = 120; g_cfg.fg_mult = 4;
        ASSERT(play(1) == 3);
        VoAttr *a = &vo_s[vo_of[13]].at;
        ASSERT(a->width == g_ext_attr.width && a->height == g_ext_attr.height && a->pitchInPixel == g_ext_attr.pitchInPixel);
        ASSERT(g_buf[14] - g_buf[13] == one && ml_bytes() == ((2 * one + 0x1FFFFFu) & ~(size_t)0x1FFFFFu));
        ok();
        g_bw = 1920; g_bh = 1080;
    }
}

/* ml_want asks for exactly what fg_eff_mult_now and slotplan_on then use, in every setting */
static void test_want(void)
{
    static const int hz[3] = { 60, 100, 120 }, lock[4] = { 0, 20, 30, 60 };
    start(1, ONE, 0);
    int n = 0;
    for (int c = 0; c < 3 * 4 * 4 * 128; c++) {
        int b = c >> 0;
        g_out_hz = hz[b % 3]; b /= 3;
        g_cfg.fg_mult = 2 + b % 4; b /= 4;
        g_cfg.fps_lock = lock[b % 4]; b /= 4;
        g_canvas_mode = b & 1; g_cfg.framegen = b >> 1 & 1; g_fg_off = b >> 2 & 1; g_slotplan = b >> 3 & 1 ? 4 : 0;
        g_hfr_60_regime = b >> 4 & 1; cv_gov_nm_cap = b >> 5 & 1; g_auto_route = b >> 6 & 1;
        g_am.mult = g_am_most = 2u + (uint32_t)n % 3u;                /* multiplier Auto without the planner: what it wants */
        int w = ml_want(), used;
        g_nmid = 3;
        used = slotplan_on() ? 3 : (int)fg_eff_mult_now() - 1;
        ASSERT((w ? w : 1) == used);
        if (w) { g_nmid = w; ASSERT((slotplan_on() ? 3 : (int)fg_eff_mult_now() - 1) == w); }
        t_free60 = 1;                                                 /* FREE60: at 60 Hz a second one, as one may be on screen while the next is made */
        ASSERT(ml_want() == (g_out_hz >= 100 ? w : g_canvas_mode && g_cfg.framegen && !g_fg_off && (!g_cfg.fps_lock || g_cfg.fps_lock > 30) ? 2 : 0));
        t_free60 = 0;
        n++;
    }
    ASSERT(n > 900);
}

static void test_row(void)
{
    OptState s;
    memset(&s, 0, sizeof(s));
    s.framegen = 1; s.canvas_mode = 1; s.started = 1; s.fg_path = 1; s.mode8 = 1; s.out_hz = 120; s.target_hz = 120; s.eff_mult = 2; s.slotplan = 4;
    static const int M[3] = { 3, 4, FG_MULT_AUTO };
    for (int m = 0; m < 3; m++)
        for (s.nmid = 1; s.nmid < (M[m] == 3 ? 2 : 3); s.nmid++)
            for (s.ml = 0; s.ml <= OPT_ML_GAME; s.ml++) {
                s.fg_mult = M[m]; s.eff_mult = s.nmid == 2 && m == 1 ? 3 : 2;
                OptStat o = opt_mult(&s);
                ASSERT(strlen(o.why) > 4 && strlen(o.why) <= 38);      /* was 26: the row's name no longer stands in front (opt_row_detail) */
                const char *run = s.eff_mult == 3 ? "x3" : "x2";
                if (s.ml == OPT_ML_WAIT) ASSERT(o.st == OPT_READY);
                else ASSERT(o.st == OPT_LIMITED);
                ASSERT(!strncmp(o.why, run, 2));                       /* every one of them says what runs */
                if (s.ml == OPT_ML_RESTART) ASSERT(strstr(o.why, "restart"));
            }
    s.fg_mult = 4; s.nmid = 3; s.eff_mult = 4; s.ml = 0;
    ASSERT(opt_mult(&s).st == OPT_ACTIVE);
}

static void test_flag(void)
{
    start(1, ONE, 64);
    f_text = "600 900"; ml_flag_read();
    ASSERT(g_ml_at == 600u && g_ml_back_at == 900u);
    g_out_hz = 120; g_cfg.fg_mult = 4;
    ASSERT(play(12) == 1 && g_flips < 600u && g_nmid == 1);
    ASSERT(play(3) == 3);
    ASSERT(play(10) == 0 && g_nmid == 1);
    ASSERT(play(70) == 3);                                           /* a minute later again */
    f_text = "250"; g_ml_at = g_ml_back_at = 0; ml_flag_read();
    ASSERT(g_ml_at == 250u && g_ml_back_at == 0);
    f_text = 0; g_ml_at = 0; ml_flag_read();
    ASSERT(g_ml_at == 0);
}

/* two threads of the game run out of memory together: the memory is free, so both are served */
static long p_other;
static void other_alloc(void) { ASSERT(game_alloc(0x800000, &p_other) == 0); }
static void other_leaves(uint32_t us) { (void)us; if (++t2_n == 300) { g_sim_usleep_cb = NULL; g_ml_lock = 0; other_alloc(); } }
static void other_enters(void) { g_ml_lock = 1; t2_n = 0; g_sim_usleep_cb = other_leaves; }
static void test_two_threads(void)
{
    long p;
    grown();                                         /* the other one is through before this one looks */
    g_sim_refused_cb = other_alloc;
    ASSERT(game_alloc(0x800000, &p) == 0 && g_nmid == 1); ok();
    grown();                                         /* the other one is still at it, for 150 ms */
    g_sim_refused_cb = other_enters;
    ASSERT(game_alloc(0x800000, &p) == 0 && g_nmid == 1); ok();
}
/* the io thread is taking the first block: the kernel has given it the memory, nothing is written down yet */
static MlBlock io_b;
static void io_has_it(uint32_t us) { (void)us; if (++t2_n == 40) { g_ml[0] = io_b; g_ml_step = 1; g_ml_lock = 0; } }
static void test_first_block(void)
{
    long p;
    start(1, ONE, 16);
    memset(&io_b, 0, sizeof(io_b)); io_b.sz = 0x1000000u; io_b.n = 2; io_b.slot = io_b.handle = -1;
    own_alloc_inc();
    io_b.va = alloc_dm_range(0, (long)g_sim_dm_total, io_b.sz, 0x200000u, 3, &io_b.phys);
    own_alloc_dec();
    ASSERT(io_b.va && dm_free() == 0);
    g_ml_lock = 1; t2_n = 0; g_sim_usleep_cb = io_has_it;
    ASSERT(game_alloc(0x1000000, &p) == 0 && ml_bytes() == 0 && !g_mem_hibernating); ok();
    g_sim_usleep_cb = NULL;
}
static void test_slots(void)
{
    /* all four VideoOut slots are in use: the game's next group gets one of ours */
    void *g[2] = { (void *)(uintptr_t)0xA00000000ull, (void *)(uintptr_t)0xA00800000ull };
    VoAttr aux = at1080; aux.width = 1280; aux.height = 720; aux.pitchInPixel = 1280;
    for (int k = 0; k < 2; k++) {
        grown();
        frame_build(); (void)frame_send();
        ASSERT(sceVideoOutRegisterBuffers_hook(1, 3, g, 2, k ? &aux : &at1080) >= 0);
        ASSERT(vo_va[3] && vo_va[4] && g_nmid == 1 && g_mbase == 15 && vo_unreg_in_use == 0);
        ASSERT(run(200) == 1);
    }
}
static void test_no_help(void)
{
    long p, q;
    /* requests our blocks cannot serve: too large, another range, an alignment that leaves no room */
    grown();
    ASSERT(game_alloc(0x20000000, &p) != 0 && g_nmid == 3 && !g_mem_hibernating && vo_unregs == 0);
    ASSERT(sceKernelAllocateDirectMemory_hook(0, 0x1800000, 0x800000, 0x200000, 0, &p) != 0 && g_nmid == 3 && !g_mem_hibernating);
    ASSERT(sceKernelAllocateDirectMemory_hook(0x200000, (long)g_sim_dm_total, 0x800000, 0x40000000, 0, &p) != 0 && g_nmid == 3 && !g_mem_hibernating);
    g_sim_flex_avail = 64u << 20;                    /* the other range again, with enough FlexibleMemory for an arena shave */
    (void)sceKernelAllocateDirectMemory_hook(0, 0x1800000, 0x800000, 0x200000, 0, &p);
    ASSERT(g_nmid == 3 && !g_mem_hibernating && vo_unregs == 0);
    ok();
    ASSERT(run(3) == 3);
    /* a range behind our block */
    start(1, ONE, 32);
    play(1); g_out_hz = 120; g_cfg.fg_mult = 3; ASSERT(play(1) == 2);
    q = g_ml[0].phys + 0x800000;
    ASSERT(raw_sceKernelAllocateDirectMemory(q, q + 0x800000, 0x800000, 0x200000, 0, &p) == 0);
    ASSERT(sceKernelAllocateDirectMemory_hook(q, (long)g_sim_dm_total, 0x1400000, 0x200000, 0, &p) != 0 && g_nmid == 2 && !g_mem_hibernating);
    /* 8 MB free, our 8, 24 free: 40 in one piece once ours are back, though the largest free piece is 24 */
    start(1, ONE, 32);
    play(1); g_out_hz = 120; g_cfg.fg_mult = 3;
    ASSERT(play(1) == 2 && dm_avail(0x200000u) == 0x1800000u);
    q = g_ml[0].phys - 0x800000;
    ASSERT(raw_sceKernelReleaseDirectMemory(q, 0x800000) == 0);
    ASSERT(game_alloc(0x2800000, &p) == 0 && p == q && g_nmid == 1); ok();
}
static void test_game_releases(void)
{
    /* a release of the game that runs over ours: only its own part goes */
    grown();
    int lo = g_ml[0].phys < g_ml[1].phys ? 0 : 1;
    long at = g_ml[lo].phys;
    ASSERT(sceKernelReleaseDirectMemory_hook(at, 0x800000) == 0 && dm_free() == 0);
    ASSERT(sceKernelReleaseDirectMemory_hook(g_ml[!lo].phys, 0x800000) == 0 && dm_free() == 0);
    ASSERT(sceKernelReleaseDirectMemory_hook(at - 0x400000, 0x1000000) == 0 && dm_free() == 0x400000u);
    ASSERT(run(3) == 3); ok();
}
static void test_close(void)
{
    /* the game closes VideoOut with a pair on the GPU: the memory goes once the GPU is through, no group is asked for */
    grown();
    frame_build(); (void)frame_send();
    ASSERT(sceVideoOutClose_hook(1) == 0);
    ASSERT(g_ml_n == 0 && ml_bytes() == 0 && dm_free() == 16u << 20 && vo_unregs == 0 && g_nmid == 1);
    /* the GPU never gets through: ours stay ours, and the game's new groups in our old slots are left alone */
    grown();
    frame_build(); (void)frame_send(); gpu_t = T + 100000000ull;
    ASSERT(sceVideoOutClose_hook(1) == 0 && dm_free() == 0);
    vo_closed = 0;
    for (int i = 0; i < 4; i++) { void *a = (void *)(uintptr_t)(0xA00000000ull + (uint64_t)i * 0x800000u); ASSERT(raw_sceVideoOutRegisterBuffers(1, i, &a, 1, &at1080) == i); }
    for (int i = 0; i < 50; i++) { io(); world(100000); }
    ASSERT(vo_unregs == 0 && dm_free() == 0);
    gpu_t = T;
    for (int i = 0; i < 50; i++) { io(); world(100000); }
    ASSERT(vo_unregs == 0 && dm_free() == 16u << 20 && g_ml_n == 0);
}
/* the game takes the buffers back while the thread that flips waits for room in the queue (up to 100 ms) */
static void take_in_wait(void) { long p; g_in_fifo_wait = NULL; ASSERT(game_alloc(0x1000000, &p) == 0); }
/* that thread stands still with its buffers chosen, nothing built yet, while another one flips: they leave and are freed */
static void gone_before_build(void)
{
    g_before_build = NULL;
    g_cfg.fg_mult = 2; g_ml_step = ML_LEAVE;
    ml_flip(1);
    for (int i = 0; i < 40; i++) { world(100000); io(); }
}
static void test_stale_pair(void)
{
    grown();
    g_in_fifo_wait = take_in_wait;
    ASSERT(frame() == 0 && g_nmid == 1); ok();       /* frame_build stops at two equal buffers in one pair */
    grown();
    g_before_build = gone_before_build;
    frame_build();
    ASSERT(g_nmid == 1 && g_ml_n == 0 && dm_free() == 16u << 20 && !F.built && !cv_pending_seq);
    ASSERT(frame_send() == 0 && run(5) == 1); ok();
}
static void leaves_soon(uint32_t us) { (void)us; if (++t2_n == 3) fg_submit_leave(); }
static void moves_soon(uint32_t us) { (void)us; if (++t2_n == 40) vo_stuck = 0; }
static void other_frees(uint32_t us) { (void)us; if (++t2_n == 790) { ml_put_away(300); } }
static void test_no_false_refusal(void)
{
    long p;
    /* a submit that once took longer than the valve waits: the next one is waited for again */
    grown();
    ASSERT(fg_submit_try_enter(1, 0) == 1 && game_alloc(0x1000000, &p) != 0 && g_nmid == 3);
    fg_submit_leave();
    g_mem_hibernating = 0;
    ASSERT(fg_submit_try_enter(1, 0) == 1);
    t2_n = 0; g_sim_usleep_cb = leaves_soon;
    ASSERT(game_alloc(0x1000000, &p) == 0 && g_nmid == 1); ok();
    /* the first request waited in vain, the screen moves 20 ms after the second one came */
    grown();
    frame_build(); frame_send(); vo_stuck = 1;
    ASSERT(game_alloc(0x1000000, &p) != 0);
    t2_n = 0; g_sim_usleep_cb = moves_soon;
    ASSERT(game_alloc(0x1000000, &p) == 0 && vo_unreg_in_use == 0); ok();
    /* the lock stays taken for longer than anybody waits, but the memory was freed meanwhile */
    grown();
    g_ml_lock = 1; ml_leave(0); t2_n = 0; g_sim_usleep_cb = other_frees;
    ASSERT(game_alloc(0x1000000, &p) == 0 && g_ml_lock);   /* and it is still the other one's */
    g_sim_usleep_cb = NULL; g_ml_lock = 0;
}
static void test_counted_once(void)
{
    /* one block in use, the next one just taken, one shortage: x4 comes back after a minute */
    long p;
    start(1, ONE, 16);
    play(31); g_out_hz = 120; g_cfg.fg_mult = 3; play(1); g_cfg.fg_mult = 4;
    while (g_ml_step != 1) { io(); world(100000); }
    ASSERT(g_ml_n == 1 && game_alloc(0x1000000, &p) == 0 && g_nmid == 1);
    raw_sceKernelReleaseDirectMemory(p, 0x1000000);
    ASSERT(play(70) == 3); ok();
}
static void test_idle(void)
{
    /* x4, then the rate goes back: half a minute later the memory is the game's again, and no frame of FG is lost for it */
    grown();
    g_cfg.fg_mult = 2; g_out_hz = 60;
    for (int i = 0; i < 36 * 30; i++) { io(); ASSERT(frame() == 1); }
    ASSERT(g_nmid == 1 && g_ml_n == 0 && dm_free() == 16u << 20 && vo_unreg_in_use == 0 && g_ml_backs == 0 && !g_mem_hibernating); ok();
    g_cfg.fg_mult = 4; g_out_hz = 120;                /* and x4 is there again as fast as the first time */
    ASSERT(play(1) == 3 && g_nmid == 3); ok();
    /* back within the half minute: nothing was touched */
    g_cfg.fg_mult = 2; ASSERT(play(20) == 1);
    int u = vo_unregs;
    g_cfg.fg_mult = 4; ASSERT(play(1) == 3 && vo_unregs == u);
    g_cfg.fg_mult = 3; ASSERT(play(40) == 2 && g_nmid == 3 && vo_unregs == u);   /* x3 with three: kept */
    /* a second thread of the game flips while the first one has a pair in its hands */
    grown();
    g_cfg.fg_mult = 2;
    for (;;) { io(); if (g_ml_step == ML_LEAVE) break; frame(); }
    F.on = 1; F.built = 1; F.n = 1; F.mids[0] = 13; F.idx = 0; F.seq = ++g_flips;   /* buffers chosen, not built yet */
    ml_flip(1);
    ASSERT(g_ml_step == ML_OUT && g_nmid == 1);
    for (int i = 0; i < 5; i++) { io(); world(100000); }
    cv_pending_seq = F.seq;
    ASSERT(frame_send() == 1);                       /* 13 is still registered */
    world(33333);
    ASSERT(play(4) == 1 && g_ml_n == 0 && vo_unreg_in_use == 0 && dm_free() == 16u << 20); ok();
    /* the game asks while they are on the way out */
    long p;
    grown();
    g_cfg.fg_mult = 2;
    while (g_ml_step != ML_OUT) { io(); frame(); }
    frame_build(); (void)frame_send();
    ASSERT(game_alloc(0x1000000, &p) == 0 && vo_unreg_in_use == 0 && g_ml_backs == 0); ok();
    /* ours dropped altogether: the buffers of the start are all that is left in the tables */
    grown();
    uint64_t first = g_buf[15];
    g_mbuf_state = -1; g_mbase = 16; g_nmid = 0;
    for (int i = 0; i < 40; i++) { io(); world(100000); }
    ASSERT(g_ml_n == 0 && dm_free() == 16u << 20 && g_ext_nm == 1 && (uint64_t)(uintptr_t)g_ext_va[0] == first && g_ml_add == 0 && g_mbase == 16 && g_nmid == 0);
}
static void test_submit_failed(void)
{
    /* a refused submit: its label never comes. The game waits a bounded time; ours leave when a later frame got through */
    long p;
    grown();
    world(200000);
    g_last_seq = 77777;                              /* either label holds them */
    ASSERT(game_alloc(0x1000000, &p) != 0 && vo_unregs == 0);
    grown();
    world(200000);
    cv_pending_seq = 77777;
    uint64_t t = T;
    ASSERT(game_alloc(0x1000000, &p) != 0 && T - t < 300000 && vo_unregs == 0);
    t = T;
    for (int i = 0; i < 100; i++) ASSERT(game_alloc(0x1000000, &p) != 0);
    ASSERT(T - t < 3 * 200000 && dm_free() == 0);
    /* meanwhile the game registers its buffers again and a group in another format: ours of the start alone go with it */
    void *g[2] = { (void *)(uintptr_t)0xA00000000ull, (void *)(uintptr_t)0xA00800000ull }, *was[3];
    VoAttr hdr = at1080; hdr.format = 0x88000000u;
    for (int i = 0; i < 3; i++) was[i] = (void *)(uintptr_t)game_va[i];
    vo_cur = -1;
    ASSERT(sceVideoOutUnregisterBuffers(1, 0) == 0 && sceVideoOutRegisterBuffers_hook(1, 0, was, 3, &at1080) == 0 && g_nmid == 1 && vo_va[13]);
    ASSERT(sceVideoOutUnregisterBuffers(1, 3) == 0);  /* room for its group: our newest one is gone from VideoOut's side */
    g_ml_n = 1; ml_free(&g_ml[1]);
    ASSERT(sceVideoOutRegisterBuffers_hook(1, 3, g, 2, &hdr) >= 0 && g_mbuf_state == 1);
    ASSERT(vo_va[15] == g_buf[15] && vo_s[vo_of[15]].n == 1 && vo_s[vo_of[15]].at.format == 0x88000000u && vo_va[14]);
    cv_pending_seq = 0; g_last_seq = gpu_label;       /* the canvas tried again */
    io(); world(100000); io();
    ASSERT(g_ml_n == 0 && ml_bytes() == 0 && dm_free() == 16u << 20 && vo_unreg_in_use == 0);
}
static void test_busy_once(void)
{
    /* VideoOut is busy when the group is registered: asked again, not given up */
    start(1, ONE, 64);
    play(1); g_out_hz = 120; g_cfg.fg_mult = 4; vo_refuse = (int32_t)0x80290009;
    ASSERT(play(2) == 1 && vo_regs == 1);
    vo_refuse = 0;
    ASSERT(play(4) == 3 && vo_regs == 2); ok();
    start(1, ONE, 64);                               /* but not for ever */
    play(1); g_out_hz = 120; g_cfg.fg_mult = 4; vo_refuse = (int32_t)0x80290009;
    ASSERT(play(60) == 1 && vo_regs == 5 && g_ml_row == OPT_ML_RESTART && dm_free() == 64u << 20); ok();
}

int main(void)
{
    test_want(); test_row();
    test_two_threads(); test_first_block(); test_slots(); test_no_help(); test_game_releases(); test_close(); test_stale_pair(); test_no_false_refusal(); test_counted_once(); test_busy_once(); test_idle(); test_submit_failed();
    test_growth(); test_memory(); test_refused(); test_valve(); test_registers_again(); test_scan_kinds(); test_flag();
    printf("test_mids_live: PASS\n");
    return 0;
}
"""


def main():
    P = parts()
    hdr = re.search(r"#define VCFG_MIDS_LIVE 1[^\n]*\n(?:static [^\n]*g_ml_[^\n]*\n)+", MAIN).group(0)
    budget = re.search(r"#define CV_PRE_BUDGET_BYTES\(\)[^\n]*\n", MAIN).group(0)
    opt = (SRC / "opt_status.h").read_text(encoding="utf-8")
    hooks = sub(lv.HOOKS_DECLS, "static uint64_t sceKernelGetProcessTime(void) { return 0; }", "static uint64_t sceKernelGetProcessTime(void) { return T; }")
    text = (
        "#define memcpy __builtin_memcpy\n"
        + sub(harness(), "#define ASSERT(cond)", hdr + "extern char *strstr(const char *, const char *);\nextern size_t strlen(const char *);\n"
              "extern unsigned long strtoul(const char *, char **, int);\n#define ASSERT(cond)")
        + "static int g_canvas_mode = 1, g_is_neo;\nstatic unsigned g_t_dfmt = 10;\n"
        + "static int g_valve_flex_work;\n"
        + "#define CV_C2 0\nstatic int cv_busy, cv_need_cold; static uint32_t cv_pending_seq, cv_dt_seen[2]; static volatile uint32_t *cv_label;\n"
        + "static int cv_two_on; static uint32_t cv_next_seq; static volatile uint32_t *cv_next_label, cv_want_idle;\n"
        + fn(LIVE, "static int canvas_release_blocked(void)\n{")
        + re.sub(r"#ifdef CV_OTABLE.*?#endif\n", "", re.sub(r"#if CV_C2.*?#endif\n", "", fn(LIVE, "static void canvas_invalidate(void)\n{"), flags=re.S), flags=re.S)
        + "#define CV_RETRY_MAX 3u\nstatic int cv_fault; static uint32_t cv_retries; static uint64_t cv_fault_t;\n"
        + "static uint64_t sceKernelGetProcessTime(void);\n"
        + fn(LIVE, "static void canvas_submit_error(int32_t status)\n{")
        + "static void canvas_forget_pool(void) {}\n"
        + lv.SIDE_STUBS.replace("static int32_t raw_sceVideoOutSubmitFlip(int32_t h, int32_t idx, uint32_t mode, int64_t arg);\n", "")
        + "#define CV_POOL_BYTES 0u\n#define CV_CTL_BYTES 0u\n#define CV_LIMIT (37u << 20)\n"
        + lv.LIVE_TENBIT + hooks + lv.HOOKS_VMAP + lv.MAIN_MID1080 + lv.MAIN_ALLOC_PART1 + lv.HOOKS_CORE + lv.HOOKS_VQUERY + lv.MAIN_ALLOC_PART2
        + P["safe"] + "static int g_t6_bit_override = -1;\n#define GNM_T6_ALT_TILE_MODE_NEO (1u << 9)\n" + P["lin"]
        + "\n#undef snprintf\n#define snprintf _snprintf\n#define _INC_STDIO\n"
        + PACE[PACE.index("// ---- the player's FPS lock ----"):PACE.index("// One frame under the lock")] + re.sub(r"#include [^\n]*\n|#pragma once\n", "", opt)
        + GLUE + P["lru"] + "static MidLru g_mid_lru;\n" + budget
        + "static volatile int g_slotplan; static volatile uint32_t g_sp_mult = 2u;\n"
        + re.sub(r"#include [^\n]*\n|#pragma once\n", "", (SRC / "auto_mult.h").read_text(encoding="utf-8")) + "static AutoMult g_am; static volatile uint32_t g_am_most = 2u;\n"
        + "static int player_lock(void) { return g_cfg.fps_lock > 0 ? g_cfg.fps_lock : 60; }\n"
        + "static int t_free60; static int free60_may(void) { return t_free60 && g_canvas_mode && player_lock() > 30; }\n"
        + "static int free60_frame(int32_t h, uint32_t seq, uint32_t dt, uint32_t *w) { (void)h; (void)seq; (void)dt; (void)w; return -1; }\n"
        + fn(MAIN, "static int slotplan_on(void)\n{") + fn(MAIN, "static uint32_t fg_eff_mult_now(void)\n{")
        + fn(MAIN, "static uint32_t slotplan_mid(uint32_t j)\n{") + fn(MAIN, "static void slotplan_built(const uint32_t *mids_i, uint32_t n)\n{")
        + "static const char *f_text;\n#define LOG_DIR \"/x\"\n"
        + "static int sceKernelOpen(const char *p, int a, int b) { (void)a; (void)b; return f_text && strstr(p, \"mids_live\") ? 3 : -1; }\n"
        + "static long sceKernelRead(int fd, void *b, size_t n) { (void)fd; size_t k = strlen(f_text); if (k > n) k = n; memcpy(b, f_text, k); return (long)k; }\n"
        + "static int sceKernelClose(int fd) { (void)fd; return 0; }\n"
        + "#define VCFG_DEV_REMOTE 1\n" + ML + "#undef VCFG_DEV_REMOTE\n" + HOOK_STUBS + fn(MAIN, "static void ours_leave(int32_t handle)") + P["hook"] + sub(sub(TESTS, "@RING@", P["ring"]), "@GUARD@", P["guard"])
    )
    out = ROOT / "build" / "tests"
    out.mkdir(parents=True, exist_ok=True)
    c, bc = out / "test_mids_live.c", out / "test_mids_live.bc"
    c.write_text(lv.host_text(text), encoding="utf-8")
    llvm = pathlib.Path(lv.cfg["llvm_bin"])
    subprocess.run([str(llvm / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O1", "-w", "-Werror=implicit-function-declaration",
                    "-fno-builtin", "-emit-llvm", "-c", str(c), "-o", str(bc)], check=True)
    subprocess.run([str(llvm / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], check=True, timeout=300)

    # the places in main.c the harness does not compile: once per frame before the gate, both hooks, both refusals
    gnm = MAIN[MAIN.index("static int32_t flip_inner_ex("):]
    vout = MAIN[MAIN.index("int32_t sceVideoOutSubmitFlip_hook("):]
    for hook, call in ((gnm, "ml_flip((int32_t)handle);"), (vout, "ml_flip(handle);")):
        assert hook.index("og2_tick(") < hook.index(call) < hook.index("on_sub_hibernation_gate(") < hook.index("fg_eff_mult_now()")
        gate = hook.index("|| !fg_submit_try_enter(can_fg8, hib_skip)) {")   # or no place in the flip queue: the same way out
        assert gate < hook.index("if (cv_built) canvas_submit_error(0);") < hook.index("return ", gate)
    assert MAIN.count("if (nm_out > n_ring) nm_out = n_ring;") == 2 and MAIN.count("if (g_buf[mids_i[m]] != mids_va[m]) { canvas_submit_error(0); n = 0u; }") == 2
    assert MAIN.count("ml_flip(") == 2 and MAIN.count("ml_io_tick(") == 1
    assert len(re.findall(r"if \(g_canvas_mode && g_ml_at\) want = 1;", MAIN)) == 1


if __name__ == "__main__":
    main()
