// gv.c - game motion vectors for mode 8 (see gv.h, docs/VELOCITY_RU.md).
// Threads: the game's submit thread calls gv_rewrite / gv_emit_* / gv_fill_table / gv_frame_end (no file I/O, no
// waiting, bounded work); the plugin's IO thread calls gv_io_tick (calibration, profile, logs, dumps).
// The IO thread hands decisions to the submit thread through a double-buffered config (cfg_publish / cfg_read).
#include <Common.h>
#include <stdio.h>
#include <string.h>
#include "gv.h"
#include "pm4scan.h"
#include "vnotify.h"   // on-screen notifications: queued here, sent by main.c io_thread
#include "scanlog.h"   // scan log: queued here, written by main.c io_thread
#include "profile.h"   // one-run game profile: entry lists here (game thread), copies on the IO thread
#include "evpack.h"    // evidence pack once per title and build (gvevpack.h): the state machine + writer interface
#include "../../overlay/vcfg_build.h"
#include "gvcal.h"
#include "gvwide.h"
#include "camcb.h"
#include "title_families.h"   // regional families: flag lists, profiles
// gvfit (REPORT_GVCAL): the units of an unconfirmed gv_wide target from a regression on the canvas check cells. On in
// the plugin; host harnesses that take pieces of gv.c define GV_FIT themselves (tools/tests/test_gvfit.py) or run
// without it (the walk exactly as before)
#if !defined(GV_FIT) && defined(__PS4__)
#define GV_FIT 1
#endif
#if GV_FIT
#include "gvfit.h"
#endif
// camfit: gvcam's camera matrix judged by a fit of its predicted flow against the canvas own flow (camfit.h). On in the
// plugin; host harnesses that take pieces of gv.c keep the eval_grid judge unless they define GV_CAMFIT
#if !defined(GV_CAMFIT) && defined(__PS4__)
#define GV_CAMFIT 1
#endif
#if GV_CAMFIT
#include "camfit.h"
#endif
#if GV_FIT && !defined(GV_VPROBE) && defined(__PS4__)
#define GV_VPROBE 1    // gvprobe.h: the candidates measured together (inert without the flag file); a harness that wants it defines it as well
#endif
#include "probe_guard.h"   // dev self-test hook (vcfg_probe_selftest_submit, no-op outside VCFG_DEV_REMOTE)

void lg(const char *fmt, ...) __attribute__((format(printf, 1, 2)));   // main.c (queued, IO thread writes)
static int g_gv_neo = 0;

#define GV_DIR      "/data/bb_probe"
#define GV_PROF_DIR GV_DIR "/profiles"
#define PKT3(op, nbody, st) (0xC0000000u | (((uint32_t)(nbody) - 1u) << 16) | ((uint32_t)(op) << 8) | ((uint32_t)(st) << 1))

// ---- memory ----
// GVW (WC_GARLIC, GPU only): captured buffers on our 480 x 270 grid of 4x4 display-pixel cells
#define GVW_G     0x000000u     // 480*270 x {centre xy, outlier xy} float = 0x1FA400
#define GVW_Z     0x1FC000u     // 480*270 x {min, max} float = 0xFD200
#define GVW_SZ    0x300000u
// GVO (WB_ONION, CPU + GPU): command fragments, tables, labels, statistics, calibration snapshot
#define GVO_SNAP  0x000000u     // 8160 x 40 bytes = 0x4FB00
#define GVO_FRAG  0x050000u     // ring of GV_NRING command fragments, 0x400 bytes each
#define GVO_CTAB  0x058000u     // ring of capture tables, 0x80 bytes each
#define GVO_CSTAT 0x059000u     // ring of capture statistics, 16 bytes each
#define GVO_CLBL  0x059200u     // ring of labels {drain, done}, 16 bytes each
#define GVO_GSTAT 0x059400u     // gv8 statistics per flip slot (4 x 16 bytes)
#define GVO_SNAPL 0x059480u     // snapshot label (u64)
#define GVO_TS    0x059500u     // GPU timestamps per flip slot (4 x 4 x u64)
#define GVO_SZ    0x060000u
#define GV_NRING  32
#define CELLS_W 480
#define CELLS_H 270

// gflags (table +0x1C0 dword 0), shared with gv8.ll / warp8g.ll
#define GVF_VALID 1u
#define GVF_APPLY 2u
#define GVF_DEPTH 4u
#define GVF_ZREV  8u
#define GVF_WARP  16u
#define GVF_SNAP  32u
#define GVF_SENT  64u
#define GVF_JIT   128u
#define GVF_ANCHOR 256u     // merged build: warp8g anchor penalty (letter 'a')
#define GVF_SWAPXY 512u     // X/Y velocity channels swapped in the game buffer

static uint8_t *g_gvw = NULL, *g_gvo = NULL, *g_gpu_ = NULL;
static uint32_t g_off_gvc8 = 0;
uint32_t gv_off_gv8 = 0, gv_off_warp8g = 0;
static uint32_t g_off_gvz8 = 0;
uint32_t gv_rsrc_gv8[2], gv_rsrc_gvc8[2], gv_rsrc_warp8g[2];
static volatile int g_armed = 0, g_live = 0;   // g_live: started AND the shaders are in place (gpu_init runs after gv_start)
static volatile uint32_t g_letters = 0;
static uint32_t g_abkind[5], g_abdw = 0, g_abdw_all = 0;   /* walk abort reasons: 1 time 2 size 3 bad packet 4 unreadable */
static uint64_t g_disp[8]; static int g_ndisp = 0;
static uint32_t g_dw = 1920, g_dh = 1080;
static char g_title[16] = "UNKNOWN", g_appver[8] = "";

#define GVO(off) (g_gvo + (off))
#define GVA(ptr) ((uint64_t)(uintptr_t)(ptr))

// ---------------------------------------------------------------------------------------------------------------
// configuration published by the IO thread, read once per frame by the submit thread
typedef struct {
    uint32_t ver;
    int vel_on;                      // track + capture a velocity candidate
    pm4_desc_t vd; uint32_t vord, swz;
    pm4_desc_t vcap, zcap;           // merged build: descriptors for the capture T# (tile / pitch from the game's T#)
    int cap_fixed; uint64_t vfix; uint32_t vfw, vfh;   // end-of-frame copy at a fixed address (no tracking)
    uint64_t vscan_addr; uint32_t vscan_w, vscan_h;    // non-aliased scan base address fallback for huge-DCB games
    int depth_on; pm4_desc_t zd; uint64_t zaddr; uint32_t zw, zh; int zrev;
    uint32_t zord;                   // depth probe: ordinal of the depth target among same-descriptor targets (tracker)
    int apply, warp, sent, jitter, swap_xy;
    float ax, ay, bx, by; uint32_t sx, sy;
    uint32_t cal_w, cal_h; int drs_scale;
    uint32_t biasg, biasz;
    float vax, vay, vbx, vby;        // merged build: decode of the 'z' view (calibrated a, b, or a robust normalisation)
} gv_cfg_t;
static gv_cfg_t g_cfgs[2];
static volatile uint32_t g_cfg_i = 0, g_cfg_ver = 0;
static void cfg_publish(gv_cfg_t *c)
{
    uint32_t n = g_cfg_i ^ 1u;
    c->ver = ++g_cfg_ver;
    g_cfgs[n] = *c;
    __atomic_store_n(&g_cfg_i, n, __ATOMIC_RELEASE);
}
static void cfg_read(gv_cfg_t *o)
{
    for (int k = 0; k < 3; k++) {
        uint32_t i = __atomic_load_n(&g_cfg_i, __ATOMIC_ACQUIRE);
        *o = g_cfgs[i];
        if (__atomic_load_n(&g_cfg_i, __ATOMIC_ACQUIRE) == i && o->ver == g_cfgs[i].ver) return;
    }
}

// ---------------------------------------------------------------------------------------------------------------
// CPU-readable / GPU-readable checks (sceKernelVirtualQuery + sceKernelQueryMemoryProtection, cached for one frame)
#define PROT_CPU_READ 0x01
#define PROT_GPU_READ 0x10
#define MEM_WB_ONION  0x100
// gvwalk: NP11 scan 1 walked 17065 dw in 4814 us (~280 ns per dword): the walk tries every pointer-looking pair of user
// data as a descriptor table, an unmapped one cost a system call each time and was cached as 4 bytes only, so the
// 64-entry round-robin cache thrashed. Now: VQ_FIND_NEXT (flags 1) also returns the gap up to the next mapping, cached
// as one negative range; 128 entries; counters for the scan line (calls, queries, gaps, us inside the queries).
#define GV_MC_MAX     128u
#define GV_VQ_FIND_NEXT 1
typedef struct { uintptr_t s, e; int32_t prot; } mrange_t;
// one cache per caller thread (review of ea0e445: one shared cache was written by the walk under g_lock and by the
// canvas target checks without it; a torn entry could read a large gap as readable): g_mcw - the walk and everything
// else under g_lock (frame_begin resets it), g_mcc - gv_zfg_target / gv_mvfg_target / mvw_target (canvas build, reset
// per check). Nothing else touches the entries.
typedef struct { mrange_t e[GV_MC_MAX]; uint32_t n; } mcache_t;
static mcache_t g_mcw, g_mcc;
static uint32_t g_mq = 0, g_mq_fail = 0;
static uint32_t g_mc_calls = 0, g_mq_gap = 0; static uint64_t g_mq_us = 0;   // all threads, approximate
static int mem_okc(mcache_t *c, uintptr_t a, size_t n, int32_t need)
{
    uintptr_t e = a + n;
    g_mc_calls++;
    if (!a || !n || a < 0x100000u || e < a || e > (1ull << 47)) return 0;
    uintptr_t cur = a;
    for (int guard = 0; guard < 32 && cur < e; guard++) {
        int hit = 0;
        for (uint32_t i = 0; i < c->n && i < GV_MC_MAX; i++)
            if (cur >= c->e[i].s && cur < c->e[i].e) {
                if ((c->e[i].prot & need) != need) return 0;
                cur = c->e[i].e; hit = 1; break;
            }
        if (hit) continue;
        void *s = NULL, *en = NULL; int32_t prot = 0;
        g_mq++;
        OrbisKernelVirtualQueryInfo vq;
        memset(&vq, 0, sizeof(vq));
        uint64_t tq = sceKernelGetProcessTime();
        int vr = sceKernelVirtualQuery((const void *)cur, GV_VQ_FIND_NEXT, &vq, sizeof(vq));
        g_mq_us += sceKernelGetProcessTime() - tq;
        if (vr == 0 && (uintptr_t)vq.unk01 > cur && (uintptr_t)vq.unk01 < (1ull << 47)) {
            // not mapped: the gap up to the next mapping is one negative range (garbage pointers of user data).
            // PS4 mappings are 16 KB (0x4000) page-aligned, so cur's own 16 KB page is guaranteed unmapped; only issue
            // a second query if the nearest cached range below (lb) sits below cur's 16 KB page start.
            uintptr_t p0 = cur & ~(uintptr_t)0x3FFFu;
            uintptr_t lo = p0 > 0x100000u ? p0 : 0x100000u, lb = 0x100000u;
            for (uint32_t i = 0; i < c->n && i < GV_MC_MAX; i++) if (c->e[i].e <= cur && c->e[i].e > lb) lb = c->e[i].e;
            if (lb >= lo && lb < cur) {
                lo = lb;
            } else if (lb < lo) {
                OrbisKernelVirtualQueryInfo v2;
                memset(&v2, 0, sizeof(v2));
                g_mq++;
                tq = sceKernelGetProcessTime();
                if (sceKernelVirtualQuery((const void *)lb, GV_VQ_FIND_NEXT, &v2, sizeof(v2)) == 0 && v2.unk01 == vq.unk01)
                    lo = lb;
                g_mq_us += sceKernelGetProcessTime() - tq;
            }
            c->e[c->n % GV_MC_MAX] = (mrange_t){ lo, (uintptr_t)vq.unk01, 0 };
            c->n++;
            g_mq_gap++;
            return 0;
        }
        if (vr == 0 && (uintptr_t)vq.unk01 <= cur && (uintptr_t)vq.unk02 > cur) {
            s = vq.unk01;
            en = vq.unk02;
            // Trust vq.unk04 directly: a committed guard page has isCommitted==1 and unk04==0 (PROT_NONE),
            // whereas sceKernelQueryMemoryProtection can return the parent arena's 0x33 protection.
            // Reject CPU-only 'anon:' pages lacking PROT_GPU_READ (e.g. CUSA44732 volatile CPU thread heaps).
            prot = (vq.isCommitted &&
                    !(!vq.isDirectMemory && !vq.isFlexibleMemory &&
                      strncmp(vq.name, "anon:", 5) == 0 && !(vq.unk04 & PROT_GPU_READ)))
                   ? (int32_t)vq.unk04 : 0;
#if defined(__PS4__) || defined(__OPENORBIS__) || defined(GV_VQ_HAS_MEMTYPE)
            if (prot && (!vq.isDirectMemory || vq.unk05 == 0)) prot |= 0x100 /*MEM_WB_ONION*/;
#else
            if (prot && !vq.isDirectMemory) prot |= 0x100 /*MEM_WB_ONION*/;
#endif
        } else if ((tq = sceKernelGetProcessTime(), vr = sceKernelQueryMemoryProtection((void *)cur, &s, &en, &prot),
                    g_mq_us += sceKernelGetProcessTime() - tq, vr != 0) ||
                   (uintptr_t)s > cur || (uintptr_t)en <= cur) {
            // Cache negative dword at cur so repeated checks of the same unmapped pointer do not repeat syscalls. A gap is
            // cached only up to a mapping VQ_FIND_NEXT reported (above); an error says nothing about what follows
            c->e[c->n % GV_MC_MAX] = (mrange_t){ cur, cur + 4u, 0 };
            c->n++;
            g_mq_fail++;
            return 0;
        }
        c->e[c->n % GV_MC_MAX] = (mrange_t){ (uintptr_t)s, (uintptr_t)en, prot };
        c->n++;
        if ((prot & need) != need) return 0;
        cur = (uintptr_t)en;
    }
    return cur >= e;
}
// the walk and the other checks of the submit thread (gv_rewrite / frame_begin / gv_frame_end: under g_lock)
static int mem_ok(uintptr_t a, size_t n, int32_t need) { return mem_okc(&g_mcw, a, n, need); }
// the canvas target checks (gv_zfg_target / gv_mvfg_target / mvw_target): their own cache, emptied for each check
static int mem_ok_canvas(uintptr_t a, size_t n, int32_t need) { g_mcc.n = 0; return mem_okc(&g_mcc, a, n, need); }
static int pm4_readable(const void *p, size_t n, void *u) { (void)u; return mem_ok((uintptr_t)p, n, PROT_CPU_READ); }
// crash2: the walker's uncached check before a descriptor-table read (own cache, emptied for each check; submit /
// flip thread under g_lock, as g_mcw)
static mcache_t g_mcf;
static int pm4_readable_fresh(const void *p, size_t n, void *u) { (void)u; g_mcf.n = 0; return mem_okc(&g_mcf, (uintptr_t)p, n, PROT_CPU_READ); }
// crashfix (CUSA29533): the end of the readable region holding p, from the walk's cache (pm4_readable just filled it
// for this table; no system query). 0: not cached / not readable (no clamp; readable_fresh still checks the span)
// 7a: readable_table_dwords (pm4scan.c) calls this again at the returned end to join adjacent readable ranges
static uintptr_t pm4_region_end(const void *p, void *u)
{
    (void)u;
    uintptr_t a = (uintptr_t)p;
    for (uint32_t i = 0; i < g_mcw.n && i < GV_MC_MAX; i++)
        if (a >= g_mcw.e[i].s && a < g_mcw.e[i].e) return (g_mcw.e[i].prot & PROT_CPU_READ) ? g_mcw.e[i].e : 0;
    return 0;
}
static mcache_t g_mcp;   // profile copies (IO thread)
static int prof_rd(const void *p, size_t n) { g_mcp.n = 0; return mem_okc(&g_mcp, (uintptr_t)p, n, PROT_CPU_READ); }
const char *gv_appver(void) { return g_appver; }
static uint64_t pm4_clock(void *u) { (void)u; return sceKernelGetProcessTime(); }

// ---------------------------------------------------------------------------------------------------------------
// submit-thread state of the current frame
static struct {
    pm4_frame_t pf;
    gv_cfg_t cfg;
    int begun, mode, incomplete;
    int vcaptured, vcap_slot; uint64_t vaddr; uint32_t vw, vh;
    int val, nval, val_slot[4];      // validation frame: stats-only copies after the entries that wrote the target
    int eof_vslot, eof_zslot, eof_hslot;
    uint32_t gflags, nfrag;
    uint32_t snap_seq;
    // statistics (read by the IO thread for the log, approximate)
    uint32_t frames, walked, cap_splice, cap_split, cap_eof, cap_fixed, not_written, uncuttable, aborted, contended;
    uint32_t walk_us_sum, walk_us_max, walk_n, wd_hits;
    uint64_t last_addr; uint32_t addr_same;
    uint32_t gs_valid, gs_agree, gs_used, gs_n;
    uint64_t gpu_cap, gpu_gv, gpu_n;
    int wd_track_off, wd_gpu;
    uint32_t fast_entry, fast_sz, fast_end_idx, fast_dw0, fast_dw_end;
    // scan frame (PM4_FULL alone): the submit calls' entries, walked at the flip (gvp_blind fix A, see gv_rewrite)
    pm4_defer_t dq; int dq_off; uint32_t deferred;
    // resumable scan walk (gvwalk): a scan frame that hits its budget continues on later frames, see gv_frame_end
    pm4_resume_t rs;
    uint32_t scan_pieces, scan_us_sum, scan_us_max;
    uint32_t m0_calls, m0_q, m0_gap; uint64_t m0_us;   // mem_ok counters at the start of this frame (scan cost line)
} R;
static volatile uint32_t g_lock = 0;
// ---- gvp late: diagnostics of the deferred scan walk (gvp_blind D). On every scan frame (until the quotas are full)
// the first top-level entry of the first deferred submit call is copied (at most GV_LATE_DW dwords, static buffers,
// no stack) at the submit and again at the flip, before the deferred walk: dwords changed, top-level IB calls and
// draws then and now, the whole walk's result. Reported: the first GV_LATE_N game frames (the deferred walk saw > 16
// draws; menu / loading frames are skipped, NP4: the first 3 scans were the menu, 0 IBs in both copies) and, after
// the first game frame, GV_LATE_ZERO frames whose walk saw 0 IBs (for comparison). The IO thread logs "GVP late: ..."
// and writes scan_raw_<n>.txt (packet decode of both copies, n = 0 .. GV_LATE_N + GV_LATE_ZERO - 1). Submit thread:
// state 0 -> 1 (submit copy) -> 2 (flip copy + walk result, kept) or 0 (not kept); IO thread: 2 -> 0.
#define GV_LATE_DW 1024u
#define GV_LATE_N  3u
#define GV_LATE_ZERO 2u
static struct {
    volatile int state;
    uint32_t n, n_game, n_zero;                  // reports made in this run: all, game frames, 0-IB frames (submit thread)
    int game;                                    // the report being made is a game frame
    const uint32_t *p; uint32_t ndw, cmp;        // the entry, its dwords, dwords copied / compared
    uint64_t t_sub, t_flip;
    uint32_t changed, ibs_s, ibs_f, draws_s, draws_f, walk_ibs, walk_draws, walk_dw, walk_us, badpkt, bad_hdr, abort;
    uint32_t sub[GV_LATE_DW], flip[GV_LATE_DW];
} g_late;

static void late_submit(void *const dcb[], const uint32_t *dcbSz)
{
    if (__atomic_load_n(&g_late.state, __ATOMIC_ACQUIRE) != 0 || R.dq.calls != 1u) return;
    if (g_late.n_game >= GV_LATE_N && g_late.n_zero >= GV_LATE_ZERO) return;   // all reports made
    uint32_t sz = dcbSz[0];
    if (!dcb[0] || (sz & 3u) || !sz || sz > (16u << 20)) return;
    uint32_t cmp = sz / 4u < GV_LATE_DW ? sz / 4u : GV_LATE_DW;
    if (((uintptr_t)dcb[0] & 3u) || !pm4_readable(dcb[0], (size_t)cmp * 4u, NULL)) return;
    g_late.p = (const uint32_t *)dcb[0]; g_late.ndw = sz / 4u; g_late.cmp = cmp;
    if (!vcfg_probe_copy(g_late.sub, dcb[0], (size_t)cmp * 4u)) return;   // game page gone between mem_ok and read: state stays 0
    g_late.t_sub = sceKernelGetProcessTime();
    g_late.t_flip = 0;
    g_late.state = 1;
}
static void late_flip(void)
{
    if (g_late.state != 1) return;
    if (!pm4_readable(g_late.p, (size_t)g_late.cmp * 4u, NULL)) { g_late.state = 0; return; }
    if (!vcfg_probe_copy(g_late.flip, g_late.p, (size_t)g_late.cmp * 4u)) { g_late.state = 0; return; }
    g_late.t_flip = sceKernelGetProcessTime();
    uint32_t ch = 0;
    for (uint32_t i = 0; i < g_late.cmp; i++) ch += g_late.sub[i] != g_late.flip[i];
    g_late.changed = ch;
    pm4_top_count(g_late.sub, g_late.cmp, &g_late.ibs_s, &g_late.draws_s);
    pm4_top_count(g_late.flip, g_late.cmp, &g_late.ibs_f, &g_late.draws_f);
}
static void late_after(void)
{
    if (g_late.state != 1 || !g_late.t_flip) return;
    g_late.walk_ibs = R.pf.ibs; g_late.walk_draws = R.pf.draws; g_late.walk_dw = R.pf.dwords; g_late.walk_us = R.pf.us;
    g_late.badpkt = R.pf.badpkt; g_late.bad_hdr = R.pf.bad_hdr; g_late.abort = (uint32_t)R.pf.abort;
    int game = R.pf.draws > 16u;
    int keep = game ? g_late.n_game < GV_LATE_N : (g_late.n_game > 0 && R.pf.ibs == 0 && g_late.n_zero < GV_LATE_ZERO);
    if (!keep) { g_late.state = 0; return; }
    if (game) g_late.n_game++; else g_late.n_zero++;
    g_late.game = game;
    g_late.n++;
    __atomic_store_n(&g_late.state, 2, __ATOMIC_RELEASE);
}

static const char *late_op_name(uint32_t op)
{
    switch (op) {
    case 0x10: return "NOP"; case 0x12: return "CLEAR_STATE"; case 0x15: return "DISPATCH_DIRECT";
    case 0x16: return "DISPATCH_INDIRECT"; case 0x22: return "COND_EXEC"; case 0x24: return "DRAW_INDIRECT";
    case 0x25: return "DRAW_INDEX_INDIRECT"; case 0x26: return "INDEX_BASE"; case 0x27: return "DRAW_INDEX_2";
    case 0x28: return "CONTEXT_CONTROL"; case 0x2A: return "INDEX_TYPE"; case 0x2C: return "DRAW_INDIRECT_MULTI";
    case 0x2D: return "DRAW_INDEX_AUTO"; case 0x2E: return "DRAW_INDEX_IMMD"; case 0x2F: return "NUM_INSTANCES";
    case 0x30: return "DRAW_INDEX_MULTI_AUTO"; case 0x33: return "INDIRECT_BUFFER_CONST"; case 0x35: return "DRAW_INDEX_OFFSET_2";
    case 0x37: return "WRITE_DATA"; case 0x38: return "DRAW_INDEX_INDIRECT_MULTI"; case 0x3C: return "WAIT_REG_MEM";
    case 0x3F: return "INDIRECT_BUFFER"; case 0x40: return "COPY_DATA"; case 0x42: return "PFP_SYNC_ME";
    case 0x43: return "SURFACE_SYNC"; case 0x46: return "EVENT_WRITE"; case 0x47: return "EVENT_WRITE_EOP";
    case 0x48: return "EVENT_WRITE_EOS"; case 0x49: return "RELEASE_MEM"; case 0x50: return "DMA_DATA";
    case 0x58: return "ACQUIRE_MEM"; case 0x59: return "REWIND"; case 0x5F: return "LOAD_SH_REG";
    case 0x60: return "LOAD_CONFIG_REG"; case 0x61: return "LOAD_CONTEXT_REG"; case 0x63: return "LOAD_SH_REG_INDEX"; case 0x68: return "SET_CONFIG_REG";
    case 0x69: return "SET_CONTEXT_REG"; case 0x73: return "SET_CONTEXT_REG_INDIRECT"; case 0x76: return "SET_SH_REG";
    case 0x77: return "SET_SH_REG_OFFSET"; case 0x79: return "SET_UCONFIG_REG"; case 0x83: return "INCREMENT_DE_COUNTER";
    case 0x84: return "WAIT_ON_CE_COUNTER"; case 0x86: return "WAIT_ON_DE_COUNTER_DIFF"; case 0x9C: return "DRAW_INDIRECT_COUNT_MULTI";
    case 0x9D: return "DRAW_INDEX_INDIRECT_COUNT_MULTI";
    default: return "?";
    }
}
// one packet at p (avail dwords left) -> text; returns its length in dwords (>= 1, <= avail)
static uint32_t late_decode(const uint32_t *p, uint32_t avail, char *o, size_t n)
{
    uint32_t h = p[0], type = h >> 30, cnt = ((h >> 16) & 0x3FFFu) + 2u, op = (h >> 8) & 0xFFu;
    if (type == 2) { snprintf(o, n, "type2 filler"); return 1; }
    if (type == 1) { snprintf(o, n, "type1 (does not exist on GCN)"); return 1; }
    if (type == 0) {
        snprintf(o, n, "type0 reg 0x%04x x%u%s", h & 0xFFFFu, cnt - 1u, cnt > avail ? " RUNS PAST THE BUFFER" : "");
        return cnt > avail ? avail : cnt;
    }
    if (op == 0x10 && cnt == 0x3FFFu + 2u) { snprintf(o, n, "NOP (1 dword)"); return 1; }
    if (cnt > avail) {
        snprintf(o, n, "%s (op 0x%02x) %u dw: RUNS PAST THE BUFFER (%u dw left)", late_op_name(op), op, cnt, avail);
        return avail;
    }
    const uint32_t *b = p + 1;
    uint32_t nb = cnt - 1u;
    switch (op) {
    case 0x3F: case 0x33:
        if (nb >= 3) {
            snprintf(o, n, "%s %u dw: ib %010llx size %u dw%s", late_op_name(op), cnt,
                     (unsigned long long)((uint64_t)(b[0] & ~3u) | ((uint64_t)(b[1] & 0xFFFFu) << 32)), b[2] & 0xFFFFFu,
                     ((b[2] >> 20) & 1u) ? " CHAIN" : "");
            return cnt;
        }
        break;
    case 0x3C:
        if (nb >= 6) {
            snprintf(o, n, "WAIT_REG_MEM %u dw: func %u %s %s addr %010llx ref %08x mask %08x poll %u", cnt, b[0] & 7u,
                     ((b[0] >> 4) & 1u) ? "memory" : "register", ((b[0] >> 8) & 1u) ? "pfp" : "me",
                     (unsigned long long)((uint64_t)b[1] | ((uint64_t)(b[2] & 0xFFFFu) << 32)), b[3], b[4], b[5]);
            return cnt;
        }
        break;
    case 0x59:
        snprintf(o, n, "REWIND %u dw: %08x", cnt, nb ? b[0] : 0u);
        return cnt;
    case 0x46: case 0x47: case 0x48: case 0x49:
        snprintf(o, n, "%s %u dw: event 0x%02x", late_op_name(op), cnt, nb ? b[0] & 0x3Fu : 0u);
        return cnt;
    case 0x37: case 0x40:
        if (nb >= 3) {
            snprintf(o, n, "%s %u dw: ctl %08x dst %010llx", late_op_name(op), cnt, b[0],
                     (unsigned long long)((uint64_t)b[1] | ((uint64_t)(b[2] & 0xFFFFu) << 32)));
            return cnt;
        }
        break;
    case 0x10:
        if (nb) snprintf(o, n, "NOP %u dw: %08x", cnt, b[0]);
        else snprintf(o, n, "NOP %u dw", cnt);
        return cnt;
    case 0x68: case 0x69: case 0x76: case 0x79:
        snprintf(o, n, "%s %u dw: reg +0x%03x x%u", late_op_name(op), cnt, nb ? b[0] & 0xFFFFu : 0u, nb ? nb - 1u : 0u);
        return cnt;
    default:
        break;
    }
    snprintf(o, n, "%s (op 0x%02x) %u dw", late_op_name(op), op, cnt);
    return cnt;
}
static void late_dump(FILE *o, const char *what, const uint32_t *p, uint32_t ndw)
{
    char line[160];
    fprintf(o, "--- %s\n", what);
    for (uint32_t i = 0; i < ndw; ) {
        uint32_t k = late_decode(p + i, ndw - i, line, sizeof(line));
        fprintf(o, "%5u %08x %s\n", i, p[i], line);
        i += k;
    }
}
// IO thread: the report of a deferred scan walk (state 2), then free the buffers for the next one
static void late_report(void)
{
    if (__atomic_load_n(&g_late.state, __ATOMIC_ACQUIRE) != 2) return;
    uint32_t k = g_late.n - 1u;
    lg("GVP late: changed %u dw, IBs %u->%u, draws %u->%u (top-level entry %u dw at %010llx, %u dw compared, submit->flip "
       "%u us; deferred walk at the flip: %u IBs, %u draws, %u dw, %u us, bad packets %u (first %08x), abort %u; %s) -> "
       "scan_raw_%u.txt\n", g_late.changed, g_late.ibs_s, g_late.ibs_f, g_late.draws_s, g_late.draws_f, g_late.ndw,
       (unsigned long long)(uintptr_t)g_late.p, g_late.cmp, (uint32_t)(g_late.t_flip - g_late.t_sub), g_late.walk_ibs,
       g_late.walk_draws, g_late.walk_dw, g_late.walk_us, g_late.badpkt, g_late.bad_hdr, g_late.abort,
       g_late.game ? "game frame" : "0 IBs after a game frame", k);
    char path[96];
    snprintf(path, sizeof(path), GV_DIR "/scan_raw_%u.txt", k);
    FILE *o = fopen(path, "w");
    if (o) {
        fprintf(o, "title %s ver %s: top-level entry %010llx, %u dw (%u decoded), changed %u dw submit->flip (%u us)\n",
                g_title, g_appver, (unsigned long long)(uintptr_t)g_late.p, g_late.ndw, g_late.cmp, g_late.changed,
                (uint32_t)(g_late.t_flip - g_late.t_sub));
        late_dump(o, "at the submit", g_late.sub, g_late.cmp);
        late_dump(o, "at the flip", g_late.flip, g_late.cmp);
        fclose(o);
    }
    __atomic_store_n(&g_late.state, 0, __ATOMIC_RELEASE);
}
// ---- gvp late end

// IO <-> submit handshakes
static volatile int g_scan_state = 0;      // 0 idle, 1 requested, 2 result ready in g_scan
static pm4_frame_t g_scan;
static pm4_resume_t g_scan_rs;             // how the published g_scan was walked (pieces, coverage), with g_scan_state 2
static volatile int g_snap_state = 0;      // 0 idle, 1 requested, 2 in flight (g_snap_seq)
static volatile uint32_t g_snap_seq = 0;
static volatile int g_val_state = 0;       // 0 idle, 1 requested, 2 in flight
static volatile uint32_t g_val_fseq[5]; static volatile int g_val_n = 0;   // [0..n-1] after-write copies, [4] eof
static volatile int g_freeze = 0;          // dump in progress: no new captures

// fragment ring: a slot is reused only after the GPU wrote its "done" label
static uint32_t g_ring_seq[GV_NRING], g_ring_next = 0, g_fseq = 0;
static volatile uint64_t *clbl(int k) { return (volatile uint64_t *)GVO(GVO_CLBL + (uint32_t)k * 16u); }
static int ring_take(void)
{
    for (int t = 0; t < GV_NRING; t++) {
        int k = (int)(g_ring_next++ % GV_NRING);
        if (g_ring_seq[k] == 0 || (uint32_t)clbl(k)[1] == g_ring_seq[k]) return k;
    }
    return -1;   // every slot still in flight: skip (never overwrite command memory the GPU may still read)
}

// ---------------------------------------------------------------------------------------------------------------
// depth probe (canvas build, diagnostics only, armed by /data/bb_probe/depth_probe at plugin load, see gv_probe_load).
// Never touches the frame generator: no velocity, no gflags, only a scanner table in the log, submit-path counters
// and, on a trigger file, captures of the game's depth (min / max on the 480 x 270 grid, gvc8 mode 1, spliced before
// the game reuses its memory or at the start of the next frame) and of the shown colour frame (gvc8 mode 3, RGBA8
// centre sample of each 4x4 cell) into a 3-slot ring the IO thread writes to /data/bb_probe/depth_dump/.
#define PD_SLOTS    3
#define PD_SLOT_SZ  0x180000u                  // depth 480*270*8 = 0xFD200 at 0, colour 480*270*4 = 0x7E900 at 0x100000
#define PD_C_OFF    0x100000u
#define PD_RING_SZ  (PD_SLOTS * PD_SLOT_SZ)    // 0x480000 = 4718592 bytes (WB_ONION: CPU reads it for the files)
#define GVO_PD      0x05A000u                  // timestamps: per slot {t0, t1} depth fragment, {t2, t3} colour fragment
#define PD_FRAMES   8
enum { PDZ_NONE = 0, PDZ_SPLICE = 1, PDZ_SPLIT = 2, PDZ_NEXT = 3, PDZ_ALIASED = -1, PDZ_UNWRITTEN = -2,
       PDZ_REFUSED = -3, PDZ_ABORT = -4 };
typedef struct {
    volatile int st;                 // 0 free, 1 frame being walked, 2 frame ended (colour / next-frame depth due),
                                     // 3 everything emitted (GPU), 4 IO thread writing
    uint32_t frame, idx;             // gv frame counter, index in this dump
    int zhow;                        // PDZ_*
    int zk, ck; uint32_t zfs, cfs;   // fragment ring slots + done-label values (-1 = no fragment)
    uint64_t zaddr; uint32_t zw, zh, zord_seen, rewritten;
    uint64_t caddr; uint32_t cidx;
    uint32_t walk_us, dwords, calls, draws;
    uint64_t cpu_t;
    int bk; uint32_t bfs; uint64_t baddr;   // mv mode: candidate B fragment (A uses zk / zfs / zaddr)
} pd_slot_t;
// mv mode ('mv' token in depth_probe): the dump captures the game's velocity candidates instead of the depth.
// Candidates = 2-channel 16-bit colour targets of at least half the display size, collected over all scans (the
// geometry submit and the post-process submit are often scanned in different frames), ranked by mv_score; up to two
// of them (MV_MAX) are captured raw (gvc8 mode 4: the centre sample of each 4x4 cell, read through a UINT T#, both
// 16-bit channels packed into one dword, lossless for FLOAT / UNORM / SNORM) into the slot's depth area:
// A at 0, B at PD_MV_B (2 x 480*270*4 = 0xFD200 = the depth grid), so the ring keeps its size.
// A is the tracked target (spliced before an overwrite, else next-frame); B is always copied at the next frame start.
#define MV_MAX      2
#define MV_NC       8
#define PD_MV_B     0x80000u
#define GVO_PD_B    0x05A100u                  // timestamps of candidate B per slot {t0, t1}
static int g_mv = 0;
static uint64_t g_mv_pin[MV_MAX]; static int g_mv_npin = 0;   // 'mv=<hex address>' tokens: these first
// the list matched the title through its regional family only (not the exact CUSA): the pins are a hint (no +1000;
// among targets that pass the gate on their own the pinned one is preferred), a missing address = normal search
static int g_mv_pin_hint = 0;
// same title or same regional family (overlay/title_families.h); without the table (host test harnesses) the exact id
static int gv_same_title(const char *a, const char *b)
{
#ifdef VCFG_TITLE_FAMILIES
    return strcmp(a, b) == 0 || strcmp(vcfg_title_family(a), vcfg_title_family(b)) == 0;
#else
    return strcmp(a, b) == 0;
#endif
}
typedef struct { uint64_t base; pm4_desc_t d, cap; uint32_t w, h, ord, draws, zdraws, flags, samp_ps, samp_cs, slots,
                 seen, scan, tok; int score;
                 uint32_t wdraws, late, fdraws, fscan, wscan, taa, whole, norm; } mv_cand_t;   // real CB writes seen (0 = writer unknown, T#-only);
                                                                // sampled late; most draws of a scan frame that saw it
static mv_cand_t g_mvc[MV_NC]; static int g_mvc_n = 0;       // IO thread
// the size the game draws its scene at (scene.h), next to the scan-out size g_dw x g_dh. IO thread: scene_note (a
// complete game scan). SCENE_NONE = not known yet: everything works as at the scan-out size
#include "scene.h"
#include "scene_rect.h"
static scene_t g_scene, g_scene_next;
static volatile uint32_t g_scene_wh = 0;   // width << 16 | height of a scaled scene, 0 = the scan-out size (any thread)
static uint64_t g_own[16];
static volatile uint32_t g_nown, g_own_read, g_own_looks;   // the last: how much is still to be looked at for that (gvlook.h)
#define GV_OWN_LOOKS 18u   // a frame of the scene counts as three
void gv_set_own(void *const *bufs, uint32_t n)
{
    __atomic_store_n(&g_nown, 0u, __ATOMIC_RELEASE);
    __atomic_store_n(&g_own_read, 0u, __ATOMIC_RELEASE);
    for (uint32_t i = 0; i < n && i < 16u; i++) g_own[i] = (uint64_t)(uintptr_t)bufs[i];
    __atomic_store_n(&g_nown, n > 16u ? 16u : n, __ATOMIC_RELEASE);
    __atomic_store_n(&g_own_looks, GV_OWN_LOOKS, __ATOMIC_RELEASE);
}
int gv_own_read(void) { return __atomic_load_n(&g_own_read, __ATOMIC_ACQUIRE) != 0u; }
uint32_t gv_scene_wh(void) { return __atomic_load_n(&g_scene_wh, __ATOMIC_ACQUIRE); }
// gv_scene_changed: the game was told another size (render_mode.h, any thread). The canvas gets no target from that moment on;
// SCENE_MOVE_US later, when no frame of the old size is under way, the IO thread drops them and the search starts anew
#define SCENE_MOVE_US 300000u
static volatile uint64_t g_scene_moved = 0;   // process time of the change, 0 = none
static int g_scene_ask = 0;                   // IO thread: 1 = dropped, no scan has told the new size yet
static int scene_moving(void)                 // at most a second: never the end of the vectors if the IO thread stands
{
    uint64_t t = __atomic_load_n(&g_scene_moved, __ATOMIC_ACQUIRE);
    return t && sceKernelGetProcessTime() - t < 1000000u;
}
static int scene_scaled(void) { return __atomic_load_n(&g_scene_wh, __ATOMIC_ACQUIRE) != 0u; }
// the size the game's depth and velocity targets are measured against
static void scene_size(uint32_t *w, uint32_t *h)
{
    uint32_t s = __atomic_load_n(&g_scene_wh, __ATOMIC_ACQUIRE);
    *w = s ? s >> 16 : g_dw; *h = s ? s & 0xFFFFu : g_dh;
}
// a depth size the canvas scales: about 16:9, 1280x720 .. 3840x2160. A smaller one only when it is the scene of the
// game: next to a full-size scene it is a helper target of a half-resolution pass
static int z_size_usable(uint32_t w, uint32_t h)
{
    uint64_t a = (uint64_t)w * 9u, b = (uint64_t)h * 16u;
    uint32_t s = __atomic_load_n(&g_scene_wh, __ATOMIC_ACQUIRE);
    if (g_sr.ready && sr_size(w, h)) return 1;   // the canvas reads it through the rectangle
    if (w > 3840u || h > 2160u || (a >= b ? a - b : b - a) * 10u > b) return 0;
    return (w >= 1280u && h >= 720u) || (s && scene_near(w, s >> 16) && scene_near(h, s & 0xFFFFu));
}
// TAA resolve pass detector (taa_scan, before mv_score): see there
#define GV_TAA_SKIP_SCANS 24u
// taa2: boost ON by default (no gv_taa file, or a file without 'off'); 'off' token = shadow only; 'skip' opt-in
static int g_taa_boost = 1, g_taa_skip = 0;            // gv_taa tokens 'off' / 'skip' (gv_probe_load)
static uint64_t g_taa_src = 0;                          // IO thread: geometry velocity the TAA velocity is made from
static uint32_t g_taa_skip_vscan = 0;                   // taa2-b: last scan count gvs_tick saw a target in the check
static uint64_t g_taa_vel = 0, g_taa_hist = 0;          // IO thread: velocity / history of the last confirmed pass
static uint64_t g_taa_depth = 0;                        // depthfix: depth the last confirmed TAA pass reads (0 = none)
// scan_heavy: a frame of thousands of draws and a velocity in a four-channel target. On by default, both parts only where
// a title has no vectors today; the file scan_heavy with the word 'off' turns them off. (1) After a scan that did not get
// through a game frame and left no 16_16 candidate, a light walk (pm4_frame_t.light) of the whole frame runs in the pause
// before the next scan, at most GVS_30FPS_WALK_US a frame. (2) A 16_16_16_16 target the frame itself shows to be the
// velocity (pm4_v4_rt_t) becomes a candidate below every 16_16 one: it never takes a trial from them, the scans go on at
// the pace of a search without a target, and its failure ends nothing.
// (3) A 16_16 target the temporal pass reads whose memory another target has used: refused as ALIASED until now. The
// command list says when (pm4_whole): overwritten only before that pass, it is whole when the canvas runs and becomes such
// a candidate too (mv_cand_t.whole); overwritten behind it, it needs a copy right after the pass, which there is not: a line.
#define V4_TAA      3u                                  // mv_cand_t.taa of such a candidate
// (4) velfind.h: a 16_16 UINT / SINT target of a depth pass, placed anew in every frame. V.addr and mv_cand_t.base hold a name instead of the
// address, the same in every start (the slot and the number type are in it); gv_mvfg_target asks g_uv_now where it lies in the frame at hand
#define UV_TAA      4u
static uint64_t (*g_uv_now)(void) = NULL;               // 0 = the pass is not in this frame
// (5) velfind.h: a velocity packed into 2_10_10_10 UNORM, told from colour and normals by the pixel shader that fills it (pm4_sq_shader). It goes by its
// name as well. The canvas unpacks it into memory of its own first, so nothing offers or seeds one before that memory is there
static struct { volatile int want, ready; int xy, pend, out, no; uint32_t draws, other, agree, looks, soon; uint64_t pc, miss_at; pm4_uv_t u; } g_sqv;   // xy: the order of the layouts; pc: its pixel shader, by the last look; out: until search and looks agree
static int g_mvw_sq = 0;                                // submit thread: the last gv_mvfg_target was one
#define VEL_FMT(f) ((f) == 12u ? "16_16_16_16" : (f) == 9u ? "2_10_10_10" : "16_16")
static int g_uv_gone = 0;                               // IO thread: three looks in a row without it: the one of the record is not seeded again before a look has seen it
#define V4_DEAD_US  120000000u                          // every decode failed: not picked again for so long (addresses move here)
#define V4_CACHED   3u                                  // scans without a candidate before a title with stored 16_16 vectors gets a light walk
static void vprobe_load(void);                          // gvprobe.h, the flag file vec_probe (none: 2)
static void vprobe_arm(int mode);
static int g_heavy = 1;
static volatile int g_light_scan = 0;                   // the scan under way (g_scan_state) is a light walk
static uint32_t g_light_on = 0, g_light_miss = 0;       // IO thread: light walks this session; scans without a candidate in a row
static uint64_t g_whole_vel = 0; static uint32_t g_whole_is = 0;   // IO thread: whole_scan
static uint32_t g_taa_evd = 0, g_whole_said = 0;        // IO thread: draws before the temporal pass of this scan; the last line said
static uint64_t g_v4_seen = 0; static uint32_t g_v4_moves = 0;   // IO thread: its address in the scan before, scans in a row with another one
static uint64_t g_v4_vel = 0;                           // IO thread: the four-channel velocity the last scan saw
static struct { uint64_t base, until; } g_v4_dead[4];
static struct { gvw_dec_t d; uint32_t num, w, h; } g_v4_known;   // IO thread: the decode proven on such a target, w 0 = none
static void v4_forget(int k);                           // g_mvc[k] and the decodes tried there
// Two starts have to say it (GC.none, GVC_FAIL_MAX), so a dozen scans in all. 12 in one start was too many: CUSA03173 on a PS4 Pro had 11 in
// six minutes of play behind two of logos and menus, and would have searched at every start for ever
#define GVS_PLAY_SCANS 6u
// Only a player holds a stick out for long: an opening film drawn by the engine has the same depth and as many draws as the play behind it
#define GVS_PLAY_STICK 20u                              // tenths of a second a stick was held out, for each scan that counts
static volatile uint32_t g_stick_n = 0;                 // pad thread
static uint32_t g_stick_used = 0;                       // IO thread
void gv_stick(uint64_t now)
{
    static uint64_t last;
    if (now - last < 100000u) return;
    last = now;
    __atomic_add_fetch(&g_stick_n, 1u, __ATOMIC_ACQ_REL);
}
static int g_none_wait = 0;                             // IO thread: gvcache says 'none', and no scan has told yet whether for this scene size
static int g_none_shut = 0;                             // IO thread: that ended the search of this session
static int g_none_open = 0;                             // IO thread: ... and the scene has another size since
static uint32_t g_cut_all = 0;                          // IO thread: scans of game size, whole or cut short
static uint32_t g_seen_whole = 0, g_seen_cut = 0;       // IO thread, since the candidates were last cleared: scans of a game frame read to its end, and cut short
static int g_put_off = 0;                               // .. every candidate has failed, and the end of the search waits for a whole frame (search_half)
static uint32_t g_play_scans = 0;                       // IO thread: scans of the game in play, its depth proven by the canvas. A menu has none and proves nothing
static uint32_t g_taa_found = 0, g_taa_none = 0, g_taa_cand = 0, g_taa_said_none = 0, g_taa_skip_req = 0;
static struct { int n; mv_cand_t c[MV_MAX]; } MVD;            // frozen at dump start (published by g_pd_want)
static int g_probe = 0;                         // armed for this title by the depth_probe file
static int g_pd_split = 0;                      // 'split' token: allow cutting inside a DCB entry
static uint8_t *g_pdr = NULL;                   // the ring
static volatile int g_pd_mem = 0;               // 1 ring + GVO ready, -1 allocation failed
static pd_slot_t g_pd[PD_SLOTS];
static volatile int g_pd_want = 0;              // frames still to claim in this dump (IO sets, submit thread claims)
static uint32_t g_pd_next = 0, g_pd_claimed = 0, g_pd_ringfull = 0;
static int g_pd_cur = -1, g_pd_pend = -1;       // submit thread: slot of the frame being walked / due at next frame start
static volatile uint32_t g_pd_flip_idx = 0xFFFFFFFFu, g_pd_dpitch = 0, g_pd_dtile = 0, g_pd_dfmt = 0, g_pd_rate = 0;
static int g_probe_diag = 0;                    // depth_probe lists the title: dumps + table every 10 s
// depth_fg: the canvas reads the game's depth itself at the cached address (gv_zfg_target). One scan finds the target;
// a new scan only when the canvas reports the depth invalid (gv_zfg_invalid, at most every ZFG_RESCAN_US) or every
// ZFG_REFRESH_US. Written by the IO thread (probe_scan), read by the submit thread: gen odd while being updated.
#define ZFG_RESCAN_US   10000000u
#define ZFG_REFRESH_US 120000000u
static int g_zfg = 0;
static struct {
    volatile uint32_t gen;                       // even = stable (identity changes)
    volatile uint32_t drs_seq;                   // even = stable (in-place DRS w/h updates keep Z.gen)
    volatile int ok, want_scan, id;
    pm4_desc_t d; uint64_t addr; uint32_t w, h; int zrev;
    uint32_t drs_w, drs_h, drs_n;                // IO thread: DRS size seen but not taken yet, different sizes in a row
    uint32_t found, lost, id_miss;
    uint32_t mem_frames; int mem_good; uint64_t mem_addr;   // submit thread
    int seeded;                                              // the target came from gvcache (IO thread writes)
} Z;
static inline uint32_t z_write_begin(void)
{
    uint32_t g = __atomic_load_n(&Z.gen, __ATOMIC_ACQUIRE);
    for (;;) {
        while (g & 1u) g = __atomic_load_n(&Z.gen, __ATOMIC_ACQUIRE);
        if (__atomic_compare_exchange_n(&Z.gen, &g, g + 1u, 1, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE))
            return g + 1u;
    }
}
static inline void z_write_end(uint32_t odd_g)
{
    __atomic_store_n(&Z.gen, odd_g + 1u, __ATOMIC_RELEASE);
}
// DEPTHFIX-b (review D2): the canvas reports a proven target implausible for CV_Z_STALE frames (gv_zfg_stale) for the
// target generation it read; while that holds (same generation) the search is not LOCKED: a slow depth rescan
// (g_search_slow, ZFG_RESCAN_US, vectors kept) may replace it with a depth that has z-tested draws (z_evidence). The
// identified target itself is never dropped by the canvas. The canvas ends stale after CV_Z_FRESH plausible in a row.
static volatile int g_zst_on = 0, g_vst_on = 0;
static volatile uint32_t g_zst_gen = 0, g_vst_gen = 0;
static int z_stale_now(void)
{
    return __atomic_load_n(&g_zst_on, __ATOMIC_ACQUIRE) && __atomic_load_n(&Z.ok, __ATOMIC_ACQUIRE) &&
           __atomic_load_n(&g_zst_gen, __ATOMIC_ACQUIRE) == __atomic_load_n(&Z.gen, __ATOMIC_ACQUIRE);
}
static int v_stale_now(void);
// mv_fg: the frame generator uses the game's motion vectors (gv_mvfg_target) for the titles /data/bb_probe/mv_fg lists
// (or '*'); it also arms depth_fg (the middle flow needs the depth).
#define MVFG_MIN_SCORE 90
static int g_mvfg = 0;
static uint64_t g_zsw_addr = 0; static uint32_t g_zsw_n = 0, g_zsw_gen = 0;
#define ZREJ_N 4
// ZNOISE: the depth surface whose words are no depth now (gv_zfg_noise): compressed and never expanded, or its memory holds something else for
// a while (loading, a film, a menu). Nothing is dropped for it: the target keeps its place and the vectors run on, z_flat hands it out
// FLAT, every reader gets the far plane. The way out is a LOOK: a pass of the canvas that reads the real words of a surface and nothing of
// the picture (gv_zfg_look / gv_zfg_looked). Looked at are this surface and the copies the scans have noted, partial scans too. Plausible depth
// is not enough for a copy, it may be another view or an old frame: it has to hold the same words as this surface in the same frame, in the
// cells where this one is readable (5 to 15 % of a compressed surface; packs of three titles: a copy 44 to 66 % of them, the copy one frame
// later 0 to 4 %, another surface none). Such a one is the target from then on (z_adopt), and held against this one still
#define ZLOOK_N 4
#define ZLOOK_FAST 30u               // frames between two looks, for the first 16; then, and while a copy is the target:
#define ZLOOK_SLOW 120u
static uint64_t g_znoise = 0;
static int g_znoise_rev = 0;         // its Z direction, that of its copies
typedef struct { uint64_t addr; pm4_desc_t d; uint32_t w, h, n, scan; int zrev; } zlook_t;   // a copy: how many passes read it, seen in which scan
static zlook_t g_zlook[ZLOOK_N];     // [0] the drawn surface (g_znoise), then its copies. IO thread; addr 0 = being written / none
static uint32_t g_zlook_scan = 0;    // scans that showed the drawn surface: a copy not seen in the last ZLOOK_AGE of them is gone
#define ZLOOK_AGE 2u
static volatile uint32_t g_zlook_new = 0;     // copies not looked at yet (bits)
static uint32_t g_zlook_fr = 0, g_zlook_n = 0, g_zlook_good = 0, g_zlook_bad = 0;   // submit thread: frames since the last look, looks, good /
                                                                                    // failed ones in a row while a copy is the target
static uint32_t g_zback = 0;         // how often the drawn surface took the place of its copy again
static int g_zlook_i = 0;            // the look under way: which one, its address
static uint64_t g_zlook_a = 0;
static volatile uint64_t g_zadopt = 0;        // a look found depth here
static volatile int g_zdrop = 0;              // or: the copy in use is none, back to the drawn surface as it is (flat)
static int g_zflat = 0;              // gv_zfg_target handed out a flat depth
static int z_noise(uint64_t a) { return a && __atomic_load_n(&g_znoise, __ATOMIC_ACQUIRE) == a; }
static void z_noise_set(uint64_t a, int rev)
{
    if (z_noise(a)) return;
    g_znoise_rev = rev; g_zlook_n = g_zlook_good = g_zlook_bad = 0u;
    __atomic_or_fetch(&g_zlook_new, (1u << ZLOOK_N) - 2u, __ATOMIC_ACQ_REL);   // the copies that are known: at once
    __atomic_store_n(&g_znoise, a, __ATOMIC_RELEASE);
}
// a scan takes the drawn surface a. What was found out about another one (its copies, the look on its way) says nothing about this one
static void z_noise_leave(uint64_t a)
{
    if (z_noise(a) || !g_znoise) return;
    z_noise_set(0u, 0);
    __atomic_store_n(&g_zadopt, 0u, __ATOMIC_RELEASE);
    g_zdrop = 0;
    g_zback = 0u;
}
static void z_flat(uint32_t *t, uint64_t a, int rev)
{
    g_zflat = z_noise(a);
    if (g_zflat) t[3] = (t[3] & ~7u) | (rev ? 0u : 1u);   // DST_SEL_X = a constant
}
static void z_look_put(int k, uint64_t a, const pm4_desc_t *d, uint32_t w, uint32_t h, int rev, uint32_t n)
{
    zlook_t *l = &g_zlook[k];
    if (l->addr != a || l->n < n) l->n = n;
    l->scan = g_zlook_scan;
    if (l->addr == a && l->w == w && l->h == h && l->d.pitch == d->pitch && l->d.tile == d->tile && l->zrev == rev) return;
    __atomic_store_n(&l->addr, 0u, __ATOMIC_RELEASE);
    l->d = *d; l->w = w; l->h = h; l->zrev = rev;
    __atomic_store_n(&l->addr, a, __ATOMIC_RELEASE);
    if (k) __atomic_or_fetch(&g_zlook_new, 1u << k, __ATOMIC_ACQ_REL);
}
static struct { uint64_t addr; uint32_t fmt, w, h; int zrev; } g_zrej[ZREJ_N];
static uint32_t g_zrej_next = 0;
static int z_rej_match(uint64_t a, uint32_t fmt, uint32_t w, uint32_t h, int zrev)
{
    for (int i = 0; i < ZREJ_N; i++)
        if (g_zrej[i].addr == a && g_zrej[i].fmt == fmt && g_zrej[i].w == w && g_zrej[i].h == h && g_zrej[i].zrev == zrev)
            return 1;
    return 0;
}
static void z_rej_add(uint64_t a, uint32_t fmt, uint32_t w, uint32_t h, int zrev)
{
    for (int i = 0; i < ZREJ_N; i++)
        if (g_zrej[i].addr == a) { g_zrej[i].fmt = fmt; g_zrej[i].w = w; g_zrej[i].h = h; g_zrej[i].zrev = zrev; return; }
    uint32_t k = g_zrej_next++ % ZREJ_N;
    g_zrej[k].addr = a; g_zrej[k].fmt = fmt; g_zrej[k].w = w; g_zrej[k].h = h; g_zrej[k].zrev = zrev;
}
// depthfix (wave5, 13.11): reversed Z is decided per address from the z-tested draws of all scans (ZR), once with
// confidence (ZREV_SURE draws on one side), never from a frame that wrote the target only with ALWAYS / EQUAL / NEVER
// (a menu clear / copy: before, such a frame defaulted to 'normal Z' and that went into gvcache). ZP: the depth target
// the canvas found plausible for GVC_CONFIRM frames in one generation this session (log line + Z direction fallback).
#define ZREV_SURE 16u
#define ZR_N 4
static struct { uint64_t addr; uint32_t rev, fwd; } ZR[ZR_N];
static uint32_t g_zr_next = 0;
static struct { int ok; pm4_desc_t d; uint64_t addr; uint32_t w, h; int zrev; uint32_t gen, good0; } ZP;
static struct {
    volatile uint32_t gen, drs_seq;                          // drs_seq: as Z's, even = w x h are whole
    volatile int ok, want_scan, id;
    pm4_desc_t d; uint64_t addr; uint32_t w, h; float scale;
    uint32_t drs_n;                                          // times the size was taken over in place
    uint32_t found, lost, id_miss, good0, inf0;
    uint32_t mem_frames; int mem_good; uint64_t mem_addr;   // submit thread
    int wide, hyp, nhyp, pinned; gvw_dec_t dec;              // gv_wide target: decode hypothesis hyp of nhyp
    int seeded;                                              // the target came from gvcache (IO thread writes)
    int weak;                                                // mvc_weak, or four channels from gvcache: only sure checks count (gv_mvfg_wide_strict 2)
} V;
// FLOAT targets that move and the depth target that does: what velfind.h found out (its looks, on the io thread)
#define FV_N     8u
#define FV_RING  6u              // looks
#define FV_ALL   16u             // the last addresses a look has seen it at
#define FV_MOVES 3u              // addresses in them
#define FV_TRIAL 20u             // frames of the search, and so many of them at another address than the frame before
#define FV_TRIAL_MOVED 8u
#define FV_AFTER 4u              // looks behind a FLOAT target the canvas has just proven: is it one that moves?
typedef struct { uint64_t name, base[FV_RING], all[FV_ALL]; uint32_t pitch, rows, n, other, nall, tries; int out, moves; } fv_t;   // out: two of them in a frame, or the search finds another one
static fv_t g_fv[FV_N];
static struct { uint32_t slots, fmt, pitch, rows; } g_fv_ev[4]; static uint32_t g_fv_nev;   // what the scanner's pass detector took for a four-channel velocity
static void fv_evid(const pm4_rt_t *r)   // gv.c v4_scan
{
    for (uint32_t i = 0; i < 4u; i++) if (g_fv_ev[i].fmt == r->d.fmt && g_fv_ev[i].pitch == r->d.pitch && g_fv_ev[i].rows == r->d.alloc_h) { g_fv_ev[i].slots |= r->slot_mask & 0xFFu; return; }
    const uint32_t i = g_fv_nev++ % 4u;
    g_fv_ev[i].slots = r->slot_mask & 0xFFu; g_fv_ev[i].fmt = r->d.fmt; g_fv_ev[i].pitch = r->d.pitch; g_fv_ev[i].rows = r->d.alloc_h;
}
// a target the scanner or gvcache knows by an address: is it one of those that move? slots 0: seen as a texture only. Its T# may name the rows that are used
// (1080 of 1088), and a scan that saw a later pass alone knows it in another slot: then the addresses the looks have seen tell (CUSA04529)
static int fv_fixed(uint64_t base, const pm4_desc_t *d, uint32_t slots)
{
    if (uv_is(base) || d->depth || d->num != 7u) return 0;
    for (uint32_t i = 0; i < FV_N; i++) {
        const fv_t *v = &g_fv[i];
        if (!v->moves || v->out || v->pitch != d->pitch || (v->rows > d->alloc_h ? v->rows - d->alloc_h : d->alloc_h - v->rows) > 64u || (v->name >> 16 & 15u) != (d->fmt == 5u ? 0u : d->fmt)) continue;
        if (!(slots & 0xFFu) || (slots >> (v->name >> 8 & 15u) & 1u)) return 1;
        for (uint32_t k = 0; k < v->nall && k < FV_ALL; k++) if (v->all[k] == base) return 1;
    }
    return 0;
}
static uint64_t (*g_uv_znow)(void) = NULL;              // as g_uv_now, for the depth target
static void (*g_zv_start)(const pm4_desc_t *d, uint32_t w, uint32_t h) = NULL;   // velfind.h zv_set
static struct { volatile int on; int trial, never; pm4_desc_t d; uint32_t w, h, n, bad; uint64_t base[FV_RING]; } g_zv;   // trial: searched for, and no look has agreed yet
static int zv_name(const pm4_desc_t *d, uint32_t w, uint32_t h) { return g_zv.on && d->fmt == g_zv.d.fmt && w == g_zv.w && h == g_zv.h; }
static int zv_stored(void) { return zv_name(&Z.d, Z.w, Z.h) && Z.d.pitch == g_zv.d.pitch && Z.d.alloc_h == g_zv.d.alloc_h; }   // a record has the pitch of the game's T#: only where that is the target's
static int v_stale_now(void)
{
    return __atomic_load_n(&g_vst_on, __ATOMIC_ACQUIRE) && __atomic_load_n(&V.ok, __ATOMIC_ACQUIRE) &&
           __atomic_load_n(&g_vst_gen, __ATOMIC_ACQUIRE) == __atomic_load_n(&V.gen, __ATOMIC_ACQUIRE);
}
// gvcache (/data/bb_probe/gvcache-<CUSA>.txt, see '---- gvcache'): requests of the submit thread / canvas for the IO
// thread (GVC_REQ_*), good canvas checks of the velocity target and plausible frames of the depth target (counters),
// score and T# source of the last picked velocity candidate (written to the cache)
#define GVC_REQ_V_UNREADABLE 1
#define GVC_REQ_Z_UNREADABLE 2
#define GVC_REQ_V_FAILED     4
#define GVC_REQ_Z_FAILED     8
#define GVC_REQ_V_GIVEUP    16   // every decode of the velocity target failed this session (gvwalk round 2)
#define GVC_REQ_V_BAN       32   // a gv_wide candidate failed all its decodes on real motion: store in gvcache ban list
#define GVC_REQ_V_BAN_CLEAR 64   // every candidate was banned: clear gvcache bans and search again
#define GVC_REQ_V_NONE     256   // the search ran its whole time in play without a target (GC.none)
#define GVC_REQ_V_DROP     128   // a wide decode failed the canvas check: the record goes when it is that very one (g_gvc_drop_*), so gvc_tick does not re-seed it
static volatile uint32_t g_gvc_req = 0, g_gvc_vgood = 0, g_gvc_vbad = 0, g_gvc_zgood = 0;
static volatile uint32_t g_gvc_known = 0xffffffffu;   // the target generation an earlier session has confirmed (gv_mvfg_known)
static volatile uint64_t g_tr_hist = 0;   // recent informative checks (bit 0 = latest: 1 good, 0 bad)
#define GV_FAST_SURE     10u              // gv.h GV_HAS_SURE: so many are enough when the fit speaks strongly for the decode
#define GV_FAST_SEEN_US  4000000u         // and a look has seen the game draw at the address so lately, where it has no name
static volatile uint32_t g_tr_sure = 0;   // monotonic: sure checks
static volatile uint64_t g_v_seen_a = 0, g_v_seen_at = 0;
static volatile uint32_t g_tr_inf = 0;    // monotonic informative check count (good + bad)
#define GV_TRUST_GOOD    30u              // good canvas checks before unconfirmed game vectors make the middle frame
#define GV_TRUST_WIN     40u              // recent informative check window (30 / 0.80 = 37.5 -> 40; fits in uint64_t)
#define GV_TRUST_BAD_DIV 4u               // max bad:good = 1:4 (<= 20% bad in recent window; matches egomo)
static inline void gv_tr_push(int good)
{
    if (!g_mvfg) return;
    if (good) __atomic_add_fetch(&g_gvc_vgood, 1u, __ATOMIC_RELAXED);
    else      __atomic_add_fetch(&g_gvc_vbad, 1u, __ATOMIC_RELAXED);
    uint64_t h = __atomic_load_n(&g_tr_hist, __ATOMIC_RELAXED);
    __atomic_store_n(&g_tr_hist, (h << 1) | (good ? 1ull : 0ull), __ATOMIC_RELEASE);
    __atomic_add_fetch(&g_tr_inf, 1u, __ATOMIC_RELEASE);
}
static int gv_trust_window_is(uint32_t inf0, uint32_t good_gen, uint32_t bad_div)   // bad_div: so many good ones for a bad one
{
    if (good_gen < GV_TRUST_GOOD) return 0;
    uint32_t inf_now = __atomic_load_n(&g_tr_inf, __ATOMIC_ACQUIRE);
    uint64_t hist = __atomic_load_n(&g_tr_hist, __ATOMIC_ACQUIRE);
    uint32_t inf2 = __atomic_load_n(&g_tr_inf, __ATOMIC_ACQUIRE);
    if (inf2 != inf_now) {
        inf_now = inf2;
        hist = __atomic_load_n(&g_tr_hist, __ATOMIC_ACQUIRE);
    }
    uint32_t n = inf_now - inf0;
    if (n < GV_TRUST_GOOD) return 0;
    if (n > GV_TRUST_WIN) n = GV_TRUST_WIN;
    uint64_t m = hist & ((1ull << n) - 1ull);
    uint32_t rgood = 0;
    while (m) { m &= m - 1ull; rgood++; }
    uint32_t rbad = n - rgood;
    return rbad * bad_div <= rgood;
}
static int gv_trust_window_ok(uint32_t inf0, uint32_t good_gen) { return gv_trust_window_is(inf0, good_gen, GV_TRUST_BAD_DIV); }
static volatile uint64_t g_gvc_ban_addr = 0;
static volatile uint64_t g_gvc_drop_addr = 0; static float g_gvc_drop_dec[4];   // written before GVC_REQ_V_DROP is set
static int g_gvc_vscore = 0, g_gvc_vtok = 0;
static int g_camcb = 0, g_gvc_cam_dirty = 0;
// camnet: /data/bb_probe/cam_mv (with cam_cb; no file: on for a base PS4, camfollow.h): the canvas builds motion vectors from the trusted camera (gvcam.h follow);
// g_cammv_conf = the canvas check confirmed them (good >= bad): only then the camera counts for SEARCH -> LOCKED
static int g_cammv = 0;
// camcap (dev switch /data/bb_probe/camcap, camcap.h): the title is run as if it had no game vectors while the camera
// search, the follow and the self-check against the 2.36 field run (g_cammv = 1 for the follow, gv_cam_mv_on() 0)
static int g_camcap = 0;
static int g_camcap_r2 = 0;   // camcap R4: token r2 in the camcap file = the round-2 behaviour (549965a) for A/B
// CAMPROD R9 (dev build, camcap.h): /data/bb_probe/camvec present at load WITHOUT camcap and without cam_mv: the trusted
// (30/30) camera is followed on the normal path for camvec (gv_frame_end / the 2.36 tier's build), never read by the
// canvas, dropped by the self-check watchdog; it runs only while the title is in the no-vector state (gvcam_no_vectors)
static int g_camrun = 0;
// CAMLIVE: cam_mv reads the scanner's depth target itself (xcam8); without depth_fg / mv_fg the target is armed for
// cam_mv only and depth_mbs never gets it (gv_zfg_mbs 0): the 'squares' path stays off
static int g_zfg_cam = 0;
static volatile int g_cammv_conf = 0;
static int g_egomo = 0;
static volatile int g_egomo_conf = 0;
static void egomo_io_tick(uint64_t now);
static char g_gvc_cam[160];
// scans of the frame generator that saw a game frame (a complete walk with >= 16 draws; not menu / loading / a frame
// the walker missed), counted by probe_scan. A seeded target that fails the canvas check counts as a failure of the
// cache when this grew since the seed or the canvas confirmed it at least once since the seed (gvc_failed)
static volatile uint32_t g_gvc_game_n = 0;
// Scanner pause (review item 5): a scan walks a whole frame on the game's submit thread (~7-10 ms). After
// ZFG_EMPTY_FAST complete scans without the target the pause before the next one doubles from 2 s up to
// ZFG_EMPTY_MAX_US (after a dropped target: 10 s, as before); a found target resets it. The cap stays at 10 s: in
// CUSA08519 the walker sees the game frame rarely (trace_p3c.txt), longer pauses would miss it. A scan whose only
// velocity candidates are banned (below) does not extend the pause. gv_probe_idle(1): the canvas cannot use the
// result (FG off, canvas stopped), no frame-generator scans. The diagnostics table (depth_probe) is not affected.
#define ZFG_EMPTY_FAST   4u
#define ZFG_EMPTY_MAX_US 10000000u
static volatile int g_probe_idle = 0;
// mv_fg (review item 6): an address the canvas check failed (gv_mvfg_invalid, submit thread -> g_mvban_req) is not
// picked again for MVFG_BAN_US (IO thread table). Candidates of earlier scans stay eligible: in CUSA08519 the target is
// found again only from the cached candidate (trace_p3c.txt:282-283, "seen 1 last scan 195", "found 2, lost 1").
#define MVFG_BAN_N    4
#define MVFG_BAN_US   60000000u
static volatile uint64_t g_mvban_req = 0;
static struct { uint64_t base, until; int soft; } g_mvban[MVFG_BAN_N];   // soft: silent buffer, round robin (mvw_pause)
static int g_mvfg_only_banned = 0;   // the last mvfg_pick found candidates, all of them banned
// gv_wide (/data/bb_probe/gv_wide lists the title or '*', default off; it also arms mv_fg and depth_fg): when the gate
// above finds no target, a 16_16 UNORM / SNORM / FLOAT candidate of 1/2 .. 2 x the display size with mv_score >=
// GVW_MIN_SCORE is taken with a per-axis decode (gvwide.h: 'dec=' token, classic profile, usual encodings) and the
// canvas dispatches gmv_splat_w instead of gmv_splat. A failed canvas check moves to the next decode of the same
// address; after the last one the address is banned for MVFG_BAN_US like above. Tokens: dec=ax:ay:bx:by, walk=<ms>
// (scan budget 10..40 ms). Without the flag none of this runs: g_gvwide 0, V.wide 0.
// gvprod: a title listed in mv_fg WITHOUT an mv= pin of its own gets the same search by default (gv_wide not needed;
// as if listed in gv_wide without tokens): wide targets, decode hypotheses, the shadow, the resumable walk. A title
// with its own mv= pin in mv_fg (CUSA08519) keeps the standard gate and the one-frame walk; 'diag' in gv_wide keeps
// the log-only meaning of 147eb9b (the frame generator does not take wide targets).
static int g_gvwide = 0;      // listed in gv_wide (or searched by default): the GVW log (also with 'diag')
static int g_gvwide_fg = 0;   // listed without 'diag': the wide gate takes targets for the frame
static volatile int g_gvwide_code_ok = -1;  // -1 before canvas_setup, 1 gmv_splat_w staged, 0 code slot empty (no runtime rewrite)
static gvw_cfg_t g_gvwc;
// the game's motion vectors are searched for this title (gvprod): listed in gv_wide (also with 'diag'), or listed in mv_fg
// without an mv= pin of its own (the default search, as if listed in gv_wide without tokens). Only these titles get the
// resumable scan walk (review N1 of gvwalk: every other title walks a scan frame exactly as before)
static int g_mvsearch = 0;
// gv_scan (gv.h): searched because /data/bb_probe/gv_scan lists the title (mv_fg and gv_wide do not); its bounds
// (min= minutes of search, cpu= ms of scan walk) and whether depth_mbs may read the game's depth (depth_fg lists it)
static int g_gvscan = 0, g_scan_mbs = 1;
static uint32_t g_scan_min = 8u, g_scan_cpu_ms = 15000u;
#define GVS_STATUS_US 120000000u   // gv_scan: one status line in the journal per 2 min of search
// gv_scan titles only (scan2, stutter): 5 ms per walk piece (10 ms again after a scan ended stuck), up to 48 pieces,
// 4 frames between pieces, empty-scan pause up to 40 s (mv_fg / gv_wide titles: 10 ms, 24, 1, 10 s as before)
#define GVS_WALK_MS     5u
#define GVS_PIECES      64u
#define GVS_GAP         5u
#define GVS_EMPTY_MAX_US 40000000u
// SEARCHMODE: while vectors are unconfirmed (SEARCH), raise walk budget to 25 ms/piece, gap 1 frame, remove piece
// limit (up to 1024 safety cap), shorten scan pauses to 1 s / 2 s / 4 s and writer-unknown pause to 5 s. Once vectors
// (or camera) confirm (LOCKED), turn all scanners off; after velocity GIVE_UP, keep depth + 2.5 s cam-only scans.
#define GVS_SEARCH_WALK_US     25000u
#define GVS_SEARCH_GAP         1u
#define GVS_SEARCH_MAX_PIECES  1024u
#define GVS_SEARCH_BASE_US     1000000u
#define GVS_SEARCH_RESCAN_US   2000000u
#define GVS_SEARCH_EMPTY_MAX   4000000u
#define GVS_SEARCH_UNK_GAP_US  5000000u
#define GVS_CAM_ONLY_US        2500000u
#define GVS_CAM_WALK_US        5000u
#define GVS_SLOW_FRAME_DT_US   28000u
#define GVS_30FPS_WALK_US      5000u
static volatile int g_search_locked = 0;
static volatile uint32_t g_flip_dt_us = 0;
static uint64_t g_flip_t_prev = 0;
static volatile int g_mv_done = 0;
// R7: a title whose vectors were FOUND this session or stored in gvcache never gives up, but once its search after a
// loss used the walk-CPU / time cap it falls back to the default slow budgets (g_search_slow: no 25 ms pieces, no
// 1024-piece extension, slow pauses); reset when vectors / camera are trusted again (SEARCH -> LOCKED)
static volatile int g_search_slow = 0;
static uint64_t g_slow_cpu_us = 0, g_slow_act_us = 0, g_slow_walk_seen = 0, g_slow_t_last = 0;
static volatile int g_cam_only_scan = 0;
static uint64_t g_cam_only_t_last = 0, g_cam_only_us = 0;
static uint32_t g_cam_only_zero = 0;
#define GV_SCAN_ONLY_GAMES     2u            // step-5 scan-only: complete gameplay scans (>= GVW_GAME_DRAWS) before stopping
#define GV_SCAN_ONLY_MAX_US    480000000ull  // step-5 scan-only: 8 min wall cap while waiting for gameplay
#define GV_SCAN_ONLY_MAX_CPU   1000000ull    // step-5 scan-only: 1.0 s walk-CPU cap (~2-10 ms actual cost over 8 min in menus)
#define GV_SCAN_ONLY_MAX_GAP   20000000u     // step-5 scan-only: max backoff pause between menu scans (20 s)
static volatile int g_scan_only = 0;                       // 0 off, 1 active (0 bytes DirectMemory / FlexibleMemory), 2 finished
static uint64_t g_scan_only_t0 = 0;                        // IO thread: start timestamp of step-5 scan-only wait
static volatile int g_scan_blocked = 0, g_scan_done = 0;   // gated by main (FG inert / off, canvas stopped); gave up
static int g_search_shut = 0;                              // search_mark.h: no walk of the game's lists in this start, by whatever path
#define GVS_STUCK_BOOST_MAX 8u   // max boosted (> 5 ms) stuck-cursor pieces per session
#define GVS_STUCK_MIN_FR    16u  // >= 1 frame out of 16 (~2 boosted pieces/sec at 30 fps)
#define GVS_PIN_ABSENT_MAX  8u   // complete game scans lacking an own mv= pin before falling back to gv_wide
static uint32_t g_walk_stuck_boost = 0;                    // piece-budget escalation after PM4_RS_STUCK in SEARCH
static uint32_t g_walk_stuck_ev = 0, g_walk_stuck_total = 0, g_walk_stuck_fr = 0, g_walk_stuck_capped = 0;
static uint32_t g_last_scan_budget_us = 0, g_pin_absent_scans = 0;
static int gv_resumable_walk(void)
{
    return g_mvsearch || (!g_probe_diag && (g_mvfg || g_zfg));
}
static void v_arm_state(int id, int pinned)
{
    V.pinned = pinned; V.id_miss = 0u;
    V.good0 = __atomic_load_n(&g_gvc_vgood, __ATOMIC_ACQUIRE);
    V.inf0 = __atomic_load_n(&g_tr_inf, __ATOMIC_ACQUIRE);
    __atomic_store_n(&V.id, id, __ATOMIC_RELEASE);
    __atomic_store_n(&g_vst_on, 0, __ATOMIC_RELEASE);
}
static volatile uint64_t g_scan_walk_us = 0;               // submit thread: walk time of all scan frames (searched titles)
static uint64_t g_scan_act_us = 0, g_scan_t_last = 0, g_scan_t_status = 0;   // IO thread: search time (not idle / gated)
static uint64_t g_scan_cpu_us = 0, g_scan_walk_seen = 0;   // IO thread: walk time while no target was trusted (budget)
// SUMMARY lines of a searched title (g_mvsearch, IO thread): one per session when the vectors are confirmed and one when
// the search gives up, with every candidate tried (decodes, failures by the canvas' reason)
static uint64_t g_sum_t_game0 = 0;                         // the first scan that saw a game frame
static volatile uint64_t g_sum_t_trust = 0;                // gv_mvfg_trusted said yes (canvas thread)
static volatile uint64_t g_vn_trust_addr = 0;             // notify: these vectors are trusted (VN_LOST when dropped)
static volatile uint32_t g_mv_why = 0;                     // gv_mvfg_fail_why -> gv_mvfg_invalid
static const char *g_sum_gaveup = "every decode of every candidate failed the canvas check";
static uint32_t g_sum_cmax = 0; static int g_sum_said = 0;  // most 16_16 candidates of a scan; 1 FOUND, 2 NONE written
#define GVS_N 8
static struct { uint64_t base; uint32_t num, w, h; int score, unk; uint32_t tried, nh, why[4]; } g_sum[GVS_N];
static uint32_t g_sum_n = 0;
static volatile int g_sum_found_req = 0;                   // gvc_confirm: the velocity target was confirmed (FOUND)
static uint32_t g_zero_cand_scans = 0;                     // consecutive complete game scans with 0 16_16 candidates
static uint32_t g_zero_cand_gp = 0;                        // CAMLIVE2-b: 0-cand game scans after proven gameplay depth
static int g_zero_slow = 0;                                // g_search_slow came from 3x0-cand (cleared on gameplay entry)
static uint64_t g_zero_slow_z = 0;                         // depth address when g_zero_slow armed
static volatile uint32_t g_verdict_req = 0;                // early checkpoint flush: 1 V+Z, 2 3x0-cand, 4 give-up, 8 slow
static int gvc_has_v(void);
static uint32_t gvc_v_fmt(void);
#define MVW_N 8
#define MVW_BAN_MOV_MIN 24u   // minimum real moving frames across a candidate's decodes before session / gvcache ban
static struct { uint64_t base; int hyp; uint32_t mov; int mov_seen; uint32_t sil, sil_scan; } g_mvw[MVW_N];   // IO thread: current decode & motion per address
static volatile uint64_t g_mvw_next_req = 0;             // gv_mvfg_invalid -> mvfg_pick: next decode of this address
// gv_wide, candidates whose writer no scan saw (gvw_unknown_ok): a new one goes to the canvas check at most every
// GVW_UNK_GAP_US and GVW_UNK_MAX times per session (IO thread)
static uint64_t g_mvw_unk_next = 0, g_mvw_unk_addr = 0; static uint32_t g_mvw_unk_n = 0;
static int g_mvw_route_said = 0;                          // the 'no measured decode: gv_wide hypotheses' line was logged
// gvwalk round 2: every decode of a target failed (or gvcache says so for GVC_FAIL_MAX sessions): no game vectors for
// the rest of the session, own flow; counted in gvcache ('vfails')
static volatile int g_mvw_gaveup = 0;
static int g_mvw_repick = 0;   // IO thread: a silent candidate stepped aside (mvw_invalid): pick the next one now
// candidates whose every decode failed this session (not picked again); one retry round after 60 s of real motion
#define MVW_DEAD_N 8
#define MVW_ALLBAN_RETRY_US 60000000ull
static uint64_t g_mvw_dead[MVW_DEAD_N]; static uint32_t g_mvw_ndead = 0, g_mvw_dead_gvc = 0;
static volatile uint64_t g_mvw_mov_us = 0;
static uint64_t g_mvw_retry_mov0 = 0; static int g_mvw_retry_pend = 0, g_mvw_retry_done = 0;
static int g_mvw_lent = 0;       // a named target has the trial while the others wait for their retry round (velfind.h uv_candidate)
static int mvw_dead(uint64_t a) { for (uint32_t i = 0; i < g_mvw_ndead && i < MVW_DEAD_N; i++) if (g_mvw_dead[i] == a) return 1; return 0; }
// GV_TRUST_GOOD defined above next to gv_trust_window_ok
// /data/bb_probe/gvw-<CUSA>.txt (the trace ring loses the middle of a session): hypothesis starts and verdicts, target
// changes, walk coverage, check windows while unconfirmed. Any thread puts a line (spin lock, a copy of <= 176 bytes),
// the IO thread appends them (gvw_flush); the file is renamed to gvw-<CUSA>.old.txt once over GVW_FILE_MAX at a start
#define GVW_NOTE_N   24u
#define GVW_NOTE_LEN 176u
#define GVW_FILE_MAX 49152u
static struct { volatile uint32_t lock, head, tail, lost; char line[GVW_NOTE_N][GVW_NOTE_LEN]; } g_gvwn;
static void gvw_note_put(const char *s)
{
    while (__atomic_exchange_n(&g_gvwn.lock, 1u, __ATOMIC_ACQUIRE)) {}
    if (g_gvwn.head - g_gvwn.tail < GVW_NOTE_N) {
        char *o = g_gvwn.line[g_gvwn.head % GVW_NOTE_N];
        size_t n = strlen(s);
        if (n > GVW_NOTE_LEN - 1u) n = GVW_NOTE_LEN - 1u;
        memcpy(o, s, n); o[n] = 0;
        g_gvwn.head++;
    } else g_gvwn.lost++;
    __atomic_store_n(&g_gvwn.lock, 0u, __ATOMIC_RELEASE);
}
#define gvw_note(...) do { char gvw_b_[GVW_NOTE_LEN]; \
        int gvw_k_ = snprintf(gvw_b_, sizeof(gvw_b_), "%9.2f ", (double)sceKernelGetProcessTime() / 1e6); \
        if (gvw_k_ < 0 || gvw_k_ >= (int)sizeof(gvw_b_)) gvw_k_ = 0; \
        snprintf(gvw_b_ + gvw_k_, sizeof(gvw_b_) - (size_t)gvw_k_, __VA_ARGS__); gvw_note_put(gvw_b_); } while (0)
static char g_mvw_name[sizeof(((gvw_dec_t *)0)->name)];    // submit thread: the name of that decode
static int g_mvw_cur = 0; static float g_mvw_dec[4];     // submit thread: the last gv_mvfg_target was a wide one
// measured decode per title: value in display pixels times `scale` = displacement current -> previous (B -> A)
typedef struct { const char *title; float scale; const char *note; } mv_profile_t;
static const mv_profile_t g_mv_profiles[] = {
    { "CUSA08519", 1.0f, "16_16 FLOAT, display px, current->previous, lag 0 (fit slope 0.99/1.02, R2 0.998/0.975)" },
};
static float mv_profile_scale(const char **note)
{
    for (size_t i = 0; i < sizeof(g_mv_profiles) / sizeof(g_mv_profiles[0]); i++)
        if (gv_same_title(g_title, g_mv_profiles[i].title)) { *note = g_mv_profiles[i].note; return g_mv_profiles[i].scale; }
    *note = "no measured profile: assuming display px, current->previous (the canvas check decides)";
    return 1.0f;
}
static int mv_profile_known(void)
{
    const char *note = "";
    mv_profile_scale(&note);
    return strncmp(note, "no measured", 11) != 0;
}
// submit paths seen by the hooks (kind 0 normal, 1 ForWorkload, 2 SubmitAndFlip, 3 SubmitAndFlipForWorkload, 4 VideoOut flip)
static volatile uint32_t g_ps_calls[5], g_ps_dw[5], g_ps_frames = 0;
// betafix G: submit calls with more than PM4_MAX_ENTRY entries (they were invisible to the scan and the camera until
// gv_big_call): the largest entry count per call (4 s window / session), calls over the cap, of them walked by a scan
static volatile uint32_t g_ps_emax = 0, g_ps_emax_all = 0, g_ps_big = 0, g_ps_big_all = 0, g_ps_big_walked = 0;
// hook-side totals of the frame being built (frame_begin resets), kept for the published scan: calls / entries seen
static uint32_t g_fr_hcalls = 0, g_fr_hentries = 0, g_fr_hbig = 0, g_sc_hcalls = 0, g_sc_hentries = 0, g_sc_hbig = 0;

// ---------------------------------------------------------------------------------------------------------------
// Dynamic resolution: the identified target drawn smaller or larger in the same allocation is the same surface (gvz_check_identity has it for
// the depth). It keeps its generation and what was proven of it. A decode that holds the size itself (px*s) does not
static int g_gvwide_ext;
static int v_resized(const pm4_rt_t *r)
{
    uint32_t sw, sh, tt = r->d.tile, tp = r->d.pitch;
    if (!V.wide || strstr(V.dec.name, "px*s") || r->d.depth || (r->flags & (PM4RT_DISPLAY | PM4RT_MSAA)) || !r->wdraws) return 0;
    (void)pm4_rt_game_tsharp(r, &tt, &tp);
    if (r->d.fmt != V.d.fmt || r->d.num != V.d.num || r->d.alloc_h != V.d.alloc_h || tp != V.d.pitch || tt != V.d.tile) return 0;
    scene_size(&sw, &sh);
    return g_gvwide_ext ? gvw_target_ok_ext(0, r->d.fmt, r->d.num, r->w, r->h, tp, r->d.alloc_h, sw, sh)
                        : gvw_target_ok(0, r->d.fmt, r->d.num, r->w, r->h, tp, r->d.alloc_h, sw, sh);
}
static void v_resize(const pm4_rt_t *r)
{
    __atomic_add_fetch(&V.drs_seq, 1u, __ATOMIC_ACQ_REL);
    V.w = r->w; V.h = r->h;
    __atomic_add_fetch(&V.drs_seq, 1u, __ATOMIC_ACQ_REL);
    V.id_miss = 0u;
    for (int k = 0; k < g_mvc_n; k++) if (g_mvc[k].base == V.addr) { g_mvc[k].w = r->w; g_mvc[k].h = r->h; }
    const uint32_t n = V.drs_n++;
    if (!(n & (n + 1u)))
        lg("GVM velocity target %010llx drawn at %ux%u now: the same surface (dynamic resolution, %u times)\n", (unsigned long long)V.addr, r->w, r->h, V.drs_n);
}
// Two targets at one address in a frame: what lies there at its end is the one drawn last. dir 1: such a later, clean 16_16 target than the
// aliased f->rt[i]; -1: an aliased one that the clean f->rt[i] was drawn over
static int mv_reused(const pm4_frame_t *f, uint32_t i, int dir)
{
    const pm4_rt_t *r = &f->rt[i];
    if (((r->flags & PM4RT_ALIASED) != 0) != (dir > 0)) return 0;
    for (uint32_t j = 0; j < f->nrt; j++) {
        const pm4_rt_t *o = &f->rt[j];
        if (j == i || o->base != r->base || o->d.depth || o->d.fmt != 5u || (o->flags & (PM4RT_DISPLAY | PM4RT_MSAA)) || !o->wdraws) continue;
        if (((o->flags & PM4RT_ALIASED) != 0) == (dir < 0) && (dir > 0 ? o->last_draw > r->last_draw : o->last_draw < r->last_draw)) return 1;
    }
    return 0;
}

// descriptors (same encodings as fg8_table.h make_t / make_v)
static void mk_v(uint32_t *v, uint64_t a, uint32_t nbytes)
{
    v[0] = (uint32_t)a; v[1] = (uint32_t)(a >> 32) & 0xFFFu; v[2] = nbytes; v[3] = 0x00027FAC;
}
// T# of a game target: IMG_DATA_FORMAT = CB FORMAT numbering, IMG_NUM_FORMAT = CB NUMBER_TYPE except SRGB (6 -> 9)
static int mk_t_target(uint32_t *t, uint64_t a, const pm4_desc_t *d, uint32_t w, uint32_t h)
{
    uint32_t dfmt, nfmt;
    if (d->depth) {
        if (d->fmt == 3) { dfmt = 4; nfmt = 7; }          // Z32F -> IMG_DATA_FORMAT_32, FLOAT
        else if (d->fmt == 2) { dfmt = 20; nfmt = 0; }    // Z24 -> IMG_DATA_FORMAT_8_24, UNORM
        else if (d->fmt == 1) { dfmt = 2; nfmt = 0; }     // Z16 -> 16, UNORM
        else return 0;
    } else {
        dfmt = d->fmt; nfmt = d->num == 6 ? 9u : d->num;
        if (nfmt == 4 || nfmt == 5) return 0;             // UINT / SINT: image_load returns raw integers
    }
    if (!w || !h || w > 16384 || h > 16384 || d->pitch < w) return 0;
    t[0] = (uint32_t)(a >> 8);
    t[1] = (uint32_t)((a >> 40) & 0x3Fu) | (dfmt << 20) | (nfmt << 26);
    t[2] = (w - 1u) | ((h - 1u) << 14);
    t[3] = 4u | (5u << 3) | (6u << 6) | (7u << 9) | ((d->tile & 0x1Fu) << 20) | (9u << 28);   // XYZW, tile index, 2D
    t[4] = (d->pitch - 1u) << 13;
    t[5] = 0;
    t[6] = (g_gv_neo > 0 && d->tile != 8u) ? (1u << 24) : 0u;   // PS4 Pro neo=1 16-pipe alt_tile_mode
    t[7] = 0;
    return 1;
}

static uint32_t *ts_eop(uint32_t *p, volatile uint64_t *slot)
{
    uint64_t a = GVA(slot);
    *slot = 0;
    *p++ = PKT3(0x47, 5, 0); *p++ = 0x00000528; *p++ = (uint32_t)a; *p++ = 0x60000000u | ((uint32_t)(a >> 32) & 0xFFFFu);
    *p++ = 0; *p++ = 0;
    return p;
}

// depth probe: output buffers of the next mode 1 / mode 3 / mode 4 capture (0 = the velocity build's GVW grid)
static uint64_t g_cap_out_z = 0, g_cap_out_c = 0, g_cap_out_v = 0;

// One capture: wait for the game's work so far, flush its CB / DB caches over the target, run gvc8 into our grid,
// wait for our dispatch (so the game cannot overwrite the target before we read it), write the done label,
// restore the compute registers the game had set (only when spliced into the game's stream: `rest`).
// mode: 0 velocity -> G, 1 depth -> Z, 2 velocity statistics only. Returns NULL (nothing emitted) on refusal.
static uint32_t *emit_capture(uint32_t *p, int k, uint64_t a, const pm4_desc_t *d, uint32_t w, uint32_t h,
                              uint32_t mode, uint32_t swz, const pm4_csregs_t *rest)
{
    uint32_t *tb = (uint32_t *)GVO(GVO_CTAB + (uint32_t)k * 0x80u);
    uint64_t size = (uint64_t)d->pitch * d->alloc_h * (d->depth ? (d->fmt == 1 ? 2u : 4u) : pm4_cb_bpp(d->fmt));
    if (!size || !mem_ok((uintptr_t)a, (size_t)size, PROT_GPU_READ)) return NULL;   // never point the GPU at a hole
    if (mode == 4) {                                       // mv probe: raw 16-bit channels through a UINT T#
        if (d->depth || d->fmt != 5u || !g_cap_out_v) return NULL;   // 16_16 only (gvc8 packs 2 x 16 bits)
        pm4_desc_t r = *d; r.num = 0;
        if (!mk_t_target(tb, a, &r, w, h)) return NULL;
        tb[1] = (tb[1] & ~(0xFu << 26)) | (4u << 26);      // IMG_NUM_FORMAT_UINT: image_load returns the raw bits
        mk_v(tb + 8, g_cap_out_v, CELLS_W * CELLS_H * 4);
    } else if (!mk_t_target(tb, a, d, w, h)) return NULL;
    if (mode == 4) {
    } else if (mode == 3) {                                // depth probe: colour centre sample, RGBA8 (gvc8 mode 3)
        if (!g_cap_out_c) return NULL;
        mk_v(tb + 8, g_cap_out_c, CELLS_W * CELLS_H * 4);
    } else if (mode == 1) mk_v(tb + 8, g_cap_out_z ? g_cap_out_z : GVA(g_gvw + GVW_Z), CELLS_W * CELLS_H * 8);
    else if (mode == 0) mk_v(tb + 8, GVA(g_gvw + GVW_G), CELLS_W * CELLS_H * 16);
    else mk_v(tb + 8, GVA(g_gvw + GVW_G), 0);                                         // stats only: stores dropped
    volatile uint32_t *st = (volatile uint32_t *)GVO(GVO_CSTAT + (uint32_t)k * 16u);
    st[0] = st[1] = st[2] = st[3] = 0;
    mk_v(tb + 12, GVA(st), 16);
    // gvc8 steps px in 0..1919 (480*4) and py in 0..1079 (270*4), so scale relative to the 1920x1080 reference grid
    float sx = (float)w / 1920.0f, sy = (float)h / 1080.0f;
    tb[16] = mode; tb[17] = swz; memcpy(&tb[18], &sx, 4); memcpy(&tb[19], &sy, 4);
    uint32_t fs = ++g_fseq; if (!fs) fs = ++g_fseq;
    g_ring_seq[k] = fs;
    volatile uint64_t *lb = clbl(k);
    lb[0] = 0; lb[1] = 0;
    uint64_t l0 = GVA(&lb[0]), l1 = GVA(&lb[1]), tbl = GVA(tb), pgm = GVA(g_gpu_ + g_off_gvc8);
    if (rest || d->depth) {
        // flush the colour / depth metadata caches (at EOF build_dcb_flow8 already flushed CB_META + drained EOP)
        *p++ = PKT3(0x46, 1, 0); *p++ = d->depth ? 0x0000002Cu : 0x0000002Eu;   // FLUSH_AND_INV_DB_META / _CB_META
    }
    if (rest) {
        *p++ = PKT3(0x46, 1, 0); *p++ = 0x00000407;                              // CS_PARTIAL_FLUSH
        // end-of-pipe label + wait: every draw before this point has retired (only needed when spliced mid-frame)
        *p++ = PKT3(0x47, 5, 0); *p++ = 0x00000528; *p++ = (uint32_t)l0; *p++ = 0x40000000u | ((uint32_t)(l0 >> 32) & 0xFFFFu); *p++ = fs; *p++ = 0;
        *p++ = PKT3(0x3C, 6, 0); *p++ = 0x13; *p++ = (uint32_t)l0; *p++ = (uint32_t)(l0 >> 32); *p++ = fs; *p++ = 0xFFFFFFFFu; *p++ = 0x0A;
    }
    // CB0..7 + DB dest base, CB + DB action over the target (CP_COHER_CNTL bits 6..14, 25, 26; bit 31 as the game's
    // own 0x82003FC0), then L1/scalar invalidate (at EOF build_dcb_flow8 already wrote back L2).
    *p++ = PKT3(0x58, 6, 0); *p++ = 0x86007FC0u; *p++ = (uint32_t)((size + 255u) >> 8); *p++ = 0;
    *p++ = (uint32_t)(a >> 8); *p++ = (uint32_t)(a >> 40); *p++ = 0x0A;
    if (rest) {
        *p++ = PKT3(0x58, 6, 0); *p++ = 0x80C40000; *p++ = 1; *p++ = 0; *p++ = 0; *p++ = 0; *p++ = 0x0A;
    }
    *p++ = PKT3(0x58, 6, 0); *p++ = 0x88400000; *p++ = 1; *p++ = 0; *p++ = 0; *p++ = 0; *p++ = 0x0A;
    *p++ = PKT3(0x76, 4, 1); *p++ = 0x207; *p++ = 64; *p++ = 1; *p++ = 1;                         // NUM_THREAD 64,1,1
    *p++ = PKT3(0x76, 3, 1); *p++ = 0x240; *p++ = (uint32_t)tbl; *p++ = (uint32_t)(tbl >> 32);   // USER_DATA_0..1
    *p++ = PKT3(0x76, 3, 1); *p++ = 0x20C; *p++ = (uint32_t)(pgm >> 8); *p++ = (uint32_t)(pgm >> 40);   // PGM_LO/HI
    *p++ = PKT3(0x76, 3, 1); *p++ = 0x212; *p++ = gv_rsrc_gvc8[0]; *p++ = gv_rsrc_gvc8[1];             // RSRC1/2
    *p++ = PKT3(0x15, 4, 1); *p++ = 60; *p++ = 34; *p++ = 1; *p++ = 1;                              // 480 x 272 cells
    *p++ = PKT3(0x46, 1, 0); *p++ = 0x00000407;                              // our dispatch done before the game goes on
    *p++ = PKT3(0x47, 5, 0); *p++ = 0x00000528; *p++ = (uint32_t)l1; *p++ = 0x40000000u | ((uint32_t)(l1 >> 32) & 0xFFFFu); *p++ = fs; *p++ = 0;
    if (rest) {
        // the game may set a compute shader once and dispatch it several times: give it back what it had.
        // Registers it never set this frame still hold OUR values from the previous frame's passes, as they
        // always did since mode 6, so they need nothing.
        for (int i = 0; i < PM4_NCS; i++)
            if (rest->known & (1u << i)) { *p++ = PKT3(0x76, 2, 1); *p++ = pm4_cs_reg_idx[i]; *p++ = rest->v[i]; }
    }
    return p;
}

// one spliced fragment = one DCB entry of its own (never inside game memory)
static int frag_capture(void **d, uint32_t *s, uint64_t a, const pm4_desc_t *dd, uint32_t w, uint32_t h,
                        uint32_t mode, uint32_t swz, const pm4_csregs_t *rest, int *slot_out)
{
    int k = ring_take();
    if (k < 0) return 0;
    uint32_t *p0 = (uint32_t *)GVO(GVO_FRAG + (uint32_t)k * 0x400u), *p = emit_capture(p0, k, a, dd, w, h, mode, swz, rest);
    if (!p) { g_ring_seq[k] = 0; return 0; }
    *d = p0; *s = (uint32_t)(p - p0) * 4u;
    if (slot_out) *slot_out = k;
    R.nfrag++;
    return 1;
}

// ---- depth probe, submit thread ----
// one probe fragment (own DCB entry): GPU timestamp, capture into ring slot s (part 0 depth / mv candidate A,
// 1 colour, 2 mv candidate B), timestamp
static int probe_frag(void **fd, uint32_t *fsz, uint64_t a, const pm4_desc_t *dd, uint32_t w, uint32_t h, uint32_t mode,
                      int s, int part, const pm4_csregs_t *rest, int *k_out, uint32_t *fs_out)
{
    int k = ring_take();
    if (k < 0) return 0;
    uint32_t *p0 = (uint32_t *)GVO(GVO_FRAG + (uint32_t)k * 0x400u), *p = p0;
    volatile uint64_t *ts = (volatile uint64_t *)GVO(part == 2 ? GVO_PD_B + (uint32_t)s * 16u
                                                               : GVO_PD + (uint32_t)s * 32u + (uint32_t)part * 16u);
    ts[1] = 0;
    p = ts_eop(p, &ts[0]);
    g_cap_out_z = GVA(g_pdr + (uint32_t)s * PD_SLOT_SZ);
    g_cap_out_c = GVA(g_pdr + (uint32_t)s * PD_SLOT_SZ + PD_C_OFF);
    g_cap_out_v = GVA(g_pdr + (uint32_t)s * PD_SLOT_SZ + (part == 2 ? PD_MV_B : 0u));
    uint32_t *q = emit_capture(p, k, a, dd, w, h, mode, 0, rest);
    g_cap_out_z = g_cap_out_c = g_cap_out_v = 0;
    if (!q) { g_ring_seq[k] = 0; ts[0] = 0; return 0; }
    q = ts_eop(q, &ts[1]);
    *fd = p0; *fsz = (uint32_t)(q - p0) * 4u;
    *k_out = k; *fs_out = g_ring_seq[k];
    R.nfrag++;
    return 1;
}

// frame_begin: claim a ring slot for this frame while a dump is wanted. Returns 1 = track the depth target.
static int probe_frame_begin(void)
{
    g_pd_cur = -1;
    if (__atomic_load_n(&g_pd_want, __ATOMIC_ACQUIRE) <= 0 || g_pd_mem != 1 || !R.cfg.depth_on) return 0;
    int s = (int)(g_pd_next % PD_SLOTS);
    pd_slot_t *d = &g_pd[s];
    if (__atomic_load_n(&d->st, __ATOMIC_ACQUIRE) != 0) { g_pd_ringfull++; return 0; }   // IO thread still writing it
    d->frame = R.frames; d->idx = g_pd_claimed++;
    d->zhow = PDZ_NONE; d->zk = d->ck = -1; d->zfs = d->cfs = 0;
    d->zaddr = d->caddr = 0; d->zw = d->zh = d->zord_seen = d->rewritten = 0; d->cidx = 0xFFFFFFFFu;
    d->walk_us = d->dwords = d->calls = d->draws = 0; d->cpu_t = 0;
    d->bk = -1; d->bfs = 0; d->baddr = 0;
    g_pd_next++;
    __atomic_sub_fetch(&g_pd_want, 1, __ATOMIC_ACQ_REL);
    __atomic_store_n(&d->st, 1, __ATOMIC_RELEASE);
    g_pd_cur = s;
    return 1;
}

// gv_rewrite: the depth target is about to be overwritten (alias) in this call: capture it in our own entry
static int probe_splice_frag(void **fd, uint32_t *fsz, uint64_t a, uint32_t w, uint32_t h, const pm4_csregs_t *rest, int *sl)
{
    if (g_pd_cur < 0) return 0;
    pd_slot_t *d = &g_pd[g_pd_cur];
    if (g_mv ? !probe_frag(fd, fsz, a, &MVD.c[0].cap, w, h, 4, g_pd_cur, 0, rest, &d->zk, &d->zfs)
             : !probe_frag(fd, fsz, a, &R.cfg.zcap, w, h, 1, g_pd_cur, 0, rest, &d->zk, &d->zfs)) return 0;
    *sl = d->zk;
    return 1;
}

// first submit call of the next frame: depth (if it was never overwritten last frame) + the colour frame that was
// flipped, before any game command of this frame. Two own entries in front of the game's. Returns how many.
static uint32_t probe_prepend(void **od, uint32_t *os, void **oc, uint32_t *ocs, uint32_t count, int is_flip)
{
    if (count + (g_mv ? 3u : 2u) > (is_flip ? GV_MAXE - 1u : GV_MAXE)) return 0;   // no room in this call: try the next one
    int s = g_pd_pend;
    pd_slot_t *d = &g_pd[s];
    g_pd_pend = -1;
    uint32_t n = 0;
    pm4_csregs_t none;
    memset(&none, 0, sizeof(none));   // full wait recipe (CS partial flush + EOP wait), no game registers to give back
    if (g_mv) {
        // A: unless spliced before an overwrite last frame, copy it now (also when the walk could not prove that it
        // survived: zhow stays in the meta file as the diagnosis); B: always now, at its scanned address
        if (d->zk < 0 && MVD.n > 0) {
            const mv_cand_t *c = &MVD.c[0];
            uint64_t a = d->zhow == PDZ_NEXT && d->zaddr ? d->zaddr : c->base;
            uint32_t w = d->zhow == PDZ_NEXT && d->zw ? d->zw : c->w, h = d->zhow == PDZ_NEXT && d->zh ? d->zh : c->h;
            if (probe_frag(&od[n], &os[n], a, &c->cap, w, h, 4, s, 0, &none, &d->zk, &d->zfs)) {
                d->zaddr = a; d->zw = w; d->zh = h;
                oc[n] = NULL; ocs[n] = 0; n++;
            } else d->zhow = PDZ_REFUSED;
        }
        if (MVD.n > 1) {
            const mv_cand_t *c = &MVD.c[1];
            if (probe_frag(&od[n], &os[n], c->base, &c->cap, c->w, c->h, 4, s, 2, &none, &d->bk, &d->bfs)) {
                d->baddr = c->base;
                oc[n] = NULL; ocs[n] = 0; n++;
            }
        }
    } else if (d->zhow == PDZ_NEXT) {
        if (probe_frag(&od[n], &os[n], d->zaddr, &R.cfg.zcap, d->zw, d->zh, 1, s, 0, &none, &d->zk, &d->zfs)) {
            oc[n] = NULL; ocs[n] = 0; n++;
        } else d->zhow = PDZ_REFUSED;
    }
    if (d->caddr && g_pd_dfmt == 10u && g_pd_dpitch >= g_dw) {
        pm4_desc_t cd = { 0u, 10u, 0u, g_pd_dpitch, g_dh, g_pd_dtile };   // 8_8_8_8 UNORM, display tiling
        if (probe_frag(&od[n], &os[n], d->caddr, &cd, g_dw, g_dh, 3, s, 1, &none, &d->ck, &d->cfs)) {
            oc[n] = NULL; ocs[n] = 0; n++;
        }
    }
    d->cpu_t = sceKernelGetProcessTime();
    __atomic_store_n(&d->st, 3, __ATOMIC_RELEASE);
    return n;
}

// gv_frame_end: how the depth of this frame was (or will be) captured; the colour comes at the next frame's start
static void probe_frame_end(void)
{
    pd_slot_t *d = &g_pd[g_pd_cur];
    pm4_track_t *k = &R.pf.trk;
    d->walk_us = R.pf.us; d->dwords = R.pf.dwords; d->calls = R.pf.calls; d->draws = R.pf.draws;
    d->zord_seen = k->ord_seen; d->rewritten = k->rewritten;
    if (d->zhow == PDZ_NONE) {
        if (R.pf.abort || R.incomplete) d->zhow = PDZ_ABORT;
        else if (!k->written) d->zhow = PDZ_UNWRITTEN;
        else if (k->aliased) d->zhow = PDZ_ALIASED;
        else { d->zhow = PDZ_NEXT; d->zaddr = k->addr; d->zw = k->w; d->zh = k->h; }
    }
    uint32_t fi = g_pd_flip_idx;
    d->cidx = fi;
    d->caddr = fi < (uint32_t)g_ndisp ? g_disp[fi] : 0;
    if (g_pd_pend >= 0) __atomic_store_n(&g_pd[g_pd_pend].st, 3, __ATOMIC_RELEASE);   // never got its next frame
    __atomic_store_n(&d->st, 2, __ATOMIC_RELEASE);
    g_pd_pend = g_pd_cur;
    g_pd_cur = -1;
}

// loading-screen gate (gv.h gv_load_step): dwords of this frame's hooks, latched at the flip
static volatile uint32_t g_load_frame_dw = 0, g_load_last_dw = 0, g_load_on = 0, g_load_low = 0, g_load_high = 0;

#define GV_LOAD_MAX_DCB 16u
#define GV_LOAD_MAX_PKTS 16384u
#define GV_LOAD_MAX_HOPS 64u
#define GV_LOAD_MAX_STEPS 65536u
typedef struct { const uint32_t *p; uint32_t dw; uint32_t seq; } gv_load_dcb_t;
typedef struct { gv_load_dcb_t e[GV_LOAD_MAX_DCB]; uint32_t n; uint32_t dw; mcache_t mcl; } gv_load_ctx_t;
static gv_load_dcb_t g_load_dcb[GV_LOAD_MAX_DCB];
static volatile uint32_t g_load_ndcb = 0, g_load_lock = 0, g_load_seq = 1u;

static int gv_load_ib_seen(const uint64_t *seen, uint32_t nseen, uint64_t a)
{
    for (uint32_t i = 0; i < nseen; i++) if (seen[i] == a) return 1;
    return 0;
}

static void gv_load_walk_one(mcache_t *mcl, const uint32_t *cur, uint32_t sz, int depth, uint32_t *pkts, uint32_t *hops,
                             uint32_t *steps, uint64_t *seen, uint32_t *nseen, uint32_t *dw_io)
{
    uint32_t q = 0;
    while (q < sz && *pkts < GV_LOAD_MAX_PKTS && *steps < GV_LOAD_MAX_STEPS && *dw_io < GV_LOAD_DW) {
        (*steps)++;
        uint32_t h = cur[q], t = h >> 30;
        if (t == 2u) { q++; continue; }
        if (t == 0u) {
            uint32_t n0 = ((h >> 16) & 0x3FFFu) + 2u;
            if (n0 > sz - q) break;
            q += n0;
            continue;
        }
        if (t != 3u) break;
        (*pkts)++;
        uint32_t op = (h >> 8) & 0xFFu, cnt = (h >> 16) & 0x3FFFu;
        uint32_t n = (op == 0x10u && cnt == 0x3FFFu) ? 1u : cnt + 2u;
        if (n > sz - q) break;
        if (op == 0x3Fu && n >= 4u) {
            uint64_t ib_a = (uint64_t)(cur[q + 1u] & ~3u) | ((uint64_t)(cur[q + 2u] & 0xFFFFu) << 32);
            uint32_t ib_sz = cur[q + 3u] & 0xFFFFFu, chain = (cur[q + 3u] >> 20) & 1u;
            if (ib_sz > 0u && ib_sz <= 0x100000u && !(ib_a & 3u) && ib_a >= 0x100000ull && ib_a < (1ull << 47)) {
                if (chain) {
                    uint32_t tail = sz - (q + n);
                    uint32_t base = *dw_io > tail ? *dw_io - tail : 0u;
                    *dw_io = base > (0xFFFFFFFFu - ib_sz) ? 0xFFFFFFFFu : base + ib_sz;
                    if (*dw_io >= GV_LOAD_DW) return;
                    if (*hops >= GV_LOAD_MAX_HOPS || ib_a == (uint64_t)(uintptr_t)cur ||
                        gv_load_ib_seen(seen, *nseen, ib_a) ||
                        !mem_okc(mcl, (uintptr_t)ib_a, (size_t)ib_sz * 4u, PROT_CPU_READ))
                        break;
                    if (*nseen < GV_LOAD_MAX_HOPS) seen[(*nseen)++] = ib_a;
                    cur = (const uint32_t *)(uintptr_t)ib_a;
                    sz = ib_sz;
                    q = 0;
                    (*hops)++;
                    continue;
                } else {
                    *dw_io = *dw_io > (0xFFFFFFFFu - ib_sz) ? 0xFFFFFFFFu : *dw_io + ib_sz;
                    if (*dw_io >= GV_LOAD_DW) return;
                    if (depth < 4 && *hops < GV_LOAD_MAX_HOPS && !gv_load_ib_seen(seen, *nseen, ib_a) &&
                        mem_okc(mcl, (uintptr_t)ib_a, (size_t)ib_sz * 4u, PROT_CPU_READ)) {
                        if (*nseen < GV_LOAD_MAX_HOPS) seen[(*nseen)++] = ib_a;
                        (*hops)++;
                        gv_load_walk_one(mcl, (const uint32_t *)(uintptr_t)ib_a, ib_sz, depth + 1, pkts, hops, steps, seen, nseen, dw_io);
                        if (*dw_io >= GV_LOAD_DW) return;
                    }
                }
            }
        }
        q += n;
    }
}

static void gv_load_ib_walk_cb(void *arg)
{
    gv_load_ctx_t *ctx = (gv_load_ctx_t *)arg;
    uint32_t pkts = 0, hops = 0, steps = 0, nseen = 0;
    uint64_t seen[GV_LOAD_MAX_HOPS];
    memset(seen, 0, sizeof(seen));
    ctx->mcl.n = 0;
    for (uint32_t i = 0; i < ctx->n && ctx->dw < GV_LOAD_DW && pkts < GV_LOAD_MAX_PKTS && steps < GV_LOAD_MAX_STEPS; i++) {
        const uint32_t *cur = ctx->e[i].p;
        uint32_t sz = ctx->e[i].dw;
        if (!cur || !sz || sz > 0x100000u || ((uintptr_t)cur & 3u)) continue;
        if (!mem_okc(&ctx->mcl, (uintptr_t)cur, (size_t)sz * 4u, PROT_CPU_READ)) continue;
        gv_load_walk_one(&ctx->mcl, cur, sz, 0, &pkts, &hops, &steps, seen, &nseen, &ctx->dw);
    }
}

static volatile int g_gv_load_gate = 1;
void gv_set_load_gate(int on) { __atomic_store_n(&g_gv_load_gate, on ? 1 : 0, __ATOMIC_RELEASE); }
static uint32_t gv_load_resolve_ibs(uint32_t dw)
{
    if (!__atomic_load_n(&g_gv_load_gate, __ATOMIC_RELAXED)) return dw;
    static gv_load_ctx_t ctx;   /* single flip-thread consumer, off fiber stack */
    ctx.n = 0;
    ctx.dw = dw;
    uint32_t cur_seq = __atomic_fetch_add(&g_load_seq, 1u, __ATOMIC_ACQ_REL);
    int got = 0;
    for (int sp = 0; sp < 512; sp++) {
        if (__atomic_exchange_n(&g_load_lock, 1u, __ATOMIC_ACQUIRE) == 0u) { got = 1; break; }
    }
    if (got) {
        uint32_t n = __atomic_load_n(&g_load_ndcb, __ATOMIC_RELAXED);
        if (n > GV_LOAD_MAX_DCB) n = GV_LOAD_MAX_DCB;
        uint32_t keep = 0u, out_n = 0u;
        for (uint32_t i = 0; i < n; i++) {
            if (g_load_dcb[i].seq <= cur_seq) {
                if (g_load_dcb[i].seq == cur_seq) ctx.e[out_n++] = g_load_dcb[i];
            } else {
                g_load_dcb[keep++] = g_load_dcb[i];
            }
        }
        ctx.n = out_n;
        __atomic_store_n(&g_load_ndcb, keep, __ATOMIC_RELAXED);
        __atomic_store_n(&g_load_lock, 0u, __ATOMIC_RELEASE);
    }
    if (ctx.dw >= GV_LOAD_DW || ctx.n == 0u) return ctx.dw;
    (void)vcfg_probe_call(gv_load_ib_walk_cb, &ctx);
    return ctx.dw;
}

void gv_note_submit_dcb(uint32_t count, void *const *dcb, const uint32_t *dcbSz)
{
    if (!g_probe || !__atomic_load_n(&g_gv_load_gate, __ATOMIC_RELAXED) || !dcb || !dcbSz || !count) return;
    if (__atomic_load_n(&g_load_frame_dw, __ATOMIC_RELAXED) >= GV_LOAD_DW) return;
    int got = 0;
    for (int sp = 0; sp < 256; sp++) {
        if (__atomic_exchange_n(&g_load_lock, 1u, __ATOMIC_ACQUIRE) == 0u) { got = 1; break; }
    }
    if (!got) return;
    uint32_t seq = __atomic_load_n(&g_load_seq, __ATOMIC_RELAXED);
    uint32_t n = __atomic_load_n(&g_load_ndcb, __ATOMIC_RELAXED);
    if (n > GV_LOAD_MAX_DCB) n = GV_LOAD_MAX_DCB;
    uint32_t keep = 0u;
    for (uint32_t i = 0; i < n; i++) {
        if (g_load_dcb[i].seq >= seq) g_load_dcb[keep++] = g_load_dcb[i];
    }
    n = keep;
    for (uint32_t i = 0; i < count && i < 64u && n < GV_LOAD_MAX_DCB; i++) {
        if (dcb[i] && !((uintptr_t)dcb[i] & 3u) && dcbSz[i] >= 16u) {
            g_load_dcb[n].p = (const uint32_t *)dcb[i];
            g_load_dcb[n].dw = dcbSz[i] / 4u;
            g_load_dcb[n].seq = seq;
            n++;
        }
    }
    __atomic_store_n(&g_load_ndcb, n, __ATOMIC_RELAXED);
    __atomic_store_n(&g_load_lock, 0u, __ATOMIC_RELEASE);
}

void gv_note_submit(int kind, uint32_t count, const uint32_t *dcbSz)
{
    if (!g_probe || kind < 0 || kind > 4) return;
    uint32_t dw = 0;
    for (uint32_t i = 0; dcbSz && i < count && i < 4096u; i++) dw += dcbSz[i] / 4u;   // betafix G: every entry (was 64)
    __atomic_add_fetch(&g_load_frame_dw, dw, __ATOMIC_RELAXED);   // before the locked return: the gate runs after the lock
    if (__atomic_load_n(&g_search_locked, __ATOMIC_RELAXED)) return;
    if (count > __atomic_load_n(&g_ps_emax, __ATOMIC_RELAXED)) __atomic_store_n(&g_ps_emax, count, __ATOMIC_RELAXED);
    if (count > __atomic_load_n(&g_ps_emax_all, __ATOMIC_RELAXED)) __atomic_store_n(&g_ps_emax_all, count, __ATOMIC_RELAXED);
    if (count > PM4_MAX_ENTRY) { __atomic_add_fetch(&g_ps_big, 1u, __ATOMIC_RELAXED); __atomic_add_fetch(&g_ps_big_all, 1u, __ATOMIC_RELAXED); }
    __atomic_add_fetch(&g_ps_calls[kind], 1u, __ATOMIC_RELAXED);
    __atomic_add_fetch(&g_ps_dw[kind], dw, __ATOMIC_RELAXED);
}

void gv_note_flip_dt(uint64_t t_now)
{
    if (!g_probe || !t_now) return;
    uint64_t prev = __atomic_exchange_n(&g_flip_t_prev, t_now, __ATOMIC_RELAXED);
    if (prev && t_now > prev) {
        uint64_t dt = t_now - prev;
        if (dt <= 250000ull) {
            uint32_t old = __atomic_load_n(&g_flip_dt_us, __ATOMIC_RELAXED), next = (uint32_t)dt;
            if (old) next = next >= old ? ((old + next) >> 1) : (uint32_t)(((uint64_t)old * 7ull + next) >> 3);
            __atomic_store_n(&g_flip_dt_us, next, __ATOMIC_RELAXED);
        }
    }
}

void gv_frame_flip(uint32_t index, uint32_t pitch, uint32_t tile, uint32_t dfmt, uint32_t ticks_per_ms)
{
    if (!g_probe) return;
    g_pd_flip_idx = index; g_pd_dpitch = pitch; g_pd_dtile = tile; g_pd_dfmt = dfmt;
    if (ticks_per_ms) g_pd_rate = ticks_per_ms;
    gv_note_flip_dt(sceKernelGetProcessTime());
    {
        uint32_t dw = __atomic_exchange_n(&g_load_frame_dw, 0u, __ATOMIC_RELAXED), low = g_load_low, high = g_load_high;
        dw = gv_load_resolve_ibs(dw);
        int on = gv_load_step((int)g_load_on, dw, &low, &high);
        g_load_low = low; g_load_high = high;
        __atomic_store_n(&g_load_last_dw, dw, __ATOMIC_RELAXED);
        __atomic_store_n(&g_load_on, (uint32_t)on, __ATOMIC_RELEASE);
    }
    if (__atomic_load_n(&g_search_locked, __ATOMIC_RELAXED)) return;
    __atomic_add_fetch(&g_ps_frames, 1u, __ATOMIC_RELAXED);
}

int gv_loading_now(void)
{
    return g_probe && __atomic_load_n(&g_load_on, __ATOMIC_ACQUIRE) ? 1 : 0;
}

void gv_loading_info(uint32_t *dw, uint32_t *held)
{
    if (dw) *dw = __atomic_load_n(&g_load_last_dw, __ATOMIC_RELAXED);
    if (held) *held = g_load_on ? g_load_low : g_load_high;
}

// ---------------------------------------------------------------------------------------------------------------
static int gv_parse_kv_uint(const char *s, const char *key, unsigned *out)
{
    size_t klen = strlen(key);
    if (strncmp(s, key, klen) != 0) return 0;
    s += klen;
    while (*s == ' ' || *s == '\t') s++;
    if (*s != '=') return 0;
    s++;
    while (*s == ' ' || *s == '\t') s++;
    if (*s < '0' || *s > '9') return 0;
    uint64_t v = 0;
    while (*s >= '0' && *s <= '9') {
        v = v * 10u + (uint64_t)(*s - '0');
        if (v > 0xFFFFFFFFull) return 0;
        s++;
    }
    *out = (unsigned)v;
    return 1;
}

static int gv_ini_check(const char *path, int *mode_io, int *gv_io)
{
    int fd = sceKernelOpen(path, 0, 0);
    if (fd < 0) return 0;
    static char buf[1024];
    long n = (long)sceKernelRead(fd, buf, sizeof(buf) - 1);
    sceKernelClose(fd);
    if (n <= 0) return 0;
    buf[n] = 0;
    char *p = buf;
    while (*p) {
        while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n') p++;
        if (!*p) break;
        char *eol = p;
        while (*eol && *eol != '\r' && *eol != '\n') eol++;
        char saved = *eol;
        *eol = 0;
        if (*p != ';' && *p != '#' && *p != '[') {
            unsigned v = 0;
            if (gv_parse_kv_uint(p, "mode", &v)) *mode_io = (int)v;
            else if (gv_parse_kv_uint(p, "game_vectors", &v)) *gv_io = (v != 0);
        }
        if (!saved) break;
        p = eol + 1;
    }
    return 1;
}

static void *(*g_gv_alloc)(size_t, size_t, int) = NULL;

static int gv_ensure_mem(void)
{
    if (g_gvw && g_gvo) return 1;
    if (!g_gv_alloc) return 0;
    if (!g_gvw) g_gvw = (uint8_t *)g_gv_alloc(GVW_SZ, 0x10000, 3 /*WC_GARLIC*/);
    if (!g_gvw) g_gvw = (uint8_t *)g_gv_alloc(GVW_SZ, 0x10000, 0);
    if (!g_gvo) g_gvo = (uint8_t *)g_gv_alloc(GVO_SZ, 0x10000, 0 /*WB_ONION*/);
    if (!g_gvw || !g_gvo) {
        lg("GV: memory unavailable (gvw=%p gvo=%p), velocity off\n", (void *)g_gvw, (void *)g_gvo);
        return 0;
    }
    lg("GV: memory ready (late), gvw=%p gvo=%p\n", (void *)g_gvw, (void *)g_gvo);
    return 1;
}

static void gv_read_title(void)
{
    {   // title id + app version for the profile and per-game config name (GoldHEN SDK: current process)
        struct proc_info pi;
        memset(&pi, 0, sizeof(pi));
        if (sys_sdk_proc_info(&pi) == 0 && pi.titleid[0]) {
            int ok = 1;
            for (int i = 0; i < 15 && pi.titleid[i]; i++) {
                char c = pi.titleid[i];
                if (!((c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9'))) ok = 0;
            }
            if (ok) { memcpy(g_title, pi.titleid, 15); g_title[15] = 0; }
            memcpy(g_appver, pi.version, 6); g_appver[6] = 0;
            for (int i = 0; i < 6; i++) if (g_appver[i] && (g_appver[i] < 32 || g_appver[i] > 126)) g_appver[i] = '?';
        }
    }
}

int gv_load(void *(*alloc)(size_t, size_t, int))
{
    gv_read_title();
    int mode = 8, want = 1;
    int fd = sceKernelOpen(GV_DIR "/inject", 0, 0);
    char b[16] = { 0 };
    long n = fd >= 0 ? (long)sceKernelRead(fd, b, 15) : 0;
    if (fd >= 0) sceKernelClose(fd);
    if (n >= 1 && b[0] >= '0' && b[0] <= '8') mode = b[0] - '0';
    for (long i = 0; i < n; i++) if (b[i] == 'v') want = 1;
    gv_ini_check(GV_DIR "/config.ini", &mode, &want);
    if (g_title[0] && strcmp(g_title, "UNKNOWN") != 0) {
        char cpath[96];
        snprintf(cpath, sizeof(cpath), GV_DIR "/config-%s.ini", g_title);
        gv_ini_check(cpath, &mode, &want);
    }
    (void)want;
    if (mode != 8 || g_search_shut) return 0;
    g_gv_alloc = alloc;
    memset(&R, 0, sizeof(R));
    R.pf.readable = pm4_readable; R.pf.readable_fresh = pm4_readable_fresh; R.pf.region_end = pm4_region_end; R.pf.clock = pm4_clock;
    R.pf.budget_us = 3000; R.pf.max_dwords = 8u << 20;
    g_gv_neo = sceKernelIsNeoMode() ? 1 : 0;
    g_armed = 1;
    klog("[bb_probe] gv: armed (deferred alloc), title %s ver %s\n", g_title, g_appver);
    return 1;
}
int gv_armed(void) { return g_armed; }

// canvas build: the depth probe is armed only when /data/bb_probe/depth_probe exists and lists this title (or '*').
// Tokens (spaces, commas or new lines): CUSAxxxxx | * (unless star == 0) | split (allow cutting inside a DCB entry at the alias point) |
// mv (dumps capture the game's velocity candidates instead of the depth) | mv=<hex address> (pin a candidate, up to 2).
// No memory is taken here; the 4.6 MB ring + 384 KB of command memory come at the first dump (gv_io_tick).
// 1 = the title (or '*') is listed in the file; *split set by the 'split' token. -1 = no file. A CUSA of the title's
// regional family (overlay/title_families.h) counts as the title; *fam_only (if not NULL) = 1 when only such one
// matched (not the exact id, not '*'): mv= pins of the file are then a hint only (g_mv_pin_hint).
static int list_has_title(const char *path, int *split, int *mv, int star, int *fam_only)
{
    int fd = sceKernelOpen(path, 0, 0);
    if (fd < 0) return -1;
    char b[256];
    long n = (long)sceKernelRead(fd, b, sizeof(b) - 1);
    sceKernelClose(fd);
    if (n < 0) n = 0;
    b[n] = 0;
    int match = 0, exact = 0;
    size_t tlen = strlen(g_title);
    for (const char *p = b; *p;) {
        while (*p == ' ' || *p == ',' || *p == '\t' || *p == '\r' || *p == '\n') p++;
        if (!*p) break;
        const char *e = p;
        while (*e && *e != ' ' && *e != ',' && *e != '\t' && *e != '\r' && *e != '\n') e++;
        size_t len = (size_t)(e - p);
        if (len == 1 && p[0] == '*') { if (star) match = exact = 1; }
        else if (len == tlen && strncmp(p, g_title, len) == 0) match = exact = 1;
        else if (len == 9 && strncmp(p, "CUSA", 4) == 0) {   // a CUSA of the same regional family
            char id[10];
            memcpy(id, p, 9); id[9] = 0;
            if (gv_same_title(id, g_title)) match = 1;
        }
        p = e;
    }
    if (match && (split || mv)) {
        for (const char *l = b; *l;) {
            const char *le = l;
            while (*le && *le != '\n') le++;
            int ltitles = 0, lmatch = 0, lexact = 0;
            for (const char *p = l; p < le;) {
                while (p < le && (*p == ' ' || *p == ',' || *p == '\t' || *p == '\r')) p++;
                const char *e = p;
                while (e < le && *e != ' ' && *e != ',' && *e != '\t' && *e != '\r') e++;
                size_t len = (size_t)(e - p);
                if (len == 1 && p[0] == '*') { ltitles = 1; if (star) lmatch = lexact = 1; }
                else if (len == tlen && strncmp(p, g_title, len) == 0) { ltitles = 1; lmatch = lexact = 1; }
                else if (len == 9 && strncmp(p, "CUSA", 4) == 0) {
                    char id[10];
                    memcpy(id, p, 9); id[9] = 0;
                    ltitles = 1;
                    if (gv_same_title(id, g_title)) lmatch = 1;
                }
                p = e;
            }
            if ((exact ? lexact : lmatch) || !ltitles) {
                for (const char *p = l; p < le;) {
                    while (p < le && (*p == ' ' || *p == ',' || *p == '\t' || *p == '\r')) p++;
                    const char *e = p;
                    while (e < le && *e != ' ' && *e != ',' && *e != '\t' && *e != '\r') e++;
                    size_t len = (size_t)(e - p);
                    if (len == 5 && strncmp(p, "split", 5) == 0) { if (split) *split = 1; }
                    else if (len == 2 && strncmp(p, "mv", 2) == 0) { if (mv) *mv = 1; }
                    else if (len > 3 && strncmp(p, "mv=", 3) == 0 && mv) {
                        *mv = 1;
                        uint64_t a = 0; int ok = 1;
                        const char *q = p + 3;
                        if (e - q > 2 && q[0] == '0' && (q[1] == 'x' || q[1] == 'X')) q += 2;
                        for (; q < e; q++) {
                            char ch = *q; uint32_t v;
                            if (ch >= '0' && ch <= '9') v = (uint32_t)(ch - '0');
                            else if (ch >= 'a' && ch <= 'f') v = (uint32_t)(ch - 'a' + 10);
                            else if (ch >= 'A' && ch <= 'F') v = (uint32_t)(ch - 'A' + 10);
                            else { ok = 0; break; }
                            a = (a << 4) | v;
                        }
                        if (ok && a && g_mv_npin < MV_MAX) g_mv_pin[g_mv_npin++] = a;
                    }
                    p = e;
                }
            }
            l = *le ? le + 1 : le;
        }
    }
    if (fam_only) *fam_only = match && !exact;
    return match;
}

// gv_wide flag file: a title token of a line matches this title (exact, a CUSA of its family, '*')
static int mvw_title_match(const char *t, uint32_t len, void *u)
{
    (void)u;
    if (len == 1u && t[0] == '*') return 1;
    if (len != 9u) return 0;
    char id[10];
    memcpy(id, t, 9); id[9] = 0;
    return gv_same_title(id, g_title);
}
// mv_fg flag file: 1 = an mv=<hex> pin applies to this title as a pin of its own: on a line that names the exact title
// (or '*'), or on a line without a title when the file lists the title itself (not only a CUSA of its family: those
// pins are a hint, g_mv_pin_hint). Pins on other titles' lines do not count (one file holds every title:
// "CUSA08519 mv=08c2610000\nCUSA13323\n" - CUSA08519 pinned, CUSA13323 searched by default).
static int mvfg_own_pin(const char *path, int fam_only)
{
    int fd = sceKernelOpen(path, 0, 0);
    if (fd < 0) return 0;
    char b[256];   // as list_has_title reads it
    long n = (long)sceKernelRead(fd, b, sizeof(b) - 1);
    sceKernelClose(fd);
    if (n < 0) n = 0;
    b[n] = 0;
    for (const char *l = b; *l;) {
        const char *le = l;
        while (*le && *le != '\n') le++;
        int titles = 0, exact = 0, pin = 0;
        for (const char *q = l; q < le;) {
            while (q < le && (*q == ' ' || *q == ',' || *q == '\t' || *q == '\r')) q++;
            const char *e = q;
            while (e < le && *e != ' ' && *e != ',' && *e != '\t' && *e != '\r') e++;
            size_t len = (size_t)(e - q);
            if (len == 1 && q[0] == '*') { titles = 1; exact = 1; }
            else if (len == 9 && strncmp(q, "CUSA", 4) == 0) { titles = 1; if (strncmp(q, g_title, 9) == 0 && !g_title[9]) exact = 1; }
            else if (len > 3 && strncmp(q, "mv=", 3) == 0) {
                const char *h = q + 3;
                if (e - h > 2 && h[0] == '0' && (h[1] == 'x' || h[1] == 'X')) h += 2;
                int ok = h < e, nz = 0;
                for (const char *c = h; c < e && ok; c++) {
                    ok = (*c >= '0' && *c <= '9') || (*c >= 'a' && *c <= 'f') || (*c >= 'A' && *c <= 'F');
                    nz |= *c != '0';
                }
                pin |= ok && nz;
            }
            q = e;
        }
        if (pin && (exact || (!titles && !fam_only))) return 1;
        l = *le ? le + 1 : le;
    }
    return 0;
}

// the classic profile of the title (state accepted, 16_16) into g_gvwc (raw kernel IO: runs inside plugin_load)
static void mvw_profile_load(void)
{
    char path[96];
    static char text[2048];
    snprintf(path, sizeof(path), GV_PROF_DIR "/%s.ini", g_title);
    int fd = sceKernelOpen(path, 0, 0);
    if (fd >= 0) {
        long n = (long)sceKernelRead(fd, text, sizeof(text) - 1);
        sceKernelClose(fd);
        if (n > 0) {
            text[n] = 0;
            gvw_profile(&g_gvwc, text);
        }
    }
}

// gv_wide: 1 = /data/bb_probe/gv_wide lists the title (or '*'); its tokens (gvw_token) and the classic profile of the
// title (state accepted, 16_16) go to g_gvwc. dflt: the title is searched by default anyway (mv_fg without a pin)
static int mvw_load(int dflt)
{
    int w = list_has_title(GV_DIR "/gv_wide", NULL, NULL, 0, NULL);   // '*' would arm the scanner for every game
    if (w == 0 && !dflt) klog("[bb_probe] gv_wide file present, title %s not listed: standard game-vector gate\n", g_title);
    if (w != 1) return 0;
    memset(&g_gvwc, 0, sizeof(g_gvwc));
    char b[256];
    int fd = sceKernelOpen(GV_DIR "/gv_wide", 0, 0);
    long n = fd >= 0 ? (long)sceKernelRead(fd, b, sizeof(b) - 1) : 0;
    if (fd >= 0) sceKernelClose(fd);
    if (n < 0) n = 0;
    b[n] = 0;
    gvw_tokens(&g_gvwc, b, mvw_title_match, NULL);   // tokens of this title's lines (and of lines without a title)
    mvw_profile_load();
    klog("[bb_probe] gv_wide: title %s listed (%s, decode %s, profile %s, walk %u ms)\n", g_title,
         g_gvwc.diag ? "diag: log only, the frame generator does not use wide targets" : "wide targets used",
         g_gvwc.forced ? "dec= token" : "hypotheses", g_gvwc.prof ? "accepted 16_16" : "none",
         g_gvwc.walk_ms ? g_gvwc.walk_ms : 10u);
    return 1;
}

// gv_scan (gv.h): 1 = /data/bb_probe/gv_scan lists the title (or '*', or a CUSA of its family); tokens anywhere in the
// file: min=<1..120> minutes of search, cpu=<100..60000> ms of scan-walk CPU before the search gives up
static int scan_load(void)
{
    int s = list_has_title(GV_DIR "/gv_scan", NULL, NULL, 1, NULL);
    if (s == 0) klog("[bb_probe] gv_scan file present, title %s not listed: no scan mode\n", g_title);
    if (s != 1) return 0;
    char b[256];
    int fd = sceKernelOpen(GV_DIR "/gv_scan", 0, 0);
    long n = fd >= 0 ? (long)sceKernelRead(fd, b, sizeof(b) - 1) : 0;
    if (fd >= 0) sceKernelClose(fd);
    if (n < 0) n = 0;
    b[n] = 0;
    for (const char *p = b; *p; p++) {
        if (p != b && p[-1] != ' ' && p[-1] != ',' && p[-1] != '\t' && p[-1] != '\r' && p[-1] != '\n') continue;
        int mn = !strncmp(p, "min=", 4), cp = !strncmp(p, "cpu=", 4);
        if (!mn && !cp) continue;
        uint32_t v = 0, k = 0;
        for (const char *q = p + 4; *q >= '0' && *q <= '9' && k < 6u; q++, k++) v = v * 10u + (uint32_t)(*q - '0');
        if (mn && k && v >= 1u && v <= 120u) g_scan_min = v;
        if (cp && k && v >= 100u && v <= 60000u) g_scan_cpu_ms = v;
    }
    return 1;
}

static void gvs_init_walk(int notify)
{
    g_zero_cand_scans = 0;
    g_zero_cand_gp = 0; g_zero_slow = 0; g_zero_slow_z = 0;
    g_verdict_req = 0;
    g_walk_stuck_boost = 0; g_walk_stuck_ev = 0; g_walk_stuck_total = 0; g_walk_stuck_fr = 0; g_walk_stuck_capped = 0;
    g_pin_absent_scans = 0;
    if (g_gvscan) {   // scan2 (stutter): shorter, rarer pieces for gv_scan titles only
        g_gvwc.walk_ms = GVS_WALK_MS;
        pm4_resume_policy(&R.rs, GVS_PIECES, GVS_GAP);
        pm4_resume_policy_x(&R.rs, 1u, 1u, 1u);   // work-notify: call-anchored resume, weak pass match, fine clock
        pm4_resume_policy_j(&R.rs, 1u);           // round 2: jump resume (drift-proof, one-entry frames)
        if (notify) vn_event(VN_SEARCH, 0, 0);    // round 2: the 'searching' notification when the gv_scan search starts
    }
    if (notify && !g_scan_only && g_mvsearch)
        pm4_resume_policy(&R.rs, PM4_RS_PIECES_MAX, GVS_SEARCH_GAP);
    if (!g_mvsearch && gv_resumable_walk()) {
        pm4_resume_policy(&R.rs, PM4_RS_PIECES_MAX, GVS_SEARCH_GAP);
        R.rs.xcall = 1u; R.rs.weak = 1u; R.rs.fine = 1u; R.rs.jump = 1u;
    }
}

static void gvcam_load_with_probe(void);
static void taa_reset(void);
static void taa_load(void);
static void heavy_load(void);
// canvas build: /data/bb_probe/depth_probe (diagnostics, dumps) and /data/bb_probe/depth_fg (the frame generator reads
// the game's depth, see gv_zfg_target) both arm the scanner part of gv for the titles they list (or '*').
static volatile int g_depthless_gv_flag;
static void gv_read_depthless_flag(void)
{
    int fd = sceKernelOpen(GV_DIR "/depthless_gv", 0, 0);
    __atomic_store_n(&g_depthless_gv_flag, fd >= 0 ? 1 : 0, __ATOMIC_RELEASE);
    if (fd >= 0) sceKernelClose(fd);
}
static uint32_t stuck_esc_us(uint32_t fdt, uint32_t boost)
{
    return (fdt > 0u && fdt < 22000u) ? 7000u : (boost >= 2u ? GVS_SEARCH_WALK_US : 12000u);
}

int gv_probe_load(void *(*alloc)(size_t, size_t, int))
{
    gv_read_title();
    gv_read_depthless_flag();
    g_mv_npin = 0; g_mv_pin_hint = 0;
    int split = 0, mv = 0;
    int pfam = 0, mfam = 0;
    int diag = list_has_title(GV_DIR "/depth_probe", &split, &mv, 1, &pfam);
    int npin_diag = g_mv_npin;
    int zfg = list_has_title(GV_DIR "/depth_fg", NULL, NULL, 1, NULL);
    int mvpin = 0;
    int mvfg = list_has_title(GV_DIR "/mv_fg", NULL, &mvpin, 1, &mfam);
    int npin_mvfg = g_mv_npin - npin_diag;
    // pins from a list that matched this CUSA only through its family: a hint (an address of another region's exe)
    g_mv_pin_hint = (npin_mvfg > 0 && mfam) || (npin_mvfg == 0 && npin_diag > 0 && pfam);
    if (g_mv_pin_hint) klog("[bb_probe] mv= pins come from another CUSA of the family: hint only\n");   // 'mv=<hex>' tokens pin the target like in depth_probe
    // pinscope: list_has_title collects every mv= token of the file, also those on other titles' lines. A title that
    // has no pin of its own (and no hint from its family) must not carry them: beta9 logged the pin of the only
    // pinned title as "mv= pin not active" in every other title, and the pin rules (pick only the pin, fall back
    // after 8 scans without it, soft ban) applied to addresses that mean nothing there.
    if (g_mv_npin > 0 && !g_mv_pin_hint && diag != 1 && !(mvfg == 1 && mvfg_own_pin(GV_DIR "/mv_fg", mfam))) {
        klog("[bb_probe] mv= pins of other titles ignored for this title\n");
        g_mv_npin = 0;
    }
    if (diag == 0) klog("[bb_probe] depth probe file present, title %s not listed: probe off\n", g_title);
    if (zfg == 0) klog("[bb_probe] depth_fg file present, title %s not listed: FG without game depth\n", g_title);
    if (mvfg == 0) klog("[bb_probe] mv_fg file present, title %s not listed: FG without game vectors\n", g_title);
    // the default search (gvprod): listed in mv_fg without an mv= pin of its own = listed in gv_wide without tokens
    int dflt = mvfg == 1 && !mvfg_own_pin(GV_DIR "/mv_fg", mfam);
    // gv_scan (gv.h): the same search for a title mv_fg does not list, with bounds; gv_wide listing it decides instead
    int scan = mvfg != 1 && scan_load();
    int wide = mvw_load(dflt || scan);   // gv_wide also arms mv_fg (and with it depth_fg), except with 'diag' (scanner + log only)
    if (wide) scan = 0;
    if (!wide && (dflt || scan)) {
        memset(&g_gvwc, 0, sizeof(g_gvwc));
        mvw_profile_load();
        wide = 1;
        if (scan)
            klog("[bb_probe] gv_scan: title %s searched (scan mode: wide targets, decode hypotheses, profile %s, walk 5 ms "
                 "per piece, 48 pieces, 4 frames apart, empty-scan pause up to 40 s; "
                 "gives up after %u min of search or %u ms of walk CPU; depth_mbs %s until vectors are trusted)\n", g_title,
                 g_gvwc.prof ? "accepted 16_16" : "none", g_scan_min, g_scan_cpu_ms,
                 zfg == 1 ? "with the game depth (depth_fg lists the title)" : "without the game depth");
        else
            klog("[bb_probe] gv_wide: title %s searched by default (listed in mv_fg without an mv= pin: wide targets used, "
                 "decode hypotheses, profile %s, walk 10 ms; pin mv=<address> in mv_fg for the standard gate)\n", g_title,
                 g_gvwc.prof ? "accepted 16_16" : "none");
    }
    int wide_fg = wide && !g_gvwc.diag;
    g_gvscan = scan;
    g_scan_mbs = !scan || zfg == 1;
    if (diag != 1 && zfg != 1 && mvfg != 1 && !wide) return 0;
    g_probe_diag = diag == 1;
    g_mvfg = mvfg == 1 || wide_fg;
    g_gvwide = wide;
    g_gvwide_fg = wide_fg;
    g_mvsearch = wide;   // gv_wide listed (also 'diag') or the default search: the resumable scan walk
    g_zfg = zfg == 1 || g_mvfg;
    g_gv_alloc = alloc;
    g_zsw_addr = 0; g_zsw_n = 0; g_zsw_gen = 0;
    g_mvw_ndead = 0; g_mvw_dead_gvc = 0; g_mvw_mov_us = 0; g_mvw_retry_mov0 = 0; g_mvw_retry_pend = 0; g_mvw_lent = 0; g_mvw_retry_done = 0;
    taa_reset();   // TAA resolve pass detector: state + the gv_taa flag file
    taa_load();
    heavy_load();
    vprobe_load();
    memset(&R, 0, sizeof(R));
    R.pf.readable = pm4_readable; R.pf.readable_fresh = pm4_readable_fresh; R.pf.region_end = pm4_region_end; R.pf.clock = pm4_clock;
    R.pf.budget_us = 10000; R.pf.max_dwords = 8u << 20;
    gvs_init_walk(1);
    g_gv_neo = sceKernelIsNeoMode() ? 1 : 0;
    prof_set_readable(prof_rd);   // profile copies (IO thread): their own VirtualQuery cache
    g_pd_split = split;
    g_mv = diag == 1 && mv;
    g_probe = 1;
    g_armed = 1;
    klog("[bb_probe] gv: depth probe armed, title %s ver %s%s%s%s%s%s\n", g_title, g_appver, split ? ", split" : "",
         g_zfg ? ", depth_fg (frame generator reads the game's depth)" : "",
         g_mv ? ", mv (dumps capture velocity candidates, no depth)" : "",
         g_mvfg ? ", mv_fg (frame generator uses the game's motion vectors)" : "",
         g_gvwide_fg ? ", gv_wide (16_16 UNORM / SNORM / FLOAT, 1/2 .. 2 x display, decode hypotheses)" :
         g_gvwide ? ", gv_wide diag (candidate log only)" : "");
    gvcam_load_with_probe();
    return 1;
}

static volatile int g_started = 0;
void gv_set_shaders(uint8_t *gpu, uint32_t o_gv8, uint32_t o_gvc8, uint32_t o_warp8g, uint32_t o_gvz8)
{
    g_gpu_ = gpu; gv_off_gv8 = o_gv8; g_off_gvc8 = o_gvc8; gv_off_warp8g = o_warp8g; g_off_gvz8 = o_gvz8;
    if (g_probe) { if (g_started && g_gpu_ && g_off_gvc8) __atomic_store_n(&g_live, 1, __ATOMIC_RELEASE); return; }   // probe: memory only on a dump
    if (g_started && (g_letters & GVL_ON) && g_gpu_ && g_off_gvc8 && gv_off_gv8 && gv_off_warp8g && gv_ensure_mem())
        __atomic_store_n(&g_live, 1, __ATOMIC_RELEASE);
}
void gv_set_display(const uint64_t *bufs, int n, uint32_t w, uint32_t h)
{
    g_ndisp = n > 8 ? 8 : n;
    for (int i = 0; i < g_ndisp; i++) g_disp[i] = bufs[i];
    if (w && h) { g_dw = w; g_dh = h; }
}
void gv_set_letters(uint32_t l) { g_letters = l; }

// ---------------------------------------------------------------------------------------------------------------
// IO-thread state machine
enum { ST_OFF, ST_SCAN, ST_CAL, ST_TRIAL, ST_ACTIVE, ST_NONE };
static const char *st_name[] = { "off", "scan", "calibrating", "trial", "active", "none" };
typedef struct { pm4_desc_t d; uint32_t ord, swz; int score; int state; char why[80];
                 int tok; uint32_t ttile, tpitch;
                 uint64_t base; uint32_t w, h, flags; } cand_t;   // state: 0 new 1 ok -1 rej -2 soft; tok: game T# tile/pitch
static struct {
    int st;
    cand_t cand[12]; int ncand, cur;
    gvcal_t cal; gvcal_result_t res;
    gv_cfg_t cfg;
    int have_prof; gvcal_result_t prof; cand_t prof_cand; char prof_capture[8];
    int depth_ok; pm4_desc_t zd, zcap; uint64_t zaddr; uint32_t zw, zh; int zrev;
    uint32_t snaps, snaps_inf, snap_wait, fails, passes, trial_n;
    uint32_t scans, rescans, last_scan_frame, last_scan_draws, cand_frame0;
    uint64_t t_log, t_req;
    uint32_t val_ok, val_bad, val_n;
    uint32_t emerg_bad, emerg_good; int shadow;
    uint32_t letters_seen;
    uint64_t t_cand;                 // when the current candidate / trial started (no-capture timeout)
    cand_t rej[12]; int nrej;        // hard rejections of this session (not retried by a re-scan)
} S;
// Lazily allocated only when classic mode-8 calibration ('v') captures a snapshot (saves 359 KB of permanent .bss)
typedef struct { gv_rec_t snap[GV_NB]; float vtmp[GV_NB]; } gv_snap_mem_t;
static gv_snap_mem_t *g_snapm = NULL;

void gv_start(int mode8)
{
    if (!g_armed || !mode8 || g_started) return;
    memset(&S, 0, sizeof(S));
    S.cfg.biasg = 48; S.cfg.biasz = 96;
    S.st = ST_OFF;
    g_started = 1;
    if (g_probe) {
        if (g_gpu_ && g_off_gvc8) g_live = 1;
        lg("GV depth probe start: title %s version %s (%s)\n", g_title, g_appver,
           g_mvfg ? "scanner: game depth + velocity for the frame generator (mv_fg)" : g_zfg ?
           "scanner: game depth for the frame generator (depth_fg)" : "diagnostics only, frame generator untouched");
        return;
    }
    if ((g_letters & GVL_ON) && g_gpu_ && g_off_gvc8 && gv_off_gv8 && gv_off_warp8g && gv_ensure_mem()) g_live = 1;   // else when gpu_init hands the shaders over or GVL_ON is enabled
    lg("GV start: title %s version %s, profile %s/%s.ini\n", g_title, g_appver, GV_PROF_DIR, g_title);
}

#define GVCAM_HOOK 1
static int gvcam_active(void);
static int gvcam_busy(void);
static void gvcam_pair_plan(int hunt);
static void gvcam_pair_claim(int s);
static uint32_t *gvcam_emit_dma(uint32_t *p, int bank, int s);
static void gvcam_on_pair(uint64_t now);
static void evp_submit(uint32_t count, void *const dcb[], const uint32_t *dcbSz);   // gvevpack.h
static void evp_flip(void);
static int evp_hold_lock(void);
static void evp_tick(uint64_t now);
#include "gvpairs.h"   // profile v2 motion pairs (REPORT_PAIRS.txt): uses the statics above
// CAMPROD R9b / R11: the capture's (gvcam.h) and the follow's (camfollow.h) blocks. FlexibleMemory first whenever it keeps
// the margin (gvp_map: free >= need + 16 MB, today's rule); below it, ONLY on the CAMPROD path (dev build, the camvec file
// at load, the no-vector state), a DirectMemory block of the same size that camprod_load PREALLOCATED at plugin load on
// the loading thread (main.c alloc_gv_dm_only: type 0 WB_ONION, CPU rw + GPU rw, alloc_gv_dm's 256 MB margin): no
// allocation mid-game, so the allocation hooks' own-request counter (g_own_alloc) is never touched from the IO thread
// (R11 review 6). The blocks stay mapped for the session: an 'unmap' keeps them for the next map of the same size.
// Neither: NULL, the old log line, the camera stays off (GCAM.off / camfol_die), no crash. Every other build / title:
// exactly gvp_map. gvp_map / sceKernelMunmap are routed here for gvcam.h and camfollow.h only (#undef after them).
static void *(*g_gv_dm_only)(size_t, size_t, int) = NULL;
void gv_set_dm_only(void *(*dm)(size_t, size_t, int)) { g_gv_dm_only = dm; }
static int gvcam_no_vectors(void);
#define GVDM_N 4
static struct { void *p; size_t sz; int busy; } g_gvdm[GVDM_N];
static uint32_t g_gvdm_maps = 0, g_gvdm_refused = 0;
static int gvdm_is(const void *p)
{
    for (int i = 0; i < GVDM_N; i++) if (p && g_gvdm[i].p == p) return 1;
    return 0;
}
static void *gvcam_map_block(size_t sz, size_t margin, const char *what)
{
    size_t fa = 0;
    int fq = ((int32_t (*)(size_t *))(void *)sceKernelAvailableFlexibleMemorySize)(&fa) == 0;
    int pick = cam_mem_pick(fq, fa, sz, margin, g_camrun && gvcam_no_vectors());   // R11: CAMPROD only
    if (pick != CAM_MEM_DIRECT) return gvp_map(sz, margin, what);   // today's path (and its refusal line)
    void *p = NULL;
    for (int i = 0; i < GVDM_N && !p; i++)   // a block of this size kept from an earlier 'unmap'
        if (g_gvdm[i].p && !g_gvdm[i].busy && g_gvdm[i].sz == sz) { g_gvdm[i].busy = 1; p = g_gvdm[i].p; memset(p, 0, sz); }
    if (!p) g_gvdm_refused++;
    char t[240];
    snprintf(t, sizeof(t), "PAIRS %s: FlexibleMemory free 0x%zx < 0x%zx + 0x%zx kept for the game: %s", what, fa, sz, margin,
             p ? "DirectMemory WB_ONION instead (a block preallocated at load, CAMPROD path, >= 256 MB kept free)"
               : "no preallocated DirectMemory block of this size (camprod_load, >= 256 MB kept free): not mapped");
    gvp_say(t);
    return p;
}
static int gvcam_unmap_block(void *p, size_t sz)
{
    for (int i = 0; i < GVDM_N; i++)
        if (p && g_gvdm[i].p == p) { g_gvdm[i].busy = 0; return 0; }   // DirectMemory: kept mapped for the next map
    return sceKernelMunmap(p, sz);
}
#define gvp_map(sz, margin, what) gvcam_map_block((sz), (margin), (what))
#define sceKernelMunmap(p, sz) gvcam_unmap_block((p), (sz))
#define GVCAM_MEM_KIND(p) (gvdm_is(p) ? "DirectMemory" : "FlexibleMemory")
#define GVCAM_SPLIT_ON() (g_cammv)   // camsplit: derived ViewProj only with /data/bb_probe/cam_mv
// CAMPROD R9: the no-vector state of the production path - no vector search for this title (not listed in mv_fg /
// gv_scan / gv_wide), or its search gave up (this session: g_mv_done; earlier sessions: gvcache vfails >= GVC_FAIL_MAX,
// g_mvw_gaveup). A title with game vectors never is in it before its search ends, so nothing below changes for it.
static int gvcam_no_vectors(void)
{
    // R11 (review 5): a give-up with a retry pending (gv.c mvw_all_banned_retry_tick, 60 s of motion) is not the end yet
    return !g_mvfg || (__atomic_load_n(&g_mvw_gaveup, __ATOMIC_RELAXED) && !g_mvw_retry_pend) ||
           __atomic_load_n(&g_mv_done, __ATOMIC_RELAXED);
}
// CAMPROD R9 / R11: camcap's gvcam rules (R4 strict watch, R5 stuck-probe retry, R2 / R3 zfix) for camcap and for the
// CAMPROD path only (dev build + the camvec file, the no-vector state). R11 (review 3 / 4): no longer every no-vector
// title of every build - a build without the dev flags runs 5832004's gvcam.
#define GVCAM_RULES() (g_camcap ? !g_camcap_r2 : (g_camrun && gvcam_no_vectors()))
#define GVCAM_ZFIX_ON() (g_camcap || (g_camrun && gvcam_no_vectors()))
// the follow runs for cam_mv (the canvas reads it) or for CAMPROD (camvec only, no-vector state)
#define CF_RUN() (g_cammv || (g_camrun && gvcam_no_vectors()))
// the follow's copy rules (R5 CS flag / prefer_gpu, R6b memory type) only for a follow guarded by the self-check:
// camcap, or CAMPROD (its watchdog); cam_mv's follow (the canvas reads it, no watchdog) keeps the old rules
#define CF_RULES() (g_camcap ? !g_camcap_r2 : (g_camrun && !g_cammv && gvcam_no_vectors()))
#define GVCAM_MAP_MARGIN() (g_camcap ? (2u << 20) : (16u << 20))   // camcap: 2 MB like the pairs control block
#define CF_MAP_MARGIN() GVCAM_MAP_MARGIN()
// camcap R3: follow the best candidate from its first good check (the self-check runs untrusted, labelled so)
// CAMTRUST R10: on the CAMPROD path the follow runs on the candidate the pixel vote is judging (untrusted, read-only:
// only cv8 and the vote use it until the vote trusts it)
#define CF_FOLLOW_ARMED() (g_camrun ? camtrust_armed() : (GCAM.trusted_any || (g_camcap && !g_camcap_r2 && camcap_untrusted_ok())))
#define CF_FOLLOW_CAND(c) (g_camrun ? camtrust_is_cand((const void *)(c)) : (c)->tr.trusted || (g_camcap && !g_camcap_r2 && !GCAM.trusted_any && (c)->vp_known && ((c)->tr.good >= 1u || (c)->tr.checks >= 10u) &&                                                !(c)->dead && !(c)->cam_rel && (c)->stage != CAM_STAGE_CS))
static int camcap_untrusted_ok(void);
static int camtrust_armed(void);
static int camtrust_is_cand(const void *c);
// CAMTRUST R10b: among the watch entries of the voted buffer + offset, the binding the walk resolves (the last one that
// worked first, failing ones last); camcap / CAMPROD walks get a larger budget, at a bounded rate, after repeated misses
static int camtrust_rank(const void *c);
static void camtrust_note(const void *c, int found);
static uint32_t camcap_walk_budget(void);
#define CF_FOLLOW_RANK(c) (g_camrun ? camtrust_rank((const void *)(c)) : 1)
#define CF_FOLLOW_NOTE(c, found) do { if (g_camrun) camtrust_note((const void *)(c), (found)); } while (0)
#define CF_WALK_BUDGET() ((g_camcap || g_camrun) ? camcap_walk_budget() : CF_WALK_US)
// camcap R5: a VS / PS buffer that is also bound in a CS is still CPU-written (CUSA08519 vs:4:8, cs_taa 1): follow it
// R6b: under camcap prefer_gpu does not mean GPU-written either: gvcam sets it when its own (WB_ONION-only) CPU copy
// found nothing; the follow reads any CPU-readable memory (CF_CPU_NEED) and refuses only a CS-stage binding
#define CF_GPU_ONLY(flags, stage, prefer) (CF_RULES() ? \
    ((stage) == CAM_STAGE_CS || (((flags) & PM4_CAMF_CS) && !((flags) & (PM4_CAMF_VS | PM4_CAMF_PS)))) : \
    (((flags) & PM4_CAMF_CS) || (stage) == CAM_STAGE_CS || (prefer)))
#define CF_CPU_NEED (CF_RULES() ? PROT_CPU_READ : (PROT_CPU_READ | MEM_WB_ONION))
// R11 (review 3): the retry only while every probe block is memory that is never unmapped (a preallocated DirectMemory
// block or the netpool tail): a late write of the stuck fragment then lands in our own kept memory
static int gvcam_mem_kept(void);
#define GVCAM_STUCK_RETRY(st0, st1, d0, d1) (GVCAM_RULES() && gvcam_mem_kept() && camcap_stuck_retry((st0), (st1), (d0), (d1)))
#define GVCAM_OFFSET_EVAL(bank, ci, gw, gh, zrev_t, eff_zrev, ev) \
    do { if (g_camcap && !g_camcap_r2) camcap_offset_eval((bank), (ci), (gw), (gh), (zrev_t), (eff_zrev), (ev)); } while (0)
static int camcap_stuck_retry(int st0, int st1, int d0, int d1);
static void camcap_offset_eval(int bank, int ci, uint32_t gw, uint32_t gh, int zrev_t, int eff_zrev, const cam_eval_t *ev);
// camcap R4: strict watch (no copy from a stale address), the pair line, the scene near only without the token r2
#define GVCAM_STRICT_WATCH() (GVCAM_RULES())
#define GVCAM_ZNEAR_SCENE() (!g_camcap_r2)
#define GVCAM_PAIR_LOG(bank, w, ci, pv, cv, rot) do { if (g_camcap) camcap_pair_log((bank), (w), (ci), (pv), (cv), (rot)); } while (0)
static void camcap_pair_log(int bank, int w, int ci, const cam_vp_t *pv, const cam_vp_t *cv, double rot);
#if GV_CAMFIT
static int gvcam_fit_step(cam_trust_t *tr, uint32_t key, uint32_t gen, uint64_t base, int ci, int bank,
                          const cam_hom_t *hom, const cam_vp_t *pv, const cam_vp_t *cv, int hst, uint32_t f_prev,
                          uint32_t f_curr, const float *zgrid, int zrev, uint32_t gw, uint32_t gh, const cam_eval_t *ev);
static void gvcam_fit_arm(void);
static void gvcam_fit_tick(void);
#define GVCAM_FIT_STEP(c, ci, bank, hom, pv, cv, hst, f_prev, f_curr, zgrid, zrev, gw, gh, ev) \
    gvcam_fit_step(&(c)->tr, cam_bind_key((c)->stage, (c)->kind, (c)->ud_slot, (c)->tbl_dw, (c)->bytes), (c)->fit_gen, \
                   (c)->base, (ci), (bank), (hom), (pv), (cv), (hst), (f_prev), (f_curr), (zgrid), (zrev), (gw), (gh), (ev))
#define GVCAM_FIT_ARM() gvcam_fit_arm()
#define GVCAM_FIT_TICK() gvcam_fit_tick()
static uint32_t gvcam_fit_points(int ci);
#define GVCAM_FIT_POINTS(ci) (g_cammv ? gvcam_fit_points(ci) : 0u)
#define GVCAM_NO_FOLLOW(c) (g_cammv && !g_camcap && ((c)->cam_rel || CF_GPU_ONLY((c)->flags, (c)->stage, (c)->prefer_gpu)))
static void camfit_copy_note(uint32_t f);
#define GVCAM_FIT_COPY(f) camfit_copy_note(f)
#endif
#include "gvcam.h"     // Stage 1 camera CB observation: uses the statics + gvpairs above
// without a cam_mv file: on where it has been proven (base PS4), and nobody has said something about the camera path in camvec
static int camfol_default_on(void)
{
    if (sceKernelIsNeoMode()) return 0;
    int fd = sceKernelOpen(GV_DIR "/camvec", 0, 0);
    if (fd < 0) return 1;
    sceKernelClose(fd);
    return 0;
}
static int camfol_may_start(void);        // camcap.h: the crash guard and the scope of the camera path
static void camfol_start_refused(void);
#define CF_DEFAULT_ON() camfol_default_on()
#define CF_MAY_START() camfol_may_start()
#define CF_START_REFUSED() camfol_start_refused()
#include "camfollow.h" // camnet: cam_mv follow of the trusted camera CB
static volatile uintptr_t g_walk_sp = 0;   // stack of the walk under way (gv_in_walk), 0 = none
#include "velfind.h"   // the velocity in an integer target that moves from frame to frame (dev builds: looks only)
#undef gvp_map            // CAMPROD R9b: the routing above ends with gvcam.h / camfollow.h
#undef sceKernelMunmap
#include "camcap.h"    // camcap: dev switch, the capture on a title with vectors + its self-check (inert without the file)
#include "camraw.h"    // camraw: dev switch, raw bursts for the offline solver (inert without the file)

// ---------------------------------------------------------------------------------------------------------------
// submit thread
static int walk_deferred(void)
{
    volatile char here = 0;
    __atomic_store_n(&g_walk_sp, (uintptr_t)&here, __ATOMIC_RELEASE);
    int r = pm4_defer_walk(&R.pf, &R.dq);
    __atomic_store_n(&g_walk_sp, (uintptr_t)0, __ATOMIC_RELEASE);
    return r;
}
static int walk_now(const void *dcb, uint32_t ndw, int32_t entry)
{
    volatile char here = 0;
    __atomic_store_n(&g_walk_sp, (uintptr_t)&here, __ATOMIC_RELEASE);
    int r = pm4_walk_entry(&R.pf, (const uint32_t *)dcb, ndw, entry);
    __atomic_store_n(&g_walk_sp, (uintptr_t)0, __ATOMIC_RELEASE);
    return r;
}
int gv_in_walk(uintptr_t sp)
{
    uintptr_t w = __atomic_load_n(&g_walk_sp, __ATOMIC_ACQUIRE);
    return w && sp < w + 256u && w - sp < 0x8000u;
}
static void frame_begin(void)
{
    cfg_read(&R.cfg);
    R.begun = 1; R.incomplete = 0; R.vcaptured = 0; R.vaddr = 0; R.vcap_slot = -1; R.nval = 0; R.nfrag = 0;
    R.eof_vslot = R.eof_zslot = R.eof_hslot = -1; R.gflags = 0;
    pm4_defer_reset(&R.dq); R.dq_off = 0;
    g_fr_hcalls = 0; g_fr_hentries = 0; g_fr_hbig = 0;
    if (g_late.state == 1) g_late.state = 0;     // the last scan frame ended without its deferred walk
    g_mcw.n = 0;                                 // memory-protection cache lives for one frame only
    // gv_scan: a scan in pieces stops at once when the search gave up or main gates it (FG inert / off, canvas stopped)
    if ((g_gvscan && g_scan_state == 1 && (g_scan_done || g_scan_blocked)) ||
        (__atomic_load_n(&g_search_locked, __ATOMIC_RELAXED) && g_scan_state == 1)) {
        pm4_resume_abort(&R.rs); g_scan_state = 0;
    }
    int scan = g_scan_state == 1;
    if (scan && R.rs.wait) { R.rs.wait--; scan = 0; }   // resumable scan: frames between two pieces are not walked
    int track = R.cfg.vel_on && !R.cfg.cap_fixed && !R.wd_track_off;
    if (g_probe) track = probe_frame_begin();   // depth probe: track the depth target only while dumping
    if (scan && R.rs.active && track) scan = 0;  // a piece is a scan-only frame: wait for the dump frame to pass
    R.mode = (scan ? PM4_FULL : 0) | (track ? PM4_TRACK : 0);
    R.val = track && g_val_state == 1;
    R.pf.mode = (uint32_t)R.mode;
    R.pf.trk_on = track;
    if (track && !g_probe) { R.pf.trk_desc = R.cfg.vd; R.pf.trk_ordinal = R.cfg.vord; }
    if (track && g_probe) { R.pf.trk_desc = R.cfg.zd; R.pf.trk_ordinal = R.cfg.zord; }
    if (track && g_probe && g_mv && MVD.n > 0) { R.pf.trk_desc = MVD.c[0].d; R.pf.trk_ordinal = MVD.c[0].ord; }
    R.pf.ndisplay = (uint32_t)g_ndisp;
    for (int i = 0; i < g_ndisp; i++) R.pf.display[i] = g_disp[i];
    R.pf.nown = __atomic_load_n(&g_nown, __ATOMIC_ACQUIRE);
    for (uint32_t i = 0; i < R.pf.nown; i++) R.pf.own[i] = g_own[i];
    // Allow 10 ms budget on the first 8 tracking frames of a candidate so large-DCB games (e.g. CUSA08519: 118k dwords)
    // can lock in the O(1) fast-track (R.addr_same >= 8) instead of aborting at 1.5 ms on every frame.
    uint32_t trk_budget = (track && R.addr_same < 8u && R.walk_n < 12u) ? 10000u : 1500u;
    R.pf.budget_us = (g_letters & GVL_WIDE) ? 15000u : (scan ? 10000u : trk_budget);
    if (g_probe) R.pf.budget_us = track ? 15000u : (g_mv ? 40000u : 10000u);   // a few dump / scan frames: walk the whole frame (mv probe: 40 ms, large post-process chains)
    if (g_probe && !track && !g_mv && g_gvwide && g_gvwc.walk_ms) R.pf.budget_us = g_gvwc.walk_ms * 1000u;   // gv_wide walk=<ms>
    // resumable walk (gvwalk): scan frames of the canvas build without tracking, only for a title whose game vectors are
    // searched (g_mvsearch: listed in gv_wide, or in mv_fg without its own mv= pin); a piece after the first walks
    // 'writes only' up to the cursor, then as usual (same budget per frame). Every other title walks one frame as before
    // scan2 (gv_scan titles at 5 ms): a later piece first walks the prefix up to the cursor, ~6 us per event (NP14
    // pieces: +192 draws at #1012 .. +41 at #1545 in 10 ms, ~35 us per fully walked draw), so its budget is 5 ms plus
    // that estimate, at most 10 ms: early pieces stay short, late ones do not get stuck (a stuck scan -> 10 ms flat)
    // work-notify: gv_scan pieces stay at 5 ms (the prefix is one submit call long with the call-anchored resume; no
    // '5 ms + 6 us per event' and no 10 ms after a stuck scan any more)
    if (g_gvscan && R.mode == PM4_FULL) R.pf.budget_us = GVS_WALK_MS * 1000u;
    if (R.mode == PM4_FULL && g_probe && g_mvsearch && !g_scan_only && !__atomic_load_n(&g_search_locked, __ATOMIC_RELAXED)) {
        if (g_cam_only_scan) R.pf.budget_us = GVS_CAM_WALK_US;
        else if (!g_gvscan && !__atomic_load_n(&g_mv_done, __ATOMIC_RELAXED) && !__atomic_load_n(&g_search_slow, __ATOMIC_RELAXED))
            R.pf.budget_us = g_gvwc.walk_ms ? g_gvwc.walk_ms * 1000u : GVS_SEARCH_WALK_US;
        uint32_t fdt = __atomic_load_n(&g_flip_dt_us, __ATOMIC_RELAXED);
        if (fdt >= GVS_SLOW_FRAME_DT_US && !(!g_gvscan && g_gvwc.walk_ms)) {
            uint32_t cap_us = (g_cam_only_scan || __atomic_load_n(&g_search_slow, __ATOMIC_RELAXED))
                            ? GVS_CAM_WALK_US : GVS_30FPS_WALK_US;
            if (R.pf.budget_us > cap_us) R.pf.budget_us = cap_us;
        } else if (fdt > 0u && fdt < 22000u && !(!g_gvscan && g_gvwc.walk_ms) && R.pf.budget_us > GVS_WALK_MS * 1000u) {
            R.pf.budget_us = GVS_WALK_MS * 1000u;   // 60 fps gameplay: never stall submit thread for 25 ms!
        }
    }
    if (R.mode == PM4_FULL && g_probe && !g_mvsearch && gv_resumable_walk() && !g_scan_only &&
        !__atomic_load_n(&g_search_locked, __ATOMIC_RELAXED)) {
        int pin_slow = __atomic_load_n(&g_search_slow, __ATOMIC_RELAXED) || __atomic_load_n(&g_mv_done, __ATOMIC_RELAXED);
        if (!R.rs.jump) {
            pm4_resume_policy(&R.rs, pin_slow ? PM4_RS_PIECES : PM4_RS_PIECES_MAX, pin_slow ? PM4_RS_GAP : GVS_SEARCH_GAP);
            R.rs.xcall = 1u; R.rs.weak = 1u; R.rs.fine = 1u; R.rs.jump = 1u;
        }
        uint32_t fdt2 = __atomic_load_n(&g_flip_dt_us, __ATOMIC_RELAXED);
        if (fdt2 >= GVS_SLOW_FRAME_DT_US && R.pf.budget_us > GVS_30FPS_WALK_US)
            R.pf.budget_us = GVS_30FPS_WALK_US;
    }
    if (R.mode == PM4_FULL && g_probe && gv_resumable_walk() && g_walk_stuck_boost && !g_light_scan &&
        !g_scan_only && !g_cam_only_scan && !g_walk_stuck_capped &&
        !__atomic_load_n(&g_search_slow, __ATOMIC_RELAXED) &&
        !__atomic_load_n(&g_search_locked, __ATOMIC_RELAXED) &&
        R.rs.active && (!g_walk_stuck_ev || R.rs.ev >= g_walk_stuck_ev) &&
        (!g_walk_stuck_fr || (uint32_t)(R.frames + 1u - g_walk_stuck_fr) >= GVS_STUCK_MIN_FR)) {
        if (g_walk_stuck_total >= GVS_STUCK_BOOST_MAX) {
            g_walk_stuck_capped = 1u;
            g_walk_stuck_boost = 0;
            lg("GVS stuck-piece budget boost limit (%u frames > 5 ms) reached: staying at 5 ms for this session\n",
               GVS_STUCK_BOOST_MAX);
        } else {
            uint32_t fdt3 = __atomic_load_n(&g_flip_dt_us, __ATOMIC_RELAXED);
            uint32_t esc = stuck_esc_us(fdt3, g_walk_stuck_boost);
            if (R.pf.budget_us < esc) {
                R.pf.budget_us = esc;
                g_walk_stuck_total++;
                g_walk_stuck_fr = R.frames + 1u;
            }
        }
    }
    int light = R.mode == PM4_FULL && g_probe && g_light_scan && gv_resumable_walk();
    if (light && R.pf.budget_us > GVS_30FPS_WALK_US) R.pf.budget_us = GVS_30FPS_WALK_US;
    if (!R.rs.active) R.rs.light = (uint32_t)light;
    if (R.mode == PM4_FULL) g_last_scan_budget_us = R.pf.budget_us;
    R.pf.light = 0; R.pf.rs_on = 0; R.pf.rs_xcall = 0; R.pf.rs_weak = 0; R.pf.budget_fine = 0;   // pm4_resume_arm sets them for a scan
    if (R.mode == PM4_FULL && g_probe && gv_resumable_walk()) pm4_resume_arm(&R.rs, &R.pf);
    R.pf.cam_on = (uint32_t)(gvcam_active() && !GCAM.off && !GCAM.stuck && !R.pf.light);
    // TAA detector (taa_scan): scan walks of the velocity SEARCH only; nothing once LOCKED, after the vector search
    // ended (g_mv_done) or in the cam-only scans
    R.pf.taa_on = R.mode == PM4_FULL && g_probe && (g_mvfg || g_gvwide) && !g_cam_only_scan && !g_scan_only &&
                  !__atomic_load_n(&g_mv_done, __ATOMIC_RELAXED) && !__atomic_load_n(&g_search_locked, __ATOMIC_RELAXED);
    R.pf.v4_on = R.pf.taa_on && g_heavy;
    scene_size(&R.pf.taa_sw, &R.pf.taa_sh);
    if (g_camcb) gvcam_frame_begin();
    pm4_frame_begin(&R.pf);
    if (R.pf.v4_on && R.pf.rs_on) pm4_v4_carry(&R.pf, &g_scan);
    R.m0_calls = g_mc_calls; R.m0_q = g_mq; R.m0_gap = g_mq_gap; R.m0_us = g_mq_us;
    R.frames++;
}

static void cs_now(pm4_csregs_t *o)
{
    for (int i = 0; i < PM4_NCS; i++) o->v[i] = R.pf.sh[pm4_cs_reg_idx[i]];
    o->known = R.pf.cs_seen;
}

// betafix G1: a submit call with more than PM4_MAX_ENTRY entries. Before, gv_rewrite returned before frame_begin, so
// the scan, the camera capture (gvcam_defer_submit) and the camera follow never saw it (SCANMISS class d: 5 titles, the
// frame's main call has 65-400+ entries). Here it is walked ONLY by a scan frame without tracking (R.mode == PM4_FULL,
// the same defer queue / budget / pieces as any other call) and handed to the camera lists (bounded by PM4_DEFER_MAX
// there); tracking / splice / prepends never see it (wrote[] and entry_cs[] stay PM4_MAX_ENTRY), and nothing of the
// call is rewritten (returns 0). Calls of <= PM4_MAX_ENTRY entries do not come here: their path is the one before.
static uint32_t gv_big_call(uint32_t count, void *dcb[], uint32_t *dcbSz, int is_flip)
{
    if (g_probe && __atomic_load_n(&g_search_locked, __ATOMIC_ACQUIRE)) {
        if (CF_RUN()) camfol_defer(count, dcb, dcbSz);
        if (g_camraw) camraw_defer(count, dcb, dcbSz);
        return 0;
    }
    if (__atomic_exchange_n(&g_lock, 1u, __ATOMIC_ACQUIRE)) { R.contended++; R.incomplete = 1; return 0; }   // as gv_rewrite
    if (!R.begun) frame_begin();
    g_fr_hcalls++; g_fr_hentries += count; g_fr_hbig++;
    if (g_camcb) gvcam_defer_submit(count, dcb, dcbSz);
    if (CF_RUN()) camfol_defer_locked(count, dcb, dcbSz);
    if (g_camraw) camraw_defer_locked(count, dcb, dcbSz);
    if (R.mode == PM4_FULL && !R.pf.abort && !g_freeze) {
        if (!is_flip && !R.dq_off) {
            if (pm4_defer_call(&R.dq, count, dcb, dcbSz)) {
                R.deferred++; late_submit(dcb, dcbSz);
                __atomic_add_fetch(&g_ps_big_walked, 1u, __ATOMIC_RELAXED);
                goto out;
            }
            // no room: what is kept, then this call, are walked now. A call larger than the whole queue would refuse
            // every frame: it does not switch the rest of the frame to walk-at-submit (later calls are kept again)
            if (count <= PM4_DEFER_MAX) R.dq_off = 1;
        }
        if (R.dq.n) { late_flip(); (void)walk_deferred(); }
        if (R.pf.abort) { late_after(); R.incomplete = 1; goto out; }
        pm4_call_begin(&R.pf);
        for (uint32_t i = 0; i < count; i++) {
            uint32_t sz = dcbSz[i];
            if (!dcb[i] || (sz & 3u) || sz > (16u << 20)) { R.pf.abort = PM4_ABORT_BADPKT; break; }
            if (walk_now(dcb[i], sz / 4u, (int32_t)i) != PM4_OK) break;
        }
        __atomic_add_fetch(&g_ps_big_walked, 1u, __ATOMIC_RELAXED);
        if (is_flip) late_after();
        if (R.pf.abort) R.incomplete = 1;
    }
out:
    __atomic_store_n(&g_lock, 0u, __ATOMIC_RELEASE);
    return 0;
}

uint32_t gv_rewrite(uint32_t count, void *dcb[], uint32_t *dcbSz, void *ccb[], uint32_t *ccbSz,
                    void **od, uint32_t *os, void **oc, uint32_t *ocs, int is_flip)
{
    vcfg_probe_selftest_submit();   // dev builds: the probe-guard self-test, once, on this (the game's submit) thread
    if (!__atomic_load_n(&g_search_locked, __ATOMIC_RELAXED) && count && dcb && dcbSz) {
        prof_submit(count, dcb, dcbSz);   // profile: (pointer, size) per entry, statistics
        evp_submit(count, dcb, dcbSz);    // evidence pack, part A rounds only (one flag test otherwise)
    }
    if (!g_live || !count || !dcb || !dcbSz) return 0;
    if (count > PM4_MAX_ENTRY) return gv_big_call(count, dcb, dcbSz, is_flip);   // betafix G1 (was: return 0)
    if (g_probe && __atomic_load_n(&g_search_locked, __ATOMIC_ACQUIRE)) {
        if (CF_RUN()) camfol_defer(count, dcb, dcbSz);   // camnet: the camera CB's live address while LOCKED
        if (g_camraw) camraw_defer(count, dcb, dcbSz);   // camraw: the burst's list
        return 0;
    }
    if (__atomic_exchange_n(&g_lock, 1u, __ATOMIC_ACQUIRE)) { R.contended++; R.incomplete = 1; return 0; }
    uint32_t nout = 0, npre = 0;
    if (!R.begun) frame_begin();
    g_fr_hcalls++; g_fr_hentries += count;
    if (g_probe && g_pd_pend >= 0) npre = probe_prepend(od, os, oc, ocs, count, is_flip);
    if (g_probe && g_gp_pend >= 0) npre += gvp_prepend(od + npre, os + npre, oc + npre, ocs + npre, count + npre, is_flip);
    if (g_camcb && g_gcm_pend >= 0) npre += gvcam_prepend(od + npre, os + npre, oc + npre, ocs + npre, count + npre, is_flip);
    if (g_camcb) gvcam_defer_submit(count, dcb, dcbSz);
    if (CF_RUN()) camfol_defer_locked(count, dcb, dcbSz);   // camnet: the follow's list of this frame
    if (g_camraw) camraw_defer_locked(count, dcb, dcbSz);   // camraw: the burst's list of this frame
    nout = npre;
    if (!R.mode || R.pf.abort || g_freeze) goto out;
    // Scan frame without tracking (discovery only, nothing spliced): the game may write the IB calls into a submitted
    // top-level after the submit (CUSA08519: the 222-dw kick of the frame holds 0 IBs at the submit, 30-40 at the
    // flip; gvp_blind/REPORT.txt). Keep only the pointers / sizes of the call now and walk them at the flip (or at
    // gv_frame_end without a flip call), in order, before the flip call itself; the buffers are in flight on the GPU
    // until then. Same walk, budget and checks as before, a few ms later on the same thread. Tracking frames unchanged.
    if (R.mode == PM4_FULL) {
        if (!is_flip && !R.dq_off) {
            if (pm4_defer_call(&R.dq, count, dcb, dcbSz)) { R.deferred++; late_submit(dcb, dcbSz); goto out; }
            R.dq_off = 1;                        // no room: what is kept, then this call, are walked now (as before)
        }
        if (R.dq.n) { late_flip(); (void)walk_deferred(); }
        if (R.pf.abort) { late_after(); R.incomplete = 1; goto out; }
    }
    pm4_call_begin(&R.pf);
    int nosplice = (g_letters & GVL_NOSPLICE) != 0;
    int wrote[PM4_MAX_ENTRY];
    // O(1) CPU fast-track: once a non-aliased target has been captured at EOF at the same address for 8 frames,
    // verify its cached entry header + last-write packet signature in O(1) (~2 us) instead of walking 100k dwords.
    if (R.mode == PM4_TRACK && !R.val && R.addr_same >= 8u && R.last_addr) {
        if (R.pf.trk.written) goto out;
        if (R.fast_entry < count && dcb[R.fast_entry] && dcbSz[R.fast_entry] == R.fast_sz &&
            R.fast_end_idx * 4u < R.fast_sz) {
            const uint32_t *pe = (const uint32_t *)dcb[R.fast_entry];
            uint64_t sz_need = (uint64_t)R.cfg.vcap.pitch * R.cfg.vcap.alloc_h * pm4_cb_bpp(R.cfg.vcap.fmt);
            if (!((uintptr_t)pe & 3u) && mem_ok((uintptr_t)pe, R.fast_sz, PROT_CPU_READ) &&
                pe[0] == R.fast_dw0 && pe[R.fast_end_idx] == R.fast_dw_end &&
                sz_need && mem_ok((uintptr_t)R.last_addr, (size_t)sz_need, PROT_GPU_READ)) {
                R.pf.trk.written = 1; R.pf.trk.aliased = 0; R.pf.trk.addr = R.last_addr;
                R.pf.trk.w = R.vw ? R.vw : g_dw; R.pf.trk.h = R.vh ? R.vh : g_dh;
                goto out;
            }
        }
        if (is_flip) R.addr_same = 0;
    }
    for (uint32_t i = 0; i < count; i++) {
        wrote[i] = 0;
        uint32_t sz = dcbSz[i];
        if (!dcb[i] || (sz & 3u) || sz > (16u << 20)) { R.pf.abort = PM4_ABORT_BADPKT; break; }
        if (walk_now(dcb[i], sz / 4u, (int32_t)i) != PM4_OK) break;
        if (R.pf.trk.written && R.pf.trk.lw_entry == (int32_t)i) {
            wrote[i] = 1;
            if (!R.pf.trk.aliased && R.pf.trk.lw_end > 0 && R.pf.trk.lw_end * 4u <= sz) {
                const uint32_t *pe = (const uint32_t *)dcb[i];
                R.fast_entry = i; R.fast_sz = sz; R.fast_end_idx = R.pf.trk.lw_end - 1u;
                R.fast_dw0 = pe[0]; R.fast_dw_end = pe[R.fast_end_idx];
            }
        }
    }
    if (R.mode == PM4_FULL && is_flip) late_after();
    if (R.pf.abort) { R.incomplete = 1; goto out; }
    if (!(R.mode & PM4_TRACK)) goto out;
    {
        pm4_track_t *k = &R.pf.trk;
        int before = -1, split = -1;
        if (k->aliased && k->al_entry >= 0 && !R.vcaptured) {
            uint32_t i = (uint32_t)k->al_entry;
            if (k->lw_entry < k->al_entry) before = (int)i;                  // last write in an earlier entry / call
            else if (((g_letters & GVL_SPLIT) || (g_probe && g_pd_split)) && k->lw_entry == k->al_entry && k->lw_end != 0xFFFFFFFFu &&
                     k->lw_end <= k->al_off && !k->al_nested && !(ccbSz && ccbSz[i]) && (k->al_off & 3u) == 0 &&
                     k->al_off > 0 && k->al_off * 4u < dcbSz[i])
                split = (int)i;                                                // cut between two top-level packets
            else R.uncuttable++;
        }
        // validation copies: after the last entry of this call that wrote the target (not after the flip entry)
        int vafter = -1;
        if (R.val && R.nval < 4)
            for (int i = (int)count - 1; i >= 0; i--)
                if (wrote[i] && !(is_flip && i == (int)count - 1) && !(k->aliased && i >= k->al_entry)) { vafter = i; break; }
        if (nosplice) {                          // walk + track only (the end-of-frame copy decides by itself)
            if (before >= 0 || split >= 0) R.uncuttable++;
            goto out;
        }
        if (before < 0 && split < 0 && vafter < 0) goto out;
        // the flip submit gets one more entry from main.c afterwards (our DCB): leave room for it (merged build fix;
        // v1.13 could hand flip_inner 24 entries, which it then refused, so that frame had no generated frame)
        if (count + 3u + npre > (is_flip ? GV_MAXE - 1u : GV_MAXE)) goto out;
        uint32_t nfrag0 = R.nfrag;
        for (uint32_t i = 0; i < count; i++) {
            uint32_t kw = k->w, kh = k->h;
            if (kw == R.cfg.vd.pitch && kh == R.cfg.vd.alloc_h && R.cfg.vscan_w >= 320u && R.cfg.vscan_h >= 180u &&
                (R.cfg.vscan_w < kw || R.cfg.vscan_h < kh)) {
                kw = R.cfg.vscan_w; kh = R.cfg.vscan_h;
            }
            if ((int)i == before || (int)i == split) {
                pm4_csregs_t rs = (int)i == before ? R.pf.entry_cs[i] : k->al_cs;
                void *fd; uint32_t fsz; int sl;
                // build the fragment first: an entry is only ever split when our copy really goes in between
                if (g_probe ? probe_splice_frag(&fd, &fsz, k->addr, kw, kh, &rs, &sl)
                            : frag_capture(&fd, &fsz, k->addr, &R.cfg.vcap, kw, kh, 0, R.cfg.swz, &rs, &sl)) {
                    if (g_probe) {
                        pd_slot_t *pd = &g_pd[g_pd_cur];
                        pd->zhow = (int)i == split ? PDZ_SPLIT : PDZ_SPLICE; pd->zaddr = k->addr; pd->zw = kw; pd->zh = kh;
                    }
                    if ((int)i == split) {           // first part of the game's entry, then ours, then the rest
                        od[nout] = dcb[i]; os[nout] = k->al_off * 4u; oc[nout] = ccb ? ccb[i] : NULL; ocs[nout] = ccbSz ? ccbSz[i] : 0; nout++;
                    }
                    od[nout] = fd; os[nout] = fsz; oc[nout] = NULL; ocs[nout] = 0; nout++;
                    R.vcaptured = 1; R.vcap_slot = sl; R.vaddr = k->addr; R.vw = kw; R.vh = kh;
                    if ((int)i == split) {
                        R.cap_split++;
                        od[nout] = (uint8_t *)dcb[i] + k->al_off * 4u; os[nout] = dcbSz[i] - k->al_off * 4u;
                        oc[nout] = NULL; ocs[nout] = 0; nout++;   // never split an entry with a CCB (we required ccbSz 0)
                        continue;
                    }
                    R.cap_splice++;
                }
            }
            od[nout] = dcb[i]; os[nout] = dcbSz[i]; oc[nout] = ccb ? ccb[i] : NULL; ocs[nout] = ccbSz ? ccbSz[i] : 0; nout++;
            if ((int)i == vafter) {
                pm4_csregs_t rs;
                if (i + 1 < count) rs = R.pf.entry_cs[i + 1]; else cs_now(&rs);
                void *fd; uint32_t fsz; int sl;
                if (frag_capture(&fd, &fsz, k->addr, &R.cfg.vcap, kw, kh, 2, R.cfg.swz, &rs, &sl)) {
                    od[nout] = fd; os[nout] = fsz; oc[nout] = NULL; ocs[nout] = 0; nout++;
                    R.val_slot[R.nval++] = sl;
                }
            }
        }
        if (R.nfrag == nfrag0) nout = npre;              // nothing of ours went in: hand the game's arrays on as they are
        // a zero-size entry makes the CP fetch garbage (GPU page fault, README): never hand one out
        for (uint32_t i = 0; i < nout; i++) if (!os[i] || !od[i]) { nout = 0; R.vcaptured = 0; break; }
    }
out:
    if (npre && nout <= npre) {   // depth probe: our entries in front, then every game entry unchanged
        nout = npre;
        for (uint32_t i = 0; i < count; i++) {
            od[nout] = dcb[i]; os[nout] = dcbSz[i]; oc[nout] = ccb ? ccb[i] : NULL; ocs[nout] = ccbSz ? ccbSz[i] : 0; nout++;
        }
    }
    __atomic_store_n(&g_lock, 0u, __ATOMIC_RELEASE);
    return nout;
}

uint32_t *gv_emit_eof(uint32_t *p, uint32_t seq, uint32_t slot)
{
    (void)seq;
    if (!g_live || !R.begun || g_freeze || !g_gvo) return p;
    if (__atomic_exchange_n(&g_lock, 1u, __ATOMIC_ACQUIRE)) return p;
    volatile uint64_t *ts = (volatile uint64_t *)GVO(GVO_TS + slot * 32u);
    p = ts_eop(p, &ts[0]);
    const gv_cfg_t *c = &R.cfg;
    if (c->vel_on) {
        uint64_t a = 0; uint32_t w = 0, h = 0; int mode = -1;
        if (R.vcaptured) {
            if (R.val) { a = R.vaddr; w = R.vw; h = R.vh; mode = 2; }          // compare spliced copy with eof
        } else if ((R.mode & PM4_TRACK) && R.pf.trk.written && !R.pf.trk.aliased &&
                   ((!R.incomplete && !R.pf.abort) || (R.pf.abort == PM4_ABORT_TIME && c->vscan_addr != 0))) {
            a = R.pf.trk.addr; w = R.pf.trk.w; h = R.pf.trk.h; mode = 0;
            if (w == c->vd.pitch && h == c->vd.alloc_h && c->vscan_w >= 320u && c->vscan_h >= 180u &&
                (c->vscan_w < w || c->vscan_h < h)) {
                w = c->vscan_w; h = c->vscan_h;
            }
        } else if (c->cap_fixed) {
            a = c->vfix; w = c->vfw; h = c->vfh; mode = 0;
        } else if (c->vscan_addr && !R.pf.trk.aliased && (!R.pf.trk.written || R.wd_track_off || R.pf.abort == PM4_ABORT_TIME)) {
            a = c->vscan_addr; w = c->vscan_w; h = c->vscan_h; mode = 0;
        } else if (R.mode & PM4_TRACK) {
            if (!R.pf.trk.written) R.not_written++;
        }
        if (mode >= 0) {
            int k = ring_take();
            uint32_t *q = k >= 0 ? emit_capture(p, k, a, &c->vcap, w, h, (uint32_t)mode, c->swz, NULL) : NULL;
            if (q) {
                p = q;
                if (mode == 0) { R.vcaptured = 1; R.vcap_slot = k; R.vaddr = a; R.vw = w; R.vh = h;
                                 if (c->cap_fixed) R.cap_fixed++; else R.cap_eof++; }
                else R.eof_hslot = k;
            } else if (k >= 0) g_ring_seq[k] = 0;
        }
        if (R.vcaptured && R.vaddr && !R.pf.trk.aliased && R.vaddr == R.last_addr) R.addr_same++;
        else { R.addr_same = 0; R.last_addr = (R.vcaptured && !R.pf.trk.aliased) ? R.vaddr : 0; }
    }
    if (c->depth_on && c->apply && c->zaddr) {
        int k = ring_take();
        uint32_t *q = k >= 0 ? emit_capture(p, k, c->zaddr, &c->zcap, c->zw, c->zh, 1, 0, NULL) : NULL;
        if (q) { p = q; R.eof_zslot = k; } else if (k >= 0) g_ring_seq[k] = 0;
    }
    p = ts_eop(p, &ts[1]);
    // validation record for the IO thread
    if (R.val) {
        int n = R.nval;
        for (int i = 0; i < n; i++) g_val_fseq[i] = (uint32_t)R.val_slot[i] | (g_ring_seq[R.val_slot[i]] << 8);
        int ek = R.vcaptured && R.eof_hslot < 0 ? R.vcap_slot : R.eof_hslot;   // eof copy = the real capture if at eof
        g_val_fseq[4] = ek >= 0 ? ((uint32_t)ek | (g_ring_seq[ek] << 8)) : 0xFFFFFFFFu;
        g_val_n = n;
        __atomic_store_n(&g_val_state, 2, __ATOMIC_RELEASE);
    }
    __atomic_store_n(&g_lock, 0u, __ATOMIC_RELEASE);
    return p;
}

void gv_fill_table(uint32_t *tb, uint32_t seq, uint32_t slot)
{
    for (int i = 100; i < 128; i++) tb[i] = 0;
    R.gflags = 0;
    if (!g_live) return;
    // merged build: the anchor experiment and the debug view also work without a captured game buffer
    uint32_t anchor = (g_letters & GVL_ANCHOR) ? GVF_ANCHOR : 0u;
    {
        const gv_cfg_t *c = &R.cfg;
        memcpy(tb + 124, &c->vax, 4); memcpy(tb + 125, &c->vay, 4); memcpy(tb + 126, &c->vbx, 4); memcpy(tb + 127, &c->vby, 4);
    }
    if (!R.begun || !R.vcaptured || g_freeze) { tb[112] = anchor; R.gflags = anchor; return; }
    // probe / scan-only live without GV memory (H2): anchor only, no T#, no GVO writes
    if (!g_gvo || !g_gvw) { tb[112] = anchor; R.gflags = anchor; return; }
    const gv_cfg_t *c = &R.cfg;
    uint32_t f = GVF_VALID | anchor;
    int apply = c->apply && !(g_letters & GVL_NOAPPLY) && !S.shadow;
    if (apply) f |= GVF_APPLY;
    if (apply && c->warp && !R.wd_gpu) f |= GVF_WARP;
    if (c->depth_on && R.eof_zslot >= 0) f |= GVF_DEPTH | (c->zrev ? GVF_ZREV : 0u);
    if (c->sent) f |= GVF_SENT;
    if (c->jitter) f |= GVF_JIT;
    if (c->swap_xy) f |= GVF_SWAPXY;
    if (g_snap_state == 1) {
        f |= GVF_SNAP;
        R.snap_seq = seq;
        *(volatile uint64_t *)GVO(GVO_SNAPL) = 0;
        g_snap_seq = seq;
        __atomic_store_n(&g_snap_state, 2, __ATOMIC_RELEASE);
    }
    mk_v(tb + 100, GVA(g_gvw + GVW_G), CELLS_W * CELLS_H * 16);
    mk_v(tb + 104, GVA(g_gvw + GVW_Z), CELLS_W * CELLS_H * 8);
    float ax = c->ax, ay = c->ay, bx = c->bx, by = c->by;
    if (c->drs_scale && c->cal_w && c->cal_h && R.vw >= 320u && R.vh >= 180u &&
        (R.vw != c->cal_w || R.vh != c->cal_h)) {
        float sx = (float)c->cal_w / (float)R.vw, sy = (float)c->cal_h / (float)R.vh;
        ax *= sx; bx *= sx;
        ay *= sy; by *= sy;
    }
    memcpy(tb + 108, &ax, 4); memcpy(tb + 109, &ay, 4); memcpy(tb + 110, &bx, 4); memcpy(tb + 111, &by, 4);
    tb[112] = f; tb[113] = c->sx; tb[114] = c->sy; tb[115] = (c->biasg & 1023u) | ((c->biasz & 1023u) << 16);
    mk_v(tb + 116, GVA(GVO(GVO_SNAP)), GV_NB * 40);
    volatile uint32_t *gs = (volatile uint32_t *)GVO(GVO_GSTAT + slot * 16u);
    gs[0] = gs[1] = gs[2] = 0; gs[3] = seq;
    mk_v(tb + 120, GVA(gs), 16);
    R.gflags = f;
}

int gv_pass_active(void) { return g_live && (R.gflags & GVF_VALID) && gv_off_gv8; }
int gv_warp_active(void)
{
    return g_live && gv_off_warp8g && ((R.gflags & (GVF_VALID | GVF_APPLY | GVF_WARP)) == (GVF_VALID | GVF_APPLY | GVF_WARP) ||
                                       (R.gflags & GVF_ANCHOR));
}
int gv_viz_active(void) { return g_live && g_off_gvz8 && (g_letters & GVL_VIZ) && !g_freeze; }

uint32_t *gv_emit_ts(uint32_t *p, uint32_t slot, int i)
{
    if (!g_live || !g_gvo) return p;
    return ts_eop(p, (volatile uint64_t *)GVO(GVO_TS + slot * 32u + (uint32_t)i * 8u));
}

uint32_t *gv_emit_after_gv8(uint32_t *p, uint32_t seq, uint32_t slot)
{
    (void)slot;
    if (!g_live || !g_gvo || !g_gvw) return p;   // H2: no GVO memory, no snapshot label
    if (R.gflags & GVF_SNAP) {   // snapshot complete: label = seq (CPU reads it in the IO thread)
        uint64_t a = GVA(GVO(GVO_SNAPL));
        *p++ = PKT3(0x46, 1, 0); *p++ = 0x00000407;
        *p++ = PKT3(0x47, 5, 0); *p++ = 0x00000528; *p++ = (uint32_t)a; *p++ = 0x40000000u | ((uint32_t)(a >> 32) & 0xFFFFu); *p++ = seq; *p++ = 0;
    }
    return p;
}

static void gv_frame_end_walk(void);

void gv_frame_end(void)
{
    vf_frame_end();
    if (!__atomic_load_n(&g_search_locked, __ATOMIC_RELAXED)) {
        prof_flip();   // profile: publish this frame's entry list (a capture is armed), per-frame statistics
        evp_flip();    // evidence pack, part A rounds only
    }
    if (!g_live) return;
    if (g_camcap || g_camrun) camcap_frame_end();   // camcap / CAMPROD: capture M_T before the list is spent
    if (g_camraw) camraw_frame_end();   // camraw: one frame of a burst (after the follow's capture)
    if (CF_RUN()) camfol_frame_end();   // camnet: the follow's command buffer list of this frame is spent
    gv_frame_end_walk();
}

void gv_scan_only_flip(void)
{
    if (!g_live || g_scan_only != 1) return;
    gv_frame_end_walk();
}

static void gv_frame_end_walk(void)
{
    if (g_probe && __atomic_load_n(&g_search_locked, __ATOMIC_ACQUIRE)) {
        if (g_camcb && (g_gcm || g_gcg)) __atomic_add_fetch(&R.frames, 1u, __ATOMIC_RELAXED);
        return;
    }
    if (__atomic_exchange_n(&g_lock, 1u, __ATOMIC_ACQUIRE)) return;
    if (R.begun && R.mode == PM4_FULL && R.dq.n) {   // scan frame without a flip call (VideoOut flip): walk it now
        if (!R.pf.abort && !g_freeze) { late_flip(); (void)walk_deferred(); late_after(); }
        pm4_defer_reset(&R.dq);
        if (R.pf.abort) R.incomplete = 1;
    }
    if (R.begun) {
        if (R.mode) {
            R.walked++;
            if (R.pf.abort) { R.aborted++; if (R.pf.abort < 5) g_abkind[R.pf.abort]++; g_abdw = R.pf.abort_at_dw; g_abdw_all = R.pf.dwords; }
            uint32_t wsum = R.walk_us_sum + R.pf.us, wn = R.walk_n + 1u;
            R.walk_us_sum = wsum; R.walk_n = wn;
            if (R.pf.us > R.walk_us_max) R.walk_us_max = R.pf.us;
            if (R.pf.us > 4000u) R.wd_hits++;
            // watchdog: per-frame tracking costs more than 0.5 ms on average or 4 ms three times -> stop tracking
            if (!R.wd_track_off && !g_probe && !(g_letters & GVL_WIDE) && (R.mode & PM4_TRACK) &&
                ((wn >= 120u && (wsum / (wn ? wn : 1u)) > 500u) || R.wd_hits >= 3)) {
                R.wd_track_off = 1;
                lg("GV watchdog: command buffer walk %u us avg (%u max, %u over 4 ms): per-frame tracking OFF\n",
                   wn ? wsum / wn : 0u, R.walk_us_max, R.wd_hits);
            }
            if ((R.mode & PM4_FULL) && g_scan_state == 1) {
                if (gv_resumable_walk()) __atomic_add_fetch(&g_scan_walk_us, (uint64_t)R.pf.us, __ATOMIC_RELAXED);   // gv_scan budget
                if (R.incomplete && !R.pf.abort) R.pf.abort = 99;   // contended / partial
                R.pf.mem_calls = g_mc_calls - R.m0_calls; R.pf.mem_q = g_mq - R.m0_q;   // this frame's memory checks
                R.pf.mem_gap = g_mq_gap - R.m0_gap; R.pf.mem_us = (uint32_t)(g_mq_us - R.m0_us);
                // resumable walk (gvwalk): a scan frame that hit its budget is kept (g_scan = merged result so far)
                // and continued after PM4_RS_GAP frames from its cursor, until the end of the frame, PM4_RS_PIECES
                // frames, no progress or a changed frame structure; then the merged result is published
                int publish = 1;
                if (R.mode == PM4_FULL && g_probe && gv_resumable_walk()) {
                    if (!R.rs.active) { R.scan_pieces = 0; R.scan_us_sum = 0; R.scan_us_max = 0; }
                    R.scan_pieces++;
                    R.scan_us_sum += R.pf.us;
                    if (R.pf.us > R.scan_us_max) R.scan_us_max = R.pf.us;
                    if (R.rs.active && !g_scan_only && !__atomic_load_n(&g_mv_done, __ATOMIC_RELAXED) &&
                        !__atomic_load_n(&g_search_slow, __ATOMIC_RELAXED) &&
                        !__atomic_load_n(&g_search_locked, __ATOMIC_RELAXED) &&
                        R.rs.pieces >= PM4_RS_PIECES_MAX - 1u && R.scan_pieces < GVS_SEARCH_MAX_PIECES)
                        R.rs.pieces = PM4_RS_PIECES_MAX - 2u;
                }
                if (R.mode == PM4_FULL && g_probe && gv_resumable_walk()) publish = pm4_resume_step(&R.rs, &R.pf, &g_scan);
                else { memcpy(&g_scan, &R.pf, sizeof(g_scan)); memset(&R.rs, 0, sizeof(R.rs)); }
                if (publish) {
                    g_sc_hcalls = g_fr_hcalls; g_sc_hentries = g_fr_hentries; g_sc_hbig = g_fr_hbig;
                    if (R.mode == PM4_FULL && g_probe && gv_resumable_walk() && R.scan_pieces) R.rs.pieces = R.scan_pieces;
                    g_scan_rs = R.rs;
                    __atomic_store_n(&g_scan_state, 2, __ATOMIC_RELEASE);
                }
            }
        }
        if (R.val && g_val_state == 1) g_val_state = 0;   // requested but nothing emitted this frame: retry
        if (g_probe && g_pd_cur >= 0) probe_frame_end();
        if (g_probe) gvp_frame_end();   // motion pairs: claim this frame while a probe is armed
        if (g_camcb) gvcam_frame_end();
    }
    R.begun = 0;
    __atomic_store_n(&g_lock, 0u, __ATOMIC_RELEASE);
}

void gv_slot_stats(uint32_t slot)
{
    if (!g_live || !g_gvo) return;
    volatile uint32_t *gs = (volatile uint32_t *)GVO(GVO_GSTAT + slot * 16u);
    if (gs[3]) {   // seq set = gv8 statistics of that frame exist
        R.gs_valid += gs[0]; R.gs_agree += gs[1]; R.gs_used += gs[2]; R.gs_n++;
        // emergency switch (shadow mode / unlock) on a buffer that suddenly disagrees everywhere (stale address, menu)
        if (gs[0] >= 500u) {
            if (gs[1] * 100u < gs[0] * 15u && gs[2] * 100u < gs[0] * 10u) {
                __atomic_add_fetch(&S.emerg_bad, 1u, __ATOMIC_RELAXED);
                __atomic_store_n(&S.emerg_good, 0u, __ATOMIC_RELAXED);
            } else if (gs[1] * 100u >= gs[0] * 35u || gs[2] * 100u >= gs[0] * 25u) {
                __atomic_add_fetch(&S.emerg_good, 1u, __ATOMIC_RELAXED);
                __atomic_store_n(&S.emerg_bad, 0u, __ATOMIC_RELAXED);
            }
        }
        gs[3] = 0;
    }
    volatile uint64_t *ts = (volatile uint64_t *)GVO(GVO_TS + slot * 32u);
    if (ts[1] > ts[0] && ts[3] > ts[2] && ts[0]) { R.gpu_cap += ts[1] - ts[0]; R.gpu_gv += ts[3] - ts[2]; R.gpu_n++; }
    ts[0] = ts[1] = ts[2] = ts[3] = 0;
}

// ---------------------------------------------------------------------------------------------------------------
// IO thread
static void cand_name(const cand_t *c, char *o, size_t n)
{
    char tt[32] = "";
    if (c->tok && (c->ttile != c->d.tile || c->tpitch != c->d.pitch)) snprintf(tt, sizeof(tt), " (game T#: t%u p%u)", c->ttile, c->tpitch);
    snprintf(o, n, "%s %s p%u h%u t%u ord%u%s%s", pm4_fmt_name(c->d.depth, c->d.fmt), pm4_num_name(c->d.num), c->d.pitch,
             c->d.alloc_h, c->d.tile, c->ord, c->swz ? " .zw" : "", tt);
}

static void prof_path(char *o, size_t n) { snprintf(o, n, GV_PROF_DIR "/%s.ini", g_title); }

static void prof_write(const char *state, const cand_t *c, const gvcal_result_t *r, const char *capture, const char *why)
{
    char path[96];
    sceKernelMkdir(GV_PROF_DIR, 0777);
    prof_path(path, sizeof(path));
    FILE *f = fopen(path, "w");
    if (!f) { lg("GV profile: cannot write %s\n", path); return; }
    fprintf(f, "; bb_probe velocity profile (written by the plugin; delete the file or use inject letter 'r' to recalibrate)\n");
    fprintf(f, "version=1\ntitle=%s\napp_ver=%s\nstate=%s\nreason=%s\n", g_title, g_appver, state, why ? why : "");
    if (c) {
        fprintf(f, "vel_depth=%u\nvel_fmt=%u\nvel_num=%u\nvel_pitch=%u\nvel_alloc_h=%u\nvel_tile=%u\nvel_ordinal=%u\nvel_swz=%u\n",
                c->d.depth, c->d.fmt, c->d.num, c->d.pitch, c->d.alloc_h, c->d.tile, c->ord, c->swz);
        fprintf(f, "capture=%s\n", capture ? capture : "track");
        if (c->tok) fprintf(f, "vel_ttile=%u\nvel_tpitch=%u\n", c->ttile, c->tpitch);
    }
    if (r) {
        fprintf(f, "ax=%.6g\nbx=%.6g\nay=%.6g\nby=%.6g\nr2x=%.4f\nr2y=%.4f\njit_x=%.3f\njit_y=%.3f\n",
                r->ax, r->bx, r->ay, r->by, r->r2x, r->r2y, r->jit_x, r->jit_y);
        fprintf(f, "sentinel=%d\nsent_x=0x%08x\nsent_y=0x%08x\nunits=%s\nframes=%u\nblocks=%u\n", r->sentinel, r->sent_x,
                r->sent_y, r->units, r->frames, r->blocks);
        if (r->cal_w && r->cal_h)
            fprintf(f, "cal_w=%u\ncal_h=%u\ndrs_scale=%d\n", r->cal_w, r->cal_h, r->drs_scale);
        if (r->swap_xy)
            fprintf(f, "swap_xy=%d\n", r->swap_xy);
    }
    for (int i = 0; i < S.ncand; i++)
        if (S.cand[i].state == -1) {
            char nm[80]; cand_name(&S.cand[i], nm, sizeof(nm));
            fprintf(f, "rejected=%s | %s\n", nm, S.cand[i].why);
        }
    fclose(f);
    lg("GV profile written: %s (state %s)\n", path, state);
}

static int prof_read(void)
{
    char path[96], line[160];
    prof_path(path, sizeof(path));
    FILE *f = fopen(path, "r");
    if (!f) return 0;
    memset(&S.prof, 0, sizeof(S.prof)); memset(&S.prof_cand, 0, sizeof(S.prof_cand));
    char st[16] = "", ver[8] = "";
    unsigned u; float x; int okv = 0, okc = 0, oka = 0;
    strcpy(S.prof_capture, "track");
    while (fgets(line, sizeof(line), f)) {
        if (line[0] == ';') continue;
        if (sscanf(line, "version=%u", &u) == 1) okv = u == 1;
        else if (sscanf(line, "state=%15s", st) == 1) {}
        else if (sscanf(line, "app_ver=%7s", ver) == 1) {}
        else if (sscanf(line, "vel_depth=%u", &u) == 1) S.prof_cand.d.depth = u;
        else if (sscanf(line, "vel_fmt=%u", &u) == 1) { S.prof_cand.d.fmt = u; okc++; }
        else if (sscanf(line, "vel_num=%u", &u) == 1) S.prof_cand.d.num = u;
        else if (sscanf(line, "vel_pitch=%u", &u) == 1) { S.prof_cand.d.pitch = u; okc++; }
        else if (sscanf(line, "vel_alloc_h=%u", &u) == 1) S.prof_cand.d.alloc_h = u;
        else if (sscanf(line, "vel_tile=%u", &u) == 1) S.prof_cand.d.tile = u;
        else if (sscanf(line, "vel_ordinal=%u", &u) == 1) S.prof_cand.ord = u;
        else if (sscanf(line, "vel_swz=%u", &u) == 1) S.prof_cand.swz = u;
        else if (sscanf(line, "vel_ttile=%u", &u) == 1) { S.prof_cand.ttile = u; S.prof_cand.tok |= 1; }
        else if (sscanf(line, "vel_tpitch=%u", &u) == 1) { S.prof_cand.tpitch = u; S.prof_cand.tok |= 2; }
        else if (sscanf(line, "capture=%7s", S.prof_capture) == 1) {}
        else if (sscanf(line, "ax=%f", &x) == 1) { S.prof.ax = x; oka++; }
        else if (sscanf(line, "bx=%f", &x) == 1) S.prof.bx = x;
        else if (sscanf(line, "ay=%f", &x) == 1) { S.prof.ay = x; oka++; }
        else if (sscanf(line, "by=%f", &x) == 1) S.prof.by = x;
        else if (sscanf(line, "jit_x=%f", &x) == 1) S.prof.jit_x = x;
        else if (sscanf(line, "jit_y=%f", &x) == 1) S.prof.jit_y = x;
        else if (sscanf(line, "sentinel=%u", &u) == 1) S.prof.sentinel = (int)u;
        else if (sscanf(line, "sent_x=%x", &u) == 1) S.prof.sent_x = u;
        else if (sscanf(line, "sent_y=%x", &u) == 1) S.prof.sent_y = u;
        else if (sscanf(line, "cal_w=%u", &u) == 1) S.prof.cal_w = u;
        else if (sscanf(line, "cal_h=%u", &u) == 1) S.prof.cal_h = u;
        else if (sscanf(line, "drs_scale=%u", &u) == 1) S.prof.drs_scale = (int)u;
        else if (sscanf(line, "swap_xy=%u", &u) == 1) S.prof.swap_xy = (int)u;
    }
    fclose(f);
    if (!okv) { lg("GV profile %s: unknown version, ignored\n", path); return 0; }
    if (strcmp(st, "accepted") != 0) { lg("GV profile %s: state '%s' (no velocity buffer last time), scanning again\n", path, st); return 0; }
    if (okc < 2 || oka < 2) { lg("GV profile %s: incomplete, ignored\n", path); return 0; }
    if (strcmp(ver, g_appver) != 0) lg("GV profile %s: made with app version %s, running %s: validating first\n", path, ver, g_appver);
    S.prof.state = 1;
    return 1;
}

static void cfg_for(const cand_t *c, const gvcal_result_t *r, int apply)
{
    gv_cfg_t *g = &S.cfg;
    if (r) { g->vax = r->ax; g->vay = r->ay; g->vbx = r->bx; g->vby = r->by; }   // 'z' view: calibrated decode
    else { g->vax = g->vay = 1.0f; g->vbx = g->vby = 0.0f; }
    g->vel_on = c != NULL;
    g->cap_fixed = 0;                        // a new candidate / profile is tracked again
    g->vscan_addr = 0; g->vscan_w = g->vscan_h = 0;
    R.wd_track_off = 0; R.wd_gpu = 0; R.addr_same = 0; R.last_addr = 0;
    R.walk_us_sum = R.walk_n = R.walk_us_max = R.wd_hits = 0;
    if (c) {
        g->vd = c->d; g->vord = c->ord; g->swz = c->swz;
        g->vcap = c->d;
        if (c->tok & 1) g->vcap.tile = c->ttile;
        if ((c->tok & 2) && c->tpitch && c->tpitch * 2u >= c->d.pitch && c->tpitch <= c->d.pitch * 2u) g->vcap.pitch = c->tpitch;
        g->vscan_w = c->w; g->vscan_h = c->h;
        if (!(c->flags & PM4RT_ALIASED) && c->base && c->w && c->h) {
            g->vscan_addr = c->base;
        }
    }
    g->apply = apply; g->warp = apply;
    if (r) {
        g->ax = r->ax; g->ay = r->ay; g->bx = r->bx; g->by = r->by;
        g->sent = r->sentinel; g->sx = r->sent_x; g->sy = r->sent_y;
        g->jitter = r->jit_x > 0.25f || r->jit_y > 0.25f;
        g->cal_w = r->cal_w; g->cal_h = r->cal_h; g->drs_scale = r->drs_scale;
        g->swap_xy = r->swap_xy;
    } else {
        g->ax = g->ay = 1.0f; g->bx = g->by = 0.0f; g->sent = 0; g->jitter = 0;
        g->cal_w = g->cal_h = 0; g->drs_scale = 0; g->swap_xy = 0;
    }
    g->depth_on = S.depth_ok; g->zd = S.zd; g->zcap = S.zcap; g->zaddr = S.zaddr; g->zw = S.zw; g->zh = S.zh; g->zrev = S.zrev;
    cfg_publish(g);
}

static void cfg_depth_update(void)
{
    S.cfg.depth_on = S.depth_ok; S.cfg.zd = S.zd; S.cfg.zcap = S.zcap; S.cfg.zaddr = S.zaddr; S.cfg.zw = S.zw; S.cfg.zh = S.zh; S.cfg.zrev = S.zrev;
    cfg_publish(&S.cfg);
}

static int gv_conv_from_res(const gvcal_result_t *r)
{
    if (!r) return -1;
    float k = r->ax < 0.0f ? -r->ax : r->ax;
    int sign_bit = (r->ax < 0.0f) ? 1 : 0;
    int yflip_bit = ((r->ax < 0.0f) != (r->ay < 0.0f)) ? 2 : 0;
    int unit_cls = 0;
    if (k > 2800.0f) unit_cls = 3;
    else if (k > 1400.0f) unit_cls = 2;
    else if (k > 400.0f) unit_cls = 1;
    return (unit_cls << 2) | yflip_bit | sign_bit;
}

static void start_candidate(int i)
{
    S.cur = i;
    S.t_cand = sceKernelGetProcessTime();
    S.cand_frame0 = R.frames;
    gvcal_reset(&S.cal);
    S.snaps = S.snaps_inf = S.snap_wait = 0;
    char nm[80]; cand_name(&S.cand[i], nm, sizeof(nm));
    lg("GV calibrating candidate %d/%d: %s (score %d)\n", i + 1, S.ncand, nm, S.cand[i].score);
    S.st = ST_CAL;
    cfg_for(&S.cand[i], NULL, 0);
}

static void next_candidate(void)
{
    for (int i = 0; i < S.ncand; i++) if (S.cand[i].state == 0) { start_candidate(i); return; }
    S.st = ST_NONE;
    cfg_for(NULL, NULL, 0);
    lg("GV: no usable velocity buffer among %d candidates: optical flow only. Next scan in ~2 min\n", S.ncand);
    if (!S.have_prof)
        prof_write("none", NULL, NULL, NULL, "no candidate passed calibration");
    S.last_scan_frame = R.frames;
}

static void write_scan_file(const pm4_frame_t *f, uint32_t n)
{
    char path[96];
    snprintf(path, sizeof(path), GV_DIR "/scan_%u.txt", n % 8u);
    FILE *o = fopen(path, "w");
    if (!o) return;
    fprintf(o, "scan %u title %s: dwords %u packets %u IBs %u (unreadable %u, depth %u) draws %u dispatches %u passes %u "
               "dma %u type0 %u loads %u clear_state %u T# hits %u tables %u entries %u calls %u ce %u walk %u us abort %d\n",
            n, g_title, f->dwords, f->packets, f->ibs, f->ib_unreadable, f->depth_max, f->draws, f->dispatches, f->passes,
            f->dma, f->type0, f->loads, f->clear_state, f->tsharp_hits, f->tables_read, f->entries, f->calls, f->ce_entries,
            f->us, f->abort);
    fprintf(o, "#  address      fmt         num     w x h       pitch allocH tile bpp draws zdraws first last passes "
               "slots flags samp(ps/cs@draw) ord score marker\n");
    for (uint32_t i = 0; i < f->nrt; i++) {
        const pm4_rt_t *r = &f->rt[i];
        fprintf(o, "%2u %010llx %-11s %-6s %5ux%-5u %5u %5u %3u %3u %5u %5u %5u %5u %3u-%-3u %03x %04x %u/%u@%u %u %4d %s\n", i,
                (unsigned long long)r->base, pm4_fmt_name(r->d.depth, r->d.fmt), pm4_num_name(r->d.num), r->w, r->h,
                r->d.pitch, r->d.alloc_h, r->d.tile, r->bpp, r->draws, r->zdraws, r->first_draw, r->last_draw,
                r->first_pass, r->last_pass, r->slot_mask, r->flags, r->samp_ps, r->samp_cs, r->samp_draw, r->ordinal,
                r->score, r->mark && r->mark <= f->nmark ? f->marks[r->mark - 1] : "");
    }
    fprintf(o, "flags: 1 fastclear 2 compressed 4 eliminate/resolve 8 dma-clear 10 dma-write 20 aliased 40 z-clear 80 msaa "
               "100 sampled 200 display 400 mrt 800 decompress 1000 T#-only (draws / zdraws 20 = ranking placeholders)\n");
    for (uint32_t i = 0; i < f->nrt; i++) {   // merged build: what the game's own T# says (tile / pitch) vs the CB / DB view
        uint32_t tt, tp;
        if (pm4_rt_game_tsharp(&f->rt[i], &tt, &tp))
            fprintf(o, "game T# of %2u: tile %u pitch %u%s\n", i, tt, tp,
                    (tt != f->rt[i].d.tile || tp != f->rt[i].d.pitch) ? "  <- differs from the CB/DB registers, capture uses this" : "");
    }
    for (uint32_t i = 0; i < f->nmark; i++) fprintf(o, "marker %u: %s\n", i + 1, f->marks[i]);
    fclose(o);
}

// The main target: of those with the shape of the screen (a shadow map is square) the one with the most draws.
static uint32_t g_main_w, g_main_h, g_main_draws;   // io thread only
static uint32_t g_main_sizes[16], g_main_nsizes;    // width << 16 | height of every target of that shape in the same frame
static uint32_t g_main_scans;                       // frames that had one
static uint32_t g_frame_draws;                      // of the last frame, whether it had one or not
static uint32_t g_main_zw, g_main_zh, g_main_zdraws;   // of those targets the scene: see main_target_note
static int g_main_zwhole;                               // that scene is from a frame walked to its end
int gv_half_wide;                                       // a PS4 Pro (set in plugin_load): a target half as wide counts too, checkerboard
static uint32_t main_wide(const pm4_rt_t *r) { return gv_half_wide && r->w < r->h ? 2u * r->w : r->w; }
static int main_shape(const pm4_rt_t *r)
{
    const uint32_t w = main_wide(r);
    return !(r->flags & PM4RT_TSONLY) && r->draws && ((w * 9u >= r->h * 15u && w * 9u <= r->h * 17u) || sr_size(r->w, r->h));
}
static void main_target_note(const pm4_frame_t *f)
{
    uint32_t most = 0, n = 0, mostz = 0, zw = 0, zh = 0, area = 0;
    g_frame_draws = f->draws;
    for (uint32_t i = 0; i < f->nrt; i++) {
        const pm4_rt_t *r = &f->rt[i];
        if (!main_shape(r)) continue;
        const uint32_t size = r->w << 16 | r->h;
        uint32_t j = 0;
        while (j < n && g_main_sizes[j] != size) j++;
        if (j == n && n < 16u) { g_main_sizes[n++] = size; g_main_nsizes = n; }
        if (r->zdraws > mostz) { mostz = r->zdraws; zw = r->w; zh = r->h; area = main_wide(r) * r->h; }
        if (r->draws <= most) continue;
        most = r->draws;
        g_main_w = r->w; g_main_h = r->h; g_main_draws = f->draws;
    }
    if (!most) return;
    g_main_scans++;
    // the scene is the largest of those targets with a real part of the depth tested draws (a quarter of the most, 16 at
    // least), not the one with the most of them: half and quarter size helpers of a full size scene (particles, ambient
    // occlusion, depth and velocity at 960x540) may take more depth tested draws than the scene itself
    for (uint32_t i = 0; i < f->nrt; i++) {
        const pm4_rt_t *r = &f->rt[i];
        if (!main_shape(r) || r->zdraws < 16u || 4u * r->zdraws < mostz || main_wide(r) * r->h <= area) continue;
        area = main_wide(r) * r->h; zw = r->w; zh = r->h;
    }
    // a frame cut short (a list cut, the structure changed) names only the targets before the cut: often the helpers of
    // the scene and not the scene. It does not replace the scene of a whole frame; before one it may only make it larger.
    // With twice the depth tested draws it is another, bigger scene and replaces it: a menu walked to its end must not stay
    // the size for good when the game itself is only ever seen in cut frames
    if (f->abort) {
        const pm4_rt_t was = { .w = g_main_zw, .h = g_main_zh };
        const int bigger = mostz && mostz >= 2u * g_main_zdraws;
        if (!bigger && (g_main_zwhole || !mostz || area <= main_wide(&was) * was.h)) return;
        if (bigger) g_main_zwhole = 0;
    }
    g_main_zwhole |= !f->abort;
    g_main_zdraws = mostz;
    if (mostz) { g_main_zw = zw; g_main_zh = zh; }
}
uint32_t gv_target_scans(void) { return g_main_scans; }
uint32_t gv_frame_draws(void) { return g_frame_draws; }
uint32_t gv_main_target(uint32_t *w, uint32_t *h) { *w = g_main_w; *h = g_main_h; return g_main_draws; }
uint32_t gv_scene_target(uint32_t *w, uint32_t *h) { *w = g_main_zw; *h = g_main_zh; return g_main_zdraws; }
int gv_has_target(uint32_t w, uint32_t h)
{
    for (uint32_t i = 0; i < g_main_nsizes; i++)
        if ((g_main_sizes[i] >> 16) + 16u - w <= 32u && (g_main_sizes[i] & 0xFFFFu) + 16u - h <= 32u) return 1;
    return 0;
}

static void process_scan(void)
{
    late_report();
    pm4_frame_t *f = &g_scan;
    main_target_note(f);
    S.scans++;
    S.last_scan_draws = f->draws;
    if (f->abort && f->abort != 99) {
        lg("GV scan %u incomplete (abort %d at %u dwords, %u us): retrying\n", S.scans, f->abort, f->abort_at_dw, f->us);
    }
    pm4_rank(f, g_dw, g_dh);
    write_scan_file(f, S.scans);
    lg("GV scan %u: %u dw, %u packets, %u IBs (%u unreadable), %u draws, %u dispatches, %u passes, %u targets, %u T# hits, "
       "%u us -> scan_%u.txt\n", S.scans, f->dwords, f->packets, f->ibs, f->ib_unreadable, f->draws, f->dispatches,
       f->passes, f->nrt, f->tsharp_hits, f->us, S.scans % 8u);
    // In multi-submit games (CUSA03041), if g_scan_state=1 was armed mid-frame right before the 256B flip DCB,
    // the scan only sees the flip submit (~1083 dw, <=2 draws, 1 target). Retry immediately on the next full frame!
    if (f->draws < 16u && S.scans <= 4u) {
        lg("GV scan %u saw only %u draws (mid-frame flip submit): scheduling immediate full-frame retry\n", S.scans, f->draws);
        g_scan_state = 1;
        return;
    }
    // Menu / loading screen with too few draws (< 64): do not waste calibration time on 2D UI targets; re-scan in ~6s
    if (f->draws < 64u) {
        S.last_scan_frame = R.frames;
        if (S.st == ST_SCAN) S.st = ST_NONE;
        lg("GV: menu/loading scene (%u draws < 64): waiting for 3D scene\n", f->draws);
        return;
    }
    // depth: best scoring DB target
    int bz = -1;
    for (uint32_t i = 0; i < f->nrt; i++)
        if (f->rt[i].d.depth && f->rt[i].score >= 50 && (bz < 0 || f->rt[i].score > f->rt[bz].score)) bz = (int)i;
    if (bz >= 0) {
        const pm4_rt_t *z = &f->rt[bz];
        S.depth_ok = !(z->flags & PM4RT_MSAA) && (z->d.fmt == 3 || z->d.fmt == 2 || z->d.fmt == 1);
        S.zd = z->d; S.zaddr = z->base; S.zw = z->w; S.zh = z->h;
        S.zcap = z->d;
        {   // the game's own T# of this depth buffer (tile index / pitch), if it was sampled
            uint32_t tt, tp;
            if (pm4_rt_game_tsharp(z, &tt, &tp)) {
                if (tt != z->d.tile || tp != z->d.pitch) lg("GV depth: game samples it with tile %u pitch %u (DB: tile %u pitch %u): using the game's\n", tt, tp, z->d.tile, z->d.pitch);
                S.zcap.tile = tt; S.zcap.pitch = tp;
            }
        }
        uint32_t rev = z->zfunc[4] + z->zfunc[6], fwd = z->zfunc[1] + z->zfunc[3];
        S.zrev = rev > fwd;
        lg("GV depth: %010llx %s %ux%u tile %u, %u draws, ZFUNC greater %u / less %u -> %s Z%s\n", (unsigned long long)z->base,
           pm4_fmt_name(1, z->d.fmt), z->w, z->h, z->d.tile, z->draws, rev, fwd, S.zrev ? "reversed" : "normal",
           (z->flags & PM4RT_COMPRESSED) ? " (HTILE: valid only if the game decompressed it before the end of the frame)" : "");
    }
    if (S.st != ST_SCAN) {
        if (S.cfg.vel_on) {
            for (uint32_t i = 0; i < f->nrt; i++) {
                const pm4_rt_t *r = &f->rt[i];
                if (pm4_desc_eq(&r->d, &S.cfg.vd) && r->ordinal == S.cfg.vord && !(r->flags & PM4RT_ALIASED) && r->base && r->w && r->h) {
                    S.cfg.vscan_addr = r->base; S.cfg.vscan_w = r->w; S.cfg.vscan_h = r->h;
                    S.prof_cand.base = r->base; S.prof_cand.w = r->w; S.prof_cand.h = r->h; S.prof_cand.flags = r->flags;
                    break;
                }
            }
            cfg_depth_update();
        }
        return;
    }
    // keep this session's hard rejections out of the new list
    for (int i = 0; i < S.ncand && S.nrej < 12; i++) if (S.cand[i].state == -1) S.rej[S.nrej++] = S.cand[i];
    // velocity candidates: colour targets, score >= 30, best first; RGBA16 twice (xy and zw)
    S.ncand = 0;
    for (int pass = 0; pass < 2; pass++)
        for (uint32_t i = 0; i < f->nrt && S.ncand < 12; i++) {
            const pm4_rt_t *r = &f->rt[i];
            if (r->d.depth || r->score < 30 || r->d.num == 4 || r->d.num == 5) continue;
            if (!(r->nch == 2 || (r->nch == 4 && r->bpp >= 8))) continue;
            if (pass == 1 && !(r->nch == 4 && r->bpp == 8)) continue;
            cand_t c = { r->d, r->ordinal, (uint32_t)pass, r->score - pass * 5, 0, "", 0, 0, 0, r->base, r->w, r->h, r->flags };
            if (pm4_rt_game_tsharp(r, &c.ttile, &c.tpitch)) c.tok = 3;
            int dup = 0;
            for (int j = 0; j < S.nrej; j++) if (pm4_desc_eq(&S.rej[j].d, &c.d) && S.rej[j].ord == c.ord && S.rej[j].swz == c.swz) dup = 1;
            for (int j = 0; j < S.ncand; j++) if (pm4_desc_eq(&S.cand[j].d, &c.d) && S.cand[j].ord == c.ord && S.cand[j].swz == c.swz) dup = 1;
            if (!dup) S.cand[S.ncand++] = c;
        }
    for (int a = 0; a < S.ncand; a++)          // sort by score (insertion)
        for (int b = a + 1; b < S.ncand; b++)
            if (S.cand[b].score > S.cand[a].score) { cand_t t = S.cand[a]; S.cand[a] = S.cand[b]; S.cand[b] = t; }
    for (int i = 0; i < S.ncand && i < 6; i++) {
        char nm[80]; cand_name(&S.cand[i], nm, sizeof(nm));
        lg("GV candidate %d: %s score %d\n", i + 1, nm, S.cand[i].score);
    }
    if (!S.ncand) { S.st = ST_NONE; S.last_scan_frame = R.frames; lg("GV: no 2-channel / RGBA16 target that could be velocity (see scan file)\n"); return; }
    if (S.have_prof) {   // a stored candidate that failed validation goes first
        for (int i = 0; i < S.ncand; i++)
            if (pm4_desc_eq(&S.cand[i].d, &S.prof_cand.d) && S.cand[i].ord == S.prof_cand.ord && S.cand[i].swz == S.prof_cand.swz && i) {
                cand_t t = S.cand[0]; S.cand[0] = S.cand[i]; S.cand[i] = t;
            }
    }
    start_candidate(0);
}
#include "gvlook.h"

// 'z' view before calibration: robust centre / spread of the raw values of the last snapshot, so that 1 MAD of the raw
// values shows as 8 px (the structure of an unknown buffer becomes visible whatever its units)
static float kth_(float *a, int n, int k)
{
    int lo = 0, hi = n - 1;
    while (lo < hi) {
        float p = a[(lo + hi) >> 1]; int i = lo, j = hi;
        while (i <= j) { while (a[i] < p) i++; while (a[j] > p) j--; if (i <= j) { float t = a[i]; a[i] = a[j]; a[j] = t; i++; j--; } }
        if (k <= j) hi = j; else if (k >= i) lo = i; else return a[k];
    }
    return a[k];
}
static void view_norm(const gv_rec_t *rec)
{
    if (!g_snapm) return;
    float *vtmp = g_snapm->vtmp;
    float med[2], va[2];
    for (int ax = 0; ax < 2; ax++) {
        int n = 0;
        for (int i = 0; i < GV_NB; i++) {
            float v = ax ? rec[i].ry : rec[i].rx; uint32_t u; memcpy(&u, &v, 4);
            if ((rec[i].flags & GVREC_GVALID) && (u & 0x7F800000u) != 0x7F800000u) vtmp[n++] = v;
        }
        if (n < 64) return;
        med[ax] = kth_(vtmp, n, n / 2);
        for (int i = 0; i < n; i++) { float d = vtmp[i] - med[ax]; vtmp[i] = d < 0 ? -d : d; }
        float mad = kth_(vtmp, n, n / 2);
        va[ax] = mad > 1e-12f ? 8.0f / mad : 1.0f;
    }
    S.cfg.vax = va[0]; S.cfg.vay = va[1]; S.cfg.vbx = -va[0] * med[0]; S.cfg.vby = -va[1] * med[1];
    cfg_publish(&S.cfg);
}

static int snap_ready(void)
{
    if (g_snap_state != 2) return 0;
    if ((uint32_t)*(volatile uint64_t *)GVO(GVO_SNAPL) != g_snap_seq) {
        if (++S.snap_wait > 500) { g_snap_state = 0; S.snap_wait = 0; }   // 1 s: frame was dropped, ask again
        return 0;
    }
    S.snap_wait = 0;
    if (!g_snapm && g_gv_alloc)
        g_snapm = (gv_snap_mem_t *)g_gv_alloc((sizeof(*g_snapm) + 0xFFFFu) & ~(size_t)0xFFFFu, 0x10000, 0 /*WB_ONION*/);
    if (!g_snapm) { g_snap_state = 0; return 0; }
    memcpy(g_snapm->snap, GVO(GVO_SNAP), sizeof(g_snapm->snap));   // onion memory: cached CPU reads
    g_snap_state = 0;
    return 1;
}

static void process_validation(void)
{
    if (g_val_state != 2) return;
    // wait until every copy of that frame is done
    int n = g_val_n;
    uint32_t e = g_val_fseq[4];
    for (int i = 0; i < n; i++) {
        uint32_t k = g_val_fseq[i] & 0xFFu, s = g_val_fseq[i] >> 8;
        if ((uint32_t)clbl((int)k)[1] != s) return;
    }
    if (e != 0xFFFFFFFFu && (uint32_t)clbl((int)(e & 0xFFu))[1] != (e >> 8)) return;
    if (n && e != 0xFFFFFFFFu) {
        volatile uint32_t *a = (volatile uint32_t *)GVO(GVO_CSTAT + (g_val_fseq[n - 1] & 0xFFu) * 16u);
        volatile uint32_t *b = (volatile uint32_t *)GVO(GVO_CSTAT + (e & 0xFFu) * 16u);
        int same = a[0] == b[0] && a[1] == b[1];
        S.val_n++;
        if (same) S.val_ok++; else S.val_bad++;
        lg("GV validation: copy after the last write %08x/%u vs end of frame %08x/%u -> %s (%u same, %u different)\n",
           a[0], a[1], b[0], b[1], same ? "same" : "DIFFERENT", S.val_ok, S.val_bad);
    }
    g_val_state = 0;
}

static double g_gpu_rate = 0;
void gv_set_gpu_rate(double r) { g_gpu_rate = r; }

static void log_status(void)
{
    uint32_t wn = R.walk_n ? R.walk_n : 1u;
    double gms = 0;
    lg("GV %s: frames %u walked %u (abort %u, busy %u) walk %u us avg %u max | captured splice %u split %u eof %u fixed %u, "
       "not written %u, uncuttable %u | gv8 blocks valid %u agree %u used %u (avg/frame) | mem queries %u (fail %u)%s\n",
       st_name[S.st], R.frames, R.walked, R.aborted, R.contended, R.walk_us_sum / wn, R.walk_us_max, R.cap_splice, R.cap_split,
       R.cap_eof, R.cap_fixed, R.not_written, R.uncuttable, R.gs_n ? R.gs_valid / R.gs_n : 0u,
       R.gs_n ? R.gs_agree / R.gs_n : 0u, R.gs_n ? R.gs_used / R.gs_n : 0u, g_mq, g_mq_fail, S.shadow ? " SHADOW" : "");
    lg("GV walk aborts: time %u size %u badpkt %u unreadable %u | last: at dw %u of %u walked\n", g_abkind[1], g_abkind[2], g_abkind[3], g_abkind[4], g_abdw, g_abdw_all);
    (void)gms;
    if (R.gpu_n && g_gpu_rate > 0) {
        double cap = (double)R.gpu_cap / R.gpu_n / g_gpu_rate * 1000.0, gv = (double)R.gpu_gv / R.gpu_n / g_gpu_rate * 1000.0;
        lg("GV GPU time per frame: copies %.3f ms + gv8 %.3f ms (warp8g extra is inside the warp figure of the pass line)\n", cap, gv);
        // GPU budget watchdog: only enforced once active, with realistic budget for 1080p velocity + depth copies
        if (S.st == ST_ACTIVE && cap + gv > 3.0 && !R.wd_gpu && !(g_letters & GVL_WIDE)) { R.wd_gpu = 1; lg("GV GPU watchdog: %.2f ms, warp8g per-pixel game vectors OFF\n", cap + gv); }
        else if (S.st == ST_ACTIVE && cap + gv > 4.0 && R.wd_gpu && !(g_letters & GVL_WIDE)) {
            lg("GV GPU watchdog: %.2f ms over budget: velocity subsystem OFF for this session\n", cap + gv);
            S.st = ST_NONE; S.rescans = 3; S.depth_ok = 0; cfg_for(NULL, NULL, 0);
        }
    }
    R.walk_us_sum = R.walk_n = R.walk_us_max = 0; R.wd_hits = 0;
    R.cap_splice = R.cap_split = R.cap_eof = R.cap_fixed = R.not_written = R.uncuttable = R.walked = R.aborted = 0;
    R.gs_valid = R.gs_agree = R.gs_used = R.gs_n = 0; R.gpu_cap = R.gpu_gv = R.gpu_n = 0;
}

static void do_dump(void)
{
    // freeze captures, let the GPU finish the last frames, write the grids + snapshot, unfreeze
    static int phase = 0; static uint32_t t0 = 0;
    if (phase == 0) { g_freeze = 1; t0 = R.frames; phase = 1; if (g_snap_state == 0) {} return; }
    if (R.frames < t0 + 6) return;
    const struct { const char *n; uint32_t off, sz; uint8_t *base; } fl[3] = {
        { GV_DIR "/gv_vel_480x270_f32x4.bin", GVW_G, CELLS_W * CELLS_H * 16, g_gvw },
        { GV_DIR "/gv_depth_480x270_f32x2.bin", GVW_Z, CELLS_W * CELLS_H * 8, g_gvw },
        { GV_DIR "/gv_snap_120x68_rec40.bin", GVO_SNAP, GV_NB * 40, g_gvo } };
    for (int i = 0; i < 3; i++) {
        char tmp[96]; snprintf(tmp, sizeof(tmp), "%s.tmp", fl[i].n);
        FILE *f = fopen(tmp, "wb");
        if (f) { fwrite(fl[i].base + fl[i].off, 1, fl[i].sz, f); fflush(f); fclose(f); rename(tmp, fl[i].n); }
    }
    lg("GV dump written: gv_vel_480x270_f32x4.bin, gv_depth_480x270_f32x2.bin, gv_snap_120x68_rec40.bin (tools/gv_view.py)\n");
    g_freeze = 0; phase = 0;
    S.letters_seen |= GVL_DUMP;
}

// ---- depth probe, IO thread ----
#define PD_DIR      GV_DIR "/depth_dump"
#define PD_TRIGGER  GV_DIR "/depth_dump_now"
#define PD_TABLE_US 10000000u          // depth-target table (one full walk of a frame) every 10 s
static struct {
    uint64_t t_stat, t_scan, t_trig, t_dump0;
    uint32_t scans, retries, run, written, ringfull0, empty;   // empty: complete scans in a row without the target
    uint32_t small;   // scan_small_note
    uint64_t gz_ticks, gc_ticks; uint32_t gz_n, gc_n, walk_sum, walk_max, walk_n, zok;
    uint64_t gb_ticks; uint32_t gb_n, bok;
    int active;
    char meta[96];
} P;

static const char *pdz_name(int z)
{
    switch (z) {
    case PDZ_SPLICE: return "splice";        // copied right before the entry that overwrites it
    case PDZ_SPLIT: return "split";          // copied between two packets of the overwriting entry
    case PDZ_NEXT: return "next-frame";      // never overwritten: copied before the first command of the next frame
    case PDZ_ALIASED: return "ALIASED-uncuttable";
    case PDZ_UNWRITTEN: return "NOT-WRITTEN";
    case PDZ_REFUSED: return "REFUSED";
    case PDZ_ABORT: return "WALK-ABORTED";
    default: return "none";
    }
}

static int probe_mem(void)
{
    if (g_pd_mem) return g_pd_mem == 1;
    if (!g_gv_alloc) { g_pd_mem = -1; return 0; }
    if (!g_gvo) g_gvo = (uint8_t *)g_gv_alloc(GVO_SZ, 0x10000, 0 /*WB_ONION*/);
    if (!g_pdr) g_pdr = (uint8_t *)g_gv_alloc(PD_RING_SZ, 0x10000, 0 /*WB_ONION: the IO thread reads it*/);
    if (!g_gvo || !g_pdr) {
        lg("GVP memory unavailable (gvo %p ring %p): no dumps this session\n", (void *)g_gvo, (void *)g_pdr);
        g_pd_mem = -1;
        return 0;
    }
    lg("GVP memory: ring %u + commands %u = %u bytes (WB_ONION)\n", PD_RING_SZ, GVO_SZ, PD_RING_SZ + GVO_SZ);
    __atomic_store_n(&g_pd_mem, 1, __ATOMIC_RELEASE);
    return 1;
}

static const char *mv_decode(uint32_t num)
{
    return num == 7 ? "half" : num == 0 ? "unorm16" : num == 1 ? "snorm16" : num == 5 ? "sint16" : "uint16";
}

// ---- TAA resolve pass detector (pm4scan.h pm4_taa_t; stage 1, shadow by default). During the velocity SEARCH the scan
// walk recognises the pass that reads the current colour, a history colour, depth and a 2-channel float screen-size
// texture (the velocity buffer); probe_scan logs it ('GV TAA pass' / 'GV TAA none after N frames'). Behaviour changes
// only with /data/bb_probe/gv_taa present: its velocity texture goes first among the candidates (the canvas check still
// decides); with the token 'skip' a title with no TAA pass in GV_TAA_SKIP_SCANS complete game scans (and no vectors
// found / cached) ends the vector search at once and goes to the camera / depth path (gvs_tick, as a give-up).
static int z_evidence(const pm4_rt_t *z);
static void z_look_scan(const pm4_frame_t *f);
static int z_rev_of(const pm4_rt_t *z);
static int z_pick(const pm4_frame_t *f);
static uint32_t z_tested(const pm4_rt_t *z);
static void zp_tick(void);
static void taa_reset(void)
{
    g_taa_vel = g_taa_hist = 0; g_taa_depth = 0;
    g_taa_found = g_taa_none = g_taa_cand = g_taa_said_none = g_taa_skip_req = 0;
    g_taa_src = 0; g_taa_skip_vscan = 0;
    g_light_scan = 0; g_light_on = g_light_miss = 0; g_v4_vel = g_v4_seen = 0; g_v4_moves = 0; g_whole_said = 0; g_play_scans = 0; g_seen_whole = g_seen_cut = 0; g_put_off = 0;
    memset(g_v4_dead, 0, sizeof(g_v4_dead));
}
static void vprobe_load(void)
{
    char b[16];
    int fd = sceKernelOpen(GV_DIR "/vec_probe", 0, 0);
    if (fd < 0) { vprobe_arm(2); return; }   // no file: measure and order
    long n = (long)sceKernelRead(fd, b, sizeof(b) - 1);
    sceKernelClose(fd);
    vprobe_arm(n > 0 && b[0] == '2' ? 2 : n > 0 && b[0] == '1' ? 1 : 0);
}
static void heavy_load(void)
{
    char b[16];
    int fd = sceKernelOpen(GV_DIR "/scan_heavy", 0, 0);
    g_heavy = 1;
    if (fd < 0) return;
    long n = (long)sceKernelRead(fd, b, sizeof(b) - 1);
    sceKernelClose(fd);
    b[n > 0 ? n : 0] = 0;
    g_heavy = strncmp(b, "off", 3) != 0;
    klog("[bb_probe] scan_heavy: %s\n", g_heavy ? "on" : "off (no light walk, no four-channel velocity)");
}
static void taa_load(void)
{
    char b[128];
    int fd = sceKernelOpen(GV_DIR "/gv_taa", 0, 0);
    if (fd < 0) { g_taa_boost = 1; g_taa_skip = 0; return; }   // taa2: no file = boost on, no skip
    long n = (long)sceKernelRead(fd, b, sizeof(b) - 1);
    sceKernelClose(fd);
    if (n < 0) n = 0;
    b[n] = 0;
    g_taa_boost = 1;
    g_taa_skip = 0;
    for (const char *q = b; *q; q++) {
        if (!(q == b || q[-1] == ' ' || q[-1] == ',' || q[-1] == '\t' || q[-1] == '\n' || q[-1] == '\r')) continue;
        if (!strncmp(q, "skip", 4)) g_taa_skip = 1;
        if (!strncmp(q, "off", 3)) g_taa_boost = 0;   // taa2: shadow only (log, no reordering)
    }
    klog("[bb_probe] gv_taa: %s%s\n", g_taa_boost ? "the velocity of a TAA resolve pass goes first among the candidates"
                                                 : "'off': TAA pass logged only",
         g_taa_skip ? "; no TAA pass in " "24" " complete game scans -> camera / depth path (skip)" : "");
}
// probe_scan (IO thread), after the walk / merge of the pieces
static void taa_scan(pm4_frame_t *f)
{
    if (!f->taa_on && !f->ntaa) return;   // the detector did not run on this scan (LOCKED, cam-only, after a give-up)
    int b = pm4_taa_finalize(f);
    for (uint32_t i = 0; i < f->ntaa; i++) g_taa_cand += !f->taa[i].ok;
    if (b >= 0) {
        const pm4_taa_t *a = &f->taa[b];
        uint64_t h = a->hist[a->ok - 1];
        uint32_t ev = 0;
        for (uint32_t i = 0; i < f->ntaa; i++) if (f->taa[i].ok && f->taa[i].vel == a->vel) ev += f->taa[i].hits;
        g_taa_found++;
        if (a->vel != g_taa_vel || h != g_taa_hist || g_taa_found <= 1u || !(g_taa_found & 31u))
            lg("GV TAA pass: scan %u, %s event %u (%u events), vel=%010llx %s %s %ux%u hist=%010llx (%s) depth=%010llx "
               "cur=%010llx%s%s\n", P.scans, a->cs ? "CS" : "PS", a->ev, ev, (unsigned long long)a->vel,
               a->vel_fmt == 5u ? "16_16" : "32_32", pm4_num_name(a->vel_num), a->vel_w, a->vel_h, (unsigned long long)h,
               a->how[a->ok - 1] == 1u ? "written later" : a->how[a->ok - 1] == 2u ? "ping-pong" : "CS pair",
               (unsigned long long)a->depth, (unsigned long long)a->cur, g_taa_boost ? " | boost" : " | shadow",
               a->depth && g_taa_boost ? " | depth choice: this depth first" : "");
        g_taa_vel = a->vel; g_taa_hist = h; g_taa_evd = a->ev_d;
        {   // taa2: the TAA velocity is composed by one draw from a geometry velocity (>= 8 depth-tested draws wrote
            // it): that one goes first, the composed one right after (CUSA13801 wave5b: TAA reads 094c688000, made
            // from 0932328000 + depth + the previous composed one; 0932328000 is the one the canvas trusted)
            uint64_t src = 0;
            uint32_t sz = 0;   // taa2-b (Z2 / Z3): of every input, the one with the most depth-tested writes this frame
            for (uint32_t i = 0; i < f->ntaa_src; i++) {
                if (f->taa_src[i][0] != a->vel) continue;
                for (uint32_t r = 0; r < f->nrt; r++)
                    if (f->rt[r].base == f->taa_src[i][1] && !f->rt[r].d.depth && f->rt[r].wzdraws >= 8u && f->rt[r].wzdraws > sz) {
                        src = f->taa_src[i][1]; sz = f->rt[r].wzdraws;
                    }
            }
            if (src != g_taa_src)
                lg("GV TAA velocity source: %010llx (geometry velocity, goes first) -> %010llx (the TAA pass reads it)\n",
                   (unsigned long long)src, (unsigned long long)a->vel);
            g_taa_src = src;
        }
        if (a->depth) g_taa_depth = a->depth;   // depthfix: z_pick prefers the depth target the TAA pass reads
        return;
    }
    // a complete game-size scan without a confirmed pass
    if (f->draws < GVW_GAME_DRAWS || f->abort || g_scan_rs.result > 1) return;
    g_taa_none++;
    if (g_taa_found || g_taa_none < GV_TAA_SKIP_SCANS || g_taa_said_none) return;
    g_taa_said_none = 1;
    lg("GV TAA none after %u frames (complete game scans; %u unconfirmed signature events)%s\n", g_taa_none, g_taa_cand,
       g_taa_skip ? (gvc_has_v() ? " | skip: not taken, vectors in gvcache"
                                 : " | skip: velocity search ends, camera / depth path") : " | shadow");
    // gvs_tick takes it as a give-up, except with vectors trusted / confirmed this session (it returns before)
    if (g_taa_skip && !gvc_has_v()) g_taa_skip_req = 1;   // gvs_tick: taken only with no V / pin / trusted target
}

// the four-channel velocity of this scan (after taa_scan, before mv_collect)
static int v4_dead(uint64_t base)
{
    uint64_t now = sceKernelGetProcessTime();
    for (uint32_t i = 0; i < 4u; i++) if (g_v4_dead[i].base == base && now < g_v4_dead[i].until) return 1;
    return 0;
}
// the target in the check is one, and nothing has proven it yet
static int v4_trial(void)
{
    if (!V.ok || !V.wide || V.seeded || __atomic_load_n(&V.id, __ATOMIC_ACQUIRE)) return 0;
    for (int k = 0; k < g_mvc_n; k++) if (g_mvc[k].base == V.addr && g_mvc[k].whole) return 1;
    return V.d.fmt == 12u || uv_is(V.addr);
}
// the ALIASED target the temporal pass of this scan reads: is it whole when the canvas runs? For mv_collect
static void whole_scan(const pm4_frame_t *f)
{
    pm4_wr_t by = { 0, 0, 0, 0 };
    const pm4_rt_t *r = NULL;
    int seen = 0;
    g_whole_vel = 0;
    if (!f->v4_on || !g_taa_boost || !g_taa_vel || v4_dead(g_taa_vel)) return;
    for (uint32_t i = 0; i < f->ntaa; i++) seen |= f->taa[i].ok && f->taa[i].vel == g_taa_vel;   // the pass is in this scan
    const pm4_rt_t *last = NULL;   // one address can hold several targets of a frame (another height, another format): the one drawn last is there at the end
    for (uint32_t i = 0; i < f->nrt; i++) {
        const pm4_rt_t *x = &f->rt[i];
        if (x->base != g_taa_vel || x->d.fmt == 12u || x->d.depth) continue;
        if (x->flags & PM4RT_ALIASED) r = x;
        if (x->wdraws && (!last || x->last_draw > last->last_draw)) last = x;
    }
    if (!seen || !r) return;
    // drawn in this frame and ALIASED: overwritten since its last draw, whatever the pass has in its table. Only a target no draw
    // writes (a compute shader does) can have been written after the target before it
    int w = last && !(last->flags & PM4RT_ALIASED) ? 1 : last ? (by.base = last->base, by.size = last->size, by.last = last->last_draw, 0) :
            pm4_whole(f, r->base, r->size, g_taa_evd, &by);
    uint32_t say = 1u + (uint32_t)(w + 1) + (uint32_t)(r->base >> 8 & 0xFFFFFFu) * 4u;
    if (say != g_whole_said) {
        g_whole_said = say;
        if (w > 0)
            lg("GVW %010llx is ALIASED, but nothing is written over it after the temporal pass (draw %u): whole at the end of the frame, a candidate\n",
               (unsigned long long)r->base, g_taa_evd);
        else if (!w && last)
            lg("GVW %010llx is ALIASED: written over after its own last draw (%u): not taken\n", (unsigned long long)r->base, by.last);
        else if (!w)
            lg("GVW %010llx is ALIASED: %s %010llx (%llu bytes) is written over it up to draw %u, after the temporal pass (draw %u): it needs a copy "
               "right behind that pass, not taken\n", (unsigned long long)r->base, by.kind == ~0u ? "a DMA to" : (by.kind >> 16) ? "depth target" : "colour target",
               (unsigned long long)by.base, (unsigned long long)by.size, by.last, g_taa_evd);
        else lg("GVW %010llx is ALIASED, and the frame has too many targets to tell when: not taken\n", (unsigned long long)r->base);
    }
    g_whole_vel = r->base; g_whole_is = w > 0;
}
static void v4_scan(pm4_frame_t *f)
{
    uint64_t was = g_v4_vel;
    g_v4_vel = 0;
    whole_scan(f);
    if (!f->v4_on) return;
    for (uint32_t i = 0; i < f->ntaa; i++) if (f->taa[i].ok) return;   // this frame has a two-channel one
    int b = pm4_v4_pick(f, v4_dead);
    if (b < 0) return;
    const pm4_taa_t *a = &f->v4[b];
    for (uint32_t i = 0; i < f->nrt; i++) if (f->rt[i].base == a->vel && f->rt[i].d.fmt == 12u) {
        fv_evid(&f->rt[i]);
        if (!fv_fixed(a->vel, &f->rt[i].d, f->rt[i].slot_mask)) break;   // it goes by its name (velfind.h)
        for (int k = g_mvc_n - 1; k >= 0; k--) if (g_mvc[k].taa == V4_TAA) v4_forget(k);
        return;
    }
    // The canvas reads one address until a scan names another. A target that lies elsewhere in every scan is stale in most frames: no
    // decode can prove itself on it, so it gets no trial until it has stayed for one scan
    g_v4_moves = g_v4_seen && a->vel != g_v4_seen ? g_v4_moves + 1u : 0u;
    g_v4_seen = a->vel;
    if (g_v4_moves >= 3u) {
        if (g_v4_moves == 3u) lg("GVW the four-channel velocity lies at another address in every scan (now %010llx): not taken\n", (unsigned long long)a->vel);
        for (int k = g_mvc_n - 1; k >= 0; k--) if (g_mvc[k].taa == V4_TAA) v4_forget(k);
        return;
    }
    g_v4_vel = a->vel;
    for (int k = g_mvc_n - 1; k >= 0; k--)                             // the target moved: its old address holds something else
        if (g_mvc[k].taa == V4_TAA && g_mvc[k].base != a->vel) v4_forget(k);
    if (a->vel == was) return;
    lg("GV TAA pass: scan %u, %s event %u (%u events), vel=%010llx 16_16_16_16 FLOAT %ux%u hist=%010llx + %010llx depth=%010llx | four "
       "channels, a G-buffer target: a candidate below the 16_16 ones\n", P.scans, a->cs ? "CS" : "PS", a->ev, a->hits, (unsigned long long)a->vel,
       a->vel_w, a->vel_h, (unsigned long long)a->hist[0], (unsigned long long)a->hist[1], (unsigned long long)a->depth);
    gvw_note("V4 %010llx 16_16_16_16 FLOAT %ux%u: the velocity by the frame's structure (%s event %u)\n", (unsigned long long)a->vel,
             a->vel_w, a->vel_h, a->cs ? "CS" : "PS", a->ev);
}
static int mv_score(const mv_cand_t *c)
{
    if (c->taa == V4_TAA || c->taa == UV_TAA) return GVW_MIN_SCORE;
    uint32_t sw, sh;
    scene_size(&sw, &sh);
    int s = c->d.num == 7 ? 30 : c->d.num == 1 ? 20 : c->d.num == 0 ? 15 : 0;
    if (c->flags & PM4RT_SAMPLED) s += 20;
    if (c->zdraws) s += 20;
    if (c->draws >= 64u) s += 20;
    if (c->w >= sw && c->h >= sh) s += 10;
    if (c->flags & PM4RT_ALIASED) s -= 30;
    if (!scene_scaled())   // a pin is the address at the scan-out size; at another size other memory holds the target
        for (int i = 0; i < g_mv_npin; i++) if (g_mv_pin[i] == c->base && !g_mv_pin_hint) s += 1000 - 100 * i;
    if (g_taa_boost && c->taa == 2u) s += 900;   // taa2: the geometry velocity the TAA velocity is made from
    else if (g_taa_boost && c->taa) s += g_taa_src ? 800 : 900;   // read by the TAA resolve pass (below an exact pin)
    return s;
}

// mv mode: remember every 2-channel 16-bit target of at least half the scene size seen by this scan
static void mv_collect(const pm4_frame_t *f)
{
    uint32_t sw, sh;
    scene_size(&sw, &sh);
    int full_scan = !f->abort && f->draws >= GVW_GAME_DRAWS
#ifdef GVO_SNAP
                    && g_scan_rs.result <= 1
#endif
                    ;
    if (full_scan && V.ok && !uv_is(V.addr) && __atomic_load_n(&V.id, __ATOMIC_ACQUIRE)) {
        // identity: the same address with another descriptor is a different surface at once; an address absent from
        // the frame needs two complete game scans in a row. Another 2-channel target in the frame is no evidence about
        // this one (review: one frame with an unrelated 16_16 target revoked the identification after a single scan)
        int same_v = 0, diff_v = 0;
        const pm4_rt_t *drs = NULL;
        for (uint32_t i = 0; i < f->nrt; i++) {
            const pm4_rt_t *r = &f->rt[i];
            if (r->base != V.addr) continue;
            if (!r->d.depth && !(r->flags & (PM4RT_DISPLAY | PM4RT_MSAA)) &&
                r->d.fmt == V.d.fmt && r->d.num == V.d.num && r->w == V.w && r->h == V.h) same_v = 1;
            else if (v_resized(r)) drs = r;
            else diff_v = 1;
        }
        if (same_v) V.id_miss = 0u;
        else if (drs && !diff_v) v_resize(drs);
        else if (diff_v || ++V.id_miss >= 2u) {
            uint64_t old_a = V.addr;
            int w = 0;
            for (int k = 0; k < g_mvc_n; k++) if (g_mvc[k].base != old_a) g_mvc[w++] = g_mvc[k];
            g_mvc_n = w;
            if (g_vn_trust_addr && g_vn_trust_addr == old_a) { g_vn_trust_addr = 0; vn_event(VN_LOST, 0, 0); }
            __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
            V.ok = 0; V.seeded = 0; V.pinned = 0; V.id_miss = 0u; V.lost++;
            __atomic_store_n(&V.id, 0, __ATOMIC_RELEASE);
            __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
            V.want_scan = 1;
            lg("GVM identified velocity target %010llx lost identity (%s): rescan (lost %u)\n",
               (unsigned long long)old_a, diff_v ? "format/size changed" : "absent from game scans", V.lost);
        }
    }
    for (uint32_t i = 0; i < f->nrt; i++) {
        const pm4_rt_t *r = &f->rt[i];
        if (r->d.depth || (r->flags & (PM4RT_DISPLAY | PM4RT_MSAA)) || fv_fixed(r->base, &r->d, r->flags & PM4RT_TSONLY ? 0u : r->slot_mask)) continue;
        // mv32: 2 x 32-bit FLOAT when a confirmed TAA resolve pass reads it (taa_scan), 16_16_16_16 FLOAT by v4_scan; 16_16 as before
        if (r->d.fmt != 5u &&
            !((r->d.fmt == 11u && r->d.num == 7u) && g_taa_vel && r->base == g_taa_vel) &&
            !(r->d.fmt == 12u && (r->d.num == 7u || r->d.num == 1u || r->d.num == 0u) && g_taa_vel && r->base == g_taa_vel) &&
            !(r->d.fmt == 12u && r->d.num == 7u && g_v4_vel && r->base == g_v4_vel)) continue;
        if (r->w < sw / 2u || r->h < sh / 2u) continue;
        if (r->d.fmt == 5u && mv_reused(f, i, 1)) continue;
        int j = -1;
        for (int k = 0; k < g_mvc_n; k++) if (g_mvc[k].base == r->base) { j = k; break; }
        if (j >= 0 && g_mvc[j].d.fmt == 12u && r->d.fmt != 12u) { v4_forget(j); j = -1; }   // a 16_16 target lies there now
        int fresh = j < 0;
        if (fresh) {
            if (g_mvc_n < MV_NC) j = g_mvc_n++;
            else {   // table full: replace the weakest
                j = 0;
                for (int k = 1; k < MV_NC; k++) if (g_mvc[k].score < g_mvc[j].score) j = k;
            }
            memset(&g_mvc[j], 0, sizeof(g_mvc[j]));
            g_mvc[j].base = r->base;
        }
        mv_cand_t *c = &g_mvc[j];
        uint32_t tt, tp;
        // descriptor of the observation with the most draws (the geometry passes): the tracker needs that one
        if (fresh || r->draws > c->draws || (r->d.fmt == 5u && c->d.num != r->d.num && mv_reused(f, i, -1))) {
            c->d = r->d; c->cap = r->d; c->w = r->w; c->h = r->h; c->ord = r->ordinal; c->draws = r->draws;
            c->zdraws = r->zdraws; c->slots = r->slot_mask;
            c->tok = pm4_rt_game_tsharp(r, &tt, &tp) ? 1u : 0u;
            if (c->tok) { c->cap.tile = tt; c->cap.pitch = tp; }
        } else if (!c->tok && pm4_rt_game_tsharp(r, &tt, &tp)) {
            c->tok = 1; c->cap.tile = tt; c->cap.pitch = tp;   // the T# the game samples it with (post-process scan)
        }
        uint32_t rf = r->flags;
        if (!(rf & PM4RT_ALIASED)) c->whole = 0;
        else if (g_whole_vel == r->base && r->d.fmt != 12u) c->whole = g_whole_is;   // whole_scan; a scan without the pass says nothing
        if (c->whole) { rf &= ~PM4RT_ALIASED; c->flags &= ~PM4RT_ALIASED; }
        if (g_gvwide) {   // gv_wide: ALIASED as the latest game-size scan saw it (not sticky; small frames do not count
                          // once a game frame saw the candidate: memory is reused differently in menus / loading)
            int game = f->draws >= GVW_GAME_DRAWS, known = c->fdraws >= GVW_GAME_DRAWS;
            if (c->scan != P.scans && (game || !known)) c->flags &= ~PM4RT_ALIASED;
            if (!game && known) rf &= ~PM4RT_ALIASED;
        }
        c->flags |= rf;
        // writer / 'sampled late': only from a scan that covered a whole game frame (abort 0, >= GVW_GAME_DRAWS draws);
        // they are this scan's facts, not the maximum over scans (NP11: one CB draw of a menu frame made the
        // velocity surface 'writer known' for the whole session; 'late' was measured on a partial walk)
        int full = !f->abort && f->draws >= GVW_GAME_DRAWS;
        if (full && (fresh || c->fscan != P.scans + 1u)) { c->wdraws = 0; c->late = 0; c->fscan = P.scans + 1u; }
        uint32_t real = (r->flags & PM4RT_TSONLY) ? r->wdraws : r->draws;   // T#-only rows: placeholders do not count
        // round 2 (gv_scan titles): a real CB writer seen in a partial game-size scan counts too (CUSA05571: the
        // 16_16 960x540 target with its writer never reached TRY, every scan was partial -> 'writer unknown')
        int game = g_gvscan && f->draws >= GVW_GAME_DRAWS;
        if ((full || game) && real > c->wdraws) c->wdraws = real;
        if (full && real) c->wscan = P.scans + 1u;   // the complete scan that itself saw a real write (mvw_invalid)
        if (full && r->samp_last && 2u * r->samp_last >= f->draws + f->dispatches) c->late = 1;   // read in the second half
        if (r->samp_ps > c->samp_ps) c->samp_ps = r->samp_ps;
        if (r->samp_cs > c->samp_cs) c->samp_cs = r->samp_cs;
        c->seen++; c->scan = P.scans;
        if (f->draws > c->fdraws) c->fdraws = f->draws;
        if (g_taa_vel && c->base == g_taa_vel && c->taa != 2u && c->taa != V4_TAA) c->taa = 1;   // read by a confirmed TAA pass (sticky)
        if (g_taa_src && c->base == g_taa_src) c->taa = 2u;                   // taa2: its geometry source (sticky)
        else if (g_v4_vel && c->base == g_v4_vel && r->d.fmt == 12u) c->taa = V4_TAA;
        else if (g_taa_src && c->taa == 2u) c->taa = 0;   // taa2-b: an older source, replaced by another one
    }
    for (int k = 0; k < g_mvc_n; k++) g_mvc[k].score = mv_score(&g_mvc[k]);
    for (int k = 0; k < g_mvc_n; k++) {
        const mv_cand_t *c = &g_mvc[k];
        lg("GVP mv cand %d: %010llx %s %s %ux%u pitch %u allocH %u tile %u (capture T#: %s pitch %u tile %u) | draws %u "
           "zdraws %u slots %03x flags %04x sampled ps %u cs %u | ord %u seen %u last scan %u | score %d%s%s%s\n", k,
           (unsigned long long)c->base, c->d.fmt == 12u ? "16_16_16_16" : c->d.fmt == 11u ? "32_32" : "16_16", pm4_num_name(c->d.num), c->w, c->h, c->d.pitch,
           c->d.alloc_h, c->d.tile, c->tok ? "game" : "CB", c->cap.pitch, c->cap.tile, c->draws, c->zdraws, c->slots, c->flags, c->samp_ps,
           c->samp_cs, c->ord, c->seen, c->scan, c->score, g_gvwide && !c->wdraws ? " | writer unknown (T#-only)" : "",
           g_gvwide && c->late ? " | sampled late" : "", c->whole ? " | aliased before the temporal pass only" : c->taa == V4_TAA ? " | four-channel velocity" : g_taa_boost && c->taa ? (c->taa == 2u ? " | TAA velocity source" : " | TAA velocity") : "");
    }
}

// ---- gv_wide: IO thread (mvfg_pick when the standard gate found nothing, gv_mvfg_invalid of a wide target)
// a candidate that was refused out of hand before scan_heavy: below every other one, whatever its score, and a trial that
// ends nothing (v4_failed)
static int mvc_weak(const mv_cand_t *c) { return c->taa == V4_TAA || c->taa == UV_TAA || c->whole; }
// 2_10_10_10: the layout the pixel shader shows first
static void sq_order(gvw_dec_t *h, int n)
{
    if (n == 2 && g_sqv.xy && strcmp(h[0].name, "sq-xy") != 0) { const gvw_dec_t t = h[0]; h[0] = h[1]; h[1] = t; }
}
static int mvc_rank(const mv_cand_t *c) { return mvc_weak(c) ? c->score - 100000 : c->score; }
// a four-channel target seen before under another address: the decode proven there is tried first (and proven again)
static int v4_known_first(uint32_t num, uint32_t w, uint32_t h, gvw_dec_t *o, int n, int max)
{
    if (!g_v4_known.w || g_v4_known.num != num || g_v4_known.w != w || g_v4_known.h != h) return n;
    const gvw_dec_t *k = &g_v4_known.d;
    int i = 0;
    while (i < n && !(o[i].ax == k->ax && o[i].ay == k->ay && o[i].bx == k->bx && o[i].by == k->by)) i++;
    if (i == n) {
        if (n >= max) return n;
        o[n++] = *k;
    }
    gvw_dec_t d = o[i];
    for (; i > 0; i--) o[i] = o[i - 1];
    o[0] = d;
    return n;
}
static int g_gvwide_ext = 1;
// a FLOAT target that moves (velfind.h): the decodes in shares of the picture first. They are the usual ones of a G-buffer, and as pixels such values are
// all but nothing: no check fails, and the trial of 'px' lasts until 120 frames of motion have gone by
static void fv_order(gvw_dec_t *h, int n)
{
    #define GVW_HMAX_FV (GVW_MAXH_EXT + 2)
    gvw_dec_t o[GVW_HMAX_FV];
    int m = 0;
    if (n > GVW_HMAX_FV) return;
    for (int px = 0; px < 2; px++) for (int i = 0; i < n; i++) if ((strstr(h[i].name, "px") != NULL) == px) o[m++] = h[i];
    memcpy(h, o, (size_t)n * sizeof(h[0]));
}
#if GV_FIT
// gvfit (gvfit.h): the canvas thread hands one gmv_stats frame of the shadow to the IO thread (one slot, dropped while
// full); the IO thread fits the units of the current wide target's address and, when the fit names a decode other than
// the current one, puts it at the current index of that address' decode list (GVF_JUMPS per address) and switches to
// it at once. The canvas check stays the judge (30 good checks to trust, the usual failure rules).
#define GVF_JUMPS 2
typedef struct { volatile uint32_t full; uint32_t gen, seq; float st[GVF_STATS_FLOATS]; } gvf_box_t;
static gvf_box_t g_gvf_box;
// the io thread may be busy for some frames, with a scan or a look: they wait here (CUSA04529 lost 269 of 629). One writer each: at the canvas, out the io thread
#define GVF_WAIT 4u
static gvf_box_t g_gvf_wait[GVF_WAIT]; static volatile uint32_t g_gvf_in = 0, g_gvf_out = 0;
// what the fit thinks of the decode in the check, for that generation alone: 1 it names it, 2 strongly (gvfit_backs). The canvas then takes more failed checks
// before it drops the decode (canvas_live.h CV_MV_BACKED), and one bad in three good still is trust. It stays the judge: without good checks there is none
static volatile uint32_t g_gvf_bk_gen = 0xffffffffu, g_gvf_bk = 0;
// is it the buffer of the frame at hand? The own flow of a frame against the vectors of the same one, of the one before and of the one behind
static struct { uint32_t seq, n; uint64_t mask; float f[64][2], v[64][2]; double e[3]; } g_gvf_lag;
static gvfit_t g_gvf;
// a proven target is heard (gv.h GV_HAS_HEAR): frames of motion in a row in which the fit did not name the decode, and in which it spoke against it
#define GVF_HEAR_INF 120u
static volatile uint32_t g_hear_gen = 0xffffffffu, g_hear_req = 0;
static struct { volatile uint32_t gen, mute, against; uint32_t inf; } g_gvf_say = { 0xffffffffu, 0, 0, 0 };
static uint64_t g_gvf_addr; static uint32_t g_gvf_num = 99u, g_gvf_seen, g_gvf_inf_log;
// f1x (NP13: no GVF line survived in the trace ring, no FIT in the journal): the fit's state goes to the gvw journal
// too. g_gvf_why: cells of the fitted frames by gvfit_why (this address); g_gvf_busy: frames the canvas dropped while
// the box was full; g_gvf_skip_*: frames the IO thread did not fit, by reason (one log line + note per reason, session)
#define GVF_STATE_EVERY 90u
#define GVF_STATE_NOTES 12u   // state notes per address in the journal (the log keeps every state line)
static uint32_t g_gvf_why[5], g_gvf_skip_n[7], g_gvf_state_n;
static volatile uint32_t g_gvf_busy, g_gvf_skip_said;
static void gvf_state(const char *when);
static struct { uint64_t base; int n; int at[GVF_JUMPS]; gvw_dec_t dec[GVF_JUMPS]; } g_gvf_ord[MVW_N];
static int gvf_ord_find(uint64_t base)
{
    for (int i = 0; i < MVW_N; i++) if (g_gvf_ord[i].base == base && g_gvf_ord[i].n) return i;
    return -1;
}
// the decode list of a candidate with the fit's insertions (gvfit_order at the index each was made at)
static int gvf_hyps(uint64_t base, gvw_dec_t *h, int nh, int max)
{
    int j = gvf_ord_find(base);
    if (j < 0) return nh;
    for (int k = 0; k < g_gvf_ord[j].n; k++) {
        gvw_dec_t o[GVW_MAXH_EXT + GVF_JUMPS];
        nh = gvfit_order(h, nh, g_gvf_ord[j].at[k], &g_gvf_ord[j].dec[k], o, max);
        memcpy(h, o, (size_t)nh * sizeof(h[0]));
    }
    return nh;
}
#define GVW_HMAX (GVW_MAXH_EXT + GVF_JUMPS)
// one writer of V (review R-GC1): the canvas thread no longer drops the velocity target itself. gv_mvfg_invalid(_gen)
// publishes the generation the failed checks judged (gen + 1, 0 = none); the IO thread (probe_tick -> mvinv_tick)
// applies it only while that is still the current generation: a decode the fit inserted meanwhile is not failed by
// the old decode's checks
static volatile uint32_t g_mvinv_req = 0;
static int g_mvinv_apply = 0;            // IO thread: gv_mvfg_invalid runs the drop itself
static int g_mvw_strict = 0;             // submit thread: the last wide target's decode is a px scale (px*2, px/2): 1; weak: 2
void gv_mvfg_invalid(void);
static void mvinv_tick(void)
{
    uint32_t r = __atomic_exchange_n(&g_mvinv_req, 0u, __ATOMIC_ACQ_REL);
    if (!r) return;
    uint32_t gen = r - 1u, cur = __atomic_load_n(&V.gen, __ATOMIC_ACQUIRE);
    if (V.ok && cur == gen) { g_mvinv_apply = 1; gv_mvfg_invalid(); g_mvinv_apply = 0; return; }
    __atomic_store_n(&g_mv_why, 0u, __ATOMIC_RELEASE);   // the reason belonged to that generation
    lg("GVM canvas check failure of target generation %u ignored: the target is %s generation %u now\n", gen,
       V.ok ? "at" : "off, at", cur);
}
#else
#define GVW_HMAX GVW_MAXH_EXT
#endif
// address -> index of its current decode (0 = none stored)
static int mvw_hyp(uint64_t base)
{
    for (int i = 0; i < MVW_N; i++) if (g_mvw[i].base == base) return g_mvw[i].hyp;
    return 0;
}
static int mvw_slot(uint64_t base)
{
    int j = -1;
    for (int i = 0; i < MVW_N && j < 0; i++) if (g_mvw[i].base == base) j = i;
    for (int i = 0; i < MVW_N && j < 0; i++) if (!g_mvw[i].base || (!g_mvw[i].hyp && !g_mvw[i].mov_seen)) j = i;
    if (j < 0) j = (int)((base >> 16) % MVW_N);
    if (g_mvw[j].base != base) { memset(&g_mvw[j], 0, sizeof(g_mvw[0])); g_mvw[j].base = base; }
    return j;
}
static void mvw_set_hyp(uint64_t base, int hyp)
{
    int j = mvw_slot(base);
    g_mvw[j].hyp = hyp;
}
static void mvw_add_mov(uint64_t base, uint32_t mov)
{
    int j = mvw_slot(base);
    g_mvw[j].mov_seen = 1;
    g_mvw[j].mov = g_mvw[j].mov + mov < g_mvw[j].mov ? 0xffffffffu : g_mvw[j].mov + mov;
}
static int mvw_mov_ok(uint64_t base, uint32_t *mov_out)
{
    for (int i = 0; i < MVW_N; i++) {
        if (g_mvw[i].base == base) {
            if (mov_out) *mov_out = g_mvw[i].mov;
            return !g_mvw[i].mov_seen || g_mvw[i].mov >= MVW_BAN_MOV_MIN;
        }
    }
    if (mov_out) *mov_out = 0u;
    return 1;
}
static void mvw_reset_cand(uint64_t base)
{
    for (int i = 0; i < MVW_N; i++)
        if (g_mvw[i].base == base) { g_mvw[i].hyp = 0; g_mvw[i].mov = 0; g_mvw[i].mov_seen = 0; }
#if GV_FIT
    for (int i = 0; i < MVW_N; i++) if (g_gvf_ord[i].base == base) g_gvf_ord[i].n = 0;
    if (g_gvf_addr == base) g_gvf_addr = 0;
#endif
}
static void v4_forget(int k)
{
    mvw_reset_cand(g_mvc[k].base);
    for (g_mvc_n--; k < g_mvc_n; k++) g_mvc[k] = g_mvc[k + 1];
}
// the same ban as mvfg_pick's (MVFG_BAN_US)
static void mvw_ban(uint64_t base, uint64_t now)
{
    int j = 0;
    for (int i = 0; i < MVFG_BAN_N; i++) {
        if (g_mvban[i].base == base) { j = i; break; }
        if (g_mvban[i].until < g_mvban[j].until) j = i;
    }
    g_mvban[j].base = base; g_mvban[j].until = now + MVFG_BAN_US; g_mvban[j].soft = 0;
}
// 1 = banned, 2 = paused only (mvw_pause)
static int mvw_banned(uint64_t base, uint64_t now)
{
    int ban = 0;
    for (int i = 0; i < MVFG_BAN_N; i++)
        if (g_mvban[i].base == base && now < g_mvban[i].until) ban = g_mvban[i].soft ? 2 : 1;
    return ban;
}
// The buffer of a candidate was silent (the same raw value everywhere) while the picture moved: nothing is known about
// its decodes. It only steps aside for the other candidates; when every remaining one is paused the pauses are lifted
// (mvfg_pick_wide), so the candidates take turns and none waits for a clock.
static void mvw_pause(uint64_t base, uint64_t now)
{
    mvw_ban(base, now);
    for (int i = 0; i < MVFG_BAN_N; i++) if (g_mvban[i].base == base) g_mvban[i].soft = 1;
}
static int mvw_unpause(uint64_t base)   // 1: it had stepped aside
{
    for (int i = 0; i < MVFG_BAN_N; i++) if (g_mvban[i].base == base && g_mvban[i].soft) { g_mvban[i].base = 0; g_mvban[i].until = 0; g_mvban[i].soft = 0; return 1; }
    return 0;
}
// SUMMARY (IO thread): the candidates of this session, decodes tried and failures by reason
static int gvs_slot(uint64_t base)
{
    for (uint32_t i = 0; i < g_sum_n; i++) if (g_sum[i].base == base) return (int)i;
    if (g_sum_n >= GVS_N) return -1;
    memset(&g_sum[g_sum_n], 0, sizeof(g_sum[0]));
    g_sum[g_sum_n].base = base;
    return (int)g_sum_n++;
}
static void gvs_try(uint64_t base, uint32_t num, uint32_t w, uint32_t h, int score, int unk, int nh)
{
    int i = gvs_slot(base);
    if (i < 0) return;
    g_sum[i].num = num; g_sum[i].w = w; g_sum[i].h = h; g_sum[i].score = score; g_sum[i].unk = unk;
    g_sum[i].tried++; g_sum[i].nh = (uint32_t)nh;
}
// No scan has read a game frame to its end yet: the list of candidates is that of the front of the frame, and a velocity drawn behind the G-buffer
// is not on it (CUSA10213: draw 1064 and later, the only scan ended at 455). Until one has, a target nobody has proven does not end the scanning,
// and one that failed does not end the search. After GVS_CUT_MAX of them this frame is not to be read through, and what was found has to do
#define GVS_CUT_MAX 12u
static int search_half(void) { return g_mvsearch && g_gvwide_fg && !g_scan_only && !g_seen_whole && g_seen_cut && g_seen_cut < GVS_CUT_MAX; }
// .. and the one in the check has nothing that speaks for it
static int v_half(void)
{
    if (!search_half() || !V.ok || !V.wide || V.seeded || V.pinned || uv_is(V.addr) || __atomic_load_n(&V.id, __ATOMIC_ACQUIRE)) return 0;
#if GV_FIT
    if (__atomic_load_n(&g_gvf_bk_gen, __ATOMIC_ACQUIRE) == __atomic_load_n(&V.gen, __ATOMIC_ACQUIRE) && __atomic_load_n(&g_gvf_bk, __ATOMIC_ACQUIRE)) return 0;
#endif
    return __atomic_load_n(&g_gvc_vgood, __ATOMIC_ACQUIRE) == V.good0;
}
static int mvw_other_is(uint64_t base, uint64_t now, int paused);
#if GV_VPROBE
// gvprobe.h: the candidate that is next, whatever the scores (-1: none), and one that goes behind the others
static int vp_first(uint64_t now, uint32_t sw, uint32_t sh);
static int vp_behind(uint64_t base);
static void vp_failed(uint64_t base);
#else
#define vp_first(now, sw, sh) (-1)
#define vp_behind(base) 0
#define vp_failed(base) ((void)(base))
#endif
static int mvc_order(const mv_cand_t *c) { return mvc_rank(c) - (vp_behind(c->base) ? 50000 : 0); }
static int mvw_all_banned_retry_tick(void)
{
    if (!g_mvw_retry_pend) return 0;
    uint64_t mov = __atomic_load_n(&g_mvw_mov_us, __ATOMIC_RELAXED);
    if (mov < g_mvw_retry_mov0 || mov - g_mvw_retry_mov0 < MVW_ALLBAN_RETRY_US) return 0;
    g_mvw_retry_pend = 0; g_mvw_lent = 0;
    g_mvw_retry_done = 1;
    g_mvw_gaveup = 0;
    g_mvw_ndead = 0;
    g_mvw_dead_gvc = 0;
    g_mvw_unk_n = 0; g_mvw_unk_addr = 0; g_mvw_unk_next = 0;
    memset(g_mvban, 0, sizeof(g_mvban));
    memset(g_mvw, 0, sizeof(g_mvw));
#if GV_FIT
    memset(g_gvf_ord, 0, sizeof(g_gvf_ord));
    g_gvf_addr = 0;
#endif
    __atomic_or_fetch(&g_gvc_req, GVC_REQ_V_BAN_CLEAR, __ATOMIC_ACQ_REL);
    V.want_scan = 1;
    lg("GVW all candidates were banned: 60 s of real motion elapsed -> clearing bans for one retry round\n");
    gvw_note("RETRY all banned: clearing bans after 60 s of real motion for one retry round\n");
    return 1;
}
// a weak candidate (mvc_weak) whose every decode failed: out of the list, and nothing else ends with it (no give-up, no ban in
// gvcache). After a static scene it may come back with the next scan
static uint32_t g_uv_fails = 0;
static void v4_failed(int k, uint64_t now)
{
    uint64_t base = g_mvc[k].base;
    uint32_t mov = 0, j = 0;
    int moved = mvw_mov_ok(base, &mov);
    for (uint32_t i = 1; i < 4u; i++) if (g_v4_dead[i].until < g_v4_dead[j].until) j = i;
    if (moved) { g_v4_dead[j].base = base; g_v4_dead[j].until = now + V4_DEAD_US; }
    if (moved && uv_is(base) && ++g_uv_fails >= 2u) g_v4_dead[j].until = ~0ull;   // it goes in front of others (mvfg_pick_wide): twice is enough
    lg("GVW %010llx: every decode of the %s target failed (%u moving frames): %s\n", (unsigned long long)base, g_mvc[k].whole ? "once aliased" : g_mvc[k].taa == UV_TAA ? (g_mvc[k].d.num == 7u ? "moving" : g_mvc[k].d.fmt == 9u ? "2_10_10_10" : "integer") : "four-channel", mov,
       moved ? "not the vectors, set aside for 120 s" : "a static scene, the next scan may take it again");
    gvw_note("V4 DONE %010llx: every decode failed (%u moving frames)\n", (unsigned long long)base, mov);
    v4_forget(k);
}
// 1 = a wide target is cached (V.wide), 0 = none (FG without game vectors)
static int mvfg_pick_wide(uint64_t now)
{
    uint32_t sw, sh;   // the gate's bounds follow the scene; the decodes give display px
    scene_size(&sw, &sh);
    if (!g_mvw_gaveup && !g_mvw_lent) g_mvw_retry_pend = 0;
    (void)mvw_all_banned_retry_tick();
    uint64_t nreq = __atomic_exchange_n(&g_mvw_next_req, 0ull, __ATOMIC_ACQ_REL);
#if GV_FIT
    // the failed decode (V.dec until the next pick) is never proposed by the fit again
    if (nreq && nreq == g_gvf_addr && V.addr == nreq && V.wide) { gvf_state("failed"); gvfit_exclude(&g_gvf, &V.dec); }
#endif
    if (nreq) { mvw_set_hyp(nreq, mvw_hyp(nreq) + 1); vp_failed(nreq); }
    // the pause is for candidates that have failed: one that a later scan has found has its turn now
    if (g_mvw_gaveup && g_mvw_retry_pend && !V.ok && mvw_other_is(0ull, now, -1)) {
        g_mvw_gaveup = 0; g_mvw_lent = 1;
        lg("GVW a candidate that was not there when the others failed: it has the trial while they wait for their retry round\n");
        gvw_note("NEW a candidate no scan had seen before: tried in the pause\n");
    }
    if (g_mvw_gaveup) return 0;
    // an identified target stays held by identity until mv_collect sees it gone / changed or incompatibility revokes it
    if (V.ok && V.wide && __atomic_load_n(&V.id, __ATOMIC_ACQUIRE)) {
        V.want_scan = 0; g_mvfg_only_banned = 0; return 1;
    }
    // the integer target of the record (uv_take): no scan names it, and the first one that ran for another reason, a depth to look for, put its own
    // candidate in its place (CUSA08609). The canvas and the looks of velfind.h end its trial
    if (V.ok && V.wide && V.seeded && uv_is(V.addr)) { V.want_scan = 0; g_mvfg_only_banned = 0; return 1; }
    for (int tries = 0; tries < MV_NC; tries++) {
        int b = -1, u = -1;
        uint32_t banned = 0, paused = 0, small = 0, dead = 0;
        for (int k = 0; k < g_mvc_n; k++) {
            const mv_cand_t *c = &g_mvc[k];
            int r = g_gvwide_ext ? gvw_eligible_ext(c->d.depth, c->d.fmt, c->d.num, c->w, c->h, c->flags, c->score, sw, sh, (int)c->taa)
                                 : gvw_eligible(c->d.depth, c->d.fmt, c->d.num, c->w, c->h, c->flags, c->score, sw, sh);
            // writer unknown (T#-only): display size, sampled late (gvw_unknown_ok); the canvas check judges it
            if (r == GVW_OK && !c->wdraws && !(g_taa_boost && c->taa)) r = gvw_unknown_ok(c->d.fmt, c->d.num, c->w, c->h, c->flags, (int)c->late, sw, sh);
            if (r != GVW_OK) continue;
            if (c->fdraws < GVW_GAME_DRAWS) { small++; continue; }   // seen only in small frames (menu / loading)
            if (mvw_dead(c->base)) { dead++; continue; }             // all its decodes failed (or pre-banned in gvcache)
            int bn = mvw_banned(c->base, now);
            if (bn) { banned++; paused += bn == 2; continue; }
            if (c->wdraws || mvc_weak(c)) { if (b < 0 || mvc_order(c) > mvc_order(&g_mvc[b])) b = k; }
            else if (u < 0 || c->score > g_mvc[u].score) u = k;
        }
        // a FLOAT one of velfind.h comes first, whatever the scores and whoever is in the check: written with the scene's depth, and the only one here
        // that is never read at a stale address. A smaller copy that the temporal pass reads kept it out to the end of a run (CUSA04529)
        int named = 0;
        for (int k = 0; b >= 0 && k < g_mvc_n && !named; k++) if (g_mvc[k].taa == UV_TAA && g_mvc[k].d.num == 7u && g_mvc[k].wdraws && !vp_behind(g_mvc[k].base) && !mvw_banned(g_mvc[k].base, now)) { b = k; named = 1; }
        // an integer one has its turn behind the two likeliest decodes of any other candidate: its own have to be proven as strictly as ever,
        // and all fifteen of a wrong candidate took minutes (CUSA08609)
        if (b >= 0 && !mvc_weak(&g_mvc[b]) && mvw_hyp(g_mvc[b].base) >= 2)
            for (int k = 0; k < g_mvc_n; k++) if (g_mvc[k].taa == UV_TAA && g_mvc[k].wdraws && !vp_behind(g_mvc[k].base) && !mvw_banned(g_mvc[k].base, now)) b = k;
        const int vp = vp_first(now, sw, sh);
        if (vp >= 0) { b = vp; named = 1; }
        if (b < 0 && u < 0 && paused) {   // every candidate left is only paused: the next round
            for (int i = 0; i < MVFG_BAN_N; i++)
                if (g_mvban[i].soft) { g_mvban[i].base = 0; g_mvban[i].until = 0; g_mvban[i].soft = 0; }
            continue;
        }
        // If every eligible candidate in a fresh session is pre-banned from gvcache, lift the bans and search anew!
        if (b < 0 && u < 0 && banned == 0 && dead > 0 && g_mvw_dead_gvc) {
            g_mvw_ndead = 0;
            g_mvw_dead_gvc = 0;
            __atomic_or_fetch(&g_gvc_req, GVC_REQ_V_BAN_CLEAR, __ATOMIC_ACQ_REL);
            lg("GVW all %u eligible candidates are in gvcache ban list: clearing bans and restarting search\n", dead);
            gvw_note("CLEAR %u gvcache bans (all candidates banned): restarting search\n", dead);
            continue;
        }
        // writer unknown: only when no candidate with a known writer scores >= 90, a new address at most every
        // GVW_UNK_GAP_US and GVW_UNK_MAX times per session (the next decode of the same address is not a new one)
        if (u >= 0 && !named && (b < 0 || ((g_mvc[b].score < MVFG_MIN_SCORE || mvc_weak(&g_mvc[b])) && mvc_rank(&g_mvc[u]) > mvc_rank(&g_mvc[b])) ||
                       (g_taa_boost && g_mvc[u].taa && !g_mvc[b].taa))) {
            const mv_cand_t *x = &g_mvc[u];
            if (x->base == g_mvw_unk_addr) b = u;
            else if ((g_mvw_unk_n < GVW_UNK_MAX || (g_taa_boost && x->taa)) && now >= g_mvw_unk_next) {
                uint64_t unk_gap = (__atomic_load_n(&g_search_locked, __ATOMIC_RELAXED) ||
                                    __atomic_load_n(&g_mv_done, __ATOMIC_RELAXED) ||
                                    __atomic_load_n(&g_search_slow, __ATOMIC_RELAXED)) ? GVW_UNK_GAP_US : GVS_SEARCH_UNK_GAP_US;
                g_mvw_unk_addr = x->base;
                if (g_mvw_unk_n < GVW_UNK_MAX) g_mvw_unk_n++;
                g_mvw_unk_next = now + unk_gap;
                lg("GVW writer unknown (T#-only, sampled late) %010llx 16_16 %s %ux%u, score %d: to the canvas check "
                   "(trial %u of %u this session; no known-writer candidate with score >= %d)\n", (unsigned long long)x->base,
                   pm4_num_name(x->d.num), x->w, x->h, x->score, g_mvw_unk_n, GVW_UNK_MAX, MVFG_MIN_SCORE);
                b = u;
            } else if (b < 0)
                lg("GVW writer unknown %010llx: no canvas check now (%s)\n", (unsigned long long)x->base,
                   g_mvw_unk_n >= GVW_UNK_MAX ? "trials of this session used up" : "next trial after the pause");
        }
        if (b < 0) {
            g_mvfg_only_banned = banned > 0;
            if (g_put_off && !banned && !search_half()) {   // a whole frame has been read, or is not to be had, and nothing else was in it
                g_put_off = 0; g_mvw_gaveup = 1; V.want_scan = 0;
                if (g_mvw_retry_done) __atomic_or_fetch(&g_verdict_req, 4u, __ATOMIC_ACQ_REL);
                else { g_mvw_retry_pend = 1; g_mvw_retry_mov0 = __atomic_load_n(&g_mvw_mov_us, __ATOMIC_RELAXED); }
                lg("GVW every candidate has failed (%u tried, %u whole scans, %u cut short): %s\n", g_mvw_ndead, g_seen_whole, g_seen_cut,
                   g_mvw_retry_pend ? "paused for 60 s of real motion before one retry round" : "no game vectors for the rest of this session (own flow)");
                gvw_note("GIVE UP: every candidate failed (%u tried, %u whole scans, %u cut short)\n", g_mvw_ndead, g_seen_whole, g_seen_cut);
                return 0;
            }
            lg("GVW no gv_wide target either (16_16 UNORM / SNORM / FLOAT, %u..%ux%u..%u, score >= %d; %u banned, %u seen "
               "only in frames of < %u draws)\n", sw / 2u, 2u * sw, sh / 2u, 2u * sh, GVW_MIN_SCORE, banned, small,
               GVW_GAME_DRAWS);
            return 0;
        }
        const mv_cand_t *c = &g_mvc[b];
        gvw_dec_t h[GVW_HMAX];
        int nh = g_gvwide_ext ? gvw_hyps_ext(&g_gvwc, c->d.fmt, c->d.num, c->d.pitch, c->w, c->h, g_dw, g_dh, h, GVW_MAXH_EXT)
                              : gvw_hyps_sz(&g_gvwc, c->d.fmt, c->d.num, c->d.pitch, c->w, c->h, g_dw, g_dh, h, GVW_MAXH);
        if (c->taa == UV_TAA && c->d.num == 7u) fv_order(h, nh);
        if (c->d.fmt == 9u) sq_order(h, nh);
        if (c->taa == V4_TAA || (c->taa == UV_TAA && c->d.fmt == 12u)) nh = v4_known_first(c->d.num, c->w, c->h, h, nh, GVW_HMAX);
#if GV_FIT
        nh = gvf_hyps(c->base, h, nh, GVW_HMAX);   // the fit's decode at the index it was found at
#endif
        int hi = mvw_hyp(c->base);
        if (hi >= nh || nh < 1) {   // every decode failed the canvas check: ban only if tested on real motion
            if (mvc_weak(c)) { v4_failed(b, now); continue; }
            uint32_t cmov = 0u;
            int mov_ok = nh < 1 || mvw_mov_ok(c->base, &cmov);
            mvw_ban(c->base, now);
            mvw_reset_cand(c->base);
            if (!mov_ok) {
                lg("GVW %010llx: %d decodes dropped with only %u moving frames (< %u, static scene): temporary pause, "
                   "not banned for the session\n", (unsigned long long)c->base, nh, cmov, MVW_BAN_MOV_MIN);
                gvw_note("STATIC %010llx: %d decodes dropped with %u moving frames (< %u): temporary pause, not banned\n",
                         (unsigned long long)c->base, nh, cmov, MVW_BAN_MOV_MIN);
                continue;
            }
            if (!mvw_dead(c->base) && g_mvw_ndead < MVW_DEAD_N) g_mvw_dead[g_mvw_ndead++] = c->base;
            g_mvw_unk_next = 0;   // advance immediately to the next candidate without a writer-unknown pause
            if (nh >= 1) {
                g_gvc_ban_addr = c->base;
                __atomic_or_fetch(&g_gvc_req, GVC_REQ_V_BAN, __ATOMIC_ACQ_REL);
            }
            int other = 0;   // another eligible candidate (known writer, or writer unknown with its own rules)?
            for (int k = 0; k < g_mvc_n && !other; k++) {
                const mv_cand_t *o = &g_mvc[k];
                if (o->base == c->base || (mvc_weak(o) && o->taa != UV_TAA) || mvw_dead(o->base)) continue;
                int r = g_gvwide_ext ? gvw_eligible_ext(o->d.depth, o->d.fmt, o->d.num, o->w, o->h, o->flags, o->score, sw, sh, (int)o->taa)
                                     : gvw_eligible(o->d.depth, o->d.fmt, o->d.num, o->w, o->h, o->flags, o->score, sw, sh);
                if (r == GVW_OK && !o->wdraws && !(g_taa_boost && o->taa)) r = gvw_unknown_ok(o->d.fmt, o->d.num, o->w, o->h, o->flags, (int)o->late, sw, sh);
                int unk_ok = o->wdraws || o->base == g_mvw_unk_addr || g_mvw_unk_n < GVW_UNK_MAX || (g_taa_boost && o->taa);
                other = r == GVW_OK && o->fdraws >= GVW_GAME_DRAWS && unk_ok;
            }
            if (other && g_mvw_ndead < MVW_DEAD_N) {
                lg("GVW %010llx: all %d decodes failed the canvas check: the next candidate\n", (unsigned long long)c->base, nh);
                gvw_note("DONE %010llx: all %d decodes failed, the next candidate\n", (unsigned long long)c->base, nh);
                continue;
            }
            if (search_half()) {
                lg("GVW %010llx: all %d decodes failed the canvas check, but no scan has read a whole frame yet (%u cut short): the search goes on\n",
                   (unsigned long long)c->base, nh, g_seen_cut);
                gvw_note("DONE %010llx: all %d decodes failed; no scan has read a whole frame yet, the search goes on\n", (unsigned long long)c->base, nh);
                g_put_off = 1;
                V.want_scan = 1;
                return 0;
            }
            g_mvw_gaveup = 1;
            if (!g_mvw_retry_done) {
                if (!g_mvw_retry_pend) g_mvw_retry_mov0 = __atomic_load_n(&g_mvw_mov_us, __ATOMIC_RELAXED);   // else one that had its turn in the pause
                g_mvw_retry_pend = 1;
                lg("GVW %010llx: all %d decodes failed the canvas check (%u candidates tried): paused for 60 s of real motion before one retry round\n",
                   (unsigned long long)c->base, nh, g_mvw_ndead);
                gvw_note("GIVE UP %010llx: all %d decodes failed (%u candidates), 60 s motion pause before one retry round\n",
                         (unsigned long long)c->base, nh, g_mvw_ndead);
                V.want_scan = 0;
                return 0;
            }
            __atomic_or_fetch(&g_verdict_req, 4u, __ATOMIC_ACQ_REL);
            if (!g_mvw_dead_gvc) __atomic_or_fetch(&g_gvc_req, GVC_REQ_V_GIVEUP, __ATOMIC_ACQ_REL);
            lg("GVW %010llx: all %d decodes failed the canvas check (%u candidates tried): no game vectors for the rest of "
               "this session (own flow)%s\n", (unsigned long long)c->base, nh, g_mvw_ndead,
               g_mvw_dead_gvc ? "" : ", counted in gvcache");
            gvw_note("GIVE UP %010llx: all %d decodes failed (%u candidates), own flow for the rest of the session\n",
                     (unsigned long long)c->base, nh, g_mvw_ndead);
            V.want_scan = 0;
            return 0;
        }
        int same = V.ok && V.wide && V.hyp == hi && V.addr == c->base && V.d.pitch == c->cap.pitch &&
                   V.d.tile == c->cap.tile && V.w == c->w && V.h == c->h && (V.d.fmt == 12u) == (c->d.fmt == 12u);
#if GV_FIT
        same = same && !memcmp(&V.dec, &h[hi], sizeof(V.dec));   // the fit put another decode at this index // NOLINT(bugprone-suspicious-memory-comparison,cert-exp42-c,cert-flp37-c): false positive: gvw_dec_t compared bytewise on purpose
#endif
        if (!same) {
            __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
            V.d = c->cap; V.addr = c->base; V.w = c->w; V.h = c->h; V.scale = 1.0f;
            V.mem_addr = 0; V.mem_frames = 0; V.mem_good = 0;
            V.wide = 1; V.hyp = hi; V.nhyp = nh; V.dec = h[hi]; V.seeded = 0; V.weak = mvc_weak(c); V.ok = 1;
            __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
            v_arm_state(0, 0);
            V.found++;
        }
        V.want_scan = 0;
        g_mvfg_only_banned = 0;
        g_gvc_vscore = c->score; g_gvc_vtok = c->tok;   // gvcache: written with the confirmed decode
        if (!same) gvs_try(c->base, c->d.num, c->w, c->h, c->score, !c->wdraws, nh);
        if (!same) vn_event(VN_CAND, c->w, c->h);   // notify: at most every 15 s
        if (!same)
            gvw_note("TRY %010llx %s %s %ux%u decode %d/%d '%s' (ax %.5g ay %.5g bx %.4g by %.4g), score %d, writer %s\n",
                     (unsigned long long)c->base, VEL_FMT(c->d.fmt), pm4_num_name(c->d.num), c->w, c->h, hi + 1, nh, h[hi].name,
                     (double)h[hi].ax, (double)h[hi].ay, (double)h[hi].bx, (double)h[hi].by, c->score,
                     c->wdraws ? "known" : "unknown");
        lg("GVW velocity target %s: %010llx %s %s %ux%u pitch %u allocH %u tile %u (%s T#), draws %u zdraws %u, score %d, "
           "decode %d/%d '%s': flow x = %.5g * raw + %.4g, y = %.5g * raw + %.4g (display px, current -> previous) "
           "(found %u, lost %u)\n", same ? "confirmed" : "cached", (unsigned long long)c->base, VEL_FMT(c->d.fmt), pm4_num_name(c->d.num),
           c->w, c->h, c->cap.pitch, c->d.alloc_h, c->cap.tile, c->tok ? "game" : "CB", c->draws, c->zdraws, c->score,
           hi + 1, nh, h[hi].name, (double)h[hi].ax, (double)h[hi].bx, (double)h[hi].ay, (double)h[hi].by, V.found, V.lost);
        return 1;
    }
    return 0;
}

// 1 = this candidate could take the trial now, by the rules of the pick
static int mvw_could(const mv_cand_t *o, uint64_t now, int paused)
{
    uint32_t sw, sh;
    scene_size(&sw, &sh);
    if (mvw_dead(o->base)) return 0;
    const int bn = mvw_banned(o->base, now);
    if (bn == 1 || (bn && paused <= 0) || (paused < 0 && mvw_hyp(o->base))) return 0;
    int r = g_gvwide_ext ? gvw_eligible_ext(o->d.depth, o->d.fmt, o->d.num, o->w, o->h, o->flags, o->score, sw, sh, (int)o->taa)
                         : gvw_eligible(o->d.depth, o->d.fmt, o->d.num, o->w, o->h, o->flags, o->score, sw, sh);
    if (r == GVW_OK && !o->wdraws && !(g_taa_boost && o->taa)) r = gvw_unknown_ok(o->d.fmt, o->d.num, o->w, o->h, o->flags, (int)o->late, sw, sh);
    int unk_ok = o->wdraws || o->base == g_mvw_unk_addr ||
                 ((g_mvw_unk_n < GVW_UNK_MAX || (g_taa_boost && o->taa)) && now >= g_mvw_unk_next);
    return r == GVW_OK && o->fdraws >= GVW_GAME_DRAWS && unk_ok;
}
// 1 = another candidate could take the trial now (eligible, seen in game frames, not dead, not banned for real)
static int mvw_other_is(uint64_t base, uint64_t now, int paused)   // paused: one that stepped aside counts too; -1: only one whose first decode has not failed
{
    for (int k = 0; k < g_mvc_n; k++) if (g_mvc[k].base != base && !mvc_weak(&g_mvc[k]) && mvw_could(&g_mvc[k], now, paused)) return 1;
    return 0;
}
static int mvw_other(uint64_t base, uint64_t now) { return mvw_other_is(base, now, 1); }
// gv_mvfg_invalid for a wide target: the next decode of this address (mvfg_pick_wide bans it after the last one)
static void mvw_invalid(void)
{
    // the IO thread may be writing V (mvfg_pick_wide): copy the decode under the gen protocol, else no name
    char name[sizeof(V.dec.name)];
    uint32_t g0 = __atomic_load_n(&V.gen, __ATOMIC_ACQUIRE);
    uint64_t a = V.addr;
    int hyp = V.hyp, nh = V.nhyp;
    memcpy(name, V.dec.name, sizeof(name));
    name[sizeof(name) - 1u] = 0;
    if ((g0 & 1u) || __atomic_load_n(&V.gen, __ATOMIC_ACQUIRE) != g0) strcpy(name, "?");
    {   // SUMMARY + motion guard: this decode's failure reason & moving-frame count from the canvas (gv_mvfg_fail_why)
        uint32_t fwhy = __atomic_exchange_n(&g_mv_why, 0u, __ATOMIC_ACQ_REL);
        uint32_t why = fwhy & 0xffu;
        if (why == 4u) {   // a silent buffer: no evidence about the decode, the decode index stays
            uint64_t now = sceKernelGetProcessTime();
            // Silent although one of the last two scans saw the game draw into it in a complete game frame: that is
            // evidence against the candidate itself (a buffer that is not the motion vectors). Three such reports
            // (~9 s of a moving picture) set it aside like a failed candidate (MVFG_BAN_US), its decodes untouched.
            // In a menu / video the game does not draw into it: no strike, however long that lasts.
            // 'Draws into it' is a real write seen by a complete game scan itself (wscan), not the presence of the
            // surface in the scan (a menu that only reads it) and not a write counted later by a partial scan; and one
            // scan backs one report, so three reports need three complete scans that saw the writes (review).
            int drawn = 0;
            uint32_t dscan = 0;
            for (int k = 0; k < g_mvc_n; k++)
                if (g_mvc[k].base == a && g_mvc[k].wscan && P.scans + 1u - g_mvc[k].wscan <= 2u) {
                    drawn = 1; dscan = g_mvc[k].wscan;
                }
            int sj = mvw_slot(a);
            int strike = drawn && g_mvw[sj].sil_scan != dscan;
            if (strike) g_mvw[sj].sil_scan = dscan;
            if (strike && ++g_mvw[sj].sil >= 3u) {
                g_mvw[sj].sil = 0; g_mvw[sj].sil_scan = 0;
                __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
                V.ok = 0; V.lost++;
                __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
                mvw_ban(a, now);
                g_mvw_repick = 1;
                V.want_scan = 1;
                lg("GVW %010llx: silent for 3 checks while the game draws into it: not the motion vectors now, set aside "
                   "for %u s (decode %d/%d '%s' kept)\n", (unsigned long long)a, MVFG_BAN_US / 1000000u, hyp + 1, nh, name);
                gvw_note("SILENT x3 %010llx while drawn: set aside %u s, decode %d/%d '%s' kept\n", (unsigned long long)a,
                         MVFG_BAN_US / 1000000u, hyp + 1, nh, name);
                return;
            }
            if (!drawn) { g_mvw[sj].sil = 0; g_mvw[sj].sil_scan = 0; }
            if (!mvw_other(a, now)) {
                if (drawn) V.want_scan = 1;   // silent while drawn & sole candidate: rescan at search pace for 3-scan proof, not 120 s
                return;   // the only candidate: its trial goes on
            }
            __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
            V.ok = 0;
            __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
            mvw_pause(a, now);
            g_mvw_repick = 1;
            V.want_scan = 1;
            lg("GVW %010llx decode %d/%d '%s': the buffer is silent while the picture moves: another candidate takes the "
               "trial, this decode is kept\n", (unsigned long long)a, hyp + 1, nh, name);
            gvw_note("SILENT %010llx decode %d/%d '%s' kept: another candidate takes the trial\n", (unsigned long long)a,
                     hyp + 1, nh, name);
            return;
        }
        if (fwhy & 0x8000u) mvw_add_mov(a, fwhy >> 16);
        int i = g_mvsearch ? gvs_slot(a) : -1;
        if (i >= 0) g_sum[i].why[why < 4u ? why : 0u]++;
    }
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    V.ok = 0; V.lost++;
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    g_gvc_drop_dec[0] = V.dec.ax; g_gvc_drop_dec[1] = V.dec.ay; g_gvc_drop_dec[2] = V.dec.bx; g_gvc_drop_dec[3] = V.dec.by;
    __atomic_store_n(&g_gvc_drop_addr, a, __ATOMIC_RELEASE);
    __atomic_or_fetch(&g_gvc_req, GVC_REQ_V_DROP, __ATOMIC_ACQ_REL);
    __atomic_store_n(&g_mvw_next_req, a, __ATOMIC_RELEASE);
    V.want_scan = 1;
    lg("GVW decode %d/%d '%s' of %010llx failed the canvas check: %s (lost %u)\n", hyp + 1, nh, name,
       (unsigned long long)a, hyp + 1 < nh ? "the next decode now" : "the last decode of this candidate",
       V.lost);
    gvw_note("FAIL %010llx decode %d/%d '%s' (lost %u)\n", (unsigned long long)a, hyp + 1, nh, name, V.lost);
}
// gv_wide diagnostics (read only, never changes the frame): every target of the scanned frame that could hold motion
// vectors (2 channels, or 4 x 16 bit, at least 1/4 of the display), with the reason each gate refuses it, and the depth
// target the canvas would need (mv mode reads only a 1920x1080 Z32F / Z16 depth). First 20 scans, then every 10th.
// The depth target a log line speaks of, by the rule of z_pick (it was the one with the most draws: a shadow map of 1440x1440, while the right one was in use)
static int z_shown(const pm4_frame_t *f)
{
    int b = -1, bk = 0;
    for (uint32_t i = 0; i < f->nrt; i++) {
        const pm4_rt_t *z = &f->rt[i];
        if (!z->d.depth) continue;
        const int k = !pm4_picture(z->w, z->h) ? 0 : g_taa_boost && g_taa_depth && z->base == g_taa_depth ? 3 : z_size_usable(z->w, z->h) || sr_size(z->w, z->h) ? 2 : 1;
        if (b < 0 || k > bk || (k == bk && z->zdraws > f->rt[b].zdraws)) { b = (int)i; bk = k; }
    }
    return b;
}
static void mvw_scan_log(const pm4_frame_t *f)
{
    if (P.scans > 20u && P.scans % 10u) return;
    uint32_t n = 0;
    for (uint32_t i = 0; i < f->nrt; i++) {
        const pm4_rt_t *r = &f->rt[i];
        if (r->d.depth || !(r->nch == 2u || (r->nch == 4u && r->bpp == 8u))) continue;
        if (4u * r->w < g_dw || 4u * r->h < g_dh) continue;
        int score = -999;
        for (int k = 0; k < g_mvc_n; k++) if (g_mvc[k].base == r->base) score = g_mvc[k].score;
        const char *sr = r->d.fmt == 5u ? gvw_std_reason(0, r->d.fmt, r->d.num, r->w, r->h, score, g_dw, g_dh, MVFG_MIN_SCORE)
                                        : "format";
        int wr = gvw_eligible(0, r->d.fmt, r->d.num, r->w, r->h, r->flags, score, g_dw, g_dh);
        if (wr == GVW_OK && (r->flags & PM4RT_TSONLY) && !r->wdraws)   // writer unknown in this scan (T#-only)
            wr = gvw_unknown_ok(r->d.fmt, r->d.num, r->w, r->h, r->flags,
                                r->samp_last && 2u * r->samp_last >= f->draws + f->dispatches, g_dw, g_dh);
        lg("GVW scan %u cand %u: %010llx %s %s %ux%u pitch %u allocH %u tile %u bpp %u | draws %u zdraws %u, draws %u..%u, "
           "passes %u..%u, flags %04x, sampled ps %u cs %u first@%u, ord %u | mv score %d | standard: %s | gv_wide: %s\n",
           P.scans, n++, (unsigned long long)r->base, pm4_fmt_name(0, r->d.fmt), pm4_num_name(r->d.num), r->w, r->h,
           r->d.pitch, r->d.alloc_h, r->d.tile, r->bpp, r->draws, r->zdraws,
           r->first_draw, r->last_draw, r->first_pass,
           r->last_pass, r->flags, r->samp_ps, r->samp_cs, r->samp_draw, r->ordinal, score, *sr ? sr : "would take it",
           gvw_reason(wr));
    }
    int bz = z_shown(f);
    if (bz >= 0) {
        const pm4_rt_t *z = &f->rt[bz];
        int ok = z_size_usable(z->w, z->h) && (z->d.fmt >= 1u && z->d.fmt <= 3u) && !(z->flags & PM4RT_MSAA);
        lg("GVW scan %u: %u vector-like targets; depth %010llx %s %ux%u zdraws %u: %s\n", P.scans, n,
           (unsigned long long)z->base, pm4_fmt_name(1, z->d.fmt), z->w, z->h, z->zdraws,
           ok ? "the canvas can read it (mv mode possible)" : !pm4_picture(z->w, z->h) ? "NOT the shape of a picture, and no other one in this frame: no depth of the scene" :
                "NOT ~16:9 960..3840 Z32F/Z24/Z16: no mv mode with this depth, or not before the rectangle of the scene is known");
    } else lg("GVW scan %u: %u vector-like targets, no depth target\n", P.scans, n);
}

// PS4 Pro read-only PM4 diagnostic (only runs when g_gv_neo > 0; base PS4 never enters).
// Logs the game's own CB/T# tiling, DCC/CMASK, slice height, and t[6] alt_tile_mode for PM4RT_DISPLAY
// plus the best depth and velocity target geometry vs display size (up to 3 times per session).
static void gv_prodiag_scan_log(const pm4_frame_t *f)
{
    if (g_gv_neo <= 0 || !f) return;
    static uint32_t s_pro_logged = 0u, s_pro_seen_mask = 0u;
    int bz = z_shown(f), bv = -1;
    for (uint32_t i = 0; i < f->nrt; i++) {
        const pm4_rt_t *r = &f->rt[i];
        if (r->d.depth) continue;
        if ((r->nch == 2u || (r->nch == 4u && r->bpp == 8u)) && !(r->flags & PM4RT_DISPLAY) &&
                   4u * r->w >= g_dw && 4u * r->h >= g_dh) {
            if (bv < 0 || r->score > f->rt[bv].score || (r->score == f->rt[bv].score && r->draws > f->rt[bv].draws))
                bv = (int)i;
        }
    }
    uint32_t mask = (f->pro_disp.seen_cb ? 1u : 0u) | (f->pro_disp.seen_t ? 2u : 0u) |
                    (bz >= 0 && f->rt[bz].zdraws >= 10u ? 4u : 0u) | (bv >= 0 ? 8u : 0u);
    if (s_pro_logged >= 3u) return;
    if (s_pro_logged > 0u && (mask & ~s_pro_seen_mask) == 0u) return;
    s_pro_seen_mask |= mask;
    s_pro_logged++;
    const pm4_pro_disp_t *pd = &f->pro_disp;
    uint32_t dcc = pd->seen_cb ? ((pd->cb_info >> 28) & 1u) : 0u;
    uint32_t cmask = pd->seen_cb ? ((pd->cb_info >> 14) & 1u) : 0u;
    uint32_t fclr = pd->seen_cb ? ((pd->cb_info >> 13) & 1u) : 0u;
    uint32_t alt_neo = pd->seen_t ? ((pd->t6 >> 24) & 1u) : 0u;
    lg("PRODIAG disp: scan=%u cb=%u cb_tile=%u cb_fmt=%u/%u cb_pitch=%u cb_alloch=%u cb_info=0x%08x cb_attrib=0x%08x "
       "dcc=%u cmask=%u fclr=%u | t=%u t_tile=%u t_fmt=%u/%u t_sz=%ux%u t_pitch=%u t6=0x%08x alt_neo=%u\n",
       P.scans, (unsigned)pd->seen_cb, pd->cb_tile, pd->cb_fmt, pd->cb_num, pd->cb_pitch, pd->cb_alloch,
       pd->cb_info, pd->cb_attrib, dcc, cmask, fclr,
       (unsigned)pd->seen_t, pd->t_tile, pd->t_dfmt, pd->t_nfmt, pd->t_w, pd->t_h, pd->t_pitch, pd->t6, alt_neo);
    if (bz >= 0 && bv >= 0) {
        const pm4_rt_t *z = &f->rt[bz], *v = &f->rt[bv];
        uint32_t zp_x = g_dw ? (z->w * 100u / g_dw) : 0u, zp_y = g_dh ? (z->h * 100u / g_dh) : 0u;
        lg("PRODIAG targets: scan=%u disp=%ux%u z=%ux%u(%s,p%u,ah%u,t%u,zd%u,t6=0x%08x) "
           "v=%ux%u(%s/%s,p%u,ah%u,t%u,sc%d,t6=0x%08x) z_pct=%ux%u\n",
           P.scans, g_dw, g_dh, z->w, z->h, pm4_fmt_name(1, z->d.fmt), z->d.pitch, z->d.alloc_h, z->d.tile, z->zdraws,
           z->samp_draw ? z->samp_t[6] : 0u,
           v->w, v->h, pm4_fmt_name(0, v->d.fmt), pm4_num_name(v->d.num), v->d.pitch, v->d.alloc_h, v->d.tile, v->score,
           v->samp_draw ? v->samp_t[6] : 0u, zp_x, zp_y);
    } else if (bz >= 0) {
        const pm4_rt_t *z = &f->rt[bz];
        uint32_t zp_x = g_dw ? (z->w * 100u / g_dw) : 0u, zp_y = g_dh ? (z->h * 100u / g_dh) : 0u;
        lg("PRODIAG targets: scan=%u disp=%ux%u z=%ux%u(%s,p%u,ah%u,t%u,zd%u,t6=0x%08x) v=none z_pct=%ux%u\n",
           P.scans, g_dw, g_dh, z->w, z->h, pm4_fmt_name(1, z->d.fmt), z->d.pitch, z->d.alloc_h, z->d.tile, z->zdraws,
           z->samp_draw ? z->samp_t[6] : 0u, zp_x, zp_y);
    } else if (bv >= 0) {
        const pm4_rt_t *v = &f->rt[bv];
        lg("PRODIAG targets: scan=%u disp=%ux%u z=none v=%ux%u(%s/%s,p%u,ah%u,t%u,sc%d,t6=0x%08x) z_pct=0x0\n",
           P.scans, g_dw, g_dh, v->w, v->h, pm4_fmt_name(0, v->d.fmt), pm4_num_name(v->d.num), v->d.pitch, v->d.alloc_h,
           v->d.tile, v->score, v->samp_draw ? v->samp_t[6] : 0u);
    } else {
        lg("PRODIAG targets: scan=%u disp=%ux%u z=none v=none z_pct=0x0\n", P.scans, g_dw, g_dh);
    }
}
#if GV_FIT
static void gvf_log(const char *what)
{
    const gvfit_t *f = &g_gvf;
    lg("GVF %010llx %s: frames %u, informative %u, points %u | x = %.5g raw + %.4g, R2 %.3f, sd %.1f px, inliers %u | "
       "y = %.5g raw + %.4g, R2 %.3f, sd %.1f px, inliers %u | %s%s\n", (unsigned long long)g_gvf_addr, what, g_gvf_seen,
       f->inf, f->npts, (double)f->a[0], (double)f->b[0], (double)f->r2[0], (double)f->sd[0], f->nin[0], (double)f->a[1],
       (double)f->b[1], (double)f->r2[1], (double)f->sd[1], f->nin[1], f->detx ? "x determined" : "x not determined",
       f->dety ? ", y determined" : f->yref ? ", y not determined, but it refuses every decode of that x" : ", y not determined");
}
// a decision of the fit for the current wide target (IO thread, V stable: only this thread writes it besides V.ok)
static void gvf_decided(const gvw_dec_t *d)
{
    uint64_t a = V.addr;
    gvf_log("decided");
    if (gvfit_same(d, &V.dec)) {
        lg("GVF %010llx: the fit names the current decode %d/%d '%s': the canvas check goes on (%u good checks to trust)\n",
           (unsigned long long)a, V.hyp + 1, V.nhyp, V.dec.name, GV_TRUST_GOOD);
        gvw_note("FIT %010llx agrees with decode %d/%d '%s' (frames %u, informative %u)\n", (unsigned long long)a,
                 V.hyp + 1, V.nhyp, V.dec.name, g_gvf_seen, g_gvf.inf);
        return;
    }
    int j = gvf_ord_find(a);
    for (int i = 0; i < MVW_N && j < 0; i++) if (!g_gvf_ord[i].n) j = i;
    if (j < 0 || g_gvf_ord[j].n >= GVF_JUMPS) {
        lg("GVF %010llx: the fit names '%s' but %s: the walk goes on\n", (unsigned long long)a, d->name,
           j < 0 ? "no slot is free" : "this address had its jumps");
        return;
    }
    g_gvf_ord[j].base = a;
    g_gvf_ord[j].at[g_gvf_ord[j].n] = V.hyp;
    g_gvf_ord[j].dec[g_gvf_ord[j].n] = *d;
    g_gvf_ord[j].n++;
    lg("GVF %010llx: the fit names decode '%s' (flow x = %.5g * raw + %.4g, y = %.5g * raw + %.4g): it goes to the canvas "
       "check now, before decode %d/%d '%s' (not counted as a failure of that one)\n", (unsigned long long)a, d->name,
       (double)d->ax, (double)d->bx, (double)d->ay, (double)d->by, V.hyp + 1, V.nhyp, V.dec.name);
    gvw_note("FIT %010llx '%s' (ax %.5g ay %.5g bx %.4g by %.4g) after %u frames (%u informative), R2 %.2f/%.2f: next, "
             "before '%s'\n", (unsigned long long)a, d->name, (double)d->ax, (double)d->ay, (double)d->bx, (double)d->by,
             g_gvf_seen, g_gvf.inf, (double)g_gvf.r2[0], (double)g_gvf.r2[1], V.dec.name);
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    V.ok = 0;
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    mvfg_pick_wide(sceKernelGetProcessTime());
}
// IO thread (probe_tick): the frame the canvas handed over, if it belongs to the current unconfirmed wide target
static const char *const g_gvf_skip_name[7] = {
    "the title is not searched with gv_wide decodes (g_gvwide_fg 0)", "the target generation is changing",
    "a frame of an older target generation", "no velocity target", "a standard (not gv_wide) target",
    "the target is seeded from gvcache (its stored decode)", "the velocity search gave up this session" };
// a frame of the shadow not fitted: counted, one line in the log and the journal per reason and session (f1x)
static void gvf_skip(uint32_t why)
{
    __atomic_add_fetch(&g_gvf_skip_n[why], 1u, __ATOMIC_RELAXED);
    if (__atomic_fetch_or(&g_gvf_skip_said, 1u << why, __ATOMIC_ACQ_REL) & (1u << why)) return;
    lg("GVF shadow frame not fitted: %s (logged once per reason; target %010llx, decode '%s')\n", g_gvf_skip_name[why],
       (unsigned long long)V.addr, V.wide ? V.dec.name : "standard");
    gvw_note("GVF skip: %s (%010llx)\n", g_gvf_skip_name[why], (unsigned long long)V.addr);
}
// the fit's state in the log and the journal: the first fitted frame of an address, every GVF_STATE_EVERY frames, and
// when a decode of the fitted address fails (f1x)
static void gvf_state(const char *when)
{
    const gvfit_t *f = &g_gvf;
    const uint32_t *c = g_gvf_why;
    uint32_t sk = 0;
    for (int i = 0; i < 7; i++) sk += __atomic_load_n(&g_gvf_skip_n[i], __ATOMIC_RELAXED);
    lg("GVF %010llx state (%s, decode %d/%d '%s'): frames %u, informative %u | cells usable %u, still %u, own flow does not "
       "explain %u, too big %u, not finite %u | canvas frames dropped (box full) %u, not fitted %u\n",
       (unsigned long long)g_gvf_addr, when, V.hyp + 1, V.nhyp, V.dec.name, g_gvf_seen, f->inf, c[4], c[2], c[3], c[1],
       c[0], __atomic_load_n(&g_gvf_busy, __ATOMIC_RELAXED), sk);
    int note = strcmp(when, "pending") != 0 || g_gvf_state_n < GVF_STATE_NOTES;
    if (note) g_gvf_state_n++;
    if (note) gvw_note("GVF %010llx %s '%s': frames %u inf %u | cells ok %u still %u eown %u big %u nan %u | busy %u skip %u\n",
             (unsigned long long)g_gvf_addr, when, V.dec.name, g_gvf_seen, f->inf, c[4], c[2], c[3], c[1], c[0],
             __atomic_load_n(&g_gvf_busy, __ATOMIC_RELAXED), sk);
    if (f->inf < 4u || !f->npts) {
        if (note) gvw_note("GVF %010llx no evaluation yet (%u informative frames of 4)\n", (unsigned long long)g_gvf_addr, f->inf);
        return;
    }
    gvf_log("state");
    if (g_gvf_lag.n >= 32u) lg("GVF %010llx frame: %u cells whose motion changed, off by %.1f px with the vectors of the same frame; %.1f if they were those of the frame before, %.1f of the one behind\n",
        (unsigned long long)g_gvf_addr, g_gvf_lag.n, g_gvf_lag.e[0] / g_gvf_lag.n, g_gvf_lag.e[1] / g_gvf_lag.n, g_gvf_lag.e[2] / g_gvf_lag.n);
    if (note) gvw_note("GVF %010llx x %.5g raw %+.4g R2 %.2f sd %.1f in %u | y %.5g raw %+.4g R2 %.2f sd %.1f in %u | pts %u %s%s\n",
             (unsigned long long)g_gvf_addr, (double)f->a[0], (double)f->b[0], (double)f->r2[0], (double)f->sd[0],
             f->nin[0], (double)f->a[1], (double)f->b[1], (double)f->r2[1], (double)f->sd[1], f->nin[1], f->npts,
             f->detx ? "x det" : "x undet", f->dety ? ", y det" : ", y undet");
}
// The values of a wrong buffer have nothing to do with the motion, whatever the decode: after 120 frames of motion the lines through them explain under
// 5 % of it. In the logs of all titles no target that was proven later was ever that low behind 60 frames (the lowest 0.11 and 0.14), and fifteen decodes
// of fifteen failed checks each took minutes. It steps aside for the others that wait, as a silent buffer does, and nothing is held against it: its decode stays
// Half of the frames are enough where one cell of 200 is no number: no velocity of any log had a single one
#define GVF_NONE_INF 120u
#define GVF_NONE_PTS 250u
#define GVF_NONE_R2  .05f
static int gvf_nothing(void)
{
    const gvfit_t *f = &g_gvf;
    const uint64_t now = sceKernelGetProcessTime(), a = V.addr;
    if (V.seeded) return 0;   // proven: gv_mvfg_convicts
    if (f->inf < (g_gvf_why[0] * 200u >= g_gvf_seen * 64u && g_gvf_why[0] ? GVF_NONE_INF / 2u : GVF_NONE_INF) || f->npts < GVF_NONE_PTS || !(f->r2[0] < GVF_NONE_R2 && f->r2[1] < GVF_NONE_R2) || __atomic_load_n(&V.id, __ATOMIC_ACQUIRE)) return 0;
    int other = mvw_other_is(a, now, 0);   // not one that has just had its turn
    // a named one also when it has just had its turn: it stepped aside because the game wrote no motion then (a menu), and may write it now. A dead one is out of the list (v4_failed)
    for (int k = 0; k < g_mvc_n && !other; k++) if (g_mvc[k].taa == UV_TAA && g_mvc[k].base != a && mvw_banned(g_mvc[k].base, now) != 1) { (void)mvw_unpause(g_mvc[k].base); other = 1; }
    if (!other) { V.want_scan = 1; return 0; }   // nobody to take its place: look for one now, not in two minutes
    lg("GVF %010llx: %u frames of motion, and its values have nothing to do with it (R2 %.3f, %.3f of %u points): another candidate takes the trial, decode %d/%d is kept\n",
       (unsigned long long)a, f->inf, (double)f->r2[0], (double)f->r2[1], f->npts, V.hyp + 1, V.nhyp);
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    __atomic_store_n(&V.ok, 0, __ATOMIC_RELEASE);
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    mvw_pause(a, now);
    g_gvf_addr = 0;        // its next turn is measured anew
    g_mvw_repick = 1; V.want_scan = 1;
    return 1;
}
static void gvf_lag(const float *st, uint32_t seq)
{
    uint64_t m = 0;
    float f[64][2], v[64][2];
    (void)gvfit_usable(st, &m);
    for (uint32_t j = 0; j < 64u; j++) {
        const float *p = st + GVF_B1 + 4u * j;
        f[j][0] = p[0]; f[j][1] = p[1]; v[j][0] = V.dec.ax * p[2] + V.dec.bx; v[j][1] = V.dec.ay * p[3] + V.dec.by;
    }
    #define LAG_D(a, b) (__builtin_fabsf((a)[0] - (b)[0]) + __builtin_fabsf((a)[1] - (b)[1]))
    for (uint32_t j = 0; j < 64u && seq == g_gvf_lag.seq + 1u; j++) {
        if (!(m & g_gvf_lag.mask & 1ull << j) || !(LAG_D(v[j], g_gvf_lag.v[j]) >= 2.f)) continue;   // the same motion in both frames says nothing
        g_gvf_lag.n++;
        g_gvf_lag.e[0] += LAG_D(f[j], v[j]); g_gvf_lag.e[1] += LAG_D(g_gvf_lag.f[j], v[j]); g_gvf_lag.e[2] += LAG_D(f[j], g_gvf_lag.v[j]);
    }
    #undef LAG_D
    g_gvf_lag.seq = seq; g_gvf_lag.mask = m; memcpy(g_gvf_lag.f, f, sizeof(f)); memcpy(g_gvf_lag.v, v, sizeof(v));
}
static void gvf_frame(void)   // the one in the box
{
    uint32_t g0 = __atomic_load_n(&V.gen, __ATOMIC_ACQUIRE);
    if (g0 & 1u) gvf_skip(1u);
    else if (g0 != g_gvf_box.gen) gvf_skip(2u);
    else if (!V.ok) gvf_skip(3u);
    else if (!V.wide) gvf_skip(4u);
    else if (V.seeded && !uv_is(V.addr)) gvf_skip(5u);
    else if (g_mvw_gaveup) gvf_skip(6u);
    if (!(g0 & 1u) && g0 == g_gvf_box.gen && V.ok && V.wide && (!V.seeded || uv_is(V.addr)) && !g_mvw_gaveup) {
        // 2_10_10_10: the points of one layout say nothing about the other
        const uint32_t num = V.d.fmt != 9u ? V.d.num : !strcmp(V.dec.name, "sq-xy") ? 0x92u : 0x91u;
        const int hear = __atomic_load_n(&g_hear_gen, __ATOMIC_ACQUIRE) == g0, anew = __atomic_exchange_n(&g_hear_req, 0u, __ATOMIC_ACQ_REL) && hear;
        if (anew || g_gvf_say.gen != g0) {
            if (anew || V.seeded) g_gvf_addr = 0;   // what it has seen before is no word about now
            g_gvf_say.mute = g_gvf_say.against = 0u; g_gvf_say.inf = ~0u;
            __atomic_store_n(&g_gvf_say.gen, g0, __ATOMIC_RELEASE);
        }
        if (V.addr != g_gvf_addr || num != g_gvf_num) {
            if (V.d.fmt == 9u) gvfit_init_sz(&g_gvf, 5u, 7u, V.w, V.h, g_dw, g_dh);   // what the canvas reads is FLOAT
            else if (g_gvwide_ext) gvfit_init_sz(&g_gvf, V.d.fmt, V.d.num == 4u || V.d.num == 5u ? V.d.num - 4u : V.d.num, V.w, V.h, g_dw, g_dh);
            else gvfit_init(&g_gvf, V.d.num, g_dw, g_dh);
            g_gvf_addr = V.addr; g_gvf_num = num; g_gvf_seen = 0; g_gvf_inf_log = 0;
            memset(g_gvf_why, 0, sizeof(g_gvf_why)); g_gvf_state_n = 0; memset(&g_gvf_lag, 0, sizeof(g_gvf_lag));
            if (V.d.fmt != 9u) {   // back at an address tried before: the decodes before the current index failed there (with the fit's
                // insertions), never proposed again (review R-GC1)
                gvw_dec_t hh[GVW_HMAX];
                int nh = g_gvwide_ext ? gvw_hyps_ext(&g_gvwc, V.d.fmt, V.d.num, V.d.pitch, V.w, V.h, g_dw, g_dh, hh, GVW_MAXH_EXT)
                                      : gvw_hyps_sz(&g_gvwc, V.d.fmt, V.d.num, V.d.pitch, V.w, V.h, g_dw, g_dh, hh, GVW_MAXH);
                if (uv_is(V.addr) && V.d.num == 7u) fv_order(hh, nh);
                if (V.d.fmt == 12u) nh = v4_known_first(V.d.num, V.w, V.h, hh, nh, GVW_HMAX);   // as in the pick
                nh = gvf_hyps(V.addr, hh, nh, GVW_HMAX);
                for (int i = 0; i < V.hyp && i < nh; i++) gvfit_exclude(&g_gvf, &hh[i]);
            }
            lg("GVF fit of %010llx (%s %s %ux%u) started: own flow vs raw value on the 64 check cells of the shadow, "
               "%d snap decodes\n", (unsigned long long)V.addr, VEL_FMT(V.d.fmt), pm4_num_name(V.d.num), V.w, V.h, g_gvf.nh);
            gvw_note("GVF start %010llx %s %s %ux%u, %d snap decodes, at decode %d/%d '%s'\n", (unsigned long long)V.addr,
                     VEL_FMT(V.d.fmt), pm4_num_name(V.d.num), V.w, V.h, g_gvf.nh, V.hyp + 1, V.nhyp, V.dec.name);
        }
        g_gvf_seen++;
        gvfit_why(g_gvf_box.st, g_gvf_why);
        gvw_dec_t d;
        int r = gvfit_add(&g_gvf, g_gvf_box.st, &d);
        static uint32_t inf, at;       // frames of motion so far, and the frame of the last one: its word is good for 240 frames without another
        if (g_gvf.inf != inf || g_gvf_seen < at) { inf = g_gvf.inf; at = g_gvf_seen; }
        const uint32_t bk = g_gvf_seen - at > 240u ? 0u : (uint32_t)gvfit_backs(&g_gvf, &V.dec);
        if (bk == 2u && !(g_gvf_bk_gen == g0 && g_gvf_bk == 2u)) gvf_log("speaks strongly for the decode in the check");
        __atomic_store_n(&g_gvf_bk, bk, __ATOMIC_RELEASE); __atomic_store_n(&g_gvf_bk_gen, g0, __ATOMIC_RELEASE);
        if (g_gvf.inf != g_gvf_say.inf) {
            g_gvf_say.inf = g_gvf.inf;
            __atomic_store_n(&g_gvf_say.mute, bk ? 0u : g_gvf_say.mute + 1u, __ATOMIC_RELEASE);
            __atomic_store_n(&g_gvf_say.against, gvfit_against(&g_gvf, &V.dec) ? g_gvf_say.against + 1u : 0u, __ATOMIC_RELEASE);
        }
        if (bk) gvf_lag(g_gvf_box.st, g_gvf_box.seq); else g_gvf_lag.mask = 0;
        if (V.seeded || hear) r = 0;   // its decode is the proven one: the fit only speaks for it
        else if (V.d.fmt == 9u) r = r && gvfit_same(&d, &V.dec);   // it says which layout the canvas unpacks, not another one to try
        else if (!r && !bk) r = gvfit_return(&g_gvf, &d);   // a decode that was ended before the fit had seen enough: back into the check
        if (!r && (g_gvf_seen == 1u || g_gvf_seen % GVF_STATE_EVERY == 0u))
            gvf_state(g_gvf_seen == 1u ? "first frame" : "pending");
        if (r) gvf_decided(&d);
        else if (!g_gvf.decided && g_gvf.inf >= g_gvf_inf_log + 30u) { g_gvf_inf_log = g_gvf.inf; gvf_log("pending"); (void)gvf_nothing(); }
    }
    __atomic_store_n(&g_gvf_box.full, 0u, __ATOMIC_RELEASE);
}
static void gvf_tick(void)
{
    for (uint32_t k = 0; k <= GVF_WAIT; k++) {
        const uint32_t o = g_gvf_out;
        if (!__atomic_load_n(&g_gvf_box.full, __ATOMIC_ACQUIRE)) {
            if (o == __atomic_load_n(&g_gvf_in, __ATOMIC_ACQUIRE)) return;
            const gvf_box_t *w = &g_gvf_wait[o % GVF_WAIT];
            memcpy(g_gvf_box.st, w->st, sizeof(w->st)); g_gvf_box.gen = w->gen; g_gvf_box.seq = w->seq;
            __atomic_store_n(&g_gvf_box.full, 1u, __ATOMIC_RELEASE);   // before the place is free: the canvas never finds both empty
            __atomic_store_n(&g_gvf_out, o + 1u, __ATOMIC_RELEASE);
        }
        gvf_frame();
    }
}
#if GV_VPROBE
#include "gvprobe.h"   // every candidate measured at once (on without the file vec_probe)
#endif
#endif
#if GV_CAMFIT
// ---- camfit glue (gvcam judge, camfit.h) ----
// The canvas thread puts the usable own flow of each gmv_stats frame into a small ring, stamped with R.frames when it
// arrives: a wide velocity target's frame (gv_mvfg_fit) or a depth stand-in frame (gv_camfit_z_stats, the depth at the
// B points in the raw value). gvcam (IO thread) keeps the last matrix pairs of each candidate (camfit_judge_t) and fits
// each own-flow frame F against the pairs of F - 0, 1, 2 side by side: the lag is measured, not guessed. Each ring entry
// has a sequence word (odd while written): the reader copies it and drops a copy that changed under it.
// gvcam evaluates a pair of copies (T-1, T) every ~25 frames, so a pair at T is fitted against the own flow of frames
// T .. T + CAMFIT_LAGS - 1, which must outlive the frames that come before the next evaluation: an entry of those
// frames for one of the last CF_NOTE_N copies is pinned and the writer passes over it (oldest entry when all are)
#define CFO_N 16u
#define CF_NOTE_N 3u
typedef struct {
    volatile uint32_t seq;
    camfit_ownf_t o;
} cf_own_ent_t;
static cf_own_ent_t g_cfo[CFO_N];
static volatile uint32_t g_cfo_w;
// A velocity target's frame has no depth of its own: the grid of the copies' frame stands in for it, one to two frames off, and in a
// fast turn that bends the line (CUSA05571: slope 0.67 .. 0.94 with both kinds in the ring, 0.98 with depth frames alone). While the
// depth stand-in frames come, only they are judged
#define CF_Z_FRESH 60u
static volatile uint32_t g_cf_z_f, g_cf_z_seen;
static volatile uint32_t g_cf_note[CF_NOTE_N], g_cf_note_w;
// submit thread (gvcam_resolve_slot): the copy of frame T of a pair
static void camfit_copy_note(uint32_t f)
{
    const uint32_t w = g_cf_note_w;
    __atomic_store_n(&g_cf_note[w % CF_NOTE_N], f, __ATOMIC_RELAXED);
    __atomic_store_n(&g_cf_note_w, w + 1u, __ATOMIC_RELEASE);
}
static int camfit_pinned(uint32_t frame)
{
    const uint32_t w = __atomic_load_n(&g_cf_note_w, __ATOMIC_ACQUIRE), n = w < CF_NOTE_N ? w : CF_NOTE_N;
    for (uint32_t i = 0; i < n; i++)
        if ((uint32_t)(frame - __atomic_load_n(&g_cf_note[(w - 1u - i) % CF_NOTE_N], __ATOMIC_RELAXED)) < CAMFIT_LAGS)
            return 1;
    return 0;
}
// canvas thread, the only writer
static void camfit_own_put(const float *st, int has_z)
{
    const uint32_t f_now = __atomic_load_n(&R.frames, __ATOMIC_RELAXED);
    if (has_z) { g_cf_z_f = f_now; g_cf_z_seen = 1u; }
    else if (g_cf_z_seen && (uint32_t)(f_now - g_cf_z_f) <= CF_Z_FRESH) return;
    // a frame in which hardly a cell changed (a still camera, fog, a dark room) says nothing about a matrix: it is not kept, so it is
    // no check either. It was one, and a candidate was given up after 45 of them although nothing had moved
    static camfit_ownf_t t;
    if (camfit_own(st, t.own, t.boff, has_z ? t.z : NULL, &t.mask) < CAMFIT_MIN_CELLS) return;
    t.frame = f_now; t.has_z = has_z;
    uint32_t slot = g_cfo_w % CFO_N;
    for (uint32_t k = 0; k < CFO_N; k++) {
        const cf_own_ent_t *c = &g_cfo[(g_cfo_w + k) % CFO_N];
        if (!c->seq || !camfit_pinned(c->o.frame)) { slot = (g_cfo_w + k) % CFO_N; break; }
    }
    cf_own_ent_t *e = &g_cfo[slot];
    const uint32_t q = e->seq;
    __atomic_store_n(&e->seq, q + 1u, __ATOMIC_RELEASE);
    __atomic_thread_fence(__ATOMIC_SEQ_CST);
    e->o = t;
    __atomic_store_n(&e->seq, q + 2u, __ATOMIC_RELEASE);
    __atomic_store_n(&g_cfo_w, slot + 1u, __ATOMIC_RELEASE);
}
// the entries newer than 'after' (all when !have), oldest first; returns their number
static uint32_t camfit_own_since(int have, uint32_t after, camfit_ownf_t out[CFO_N])
{
    uint32_t n = 0;
    for (uint32_t i = 0; i < CFO_N; i++) {
        const cf_own_ent_t *e = &g_cfo[i];
        const uint32_t q = __atomic_load_n(&e->seq, __ATOMIC_ACQUIRE);
        if (!q || (q & 1u)) continue;
        camfit_ownf_t t = e->o;
        __atomic_thread_fence(__ATOMIC_ACQUIRE);
        if (__atomic_load_n(&e->seq, __ATOMIC_RELAXED) != q) continue;
        if (have && (int32_t)(t.frame - after) <= 0) continue;
        uint32_t k = n++;
        for (; k > 0 && (int32_t)(out[k - 1].frame - t.frame) > 0; k--) out[k] = out[k - 1];
        out[k] = t;
    }
    return n;
}
// per candidate: its fit key (binding, fit_gen) and a judge from a small pool (least recently used among the open ones)
#define CF_POOL 4u
typedef struct { uint32_t key, gen, last_f, used, evals, few; int pool, final, proven, last, picked; uint32_t skiplog[CAMFIT_SKIP_N]; } cf_cand_t;   // evals: evaluations with a proven frame
static cf_cand_t g_cfc[GVCAM_MAX_CAND];
static camfit_judge_t g_cfj[CF_POOL];
static int g_cfj_owner[CF_POOL] = { -1, -1, -1, -1 };
static uint32_t g_cf_raw_left, g_cf_tick_f;
static volatile int g_cf_want, g_cf_z_done;
static volatile uint32_t g_cf_want_f;   // R.frames of the tick that set g_cf_want
// raw data of one judged own-flow frame for offline replay (CAMFIT raw lines), a few lines per evaluation tick so the
// 32-line log queue is never flooded
#define CF_HDR_N 14u   // has_z, cand, bank, zmode, zrev, layout, gw, gh, why lag 0..2 (-1 no pair), dprev lag 0..2
#define CF_RAW_LINES 27u   // hdr, own0..7, b0..7, z0..3, L<l>p / L<l>c
#define CF_RAW_PER_TICK 4u
typedef struct {
    uint32_t serial, next, lagp;
    float hdr[CF_HDR_N], own[CAMFIT_CELLS][2], boff[CAMFIT_CELLS][2], z[CAMFIT_CELLS], vp[CAMFIT_LAGS][2][16];
} cf_raw_t;
static cf_raw_t g_cf_raw = { .next = CF_RAW_LINES };   // nothing pending until an arming
static void gvcam_fit_arm(void)
{
    g_cf_raw_left = CAMFIT_RAW_FRAMES;
    g_cf_raw.next = CF_RAW_LINES;
    memset(g_cfc, 0, sizeof(g_cfc));
    for (uint32_t i = 0; i < CF_POOL; i++) g_cfj_owner[i] = -1;
    __atomic_store_n(&g_cf_z_done, 0, __ATOMIC_RELAXED);
}
static void camfit_raw_pump(void)
{
    char b[384];
    for (uint32_t k = 0; k < CF_RAW_PER_TICK && g_cf_raw.next < CF_RAW_LINES; g_cf_raw.next++) {
        const uint32_t i = g_cf_raw.next;
        char tag[8];
        const float *v;
        uint32_t n = 16u;
        if (i == 0u) { snprintf(tag, sizeof(tag), "hdr"); v = g_cf_raw.hdr; n = CF_HDR_N; }
        else if (i <= 8u) { snprintf(tag, sizeof(tag), "own%u", i - 1u); v = &g_cf_raw.own[8u * (i - 1u)][0]; }
        else if (i <= 16u) { snprintf(tag, sizeof(tag), "b%u", i - 9u); v = &g_cf_raw.boff[8u * (i - 9u)][0]; }
        else if (i <= 20u) { snprintf(tag, sizeof(tag), "z%u", i - 17u); v = g_cf_raw.z + 16u * (i - 17u); }
        else {
            const uint32_t l = (i - 21u) / 2u, pc = (i - 21u) % 2u;
            if (!(g_cf_raw.lagp >> l & 1u)) continue;
            snprintf(tag, sizeof(tag), "L%u%c", l, pc ? 'c' : 'p');
            v = g_cf_raw.vp[l][pc];
        }
        if (camfit_raw_line(b, sizeof(b), g_cf_raw.serial, tag, v, n)) lg("%s\n", b);
        k++;
    }
}
static void camfit_raw_take(const camfit_judge_t *jd, const camfit_ownf_t *o, const float *zuse, int ci, int bank,
                            int zrev, uint32_t gw, uint32_t gh)
{
    if (!g_cf_raw_left || g_cf_raw.next < CF_RAW_LINES) return;   // the last frame is not written out yet: this one is not logged
    g_cf_raw_left--;
    cf_raw_t *r = &g_cf_raw;
    const camfit_pair_t *p1 = NULL;
    r->serial = o->frame;
    r->lagp = 0;
    float h[CF_HDR_N] = { (float)o->has_z, (float)ci, (float)bank, 0.f, (float)zrev, 0.f, (float)gw, (float)gh };
    for (uint32_t l = 0; l < CAMFIT_LAGS; l++) {
        const camfit_pair_t *p = camfit_judge_pair_of(jd, o->frame - l);
        h[8u + l] = p ? (float)p->why : -1.0f;
        h[11u + l] = p ? (float)p->dprev : 0.0f;
        if (!p) continue;
        if (!p1) p1 = p;
        r->lagp |= 1u << l;
        memcpy(r->vp[l], p->vp, sizeof(p->vp));
    }
    if (p1) { h[3] = (float)p1->zmode; h[5] = (float)p1->layout; }
    memcpy(r->hdr, h, sizeof(h));
    memcpy(r->own, o->own, sizeof(o->own));
    memcpy(r->boff, o->boff, sizeof(o->boff));
    memcpy(r->z, zuse, sizeof(r->z));
    r->next = 0;
}
// once per evaluation tick (gvcam_eval_grids): a few raw lines; the depth stand-in is wanted while a watched candidate
// with a matrix has an open fit (not proven, not refused for good) and none was proven since the arming
static void gvcam_fit_tick(void)
{
    const uint32_t now = __atomic_load_n(&R.frames, __ATOMIC_RELAXED);
    if (now == g_cf_tick_f) return;
    g_cf_tick_f = now;
    camfit_raw_pump();
    int want = 0;
    if (g_camcb && !__atomic_load_n(&g_cf_z_done, __ATOMIC_RELAXED))
        for (uint32_t i = 0; i < GVCAM_MAX_CAND; i++) {
            const cf_cand_t *m = &g_cfc[i];
            const int ci = (int)i;
            if (!m->used || m->final || m->proven) continue;   // a judge lost to the pool still wants: it comes back on its next pair
            if (ci >= GCAM.ncand || !GCAM.cand[ci].used || !GCAM.cand[ci].vp_known) continue;
            if ((uint32_t)(now - m->last_f) <= 60u) { want = 1; break; }
        }
    __atomic_store_n(&g_cf_want_f, now, __ATOMIC_RELEASE);
    __atomic_store_n(&g_cf_want, want, __ATOMIC_RELEASE);
}
static camfit_judge_t *camfit_judge_for(int ci, uint32_t key, uint32_t gen, uint32_t f_curr)
{
    cf_cand_t *m = &g_cfc[ci];
    if (!m->used || m->key != key || m->gen != gen) {
        if (m->used && m->pool >= 0 && g_cfj_owner[m->pool] == ci) g_cfj_owner[m->pool] = -1;
        memset(m, 0, sizeof(*m));
        m->used = 1; m->key = key; m->gen = gen; m->pool = -1; m->last = 2; m->picked = -2;
    }
    m->last_f = f_curr;
    if (m->final) return NULL;   // refused for good (CAM_BAD_RESET in a row) until the matrix is found again
    if (m->pool < 0 || g_cfj_owner[m->pool] != ci) {
        int best = -1;
        for (uint32_t i = 0; i < CF_POOL && best < 0; i++) if (g_cfj_owner[i] < 0) best = (int)i;
        if (best < 0)
            for (uint32_t i = 0; i < CF_POOL; i++) {
                const int o = g_cfj_owner[i];
                if (o == ci) { best = (int)i; break; }
                if (best < 0 || (int32_t)(g_cfc[o].last_f - g_cfc[g_cfj_owner[best]].last_f) < 0) best = (int)i;
            }
        const int prev = g_cfj_owner[best];
        if (prev >= 0 && prev != ci) g_cfc[prev].pool = -1;
        g_cfj_owner[best] = ci;
        m->pool = best;
        camfit_judge_reset(&g_cfj[best]);
        g_cfj[best].have_done = 1;
        g_cfj[best].done_f = f_curr - 1u;   // own flow before this pair has no pair at any lag
    }
    return &g_cfj[m->pool];
}
static uint32_t gvcam_fit_points(int ci)
{
    const cf_cand_t *m = ci >= 0 && ci < (int)GVCAM_MAX_CAND ? &g_cfc[ci] : NULL;
    if (!m || !m->used || m->pool < 0 || g_cfj_owner[m->pool] != ci || m->gen != GCAM.cand[ci].fit_gen) return 0u;
    const uint32_t n = camfit_points(&g_cfj[m->pool]);
    return n < CAMFIT_MIN_PTS ? n : CAMFIT_MIN_PTS;
}
static int gvcam_fit_step(cam_trust_t *tr, uint32_t key, uint32_t gen, uint64_t base, int ci, int bank,
                          const cam_hom_t *hom, const cam_vp_t *pv, const cam_vp_t *cv, int hst, uint32_t f_prev,
                          uint32_t f_curr, const float *zgrid, int zrev, uint32_t gw, uint32_t gh, const cam_eval_t *ev)
{
    if (ci < 0 || ci >= (int)GVCAM_MAX_CAND) return 0;
    cf_cand_t *m = &g_cfc[ci];
    camfit_judge_t *jd = camfit_judge_for(ci, key, gen, f_curr);
    if (!jd) return 0;
    if (GVCAM_NO_FOLLOW(&GCAM.cand[ci]) || (g_cammv && cv && cv->cam_rel)) return cam_trust_apply(tr, 0);   // the follow could not use it (camfollow.h), and a trust ends the search
    camfit_judge_pair(jd, f_curr, f_prev, camfit_skip(pv, cv, hst, f_prev, f_curr), hom, pv, cv);
    for (uint32_t i = 0; i < CF_POOL; i++) {
        const int o = g_cfj_owner[i];
        if (o < 0 || o == ci || !g_cfc[o].used || g_cfc[o].final || !camfit_judge_share(jd, &g_cfj[i])) continue;
        char t[160];
        snprintf(t, sizeof(t), "CAMFIT same #%d %010llx holds the matrix of #%d: its %u points count for both", ci, (unsigned long long)base, o, camfit_points(jd));
        gvcam_say(t);
    }
    static camfit_ownf_t own[CFO_N];   // gvcam's evaluation thread only; too large for its stack
    const uint32_t n = camfit_own_since(jd->have_done, jd->done_f, own);
    int step = 0, counted = 0;
    for (uint32_t i = 0; i < n; i++) {
        float zuse[CAMFIT_CELLS];
        int why;
        uint32_t lm;
        const int v = camfit_judge_own(jd, &own[i], zgrid, zrev, gw, gh, zuse, &why, &lm);
        if (v == -2) break;   // no pair of this frame or a later one yet: the next evaluation
        jd->have_done = 1; jd->done_f = own[i].frame;
        camfit_raw_take(jd, &own[i], zuse, ci, bank, zrev, gw, gh);
        if (v == -3) {
            // not judged: the trust counters do not move
            if (why < CAMFIT_SKIP_N && m->skiplog[why]++ % 300u == 0u) {
                char t[160];
                snprintf(t, sizeof(t), "CAMFIT skip #%d %010llx f=%u: %s (x%u)", ci, (unsigned long long)base,
                         own[i].frame, camfit_skip_name(why), m->skiplog[why]);
                gvcam_say(t);
            }
            continue;
        }
        const int s = camfit_counts(jd, v, &m->few) ? cam_trust_apply(tr, v) : 0;
        if (v > 0 && !counted) { counted = 1; m->evals++; }
        if (v > 0 && !tr->trusted && camfit_trust(tr->good, m->evals, tr->bad_total)) tr->trusted = 1u;
        if (s < 0 ? (step >= 0 || s < step) : (step == 0)) step = s;   // the most significant: -2, -1, then 1
        if (jd->picked != m->picked) {
            char t[200];
            snprintf(t, sizeof(t), "CAMFIT lag #%d %010llx f=%u: %s%d err=%.2f/%.2f/%.2f pts=%u/%u/%u", ci,
                     (unsigned long long)base, own[i].frame, jd->picked >= 0 ? "picked " : "none ", jd->picked,
                     (double)jd->lag[0].err, (double)jd->lag[1].err, (double)jd->lag[2].err,
                     jd->lag[0].npts, jd->lag[1].npts, jd->lag[2].npts);
            gvcam_say(t);
            m->picked = jd->picked;
        }
        const camfit_t *f = &jd->lag[jd->picked >= 0 ? jd->picked : 1];
        if (v != m->last || s < 0 || jd->judged % 30u == 1u) {
            char t[384];
            snprintf(t, sizeof(t),
                     "CAMFIT fit #%d %010llx f=%u lag %d%s: slope x/y=%.3f/%.3f r2=%.2f/%.2f pts=%u (lags %u/%u/%u v %d/%d/%d) "
                     "far=%u inl=%u/%u mov=%d/%d rs=%.1f/%.1f off=%.1f/%.1f%s -> %s (grid %d) %u/%u",
                     ci, (unsigned long long)base, own[i].frame, jd->picked >= 0 ? jd->picked : 1,
                     jd->picked >= 0 ? "" : " (none picked)", (double)f->a[0], (double)f->a[1], (double)f->r2[0],
                     (double)f->r2[1], f->npts, jd->lag[0].npts, jd->lag[1].npts, jd->lag[2].npts, jd->lag[0].verdict,
                     jd->lag[1].verdict, jd->lag[2].verdict, f->nfar, f->nin[0], f->nin[1], f->mov[0], f->mov[1],
                     (double)f->rs[0], (double)f->rs[1], (double)f->off[0], (double)f->off[1], own[i].has_z ? " z" : "", camfit_verdict_name(v), cam_trust_class(ev), tr->good,
                     CAM_TRUST_TARGET);
            gvcam_say(t);
        }
        m->last = v;
        if (tr->trusted) { m->proven = 1; __atomic_store_n(&g_cf_z_done, 1, __ATOMIC_RELAXED); break; }   // the frames behind it are not judged any more
        if (s == -2) {   // refused for good: no more depth stand-in frames for it, its judge freed
            m->final = 1;
            if (m->pool >= 0 && g_cfj_owner[m->pool] == ci) g_cfj_owner[m->pool] = -1;
            m->pool = -1;
            break;
        }
    }
    return step;
}
#endif

// canvas thread (canvas_harvest): a depth stand-in frame of gmv_stats (canvas_live.h CV_CFZ, gv.h)
int gv_camfit_want_z(void)
{
#if GV_CAMFIT
    // the tick runs only while gvcam evaluates: once it stops (trusted, done, off, stuck) the last value expires
    const int want = __atomic_load_n(&g_cf_want, __ATOMIC_ACQUIRE);   // first: the frame is written before it
    const uint32_t f = __atomic_load_n(&g_cf_want_f, __ATOMIC_ACQUIRE);
    return want && !__atomic_load_n(&g_cf_z_done, __ATOMIC_RELAXED) &&
           (uint32_t)(__atomic_load_n(&R.frames, __ATOMIC_RELAXED) - f) <= 60u;
#else
    return 0;
#endif
}
void gv_camfit_z_stats(const float *st)
{
#if GV_CAMFIT
    if (g_camcb && st) camfit_own_put(st, 1);
#else
    (void)st;
#endif
}

// canvas thread (canvas_harvest): one gmv_stats frame of an unconfirmed wide target in the shadow, generation gen
void gv_mvfg_fit(const float *st, uint32_t gen)
{
#if GV_CAMFIT
    if (g_camcb && st) camfit_own_put(st, 0);   // gvcam's judge (camfit): only while the shadow observation is armed
#endif
#if GV_FIT
    static uint32_t seq;
    seq++;
    if (!g_gvwide_fg) { gvf_skip(0u); return; }
    if (__atomic_load_n(&g_search_locked, __ATOMIC_RELAXED) && __atomic_load_n(&g_hear_gen, __ATOMIC_ACQUIRE) != gen) return;
    const uint32_t in = g_gvf_in, wait = in - __atomic_load_n(&g_gvf_out, __ATOMIC_ACQUIRE);
    if (wait || __atomic_load_n(&g_gvf_box.full, __ATOMIC_ACQUIRE)) {
        if (wait >= GVF_WAIT) { __atomic_add_fetch(&g_gvf_busy, 1u, __ATOMIC_RELAXED); return; }
        gvf_box_t *w = &g_gvf_wait[in % GVF_WAIT];
        memcpy(w->st, st, sizeof(w->st)); w->gen = gen; w->seq = seq;
        __atomic_store_n(&g_gvf_in, in + 1u, __ATOMIC_RELEASE);
        return;
    }
    memcpy(g_gvf_box.st, st, sizeof(g_gvf_box.st));
    g_gvf_box.gen = gen; g_gvf_box.seq = seq;
    __atomic_store_n(&g_gvf_box.full, 1u, __ATOMIC_RELEASE);
#else
    (void)st; (void)gen;
#endif
}
int gv_mvfg_hear(uint32_t gen)
{
#if GV_FIT
    if (!g_gvwide_fg || g_mvw_gaveup) return 0;
    __atomic_store_n(&g_hear_gen, gen, __ATOMIC_RELEASE);
    __atomic_store_n(&g_gvf_say.gen, 0xffffffffu, __ATOMIC_RELEASE);
    __atomic_store_n(&g_hear_req, 1u, __ATOMIC_RELEASE);
    gvw_note("PAUSED %010llx '%s': the picture moves in a way it does not hold, own flow until its checks pass; kept, no search\n", (unsigned long long)V.addr, V.dec.name);
    return 1;
#else
    (void)gen;
    return 0;
#endif
}
int gv_mvfg_convicts(uint32_t gen, uint32_t good, uint32_t bad)
{
#if GV_FIT
    if (!g_gvwide_fg) return 1;
    if (__atomic_load_n(&g_gvf_say.gen, __ATOMIC_ACQUIRE) != gen) return 0;
    if (__atomic_load_n(&g_gvf_say.against, __ATOMIC_ACQUIRE) >= GVF_HEAR_INF && bad > good) return 1;
    return __atomic_load_n(&g_gvf_say.mute, __ATOMIC_ACQUIRE) >= GVF_HEAR_INF && good + bad >= 360u && good * 9u < bad ? 2 : 0;
#else
    (void)gen; (void)good; (void)bad;
    return 1;
#endif
}
// ---- gv_wide end
int gv_vprobe_on(void)
{
#if GV_VPROBE
    return g_vp.mode != 0;
#else
    return 0;
#endif
}
static void vprobe_arm(int mode)
{
#if GV_VPROBE
    g_vp.mode = mode;
    if (mode) { g_vp_keys = vn_keys; g_vp_named = vn_named; }
    klog("[bb_probe] vec_probe: %s\n", mode == 2 ? "2 (the candidates are measured together, and ordered)" : mode ? "1 (the candidates are measured together, logged only)" : "off");
#else
    (void)mode;
#endif
}

// mv_fg: cache the best FLOAT 16_16 candidate of display size (pinned addresses first) for the canvas, none the canvas
// check failed in the last MVFG_BAN_US
static void mvfg_pick(void)
{
    uint64_t now = sceKernelGetProcessTime();
    uint64_t req = __atomic_exchange_n(&g_mvban_req, 0ull, __ATOMIC_ACQ_REL);
    if (req) {
        int j = 0;
        for (int i = 0; i < MVFG_BAN_N; i++) {
            if (g_mvban[i].base == req) { j = i; break; }
            if (g_mvban[i].until < g_mvban[j].until) j = i;
        }
        g_mvban[j].base = req; g_mvban[j].until = now + MVFG_BAN_US; g_mvban[j].soft = 0;
    }
    if (V.ok && !V.wide && __atomic_load_n(&V.id, __ATOMIC_ACQUIRE)) {
        int in_mvc = 0;
        for (int k = 0; k < g_mvc_n; k++)
            if (g_mvc[k].base == V.addr) { in_mvc = 1; g_gvc_vscore = g_mvc[k].score; g_gvc_vtok = g_mvc[k].tok; break; }
        if (in_mvc) { V.want_scan = 0; g_mvfg_only_banned = 0; return; }
    }
    // gv_wide without a measured decode for this title: every candidate (also a standard >= 90 one) goes through the
    // decode hypotheses and the zero-vector test of the wide gate; the standard gate would assume display px and keep
    // a target in other units forever as 'no evidence' (mv_13323 5.2 / 5.4 B)
    // a measured decode belongs to the scan-out size: at a scaled scene too the canvas check finds the units
    if (g_gvwide_fg && (!mv_profile_known() || scene_scaled())) {
        if (!g_mvw_route_said) {
            g_mvw_route_said = 1;
            lg("GVM title %s has no measured velocity decode: candidates go through the gv_wide decode hypotheses\n", g_title);
        }
        if (mvfg_pick_wide(now)) return;
        if (!g_mvw_gaveup)
            lg("GVM no velocity target yet (gv_wide decode hypotheses: no eligible candidate): FG without game vectors\n");
        return;
    }
    int b = -1;
    uint32_t banned = 0;
    for (int k = 0; k < g_mvc_n; k++) {
        const mv_cand_t *c = &g_mvc[k];
        if (c->d.num != 7u || c->d.fmt != 5u || c->w != g_dw || c->h != g_dh || c->score < MVFG_MIN_SCORE) continue;
        int ban = 0;
        for (int i = 0; i < MVFG_BAN_N; i++) ban |= g_mvban[i].base == c->base && now < g_mvban[i].until;
        if (ban) { banned++; continue; }
        int own_pin = g_mv_npin > 0 && !g_mv_pin_hint;
        if (own_pin) {
            int match = 0;
            for (int i = 0; i < g_mv_npin; i++) match |= g_mv_pin[i] == c->base;
            if (!match) continue;
        }
        int pin = 0, bpin = 0;
        for (int i = 0; g_mv_pin_hint && b >= 0 && i < g_mv_npin; i++) { pin |= g_mv_pin[i] == c->base; bpin |= g_mv_pin[i] == g_mvc[b].base; }
        if (b < 0 || c->score > g_mvc[b].score || (pin && !bpin)) b = k;
    }
    g_mvfg_only_banned = b < 0 && banned > 0;
    if (b < 0) {
        if (g_gvwide_fg && mvfg_pick_wide(now)) return;
        lg("GVM no velocity target yet (FLOAT 16_16 %ux%u with score >= %d; %u failed the canvas check < %u s ago): FG "
           "without game vectors\n", g_dw, g_dh, MVFG_MIN_SCORE, banned, MVFG_BAN_US / 1000000u);
        return;
    }
    const mv_cand_t *c = &g_mvc[b];
    const char *note = "";
    float scale = mv_profile_scale(&note);
    int same = V.ok && !V.wide && V.addr == c->base && V.d.pitch == c->cap.pitch && V.d.tile == c->cap.tile && V.w == c->w && V.h == c->h;
    if (!same) {
        int pin_id = g_mv_npin > 0 && !g_mv_pin_hint && mv_profile_known();
        __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
        V.d = c->cap; V.addr = c->base; V.w = c->w; V.h = c->h; V.scale = scale; V.wide = 0; V.seeded = 0;
        V.mem_addr = 0; V.mem_frames = 0; V.mem_good = 0; V.ok = 1;
        __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
        v_arm_state(pin_id, pin_id);
        V.found++;
        vn_event(VN_CAND, c->w, c->h);   // notify: at most every 15 s
    }
    g_gvc_vscore = c->score; g_gvc_vtok = c->tok;   // gvcache: what the scan saw (a seeded target found again: kept)
    V.want_scan = 0;
    lg("GVM velocity target %s: %010llx 16_16 FLOAT %ux%u pitch %u tile %u (%s T#), draws %u, score %d, scale %.3f: %s "
       "(found %u, lost %u)\n", same ? "confirmed" : "cached", (unsigned long long)c->base, c->w, c->h, c->cap.pitch,
       c->cap.tile, c->tok ? "game" : "CB", c->draws, c->score, (double)scale, note, V.found, V.lost);
}

// dump start: the best MV_MAX candidates (pinned addresses first)
static void mv_pick(void)
{
    int used[MV_NC] = { 0 };
    MVD.n = 0;
    while (MVD.n < MV_MAX) {
        int b = -1;
        for (int k = 0; k < g_mvc_n; k++)
            if (!used[k] && (b < 0 || g_mvc[k].score > g_mvc[b].score)) b = k;
        if (b < 0) break;
        used[b] = 1;
        MVD.c[MVD.n++] = g_mvc[b];
    }
}

// scan log (work-notify): every piece of every scan, where it stopped and why, and the last structure change
static void walk_slog(const pm4_resume_t *rs)
{
    static const char *ab[] = { "end", "budget", "size", "bad packet", "unreadable IB", "resync (frame changed)", "?" };
    for (uint32_t k = 0; k < rs->npiece; k++) {
        const pm4_piece_t *q = &rs->piece[k];
        int a = q->abort >= 0 && q->abort <= 5 ? q->abort : 6;
        slog_printf("WALK scan %u piece %u: events %u..%u (+%u draws), pass %u, anchor call %u (%u calls not read), "
                    "%u calls walked, %u dw, %u us, stop: %s", P.scans, k + 1u, q->ev0, q->ev1, q->d1 - q->d0, q->pass,
                    q->call, q->skipped, q->calls, q->dw, q->us, ab[a]);
    }
    if (rs->chg_n)
        slog_printf("WALK scan %u: frame structure changes %u (restarts %u): last at submit call %u, events before it %u "
                    "then / %u now (cursor event %u)", P.scans, rs->chg_n, rs->restarts, rs->chg_call, rs->chg_old,
                    rs->chg_new, rs->chg_ev);
}

// resumable walk (gvwalk): how the published scan was walked. One line per piece after the first (first 20 scans, then
// every 10th) and a summary whenever the scan took more than one frame or restarted
static void walk_log(const pm4_resume_t *rs)
{
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wstring-concatenation"   // intentional: one message split over two lines
    static const char *why[] = { "one frame", "complete", "piece limit", "no progress (the part before the cursor alone " // NOLINT(bugprone-suspicious-missing-comma): false positive: literal concatenation is intended
                                 "takes the budget)", "the frame structure changed", "another abort" };
#pragma clang diagnostic pop
    if (rs->npiece <= 1u && !rs->restarts && rs->result != PM4_RS_CHANGED) return;
    uint32_t cov = 0, maxus = 0, sum = 0;
    int detail = P.scans <= 20u || P.scans % 10u == 0u;
    for (uint32_t k = 0; k < rs->npiece; k++) {
        const pm4_piece_t *q = &rs->piece[k];
        cov += q->d1 - q->d0; sum += q->us;
        if (q->us > maxus) maxus = q->us;
        if (k && detail)
            lg("GVP walk resumed at #%u (pass %u), coverage %u/%u draws over %u frames: +%u draws, events %u..%u, %u us\n",
               q->ev0, q->pass, cov, rs->total, k + 1u, q->d1 - q->d0, q->ev0, q->ev1, q->us);
    }
    uint32_t np = rs->pieces > rs->npiece ? rs->pieces : rs->npiece;
    if (rs->pieces > rs->npiece) {
        cov = rs->covered;
        if (R.scan_us_sum > sum) sum = R.scan_us_sum;
        if (R.scan_us_max > maxus) maxus = R.scan_us_max;
    }
    lg("GVP walk of scan %u: %u frames (%u pieces), coverage %u/%u draws, %s, restarts %u, resynced %u, walk %u us total, "
       "%u us max per frame\n", P.scans, rs->pieces, np, cov, rs->total,
       rs->result >= 0 && rs->result <= PM4_RS_OTHER ? why[rs->result] : "?", rs->restarts, rs->drifts, sum, maxus);
    gvw_note("walk scan %u: %u pieces, coverage %u/%u draws, %s, restarts %u, resynced %u, %u us total, %u us max\n",
             P.scans, np, cov, rs->total, rs->result >= 0 && rs->result <= PM4_RS_OTHER ? why[rs->result] : "?",
             rs->restarts, rs->drifts, sum, maxus);
    walk_slog(rs);
}

static int evp_wants_scan(void);

// #83 (CUSA16596 beta19: loading frames of 5-9 draws walked 5 times on consecutive frames every 1-4 s, 157 scans
// and 10.65 s walk CPU in 480 s): complete scans in a row whose small frame was fully walked. From the second one on
// a small frame is not retried on the next frame and the next scan waits 2, 4, 8, then 16 s; a frame of >= 16 draws
// ends the run
static uint64_t scan_small_pause_us(uint32_t n)
{
    return n < 2u ? 0u : n < 5u ? 2000000ull << (n - 2u) : 16000000ull;
}
static void scan_small_note(uint32_t draws, int miss)
{
    if (draws >= 16u) {
        if (P.small >= 2u)
            lg("GVP a frame of %u draws after %u small ones: the normal scan pause again\n", draws, P.small);
        P.small = 0;
        return;
    }
    if (miss || P.small >= 64u) return;
    P.small++;
    if (P.small >= 2u && P.small <= 5u)
        lg("GVP small frame in %u scans in a row (logo / menu / loading?): no retry on the next frame, next scan in "
           "%u s at the earliest\n", P.small, (unsigned)(scan_small_pause_us(P.small) / 1000000u));
}
static int z_drs_usable_wh(uint32_t w, uint32_t h, uint32_t fmt);
static void gvz_check_identity(const pm4_frame_t *f, int complete_game_scan);
// a pinned title starts to search during the session: the wide gate (0 = its code slot was not staged) and the
// resumable search walk. The caller rates the candidates again
#define GV_PIN_SEARCH 1   // for the gvcache block, which host tests also compile alone
static int pin_to_search(void)
{
    int wcode = __atomic_load_n(&g_gvwide_code_ok, __ATOMIC_ACQUIRE) != 0;
    if (wcode) {
        memset(&g_gvwc, 0, sizeof(g_gvwc));
        mvw_profile_load();
        g_gvwide = 1;
        g_gvwide_fg = 1;
    }
    while (__atomic_exchange_n(&g_lock, 1u, __ATOMIC_ACQUIRE)) {}
    g_mvsearch = 1;
    if (g_scan_state == 1) { pm4_resume_abort(&R.rs); g_scan_state = 0; }
    pm4_resume_policy(&R.rs, PM4_RS_PIECES_MAX, GVS_SEARCH_GAP);
    __atomic_store_n(&g_lock, 0u, __ATOMIC_RELEASE);
    return wcode;
}
// scene.h: the scene size of this scan, before the velocity and depth targets are chosen. Only a complete game scan says
// it. A pinned title has its pin and the standard gate (exactly the scan-out size) for that size alone: at another
// scene size it searches like every other title, and the pin counts again when the scene is back at the scan-out size
static void scene_clear_search(void)   // candidates, failures and bans of another scene size mean nothing
{
    g_mvc_n = 0;
    memset(g_mvban, 0, sizeof(g_mvban));
    memset(g_mvw, 0, sizeof(g_mvw));
    g_mvw_ndead = 0; g_mvw_dead_gvc = 0; g_mvw_gaveup = 0; g_mvw_retry_pend = 0; g_mvw_lent = 0; g_mvw_retry_done = 0;
    g_mvw_unk_n = 0; g_mvw_unk_addr = 0; g_mvw_unk_next = 0;
    g_seen_whole = g_seen_cut = 0; g_put_off = 0;
#if GV_FIT
    memset(g_gvf_ord, 0, sizeof(g_gvf_ord));
    g_gvf_addr = 0;
#endif
}
static void none_reopen(void)   // the size the search ended for has gone: another one is searched like at the start
{
    if (!g_none_open) return;
    g_none_open = 0;
    lg("gvcache: 'no vectors' was said of another scene size, this one is searched\n");
    g_scan_act_us = g_scan_cpu_us = g_scan_t_status = 0;
    g_play_scans = 0; g_cam_only_scan = 0; g_sum_said &= ~2; g_sum_gaveup = "every decode of every candidate failed the canvas check";
    while (__atomic_exchange_n(&g_lock, 1u, __ATOMIC_ACQUIRE)) {}
    __atomic_store_n(&g_scan_done, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&g_mv_done, 0, __ATOMIC_RELEASE);
    if (g_scan_state == 1) { pm4_resume_abort(&R.rs); g_scan_state = 0; }
    if (g_mvsearch) pm4_resume_policy(&R.rs, PM4_RS_PIECES_MAX, GVS_SEARCH_GAP);
    __atomic_store_n(&g_lock, 0u, __ATOMIC_RELEASE);
    V.want_scan = 1; P.t_scan = 0;
}
// 1 = a target of w in pitch goes with the scene s (its size, its half, or a part of the same allocation)
static int scene_fits(const scene_t *s, uint32_t w, uint32_t pitch)
{
    uint32_t sw = s->kind == SCENE_SCALED ? s->w : g_dw;
    return scene_near(w, sw) || scene_near(2u * w, sw) || (s->kind == SCENE_SCALED ? pitch == s->pitch : pitch >= g_dw);
}
// the targets that do not go with the scene s (NULL: both) are dropped. Their memory stays readable with the last vectors
// of the old size in it, so nothing else would stop the canvas before its own check has failed
static void scene_drop(const scene_t *s)
{
    if (__atomic_load_n(&V.ok, __ATOMIC_ACQUIRE) && !(s && scene_fits(s, V.w, V.d.pitch))) {
        if (g_vn_trust_addr == V.addr) g_vn_trust_addr = 0;
        __atomic_store_n(&V.id, 0, __ATOMIC_RELEASE);
        __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
        __atomic_store_n(&V.ok, 0, __ATOMIC_RELEASE); V.seeded = 0; V.pinned = 0; V.id_miss = 0u; V.lost++;
        __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
        V.want_scan = 1;
    }
    if (__atomic_load_n(&Z.ok, __ATOMIC_ACQUIRE) && !(s && scene_fits(s, Z.w, Z.d.pitch))) {
        uint32_t zg = z_write_begin();
        __atomic_store_n(&Z.ok, 0, __ATOMIC_RELEASE); Z.seeded = 0;
        __atomic_store_n(&Z.id, 0, __ATOMIC_RELEASE);
        __atomic_store_n(&Z.want_scan, 1, __ATOMIC_RELEASE);
        z_write_end(zg);
    }
}
static void scene_moved_tick(uint64_t now)
{
    uint64_t t = __atomic_load_n(&g_scene_moved, __ATOMIC_ACQUIRE);
    if (!t || now - t < SCENE_MOVE_US) return;
    if (V.ok || Z.ok || g_scene.kind != SCENE_NONE)
        lg("GV SCENE the game was told another size: velocity %010llx and depth %010llx dropped, the search starts again\n",
           (unsigned long long)(V.ok ? V.addr : 0ull), (unsigned long long)(Z.ok ? Z.addr : 0ull));
    scene_drop(NULL);
    scene_clear_search();
    memset(&g_scene, 0, sizeof(g_scene)); memset(&g_scene_next, 0, sizeof(g_scene_next));
    __atomic_store_n(&g_scene_wh, 0u, __ATOMIC_RELEASE);
    g_scene_ask = 1;
    (void)__atomic_compare_exchange_n(&g_scene_moved, &t, 0ull, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE);   // told again: once more
}
static void scene_note(const pm4_frame_t *f)
{
    scene_t now;
    if (f->abort || g_scan_rs.result > 1 || f->draws < GVW_GAME_DRAWS) return;
    scene_read(f, g_dw, g_dh, &now);
    int first = g_scene.kind == SCENE_NONE, changed = scene_step(&g_scene, &g_scene_next, &now);
    const scene_t *s = &g_scene;
    __atomic_store_n(&g_scene_wh, s->kind == SCENE_SCALED ? s->w << 16 | s->h : 0u, __ATOMIC_RELEASE);
    if (!changed) return;
    g_scene_ask = 0;
    if (!first || s->kind != SCENE_FULL)
        lg("GV SCENE %ux%u in %ux%u, scan-out %ux%u: %s (scan %u, draws: depth %u, colour %u)\n", s->w, s->h, s->pitch,
           s->alloc_h, g_dw, g_dh, s->kind == SCENE_FULL ? "the scan-out size" :
           s->kind == SCENE_PART ? "part of full-size targets (DRS)" :
           s->kind == SCENE_SCALED ? "scaled, targets are searched at this size" :
           s->kind == SCENE_HALFW ? "half width (checkerboard), not supported: treated as the scan-out size" :
           "outside 1/2 .. 2 x the scan-out, not supported: treated as the scan-out size", P.scans, s->zn, s->cn);
    if (!first) { scene_clear_search(); scene_drop(s); }   // the targets of the old size are gone
    if (s->kind == SCENE_SCALED && g_mvfg && !g_gvwide_fg && !g_gvwc.diag && !g_mv_done)
        lg("GVM the scene is not at the scan-out size: the mv= pin does not apply, %s\n", pin_to_search()
           ? "gv_wide searches the velocity target" : "but the gmv_splat_w code slot is not staged: no velocity target");
}
static void zero_slow_end(void)   // the search was slowed down for want of candidates, and now there is one
{
    if (!g_zero_slow || g_mvc_n <= 0) return;
    g_zero_slow = 0; g_zero_cand_gp = 0;
    while (__atomic_exchange_n(&g_lock, 1u, __ATOMIC_ACQUIRE)) {}
    __atomic_store_n(&g_search_slow, 0, __ATOMIC_RELEASE);
    if (g_mvsearch && !g_scan_only) pm4_resume_policy(&R.rs, PM4_RS_PIECES_MAX, GVS_SEARCH_GAP);
    __atomic_store_n(&g_lock, 0u, __ATOMIC_RELEASE);
}
// ---- light walk (scan_heavy, see g_heavy) ----
// Players' reports say with one line how often a scan of this session was cut short: at the 1st, 4th, 16th .. one
static uint32_t g_cut[4], g_light_ok, g_light_n;   // IO thread: structure changed, no progress, piece limit, another end; light walks
static void cut_note(const pm4_frame_t *f)
{
    if (2u * f->draws < GVW_GAME_DRAWS) return;
    const uint32_t stick = __atomic_load_n(&g_stick_n, __ATOMIC_ACQUIRE);
    if (g_zfg && __atomic_load_n(&Z.ok, __ATOMIC_ACQUIRE) && ZP.ok && ZP.addr == Z.addr && !z_stale_now() && stick - g_stick_used >= GVS_PLAY_STICK) {
        g_play_scans++; g_stick_used = stick;
    }
    g_cut_all++;
    int r = g_scan_rs.result;
    if (!f->abort && r <= 1) return;
    g_cut[r == PM4_RS_CHANGED ? 0 : r == PM4_RS_STUCK ? 1 : r == PM4_RS_LIMIT ? 2 : 3]++;
    uint32_t n = g_cut[0] + g_cut[1] + g_cut[2] + g_cut[3];
    if ((n & (n - 1u)) || !(n & 0x55555555u)) return;
    lg("GVS CUT: %u of %u scans did not reach the end of the frame (changed %u, no progress %u, limit %u, other %u; last: %u draws seen, abort %d at dw %u); "
       "light walks %u, complete %u\n", n, g_cut_all, g_cut[0], g_cut[1], g_cut[2], g_cut[3], f->draws, f->abort, f->abort_at_dw, g_light_n, g_light_ok);
    gvw_note("CUT %u of %u scans (changed %u, no progress %u, limit %u, other %u), light walks %u, complete %u\n", n, g_cut_all, g_cut[0], g_cut[1],
             g_cut[2], g_cut[3], g_light_n, g_light_ok);
}
// after a normal scan: 1 = a light walk goes out in the pause before the next one
static int light_want(void)
{
    const pm4_frame_t *f = &g_scan;
    cut_note(f);
    if (!g_heavy || g_scan_state || !g_mvsearch || !g_gvwide_fg || g_scan_only || g_cam_only_scan || g_scan_done || g_probe_idle || g_scan_blocked) return 0;
    if (g_mvw_gaveup || __atomic_load_n(&g_mv_done, __ATOMIC_RELAXED) || __atomic_load_n(&g_search_locked, __ATOMIC_RELAXED)) return 0;
    if (V.ok && !v4_trial()) return 0;
    if (!f->abort && g_scan_rs.result <= 1) {
        if (f->draws < GVW_GAME_DRAWS || f->tables_read < 200u) return 0;   // a small frame, or all of it was seen (seen_tbl holds 256 tables)
    } else if (2u * f->draws < GVW_GAME_DRAWS) return 0;                   // cut short: the part that was seen says less than the frame has
    int other = 0;                                                               // a candidate the normal scans have found
    for (int k = 0; k < g_mvc_n; k++) {
        if (g_mvc[k].scan == P.scans) g_mvc[k].norm = 1;                         // one only a light walk has seen needs the next one too
        other |= !mvc_weak(&g_mvc[k]) && g_mvc[k].norm && !mvw_dead(g_mvc[k].base);
    }
    if (other) { g_light_miss = 0; return 0; }
    g_light_miss++;
    if (!g_light_on && gvc_has_v() && gvc_v_fmt() != 12u && g_light_miss < V4_CACHED) return 0;
    if (!g_light_on)
        lg("GVS the scan does not get through this frame (%u of its draws, %u tables): light walks of the whole frame between the scans\n",
           f->draws, f->tables_read);
    g_light_on++;
    g_light_scan = 1; g_scan_state = 1;
    return 1;
}
static void light_done(void)
{
    pm4_frame_t *f = &g_scan;
    const pm4_resume_t *rs = &g_scan_rs;
    P.scans++;
    g_light_n++; g_light_ok += !f->abort && rs->result <= 1;
    pm4_rank(f, g_dw, g_dh);
    lg("GVP light scan %u: %u dw, %u IBs, %u draws, %u dispatches, %u targets, %u pieces, walk %u us (tables %u: %u us), result %d, abort %d\n", P.scans,
       f->dwords, f->ibs, f->draws, f->dispatches, f->nrt, rs->pieces, f->us, f->tables_read, f->tables_us, rs->result, f->abort);
    slog_printf("LIGHT scan %u frame %u: %u IBs, %u draws, %u dispatches, %u targets, %u pieces, walk %u us, tables %u (%u us), four-channel targets %u, "
                "events %u, result %d, abort %d", P.scans, R.frames, f->ibs, f->draws, f->dispatches, f->nrt, rs->pieces, f->us, f->tables_read,
                f->tables_us, f->v4_nrt, f->nv4, rs->result, f->abort);
    walk_log(rs);
    if ((V.ok && !v4_trial()) || __atomic_load_n(&g_mv_done, __ATOMIC_RELAXED) || f->draws < GVW_GAME_DRAWS) return;
    if (!f->abort && rs->result <= 1) g_seen_whole++;
    taa_scan(f);
    v4_scan(f);
    mv_collect(f);
    zero_slow_end();
    if (g_mvc_n > 0) mvfg_pick();
}
static void probe_scan(void)
{
    late_report();
    pm4_frame_t *f = &g_scan;
    main_target_note(f);
    P.scans++;
    pm4_rank(f, g_dw, g_dh);
    write_scan_file(f, P.scans);
    uint32_t nz = 0;
    for (uint32_t i = 0; i < f->nrt; i++) nz += f->rt[i].d.depth != 0;
    lg("GVP scan %u: %u dw, %u submit calls, %u entries, %u IBs (%u unreadable), %u draws, %u dispatches, %u passes, "
       "%u targets (%u depth), decompress/copy draws %u, walk %u us, abort %d -> scan_%u.txt\n", P.scans, f->dwords, f->calls,
       f->entries, f->ibs, f->ib_unreadable, f->draws, f->dispatches, f->passes, f->nrt, nz, f->zdecomp, f->us, f->abort,
       P.scans % 8u);
    // where the walk time goes (NP11: ~280 ns per dword): memory checks and descriptor tables
    lg("GVP scan %u cost: walk %u us, %u memory checks, %u system queries (%u unmapped gaps cached), %u us inside the "
       "queries, descriptor tables %u us (%u read)\n", P.scans, f->us, f->mem_calls, f->mem_q, f->mem_gap, f->mem_us,
       f->tables_us, f->tables_read);
    walk_log(&g_scan_rs);
    {   // scan log: the frame, its submit calls (events per call in the scan's first piece), where the walk stopped
        char ev[160]; size_t o = 0;
        const pm4_resume_t *rs = &g_scan_rs;
        uint32_t nc = rs->npiece ? rs->ncall0 : (f->calls < PM4_CALL_LOG ? f->calls : PM4_CALL_LOG);
        const uint32_t *ce = rs->npiece ? rs->call_ev0 : f->call_ev;
        for (uint32_t c = 0; c < nc && o + 8u < sizeof(ev); c++) {
            uint32_t e1 = c + 1u < nc ? ce[c + 1u] : (rs->npiece ? rs->piece[0].ev1 : f->draws + f->dispatches);
            int k = snprintf(ev + o, sizeof(ev) - o, "%s%u", c ? " " : "", ce[c] == ~0u || e1 == ~0u ? 0u : e1 - ce[c]);
            if (k <= 0) break;
            o += (size_t)k;
        }
        ev[o < sizeof(ev) ? o : sizeof(ev) - 1u] = 0;
        slog_printf("SCAN %u frame %u: %u submit calls, %u entries, %u IBs (%u unreadable), %u draws, %u dispatches, "
                    "%u passes, %u targets, %u dw, abort %d at dw %u, bad packets %u, walk %u us, tables %u (%u us) | "
                    "events per call: %s", P.scans, R.frames, f->calls, f->entries, f->ibs, f->ib_unreadable, f->draws,
                    f->dispatches, f->passes, f->nrt, f->dwords, f->abort, f->abort_at_dw, f->badpkt, f->us,
                    f->tables_read, f->tables_us, ev);
    }
    if (f->badpkt)
        lg("GVP scan %u: %u malformed packets skipped (first header %08x at dw %u): only their IB level ended\n", P.scans,
           f->badpkt, f->bad_hdr, f->bad_at_dw);
    if (f->draws >= GVW_GAME_DRAWS) g_gvc_game_n++;   // a game frame (NP11: a 36-draw menu counted as one)
    if (f->draws >= GVW_GAME_DRAWS && !g_sum_t_game0) {
        g_sum_t_game0 = sceKernelGetProcessTime();   // SUMMARY
        if (!g_scan_only && g_mvsearch && !V.seeded && !g_scan_done && !g_mvw_gaveup && !g_none_wait && !(g_sum_said & 1)) vn_event(VN_SEARCH, 0, 0);   // notify
    }
    if (g_mvsearch && !(g_sum_said & 1) && !g_scan_done && f->draws >= GVW_GAME_DRAWS &&
        (g_scan_rs.result == PM4_RS_STUCK || g_scan_rs.result == PM4_RS_CHANGED))   // notify, once per session
        vn_event(g_scan_rs.result == PM4_RS_STUCK ? VN_WALK_STUCK : VN_WALK_CHANGED, 0, 0);
    // betafix G2: the hooks' own count of the same frame says whether the walker missed calls / entries; a frame
    // whose every call and entry was walked is a small frame (logo / menu / loading), not a miss
    int miss = g_sc_hcalls > f->calls || g_sc_hentries > f->entries;
    if (!g_scan_only && f->draws < 16u && P.retries < 4u && (miss || !P.small)) {
        P.retries++;
        if (miss)
            lg("GVP scan %u saw only %u draws in %u submit calls / %u entries of %u calls / %u entries at the hooks "
               "(%u calls > %u entries): the walker missed part of the frame; retrying on the next frame\n", P.scans,
               f->draws, f->calls, f->entries, g_sc_hcalls, g_sc_hentries, g_sc_hbig, (unsigned)PM4_MAX_ENTRY);
        else
            lg("GVP scan %u: small frame, %u draws in %u submit calls / %u entries, all walked (logo / menu / loading?); "
               "retrying on the next frame\n", P.scans, f->draws, f->calls, f->entries);
        g_scan_state = 1;
        return;
    }
    P.retries = 0;
    if (!g_scan_only) scan_small_note(f->draws, miss);
    if (gv_resumable_walk() && f->draws >= 16u) {
        if (g_scan_rs.result == PM4_RS_STUCK && !g_walk_stuck_capped &&
            !(g_zero_slow || __atomic_load_n(&g_search_slow, __ATOMIC_RELAXED))) {
            g_walk_stuck_ev = g_scan_rs.ev;
            if (g_walk_stuck_boost < 2u) g_walk_stuck_boost++;
        } else {
            g_walk_stuck_boost = 0;
            g_walk_stuck_ev = 0;
        }
    }
    if (g_gvscan && g_scan_rs.result == PM4_RS_STUCK) {   // work-notify: partial result is used
        uint32_t wms = g_last_scan_budget_us ? (g_last_scan_budget_us + 500u) / 1000u
                     : (g_scan_only ? GVS_WALK_MS : (g_cam_only_scan ? GVS_CAM_WALK_US / 1000u : GVS_SEARCH_WALK_US / 1000u));
        uint32_t nms = (g_walk_stuck_boost && !g_scan_only && !g_cam_only_scan && !g_walk_stuck_capped &&
                        !__atomic_load_n(&g_search_slow, __ATOMIC_RELAXED))
                     ? (stuck_esc_us(__atomic_load_n(&g_flip_dt_us, __ATOMIC_RELAXED), g_walk_stuck_boost) + 500u) / 1000u
                     : GVS_WALK_MS;
        lg("GVS scan %u stuck at %u ms per piece (the part of the cursor's submit call before it takes the budget): "
           "partial result, stuck-cursor piece budget %u ms\n", P.scans, wms, nms);
        gvw_note("SCAN walk stuck at %u ms per piece (call-anchored): partial result, stuck-cursor %u ms\n", wms, nms);
    }
    scene_note(f);
    if (f->draws >= GVW_GAME_DRAWS) { if (!f->abort && g_scan_rs.result <= 1) g_seen_whole++; else g_seen_cut++; }   // behind scene_note: it may clear the candidates
    if (pm4_own_old(f)) __atomic_store_n(&g_own_read, 1u, __ATOMIC_RELEASE);
    taa_scan(f);
    GE.taa_vel = g_taa_vel; GE.taa_hist = g_taa_hist; GE.taa_depth = g_taa_depth;   // EVPACK-b: this scan's pick for gvp_scan
    v4_scan(f);
    if (!g_mv_done && (g_mv || g_mvfg || g_gvwide)) mv_collect(f);
    if (!g_cam_only_scan || evp_wants_scan()) gvp_scan(f);   // motion pairs: velocity candidates + depth flags (evpack too)
    if ((uint32_t)g_mvc_n > g_sum_cmax) g_sum_cmax = (uint32_t)g_mvc_n;   // SUMMARY
    if (!g_scan_only && !g_probe_diag && !g_mv_done && f->draws >= GVW_GAME_DRAWS && !f->abort && g_scan_rs.result <= 1) {
        if (g_mvc_n == 0 && g_sum_cmax == 0 && !V.ok && !gvc_has_v()) {
            if (++g_zero_cand_scans == 3u && !(g_sum_said & 11))
                __atomic_or_fetch(&g_verdict_req, 2u, __ATOMIC_ACQ_REL);
            int gp_ok = !g_zfg || (__atomic_load_n(&Z.ok, __ATOMIC_ACQUIRE) && ((ZP.ok && ZP.addr == Z.addr) || z_noise(Z.addr)) && !z_stale_now());
            if (gp_ok) {
                if (++g_zero_cand_gp >= 3u && !__atomic_load_n(&g_search_slow, __ATOMIC_RELAXED))
                    __atomic_or_fetch(&g_verdict_req, 8u, __ATOMIC_ACQ_REL);
            } else {
                g_zero_cand_gp = 0;
            }
        } else {
            g_zero_cand_scans = 0;
            g_zero_cand_gp = 0;
        }
    }
    zero_slow_end();
    if (g_gvwide) mvw_scan_log(f);
    if (g_gv_neo > 0) gv_prodiag_scan_log(f);
    if (!g_cam_only_scan && f->draws >= GVW_GAME_DRAWS) {   // profile: gameplay seen; candidate targets (16_16 / full-size depth) to sample
        prof_game_frame(f->draws);
        for (uint32_t i = 0; i < f->nrt; i++) {
            const pm4_rt_t *r = &f->rt[i];
            if (!((r->d.depth && r->w >= 640u) || (!r->d.depth && r->d.fmt == 5u && r->w >= 480u))) continue;
            char d[112];
            snprintf(d, sizeof(d), "%s %s %ux%u pitch %u allocH %u tile %u bpp %u draws %u flags %04x score %d",
                     pm4_fmt_name(r->d.depth, r->d.fmt), pm4_num_name(r->d.num), r->w, r->h, r->d.pitch, r->d.alloc_h,
                     r->d.tile, r->bpp, r->draws, r->flags, r->score);
            prof_target(r->base, r->size, d);
        }
    }
    if (!g_mv_done && g_mvfg) {
        mvfg_pick();
        if (g_mv_npin > 0 && !g_mv_pin_hint && !scene_scaled()) {
            int pin_seen = 0;
            for (int p = 0; p < g_mv_npin && !pin_seen; p++)
                for (int k = 0; k < g_mvc_n; k++)
                    if (g_mvc[k].base == g_mv_pin[p]) { pin_seen = 1; break; }
            if (pin_seen) g_pin_absent_scans = 0;
            else if (!f->abort && g_scan_rs.result <= 1 && f->draws >= GVW_GAME_DRAWS) g_pin_absent_scans++;
            if (!V.ok) {
                if (!f->abort && g_scan_rs.result <= 1 && f->draws >= GVW_GAME_DRAWS && !pin_seen && !g_gvwide_fg &&
                    g_pin_absent_scans >= GVS_PIN_ABSENT_MAX) {
                    uint64_t p0 = g_mv_pin[0];
                    g_mv_npin = 0; g_mv_pin_hint = 0; g_pin_absent_scans = 0;
                    if (pin_to_search()) {
                        lg("GVM mv= pin %010llx absent in complete game scan %u (%u draws, %d 16_16 cands): falling back to gv_wide\n",
                           (unsigned long long)p0, P.scans, f->draws, g_mvc_n);
                    } else {
                        lg("GVM mv= pin %010llx absent in complete game scan %u (%u draws, %d 16_16 cands): gmv_splat_w code slot not staged, falling back to standard search without gv_wide\n",
                           (unsigned long long)p0, P.scans, f->draws, g_mvc_n);
                    }
                    for (int k = 0; k < g_mvc_n; k++) g_mvc[k].score = mv_score(&g_mvc[k]);
                    if (g_gvwide) mvw_scan_log(f);
    if (g_gv_neo > 0) gv_prodiag_scan_log(f);
                    mvfg_pick();
                } else {
                    lg("GVM mv= pin %010llx not active after scan %u (%s, %u draws, dw %u, pin_seen %d, 16_16 cands %d)\n",
                       (unsigned long long)g_mv_pin[0], P.scans,
                       (f->abort || g_scan_rs.result > 1) ? "walk aborted" : (f->draws < GVW_GAME_DRAWS ? "menu/short" : "no match"),
                       f->draws, f->dwords, pin_seen, g_mvc_n);
                }
            } else if (!pin_seen && !f->abort && g_scan_rs.result <= 1 && f->draws >= GVW_GAME_DRAWS) {
                lg("GVM mv= pin %010llx absent in complete game scan %u (%u draws); picked %010llx instead\n",
                   (unsigned long long)g_mv_pin[0], P.scans, f->draws, (unsigned long long)V.addr);
            }
        }
    }
    for (uint32_t i = 0; i < f->nrt; i++) {
        const pm4_rt_t *z = &f->rt[i];
        if (!z->d.depth) continue;
        uint32_t tt = 0, tp = 0;
        int tok = pm4_rt_game_tsharp(z, &tt, &tp);
        lg("GVP depth %2u: %010llx %s %ux%u pitch %u allocH %u tile %u (game T#: %s%u/%u) | draws %u zdraws %u | ZFUNC "
           "never %u less %u eq %u lequal %u greater %u neq %u gequal %u always %u | %s%s%s%s%s%s| decompress %u | "
           "sampled ps %u cs %u first@%u | ord %u score %d\n", i, (unsigned long long)z->base, pm4_fmt_name(1, z->d.fmt), z->w,
           z->h, z->d.pitch, z->d.alloc_h, z->d.tile, tok ? "" : "none ", tt, tp, z->draws, z->zdraws, z->zfunc[0], z->zfunc[1],
           z->zfunc[2], z->zfunc[3], z->zfunc[4], z->zfunc[5], z->zfunc[6], z->zfunc[7],
           (z->flags & PM4RT_COMPRESSED) ? "HTILE " : "", (z->flags & PM4RT_SAMPLED) ? "SAMPLED " : "",
           (z->flags & PM4RT_ALIASED) ? "ALIASED " : "", (z->flags & PM4RT_ZCLEAR) ? "ZCLEAR " : "",
           (z->flags & PM4RT_MSAA) ? "MSAA " : "", (z->flags & PM4RT_DISPLAY) ? "DISPLAY " : "", z->decomp,
           z->samp_ps, z->samp_cs, z->samp_draw, z->ordinal, z->score);
    }
    // Identity of the current depth target: judged once per complete game scan, before any choice of a replacement
    // (review: counted only on some paths, so a frame whose pick had no z-tested draw, or one that preferred a target
    // the canvas cannot read, kept the old address for as long as its memory stayed mapped). The same address with the
    // same size and format: present. The same address with another size or format: a different surface, dropped at
    // once (the canvas would read the new resource by the old descriptor). Absent: two complete scans in a row.
    gvz_check_identity(f, !f->abort && g_scan_rs.result <= 1 && f->draws >= GVW_GAME_DRAWS);
    int bz = z_pick(f);   // depthfix: TAA-read depth first, then the geometry pass / score
    z_look_scan(f);
    if (z_noise(Z.addr) && (g_zlook[1].addr || (!f->abort && g_scan_rs.result <= 1 && f->draws >= GVW_GAME_DRAWS)))
        __atomic_store_n(&g_zst_on, 0, __ATOMIC_RELEASE);   // ZNOISE: the looks have a copy, or this frame has none (they ask again)
    if (bz < 0) {
        if (!f->abort && g_scan_rs.result <= 1 && f->draws >= GVW_GAME_DRAWS) { g_zsw_addr = 0; g_zsw_n = 0; g_zsw_gen = 0; }
        lg("GVP: no depth target in this frame (menu / loading?)\n");
        if (g_camcb) {
            if (f->draws >= GVW_GAME_DRAWS) (void)gvcam_ensure_mem();
            if (!GCAM.off) gvcam_scan(f, P.scans);
        }
        if (g_cam_only_scan && f->draws >= GVW_GAME_DRAWS && !f->abort && g_scan_rs.result <= 1) {
            if (GCAM.ncand == 0 && f->ncam_cb == 0) g_cam_only_zero++;
            else g_cam_only_zero = 0;
        }
        return;
    }
    const pm4_rt_t *z = &f->rt[bz];
    S.depth_ok = !(z->flags & PM4RT_MSAA) && (z->d.fmt == 3 || z->d.fmt == 2 || z->d.fmt == 1);
    S.zd = z->d; S.zcap = z->d; S.zaddr = z->base; S.zw = z->w; S.zh = z->h;
    uint32_t tt, tp;
    if (pm4_rt_game_tsharp(z, &tt, &tp)) { S.zcap.tile = tt; S.zcap.pitch = tp; }
    // reversed Z: decided per address with confidence (z_rev_of); a frame that wrote the target only with ALWAYS /
    // EQUAL / NEVER (NP11 menu: one draw, ALWAYS) does not tell: what is known for this address (ZR, cache, gvcache)
    S.zrev = z_rev_of(z);
    S.cfg.vel_on = 0; S.cfg.apply = S.cfg.warp = 0;
    S.cfg.depth_on = S.depth_ok; S.cfg.zd = S.zd; S.cfg.zcap = S.zcap; S.cfg.zaddr = S.zaddr; S.cfg.zw = S.zw; S.cfg.zh = S.zh;
    S.cfg.zrev = S.zrev; S.cfg.zord = z->ordinal;
    cfg_publish(&S.cfg);
    if (g_zfg && !z_evidence(z)) {
        if (!f->abort && g_scan_rs.result <= 1 && f->draws >= GVW_GAME_DRAWS) { g_zsw_addr = 0; g_zsw_n = 0; g_zsw_gen = 0; }
        // depthfix: no z-tested draw on the target in this frame (menu / loading clear or copy): it is not taken and does
        // not replace the current target (wave5 CUSA13323: armed every 2 s in the menu, dropped by the canvas 1 s later,
        // 24 times; 15203f8000 'always 1' replaced the seeded 1504a08000 at 7.77 s)
        lg("GVZ depth target %010llx not taken: no z-tested draw in this frame (clear / copy only: menu or loading)%s\n",
           (unsigned long long)z->base, __atomic_load_n(&Z.ok, __ATOMIC_RELAXED) ? "; the current target stays" : "");
    } else if (g_zfg) {
        int ok = S.depth_ok && !(z->flags & PM4RT_MSAA);
        const int by_name = zv_name(&Z.d, Z.w, Z.h) && zv_name(&z->d, z->w, z->h);
        int same_alloc = __atomic_load_n(&Z.ok, __ATOMIC_RELAXED) && (Z.addr == z->base || by_name) && Z.d.fmt == S.zcap.fmt &&
                         Z.d.pitch == S.zcap.pitch && Z.d.tile == S.zcap.tile && Z.zrev == S.zrev;
        int same = same_alloc && Z.w == z->w && Z.h == z->h;
        // zkeep: a working depth target is not replaced on the word of one scan. beta9 logs: CUSA13323 swapped the
        // 1920x1080 target for a 960x540 one seen in a 36-draw frame (canvas: z_size, checks idle for the rest of the
        // session); CUSA00207 changed between three targets (one a 2048x2048 shadow map) 26 times in 4 minutes, each
        // pick made from a partial walk, so egomo never started. Rules: only a complete walk of a game frame may
        // replace it; a target the canvas cannot use (not 1920x1080) never replaces one it can; and while the current
        // target is still z-tested in the frame (or was proven by the canvas) two complete scans in a row must agree.
        int zfull = !f->abort && g_scan_rs.result <= 1 && f->draws >= GVW_GAME_DRAWS;
        uint32_t zg_cur = __atomic_load_n(&Z.gen, __ATOMIC_ACQUIRE);
        int cur_ok = !(zg_cur & 1u) && __atomic_load_n(&Z.ok, __ATOMIC_ACQUIRE);
        int new_use = ok && z_drs_usable_wh(z->w, z->h, S.zcap.fmt);
        int cur_use = cur_ok && z_drs_usable_wh(Z.w, Z.h, Z.d.fmt);
        const char *zkeep = NULL;
        if (same) { g_zsw_addr = 0; g_zsw_n = 0; g_zsw_gen = zg_cur; Z.id_miss = 0u; }
        else if (Z.drs_n && z->base == Z.addr && (cur_ok || z->w != Z.drs_w || z->h != Z.drs_h)) {
            // DRS, the size is not settled: gvz_check_identity decides while the target is there; after it dropped the
            // target, the address is taken again once two scans in a row show the same size
            if (!cur_ok) { Z.drs_w = z->w; Z.drs_h = z->h; }
            g_zsw_addr = 0; g_zsw_n = 0;
            zkeep = "its size changes from scan to scan (DRS)";
        } else if (cur_ok && !pm4_picture(Z.w, Z.h) && pm4_picture(z->w, z->h)) {   // what is there is no picture's depth (a shadow map): the first one that is takes its place
            g_zsw_addr = 0; g_zsw_n = 0;
        } else if (cur_use || (cur_ok && !new_use)) {
            int cur_here = 0;
            for (uint32_t i = 0; i < f->nrt; i++)
                cur_here |= f->rt[i].d.depth && f->rt[i].base == Z.addr && z_tested(&f->rt[i]) > 0u;
            if (cur_here) Z.id_miss = 0u;
            if (!zfull) zkeep = "seen in a partial or small scan";
            else if (cur_use && !new_use) { g_zsw_addr = 0; g_zsw_n = 0; zkeep = "not 1920x1080 (the canvas cannot read it)"; }
            else if (cur_here || (ZP.ok && ZP.addr == Z.addr)) {
                if (g_zsw_addr != z->base || g_zsw_gen != zg_cur) { g_zsw_addr = z->base; g_zsw_gen = zg_cur; g_zsw_n = 1u; }
                else g_zsw_n++;
                if (g_zsw_n < 2u) zkeep = "the first complete scan that prefers it (two in a row replace a working target)";
            }
        } else if (!zfull && !new_use && (ZP.ok && ZP.w == 1920u && ZP.h == 1080u)) {
            zkeep = "not 1920x1080, seen in a partial or small scan";
        }
        if (zkeep) {
            lg("GVZ depth target %010llx %ux%u not taken: %s%s (scan %u: %u draws, abort %d, walk result %d)\n",
               (unsigned long long)z->base, z->w, z->h, zkeep, cur_ok ? "; the current target stays" : "", P.scans, f->draws,
               (int)f->abort, (int)g_scan_rs.result);
            __atomic_store_n(&Z.want_scan, 0, __ATOMIC_RELEASE);
        } else {
        if (!same) {
            g_zsw_addr = 0; g_zsw_n = 0; g_zsw_gen = 0;
            z_noise_leave(z->base);
            uint32_t zg = z_write_begin();
            Z.d = S.zcap; Z.addr = z->base; Z.w = z->w; Z.h = z->h; Z.zrev = S.zrev; Z.seeded = 0; Z.id_miss = 0u;
            Z.drs_w = 0u; Z.drs_h = 0u; Z.drs_n = 0u;
            Z.mem_addr = 0; Z.mem_frames = 0; Z.mem_good = 0;
            __atomic_store_n(&Z.id, 0, __ATOMIC_RELEASE);
            __atomic_store_n(&Z.ok, ok, __ATOMIC_RELEASE);
            z_write_end(zg);
            Z.found++;
            if (g_zero_slow && ok && z->base != g_zero_slow_z) {
                g_zero_slow = 0; g_zero_cand_gp = 0;
                g_walk_stuck_boost = 0; g_walk_stuck_ev = 0;
                while (__atomic_exchange_n(&g_lock, 1u, __ATOMIC_ACQUIRE)) {}
                __atomic_store_n(&g_search_slow, 0, __ATOMIC_RELEASE);
                if (g_mvsearch && !g_scan_only) pm4_resume_policy(&R.rs, PM4_RS_PIECES_MAX, GVS_SEARCH_GAP);
                __atomic_store_n(&g_lock, 0u, __ATOMIC_RELEASE);
            }
        }
        __atomic_store_n(&Z.want_scan, 0, __ATOMIC_RELEASE);
        lg("GVZ depth target %s: %010llx %s %ux%u pitch %u tile %u, %s Z, ok %d (found %u, lost %u)\n",
           same ? "confirmed" : "cached", (unsigned long long)z->base, pm4_fmt_name(1, z->d.fmt), z->w, z->h,
           S.zcap.pitch, S.zcap.tile, S.zrev ? "reversed" : "normal", Z.ok, Z.found, Z.lost);
        }
    }
    lg("GVP depth target: #%d %s %ux%u pitch %u tile %u (capture T#: pitch %u tile %u), ordinal %u, %s Z%s%s\n", bz,
       pm4_fmt_name(1, z->d.fmt), z->w, z->h, z->d.pitch, z->d.tile, S.zcap.pitch, S.zcap.tile, z->ordinal,
       S.zrev ? "reversed" : "normal", S.depth_ok ? "" : " (format / MSAA not capturable)",
       (z->flags & PM4RT_COMPRESSED) && !z->decomp ? " (HTILE on, no decompress pass seen: values may be stale where compressed)" : "");
    if (g_camcb) {
        if (f->draws >= GVW_GAME_DRAWS) (void)gvcam_ensure_mem();
        if (!GCAM.off) gvcam_scan(f, P.scans);
    }
    if (g_cam_only_scan && f->draws >= GVW_GAME_DRAWS && !f->abort && g_scan_rs.result <= 1) {
        if (GCAM.ncand == 0 && f->ncam_cb == 0) g_cam_only_zero++;
        else g_cam_only_zero = 0;
    }
}

static double pd_ms(uint64_t ticks)
{
    double r = g_pd_rate ? (double)g_pd_rate : (g_gpu_rate > 0 ? g_gpu_rate / 1000.0 : 0.0);
    return r > 0 ? (double)ticks / r : -1.0;
}

static void pd_write(const char *name, const uint8_t *src, uint32_t bytes)
{
    char path[128];
    snprintf(path, sizeof(path), PD_DIR "/%s", name);
    FILE *o = fopen(path, "wb");
    if (!o) { lg("GVP dump: cannot write %s\n", path); return; }
    fwrite(src, 1, bytes, o);
    fclose(o);
}

static void probe_drain(uint64_t now)
{
    for (int s = 0; s < PD_SLOTS; s++) {
        pd_slot_t *d = &g_pd[s];
        if (__atomic_load_n(&d->st, __ATOMIC_ACQUIRE) != 3) continue;
        volatile uint64_t *ts = (volatile uint64_t *)GVO(GVO_PD + (uint32_t)s * 32u);
        int zd = d->zk < 0 || ((int32_t)((uint32_t)clbl(d->zk)[1] - d->zfs) >= 0 && ts[1]);
        int cd = d->ck < 0 || ((int32_t)((uint32_t)clbl(d->ck)[1] - d->cfs) >= 0 && ts[3]);
        volatile uint64_t *tb = (volatile uint64_t *)GVO(GVO_PD_B + (uint32_t)s * 16u);
        int bd = !g_mv || d->bk < 0 || ((int32_t)((uint32_t)clbl(d->bk)[1] - d->bfs) >= 0 && tb[1]);
        if (!(zd && cd && bd) && d->cpu_t && now - d->cpu_t < 1000000u) continue;
        __atomic_store_n(&d->st, 4, __ATOMIC_RELEASE);
        char zn[64] = "-", cn[64] = "-", bn[64] = "-";
        uint8_t *slot = g_pdr + (uint32_t)s * PD_SLOT_SZ;
        double gz = -1, gc = -1, gb = -1;
        if (d->zk >= 0 && zd) {
            if (g_mv) {
                snprintf(zn, sizeof(zn), "%s_r%u_f%u_mvA_480x270_raw16x2.bin", g_title, P.run, d->idx);
                pd_write(zn, slot, CELLS_W * CELLS_H * 4);
            } else {
                snprintf(zn, sizeof(zn), "%s_r%u_f%u_depth_480x270_f32x2.bin", g_title, P.run, d->idx);
                pd_write(zn, slot, CELLS_W * CELLS_H * 8);
            }
            if (ts[1] > ts[0]) { P.gz_ticks += ts[1] - ts[0]; P.gz_n++; gz = pd_ms(ts[1] - ts[0]); }
            P.zok++;
        }
        if (g_mv && d->bk >= 0 && bd) {
            snprintf(bn, sizeof(bn), "%s_r%u_f%u_mvB_480x270_raw16x2.bin", g_title, P.run, d->idx);
            pd_write(bn, slot + PD_MV_B, CELLS_W * CELLS_H * 4);
            if (tb[1] > tb[0]) { P.gb_ticks += tb[1] - tb[0]; P.gb_n++; gb = pd_ms(tb[1] - tb[0]); }
            P.bok++;
        }
        if (d->ck >= 0 && cd) {
            snprintf(cn, sizeof(cn), "%s_r%u_f%u_color_480x270_rgba8.bin", g_title, P.run, d->idx);
            pd_write(cn, slot + PD_C_OFF, CELLS_W * CELLS_H * 4);
            if (ts[3] > ts[2]) { P.gc_ticks += ts[3] - ts[2]; P.gc_n++; gc = pd_ms(ts[3] - ts[2]); }
        }
        P.walk_sum += d->walk_us; P.walk_n++; if (d->walk_us > P.walk_max) P.walk_max = d->walk_us;
        FILE *o = fopen(P.meta, "a");
        if (o && g_mv) {
            fprintf(o, "frame %u gvframe %u mvA %s %s addr %010llx %ux%u ord_seen %u rewritten %u | mvB %s addr %010llx | "
                       "colour %s idx %u addr %010llx | walk_us %u dw %u calls %u draws %u | gpu_ms a %.3f b %.3f colour %.3f\n",
                    d->idx, d->frame, pdz_name(d->zhow), zn, (unsigned long long)d->zaddr, d->zw, d->zh, d->zord_seen,
                    d->rewritten, bn, (unsigned long long)d->baddr, cn, d->cidx, (unsigned long long)d->caddr, d->walk_us,
                    d->dwords, d->calls, d->draws, gz, gb, gc);
            fclose(o);
        } else if (o) {
            fprintf(o, "frame %u gvframe %u depth %s %s addr %010llx %ux%u ord_seen %u rewritten %u | colour %s idx %u addr %010llx | "
                       "walk_us %u dw %u calls %u draws %u | gpu_ms depth %.3f colour %.3f\n", d->idx, d->frame, pdz_name(d->zhow),
                    zn, (unsigned long long)d->zaddr, d->zw, d->zh, d->zord_seen, d->rewritten, cn, d->cidx,
                    (unsigned long long)d->caddr, d->walk_us, d->dwords, d->calls, d->draws, gz, gc);
            fclose(o);
        }
        lg("GVP dump frame %u: %s %s%s%s, colour %s, walk %u us, GPU %.3f + %.3f ms\n", d->idx, g_mv ? "mvA" : "depth",
           pdz_name(d->zhow), d->zk >= 0 && !zd ? " (TIMEOUT)" : "",
           !g_mv ? "" : d->bk < 0 ? ", mvB none" : bd ? ", mvB ok" : ", mvB TIMEOUT",
           d->ck >= 0 ? (cd ? "ok" : "TIMEOUT") : "none", d->walk_us, gz, gc);
        P.written++;
        __atomic_store_n(&d->st, 0, __ATOMIC_RELEASE);
    }
}

static void probe_start_dump(uint64_t now)
{
    if (P.active) { lg("GVP dump already running\n"); return; }
    if (!S.cfg.depth_on) { lg("GVP dump: no depth target yet (wait for the 'GVP depth target' line, then trigger again)\n"); return; }
    if (g_mv) {
        mv_pick();
        if (!MVD.n) { lg("GVP dump: mv mode, no 16_16 candidate seen yet (wait for 'GVP mv cand' lines, then trigger again)\n"); return; }
    }
    if (!probe_mem()) return;
    sceKernelMkdir(PD_DIR, 0777);
    for (P.run = 1; P.run < 1000; P.run++) {     // first free run number for this title
        snprintf(P.meta, sizeof(P.meta), PD_DIR "/%s_r%u_meta.txt", g_title, P.run);
        int fd = sceKernelOpen(P.meta, 0, 0);
        if (fd < 0) break;
        sceKernelClose(fd);
    }
    FILE *o = fopen(P.meta, "w");
    if (o) {
        const gv_cfg_t *c = &S.cfg;
        fprintf(o, "probe 1 title %s ver %s run %u grid 480x270 cell 4x4 of %ux%u\n", g_title, g_appver, P.run, g_dw, g_dh);
        fprintf(o, "depth fmt %s pitch %u allocH %u tile %u capture_pitch %u capture_tile %u w %u h %u ordinal %u zrev %u\n",
                pm4_fmt_name(1, c->zd.fmt), c->zd.pitch, c->zd.alloc_h, c->zd.tile, c->zcap.pitch, c->zcap.tile, c->zw, c->zh,
                c->zord, (unsigned)c->zrev);
        fprintf(o, "colour dfmt %u pitch %u tile %u (8_8_8_8 UNORM centre sample, byte 0 = channel x)\n", g_pd_dfmt, g_pd_dpitch,
                g_pd_dtile);
        for (int i = 0; g_mv && i < MVD.n; i++) {
            const mv_cand_t *m = &MVD.c[i];
            fprintf(o, "mv %c addr %010llx fmt 16_16 num %s decode %s pitch %u allocH %u tile %u capture_pitch %u capture_tile %u "
                       "capture_tsharp %s w %u h %u ordinal %u draws %u zdraws %u slots %03x flags %04x samp %u/%u score %d "
                       "file raw16x2 (dword per cell: bits 0-15 channel x, 16-31 channel y, centre sample (2,2) of each 4x4 cell)\n",
                    'A' + i, (unsigned long long)m->base, pm4_num_name(m->d.num), mv_decode(m->d.num), m->d.pitch, m->d.alloc_h,
                    m->d.tile, m->cap.pitch, m->cap.tile, m->tok ? "game" : "CB", m->w, m->h, m->ord, m->draws, m->zdraws,
                    m->slots, m->flags, m->samp_ps, m->samp_cs, m->score);
        }
        fclose(o);
    }
    memset((void *)&P.gz_ticks, 0, sizeof(uint64_t) * 2);
    P.gz_n = P.gc_n = P.walk_sum = P.walk_max = P.walk_n = P.zok = P.written = 0;
    P.gb_ticks = 0; P.gb_n = P.bok = 0;
    P.ringfull0 = g_pd_ringfull;
    g_pd_claimed = 0;
    P.t_dump0 = now;
    P.active = 1;
    __atomic_store_n(&g_pd_want, PD_FRAMES, __ATOMIC_RELEASE);
    lg("GVP dump run %u started: %u frames -> %s\n", P.run, PD_FRAMES, P.meta);
}

// pause before the next scan while the target is missing: 1 s (2 s after a dropped target, max 4 s) in SEARCH mode;
// otherwise 2 s (10 s after a dropped target), doubling after ZFG_EMPTY_FAST empty scans, at most ZFG_EMPTY_MAX_US
// zuse: the depth target is found for the scanner only when the frame generator can read it (see z_usable)
static int z_have(void)
{
    if (!__atomic_load_n(&Z.ok, __ATOMIC_RELAXED)) return 0;
    if (!g_zfg) return 1;
    return z_size_usable(Z.w, Z.h) && (Z.d.fmt >= 1u && Z.d.fmt <= 3u);
}
static uint64_t probe_pause_us(int want)
{
    int fast_search = g_mvsearch && !g_scan_only && !g_cam_only_scan &&
                      !__atomic_load_n(&g_mv_done, __ATOMIC_RELAXED) &&
                      !__atomic_load_n(&g_search_slow, __ATOMIC_RELAXED) &&
                      !__atomic_load_n(&g_search_locked, __ATOMIC_RELAXED);
    uint64_t every = fast_search ? (want ? GVS_SEARCH_RESCAN_US : GVS_SEARCH_BASE_US)
                                 : (want ? ZFG_RESCAN_US : 2000000u);
    if (P.empty <= ZFG_EMPTY_FAST) return every;
    uint32_t k = P.empty - ZFG_EMPTY_FAST;
    if (k < 8u) every <<= k;
    if (fast_search) return every < GVS_SEARCH_EMPTY_MAX && k < 8u ? every : GVS_SEARCH_EMPTY_MAX;
    if (g_scan_only) return every < GV_SCAN_ONLY_MAX_GAP && k < 8u ? every : GV_SCAN_ONLY_MAX_GAP;
    if (g_gvscan) return every < GVS_EMPTY_MAX_US && k < 8u ? every : GVS_EMPTY_MAX_US;   // scan2: up to 40 s
    return every < ZFG_EMPTY_MAX_US && k < 8u ? every : ZFG_EMPTY_MAX_US;
}

static void probe_tick(void)
{
    uint64_t now = sceKernelGetProcessTime();
#if GV_FIT
    mvinv_tick();   // the canvas check failed a target generation: dropped here (V has one writer)
#endif
    if (g_gvwide_fg && mvw_all_banned_retry_tick() && g_mvc_n > 0) mvfg_pick();
    // gv_wide: a failed decode moves to the next one of the same candidate at once (the candidates of earlier scans are
    // kept), not at the next scan (up to 10 s later)
    if (g_gvwide_fg && g_scan_state != 2 && (__atomic_load_n(&g_mvw_next_req, __ATOMIC_ACQUIRE) || g_mvw_repick)) {
        g_mvw_repick = 0;
        mvfg_pick();
    }
#if GV_FIT
    if (g_gvwide_fg && g_scan_state != 2) gvf_tick();   // gvfit: the canvas' shadow frame (may switch the decode)
#endif
#if GV_VPROBE
    if (g_scan_state != 2) vp_tick();   // the scan that is read next may change the candidates
#endif
    if (!P.t_stat) { P.t_stat = now; P.t_trig = now; }
    if (g_scan_state == 2 && g_light_scan) { g_scan_state = 0; g_light_scan = 0; light_done(); }
    if (g_scan_state == 2) {
        g_scan_state = 0; probe_scan();
        if (g_scan_state == 0 && !g_probe_diag) {   // a complete scan (not a walker retry): count it if it found nothing
            if ((g_scan_only && g_gvc_game_n > 0) ||
                (z_have() && (!g_mvfg || (V.ok && !v4_trial()) || g_mvw_gaveup || g_mv_done))) P.empty = 0;
            else if (z_have() && g_mvfg && g_mvfg_only_banned) {}   // the target is known, only banned for now
            else if (P.empty < 64u) {
                P.empty++;
                int want = __atomic_load_n(&Z.want_scan, __ATOMIC_ACQUIRE) ||
                           (g_mvfg && !__atomic_load_n(&g_mv_done, __ATOMIC_RELAXED) && V.want_scan);
                if (P.empty > ZFG_EMPTY_FAST && P.empty <= ZFG_EMPTY_FAST + 3u)   // while the pause grows
                    lg("GVP no %s target in %u scans: next scan in %u s\n", !Z.ok ? "depth" : "velocity", P.empty,
                       (unsigned)(probe_pause_us(want) / 1000000u));
            }
        }
        (void)light_want();
    }
    if (g_scan_only == 1 && g_scan_state == 0) {
        uint64_t walk_us = __atomic_load_n(&g_scan_walk_us, __ATOMIC_RELAXED);
        int wall_cap = g_scan_only_t0 && now >= g_scan_only_t0 && now - g_scan_only_t0 >= GV_SCAN_ONLY_MAX_US;
        if (g_gvc_game_n >= GV_SCAN_ONLY_GAMES || wall_cap || walk_us >= GV_SCAN_ONLY_MAX_CPU) {
            g_sum_said |= 2;
            g_scan_done = 1;
            g_scan_only = 2;
            lg("GVS scan-only done: %u game scans (%u total), %u 16_16 candidates, walk CPU %.2f s, 0 bytes DirectMemory -> stopped\n",
               g_gvc_game_n, P.scans, g_sum_cmax, (double)walk_us / 1e6);
            gvw_note("SUMMARY %s SCAN-ONLY DONE: %u game scans (%u total), depth %s, 16_16 seen %u, 0 bytes DirectMemory\n",
                     g_title, g_gvc_game_n, P.scans, Z.ok ? "yes" : "no", g_sum_cmax);
        }
    }
    // gv_scan: no scans while main gates them (FG inert / off, canvas stopped) or after the search gave up
    if (!P.active && !__atomic_load_n(&g_search_locked, __ATOMIC_RELAXED) && g_scan_state == 0 &&
        (g_probe_diag || (!g_probe_idle && !g_scan_done && !(g_gvscan && g_scan_blocked)))) {
        // diagnostics: a table every 10 s. depth_fg alone: scan until a target is found (every 2 s, then the doubling
        // pause of probe_pause_us), then only on request (invalid depth, at most every 10 s) or every 120 s (one full
        // walk of a frame, ~7-10 ms CPU). mv_fg: the same until the velocity target is cached too
        int want = __atomic_load_n(&Z.want_scan, __ATOMIC_ACQUIRE) || z_stale_now() || v_stale_now() ||
                   (g_mvfg && !__atomic_load_n(&g_mv_done, __ATOMIC_RELAXED) && V.want_scan);
        const int half = v_half();
        if (half) want = 1;
        int v_unconf_want = g_mvfg && (V.want_scan || half) && !__atomic_load_n(&V.id, __ATOMIC_ACQUIRE);
        int cam_need = g_zfg_cam && g_camcb && !GCAM.off && !GCAM.stuck && !GCAM.trusted_any &&
                       !__atomic_load_n(&GCAM.done, __ATOMIC_ACQUIRE) && (!GCAM.scans_seen || !GCAM.ncand);
        uint64_t every = g_scan_only ? probe_pause_us(0) : g_probe_diag ? PD_TABLE_US
                       : (g_cam_only_scan || cam_need) ? GVS_CAM_ONLY_US
                       : (!z_have() || z_stale_now() || v_stale_now() ||
                          (g_mvfg && (!V.ok || v_unconf_want || v4_trial()) && !g_mvw_gaveup && !__atomic_load_n(&g_mv_done, __ATOMIC_RELAXED)))
                       ? probe_pause_us(want) : ZFG_REFRESH_US;
        if (g_cam_only_scan && g_camcb && GCAM.scans_seen >= 2u && GCAM.ncand >= 4) every = ZFG_RESCAN_US;
        uint64_t small_pause = g_scan_only || g_probe_diag ? 0u : scan_small_pause_us(P.small);
        if (every < small_pause) every = small_pause;
        if (!P.t_scan || now - P.t_scan > every) { P.t_scan = now; g_light_scan = 0; g_scan_state = 1; }
    }
    if (!__atomic_load_n(&g_search_locked, __ATOMIC_RELAXED) && now - P.t_stat > 4000000u) {
        P.t_stat = now;
        uint32_t fr = __atomic_exchange_n(&g_ps_frames, 0u, __ATOMIC_RELAXED), c[5], w[5];
        for (int k = 0; k < 5; k++) { c[k] = __atomic_exchange_n(&g_ps_calls[k], 0u, __ATOMIC_RELAXED); w[k] = __atomic_exchange_n(&g_ps_dw[k], 0u, __ATOMIC_RELAXED); }
        double nf = fr ? (double)fr : 1.0;
        lg("GVP submits per frame (%u flips in 4 s): Submit %.2f (%.0f dw) | ForWorkload %.2f (%.0f dw) | SubmitAndFlip %.2f "
           "(%.0f dw) | SubmitAndFlipForWorkload %.2f (%.0f dw) | VideoOutSubmitFlip %u\n", fr, c[0] / nf, w[0] / nf, c[1] / nf,
           w[1] / nf, c[2] / nf, w[2] / nf, c[3] / nf, w[3] / nf, c[4]);
        // betafix G2: its own line (the line above stays as it was for the log readers), once any call was seen
        uint32_t emax = __atomic_exchange_n(&g_ps_emax, 0u, __ATOMIC_RELAXED);
        uint32_t big = __atomic_exchange_n(&g_ps_big, 0u, __ATOMIC_RELAXED);
        // review S3: only when it says something new (the first time, a call over the cap in these 4 s, a new maximum)
        static uint32_t said_emax = 0;
        if (g_ps_emax_all && (!said_emax || big || g_ps_emax_all > said_emax) && (said_emax = g_ps_emax_all))
            lg("GVP submit sizes: entries per call max %u in 4 s (session %u); calls > %u entries %u in 4 s (session %u, "
               "walked by a scan %u)\n", emax, g_ps_emax_all, (unsigned)PM4_MAX_ENTRY, big, g_ps_big_all, g_ps_big_walked);
    }
    if (!g_scan_only && now - P.t_trig > 250000u) {
        P.t_trig = now;
        int fd = sceKernelOpen(PD_TRIGGER, 0, 0);
        if (fd >= 0) {
            sceKernelClose(fd);
            sceKernelUnlink(PD_TRIGGER);
            lg("GVP trigger file seen\n");
            probe_start_dump(now);
        }
    }
    if (g_pd_mem == 1) probe_drain(now);
    if (P.active) {
        int busy = __atomic_load_n(&g_pd_want, __ATOMIC_ACQUIRE) > 0;
        for (int s = 0; s < PD_SLOTS; s++) if (__atomic_load_n(&g_pd[s].st, __ATOMIC_ACQUIRE) != 0) busy = 1;
        if (busy && now - P.t_dump0 > 15000000u) {   // game paused / no frames: give up, keep what was written
            __atomic_store_n(&g_pd_want, 0, __ATOMIC_RELEASE);
            lg("GVP dump run %u: timeout after 15 s\n", P.run);
            busy = 0;
            for (int s = 0; s < PD_SLOTS; s++) if (__atomic_load_n(&g_pd[s].st, __ATOMIC_ACQUIRE) == 1) busy = 1;
        }
        if (!busy) {
            P.active = 0;
            uint32_t wn = P.walk_n ? P.walk_n : 1u;
            lg("PASSES ms: depthprobe gpu depth %.3f colour %.3f per frame (%u + %u captures) | cpu walk %u us avg %u max "
               "| %u frames written, %u depth, ring full %u\n", P.gz_n ? pd_ms(P.gz_ticks / P.gz_n) : -1.0,
               P.gc_n ? pd_ms(P.gc_ticks / P.gc_n) : -1.0, P.gz_n, P.gc_n, P.walk_sum / wn, P.walk_max, P.written, P.zok,
               g_pd_ringfull - P.ringfull0);
            if (g_mv)
                lg("PASSES ms: mvprobe gpu A %.3f B %.3f per frame (%u + %u captures)\n", P.gz_n ? pd_ms(P.gz_ticks / P.gz_n) : -1.0,
                   P.gb_n ? pd_ms(P.gb_ticks / P.gb_n) : -1.0, P.gz_n, P.gb_n);
            FILE *o = fopen(P.meta, "a");
            if (o && g_mv) { fprintf(o, "end frames %u mvA %u mvB %u ringfull %u\n", P.written, P.zok, P.bok, g_pd_ringfull - P.ringfull0); fclose(o); }
            else if (o) { fprintf(o, "end frames %u depth %u ringfull %u\n", P.written, P.zok, g_pd_ringfull - P.ringfull0); fclose(o); }
            P.t_scan = now;
        }
    }
}

// gvcache file primitives (the host tests replace them with an in-memory file system)
static int gvc_fs_read(const char *path, char *b, int cap)   // -1 = no file, else bytes read (b terminated)
{
    int fd = sceKernelOpen(path, 0, 0);
    if (fd < 0) return -1;
    long n = (long)sceKernelRead(fd, b, (size_t)cap - 1u);
    sceKernelClose(fd);
    if (n < 0) n = 0;
    b[n] = 0;
    return (int)n;
}
static int gvc_fs_write(const char *path, const char *text)   // atomic: a temporary file renamed over the old one
{
    char tmp[112];
    snprintf(tmp, sizeof(tmp), "%s.tmp", path);
    FILE *f = fopen(tmp, "wb");
    if (!f) return 0;
    size_t n = strlen(text);
    int ok = fwrite(text, 1, n, f) == n;
    ok &= fflush(f) == 0;
    fclose(f);
    if (!ok || rename(tmp, path) != 0) { sceKernelUnlink(tmp); return 0; }
    return 1;
}
static void gvc_fs_unlink(const char *path) { sceKernelUnlink(path); }

// ---- gvcache: IO thread (gv_io_tick). A target the canvas confirmed (GVC_CONFIRM good canvas checks of the velocity
// target, GVC_CONFIRM plausible frames of the depth target) is written to /data/bb_probe/gvcache-<CUSA>.txt with the
// exact title id and app version. When the same CUSA and version start again, the targets are seeded from the file
// as soon as the canvas runs (g_live, after the frame-120 set-up), without waiting for a lucky scan. The protection
// stays: gv_*_target check the GPU range (not readable yet = unseeded, retried every GVC_RETRY_US, not counted; after
// GVC_UNREAD_MAX tries no more seeding this session), the canvas checks the content (a failure bans the address for
// MVFG_BAN_US as before and counts; GVC_FAIL_MAX failures of seeded targets in a row, over sessions too = the file is
// deleted and the scanner works as without it). Regional families never share a file (one per CUSA, title and version
// compared exactly: addresses differ between executables). No file = as before, plus the file is written once the
// scanner's target is confirmed. mv= pins of mv_fg are untouched (scan score only).
// A record belongs to the scene size it was made at (scene.h): at another size the game's targets lie at other addresses,
// a record of the scan-out size would fail the canvas check at 1280x720 and be deleted, and the other way round. The
// first record of a title is in gvcache-<CUSA>.txt as before, for any scene size. Once a scan tells that the scene is
// another one, that file is left alone (nothing is counted against it) and the record of this scene is in
// gvcache-<CUSA>-<pitch>.txt (the pitch of the scene's depth target: it stays when the size inside it moves; '-full' for
// the scan-out size). The first file then says in 'last' which one the last session used: that one is seeded next time.
// An update searches anew: the last line of every file, whatever its name, is GVC_STAMP, the version of the plugin and the
// number of its search. A file without exactly that end was written by another plugin or cut short, and nothing of it is
// taken: no target, no decode, no ban, no give-up, no camera, no scene. The next record replaces it.
#define GVC_CONFIRM    30u
#define GVC_FAIL_MAX   2u
#define GVC_BAN_TTL    3u
#define GVC_RETRY_US   10000000u
#define GVC_UNREAD_MAX 30u
#define GVC_UNCOUNTED_MAX 3u
#define GVC_SEARCH "5"   // raise it with every change of the search that should make a start behind it search anew: test builds share a version
#define GVC_STR_(x) #x
#define GVC_STR(x)  GVC_STR_(x)
#ifdef VCFG_VER   // classic/build.ps1, as VCFG_TRACE_VERSION
#define GVC_STAMP "search " GVC_STR(VCFG_VER) " " GVC_SEARCH "\n"
#else
#define GVC_STAMP "search dev " GVC_SEARCH "\n"
#endif
typedef struct { int ok; uint64_t addr; uint32_t fmt, num, w, h, pitch, alloch, tile; int score, zrev; char src[8];
                 int dec; float dx[4]; char dname[12];   // dec: a gv_wide decode (flow = a * raw + b)
                 uint64_t not_a; int weak, moves; } gvc_ent_t;            // depth: the address refused before this one was taken (z_noise)
static struct {
    int init, file;                               // init: the file was read; file: it holds this title + version
    char path[80];
    gvc_ent_t v, z;                               // the entries (loaded or confirmed this session)
    uint32_t fails;                               // seeded targets that failed the canvas check in a row (in the file)
    uint32_t vfails;                              // sessions whose velocity search gave up (every decode failed)
    uint32_t vfttl;                               // remaining lockout sessions when vfails >= GVC_FAIL_MAX (0 = inactive)
    uint32_t none;                                // starts of this version that searched to the end in play and found nothing
    uint32_t vgen, zgen, vgood0, vinf0, zgood0;   // confirmation: counters when the target last changed
    int vconf, zconf;
    uint64_t v_retry, z_retry;
    uint32_t v_unread, z_unread;
    uint32_t vgame0, zgame0;                      // g_gvc_game_n at the seed
    uint32_t v_unc, z_unc;                        // failures not counted (outside the game) this session
    uint32_t zfails;                              // depthfix: seeded depth failures in a row (session; apart from fails)
    int v_f0;                                     // velocity came from gvcache with fails == 0 or was confirmed this session
    int v_dec;                                    // the same, and stays when the seed only saw nothing at its address
    uint64_t ban[8];                              // candidate addresses whose decodes all failed on real motion
    uint32_t ban_ttl[8];                          // remaining sessions before ban expires (1..GVC_BAN_TTL)
    uint32_t nban;
    uint32_t size;                                // which file: 0 the first one, else the key of its scene (gvc_scene_key)
    uint32_t sp;                                  // 'scene': the key of a scaled scene the first file belongs to, 0 = none
    uint32_t last;                                // 'last' in the first file: the scene of the last session, 0 = only one
    uint32_t held;                                // 1 = a confirmed target was not stored (gvc_hold): looked at again later
} GC;
static int gvc_has_v(void) { return GC.v.ok; }
static uint32_t gvc_v_fmt(void) { return GC.v.ok ? GC.v.fmt : 0u; }
static void gvc_v4_known(void)
{
#ifdef V4_TAA
    if (!GC.v.ok || !GC.v.dec || GC.v.fmt != 12u) return;
    g_v4_known.d.ax = GC.v.dx[0]; g_v4_known.d.ay = GC.v.dx[1]; g_v4_known.d.bx = GC.v.dx[2]; g_v4_known.d.by = GC.v.dx[3];
    snprintf(g_v4_known.d.name, sizeof(g_v4_known.d.name), "%s", GC.v.dname);
    g_v4_known.num = GC.v.num; g_v4_known.w = GC.v.w; g_v4_known.h = GC.v.h;
#endif
}
static int gvc_ban_set(uint64_t a, uint32_t ttl)
{
    if (!a || (a & 0xFFu) || a >= (1ull << 44) || !ttl) return 0;
    if (ttl > GVC_BAN_TTL) ttl = GVC_BAN_TTL;
    for (uint32_t i = 0; i < GC.nban && i < 8u; i++) {
        if (GC.ban[i] == a) {
            if (GC.ban_ttl[i] == ttl) return 0;
            GC.ban_ttl[i] = ttl;
            return 1;
        }
    }
    if (GC.nban >= 8u) return 0;
    GC.ban[GC.nban] = a;
    GC.ban_ttl[GC.nban++] = ttl;
    return 1;
}
static int gvc_ban_add(uint64_t a) { return gvc_ban_set(a, GVC_BAN_TTL); }
static int gvc_ban_del(uint64_t a)
{
    uint32_t w = 0, chg = 0;
    for (uint32_t i = 0; i < GC.nban && i < 8u; i++) {
        if (GC.ban[i] == a) chg = 1;
        else { GC.ban[w] = GC.ban[i]; GC.ban_ttl[w++] = GC.ban_ttl[i]; }
    }
    GC.nban = w;
    return (int)chg;
}
#ifndef GVC_REQ_V_NONE
#define GVC_REQ_V_NONE 256
static int g_none_wait, g_none_shut, g_none_open;
#endif
#ifndef GVC_REQ_V_BAN
#define GVC_REQ_V_BAN 32
#define GVC_REQ_V_BAN_CLEAR 64
static volatile uint64_t g_gvc_ban_addr = 0;
static volatile uint64_t g_gvc_drop_addr = 0; static float g_gvc_drop_dec[4];   // written before GVC_REQ_V_DROP is set
#endif
#ifndef GV_TRUST_GOOD
static volatile uint32_t g_tr_inf = 0;
static int gv_trust_window_ok(uint32_t inf0, uint32_t good_gen) { (void)inf0; return good_gen >= GVC_CONFIRM; }
#endif
#ifdef MVW_DEAD_N
static void gvc_ban_sync_dead(void)
{
    for (uint32_t i = 0; i < GC.nban && i < 8u; i++)
        if (!mvw_dead(GC.ban[i]) && g_mvw_ndead < MVW_DEAD_N) g_mvw_dead[g_mvw_ndead++] = GC.ban[i];
    g_mvw_dead_gvc = GC.nban > 0u;
}
#else
static void gvc_ban_sync_dead(void) {}
#endif
#ifdef SCENE_TOL   // records of two scene sizes, and no scan has told the size of this session yet
static int gvc_scene_unknown(void) { return (GC.size || GC.last) && g_scene.kind == SCENE_NONE; }
#define GVC_SCENE_TOLD (g_scene.kind != SCENE_NONE || g_cut_all >= 4u)
// No complete scan has told the scene size yet (menus): 1 = a stored target cannot be of the scene a target of w in pitch
// belongs to (not the same size, not its half or double, not a part of the same allocation)
static int gvc_other_size(uint32_t w, uint32_t pitch, uint32_t cw, uint32_t cpitch)
{
    if (g_scene.kind != SCENE_NONE || scene_near(w, cw)) return 0;
    return w < cw ? pitch < cw && !scene_near(2u * w, cw) : cpitch < w && !scene_near(w, 2u * cw);
}
// ... beside the velocity target the scans found. A depth of the scan-out size read at a 1280x720 scene looks plausible
// to the canvas: it was confirmed and the search ended with it (runs of a title at 2/3)
static int gvc_odd(uint32_t w, uint32_t pitch) { return !V.seeded && V.w && gvc_other_size(V.w, V.d.pitch, w, pitch); }
// 1 = a target the scans found and the canvas confirmed would overwrite the record of another scene size: not stored now
static int gvc_hold(uint32_t w, uint32_t pitch, uint64_t addr)
{
    if (!(GC.v.ok && gvc_other_size(w, pitch, GC.v.w, GC.v.pitch)) && !(GC.z.ok && gvc_other_size(w, pitch, GC.z.w, GC.z.pitch)))
        return 0;
    GC.held = 1;
    lg("gvcache: %010llx confirmed, but the record is of another scene size and no scan has told this one: not stored\n",
       (unsigned long long)addr);
    return 1;
}
#else
static int gvc_scene_unknown(void) { return 0; }
#define GVC_SCENE_TOLD 1
static int gvc_odd(uint32_t w, uint32_t pitch) { (void)w; (void)pitch; return 0; }
static int gvc_hold(uint32_t w, uint32_t pitch, uint64_t addr) { (void)w; (void)pitch; (void)addr; return 0; }
#endif
#ifdef MVFG_BAN_N
static void gvc_v_unseed(void) { __atomic_store_n(&V.id, 0, __ATOMIC_RELEASE); }
static void gvc_v_seeded_ok(int conf)
{
    if (conf) __atomic_store_n(&g_gvc_known, __atomic_load_n(&V.gen, __ATOMIC_ACQUIRE), __ATOMIC_RELEASE);
    V.seeded = conf ? 1 : 2;
    v_arm_state(conf, 0);
    if (__atomic_load_n(&g_mvban_req, __ATOMIC_ACQUIRE) == V.addr)
        __atomic_store_n(&g_mvban_req, 0ull, __ATOMIC_RELEASE);
}
static void gvc_v_confirmed(void) { __atomic_store_n(&V.id, 1, __ATOMIC_RELEASE); }
static int  gvc_mv_done(void) { return __atomic_load_n(&g_mv_done, __ATOMIC_ACQUIRE); }
#else
static void gvc_v_unseed(void) {}
static void gvc_v_seeded_ok(int conf) { (void)conf; }
static void gvc_v_confirmed(void) {}
static int  gvc_mv_done(void) { return 0; }
#endif

// value of 'key' in a line of 'key value' pairs (hex for hex != 0); 0 = missing / bad
static int gvc_kv(const char *line, const char *key, int hex, uint64_t *out)
{
    size_t kl = strlen(key);
    for (const char *p = line; *p && *p != '\n'; p++) {
        if ((p != line && p[-1] != ' ') || strncmp(p, key, kl) != 0 || p[kl] != ' ') continue;
        const char *q = p + kl + 1;
        uint64_t v = 0; int n = 0;
        for (; *q && *q != ' ' && *q != '\n' && *q != '\r'; q++, n++) {
            char c = *q; uint32_t d;
            if (c >= '0' && c <= '9') d = (uint32_t)(c - '0');
            else if (hex && c >= 'a' && c <= 'f') d = (uint32_t)(c - 'a' + 10);
            else if (hex && c >= 'A' && c <= 'F') d = (uint32_t)(c - 'A' + 10);
            else return 0;
            if (n >= 16) return 0;
            v = v * (hex ? 16u : 10u) + d;
        }
        if (!n) return 0;
        *out = v;
        return 1;
    }
    return 0;
}
// the word after 'key ' at the start of line (up to n - 1 chars); 0 = missing
static int gvc_word(const char *line, const char *key, char *out, size_t n)
{
    size_t kl = strlen(key);
    if (strncmp(line, key, kl) != 0 || line[kl] != ' ') return 0;
    const char *q = line + kl + 1;
    size_t i = 0;
    while (q[i] && q[i] != ' ' && q[i] != '\n' && q[i] != '\r' && i + 1 < n) { out[i] = q[i]; i++; }
    out[i] = 0;
    return i > 0;
}
// an entry the canvas can read: 1920x1080 (gv_mvfg_target / gv_zfg_target), velocity 16_16 FLOAT, depth Z32F / Z16;
// a velocity entry with a gv_wide decode: what mvw_target reads (16_16 UNORM / SNORM / FLOAT, 1/2 .. 2 x 1920x1080)
static int gvc_ent_ok(const gvc_ent_t *e, int depth)
{
    if (!depth && e->dec) {
        for (int i = 0; i < 4; i++) if (!(e->dx[i] == e->dx[i]) || e->dx[i] > 1e6f || e->dx[i] < -1e6f) return 0;
        if (e->dx[0] == 0.f || e->dx[1] == 0.f) return 0;
        int ok = 0;   // the second pair of bounds: a scaled scene with a half-size velocity target (640x360 at 1280x720)
        for (uint32_t k = 1u; k <= 2u && !ok; k++)
            ok = g_gvwide_ext ? gvw_target_ok_ext(0, e->fmt, e->num, e->w, e->h, e->pitch, e->alloch, 1920u / k, 1080u / k)
                              : gvw_target_ok(0, e->fmt, e->num, e->w, e->h, e->pitch, e->alloch, 1920u / k, 1080u / k);
        if (!ok) return 0;
        const int in = e->fmt == 5u && (e->num == 4u || e->num == 5u), fl = e->num == 7u && (e->fmt == 5u || e->fmt == 12u);
        if (e->fmt == 9u && (e->num || e->addr != UV_NAMEF(0u, 0u, 9u) || strncmp(e->dname, "sq-", 3))) return 0;
        if (e->fmt == 9u) return e->tile <= 31u;
        if (in ? !uv_is(e->addr) : uv_is(e->addr) && (!fl || e->addr != UV_NAMEF(e->addr >> 8 & 15u, e->num, e->fmt))) return 0;
        return e->tile <= 31u && e->addr && !(e->addr & 0xFFu) && e->addr < (1ull << 44);
    }
    if (depth) {
        if (e->fmt < 1u || e->fmt > 3u) return 0;
        // 960x540: stored only when it was the scene (z_size_usable), read only then too
        uint64_t a = (uint64_t)e->w * 9u, b = (uint64_t)e->h * 16u;
        if (e->w < 960u || e->w > 3840u || e->h < 540u || e->h > 2160u || ((a >= b ? a - b : b - a) * 10u > b && !sr_size(e->w, e->h))) return 0;
    } else if (e->fmt != 5u || e->num != 7u || e->w != 1920u || e->h != 1080u) {
        return 0;
    }
    if (e->pitch < e->w || e->pitch > 16384u || e->alloch < e->h || e->alloch > 16384u)
        return 0;
    if (e->tile > 31u || !e->addr || (e->addr & 0xFFu) || e->addr >= (1ull << 44)) return 0;
    return (uint64_t)e->pitch * e->alloch * (depth && e->fmt == 1u ? 2u : 4u) <= 0x4000000u;
}
// one 'mv <hex> ...' / 'z <hex> ...' line -> e (ok = 1 when it is usable)
static void gvc_ent_parse(const char *line, int depth, gvc_ent_t *e)
{
    uint64_t a = 0, fmt = 0, num = 0, w = 0, h = 0, pitch = 0, ah = 0, tile = 0, score = 0, zrev = 0;
    memset(e, 0, sizeof(*e));
    char hx[32];
    memcpy(hx, "addr ", 5);
    const char *p = line + (depth ? 2 : 3);
    size_t n = 0;
    while (p[n] && p[n] != ' ' && p[n] != '\n' && p[n] != '\r' && n < 20u) { hx[5 + n] = p[n]; n++; }
    hx[5 + n] = 0;
    if (!n || !gvc_kv(hx, "addr", 1, &a)) return;
    if (!gvc_kv(line, "fmt", 0, &fmt) || !gvc_kv(line, "num", 0, &num) || !gvc_kv(line, "w", 0, &w) ||
        !gvc_kv(line, "h", 0, &h) || !gvc_kv(line, "pitch", 0, &pitch) || !gvc_kv(line, "alloch", 0, &ah) ||
        !gvc_kv(line, "tile", 0, &tile)) return;
    if (depth && !gvc_kv(line, "zrev", 0, &zrev)) return;
    gvc_kv(line, "score", 0, &score);
    e->addr = a; e->fmt = (uint32_t)fmt; e->num = (uint32_t)num; e->w = (uint32_t)w; e->h = (uint32_t)h;
    e->pitch = (uint32_t)pitch; e->alloch = (uint32_t)ah; e->tile = (uint32_t)tile; e->score = (int)score;
    e->zrev = zrev != 0;
    uint64_t weak = 0;
    e->weak = !depth && gvc_kv(line, "weak", 0, &weak) && weak;
    if (!depth || !gvc_kv(line, "not", 1, &e->not_a) || e->not_a == a) e->not_a = 0u;
    uint64_t mvs = 0;
    e->moves = depth && gvc_kv(line, "moves", 0, &mvs) && mvs;
    for (const char *s = line; *s && *s != '\n'; s++)
        if (*s == ' ' && !strncmp(s + 1, "src ", 4)) { gvc_word(s + 1, "src", e->src, sizeof(e->src)); break; }
    int bad_dec = 0;
    for (const char *s = line; !depth && *s && *s != '\n'; s++) {   // ' dec ax:ay:bx:by dn <name>' (gv_wide decode)
        if (*s != ' ') continue;
        float a4[4];
        char extra = 0, w[64];
        if (!strncmp(s + 1, "dec ", 4)) {
            if (gvc_word(s + 1, "dec", w, sizeof(w)) &&
                sscanf(w, "%f:%f:%f:%f%c", &a4[0], &a4[1], &a4[2], &a4[3], &extra) == 4) {
                e->dec = 1;
                for (int i = 0; i < 4; i++) e->dx[i] = a4[i];
            } else bad_dec = 1;   // a damaged decode: the entry is not used (never seeded with px instead)
        } else if (!strncmp(s + 1, "dn ", 3)) gvc_word(s + 1, "dn", e->dname, sizeof(e->dname));
    }
    if (e->dec && !e->dname[0]) memcpy(e->dname, "stored", 7);
    e->ok = !bad_dec && gvc_ent_ok(e, depth);
}
// file text -> v, z, fails. 1 = made for exactly this title and version with a usable entry; 0 = not (why says why)
static int gvc_parse(const char *text, const char *title, const char *ver, gvc_ent_t *v, gvc_ent_t *z, uint32_t *fails,
                     const char **why)
{
    char ft[16] = "", fv[16] = "";
    int magic = 0;
    uint64_t fl = 0;
    memset(v, 0, sizeof(*v)); memset(z, 0, sizeof(*z));
    *fails = 0;
    for (const char *l = text; *l; ) {
        if (!strncmp(l, "gvcache 2", 9) && (l[9] == '\n' || l[9] == '\r' || !l[9])) magic = 1;
        else if (!strncmp(l, "title ", 6)) gvc_word(l, "title", ft, sizeof(ft));
        else if (!strncmp(l, "ver ", 4)) gvc_word(l, "ver", fv, sizeof(fv));
        else if (!strncmp(l, "fails ", 6) && gvc_kv(l, "fails", 0, &fl)) *fails = fl > 99u ? 99u : (uint32_t)fl;
        else if (!strncmp(l, "mv ", 3)) gvc_ent_parse(l, 0, v);
        else if (!strncmp(l, "z ", 2)) gvc_ent_parse(l, 1, z);
        while (*l && *l != '\n') l++;
        if (*l) l++;
    }
    if (!magic) { *why = "not a gvcache 2 file (older files predate the bad-check gate)"; return 0; }
    if (strcmp(ft, title) != 0) { *why = "another title id"; return 0; }
    if (!ver[0] || strcmp(fv, ver) != 0) { *why = "another app version"; return 0; }
    if (!v->ok && !z->ok) { *why = "no usable entry"; return 0; }
    *why = "";
    return 1;
}
// the file text for title + version and the entries that are ok; 0 = does not fit
static int gvc_format(char *o, size_t n, const char *title, const char *ver, const gvc_ent_t *v, const gvc_ent_t *z,
                      uint32_t fails)
{
    int k = snprintf(o, n, "gvcache 2\ntitle %s\nver %s\nfails %u\n", title, ver, fails);
    if (v->ok && k > 0 && (size_t)k < n)
        k += snprintf(o + k, n - (size_t)k, "mv %010llx fmt %u num %u w %u h %u pitch %u alloch %u tile %u score %d src %s",
                      (unsigned long long)v->addr, v->fmt, v->num, v->w, v->h, v->pitch, v->alloch, v->tile, v->score,
                      v->src[0] ? v->src : "CB");
    if (v->ok && v->dec && k > 0 && (size_t)k < n)   // the gv_wide decode the canvas confirmed (no spaces in the name)
        k += snprintf(o + k, n - (size_t)k, " dec %.9g:%.9g:%.9g:%.9g dn %s", (double)v->dx[0], (double)v->dx[1],
                      (double)v->dx[2], (double)v->dx[3], v->dname[0] ? v->dname : "stored");
    if (v->ok && k > 0 && (size_t)k < n) k += snprintf(o + k, n - (size_t)k, "%s", v->weak ? " weak 1\n" : "\n");
    if (z->ok && k > 0 && (size_t)k < n)
        k += snprintf(o + k, n - (size_t)k, "z %010llx fmt %u num %u w %u h %u pitch %u alloch %u tile %u zrev %d\n",
                      (unsigned long long)z->addr, z->fmt, z->num, z->w, z->h, z->pitch, z->alloch, z->tile, z->zrev);
    if (z->ok && z->not_a && k > 0 && (size_t)k < n) k += snprintf(o + k - 1, n - (size_t)k + 1u, " not %010llx\n", (unsigned long long)z->not_a) - 1;
    if (z->ok && z->moves && k > 0 && (size_t)k < n) k += snprintf(o + k - 1, n - (size_t)k + 1u, " moves 1\n") - 1;   // velfind.h: its address is that of one frame
    return k > 0 && (size_t)k < n;
}
static void gvc_store(const char *why)
{
    char text[1024];
    if (!GC.v.ok && !GC.z.ok && !GC.vfails && !GC.none && !GC.nban && !(g_camcb && g_gvc_cam[0])) return;
    int ok = gvc_format(text, sizeof(text), g_title, g_appver, &GC.v, &GC.z, GC.fails);
    size_t k = strlen(text);
    if (ok && GC.vfails) {
        ok = snprintf(text + k, sizeof(text) - k, "vfails %u\n", GC.vfails) < (int)(sizeof(text) - k);
        k = strlen(text);
        if (ok && GC.vfails >= GVC_FAIL_MAX && GC.vfttl) {
            ok = snprintf(text + k, sizeof(text) - k, "vfttl %u\n", GC.vfttl) < (int)(sizeof(text) - k);
            k = strlen(text);
        }
    }
    if (ok && GC.none && !GC.v.ok) ok = snprintf(text + k, sizeof(text) - k, "none %u\n", GC.none) < (int)(sizeof(text) - k);
    k = strlen(text);
    for (uint32_t i = 0; ok && i < GC.nban && i < 8u; i++) {
        uint32_t ttl = GC.ban_ttl[i] ? GC.ban_ttl[i] : 1u;
        ok = snprintf(text + k, sizeof(text) - k, "ban %010llx %u\n", (unsigned long long)GC.ban[i], ttl) < (int)(sizeof(text) - k);
        k = strlen(text);
    }
    if (ok && g_sr.st != SR_NONE && g_sr.wh) ok = snprintf(text + k, sizeof(text) - k, "rect %x in %x\n", g_sr.wh, g_sr.xy) < (int)(sizeof(text) - k);
    k = strlen(text);
    if (ok && !GC.size && GC.sp) ok = snprintf(text + k, sizeof(text) - k, "scene %u\n", GC.sp) < (int)(sizeof(text) - k);
    k = strlen(text);
    if (ok && !GC.size && GC.last) ok = snprintf(text + k, sizeof(text) - k, "last %u\n", GC.last) < (int)(sizeof(text) - k);
    k = strlen(text);
    if (ok && g_camcb && g_gvc_cam[0]) ok = snprintf(text + k, sizeof(text) - k, "%s\n", g_gvc_cam) < (int)(sizeof(text) - k);
    k = strlen(text);
    if (ok) ok = snprintf(text + k, sizeof(text) - k, "%s", GVC_STAMP) < (int)(sizeof(text) - k);
    if (!ok || !gvc_fs_write(GC.path, text)) {
        lg("gvcache store FAILED %s (%s)\n", GC.path, why);
        return;
    }
    GC.file = 1;
    lg("gvcache stored %s (%s): title %s ver %s, velocity %s%010llx%s%s%s, depth %s%010llx, fails %u/%u\n", GC.path, why,
       g_title, g_appver, GC.v.ok ? "" : "none ", (unsigned long long)GC.v.addr, GC.v.ok && GC.v.dec ? " decode '" : "",
       GC.v.ok && GC.v.dec ? GC.v.dname : "", GC.v.ok && GC.v.dec ? "'" : "", GC.z.ok ? "" : "none ",
       (unsigned long long)GC.z.addr, GC.fails, GVC_FAIL_MAX);
}
static void gvc_drop(const char *why)
{
    if (GC.file) gvc_fs_unlink(GC.path);
    lg("gvcache dropped %s: %s; the scanner finds the targets as without the cache\n", GC.path, why);
    memset(&GC.v, 0, sizeof(GC.v)); memset(&GC.z, 0, sizeof(GC.z));
    if (g_camcb) g_gvc_cam[0] = 0;
    GC.file = 0; GC.fails = 0; GC.v_f0 = GC.v_dec = 0; GC.nban = 0;
}
// the decode of the record. A guess of the search that failed says nothing about another decode: 'px', tried because the file of another scene
// size was open, wiped the '-ndc' of the right one, and the title searched anew at its next start (CUSA18723, 2026-12-24)
static int gvc_same_dec(float ax, float ay, float bx, float by)
{
    if (!GC.v.dec) return ax == 1.f && ay == 1.f && bx == 0.f && by == 0.f;   // stored without a decode: plain pixels
    return ax == GC.v.dx[0] && ay == GC.v.dx[1] && bx == GC.v.dx[2] && by == GC.v.dx[3];
}
// 1 = the text is whole and written by this search
static int gvc_ours(const char *text)
{
    size_t n = strlen(text), k = sizeof(GVC_STAMP) - 1u;
    return n > k && text[n - k - 1u] == '\n' && !memcmp(text + n - k, GVC_STAMP, k);
}
static void gvc_load(void)
{
    char text[1024];
    g_none_wait = 0;
    if (!GC.size) snprintf(GC.path, sizeof(GC.path), GV_DIR "/gvcache-%s.txt", g_title);
    else if (GC.size == 1u) snprintf(GC.path, sizeof(GC.path), GV_DIR "/gvcache-%s-full.txt", g_title);
    else snprintf(GC.path, sizeof(GC.path), GV_DIR "/gvcache-%s-%u.txt", g_title, GC.size);
    int n = gvc_fs_read(GC.path, text, (int)sizeof(text));
    if (n < 0) { lg("gvcache: no %s yet (a target the canvas confirms is stored there)\n", GC.path); return; }
    if (!gvc_ours(text)) {
        if (g_camcb) g_gvc_cam[0] = 0;
        lg("gvcache %s not used: not of this plugin and search (\"%.*s\"), or cut short: everything is searched anew\n", GC.path, (int)sizeof(GVC_STAMP) - 2, GVC_STAMP);
        return;
    }
    const char *why = "";
    uint64_t vf = 0, vft = 0, sp = 0, last = 0, none = 0, rect = 0, rin = 0;
    int ban_seen = 0, ban_aged = 0, vft_seen = 0;
    GC.nban = 0; GC.vfttl = 0;
    if (g_camcb) g_gvc_cam[0] = 0;
    for (const char *l = text; *l; ) {
        uint64_t ba = 0;
        if (!strncmp(l, "vfails ", 7)) gvc_kv(l, "vfails", 0, &vf);
        else if (!strncmp(l, "vfttl ", 6) && gvc_kv(l, "vfttl", 0, &vft)) vft_seen = 1;
        else if (!strncmp(l, "none ", 5)) gvc_kv(l, "none", 0, &none);
        else if (!strncmp(l, "scene ", 6)) gvc_kv(l, "scene", 0, &sp);
        else if (!strncmp(l, "rect ", 5) && gvc_kv(l, "rect", 1, &rect)) (void)gvc_kv(l, "in", 1, &rin);
        else if (!strncmp(l, "last ", 5)) gvc_kv(l, "last", 0, &last);
        else if (!strncmp(l, "ban ", 4) && gvc_kv(l, "ban", 1, &ba)) {
            const char *q = l + 4;
            uint32_t ttl = GVC_BAN_TTL;
            while (*q && *q != ' ' && *q != '\n' && *q != '\r') q++;
            while (*q == ' ') q++;
            if (*q >= '0' && *q <= '9') {
                ttl = 0u;
                while (*q >= '0' && *q <= '9' && ttl < 999u) { ttl = ttl * 10u + (uint32_t)(*q - '0'); q++; }
            }
            ban_seen = 1;
            ban_aged = 1;
            if (ttl > 1u) (void)gvc_ban_set(ba, ttl - 1u);
            else lg("gvcache: candidate ban %010llx expired after %u sessions\n", (unsigned long long)ba, GVC_BAN_TTL);
        }
        else if (g_camcb && !strncmp(l, "cam ", 4)) {
            size_t cl = 0;
            while (l[cl] && l[cl] != '\n' && l[cl] != '\r' && cl + 1u < sizeof(g_gvc_cam)) { g_gvc_cam[cl] = l[cl]; cl++; }
            g_gvc_cam[cl] = 0;
        }
        while (*l && *l != '\n') l++;
        if (*l) l++;
    }
    GC.vfails = vf > 99u ? 99u : (uint32_t)vf;
    GC.none = none > 99u ? 99u : (uint32_t)none;
    if (!gvc_parse(text, g_title, g_appver, &GC.v, &GC.z, &GC.fails, &why) &&
        !((GC.vfails || GC.none || GC.nban || ban_seen || (g_camcb && g_gvc_cam[0])) && strcmp(why, "no usable entry") == 0)) {
        GC.vfails = 0; GC.none = 0; GC.nban = 0;
        if (g_camcb) g_gvc_cam[0] = 0;
        memset(&GC.v, 0, sizeof(GC.v)); memset(&GC.z, 0, sizeof(GC.z)); GC.fails = 0;
        lg("gvcache %s not used: %s (running %s ver %s); replaced when a target is confirmed\n", GC.path, why, g_title,
           g_appver);
        return;
    }
    GC.file = 1;
    sr_stored((uint32_t)rin, (uint32_t)rect);
    if (!GC.size) { GC.sp = sp > 16384u ? 0u : (uint32_t)sp; GC.last = last > 16384u ? 0u : (uint32_t)last; }
    GC.v_f0 = GC.v_dec = GC.v.ok && GC.fails == 0;
    if (GC.v.ok && gvc_ban_del(GC.v.addr)) ban_aged = 1;
    if (g_mvfg) gvc_ban_sync_dead();
    if (ban_seen && GC.vfails >= GVC_FAIL_MAX) {
        GC.vfails = 0; GC.vfttl = 0;
        ban_aged = 1;
    } else if (GC.vfails >= GVC_FAIL_MAX) {
        uint32_t ttl = vft_seen ? (uint32_t)(vft > GVC_BAN_TTL ? GVC_BAN_TTL : vft) : (GVC_BAN_TTL + 1u);
        if (ttl > 1u) {
            GC.vfttl = ttl - 1u;
            ban_aged = 1;
        } else {
            lg("gvcache: vfails %u expired after %u sessions -> trying velocity search again\n", GC.vfails, GVC_BAN_TTL);
            GC.vfails = 0; GC.vfttl = 0;
            ban_aged = 1;
        }
    }
    if (ban_aged) {
        if (!GC.v.ok && !GC.z.ok && !GC.vfails && !GC.none && !GC.nban && !(g_camcb && g_gvc_cam[0])) {
            gvc_fs_unlink(GC.path);
            GC.file = 0;
        } else {
            gvc_store("ban ttl aged");
        }
    }
    if (GC.vfails >= GVC_FAIL_MAX && g_mvfg) {
        g_mvw_gaveup = 1;
        lg("gvcache: the velocity search gave up in %u sessions of title %s ver %s: no game vectors (delete %s to try "
           "again)\n", GC.vfails, g_title, g_appver, GC.path);
        gvw_note("GIVE UP from gvcache: vfails %u\n", GC.vfails);
        vn_event(VN_NONE_CACHE, 0, 0);
        g_sum_gaveup = "gvcache: the search gave up in earlier sessions (vfails; delete the gvcache file to search again)";
    }
    g_none_wait = GC.none >= GVC_FAIL_MAX && !GC.v.ok && g_mvfg;
    gvc_v4_known();
    lg("gvcache loaded %s: title %s ver %s, velocity %s%s%s%s, depth %s, fails %u/%u\n", GC.path, g_title, g_appver,
       GC.v.ok ? "yes" : "no", GC.v.ok && GC.v.dec ? " (gv_wide decode '" : "", GC.v.ok && GC.v.dec ? GC.v.dname : "",
       GC.v.ok && GC.v.dec ? "')" : "", GC.z.ok ? "yes" : "no", GC.fails, GVC_FAIL_MAX);
}
// 'none' was said of one scene size: it ends the search once a scan has told that this is the one (a game no scan gets through never tells)
static void gvc_none(int told)
{
    if (!g_none_wait || !told) return;
    g_none_wait = 0; g_none_shut = 1;
    g_mvw_gaveup = 1;
    lg("gvcache: %u starts of this version searched to the end in play and found no vectors: not searched again until the next version\n", GC.none);
    gvw_note("GIVE UP from gvcache: none %u\n", GC.none);
    vn_event(VN_NONE_CACHE, 0, 0);
    g_sum_gaveup = "gvcache: earlier starts of this version searched to the end (none; RETRY in the app searches again)";
}
// a seeded target failed the canvas check (gv_*_invalid already dropped it and banned the velocity address)
static void gvc_failed(uint64_t now, int depth)
{
    // Not a game frame (menu / loading): the canvas sees no evidence or implausible depth for a target that is
    // right in the game (CUSA08519 NP4: depth seeded at 5.11 s in the menu, 'implausible for 30 frames' at
    // 7.31 s, the same address 90/90 in the game). Such a failure is not counted when there was neither a good
    // check / plausible frame of this target nor a scan with a game frame since the seed; seeded again in
    // GVC_RETRY_US. At most GVC_UNCOUNTED_MAX of those per target kind and session (review B-G1: a wrong address
    // while the scanner stays blind in the game would be re-seeded every 10 s for the whole session): the next
    // ones count as usual. A wrong address in the game with a seeing scanner: the dropped target lets the scanner
    // run (2 s pause), it sees a game frame after the next seed, that failure counts.
    uint32_t ev = depth ? __atomic_load_n(&g_gvc_zgood, __ATOMIC_ACQUIRE) - GC.zgood0
                        : __atomic_load_n(&g_gvc_vgood, __ATOMIC_ACQUIRE) - GC.vgood0;
    uint32_t game = __atomic_load_n(&g_gvc_game_n, __ATOMIC_ACQUIRE) - (depth ? GC.zgame0 : GC.vgame0);
    uint32_t *unc = depth ? &GC.z_unc : &GC.v_unc;
    if (gvc_scene_unknown()) {   // it may be the record of the other size
        if (++*unc >= GVC_UNCOUNTED_MAX) *(depth ? &GC.z_unread : &GC.v_unread) = GVC_UNREAD_MAX;   // the scanner decides
        if (depth) GC.z_retry = now + GVC_RETRY_US;
        else GC.v_retry = now + GVC_RETRY_US;
        lg("gvcache: seeded %s target failed the canvas check before the scene size is known: not counted (%u of %u)\n",
           depth ? "depth" : "velocity", *unc, GVC_UNCOUNTED_MAX);
        return;
    }
    // depthfix: for depth without the cap (wave5 CUSA08519: 120 s of loading, the 4th and 5th menu failures were
    // counted and deleted the file at 108 s). A depth failure cannot drop the velocity entry any more, and a wrong
    // seeded depth does not keep the scanner from replacing it with a target seen in a game frame.
    if (!ev && !game && (depth || *unc < GVC_UNCOUNTED_MAX)) {
        ++*unc;
        if (depth) GC.z_retry = now + GVC_RETRY_US;
        else GC.v_retry = now + GVC_RETRY_US;
        lg("gvcache: seeded %s target failed the canvas check outside the game (no good frame and no game scan since "
           "the seed): not counted (%u this session%s; failures %u of %u), seeded again in %u s\n",
           depth ? "depth" : "velocity", *unc, depth ? "" : ", at most 3", GC.fails, GVC_FAIL_MAX, GVC_RETRY_US / 1000000u);
        return;
    }
    // the address of an integer target is known by its pass and its decode was proven: a picture that moves where the vectors do not (leaves,
    // water, a menu) is no word against either. Only failed checks are
    if (!depth && uv_is(GC.v.addr) && __atomic_load_n(&g_tr_inf, __ATOMIC_ACQUIRE) - GC.vinf0 <= 1u && *unc < GVC_UNCOUNTED_MAX) {
        ++*unc;
        GC.v_retry = now + GVC_RETRY_US;
        lg("gvcache: seeded velocity target found no evidence in a moving picture: not counted (%u this session, at most %u; failures %u of %u), seeded again in %u s\n",
           *unc, GVC_UNCOUNTED_MAX, GC.fails, GVC_FAIL_MAX, GVC_RETRY_US / 1000000u);
        return;
    }
    uint32_t retry_us = (!depth && GC.v_f0) ? GVC_RETRY_US : MVFG_BAN_US;
    if (depth) GC.z_retry = now + retry_us;
    else GC.v_retry = now + retry_us;
    if (!GC.file) return;
    if (depth) {
        // depthfix: depth is judged apart from the vectors (wave5 CUSA08519: two depth failures in a 120 s loading
        // screen deleted the file at 108 s, the confirmed velocity entry with it). A depth target the canvas found
        // plausible for GVC_CONFIRM frames since the seed is the right address; its failure is not counted at all.
        if (ev >= GVC_CONFIRM) {
            lg("gvcache: seeded depth target was plausible for %u frames since the seed: failure not counted, seeded "
               "again in %u s\n", ev, retry_us / 1000000u);
            return;
        }
        if (++GC.zfails >= GVC_FAIL_MAX) {
            lg("gvcache: seeded depth target failed the canvas check %u times in a row: the depth entry is dropped, "
               "the velocity entry stays\n", GC.zfails);
            memset(&GC.z, 0, sizeof(GC.z)); GC.zfails = 0;
            gvc_store("depth entry dropped");
            return;
        }
        lg("gvcache: seeded depth target failed the canvas check (%u of %u in a row, depth only): seeded again in %u s\n",
           GC.zfails, GVC_FAIL_MAX, retry_us / 1000000u);
        return;
    }
    GC.fails++; GC.v_f0 = 0;
    // the quiet rules of the canvas end with one failed check: more than that is a word about the decode, not the address
    if (__atomic_load_n(&g_tr_inf, __ATOMIC_ACQUIRE) - GC.vinf0 > 1u) GC.v_dec = 0;
    if (GC.fails >= GVC_FAIL_MAX) {
        char why[96];
        snprintf(why, sizeof(why), "seeded targets failed the canvas check %u times in a row", GC.fails);
        gvc_drop(why);
        return;
    }
    lg("gvcache: seeded %s target failed the canvas check (%u of %u in a row): seeded again in %u s\n",
       depth ? "depth" : "velocity", GC.fails, GVC_FAIL_MAX, retry_us / 1000000u);
    gvc_store("failure count");
}
// a seeded target is not GPU-readable (not mapped yet / any more): unseed it, the scanner runs as usual
static void gvc_unreadable(uint64_t now, int depth)
{
    uint32_t *nu = depth ? &GC.z_unread : &GC.v_unread;
    if (depth) {
        if (!__atomic_load_n(&Z.ok, __ATOMIC_ACQUIRE) || !Z.seeded) return;
#ifdef PD_SLOTS
        uint32_t zg = z_write_begin();
        __atomic_store_n(&Z.ok, 0, __ATOMIC_RELEASE); Z.seeded = 0;
        z_write_end(zg);
#else
        __atomic_add_fetch(&Z.gen, 1u, __ATOMIC_ACQ_REL);
        __atomic_store_n(&Z.ok, 0, __ATOMIC_RELEASE); Z.seeded = 0;
        __atomic_add_fetch(&Z.gen, 1u, __ATOMIC_ACQ_REL);
#endif
        GC.z_retry = now + GVC_RETRY_US;
    } else {
        if (!__atomic_load_n(&V.ok, __ATOMIC_ACQUIRE) || !V.seeded) return;
        __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
        __atomic_store_n(&V.ok, 0, __ATOMIC_RELEASE); V.seeded = 0;
        gvc_v_unseed();
        __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
        GC.v_retry = now + GVC_RETRY_US;
    }
    ++*nu;
    if (*nu == 1u || *nu == GVC_UNREAD_MAX)
        lg("gvcache: seeded %s target %010llx not GPU-readable (try %u of %u): unseeded, %s\n", depth ? "depth" : "velocity",
           (unsigned long long)(depth ? GC.z.addr : GC.v.addr), *nu, GVC_UNREAD_MAX,
           *nu < GVC_UNREAD_MAX ? "retried every 10 s" : "no more seeding this session");
}
static void gvc_seed_v(void)
{
    const char *note = "";
    float scale = mv_profile_scale(&note);
    pm4_desc_t d;
    memset(&d, 0, sizeof(d));
    d.fmt = GC.v.fmt; d.num = GC.v.num; d.pitch = GC.v.pitch; d.alloc_h = GC.v.alloch; d.tile = GC.v.tile;
    if (GC.v.dec) {   // a gv_wide decode: needs the wide pass of the canvas (the title listed in gv_wide without 'diag')
#ifdef GV_PIN_SEARCH
        // the record of a scaled scene in a pinned title: the pin does not apply there (scene_note), the search is open
        if (!g_gvwide_fg && (GC.size > 1u || GC.sp) && g_mv_npin > 0 && !g_gvwc.diag) (void)pin_to_search();
#endif
        if (!g_gvwide_fg) {
            GC.v_unread = GVC_UNREAD_MAX;   // no more tries this session; the file is kept for a run with gv_wide
            lg("gvcache: the stored velocity target %010llx has a gv_wide decode '%s': not seeded (the title is not listed "
               "in gv_wide, or with 'diag')\n", (unsigned long long)GC.v.addr, GC.v.dname);
            return;
        }
#ifdef MVW_DEAD_N
        mvw_reset_cand(GC.v.addr);
#endif
        __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
        V.d = d; V.addr = GC.v.addr; V.w = GC.v.w; V.h = GC.v.h; V.scale = 1.0f; V.wide = 1; V.weak = GC.v.weak || GC.v.fmt == 12u || uv_is(GC.v.addr); V.hyp = 0; V.nhyp = 1;
        memset(&V.dec, 0, sizeof(V.dec));
        V.dec.ax = GC.v.dx[0]; V.dec.ay = GC.v.dx[1]; V.dec.bx = GC.v.dx[2]; V.dec.by = GC.v.dx[3];
        memcpy(V.dec.name, GC.v.dname, sizeof(V.dec.name) - 1u);
#ifdef PD_SLOTS
        V.mem_addr = 0; V.mem_frames = 0; V.mem_good = 0;
#endif
        V.seeded = 1; __atomic_store_n(&V.ok, 1, __ATOMIC_RELEASE);
        __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
        gvc_v_seeded_ok(GC.v_f0);
        V.found++; V.want_scan = 0;
        GC.vgen = __atomic_load_n(&V.gen, __ATOMIC_ACQUIRE); GC.vgood0 = __atomic_load_n(&g_gvc_vgood, __ATOMIC_ACQUIRE);
        GC.vinf0 = __atomic_load_n(&g_tr_inf, __ATOMIC_ACQUIRE);
        GC.vconf = 0; GC.vgame0 = __atomic_load_n(&g_gvc_game_n, __ATOMIC_ACQUIRE);
        vn_event(VN_CACHE, 0, 0);
        lg("GVM target seeded from gvcache: velocity %010llx %s %s %ux%u pitch %u allocH %u tile %u (%s T#), stored "
           "score %d, gv_wide decode '%s': flow x = %.5g * raw + %.4g, y = %.5g * raw + %.4g (title %s ver %s, found %u, "
           "lost %u)\n", (unsigned long long)GC.v.addr, VEL_FMT(GC.v.fmt), pm4_num_name(GC.v.num), GC.v.w, GC.v.h, GC.v.pitch, GC.v.alloch,
           GC.v.tile, GC.v.src[0] ? GC.v.src : "CB", GC.v.score, GC.v.dname, (double)GC.v.dx[0], (double)GC.v.dx[2],
           (double)GC.v.dx[1], (double)GC.v.dx[3], g_title, g_appver, V.found, V.lost);
        return;
    }
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    V.d = d; V.addr = GC.v.addr; V.w = GC.v.w; V.h = GC.v.h; V.scale = scale; V.wide = 0;
#ifdef PD_SLOTS
    V.mem_addr = 0; V.mem_frames = 0; V.mem_good = 0;
#endif
    V.seeded = 1; V.ok = 1;
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    gvc_v_seeded_ok(GC.v_f0);
    V.found++; V.want_scan = 0;
    GC.vgen = __atomic_load_n(&V.gen, __ATOMIC_ACQUIRE); GC.vgood0 = __atomic_load_n(&g_gvc_vgood, __ATOMIC_ACQUIRE); GC.vinf0 = __atomic_load_n(&g_tr_inf, __ATOMIC_ACQUIRE); GC.vconf = 0;
    GC.vgame0 = __atomic_load_n(&g_gvc_game_n, __ATOMIC_ACQUIRE);
    vn_event(VN_CACHE, 0, 0);
    lg("GVM target seeded from gvcache: velocity %010llx 16_16 FLOAT %ux%u pitch %u allocH %u tile %u (%s T#), stored "
       "score %d, scale %.3f: %s (title %s ver %s, found %u, lost %u)\n", (unsigned long long)GC.v.addr, GC.v.w, GC.v.h,
       GC.v.pitch, GC.v.alloch, GC.v.tile, GC.v.src[0] ? GC.v.src : "CB", GC.v.score, (double)scale, note, g_title,
       g_appver, V.found, V.lost);
}
static void gvc_seed_z(void)
{
    pm4_desc_t d;
    memset(&d, 0, sizeof(d));
    d.depth = 1; d.fmt = GC.z.fmt; d.num = GC.z.num; d.pitch = GC.z.pitch; d.alloc_h = GC.z.alloch; d.tile = GC.z.tile;
#ifdef PD_SLOTS
    uint32_t zg = z_write_begin();
    Z.d = d; Z.addr = GC.z.addr; Z.w = GC.z.w; Z.h = GC.z.h; Z.zrev = GC.z.zrev; Z.seeded = 1; Z.id_miss = 0u;
    if (GC.z.not_a) z_noise_set(GC.z.not_a, GC.z.zrev);
    Z.drs_w = 0u; Z.drs_h = 0u; Z.drs_n = 0u;
    Z.mem_addr = 0; Z.mem_frames = 0; Z.mem_good = 0;
    __atomic_store_n(&Z.id, !GC.fails && !GC.zfails, __ATOMIC_RELEASE);
    __atomic_store_n(&Z.ok, 1, __ATOMIC_RELEASE);
    z_write_end(zg);
#else
    __atomic_add_fetch(&Z.gen, 1u, __ATOMIC_ACQ_REL);
    Z.d = d; Z.addr = GC.z.addr; Z.w = GC.z.w; Z.h = GC.z.h; Z.zrev = GC.z.zrev; Z.seeded = 1; Z.id_miss = 0u;
    if (GC.z.not_a) z_noise_set(GC.z.not_a, GC.z.zrev);
    Z.drs_w = 0u; Z.drs_h = 0u; Z.drs_n = 0u;
    __atomic_store_n(&Z.id, !GC.fails && !GC.zfails, __ATOMIC_RELEASE);
    __atomic_store_n(&Z.ok, 1, __ATOMIC_RELEASE);
    __atomic_add_fetch(&Z.gen, 1u, __ATOMIC_ACQ_REL);
#endif
    if (GC.z.moves && g_zv_start && !zv_name(&d, GC.z.w, GC.z.h)) g_zv_start(&d, GC.z.w, GC.z.h);
    Z.found++; __atomic_store_n(&Z.want_scan, 0, __ATOMIC_RELEASE);
    GC.zgen = __atomic_load_n(&Z.gen, __ATOMIC_ACQUIRE); GC.zgood0 = __atomic_load_n(&g_gvc_zgood, __ATOMIC_ACQUIRE); GC.zconf = 0;
    GC.zgame0 = __atomic_load_n(&g_gvc_game_n, __ATOMIC_ACQUIRE);
    lg("GVM target seeded from gvcache: depth %010llx %s %ux%u pitch %u allocH %u tile %u, %s Z (title %s ver %s, "
       "found %u, lost %u)\n", (unsigned long long)GC.z.addr, GC.z.fmt == 3u ? "Z32F" : "Z16", GC.z.w, GC.z.h,
       GC.z.pitch, GC.z.alloch, GC.z.tile, GC.z.zrev ? "reversed" : "normal", g_title, g_appver, Z.found, Z.lost);
}
// the canvas confirmed the current target(s): remember them, write the file when something changed
static void gvc_confirm(void)
{
    int dirty = 0, reset = 0;
    uint32_t vg = __atomic_load_n(&V.gen, __ATOMIC_ACQUIRE), zg = __atomic_load_n(&Z.gen, __ATOMIC_ACQUIRE);
    uint32_t vgood = __atomic_load_n(&g_gvc_vgood, __ATOMIC_ACQUIRE), zgood = __atomic_load_n(&g_gvc_zgood, __ATOMIC_ACQUIRE);
    if (vg != GC.vgen) {
        GC.vgen = vg; GC.vgood0 = vgood; GC.vinf0 = __atomic_load_n(&g_tr_inf, __ATOMIC_ACQUIRE); GC.vconf = 0;
        // found by the scans: the record's target at another address? (some titles place it anew at every start)
        if (V.ok && !V.seeded && GC.v.ok && GC.v_dec && V.w == GC.v.w && V.h == GC.v.h && V.d.fmt == GC.v.fmt &&
            V.d.num == GC.v.num && (V.wide != 0) == (GC.v.dec != 0) &&
            (!V.wide || (V.dec.ax == GC.v.dx[0] && V.dec.ay == GC.v.dx[1] && V.dec.bx == GC.v.dx[2] && V.dec.by == GC.v.dx[3])))
            __atomic_store_n(&g_gvc_known, vg, __ATOMIC_RELEASE);
    }
    if (zg != GC.zgen) { GC.zgen = zg; GC.zgood0 = zgood; GC.zconf = 0; }
    if (g_mvfg && V.ok && (!V.wide || g_gvwide_fg) && !GC.vconf && gv_trust_window_ok(GC.vinf0, vgood - GC.vgood0)) {
        GC.vconf = 1;
        gvc_ent_t e;
        memset(&e, 0, sizeof(e));
        e.addr = V.addr; e.fmt = V.d.fmt; e.num = V.d.num; e.w = V.w; e.h = V.h; e.pitch = V.d.pitch;
        e.alloch = V.d.alloc_h; e.tile = V.d.tile;
        int std = 0;    // a pinned title back at the scan-out size: its pin's record stays one the standard gate can seed
#ifdef SCENE_TOL
        const char *note = "";
        std = V.wide && g_mv_npin > 0 && !g_mv_pin_hint && e.w == 1920u && e.h == 1080u && e.fmt == 5u && e.num == 7u &&
              V.dec.ax == 1.f && V.dec.ay == 1.f && V.dec.bx == 0.f && V.dec.by == 0.f && mv_profile_scale(&note) == 1.f;
#endif
        if (V.wide && !std) {   // gv_wide: the decode hypothesis that passed GVC_CONFIRM canvas checks is stored with the target
            e.weak = V.weak != 0;
            e.dec = 1; e.dx[0] = V.dec.ax; e.dx[1] = V.dec.ay; e.dx[2] = V.dec.bx; e.dx[3] = V.dec.by;
            memcpy(e.dname, V.dec.name, sizeof(e.dname) - 1u);
            for (char *q = e.dname; *q; q++) if (*q == ' ') *q = '_';
            if (!V.seeded)
                lg("GVW decode %d/%d '%s' of %010llx confirmed by the canvas (%u good checks): flow x = %.5g * raw + %.4g, "
                   "y = %.5g * raw + %.4g\n", V.hyp + 1, V.nhyp, e.dname, (unsigned long long)V.addr, GVC_CONFIRM,
                   (double)e.dx[0], (double)e.dx[2], (double)e.dx[1], (double)e.dx[3]);
        }
        e.score = V.seeded ? GC.v.score : g_gvc_vscore;
        snprintf(e.src, sizeof(e.src), "%s", V.seeded ? (GC.v.src[0] ? GC.v.src : "CB") : g_gvc_vtok ? "game" : "CB");
        e.ok = gvc_ent_ok(&e, 0);
        if (e.ok) {
            if (V.seeded) {
                lg("gvcache: seeded velocity target %010llx confirmed by the canvas\n", (unsigned long long)e.addr);
                reset = 1;
            } else if (GC.v.ok && GC.v.addr == e.addr) reset = 1;   // the cached target found again and confirmed
            int hold = !V.seeded && gvc_hold(e.w, e.pitch, e.addr);
            if (GC.vfails && !hold) { GC.vfails = 0; dirty = 1; }
            if (!hold && gvc_ban_del(e.addr)) dirty = 1;
            gvw_note("CONFIRMED velocity %010llx%s%s%s, %s\n", (unsigned long long)e.addr, e.dec ? " decode '" : "",
                     e.dec ? e.dname : "", e.dec ? "'" : "", hold ? "not stored (scene size not known)" : "stored in gvcache");
            if (g_mvsearch) g_sum_found_req = 1;   // the FOUND SUMMARY (gvs_tick)
            vn_event(VN_CONF, 0, 0);
            gvc_v_confirmed();
            if (!hold) {
                if (!GC.v.ok || GC.v.addr != e.addr || GC.v.pitch != e.pitch || GC.v.alloch != e.alloch || GC.v.tile != e.tile ||
                    GC.v.dec != e.dec || GC.v.weak != e.weak || (e.dec && memcmp(GC.v.dx, e.dx, sizeof(e.dx)) != 0)) // NOLINT(bugprone-suspicious-memory-comparison,cert-exp42-c,cert-flp37-c): false positive: bitwise float compare on purpose
                    dirty = 1;
                GC.v = e;
                GC.v_f0 = GC.v_dec = 1; GC.none = 0;
#ifdef V4_TAA
                if (e.fmt == 12u) { gvc_v4_known(); mvw_set_hyp(e.addr, 0); }   // its decode is the first of the list now (v4_known_first)
#endif
            }
        }
    }
    // ZNOISE: a copy is written down after it has stayed (10 to 20 s of play, five looks), a drawn target as before
    if (g_zfg && Z.ok && !GC.zconf && zgood - GC.zgood0 >= (g_znoise && !z_noise(Z.addr) ? 600u : GVC_CONFIRM)) {
        GC.zconf = 1;
        gvc_ent_t e;
        memset(&e, 0, sizeof(e));
        e.addr = Z.addr; e.fmt = Z.d.fmt; e.num = Z.d.num; e.w = Z.w; e.h = Z.h; e.pitch = Z.d.pitch;
        e.alloch = Z.d.alloc_h; e.tile = Z.d.tile; e.zrev = Z.zrev != 0;
        e.not_a = g_znoise; e.moves = zv_stored();
        e.ok = gvc_ent_ok(&e, 1) && !z_noise(Z.addr);   // a flat one: the record stays as it is
        if (e.ok && (Z.seeded || !gvc_hold(e.w, e.pitch, e.addr))) {
            GC.zfails = 0;   // depthfix: depth failures are counted apart ('fails' of older files is still reset here)
            if (Z.seeded) {
                lg("gvcache: seeded depth target %010llx confirmed by the canvas\n", (unsigned long long)e.addr);
                if (!GC.v.ok) reset = 1;   // depthfix/gvtrust: valid depth must not clear velocity's failure count
            } else if (GC.z.ok && GC.z.addr == e.addr && !GC.v.ok) reset = 1;   // NP11: depth-only cache file
            if (!GC.z.ok || GC.z.addr != e.addr || GC.z.fmt != e.fmt || GC.z.pitch != e.pitch || GC.z.alloch != e.alloch ||
                GC.z.tile != e.tile || GC.z.zrev != e.zrev || GC.z.not_a != e.not_a || GC.z.moves != e.moves)
                dirty = 1;
            GC.z = e;
        }
    }
    if (g_mvfg && GC.vconf && (GC.v.ok || GC.held) && (!g_zfg || z_noise(Z.addr) || (GC.zconf && (GC.z.ok || GC.held))) && !(g_sum_said & 4)) {
        g_sum_found_req = 1;
        __atomic_or_fetch(&g_verdict_req, 1u, __ATOMIC_ACQ_REL);
    }
    if (reset && GC.fails) { GC.fails = 0; dirty = 1; }
    if (dirty) gvc_store("confirmed by the canvas");
}
#ifdef SCENE_TOL
// the scene the targets of this session belong to: 1 = the scan-out size, else the pitch of a scaled scene's depth
// target, 0 = not known (or not supported: treated as before)
static uint32_t gvc_scene_key(void)
{
    return g_scene.kind == SCENE_FULL || g_scene.kind == SCENE_PART ? 1u : g_scene.kind == SCENE_SCALED ? g_scene.pitch : 0u;
}
static int gvc_fits(uint32_t key)   // 1 = the loaded file is the one of that scene
{
    if (GC.size) return GC.size == key;
    if (key == 1u || GC.sp) return GC.sp == (key == 1u ? 0u : key);
    // no 'scene' line (an older file, or confirmed before a complete scan): the sizes of its targets tell
    if (GC.z.ok) return GC.z.pitch == key || (scene_near(GC.z.w, g_scene.w) && scene_near(GC.z.h, g_scene.h));
    if (GC.v.ok) return scene_near(GC.v.w, g_scene.w) || scene_near(2u * GC.v.w, g_scene.w);
    return !GC.none;   // 'none' without a size was said of the scan-out size
}
static void gvc_drop_z(void)   // a seeded depth target of another scene size: nothing is counted, the scanner goes on
{
    if (!__atomic_load_n(&Z.ok, __ATOMIC_ACQUIRE) || !Z.seeded) return;
    uint32_t zg = z_write_begin();
    __atomic_store_n(&Z.ok, 0, __ATOMIC_RELEASE); Z.seeded = 0;
    __atomic_store_n(&Z.id, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&Z.want_scan, 1, __ATOMIC_RELEASE);
    z_write_end(zg);
}
// another file: seeded targets of the old one are dropped, nothing is counted; everything as at the start of a session
static void gvc_open(uint32_t size)
{
    int conf = GC.vconf;
    if (__atomic_load_n(&V.ok, __ATOMIC_ACQUIRE) && V.seeded) {
        __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
        __atomic_store_n(&V.ok, 0, __ATOMIC_RELEASE); V.seeded = 0; V.want_scan = 1;
        gvc_v_unseed();
        __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    }
    gvc_drop_z();
    memset(&GC, 0, sizeof(GC));
    GC.init = 1; GC.size = size;
    __atomic_store_n(&g_gvc_req, 0u, __ATOMIC_RELEASE);   // they were about the old file's targets
    g_mvw_ndead = 0; g_mvw_dead_gvc = 0; g_mvw_gaveup = 0;
    gvc_load();
    if (g_none_shut && !g_none_wait) { g_none_shut = 0; g_none_open = 1; }
    // the search went on without this record: what it tries now, not confirmed by the canvas, gives way to the decode that was
    if (!conf && GC.v.ok && GC.v.dec && g_gvwide_fg && __atomic_load_n(&V.ok, __ATOMIC_ACQUIRE) && V.wide && !V.seeded && !V.pinned &&
        !__atomic_load_n(&V.id, __ATOMIC_ACQUIRE) && !gvc_same_dec(V.dec.ax, V.dec.ay, V.dec.bx, V.dec.by)) {   // the same decode at a new address stays
        __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
        __atomic_store_n(&V.ok, 0, __ATOMIC_RELEASE); V.want_scan = 1;
        __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
        lg("gvcache: decode '%s' of %010llx was only tried so far: the stored '%s' of this scene size takes its place\n", V.dec.name,
           (unsigned long long)V.addr, GC.v.dname);
    }
}
static void gvc_scene(uint64_t now)
{
    uint32_t key = gvc_scene_key();
    if (!key) {
        if (Z.seeded && gvc_odd(Z.w, Z.d.pitch)) gvc_drop_z();
        // a title with records of two sizes and both targets seeded: the scans go on until one tells the size
        if (gvc_scene_unknown() && V.ok && Z.ok && now - P.t_scan > GVS_SEARCH_EMPTY_MAX) P.t_scan = 0;
        return;
    }
    if (GC.size && GC.size == key) return;
    if (GC.size) gvc_open(0u);   // the scene changed again: the first file may be the one
    if (gvc_fits(key)) {
        uint32_t sp = key == 1u ? 0u : key;
        int dirty = GC.sp != sp || (GC.last && GC.last != key);
        GC.sp = sp;
        if (GC.last) GC.last = key;
        if (GC.held) { GC.held = 0; GC.vconf = GC.zconf = 0; }   // now the confirmed targets can be stored
        if (dirty && GC.file) gvc_store("scene size");
        return;
    }
    lg("gvcache: %s belongs to another scene size: kept, not used for %ux%u\n", GC.path, g_scene.w, g_scene.h);
    GC.last = key;
    if (GC.file) gvc_store("another scene size this session");
    gvc_open(key);
}
static void gvc_load_first(void)   // the start of a session: the file of the scene size the last one had
{
    gvc_load();
    uint32_t last = GC.last;
    if (!last || last == (GC.sp ? GC.sp : 1u)) return;
    gvc_open(last);
    if (!GC.file) gvc_open(0u);
}
#else
static void gvc_scene(uint64_t now) { (void)now; }
static void gvc_load_first(void) { gvc_load(); }
#endif
static void gvc_tick(uint64_t now)
{
    if (g_scan_only || (!g_zfg && !g_mvfg && !g_camcb) || !g_appver[0]) return;
    if (!GC.init) {
        GC.init = 1;
#ifdef MVW_DEAD_N
        g_mvw_retry_pend = 0; g_mvw_lent = 0; g_mvw_retry_done = 0; g_mvw_dead_gvc = 0;
#endif
        gvc_load_first();
    }
    gvc_scene(now);
    gvc_none(GVC_SCENE_TOLD);
    uint32_t req = __atomic_exchange_n(&g_gvc_req, 0u, __ATOMIC_ACQ_REL);
    if (req & GVC_REQ_V_FAILED) gvc_failed(now, 0);
    if (req & GVC_REQ_Z_FAILED) gvc_failed(now, 1);
    if ((req & GVC_REQ_V_DROP) && GC.v.ok && !gvc_odd(GC.v.w, GC.v.pitch) &&
        __atomic_load_n(&g_gvc_drop_addr, __ATOMIC_ACQUIRE) == GC.v.addr &&
        gvc_same_dec(g_gvc_drop_dec[0], g_gvc_drop_dec[1], g_gvc_drop_dec[2], g_gvc_drop_dec[3])) {
        memset(&GC.v, 0, sizeof(GC.v)); GC.vconf = 0; GC.v_f0 = GC.v_dec = 0;
        if (GC.file) gvc_store("revoked decode");
    }
    if (req & GVC_REQ_V_UNREADABLE) gvc_unreadable(now, 0);
    if (req & GVC_REQ_Z_UNREADABLE) gvc_unreadable(now, 1);
    if (req & GVC_REQ_V_BAN) {
        int dirty_ban = 0;
        uint64_t ba = __atomic_load_n(&g_gvc_ban_addr, __ATOMIC_ACQUIRE);
        if ((!GC.v.ok || GC.v.addr != ba) && gvc_ban_add(ba)) dirty_ban = 1;
#ifdef MVW_DEAD_N
        for (uint32_t i = 0; i < g_mvw_ndead && i < MVW_DEAD_N; i++)
            if ((!GC.v.ok || GC.v.addr != g_mvw_dead[i]) && gvc_ban_add(g_mvw_dead[i])) dirty_ban = 1;
#endif
        if (dirty_ban) gvc_store("candidate banned");
    }
    if ((req & GVC_REQ_V_BAN_CLEAR) && (GC.nban || GC.vfails)) {
        GC.nban = 0;
        GC.vfails = 0;
        if (!GC.v.ok && !GC.z.ok && !(g_camcb && g_gvc_cam[0])) {
            if (GC.file) gvc_fs_unlink(GC.path);
            GC.file = 0;
        } else {
            gvc_store("all candidates banned -> cleared");
        }
    }
    if ((req & GVC_REQ_V_NONE) && !GC.v.ok) { GC.none++; gvc_store("searched to the end in play, no vectors"); }
    if ((req & GVC_REQ_V_GIVEUP) && !GC.nban) { GC.vfails++; gvc_store("velocity search gave up"); }
    gvc_confirm();
    if (GC.z.ok && GC.file && !GC.z.moves && Z.ok && GC.z.pitch == Z.d.pitch && GC.z.w == Z.w && GC.z.h == Z.h && zv_stored()) { GC.z.moves = 1; gvc_store("the depth target moves"); }
    if (g_camcb && g_gvc_cam_dirty) { g_gvc_cam_dirty = 0; gvc_store("camera confirmed"); }
    if (g_probe_idle || !GC.file || g_scan_done) return;   // gv_scan gave up: no target any more this session
#ifdef SCENE_MOVE_US
    if (g_scene_moved || g_scene_ask) return;   // the record may be the one of the old size
#endif
    if (GC.v.ok && GC.v.fmt == 9u && !g_sqv.want) g_sqv.want = 1;
    if (g_mvfg && !gvc_mv_done() && GC.v.ok && !V.ok && (GC.v.fmt != 9u || (g_sqv.ready > 0 && g_sqv.pc && !g_sqv.out)) && now >= GC.v_retry && GC.v_unread < GVC_UNREAD_MAX && !(g_uv_gone && uv_is(GC.v.addr))) gvc_seed_v();
    if (g_zfg && GC.z.ok && !Z.ok && now >= GC.z_retry && GC.z_unread < GVC_UNREAD_MAX &&
        !(Z.drs_n && GC.z.addr == Z.addr) && !gvc_odd(GC.z.w, GC.z.pitch)) gvc_seed_z();   // not the old size of a depth dropped because its size changes
}
// velfind.h: the canvas has proven the integer target of this name, in an earlier start or in this one
static int gvs_trusted_now(void);
static int uv_record(void); static int fv_known(const pm4_uv_t *u) { return uv_record() && GC.v.addr == UV_NAMEF(u->slot, u->d.num, u->d.fmt) && GC.v.pitch == u->d.pitch && GC.v.alloch == u->d.alloc_h; }
static int uv_record(void) { return GC.file && GC.v.ok && GC.v.dec && uv_is(GC.v.addr); }
// a look has seen it: it is seeded at once, also in the place of a candidate that has not proven anything. gvc_tick waits until there is none, and
// one candidate after the other kept it out for ten minutes (CUSA08609). The other one keeps its decode for its next turn
static int uv_take(const pm4_uv_t *u, uint64_t name)
{
    if (!uv_record() || GC.v.addr != name || (GC.v.fmt == 9u && g_sqv.ready <= 0) || GC.v.pitch != u->d.pitch || GC.v.alloch != u->d.alloc_h) return 0;
    g_uv_gone = 0;
    if (g_probe_idle || g_scan_done || gvc_mv_done() || __atomic_load_n(&V.id, __ATOMIC_ACQUIRE) || GC.v_unread >= GVC_UNREAD_MAX ||
        sceKernelGetProcessTime() < GC.v_retry || gvs_trusted_now()) return 0;
#ifdef SCENE_MOVE_US
    if (g_scene_moved || g_scene_ask) return 0;
#endif
    if (V.ok) {
        lg("VELFIND %010llx is proven and in the frame: it takes the place of %010llx, which is not\n", (unsigned long long)name, (unsigned long long)V.addr);
        __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
        __atomic_store_n(&V.ok, 0, __ATOMIC_RELEASE); V.seeded = 0;
        __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    }
    gvc_seed_v();
    return V.ok;
}
// ---- gvcache end
// velfind.h: the target in the check or in use lies where a look has seen colour slot k of a depth pass, and the search of the lists finds it there: its name
// takes the place of the address. All that is known of it stays, with the decode in the check and the proof, and no frame is lost. here = 0: a look has seen it at that
// address and now it lies elsewhere. Then it is judged anew, a decode that was proven or named by the fit first. The record goes along. 1: done
#if GV_FIT
static void fv_dec_first(uint64_t name, const gvw_dec_t *d)   // gvf_hyps puts it in front of the list
{
    int j = gvf_ord_find(name);
    for (int i = 0; i < MVW_N && j < 0; i++) if (!g_gvf_ord[i].n) j = i;
    if (j < 0) return;
    g_gvf_ord[j].base = name; g_gvf_ord[j].n = 1; g_gvf_ord[j].at[0] = 0; g_gvf_ord[j].dec[0] = *d;
}
#endif
static int fv_lift(const pm4_uv_t *u, uint32_t draws)
{
    const uint64_t old = V.addr, name = uv_name(u);
    const uint32_t gen = __atomic_load_n(&V.gen, __ATOMIC_ACQUIRE);
    if (!g_gvwide_fg || !V.ok || !V.wide || V.pinned || V.d.depth || V.d.num != 7u || V.d.fmt != u->d.fmt || V.d.pitch != u->d.pitch || V.d.tile != u->d.tile ||
        V.w != u->w || V.h != u->h || draws < GVW_GAME_DRAWS || v4_dead(name)) return 0;
    const int here = old == u->base, id = __atomic_load_n(&V.id, __ATOMIC_ACQUIRE);
    int first = V.seeded || id;   // its decode is tried first
#if GV_FIT
    first |= __atomic_load_n(&g_gvf_bk_gen, __ATOMIC_ACQUIRE) == gen && g_gvf_bk;
#endif
    if (!here && !g_mvsearch) return 0;
    lg("VELFLOAT %010llx: colour %u, %s FLOAT %ux%u, known as %010llx, lies at %010llx%s: by its name from here on, decode '%s'%s\n", (unsigned long long)name, u->slot,
       VEL_FMT(u->d.fmt), u->w, u->h, (unsigned long long)old, (unsigned long long)u->base, here ? ", where the search finds it too" : " now", V.dec.name,
       here ? " and all that is known of it stay" : first ? " first" : " was only tried so far");
    gvw_note("NAME %010llx was %010llx, '%s'%s\n", (unsigned long long)name, (unsigned long long)old, V.dec.name, here ? " kept" : first ? " first" : "");
    for (int k = g_mvc_n - 1; k >= 0; k--) if (g_mvc[k].base == old) {
        for (g_mvc_n--; k < g_mvc_n; k++) g_mvc[k] = g_mvc[k + 1];
        break;
    }
    if (GC.v.ok && GC.v.addr == old && GC.v.fmt == u->d.fmt && GC.v.num == 7u && GC.v.pitch == u->d.pitch && GC.v.dec) {
        GC.v.addr = name; GC.v.alloch = u->d.alloc_h; GC.v.weak = 1;
        if (GC.file) gvc_store("by its name");
    }
    const gvw_dec_t dec = V.dec;
    if (!here) {
        mvw_reset_cand(old);
        mvw_set_hyp(name, 0);
#if GV_FIT
        if (first) fv_dec_first(name, &dec);
#endif
        if (g_vn_trust_addr == old) g_vn_trust_addr = 0;
        __atomic_store_n(&V.id, 0, __ATOMIC_RELEASE); V.seeded = 0;
        __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
        __atomic_store_n(&V.ok, 0, __ATOMIC_RELEASE);
        __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
        uv_candidate(u, draws);
        return 1;
    }
    (void)uv_entry(u, draws);
    mvw_set_hyp(name, 0);
#if GV_FIT
    if (g_gvf_addr == old) g_gvf_addr = name;
    for (int i = 0; i < MVW_N; i++) if (g_gvf_ord[i].base == old) g_gvf_ord[i].n = 0;
    fv_dec_first(name, &dec);
#endif
    for (uint32_t i = 0; i < g_sum_n; i++) if (g_sum[i].base == old) g_sum[i].base = name;
    if (g_vn_trust_addr == old) g_vn_trust_addr = name;
    // the generation stays, and with it the proof: whoever reads the address now or a moment ago is led to the same memory
    V.hyp = 0; V.weak = 1; V.d.alloc_h = u->d.alloc_h;
    __atomic_store_n(&V.addr, name, __ATOMIC_RELEASE);
    g_vf.fix = old;
    return 1;
}
// velfind.h: a FLOAT target moves. What the scanner took for it by an address, the target in the check or in use, and the record: all of it is out
static void fv_drop_fixed(void)
{
    uint32_t n = 0, vs = 0u;
    // the target in the check is judged by the slots it was seen in, as the candidates are: with 0 it went out here and its candidate stayed,
    // so the next pick took it again, five times a second for good (CUSA10213, 08cd0a0000)
    for (int k = 0; k < g_mvc_n; k++) if (g_mvc[k].base == V.addr && g_mvc[k].wdraws) vs = g_mvc[k].slots;
    for (int k = g_mvc_n - 1; k >= 0; k--) if (fv_fixed(g_mvc[k].base, &g_mvc[k].d, g_mvc[k].wdraws ? g_mvc[k].slots : 0u)) { v4_forget(k); n++; }
    const int v = V.ok && fv_fixed(V.addr, &V.d, vs);
    if (n || v) lg("VELFLOAT out: %u candidates%s%s\n", n, v ? ", the target in use or in the check" : "", GC.v.ok && !uv_is(GC.v.addr) && GC.v.num == 7u ? ", and the record is looked at" : "");
    if (v) {
        if (g_vn_trust_addr && g_vn_trust_addr == V.addr) { g_vn_trust_addr = 0; vn_event(VN_LOST, 0, 0); }
        __atomic_store_n(&V.id, 0, __ATOMIC_RELEASE);
        __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
        __atomic_store_n(&V.ok, 0, __ATOMIC_RELEASE); V.seeded = 0; V.pinned = 0; V.id_miss = 0u; V.lost++;
        __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
        V.want_scan = 1;
    }
    if (n || v) g_mvw_gaveup = 0;   // its decodes were judged on other memory
    pm4_desc_t d; memset(&d, 0, sizeof(d));
    d.fmt = GC.v.fmt; d.num = GC.v.num; d.pitch = GC.v.pitch; d.alloc_h = GC.v.alloch;
    if (GC.v.ok && fv_fixed(GC.v.addr, &d, GC.v.addr == V.addr ? vs : 0u)) {
        lg("gvcache: the velocity %010llx of the record is a target that moves: out\n", (unsigned long long)GC.v.addr);
        memset(&GC.v, 0, sizeof(GC.v)); GC.vconf = 0; GC.v_f0 = GC.v_dec = 0; GC.fails = 0;
        if (GC.file) gvc_store("a target that moves");
    }
}
// another rectangle: a target in the check begins with its first decode again (it was judged at the wrong places), one the canvas has proven stays
static void sr_tick(void)
{
    static uint32_t seen; static int ready;
    __atomic_store_n(&scene_rect_wh, g_sr.st != SR_NONE ? g_sr.wh : 0u, __ATOMIC_RELEASE);
    if (g_sr.dirty) {
        g_sr.dirty = 0;
        if (GC.file) gvc_store("the scene's place in the picture");
    }
    if (g_sr.ser == seen && g_sr.ready == ready) return;
    seen = g_sr.ser; ready = g_sr.ready;
    if (!ready || !V.ok || gvs_trusted_now() || (!V.seeded && __atomic_load_n(&V.id, __ATOMIC_ACQUIRE))) return;   // a seeded one has an id from the start
    mvw_set_hyp(V.addr, 0);
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    __atomic_store_n(&V.ok, 0, __ATOMIC_RELEASE);
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    if (V.seeded) { V.seeded = 0; if (GC.v.ok && GC.v.addr == V.addr) gvc_seed_v(); }
    else if (g_mvc_n > 0) mvfg_pick();
}
// canvas (submit thread). 1: r = {x, y, w, h} of the scene in the picture; 0: it fills it, or nobody knows; -1: between two rectangles, no vectors now
int gv_scene_rect(float r[4], uint32_t *ser)
{
    const int st = __atomic_load_n(&g_sr.st, __ATOMIC_ACQUIRE);
    const uint32_t s = g_sr.ser, xy = g_sr.xy, wh = g_sr.wh;
    if (st == SR_NONE || !wh || g_dw != 1920u || g_dh != 1080u) return 0;   // the canvas works at that size
    if (st == SR_MOVES) return -1;
    r[0] = (float)(xy >> 16); r[1] = (float)(xy & 0xFFFFu); r[2] = (float)(wh >> 16); r[3] = (float)(wh & 0xFFFFu);
    *ser = s;
    return __atomic_load_n(&g_sr.st, __ATOMIC_ACQUIRE) == SR_SET && g_sr.ser == s ? 1 : -1;
}
int gv_scene_rect_wanted(void) { return sr_known() && g_mvfg && !g_scan_only; }
void gv_scene_rect_ready(int on) { __atomic_store_n(&g_sr.ready, on, __ATOMIC_RELEASE); }
int gv_mvfg_packed(void) { return g_gvwide_fg && g_mvw_cur && g_mvw_sq; }
int gv_packed_wanted(void) { return g_sqv.want && !g_sqv.ready && g_mvfg && !g_scan_only && !g_scan_done; }
void gv_packed_ready(int r) { __atomic_store_n(&g_sqv.ready, r, __ATOMIC_RELEASE); }
// the decode of the last wide target gives pixels of the scene as it lies in the picture (1), or a share of its size (0: times the rectangle's)
int gv_mvfg_wide_px(void)
{
    const char *n = g_mvw_name[0] == '-' ? g_mvw_name + 1 : g_mvw_name;
    return (!strncmp(n, "px", 2) && !strstr(n, "*s")) || !strncmp(n, "fit", 3);
}

// ---- depthfix: depth target choice (IO thread, probe_scan)
// z-tested draws (LESS / LEQUAL / GREATER / GEQUAL) or a CS depth copy: the game wrote this depth with geometry in the
// scanned frame. A target written only by ALWAYS / EQUAL / NEVER (a clear / copy of a menu or loading frame: CUSA13323
// 1504a08000 'draws 1 always 1' for 52 s in the menu) tells neither that it is the scene depth nor its Z direction.
static uint32_t z_tested(const pm4_rt_t *z)
{
    if ((z->flags & PM4RT_TSONLY) && !z->wdraws && !z->wzdraws && !(z->flags & PM4RT_ZCOPY)) return 0u;
    return z->zfunc[1] + z->zfunc[3] + z->zfunc[4] + z->zfunc[6];
}
// ZNOISE: the copy a game makes of its depth for its later passes is known from its T# only, its draws and its Z direction are the
// placeholders of pm4scan.c. Read by several passes of the frame it is worth a look
static int z_tsharp_only(const pm4_rt_t *z)
{
    return (z->flags & (PM4RT_TSONLY | PM4RT_SAMPLED | PM4RT_ZCOPY)) == (PM4RT_TSONLY | PM4RT_SAMPLED) && !z->wdraws && !z->wzdraws && z->d.tile < 8u;
}
static int z_read_by_two(const pm4_rt_t *z) { return z_tsharp_only(z) && z->samp_ps + z->samp_cs >= 2u; }
static int z_evidence(const pm4_rt_t *z) { return z_tested(z) > 0u || (z->flags & PM4RT_ZCOPY) != 0 || (z_tsharp_only(z) && Z.ok && Z.addr == z->base); }
// Read-only reversed-Z lookup (never mutates ZR), used by gvz_check_identity to avoid double-counting before z_pick.
static int z_rev_peek(const pm4_rt_t *z)
{
    uint64_t a = z->base;
    if (z_tsharp_only(z) && Z.ok && Z.addr == a) return Z.zrev;   // ZNOISE: a copy in use, its own draws say nothing
    int k = -1;
    for (int i = 0; i < ZR_N; i++) if (ZR[i].addr == a) k = i;
    uint32_t rv = z->zfunc[4] + z->zfunc[6], fw = z->zfunc[1] + z->zfunc[3];
    if (rv + fw) {
        if (k >= 0) {
            int sure = ZR[k].rev >= ZREV_SURE || ZR[k].fwd >= ZREV_SURE;
            int was = ZR[k].rev > ZR[k].fwd;
            if (!sure) return (ZR[k].rev + rv) > (ZR[k].fwd + fw);
            if ((rv > fw) != was && (was ? fw : rv) >= 4u * (was ? ZR[k].rev : ZR[k].fwd)) return rv > fw;
            return was;
        }
        return rv > fw;
    }
    if (k >= 0 && ZR[k].rev != ZR[k].fwd) return ZR[k].rev > ZR[k].fwd;
    if (Z.ok && Z.addr == a) return Z.zrev;
    if (ZP.ok && ZP.addr == a) return ZP.zrev;
    if (GC.z.ok && GC.z.addr == a) return GC.z.zrev;
    return 0;
}
// reversed Z of address a: decided once with confidence from the summed z-tested draws of every scan (ZR); a frame
// without z-tested draws keeps what is known (ZR, the current target, the scanner cache, gvcache), else normal
static int z_rev_of(const pm4_rt_t *z)
{
    if (z_tsharp_only(z) && Z.ok && Z.addr == z->base) return Z.zrev;   // ZNOISE: a copy in use
    uint64_t a = z->base;
    int k = -1;
    for (int i = 0; i < ZR_N; i++) if (ZR[i].addr == a) k = i;
    uint32_t rv = z->zfunc[4] + z->zfunc[6], fw = z->zfunc[1] + z->zfunc[3];
    if (rv + fw) {
        if (k < 0) { k = (int)(g_zr_next++ % ZR_N); ZR[k].addr = a; ZR[k].rev = ZR[k].fwd = 0; }
        int sure = ZR[k].rev >= ZREV_SURE || ZR[k].fwd >= ZREV_SURE;
        int was = ZR[k].rev > ZR[k].fwd;
        if (!sure) { ZR[k].rev += rv; ZR[k].fwd += fw; }
        else if ((rv > fw) != was && (was ? fw : rv) >= 4u * (was ? ZR[k].rev : ZR[k].fwd)) {   // overwhelming opposite
            ZR[k].rev = rv; ZR[k].fwd = fw;
        }
        return ZR[k].rev > ZR[k].fwd;
    }
    if (k >= 0 && ZR[k].rev != ZR[k].fwd) return ZR[k].rev > ZR[k].fwd;
    if (Z.ok && Z.addr == a) return Z.zrev;
    if (ZP.ok && ZP.addr == a) return ZP.zrev;
    if (GC.z.ok && GC.z.addr == a) return GC.z.zrev;
    return 0;
}
// zuse: what the canvas can read (canvas_live.h MV_GATE: z_size) - display-size Z32F / Z16 without MSAA. A depth target
// of another size is no depth for the frame generator: beta14 CUSA13323 took the 960x540 depth a half-resolution pass
// reads next to the velocity target ('depth choice: this depth first'), the scanner counted both targets as found and
// slept for ZFG_REFRESH_US, and the checks of the velocity target stood idle for 121 s (MV_GATE z_size).
// first choice: 1920x1080, or the size of a scaled scene
static int z_usable_first(const pm4_rt_t *z)
{
    uint32_t sw = 1920u, sh = 1080u;
    if (scene_scaled()) scene_size(&sw, &sh);
    return !(z->flags & PM4RT_MSAA) && z->w == sw && z->h == sh && (z->d.fmt >= 1u && z->d.fmt <= 3u);
}
static int z_drs_usable_wh(uint32_t w, uint32_t h, uint32_t fmt)
{
    return fmt >= 1u && fmt <= 3u && z_size_usable(w, h);
}
static int z_usable(const pm4_rt_t *z)
{
    return !(z->flags & PM4RT_MSAA) && z_drs_usable_wh(z->w, z->h, z->d.fmt);
}
static void gvz_check_identity(const pm4_frame_t *f, int complete_game_scan)
{
    if (!g_zfg || !complete_game_scan || !__atomic_load_n(&Z.ok, __ATOMIC_ACQUIRE)) return;
    int exact_match = 0, diff_d = 0, drs_cand = 0;
    uint32_t drs_w = 0u, drs_h = 0u;
    const char *why = NULL;   // set: the target is dropped
    for (uint32_t i = 0; i < f->nrt; i++) {
        const pm4_rt_t *r = &f->rt[i];
        if (r->d.depth && !(r->flags & PM4RT_MSAA) && zv_name(&r->d, r->w, r->h) && zv_name(&Z.d, Z.w, Z.h)) exact_match = 1;   // it moves
        if (!r->d.depth || r->base != Z.addr) continue;
        uint32_t r_tt = 0u, r_tp = 0u;
        int tok = pm4_rt_game_tsharp(r, &r_tt, &r_tp);
        uint32_t r_pitch = tok ? r_tp : r->d.pitch;
        uint32_t r_tile = tok ? r_tt : r->d.tile;
        // the published target is single-sample (Z.ok needs it): an MSAA surface at the address is another one. The T#
        // pitch / tile decide only whether another size is the same allocation (DRS): the game may bind the same depth
        // through a T# with another pitch (tester logs: 1920x1080, DB pitch 2048, T# pitch 1024 or 6152)
        if (!(r->flags & PM4RT_MSAA) && r->d.fmt == Z.d.fmt) {
            if (r->w == Z.w && r->h == Z.h) {
                exact_match = 1;
            } else if (r_pitch == Z.d.pitch && r_tile == Z.d.tile && (z_tested(r) > 0u || z_tsharp_only(r)) && z_rev_peek(r) == Z.zrev &&
                       z_drs_usable_wh(r->w, r->h, r->d.fmt)) {
                if (!drs_cand) {
                    drs_cand = 1;
                    drs_w = r->w;
                    drs_h = r->h;
                }
            } else {
                diff_d = 1;
            }
        } else {
            diff_d = 1;
        }
    }
    if (exact_match) {
        Z.id_miss = 0u;
        Z.drs_n = 0u; Z.drs_w = 0u; Z.drs_h = 0u;
    } else if (drs_cand) {
        Z.id_miss = 0u;
        if (Z.drs_w != drs_w || Z.drs_h != drs_h) {
            Z.drs_w = drs_w; Z.drs_h = drs_h;
            if (++Z.drs_n >= 3u) why = "another size in each of 3 game scans";
        } else {
            /* Update w/h under Z.drs_seq without bumping Z.gen so cv_zcheck preserves CV_Z_PROVEN across DRS resizes. */
            __atomic_add_fetch(&Z.drs_seq, 1u, __ATOMIC_ACQ_REL);
            Z.w = drs_w;
            Z.h = drs_h;
            Z.id_miss = 0u;
            Z.drs_n = 0u; Z.drs_w = 0u; Z.drs_h = 0u;
            __atomic_store_n(&Z.id, 0, __ATOMIC_RELEASE);
            __atomic_add_fetch(&Z.drs_seq, 1u, __ATOMIC_ACQ_REL);
            ZP.ok = 0;
            ZP.good0 = __atomic_load_n(&g_gvc_zgood, __ATOMIC_ACQUIRE);
            g_zsw_addr = 0; g_zsw_n = 0;
            g_zsw_gen = __atomic_load_n(&Z.gen, __ATOMIC_ACQUIRE);
            lg("GVZ depth target DRS resized in place: %010llx -> %ux%u (2 scans)\n",
               (unsigned long long)Z.addr, drs_w, drs_h);
        }
    } else if (diff_d || ++Z.id_miss >= 2u) {
        why = diff_d ? "another size / format at its address" : "absent in 2 game scans";
        Z.drs_n = 0u;
    }
    if (why) {   // Z.drs_n stays 3 after a size that never settled: see probe_scan and gvc_tick
        uint32_t zg = z_write_begin();
        __atomic_store_n(&Z.ok, 0, __ATOMIC_RELEASE);
        __atomic_store_n(&Z.id, 0, __ATOMIC_RELEASE);
        Z.seeded = 0; Z.id_miss = 0u; Z.drs_w = 0u; Z.drs_h = 0u; ZP.ok = 0;
        uint32_t lost = __atomic_add_fetch(&Z.lost, 1u, __ATOMIC_RELAXED);
        __atomic_store_n(&Z.want_scan, 1, __ATOMIC_RELEASE);
        z_write_end(zg);
        lg("GVZ depth target %010llx lost identity (%s): rescan (lost %u)\n", (unsigned long long)Z.addr, why, lost);
    }
}
// ZNOISE: every scan, a partial one too, notes the copies (the three that most passes read) before anybody asks for them, and where the drawn
// surface is while a copy is the target. One that the last scans did not show next to the drawn surface is forgotten
static void z_look_scan(const pm4_frame_t *f)
{
    for (uint32_t i = 0; g_zfg && i < f->nrt; i++) {
        const pm4_rt_t *z = &f->rt[i];
        if (z->d.depth && z_tested(z) > 0u && (z->base == g_znoise || (!g_znoise && Z.ok && z->base == Z.addr))) { g_zlook_scan++; break; }
    }
    for (uint32_t i = 0; g_zfg && i < f->nrt; i++) {
        const pm4_rt_t *z = &f->rt[i];
        if (!z->d.depth || !z_usable(z)) continue;
        pm4_desc_t d = z->d;
        uint32_t tt, tp, n = z->samp_ps + z->samp_cs;
        if (pm4_rt_game_tsharp(z, &tt, &tp)) { d.tile = tt; d.pitch = tp; }
        if (z_noise(z->base)) { if (z_tested(z) > 0u) z_look_put(0, z->base, &d, z->w, z->h, z_rev_peek(z), 0u); continue; }
        if (!z_read_by_two(z)) continue;
        int k = 0, low = 1;
        for (int j = 1; j < ZLOOK_N; j++) {
            if (g_zlook[j].addr == z->base) k = j;
            if (!g_zlook[j].addr || (g_zlook[low].addr && g_zlook[j].n < g_zlook[low].n)) low = j;
        }
        if (!k && (!g_zlook[low].addr || g_zlook[low].n < n)) k = low;
        if (k) z_look_put(k, z->base, &d, z->w, z->h, 0, n);
    }
    for (int j = 1; j < ZLOOK_N; j++)
        if (g_zlook[j].addr != Z.addr && g_zlook_scan - g_zlook[j].scan > ZLOOK_AGE) __atomic_store_n(&g_zlook[j].addr, 0u, __ATOMIC_RELEASE);
}
// IO tick: a look found depth, or found that the copy in use is none: that surface is the target from now on
static void z_adopt(void)
{
    int ok = __atomic_load_n(&Z.ok, __ATOMIC_ACQUIRE), k = 0;
    if (ok && (!g_znoise || z_noise(Z.addr))) z_look_put(0, Z.addr, &Z.d, Z.w, Z.h, Z.zrev, 0u);
    uint64_t a = __atomic_exchange_n(&g_zadopt, 0u, __ATOMIC_ACQ_REL);
    while (k < ZLOOK_N && g_zlook[k].addr != a) k++;
    if (!a || !ok || k == ZLOOK_N) return;
    const zlook_t l = g_zlook[k];
    int same = Z.addr == a, rev = k ? g_znoise_rev : l.zrev;
    uint32_t zg = z_write_begin();
    if (!same) {
        Z.d = l.d; Z.addr = a; Z.w = l.w; Z.h = l.h; Z.zrev = rev;
        Z.mem_addr = 0; Z.mem_frames = 0; Z.mem_good = 0;
    }
    Z.seeded = 0; Z.id_miss = 0u; Z.drs_w = 0u; Z.drs_h = 0u; Z.drs_n = 0u;
    __atomic_store_n(&Z.id, 0, __ATOMIC_RELEASE);   // one look is no proof: a new generation
    z_write_end(zg);
    if (ZP.addr == a) ZP.ok = 0;
    if (z_noise(a) && !g_zdrop) { z_noise_set(0u, 0); g_zback += !same; }
    g_zdrop = 0;
    g_zsw_addr = 0; g_zsw_n = 0; g_zsw_gen = 0;
    __atomic_store_n(&g_zst_on, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&Z.want_scan, 0, __ATOMIC_RELEASE);
    lg("GVZ depth target %010llx %ux%u: %s\n", (unsigned long long)a, l.w, l.h,
       same ? "a look found depth in its words: no flat depth any more"
            : k ? "the words of the noise target where it is readable: the game's readable copy is the target"
                : z_noise(a) ? "back to it, flat: what was taken for its copy holds other words" : "clean for long: the drawn surface is the target again");
}
// usable_only: 3 = one without depth now (z_noise), 1 = 1920x1080 or the scaled scene first, 2 = any ~16:9 960..3840x540..2160 Z32F/Z24/Z16 target the canvas can scale
// 4 = the shape of a picture (pm4_picture), which without g_zfg is asked for first; with it always. 5 = the shape of the scene's rectangle (scene_rect.h)
static int z_pick_pass(const pm4_frame_t *f, int use_rej, int usable_only)
{
    int bz = -1, bd = -1, bt = -1, bg = -1;
    uint32_t bg_zt = 0;
    for (uint32_t i = 0; i < f->nrt; i++) {
        const pm4_rt_t *z = &f->rt[i];
        if (!z->d.depth || (z_noise(z->base) && usable_only != 3) || ((g_zfg || usable_only == 4) && !pm4_picture(z->w, z->h))) continue;
        if (usable_only == 5 && !(sr_size(z->w, z->h) && z_evidence(z))) continue;
        if (usable_only == 3 && !(z_noise(z->base) && (z_usable_first(z) || z_usable(z)) && z_evidence(z))) continue;
        if (usable_only == 1 && !(z_usable_first(z) && z_evidence(z))) continue;
        if (usable_only == 2 && !(z_usable(z) && z_evidence(z))) continue;
        if (use_rej && z_rej_match(z->base, z->d.fmt, z->w, z->h, z_rev_of(z))) continue;
        if (z->score >= 50 && (bz < 0 || z->score > f->rt[bz].score)) bz = (int)i;
        if (z->w >= 640u && (bd < 0 || z->zdraws > f->rt[bd].zdraws)) bd = (int)i;
        if (g_taa_boost && g_taa_depth && z->base == g_taa_depth && z->w >= 640u && !(z->flags & PM4RT_MSAA)) bt = (int)i;
        if (z->w >= 640u && z->h >= 360u && g_dw && g_dh && !(z->flags & PM4RT_MSAA)) {
            uint64_t x = (uint64_t)z->w * g_dh, y = (uint64_t)z->h * g_dw;
            if ((x > y ? x - y : y - x) * 5u <= y && z_tested(z) > bg_zt) { bg = (int)i; bg_zt = z_tested(z); }
        }
    }
    if (bt >= 0) return bt;
    if (bz < 0) bz = bd;
    if (bg >= 0 && bz >= 0 && bg != bz && bg_zt >= 4u * z_tested(&f->rt[bz]) && bg_zt >= 16u) return bg;
    return bz;
}
static int z_pick(const pm4_frame_t *f)
{
    // zuse: prefer 1920x1080 (or the scaled scene's) geometry depth first when present (e.g. CUSA13323 full depth over 960x540 half depth),
    // then any ~16:9 960..3840x540..2160 Z32F/Z24/Z16 geometry depth (900p / 720p / DRS / Pro >1080p)!
    if (g_zfg) {
        for (uint32_t i = 0; g_znoise && Z.ok && !z_noise(Z.addr) && i < f->nrt; i++)   // ZNOISE: a copy in use, as long as it is there
            if (f->rt[i].d.depth && f->rt[i].base == Z.addr) return (int)i;
        int u1 = z_pick_pass(f, 1, 1);
        if (u1 < 0) u1 = z_pick_pass(f, 1, 2);
        if (u1 >= 0) return u1;
        // ZNOISE: nothing better than a flat one: the vectors need a target. One the canvas cannot read would end the search
        if (g_znoise) return z_pick_pass(f, 0, 3);
    }
    int r = z_pick_pass(f, 1, 5);
    if (r < 0) r = z_pick_pass(f, 1, 4);
    if (r < 0 && !g_zfg) r = z_pick_pass(f, 1, 0);
    if (r >= 0) return r;
    int all_rej = z_pick_pass(f, 0, 0);
    if (all_rej >= 0 && !f->abort && f->draws >= GVW_GAME_DRAWS && z_evidence(&f->rt[all_rej])) {
        memset(g_zrej, 0, sizeof(g_zrej));
        return z_pick_pass(f, 1, 0);
    }
    return -1;
}
// the proven depth target (ZP): the current target after GVC_CONFIRM plausible canvas frames in one generation
static void zp_tick(void)
{
    if (!g_zfg) return;
    uint32_t g = __atomic_load_n(&Z.gen, __ATOMIC_ACQUIRE), good = __atomic_load_n(&g_gvc_zgood, __ATOMIC_ACQUIRE);
    if ((g & 1u) || !__atomic_load_n(&Z.ok, __ATOMIC_ACQUIRE)) return;
    if (ZP.gen != g) { ZP.gen = g; ZP.good0 = good; return; }
    if (good - ZP.good0 < GVC_CONFIRM) return;
    if (!ZP.ok || ZP.addr != Z.addr || ZP.zrev != Z.zrev)
        lg("GVZ depth target %010llx proven: %u plausible canvas frames (%s Z)\n", (unsigned long long)Z.addr,
           good - ZP.good0, Z.zrev ? "reversed" : "normal");
    __atomic_store_n(&Z.id, 1, __ATOMIC_RELEASE);
    ZP.ok = 1; ZP.d = Z.d; ZP.addr = Z.addr; ZP.w = Z.w; ZP.h = Z.h; ZP.zrev = Z.zrev;
}
// ---- depthfix end


// /data/bb_probe/gvw-<CUSA>.txt: append the queued notes (IO thread)
static void gvw_flush(void)
{
    static int init = 0;
    static char path[96];
    static size_t fsz = 0;   // bytes in the file: over GVW_FILE_MAX (at the start or during the session) -> .old
    if (__atomic_load_n(&g_gvwn.head, __ATOMIC_ACQUIRE) == g_gvwn.tail || !g_title[0]) return;
    FILE *o = NULL;
    if (!init) {
        init = 1;
        snprintf(path, sizeof(path), GV_DIR "/gvw-%s.txt", g_title);
        FILE *r = fopen(path, "r");
        if (r) {
            char b[1024];
            size_t k;
            while (fsz <= GVW_FILE_MAX && (k = fread(b, 1, sizeof(b), r)) > 0) fsz += k;
            fclose(r);
        }
    }
    int head = fsz == 0 || init == 1;
    if (fsz > GVW_FILE_MAX) {
        char old[104];
        snprintf(old, sizeof(old), GV_DIR "/gvw-%s.old.txt", g_title);
        sceKernelUnlink(old);
        rename(path, old);
        fsz = 0; head = 1;
    }
    init = 2;
    o = fopen(path, "a");
    if (o && head) {
        int k = fprintf(o, "---- session: title %s ver %s (gvwalk notes: TRY / FAIL / DONE / TRUSTED / CONFIRMED / GIVE UP / "
                           "window / walk)\n", g_title, g_appver);
        if (k > 0) fsz += (size_t)k;
    }
    for (;;) {
        char line[GVW_NOTE_LEN];
        while (__atomic_exchange_n(&g_gvwn.lock, 1u, __ATOMIC_ACQUIRE)) {}
        int have = g_gvwn.tail != g_gvwn.head;
        if (have) { memcpy(line, g_gvwn.line[g_gvwn.tail % GVW_NOTE_N], sizeof(line)); g_gvwn.tail++; }
        uint32_t lost = g_gvwn.lost;
        g_gvwn.lost = 0;
        __atomic_store_n(&g_gvwn.lock, 0u, __ATOMIC_RELEASE);
        if (o && lost) fprintf(o, "(%u notes lost: queue full)\n", lost);
        if (!have) break;
        if (o) { int k = fprintf(o, "%s", line); if (k > 0) fsz += (size_t)k; }
        slog_printf("gvw:%s", line);   // the scan log keeps them too (gvw-*.txt rotates at 48 KB)
    }
    if (o) fclose(o);
}

static void gvs_tick(uint64_t now);   // below: SUMMARY lines of a searched title, gv_scan bounds
static void gvs_prof_line(const char *s);
static void gvs_prof_flush(void);
void gv_zfg_invalid(uint32_t gen);

static int cam_searching_now(void)
{
    return g_camcb && !g_scan_only && !GCAM.off && !GCAM.stuck && !GCAM.trusted_any &&
           !__atomic_load_n(&GCAM.done, __ATOMIC_ACQUIRE);
}

static void gvs_finish_scan_stop(const char *why)
{
    __atomic_store_n(&g_scan_done, 1, __ATOMIC_RELEASE);
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    __atomic_store_n(&V.ok, 0, __ATOMIC_RELEASE);
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    uint32_t zg = z_write_begin();
    __atomic_store_n(&Z.ok, 0, __ATOMIC_RELEASE);
    z_write_end(zg);
    lg("GVS gv_scan: the search is over (%s): no scans, no game depth or vectors for the rest of this session\n", why);
}

static void gvs_cam_giveup(uint64_t now, const char *why)
{
    int cam_on = cam_searching_now();
    while (__atomic_exchange_n(&g_lock, 1u, __ATOMIC_ACQUIRE)) {}
    if (g_scan_state == 1) { pm4_resume_abort(&R.rs); g_scan_state = 0; }
    if (g_mvsearch)
        pm4_resume_policy(&R.rs, cam_on ? PM4_RS_PIECES_MAX : PM4_RS_PIECES, cam_on ? 3u : PM4_RS_GAP);
    __atomic_store_n(&GP.want, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&g_lock, 0u, __ATOMIC_RELEASE);
    if (cam_on) {
        g_cam_only_scan = 1;
        g_cam_only_t_last = now;
        g_cam_only_us = 0;
        g_cam_only_zero = 0;
        P.t_scan = P.scans ? now : 0;
        lg("GVS velocity search ended (%s): keeping depth alive, cam-only scan every 2.5 s until camera resolves\n", why);
        gvw_note("CAM-ONLY after velocity give-up: scan every 2.5 s while cam_cb searches\n");
        return;
    }
    if (g_gvscan && !g_egomo && !(g_camcb && GCAM.trusted_any)) {
        gvs_finish_scan_stop(why);
        return;
    }
    if (Z.ok && !P.t_scan) P.t_scan = now;
    lg("GVS velocity search ended (%s): slow depth refresh mode\n", why);
}

static void gvs_cam_only_tick(uint64_t now)
{
    if (!g_cam_only_scan) return;
    uint64_t dt = g_cam_only_t_last && now > g_cam_only_t_last ? now - g_cam_only_t_last : 0;
    g_cam_only_t_last = now;
    if (!g_probe_idle && !(g_gvscan && g_scan_blocked)) g_cam_only_us += dt;
    if (g_camcb && GCAM.trusted_any) {
        g_cam_only_scan = 0;
        return;
    }
    if (!cam_searching_now() || g_cam_only_zero >= 6u || g_cam_only_us >= (uint64_t)g_scan_min * 60000000ull) {
        const char *cwhy = !cam_searching_now() ? "cam_cb stopped"
                         : (g_cam_only_zero >= 6u ? "no camera CB in 6 game scans" : "cam-only time limit");
        g_cam_only_scan = 0;
        __atomic_store_n(&GCAM.done, 1, __ATOMIC_RELEASE);
        __atomic_store_n(&GCAM.want, 0, __ATOMIC_RELEASE);
        lg("GVS cam-only search ended (%s)\n", cwhy);
        gvw_note("CAM-ONLY ended: %s\n", cwhy);
        if (g_gvscan && !g_egomo) {
            gvs_finish_scan_stop(cwhy);
        } else {
            while (__atomic_exchange_n(&g_lock, 1u, __ATOMIC_ACQUIRE)) {}
            if (g_scan_state == 1) { pm4_resume_abort(&R.rs); g_scan_state = 0; }
            if (g_mvsearch) pm4_resume_policy(&R.rs, PM4_RS_PIECES, PM4_RS_GAP);
            __atomic_store_n(&g_lock, 0u, __ATOMIC_RELEASE);
            if (Z.ok && !P.t_scan) P.t_scan = now;
        }
    }
}

static int mv_confirmed_holding(void)
{
    if (!g_mvfg || g_scan_done || g_mv_done) return 0;
    uint32_t vg = __atomic_load_n(&V.gen, __ATOMIC_ACQUIRE);
    if ((vg & 1u) || !__atomic_load_n(&V.ok, __ATOMIC_ACQUIRE)) return 0;
    if (V.mem_addr == V.addr && !V.mem_good) return 0;
    if (v_stale_now()) return 0;
    if (g_zfg) {
        uint32_t zg = __atomic_load_n(&Z.gen, __ATOMIC_ACQUIRE);
        if ((zg & 1u) || !__atomic_load_n(&Z.ok, __ATOMIC_ACQUIRE)) return 0;
        if (Z.mem_addr == Z.addr && !Z.mem_good) return 0;
        if (z_stale_now()) return 0;   // DEPTHFIX-b: proven depth implausible for 90 frames -> slow depth rescan
    }
    if (GC.vconf && GC.vgen == vg) return 1;
    return gv_trust_window_ok(V.inf0, __atomic_load_n(&g_gvc_vgood, __ATOMIC_ACQUIRE) - V.good0);
}

static int cam_confirmed_holding(void)
{
    if (!g_camcb || !GCAM.trusted_any) return 0;
    if (g_cammv && !__atomic_load_n(&g_cammv_conf, __ATOMIC_ACQUIRE)) return 0;   // camnet: the canvas check first
    if (g_zfg && !g_scan_done) {
        uint32_t zg = __atomic_load_n(&Z.gen, __ATOMIC_ACQUIRE);
        if ((zg & 1u) || !__atomic_load_n(&Z.ok, __ATOMIC_ACQUIRE)) return 0;
        if (Z.mem_addr == Z.addr && !Z.mem_good) return 0;
        if (z_stale_now()) return 0;   // DEPTHFIX-b
    }
    return !g_mvfg || g_mv_done || g_mvw_gaveup || g_scan_done;
}

static int egomo_confirmed_holding(void)
{
    if (!g_egomo || !__atomic_load_n(&g_egomo_conf, __ATOMIC_ACQUIRE)) return 0;
    if (g_zfg && !g_scan_done) {
        uint32_t zg = __atomic_load_n(&Z.gen, __ATOMIC_ACQUIRE);
        if ((zg & 1u) || !__atomic_load_n(&Z.ok, __ATOMIC_ACQUIRE)) return 0;
        if (Z.mem_addr == Z.addr && !Z.mem_good) return 0;
        if (z_stale_now()) return 0;
    }
    return !g_mvfg || g_mv_done || g_mvw_gaveup || g_scan_done;
}

#include "gvevpack.h"   // evidence pack glue: uses the statics above, holds the LOCK while a part is captured

int gv_search_locked(void)
{
    return __atomic_load_n(&g_search_locked, __ATOMIC_ACQUIRE);
}

static void searchmode_set_locked(int locked)
{
    if (locked) {
        g_cam_only_scan = 0;
        while (__atomic_exchange_n(&g_lock, 1u, __ATOMIC_ACQUIRE)) {}
        __atomic_store_n(&g_search_locked, 1, __ATOMIC_RELEASE);
        __atomic_store_n(&g_search_slow, 0, __ATOMIC_RELEASE);   // R7: a new search after a later loss is fast again
        g_zero_slow = 0; g_zero_cand_gp = 0; g_zero_slow_z = 0;
        g_walk_stuck_boost = 0; g_walk_stuck_ev = 0;
        g_slow_cpu_us = 0; g_slow_act_us = 0;
        g_slow_walk_seen = __atomic_load_n(&g_scan_walk_us, __ATOMIC_RELAXED);
        if (g_scan_state == 1) { pm4_resume_abort(&R.rs); g_scan_state = 0; }
        R.begun = 0; R.mode = 0; R.incomplete = 0; R.val = 0;
        if (g_pd_cur >= 0) { __atomic_store_n(&g_pd[g_pd_cur].st, 0, __ATOMIC_RELEASE); g_pd_cur = -1; }
        pm4_defer_reset(&R.dq);
        g_late.state = 0;
        __atomic_store_n(&GP.want, 0, __ATOMIC_RELEASE);
        g_gp_pend = -1;
        __atomic_store_n(&GPS[0].st, 0, __ATOMIC_RELEASE);
        __atomic_store_n(&GPS[1].st, 0, __ATOMIC_RELEASE);
        GQ.fw_on = 0;
        __atomic_store_n(&GCAM.want, 0, __ATOMIC_RELEASE);
        g_gcm_pend = -1;
        __atomic_store_n(&GCS[0].st, 0, __ATOMIC_RELEASE);
        __atomic_store_n(&GCS[1].st, 0, __ATOMIC_RELEASE);
        if (g_gcc) pm4_defer_reset(&g_gcc->dq);
#if GV_FIT
        __atomic_store_n(&g_gvf_box.full, 0u, __ATOMIC_RELEASE);
        __atomic_store_n(&g_gvf_out, __atomic_load_n(&g_gvf_in, __ATOMIC_ACQUIRE), __ATOMIC_RELEASE);
#endif
        if (g_scan_only == 1) { g_scan_only = 2; g_scan_done = 1; }
        __atomic_store_n(&g_lock, 0u, __ATOMIC_RELEASE);
        lg("GVS SEARCH -> LOCKED: scanners off (walk, gvp, pairs, profile, cam)\n");
        gvw_note("SEARCH -> LOCKED: scanners off (walk, gvp, pairs, profile, cam)\n");
        gvs_prof_line("SEARCH -> LOCKED: scanners off (walk, gvp, pairs, profile, cam)");
        gvs_prof_flush();
        return;
    }
    int mv_done = __atomic_load_n(&g_mv_done, __ATOMIC_RELAXED) || __atomic_load_n(&g_search_slow, __ATOMIC_RELAXED);
    while (__atomic_exchange_n(&g_lock, 1u, __ATOMIC_ACQUIRE)) {}
    __atomic_store_n(&g_search_locked, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&GPS[0].st, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&GPS[1].st, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&GCS[0].st, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&GCS[1].st, 0, __ATOMIC_RELEASE);
    if (!g_scan_only && gv_resumable_walk())
        pm4_resume_policy(&R.rs, mv_done ? PM4_RS_PIECES : PM4_RS_PIECES_MAX, mv_done ? PM4_RS_GAP : GVS_SEARCH_GAP);
    __atomic_store_n(&g_lock, 0u, __ATOMIC_RELEASE);
    if (!mv_done && !__atomic_load_n(&Z.want_scan, __ATOMIC_ACQUIRE)) P.t_scan = 0;
    P.empty = 0; P.small = 0;
    g_scan_t_last = sceKernelGetProcessTime();
    lg("GVS LOCKED -> SEARCH: scanners on (walk, gvp, pairs, profile, cam)\n");
    gvw_note("LOCKED -> SEARCH: scanners on (walk, gvp, pairs, profile, cam)\n");
    gvs_prof_line("LOCKED -> SEARCH: scanners on (walk, gvp, pairs, profile, cam)");
    if (!g_scan_done) probe_tick();
}

static void searchmode_tick(uint64_t now)
{
    (void)now;
    if (g_scan_only) return;
    zp_tick();
    int cur = __atomic_load_n(&g_search_locked, __ATOMIC_ACQUIRE);
    if (cur && g_mvfg && V.ok && !V.seeded &&
        __atomic_load_n(&V.mem_addr, __ATOMIC_ACQUIRE) == V.addr &&
        !__atomic_load_n(&V.mem_good, __ATOMIC_RELAXED)) {
        uint64_t a = V.addr;
        int w = 0;
        for (int k = 0; k < g_mvc_n; k++) if (g_mvc[k].base != a) g_mvc[w++] = g_mvc[k];
        g_mvc_n = w;
        if (g_vn_trust_addr && g_vn_trust_addr == a) { g_vn_trust_addr = 0; vn_event(VN_LOST, 0, 0); }
        __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
        V.ok = 0; V.pinned = 0; V.id_miss = 0u; V.lost++;
        __atomic_store_n(&V.id, 0, __ATOMIC_RELEASE);
        __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
        V.want_scan = 1;
        lg("GVM velocity target %010llx unmapped: target dropped, rescan (lost %u)\n", (unsigned long long)a, V.lost);
    }
    if (g_zfg) {
        uint32_t zg = __atomic_load_n(&Z.gen, __ATOMIC_ACQUIRE);
        if (!(zg & 1u) && __atomic_load_n(&Z.ok, __ATOMIC_ACQUIRE) && !Z.seeded &&
            __atomic_load_n(&Z.mem_addr, __ATOMIC_ACQUIRE) == Z.addr && !__atomic_load_n(&Z.mem_good, __ATOMIC_RELAXED) &&
            __atomic_load_n(&Z.gen, __ATOMIC_ACQUIRE) == zg)
            gv_zfg_invalid(zg);
    }
    int want = !P.active && !g_mvw_retry_pend && (mv_confirmed_holding() || cam_confirmed_holding() || egomo_confirmed_holding());
    if (!want && cur && (z_stale_now() || v_stale_now())) {
        __atomic_store_n(&g_search_slow, 1, __ATOMIC_RELEASE);
        if (z_stale_now()) __atomic_store_n(&Z.want_scan, 1, __ATOMIC_RELEASE);
        if (v_stale_now()) V.want_scan = 1;
    }
    if (want && !cur) { if (!evp_hold_lock()) searchmode_set_locked(1); }   // evpack: <= 15 s once per title / build
    else if (!want && cur) searchmode_set_locked(0);
}

void gv_io_tick(void)
{
    if (g_probe) {
        uint64_t io_now = sceKernelGetProcessTime();
        if (g_live) evp_tick(io_now);   // evidence pack (gvevpack.h): before searchmode, which it may hold
        int locked = __atomic_load_n(&g_search_locked, __ATOMIC_ACQUIRE);
        if (g_live && !locked && g_camcb) gvcam_pre_probe_tick(io_now, &P.t_scan);
#if GV_FIT
        if (g_live && locked) mvinv_tick();
#endif
        // scan2 (review F1): gvcache first (seed / confirm / failure counts), then the scan state machine
        if (g_live) {
            if (g_zfg) z_adopt();
            scene_moved_tick(io_now);
            gvc_tick(io_now);
            none_reopen();
            sr_tick();
            if (!locked && mv_confirmed_holding()) {
                if (gv_resumable_walk() || g_sum_found_req || g_verdict_req || g_cam_only_scan) gvs_tick(io_now);
                searchmode_tick(io_now);
                locked = __atomic_load_n(&g_search_locked, __ATOMIC_ACQUIRE);
            }
            if (!locked || P.active) probe_tick();
        }
        // motion pairs (gvpairs.h): probes, PAIR records; never in scan-only, cam-only, post-giveup or LOCKED
        if (g_live && !g_scan_only && !g_cam_only_scan && !__atomic_load_n(&g_mv_done, __ATOMIC_ACQUIRE) &&
            !__atomic_load_n(&g_search_locked, __ATOMIC_ACQUIRE))
            gvp_tick(io_now);
        // cam_cb: inert in scan-only (gvcam_active() = 0); when LOCKED, runs only while freeing GVCAM memory
        if (g_live && g_camcb && (!__atomic_load_n(&g_search_locked, __ATOMIC_ACQUIRE) ||
            ((g_gcm || g_gcg) && (GCAM.trusted_any || g_scan_done || g_scan_only || __atomic_load_n(&GCAM.done, __ATOMIC_ACQUIRE)))))
            gvcam_tick(io_now, GC.init);
        if (g_live && g_camcb && g_gvc_cam_dirty) { g_gvc_cam_dirty = 0; gvc_store("camera confirmed"); }
        if (CF_RUN()) camfol_io_tick(io_now);
        if (g_live) campub_io_tick();   // CAMPUB: the camera path's one-time set-up for a title without game vectors
        if (g_camcap || g_camrun) camcap_io_tick(io_now);
        if (g_camraw) camraw_io_tick(io_now);
        if (g_egomo) egomo_io_tick(io_now);
        if (g_scan_only == 2) g_live = 0;
        if (g_live && (gv_resumable_walk() || g_sum_found_req || g_verdict_req || g_cam_only_scan)) gvs_tick(io_now);
        if (g_live) searchmode_tick(io_now);
        gvw_flush();
        return;
    }
    uint32_t L = g_letters;
    if (!g_live) {
        if ((L & GVL_ON) && g_started && g_gpu_ && g_off_gvc8 && gv_off_gv8 && gv_off_warp8g && gv_ensure_mem())
            g_live = 1;
        else
            return;
    }
    uint64_t now = sceKernelGetProcessTime();
    if (!(L & GVL_ON)) {   // 'v' / game_vectors=0 at runtime: everything off (memory stays reserved)
        if (S.cfg.vel_on || S.cfg.depth_on || S.st != ST_OFF) {
            S.depth_ok = 0; S.st = ST_OFF; cfg_for(NULL, NULL, 0);
            lg("GV off (game_vectors=0 / letter v removed)\n");
        }
        return;
    }
    if (S.st == ST_OFF) {
        S.st = ST_SCAN;
        S.t_log = 0;
    }
    if (!S.t_log) {
        S.t_log = now;
        {   // merged build: optional /data/bb_probe/gvbias "BIAS_G BIAS_Z" (gv8 bonuses, SAD units, 0..1023; default 48 96)
            int fd = sceKernelOpen(GV_DIR "/gvbias", 0, 0);
            if (fd >= 0) {
                char b[32] = { 0 };
                long n = (long)sceKernelRead(fd, b, 31);
                sceKernelClose(fd);
                unsigned bg = 0, bz = 0;
                if (n > 0 && sscanf(b, "%u %u", &bg, &bz) == 2 && bg <= 1023 && bz <= 1023) {
                    S.cfg.biasg = bg; S.cfg.biasz = bz; cfg_publish(&S.cfg);
                    lg("GV biases from gvbias: BIAS_G %u BIAS_Z %u\n", bg, bz);
                } else lg("GV gvbias file ignored (want two numbers 0..1023)\n");
            }
        }
        if (!(L & GVL_RECAL) && prof_read()) {
            S.have_prof = 1;
            S.st = ST_TRIAL;
            char nm[80]; cand_name(&S.prof_cand, nm, sizeof(nm));
            lg("GV profile loaded: %s, a %.5g %.5g b %.4g %.4g, sentinel %d: validating (hybrid off until 3 checks pass)\n", nm,
               S.prof.ax, S.prof.ay, S.prof.bx, S.prof.by, S.prof.sentinel);
            S.t_cand = now;
            S.cand_frame0 = R.frames;
            cfg_for(&S.prof_cand, &S.prof, 0);
            g_scan_state = 1;   // one scan anyway: depth target + the table for the log
        } else g_scan_state = 1;
    }
    if ((L & GVL_RECAL) && !(S.letters_seen & GVL_RECAL)) {
        S.st = ST_SCAN; S.nrej = 0; S.rescans = 0; S.have_prof = 0;
        cfg_for(NULL, NULL, 0); g_scan_state = 1;
        lg("GV recalibrate requested (r)\n");
    }
    if (L & GVL_RECAL) S.letters_seen |= GVL_RECAL; else S.letters_seen &= ~GVL_RECAL;
    if ((L & GVL_SCAN) && !(S.letters_seen & GVL_SCAN) && g_scan_state == 0) {
        if (S.st == ST_NONE) { S.st = ST_SCAN; S.nrej = 0; }
        g_scan_state = 1; lg("GV scan requested (s)\n");
    }
    if (L & GVL_SCAN) S.letters_seen |= GVL_SCAN; else S.letters_seen &= ~GVL_SCAN;
    if ((L & GVL_DUMP) && !(S.letters_seen & GVL_DUMP)) do_dump();
    if (!(L & GVL_DUMP)) S.letters_seen &= ~GVL_DUMP;
    if (g_scan_state == 2) { g_scan_state = 0; process_scan(); }   // clear first: process_scan() may re-arm the retry
    process_validation();
    // emergency shadow / unlock switch from the per-frame gv8 statistics (8 consecutive bad frames -> shadow, 16 -> rescan)
    if (!S.shadow && S.emerg_bad >= 8) {
        S.shadow = 1;
        lg("GV: game vectors failed photometric validation in 8 consecutive frames: shadow mode (flow only)\n");
    }
    if (S.shadow && S.st == ST_ACTIVE && S.emerg_bad >= 16) {
        lg("GV: 16 consecutive bad frames: unlocking velocity buffer and re-scanning\n");
        S.shadow = 0; S.emerg_bad = 0; S.passes = S.fails = 0;
        S.st = ST_SCAN; cfg_for(NULL, NULL, 0); g_scan_state = 1;
    }
    if (S.shadow && S.emerg_good >= 8) { S.shadow = 0; lg("GV: agreement back: hybrid on again\n"); }
    if (now - S.t_log > 4000000) { S.t_log = now; log_status(); }
    // per-frame tracking stopped by the watchdog: if the target always sat at the same address (or scan found a non-aliased base), copy it there
    if (R.wd_track_off && S.cfg.vel_on && !S.cfg.cap_fixed &&
        ((R.addr_same >= 8 && R.last_addr) || S.cfg.vscan_addr != 0)) {
        S.cfg.cap_fixed = 1;
        S.cfg.vfix = (R.addr_same >= 8 && R.last_addr) ? R.last_addr : S.cfg.vscan_addr;
        S.cfg.vfw = R.vw ? R.vw : S.cfg.vscan_w;
        S.cfg.vfh = R.vh ? R.vh : S.cfg.vscan_h;
        cfg_publish(&S.cfg);
        lg("GV: tracking off, using fixed end-of-frame copy at address %010llx (%ux%u)\n",
           (unsigned long long)S.cfg.vfix, S.cfg.vfw, S.cfg.vfh);
    }
    // nothing captured for 10 s (target not written, aliased and not cuttable, unreadable memory): give up on it
    if ((S.st == ST_CAL || S.st == ST_TRIAL) && S.snaps == 0 && S.t_cand && now > S.t_cand) {
        if (R.frames < S.cand_frame0 + 15u || (S.st == ST_TRIAL && S.last_scan_draws < 64u)) {
            S.t_cand = now;   // loading screen / menu / no frames rendered yet: hold timeout clock
            if (S.st == ST_TRIAL && S.last_scan_draws < 64u && g_scan_state == 0 && R.frames > S.last_scan_frame + 180u)
                g_scan_state = 1;
        } else if (now - S.t_cand > 10000000u) {
            if (S.st == ST_CAL) {
                cand_t *c = &S.cand[S.cur];
                c->state = -2;
                snprintf(c->why, sizeof(c->why), "never captured in 10 s (not written %u / uncuttable %u in the last window)", R.not_written, R.uncuttable);
                lg("GV rejected candidate %d: %s\n", S.cur + 1, c->why);
                next_candidate();
            } else {
                lg("GV profile target never captured in 10 s: scanning\n");
                S.st = ST_SCAN; cfg_for(NULL, NULL, 0); g_scan_state = 1; S.t_cand = 0;
            }
        }
    }
    switch (S.st) {
    case ST_CAL:
    case ST_TRIAL:
    case ST_ACTIVE: {
        // snapshots: every ~4th frame while calibrating / validating, every ~2 s when active
        uint64_t every = S.st == ST_ACTIVE ? 2000000u : 130000u;
        if (g_snap_state == 0 && now - S.t_req > every) { S.t_req = now; g_snap_state = 1; }
        if (S.st != ST_ACTIVE && g_val_state == 0 && (S.snaps % 16u) == 8u) g_val_state = 1;
        if (!snap_ready()) {
            if (S.st == ST_CAL && R.frames > 0 && S.snaps == 0 && now - S.t_req < every) {}
            break;
        }
        S.snaps++;
        if (S.st == ST_CAL && (g_letters & GVL_VIZ) && (S.snaps % 8u) == 1u) view_norm(g_snapm->snap);
        if (S.st == ST_CAL) {
            gvcal_frame_t fo;
            gvcal_set_res(&S.cal, R.vw ? R.vw : S.cand[S.cur].d.pitch, R.vh ? R.vh : S.cand[S.cur].d.alloc_h);
            int inf = gvcal_add(&S.cal, g_snapm->snap, &fo);
            S.snaps_inf += (uint32_t)inf;
            int d = gvcal_decide(&S.cal, &S.res);
            if ((S.snaps % 8u) == 1u || d)
                lg("GV cal #%u: rel %u/%u textured, inf %d (total %u), frame a %.4g/%.4g R2 %.2f/%.2f prevR2 %.2f/%.2f "
                   "mode %.0f%% mean %.1f,%.1f std %.1f | %s\n", S.snaps, fo.n_rel, fo.n_textured, inf, S.snaps_inf,
                   fo.a[0], fo.a[1], fo.r2[0], fo.r2[1], fo.r2_prev[0], fo.r2_prev[1], fo.mode_share * 100.0f, fo.mean_fx,
                   fo.mean_fy, fo.std_f, S.res.reason);
            cand_t *c = &S.cand[S.cur];
            if (d == 1) {
                c->state = 1;
                const char *cap = S.val_bad ? "track-splice" : "track";
                lg("GV ACCEPTED: a %.5g %.5g b %.4g %.4g R2 %.3f %.3f jitter %.2f %.2f px, units %s, sentinel %d (0x%08x), "
                   "validation %u same / %u different\n", S.res.ax, S.res.ay, S.res.bx, S.res.by, S.res.r2x, S.res.r2y,
                   S.res.jit_x, S.res.jit_y, S.res.units, S.res.sentinel, S.res.sent_x, S.val_ok, S.val_bad);
                prof_write("accepted", c, &S.res, cap, "calibrated");
                S.prof = S.res; S.prof_cand = *c; S.have_prof = 1;
                S.st = ST_ACTIVE; S.fails = 0;
                g_gv_cal_winner = gv_conv_from_res(&S.prof);
                g_gv_cal_locked = 1;
                cfg_for(c, &S.res, 1);
            } else if (d == -1 || S.snaps > 120) {
                c->state = d == -1 ? (S.res.soft ? -2 : -1) : -2;
                snprintf(c->why, sizeof(c->why), "%s", d == -1 ? S.res.reason : "timeout (not enough motion)");
                lg("GV rejected candidate %d: %s\n", S.cur + 1, c->why);
                next_candidate();
            }
        } else {
            float frac; uint32_t nrel;
            int ok = gvcal_check(&S.prof, g_snapm->snap, &frac, &nrel);
            if (ok >= 0 || (S.snaps % 16u) == 0)
                lg("GV check (%s): %s, %.0f%% of %u reliable blocks predicted (pass %u fail %u)\n", st_name[S.st],
                   ok == 1 ? "pass" : ok == 0 ? "FAIL" : "not informative", frac * 100.0f, nrel, S.passes, S.fails);
            if (ok == 1) { S.passes++; S.fails = 0; }
            if (ok == 0) S.fails++;
            if (S.st == ST_TRIAL && S.passes >= 3) {
                lg("GV profile confirmed: hybrid ON\n");
                S.st = ST_ACTIVE; S.fails = 0;
                g_gv_cal_winner = gv_conv_from_res(&S.prof);
                g_gv_cal_locked = 1;
                cfg_for(&S.prof_cand, &S.prof, 1);
            } else if (S.fails >= 3) {
                lg("GV profile does not fit any more (3 failed checks): hybrid OFF, calibrating again\n");
                S.have_prof = 1; S.st = ST_SCAN; S.passes = S.fails = 0;
                g_gv_cal_locked = 0;
                cfg_for(NULL, NULL, 0);
                g_scan_state = 1;
            }
        }
        break;
    }
    case ST_NONE:
        if (S.last_scan_draws < 64u && R.frames > S.last_scan_frame + 180u) {
            S.st = ST_SCAN; g_scan_state = 1;
            lg("GV re-scan after intro/loading screen (prev scan had %u draws)\n", S.last_scan_draws);
        } else if (R.frames > S.last_scan_frame + 3600u && S.rescans < 3) {   // the scene may change (menus, cutscenes)
            S.rescans++;
            for (int i = 0; i < S.ncand; i++) if (S.cand[i].state == -2) S.cand[i].state = 0;   // soft rejections again
            S.st = ST_SCAN; g_scan_state = 1;
            lg("GV re-scan %u/3\n", S.rescans);
        }
        break;
    default:
        break;
    }
}

// ---- depth_fg: the canvas pass reads the game's depth (submit thread) ----
int gv_zfg_on(void) { return g_zfg; }

// T# of the cached depth target for a 1920x1080 frame; 0 = no target / not mapped / not GPU-readable (FG without
// depth). The GPU range is re-checked every 60 frames and whenever the address changes.
static volatile int g_depthless_gv_flag = 0;
int gv_zfg_depthless_ok(void)
{
    if (!__atomic_load_n(&g_depthless_gv_flag, __ATOMIC_ACQUIRE)) return 0;
    if (!g_zfg || __atomic_load_n(&g_scan_done, __ATOMIC_ACQUIRE)) return 0;
    if (__atomic_load_n(&Z.ok, __ATOMIC_ACQUIRE) || Z.seeded) return 0;
    return __atomic_load_n(&g_gvc_game_n, __ATOMIC_ACQUIRE) >= 2u;
}

int gv_zfg_target(uint32_t t[8], uint64_t *addr, uint32_t *bytes, int *zrev, uint32_t *gen)
{
#ifdef SCENE_MOVE_US
    if (scene_moving()) return 0;
#endif
    if (!g_zfg || __atomic_load_n(&g_scan_done, __ATOMIC_ACQUIRE)) return 0;   // gv_scan gave up: no depth read either
#ifdef GVCAM_MAX_CAND
    if (!g_egomo) {
        if (g_gvscan && !g_scan_mbs && !g_cammv && __atomic_load_n(&g_mv_done, __ATOMIC_ACQUIRE) && !g_camrun) return 0;   // CAMLIVE
        if (g_zfg_cam && CF.dead) return 0;   // CAMLIVE: cam_mv follow off without depth_fg -> stop reading depth
    }
#endif
    uint32_t g0 = __atomic_load_n(&Z.gen, __ATOMIC_ACQUIRE);
    uint32_t d0 = __atomic_load_n(&Z.drs_seq, __ATOMIC_ACQUIRE);
    if ((g0 & 1u) || (d0 & 1u) || !__atomic_load_n(&Z.ok, __ATOMIC_ACQUIRE)) return 0;
    pm4_desc_t d = Z.d; uint64_t a = Z.addr; const uint64_t anchor = a; uint32_t w = Z.w, h = Z.h; int rev = Z.zrev;
    __atomic_thread_fence(__ATOMIC_ACQUIRE);
    if (__atomic_load_n(&Z.gen, __ATOMIC_ACQUIRE) != g0 ||
        __atomic_load_n(&Z.drs_seq, __ATOMIC_ACQUIRE) != d0) return 0;
    if (zv_name(&d, w, h) && !(a = g_uv_znow ? g_uv_znow() : 0u)) return 0;   // another address in every frame; a frame without it has none
    uint64_t za = (uint64_t)w * 9u, zb = (uint64_t)h * 16u;
    int small = w < 1280u || h < 720u;
#ifdef SCENE_TOL
    if (small) small = !z_size_usable(w, h);   // a smaller one only as the scene itself (scene.h)
#endif
    if (small || w > 3840u || h > 2160u || ((za >= zb ? za - zb : zb - za) * 10u > zb && !(g_sr.ready && sr_size(w, h))) ||
        (d.fmt < 1u || d.fmt > 3u)) return 0;    // ~16:9 1280..3840x720..2160 Z32F / Z24 / Z16 (depth_near scales texels)
    uint64_t size = (uint64_t)d.pitch * d.alloc_h * (d.fmt == 1u ? 2u : 4u);
    if (!size || size > 0x4000000u) return 0;
    if (Z.mem_addr != a || ++Z.mem_frames >= 60u) {
        __atomic_store_n(&Z.mem_good, mem_ok_canvas((uintptr_t)a, (size_t)size, PROT_GPU_READ), __ATOMIC_RELAXED);
        __atomic_store_n(&Z.mem_addr, a, __ATOMIC_RELEASE);
        Z.mem_frames = 0;
    }
    if (!Z.mem_good) {
        if (Z.seeded) __atomic_or_fetch(&g_gvc_req, GVC_REQ_Z_UNREADABLE, __ATOMIC_ACQ_REL);   // gvcache: unseed
        return 0;
    }
    d.depth = 1;
    if (!mk_t_target(t, a, &d, w, h)) return 0;
    z_flat(t, anchor, rev);
    *addr = a; *bytes = (uint32_t)size; *zrev = rev; *gen = g0;
    return 1;
}

// the canvas / IO thread saw invalid depth: atomically drop the target and schedule rescan (at most every 10 s)
// gen: the generation of the target the caller judged. Only that one is dropped: a target the IO thread has
// published since then keeps its Z.ok and does not go to the reject list (review: the canvas counted its bad run on
// the saved generation, the drop took whatever generation was current)
void gv_zfg_invalid(uint32_t gen)
{
    if (!g_zfg) return;
    uint32_t g = gen;
    if ((g & 1u) || !__atomic_load_n(&Z.ok, __ATOMIC_ACQUIRE)) return;
    if (!__atomic_compare_exchange_n(&Z.gen, &g, g + 1u, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) return;
    if (!__atomic_exchange_n(&Z.ok, 0, __ATOMIC_ACQ_REL)) {
        z_write_end(g + 1u);
        return;
    }
    int seeded = Z.seeded, zid = __atomic_load_n(&Z.id, __ATOMIC_ACQUIRE);
    if (!seeded && !zid && (Z.mem_addr != Z.addr || Z.mem_good)) z_rej_add(Z.addr, Z.d.fmt, Z.w, Z.h, Z.zrev);
    __atomic_store_n(&Z.id, 0, __ATOMIC_RELEASE);
    Z.drs_w = 0u; Z.drs_h = 0u; Z.drs_n = 0u;
    uint32_t lost = __atomic_add_fetch(&Z.lost, 1u, __ATOMIC_RELAXED);
    __atomic_store_n(&Z.want_scan, 1, __ATOMIC_RELEASE);
    z_write_end(g + 1u);
    if (seeded) __atomic_or_fetch(&g_gvc_req, GVC_REQ_Z_FAILED, __ATOMIC_ACQ_REL);   // gvcache: a failure of the entry
    lg("GVZ depth invalid in the canvas: target dropped, rescan (lost %u)\n", lost);
}
// ZNOISE: the canvas: the words of the target of generation gen are no depth (canvas_live.h canvas_depth_plausible -1 for 30 frames). It is
// flat from now on, and the slow rescan of a stale target (DEPTHFIX-b, vectors kept) looks for a readable copy
static void z_copy_scan(uint32_t gen)
{
    __atomic_store_n(&g_zst_gen, gen, __ATOMIC_RELEASE);
    __atomic_store_n(&g_zst_on, 1, __ATOMIC_RELEASE);
    __atomic_store_n(&Z.want_scan, 1, __ATOMIC_RELEASE);
}
void gv_zfg_noise(uint32_t gen)
{
    uint64_t a = Z.addr;
    int rev = Z.zrev;
    if (!g_zfg || (gen & 1u) || !__atomic_load_n(&Z.ok, __ATOMIC_ACQUIRE) || __atomic_load_n(&Z.gen, __ATOMIC_ACQUIRE) != gen || z_noise(a)) return;
    z_noise_set(a, rev);
    if (!g_zlook[1].addr) z_copy_scan(gen);
    lg("GVZ depth target %010llx: its words are no depth (compressed and never expanded, or its memory holds something else now): flat until "
       "a look finds depth (readable copies known: %d)\n", (unsigned long long)a, !!g_zlook[1].addr + !!g_zlook[2].addr + !!g_zlook[3].addr);
}
int gv_zfg_flat(void) { return g_zflat; }
static int z_look_tsharp(uint32_t *t, int i, uint64_t *addr)
{
    uint64_t a = __atomic_load_n(&g_zlook[i].addr, __ATOMIC_ACQUIRE);
    zlook_t l = g_zlook[i];
    __atomic_thread_fence(__ATOMIC_ACQUIRE);
    if (!a || __atomic_load_n(&g_zlook[i].addr, __ATOMIC_ACQUIRE) != a) return 0;
    if (i && (z_noise(a) || !scene_near(l.w, g_zlook[0].w) || !scene_near(l.h, g_zlook[0].h))) return 0;   // a copy has the size of the drawn one
    uint64_t size = (uint64_t)l.d.pitch * l.d.alloc_h * (l.d.fmt == 1u ? 2u : 4u);
    l.d.depth = 1;
    const uint64_t at = !i && zv_name(&l.d, l.w, l.h) ? g_uv_znow ? g_uv_znow() : 0u : a;   // the drawn one moves: its place in this frame
    if (!at || !size || size > 0x4000000u || !mem_ok_canvas((uintptr_t)at, (size_t)size, PROT_GPU_READ) || !mk_t_target(t, at, &l.d, l.w, l.h)) return 0;
    *addr = a;
    return 1;
}
// submit thread, once per canvas frame after gv_zfg_target: the surfaces to look at in this frame (their real words): 0 none, 1 the drawn one,
// 2 the drawn one and a copy
int gv_zfg_look(uint32_t t[2][8], int *zrev)
{
    int flat = g_zflat, i = 0;
    uint64_t drawn = __atomic_load_n(&g_znoise, __ATOMIC_ACQUIRE);
    if (!drawn || __atomic_load_n(&g_zlook[0].addr, __ATOMIC_ACQUIRE) != drawn) return 0;   // where it is comes with the next IO tick / scan
    uint32_t fresh = flat ? __atomic_load_n(&g_zlook_new, __ATOMIC_ACQUIRE) : 0u;
    if (++g_zlook_fr < (flat && g_zlook_n < 16u ? ZLOOK_FAST : ZLOOK_SLOW) && !fresh) return 0;
    if (fresh) {
        for (int k = 1; k < ZLOOK_N; k++)              // the one that most passes read first
            if ((fresh >> k & 1u) && (!i || g_zlook[k].n > g_zlook[i].n)) i = k;
        __atomic_and_fetch(&g_zlook_new, ~(1u << i), __ATOMIC_ACQ_REL);
    } else {
        g_zlook_fr = 0u;
        for (int k = 1; flat && k <= ZLOOK_N; k++) {   // in turn
            i = (g_zlook_i + k) % ZLOOK_N;
            if (__atomic_load_n(&g_zlook[i].addr, __ATOMIC_ACQUIRE)) break;
        }
        g_zlook_i = i;
    }
    uint64_t a0 = 0, a = 0;
    if (!z_look_tsharp(t[0], 0, &a0) || (i && !z_look_tsharp(t[1], i, &a))) return 0;
    *zrev = g_zlook[0].zrev;
    g_zlook_a = i ? a : a0;
    return i ? 2 : 1;
}
int gv_zfg_looking(void) { return __atomic_load_n(&g_znoise, __ATOMIC_ACQUIRE) != 0u; }
// the answer of the canvas about the surface in question (the copy, or the drawn one alone): plausible depth, how many of its 64 cells hold a
// word that is none (drawn_marks: of the drawn one; when that holds depth itself it comes before every copy). And the drawn one against the
// copy (looked at, or in use): cells it is readable in, and those with the same words
void gv_zfg_looked(int depth, uint32_t marks, uint32_t drawn_marks, uint32_t real, uint32_t equal)
{
    uint64_t a = g_zlook_a;
    int match = equal >= 6u && equal * 6u >= real, other = real >= 36u && equal * 12u < real;
    g_zlook_a = 0u;
    if (!a || !g_znoise) return;       // a scan has taken another drawn surface since
    g_zlook_n++;
    if (z_noise(Z.addr)) {
        if (depth && marks <= 8u && (a == Z.addr || match)) __atomic_store_n(&g_zadopt, drawn_marks <= 8u ? Z.addr : a, __ATOMIC_RELEASE);
        else if (a == Z.addr && (g_zlook_n < 8u || !(g_zlook_n & 15u))) z_copy_scan(__atomic_load_n(&Z.gen, __ATOMIC_ACQUIRE));
        return;
    }
    // a copy is the target. Three looks in a row with other words: it is none (any more). The drawn surface again when it is clean for long, and
    // much longer after that has failed once
    g_zlook_bad = other ? g_zlook_bad + 1u : 0u;
    g_zlook_good = depth && marks <= 2u ? g_zlook_good + 1u : 0u;
    if (g_zlook_bad >= 3u) g_zdrop = 1;
    else if (g_zlook_good < 8u << (g_zback < 4u ? g_zback * 4u : 16u)) return;
    g_zlook_good = g_zlook_bad = 0u;
    __atomic_store_n(&g_zadopt, a, __ATOMIC_RELEASE);
}
// DEPTHFIX-b: the canvas / IO thread: the proven target of generation gen is implausible for CV_Z_STALE frames (on)
// or plausible again for CV_Z_FRESH (off). Only the current generation counts (z_stale_now).
void gv_zfg_stale(uint32_t gen, int on)
{
    if (!g_zfg) return;
    __atomic_store_n(&g_zst_gen, gen, __ATOMIC_RELEASE);
    __atomic_store_n(&g_zst_on, on ? 1 : 0, __ATOMIC_RELEASE);
    if (on) __atomic_store_n(&Z.want_scan, 1, __ATOMIC_RELEASE);
    else if (__atomic_load_n(&Z.ok, __ATOMIC_ACQUIRE)) __atomic_store_n(&Z.want_scan, 0, __ATOMIC_RELEASE);
    lg("GVZ proven depth %s (target generation %u)\n", on ? "implausible for 90 frames: depth rescan allowed"
                                                        : "plausible again: rescan request ended", gen);
}

// ---- mv_fg: the canvas reads the game's motion vectors (submit thread) ----
int gv_mvfg_on(void) { return g_mvfg; }
// gvcache: one good canvas check of the velocity target / one plausible frame of the game depth (IO thread counts)
// 1 / 2 = the current velocity target came from gvcache with fails 0 / > 0 (its failure is handled there)
int gv_mvfg_seeded(void) { return g_mvfg && V.ok ? V.seeded : 0; }
int gv_mvfg_known(uint32_t gen) { return g_mvfg && gen == __atomic_load_n(&g_gvc_known, __ATOMIC_ACQUIRE); }
// gvwalk round 2 (gv.h GV_HAS_TRUST): may the target of generation gen make the middle frame? Submit thread.
static uint32_t g_tr_gen = 0xffffffffu, g_tr_good0 = 0, g_tr_inf0 = 0, g_tr_sure0 = 0; static int g_tr_ok = 0;
static volatile int g_tr_fast = 0;   // 1: trusted on 10 sure checks, the 30th is still to come; 2: that was too early for this generation
int gv_mvfg_trusted(uint32_t gen)
{
    if (!g_mvfg) return 1;
    uint32_t good = __atomic_load_n(&g_gvc_vgood, __ATOMIC_ACQUIRE);
    // scan2 (review F3): g_tr_ok / g_tr_gen are read by the IO thread (gvs_trusted_now): atomic, ok cleared first
    if (gen != __atomic_load_n(&g_tr_gen, __ATOMIC_RELAXED)) {
        __atomic_store_n(&g_tr_ok, 0, __ATOMIC_RELEASE);
        __atomic_store_n(&g_tr_gen, gen, __ATOMIC_RELEASE);
        g_tr_good0 = good;
        g_tr_inf0 = __atomic_load_n(&g_tr_inf, __ATOMIC_ACQUIRE);
        g_tr_sure0 = __atomic_load_n(&g_tr_sure, __ATOMIC_ACQUIRE); g_tr_fast = 0;
    }
    const uint32_t ngood = good - g_tr_good0, ninf = __atomic_load_n(&g_tr_inf, __ATOMIC_ACQUIRE) - g_tr_inf0, nbad = ninf > ngood ? ninf - ngood : 0u;
    if (__atomic_load_n(&g_tr_ok, __ATOMIC_RELAXED)) {
        if (g_tr_fast != 1) return 1;
        if (ngood >= GV_TRUST_GOOD) g_tr_fast = 0;
        if (nbad * 2u <= ngood) return 1;
        g_tr_fast = 2;
        __atomic_store_n(&g_tr_ok, 0, __ATOMIC_RELEASE);
        __atomic_store_n(&V.id, 0, __ATOMIC_RELEASE);
        g_vn_trust_addr = 0;
        lg("GVM game vectors %010llx were trusted early, and now %u checks have failed for %u good ones: back into the shadow until %u\n", (unsigned long long)V.addr, nbad, ngood, GV_TRUST_GOOD);
        gvw_note("EARLY TRUST taken back %010llx: good %u bad %u\n", (unsigned long long)V.addr, ngood, nbad);
        return 0;
    }
    // #81: a gvcache target is checked in the shadow like a found one (CUSA18723: a '-uv' entry with 28 of 90 checks
    // bad made the loading frames); it skips only the search, and a bad streak does not drop it (canvas_live.h)
    if (!V.wide && !V.seeded && mv_profile_known()) {
        __atomic_store_n(&g_tr_ok, 1, __ATOMIC_RELEASE);
        __atomic_store_n(&V.id, 1, __ATOMIC_RELEASE);
        if (!g_sum_t_trust) g_sum_t_trust = sceKernelGetProcessTime();
        if (g_vn_trust_addr != V.addr) { g_vn_trust_addr = V.addr; vn_event(VN_TRUST, 0, 0); }   // notify (queued)
        return 1;
    }
#if GV_FIT
    const int backed = __atomic_load_n(&g_gvf_bk_gen, __ATOMIC_ACQUIRE) == gen && g_gvf_bk == 2u;
#else
    const int backed = 0;
#endif
    const int whole = gv_trust_window_is(g_tr_inf0, ngood, backed ? 2u : GV_TRUST_BAD_DIV);
    const uint32_t nsure = __atomic_load_n(&g_tr_sure, __ATOMIC_ACQUIRE) - g_tr_sure0;
    int fast = 0;
    if (!whole && backed && V.wide && g_tr_fast != 2 && nsure >= GV_FAST_SURE && nbad * 3u <= ngood)
        fast = uv_is(V.addr) || (__atomic_load_n(&g_v_seen_a, __ATOMIC_ACQUIRE) == V.addr && sceKernelGetProcessTime() - __atomic_load_n(&g_v_seen_at, __ATOMIC_ACQUIRE) <= GV_FAST_SEEN_US);
    if (whole || fast) {
        g_tr_fast = fast;
        __atomic_store_n(&g_tr_ok, 1, __ATOMIC_RELEASE);
        __atomic_store_n(&V.id, 1, __ATOMIC_RELEASE);
        if (!g_sum_t_trust) g_sum_t_trust = sceKernelGetProcessTime();
        lg("GVM game vectors %010llx confirmed in the shadow (%u good checks%s): they make the middle frame from now\n",
           (unsigned long long)V.addr, ngood, fast ? ", and the fit speaks strongly for the decode" : "");
        gvw_note("TRUSTED %010llx after %u good checks in the shadow: vectors make the middle frame%s\n",
                 (unsigned long long)V.addr, ngood, fast ? " (early: the fit)" : "");
        g_vn_trust_addr = V.addr; vn_event(VN_TRUST, 0, 0);   // notify (queued; this is the submit thread)
    }
    return __atomic_load_n(&g_tr_ok, __ATOMIC_RELAXED);
}
void gv_mvfg_stale(uint32_t gen, int on)
{
    if (!g_mvfg) return;
    __atomic_store_n(&g_vst_gen, gen, __ATOMIC_RELEASE);
    __atomic_store_n(&g_vst_on, on ? 1 : 0, __ATOMIC_RELEASE);
}
int gv_mvfg_moving(const float *st) { return gvw_moving(st); }
void gv_mvfg_note_motion(uint32_t dt_us)
{
    uint32_t cap = dt_us > 100000u ? 100000u : (dt_us ? dt_us : 33333u);
    __atomic_add_fetch(&g_mvw_mov_us, (uint64_t)cap, __ATOMIC_RELAXED);
}
// one line per PASSES window while the target is unconfirmed (canvas thread; V read without the gen protocol: log only)
void gv_mvfg_window(uint32_t shadow, uint32_t good, uint32_t neutral, uint32_t bad, uint32_t quiet)
{
    uint32_t total = __atomic_load_n(&g_gvc_vgood, __ATOMIC_ACQUIRE) - g_tr_good0;
    char dn[16];
    snprintf(dn, sizeof(dn), "%s", V.wide ? V.dec.name : "standard");
    lg("GVW check window %010llx decode %d/%d '%s': shadow %u frames, good %u (%u/%u to trust), no evidence %u, failed %u, "
       "moving without evidence %u/%u\n", (unsigned long long)V.addr, V.wide ? V.hyp + 1 : 1, V.wide ? V.nhyp : 1, dn,
       shadow, good, total, GV_TRUST_GOOD, neutral, bad, quiet, GV_MV_QUIET_MAX);
    gvw_note("window %010llx '%s' shadow %u good %u (%u/%u) none %u bad %u quiet %u/%u\n", (unsigned long long)V.addr, dn,
             shadow, good, total, GV_TRUST_GOOD, neutral, bad, quiet, GV_MV_QUIET_MAX);
}
void gv_mvfg_good(void) { gv_tr_push(1); }
void gv_mvfg_bad(void) { gv_tr_push(0); }
void gv_mvfg_sure(void) { __atomic_add_fetch(&g_tr_sure, 1u, __ATOMIC_ACQ_REL); }
void gv_mvfg_late_bad(void) { if (g_tr_fast == 1) gv_tr_push(0); }
void gv_zfg_good(void) { if (g_zfg) __atomic_add_fetch(&g_gvc_zgood, 1u, __ATOMIC_RELAXED); }

// ---- gv_scan and the SUMMARY lines (gv.h GV_HAS_SCAN)
// 0 = depth_mbs must not use the game's depth (a title armed by gv_scan only): the middle frame stays the one without
// flags until the vectors are trusted (the mv orders do not run depth_mbs at all)
int gv_zfg_mbs(void) { return g_scan_mbs && !g_zfg_cam; }
// canvas thread, right before gv_mvfg_invalid(_gen): why the checks failed (gv.h); 0x100 = vectors off for the session
void gv_mvfg_fail_why(uint32_t why)
{
    __atomic_store_n(&g_mv_why, why, __ATOMIC_RELEASE);
}
// main.c IO thread: 1 = FG inert / off or the canvas stopped: a gv_scan title makes no new scan, its search time stops
void gv_scan_gate(int blocked)
{
    blocked = blocked != 0;
    if (blocked == g_scan_blocked) return;
    g_scan_blocked = blocked;
    if (g_gvscan) lg("GVS scans %s\n", blocked ? "gated: FG inert / off or the canvas stopped (search time not counted)"
                                             : "allowed again");
}
static double gvs_s(uint64_t us) { return (double)us / 1e6; }
// a velocity target is trusted now (the canvas' gv_mvfg_trusted said yes for the current generation)
static int gvs_trusted_now(void)
{
    uint32_t tg = __atomic_load_n(&g_tr_gen, __ATOMIC_ACQUIRE);
    return V.ok && __atomic_load_n(&g_tr_ok, __ATOMIC_ACQUIRE) && tg == __atomic_load_n(&V.gen, __ATOMIC_ACQUIRE) &&
           tg == __atomic_load_n(&g_tr_gen, __ATOMIC_ACQUIRE);
}
// 0 = none / not armed / gave up, 1 = searching or candidate in check, 2 = trusted game vectors
int gv_canvas_vec_state(void)
{
    int any = g_mvfg;
#ifdef GVCAM_MAX_CAND
    any = any || g_cammv || g_egomo;
#endif
    if (!any || __atomic_load_n(&g_scan_done, __ATOMIC_ACQUIRE)) return 0;
#ifdef GVCAM_MAX_CAND
    if (!g_cammv && !g_egomo && __atomic_load_n(&g_mv_done, __ATOMIC_ACQUIRE) && !__atomic_load_n(&V.ok, __ATOMIC_ACQUIRE))
        return 0;
#endif
    if (gvs_trusted_now()) return 2;
    return 1;
}
static void gvs_prof_line(const char *s)
{
#ifdef PROF_MAGIC
    prof_text(s);
#else
    (void)s;
#endif
}
static void gvs_prof_flush(void)
{
#ifdef PROF_MAGIC
    prof_flush_now();
#endif
}
static void gvs_verdict_flush(const char *kind, const char *detail)
{
    char vb[GVW_NOTE_LEN];
    snprintf(vb, sizeof(vb), "VERDICT %s ver %s %s: %s", g_title, g_appver, kind, detail);
    lg("%s\n", vb);
    gvs_prof_line(vb);
    gvs_prof_flush();
}
static void gvs_cost(uint64_t now)
{
#ifdef GVCAM_MAX_CAND
    int bounded = g_gvscan || (g_mvsearch && g_mvfg);
#else
    int bounded = g_gvscan;
#endif
    uint64_t search = bounded ? g_scan_act_us : (g_sum_t_game0 && now > g_sum_t_game0 ? now - g_sum_t_game0 : 0);
    char sb[GVW_NOTE_LEN];
    snprintf(sb, sizeof(sb), "SUMMARY cost: search %.0f s, walk CPU %.2f s (%.2f s untrusted), scans %u (game %u), depth %s, "
             "16_16 seen %u, tried %u", gvs_s(search), gvs_s(__atomic_load_n(&g_scan_walk_us, __ATOMIC_RELAXED)),
             gvs_s(bounded ? g_scan_cpu_us : __atomic_load_n(&g_scan_walk_us, __ATOMIC_RELAXED)), P.scans,
             __atomic_load_n(&g_gvc_game_n, __ATOMIC_ACQUIRE), Z.ok || ZP.ok ? "yes" : "no", g_sum_cmax, g_sum_n);
    gvw_note("%s\n", sb);
    gvs_prof_line(sb);
}
static void gvs_cands(void)
{
    for (uint32_t i = 0; i < g_sum_n; i++) {
        const uint32_t *y = g_sum[i].why;
        char sc[24], sb[GVW_NOTE_LEN];
        if (g_sum[i].score < 0) snprintf(sc, sizeof(sc), "from gvcache");
        else snprintf(sc, sizeof(sc), "score %d", g_sum[i].score);
        snprintf(sb, sizeof(sb), "SUMMARY cand %010llx 16_16 %s %ux%u %s, writer %s: decodes tried %u of %u, failed %u "
                 "(checks %u, moving %u, zero %u, other %u)", (unsigned long long)g_sum[i].base, pm4_num_name(g_sum[i].num),
                 g_sum[i].w, g_sum[i].h, sc, g_sum[i].unk ? "unknown" : "known", g_sum[i].tried, g_sum[i].nh,
                 y[0] + y[1] + y[2] + y[3], y[1], y[2], y[3], y[0]);
        gvw_note("%s\n", sb);
        gvs_prof_line(sb);
    }
}
// IO thread (gvs_tick after gvc_confirm): the velocity target was confirmed by the canvas (stored in gvcache): once per session
static void gvs_found(void)
{
    if (g_sum_said & 1) return;
    g_sum_said |= 1;
    uint64_t now = sceKernelGetProcessTime(), tt = g_sum_t_trust ? g_sum_t_trust : now;
    char ts[64], sb[GVW_NOTE_LEN];
    if (V.seeded) snprintf(ts, sizeof(ts), "from gvcache (confirmed in an earlier session)");
    else if (g_sum_t_game0 && tt >= g_sum_t_game0)
        snprintf(ts, sizeof(ts), "trusted %.1f s after the first game scan", gvs_s(tt - g_sum_t_game0));
    else snprintf(ts, sizeof(ts), "trusted before any game scan");
    snprintf(sb, sizeof(sb), "SUMMARY %s ver %s FOUND %010llx '%s' %s (at %.1f s)", g_title, g_appver,
             (unsigned long long)V.addr, V.wide ? V.dec.name : "standard", ts, gvs_s(tt));
    gvw_note("%s\n", sb);
    gvs_prof_line(sb);
    gvs_cost(now);
    gvs_cands();
    gvs_prof_flush();
}
// R7 (IO thread, gvs_tick): a title with vectors FOUND this session or a gvcache entry never gives up; its search
// after a loss is accounted like the give-up bound (walk CPU g_scan_cpu_ms, search time g_scan_min) and, once over the
// cap, switches to the default slow budgets (g_search_slow) without clearing targets or gvcache
// R8: counted whenever the search is not LOCKED, trusted vectors or not (trusted vectors without a capturable depth
// target never lock and would scan for depth at 25 ms all session); only the slow flag, never a give-up
static void gvs_slow_tick(uint64_t now)
{
#ifdef GVCAM_MAX_CAND
    int on = (g_gvscan || gv_resumable_walk()) && !g_scan_done && !__atomic_load_n(&g_mv_done, __ATOMIC_ACQUIRE);
#else
    int on = g_gvscan && !g_scan_done;
#endif
    uint64_t w = __atomic_load_n(&g_scan_walk_us, __ATOMIC_RELAXED);
    uint64_t dt = g_slow_t_last && now > g_slow_t_last ? now - g_slow_t_last : 0;
    g_slow_t_last = now;
    int count = on && !__atomic_load_n(&g_search_locked, __ATOMIC_ACQUIRE) &&
                !__atomic_load_n(&g_search_slow, __ATOMIC_RELAXED);
    if (count) {
        if (!g_probe_idle && !g_scan_blocked) g_slow_act_us += dt;
        if (w > g_slow_walk_seen) g_slow_cpu_us += w - g_slow_walk_seen;
    }
    g_slow_walk_seen = w;
    if (!count) return;
    int cpu = g_slow_cpu_us >= (uint64_t)g_scan_cpu_ms * 1000u;
    if (!cpu && g_slow_act_us < (uint64_t)g_scan_min * 60000000u) return;
    g_zero_slow = 0;
    while (__atomic_exchange_n(&g_lock, 1u, __ATOMIC_ACQUIRE)) {}
    __atomic_store_n(&g_search_slow, 1, __ATOMIC_RELEASE);
    if (g_scan_state == 1) { pm4_resume_abort(&R.rs); g_scan_state = 0; }
    if (gv_resumable_walk()) {
        if (g_gvscan) pm4_resume_policy(&R.rs, GVS_PIECES, GVS_GAP);
        else pm4_resume_policy(&R.rs, PM4_RS_PIECES, PM4_RS_GAP);
    }
    __atomic_store_n(&g_lock, 0u, __ATOMIC_RELEASE);
    P.t_scan = now;
    lg("GVS SEARCH slow: %s after a loss of known vectors (walk CPU %.2f s, search %.0f s): default slow budgets until "
       "vectors or camera are trusted again (targets and gvcache kept)\n", cpu ? "walk-CPU cap" : "time cap",
       gvs_s(g_slow_cpu_us), gvs_s(g_slow_act_us));
    gvw_note("SEARCH slow: %s used after a loss of known vectors, default slow budgets until LOCKED again\n",
             cpu ? "walk-CPU cap" : "time cap");
}
// IO thread (probe_tick) for every searched title: the give-up SUMMARY; gv_scan titles: search time, CPU budget, status
// line every GVS_STATUS_US of search, and after a give-up no scans and no targets for the rest of the session
static void gvs_tick(uint64_t now)
{
    if (g_scan_only) return;
    uint32_t vreq = __atomic_exchange_n(&g_verdict_req, 0u, __ATOMIC_ACQ_REL);
    if (g_sum_found_req) { g_sum_found_req = 0; gvs_found(); }
    if ((vreq & 1u) && !(g_sum_said & 4)) {
        g_sum_said |= 4;
        char vd[112];
        snprintf(vd, sizeof(vd), "v=%010llx z=%010llx",
                 (unsigned long long)(GC.v.ok ? GC.v.addr : V.addr),
                 (unsigned long long)(GC.z.ok ? GC.z.addr : Z.addr));
        gvs_verdict_flush("CONFIRMED_VZ", vd);
    }
#ifdef GVCAM_MAX_CAND
    if (g_cam_only_scan) gvs_cam_only_tick(now);
#endif
    if (g_sum_said & 2) return;
    // scan2 (review F4): vectors confirmed this session (FOUND) or stored in gvcache from an earlier one: never NONE,
    // never the gv_scan stop (a fast turn dropping 15 checks must not switch confirmed vectors and depth off); losses
    // and re-seeding are gvcache's business, as for mv_fg titles
    if ((g_sum_said & 1) || GC.v.ok) { gvs_slow_tick(now); return; }
#ifdef GVCAM_MAX_CAND
    if (__atomic_load_n(&g_search_locked, __ATOMIC_ACQUIRE) || __atomic_load_n(&V.id, __ATOMIC_ACQUIRE)) {
        g_scan_t_last = now;
        g_scan_walk_seen = __atomic_load_n(&g_scan_walk_us, __ATOMIC_RELAXED);   // walks beside a found target are not search time
        return;
    }
#endif
    if ((vreq & 2u) && !(g_sum_said & 8)) {
        g_sum_said |= 8;
        char sb[GVW_NOTE_LEN], vd[96];
        snprintf(vd, sizeof(vd), "0 velocity candidates in %u complete game scans", g_zero_cand_scans);
        snprintf(sb, sizeof(sb), "SUMMARY %s ver %s NONE: %s", g_title, g_appver, vd);
        gvw_note("%s\n", sb);
        gvs_prof_line(sb);
        gvs_cost(now);
        gvs_cands();
        gvs_verdict_flush("ZERO_CAND_3SCANS", vd);
    }
    if ((vreq & 8u) && g_mvsearch && !__atomic_load_n(&g_search_slow, __ATOMIC_RELAXED) && !V.ok &&
        !(g_mv_npin && !g_mv_pin_hint) && !g_taa_found) {
        int cam_on = 0;
#ifdef GVCAM_MAX_CAND
        cam_on = cam_searching_now();
#endif
        g_zero_slow = 1;
        g_zero_slow_z = Z.addr;
        while (__atomic_exchange_n(&g_lock, 1u, __ATOMIC_ACQUIRE)) {}
        __atomic_store_n(&g_search_slow, 1, __ATOMIC_RELEASE);
        if (g_scan_state == 1) { pm4_resume_abort(&R.rs); g_scan_state = 0; }
        pm4_resume_policy(&R.rs, cam_on ? PM4_RS_PIECES_MAX : (g_gvscan ? GVS_PIECES : PM4_RS_PIECES),
                          cam_on ? 3u : (g_gvscan ? GVS_GAP : PM4_RS_GAP));
        __atomic_store_n(&g_lock, 0u, __ATOMIC_RELEASE);
        P.t_scan = now;
    }
    const char *why = NULL;
    char wb[96];
    uint32_t vk = VN_NONE_DEC;   // notify: the give-up reason
#ifdef GVCAM_MAX_CAND
    int bound_on = (g_gvscan || gv_resumable_walk()) && !g_scan_done && !__atomic_load_n(&g_mv_done, __ATOMIC_ACQUIRE);
#else
    int bound_on = g_gvscan && !g_scan_done;
#endif
    if (bound_on && !g_mvfg && g_zfg) { gvs_slow_tick(now); return; }
    if (bound_on) {
        int tnow = gvs_trusted_now();
        uint64_t dt = g_scan_t_last && now > g_scan_t_last ? now - g_scan_t_last : 0;
        uint64_t w = __atomic_load_n(&g_scan_walk_us, __ATOMIC_RELAXED);
        g_scan_t_last = now;
        if (!tnow && !g_probe_idle && !g_scan_blocked) g_scan_act_us += dt;
        if (!tnow && w > g_scan_walk_seen) g_scan_cpu_us += w - g_scan_walk_seen;
        g_scan_walk_seen = w;
        if (!tnow && g_scan_act_us >= (uint64_t)g_scan_min * 60000000u) {
            snprintf(wb, sizeof(wb), "no trusted vectors after %u min of search (%s)", g_scan_min,
                     V.ok ? "a candidate was still in the check" : "no candidate in the check");
            why = wb; vk = VN_NONE_TIME;
        } else if (!tnow && g_scan_cpu_us >= (uint64_t)g_scan_cpu_ms * 1000u) {
            snprintf(wb, sizeof(wb), "scan-walk CPU budget %u ms used without trusted vectors", g_scan_cpu_ms);
            why = wb; vk = VN_NONE_CPU;
        } else if (!tnow && g_scan_act_us >= g_scan_t_status + GVS_STATUS_US) {
            g_scan_t_status = g_scan_act_us;
            char st[48];
            if (V.ok) snprintf(st, sizeof(st), "testing %010llx '%s'", (unsigned long long)V.addr, V.wide ? V.dec.name : "std");
            else snprintf(st, sizeof(st), "no candidate in the check");
            gvw_note("SCAN status: search %.0f s of %u min, walk CPU %.2f of %.1f s, scans %u (game %u), %u tried, %s\n",
                     gvs_s(g_scan_act_us), g_scan_min, gvs_s(g_scan_cpu_us), (double)g_scan_cpu_ms / 1000.0, P.scans,
                     __atomic_load_n(&g_gvc_game_n, __ATOMIC_ACQUIRE), g_sum_n, st);
        }
        if (why && !g_mvsearch && g_mvfg && g_mv_npin > 0 && !g_mv_pin_hint) {
            uint64_t p0 = g_mv_pin[0];
            int wcode = __atomic_load_n(&g_gvwide_code_ok, __ATOMIC_ACQUIRE) != 0;
            g_mv_npin = 0; g_mv_pin_hint = 0; g_pin_absent_scans = 0;
            g_scan_act_us = 0; g_scan_cpu_us = 0; g_scan_t_status = 0;
            g_walk_stuck_boost = 0; g_walk_stuck_ev = 0;
            if (wcode) {
                memset(&g_gvwc, 0, sizeof(g_gvwc));
                mvw_profile_load();
                g_gvwide = 1; g_gvwide_fg = 1;
            }
            while (__atomic_exchange_n(&g_lock, 1u, __ATOMIC_ACQUIRE)) {}
            g_mvsearch = 1;
#ifdef GVCAM_MAX_CAND
            if (g_scan_state == 1) { pm4_resume_abort(&R.rs); g_scan_state = 0; }
            pm4_resume_policy(&R.rs, PM4_RS_PIECES_MAX, GVS_SEARCH_GAP);
#endif
            __atomic_store_n(&g_lock, 0u, __ATOMIC_RELEASE);
            P.empty = 0; P.small = 0; P.t_scan = 0;
            lg("GVM pinned velocity %010llx not found within bound (%s): pin invalidated for this session, falling back to %s\n",
               (unsigned long long)p0, why, wcode ? "normal search" : "standard search without gv_wide (code slot empty)");
            gvw_note("PIN %010llx invalid for this session (%s): %s\n", (unsigned long long)p0, why,
                     wcode ? "normal search" : "standard search without gv_wide");
            if (g_mvc_n > 0) {
                for (int k = 0; k < g_mvc_n; k++) g_mvc[k].score = mv_score(&g_mvc[k]);
                mvfg_pick();
            }
            return;
        }
    }
    if (!why && g_mvw_gaveup && !g_mvw_retry_pend) why = g_sum_gaveup;
    // taa2 (review T2): never drops a target in the check, a pin or a target trusted now (< 30 good checks: no c_ok /
    // FOUND yet); the request waits until the candidate in the check fails, then the search ends
    if (V.ok) g_taa_skip_vscan = P.scans;   // taa2-b: the skip waits for a scan (and its pick) after the check ends
    if (!why && g_taa_skip_req && !V.ok && !(g_mv_npin && !g_mv_pin_hint) && !gvs_trusted_now() && P.scans > g_taa_skip_vscan) {
        why = "no TAA resolve pass in 24 complete game scans (gv_taa skip)"; vk = VN_NONE_DEC;
    }
    if (!why) return;
    if (vk == VN_NONE_TIME || vk == VN_NONE_CPU) {
        if (g_play_scans >= GVS_PLAY_SCANS) __atomic_or_fetch(&g_gvc_req, GVC_REQ_V_NONE, __ATOMIC_ACQ_REL);
        else lg("GVS the search has ended with %u scans in play (%u needed, a stick was held out for %u s): the next start searches again\n", g_play_scans, GVS_PLAY_SCANS, g_stick_n / 10u);
    }
    g_sum_said |= 2;
    vn_event(vk, g_scan_min, 0);
    if (!(g_sum_said & 8)) {
        char sb[GVW_NOTE_LEN];
        snprintf(sb, sizeof(sb), "SUMMARY %s ver %s NONE: %s", g_title, g_appver, why);
        gvw_note("%s\n", sb);
        gvs_prof_line(sb);
        gvs_cost(now);
        gvs_cands();
    }
    gvs_verdict_flush("GIVE_UP", why);
#ifdef GVCAM_MAX_CAND
    __atomic_store_n(&g_mv_done, 1, __ATOMIC_RELEASE);
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    __atomic_store_n(&V.ok, 0, __ATOMIC_RELEASE);
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    gvs_cam_giveup(now, why);
    return;
#else
    if (!g_gvscan) return;
    __atomic_store_n(&g_scan_done, 1, __ATOMIC_RELEASE);   // gv_*_target return 0 from now, gvcache seeds nothing, probe_tick schedules no scan
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    __atomic_store_n(&V.ok, 0, __ATOMIC_RELEASE);
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    __atomic_add_fetch(&Z.gen, 1u, __ATOMIC_ACQ_REL);
    __atomic_store_n(&Z.ok, 0, __ATOMIC_RELEASE);
    __atomic_add_fetch(&Z.gen, 1u, __ATOMIC_ACQ_REL);
    lg("GVS gv_scan: the search is over (%s): no scans, no game depth or vectors for the rest of this session\n", why);
#endif
}

// gv_mvfg_target for a wide target (V copied under the gen protocol by the caller)
static int mvw_target(uint32_t t[8], uint64_t *addr, uint32_t *bytes, uint32_t *gen, float *scale, pm4_desc_t d,
                      uint64_t a, uint32_t w, uint32_t h, uint32_t g0, const gvw_dec_t *dec)
{
    uint32_t sw, sh;
    scene_size(&sw, &sh);
    int tok = g_gvwide_ext ? gvw_target_ok_ext(d.depth, d.fmt, d.num, w, h, d.pitch, d.alloc_h, sw, sh)
                           : gvw_target_ok(d.depth, d.fmt, d.num, w, h, d.pitch, d.alloc_h, sw, sh);
    if (!tok) return 0;
    if (d.fmt == 9u && __atomic_load_n(&g_sqv.ready, __ATOMIC_ACQUIRE) <= 0) return 0;
    if (uv_is(a) && !(a = g_uv_now ? g_uv_now() : 0u)) return 0;
    uint32_t bpp = g_gvwide_ext ? gvw_bpp_ext(d.fmt, d.num) : gvw_bpp(d.fmt, d.num);
    uint64_t size = (uint64_t)d.pitch * d.alloc_h * bpp;   // mv32 / rgba16: 8 bytes for 32_32 or 16_16_16_16
    if (__atomic_load_n(&V.mem_addr, __ATOMIC_RELAXED) != a || ++V.mem_frames >= 60u) {
        int mg = mem_ok_canvas((uintptr_t)a, (size_t)size, PROT_GPU_READ);
        __atomic_store_n(&V.mem_good, mg, __ATOMIC_RELEASE);
        __atomic_store_n(&V.mem_addr, a, __ATOMIC_RELEASE);
        V.mem_frames = 0;
    }
    if (!__atomic_load_n(&V.mem_good, __ATOMIC_RELAXED)) {
        if (V.seeded) __atomic_or_fetch(&g_gvc_req, GVC_REQ_V_UNREADABLE, __ATOMIC_ACQ_REL);   // gvcache: unseed
        return 0;
    }
    if (d.num == 4u || d.num == 5u) d.num -= 4u;   // the same bits as UNORM / SNORM: image_load gives floats (gvw_hyps knows)
    if (!mk_t_target(t, a, &d, w, h)) return 0;
    g_mvw_sq = d.fmt == 9u;
    if (g_mvw_sq) t[3] = (t[3] & ~0xFFFu) | (strcmp(dec->name, "sq-xy") != 0 ? 5u | 6u << 3 : 4u | 5u << 3) | 7u << 6 | 1u << 9;   // for sqv8: the root of x, that of y, the signs
    *addr = a; *bytes = (uint32_t)size; *gen = g0; *scale = 1.0f;
    memcpy(g_mvw_name, dec->name, sizeof(g_mvw_name));
    g_mvw_dec[0] = dec->ax; g_mvw_dec[1] = dec->ay; g_mvw_dec[2] = dec->bx; g_mvw_dec[3] = dec->by;
#if GV_FIT
    g_mvw_strict = !strcmp(dec->name, "px*2") || !strcmp(dec->name, "-px*2") || !strcmp(dec->name, "px/2") ||
                   !strcmp(dec->name, "-px/2") || !strcmp(dec->name, "px*s") || !strcmp(dec->name, "-px*s") ||
                   !strcmp(dec->name, "px*s-") || !strcmp(dec->name, "-px*s+");
    if (V.weak) g_mvw_strict |= 2;
    if (V.seeded && uv_is(V.addr)) g_mvw_strict |= 4;
    if (__atomic_load_n(&g_gvf_bk_gen, __ATOMIC_ACQUIRE) == g0 && g_gvf_bk) g_mvw_strict |= 8;
    if (uv_is(V.addr)) g_mvw_strict |= 16;
    if (d.fmt == 9u || d.num == 1u) g_mvw_strict |= 64; else if (d.num == 0u) g_mvw_strict |= 32;   // UINT / SINT are read as UNORM / SNORM
#endif
    g_mvw_cur = 1;
    return 1;
}

// T# (FLOAT 16_16, 1920x1080) of the cached velocity target + its decode scale; 0 = no target / not mapped / not
// GPU-readable (the canvas runs its own flow). The GPU range is re-checked every 60 frames and on a new address.
void gv_scene_changed(void)
{
    uint64_t now = sceKernelGetProcessTime();
    __atomic_store_n(&g_scene_moved, now ? now : 1ull, __ATOMIC_RELEASE);
}
int gv_mvfg_target(uint32_t t[8], uint64_t *addr, uint32_t *bytes, uint32_t *gen, float *scale)
{
#ifdef SCENE_MOVE_US
    if (scene_moving()) return 0;
#endif
    if (!g_mvfg || g_scan_done) return 0;
#ifdef GVCAM_MAX_CAND
    if (__atomic_load_n(&g_mv_done, __ATOMIC_ACQUIRE)) return 0;
#endif
    if (g_gvwide) g_mvw_cur = 0;
    uint32_t g0 = __atomic_load_n(&V.gen, __ATOMIC_ACQUIRE);
    if ((g0 & 1u) || !__atomic_load_n(&V.ok, __ATOMIC_ACQUIRE)) return 0;
    const uint32_t ds = __atomic_load_n(&V.drs_seq, __ATOMIC_ACQUIRE);
    pm4_desc_t d = V.d; uint64_t a = V.addr; uint32_t w = V.w, h = V.h; float sc = V.scale;
    int vw = V.wide; gvw_dec_t dec = V.dec;
    __atomic_thread_fence(__ATOMIC_ACQUIRE);
    if (__atomic_load_n(&V.gen, __ATOMIC_ACQUIRE) != g0 || (ds & 1u) || __atomic_load_n(&V.drs_seq, __ATOMIC_ACQUIRE) != ds) return 0;
    if (g_gvwide_fg && vw) return mvw_target(t, addr, bytes, gen, scale, d, a, w, h, g0, &dec);
    if (w != 1920u || h != 1080u || d.fmt != 5u || d.num != 7u || d.depth) return 0;
    uint64_t size = (uint64_t)d.pitch * d.alloc_h * 4u;
    if (!size || size > 0x4000000u) return 0;
    if (__atomic_load_n(&V.mem_addr, __ATOMIC_RELAXED) != a || ++V.mem_frames >= 60u) {
        int mg = mem_ok_canvas((uintptr_t)a, (size_t)size, PROT_GPU_READ);
        __atomic_store_n(&V.mem_good, mg, __ATOMIC_RELEASE);
        __atomic_store_n(&V.mem_addr, a, __ATOMIC_RELEASE);
        V.mem_frames = 0;
    }
    if (!__atomic_load_n(&V.mem_good, __ATOMIC_RELAXED)) {
        if (V.seeded) __atomic_or_fetch(&g_gvc_req, GVC_REQ_V_UNREADABLE, __ATOMIC_ACQ_REL);   // gvcache: unseed
        return 0;
    }
    if (!mk_t_target(t, a, &d, w, h)) return 0;
    *addr = a; *bytes = (uint32_t)size; *gen = g0; *scale = sc;
    return 1;
}

// the canvas check failed for a while: drop the target and scan again (IO thread, at most every 10 s)
void gv_mvfg_invalid(void)
{
    if (!g_mvfg || !V.ok) return;
#if GV_FIT
    // canvas thread: only a request; the IO thread drops the target (mvinv_tick), V has one writer
    if (!g_mvinv_apply) { __atomic_store_n(&g_mvinv_req, __atomic_load_n(&V.gen, __ATOMIC_ACQUIRE) + 1u, __ATOMIC_RELEASE); return; }
#endif
    if (g_vn_trust_addr && g_vn_trust_addr == V.addr) { g_vn_trust_addr = 0; vn_event(VN_LOST, 0, 0); }   // notify
    __atomic_store_n(&V.id, 0, __ATOMIC_RELEASE);
    if (g_gvwide_fg && V.wide && !V.seeded) { mvw_invalid(); return; }   // seeded: banned + counted by gvcache below
    uint64_t a = V.addr;
    if (V.seeded) __atomic_or_fetch(&g_gvc_req, GVC_REQ_V_FAILED, __ATOMIC_ACQ_REL);
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    V.ok = 0; V.seeded = 0; V.pinned = 0; V.id_miss = 0u; V.lost++;
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    __atomic_store_n(&g_mvban_req, a, __ATOMIC_RELEASE);
    V.want_scan = 1;
    lg("GVM game vectors failed the canvas check: target %010llx dropped (not picked again for %u s), rescan (lost %u)\n",
       (unsigned long long)a, MVFG_BAN_US / 1000000u, V.lost);
}

// gv_wide (canvas): the decode of the target the last gv_mvfg_target returned, 1 = a wide target (gmv_splat_w)
int gv_wide_on(void) { return g_gvwide_fg; }
int gv_wide_possible(void) { return g_gvwide_fg || (g_mvfg && g_mv_npin > 0 && !g_mv_pin_hint && !g_gvwc.diag); }
void gv_wide_code_ready(int ready) { __atomic_store_n(&g_gvwide_code_ok, ready < 0 ? -1 : (ready ? 1 : 0), __ATOMIC_RELEASE); }
int gv_mvfg_wide(float dec[4])
{
    if (!g_gvwide_fg || !g_mvw_cur) return 0;
    for (int i = 0; i < 4; i++) dec[i] = g_mvw_dec[i];
    return 1;
}
// canvas thread: the failed checks of target generation gen (the one the canvas judged; a stale one is ignored)
void gv_mvfg_invalid_gen(uint32_t gen)
{
#if GV_FIT
    if (!g_mvfg) return;
    __atomic_store_n(&g_mvinv_req, gen + 1u, __ATOMIC_RELEASE);
#else
    (void)gen;
    gv_mvfg_invalid();
#endif
}
// 1 = the wide target of the last gv_mvfg_target has a px-scale decode (px*2, -px*2, px/2, -px/2, px*s, -px*s): a scale error passes
// the 0.75 check, the canvas asks for sv <= 0.5 s0 there (review R-GC1)
int gv_mvfg_wide_strict(void)
{
#if GV_FIT
    return g_gvwide_fg && g_mvw_cur ? g_mvw_strict : 0;
#else
    return 0;
#endif
}
// zero-vector test of a wide target (gvw_check): 1 = the picture moves, the vectors do not
int gv_mvfg_check_wide(const float *st)
{
    return gvw_check(st);
}
void gv_mvfg_wide_note(uint32_t good, uint32_t neutral, uint32_t bad)
{
    if (!g_gvwide_fg) return;
    lg("GVW canvas check of %010llx decode %d/%d '%s' since the last PASSES line: good %u, no evidence %u, bad %u\n",
       (unsigned long long)V.addr, V.hyp + 1, V.nhyp, V.dec.name, good, neutral, bad);
}

// IO thread: 1 = the canvas cannot use a target now (FG off, canvas stopped): no frame-generator scans; 0 = scan again,
// the pause starts over. The diagnostics table (depth_probe) keeps running.
void gv_probe_idle(int idle)
{
    idle = idle != 0;
    if (idle == g_probe_idle) return;
    g_probe_idle = idle;
    if (!idle) { P.empty = 0; P.small = 0; }
    lg("GVP frame-generator scans %s\n", idle ? "paused: the canvas does not run (FG off or canvas stopped)" : "resumed");
}

void gv_mv_gate_diag(uint32_t *zw, uint32_t *zh, uint32_t *zfmt, int *zok, uint32_t *vw, uint32_t *vh, int *vok)
{
    int done = __atomic_load_n(&g_scan_done, __ATOMIC_ACQUIRE);
    uint32_t zg0 = __atomic_load_n(&Z.gen, __ATOMIC_ACQUIRE);
    int zo = (!done && !(zg0 & 1u) && __atomic_load_n(&Z.ok, __ATOMIC_ACQUIRE)) ? 1 : 0;
    uint32_t zw0 = zo ? Z.w : 0u, zh0 = zo ? Z.h : 0u, zf0 = zo ? Z.d.fmt : 0u;
    if (zo && __atomic_load_n(&Z.gen, __ATOMIC_ACQUIRE) != zg0) { zo = 0; zw0 = zh0 = zf0 = 0u; }
    uint32_t vg0 = __atomic_load_n(&V.gen, __ATOMIC_ACQUIRE);
    int vo = (!done && !(vg0 & 1u) && __atomic_load_n(&V.ok, __ATOMIC_ACQUIRE)) ? 1 : 0;
    uint32_t vw0 = vo ? V.w : 0u, vh0 = vo ? V.h : 0u;
    if (vo && __atomic_load_n(&V.gen, __ATOMIC_ACQUIRE) != vg0) { vo = 0; vw0 = vh0 = 0u; }
    if (zw) *zw = zw0;
    if (zh) *zh = zh0;
    if (zfmt) *zfmt = zf0;
    if (zok) *zok = zo;
    if (vw) *vw = vw0;
    if (vh) *vh = vh0;
    if (vok) *vok = vo;
}

int gv_scan_only_on(void) { return g_scan_only == 1; }
void gv_search_close(void)   // inside plugin_load: no lg, no stdio
{
    g_search_shut = 1;   // gv_load (classic) and gv_scan_only_start ask it: they arm the walks anew
    if (!g_probe || g_probe_diag) return;
    __atomic_store_n(&g_scan_done, 1, __ATOMIC_RELEASE);
    g_sum_said |= 2;
}
int gv_searching(void)
{
    return g_live && g_probe && g_scan_only != 2 && !g_probe_diag && !__atomic_load_n(&g_scan_done, __ATOMIC_ACQUIRE) &&
           !__atomic_load_n(&g_mv_done, __ATOMIC_ACQUIRE) && !__atomic_load_n(&g_search_locked, __ATOMIC_ACQUIRE) &&
           !__atomic_load_n(&V.id, __ATOMIC_ACQUIRE);
}

void gv_scan_only_start(void)
{
    if (g_scan_only || g_search_shut) return;
    g_gv_alloc = NULL;   // step-5 scan-only: strictly 0 bytes of DirectMemory and FlexibleMemory
    if (!strcmp(g_title, "UNKNOWN")) gv_read_title();
    memset(&S, 0, sizeof(S));
    memset(&P, 0, sizeof(P));
    S.st = ST_OFF;
    g_gvc_game_n = 0; g_sum_cmax = 0; g_sum_said = 0; g_scan_walk_us = 0;
    g_zsw_addr = 0; g_zsw_n = 0; g_zsw_gen = 0;
    g_zero_cand_scans = 0; g_zero_cand_gp = 0; g_zero_slow = 0; g_zero_slow_z = 0; g_verdict_req = 0;
    taa_reset();
    g_probe_diag = 0; g_mv = 0; g_pd_split = 0;
    g_mvfg = 0; g_gvwide_fg = 0; g_zfg = 0; g_egomo = 0; g_egomo_conf = 0;
    g_gvwide = 1; g_mvsearch &= 0; g_mvsearch |= 1; g_gvscan = 1;
    g_probe_idle = 0; g_scan_blocked = 0; g_scan_done = 0;
    g_search_locked = 0; g_mv_done = 0; g_cam_only_scan = 0;
    g_flip_dt_us = 0; g_flip_t_prev = 0;
    g_search_slow = 0; g_slow_cpu_us = 0; g_slow_act_us = 0; g_slow_walk_seen = 0; g_slow_t_last = 0;
    g_cam_only_t_last = 0; g_cam_only_us = 0; g_cam_only_zero = 0;
    g_walk_stuck_boost = 0; g_walk_stuck_ev = 0; g_walk_stuck_total = 0; g_walk_stuck_fr = 0; g_walk_stuck_capped = 0;
    g_pin_absent_scans = 0;
    g_last_scan_budget_us = 0;
    memset(&R, 0, sizeof(R));
    R.pf.readable = pm4_readable; R.pf.readable_fresh = pm4_readable_fresh; R.pf.region_end = pm4_region_end; R.pf.clock = pm4_clock;
    R.pf.budget_us = GVS_WALK_MS * 1000u; R.pf.max_dwords = 8u << 20;
    gvs_init_walk(0);
    g_gv_neo = sceKernelIsNeoMode() ? 1 : 0;
    prof_set_readable(prof_rd);
    g_probe = 1; g_armed = 1; g_started = 1;
    P.t_scan = sceKernelGetProcessTime();
    g_scan_only_t0 = P.t_scan;
    g_light_scan = 0; g_scan_state = 1;
    g_scan_only = 1;
    g_live = 1;
    lg("GVS scan-only start: title %s ver %s (PM4 walk + profile without canvas, 0 bytes DirectMemory, max %u game scans)\n",
       g_title, g_appver, GV_SCAN_ONLY_GAMES);
}

// the probe arming of gv_probe_load / gv_cam_load / gv_egomo_load and the scan state after it, back to a fresh load
// (g_lock held by the caller); gv_scan_only_stop and gv_canvas_disarm
static void gv_probe_reset_locked(void)
{
    __atomic_store_n(&g_live, 0, __ATOMIC_RELEASE);
    g_started = 0;
    g_probe = 0;
    g_armed = 0;
    g_probe_diag = 0; g_mv = 0; g_pd_split = 0;
    g_mvfg = 0; g_zfg = 0; g_zfg_cam = 0; g_egomo = 0; g_egomo_conf = 0;
    g_mv_npin = 0; g_mv_pin_hint = 0;
    g_gvwide = 0; g_gvwide_fg = 0; g_gvwide_code_ok = -1; g_mvsearch = 0; g_gvscan = 0; g_scan_mbs = 1;
    g_gv_alloc = NULL;
    if (g_pd_mem < 0) g_pd_mem = 0;
    g_scan_state = 0; g_scan_done = 0; g_scan_blocked = 0; g_probe_idle = 0;
    g_search_locked = 0; g_mv_done = 0; g_cam_only_scan = 0;
    g_flip_dt_us = 0; g_flip_t_prev = 0;
    g_search_slow = 0; g_slow_cpu_us = 0; g_slow_act_us = 0; g_slow_walk_seen = 0; g_slow_t_last = 0;
    g_cam_only_t_last = 0; g_cam_only_us = 0; g_cam_only_zero = 0;
    g_walk_stuck_boost = 0; g_walk_stuck_ev = 0; g_walk_stuck_total = 0; g_walk_stuck_fr = 0; g_walk_stuck_capped = 0;
    g_pin_absent_scans = 0;
    g_last_scan_budget_us = 0;
    {
        uint32_t zg = (Z.gen | 1u);
        __atomic_store_n(&Z.gen, zg, __ATOMIC_RELEASE);
        memset(&Z, 0, sizeof(Z));
        __atomic_store_n(&Z.gen, zg + 1u, __ATOMIC_RELEASE);
        uint32_t vg = (V.gen | 1u);
        __atomic_store_n(&V.gen, vg, __ATOMIC_RELEASE);
        memset(&V, 0, sizeof(V));
        __atomic_store_n(&V.gen, vg + 1u, __ATOMIC_RELEASE);
    }
    memset(g_zrej, 0, sizeof(g_zrej)); g_zrej_next = 0;
    g_znoise = g_zadopt = g_zlook_a = 0; g_zlook_fr = g_zlook_n = g_zlook_good = g_zlook_new = g_zback = g_zlook_bad = g_zlook_scan = 0; g_zflat = g_zlook_i = g_zdrop = 0;
    memset(g_zlook, 0, sizeof(g_zlook));
    g_zst_on = g_vst_on = 0; g_zst_gen = g_vst_gen = 0;
    g_zsw_addr = 0; g_zsw_n = 0; g_zsw_gen = 0;
    memset(&P, 0, sizeof(P));
    memset(&S, 0, sizeof(S));
    S.st = ST_OFF;
    memset(&R, 0, sizeof(R));
    g_mvc_n = 0;
    memset(&g_scene, 0, sizeof(g_scene)); memset(&g_scene_next, 0, sizeof(g_scene_next)); g_scene_wh = 0; g_scene_moved = 0; g_scene_ask = 0;
    g_sum_n = 0; memset(g_sum, 0, sizeof(g_sum));
    g_sum_cmax = 0; g_sum_said = 0; g_sum_found_req = 0;
    g_verdict_req = 0; g_zero_cand_scans = 0; g_zero_cand_gp = 0; g_zero_slow = 0; g_zero_slow_z = 0; g_gvc_game_n = 0;
    g_scan_walk_us = 0; g_scan_act_us = 0; g_scan_t_last = 0; g_scan_t_status = 0;
    g_scan_cpu_us = 0; g_scan_walk_seen = 0; g_sum_t_game0 = 0; g_sum_t_trust = 0;
    g_scan_min = 8u; g_scan_cpu_ms = 15000u;
    memset(g_mvban, 0, sizeof(g_mvban)); g_mvban_req = 0; g_mvfg_only_banned = 0;
    memset(g_mvw, 0, sizeof(g_mvw)); g_mvw_next_req = 0; g_gvc_ban_addr = 0;
    g_mvw_ndead = 0; g_mvw_dead_gvc = 0; g_mvw_mov_us = 0; g_mvw_retry_mov0 = 0; g_mvw_retry_pend = 0; g_mvw_lent = 0; g_mvw_retry_done = 0;
    g_mvw_gaveup = 0;
    g_mvw_unk_next = 0; g_mvw_unk_addr = 0; g_mvw_unk_n = 0; g_mvw_route_said = 0;
}

void gv_scan_only_stop(void *(*alloc)(size_t len, size_t align, int type))
{
    if (!g_scan_only) return;
    while (__atomic_exchange_n(&g_lock, 1u, __ATOMIC_ACQUIRE)) {}
    __atomic_store_n(&g_live, 0, __ATOMIC_RELEASE);
    g_scan_only = 0;
    g_scan_only_t0 = 0;
    gv_probe_reset_locked();
    __atomic_store_n(&g_lock, 0u, __ATOMIC_RELEASE);
    lg("GVS scan-only stop: title %s -> restoring live canvas probe state\n", g_title);
    if (alloc) { gv_probe_load(alloc); gv_egomo_load(alloc); }
}

// #84 PROPATH: plugin_load armed the canvas probe (no GVO memory: gv_start's probe branch sets g_live without it), then
// RegisterBuffers moved the launch to classic 2.36. The classic pass emits into GVO (gv_emit_eof), so the canvas arming
// is dropped here and main.c arms classic with gv_load, as a classic boot does. Before gv_start only.
int gv_canvas_disarm(void)
{
    if (g_started || g_scan_only) return 0;
    while (__atomic_exchange_n(&g_lock, 1u, __ATOMIC_ACQUIRE)) {}
    int was = g_probe || g_armed;
    gv_probe_reset_locked();
    g_camcb = 0; g_cammv = 0; g_camcap = 0; g_camrun = 0; g_camraw = 0;
    __atomic_store_n(&g_lock, 0u, __ATOMIC_RELEASE);
    if (was) lg("GV: canvas probe disarmed (the launch moved to classic 2.36 before its first flip)\n");
    return was;
}

// ---- camnet (cam_mv): the canvas side of the camera follow (gvcam.h) ----
// CAMNET-b Z2: a VideoOut flip that ends without gv_frame_end (FG skipped this frame): the follow's list is spent too
void gv_cam_mv_flip(void)
{
    vf_frame_end();
    if (g_camcap || g_camrun) camcap_skip();
    if (g_camraw) camraw_skip();
    if (CF_RUN()) camfol_frame_end();
}

// F1: captures in a row whose camera matrix bytes did not change (a still camera or a stale CB)
uint32_t gv_cam_mv_static(void)
{
    return g_cammv ? CF.same_n : 0u;
}

int gv_cam_mv_live(void) { return g_cammv && !g_camcap && g_cfm && camfol_on(); }
int gv_cam_mv_on(void) { return g_cammv && !g_camcap; }   // camcap: the follow runs, the canvas never reads it

void gv_cam_mv_confirm(int on)
{
    if (!g_cammv) return;
    int was = __atomic_exchange_n(&g_cammv_conf, on ? 1 : 0, __ATOMIC_ACQ_REL);
    if (was != (on ? 1 : 0))
        lg("GVCAM cam_mv: canvas check %s the camera vectors\n", on ? "confirmed (good >= bad): the camera counts for LOCKED"
                                                                    : "no longer confirms");
}

// ---- egomo (/data/bb_probe/egomo, default off): colour + Z32F camera ego-motion without ViewProj search ----
#include "egomo.h"

typedef struct {
    volatile uint32_t state;   // 0 empty, 1 writing (submit), 2 ready (IO)
    uint32_t seq;
    ego_samp_t samp[EGO_N];
    ego_pt_t   pts[EGO_N];
    float      scratch[EGO_N];
} egomo_io_mem_t;

static egomo_io_mem_t *g_egm = NULL;
static size_t g_egm_sz = 0;
static int g_egm_nomem = 0;
static int g_ego_pinned = 0;
static float g_ego_hfov = 75.0f;
static volatile uint32_t g_ego_fx_bits = 0x3FA69C53u;   // 1.303225f (hfov 75 deg)
static volatile uint32_t g_ego_fy_bits = 0x401447C0u;   // 2.316845f (hfov 75 deg, 16:9)
static struct {
    uint32_t fits, ok_n, us_sum, us_max, fov_wins[5];
    volatile uint32_t w_fits, w_us_sum, w_us_max;
    double   inl_sum;
    uint64_t t_log;
} EGO_IO;

static void egomo_publish_hfov(float hfov)
{
    float fx = 1.303225f, fy = 2.316845f;
    ego_fx_fy_from_hfov(hfov, &fx, &fy);
    uint32_t bx, by;
    memcpy(&bx, &fx, 4);
    memcpy(&by, &fy, 4);
    g_ego_hfov = hfov;
    __atomic_store_n(&g_ego_fx_bits, bx, __ATOMIC_RELEASE);
    __atomic_store_n(&g_ego_fy_bits, by, __ATOMIC_RELEASE);
}

int gv_egomo_on(void) { return g_egomo; }

void gv_egomo_fx_fy(float *fx, float *fy)
{
    uint32_t bx = __atomic_load_n(&g_ego_fx_bits, __ATOMIC_ACQUIRE);
    uint32_t by = __atomic_load_n(&g_ego_fy_bits, __ATOMIC_ACQUIRE);
    memcpy(fx, &bx, 4);
    memcpy(fy, &by, 4);
}

int gv_egomo_load(void *(*alloc)(size_t len, size_t align, int type))
{
    if (g_scan_only) return 0;   // scan-only promises 0 bytes of FlexibleMemory and DirectMemory
    if (g_egomo) return 1;
    int fd = sceKernelOpen(GV_DIR "/egomo", 0, 0);
    if (fd < 0) return 0;        // no /data/bb_probe/egomo: 0 work, 0 memory, 0 logs
    char b[256];
    long n = (long)sceKernelRead(fd, b, sizeof(b) - 1u);
    sceKernelClose(fd);
    if (n < 0) n = 0;
    b[n] = 0;
    if (!strcmp(g_title, "UNKNOWN")) gv_read_title();
    // '*', '1', 'on', 'all' or listed CUSAxxxxx (with regional family, optional hfov=<deg>) -> on; empty / absent / '0' / 'off' -> off
    float hfov = 75.0f;
    int pinned = 0;
    if (!egomo_flag_decide(b, g_title, gv_same_title, &hfov, &pinned)) return 0;

    g_egomo = 1;
    g_ego_pinned = pinned;
    egomo_publish_hfov(hfov);

    if (!g_probe) {
        g_gv_alloc = alloc;
        memset(&R, 0, sizeof(R));
        R.pf.readable = pm4_readable; R.pf.readable_fresh = pm4_readable_fresh; R.pf.region_end = pm4_region_end;
        R.pf.clock = pm4_clock;
        R.pf.budget_us = 10000u;
        R.pf.max_dwords = 8u << 20;
        g_gv_neo = sceKernelIsNeoMode() ? 1 : 0;
        prof_set_readable(prof_rd);
        g_probe = 1;
        g_armed = 1;
    }
    if (!g_zfg) {
        g_zfg = 1;
        g_zfg_cam = 1;   // depth target armed for egomo only; gv_zfg_mbs() == 0 so depth_mbs squares path stays off
    }
    // no %f here: called from plugin_load, where a float vararg makes libc use aligned SSE stores on a stack that is
    // not 16-byte aligned (SIGBUS in libSceLibcInternal, beta4 CUSA00207) -> integer tenths only
    klog("[bb_probe] egomo: title %s ver %s armed (hfov %d.%d deg %s, depth_mbs off, 0 DirectMemory)\n",
         g_title, g_appver, (int)hfov, (int)(hfov * 10.0f) % 10, g_ego_pinned ? "pinned" : "auto");
    return 1;
}

void gv_egomo_submit_samples(const void *samp3600, uint32_t seq)
{
    if (!g_egomo || !samp3600) return;
    egomo_io_mem_t *m = __atomic_load_n(&g_egm, __ATOMIC_ACQUIRE);
    if (!m) return;
    uint32_t exp = 0u;
    if (!__atomic_compare_exchange_n(&m->state, &exp, 1u, 0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED)) return;
    m->seq = seq;
    memcpy(m->samp, samp3600, EGO_SAMP_BYTES);
    __atomic_store_n(&m->state, 2u, __ATOMIC_RELEASE);
}

static void egomo_io_tick(uint64_t now)
{
    if (!g_egomo || g_scan_only) return;
    egomo_io_mem_t *m = __atomic_load_n(&g_egm, __ATOMIC_ACQUIRE);
    if (!m && !g_egm_nomem) {
        g_egm_sz = (sizeof(egomo_io_mem_t) + 0xFFFFu) & ~(size_t)0xFFFFu;
        egomo_io_mem_t *p = (egomo_io_mem_t *)gvp_map(g_egm_sz, 16u << 20, "egomo io");
        if (!p) { g_egm_nomem = 1; return; }
        memset(p, 0, g_egm_sz);
        __atomic_store_n(&g_egm, p, __ATOMIC_RELEASE);
        m = p;
    }
    if (!m) return;
    if (__atomic_load_n(&m->state, __ATOMIC_ACQUIRE) == 2u) {
        uint64_t t0 = sceKernelGetProcessTime();
        float fx = 1.303225f, fy = 2.316845f;
        gv_egomo_fx_fy(&fx, &fy);
        ego_pose_t pose;
        double sc0 = 1.0;
        int ok = egomo_fit_pose_cpu(m->samp, fx, fy, m->pts, m->scratch, &pose, &sc0);
        if (!g_ego_pinned && ok && pose.inl >= 0.35f) {
            float rot2 = (pose.R[1] - pose.R[3]) * (pose.R[1] - pose.R[3]) +
                         (pose.R[2] - pose.R[6]) * (pose.R[2] - pose.R[6]) +
                         (pose.R[5] - pose.R[7]) * (pose.R[5] - pose.R[7]);
            if (rot2 >= 1e-4f && (EGO_IO.fits & 7u) == 0u) {
                static const float cands[5] = { 55.0f, 70.0f, 80.0f, 91.5f, 104.0f };
                int best_k = -1;
                double best_sc = sc0 - 0.008;
                for (int k = 0; k < 5; ++k) {
                    float cfx = 1.f, cfy = 1.f;
                    ego_fx_fy_from_hfov(cands[k], &cfx, &cfy);
                    ego_pose_t cp;
                    double cs = 1.0;
                    if (egomo_fit_pose_cpu(m->samp, cfx, cfy, m->pts, m->scratch, &cp, &cs) && cs < best_sc) {
                        best_sc = cs;
                        best_k = k;
                    }
                }
                if (best_k >= 0 && ++EGO_IO.fov_wins[best_k] >= 6u) {
                    float nh = 0.75f * g_ego_hfov + 0.25f * cands[best_k];
                    egomo_publish_hfov(nh);
                    memset(EGO_IO.fov_wins, 0, sizeof(EGO_IO.fov_wins));
                }
            }
        }
        uint32_t dt = (uint32_t)(sceKernelGetProcessTime() - t0);
        EGO_IO.fits++;
        if (ok) { EGO_IO.ok_n++; EGO_IO.inl_sum += (double)pose.inl; }
        EGO_IO.us_sum += dt;
        if (dt > EGO_IO.us_max) EGO_IO.us_max = dt;
        __atomic_fetch_add(&EGO_IO.w_fits, 1u, __ATOMIC_RELAXED);
        __atomic_fetch_add(&EGO_IO.w_us_sum, dt, __ATOMIC_RELAXED);
        {
            uint32_t cm = __atomic_load_n(&EGO_IO.w_us_max, __ATOMIC_RELAXED);
            while (dt > cm && !__atomic_compare_exchange_n(&EGO_IO.w_us_max, &cm, dt, 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) {}
        }
        __atomic_store_n(&m->state, 0u, __ATOMIC_RELEASE);
    }
    if (!EGO_IO.t_log) EGO_IO.t_log = now;
    if (EGO_IO.fits && now - EGO_IO.t_log >= 10000000ull) {
        EGO_IO.t_log = now;
        lg("EGOMO io: fits %u (ok %u, inl %.2f), cpu %.2f ms (max %.2f ms), hfov %.1f deg%s\n",
           EGO_IO.fits, EGO_IO.ok_n, EGO_IO.ok_n ? EGO_IO.inl_sum / (double)EGO_IO.ok_n : 0.0,
           (double)EGO_IO.us_sum / (1000.0 * (double)EGO_IO.fits), (double)EGO_IO.us_max / 1000.0,
           (double)g_ego_hfov, g_ego_pinned ? " (pinned)" : "");
        EGO_IO.fits = EGO_IO.ok_n = EGO_IO.us_sum = EGO_IO.us_max = 0;
        EGO_IO.inl_sum = 0.0;
    }
}

void gv_egomo_confirm(int on)
{
    if (!g_egomo) return;
    int was = __atomic_exchange_n(&g_egomo_conf, on ? 1 : 0, __ATOMIC_ACQ_REL);
    if (was != (on ? 1 : 0))
        lg("EGOMO: canvas check %s the ego-motion vectors\n",
           on ? "confirmed (good >= 4*bad, bad <= 20%): egomo counts for LOCKED" : "no longer confirms");
}

void gv_egomo_cpu_stats(uint32_t *us_sum, uint32_t *us_max, uint32_t *fits)
{
    uint32_t n = __atomic_exchange_n(&EGO_IO.w_fits, 0u, __ATOMIC_RELAXED);
    uint32_t s = __atomic_exchange_n(&EGO_IO.w_us_sum, 0u, __ATOMIC_RELAXED);
    uint32_t m = __atomic_exchange_n(&EGO_IO.w_us_max, 0u, __ATOMIC_RELAXED);
    if (fits) *fits = n;
    if (us_sum) *us_sum = s;
    if (us_max) *us_max = m;
}

