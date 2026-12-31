/* Live midpoint renderer. Included in main.c beside the existing PM4 helpers. */
#pragma once
#include "canvas_plan.h"
#include "canvas_weights.h"
#include "room60.h"
#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE
#ifndef SHOT_FRAME_INFO_DEFINED
#define SHOT_FRAME_INFO_DEFINED
typedef struct {
    uint64_t a_addr, g_addr, b_addr;
    uint32_t seq, format, dfmt, width, height, pitch, tiling_mode, tile_idx, neo;
    uint32_t a_w, a_h, a_pitch, a_tiling, a_tile_idx, a_bytes;
    uint8_t  a_layout;
    uint32_t g_w, g_h, g_pitch, g_tiling, g_tile_idx, g_bytes;
    uint32_t b_w, b_h, b_pitch, b_tiling, b_tile_idx, b_bytes;
    uint32_t gov_tier, pcmode, mvmode, shadow, c2mode, cammode, egomode;
    uint32_t cold, hitch_or_cold, gmv_flags, flip_period_us, route;
    int32_t  lite_level, cv_720;
    const char *out_pass;
} ShotFrameInfo;
#endif
static uint32_t *shot_emit_pre(uint32_t *p, uint32_t *dcb_end, const ShotFrameInfo *fi, int *active_out);
static uint32_t *shot_emit_post(uint32_t *p, uint32_t *dcb_end, const ShotFrameInfo *fi, int *active_io);
static void shot_on_build_abort(int *active_io);
static void shot_on_submit(uint32_t seq, volatile uint32_t *label, int active);
static void shot_on_gpu_done(uint32_t seq, uint32_t reset_reason);
static void shot_on_submit_error(void);
#endif

#define CV_LIMIT (37u << 20)
#define CV_CTL_BYTES 0x20000u
#define CV_SLOT_BYTES 0x8000u
#define CV_DCB_END 0x6E00u
#define CV_STAMPS 0x1100u
#define CV_DCB 0x2000u
#define CV_WINDOW 90u
#if defined(__x86_64__) || defined(_M_X64)
#define CV_SFENCE() __asm__ volatile("sfence" ::: "memory")
#else
#define CV_SFENCE() __atomic_thread_fence(__ATOMIC_RELEASE)
#endif
/* two_canvas: what the CPU reads of a finished canvas lies in the pool, and the next canvas writes it again. With the flag the GPU copies
   it here at the end of every canvas, into the end of the slot's list area: the reset flag, the 2.36 tier's camera model, the vector check. No
   list is that long; one that is keeps its room, and nothing goes behind that frame. */
#define CV_EV_OFF 0x6180u
#define CV_EV_ZCM (CV_EV_OFF + 0x20u)    /* 64 bytes, and zc8's tile count behind them */
#define CV_EV_STATS (CV_EV_OFF + 0x80u)
_Static_assert(CV_EV_OFF > CV_DCB && !(CV_EV_OFF & 63u), "two_canvas: the copies lie in the list area");
_Static_assert(CV_TABLE_BYTES <= CV_STAMPS, "canvas descriptor region");
_Static_assert(CV_STAMPS + (CV_COUNT + 2u) * 8u <= CV_DCB, "canvas timestamp region");
_Static_assert(CV_DCB + (80u + CV_COUNT * 32u + 128u + 160u) * 4u <= CV_DCB_END, "canvas DCB region (+ cam_mv / egomo)");

/* camnet (cam_mv, CAMNET_OPUS.md): main.c defines CV_CAMMV 1. With /data/bb_probe/cam_mv off (gv_cam_mv_on() == 0)
   none of the cam_mv code below runs: no memory, no dispatch, no table bytes, the DCB is the one of 768fdb1. On: a game
   without a velocity target and with its depth read this frame gets camera vectors when gv gives the camera of frames
   A and B (gv_cam_mv_capture: the trusted camera CB, H = M_A * M_B^-1 with the jitter removed): xcam8 writes a 480x270
   16_16 FLOAT target (FlexibleMemory, 506 KB) right after the depth flush, and that target goes into the game-vector
   T# slot as a gv_wide target of 1/4 the display size with the decode 1 * raw + 0 (gmv_splat_w, pcnet._vel: the per-cell
   choice between the vector and the own flow is the gmv / pcnet path's own photometric choice). Shadow (net frame on
   screen, gmv check in the tail) until the canvas check confirms the camera (CV_CAM_CONF good checks and good >= bad);
   a confirmed camera falls back to the shadow when bad > good in a window or after 15 bad checks in a row. */
#ifndef CV_CAMCAP
#define CV_CAMCAP 0   /* camcap (dev, main.c): c236tier.h calls gv_camcap_check */
#endif
#ifndef CV_CAMMV
#define CV_CAMMV 0
#endif
#if CV_CAMMV
#define CV_CAM_TAB 0xE80u                 /* xcam8 table in the slot page, after the canvas table */
#define CV_CAM_STAMP 0x1F00u              /* 2 GPU timestamps around xcam8 */
#define CV_CAM_BYTES (480u * 270u * 4u)
#define CV_CAM_GEN 0xCA4D0001u            /* the camera stream's vector generation (pcnet A vectors, harvest) */
#define CV_CAM_CONF 30u
/* a window end drops a confirmed camera only on at least this many bad checks: a still camera gives no good checks
   (|v| < 0.5 everywhere: no evidence), so one frozen verdict of an F1 probe (every 15th frame) would drop it alone;
   3 bad checks span at least two probe gaps (0.5 s at 60 Hz) */
#define CV_CAM_WBAD_MIN 3u
#define CV_CAM_OLD 100u                   /* good checks since its confirmation: one bad window is no reason any more, two in a row are */
#define CV_CAM_BACK 10u                   /* good checks that bring back a camera which was only away */
#define CV_CAM_FORGIVE 600u               /* good checks of a confirmed camera that take one drop back (canvas_cam_judge) */
_Static_assert(CV_TABLE_BYTES <= CV_CAM_TAB && CV_CAM_TAB + 128u <= CV_STAMPS, "cam_mv table");
_Static_assert(CV_STAMPS + (CV_COUNT + 2u) * 8u <= CV_CAM_STAMP && CV_CAM_STAMP + 16u <= CV_DCB, "cam_mv stamps");
static void *cv_cam_buf;
static int cv_cam_state;                  /* 0 not tried, 1 ready, -1 off for the session */
static uint32_t cv_cam_pend, cv_cam_conf, cv_cam_good, cv_cam_bad, cv_cam_neutral, cv_cam_run, cv_cam_logged;
static uint32_t cv_cam_wgood, cv_cam_wbad, cv_cam_wneutral, cv_cam_used, cv_cam_shadow_n, cv_cam_frames, cv_cam_tn;
static uint64_t cv_cam_ticks;
static uint32_t cv_cam_drops, cv_cam_frozen, cv_cam_spend;   /* cv_cam_spend: the pending camera frame was a shadow frame */   /* CAMNET-b: confirmed -> shadow drops (backoff), frozen-vector checks */
#define CV_CAM_MAX_DROPS 5u                 /* the 5th drop turns cam_mv off for the session */
#endif
/* C236T2 (c236tier.h): the classic 2.36 passes as the top canvas tier on frames without game vectors (on by default,
   /data/bb_probe/c236tier overrides). main.c defines CV_C236 1; host tests without it compile none of it. */
#ifndef CV_C236
#define CV_C236 0
#endif
#if CV_C236
static int cv_c236_frame_ok(void);
static void cv_c236_release(const char *why);
static int g_cv_c236; static volatile int cv_c236_user_off, cv_c236_low, g_cv_c236_oom;   /* c236tier.h, for the governor */
#endif
#ifndef CV_EGOMO
#define CV_EGOMO 0
#endif
#if CV_EGOMO
/* egomo (/data/bb_probe/egomo): colour + real Z32F camera ego-motion without ViewProj search. Off by default
   (gv_egomo_on() == 0): 0 memory, 0 dispatches, 0 table bytes, bit-for-bit identical to e76c369. On: 5 GCN passes
   (egomo_pyr, egomo_bm, egomo_solve, egomo_vec, egomo_ref) write a refined 480x270 16_16 FLOAT motion target in one
   1.5 MB FlexibleMemory arena (0 B DirectMemory) and bind it to the game-vector slot with gv_wide decode 1 * raw + 0.
   Shadow until 30 good checks with bad <= 20% (4*bad <= good); 15 bad in a row or window bad > 20% -> shadow again. */
#define CV_EGO_TAB 0xE80u                   /* egomo 256 B table in the slot page (never runs on the same frame as cam_mv) */
#define CV_EGO_STAMP 0x1F10u                /* GPU timestamps: [0..1] total, [2..13] sampled per-pass & barrier stamps */
#define CV_EGO_NSTAMPS 14u
#define CV_EGO_PROBE_MASK 7u                /* sample per-pass GPU stamps 1-in-8 egomo frames (~11/window, negligible cost) */
#define CV_EGO_VEC_BYTES (480u * 270u * 4u)
#define CV_EGO_BUF_BYTES 0x180000u          /* 1.5 MB FlexibleMemory arena (vectors + pyramids + samples + pose + code) */
#define CV_EGO_CODE_OFF  0x170000u          /* 64 KB aligned tail inside cv_ego_buf for the 5 egomo shaders (14.5 KB) */
#define CV_EGO_SAMP_BYTES (3600u * 16u)
#define CV_EGO_GEN 0xE60D0001u
#define CV_EGO_CONF 30u
#define CV_EGO_MAX_DROPS 5u
#define CV_EGO_SH_TAKE 4u                   /* unconfirmed egomo shadow duty cycle: 4 / 32 frames (~0.5 ms/frame avg) */
_Static_assert(CV_TABLE_BYTES <= CV_EGO_TAB && CV_EGO_TAB + 256u <= CV_STAMPS, "egomo table");
_Static_assert(CV_EGO_TAB + 256u <= 0xF80u && 0x1020u + 32u <= CV_STAMPS, "CAMVEC (dev): cv8 table 0xF80, counters 0x1020");
_Static_assert(CV_STAMPS + (CV_COUNT + 2u) * 8u <= CV_EGO_STAMP && CV_EGO_STAMP + CV_EGO_NSTAMPS * 8u <= CV_DCB, "egomo stamps");
_Static_assert(CV_DCB + (80u + CV_COUNT * 32u + 128u + 256u) * 4u <= CV_DCB_END, "egomo probed DCB");
static void *cv_ego_buf;
static int cv_ego_state;                    /* 0 not tried, 1 ready, -1 off for the session */
static uint32_t cv_ego_off[5];
static uint32_t cv_ego_pend, cv_ego_spend, cv_ego_spar, cv_ego_pseq, cv_ego_pprobe, cv_ego_pn;
static uint32_t cv_ego_conf, cv_ego_good, cv_ego_bad, cv_ego_neutral, cv_ego_run, cv_ego_logged, cv_ego_drops;
static uint32_t cv_ego_wgood, cv_ego_wbad, cv_ego_wneutral, cv_ego_used, cv_ego_shadow_n, cv_ego_frames, cv_ego_tn;
static uint32_t cv_ego_why_logged, cv_ego_conf_seq, cv_ego_coex_seq0, cv_ego_last_src, cv_ego_coex_conf;
static uint32_t cv_ego_sh_seq0, cv_ego_sh_armed;
static uint64_t cv_ego_coex_addr;
static uint64_t cv_ego_ticks, cv_ego_pticks[6], cv_ego_bticks;
#endif
_Static_assert(sizeof(cv_weights) == CV_WEIGHT_BYTES, "canvas packed weights");

/* canvas_10bit: the canvas on the 2_10_10_10 scanout 0x88000000 (T# dfmt 9). Every pass reads and writes the game's
   buffers, the generated frame and the history through T# with the scanout data format in t[1] (UNORM, 4 bytes per
   pixel), as the 2.36 classic did with 10-bit output: only the data format field changes. Opt-in, decided once in
   plugin_load from the file /data/bb_probe/canvas_10bit: no file -> off; '0' -> off; empty, '1' or '*' -> every title;
   otherwise the title ids listed in it (spaces, commas or new lines between). Only the VideoOut format 0x88000000
   (g_cv_scanout_fmt, recorded by RegisterBuffers): HDR10 PQ 0x88740000 (the net is trained on sRGB) and the other
   0x88xxxxxx formats stay refused. */
#define CV_10BIT_FILE "/data/bb_probe/canvas_10bit"
#define CV_10BIT_FORMAT 0x88000000u
static int g_cv_10bit = 0;
static uint32_t g_cv_scanout_fmt = 0;

/* canvas_ring / canvas_10bit lists: a token is the title when it is the same CUSA or one of its regional family
   (overlay/title_families.h, included by main.c before this file; without it - host tests - the exact id) */
static int cv_title_token(const char *s, uint32_t n, const char *title)
{
    uint32_t i = 0;
    while (i < n && title[i] == s[i]) i++;
    if (i == n && title[i] == 0) return 1;
#ifdef VCFG_TITLE_FAMILIES
    if (n == 9u && s[0] == 'C' && s[1] == 'U' && s[2] == 'S' && s[3] == 'A') {
        char id[10];
        memcpy(id, s, 9); id[9] = 0;
        return strcmp(vcfg_title_family(id), vcfg_title_family(title)) == 0;
    }
#endif
    return 0;
}
static int __attribute__((unused)) cv_10bit_decide(const char *text, const char *title)   // used by plugin_load (main.c)
{
    if (!text) return 0;
    int any = 0;
    for (const char *p = text; *p;) {
        while (*p == ' ' || *p == ',' || *p == '\t' || *p == '\r' || *p == '\n') p++;
        if (!*p) break;
        const char *s = p;
        while (*p && *p != ' ' && *p != ',' && *p != '\t' && *p != '\r' && *p != '\n') p++;
        uint32_t n = (uint32_t)(p - s), i = 0;
        if (!any && n == 1u && s[0] == '0') return 0;
        if (n == 1u && (s[0] == '1' || s[0] == '*')) return 1;
        (void)i;
        if (cv_title_token(s, n, title)) return 1;
        any = 1;
    }
    return !any;
}

/* dfmt: T# data format of the scanout (g_t_dfmt), fmt: its VideoOut format (g_cv_scanout_fmt) */
static inline int cv_dfmt_ok(uint32_t dfmt, uint32_t fmt)
{
    return dfmt == 10u || (dfmt == 9u && g_cv_10bit && fmt == CV_10BIT_FORMAT);
}
/* end canvas_10bit */
#ifndef CV_HAVE_G_LOG
static __attribute__((unused)) int g_log = 0;
#endif

/* Lite layout (safe_try_activate: only where the full pool does not fit, or with the canvas_720 flag). The full pool is
   scratch | weights | 1080p history | code | depth A/B, all DirectMemory (garlic). Lite: the weights and the code (also
   the 720p passes, CV_CODE_ALL_BYTES) in one FlexibleMemory block (alloc_flex_gpu, read only by the GPU, as 2.36 kept
   g_gpu / g_work there); DirectMemory pool = scratch | depth A/B [| history]. g_cv_lite 1: with the history (the same
   data as the full canvas); 2: no history, A is read from the game's previous buffer on a 3/4-buffer ring that rotates
   in turn (v2.36 pbuf_skip: the game renders into it again only after this DCB on the same ring), retain_b is not
   dispatched, any other frame is cold (real B). With ring_auto also on a 2-buffer ring: the canvas DCB ends with EOP +
   WAIT_REG_MEM, so the game's next frame cannot write A before the canvas reads finish (the mid flip comes after the
   canvas). Every pool address goes through cv_addr(): pool + offset in the full
   layout, so the full canvas builds the same descriptors as before. */
#define CV_LITE 1
#define CV_LITE_POOL_RING (CV_WEIGHT_OFFSET + (CV_POOL_BYTES - CV_DEPTH_A_OFFSET))
#define CV_LITE_POOL_HIST (CV_LITE_POOL_RING + (CV_CODE_OFFSET - CV_HISTORY_OFFSET))
#define CV_LITE_FLEX_BYTES ((CV_HISTORY_OFFSET - CV_WEIGHT_OFFSET) + ((CV_CODE_ALL_BYTES + 0xFFFFu) & ~0xFFFFu))
#define CV_720_SURFACE ((1280u * 720u * 4u + 0x7FFFu) & ~0x7FFFu)
_Static_assert(CV_WEIGHT_OFFSET + CV_WEIGHT_BYTES <= CV_HISTORY_OFFSET && CV_HISTORY_OFFSET < CV_CODE_OFFSET &&
               CV_CODE_OFFSET < CV_DEPTH_A_OFFSET && CV_DEPTH_A_OFFSET < CV_DEPTH_B_OFFSET, "canvas pool layout");
_Static_assert(CV_CODE_ALL_BYTES <= CV_DEPTH_A_OFFSET - CV_CODE_OFFSET, "np720: the 720p passes fit the full code group");
_Static_assert(CV_RETAIN_PASS == CV_BASE_COUNT - 1u, "ring mode drops the last pass: retain_b must be last (build.py checks the mv / pc orders)");
static int g_cv_lite, g_cv_720;
static void *g_cv_flex;
static int g_cv_ring_auto;   /* 1: ring_auto is on for this title (canvas_ring_auto, main.c): the ring may be 2 buffers */
static size_t cv_pool_need(void);

/* netpool (netpool.h): groups of the full layout that live in the external physhm pool instead of game memory, chosen
   once by safe_try_activate (main.c canvas_np_choose). Group g = the full-layout offsets [cv_np_start[g],
   cv_np_start[g + 1]): 0 scratch (activations), 1 weights, 2 the 1080p history, 3 code, 4 depth A/B. g_cv_np: bit g =
   the group is in the pool at g_cv_np_base[g]. g_cv_np_staged: groups whose contents the netpool thread wrote once
   (weights, code): canvas_setup never writes them. Forms: all five in the pool (g_work = the pool's scratch group,
   g_cv_lite 0); all but the history, which is a DirectMemory block of its own (g_cv_hist); the history alone, the
   rest as the lite canvas (g_cv_lite 1: g_work = scratch | depth in DirectMemory, weights + code in FlexibleMemory).
   g_cv_np 0 (no pool, flag off, pool late or failed): every address below is the one of the build before netpool. */
#ifndef VCFG_NP_STATE_DEFINED
#define VCFG_NP_STATE_DEFINED
static uint32_t g_cv_np, g_cv_np_staged;
static uint64_t g_cv_np_base[5];
static int g_np_work;
static void *g_cv_hist;
static long g_cv_hist_phys;
static size_t g_cv_hist_sz;
#endif
#define CV_NP_SCRATCH 1u
#define CV_NP_WEIGHTS 2u
#define CV_NP_HISTORY 4u
#define CV_NP_CODE 8u
#define CV_NP_DEPTH 16u
static const uint32_t cv_np_start[6] = { 0u, CV_WEIGHT_OFFSET, CV_HISTORY_OFFSET, CV_CODE_OFFSET, CV_DEPTH_A_OFFSET, CV_POOL_BYTES };
/* scan_tail (main.c scan_tail_arm, /data/bb_probe/scan_tail; absent = off): the full-layout offsets [g_cv_tail_lo,
   g_cv_tail_hi) (code + depth, depth, or code) live in the tail slack of our own scanout allocation at g_cv_tail, past
   the nm registered surfaces, and the canvas pool is g_cv_tail_cut bytes smaller: in the full layout the offsets from
   g_cv_tail_hi on (depth, when only the code moved), in the lite 1 layout the history, sit g_cv_tail_cut lower.
   g_cv_tail 0: every address as before. cv_fence0 (/data/bb_probe/cv_fence0): WaitFlipDone(mid) also before the first
   pass of the order (H1 b probe). main.c defines these first (the same guard). */
#ifndef VCFG_SCAN_TAIL_STATE
#define VCFG_SCAN_TAIL_STATE
static uint64_t g_cv_tail __attribute__((unused));
static uint32_t g_cv_tail_lo __attribute__((unused)), g_cv_tail_hi __attribute__((unused)), g_cv_tail_cut __attribute__((unused));
static int g_cv_fence0 __attribute__((unused));
#endif
/* The CPU reads a few bytes the GPU wrote (reset flag, vector check, 64 depth samples). In the pool they are read
   after a clflush of their lines, as the stage C / D probe read the pool after a GPU write (physhm_probe.h); for
   memory that is not cached at all the flush does nothing. */
static inline void cv_np_fresh(const volatile void *p, uint32_t bytes)
{
#if defined(__x86_64__) || defined(_M_X64)
    if (!g_cv_np) return;
    const volatile char *c = (const volatile char *)p;
    for (uint32_t i = 0; i < bytes + 63u; i += 64u) {
        const volatile char *q = c + (i < bytes ? i : bytes - 1u);
        __asm__ volatile("clflush (%0)" :: "r"(q) : "memory");
    }
#else
    (void)p; (void)bytes;
#endif
}
/* The CPU wrote a range of a pool group after the netpool thread's stage (np720: the 720p passes in the code group).
   The pool view is not coherent with the GPU: the written lines go back to memory before the GPU reads them, as
   netpool.h does after its own stage (o->cache_flush = ph_ps4_cache_flush: mfence, clflush per line, mfence). */
static inline void cv_np_writeback(const volatile void *p, uint32_t bytes)
{
#if defined(__x86_64__) || defined(_M_X64)
    if (!bytes) return;
    __asm__ volatile("mfence" ::: "memory");
    for (uint64_t a = (uint64_t)(uintptr_t)p & ~63ull, e = (uint64_t)(uintptr_t)p + bytes; a < e; a += 64u)
        __asm__ volatile("clflush (%0)" :: "r"((const void *)(uintptr_t)a) : "memory");
    __asm__ volatile("mfence" ::: "memory");
#else
    (void)p; (void)bytes;
#endif
}
/* per-frame GPU time of the canvas DCB (ticks of the GPU counter; cv_rate ticks per ms), read and cleared every ~10 s
   by the netpool thread (canvas_np_stats in main.c) */
static volatile uint64_t cv_np_gpu_sum, cv_np_gpu_max;
static volatile uint32_t cv_np_gpu_n, cv_np_gpu_copies;

/* lite ring only for the titles listed in /data/bb_probe/canvas_ring (title ids, any separators); none by default:
   v2.36 read P from the game's buffer for CUSA18723 only, on another path (pcopy8), so nothing is listed here */
static int canvas_ring_listed(void)
{
    FILE *f = fopen("/data/bb_probe/canvas_ring", "r");
    if (!f) return 0;
    char buf[512];
    size_t n = fread(buf, 1, sizeof(buf) - 1u, f);
    fclose(f);
    buf[n] = 0;
    for (char *s = buf; *s;) {   /* tokens = runs of letters / digits (any separators, as before) */
        while (*s && !((*s >= '0' && *s <= '9') || (*s >= 'A' && *s <= 'Z'))) s++;
        char *e = s;
        while (*e && ((*e >= '0' && *e <= '9') || (*e >= 'A' && *e <= 'Z'))) e++;
        if (e > s && cv_title_token(s, (uint32_t)(e - s), g_title_id)) return 1;
        s = e;
    }
    return 0;
}

/* pc-lite (g_cv_lite 3 / 4; flag /data/bb_probe/canvas_pcl, default off, titles listed in mv_fg; safe_try_activate only
   where neither the full nor the lite canvas fits): the canvas runs the net order (cv_pc_order) alone. Pool, all
   DirectMemory, no FlexibleMemory block: the net order's compact scratch (build.py place_pcl: cv_buffer_pcl,
   CV_PCL_*_OFFSET, cv_pc_buf_pcl; reset_flag at 0) | depth A/B | code (no RIFE weights) | history. 3: frame A kept as
   Y 1920x1080 8 bit + CoCg 960x540 8 bit x 2 (3 110 400 bytes instead of 8 294 400), read and written by the _y variants
   of box8 / pc_feat / pc_out / retain_b (cv_passy); 4: no history, A from the game's previous buffer on a 3/4-buffer
   ring as lite 2. Frames: no game vectors -> no generated frame (canvas_build 0: the game's frame as it is); vectors
   but no valid A vectors / depth A -> the net order as a cold frame (real B: pc_out copies B, pc_vcopy / depth_near /
   retain_b set up the next frame); else the net. Every address of a full-layout name goes through CV_O(). */
#define CV_PCL_DEPTH CV_PCL_SCRATCH_BYTES
#define CV_PCL_CODE (CV_PCL_DEPTH + (CV_POOL_BYTES - CV_DEPTH_A_OFFSET))
#define CV_PCL_HIST (CV_PCL_CODE + ((CV_CODE_ALL_BYTES + CV_CODE_HY_BYTES + 0xFFFFu) & ~0xFFFFu))
#define CV_PCL_HIST_Y 2073600u
#define CV_PCL_HIST_BYTES (CV_PCL_HIST_Y + 960u * 540u * 2u)
#define CV_PCL_POOL_RING CV_PCL_HIST
#define CV_PCL_POOL_HY (CV_PCL_HIST + ((CV_PCL_HIST_BYTES + 0xFFFFu) & ~0xFFFFu))
#define CV_O(N) (g_cv_lite >= 3 ? CV_PCL_##N##_OFFSET : CV_##N##_OFFSET)
_Static_assert(CV_PCL_SCRATCH_BYTES <= CV_WEIGHT_OFFSET && CV_PCL_HIST_Y == 1920u * 1080u, "pc-lite pool layout");

/* 0 off (no file, or the title not listed in mv_fg), 1 the file exists, 2 it starts with the word 'force': pc-lite even
   where the full canvas fits (a console check of the pc-lite passes against the full canvas, safe_try_activate) */
#if CV_PC
static int canvas_net_on(void);
#endif
static int canvas_pcl_flag(void)
{
#if CV_PC
    if (!gv_mvfg_on()) return 0;
    FILE *f = fopen("/data/bb_probe/canvas_pcl", "r");   /* the file first: without it gmv_flags is not read */
    if (!f) return 0;
    if (!canvas_net_on()) { fclose(f); return 0; }   /* the net off in gmv_flags: pc-lite would only copy B */
    char w[16] = {0};
    int force = fgets(w, sizeof(w), f) && w[0] == 'f' && w[1] == 'o' && w[2] == 'r' && w[3] == 'c' && w[4] == 'e';
    fclose(f);
    return force ? 2 : 1;
#else
    return 0;
#endif
}

static const char *canvas_mode_name(void)
{
    return g_cv_lite >= 3 ? "pcl" : g_cv_lite ? "lite" : "full";
}

/* an 8-bit UNORM texture, linear (tile 8): the pc-lite history (dfmt 1 = 8, 3 = 8_8); CV_LOWBIT buffers (1, 10 = 8_8_8_8) */
static void canvas_unorm_texture(uint32_t *t, uint64_t a, uint32_t w, uint32_t h, uint32_t pitch, uint32_t dfmt)
{
    make_t_ex(t, a, w, h, pitch, 8u, 0);
    t[1] = (t[1] & 255u) | (dfmt << 20);
}

static int canvas_720_flag(void)
{
    FILE *f = fopen("/data/bb_probe/canvas_720", "r");
    if (!f) return 0;
    fclose(f);
    return 1;
}

static uint64_t cv_addr(uint32_t off)
{
    uint64_t pool = (uint64_t)(uintptr_t)g_work;
    if (g_cv_tail && off >= g_cv_tail_lo && off < g_cv_tail_hi) return g_cv_tail + (off - g_cv_tail_lo);   /* scan_tail */
    if (g_cv_np) {   /* netpool: a group in the pool; the others below, as without it */
        uint32_t g = off < CV_WEIGHT_OFFSET ? 0u : off < CV_HISTORY_OFFSET ? 1u : off < CV_CODE_OFFSET ? 2u :
                     off < CV_DEPTH_A_OFFSET ? 3u : 4u;
        if (g_cv_np & (1u << g)) return g_cv_np_base[g] + (off - cv_np_start[g]);
        if (g == 2u && g_cv_hist) return (uint64_t)(uintptr_t)g_cv_hist + (off - CV_HISTORY_OFFSET);
    }
    if (!g_cv_lite) return pool + off - (g_cv_tail && off >= g_cv_tail_hi ? g_cv_tail_cut : 0u);
    if (g_cv_lite >= 3) {   /* pc-lite: a scratch offset here is a pc-lite one (cv_buffer_pcl, CV_O) */
        if (off >= CV_DEPTH_A_OFFSET) return pool + CV_PCL_DEPTH + (off - CV_DEPTH_A_OFFSET);
        if (off >= CV_CODE_OFFSET) return pool + CV_PCL_CODE + (off - CV_CODE_OFFSET);
        if (off >= CV_HISTORY_OFFSET) return pool + CV_PCL_HIST + (off - CV_HISTORY_OFFSET);
        return pool + off;
    }
    uint64_t flex = (uint64_t)(uintptr_t)g_cv_flex;
    if (off < CV_WEIGHT_OFFSET) return pool + off;
    if (off < CV_HISTORY_OFFSET) return flex + (off - CV_WEIGHT_OFFSET);
    if (off < CV_CODE_OFFSET) return pool + CV_LITE_POOL_RING - (g_cv_tail ? g_cv_tail_cut : 0u) + (off - CV_HISTORY_OFFSET);
    if (off < CV_DEPTH_A_OFFSET) return flex + (CV_HISTORY_OFFSET - CV_WEIGHT_OFFSET) + (off - CV_CODE_OFFSET);
    return pool + CV_WEIGHT_OFFSET + (off - CV_DEPTH_A_OFFSET);
}
static uint8_t *cv_ptr(uint32_t off) { return (uint8_t *)(uintptr_t)cv_addr(off); }
#if CV_PC
_Static_assert(CV_WEIGHT_OFFSET + CV_PC_WB_VQ_OFFSET + CV_PC_WB_BYTES <= CV_HISTORY_OFFSET, "pcnet vq weights fit weight group");
_Static_assert(sizeof(pc_wb_vq) == CV_PC_WB_BYTES, "pcnet vq packed weights");
static inline uint64_t cv_pc_wb_addr(uint32_t wboff)
{
    return g_cv_lite >= 3 ? cv_addr(CV_CODE_OFFSET + CV_PC_WB_PCL_OFFSET) : cv_addr(CV_WEIGHT_OFFSET + wboff);
}
#endif
#ifndef CV_C2
#define CV_C2 0u
#endif
#if CV_C2
#ifndef CV_C2_FILE
#define CV_C2_FILE "/data/bb_probe/c2_nonvec"
#endif
#ifndef CV_C2_R1_FILE
#define CV_C2_R1_FILE "/data/bb_probe/c2_r1.fp16"
#endif
#ifndef CV_C2_BIC_FILE
#define CV_C2_BIC_FILE "/data/bb_probe/c2_bic"
#endif
_Static_assert(CV_WEIGHT_OFFSET + CV_PC_WB_C2_OFFSET + CV_PC_WB_BYTES <= CV_HISTORY_OFFSET, "c2 n7 weights fit weight group");
_Static_assert(sizeof(pc_wb_c2) == CV_PC_WB_BYTES, "c2 n7 packed weights");
static int cv_c2_state;   /* 0 unread, -1 off, 1 enabled by c2_nonvec */
static uint32_t cv_c2_r1_ok, cv_c2_r1_np, cv_c2_r1_need, cv_c2_loading, cv_c2_bic_init;
static uint64_t cv_c2_bic_t;
static volatile uint32_t cv_c2_bic;
static uint32_t cv_c2_pend, cv_c2_prev, cv_c2_warm, cv_c2_used, cv_c2_cold_n, cv_c2_logged = 2u, cv_c2_bic_logged = 2u;

static uint32_t canvas_c2_read_bic(uint32_t def)
{
    FILE *bf = fopen(CV_C2_BIC_FILE, "r");
    if (!bf) return def;
    char w[8] = {0};
    uint32_t r = 1u;
    if (fgets(w, sizeof(w), bf)) {
        const char *c = w;
        while (*c == ' ' || *c == '\t') c++;
        if (*c == '0') r = 0u;
    }
    fclose(bf);
    return r;
}

static void canvas_c2_init(void)
{
    if (__atomic_load_n(&cv_c2_state, __ATOMIC_ACQUIRE)) return;
    FILE *f = fopen(CV_C2_FILE, "r");
    if (!f) { __atomic_store_n(&cv_c2_state, -1, __ATOMIC_RELEASE); return; }
    char buf[512];
    size_t n = fread(buf, 1, sizeof(buf) - 1u, f);
    fclose(f);
    buf[n] = 0;
    int any = 0, on = 0;
    uint32_t bic = 0u;
    for (const char *p = buf; *p;) {
        while (*p == ' ' || *p == ',' || *p == '\t' || *p == '\r' || *p == '\n') p++;
        if (!*p) break;
        const char *s = p;
        while (*p && *p != ' ' && *p != ',' && *p != '\t' && *p != '\r' && *p != '\n') p++;
        uint32_t len = (uint32_t)(p - s);
        if ((len == 3u && s[0] == 'b' && s[1] == 'i' && s[2] == 'c') ||
            (len == 4u && s[0] == 'b' && s[1] == 'i' && s[2] == 'c' && s[3] == 'o')) { bic = 1u; continue; }
        if (len == 3u && s[0] == 'b' && s[1] == 'i' && s[2] == 'l') { bic = 0u; continue; }
        if (!any && len == 1u && s[0] == '0') { __atomic_store_n(&cv_c2_state, -1, __ATOMIC_RELEASE); return; }
        if (len == 1u && (s[0] == '1' || s[0] == '*')) on = 1;
        else if (cv_title_token(s, len, g_title_id)) on = 1;
        any = 1;
    }
    if (!any) on = 1;
    if (!on) { __atomic_store_n(&cv_c2_state, -1, __ATOMIC_RELEASE); return; }
    cv_c2_bic_init = bic;
    __atomic_store_n(&cv_c2_bic, canvas_c2_read_bic(bic), __ATOMIC_RELEASE);
    __atomic_store_n(&cv_c2_state, 1, __ATOMIC_RELEASE);
}

static inline int canvas_c2_active(void)
{
    if (g_cv_np_staged & CV_NP_WEIGHTS) return __atomic_load_n(&cv_c2_r1_np, __ATOMIC_ACQUIRE) != 0u;
    return __atomic_load_n(&cv_c2_r1_ok, __ATOMIC_ACQUIRE) != 0u;
}

static int canvas_c2_stream_r1(FILE *rf, uint8_t *dst, size_t *got_out, int check_hib)
{
    static uint8_t chunk[4096];   /* off fiber stack (CUSA08809 SIGABRT stack guard) */
    size_t got = 0;
    while (got < CV_WEIGHT_BYTES) {
        if (check_hib && __atomic_load_n(&g_mem_hibernating, __ATOMIC_ACQUIRE)) {
            if (got_out) *got_out = got;
            return -1;
        }
        size_t want = CV_WEIGHT_BYTES - got;
        if (want > sizeof(chunk)) want = sizeof(chunk);
        size_t r = fread(chunk, 1, want, rf);
        if (!r) break;
        memcpy(dst + got, chunk, r);
        got += r;
    }
    uint8_t extra = 0;
    if (got == CV_WEIGHT_BYTES && fread(&extra, 1, 1, rf) != 0) got = CV_WEIGHT_BYTES + 1u;
    if (got_out) *got_out = got;
    return got == CV_WEIGHT_BYTES ? 1 : 0;
}
#endif

/* flip thread (canvas_setup): copy embedded base weights from .rodata with 0 disk I/O; bb_io streams c2_r1.fp16 later */
static void canvas_stage_base_weights(uint8_t *dst)
{
    memcpy(dst, cv_weights, CV_WEIGHT_BYTES);
#if CV_PC
    memcpy(dst + CV_PC_WB_VQ_OFFSET, pc_wb_vq, CV_PC_WB_BYTES);
#endif
#if CV_C2
    memcpy(dst + CV_PC_WB_C2_OFFSET, pc_wb_c2, CV_PC_WB_BYTES);
    __atomic_store_n(&cv_c2_r1_ok, 0u, __ATOMIC_RELEASE);
    if (__atomic_load_n(&cv_c2_state, __ATOMIC_ACQUIRE) >= 0)
        __atomic_store_n(&cv_c2_r1_need, 1u, __ATOMIC_RELEASE);
#endif
}

/* netpool background thread (bb_np, main.c canvas_np_stage): stage weights once before the pool is published */
static __attribute__((unused)) void canvas_stage_weights(uint8_t *dst)
{
#if CV_C2
    canvas_c2_init();
    if (__atomic_load_n(&cv_c2_state, __ATOMIC_ACQUIRE) > 0) {
        FILE *rf = fopen(CV_C2_R1_FILE, "rb");
        size_t got = 0;
        int ok = rf && (canvas_c2_stream_r1(rf, dst, &got, 0) == 1);
        if (rf) fclose(rf);
        if (ok) {
            memcpy(dst + CV_PC_WB_VQ_OFFSET, pc_wb_vq, CV_PC_WB_BYTES);
            memcpy(dst + CV_PC_WB_C2_OFFSET, pc_wb_c2, CV_PC_WB_BYTES);
            __atomic_store_n(&cv_c2_r1_np, 1u, __ATOMIC_RELEASE);
            lg("CANVAS: c2_nonvec weights loaded on netpool thread: R1 %u bytes from %s + N7 %u bytes (out=%s)\n",
               CV_WEIGHT_BYTES, CV_C2_R1_FILE, CV_PC_WB_BYTES,
               __atomic_load_n(&cv_c2_bic, __ATOMIC_ACQUIRE) ? "bicubic" : "bilinear");
            return;
        }
        lg("CANVAS: c2_nonvec disabled: %s missing or wrong size (%zu != %u), staying on base canvas\n",
           CV_C2_R1_FILE, got, CV_WEIGHT_BYTES);
        __atomic_store_n(&cv_c2_r1_np, 0u, __ATOMIC_RELEASE);
        __atomic_store_n(&cv_c2_state, -1, __ATOMIC_RELEASE);
    }
#endif
    memcpy(dst, cv_weights, CV_WEIGHT_BYTES);
#if CV_PC
    memcpy(dst + CV_PC_WB_VQ_OFFSET, pc_wb_vq, CV_PC_WB_BYTES);
#endif
}

/* lite ring: the game buffer index of A (the real frame flipped before B) when the last flips rotate over 3 or 4
   distinct buffers in turn and the ring is not a 2-buffer one, or (ring_auto only) over 2 buffers on a 2-buffer ring
   (g_ngame 2 or g_runtime_2buf); -1 otherwise */
static int canvas_ring_from(uint32_t b_index, int two)   /* two: a ring of two will do */
{
    uint32_t n = (uint32_t)g_ngame, c = g_flip_ring_cnt;
    if (n == 2u || g_runtime_2buf) {
        if (!two) return -1;
        n = 2u;   /* A = hist[c - 2], needs c >= 4 */
    }
    if (n < 2u || n > 4u || c < 2u * n) return -1;
    if (g_flip_ring_hist[(c - 1u) & 7u] != b_index) return -1;
    for (uint32_t k = 0; k < n; ++k) {
        uint32_t v = g_flip_ring_hist[(c - 1u - k) & 7u];
        if (v >= 16u || (int)v >= g_mbase || g_flip_ring_hist[(c - 1u - k - n) & 7u] != v) return -1;
        for (uint32_t j = 0; j < k; ++j)
            if (g_flip_ring_hist[(c - 1u - j) & 7u] == v) return -1;
    }
    return (int)g_flip_ring_hist[(c - 2u) & 7u];
}
static int canvas_ring_a(uint32_t b_index) { return canvas_ring_from(b_index, g_cv_ring_auto); }

#include "two_canvas.h"
#include "light_pass.h"
static uint8_t *cv_ctl;
static long cv_ctl_phys;
static uint8_t *cv_initialized_pool;
static void *cv_initialized_flex;
static volatile uint32_t *cv_label;
static uint32_t cv_pending_seq, cv_pending_slot, cv_last_seq, cv_last_route;
/* TWO CANVASES (flag LOG_DIR/two_canvas, "1"; two_canvas.h): a canvas may be sent behind one that still waits on the GPU. cv_pending_* and
   all the cv_pend_* are the older of the two then, the newer one lies in cv_next_* until the older is harvested. Other threads read these: the
   newer is asked first, it moves up before cv_next_seq is cleared, and the ring is in order, so when it is through both are. */
static int cv_two_on;
static int cv_two_free;                  /* main.c, before each build: nothing of ours holds the game's submit thread in this frame. 2: it is held, and two_held is there */
static int cv_two_held;                  /* LOG_DIR/two_held "1" (main.c): a second canvas for a held game too, and a pair that is left out hands on what the next one needs */
static TwoHeld cv_th;
static uint64_t cv_th_tick;              /* cv_th.end in ticks: the rate is measured again and again */
#ifdef CV_VPROBE
/* STUDY (canvas_study_ask): frames that are measured and not shown while the budget governor has FG off */
#define CV_ST_GAP   4u
#define CV_ST_MOST  64u
#define CV_ST_WIN   8u                       /* studied frames between two looks at that */
static uint32_t cv_st_last, cv_st_gap = CV_ST_GAP, cv_st_n, cv_st_all, cv_st_done;
static uint32_t cv_st_near, cv_st_near_late, cv_st_far, cv_st_far_late;
static uint64_t cv_st_ticks;
#endif
static uint32_t cv_st_now;               /* the canvas just built is measured and not shown (STUDY) */
static uint32_t cv_pend_keep;            /* that canvas makes no picture (cv_two_ask, not FREE60); 2: STUDY */
static int cv_two_was;                   /* the game was not held for a frame at least: a second canvas can go here (cv_gov_pics) */
static TwoCanvas cv_tc;
static int cv_lt_on;                     /* LOG_DIR/light_pass "1" (main.c): light_pass.h */
static LightPass cv_lt;                  /* .light: the frames of tier FULL are made by the passes of tier 1 for now, on the game's vectors only */
static uint32_t cv_tc_tier;              /* the governor's tier cv_tc was found on */
static volatile uint32_t *cv_next_label;
static uint32_t cv_next_seq, cv_next_slot;
static volatile uint32_t cv_want_idle;   /* somebody asked whether the GPU is through with us and heard no: nothing goes behind for so many frames, until the answer is yes */
static uint32_t cv_dcb_end = CV_DCB_END; /* the end of the room for the last built list (main.c, overlay passes) */
/* and of a pending canvas: sent behind another one / nothing may go behind it / a copy of the real frame, as the CPU knows it / the tier it ran on /
   cold behind a skip (PICTURES) */
static uint32_t cv_pend_behind, cv_pend_alone, cv_pend_rep, cv_pend_tier, cv_pend_lost;
static inline int cv_next_open(void)     /* the newer of two is not through */
{
    uint32_t seq = __atomic_load_n(&cv_next_seq, __ATOMIC_ACQUIRE);
    return seq && *cv_next_label != seq;
}
static inline int cv_next_begun(void)    /* its first stamp: from then on it writes the pool */
{
    return *(cv_next_label + 2) == cv_next_seq;
}
static int canvas_slot_open(uint32_t slot)   /* flip thread: a canvas in flight has its tables there */
{
    if (cv_two_on)   /* FG off: nobody harvests the two that are left, and two of four places would be gone for good. Their labels lie apart */
        return (__atomic_load_n(&cv_pending_seq, __ATOMIC_ACQUIRE) && slot == cv_pending_slot && *cv_label != cv_pending_seq) || (slot == cv_next_slot && cv_next_open());
    return (__atomic_load_n(&cv_pending_seq, __ATOMIC_ACQUIRE) && slot == cv_pending_slot) ||
           (__atomic_load_n(&cv_next_seq, __ATOMIC_ACQUIRE) && slot == cv_next_slot);
}
/* LOOP line (loop_probe.h): submit time of the canvas frame cv_lp_sub_seq, and the last window's canvas GPU time */
static volatile uint64_t cv_lp_sub_t;
static volatile uint32_t cv_lp_sub_seq, cv_lp_canvas_us;
static volatile uint32_t cv_lp_frame_us;   /* ROOM60: the GPU time of the last finished canvas frame (0: not calibrated yet) */
static volatile uint32_t cv_lp_fence_us;   /* and how long it waited for a buffer that was still on screen: not in cv_lp_frame_us */
static uint32_t cv_dt_seen[2];   /* cv_hitch: the last two frames, copies too; cv_last_dt is 0 behind a copy */
static uint32_t cv_last_dt, cv_pending_dt, cv_pending_load, cv_last_handle;
static volatile int cv_gov_hz_flush;
static volatile uint32_t cv_gov_vb_us = 16683u, cv_gov_n_mids = 1u, cv_gov_pair_slots = 2u, cv_last_used_c236 = 0u;
/* slot planner: 1 = this pair of one generated frame may be followed by longer ones. The 2.36 tier makes pairs of one
   only, and every entry starts cold (a repeat of P): it runs where all pairs are of one, never in turn with the net */
static volatile uint32_t cv_plan_multi = 0u;
static uint32_t cv_gov_last_vb_us = 60u, cv_gov_last_nm = 1u, cv_gov_last_ps = 2u, cv_gov_meas_tnat = 0u, cv_gov_cur_tnat = 0u, cv_gov_last_lock = 0u;
static uint32_t cv_pending_mid;
static uint32_t cv_last_dfmt = 10u;   // data format of the last built frame: the history holds that format
static int cv_busy, cv_fault, cv_reported_mid, cv_need_cold = 1;   /* cv_fault: 1 native for the session, 2 submit
                                                                       failure, retry pending (canvas_setup) */
/* Why the canvas shows native frames (review item 7): scanout format / size / pitch changed after activation or the
   pool is not ready (one line per episode, again every 30 s, one line when it runs again); frames skipped while the
   previous canvas frame is still on the GPU (gpu_busy_skips in PASSES, a frame stuck for 90 frames is logged once);
   submit failures (retry after 2 / 4 / 8 s, at most CV_RETRY_MAX times, only when the failed frame finished). */
#define CV_RETRY_MAX 3u
static uint32_t cv_stop_why, cv_stop_n, cv_stop_seq, cv_busy_skips, cv_busy_run, cv_retries;
static uint64_t cv_stop_t, cv_fault_t;
/* How often it was seen that the GPU had got past everything sent before a moment: from that moment on, one flip more than
   were on their way came on the screen, and none was a flip of the CPU (VideoOut). The ring is in order, so the GPU is past
   what was sent before that flip, whatever its label says. Not "the queue of GPU flips is empty": with monev the monitor
   looks at vblanks and flips only and misses that (CUSA13801, 2026-12-25: 2 s windows with 0 seen as the most queued) */
static volatile uint32_t cv_gpu_passed;
static inline void cv_passed_look(uint64_t shown, int32_t pending, uint32_t cpu_flips)   /* main.c mon_thread, every look */
{
    static uint64_t from, need;
    static uint32_t cpu;
    if (need && shown >= from && cpu_flips == cpu) {
        if (shown < need) return;
        __atomic_add_fetch(&cv_gpu_passed, 1u, __ATOMIC_RELEASE);
    }
    from = shown;
    cpu = cpu_flips;
    need = shown + (pending > 0 ? (uint32_t)pending : 0u) + 1u;
}
#define CV_STUCK_FRAMES 90u
static uint32_t cv_stuck_passed, cv_stuck_n;
#define CV_LOST_MAX 8u
static uint32_t cv_run_passed, cv_lost_n;   /* cv_run_passed: cv_gpu_passed at the first skip of this run */
static uint64_t cv_cpu, cv_first_cpu, cv_first_gpu, cv_last_gpu, cv_last_cpu;
static uint64_t cv_pass_ticks[CV_COUNT], cv_fence_ticks;
static uint32_t cv_samples, cv_copies, cv_rate;
static volatile uint32_t cv_lr_done, cv_lr_still, cv_lr_copies;   /* last_run.h: canvas frames finished; still pictures and loads; other copies of the game's frame */

/* Unified GPU budget governor: selects the synthesis tier {0: FULL, 1: LITE, 2: CHEAP, 3: OFF} for all modes.
   GOVFULL (2026-11-27): the top tier is the default and sticky; a step down needs harm that generation causes and that
   a player feels, measured over windows long enough to average out the game's own jitter.
   Measure: the game's real frame rate = the mean period over a long window (CV_GOV_LONG blocks of 24 frames: 96 frames,
   ~3.2 s at 30 fps). Its excess over the game's own period (33.37 / 16.68 ms) is the time lost to frames shown twice.
   The period is the time between the game's submits: their jitter cancels in the mean (a 36 ms frame is followed by a
   31 ms one and the flip keeps its vblank) but not in a count of "late" frames - console 2026-11-27 CUSA08519: 5/24
   frames over period + 1/8 vblank at 30.0 flips/s, and the count rule (5 late more with FG than in the window without
   it, the window with FG being the one picked because it was late) sent the title to CHEAP for most of the session for
   its own jitter. A median does not see a game at 27 fps under vsync (33/33/50 ms); the mean does.
   Felt: CV_GOV_FELT_DIV = 1/24 of the period (1.39 ms at 30 fps: 30 -> 28.8 fps, one frame in twelve shown twice;
   beta11 CUSA00207 "plays like slow motion" was 35.4 ms with FG against 33.4 without: 2.0 ms); on time: under half.
   Suspicion: the long mean is over the period by the felt margin while the GPU did not wait for the game (slack median
   < 5 ms in every block of the window). Measurement: one window without generation (CV_GOV_OFFW blocks: 48 frames) for
   the tier it is on, then the tier's own fresh long window; the harm = min(before, after) - without (the window that
   raised the suspicion is the worst one by selection, the fresh one is not). Harm is our cost when it is >= felt AND >=
   2 standard errors of the difference of the two means (from the frames' own spread: a loading screen at 24 fps, half
   its frames 50 ms, leaves a 48-frame mean uncertain by ~1.2 ms). Our cost: one tier cheaper (the next tier of
   cv_gov_cheaper: LITE first where it is a tier), judged by its first long window against the same window without
   generation; still harmful: one more. Otherwise the game's own load: no step. The pause before the next window without
   generation: 30 s, after each verdict that changed nothing 60, 120, 240 s (one step back per 120 s without a
   suspicion); a game that got worse by the felt margin than at its verdict is measured again after 30 s. Windows
   without generation: 48 frames (1.6 s) each, at most 2 a minute, one per few minutes on a title late by itself.
   Up: on a cheaper tier on time for 15 s (doubling after a failed probe, up to 240 s), one tier up on probe, judged
   block by block against the tier below by the same harm rule (back as soon as it is significant), kept after its first
   long window. A cheaper tier measured as "the game's own load" probes up at once and then on the same pause while that
   verdict holds: the cheaper tier stays only while generation is the cause (review S2).
   Since 24.12: there is one tier below FULL (ONETIER; CHEAP is left to ROOM60), and it stays only when it buys the game a tenth more own
   frames (TENTH); it is not tried when that is known not to be (KNOWN), and after its first trial at x2 without a window without FG
   (DIRECT). FULL is asked for again after 15 s on it, on time or late. */
enum { CV_GOV_FULL = 0u, CV_GOV_LITE = 1u, CV_GOV_CHEAP = 2u, CV_GOV_OFF = 3u, CV_GOV_WIN = 24u, CV_GOV_VB_US = 16683u,
       CV_GOV_LONG = 4u, CV_GOV_OFFW = 2u, CV_GOV_FELT_DIV = 24u };
#define CV_GOV_MEAS_GAP_US 30000000ull   /* the shortest time between two windows without generation */
#define CV_GOV_HOLD_US 60000000ull       /* the base pause before a verdict that changed nothing is measured again */
#define CV_GOV_GAP_MAX_US 300000000ull   /* the longest minimum gap between two windows without generation (5 min) */
/* GOVGAP (Elden Ring CUSA18723, report 152A20: a window without FG every 30 s, always "back on tier 0", ~1.6 s fps dip each): the minimum
   gap before the next window without generation doubles after a window that ends the same way as the last one (same
   tier, game-load verdict), up to CV_GOV_GAP_MAX_US; any other outcome or a governor reset puts it back to the base.
   gap 0 = the base. Decisions and thresholds are not touched, only when the next window may start. */
static uint64_t cv_gov_gap_next(uint64_t gap, int same_verdict)
{
    if (!same_verdict) return CV_GOV_MEAS_GAP_US;
    uint64_t g = (gap ? gap : CV_GOV_MEAS_GAP_US) * 2ull;
    return g > CV_GOV_GAP_MAX_US ? CV_GOV_GAP_MAX_US : g;
}
#define CV_GOV_PROBE_US 15000000ull      /* the base time on time on a cheaper tier before a probe up */
static uint32_t cv_gov_dt[CV_GOV_WIN], cv_gov_gpu[CV_GOV_WIN], cv_gov_slack[CV_GOV_WIN];
/* bound: the verdict of the last measurement: 1 the game's own load, 2 our cost on the cheapest tier there is */
static uint32_t cv_gov_n, cv_gov_pos, cv_gov_hold, cv_gov_tier, cv_gov_is60, cv_gov_bound;
static uint32_t cv_gov_backoff, cv_gov_probing, cv_gov_busy, cv_gov_pend_cold;
/* #83 (CUSA16596, beta19): the cheapest tier was tried after our cost and cost as much (20 fps with FG on both tiers,
   29.7 without): the revert called it the game's own load, so every later window without FG measured tier 0 again and
   tried tier 1 again (18 tier changes, the picture changing every few minutes). Such a verdict, by more than 4 x the
   felt margin, switches generation off with the long pause of a probe, 2 minutes, then 4. (It was for the session: one heavy
   scene, and no FG in all the lighter ones behind it. Review 17) */
static uint32_t cv_gov_off_all;
/* review of #81/#83: such a verdict is made only against a window without FG of its own, taken right after the trial
   (the window of the measurement before it was 2-3 windows old: a scene that got slower in between read as our cost);
   cv_gov_dear: that window is running, *_ex / *_v / *_gain: the trial it confirms. Never while a game-vector target
   waits for trust in the shadow (cv_gov_vpend, set by canvas_build): its frames are route 0 until trusted, and with
   FG off no shadow check runs, so route 1 would never be reached */
static uint32_t cv_gov_dear, cv_gov_vpend;
static int32_t cv_gov_dear_ex, cv_gov_dear_gain;
static uint32_t cv_gov_dear_gpu, cv_gov_full_gpu;   /* MULTCAP: the canvas time at the verdict: tier FULL's, else the trial's */
static uint64_t cv_gov_dear_v;
/* RELREVIEW2 S2: the tier a probe up raised to and kept (4: none). A measurement that later finds our cost on that very
   tier makes it a failed probe after all: the probe pause doubles (a game late by itself with a borderline cost went
   LITE -> FULL -> LITE every ~43 s: 42 tier changes and 14 windows without FG in 600 s) */
static uint32_t cv_gov_kept_up = 4u;
/* RELREVIEW2 S2: the cheapest tier last measured as our cost (4: none) and the game's own excess without FG then. While
   the game's own lateness is the same (within the felt margin), the "game's own load" probe up does not go to that
   tier or above: the verdict that it costs the player is still valid. A changed lateness (the load moved to the game:
   review S2 of RELREVIEW_1127) lifts it */
static uint32_t cv_gov_ceil = 4u;
/* GOVBUSY: times the busy-skip rule switched generation off (read by main.c's io thread for the "FG off" notice) */
static volatile uint32_t cv_gov_busy_off_n;
static uint32_t cv_busy_seq;   /* GOVBUSY: the game frame of the last busy skip (the C236 entry log cap) */
/* GOVBUSY4: generation that yields nothing without busy skips. Per canvas window (CV_WINDOW built frames, the PASSES
   line): copies that are not the static-scene copy (reset 1: B equal to A) and built frames with a game period over
   66.7 ms (a loading stall: the hitch copy). A window counts when >= 95 % of its built frames are such copies and at
   most a tenth are stalls, on a 30 fps title outside pc-lite; CV_GOV_COPIES_RUN windows in a row (60 s at 30 fps)
   switch generation off like the busy rule. Tester logs beta14 (port/scan/govbusy/r4/windows_dist.txt): sessions that
   generate have runs of >= 95 % copy windows of at most 12 (CUSA23264; 7 CUSA16195, 5 CUSA18534); the copies-only
   ones 146 (CUSA03041), 236 (CUSA00076), 85 (CUSA00419) */
enum { CV_GOV_COPIES_RUN = 20u };
/* GOVBUSY5 (RELREVIEW4 finding 1, console 2026-11-29 CUSA00411 auto-20261129-163327 :1847-1856: tier 0 -> 2 -> OFF
   within 0.25 s on one burst; earlier runs auto-20261120-035146, -20261127-145851, -211734: bursts of 2 canvas windows
   with 33-59 skips of 90 at the same place of the route, then 0). A busy step is judged on the frames of the new tier:
   - after a busy step the next CV_GOV_BUSY_GUARD built frames add no busy evidence: the previous tier's frame is still
     queued behind up to 4 pending flips (LATENCY "pending max 4") + the canvas frame in flight = 5, x 1.6 -> the
     existing leaky threshold 8;
   - after a busy step, the next busy step (to a cheaper tier or to OFF, outside a probe) needs CV_GOV_BUSY_WINS
     completed canvas windows in a row on the new tier with busy skips >= a third of its built frames, then the leaky
     count again: a 2-window burst steps once at most; the steady alternation of CUSA10249 (45 skips per 90, every
     window) goes on after the third window. A window with fewer skips ends that (cv_gov_busy_stepped);
   - a probe up from OFF that fails by busy skips steps back at once (its own frames: nothing is pending at a probe);
   - the busy OFFs count as one chain (busy_memo.h: the 2nd OFF writes the classic memo) only while generation never
     held for CV_GOV_HOLD_US (60 s) after a probe: two bursts far apart start a new chain each */
enum { CV_GOV_BUSY_GUARD = 8u, CV_GOV_BUSY_WINS = 2u };
static uint32_t cv_gov_busy_guard, cv_gov_busy_wins, cv_gov_busy_stepped, cv_gov_busy_built, cv_gov_busy_skips;
static uint32_t cv_gov_own_n;   /* OWN30: frames in cv_gov_own_dt */
static void cv_gov_busy_clear(void)
{
    cv_gov_busy_guard = cv_gov_busy_wins = cv_gov_busy_stepped = cv_gov_busy_built = cv_gov_busy_skips = 0u;
    cv_gov_own_n = 0u;   /* OWN30: another tier, another rate */
}
static uint64_t cv_gov_gen_t;   /* when a probe up from OFF was kept (0: not since the last OFF) */
static void cv_gov_busy_off_count(uint64_t now)
{
    if (cv_gov_gen_t && now >= cv_gov_gen_t && now - cv_gov_gen_t >= CV_GOV_HOLD_US)
        __atomic_store_n(&cv_gov_busy_off_n, 0u, __ATOMIC_RELEASE);   /* generation held a minute: a new chain */
    __atomic_add_fetch(&cv_gov_busy_off_n, 1u, __ATOMIC_RELEASE);
    cv_gov_gen_t = 0ull;
}
static uint32_t cv_copies_static, cv_win_stall, cv_gov_copies_run, cv_gov_copies_tier;
/* main.c vout_letgo_pair: the skips and copies of these frames came from their place in the ring, not from what a pair costs */
static void __attribute__((unused)) cv_gov_not_ours(void) { cv_gov_busy = cv_gov_copies_run = 0u; cv_gov_busy_clear(); }
/* GOVDEPTH (stability 2026-12-10, console CUSA04865): a game that keeps 2 frames in flight leaves our label pending at
   its next submit, so every second frame is a busy skip although the canvas costs 0.861 ms of a 33.3 ms period (PASSES
   gpu_busy_skips 89 of 90, LOOP game GPU done +42.6 ms): the leaky count reached 8, FG went off and the second busy
   OFF wrote classic-<title>.auto + netpool-<title>.nopool. With /data/bb_probe/gov_depth (plugin_load reads it once
   into cv_gov_depth_on) a busy skip counts toward the step-down only when the measured canvas GPU time (cv_lp_canvas_us,
   the last PASSES window) is over a quarter of the game period; otherwise the frame stays native (the CPU skip), the
   tier, the busy OFF count and so the classic memo / .nopool stay. No window measured yet (cv_lp_canvas_us 0: cleared on
   a tier change and in canvas_forget_pool, so the cost is unknown): counted, as without the flag. Without the
   file every skip counts, as before.
   GOVDEPTH2 (console 2026-12-11 pro-final15 b1, CUSA04865): the probe up (and every tier change) clears cv_lp_canvas_us,
   so its first skips counted as unknown and 4 of them took the probe straight back to OFF: the 2nd busy OFF wrote
   classic-<title>.auto + .nopool all the same. With the flag the last measured cost of this pool (cv_gov_depth_last_us,
   kept at the PASSES line, cleared in canvas_forget_pool) stands in for an unknown one. cv_gov_depth_win: skips not
   counted in the running canvas window, cv_gov_depth_cwin: skips counted there with the flag on (read by the GOVBUSY4
   copy rule: no memo only for a window with no counted skip; both cleared with cv_lp_canvas_us on a tier change / probe
   up). cv_gov_depth_off_n: copies OFFs without memo (main.c's io thread: the FG-off notice, never the memo) */
static volatile int cv_gov_depth_on = 0;
static uint64_t cv_gov_depth_t;
static uint32_t cv_gov_depth_n, cv_gov_depth_last_us, cv_gov_depth_win, cv_gov_depth_cwin;
static volatile uint32_t cv_gov_depth_off_n;
static int cv_gov_depth_counts(uint32_t dt_us)
{
    if (!__atomic_load_n(&cv_gov_depth_on, __ATOMIC_RELAXED)) return 1;
    uint32_t per = (dt_us >= 4000u && dt_us <= 100000u) ? dt_us : 33333u;
    uint32_t cv_us = __atomic_load_n(&cv_lp_canvas_us, __ATOMIC_RELAXED);
    if (!cv_us) cv_us = cv_gov_depth_last_us;   /* GOVDEPTH2: unknown after a probe / tier change: the last known cost */
    if (!cv_us || (uint64_t)cv_us * 4u > per) { cv_gov_depth_cwin++; return 1; }   /* unknown = count (the old behaviour) */
    cv_gov_depth_n++;
    cv_gov_depth_win++;
    uint64_t now = sceKernelGetProcessTime();
    if (!cv_gov_depth_t || now - cv_gov_depth_t >= 10000000ull) {   /* one line per 10 s at most */
        cv_gov_depth_t = now;
        lg("CANVAS: gov_depth: busy step-down suppressed, canvas GPU %u us <= 25 %% of the period %u us (the game keeps "
           "frames in flight): %u skips not counted\n", cv_us, per, cv_gov_depth_n);
        cv_gov_depth_n = 0u;
    }
    return 0;
}
static int32_t cv_gov_ceil_off;
static uint32_t cv_gov_meas, cv_gov_meas_backoff, cv_gov_meas_tier;
static uint64_t cv_gov_gap_us;   /* GOVGAP: the minimum gap before the next window without generation (0 = base) */
static uint32_t cv_gov_gap_tier = 4u;   /* the tier of the last "back on tier" window; 4 = none */
/* trial 2: a cheaper tier judged after our cost on trial_from; 3: the measured tier's own fresh window; a probe up is
   cv_gov_probing (trial_from = the tier below) */
static uint32_t cv_gov_trial, cv_gov_trial_from;
/* the sums of the periods of the last CV_GOV_LONG blocks of 24 frames and their frames shown twice; blocks since the
   window was cleared */
static uint32_t cv_gov_blk[CV_GOV_LONG], cv_gov_dbl[CV_GOV_LONG], cv_gov_nblk;
static uint64_t cv_gov_sq[CV_GOV_LONG];   /* the sums of the squared periods of the blocks */
static uint32_t cv_gov_slk[CV_GOV_LONG];  /* the median GPU slack of the blocks (us) */
static int32_t cv_gov_most_was;           /* MOST: how late LITE was before the last probe of FULL that failed */
/* mean excess over the period (us): the long window that raised the suspicion, the window without generation, the
   tier below a probe, the game's own load at its verdict, the tier a trial stepped from; *_v: variance (us^2) */
static int32_t cv_gov_before, cv_gov_off_ex, cv_gov_base, cv_gov_verdict, cv_gov_from_ex;
static uint64_t cv_gov_before_v, cv_gov_off_v, cv_gov_base_v, cv_gov_from_v;
static uint64_t cv_gov_down_t, cv_gov_meas_t, cv_gov_ok_us, cv_gov_susp_t;   /* ok_us: time on time on the tier, for the probe up */
/* PACEFIX: the time our pacer held the game in the hook on its last FG frame (us; written by the game thread in
   main.c after the pace wait, pre- or post-submit), its per-frame ring and the median of every block. A window where
   the pacer holds the game for half the period or more is a pacing cost, not a GPU one: the game waited for our
   release on the CPU, a cheaper tier cannot shorten that (console 2026-11-27 CUSA08519: OURS regime, pace 24 ms,
   29.0 fps on tier 0, 1 and 2 alike) */
static volatile uint32_t cv_gov_hold_now;
static volatile int cv_gov_pace_ask;   /* PACING: the pacer holds a game that loses more than the canvas can cost: another way of holding, once (main.c pace_held) */
static volatile int cv_gov_pace_can;   /* ... it has one: the hold is where it always was, and nothing fixes it there */
static volatile uint64_t cv_gov_pace_t;   /* ... it has taken it, then; 0: not in this start */
/* FREE60 (free60.h; main.c sets both before every build). cv_fill60: at 60 Hz the pairs are one or two refreshes long, as the game's
   frames come, and only the long ones have a generated frame. cv_keep_only: this is a short one: the passes that hand something on to
   the next frame run (history, features, vectors), the net and the passes that write a generated frame do not. */
static volatile uint32_t cv_fill60;
static uint32_t cv_keep_only;
static uint32_t cv_moved_seq; static float cv_moved;   /* how much the picture of that frame differs from the one before (canvas_harvest) */
static uint32_t cv_gov_holdr[CV_GOV_WIN], cv_gov_hblk[CV_GOV_LONG];
/* PICTURES (with two_canvas, 2026-12-28): TENTH is about the pictures per second the player gets, not only about the game's frames. A frame
   that finds our canvas still on the GPU has no generated picture, and the canvas behind it is cold, a copy of the real frame: one skip costs two
   pictures. Nothing counted them (console 2026-12-28 CUSA04529: up to half of all pairs without one, tier 0 all the time: gov_depth keeps the skips of
   a canvas under a quarter of the period from the busy rule). Such frames are in the blocks now, marked, with their own period: a block is 24
   frames of the game however many are lost. cv_gov_lose says what they are worth in lateness, for FULL against LITE alone: OFF goes by the game's own
   frames, the class of the game by the frames with a picture. Only where a second canvas may be sent (x2 at 60 Hz) */
static uint32_t cv_gov_lostr[CV_GOV_WIN], cv_gov_lblk[CV_GOV_LONG];
static uint32_t cv_gov_lost_n;     /* such frames since the last TWO CANVASES line */
static uint32_t cv_gov_lost;       /* 1: the frame cv_gov_sample is given has no picture of ours */
static uint32_t cv_lost_seq;       /* the last frame that was skipped for load */
static uint32_t cv_still;          /* the last canvas that could tell: the picture stands still (or a loading screen): no picture is lost there */
static int32_t cv_gov_from_x, cv_gov_base_x, cv_gov_verdict_x;   /* that lateness of the tier a trial or a probe came from, and at the verdict */
static uint64_t cv_gov_from_xv, cv_gov_base_xv;
/* PACING (2026-12-28). What the canvas costs a game is its own time on the GPU: the frame is done so much later. A loss of twice that and more is no work of
   ours, it is a refresh that is waited for: by our pacer, or by the game for its own frame behind our generated one. Players' logs, 60 Hz, games of 30: of
   267 measurements with a loss the 100 over twice the canvas time hold all 76 losses of a whole refresh (15 to 18 ms, canvas 2.4 to 7), and no trial of a
   cheaper tier among them won 2 ms. Yet 26 of the 30 "off for its cost" are there. So such a loss is no reason for a cheaper tier, and none for OFF, while
   something of ours is left to change: the pacer holds the game and has another way (it is asked for it, once), or it has changed its way since the window
   that is judged began. There is no verdict then: the tier takes a fresh window, against the same frames without FG. Is nothing left and the loss is
   still there, or the pacer did not answer (a game that has left the hook that asks for it), the game waits by itself, for its own frame behind our generated one. 20 + 20 is less than 30 alone: the game's own frames are what the hand feels. Then the
   rules go on as for any other cost, down to OFF, and the log says why. Only for pairs of 2 refreshes in a game of 30: a game of 60 loses its
   frames to the length of the pairs, and at 100 / 120 Hz there are 3 consoles, too few to tell. The time has to be measured (cv_rate), an estimate
   decides nothing */
#define CV_GOV_CANVAS_MAX 2u
static int cv_gov_not_canvas(int32_t harm, uint32_t gpu_us)
{
    return cv_rate && gpu_us && cv_gov_last_vb_us == 60u && cv_gov_last_nm == 1u && !cv_gov_is60 && harm > (int32_t)(CV_GOV_CANVAS_MAX * gpu_us);
}
#define CV_GOV_HELD_US 1000u                                            /* pace_resync.h PACE_HELD_US: under it the game was not held */
static uint32_t cv_gov_dear_hold;                                       /* the hold in the trial that cv_gov_dear confirms */
static uint64_t cv_gov_judge_t;                                         /* the window of the running trial began then */
static int cv_gov_pace_asks(uint32_t hold_us)
{
    return hold_us > CV_GOV_HELD_US && __atomic_load_n(&cv_gov_pace_can, __ATOMIC_ACQUIRE) && !__atomic_load_n(&cv_gov_pace_ask, __ATOMIC_ACQUIRE);
}
static int cv_gov_pace_left(uint32_t hold_us)
{
    return cv_gov_pace_asks(hold_us) || __atomic_load_n(&cv_gov_pace_t, __ATOMIC_ACQUIRE) > cv_gov_judge_t;
}
/* PACEFIX: FG came back after a window without it (or a probe up from off): the first CV_GOV_SETTLE_US are not
   judged - without FG there is no pacing, the flip queue drains and the pacer re-locks into its regime */
#define CV_GOV_SETTLE_US 2000000ull
static uint64_t cv_gov_settle_t;
static uint32_t cv_gov_meas_n;   /* windows without generation so far (log) */
/* C236T2: 1 = the governor's CHEAP on route 0 was decided ON the 2.36 tier (measured / judged / busy skips there);
   0 = a CHEAP that came from the vector route (route 1) is no verdict on the 2.36 tier (console 20:27: egomo vectors
   stepped the tier down, then the frames without vectors stayed on own-flow tiers) */
static uint32_t cv_gov_c236_dear;
#ifdef CV_OTABLE
/* Own-flow GPU budget tiers (CV_GOV_FULL=0, CV_GOV_LITE=1, CV_GOV_CHEAP=2): seamless warm switching without copy-B.
   enc_stale: encode_0_3_float missed frame A's features on CHEAP (refreshed via t[62] bit 0 in cut_pause).
   zev_stale: zero_evidence4 was not updated by zero_q on LITE/CHEAP (zeroed via t[62] bit 1 in lk_mix).
   pyr_seq:   last seq where LITE/CHEAP wrote persistent 30x17 pyr_prev with reset==0 (seeds CHEAP tr_seed30). */
static uint32_t cv_own_enc_stale, cv_own_zev_stale, cv_own_pyr_seq, cv_own_pend_active, cv_own_pend_tier, cv_own_logged;
#endif

/* HFR60T (/data/bb_probe/hfr60_tier, read once by plugin_load; off without the file): the 60 -> 120 regime. A game frame is
   16.7 ms there and the net alone takes 5.7: FULL pulled a native-60 title to 39.5 fps (CUSA01113), and the rule that reads
   the class from the period then took it for a 30 fps game, late by nothing, and never measured. With the flag
   - the class comes from the presenter (main.c: the regime, which knew the rate before FG began), not from a period that
     our own work may have stretched;
   - the regime starts on the cheapest generating tier; the normal probe climbs while the game stays on time;
   - the tier found there is kept for the next entry (a game that drops to 30 fps in heavy scenes comes and goes), and a
     30 fps phase starts on FULL as always: the verdicts of one frame budget say nothing about the other. */
static volatile int cv_gov_hfr60_on;
static volatile uint32_t cv_gov_own60;   /* main.c, before every build: 1 = the 60 -> 120 regime */
static uint32_t cv_gov_own60_was, cv_gov_own60_tier = 4u, cv_gov_own60_backoff;   /* 4: not entered yet */
static uint64_t cv_gov_own60_t;   /* when the regime was left */
/* ROOM60 (room60.h): in that regime the tier follows the room between the game's own GPU work and the refresh its frame
   needs, one sample per shown pair from main.c's monitor thread. A frame that our work made late steps down within
   5 of 8 frames, straight to a tier whose cost fits the room (CHEAP is a tier here without game vectors too: the pair is
   half as long as at 30 fps, and the other choice is no FG at all); a dearer tier is taken when the room has held it for
   2 s. No window without FG is needed for either. Frames late by the game itself and OFF are left to the rules below. */
static rm_ring_t cv_room;
/* The slot planner shows a pair later on purpose (its latency holds our cost and half a refresh): then a frame is late when
   it misses the refresh it was PLANNED for (cv_rm_due: by buffer of the pair's first generated frame, 0 = no plan; main.c),
   and the room is only what the plan left, no budget: it steps down on misses, the rules on the period do the rest. */
static volatile uint64_t cv_rm_due[32];
static volatile uint32_t cv_gov_planned;
static uint32_t cv_gov_room_tier = 4u, cv_gov_room_from, cv_gov_room_ok, cv_gov_room_bo, cv_gov_room_on;
static uint64_t cv_gov_room_up_t, cv_gov_room_last_up;
static uint32_t cv_gov_cost[3];   /* the measured GPU time of the generating tiers on this motion source (us; 0: not yet) */
enum { CV_GOV_ROOM_SKIP = 6u, CV_GOV_ROOM_DOWN_US = RM_FLIP_US + 200u, CV_GOV_ROOM_UP_US = RM_FLIP_US + 700u };

/* GOVFREE: the rules here hold a game to the 60 fps it should make. At 100 / 120 Hz a game whose own limit is gone runs at
   whatever it can, 40..55 fps: there is no rate to hold, and what the player sees is the number of shown frames (console
   2026-12-22 CUSA05571 at 1600x900: 36 + 36 with FG against 44 without, and FG was switched off). Such a game is known by
   its window without FG, or by the frames of the tier OFF: it holds neither 60 nor 30 there. From then on FG is our cost only
   when the game falls below 30 fps because of it, or when it does not show a quarter more frames; and without that suspicion
   there is no window without FG. Its rate is read against 60 from then on: 33..40 fps lie between the classes, and every
   change of the class threw a probe away (console 2026-12-22 CUSA18723: OFF since a loading screen of 60 fps, then 36 fps in
   the game, and FG never came back; then a change of the pair's slots did the same to the first probe: back after 38 s). */
#define CV_GOV_FEEL_US 34757u    /* 30 fps and the felt margin: below it the game feels slow and the net sees large steps: a cheaper tier is tried */
#define CV_GOV_FLOOR_US 40000u   /* 25 fps: only below it FG goes off (OWN25) */
static uint32_t cv_gov_free;
/* OWN30, now OWN25 (the owner, 2026-12-24, twice): "in games at 60 generation is not switched off unless the game's own frames have dropped to 30", and
   later the same day: "only below 25 we switch it off". 56 + 56, 45 + 45 and 27 + 27 are worth more than 60, 45 or 33 + 0. So every way into OFF asks
   for the game's own frames with FG first, over a long window: under 25, beyond the noise, OFF is right, above it FG stays. From OFF a probe is kept when
   it shows more than 27: the gap keeps a game at 25 or 26 from going to and fro. It was: later than 1/24 (57.5 fps, 28.8), then 30.5.
   CUSA18723 with its limit off makes 33 alone, made 29.6 + 29.6 and was switched off for the 30.5: 33 shown instead of 59 (console 2026-12-24).
   The general rule: FG stays while it SHOWS more than the game alone would. A game that makes 60 alone is off at 29 + 29 and on at 31 + 31, one that
   makes 79 alone is on at 45 + 45. "Alone" is the last window without FG, a minute old at most; without one the 25 decides, nothing is measured only
   for this. And pairs that are nothing but copies of the real frame show nothing of ours: off as well (cv_gov_copies_window).
   Games of 30 too. Only a game of 60 at 60 Hz output is left out: 60 shown frames are all there are, with FG or without */
#define CV_GOV_OWN30_US 32787u   /* 30.5 fps: a goal under this period is a game over 30 */
#define CV_GOV_OWN27_US 37037u
enum { CV_GOV_WHY_COST = 0u, CV_GOV_WHY_25 = 1u, CV_GOV_WHY_NOTHING = 2u, CV_GOV_WHY_ALONE = 3u };
static uint32_t cv_gov_off_why;    /* why the tier is OFF (menu) */
static uint32_t cv_gov_nofg_us;    /* the game's period in the last frames without FG, not cut to a goal; 0: not known */
static uint64_t cv_gov_nofg_v, cv_gov_nofg_t;
static uint32_t cv_gov_busy_said;   /* "FG stays on" behind busy skips is in the log */
static int cv_gov_over30(void)
{
    return cv_gov_last_vb_us > 60u && cv_gov_cur_tnat && cv_gov_cur_tnat < CV_GOV_OWN30_US;   /* the rate to hold: 60, the lock, 40 at x3 */
}
static int cv_gov_by25(void)   /* the owner's 25 decides about OFF: every game but one of 60 at 60 Hz output */
{
    return cv_gov_over30() || cv_gov_cur_tnat >= CV_GOV_OWN30_US;
}
static uint32_t cv_gov_nofg_mult(void)   /* the period at which pairs show as much as the game alone, 0: not known */
{
    return cv_gov_nofg_us && sceKernelGetProcessTime() - cv_gov_nofg_t < CV_GOV_HOLD_US ? cv_gov_nofg_us * (cv_gov_last_nm + 1u) : 0u;
}
static uint32_t cv_gov_own_line(void)
{
    uint32_t a = cv_gov_nofg_mult();
    return a && a < CV_GOV_FLOOR_US ? a : CV_GOV_FLOOR_US;
}
/* the game's own frames with FG are so slow that OFF is right, beyond the noise: a CV_GOV_WHY_, 0: they are not */
static uint32_t cv_gov_at_line(uint32_t own_us, uint64_t var)
{
    int64_t d = (int64_t)own_us - CV_GOV_OWN27_US, m = cv_gov_last_nm + 1u, e = (int64_t)own_us - cv_gov_nofg_mult();
    if (own_us >= CV_GOV_FLOOR_US && (uint64_t)(d * d) >= 4u * var) return CV_GOV_WHY_25;
    return cv_gov_nofg_mult() && e > 0 && (uint64_t)(e * e) >= 4u * (var + (uint64_t)(m * m) * cv_gov_nofg_v) ? CV_GOV_WHY_ALONE : 0u;
}
/* from OFF: slower than this and it stays off. 27 fps, or the same step over the rate at which the pairs show as much as the game alone */
static uint32_t cv_gov_back_line(void)
{
    return cv_gov_own_line() / 13u * 12u;
}
/* the ways into OFF that are no window of the rules below (busy skips, ROOM60): the game's last frames on this tier, the skipped ones too */
static uint32_t cv_gov_own_dt[CV_GOV_WIN * CV_GOV_LONG];
static void cv_gov_own_note(uint32_t dt_us)
{
    if (dt_us >= 4000u && dt_us <= 100000u) cv_gov_own_dt[cv_gov_own_n++ % (CV_GOV_WIN * CV_GOV_LONG)] = dt_us;
}
static uint32_t cv_gov_own_us(uint64_t *var)   /* their mean period, 0: no long window yet */
{
    uint64_t s = 0u, q = 0u, n = CV_GOV_WIN * CV_GOV_LONG;
    if (cv_gov_own_n < n) return 0u;
    for (uint32_t i = 0; i < n; ++i) { s += cv_gov_own_dt[i]; q += (uint64_t)cv_gov_own_dt[i] * cv_gov_own_dt[i]; }
    s /= n; q /= n;
    *var = (q > s * s ? q - s * s : 0u) / n;
    return (uint32_t)s;
}
/* OFF is allowed here: the game's last frames on this tier say so. The reason is noted */
static int cv_gov_off_ok(void)
{
    uint64_t var = 0u;
    uint32_t own = cv_gov_over30() ? cv_gov_own_us(&var) : 0u;
    uint32_t why = own ? cv_gov_at_line(own, var) : 0u;
    if (cv_gov_over30() && !why) return 0;
    cv_gov_off_why = why;
    return 1;
}
static int cv_gov_shows(uint32_t with_us, uint32_t off_us, uint32_t mult, uint32_t vb_us)   /* a quarter more frames than without FG */
{
    if (cv_fill60) return off_us > vb_us + vb_us / 32u;   /* every refresh gets its picture: worth it unless the game alone does that */
    uint32_t shown = with_us / mult > vb_us ? with_us / mult : vb_us;
    return shown * 5u <= off_us * 4u;
}
static int cv_gov_worth_at(uint32_t floor_us, uint32_t with_us, uint32_t off_us, uint32_t mult, uint32_t vb_us)
{
    return (with_us <= floor_us || with_us * 12u <= off_us * 13u) && cv_gov_shows(with_us, off_us, mult, vb_us);   /* or slow by itself */
}
static int cv_gov_worth(uint32_t with_us, uint32_t off_us, uint32_t mult, uint32_t vb_us)   /* this tier is good enough: no cheaper one is asked */
{
    return cv_gov_worth_at(cv_gov_over30() ? CV_GOV_OWN30_US : CV_GOV_FEEL_US, with_us, off_us, mult, vb_us);
}
static int cv_gov_worth_on(uint32_t with_us, uint32_t off_us, uint32_t mult, uint32_t vb_us)   /* ... good enough not to go off */
{
    return cv_gov_worth_at(CV_GOV_FLOOR_US, with_us, off_us, mult, vb_us);
}
/* GOVGOAL: what a pair of real and generated frames can show at most: one real frame per mult refreshes, or the player's lock
   when that is slower (us). A game that makes more than that without FG loses nothing to a tier that holds the goal: its
   rate without FG counts only up to it (console 2026-12-23, 120 Hz x2: 59.6 fps with FG were "our cost" against
   79.4 without, FG off for 16 s in every scene of that kind). Not when the pairs do not show a quarter more frames than the
   game alone: 60 fps at 60 Hz, 100 at 120 Hz. */
static volatile uint32_t cv_gov_lock_fps;   /* main.c: the player's lock, 20..59 fps the pairs are paced to; 0: none */
static volatile uint32_t cv_gov_more;       /* main.c: multiplier Auto can still take a larger one: its answer to a late game (1), or a cheaper tier first (2) */
static uint32_t cv_gov_goal_us(uint32_t vb_us, uint32_t mult, uint32_t lock_fps)
{
    uint32_t pair = vb_us * mult, lock = lock_fps ? 1000000u / lock_fps : 0u;
    return lock > pair ? lock : pair;
}
static int cv_gov_over_goal(uint32_t off_us, uint32_t goal_us, uint32_t mult)
{
    return off_us + goal_us / (2u * CV_GOV_FELT_DIV) < goal_us && off_us * 4u * mult >= goal_us * 5u;
}
static uint32_t cv_gov_calls;      /* frames cv_gov_sample was given since the last PASSES line, which shows it */
static uint32_t cv_gov_off_goal;   /* PICKED: the running trial goes by the rate of its pairs, there was no window without FG */
static uint32_t cv_gov_off_us;   /* the real period without FG of the running trial or probe when it is over the goal, else 0 */
static uint32_t cv_gov_med24(const uint32_t *in, uint32_t *p25_out)
{
    uint32_t s[CV_GOV_WIN];
    for (uint32_t i = 0; i < CV_GOV_WIN; ++i) s[i] = in[i];
    for (uint32_t i = 1; i < CV_GOV_WIN; ++i) {
        uint32_t x = s[i], j = i;
        while (j && s[j - 1u] > x) { s[j] = s[j - 1u]; --j; }
        s[j] = x;
    }
    if (p25_out) *p25_out = s[CV_GOV_WIN / 4u];
    return (s[CV_GOV_WIN / 2u - 1u] + s[CV_GOV_WIN / 2u]) / 2u;
}
/* PICTURES: the class is read from the frames with a picture, as ever. The one behind a skip comes early (the GPU had less to do), 24 and 43 ms in turn
   are no game of 60 */
static uint32_t cv_gov_p25_ours(uint32_t all)
{
    uint32_t s[CV_GOV_WIN], n = 0u;
    for (uint32_t i = 0; i < CV_GOV_WIN; ++i) {
        if (cv_gov_lostr[i]) continue;
        uint32_t j = n++;
        for (; j && s[j - 1u] > cv_gov_dt[i]; --j) s[j] = s[j - 1u];
        s[j] = cv_gov_dt[i];
    }
    return n >= 4u ? s[n / 4u] : cv_gov_is60 ? all : 0xFFFFFFFFu;
}
static void cv_gov_clear_win(void)
{
    cv_gov_n = cv_gov_pos = cv_gov_hold = cv_gov_busy = cv_gov_nblk = 0u; cv_gov_ok_us = 0ull;
}
/* a window without FG, or the fresh window of its tier behind it, that comes to no result says so */
static void cv_gov_give_up(const char *why)
{
    if (!cv_gov_meas && cv_gov_trial != 3u) return;
    uint32_t us = 0u;
    for (uint32_t i = 0; i < cv_gov_n; ++i) us += cv_gov_dt[i];
    us = us ? 10000000u * cv_gov_n / us : 0u;
    lg("CANVAS: budget governor: the measurement without FG is given up: %s (the last %u frames, %s FG: %u.%u fps)\n", why,
       cv_gov_n, cv_gov_meas ? "without" : "with", us / 10u, us % 10u);
}
static volatile uint32_t cv_gov_nm_cap;   /* MULTCAP, below: 0: none, 1: x2 */
/* what the governor found on each motion source (cv_gov_route); the running one is in the variables themselves */
typedef struct { uint32_t tier, bound, backoff, meas_backoff, kept_up, ceil, gap_tier; int32_t verdict, ceil_off; uint64_t gap_us; int32_t verdict_x; } cv_gov_src_t;
#define CV_GOV_SRC_NEW { .tier = CV_GOV_FULL, .kept_up = 4u, .ceil = 4u, .gap_tier = 4u }
static cv_gov_src_t cv_gov_srcs[2] = { CV_GOV_SRC_NEW, CV_GOV_SRC_NEW };
/* STEP, see cv_gov_step_late */
static int cv_gov_step_file;
static volatile int cv_gov_step_ahead;
static uint32_t cv_gov_step_n, cv_gov_step_bo;     /* steps down since the reset; the pause, doubled so many times */
static uint64_t cv_gov_step_ok, cv_gov_step_up;    /* time on time down there; when a probe was kept */
static int32_t cv_gov_step_base; static uint64_t cv_gov_step_base_v;
static int cv_gov_step_on(void) { return cv_gov_step_file > 0 || (!cv_gov_step_file && cv_gov_step_ahead); }
static int cv_gov_step_low(void)
{
#if CV_C236
    return __atomic_load_n(&cv_c236_low, __ATOMIC_ACQUIRE);
#else
    return 0;
#endif
}
static void cv_gov_step_set(int low);
static void cv_gov_step_forget(void)
{
    cv_gov_step_set(0); cv_gov_step_n = cv_gov_step_bo = 0u; cv_gov_step_ok = cv_gov_step_up = 0ull;
}
static void cv_gov_step_set(int low)
{
#if CV_C236
    __atomic_store_n(&cv_c236_low, low, __ATOMIC_RELEASE);
#else
    (void)low;
#endif
}
static uint32_t cv_gov_said;       /* KNOWN: "not tried" is in the log, until a trial or a reset */
/* KNOWN: what the tier below FULL can take off the period at most, by motion source and generated frames (us): the canvas time it saved
   or the gain its trial measured with the noise on top, the larger one. 0: no trial has told. It dies with what it was measured under
   (cv_gov_reset: any setting, FG off and on, another pool; a new output rate) and of age: another scene, another answer */
static uint32_t cv_gov_save[2][4];
static uint64_t cv_gov_save_t;
static uint32_t cv_gov_net;        /* NETPICTURE (cv_gov_net_lost): vector frames until "this title has the net" is forgotten; canvas_build */
static uint32_t cv_gov_src_n;      /* frames of the other source in a row, the verdict is not theirs yet; 0: it is */
static uint32_t cv_gov_src_tier;   /* meanwhile: the verdict's tier, cv_gov_tier is what the rules make of it */
static uint64_t cv_gov_new;   /* PROVEN, below */
static void cv_gov_reset(void)
{
    cv_gov_new = 0ull;
    cv_gov_srcs[0] = cv_gov_srcs[1] = (cv_gov_src_t)CV_GOV_SRC_NEW; cv_gov_src_n = 0u;
    cv_gov_give_up("the governor starts again");
    cv_gov_nm_cap = 0u; cv_gov_said = cv_gov_busy_said = cv_gov_off_why = cv_gov_nofg_us = 0u;
    memset(cv_gov_save, 0, sizeof(cv_gov_save));
    if (cv_gov_own60_was) {   /* HFR60T: the end of the regime, or a reset inside it (canvas set up again): the tier of this
                                 phase is kept, not the one of an older phase (review of the lead, 22.12) */
        cv_gov_own60_tier = cv_gov_meas ? cv_gov_meas_tier : cv_gov_probing ? cv_gov_trial_from : cv_gov_tier;
        cv_gov_own60_backoff = cv_gov_backoff; cv_gov_own60_t = sceKernelGetProcessTime();
    }
    cv_gov_clear_win(); cv_gov_tier = cv_gov_is60 = cv_gov_bound = 0u;
    cv_gov_most_was = 0; cv_gov_backoff = cv_gov_probing = cv_gov_pend_cold = 0u; cv_gov_down_t = 0ull; cv_gov_kept_up = 4u; cv_gov_ceil = 4u; cv_gov_ceil_off = 0;
    cv_gov_meas = cv_gov_meas_backoff = cv_gov_meas_tier = 0u; cv_gov_meas_t = 0ull;
    cv_gov_gap_us = 0ull; cv_gov_gap_tier = 4u;
    cv_gov_trial = cv_gov_trial_from = 0u;
    cv_gov_before = cv_gov_off_ex = cv_gov_base = cv_gov_verdict = cv_gov_from_ex = 0;
    cv_gov_before_v = cv_gov_off_v = cv_gov_base_v = cv_gov_from_v = 0u; cv_gov_susp_t = 0ull; cv_gov_settle_t = 0ull;
    cv_gov_from_x = cv_gov_base_x = cv_gov_verdict_x = 0; cv_gov_from_xv = cv_gov_base_xv = 0u;
    cv_gov_c236_dear = 0u; cv_gov_off_all = cv_gov_dear = 0u; cv_gov_free = 0u;
    cv_gov_step_forget(); lt_reset(&cv_lt);
    cv_gov_busy_clear();
    /* GOVBUSY5: generation goes on (or starts again) here, on the full tier. With 0 the minute it had held was forgotten: a busy OFF, half
       an hour of generation, a menu or a loading screen, and the next busy OFF counted as the second in a row (classic for the next starts) */
    if (!cv_gov_gen_t) cv_gov_gen_t = sceKernelGetProcessTime();
    cv_gov_own60_was = 0u;   /* HFR60T: entered again on the next build */
}
/* the mean excess of the period over the game's own period t_nat in the last nb blocks (us; negative: faster) and
   the variance of that mean (us^2: the spread of the periods over the frame count) */
static int32_t cv_gov_ex(uint32_t nb, uint32_t t_nat, uint64_t *var_mean)
{
    uint64_t s = 0u, q = 0u, n = (uint64_t)nb * CV_GOV_WIN;
    for (uint32_t i = 0; i < nb; ++i) {
        s += cv_gov_blk[(cv_gov_nblk - 1u - i) % CV_GOV_LONG]; q += cv_gov_sq[(cv_gov_nblk - 1u - i) % CV_GOV_LONG];
    }
    uint64_t m = s / n, m2 = m * m, eq = q / n;
    if (var_mean) *var_mean = (eq > m2 ? eq - m2 : 0u) / n;
    return (int32_t)m - (int32_t)t_nat;
}
/* our cost: the harm is felt and beyond 2 standard errors of the difference of the two means */
static int cv_gov_harm(int32_t harm, int32_t felt, uint64_t var_a, uint64_t var_b)
{
    return harm >= felt && (uint64_t)((int64_t)harm * harm) >= 4u * (var_a + var_b);
}
static uint32_t cv_gov_dbl_n(uint32_t nb)
{
    uint32_t s = 0u;
    for (uint32_t i = 0; i < nb; ++i) s += cv_gov_dbl[(cv_gov_nblk - 1u - i) % CV_GOV_LONG];
    return s;
}
/* one window without generation for the tier it is on */
static void cv_gov_measure(uint64_t now, int32_t before, uint64_t before_v)
{
    cv_gov_meas = 1u; cv_gov_off_goal = 0u; cv_gov_meas_tier = cv_gov_tier; cv_gov_before = before; cv_gov_before_v = before_v; cv_gov_meas_n++;
    cv_gov_meas_tnat = cv_gov_cur_tnat;
    cv_gov_tier = CV_GOV_OFF; cv_gov_trial = 0u; cv_gov_meas_t = now; cv_gov_clear_win();
}
static int cv_gov_pace_again(uint64_t now, uint32_t tier, uint32_t hold_us)   /* PACING: a fresh window with FG, with the pacer's other way. 1: it was asked for it */
{
    int ask = cv_gov_pace_asks(hold_us);
    if (ask) __atomic_store_n(&cv_gov_pace_ask, 1, __ATOMIC_RELEASE);
    cv_gov_tier = cv_gov_trial_from = tier; cv_gov_trial = 3u; cv_gov_down_t = now; cv_gov_clear_win();
    cv_gov_settle_t = cv_gov_judge_t = now + CV_GOV_SETTLE_US;
    return ask;
}
static uint32_t cv_gov_down(uint32_t next, uint64_t now)
{
    uint32_t prev = cv_gov_tier; cv_gov_tier = next;
    cv_gov_trial = 0u;   /* a step down from outside the trial ends it: its window would judge another tier (review) */
    if (cv_gov_probing && cv_gov_backoff < 4u) cv_gov_backoff++;
    cv_gov_probing = 0u; cv_gov_down_t = now; cv_gov_clear_win(); cv_gov_busy_clear();
    __atomic_store_n(&cv_lp_canvas_us, 0u, __ATOMIC_RELAXED);   /* measured on the old tier: unknown until the next window */
    cv_gov_depth_win = cv_gov_depth_cwin = 0u;   /* GOVDEPTH2: the old tier's skips */
    return prev;
}
static uint32_t cv_gov_route_id;
/* NOCHEAP (owner decision 2026-12-01): frames without confirmed game vectors (route 0; confirmed game vectors,
   confirmed cam_mv / egomo bound to the game-vector slot, pc-lite and c2 are route 1) use only tier 0 and tier 1
   (ladder 0 -> 1 -> OFF); route 1 too (ONETIER). */
static int cv_gov_no_vec(void)
{
    return cv_gov_route_id == 0u;
}
/* NETPICTURE: on the game's vectors tier FULL is the net, every cheaper tier a gather without it: doubles and holes in every turn. Multiplier
   Auto (main.c) takes more generated frames before it asks for such a tier */
static int cv_gov_net_lost(void)   /* below FULL there is no net now */
{
    return cv_gov_net && !cv_gov_no_vec() && !cv_gov_own60_was && g_cv_lite < 3;
}
/* C236T2 / NOCHEAP: on frames without confirmed game vectors (route 0) when the 2.36 tier can run, tier 0 (FULL) runs
   the 2.36 passes, tier 1 (LITE) runs own-flow LITE (cv_lite_order), then OFF where OFF is a tier (60 fps / busy). */
static int cv_gov_c236_route(void)
{
#if CV_C236
    return cv_gov_no_vec() && cv_c236_frame_ok();
#else
    return 0;
#endif
}
/* TENTH (decision of the lead, 2026-12-24): a lighter tier is kept only when it buys the game at least a tenth more own frames than FULL (3 ms
   at 30 fps, 1.5 at 60). For less FULL stays, late as it is: 29.0 fps instead of 27.6 were doubled pictures in every fast turn (console,
   own flow x4; the net and x3 the same way before). One number for every source and every multiplier. Not for ROOM60 (the room decides) and
   pc-lite (no lighter tier) */
#define CV_GOV_BUYS 10
static int cv_gov_tenth(void)
{
    return !cv_gov_own60_was && g_cv_lite < 3;
}
/* 1: it does, beyond the noise of the two windows (2 standard errors), -1: it does not, as sure, 0: open */
static int cv_gov_buys(int32_t full, int32_t lite, uint32_t t_nat, uint64_t var)
{
    int64_t d = (int64_t)full - lite - ((int64_t)t_nat + lite) / CV_GOV_BUYS;
    return (uint64_t)(d * d) < 4u * var ? 0 : d > 0 ? 1 : -1;
}
/* QUANT / HELD (console CUSA10213, lock 30 / 60 at 60 Hz): FULL 20.0 fps against LITE 20.4 on its probe, FULL kept, the next look a minute
   later, 20.0 all the while, LITE makes 27-29 once it runs. A mean period on a whole number (2 or more) of refreshes is a rate the vsync holds:
   what a tier would leave to spare does not show in it. Held = on k refreshes within the rounding of vb_us to whole us (k us) or within the
   noise of that mean (2 standard errors, var = its variance), and never farther than half the felt margin, the line this governor calls on
   time (ex < felt / 2). Not the felt band alone (test_gov_picture, review of PR 89): at 120 Hz it is a sixth of all periods, and a game late
   by itself on every tier (42.0 ms on FULL, 41.9 on LITE, 41.8 alone, 5 refreshes = 41.7) fell into it by chance. One rule for the tie of a
   probe and for the waits below */
static int cv_gov_held(uint32_t own_us, uint32_t vb_us, int32_t felt, uint64_t var)
{
    if (!vb_us || felt <= 0) return 0;
    uint32_t k = (own_us + vb_us / 2u) / vb_us;
    if (k < 2u) return 0;
    int64_t d = (int64_t)own_us - (int64_t)k * vb_us;
    if (d < 0) d = -d;
    return 2 * d < felt && (d <= (int64_t)k || (uint64_t)(d * d) <= 4u * var);
}
/* ... so a wait before the next window without FG (or the next trial) is no longer than the shortest one there is, CV_GOV_MEAS_GAP_US:
   at most 2 windows a minute, as everywhere. Only for the first looks (review of PR 89): after two in a row with the same verdict the title is
   slow on its own, every look is a window without FG the player sees, and the old growing wait is back. Each wait has its own count:
   cv_gov_meas_backoff for the pause of a verdict (60 s at 1, 120 at 2), the doubling of cv_gov_gap_us for GOVGAP (60 s after one same
   verdict, 120 after two); cv_gov_backoff counts failed probes up, not looks. cv_gov_quant_first_*: fewer than two such verdicts */
static int cv_gov_quant_first_gap(uint64_t gap) { return gap <= 2ull * CV_GOV_MEAS_GAP_US; }
static int cv_gov_quant_first_pause(uint32_t backoff) { return backoff < 2u; }
static uint64_t cv_gov_quant_wait(uint64_t wait, int quant)
{
    if (quant && wait > CV_GOV_MEAS_GAP_US) return CV_GOV_MEAS_GAP_US;
    return wait;
}
/* TIE: neither of two windows is faster by the felt margin beyond 2 standard errors (cv_gov_harm both ways): the measurement cannot tell
   them apart. A probe of FULL that is even with the tier below it on such a rate gives way to that one: it is the cheaper one for the GPU,
   and only it may have room the vsync hides. Off such a rate TENTH holds (FULL stays for less than a tenth) */
static int cv_gov_tie(int32_t a, int32_t b, int32_t felt, uint64_t var)
{
    return !cv_gov_harm(a - b, felt, var, 0u) && !cv_gov_harm(b - a, felt, var, 0u);
}
/* PICTURES: does it count here? */
static int cv_gov_pics(void)
{
    return cv_two_on && cv_two_was && cv_gov_tenth() && cv_gov_n_mids == 1u && cv_gov_vb_us >= 12500u && !cv_plan_multi && !cv_fill60;
}
/* What the pictures lost in the last nb blocks are worth as lateness of the game (us): of n frames l without one make 2n - l pictures in n periods,
   as many per second as a game that much later would show with all of them. *var: its variance (us^2), each frame a throw of its own (the model of
   test_two_canvas_gov.py: a skip and the copy behind it come as two, but the skips at even distances: 0.3 to 1.1 of that) */
static int32_t cv_gov_lose(uint32_t nb, uint32_t t_nat, int32_t ex, uint64_t *var)
{
    uint64_t n = (uint64_t)nb * CV_GOV_WIN, l = 0u, own = (uint64_t)((int64_t)t_nat + ex);
    for (uint32_t i = 0; i < nb; ++i) l += cv_gov_lblk[(cv_gov_nblk - 1u - i) % CV_GOV_LONG];
    uint64_t d = 2u * n - l, slope = 2u * n * own / d;   /* us per lost frame, x d */
    *var = slope * slope * l * (n - l) / n / (d * d);
    return (int32_t)(own * l / d);
}
/* LOWOWN (with PICTURES, 2026-12-28): FG goes off under 25 of the game's own frames, so near that line they count more than the net. A FULL
   under 27, beyond the noise, gives way to a LITE that is faster beyond the noise, a tenth or not: at 36 ms of the game's own GPU work FULL made
   23.9 fps and LITE 25.9, and the tenth kept FULL */
static int cv_gov_low_own(int32_t ex, uint32_t t_nat, uint64_t var)
{
    return cv_gov_pics() && !cv_gov_is60 && cv_gov_harm((int32_t)t_nat + ex - (int32_t)CV_GOV_OWN27_US, 1, var, 0u);
}
/* MOST (LOG_DIR/gov_most, off without the file). The tenth was found at x3 and x4 on a 120 Hz output: 29.0 fps instead of 27.6 were doubled pictures there,
   and a pair that is late stands for one short refresh longer. At x2 on 60 Hz a late pair stands for 50 ms instead of 33, and the lighter tier can save 2.9 ms
   of 33.4: a tenth is 3.3, so the answer was no by construction (players' logs of 2.38: CUSA16596 27.0 fps on FULL, 29.9 on LITE, 30.2 alone; CUSA03041 27.4,
   29.7, 30.5). There the question is what generation costs the game: LITE stays when it is faster by what is felt, beyond the noise, and gives back half of
   that cost, or holds the rate. The tenth is as before for the net on the game's vectors: LITE has no net, that is another picture */
static int cv_gov_most_on;
static int32_t cv_gov_most_off;   /* how late the game is without FG (us), as the running trial and the probe behind it take it; 0: its goal */
static int cv_gov_most(void)
{
    return cv_gov_most_on && cv_gov_tenth() && cv_gov_n_mids == 1u && cv_gov_vb_us >= 12500u && !cv_gov_is60 && !cv_plan_multi && !cv_fill60 && !cv_gov_net_lost();
}
/* How often FULL is asked for again (15 s, doubled so many times). The pause of the other tiers doubles to 4 minutes, and LITE stood for so long in scenes FULL holds. What tells is
   how late LITE was before the probe that failed: no more by half of what is felt, and the scene is a lighter one. A LITE that held the rate there has nothing to tell: a minute.
   Not where FULL made under 25 or LITE under 27.7 (LOWOWN): every early return costs half a minute of that FULL */
static uint32_t cv_gov_most_pause(int32_t ex, int32_t felt)
{
    if (cv_gov_most_was >= 2 * felt) return cv_gov_backoff;
    if (cv_gov_backoff && cv_gov_most_was - ex > felt / 2) return 0u;
    return cv_gov_most_was < felt / 2 && cv_gov_backoff > 2u ? 2u : cv_gov_backoff;
}
/* 1: it stays, -1: it does not, as sure (its gain is under what is felt, beyond the noise), 0: open. lateness: of FULL, of LITE, without FG */
static int cv_gov_gives(int32_t full, int32_t lite, int32_t off, int32_t felt, uint64_t var)
{
    int32_t gain = full - lite;
    if (cv_gov_harm(felt - gain, 1, var, 0u)) return -1;
    return cv_gov_harm(gain, felt, var, 0u) && (lite < felt || 2 * gain >= full - off);
}
/* 0: the scene is just changing, the two halves of the window are not alike: a trial would weigh LITE against frames of the lighter scene, come out "no faster" and
   be over for a minute and more. LOWOWN, which asks without this, had 98 % of its heavy scenes on LITE, and 80 % with gov_most on (model, scenes of 2 to 10 minutes) */
static int cv_gov_even(uint32_t t_nat, int32_t ex, int32_t felt)
{
    uint64_t v = 0u;
    int32_t d = cv_gov_nblk >= CV_GOV_LONG ? cv_gov_ex(CV_GOV_OFFW, t_nat, &v) - ex : 0;
    return d < felt / 3 && -d < felt / 3;
}
/* KNOWN: the lighter tier can take off no more than cv_gov_save tells (before a trial has told: all of FULL's canvas) and no more than `most`,
   and that is no tenth: no trial, the player would see one with a known end */
static int cv_gov_known_no(uint64_t now, int32_t ex, uint32_t t_nat, int32_t most, uint32_t gpu_us, int32_t lose)   /* lose: and all the lost pictures */
{
    uint32_t s = now - cv_gov_save_t < CV_GOV_GAP_MAX_US ? cv_gov_save[cv_gov_route_id][cv_gov_n_mids & 3u] : 0u;
    if (!s) s = cv_rate ? gpu_us : 0x7FFFFFFFu;   /* no measured time: nothing is known */
    if (s > (uint32_t)(most > 0 ? most : 0)) s = (uint32_t)(most > 0 ? most : 0);
    int32_t felt = (int32_t)(t_nat / CV_GOV_FELT_DIV);
    if (cv_gov_most() && cv_gov_even(t_nat, ex, felt) && (int32_t)s >= felt && (2 * (int32_t)s >= most || ex - (int32_t)s < felt)) return 0;
    return cv_gov_tenth() && ((int64_t)s + lose) * (CV_GOV_BUYS + 1) < (int64_t)t_nat + ex + lose;
}
/* ALONE: how late the game is without FG (us), as long as that is known: the verdict of that window stands, the game is as late as it was at
   the verdict (within felt), five minutes at most. 0: not known. The number itself stays behind for the log and for GOVFREE. It was believed
   for the rest of the session (review 16: 24 fps in one scene, and a later one sat at 25 fps where the lighter tier makes 29.4) */
static int32_t cv_gov_alone(uint64_t now, int32_t ex, int32_t felt)
{
    int32_t d = ex - cv_gov_verdict;
    return cv_gov_bound == 1u && d < felt && -d < felt && now - cv_gov_meas_t < CV_GOV_GAP_MAX_US && cv_gov_off_ex > 0 ? cv_gov_off_ex : 0;
}
/* the next cheaper tier this mode has, or the same tier when there is none: pc-lite has full and off only, the others
   0 -> 1 -> off, and off is a tier for the late-frame rule only at 60 fps / pc-lite. ONETIER: tier 2 is the own flow's CHEAP
   (ROOM60 only). On the game's vectors it runs the passes of tier 1 (canvas_build: gov_gather, F1q on both): a second trial of
   the same thing, 4.8 s without the net where 0.8 tell (console 2026-12-24, x3) */
/* PROVEN: FG went off for the cost of the own flow, and since then the game's vectors have been trusted, in frames nobody saw (STUDY, below). What the passes behind
   them cost has never been judged, so the pause has no reason to be waited for: the probe up comes now. It is judged like any other, and there is one such for each
   target: when it fails, the pauses are what they were */
static uint64_t cv_gov_news[4];   /* cv_gov_new: the target of it, 0: nothing new; here those that have had theirs */
static uint32_t cv_gov_news_n;
static void cv_gov_proven(uint64_t name)
{
    for (uint32_t i = 0; i < 4u; ++i) if (cv_gov_news[i] == name) return;
    cv_gov_new = name;
}
static uint32_t cv_gov_cheapest(void);
/* STEP. In a game with two display buffers a frame that misses its refresh takes the next one: our canvas costs 6 ms and the game falls from 30 to
   20 at once, 16 ms (console 2026-12-29, CUSA08609, the passes of vout_ahead.h; the game alone 29.7, the net 20.1, the lighter net 26 to 29, FG mode
   Performance 30.0). The rules above ask how much a tier buys for its picture, one tier at a time, and wait half a minute and more between two questions. Here the answer
   is known as soon as the game is seen without us: on time alone, a refresh late with us. Then it goes down in one step as far as we have: without game
   vectors to the 2.36 passes, which are FG mode Performance (cv_c236_low; from there on the governor runs as in that mode), with them, or without
   memory for those, tier 1 is tried at once and stays when it buys a tenth, as ever. Up again: after 30 s on time a probe of the net, back within 24 frames when the game is late by such a step, within 48 when it is felt. Each probe
   that fails, and each step down within two minutes of a probe that was kept, doubles the pause, to 4 minutes at most. From tier 1 the usual probe asks.
   x2 at 60 Hz, a game of 30. cv_gov_step_file: LOG_DIR/gov_step, 1 in every game, -1 never; else only while passes go ahead of the game's list */
#define CV_GOV_STEP_US 30000000ull
static int cv_gov_236_least(void);
static int cv_gov_step_here(uint32_t vb_cls, uint32_t nm)   /* the kind of game and pairs it is about, and a tier above what it would take */
{
    return cv_gov_step_on() && vb_cls == 60u && nm == 1u && !cv_gov_is60 && !cv_plan_multi && !cv_fill60 && g_cv_lite < 3 && cv_gov_tier == CV_GOV_FULL && !cv_gov_step_low() && !cv_gov_236_least();
}
/* with FG later than alone by more than a third of the way to the next refresh (4 x felt, 5.6 of 16.7 ms), beyond the noise, and alone on time */
static int cv_gov_step_late(int32_t with, uint64_t with_v, int32_t alone, uint64_t alone_v, int32_t felt)
{
    return alone < felt && cv_gov_harm(with - alone, 4 * felt, with_v, alone_v);
}
static uint32_t cv_gov_way_us[2];
static int cv_gov_step_least(uint32_t vb_cls, uint32_t nm)   /* the cheapest way there is, and it runs */
{
    return cv_gov_tier == CV_GOV_FULL && vb_cls == 60u && nm == 1u && !cv_gov_is60 && !cv_plan_multi && !cv_fill60 && cv_gov_236_least();
}
static int cv_gov_step_236(void)   /* is FG mode Performance another way down here? */
{
#if CV_C236
    return cv_gov_no_vec() && __atomic_load_n(&cv_c236_user_off, __ATOMIC_ACQUIRE) && g_is_neo <= 0 && g_cv_lite <= 1 && !g_cv_720 && g_sh8_ok && !__atomic_load_n(&g_cv_c236_oom, __ATOMIC_ACQUIRE) &&
           cv_gov_way_us[0] <= cv_gov_way_us[1];
#else
    return 0;
#endif
}
/* A refresh late on the cheapest way too, and under 25 of the game's own frames: no generation, asked again by the usual probe of OFF */
static int cv_gov_step_off(uint64_t now, int32_t with, uint32_t t_nat)
{
    uint32_t p = (uint32_t)((int32_t)t_nat + with), f = p ? 10000000u / p : 0u;
    if (p < cv_gov_own_line()) return 0;
    cv_gov_trial = cv_gov_dear = 0u; cv_gov_settle_t = 0ull;
    (void)cv_gov_down(CV_GOV_OFF, now);
    cv_gov_bound = 2u; cv_gov_meas_backoff = 0u; cv_gov_off_why = CV_GOV_WHY_25; cv_gov_meas_t = now;
    __atomic_store_n(&cv_need_cold, 1, __ATOMIC_RELEASE);
    lg("CANVAS: budget governor: %u.%u fps with the cheapest way there is (%u us of the GPU, tier 1 takes %u), the game alone is on time: generation rests\n", f / 10u, f % 10u,
       cv_gov_way_us[0], cv_gov_way_us[1]);
    return 1;
}
static uint32_t cv_gov_step_pause(void) { return (uint32_t)((CV_GOV_STEP_US << cv_gov_step_bo) / 1000000ull); }
static void cv_gov_step_down(uint64_t now, int32_t with, uint32_t t_nat)
{
    uint32_t p = (uint32_t)((int32_t)t_nat + with), f = p ? 10000000u / p : 0u;
    if (cv_gov_step_up) {
        if (now - cv_gov_step_up < 120000000ull) { if (cv_gov_step_bo < 3u) cv_gov_step_bo++; }
        else cv_gov_step_bo = 0u;
    }
    cv_gov_step_n++; cv_gov_step_up = cv_gov_step_ok = 0ull;
    cv_gov_trial = cv_gov_meas = cv_gov_probing = cv_gov_bound = cv_gov_dear = 0u; cv_gov_settle_t = 0ull;
    cv_gov_meas_t = cv_gov_down_t = now; cv_gov_clear_win(); cv_gov_busy_clear();
    cv_gov_tier = CV_GOV_FULL; cv_gov_c236_dear = 0u;
    cv_gov_step_set(1);
#if CV_C236
    int off = 0;
    __atomic_compare_exchange_n(&g_cv_c236, &off, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE);   /* its work is taken when the next frame asks */
#endif
    lg("CANVAS: budget governor: %u.%u fps with FG, the game alone is on time: our canvas costs it a whole refresh: down to the passes of FG mode Performance in one step (%u)\n", f / 10u, f % 10u, cv_gov_step_n);
}
/* The block of 24 frames is in. 1: nothing else is to be judged with it */
static int cv_gov_step_block(uint64_t now, uint32_t t_nat, int32_t felt, uint32_t vb_cls, uint32_t nm, uint32_t sum)
{
    uint64_t v = 0u;
    uint32_t nb = cv_gov_nblk < CV_GOV_LONG ? cv_gov_nblk : CV_GOV_LONG;
    int low = cv_gov_step_low();
    if (low && (!cv_gov_step_on() || vb_cls != 60u || nm != 1u || cv_gov_is60 || !cv_gov_no_vec())) {   /* another game than the one it was found in */
        cv_gov_step_set(0); cv_gov_clear_win();
        return 1;
    }
#if CV_C236
    if (low && __atomic_load_n(&g_cv_c236_oom, __ATOMIC_ACQUIRE)) {   /* no memory for those passes after all: tier 1 */
        cv_gov_step_set(0); cv_gov_down(CV_GOV_LITE, now);
        if (cv_gov_backoff < 2u) cv_gov_backoff = 2u;
        lg("CANVAS: budget governor: no memory for the passes of FG mode Performance: tier 1\n");
        return 1;
    }
#endif
    if (low == 2) {
        int32_t ex = cv_gov_ex(nb, t_nat, &v);
        int back = cv_gov_tier != CV_GOV_FULL || cv_gov_step_late(ex, v, cv_gov_step_base, cv_gov_step_base_v, felt) ||
                   (nb >= CV_GOV_OFFW && ex >= felt && cv_gov_harm(ex - cv_gov_step_base, felt, v, cv_gov_step_base_v));
        if (!back && nb < CV_GOV_LONG) return 1;
        if (back) { cv_gov_tier = CV_GOV_FULL; if (cv_gov_step_bo < 3u) cv_gov_step_bo++; } else cv_gov_step_up = now;
        cv_gov_step_set(back ? 1 : 0);
        cv_gov_step_ok = 0ull; cv_gov_bound = 0u; cv_gov_meas_t = cv_gov_down_t = now; cv_gov_clear_win(); cv_gov_busy_clear();
        uint32_t p = (uint32_t)((int32_t)t_nat + ex), f = p ? 10000000u / p : 0u;
        lg("CANVAS: budget governor: probe of the net: %u.%u fps for %u frames: %s\n", f / 10u, f % 10u, nb * CV_GOV_WIN, back ? "our cost, back to the passes of FG mode Performance" : "kept");
        return 1;
    }
    if (cv_gov_step_least(vb_cls, nm) && !cv_gov_meas && !cv_gov_trial && !cv_gov_probing && nb >= CV_GOV_LONG && (!cv_gov_meas_t || now - cv_gov_meas_t >= CV_GOV_PROBE_US)) {
        int32_t ex = cv_gov_ex(nb, t_nat, &v);   /* whose load it is has to be seen now, it may be another scene than when the game was on time alone */
        if (cv_gov_step_late(ex, v, 0, 0u, felt) && t_nat + ex >= cv_gov_own_line()) { cv_gov_measure(now, ex, v); return 1; }
    }
    if (low == 1) {
        if (cv_gov_meas || cv_gov_trial || cv_gov_probing || cv_gov_tier != CV_GOV_FULL || nb < CV_GOV_LONG) return 0;
        int32_t ex = cv_gov_ex(nb, t_nat, &v);
        if (ex >= felt) return 0;
        cv_gov_step_ok += sum;
        if (cv_gov_step_ok < CV_GOV_STEP_US << cv_gov_step_bo) return 0;
        cv_gov_step_base = ex; cv_gov_step_base_v = v;
        cv_gov_step_set(2);
        cv_gov_clear_win(); cv_gov_busy_clear();
        lg("CANVAS: budget governor: on time for %u s with the passes of FG mode Performance: the net is probed\n", cv_gov_step_pause());
        return 1;
    }
    /* once found, it is found again in 48 frames: the game was on time alone within the last two minutes */
    if (!cv_gov_step_here(vb_cls, nm) || cv_gov_meas || cv_gov_trial || cv_gov_probing || nb < CV_GOV_OFFW) return 0;
    int32_t ex = cv_gov_ex(CV_GOV_OFFW, t_nat, &v);
    if (!cv_gov_step_late(ex, v, 0, 0u, felt) || (cv_gov_meas_t && !cv_gov_step_236())) return 0;
    if (cv_gov_step_n && cv_gov_nofg_t && now - cv_gov_nofg_t < 120000000ull && cv_gov_nofg_us < t_nat + (uint32_t)felt) cv_gov_step_down(now, ex, t_nat);
    else if (!cv_gov_meas_t || now - cv_gov_meas_t >= CV_GOV_PROBE_US) {
        lg("CANVAS: budget governor: %u frames in a row a refresh late: one window without FG tells whose they are\n", CV_GOV_OFFW * CV_GOV_WIN);
        cv_gov_measure(now, ex, v);
    } else return 0;
    return 1;
}
/* What a way takes of the GPU here (us): the lowest block median seen, a heavy scene makes both of them longer. Until then as in CUSA08609.
   0: the 2.36 passes, 1: tier 1 of the own flow */
static uint32_t cv_gov_way_us[2] = { 2900u, 3600u }; static uint32_t cv_gov_way_seen[2];
static void cv_gov_way_note(uint32_t gpu_med)
{
    uint32_t w = cv_gov_tier == CV_GOV_LITE ? 1u : 0u;
    if (!cv_rate || gpu_med < 500u || cv_gov_tier > CV_GOV_LITE || !cv_gov_no_vec() || (!w && !cv_gov_c236_route())) return;
    if (!cv_gov_way_seen[w] || gpu_med < cv_gov_way_us[w]) cv_gov_way_us[w] = gpu_med;
    cv_gov_way_seen[w] = 1u;
}
/* No step "down" to what takes longer: tier 1 is the lighter one for the net only. From the 2.36 passes (3.0 ms) it went to the own flow (3.3 to 4.9 ms), was
   as late, and generation was off for two minutes (console 2026-12-29). Where they are the cheapest way the next step is no generation, by the
   rules for the last tier. With STEP only */
static int cv_gov_236_least(void)
{
    return cv_gov_step_on() && !cv_gov_own60_was && cv_gov_c236_route() && cv_gov_way_us[0] <= cv_gov_way_us[1];
}
static uint32_t cv_gov_cheapest(void)
{
    if (cv_gov_236_least()) return CV_GOV_FULL;
    return g_cv_lite >= 3 ? CV_GOV_FULL : !cv_gov_own60_was ? CV_GOV_LITE : CV_GOV_CHEAP;
}
static uint32_t cv_gov_cheaper(uint32_t t)
{
    uint32_t cheap = cv_gov_cheapest();
    if (t < cheap) return t + 1u;
    if (t >= CV_GOV_OFF) return t;
    return (cv_gov_is60 || g_cv_lite >= 3) ? (uint32_t)CV_GOV_OFF : cheap;
}
static uint32_t cv_gov_busy_next(void)   /* GOVBUSY: for our frame still on the GPU at the next flip OFF is a tier in every title */
{
    uint32_t next = cv_gov_cheaper(cv_gov_tier);
    return next == cv_gov_tier ? (uint32_t)CV_GOV_OFF : next;
}
/* the next dearer tier (a probe up): the inverse of cv_gov_cheaper */
static uint32_t cv_gov_dearer(uint32_t t)
{
    if (t == CV_GOV_OFF) return cv_gov_cheapest();
    return t > CV_GOV_FULL ? t - 1u : t;
}
/* The motion source of the finished frame: 0 the own flow, 1 anything else (game vectors, pc-lite, c2). They run other passes:
   what one costs says nothing about the other (console 2026-12-23: the own flow was judged too dear 0.2 s before the game's vectors
   were confirmed, and the passes behind the vectors stayed on tier 1). So each source keeps its tier and what was found on it,
   and one that was never judged starts on FULL. The verdict changes sides when the other source has held for a block of
   frames; its frames before that run on the tier there is (where the rules without vectors below allow it) and are in no
   window: a few frames without vectors leave the tier, the windows and a running trial alone. A change that holds ends a trial:
   a probe on the tier below, a trial down on the cheaper tier (the one it started from was measured too dear) */
static uint32_t cv_gov_rule_tier(void)   /* C236T2 / NOCHEAP: the tier for a frame of this source while the verdict says cv_gov_tier */
{
    if (cv_gov_own60_was) return cv_gov_tier;   /* ROOM60: the room decides, CHEAP is a tier there */
    if ((cv_gov_tier == CV_GOV_LITE || cv_gov_tier == CV_GOV_CHEAP) && !cv_gov_c236_dear && cv_gov_c236_route()) return CV_GOV_FULL;
    return cv_gov_tier == CV_GOV_CHEAP ? (uint32_t)CV_GOV_LITE : cv_gov_tier;
}
static void cv_gov_src_swap(void)
{
    cv_gov_src_t *was = &cv_gov_srcs[cv_gov_route_id ^ 1u], *own = &cv_gov_srcs[cv_gov_route_id];
    uint32_t t0 = cv_gov_tier;
    cv_gov_tier = cv_gov_src_tier;
    cv_gov_give_up("the motion source changed");
    if (cv_gov_probing) cv_gov_tier = cv_gov_trial_from;
    cv_gov_probing = cv_gov_src_n = 0u;
    *was = (cv_gov_src_t){ cv_gov_tier, cv_gov_bound, cv_gov_backoff, cv_gov_meas_backoff, cv_gov_kept_up, cv_gov_ceil, cv_gov_gap_tier,
                           cv_gov_verdict, cv_gov_ceil_off, cv_gov_gap_us, cv_gov_verdict_x };
    cv_gov_bound = own->bound; cv_gov_backoff = own->backoff; cv_gov_meas_backoff = own->meas_backoff; cv_gov_kept_up = own->kept_up;
    cv_gov_ceil = own->ceil; cv_gov_gap_tier = own->gap_tier; cv_gov_verdict = own->verdict; cv_gov_ceil_off = own->ceil_off;
    cv_gov_gap_us = own->gap_us; cv_gov_verdict_x = own->verdict_x;
    cv_gov_tier = own->tier;
    cv_gov_down(cv_gov_rule_tier(), sceKernelGetProcessTime());
    if (cv_gov_tier != t0)
        lg("CANVAS: budget governor: the motion source changed (%s): tier %u -> %u, what was found on this source\n",
           cv_gov_no_vec() ? "own flow" : "vectors", t0, cv_gov_tier);
}
static void cv_gov_route(uint32_t r)
{
    if (cv_gov_own60_was) cv_gov_src_n = 0u;
    if (r == cv_gov_route_id) {
        if (cv_gov_src_n && cv_gov_tier != CV_GOV_OFF && ++cv_gov_src_n > CV_GOV_WIN) cv_gov_src_swap();
        return;
    }
    cv_gov_route_id = r;
    cv_gov_cost[0] = cv_gov_cost[1] = cv_gov_cost[2] = 0u;   /* ROOM60: other passes, other cost */
    if (cv_gov_off_all) {   /* the verdict was on the other source's tiers */
        cv_gov_off_all = cv_gov_backoff = 0u; cv_gov_clear_win();
        lg("CANVAS: budget governor: the motion source changed: FG is no longer off for its cost on every tier\n");
    }
    if (cv_gov_own60_was) return;
    if (cv_gov_src_n) {   /* back before the other one had held */
        cv_gov_src_n = 0u;
        cv_gov_tier = cv_gov_src_tier;
        cv_gov_tier = cv_gov_rule_tier();
        return;
    }
    cv_gov_src_n = 1u;
    cv_gov_src_tier = cv_gov_tier;
    /* C236T2 / NOCHEAP: frames without confirmed vectors never run on CHEAP (tier 2): back to the 2.36 tier if a
       vector-route step was never measured on the 2.36 tier, else tier 1 (LITE). */
    cv_gov_tier = cv_gov_rule_tier();
    if (cv_gov_tier == CV_GOV_FULL && cv_gov_src_tier != CV_GOV_FULL)
        lg("CANVAS: budget governor: no game vectors: back to the 2.36 tier (tier %u was decided on the vector route, "
           "never measured on the 2.36 tier)\n", cv_gov_src_tier);
    else if (cv_gov_tier != cv_gov_src_tier)
        lg("CANVAS: budget governor: no game vectors: tier 2 -> 1 (CHEAP disabled without game vectors)\n");
}
/* after any governor decision on route 0: did it step from the 2.36 tier to its cheaper tier (a verdict on the tier) */
static void cv_gov_c236_track(uint32_t t0)
{
    if (cv_gov_src_n || !cv_gov_c236_route()) return;
    if (cv_gov_tier == CV_GOV_FULL) cv_gov_c236_dear = 0u;
    else if (cv_gov_tier == CV_GOV_LITE && t0 != CV_GOV_LITE) cv_gov_c236_dear = 1u;
}
/* test switch, live /data/bb_probe/govpin (any content; read by cv_gov_pin_io): the governor is held on tier 0 (FULL:
   the 2.36 tier on a title without game vectors) whatever the frame times say - to see the tier without its steps to
   CHEAP. Late frames are then not answered. No file = the governor as it is. "t1" / "t2" / "t3" as the first word: held on
   LITE / CHEAP / no FG (the cost of each on one scene). */
static volatile uint32_t cv_gov_pin;
static uint32_t cv_gov_pin_was;
static uint64_t cv_gov_pin_t;
/* io thread, every 2 s, in every canvas mode (the own-flow tiers too, not only the 2.36 tier) */
static void __attribute__((unused)) cv_gov_pin_io(void)
{
    uint64_t now = sceKernelGetProcessTime();
    if (cv_gov_pin_t && now - cv_gov_pin_t < 2000000u) return;
    cv_gov_pin_t = now;
    FILE *g = fopen("/data/bb_probe/govpin", "r");
    uint32_t pin = g ? 1u : 0u;
    char w[4] = { 0, 0, 0, 0 };
    if (g && fread(w, 1, 2, g) == 2u && w[0] == 't' && w[1] >= '0' && w[1] <= '3') pin = 1u + (uint32_t)(w[1] - '0');
    if (g) fclose(g);
    __atomic_store_n(&cv_gov_pin, pin, __ATOMIC_RELEASE);
}
static uint32_t cv_gov_isqrt(uint64_t v)   /* for the log */
{
    uint64_t r = v, x = v ? (v >> 1) + 1u : 0u;
    while (x < r) { r = x; x = (x + v / x) >> 1; }
    return (uint32_t)r;
}
/* PICTURES for the log: two tiers weighed, pictures per second of x2 (period and the lateness of the lost ones) */
static uint32_t cv_gov_fps10(int32_t ex, uint32_t t_nat);
static void cv_gov_lose_say(uint32_t t_nat, uint32_t a, int32_t ex_a, uint32_t b, int32_t ex_b)
{
    uint32_t pa = 2u * cv_gov_fps10(ex_a, t_nat), pb = 2u * cv_gov_fps10(ex_b, t_nat);
    lg("CANVAS: budget governor: pictures: %u.%u a second on tier %u, %u.%u on tier %u\n", pa / 10u, pa % 10u, a, pb / 10u, pb % 10u, b);
}
/* fps of a mean period excess, x10, for the log */
static uint32_t cv_gov_fps10(int32_t ex, uint32_t t_nat)
{
    int64_t p = (int64_t)t_nat + ex;
    return p > 0 ? (uint32_t)(10000000ll / p) : 0u;
}
/* the same of the window without FG, before the goal cut it */
static uint32_t cv_gov_off10(uint32_t t_nat)
{
    return cv_gov_off_us ? 10000000u / cv_gov_off_us : cv_gov_fps10(cv_gov_off_ex, t_nat);
}
/* GOVGOAL: the excess of a window without FG as it counts; cv_gov_off_us as it was */
static int32_t cv_gov_goal_cut(int32_t ex, uint32_t t_nat, uint32_t goal_us, uint32_t mult)
{
    int32_t own = (int32_t)t_nat + ex;
    cv_gov_off_us = own > 0 && cv_gov_over_goal((uint32_t)own, goal_us, mult) ? (uint32_t)own : 0u;
    return cv_gov_off_us ? (int32_t)goal_us - (int32_t)t_nat : ex;
}
/* HFR60T: canvas_build_locked, before the tier of this frame is read */
static void cv_gov_own60_step(uint64_t now)
{
    uint32_t own = __atomic_load_n(&cv_gov_hfr60_on, __ATOMIC_RELAXED) ? __atomic_load_n(&cv_gov_own60, __ATOMIC_RELAXED) : 0u;
    if (own == cv_gov_own60_was || __atomic_load_n(&cv_gov_pin, __ATOMIC_ACQUIRE)) return;
    cv_gov_reset();   /* the end of the regime: keeps its tier */
    if (own && cv_gov_own60_tier == CV_GOV_OFF)
        cv_gov_own60_tier = 4u;   /* OWN30: the game was at 30 with FG and makes 60 now: another scene, the cheapest tier is asked again */
    cv_gov_own60_was = own;
    if (own) {
        cv_gov_is60 = 1u;
        cv_gov_tier = cv_gov_own60_tier <= CV_GOV_OFF ? cv_gov_own60_tier : cv_gov_cheapest();
        cv_gov_backoff = cv_gov_own60_backoff;
        cv_gov_down_t = now;
        cv_gov_room_tier = 4u; cv_gov_room_up_t = now; cv_gov_room_last_up = 0ull; cv_gov_room_bo = 0u;
    }
    __atomic_store_n(&cv_need_cold, 1, __ATOMIC_RELEASE);
    lg("CANVAS: budget governor: %s: tier %u\n", !own ? "the 60 -> 120 regime ended" :
       cv_gov_own60_tier <= CV_GOV_OFF ? "the 60 -> 120 regime again, the tier found before" :
       "the 60 -> 120 regime starts on the cheapest tier", cv_gov_tier);
}
/* FREE30 (with hfr60_tier): FG is off by a verdict, not for a window without FG. main.c's 30 fps lock is there for even
   pairs; with no pairs it only held a game that makes 40..60 fps by itself at 30 for the rest of the session, and hid
   its rate from the 60 -> 120 regime (console 2026-12-22 CUSA09171: a loading dip ended the regime, x4 cost too much,
   then 30.0 fps to the end; the classic engine shows 41 + 41 there) */
static int cv_gov_lock_free(void)
{
    return cv_gov_hfr60_on && !cv_gov_own60_was && cv_gov_tier == CV_GOV_OFF && !cv_gov_meas;
}
/* MULTCAP (with hfr60_tier): the verdict "every tier costs the game's frame rate" was reached with 2 or 3 generated frames
   per pair. One costs about half of that (10-bit x4 10.9 ms, x2 about 6): x2 is asked before FG goes off for the session.
   Back to the chosen multiplier when the room of x2 pairs (cv_room, one sample per pair) has held the cost measured at the
   verdict for 10 blocks. main.c fg_eff_mult_now applies it. */
static uint32_t cv_gov_cap_need, cv_gov_cap_ok, cv_gov_cap_from;
static uint64_t cv_gov_cap_t;
static uint32_t cv_gov_cap_bo;
static int cv_gov_cap_take(uint64_t now, uint32_t nm, uint32_t gpu_med)
{
    if (!cv_gov_hfr60_on || nm < 2u || cv_gov_nm_cap) return 0;
    if (cv_gov_cap_t && now - cv_gov_cap_t < 2u * CV_GOV_HOLD_US) { if (cv_gov_cap_bo < 3u) cv_gov_cap_bo++; } else cv_gov_cap_bo = 0u;
    cv_gov_nm_cap = 1u; cv_gov_cap_need = gpu_med + CV_GOV_ROOM_UP_US; cv_gov_cap_ok = 0u; cv_gov_cap_t = now;
    cv_gov_cap_from = __atomic_load_n(&cv_room.w, __ATOMIC_ACQUIRE) + CV_GOV_ROOM_SKIP;
    return 1;
}
/* the block just ended ran a tenth slower than the game's own rate, and half of its pairs came a refresh late by our work,
   which does not fit the room: x2 at once instead of 10 s of windows (and before a cheaper tier: fewer generated frames
   first). 1: taken */
static int cv_gov_cap_fast(uint64_t now, uint32_t nm, uint32_t sum, uint32_t t_nat, uint32_t gpu_med)
{
    if (!cv_gov_hfr60_on || nm < 2u || cv_gov_nm_cap || cv_gov_own60_was || cv_gov_is60 || cv_gov_tier >= CV_GOV_OFF ||
        sum <= CV_GOV_WIN * (t_nat + t_nat / 10u)) return 0;
    rm_stat_t s;
    rm_stat(&cv_room, CV_GOV_WIN, &s);
    if (s.n < 20u || s.ours < 12u || s.med >= gpu_med + RM_FLIP_US) return 0;
    uint32_t t = cv_gov_tier, c = cv_gov_tier != CV_GOV_FULL && cv_gov_full_gpu > gpu_med ? cv_gov_full_gpu : gpu_med;
    if (!cv_gov_cap_take(now, nm, c)) return 0;
    cv_gov_tier = CV_GOV_FULL; cv_gov_bound = cv_gov_trial = cv_gov_probing = 0u; cv_gov_down_t = now;
    cv_gov_clear_win(); cv_gov_busy_clear();
    lg("CANVAS: budget governor: %u of %u pairs a refresh late by our work at x%u on tier %u (canvas %u us, room %u us, period "
       "%u us of %u): x2\n", s.ours, s.n, nm + 1u, t, gpu_med, s.med, sum / CV_GOV_WIN, t_nat);
    return 1;
}
/* at the end of every block of 24 frames */
static void cv_gov_cap_step(uint64_t now)
{
    if (!cv_gov_nm_cap || cv_gov_own60_was || cv_gov_tier != CV_GOV_FULL) { cv_gov_cap_ok = 0u; return; }
    rm_stat_t s;
    if (cv_gov_planned) {   /* the planner's room says nothing about x3 / x4: asked again after a minute, then 2, 4, 8 */
        if (now - cv_gov_cap_t < (CV_GOV_HOLD_US << cv_gov_cap_bo) || cv_gov_bound) return;
        cv_gov_nm_cap = 0u; cv_gov_cap_t = now;
        lg("CANVAS: budget governor: x2 no longer asked for (after the pause)\n");
        return;
    }
    if ((int32_t)(__atomic_load_n(&cv_room.w, __ATOMIC_ACQUIRE) - cv_gov_cap_from) < 24) return;
    rm_stat(&cv_room, 24u, &s);
    cv_gov_cap_ok = s.n >= 20u && s.late <= 1u && s.low >= cv_gov_cap_need ? cv_gov_cap_ok + 1u : 0u;
    if (cv_gov_cap_ok < 10u || now - cv_gov_cap_t < (CV_GOV_PROBE_US << cv_gov_cap_bo)) return;
    cv_gov_nm_cap = 0u; cv_gov_cap_ok = 0u; cv_gov_cap_t = now;
    lg("CANVAS: budget governor: room: %u us at x2, the chosen multiplier needs %u: x2 no longer asked for\n", s.low, cv_gov_cap_need);
}
static uint32_t cv_gov_cost_of(uint32_t t)
{
    static const uint32_t est[3] = { 5700u, 3400u, 1800u };   /* console, 1080p x2, own flow */
    return cv_gov_cost[t] ? cv_gov_cost[t] : est[t];
}
/* ROOM60: gpu_med = the block's median canvas time at the end of a block of 24 frames, 0 between them. 1: the room has
   judged this frame, the rules on the period do not run. */
static int cv_gov_room_step(uint64_t now, uint32_t gpu_med)
{
    uint32_t t = cv_gov_tier, w = __atomic_load_n(&cv_room.w, __ATOMIC_ACQUIRE);
    if (!cv_gov_own60_was) return 0;
    if (t != cv_gov_room_tier) {   /* pairs built on the old tier are still on their way to the screen */
        cv_gov_room_tier = t; cv_gov_room_from = w + CV_GOV_ROOM_SKIP; cv_gov_room_ok = cv_gov_room_on = 0u;
        return 0;
    }
    if (t >= CV_GOV_OFF) return 0;
    int32_t have = (int32_t)(w - cv_gov_room_from);
    if (have < 8) return 0;
    cv_gov_room_on = 1u;
    if (gpu_med) cv_gov_cost[t] = gpu_med;
    rm_stat_t s8, s;
    rm_stat(&cv_room, 8u, &s8);
    rm_stat(&cv_room, have < 24 ? (uint32_t)have : 24u, &s);
    uint32_t cheapest = cv_gov_cheapest(), next = t, planned = __atomic_load_n(&cv_gov_planned, __ATOMIC_RELAXED);
    if (t < cheapest && (s8.ours >= 5u || (have >= 24 && s.ours >= (planned ? 10u : 4u)))) {
        do next++; while (next < cheapest && cv_gov_cost_of(next) + CV_GOV_ROOM_DOWN_US > s.med);
    } else if (t >= cheapest && (cv_gov_probing ? s8.ours >= 5u : have >= 48)) {   /* no cheaper tier to ask: two blocks */
        rm_stat_t s48; rm_stat(&cv_room, 48u, &s48);
        if ((cv_gov_probing || s48.ours >= 8u) && cv_gov_off_ok()) next = CV_GOV_OFF;
    }
    if (next != t) {
        if (cv_gov_room_last_up && now - cv_gov_room_last_up < 2u * CV_GOV_PROBE_US) { if (cv_gov_room_bo < 4u) cv_gov_room_bo++; }
        else if (cv_gov_room_bo) cv_gov_room_bo--;
        cv_gov_room_up_t = now + (CV_GOV_PROBE_US << cv_gov_room_bo);
        uint32_t cost = cv_gov_cost_of(t);
        cv_gov_down(next, now);
        cv_gov_bound = next == CV_GOV_OFF ? 2u : 0u;
        if (next == CV_GOV_OFF) __atomic_store_n(&cv_need_cold, 1, __ATOMIC_RELEASE);
        lg("CANVAS: budget governor: room: %u of the last %u frames came a refresh late by our work (room %u us, tier %u "
           "takes %u us): tier %u -> %u, a dearer one not before %u s\n", s.ours, s.n, s.med, t, cost, t, next,
           (uint32_t)((next == CV_GOV_OFF ? CV_GOV_PROBE_US << cv_gov_backoff : CV_GOV_PROBE_US << cv_gov_room_bo) / 1000000ull));
        return 1;
    }
    if (planned || cv_gov_probing || cv_gov_trial || s.late >= 4u) { cv_gov_room_ok = 0u; return 0; }
    if (!gpu_med) return 0;
    uint32_t up = cv_gov_dearer(t), need = cv_gov_cost_of(up) + CV_GOV_ROOM_UP_US;
    cv_gov_room_ok = up != t && have >= 24 && s.late <= 1u && s.low >= need ? cv_gov_room_ok + 1u : 0u;
    if (cv_gov_room_ok >= 5u && now >= cv_gov_room_up_t) {
        cv_gov_tier = up; cv_gov_bound = 0u; cv_gov_room_last_up = now; cv_gov_down_t = now;
        cv_gov_clear_win(); cv_gov_busy_clear();
        __atomic_store_n(&cv_lp_canvas_us, 0u, __ATOMIC_RELAXED);
        cv_gov_depth_win = cv_gov_depth_cwin = 0u;
        lg("CANVAS: budget governor: room: %u us between the game's work and its refresh, tier %u needs %u: tier %u -> %u\n",
           s.low, up, need, t, up);
    }
    cv_gov_ok_us = 0ull;
    return 1;
}
static void cv_gov_sample(uint64_t now, uint32_t dt_us, uint32_t gpu_us, uint32_t slack_us)
{
    cv_gov_calls++;
    uint32_t pin = __atomic_load_n(&cv_gov_pin, __ATOMIC_ACQUIRE);
    if (pin) {
        if (cv_gov_pin_was != pin || cv_gov_tier != pin - 1u) {
            cv_gov_reset(); cv_gov_pin_was = pin; cv_gov_tier = pin - 1u;
            if (pin > 1u) __atomic_store_n(&cv_need_cold, 1, __ATOMIC_RELEASE);
            lg("CANVAS: budget governor: pinned on tier %u (/data/bb_probe/govpin): no measurements, no steps\n", pin - 1u);
        }
        return;
    }
    if (cv_gov_pin_was) {
        cv_gov_pin_was = 0u; cv_gov_reset();
        lg("CANVAS: budget governor: pin removed, starting again from tier 0\n");
    }
    if (__atomic_exchange_n(&cv_gov_hz_flush, 0, __ATOMIC_ACQ_REL)) {
        cv_gov_clear_win();
        return;
    }
    uint32_t lock = __atomic_load_n(&cv_gov_lock_fps, __ATOMIC_RELAXED);
    if (lock != cv_gov_last_lock) {   /* the player has changed the lock: every verdict was about another rate to hold (console
                                         2026-12-23: from 40 back to 60 at 120 Hz, tier 0 at 54 + 54 for a minute, tier 1 makes 60 + 60) */
        cv_gov_last_lock = lock;
        cv_gov_reset();
        __atomic_store_n(&cv_need_cold, 1, __ATOMIC_RELEASE);
        lg("CANVAS: budget governor: the player's lock is %u fps now: judged anew from tier 0\n", lock ? lock : 60u);
        return;
    }
    if (dt_us < 4000u || dt_us > 100000u) return;
    if (cv_gov_src_n && cv_gov_tier != CV_GOV_OFF) return;   /* cv_gov_route: a frame of the other motion source */
    cv_gov_dt[cv_gov_pos] = dt_us; cv_gov_gpu[cv_gov_pos] = gpu_us; cv_gov_slack[cv_gov_pos] = slack_us; cv_gov_lostr[cv_gov_pos] = cv_gov_lost;
    cv_gov_holdr[cv_gov_pos] = cv_gov_tier == CV_GOV_OFF ? 0u : __atomic_load_n(&cv_gov_hold_now, __ATOMIC_RELAXED);
    cv_gov_pos = (cv_gov_pos + 1u) % CV_GOV_WIN;
    if (cv_gov_n < CV_GOV_WIN) cv_gov_n++;
    if (cv_gov_room_step(now, 0u)) return;    /* ROOM60: nothing outside the 60 -> 120 regime */
    if (++cv_gov_hold < CV_GOV_WIN) return;   /* a block of 24 frames: the whole ring */
    cv_gov_hold = 0u;
    uint32_t p25 = 0u, med = cv_gov_med24(cv_gov_dt, &p25), gpu_med = cv_gov_med24(cv_gov_gpu, 0), lost_n = 0u;
    for (uint32_t i = 0; i < CV_GOV_WIN; ++i) lost_n += cv_gov_lostr[i];
    if (lost_n) p25 = cv_gov_p25_ours(p25);
    uint32_t vb_us = __atomic_load_n(&cv_gov_vb_us, __ATOMIC_RELAXED);
    uint32_t nm_gov = __atomic_load_n(&cv_gov_n_mids, __ATOMIC_RELAXED);
    uint32_t ps_gov = __atomic_load_n(&cv_gov_pair_slots, __ATOMIC_RELAXED);
    if (vb_us < 4000u || vb_us > 25000u) vb_us = CV_GOV_VB_US;
    if (nm_gov < 1u || nm_gov > 4u) nm_gov = 1u;
    if (ps_gov < 2u || ps_gov > 4u) ps_gov = 2u;
    uint32_t vb_cls = vb_us < 9200u ? 120u : (vb_us < 12500u ? 100u : 60u);
    if ((cv_gov_free || cv_gov_is60 || cv_gov_more) && vb_cls > 60u) cv_gov_last_ps = ps_gov;   /* GOVFREE, OWN30: judged without the slots of a pair, which follow its rate */
    if (vb_cls != cv_gov_last_vb_us || nm_gov != cv_gov_last_nm || ps_gov != cv_gov_last_ps) {
        if (vb_cls != cv_gov_last_vb_us) memset(cv_gov_save, 0, sizeof(cv_gov_save));
        cv_gov_last_vb_us = vb_cls; cv_gov_last_nm = nm_gov; cv_gov_last_ps = ps_gov;
        cv_gov_give_up("other output rate, multiplier or pair length");
        if (cv_gov_meas) {
            cv_gov_meas = 0u; cv_gov_tier = cv_gov_meas_tier;
            __atomic_store_n(&cv_need_cold, 1, __ATOMIC_RELEASE);
        }
        if (cv_gov_probing) cv_gov_tier = cv_gov_trial_from;
        cv_gov_trial = cv_gov_probing = 0u; cv_gov_bound = 0u; cv_gov_dear = 0u;
        cv_gov_clear_win();
        return;
    }
    uint32_t was60 = cv_gov_is60;
    uint32_t t60_us = CV_GOV_VB_US, t30_us = 2u * CV_GOV_VB_US;
    uint32_t mult = __atomic_load_n(&cv_gov_planned, __ATOMIC_RELAXED) ? 2u : nm_gov + 1u;   /* the planner takes x2 for a game this fast */
    uint32_t goal_us = cv_gov_goal_us(vb_us, cv_fill60 ? 1u : mult, lock);   /* FREE60: a real frame may take every refresh */
    if (vb_cls == 60u && nm_gov == 1u) {
        if (p25 < (CV_GOV_VB_US * 3u) / 2u) cv_gov_is60 = 1u;
        else if (cv_gov_tier >= CV_GOV_LITE && p25 >= (CV_GOV_VB_US * 7u) / 4u) cv_gov_is60 = 0u;
    } else {
        t60_us = (vb_us >= 12000u) ? vb_us : (2u * vb_us);
        t30_us = (ps_gov > 2u) ? (ps_gov * vb_us) : ((nm_gov > 1u && vb_us < 12000u) ? (3u * vb_us) : (2u * t60_us));
        if (t30_us <= t60_us) t30_us = 2u * t60_us;
        if (goal_us > vb_us * mult) { t60_us = goal_us; t30_us = 2u * goal_us; }   /* the lock is the rate to hold */
        uint32_t hi_thr = t60_us + (t30_us - t60_us) / 2u;
        uint32_t lo_thr = t60_us + ((t30_us - t60_us) * 3u) / 4u;
        if (p25 < hi_thr) cv_gov_is60 = 1u;
        else if (cv_gov_tier >= (vb_cls > 60u && nm_gov == 1u ? CV_GOV_OFF : CV_GOV_LITE) && p25 >= lo_thr) cv_gov_is60 = 0u;   /* OWN30: at 30 with FG it is our load, only frames without FG tell */
    }
    if (cv_gov_tier == CV_GOV_OFF && goal_us > t60_us) {   /* x3, x4, 60 Hz: over the goal is no change to the 60 fps class */
        uint32_t s24 = 0u;
        for (uint32_t i = 0; i < CV_GOV_WIN; ++i) s24 += cv_gov_dt[i];
        if (cv_gov_over_goal(s24 / CV_GOV_WIN, goal_us, mult)) cv_gov_is60 = 0u;
    }
    /* WINEND: a slow game in its window without FG is an answer, not a change of the class: the end of the window reads it
       (GOVFREE). In one title every window ended here without a word: 39 fps with FG, 31 without (console 2026-12-22) */
    if (cv_gov_meas && was60 && vb_cls > 60u && goal_us <= t60_us) cv_gov_is60 = 1u;
    /* PICKED: pairs of x3 / x4, or Auto's of x2: it takes more generated frames before it gives up on them */
    int picked = (nm_gov > 1u || cv_gov_more) && vb_cls > 60u && !__atomic_load_n(&cv_gov_planned, __ATOMIC_RELAXED);
    if (picked) { cv_gov_is60 = 0u; t30_us = goal_us; }   /* the goal is their rate, a 60 left over from x2 is no class here */
    if (vb_cls == 60u) cv_gov_free = cv_fill60;   /* FREE60: no rate to hold here either */
    if (cv_gov_own60_was || (cv_gov_free && !picked)) cv_gov_is60 = 1u;   /* HFR60T: known, not read from the period; GOVFREE: no class */
    if (cv_gov_is60 != was60 && cv_gov_meas && !cv_gov_dear && vb_cls > 60u) {
        /* WINEND: the frames of the window are all without FG, only what they are read against is another period now */
        uint32_t t_new = cv_gov_is60 ? t60_us : t30_us;
        cv_gov_before += (int32_t)cv_gov_meas_tnat - (int32_t)t_new; cv_gov_meas_tnat = t_new; cv_gov_bound = 0u;
    } else if (cv_gov_is60 != was60) {   /* the game's own rate changed: frames of the old rate do not count */
        /* a measurement, trial or probe across the change would compare periods of two different rates: it is
           cancelled, the tier it started from works again and the windows are collected anew (review) */
        cv_gov_give_up("the game's own rate changed");
        if (cv_gov_meas) {
            cv_gov_meas = 0u; cv_gov_tier = cv_gov_meas_tier;
            __atomic_store_n(&cv_need_cold, 1, __ATOMIC_RELEASE);
        }
        if (cv_gov_probing) cv_gov_tier = cv_gov_trial_from;   /* a trial down stays on the cheaper tier */
        cv_gov_trial = cv_gov_probing = 0u; cv_gov_bound = 0u;  /* verdicts at the old rate say nothing */
        cv_gov_dear = 0u;
        if (cv_gov_off_all) {
            cv_gov_off_all = cv_gov_backoff = 0u;
            lg("CANVAS: budget governor: the game's own rate changed: FG is no longer off for its cost on every tier\n");
        }
        cv_gov_clear_win();
        return;
    }
    cv_gov_cap_step(now);
    if (cv_gov_tier == CV_GOV_FULL) cv_gov_full_gpu = gpu_med;
    uint32_t t_nat = cv_gov_is60 ? t60_us : t30_us;
    cv_gov_cur_tnat = t_nat;
    uint32_t dbl_pad = (vb_cls == 60u && nm_gov == 1u) ? (CV_GOV_VB_US / 2u) : (vb_us / 2u);
    int32_t felt = (int32_t)(t_nat / CV_GOV_FELT_DIV);
    uint32_t sum = 0u, dbl = 0u;
    uint64_t sq = 0u;
    for (uint32_t i = 0; i < CV_GOV_WIN; ++i) {
        sum += cv_gov_dt[i]; sq += (uint64_t)cv_gov_dt[i] * cv_gov_dt[i];
        if (cv_gov_dt[i] > t_nat + dbl_pad) dbl++;
    }
    cv_gov_blk[cv_gov_nblk % CV_GOV_LONG] = sum; cv_gov_sq[cv_gov_nblk % CV_GOV_LONG] = sq;
    cv_gov_dbl[cv_gov_nblk % CV_GOV_LONG] = dbl; cv_gov_slk[cv_gov_nblk % CV_GOV_LONG] = cv_gov_med24(cv_gov_slack, 0);
    cv_gov_hblk[cv_gov_nblk % CV_GOV_LONG] = cv_gov_med24(cv_gov_holdr, 0);
    cv_gov_lblk[cv_gov_nblk % CV_GOV_LONG] = lost_n;
    if (cv_gov_room_step(now, gpu_med) || cv_gov_cap_fast(now, nm_gov, sum, t_nat, gpu_med)) return;
    cv_gov_nblk++;   /* 32 bits: 4e9 blocks; a saturated count froze the ring (review RR2: after ~14.5 h at 30 fps) */
    cv_gov_way_note(gpu_med);
    if (cv_gov_step_block(now, t_nat, felt, vb_cls, nm_gov, sum)) return;
    /* the GPU time is an estimate until the timestamps are calibrated: it is only logged, never decides anything */
    const char *gpu_est = cv_rate ? "" : " estimated";
    if (cv_gov_meas) {   /* the window without generation */
        if (cv_gov_nblk < CV_GOV_OFFW) return;
        uint32_t mt = cv_gov_meas_tnat ? cv_gov_meas_tnat : t_nat;
        cv_gov_off_ex = cv_gov_ex(CV_GOV_OFFW, mt, &cv_gov_off_v);
        cv_gov_meas = 0u;
        cv_gov_meas_tnat = 0u;
        cv_gov_nofg_us = (uint32_t)((int32_t)mt + cv_gov_off_ex); cv_gov_nofg_v = cv_gov_off_v; cv_gov_nofg_t = now;
        if (!cv_gov_free && vb_cls > 60u && cv_gov_is60 && !cv_gov_own60_was && cv_gov_off_ex >= felt) {
            uint32_t f = cv_gov_fps10(cv_gov_off_ex, mt);
            cv_gov_free = 1u;
            lg("CANVAS: budget governor: %u.%u fps without FG: the game does not hold 60 by itself, from here the shown frames count\n",
               f / 10u, f % 10u);
        }
        cv_gov_off_ex = cv_gov_goal_cut(cv_gov_off_ex, mt, goal_us, mult);
        if (cv_gov_off_us)
            lg("CANVAS: budget governor: %u.%u fps without FG count as %u.%u: more real frames than that no pair can show\n",
               cv_gov_off10(mt) / 10u, cv_gov_off10(mt) % 10u, 10000000u / goal_us / 10u, 10000000u / goal_us % 10u);
        if (cv_gov_dear) {
            cv_gov_gap_us = 0ull; cv_gov_gap_tier = 4u;
            uint32_t t = cv_gov_meas_tier, f = cv_gov_fps10(cv_gov_dear_ex, mt);
            int32_t harm = cv_gov_dear_ex - cv_gov_off_ex;
            int waits = cv_gov_not_canvas(harm, cv_gov_dear_gpu), pacing = waits && cv_gov_pace_left(cv_gov_dear_hold);
            int dear = cv_gov_harm(harm, felt, cv_gov_dear_v, cv_gov_off_v) && harm > 4 * felt && !pacing;
            int low = !cv_gov_by25() || cv_gov_at_line(mt + cv_gov_dear_ex, cv_gov_dear_v), all = dear && low;
            cv_gov_dear = 0u; cv_gov_clear_win(); cv_gov_down_t = now;
            int cap = dear && (low || !cv_gov_over30()) && cv_gov_cap_take(now, nm_gov, cv_gov_dear_gpu);   /* x3 -> x2 is no OFF: a game of 30 takes it as before */
            if (cap) {   /* MULTCAP: x2 on the full tier before nothing at all */
                cv_gov_tier = CV_GOV_FULL; cv_gov_bound = 0u; cv_gov_meas_backoff = 0u;
                __atomic_store_n(&cv_need_cold, 1, __ATOMIC_RELEASE);
            } else if (all) {   /* over the goal: probed again after the usual pause */
                cv_gov_tier = CV_GOV_OFF; cv_gov_off_all = !cv_gov_off_us; cv_gov_bound = 2u;
                cv_gov_off_why = cv_gov_by25() ? cv_gov_at_line(mt + cv_gov_dear_ex, cv_gov_dear_v) : CV_GOV_WHY_COST;
                if (cv_gov_off_all && cv_gov_backoff < 3u) cv_gov_backoff = 3u;
            }
            else if (pacing) {
                cv_gov_before = cv_gov_dear_ex; cv_gov_before_v = cv_gov_dear_v;
                (void)cv_gov_pace_again(now, cv_gov_trial_from, cv_gov_dear_hold);
                __atomic_store_n(&cv_need_cold, 1, __ATOMIC_RELEASE);
            }
            else {
                cv_gov_tier = cv_gov_trial_from; cv_gov_bound = 1u;
                cv_gov_verdict = cv_gov_dear_ex > cv_gov_from_ex ? cv_gov_dear_ex : cv_gov_from_ex; cv_gov_verdict_x = cv_gov_from_x;
                if (cv_gov_meas_backoff < 3u) cv_gov_meas_backoff++;
                __atomic_store_n(&cv_need_cold, 1, __ATOMIC_RELEASE);
            }
            lg("CANVAS: budget governor: trial of tier %u: %u.%u fps with FG, %u.%u fps in its own window without FG: FG "
               "costs %d us, %d us faster than tier %u (felt from %d us): %s, tier %u\n", t, f / 10u, f % 10u,
               cv_gov_off10(mt) / 10u, cv_gov_off10(mt) % 10u, harm,
               cv_gov_dear_gain, cv_gov_trial_from, felt,
               cap ? "every tier costs the game's frame rate at this multiplier: x2" :
               all && cv_gov_off_us ? "every tier costs the game's frame rate: off" :
               all ? "every tier costs the game's frame rate: FG off, asked again after 2 minutes" :
               pacing ? "more than twice the canvas time: pacing, back for a fresh window of the pacer's other way" :
               dear ? "our cost, but the pairs show more than the game alone: FG stays on, back" : "not confirmed (the game got slower by itself), back", cv_gov_tier);
            if (all && waits)
                lg("CANVAS: budget governor: %s, %u + %u against %u alone (%d us longer, the canvas takes %u us of the GPU, our pacer held the game %u us)\n",
                   cv_gov_dear_hold > CV_GOV_HELD_US ? "the game is held and our pacer has no other way here" : "the game waits for its own frame behind ours",
                   (f + 5u) / 10u, (f + 5u) / 10u, (cv_gov_off10(mt) + 5u) / 10u, harm, cv_gov_dear_gpu, cv_gov_dear_hold);
            return;
        }
        cv_gov_tier = cv_gov_meas_tier;
        if (cv_gov_step_here(vb_cls, nm_gov) && mt == t_nat && cv_gov_step_late(cv_gov_before, cv_gov_before_v, cv_gov_off_ex, cv_gov_off_v, felt)) {
            __atomic_store_n(&cv_need_cold, 1, __ATOMIC_RELEASE);
            if (cv_gov_step_236()) cv_gov_step_down(now, cv_gov_before, t_nat);
            else {   /* tier 1 at once, without a second look at the full one: the trial tells whether it buys anything, and FULL is back if not */
                cv_gov_trial = 2u; cv_gov_trial_from = cv_gov_tier; cv_gov_from_ex = cv_gov_before; cv_gov_from_v = cv_gov_before_v; cv_gov_from_x = 0; cv_gov_from_xv = 0u;
                cv_gov_tier = CV_GOV_LITE; cv_gov_bound = 0u; cv_gov_meas_t = cv_gov_down_t = cv_gov_judge_t = now; cv_gov_clear_win(); cv_gov_busy_clear();
                lg("CANVAS: budget governor: the game alone is on time, our canvas costs it a whole refresh: tier 1 is tried\n");
            }
            return;
        }
        if (cv_gov_step_least(vb_cls, nm_gov) && mt == t_nat && cv_gov_step_late(cv_gov_before, cv_gov_before_v, cv_gov_off_ex, cv_gov_off_v, felt) &&
            cv_gov_step_off(now, cv_gov_before, t_nat)) return;
        {
            uint64_t gap = cv_gov_gap_next(cv_gov_gap_us, cv_gov_gap_tier == cv_gov_meas_tier);
            if (gap != cv_gov_gap_us && gap != CV_GOV_MEAS_GAP_US) {
                int quant = cv_gov_meas_tier != cv_gov_cheapest() && cv_gov_held((uint32_t)((int32_t)t_nat + cv_gov_before), vb_us, felt, cv_gov_before_v) &&
                            cv_gov_quant_first_gap(gap);   /* QUANT cuts the wait, say so */
                lg("CANVAS: budget governor: the same verdict on tier %u again: the next window without FG not before %u s%s\n",
                   cv_gov_meas_tier, (uint32_t)(cv_gov_quant_wait(gap, quant) / 1000000ull), quant ? " (on a refresh divisor)" : "");
            }
            cv_gov_gap_us = gap; cv_gov_gap_tier = cv_gov_meas_tier;
        }
        cv_gov_tier = cv_gov_meas_tier;
        cv_gov_trial = 3u; cv_gov_trial_from = cv_gov_meas_tier; cv_gov_clear_win();
        cv_gov_settle_t = cv_gov_judge_t = now + CV_GOV_SETTLE_US;
        __atomic_store_n(&cv_need_cold, 1, __ATOMIC_RELEASE);
        lg("CANVAS: budget governor: without FG %u frames: %u.%u fps (%u shown twice), with FG on tier %u before: %u.%u "
           "fps: back on tier %u for its own fresh window\n", CV_GOV_OFFW * CV_GOV_WIN,
           cv_gov_off10(mt) / 10u, cv_gov_off10(mt) % 10u, cv_gov_dbl_n(CV_GOV_OFFW),
           cv_gov_meas_tier, cv_gov_fps10(cv_gov_before, mt) / 10u, cv_gov_fps10(cv_gov_before, mt) % 10u,
           cv_gov_tier);
        return;
    }
    if ((cv_gov_trial == 3u || cv_gov_probing) && cv_gov_settle_t && now < cv_gov_settle_t + 5000000ull) {
        /* FG just came back: not judged yet; the block that holds the end of the settle is dropped too */
        if (now >= cv_gov_settle_t) cv_gov_settle_t = 0ull;
        cv_gov_nblk = 0u;
        return;
    }
    uint32_t nb = cv_gov_nblk < CV_GOV_LONG ? cv_gov_nblk : CV_GOV_LONG;
    uint64_t vm = 0u;
    int32_t ex = cv_gov_ex(nb, t_nat, &vm);
    uint32_t fps = cv_gov_fps10(ex, t_nat), nd = cv_gov_dbl_n(nb);
    if (cv_gov_tier == CV_GOV_OFF && nb >= CV_GOV_LONG) { cv_gov_nofg_us = (uint32_t)((int32_t)t_nat + ex); cv_gov_nofg_v = vm; cv_gov_nofg_t = now; }
    if (cv_gov_tier == CV_GOV_OFF && vb_cls > 60u && !cv_gov_own60_was && nb >= CV_GOV_LONG) {   /* GOVFREE: these frames are without FG */
        uint32_t own = (uint32_t)((int32_t)t_nat + ex);
        if (!cv_gov_free && own >= t60_us + t60_us / CV_GOV_FELT_DIV && own <= t30_us - t30_us / 20u) {
            cv_gov_free = 1u;
            lg("CANVAS: budget governor: %u.%u fps on tier %u: the game holds neither 60 nor 30 by itself, from here the shown frames count\n",
               fps / 10u, fps % 10u, cv_gov_tier);
            if (!cv_gov_is60) { cv_gov_is60 = 1u; cv_gov_bound = 0u; cv_gov_clear_win(); return; }
        }
        if (cv_gov_free) { cv_gov_off_ex = ex; cv_gov_off_v = vm; cv_gov_off_us = 0u; }
    }
    int freed = cv_gov_free && cv_gov_is60;   /* GOVFREE: against the last window without FG */
    uint32_t off_own = cv_gov_off_us ? cv_gov_off_us : (uint32_t)((int32_t)t_nat + cv_gov_off_ex);
    int late = freed ? !cv_gov_worth((uint32_t)((int32_t)t_nat + ex), off_own, nm_gov + 1u, vb_us) : ex >= felt;
    /* PICTURES: lx: what the lost ones are worth; shorted: to have them back would be a tenth more by itself, beyond the noise */
    uint64_t lxv = 0u;
    int32_t lx = cv_gov_pics() && !cv_gov_is60 && cv_gov_tier != CV_GOV_OFF ? cv_gov_lose(nb, t_nat, ex, &lxv) : 0;
    int shorted = lx && cv_gov_tier == CV_GOV_FULL && cv_gov_buys(ex + lx, ex, t_nat, lxv) > 0;
    if (cv_gov_probing) {   /* the probe against the tier below it: back as soon as the harm is significant */
        uint32_t up = cv_gov_tier;
        int full = up == CV_GOV_FULL && cv_gov_tenth();
        int own30 = cv_gov_trial_from == CV_GOV_OFF && nm_gov == 1u && cv_gov_by25();   /* OWN25: kept over 27 fps, or when the game alone is no faster */
        int back = own30 ? nb >= CV_GOV_OFFW && t_nat + ex > cv_gov_back_line() && cv_gov_harm(ex - cv_gov_base, felt, vm, cv_gov_base_v) :
                   (late || (full && lx && ex + lx >= felt)) && (full ? cv_gov_buys(ex + lx, cv_gov_base + cv_gov_base_x, t_nat, vm + lxv + cv_gov_base_v + cv_gov_base_xv) > 0 ||
                                   (cv_gov_low_own(ex, t_nat, vm) && cv_gov_harm(ex - cv_gov_base, felt, vm, cv_gov_base_v)) ||
                                   (cv_gov_most() && cv_gov_gives(ex, cv_gov_base, cv_gov_most_off, felt, vm + cv_gov_base_v) > 0) :
                            cv_gov_harm(ex - cv_gov_base, felt, vm, cv_gov_base_v) &&
                   !(cv_gov_trial_from == CV_GOV_OFF && cv_gov_off_us && cv_gov_worth_on((uint32_t)((int32_t)t_nat + ex), cv_gov_off_us, mult, vb_us)));
        if (!back && nb < CV_GOV_LONG) return;
        /* QUANT / TIE: late, on a refresh divisor and even with the cheaper tier below: that one */
        int even = !back && full && !own30 && late && cv_gov_held((uint32_t)((int32_t)t_nat + ex), vb_us, felt, vm) &&
                   cv_gov_tie(ex, cv_gov_base, felt, vm + cv_gov_base_v);
        if (even) back = 1;
        cv_gov_probing = 0u;
        if (back) {
            cv_gov_tier = cv_gov_trial_from; if (cv_gov_backoff < 4u) cv_gov_backoff++; cv_gov_kept_up = 4u;
            if (full) cv_gov_most_was = t_nat + ex >= cv_gov_own_line() ? (int32_t)t_nat : cv_gov_base;
            if (lx) { cv_gov_busy_guard = CV_GOV_BUSY_GUARD; cv_gov_busy_stepped = 1u; }
        }
        else {
            if (cv_gov_backoff) cv_gov_backoff--;
            cv_gov_kept_up = up;
            /* BORDER: a kept probe is a verdict like any other, nothing is asked again at once (it was, after 3 s: 1 -> 0 -> 1 -> 0 within 6 s).
               FULL stays for the pause of a verdict, a minute (longer each time it goes to and fro), unless the scene does get heavier: later
               by felt than it is now, or than felt */
            cv_gov_meas_t = cv_gov_susp_t = now;
            if (full) { cv_gov_verdict = ex > felt ? ex : felt; cv_gov_verdict_x = lx; if (cv_gov_meas_backoff < 3u) cv_gov_meas_backoff++; }
            if (cv_gov_trial_from == CV_GOV_OFF) cv_gov_gen_t = now;   /* GOVBUSY5: generation held after a busy OFF */
        }
        cv_gov_down_t = now; cv_gov_clear_win();
        if (full && (lx || cv_gov_base_x)) cv_gov_lose_say(t_nat, up, ex + lx, cv_gov_trial_from, cv_gov_base + cv_gov_base_x);
        if (back && cv_gov_tier == CV_GOV_OFF) __atomic_store_n(&cv_need_cold, 1, __ATOMIC_RELEASE);
        lg("CANVAS: budget governor: probe of tier %u: %u.%u fps (%u of %u shown twice, gpu %u us%s) against %u.%u fps on "
           "tier %u: %s, tier %u\n", up, fps / 10u, fps % 10u, nd, nb * CV_GOV_WIN, gpu_med, gpu_est,
           cv_gov_fps10(cv_gov_base, t_nat) / 10u, cv_gov_fps10(cv_gov_base, t_nat) % 10u, cv_gov_trial_from,
           even ? "even on a refresh divisor, the cheaper tier" : back ? "our cost, back" : "kept", cv_gov_tier);
        return;
    }
    if (cv_gov_trial) {   /* 3: the measured tier's own fresh window; 2: a cheaper tier after our cost */
        /* our cost is taken from 2 blocks on once it is significant there; a verdict that it fits needs the long
           window */
        uint32_t t = cv_gov_tier, kind = cv_gov_trial, next = cv_gov_cheaper(t);
        int use_before = kind == 3u && cv_gov_before < ex && !cv_gov_off_us;   /* over the goal without FG: what is late is ours */
        int32_t with = use_before ? cv_gov_before : ex, harm = with - cv_gov_off_ex;
        uint64_t with_v = use_before ? cv_gov_before_v : vm;
        int ours = cv_gov_harm(harm, felt, vm, cv_gov_off_v) &&
                   !(freed && cv_gov_worth((uint32_t)((int32_t)t_nat + with), off_own, nm_gov + 1u, vb_us));
        int32_t gain = kind == 2u ? cv_gov_from_ex - ex : 0;
        int helped = kind == 2u && cv_gov_harm(gain, felt, cv_gov_from_v, vm);
        int wait_gain = kind == 2u && next == t && gain >= felt && !helped;
        /* GOVGOAL: the cheaper tier holds the goal and no frame is shown twice: kept at once. And no OFF while the pairs still
           show a quarter more frames than the game alone: only the step to a cheaper tier is judged against the goal */
        int tenth = kind == 2u && cv_gov_tenth(), buys = tenth ? cv_gov_buys(cv_gov_from_ex + cv_gov_from_x, ex + lx, t_nat, cv_gov_from_v + cv_gov_from_xv + vm + lxv) : 0;
        int low = tenth && cv_gov_low_own(cv_gov_from_ex, t_nat, cv_gov_from_v);
        if (low && helped) buys = 1;
        else if (low && buys < 0 && !cv_gov_harm(felt - gain, 1, cv_gov_from_v, vm)) buys = 0;   /* no clear no yet */
        int gives = 0;
        if (tenth && cv_gov_most()) {
            if (!cv_gov_off_goal) cv_gov_most_off = cv_gov_off_ex;
            gives = cv_gov_gives(cv_gov_from_ex, ex, cv_gov_most_off, felt, cv_gov_from_v + vm);
            if (gives > 0) buys = 1;
            else if (buys < 0 && !gives) buys = 0;
        }
        int held = kind == 2u && cv_gov_off_us && ex < felt / 2 && !nd && nb >= CV_GOV_OFFW && (!tenth || buys > 0);
        /* PICKED: the player asked for x3 / x4. A cheaper tier is tried, but the last step is not "off" while the pairs show more
           (console 2026-12-22: 23 + 69 against 30, tier 1 no help, and FG was off for the session). MULTCAP has x2 for it */
        int pays = picked && !cv_gov_hfr60_on ? cv_gov_shows((uint32_t)((int32_t)t_nat + with), off_own, mult, vb_us) :
                   cv_gov_off_us && cv_gov_worth_on((uint32_t)((int32_t)t_nat + with), cv_gov_off_us, mult, vb_us);
        if (pays && (next == CV_GOV_OFF || next == t)) ours = 0;
        /* OFFLINE: FG goes off for a tier that is later than felt beyond the noise, not for one on that line. TENTH sends the governor back to FULL,
           so it asks more often than before, and on the line one of the answers was "off" (review 16) */
        int own30 = ours && (next == CV_GOV_OFF || next == t) && cv_gov_by25(), slow = own30 && t_nat + ex >= cv_gov_own_line();
        if (slow && nb < CV_GOV_LONG) return;   /* OWN30: OFF takes the long window */
        uint32_t why = slow ? cv_gov_at_line(t_nat + ex, vm) : 0u;
        int line = own30 ? !why :
                   ours && next == CV_GOV_OFF && cv_gov_tenth() && !cv_gov_harm(harm - felt, 1, vm, cv_gov_off_v);
        if (line) ours = 0;
        /* TENTH: a clear no ends the trial from the first block on, all else takes the long window. Where OFF is the next step, or every tier may
           be too dear, our cost goes on as before */
        if (buys > 0 && next == t) ours = 0;
        int lost = buys < 0 && (!ours || (next == t && harm <= 4 * felt));
        if (nb < CV_GOV_LONG && !held && !lost && (!(ours && nb >= CV_GOV_OFFW) || wait_gain)) return;
        cv_gov_trial = 0u;
        if (tenth && (lx || cv_gov_from_x)) cv_gov_lose_say(t_nat, t, ex + lx, cv_gov_trial_from, cv_gov_from_ex + cv_gov_from_x);
        /* PACEFIX: the period stretched while our pacer held the game half of it in the hook: the game waited for us
           on the CPU, not for our GPU work - a pacing cost. Logged, no step (a trial down goes back up: the cheaper
           tier cannot shorten it); measured again like the game's own load */
        uint32_t hold_w = 0u;
        for (uint32_t i = 0; i < nb; ++i) hold_w += cv_gov_hblk[(cv_gov_nblk - 1u - i) % CV_GOV_LONG];
        hold_w /= nb;
        /* GOVBUSY2 (RELREVIEW3 item 1): only a harm that repeated frames at the pacer can explain. Measured: 6.4-6.8 %
           of the reals shown twice (one refresh each) = 29.0 instead of 30.0 fps; against the window without FG 1.7-3.6
           ms (console L:1623 2030 us, L:2032 3551 us), the worst OURS 2 s window 26.5 fps = 4.9 ms. Bound 4 x felt
           (t_nat / 6: 5.56 ms at 30 fps = a third of the pairs one refresh longer; 2.78 ms at 60 fps = a third of the
           frames). Above it the normal "our cost" path runs as before PACEFIX */
        uint32_t canvas_us = cv_gov_full_gpu > gpu_med ? cv_gov_full_gpu : gpu_med;   /* a trial: what the tier it came from takes */
        if (ours && cv_gov_not_canvas(harm, canvas_us) && cv_gov_pace_left(hold_w)) {
            int ask = cv_gov_pace_again(now, kind == 2u ? cv_gov_trial_from : t, hold_w);
            lg("CANVAS: budget governor: %s tier %u: %u.%u fps with FG, %u.%u fps without FG: the period is %d us longer "
               "while our pacer holds the game %u us per frame and the canvas takes %u us of the GPU: pacing, not the canvas, %s: "
               "a fresh window, tier %u\n", kind == 3u ? "measured" : "trial of", t, fps / 10u, fps % 10u,
               cv_gov_off10(t_nat) / 10u, cv_gov_off10(t_nat) % 10u, harm, hold_w, canvas_us,
               ask ? "the pacer is asked for its other way" : "the pacer has just changed its way", cv_gov_tier);
            return;
        }
        if (ours && hold_w >= t_nat / 2u && harm <= 4 * felt) {
            if (kind == 2u) cv_gov_tier = cv_gov_trial_from;
            cv_gov_bound = 1u; cv_gov_verdict = ex; cv_gov_verdict_x = lx; cv_gov_down_t = now;
            if (cv_gov_meas_backoff < 3u) cv_gov_meas_backoff++;
            cv_gov_clear_win();
            lg("CANVAS: budget governor: %s tier %u: %u.%u fps with FG, %u.%u fps without FG: the period is %d us longer "
               "while our pacer holds the game %u us per frame: pacing cost, not GPU (a cheaper tier cannot shorten it): "
               "no step, tier %u\n", kind == 3u ? "measured" : "trial of", t, fps / 10u, fps % 10u,
               cv_gov_off10(t_nat) / 10u, cv_gov_off10(t_nat) % 10u, harm, hold_w,
               cv_gov_tier);
            return;
        }
        if (ours && kind == 3u && t == cv_gov_kept_up) {   /* the kept probe was our cost after all: it failed late */
            cv_gov_backoff = cv_gov_backoff + 2u > 4u ? 4u : cv_gov_backoff + 2u;
            cv_gov_kept_up = 4u;
        }
        /* GOVTRIAL: a trial of a cheaper tier (kind 2) keeps that tier only when it fits (harm < felt) or is
           measurably faster than the tier it came from (gain >= felt and >= 2 SE); if the trial did not help, go back
           to cv_gov_trial_from at once and treat the load as not ours for this episode. Against FULL it takes a tenth (TENTH) */
        /* KNOWN. A lower tier that comes out slower than FULL, beyond the noise, has measured a scene that got heavier in the meantime: such a
           trial leaves no answer behind (it did for the rest of the session) */
        int32_t most = gain + (int32_t)cv_gov_isqrt(4u * (cv_gov_from_v + vm));
        if (kind == 2u && most > 0 && cv_rate) {
            int32_t gpu = (int32_t)cv_gov_full_gpu - (int32_t)gpu_med;
            cv_gov_save[cv_gov_route_id][nm_gov & 3u] = (uint32_t)(most > gpu ? most : gpu); cv_gov_save_t = now;
        }
        /* KNOWN: our cost, and the tier below buys no tenth: it cannot take off more than FG costs at all. Not when every tier may be too dear
           (all_dear): the trial decides that. ex: the fresh window, as in the trial */
        int known = ours && kind == 3u && next != t && !cv_gov_is60 && harm <= 4 * felt && !cv_gov_low_own(ex, t_nat, vm) &&
                    cv_gov_known_no(now, ex, t_nat, ex - cv_gov_off_ex, gpu_med, lx);
        if (known) ours = 0;
        int keep = helped && !tenth;
        int fits = kind == 2u && !ours && (tenth ? buys > 0 : harm < felt || keep);
        int all_dear = kind == 2u && ours && next == t && !helped && harm > 4 * felt && !cv_gov_vpend;
        int revert = kind == 2u && !fits && !(ours && next != t) && !(ours && keep) && !all_dear;
        if (ours && (next == CV_GOV_OFF || (next == t && (kind == 3u || keep)))) {
            cv_gov_ceil = t; cv_gov_ceil_off = cv_gov_off_ex;
        } else if (kind == 2u && (fits || keep)) {
            cv_gov_ceil = cv_gov_dearer(t); cv_gov_ceil_off = cv_gov_off_ex;
        }
        if (ours && next != t) {
            if (kind == 3u || keep) { cv_gov_trial_from = t; cv_gov_from_ex = with; cv_gov_from_v = with_v; }
            if (cv_gov_tenth()) { cv_gov_from_ex = ex; cv_gov_from_v = vm; cv_gov_from_x = lx; cv_gov_from_xv = lxv; }   /* TENTH is about now: the window before can hold frames of a lighter scene */
            cv_gov_tier = next; cv_gov_bound = 0u; cv_gov_down_t = now; cv_gov_busy_clear();
            if (next != CV_GOV_OFF) { cv_gov_trial = 2u; cv_gov_judge_t = now; }
            else { cv_gov_bound = 2u; cv_gov_meas_backoff = 0u; cv_gov_off_why = why; }
        } else if (all_dear) {
            cv_gov_dear = 1u; cv_gov_dear_ex = ex; cv_gov_dear_v = vm; cv_gov_dear_gain = gain; cv_gov_dear_gpu = cv_gov_full_gpu > gpu_med ? cv_gov_full_gpu : gpu_med; cv_gov_dear_hold = hold_w;
            cv_gov_meas_tnat = t_nat;
            cv_gov_measure(now, ex, vm); cv_gov_busy_clear();
        } else if (revert) {
            cv_gov_tier = cv_gov_trial_from; cv_gov_bound = 1u;
            cv_gov_verdict = ex > cv_gov_from_ex ? ex : cv_gov_from_ex; cv_gov_verdict_x = lx > cv_gov_from_x ? lx : cv_gov_from_x;
            if (cv_gov_meas_backoff < 3u) cv_gov_meas_backoff++;
            cv_gov_down_t = now; cv_gov_busy_clear();
        } else if (ours || kind == 3u) {   /* a verdict that changes nothing: the next measurement waits longer */
            cv_gov_bound = ours ? 2u : 1u; cv_gov_verdict = ex; cv_gov_verdict_x = lx;
            if (cv_gov_meas_backoff < 3u) cv_gov_meas_backoff++;
            /* the game's own load on a cheaper tier: the dearer tier costs the player nothing more while the game is
               late by itself - the normal probe up runs while this verdict holds (review S2: a tier stepped down for
               our cost stayed on CHEAP for as long as the game was late), after the normal probe pause from now
               (RELREVIEW2 S2: a probe at once oscillated on a borderline cost) */
            cv_gov_down_t = now;
        } else {   /* the cheaper tier fits: the one above it was our cost */
            cv_gov_bound = 0u; if (!tenth) cv_gov_meas_backoff = 0u;   /* BORDER: to and fro makes the stay of FULL longer */
        }
        cv_gov_clear_win();
        if (all_dear)
            lg("CANVAS: budget governor: trial of tier %u: %u.%u fps (%u of %u shown twice) with FG, %u.%u fps without "
               "FG: FG costs %d us, %d us faster than tier %u (felt from %d us): every tier seems to cost the "
               "game's frame rate: one window without FG of its own to confirm\n", t, fps / 10u, fps % 10u, nd,
               nb * CV_GOV_WIN, cv_gov_off10(t_nat) / 10u, cv_gov_off10(t_nat) % 10u,
               harm, gain, cv_gov_trial_from, felt);
        else if (revert)
            lg("CANVAS: budget governor: trial of tier %u: %u.%u fps (%u of %u shown twice) with FG, %u.%u fps %s"
               ": FG costs %d us, %d us faster than tier %u (felt from %d us, noise %u us): %s tier %u, "
               "back, tier %u\n", t, fps / 10u, fps % 10u, nd, nb * CV_GOV_WIN,
               cv_gov_off10(t_nat) / 10u, cv_gov_off10(t_nat) % 10u, cv_gov_off_goal ? "are its pairs made for" : "without FG", harm, gain,
               cv_gov_trial_from, felt, cv_gov_isqrt(4u * (cv_gov_from_v + vm)),
               helped ? "less than a tenth more frames than" : "no faster than", cv_gov_trial_from, cv_gov_tier);
        else
            lg("CANVAS: budget governor: %s tier %u: %u.%u fps (%u of %u shown twice) with FG, %u.%u fps %s: FG costs "
               "%d us of the period (felt from %d us, noise %u us): %s, tier %u\n", kind == 3u ? "measured" : "trial of", t,
               fps / 10u, fps % 10u, nd, nb * CV_GOV_WIN, cv_gov_off10(t_nat) / 10u,
               cv_gov_off10(t_nat) % 10u, cv_gov_off_goal ? "are its pairs made for" : "without FG", harm, felt, cv_gov_isqrt(4u * (vm + cv_gov_off_v)),
               fits && gives > 0 ? "kept, it gives the game back most of what the full tier costs it" : fits && low ? "kept, on the full tier the game's own frames were under 27" : fits ? "fits" : line ? own30 ? "our cost, but the pairs show more than the game alone: FG stays on" : "on the line of what is felt: no reason for FG off" : known ? "our cost, and one tier down buys less than a tenth more frames (no step)" : pays && !ours && harm >= felt ? "kept, the pairs show a quarter more frames than the game alone" : !ours ? (cv_gov_dearer(t) != t
                        ? "the game's own load (probe one tier up after the pause)" : "the game's own load (no step)") :
               cv_gov_trial ? "our cost (one tier down, judged by its first long window)" :
               cv_gov_tier == CV_GOV_OFF ? why == CV_GOV_WHY_25 ? "our cost, the game's own fps are under 25 on the cheapest tier (off)" :
                                               why == CV_GOV_WHY_ALONE ? "our cost, the game alone shows more than the pairs of the cheapest tier (off)" : "our cost (off)" : "our cost (staying on the cheapest tier)", cv_gov_tier);
        return;
    }
    if (nb < CV_GOV_LONG) return;
    if (cv_gov_bound == 1u && ex + lx < felt / 2) {   /* the game is on time again: its verdict ends (the pause stays) */
        cv_gov_bound = 0u;
        lg("CANVAS: budget governor: on time again (%u.%u fps) on tier %u: the game's own load is over\n", fps / 10u,
           fps % 10u, cv_gov_tier);
    }
    uint64_t since = !cv_gov_meas_t ? ~0ull : now >= cv_gov_meas_t ? now - cv_gov_meas_t : 0ull;
    /* a block where our work waited >= 5 ms for the game's frame (CPU-bound) leaves the GPU spare time: the window
       cannot charge its lateness to generation */
    uint32_t slk_max = 0u;
    for (uint32_t i = 0; i < CV_GOV_LONG; ++i) if (cv_gov_slk[i] > slk_max) slk_max = cv_gov_slk[i];
    /* on the lighter tier there is nothing below to ask for: FULL again after its pause */
    int light = cv_gov_tier == cv_gov_cheapest() && cv_gov_tier != CV_GOV_FULL && !cv_gov_is60 && cv_gov_tenth();
    if ((late || shorted) && cv_gov_tier != CV_GOV_OFF && slk_max < 5000u && !light) {
        if (cv_gov_bound != 1u) cv_gov_ok_us = 0ull;
        if (cv_gov_more == 1u) return;
        cv_gov_susp_t = now;
        uint64_t pause = cv_gov_meas_backoff ? CV_GOV_HOLD_US << (cv_gov_meas_backoff - 1u) : CV_GOV_MEAS_GAP_US;
        int32_t more = ex + lx - cv_gov_verdict - cv_gov_verdict_x;   /* later than at the verdict, and fewer pictures */
        /* the 30 s between two questions are for windows without FG; lost pictures need none, FULL has the time LITE has before a probe */
        /* QUANT: a rate on a refresh divisor hides room: the next look after the shortest wait there is. Not on the cheapest tier with FG: no
           lighter tier to find there, the look only shows the window without FG sooner (test_room60 case 5: 40 fps at 120 Hz on CHEAP, a
           second window 30 s after the first) */
        int quant = cv_gov_tier != cv_gov_cheapest() && cv_gov_held((uint32_t)((int32_t)t_nat + ex), vb_us, felt, vm);
        int go = (since >= cv_gov_quant_wait(cv_gov_gap_us ? cv_gov_gap_us : CV_GOV_MEAS_GAP_US, quant && cv_gov_quant_first_gap(cv_gov_gap_us)) ||
                  (shorted && since >= CV_GOV_PROBE_US)) &&
                 (since >= cv_gov_quant_wait(pause, quant && cv_gov_quant_first_pause(cv_gov_meas_backoff)) || (cv_gov_meas_backoff && more >= felt && (uint64_t)((int64_t)more * more) >= 4u * lxv));
        /* KNOWN: nothing to ask for. Also a game that is late by less than a tenth: the lighter tier can only bring it back on time, or to what
           the game makes alone. The first window without FG stays: it tells that rate (a game of 60 with FG at 28 is 6 % late, in the wrong
           class) */
        int32_t alone = cv_gov_alone(now, ex, felt);
        int asked = (picked && !cv_gov_hfr60_on) || cv_gov_meas_t, cheap = ex - alone <= 4 * felt;
        int sane = picked && !cv_gov_hfr60_on ? cv_gov_shows((uint32_t)((int32_t)t_nat + ex), t_nat, mult, vb_us) : cheap;   /* else every tier may be too dear */
        if (go && asked && sane && cv_gov_tier == CV_GOV_FULL && !cv_gov_is60 && !cv_gov_low_own(ex, t_nat, vm) &&
            cv_gov_known_no(now, ex, t_nat, ex - alone, gpu_med, lx)) {
            if (!cv_gov_said) lg("CANVAS: budget governor: %u.%u fps on tier 0 at x%u (gpu %u us), its pairs are made for %u.%u: tier 1 would buy less than a tenth "
               "more frames, not tried\n", fps / 10u, fps % 10u, nm_gov + 1u, gpu_med, 10000000u / t_nat / 10u, 10000000u / t_nat % 10u);
            cv_gov_said = 1u;
            return;
        }
        /* DIRECT: at x2 too, once the tier below has had its trial there: whose load it is matters no more, it buys a tenth or not. The window
           without FG is for the first time and where every tier may be too dear */
        int direct = cv_gov_tenth() && !cv_gov_is60 && cheap && (cv_gov_save[cv_gov_route_id][nm_gov & 3u] || shorted);   /* a skip is our load: nothing to measure */
        if (go && ((picked && !cv_gov_hfr60_on) || direct)) {
            /* PICKED: "off" is no answer here, so a window without FG has nothing to tell: the cheaper tier shows at once whether it helps.
               It stays when it buys a tenth (TENTH) */
            uint32_t next = cv_gov_cheaper(cv_gov_tier);
            if (next == cv_gov_tier || next == CV_GOV_OFF) return;
            if (lx) {
                uint32_t p = 2u * cv_gov_fps10(ex + lx, t_nat);
                lg("CANVAS: budget governor: pictures: %u.%u a second on tier %u, the others are lost while the GPU is not through with ours\n", p / 10u, p % 10u, cv_gov_tier);
            }
            lg("CANVAS: budget governor: %u.%u fps on tier %u for %u frames at x%u (gpu %u us%s), its pairs are made for %u.%u: tier %u is tried\n",
               fps / 10u, fps % 10u, cv_gov_tier, CV_GOV_LONG * CV_GOV_WIN, nm_gov + 1u, gpu_med, gpu_est, 10000000u / t_nat / 10u,
               10000000u / t_nat % 10u, next);
            cv_gov_said = 0u;
            cv_gov_trial = 2u; cv_gov_trial_from = cv_gov_tier; cv_gov_judge_t = now;
            cv_gov_from_ex = cv_gov_ex(CV_GOV_OFFW, t_nat, &cv_gov_from_v);   /* its last half: the first one can hold frames of a lighter scene */
            cv_gov_from_xv = 0u; cv_gov_from_x = lx ? cv_gov_lose(CV_GOV_OFFW, t_nat, cv_gov_from_ex, &cv_gov_from_xv) : 0;
            if (shorted) { cv_gov_from_ex = ex; cv_gov_from_v = vm; cv_gov_from_x = lx; cv_gov_from_xv = lxv; }   /* half of it is too few to tell */
            cv_gov_off_ex = 0; cv_gov_off_v = 0u; cv_gov_off_us = 0u; cv_gov_off_goal = 1u;
            cv_gov_most_off = alone;
            cv_gov_tier = next; cv_gov_bound = 0u; cv_gov_meas_t = cv_gov_down_t = now; cv_gov_clear_win(); cv_gov_busy_clear();
            if (lx) { cv_gov_busy_guard = CV_GOV_BUSY_GUARD; cv_gov_busy_stepped = 1u; }   /* GOVBUSY5: as behind a busy step */
            return;
        }
        if (go) {
            lg("CANVAS: budget governor: %u.%u fps on tier %u for %u frames (%u shown twice, period %u us median, own %u "
               "us, gpu %u us%s)%s: one window without FG to measure whose load it is\n", fps / 10u, fps % 10u,
               cv_gov_tier, CV_GOV_LONG * CV_GOV_WIN, nd, med, t_nat, gpu_med, gpu_est,
               cv_gov_bound == 1u ? " under 'the game's own load'" : cv_gov_bound == 2u ? " under 'our cost'" : "");
            cv_gov_measure(now, ex, vm);
            return;
        }
        if (cv_gov_bound != 1u) return;   /* late by itself (measured): the probe up below still runs */
    }
    /* no suspicion for 120 s: the pause before a measurement steps back */
    if (cv_gov_meas_backoff && (!cv_gov_susp_t || now < cv_gov_susp_t || now - cv_gov_susp_t >= 120000000ull)) {
        --cv_gov_meas_backoff;
        cv_gov_susp_t = now;
    }
    /* on a cheaper tier on time, or late by itself (measured): a probe up */
    uint32_t up_t = cv_gov_dearer(cv_gov_tier);
    int own_up = cv_gov_bound == 1u &&
                 !(cv_gov_ceil < 4u && up_t <= cv_gov_ceil &&
                   cv_gov_off_ex - cv_gov_ceil_off < felt && cv_gov_ceil_off - cv_gov_off_ex < felt);
    int by_room = cv_gov_own60_was && cv_gov_room_on && cv_gov_tier != CV_GOV_OFF && !cv_gov_planned;   /* ROOM60 climbs by the room only */
    int free_up = freed && !late;   /* GOVFREE: worth it on a cheaper tier is on time; from OFF the probe tells */
    int full_up = up_t == CV_GOV_FULL && cv_gov_tenth();   /* TENTH: FULL is asked for again on time or late, it is no question of time */
    /* OFF asks again after its pause unless the game is late by itself; a game under x3 / x4 always, their goal is no rate it has to make alone.
       At 58.2 fps of 60, or at x3 behind 4 busy skips, nothing asked for the rest of the session (review 17) */
    int off_up = cv_gov_tier == CV_GOV_OFF && (ex < felt || picked);
    if ((ex < felt / 2 || own_up || free_up || full_up || off_up) && up_t != cv_gov_tier && !by_room) {
        /* the time on time counts, not an unbroken row of it: a block between the two lines adds nothing and takes nothing (console 2026-12-24:
           one window 80 us over the line after 11 of 15 s, one after 8, and the net was not asked for again). Late starts anew */
        cv_gov_ok_us += sum;
        uint64_t need = (freed ? CV_GOV_PROBE_US / 3u : CV_GOV_PROBE_US) << (full_up && cv_gov_most() ? cv_gov_most_pause(ex, felt) : cv_gov_backoff);   /* GOVFREE: its load follows the scene */
        int news = cv_gov_new && off_up && !cv_gov_route_id;   /* PROVEN. Late by itself: no question of ours, as ever */
        if (news) need = 0u;
        if (cv_gov_ok_us >= need && now >= cv_gov_down_t && now - cv_gov_down_t >= need) {
            uint32_t prev = cv_gov_tier;
            cv_gov_tier = cv_gov_dearer(prev); if (cv_gov_bound == 2u) cv_gov_bound = 0u;
            cv_gov_probing = 1u; cv_gov_trial_from = prev; cv_gov_base = ex; cv_gov_base_v = vm; cv_gov_base_x = lx; cv_gov_base_xv = lxv;
            if (prev == CV_GOV_OFF) {
                cv_gov_off_all = 0u;
                (void)cv_gov_goal_cut(ex, t_nat, goal_us, mult);   /* cv_gov_off_us for the end of the probe */
            }
            cv_gov_down_t = now; cv_gov_clear_win(); cv_gov_busy_clear();
            __atomic_store_n(&cv_lp_canvas_us, 0u, __ATOMIC_RELAXED);   /* probe up: the old tier's cost no longer applies */
            cv_gov_depth_win = cv_gov_depth_cwin = 0u;   /* GOVDEPTH2: the old tier's skips */
            if (prev == CV_GOV_OFF) cv_gov_settle_t = now + CV_GOV_SETTLE_US;
            if (prev == CV_GOV_OFF) __atomic_store_n(&cv_need_cold, 1, __ATOMIC_RELEASE);
            lg("CANVAS: budget governor: probe tier %u -> %u (%u.%u fps, pause %u s)%s\n", prev, cv_gov_tier, fps / 10u,
               fps % 10u, (uint32_t)(need / 1000000ull), news ? ": the game's vectors are proven, their passes were never judged" : "");
            if (news) cv_gov_news[cv_gov_news_n++ & 3u] = cv_gov_new;
            cv_gov_new = 0ull;
        }
    } else if (late || by_room) cv_gov_ok_us = 0ull;
}
/* PICTURES: a frame of the game without a picture of ours, by our canvas on this tier. gpu, slack: as of the last frame that had one */
static void cv_gov_lose_frame(uint32_t dt_us)
{
    if (!cv_gov_pics() || cv_gov_tier == CV_GOV_OFF || cv_gov_busy_guard || dt_us > 66667u) return;
    uint32_t last = (cv_gov_pos + CV_GOV_WIN - 1u) % CV_GOV_WIN, t0 = cv_gov_tier;
    cv_gov_lost_n++;
    cv_gov_lost = 1u;
    cv_gov_sample(sceKernelGetProcessTime(), dt_us, cv_gov_gpu[last], cv_gov_slack[last]);
    cv_gov_lost = 0u;
    cv_gov_c236_track(t0);
}
#ifndef CV_DEPTH_FG
#define CV_DEPTH_FG 0u
#endif
#if CV_DEPTH_FG
/* depth_fg (gv_zfg_target): depth_near writes the game's near depth into one of two pool buffers, the other one
   holds the previous frame's. depth_mbs runs only when the previous frame's depth passed the CPU check in
   canvas_harvest (cv_zok_seq) for the same target generation. Otherwise both passes exit at once. */
static uint32_t cv_zpar, cv_zpend_read, cv_zpend_slot, cv_zpend_gen, cv_zok_seq, cv_zok_gen, cv_zbad;
static int cv_zpend_flat, cv_zpend_look;
#define CV_DEPTH_OTHER(slot) ((slot) == CV_DEPTH_B_OFFSET ? CV_DEPTH_A_OFFSET : CV_DEPTH_B_OFFSET)
static uint32_t cv_zn_read, cv_zn_used, cv_zn_bad, cv_zlogged;
static uint64_t cv_zaddr_log;

static float cv_half(uint16_t h)
{
    uint32_t e = (h >> 10) & 31u, m = h & 1023u, sgn = (uint32_t)(h >> 15) << 31, b;
    if (e == 0) { float v = (float)m * (1.0f / 16777216.0f); return sgn ? -v : v; }
    if (e == 31) b = sgn | 0x7f800000u | (m << 13);
    else b = sgn | ((e + 112u) << 23) | (m << 13);
    float v; memcpy(&v, &b, 4); return v;
}

/* 64 cells spread over the frame: finite, in [0, 1], at least 8 non-zero and 3 distinct values.
   Sky-dominant scenes (e.g. hero large against open reversed-Z=0 sky) can miss an 8x8 grid (0..6 hits):
   when all 64 coarse samples are finite in [0, 1] but sparse, fall back to a 16x16 scan (nz >= 6, nd >= 3),
   which still rejects cleared / constant depth buffers (nd == 1) while keeping zero extra cost on normal frames. */
/* 1 depth, 0 not now (cleared, constant). *no_depth: how many of 64 cells hold depth_near's mark (raw words outside 0..1); the cells move
   over the whole picture from frame to frame. A game that only copies its depth for later passes leaves the surface it drew into
   compressed: 11 of 54 titles gave the canvas such words for depth, and the check below sees nothing wrong with them, they are 0..1
   after the clamp (evidence packs, 2026-12-24) */
static int canvas_depth_plausible(const uint8_t *buf, uint32_t *no_depth)
{
    const uint16_t *z = (const uint16_t *)buf;
    uint32_t nz = 0, nd = 0;
    static uint32_t turn;
    uint32_t marks = 0u, ox = (turn * 23u) % 59u, oy = (turn * 13u) % 33u;
    turn++;
    for (uint32_t j = 0; j < 64u; ++j) {
        const uint16_t *c = &z[(3u + oy + (j >> 3) * 33u) * 480u + 4u + ox + (j & 7u) * 59u];
        cv_np_fresh(c, 2u);
        marks += *c == 0x3C00u;
    }
    *no_depth = marks;
    uint16_t seen[3] = {0, 0, 0};
    for (uint32_t j = 0; j < 64u; ++j) {
        uint32_t x = 7u + (j & 7u) * 59u, y = 5u + (j >> 3) * 33u;
        cv_np_fresh(&z[y * 480u + x], 2u);
        uint16_t h = z[y * 480u + x];
        float v = cv_half(h);
        if (!(v >= 0.f && v <= 1.f)) return 0;
        if (v > 0.f) nz++;
        int known = 0;
        for (uint32_t i = 0; i < nd; ++i) known |= seen[i] == h;
        if (!known && nd < 3u) seen[nd++] = h;
    }
    if (nz >= 8u && nd >= 3u) return 1;
    nz = 0; nd = 0;
    for (uint32_t j = 0; j < 256u; ++j) {
        uint32_t x = 14u + (j & 15u) * 30u, y = 10u + (j >> 4) * 16u;
        cv_np_fresh(&z[y * 480u + x], 2u);
        uint16_t h = z[y * 480u + x];
        float v = cv_half(h);
        if (!(v >= 0.f && v <= 1.f)) return 0;
        if (v > 0.f) nz++;
        int known = 0;
        for (uint32_t i = 0; i < nd; ++i) known |= seen[i] == h;
        if (!known && nd < 3u) seen[nd++] = h;
    }
    return nz >= 6u && nd >= 3u;
}

/* Is c a copy of the surface a, both read in the same frame: of 1024 cells *real = those where a holds depth (no mark, not the far plane), *equal
   = those of them where c holds the same words (0 if they are fewer than three different ones) */
static void cv_depth_same(const uint8_t *a8, const uint8_t *c8, uint32_t *real, uint32_t *equal)
{
    const uint16_t *a = (const uint16_t *)a8, *c = (const uint16_t *)c8;
    uint16_t seen[3] = { 0, 0, 0 };
    uint32_t r = 0u, e = 0u, nd = 0u;
    for (uint32_t j = 0; j < 1024u; ++j) {
        uint32_t k = (4u + (j >> 5) * 8u) * 480u + 7u + (j & 31u) * 15u;
        cv_np_fresh(&a[k], 2u);
        if (a[k] <= 0x0C00u || a[k] >= 0x3BFEu) continue;   /* 2^-12 and below, the mark and what is next to it */
        r++;
        cv_np_fresh(&c[k], 2u);
        if (c[k] != a[k]) continue;
        e++;
        if (nd < 3u && a[k] != seen[0] && a[k] != seen[1]) seen[nd++] = a[k];
    }
    *real = r;
    *equal = nd < 3u ? 0u : e;
}

/* depthfix (wave5, 13.11): hysteresis of the depth drop. Before, 30 implausible frames in a row (1 s) dropped any
   target: a menu / loading / fade where the game clears its depth (CUSA13323 1504a08000 'always 1' in the menu,
   CUSA08519 120 s of loading) dropped it again and again (24 times in 60 s), and the vectors could not be checked
   meanwhile. A target generation with CV_Z_PROVEN plausible frames is the game's depth: an implausible run means the
   game does not draw 3D now; an identified target is never dropped by canvas (FG uses no depth meanwhile:
   cv_zok_seq needs the previous frame plausible). A new / seeded target still drops after CV_Z_BAD_NEW.
   Returns the run length that drops the target (gv_zfg_invalid), 0 = keep. */
#define CV_Z_BAD_NEW 30u
#define CV_Z_PROVEN 30u
#define CV_Z_STALE 90u
#define CV_Z_FRESH 30u
static uint32_t cv_zgood_gen, cv_zbad_gen = 0xffffffffu;
static uint32_t cv_zstale, cv_zfresh, cv_zstale_gen = 0xffffffffu;
static uint32_t cv_zcheck(int plausible, uint32_t gen)
{
    if (gen != cv_zbad_gen) { cv_zbad_gen = gen; cv_zbad = 0; cv_zgood_gen = 0; }   /* NP11: per target generation */
    if (plausible > 0) {
        cv_zbad = 0;
        if (cv_zgood_gen < 0xffffffffu) cv_zgood_gen++;
        return 0;
    }
    if (plausible < 0) { cv_zbad = 0; return 0; }   /* no depth at all: cv_znoise_step decides, nothing is dropped for it */
    if (cv_zgood_gen >= CV_Z_PROVEN) { cv_zbad++; return 0; }   /* identified: per-frame zuse = 0 only, never dropped */
    if (++cv_zbad < CV_Z_BAD_NEW) return 0;
    cv_zbad = 0;
    return CV_Z_BAD_NEW;
}
/* no depth at all: more than a quarter of the cells hold no depth word, on the average of about 8 frames. One frame does not tell: with a
   share near the limit half of the frames passed and half did not, for 10 s, and the picture went to and fro (1224-032227). A fifth is no
   worse for the picture than a flat depth. 1 = this frame's depth is not used; 2 = that for CV_Z_NOISE_RUN frames in a row: gv hands the
   target out flat from now on. A frame of cleared depth starts anew */
#define CV_Z_NOISE_MAX 16u
#define CV_Z_NOISE_RUN 15u
static int cv_znoise_step(int plausible, uint32_t marks, uint32_t gen)
{
    static uint32_t avg8, run, of = 0xffffffffu;
    if (gen != of || (!plausible && !marks)) { of = gen; avg8 = run = 0u; }
    avg8 += marks - avg8 / 8u;
    if (avg8 <= 8u * CV_Z_NOISE_MAX) { run = 0u; return 0; }
    if (++run < CV_Z_NOISE_RUN) return 1;
    run = 0u;
    return 2;
}
/* DEPTHFIX-b: after cv_zcheck of the same frame. +1: the proven target is implausible for CV_Z_STALE frames in a row
   (gv_zfg_stale on: the search may rescan depth while LOCKED); -1: CV_Z_FRESH plausible in a row ended it; 0 nothing.
   At most one change per CV_Z_FRESH / CV_Z_STALE frames (no flapping). */
static int cv_zstale_step(int plausible, uint32_t gen)
{
    if (gen != cv_zstale_gen) { cv_zstale_gen = gen; cv_zstale = 0; cv_zfresh = 0; }   /* gv: another generation */
    if (plausible < 0) return 0;
    if (plausible) {
        if (cv_zstale && ++cv_zfresh >= CV_Z_FRESH) { cv_zstale = 0; cv_zfresh = 0; return -1; }
        return 0;
    }
    cv_zfresh = 0;
    if (!cv_zstale && cv_zgood_gen >= CV_Z_PROVEN && cv_zbad >= CV_Z_STALE) { cv_zstale = 1; return 1; }
    return 0;
}
#endif
#ifndef CV_MV_FG
#define CV_MV_FG 0u
#endif
#if CV_MV_FG && !CV_DEPTH_FG
#error "mv_fg needs the depth_fg passes (build.py --depth-fg --mv-fg)"
#endif
#if CV_MV_FG
/* mv_fg (gv_mvfg_target): in mv mode the DCB dispatches cv_mv_order (box8 .. hud, depth_near, gmv_clear / splat /
   resolve / post / gather (screen_gather + the v2.36 HUD guard), retain): the game's vectors replace the net, LK, depth_mbs and zero_q. mv mode needs the
   velocity target, the game's depth read this frame and no failed check: gmv_resolve writes a photometric check on 64
   cells (gmv_stats), canvas_harvest compares |A(x+fA) - B(x+fB)| with |A - B| where the cells move; 15 failed frames
   in a row -> gv_mvfg_invalid (rescan), after 3 of those the title runs without vectors for the session. */
static uint32_t cv_mv_pend, cv_mv_prev, cv_mv_bad, cv_mv_logged;
#if defined(GV_HAS_SCAN)
/* gv_scan summary (gv.h): why the next drop of the velocity target happens (2 moving without evidence, 3 zero vectors;
   0 = 15 failed checks); handed to gv right before gv_mvfg_invalid(_gen), with 0x100 when the vectors go off */
static uint32_t cv_mv_why;
#define CV_MV_WHY(w) (cv_mv_why = (w))
#else
#define CV_MV_WHY(w) ((void)0)
#endif
#if CV_PC
/* pcnet vq (classic/canvas/pcnet.py): in mv mode with the net flag (gmv_flags 4th field, default on) the DCB
   dispatches cv_pc_order (box8 .. depth_near, gmv_clear / splat / resolve, pc_cell .. pc_out, pc_vcopy, retain)
   instead of cv_mv_order. The net needs A's vectors (vprev, written by pc_vcopy in either mv order: valid when the
   previous frame was mv mode with seq - 1 and the same velocity target generation, and this frame is not cold) and
   A's depth (zuse); otherwise this frame takes cv_mv_order (the gmv gather with the first three flags). */
static uint32_t cv_pc_vprev;   /* this frame: vprev holds A's vectors */
static uint32_t cv_pc_vseq, cv_pc_vgen, cv_pcn_used, cv_pcn_noa, cv_pc_logged = 2u;
#endif
static uint32_t cv_mvn_used, cv_mvn_good, cv_mvn_neutral, cv_mvn_bad, cv_mvn_sure;
static uint32_t cv_mv_gen_log;   /* velfind.h: a target of one generation may lie at another address in every frame: said once */
static uint64_t cv_mv_addr_log;
/* gvwalk round 2 (gv.h GV_HAS_TRUST): an unconfirmed velocity target runs in the shadow: the DCB is the net order
   (the middle frame from the own flow, as without vectors) and, after screen_gather and before retain_b, gmv_clear /
   splat(_w) / resolve (gmv buffers and gmv_stats are placed outside every persistent buffer; resolve's other outputs,
   corrected_flow / edge_guide4, are dead after screen_gather), so canvas_harvest still judges the decode. f4x: no
   second box8 any more: a4 / b4 live until screen_gather (graph.py), and box8's other outputs (pool8 / lum4 / static4 /
   changed8) share bytes with corrected_flow, the own flow gmv_resolve reads for gvfit (NP13: 56 of the 64 cells were
   box8's data, gvfit never decided). Moving
   frames without a single good check accumulate (a quiet frame does not reset them, a good one does); at
   GV_MV_QUIET_MAX the decode fails like 15 bad frames (wide: the next decode). pc-lite has no own flow: an unconfirmed
   target is not used there at all. Without GV_HAS_TRUST (host harnesses) everything is trusted, as before. */
#if CV_C2
#define CV_C2_SH_ZBUF_INDEX 125u    /* zero_evidence4 (259 200 B, dead in C2): depth_near scratch in C2 shadow */
#define CV_C2_SH_GUIDE_INDEX 133u   /* edge_guide4 (shares bytes with c2:key_b/key_a): V# size 0 in C2 shadow */
#endif
#if defined(GV_HAS_TRUST)
#define CV_TRUST 1
static uint32_t cv_mv_spend, cv_mv_pid, cv_mv_pgen, cv_mv_qgen, cv_mv_quiet, cv_mvn_shadow, cv_sh_count, cv_sh_ok;
static uint32_t cv_mv_sgood, cv_mv_sbad;
static uint32_t cv_mv_fb, cv_mv_fb_run, cv_mv_fb_gen = 0xffffffffu, cv_mv_id_good, cv_mv_id_bad, cv_mv_fb_bad;
/* Identified target: per-frame fallback only after K consecutive failed photometric checks (an isolated failure costs
   3 bad frames: copy of B, own-flow shadow, gmv gather). A passed/neutral check resets the run; frames without a check
   (copy/shadow, reason != 0) neither advance nor reset it. Pure; host-tested by tools/tests/test_mvfb_step.py. */
#define CV_MV_FB_K 3u
static inline uint32_t cv_mv_fb_step(uint32_t prev_bad_run, int r, uint32_t k, uint32_t *fb)
{
    uint32_t run = r < 0 ? (prev_bad_run < 0xffffu ? prev_bad_run + 1u : prev_bad_run) : 0u;
    *fb = run >= k ? 1u : 0u;
    return run;
}
/* HEARING (gv.h GV_HAS_HEAR): a target that goes by its name and has been proven, here or in an earlier start. Checks that fail do not drop it: they give the
   picture to the own flow for a while, in the shadow, where the own flow is measured too: a frame it explains no better counts for nothing, and the
   fit is fed. Back to the vectors when more than half of the last 16 checks pass (8 at least); every hearing makes the next one need twice as many
   checks, up to 8 times. Out only when the fit convicts it. A target known by an address has the old rules: the address may be stale */
static uint32_t cv_mv_hearing, cv_mv_hear, cv_mv_hold = 1u, cv_mv_hhist, cv_mv_hn, cv_mv_hgood, cv_mv_hbad, cv_mv_hsaid;   /* cv_mv_hear: the pending frame is one of it */
static void cv_mv_hear_anew(void) { cv_mv_hsaid = cv_mv_hhist = cv_mv_hn = cv_mv_hgood = cv_mv_hbad = 0u; }
static int cv_mv_hear_step(int r)   /* 1: the vectors explain the picture again */
{
    if (!r) return 0;
    if (r > 0) cv_mv_hgood++; else cv_mv_hbad++;
    if (cv_mv_hgood + cv_mv_hbad >= 720u) { cv_mv_hgood /= 2u; cv_mv_hbad /= 2u; }
    cv_mv_hhist = (cv_mv_hhist << 1 | (r > 0)) & 0xffffu;
    if (cv_mv_hn < 16u) cv_mv_hn++;
    return cv_mv_hn >= 8u && 2u * (uint32_t)__builtin_popcount(cv_mv_hhist) > cv_mv_hn;
}
/* A cold / hitch / loading-gate frame (t[60] set in canvas_build_locked) runs no check, so the run would carry over a
   scene cut: 2 fails before it + 1 after = fallback on the cut. Such a frame ends the run (cut != 0 -> 0). */
static inline uint32_t cv_mv_fb_cut(uint32_t prev_bad_run, int cut)
{
    return cut ? 0u : prev_bad_run;
}
/* LEAD: a target an earlier start of the title version has confirmed (gv_mvfg_known) makes the middle frame before its 30 good
   checks, from the second sure one on: the first fast turn of a session was the own flow's until then (console 2026-12-24, helmet
   and hero three times, 0.35 s before the trust; the checks need motion, so 30 s of standing still do not help). The first failed
   check gives the frame back to the own flow, and each time it takes twice as many sure ones to return. So do three pairs in a row
   that move without a word from the vectors (a buffer the game has stopped writing; right ones: 1 burst of 100). The trust itself,
   the drop of a wrong target and its mark in gvcache stay as they are.
   Sure: half of the difference is gone in 60 % of the moving cells. On 1749 recorded pairs, share of the ones with evidence: right
   vectors 98 %, half as long 2 (the check at .75 passes 66), twice 4, another buffer 5, y mirrored 25, zero or negated 0 */
#define CV_MV_SURE 2u
static uint32_t cv_mv_lead, cv_mv_sure, cv_mv_mute, cv_mv_need = CV_MV_SURE;
static int canvas_mv_sure(const float *st)   /* after a good canvas_mv_check */
{
    uint32_t n = 0, half = 0;
    for (uint32_t j = 0; j < 64u; ++j) {
        float m = st[4u * j + 3u], es = st[514] == 1.f ? st[512u + 4u * j + 1u] : st[4u * j + 1u];
        if (st[4u * j + 2u] < .5f || m <= .25f || m >= .75f || es < .03f) continue;
        n++; half += st[4u * j] < .5f * es;
    }
    return n >= 8u && half * 5u >= n * 3u;
}
static void cv_mv_lead_step(int r, int sure, int moving)
{
    cv_mv_mute = !r && moving ? cv_mv_mute + 1u : r ? 0u : cv_mv_mute;
    if (r < 0 || cv_mv_mute >= CV_MV_FB_K) {
        cv_mv_sure = 0u;
        if (!cv_mv_lead) return;
        cv_mv_lead = 0u; cv_mv_need *= 2u;
        lg("CANVAS: game vectors of an earlier session %s: own flow again, %u sure checks to come back\n",
           r < 0 ? "failed a check" : "are silent while the picture moves", cv_mv_need);
    } else if (sure && ++cv_mv_sure >= cv_mv_need && !cv_mv_lead) {
        cv_mv_lead = 1u;
        lg("CANVAS: game vectors of an earlier session passed %u sure checks: they make the middle frame from now, before their 30\n", cv_mv_sure);
    }
}
static uint8_t cv_sh_order[CV_BASE_COUNT + 8u];
#ifdef CV_OTABLE
static uint32_t cv_sh_lite_count, cv_sh_cheap_count;
static uint8_t cv_sh_lite_order[CV_LITE_COUNT + 8u], cv_sh_cheap_order[CV_CHEAP_COUNT + 8u];
#endif
/* the shadow order: own-flow order (FULL / LITE / CHEAP) without retain_b, then the gmv passes up to gmv_resolve
   (no box8: a4 / b4 still live, f4x; depth_near already ran in all three own-flow orders), then retain_b */
static int cv_shadow_build(void)
{
    if (cv_sh_ok) return cv_sh_ok > 0;
    cv_sh_ok = (uint32_t)-1;
    if (CV_BASE_COUNT < 2u || CV_BASE_COUNT - 1u != CV_RETAIN_PASS || cv_mv_order[0] != 0u) return 0;
    uint8_t tail[8];
    uint32_t nt = 0;
    int got = 0;
    for (uint32_t k = 0; k < CV_MV_COUNT && !got; ++k) {
        uint8_t i = cv_mv_order[k];
        if (i < CV_BASE_COUNT) continue;                         /* kept net passes: already ran */
        if (nt >= sizeof(tail)) return 0;
        tail[nt++] = i;
        got = strcmp(cv_pass[i].name, "gmv_resolve") == 0;
    }
    if (!got) return 0;
    if (CV_BASE_COUNT + nt > sizeof(cv_sh_order)) return 0;
    uint32_t n = 0;
    for (uint32_t i = 0; i + 1u < CV_BASE_COUNT; ++i) cv_sh_order[n++] = (uint8_t)i;
    for (uint32_t j = 0; j < nt; ++j) cv_sh_order[n++] = tail[j];
    cv_sh_order[n++] = (uint8_t)CV_RETAIN_PASS;
    cv_sh_count = n;
#ifdef CV_OTABLE
    if (CV_LITE_COUNT < 2u || cv_lite_order[CV_LITE_COUNT - 1u] != CV_RETAIN_PASS ||
        CV_LITE_COUNT + nt > sizeof(cv_sh_lite_order)) return 0;
    if (CV_CHEAP_COUNT < 2u || cv_cheap_order[CV_CHEAP_COUNT - 1u] != CV_RETAIN_PASS ||
        CV_CHEAP_COUNT + nt > sizeof(cv_sh_cheap_order)) return 0;
    uint32_t nl = 0, nc = 0;
    for (uint32_t k = 0; k + 1u < CV_LITE_COUNT; ++k) cv_sh_lite_order[nl++] = cv_lite_order[k];
    for (uint32_t j = 0; j < nt; ++j) cv_sh_lite_order[nl++] = tail[j];
    cv_sh_lite_order[nl++] = (uint8_t)CV_RETAIN_PASS;
    cv_sh_lite_count = nl;
    for (uint32_t k = 0; k + 1u < CV_CHEAP_COUNT; ++k) cv_sh_cheap_order[nc++] = cv_cheap_order[k];
    for (uint32_t j = 0; j < nt; ++j) cv_sh_cheap_order[nc++] = tail[j];
    cv_sh_cheap_order[nc++] = (uint8_t)CV_RETAIN_PASS;
    cv_sh_cheap_count = nc;
#endif
    cv_sh_ok = 1;
    return 1;
}
#if CV_C2
/* C2 shadow order: C2 keeps running warm on c2_r1.fp16 + pc_wb_c2; right after c2_splat (which saved qf to qfp_* while
   qf, a4 and b4 are still intact), depth_near .. gmv_resolve judge the unconfirmed game vectors into gmv_stats, and
   c2_vb restores cellstat (vB_q) from qfp_* before c2_resolve .. c2_out finish the C2 midpoint. */
static uint32_t cv_c2_sh_count, cv_c2_sh_wait, cv_c2_sh_ok;
static uint8_t cv_c2_sh_order[CV_C2_COUNT + 8u];
static int cv_c2_shadow_build(void)
{
    if (cv_c2_sh_ok) return (int)cv_c2_sh_ok > 0;
    cv_c2_sh_ok = (uint32_t)-1;
    if (CV_C2_COUNT < 4u || cv_c2_order[CV_C2_COUNT - 1u] != CV_RETAIN_PASS) return 0;
    if (CV_C2_SH_ZBUF_INDEX >= sizeof(cv_buffer) / sizeof(cv_buffer[0]) ||
        cv_buffer[CV_C2_SH_ZBUF_INDEX].bytes != CV_DEPTH_BYTES ||
        CV_C2_SH_GUIDE_INDEX >= sizeof(cv_buffer) / sizeof(cv_buffer[0]) ||
        cv_buffer[CV_C2_SH_GUIDE_INDEX].offset != CV_GUIDE_OFFSET)
        return 0;
    uint32_t splat = CV_COUNT, vb = CV_COUNT;
    for (uint32_t i = 0; i < CV_COUNT; ++i) {
        if (strcmp(cv_pass[i].name, "c2_splat") == 0) splat = i;
        else if (strcmp(cv_pass[i].name, "c2_vb") == 0) vb = i;
    }
    if (splat >= CV_COUNT || vb >= CV_COUNT) return 0;
    uint32_t n = 0, ins = 0;
    for (uint32_t k = 0; k < CV_C2_COUNT; ++k) {
        if (n >= sizeof(cv_c2_sh_order)) return 0;
        uint8_t p = cv_c2_order[k];
        if (k == CV_C2_WAIT) cv_c2_sh_wait = n;
        cv_c2_sh_order[n++] = p;
        if (p == splat && !ins) {
            int take = 0, got = 0;
            for (uint32_t m = 0; m < CV_MV_COUNT && !got; ++m) {
                uint8_t g = cv_mv_order[m];
                if (strcmp(cv_pass[g].name, "depth_near") == 0) take = 1;
                if (!take) continue;
                if (n + 2u >= sizeof(cv_c2_sh_order)) return 0;
                cv_c2_sh_order[n++] = g;
                got = strcmp(cv_pass[g].name, "gmv_resolve") == 0;
            }
            if (!got) return 0;
            cv_c2_sh_order[n++] = (uint8_t)vb;
            ins = 1;
        }
    }
    if (!ins || n > CV_COUNT) return 0;
    cv_c2_sh_count = n; cv_c2_sh_ok = 1u;
    return 1;
}
#endif
#else
#define CV_TRUST 0
#endif
#if CV_TRUST && defined(GV_HAS_CAMFIT_Z)
/* camfit depth stand-in (gv.h gv_camfit_want_z): while a camera-matrix candidate (gvcam) waits for its fit and no velocity
   target is open, a shadow frame binds the scene depth's T# in the velocity slot (CV_GTABLE + 32). gmv_resolve then
   writes per cell the own flow and the depth at its B point (gmv_stats block 1, raw x), and canvas_harvest hands only
   that to gv_camfit_z_stats. The frame is a shadow frame: the net builds the picture, the stand-in never becomes vtgt,
   no game-vector trust / wide fit / CB action sees it, and its memory is the depth's own (gv_zfg_target). */
#define CV_CFZ 1
#define CV_CFZ_GEN 0xCF2D0001u
static uint32_t cv_cfz_pend, cv_cfz_frames, cv_cfz_logged;
#else
#define CV_CFZ 0
#endif
/* The camera and the search for vectors take turns. Both are checked in the one shadow order, and an unconfirmed velocity target used
   to hold it alone: in a title without vectors the camera had to wait until every decode of every candidate had failed (CUSA05571: 150 s of
   play, and not at all in a run with 70 s of motion). A target that is not trusted after CV_CAM_WAIT frames of its own gives frames away:
   half of them (runs of 32) while the camera's matrix is being proven or checked, three quarters (runs of 192 and 64: a change of the
   source costs one real B, and every window of canvas_cam_window must see camera frames) once the camera is confirmed and builds the
   picture. A trusted target gives none. Only with cam_mv */
#if CV_CAMMV && CV_TRUST && defined(GV_HAS_CAM_LIVE)
#define CV_CAM_TURNS 1
#define CV_CAM_WAIT 120u
static uint32_t cv_cam_wait, cv_cam_turns;
#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE
#define CV_CAM_HOLD 1
static volatile uint32_t cv_cam_hold;   /* a recording of camera frames (shotseq) runs: a confirmed camera has every frame */
#endif
static int canvas_cam_turn(uint32_t seq)
{
    if (cv_cam_wait < CV_CAM_WAIT || cv_mv_lead || g_cv_lite >= 3 || !gv_cam_mv_on()) return 0;   /* a LEAD builds the picture already */
#ifdef CV_CAM_HOLD
    if (cv_cam_hold && cv_cam_conf) return 1;
#endif
    if (gv_cam_mv_live()) return cv_cam_conf ? (seq & 255u) < 192u : (seq & 63u) < 32u;
#if CV_CFZ
    if (gv_camfit_want_z()) return (seq & 63u) < 32u;   /* runs, not every second frame: the lags of the fit are compared with each other */
#endif
    return 0;
}
#else
#define CV_CAM_TURNS 0
#endif
/* gv_wide (gv.h, flag file /data/bb_probe/gv_wide): for a wide target (16_16 UNORM / SNORM / FLOAT, 1/2 .. 2 x display,
   per-axis decode) the DCB dispatches gmv_splat_w (cv_passw, code right after the main passes) where the order has
   gmv_splat, with the decode at CV_GWIDE. Its check: as the standard one, plus zero vectors on a picture that moves
   (gv_mvfg_check_wide) for 45 frames in a row drop it too, but only before the target earned 30 good checks (a fade,
   a flash or a still scene never drops a proven target); each drop moves gv to the next decode. The canvas never
   turns the vectors off for the session: gv owns the search and its end. Titles not listed: the
   code is not even copied, the order, the table and the check are the ones of 3121338. */
#if defined(GV_HAS_WIDE) && defined(CV_W_COUNT)
#define CV_WIDE 1
static uint32_t cv_mv_wide, cv_mv_wpend, cv_mv_wgen, cv_mv_wpgen, cv_mv_wgood, cv_mv_zrun, cv_mv_srun;
static uint32_t cv_passw_staged, cv_passw_flex_staged, cv_passw_warned;
#if defined(GV_HAS_FIT)
static uint32_t cv_mv_wpstrict, cv_mv_bgen = 0xffffffffu;   /* gvfit: px-scale decode pending; generation of cv_mv_bad */
#define CV_MV_PROVEN (cv_mv_wpstrict & 12u)   /* a named target proven before, or a decode the fit names: leaves that move without vectors are no word against it */
#if defined(GV_HAS_HEAR)
#define CV_MV_NAMED (cv_mv_wpend && (cv_mv_wpstrict & 16u) && (cv_mv_pid || (cv_mv_wpstrict & 4u)))   /* HEARING */
#else
#define CV_MV_NAMED 0
#endif
#define CV_MV_BACKED (cv_mv_wpstrict & 8u)    /* the fit names this decode, and says so anew with every frame of motion */
static uint32_t cv_mv_bkrun;
/* Rain, spray, a dark storm: |A - B| hardly gets smaller along the vectors, nor along the own flow, which is made of these very pixels. Such a frame
   says nothing about the vectors. 1 = that is so in the cells the check has judged (shadow frames only, there the own flow is measured) */
static int canvas_mv_own_no_better(const float *st)
{
    const int has_es = st[514] == 1.f;
    float so = 0.f, s0 = 0.f;
    uint32_t n = 0;
    for (uint32_t j = 0; j < 64u; ++j) {
        const float ev = st[4u * j], e0 = st[4u * j + 1u], mag = st[4u * j + 2u], m = st[4u * j + 3u], eo = st[512u + 4u * j];
        const float es = has_es ? st[512u + 4u * j + 1u] : e0;
        if (!(ev >= 0.f && ev <= 4.f && e0 >= 0.f && e0 <= 4.f && es >= 0.f && es <= 4.f && mag >= 0.f && mag <= 300.f && m >= 0.f && m <= 1.f && eo >= 0.f && eo <= 4.f)) return 0;
        if (mag >= .5f && m > .25f && m < .75f && es >= (has_es ? .03f : 0.f)) { so += eo; s0 += e0; n++; }
    }
    return n >= 8u && so > .75f * s0;
}
static uint32_t cv_mv_subpx, cv_mv_dmov;
#if CV_GMV_STATS_BYTES >= 3072u
/* Shadow wide decode: 1 = screen has >= 8 cells of verified multi-pixel own flow (>= 2 px, e_own <= 0.5 e0) while
   almost no cells (< 8) have |decoded_v| >= 0.5 px (e.g. 'px' / '-px' on an NDC/UV buffer); -1 = vectors reach >= 0.5 px;
   0 = quiet / uninformative frame (does not advance or reset cv_mv_subpx). */
static int canvas_mv_subpx_moving(const float *st)
{
    uint32_t vmov = 0, omov = 0;
    for (uint32_t j = 0; j < 64u; ++j) {
        float e0 = st[4u * j + 1u], mag = st[4u * j + 2u];
        float fx = st[256u + 4u * j], fy = st[256u + 4u * j + 1u];
        float eown = st[512u + 4u * j];
        if (mag >= .5f) vmov++;
        if (e0 > .02f && fx * fx + fy * fy >= 4.f && eown >= 0.f && eown <= .5f * e0) omov++;
    }
    return vmov < 8u && omov >= 8u ? 1 : (vmov >= 8u ? -1 : 0);
}
/* 1 = the raw values of the target are the same in all 64 cells (a buffer the game does not write now: a menu, a video,
   a loading screen). Every decode a * raw + b gives the same field there, so such a frame says nothing about the
   decode: it must not advance the decode walk (beta12 CUSA13323: the right decode was failed on a still screen,
   the real motion began on a wrong one). */
static int canvas_mv_raw_silent(const float *st, uint32_t kind)   /* kind: gv_mvfg_wide_strict & 96 */
{
    if (kind) {   /* integers of 16 bits (32: UNORM / UINT, 64: SNORM / SINT, and the squares of 10 bits): one step is more than the limit below, and a
                     velocity at rest lies on two of them (32767, 32768). Fewer than 8 cells away from the one value: no decode could show a motion (canvas_mv_check) */
        const float lim = kind & 64u ? 2.5f / 32767.f : 2.5f / 65535.f;
        for (uint32_t i = 0; i < 8u; ++i) {
            const float *a = st + 258 + 4u * i;
            uint32_t n = 0;
            for (uint32_t j = 0; j < 64u; ++j) n += __builtin_fabsf(st[258u + 4u * j] - a[0]) <= lim && __builtin_fabsf(st[259u + 4u * j] - a[1]) <= lim;
            if (n > 56u) return 1;
        }
        return 0;
    }
    float x0 = st[258], x1 = x0, y0 = st[259], y1 = y0;
    for (uint32_t j = 1; j < 64u; ++j) {
        float x = st[256u + 4u * j + 2u], y = st[256u + 4u * j + 3u];
        if (x < x0) x0 = x;
        if (x > x1) x1 = x;
        if (y < y0) y0 = y;
        if (y > y1) y1 = y;
    }
    return x1 - x0 <= 8e-6f && y1 - y0 <= 8e-6f;
}
#endif
#else
#define CV_MV_PROVEN 0
#define CV_MV_NAMED 0
#define CV_MV_BACKED 0
#endif
#else
#define CV_WIDE 0
#define CV_MV_PROVEN 0
#define CV_MV_NAMED 0
#define CV_MV_BACKED 0
#endif
/* 1 vectors explain the motion, 0 no evidence (still / flat / few cells), -1 they do not (or garbage) */
static int canvas_mv_check_k(const float *st, float k);
static int canvas_mv_check(const float *st) { return canvas_mv_check_k(st, .75f); }
/* k: share of surface-anchored |A - B| at x +- v/2 (es in gmv_stats block 2, floor .03) the vectors must explain */
static int canvas_mv_check_k(const float *st, float k)
{
    int has_es = st[514] == 1.f;
    float sv = 0.f, s0 = 0.f, f0 = has_es ? .03f : 0.f;
    uint32_t n = 0;
    for (uint32_t j = 0; j < 64u; ++j) {
        float ev = st[4u * j], e0 = st[4u * j + 1u], mag = st[4u * j + 2u], m = st[4u * j + 3u];
        float es = has_es ? st[512u + 4u * j + 1u] : e0;
        if (!(ev >= 0.f && ev <= 4.f && e0 >= 0.f && e0 <= 4.f && es >= 0.f && es <= 4.f &&
              mag >= 0.f && mag <= 300.f && m >= 0.f && m <= 1.f))
            return -1;
        if (mag >= .5f && m > .25f && m < .75f && es >= f0) { sv += ev; s0 += es; n++; }
    }
    if (n < 8u || s0 < .02f * (float)n) return 0;
    return sv <= k * s0 ? 1 : -1;
}
#endif
#ifndef CV_PC
#define CV_PC 0u
#endif
#if CV_PC && !defined(CV_GFLAGS2)
#error "pcnet needs the gmv runtime flags (gflags2)"
#endif
#if CV_MV_FG && defined(CV_GFLAGS2)
#ifndef VCFG_CV_USER_GATES
static volatile int g_cv_gv_on = 1;
static volatile int g_cv_hud_on = 1;
#endif
/* gmv_gather runtime flags (gflags2.x), file /data/bb_probe/gmv_flags 'cell guards hud236 [net [mask [gatherfix [subfix]]]]'
   read by the IO thread every 2 s: cell 0 bilinear flow/mask (f2596069), 1 best of the 4 cells by |A(x + fA) - B(x + fB)|,
   2 nearest cell (3 = 2: no full-resolution mode in this build); guards 1 = stationary / edge guards (protect4 ch 1-2
   when gatherfix 0, unboosted contrast-gated edge_guide4.w when gatherfix 1); hud236 1 = the v2.36 HUD guard + hud file;
   net (pcnet builds, bit 4): 1 = pcnet vq makes the middle frame in mv mode (the default, also when the 4th field is
   missing), 0 = the gather above; 5th field (bits 5-6, diagnostics): candidate mask of the net, 1 = without A0 / B0,
   2 = without WA1, 3 = both; 6th field gatherfix (bit 7 = 128): 1 = hud-file source drop, edge valid-side / both-out
   -> B(p), and contrast-gated stationary guards (0 = legacy gmv_gather bit-identical); 7th field subfix (bit 8 = 256):
   1 = generalized static-overlay source drop, transient pop-up handling, and steady core lock across all output passes
   (0 = auto10 bit-identical). No file: 1 1 1 1 0 1 1 (413).
   f2596069 exactly: 0 1 0 0; 8dcd623 (e9231a0f): 0 1 1 0. */
#if CV_PC
#define CV_GMV_FLAGS_DEFAULT (1u | 4u | 8u | 16u | 128u | 256u)
#else
#define CV_GMV_FLAGS_DEFAULT (1u | 4u | 8u | 128u | 256u)
#endif
static volatile uint32_t cv_gmv_flags = CV_GMV_FLAGS_DEFAULT;
static volatile uint32_t cv_gmv_flags_file;
static uint64_t cv_gmv_flags_t;
static uint32_t cv_gmv_flags_logged = 0xffffffffu;
#ifdef CV_F1Q
/* F1q (gflags2.y): gmv_splat / gmv_splat_w / pc_vcopy read the game vector at the nearest of depth_near's 4 depth
   samples of the quarter cell (build.py depth.f1q_sample, from the game depth T#) instead of the cell centre (2, 2).
   File /data/bb_probe/f1q, re-read with gmv_flags every 2 s: '0' off, anything else or no file on. The shaders also
   need zflags.x (depth read this frame); mv mode has it. */
static volatile uint32_t cv_f1q = 1u;
static uint32_t cv_f1q_logged = 0xffffffffu;
#endif
#if CV_PC && CV_WIDE
/* gv_wide target (cv_mv_wide) and pcnet. F4: every game-vector read of pcnet (pcnet.py _vel: pc_cell, pc_feat, pc_out,
   pc_vcopy -> vprev) decodes a gv_wide target itself as gmv_splat_w does: the display pixel maps to the target texel
   by ptable flags.z / .w = size / display (FP32 bits, 0 on a standard target, canvas_build below) and v = a * raw + b
   per axis from CV_GWIDE. So pcnet runs on gv_wide targets by default. File /data/bb_probe/pcw, re-read with gmv_flags
   every 2 s (one log line per change):
     no file / anything but '0' = pcnet on a gv_wide target too, with the decode (default since F4);
     '0' = the gw2 guard: a gv_wide frame takes cv_mv_order (the gmv gather, gmv_splat_w), A's vectors of that frame
           are not kept (cv_pc_vseq = 0), pc-lite (no gather) gives the native frame.
   Standard targets: flags.z = 0, pcnet's reads are those of before F4 bit for bit (tools/pcnet_port/wide_check.py).
   (gw2 / d092dc3 had the opposite default: no file = guard, '1' = pcnet with the raw read, without the decode.) */
#define CV_PCW 1
static volatile uint32_t cv_pcw = 1u;
static uint32_t cv_pcw_logged = 0xffffffffu, cv_pcw_glogged;
#endif

#ifdef CV_LAYER
/* pc_layer (a source may only show the layer that belongs to the place): strength in log2 units of a source's weight, the gap in depth
   (log2) it starts at, and over how much more it reaches the strength. /data/bb_probe/net_layer "<strength> [<gap> [<width> [<strength at x3
   and x4>]]]" is read every 2 s; 0 = off, the picture without it bit for bit. One number is for both */
static volatile uint32_t cv_layer_x10 = 120u | 10u << 10 | 10u << 20;     /* tenths */
static volatile uint32_t cv_layer_t_x10 = 120u;                           /* pc_t_*: the layers of every t itself */
static void cv_layer_io(void)
{
    static uint32_t said;
    float a = 12.f, g = 1.f, w = 1.f, at = 12.f;
    FILE *f = fopen("/data/bb_probe/net_layer", "r");
    if (f) {
        int got = fscanf(f, "%f %f %f %f", &a, &g, &w, &at);
        if (got < 1 || !(a >= 0.f && a <= 30.f)) a = 12.f;
        if (got < 4 || !(at >= 0.f && at <= 30.f)) at = a;
        if (!(g >= 0.f && g <= 10.f)) g = 1.f;
        if (!(w >= .1f && w <= 10.f)) w = 1.f;
        fclose(f);
    }
    uint32_t v = (uint32_t)(a * 10.f + .5f) | (uint32_t)(g * 10.f + .5f) << 10 | (uint32_t)(w * 10.f + .5f) << 20;
    uint32_t vt = (uint32_t)(at * 10.f + .5f);
    __atomic_store_n(&cv_layer_x10, v, __ATOMIC_RELEASE);
    __atomic_store_n(&cv_layer_t_x10, vt, __ATOMIC_RELEASE);
    if ((v ^ vt << 22) != said) lg("CANVAS: net layer rule (net_layer): strength %.1f at x2, %.1f at x3 / x4 (0 = off), from a gap of %.1f, over %.1f\n",
                                   (double)a, (double)at, (double)g, (double)w);
    said = v ^ vt << 22;
}
#endif

static void canvas_flags_io(void)
{
    uint64_t now = sceKernelGetProcessTime();
    if (cv_gmv_flags_t && now - cv_gmv_flags_t < 2000000u) return;
    cv_gmv_flags_t = now;
#ifdef CV_LAYER
    cv_layer_io();
#endif
    uint32_t v = CV_GMV_FLAGS_DEFAULT;
    int from_file = 0;
    FILE *f = fopen("/data/bb_probe/gmv_flags", "r");
    if (f) {
        unsigned c = 0, g = 0, h = 0, n = 1, m = 0, gf = 0, sf = 0;
        int got = fscanf(f, "%u %u %u %u %u %u %u", &c, &g, &h, &n, &m, &gf, &sf);
        if (got >= 3 && c <= 3u && g <= 1u && h <= 1u && n <= 1u && m <= 3u && gf <= 1u && sf <= 1u) {
            v = c | (g << 2) | (h << 3);
            if (CV_PC && (got == 3 || n)) v |= 16u;
            if (CV_PC && got >= 5) v |= m << 5;     /* pcnet candidate mask: 1 no A0 / B0, 2 no WA1 */
            if (got >= 6 && gf) v |= 128u;          /* gatherfix: hud-file source drop, edge valid-side / B(p), contrast-gated guards */
            if (got >= 7 && sf) v |= 256u;          /* subfix: generalized static-overlay source drop, pop-up handling, steady core lock */
            from_file = 1;
        }
        fclose(f);
    }
    __atomic_store_n(&cv_gmv_flags, v, __ATOMIC_RELEASE);
    __atomic_store_n(&cv_gmv_flags_file, (uint32_t)from_file, __ATOMIC_RELEASE);
    if (v != cv_gmv_flags_logged) {
        static const char *cells[4] = { "bilinear (f2596069)", "best of 4 cells", "nearest cell", "nearest cell (3: no full-res)" };
        lg("CANVAS: gmv flags %s: cell %u %s, guards %s, hud236 %s, gatherfix %s, subfix %s%s%s\n", from_file ? "from /data/bb_probe/gmv_flags" : "default",
           v & 3u, cells[v & 3u], (v & 4u) ? "on" : "off", (v & 8u) ? "on" : "off", (v & 128u) ? "on" : "off", (v & 256u) ? "on" : "off",
           !CV_PC ? "" : (v & 16u) ? ((v & 96u) == 0 ? ", net pcnet vq (gather unused)" : (v & 96u) == 32u ? ", net pcnet vq without A0/B0" :
                                      (v & 96u) == 64u ? ", net pcnet vq without WA1" : ", net pcnet vq without A0/B0 and WA1") : ", net off: gather",
           (v & 399u) == 4u ? " = f2596069" : (v & 399u) == 12u ? " = 8dcd623 (e9231a0f)" : "");
        cv_gmv_flags_logged = v;
    }
#ifdef CV_F1Q
    {
        uint32_t q = 1u;
        int qfile = 0;
        FILE *qf = fopen("/data/bb_probe/f1q", "r");
        if (qf) {
            char w[8] = {0};
            if (fgets(w, sizeof(w), qf)) {
                const char *c = w;
                while (*c == ' ' || *c == '\t') c++;
                if (*c == '0') q = 0u;
            }
            qfile = 1;
            fclose(qf);
        }
        __atomic_store_n(&cv_f1q, q, __ATOMIC_RELEASE);
        if (q != cv_f1q_logged) {
            lg("CANVAS: f1q %s (%s): game vector at the %s\n", q ? "on" : "off",
               qfile ? "from /data/bb_probe/f1q" : "default, no /data/bb_probe/f1q",
               q ? "nearest depth sample of the quarter cell" : "quarter cell centre (2, 2)");
            cv_f1q_logged = q;
        }
    }
#endif
#ifdef CV_PCW
    {
        uint32_t w = 1u;
        int wfile = 0;
        FILE *wf = fopen("/data/bb_probe/pcw", "r");
        if (wf) {
            char c4[8] = {0};
            if (fgets(c4, sizeof(c4), wf)) {
                const char *c = c4;
                while (*c == ' ' || *c == '\t') c++;
                if (*c == '0') w = 0u;   /* F4: '0' = the gw2 guard, anything else = pcnet with the decode */
            }
            wfile = 1;
            fclose(wf);
        }
        __atomic_store_n(&cv_pcw, w, __ATOMIC_RELEASE);
        if (w != cv_pcw_logged) {
            lg("CANVAS: pcw %s (%s): pcnet on a gv_wide target %s\n", w ? "1" : "0",
               wfile ? "from /data/bb_probe/pcw" : "default, no /data/bb_probe/pcw",
               w ? "on with the decode (pcnet reads a * raw + b at the target texel)"
                 : "off ('0': gw2 guard), gmv gather with the decode");
            cv_pcw_logged = w;
        }
    }
#endif
}
#endif
#if CV_PC
/* the net flag of /data/bb_probe/gmv_flags, read now (safe_try_activate runs before the IO thread's first read) */
static int canvas_net_on(void)
{
    cv_gmv_flags_t = 0;
    canvas_flags_io();
    return (__atomic_load_n(&cv_gmv_flags, __ATOMIC_ACQUIRE) & 16u) != 0;
}
#endif
#if CV_MV_FG
static volatile uint32_t cv_mvg_zread = 0, cv_mvg_shadow = 0, cv_mvg_mvmode = 0, cv_mvg_vtgt = 0, cv_mvg_seq = 0;
#if defined(GV_HAS_MV_GATE)
static uint64_t cv_mvg_cand_sig = 0, cv_mvg_last_sig = 0, cv_mvg_cand_t0 = 0, cv_mvg_act_t0 = 0;
static void canvas_mv_gate_reset(void)
{
    cv_mvg_cand_sig = cv_mvg_last_sig = cv_mvg_cand_t0 = cv_mvg_act_t0 = 0;
    cv_mvg_zread = cv_mvg_shadow = cv_mvg_mvmode = cv_mvg_vtgt = cv_mvg_seq = 0;
}
static const char *canvas_stop_name(uint32_t why);
/* IO thread: log MV_GATE to scan-*.txt + profile when vector checking is idle > 2 s and the idle reason changed */
static void canvas_mv_gate_io_tick(uint64_t now)
{
    if (!g_canvas_mode || !gv_mvfg_on() || g_inject_on != 8) {
        cv_mvg_cand_sig = 0;
        cv_mvg_cand_t0 = 0;
        return;
    }
    uint32_t stop_why = __atomic_load_n(&cv_stop_why, __ATOMIC_RELAXED);
    uint32_t fault = (uint32_t)__atomic_load_n(&cv_fault, __ATOMIC_ACQUIRE);
    uint32_t hib = (uint32_t)__atomic_load_n(&g_mem_hibernating, __ATOMIC_RELAXED);
    uint32_t seq = __atomic_load_n(&cv_mvg_seq, __ATOMIC_ACQUIRE);
    uint32_t zread = __atomic_load_n(&cv_mvg_zread, __ATOMIC_RELAXED);
    uint32_t shadow = __atomic_load_n(&cv_mvg_shadow, __ATOMIC_RELAXED);
    uint32_t mvmode = __atomic_load_n(&cv_mvg_mvmode, __ATOMIC_RELAXED);
    uint32_t vtgt = __atomic_load_n(&cv_mvg_vtgt, __ATOMIC_RELAXED);
    uint32_t zw = 0, zh = 0, zfmt = 0, vw = 0, vh = 0;
    int zok = 0, vok = 0;
    gv_mv_gate_diag(&zw, &zh, &zfmt, &zok, &vw, &vh, &vok);
    uint32_t reason = 0;
    const char *rname = "active";
    if (stop_why) { reason = 1u; rname = "cv_stop"; }
    else if (fault) { reason = 2u; rname = "cv_fault"; }
    else if (hib) { reason = 3u; rname = "hibernating"; }
    else if (!seq) { reason = 4u; rname = "no_canvas_frame"; }
    else if (shadow || mvmode) { reason = 0u; }
    else if (!zread) {
        int z_size_ok = zw >= 1280u && zw <= 3840u && zh >= 720u && zh <= 2160u && !(zw & 3u) && !(zh & 1u) &&
                        (zw * 9u >= zh * 16u - zh) && (zw * 9u <= zh * 16u + zh);
        if (!gv_zfg_on()) { reason = 5u; rname = "zfg_off"; }
        else if (!zok) { reason = 6u; rname = "zread=0(no_z)"; }
        else if (!z_size_ok) { reason = 7u; rname = "zread=0(z_size)"; }
        else { reason = 8u; rname = "zread=0(z_fmt_or_mem)"; }
    }
    else if (!vok) { reason = 10u; rname = "no_mv_cand"; }
    else if (!vtgt) { reason = 11u; rname = "mv_target_rejected"; }
    else if (g_cv_lite >= 3) { reason = 12u; rname = "shadow=0(pcl)"; }
    else { reason = 13u; rname = "shadow=0(no_build)"; }
    if (!reason) {
        cv_mvg_cand_sig = 0;
        cv_mvg_cand_t0 = 0;
        if (!cv_mvg_act_t0) cv_mvg_act_t0 = now;
        else if (now > cv_mvg_act_t0 && now - cv_mvg_act_t0 > 2000000ull) cv_mvg_last_sig = 0;
        return;
    }
    cv_mvg_act_t0 = 0;
    uint64_t sig = ((uint64_t)reason << 56) | ((uint64_t)(stop_why & 0xFu) << 52) | ((uint64_t)(zread & 1u) << 51) |
                   ((uint64_t)(shadow & 1u) << 50) |
                   ((uint64_t)(zw & 0x3FFFu) << 35) | ((uint64_t)(zh & 0x3FFFu) << 21) |
                   ((uint64_t)(vw & 0x3FFFu) << 7) | (uint64_t)((vh >> 4) & 0x7Fu);
    if (sig != cv_mvg_cand_sig) {
        cv_mvg_cand_sig = sig;
        cv_mvg_cand_t0 = now;
        return;
    }
    if (!cv_mvg_cand_t0 || now <= cv_mvg_cand_t0 || now - cv_mvg_cand_t0 <= 2000000ull || sig == cv_mvg_last_sig) return;
    cv_mvg_last_sig = sig;
    {
        char mb[240];
        snprintf(mb, sizeof(mb),
                 "MV_GATE: idle %.1fs reason=%s zread=%u z=%ux%u(fmt=%u,ok=%d) v=%ux%u(ok=%d) shadow=%u(lite=%d) cv_stop_why=%u(%s)",
                 (double)(now - cv_mvg_cand_t0) / 1e6, rname, zread, zw, zh, zfmt, zok, vw, vh, vok, shadow, g_cv_lite,
                 stop_why, stop_why ? canvas_stop_name(stop_why) : "running");
        lg("%s\n", mb);
#if defined(PROF_MAGIC)
        if (!slog_enabled()) prof_text(mb);
#endif
    }
}
#endif
#endif
static const uint8_t *cv_pend_order;
static uint32_t cv_pend_count = CV_COUNT, cv_pend_wait = CV_WAIT_PASS;

static int canvas_release_blocked(void)
{
    if (!g_canvas_mode) return 0;
#if CV_C2
    if (__atomic_load_n(&cv_c2_loading, __ATOMIC_SEQ_CST)) return 1;
#endif
    if (__atomic_load_n(&cv_busy, __ATOMIC_SEQ_CST)) return 1;
    uint32_t next = __atomic_load_n(&cv_next_seq, __ATOMIC_ACQUIRE);
    uint32_t seq = __atomic_load_n(&cv_pending_seq, __ATOMIC_ACQUIRE);
    int open = next ? *cv_next_label != next : seq && cv_label && *cv_label != seq;
    if (cv_two_on) __atomic_store_n(&cv_want_idle, open ? 150u : 0u, __ATOMIC_RELAXED);
    return open;
}

static void canvas_invalidate(void)
{
#if CV_C2
    cv_c2_warm = 0u;
#endif
#ifdef CV_OTABLE
    cv_own_enc_stale = cv_own_zev_stale = cv_own_pyr_seq = 0u;
#endif
    cv_dt_seen[0] = cv_dt_seen[1] = 0u;
    __atomic_store_n(&cv_need_cold, 1, __ATOMIC_RELEASE);
}

static void canvas_forget_pool(void)
{
    __atomic_store_n(&cv_initialized_pool, NULL, __ATOMIC_RELEASE);
    __atomic_store_n(&cv_lp_canvas_us, 0u, __ATOMIC_RELAXED);   /* the pool (and its tier) is gone: cost unknown */
    __atomic_store_n(&cv_last_used_c236, 0u, __ATOMIC_RELAXED);
    cv_gov_depth_last_us = cv_gov_depth_win = cv_gov_depth_cwin = 0u;   /* GOVDEPTH2: no last known cost either */
#if CV_C236
    cv_c236_release("canvas_forget_pool");   /* review canvas_live.h:2365: its FlexibleMemory goes back with the pool */
#endif
    if (!g_cv_flex) {
        cv_initialized_flex = NULL;
#if CV_WIDE
        cv_passw_flex_staged = 0u;
#endif
    }
#if CV_WIDE
    cv_passw_staged = 0u;
#if defined(GV_HAS_WIDE_POSSIBLE)
    gv_wide_code_ready(-1);
#endif
#endif
#if CV_C2
    if (!(g_cv_np_staged & CV_NP_WEIGHTS) && !(g_cv_lite && g_cv_lite < 3 && g_cv_flex && cv_initialized_flex == g_cv_flex)) {
        __atomic_store_n(&cv_c2_r1_ok, 0u, __ATOMIC_RELEASE);
        __atomic_store_n(&cv_c2_r1_need, 0u, __ATOMIC_RELEASE);
    }
#endif
    cv_gov_reset();
#ifdef CV_OTABLE
    cv_own_pend_active = cv_own_pend_tier = cv_own_logged = 0u;
#endif
#if CV_MV_FG && CV_TRUST
    cv_mv_fb = cv_mv_fb_run = cv_mv_id_good = cv_mv_id_bad = cv_mv_fb_bad = 0u;
    cv_mv_fb_gen = 0xffffffffu;
    cv_mv_hearing = 0u;
#endif
    __atomic_store_n(&cv_next_seq, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&cv_pending_seq, 0, __ATOMIC_RELEASE);
    cv_label = NULL;
    tc_again(&cv_tc);
    canvas_invalidate();
}

#if CV_C2
/* IO thread (bb_io): stream c2_r1.fp16 into the already-allocated weight region off the flip thread, and poll c2_bic.
   Until ready, C2 stays off and the normal canvas path runs on cv_weights. */
static __attribute__((unused)) void canvas_c2_io_tick(void)
{
    if (__atomic_load_n(&cv_c2_r1_need, __ATOMIC_ACQUIRE) && !(g_cv_np_staged & CV_NP_WEIGHTS)) {
        canvas_c2_init();
        if (__atomic_load_n(&cv_c2_state, __ATOMIC_ACQUIRE) <= 0) {
            __atomic_store_n(&cv_c2_r1_need, 0u, __ATOMIC_RELEASE);
            return;
        }
        if (__atomic_load_n(&g_mem_hibernating, __ATOMIC_ACQUIRE) ||
            __atomic_load_n(&cv_fault, __ATOMIC_ACQUIRE) == 1 ||
            !__atomic_load_n(&cv_initialized_pool, __ATOMIC_ACQUIRE))
            return;
        FILE *rf = fopen(CV_C2_R1_FILE, "rb");
        long fsz = -1L;
        if (rf) {
            if (fseek(rf, 0, SEEK_END) == 0) fsz = ftell(rf);
            if (fsz == (long)CV_WEIGHT_BYTES && fseek(rf, 0, SEEK_SET) != 0) fsz = -1L;
        }
        if (fsz != (long)CV_WEIGHT_BYTES) {
            if (rf) fclose(rf);
            lg("CANVAS: c2_nonvec disabled: %s missing or wrong size (%ld != %u), staying on base canvas\n",
               CV_C2_R1_FILE, fsz, CV_WEIGHT_BYTES);
            __atomic_store_n(&cv_c2_r1_ok, 0u, __ATOMIC_RELEASE);
            __atomic_store_n(&cv_c2_state, -1, __ATOMIC_RELEASE);
            __atomic_store_n(&cv_c2_r1_need, 0u, __ATOMIC_RELEASE);
            return;
        }
        __atomic_store_n(&cv_c2_loading, 1u, __ATOMIC_SEQ_CST);
        if (__atomic_load_n(&g_mem_hibernating, __ATOMIC_SEQ_CST) ||
            !__atomic_load_n(&cv_initialized_pool, __ATOMIC_SEQ_CST) ||
            !__atomic_load_n(&cv_c2_r1_need, __ATOMIC_SEQ_CST)) {
            __atomic_store_n(&cv_c2_loading, 0u, __ATOMIC_RELEASE);
            fclose(rf);
            return;
        }
        int drained = 0;
        for (uint32_t w = 0; w < 500u; ++w) {
            if (__atomic_load_n(&g_mem_hibernating, __ATOMIC_ACQUIRE) ||
                !__atomic_load_n(&cv_initialized_pool, __ATOMIC_ACQUIRE))
                break;
            if (!__atomic_load_n(&cv_busy, __ATOMIC_SEQ_CST)) {
                uint32_t ps = __atomic_load_n(&cv_pending_seq, __ATOMIC_ACQUIRE);
                if (!cv_next_open() && (!ps || !cv_label || *cv_label == ps)) { drained = 1; break; }
            }
            sceKernelUsleep(200);
        }
        if (!drained) {
            __atomic_store_n(&cv_c2_loading, 0u, __ATOMIC_RELEASE);
            fclose(rf);
            return;
        }
        uint8_t *dst = cv_ptr(CV_WEIGHT_OFFSET);
        size_t got = 0;
        int rc = canvas_c2_stream_r1(rf, dst, &got, 1);
        fclose(rf);
        if (rc < 0) {   /* hibernation requested mid-stream: yield within 16 KB and re-stage on wake */
            cv_initialized_flex = NULL;
            __atomic_store_n(&cv_initialized_pool, NULL, __ATOMIC_RELEASE);
            canvas_invalidate();
            __atomic_store_n(&cv_c2_loading, 0u, __ATOMIC_SEQ_CST);
            return;
        }
        if (rc > 0) {
            memcpy(dst + CV_PC_WB_VQ_OFFSET, pc_wb_vq, CV_PC_WB_BYTES);
            memcpy(dst + CV_PC_WB_C2_OFFSET, pc_wb_c2, CV_PC_WB_BYTES);
            CV_SFENCE();
            canvas_invalidate();
            __atomic_store_n(&cv_c2_r1_ok, 1u, __ATOMIC_RELEASE);
            __atomic_store_n(&cv_c2_r1_need, 0u, __ATOMIC_RELEASE);
            __atomic_store_n(&cv_c2_loading, 0u, __ATOMIC_RELEASE);
            lg("CANVAS: c2_nonvec weights loaded on io thread: R1 %u bytes from %s + N7 %u bytes (out=%s)\n",
               CV_WEIGHT_BYTES, CV_C2_R1_FILE, CV_PC_WB_BYTES,
               __atomic_load_n(&cv_c2_bic, __ATOMIC_ACQUIRE) ? "bicubic" : "bilinear");
        } else {
            memcpy(dst, cv_weights, CV_WEIGHT_BYTES);
#if CV_PC
            memcpy(dst + CV_PC_WB_VQ_OFFSET, pc_wb_vq, CV_PC_WB_BYTES);
#endif
            CV_SFENCE();
            canvas_invalidate();
            __atomic_store_n(&cv_c2_r1_ok, 0u, __ATOMIC_RELEASE);
            __atomic_store_n(&cv_c2_state, -1, __ATOMIC_RELEASE);
            __atomic_store_n(&cv_c2_r1_need, 0u, __ATOMIC_RELEASE);
            __atomic_store_n(&cv_c2_loading, 0u, __ATOMIC_RELEASE);
            lg("CANVAS: c2_nonvec disabled: %s short or altered read (%zu != %u), staying on base canvas\n",
               CV_C2_R1_FILE, got, CV_WEIGHT_BYTES);
        }
    }
    if (canvas_c2_active()) {
        uint64_t now = sceKernelGetProcessTime();
        if (!cv_c2_bic_t || now - cv_c2_bic_t >= 2000000u) {
            cv_c2_bic_t = now;
            uint32_t bic = canvas_c2_read_bic(cv_c2_bic_init);
            __atomic_store_n(&cv_c2_bic, bic, __ATOMIC_RELEASE);
            if (bic != cv_c2_bic_logged) {
                lg("CANVAS: c2_nonvec candidate fetch: %s\n", bic ? "bicubic" : "bilinear");
                cv_c2_bic_logged = bic;
            }
        }
    }
}
#endif

static void canvas_close(void)
{
    if (!cv_ctl || canvas_release_blocked()) return;
    canvas_forget_pool();
    size_t bytes = CV_CTL_BYTES;
    void *ctl = cv_ctl;
    free_dm_block(&ctl, &cv_ctl_phys, &bytes, "canvas control");
    cv_ctl = NULL;
}

static const char *canvas_stop_name(uint32_t why)
{
    return why == 1u ? "scanout format or size changed" : why == 2u ? "scanout pitch changed" : "canvas pool not ready";
}

/* one log line per stop episode, again at most every 30 s while it lasts (submit thread) */
static void canvas_stop_note(uint32_t why, uint32_t pitch)
{
    uint64_t now = sceKernelGetProcessTime();
    if (why != cv_stop_why) { cv_stop_n = 0; cv_stop_seq = cv_last_seq + 1u; }
    cv_stop_n++;
    if (why != cv_stop_why || now - cv_stop_t >= 30000000u) {
        lg("CANVAS: native frames since seq %u: %s (scanout %ux%u dfmt %u fmt 0x%x pitch %u neo %d; the canvas needs "
           "1920x1080 dfmt 10, or dfmt 9 fmt 0x88000000 with canvas_10bit), %u frames so far\n", cv_stop_seq,
           canvas_stop_name(why), (unsigned)g_bw, (unsigned)g_bh, (unsigned)g_t_dfmt, (unsigned)g_cv_scanout_fmt, pitch,
           (int)g_is_neo, cv_stop_n);
        cv_stop_why = why;
        cv_stop_t = now;
    }
}

/* submit failure (cv_fault 2): after 2 / 4 / 8 s run again if the failed canvas frame finished on the GPU (its label
   arrived: nothing of ours is left in the ring), else native for the session */
static void canvas_retry_check(void)
{
    if (sceKernelGetProcessTime() - cv_fault_t < (2000000ull << cv_retries)) return;
    uint32_t ps = cv_next_seq ? cv_next_seq : cv_pending_seq;   /* the last one sent */
    if (!ps || (cv_next_seq ? !cv_next_open() : cv_label && *cv_label == ps)) {
        int two = 2;
        if (!__atomic_compare_exchange_n(&cv_fault, &two, 0, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) return;   // 1 meanwhile: an own pool is going back
        cv_retries++;
        canvas_invalidate();
        lg("CANVAS: retry %u/%u after the submit failure (the failed canvas frame finished on the GPU)\n", cv_retries,
           CV_RETRY_MAX);
    } else {
        __atomic_store_n(&cv_fault, 1, __ATOMIC_RELEASE);
        lg("CANVAS: no retry after the submit failure (the failed canvas frame seq %u never finished on the GPU): native "
           "only for this session\n", ps);
    }
}

/* the control block (descriptor tables, DCBs, labels): DirectMemory only, allocated with the pool at frame 120 */
#if CV_CAMMV
/* CAMNET-b Z3: a drop from confirmed back to the shadow; the CV_CAM_MAX_DROPS-th turns cam_mv off for the session */
static void canvas_cam_dropped(void)
{
    if (++cv_cam_drops >= CV_CAM_MAX_DROPS && cv_cam_state > 0) {
        cv_cam_state = -1;
        lg("CANVAS: cam_mv dropped %u times: off for this session (own flow)\n", cv_cam_drops);
    }
}

static int canvas_cam_ready(void)
{
    if (cv_cam_state) return cv_cam_state > 0;
    cv_cam_state = -1;
    if (!g_xcam_off) { lg("CANVAS: cam_mv: xcam8 not placed: off\n"); return 0; }
    size_t fa = 0;
    if (((int32_t (*)(size_t *))(void *)sceKernelAvailableFlexibleMemorySize)(&fa) != 0 || fa < CV_CAM_BYTES + (16u << 20)) {
        lg("CANVAS: cam_mv: FlexibleMemory free 0x%zx < 0x%x + 16 MB kept for the game: off\n", fa, CV_CAM_BYTES);
        return 0;
    }
    cv_cam_buf = alloc_flex_gpu(CV_CAM_BYTES, 0x10000u);
    if (!cv_cam_buf) { lg("CANVAS: cam_mv: FlexibleMemory map failed: off\n"); return 0; }
    memset(cv_cam_buf, 0, CV_CAM_BYTES);
    cv_cam_state = 1;
    lg("CANVAS: cam_mv ready: 480x270 camera vector target %p (0x%x bytes FlexibleMemory, 0 DirectMemory)\n", cv_cam_buf,
       CV_CAM_BYTES);
    return 1;
}

/* harvest of a camera frame: r = canvas_mv_check (1 good, 0 no evidence, -1 bad); the camera's own trust, never the
   game-vector state (gv_mvfg_*) */
/* CAMNET-b Z1 / F1: frozen camera vectors (a stale CB at an old address: the matrix bytes never change, H = I, v = 0)
   while the camera really pans. Only on a shadow frame (the net's own flow is in gmv_stats block 1) and only when gv
   says the matrix bytes were identical for CV_CAM_STATIC_N captures: every check cell |v| < 0.5 px, and the own flow
   of the changing cells (zero-motion error > .03, >= 24 of 64) is one coherent global motion: median |own| >= 2 px
   and the resultant of their unit vectors >= 0.8. Grass / water under a still camera changes too, but its own flow
   is small or points every way: not frozen (review F1). */
#define CV_CAM_STATIC_N 8u
static float cv_sqrtf(float x)   /* no libm in the plugin: bit-hack start + 4 Newton steps (rel. error < 1e-6) */
{
    if (!(x > 0.f)) return 0.f;
    union { float f; uint32_t u; } v = { x };
    v.u = 0x1fbd1df5u + (v.u >> 1);
    float r = v.f;
    for (int k = 0; k < 4; ++k) r = .5f * (r + x / r);
    return r;
}
static uint32_t cv_cam_away;   /* the last loss of the confirmation was for want of camera frames */
static int canvas_cam_frozen(const float *st)
{
    float mags[64], ux = 0.f, uy = 0.f;
    uint32_t moving = 0;
    for (uint32_t j = 0; j < 64u; ++j) {
        float e0 = st[4u * j + 1u], mag = st[4u * j + 2u];
        if (!(mag >= 0.f && mag < .5f)) return 0;
        if (!(e0 > .03f)) continue;
        float ox = st[256u + 4u * j], oy = st[256u + 4u * j + 1u];
        float n2 = ox * ox + oy * oy;
        if (!(n2 >= 0.f && n2 < 1e8f)) continue;
        float n = n2 > 0.f ? cv_sqrtf(n2) : 0.f;
        mags[moving++] = n;
        if (n > 0.f) { ux += ox / n; uy += oy / n; }
    }
    if (moving < 24u) return 0;
    for (uint32_t a = 1; a < moving; ++a)   /* insertion sort, 64 at most */
        for (uint32_t b = a; b > 0 && mags[b] < mags[b - 1u]; --b) { float t = mags[b]; mags[b] = mags[b - 1u]; mags[b - 1u] = t; }
    float med = mags[moving / 2u];
    float res = cv_sqrtf(ux * ux + uy * uy) / (float)moving;
    return med >= 2.f && res >= .8f;
}

static void canvas_cam_judge(int r)
{
    if (r > 0) {
        cv_cam_good++; cv_cam_wgood++; cv_cam_run = 0;
        /* a drop is forgiven after a while of good work: the count is there for a camera that is wrong, not for a long session (CUSA00411, session 344:
           2 drops in 8 minutes with 14695 of 14935 frames used; the 5th turns cam_mv off until the next start) */
        if (cv_cam_conf && cv_cam_drops && cv_cam_good % CV_CAM_FORGIVE == 0u) cv_cam_drops--;
    }
    else if (r < 0) { cv_cam_bad++; cv_cam_wbad++; cv_cam_run++; }
    else { cv_cam_neutral++; cv_cam_wneutral++; }
    uint32_t was = cv_cam_conf;
    if (!cv_cam_conf) {
        /* CAMNET-b Z3: each drop doubles the good checks a new confirmation needs (30, 60, 120, 240) */
        uint32_t need = CV_CAM_CONF << (cv_cam_drops < 3u ? cv_cam_drops : 3u);
        /* it was away (a film, a menu, a load), not wrong: a short look is enough. CUSA00411, session 344: after every film up to 240 good checks and
           minutes without the camera, 80 % of the frames in place of 98 */
        if (cv_cam_away && need > CV_CAM_BACK) need = CV_CAM_BACK;
        if (cv_cam_good >= need && cv_cam_good >= cv_cam_bad) cv_cam_conf = 1;
    } else if (cv_cam_run >= 15u) {
        cv_cam_conf = 0;
    }
    if (cv_cam_run >= 15u) cv_cam_away = 0u;   /* back, and wrong: the long way again */
    if (was != cv_cam_conf) {
        cv_cam_away = 0u;
        lg("CANVAS: cam_mv camera vectors %s (check good %u, no evidence %u, bad %u%s)\n",
           cv_cam_conf ? "CONFIRMED: used for the generated frame" : "dropped back to the shadow", cv_cam_good, cv_cam_neutral,
           cv_cam_bad, cv_cam_run >= 15u ? ", 15 bad in a row" : "");
        cv_cam_good = cv_cam_bad = cv_cam_neutral = cv_cam_run = 0;
        gv_cam_mv_confirm((int)cv_cam_conf);
        if (!cv_cam_conf) canvas_cam_dropped();
    }
}

/* window end (CV_WINDOW frames): a confirmed camera with more bad than good checks in the window (and at least
   CV_CAM_WBAD_MIN bad) goes back to the shadow;
   CAMNET-b Z3: a confirmed camera that gave no camera frame in the whole window (the follow died, no capture, no
   depth) is no longer confirmed either: gv must not hold LOCKED on it */
static void canvas_cam_window(int frames)
{
    /* a figure that fills the picture makes a window of bad checks out of a right camera (CUSA05571: a fight, 5 good < 8 bad after 500 good ones,
       and 0 < 3; then 60 good checks without it). A camera that is wrong now has the next window as well, or 15 bad in a row before that */
    static uint32_t lost;
    int bad = cv_cam_wbad > cv_cam_wgood && cv_cam_wbad >= CV_CAM_WBAD_MIN;
    if (!cv_cam_conf || cv_cam_wgood > cv_cam_wbad) lost = 0u;
    if (cv_cam_conf && frames && bad && cv_cam_good >= CV_CAM_OLD && !lost++) bad = 0;
    if (cv_cam_conf && (!frames || bad)) {
        lost = 0u;
        cv_cam_conf = 0;
        if (frames)
            lg("CANVAS: cam_mv camera vectors dropped back to the shadow (window good %u < bad %u)\n", cv_cam_wgood, cv_cam_wbad);
        else
            lg("CANVAS: cam_mv no camera frame in a whole window: the camera is no longer confirmed\n");
        cv_cam_good = cv_cam_bad = cv_cam_neutral = cv_cam_run = 0;
        gv_cam_mv_confirm(0);
        cv_cam_away = !frames;
        if (frames) canvas_cam_dropped();
    }
    cv_cam_wgood = cv_cam_wbad = cv_cam_wneutral = 0;
}
#endif

#if CV_EGOMO
static void canvas_ego_dropped(void)
{
    if (++cv_ego_drops >= CV_EGO_MAX_DROPS && cv_ego_state > 0) {
        cv_ego_state = -1;
        lg("CANVAS: egomo dropped %u times: off for this session (own flow)\n", cv_ego_drops);
    }
}

static int canvas_ego_ready(void)
{
    if (cv_ego_state) return cv_ego_state > 0;
    cv_ego_state = -1;
    size_t fa = 0;
    if (((int32_t (*)(size_t *))(void *)sceKernelAvailableFlexibleMemorySize)(&fa) != 0 || fa < CV_EGO_BUF_BYTES + (16u << 20)) {
        lg("CANVAS: egomo: FlexibleMemory free 0x%zx < 0x%x + 16 MB kept for the game: off\n", fa, CV_EGO_BUF_BYTES);
        return 0;
    }
    cv_ego_buf = alloc_flex_gpu(CV_EGO_BUF_BYTES, 0x10000u);
    if (!cv_ego_buf) { lg("CANVAS: egomo: FlexibleMemory map failed: off\n"); return 0; }
    memset(cv_ego_buf, 0, CV_EGO_BUF_BYTES);
    static const struct { const uint32_t *code; uint32_t bytes; } sh[5] = {
        { egomo_pyr_code,   (uint32_t)sizeof(egomo_pyr_code)   },
        { egomo_bm_code,    (uint32_t)sizeof(egomo_bm_code)    },
        { egomo_solve_code, (uint32_t)sizeof(egomo_solve_code) },
        { egomo_vec_code,   (uint32_t)sizeof(egomo_vec_code)   },
        { egomo_ref_code,   (uint32_t)sizeof(egomo_ref_code)   },
    };
    uint32_t off = CV_EGO_CODE_OFF;
    for (uint32_t i = 0; i < 5u; ++i) {
        off = (off + 255u) & ~255u;
        if (off + sh[i].bytes > CV_EGO_BUF_BYTES) {
            lg("CANVAS: egomo: shader slice overflow: off\n");
            return 0;
        }
        cv_ego_off[i] = off;
        memcpy((uint8_t *)cv_ego_buf + off, sh[i].code, sh[i].bytes);
        off += sh[i].bytes;
    }
    CV_SFENCE();
    cv_ego_state = 1;
    lg("CANVAS: egomo ready: 480x270 ego-motion arena %p (0x%x bytes FlexibleMemory, code 0x%x B, 0 DirectMemory)\n",
       cv_ego_buf, CV_EGO_BUF_BYTES, off - CV_EGO_CODE_OFF);
    return 1;
}

static void canvas_ego_clear_targets(void)
{
    if (!cv_ego_buf) return;
    memset(cv_ego_buf, 0, CV_EGO_VEC_BYTES);                           /* +0x000000 480x270 ego_vec_out */
    memset((uint8_t *)cv_ego_buf + 0x080000u, 0, CV_EGO_VEC_BYTES);    /* +0x080000 480x270 ego_vec_raw (flex fallback) */
    memset((uint8_t *)cv_ego_buf + 0x168000u, 0, 0x2800u);             /* +0x168000 ego_pose + 10 KB scratch (still flags) */
    CV_SFENCE();
}

static void canvas_ego_judge(int r)
{
    if (r > 0) { cv_ego_good++; cv_ego_wgood++; cv_ego_run = 0; }
    else if (r < 0) { cv_ego_bad++; cv_ego_wbad++; cv_ego_run++; }
    else { cv_ego_neutral++; cv_ego_wneutral++; }
    uint32_t was = cv_ego_conf;
    if (!cv_ego_conf) {
        uint32_t need = CV_EGO_CONF << (cv_ego_drops < 3u ? cv_ego_drops : 3u);
        if (cv_ego_good >= need) {
            if (cv_ego_bad * 4u <= cv_ego_good) {   /* bad / (good + bad) <= 20% */
                cv_ego_conf = 1;
                cv_ego_conf_seq = cv_pending_seq + 1u;
            } else {
                lg("CANVAS: egomo shadow window rejected (good %u, bad %u > 20%%): staying in shadow\n",
                   cv_ego_good, cv_ego_bad);
                cv_ego_good = cv_ego_bad = cv_ego_neutral = cv_ego_run = 0;
            }
        }
    } else if (cv_ego_run >= 15u) {
        cv_ego_conf = 0;
    }
    if (was != cv_ego_conf) {
        lg("CANVAS: egomo vectors %s (check good %u, no evidence %u, bad %u%s)\n",
           cv_ego_conf ? "CONFIRMED (bad <= 20%): used for the generated frame" : "dropped back to the shadow",
           cv_ego_good, cv_ego_neutral, cv_ego_bad, cv_ego_run >= 15u ? ", 15 bad in a row" : "");
        cv_ego_good = cv_ego_bad = cv_ego_neutral = cv_ego_run = 0;
        cv_ego_sh_armed = 0u;
        gv_egomo_confirm((int)cv_ego_conf);
        if (!cv_ego_conf) canvas_ego_dropped();
    }
}

static void canvas_ego_window(int frames)
{
    if (cv_ego_conf && (!frames || cv_ego_wbad * 4u > cv_ego_wgood)) {
        cv_ego_conf = 0;
        if (frames)
            lg("CANVAS: egomo vectors dropped back to the shadow (window good %u, bad %u > 20%%)\n", cv_ego_wgood, cv_ego_wbad);
        else
            lg("CANVAS: egomo no frame in a whole window: no longer confirmed\n");
        cv_ego_good = cv_ego_bad = cv_ego_neutral = cv_ego_run = 0;
        cv_ego_sh_armed = 0u;
        gv_egomo_confirm(0);
        if (frames) canvas_ego_dropped();
    }
    cv_ego_wgood = cv_ego_wbad = cv_ego_wneutral = 0;
}
#endif

/* np_slim (main.c np_slim_note sets it to np_slim_ctl_flex): the control block in FlexibleMemory first, game
   DirectMemory when that fails or returns 0 (no netpool layout, or FlexibleMemory short: np_slim_own_in_flex);
   0 = no flag, the block stays in game DirectMemory as before */
static void *(*cv_ctl_flex_fn)(size_t sz, size_t align) = 0;
static void canvas_ctl_flex(void)
{
    if (cv_ctl || !cv_ctl_flex_fn) return;
    cv_ctl = (uint8_t *)cv_ctl_flex_fn(CV_CTL_BYTES, 0x10000u);
    if (!cv_ctl) return;
    cv_ctl_phys = -1L;
    memset(cv_ctl, 0, CV_CTL_BYTES);
}

static int canvas_ctl_alloc(void)
{
    canvas_ctl_flex();
    if (!cv_ctl) {
        g_dm_no_flex = 1;
        cv_ctl = alloc_dm_range(0, (long)sceKernelGetDirectMemorySize(), CV_CTL_BYTES, 0x10000u, 0, &cv_ctl_phys);
        g_dm_no_flex = 0;
        if (cv_ctl) memset(cv_ctl, 0, CV_CTL_BYTES);
    }
    return cv_ctl != NULL;
}

static int canvas_setup(void)
{
    if (__atomic_load_n(&cv_fault, __ATOMIC_RELAXED) == 2) canvas_retry_check();
    if (__atomic_load_n(&cv_fault, __ATOMIC_RELAXED)) return 0;
    if (!g_work || g_work != g_pre_work || g_pre_work_sz != cv_pool_need() || (g_cv_lite && g_cv_lite < 3 && !g_cv_flex)) {
        canvas_stop_note(3u, 0);
        return 0;
    }
#ifndef CV_PRE_BUDGET_BYTES
#define CV_PRE_BUDGET_BYTES() (g_pre_size)
#endif
    size_t one_pre = CV_PRE_BUDGET_BYTES();
    size_t pool_dm = (g_cv_np & CV_NP_SCRATCH) ? g_cv_hist_sz : cv_pool_need();
    if (one_pre + g_gpu_sz + pool_dm + CV_CTL_BYTES > CV_LIMIT) {
        lg("CANVAS: allocation exceeds budget (one=%zu pool_dm=%zu gpu=%u ctl=%u > %u), native only\n",
           one_pre, pool_dm, g_gpu_sz, CV_CTL_BYTES, CV_LIMIT);
        __atomic_store_n(&cv_fault, 1, __ATOMIC_RELEASE);
        return 0;
    }
    canvas_ctl_flex();
    if (!cv_ctl) {
        g_dm_no_flex = 1;   /* DirectMemory only */
        cv_ctl = alloc_dm_range(0, (long)sceKernelGetDirectMemorySize(), CV_CTL_BYTES, 0x10000u, 0, &cv_ctl_phys);
        g_dm_no_flex = 0;
        if (!cv_ctl) {
            lg("CANVAS: no descriptor memory, native only\n");
            __atomic_store_n(&cv_fault, 1, __ATOMIC_RELEASE);
            return 0;
        }
        memset(cv_ctl, 0, CV_CTL_BYTES);
    }
    if (__atomic_load_n(&cv_initialized_pool, __ATOMIC_ACQUIRE) != g_work) {
        int flex_kept = g_cv_lite && g_cv_lite < 3 && g_cv_flex && cv_initialized_flex == g_cv_flex;
        /* netpool: weights / code in the pool were written once by the netpool thread and stay there;
           lite: weights / code in g_cv_flex survive DirectMemory hibernation without a disk re-read */
        if (g_cv_lite < 3 && !(g_cv_np_staged & CV_NP_WEIGHTS) && !flex_kept)
            canvas_stage_base_weights(cv_ptr(CV_WEIGHT_OFFSET));   /* pc-lite: no RIFE pass; R1 loads on bb_io */
        if (!(g_cv_np_staged & CV_NP_CODE) && !flex_kept) {
        for (uint32_t i = 0; i < CV_COUNT; ++i) {
            memcpy(cv_ptr(CV_CODE_OFFSET) + cv_pass[i].offset, cv_pass[i].code, cv_pass[i].bytes);
        }
        if (g_cv_lite)   /* the 720p passes: only the FlexibleMemory code block (or the pc-lite pool) has room for them */
            for (uint32_t i = 0; i < CV_720_COUNT; ++i)
                memcpy(cv_ptr(CV_CODE_OFFSET) + cv_pass720[i].offset, cv_pass720[i].code, cv_pass720[i].bytes);
        if (g_cv_lite >= 3) {   /* the Y + CoCg history variants (after the 720p code) */
            for (uint32_t i = 0; i < CV_HY_COUNT; ++i)
                memcpy(cv_ptr(CV_CODE_OFFSET) + cv_passy[i].offset, cv_passy[i].code, cv_passy[i].bytes);
#if CV_PC
            memcpy(cv_ptr(CV_CODE_OFFSET) + CV_PC_WB_PCL_OFFSET, pc_wb_vq, CV_PC_WB_BYTES);
#endif
        }
#if CV_WIDE
        uint32_t wst = 0u;
        if (gv_wide_on()
#if defined(GV_HAS_WIDE_POSSIBLE)
            || gv_wide_possible()   /* pinned mv_fg: stage gmv_splat_w upfront in case pin falls back to gv_wide */
#endif
#if CV_CAMMV
            || gv_cam_mv_on()   /* cam_mv: the camera target is read by gmv_splat_w */
#endif
#if CV_EGOMO
            || gv_egomo_on()    /* egomo: the 480x270 ego-motion target is read by gmv_splat_w */
#endif
            ) {   /* gmv_splat_w: right after the main code, inside its 64 KB rounding (every layout) */
            for (uint32_t i = 0; i < CV_W_COUNT; ++i)
                memcpy(cv_ptr(CV_CODE_OFFSET) + cv_passw[i].offset, cv_passw[i].code, cv_passw[i].bytes);
            wst = 1u;
        }
        cv_passw_staged = wst;
        if (g_cv_lite && g_cv_lite < 3) cv_passw_flex_staged = wst;
#endif
        }
#if CV_WIDE
        else {
            cv_passw_staged = (g_cv_np_staged & CV_NP_CODE) ? 1u : cv_passw_flex_staged;
        }
        cv_passw_warned = 0u;
#if defined(GV_HAS_WIDE_POSSIBLE)
        gv_wide_code_ready((int)cv_passw_staged);
#endif
#endif
        if (g_cv_720 && !g_cv_lite)   /* np720 (main.c canvas_np_choose): the full layout's code group (in the pool or
                                         not) gets the 720p passes after the main code; the group has room for them */
            for (uint32_t i = 0; i < CV_720_COUNT; ++i) {
                memcpy(cv_ptr(CV_CODE_OFFSET) + cv_pass720[i].offset, cv_pass720[i].code, cv_pass720[i].bytes);
                if (g_cv_np & CV_NP_CODE)   /* the code group in the non-coherent pool view: write the lines back */
                    cv_np_writeback(cv_ptr(CV_CODE_OFFSET) + cv_pass720[i].offset, cv_pass720[i].bytes);
            }
        if (g_cv_lite && g_cv_lite < 3) cv_initialized_flex = g_cv_flex;
        CV_SFENCE();
        __atomic_store_n(&cv_initialized_pool, g_work, __ATOMIC_RELEASE);
        canvas_invalidate();
        lg("CANVAS: live 1080p midpoint, %u passes, direct=%zu bytes (pool %u, scanout %zu [1x=%zu], control %u, base %u)\n",
           CV_COUNT, one_pre + g_gpu_sz + pool_dm + CV_CTL_BYTES, (unsigned)pool_dm,
           g_pre_size, one_pre, CV_CTL_BYTES, g_gpu_sz);
        if (g_cv_lite >= 3)
            lg("CANVAS: pc-lite pool (%s): the net order only (game vectors), DirectMemory pool %zu (scratch %u, depth, code, "
               "history %u) instead of %u + FlexibleMemory, no frame without the game's vectors, scanout %s\n",
               g_cv_lite == 3 ? "frame A as Y 1080p + CoCg 540p" : "no history: A from the game's previous buffer on its 2/3/4-buffer ring",
               cv_pool_need(), CV_PCL_SCRATCH_BYTES, g_cv_lite == 3 ? CV_PCL_HIST_BYTES : 0u, CV_POOL_BYTES,
               g_cv_720 ? "1280x720 (canvas_720 flag)" : "1080p");
        else if (g_cv_lite)
            lg("CANVAS: lite pool (%s): weights + code in FlexibleMemory %p (%u bytes), DirectMemory pool %zu instead of %u, scanout %s\n",
               g_cv_lite == 1 ? "1080p history kept" : "no history: A from the game's previous buffer on its 2/3/4-buffer ring",
               g_cv_flex, CV_LITE_FLEX_BYTES, cv_pool_need(), CV_POOL_BYTES, g_cv_720 ? "1280x720 (canvas_720 flag)" : "1080p");
        if (g_cv_np)
            lg("CANVAS: netpool layout: groups 0x%02x in the external pool (scratch %s, weights %s, history %s, code %s, depth %s), "
               "written by the netpool thread 0x%02x; game DirectMemory for the canvas pool %zu bytes%s\n", g_cv_np,
               (g_cv_np & CV_NP_SCRATCH) ? "pool" : "game", (g_cv_np & CV_NP_WEIGHTS) ? "pool" : "game",
               (g_cv_np & CV_NP_HISTORY) ? "pool" : "game", (g_cv_np & CV_NP_CODE) ? "pool" : "game",
               (g_cv_np & CV_NP_DEPTH) ? "pool" : "game", g_cv_np_staged,
               (g_np_work ? (size_t)0 : cv_pool_need()) + g_cv_hist_sz, g_cv_lite ? " + the lite FlexibleMemory block" : "");
        if (CV_STEADY_ANCHOR) lg("CANVAS: stationary layer guard active (RGB + structure)\n");
        if (CV_EDGE_HISTORY) lg("CANVAS: full-resolution edge guide and stationary history active\n");
        if (CV_DEPTH_FG) lg("CANVAS: depth_fg passes built in (depth_near, depth_mbs); %s\n",
                            gv_zfg_on() ? "this title is listed in depth_fg" : "title not in depth_fg: passes exit at once");
#if CV_MV_FG
        lg("CANVAS: mv_fg passes built in (gmv_clear, gmv_splat, gmv_resolve, gmv_post, gmv_gather = gather + v2.36 HUD guard); %s\n",
           gv_mvfg_on() ? "this title is listed in mv_fg: game vectors replace the net when the target is found"
                        : "title not in mv_fg: never dispatched");
#endif
        lg("CANVAS: quarter-grid zero-motion candidate (stillness evidence, 5x5 opening) active\n");
    }
    return 1;
}

static void canvas_float_texture(uint32_t *t, uint64_t a, uint32_t w, uint32_t h, uint32_t pitch, uint32_t format)
{
    make_t_ex(t, a, w, h, pitch, 8u, 0);
    t[1] = (t[1] & 255u) | (format << 20) | (7u << 26);
}

/* T# of a scanout-format surface (A / B / mid / history) with the data format the caller read once (make_t reads the
   global g_t_dfmt, which RegisterBuffers may change on another thread meanwhile) */
static void canvas_scene_texture(uint32_t *t, uint64_t a, uint32_t w, uint32_t h, uint32_t pitch, uint32_t tidx, uint32_t dfmt)
{
    make_t(t, a, w, h, pitch, tidx);
    t[1] = (t[1] & ~(63u << 20)) | (dfmt << 20);
}

#ifdef CV_RECT
/* A scene that fills a rectangle of the picture only (scene_rect.h). rin8 lays the game's velocity and depth out as the whole picture, 960x540 texels in
   memory of ours, in front of the canvas, which reads them like any target of half the size; its own shaders are the same. rout8 mends the
   generated frames behind it: the border, and a band of CV_RECT_BAND pixels inside where a source may lie outside. No rectangle: not a word of the
   list is another one. Memory: tables (0x400 a slot), code, depth, velocity. Taken once, by the io thread, when a title shows a rectangle */
#define CV_RECT_BAND 64
#define CV_RECT_IN  0x4000u
#define CV_RECT_OUT 0x4800u
#define CV_RECT_Z   0x10000u
#define CV_RECT_V   0x210000u
#define CV_RECT_MEM 0x410000u
#define CV_RECT_PX  (960u * 540u)
_Static_assert(CV_RECT_IN + sizeof(rin8_code) <= CV_RECT_OUT && CV_RECT_OUT + sizeof(rout8_code) <= CV_RECT_Z, "scene rectangle: code");
_Static_assert(CV_RECT_Z + CV_RECT_PX * 4u <= CV_RECT_V && CV_RECT_V + CV_RECT_PX * 4u <= CV_RECT_MEM, "scene rectangle: targets");
static uint8_t *volatile cv_rect_mem;
static uint32_t cv_rect_ser, cv_rect_used, cv_rect_mids[8];   /* mids: tables of rout8 written for a slot (canvas_set_phases) */
static void canvas_rect_io(void)
{
    static int tried;
    if (tried || !gv_scene_rect_wanted()) return;
    tried = 1;
    uint8_t *m = alloc_gv_dm_only(CV_RECT_MEM, 0x10000u, 3 /* WC_GARLIC */);   /* 256 MB have to stay free */
    size_t fa = 0;
    if (!m && ((int32_t (*)(size_t *))(void *)sceKernelAvailableFlexibleMemorySize)(&fa) == 0 && fa >= CV_RECT_MEM + (16u << 20)) m = alloc_flex_gpu(CV_RECT_MEM, 0x10000u);   /* as cv_c236_alloc leaves it. CUSA08609 has 34 MB, and no other place */
    if (!m) { lg("CANVAS: scene rectangle: no 0x%x bytes free enough (FlexibleMemory 0x%zx): velocity and depth over the whole picture, as before\n", CV_RECT_MEM, fa); return; }
    memset(m, 0, CV_RECT_Z);
    memcpy(m + CV_RECT_IN, rin8_code, sizeof(rin8_code));
    memcpy(m + CV_RECT_OUT, rout8_code, sizeof(rout8_code));
    CV_SFENCE();
    __atomic_store_n(&cv_rect_mem, m, __ATOMIC_RELEASE);
    gv_scene_rect_ready(1);
    lg("CANVAS: scene rectangle: 0x%x bytes at %p (%s), velocity and depth go through it from now on\n", CV_RECT_MEM, (void *)m, fa ? "FlexibleMemory" : "Garlic");
}
/* the bits of a 16_16 value that decode to no motion */
static uint32_t cv_rect_raw0(uint32_t nfmt, const float d[4])
{
    uint32_t o = 0u;
    for (int i = 0; i < 2; ++i) {
        const float r = d[i] != 0.f ? -d[2 + i] / d[i] : 0.f;
        uint32_t v = 0u;
        if (nfmt == 0u) v = (uint32_t)((r < 0.f ? 0.f : r > 1.f ? 1.f : r) * 65535.f + .5f);
        else if (nfmt == 1u) { const float q = (r < -1.f ? -1.f : r > 1.f ? 1.f : r) * 32767.f; v = (uint32_t)(int32_t)(q < 0.f ? q - .5f : q + .5f) & 0xffffu; }
        o |= v << (16 * i);       /* FLOAT: every decode of one goes through zero */
    }
    return o;
}
/* the strips rout8 runs over, in groups of 8x8: {x, y, groups x, groups y}. band 0: the border alone */
static uint32_t cv_rect_strips(const float r[4], int band, uint32_t o[4][4])
{
    const int x0 = (int)r[0], y0 = (int)r[1], x1 = x0 + (int)r[2], y1 = y0 + (int)r[3];
    const int top = y0 > 0 ? (y0 + band + 7) & ~7 : 0, bot = y1 < 1080 ? (y1 - band) & ~7 : 1080;
    uint32_t n = 0u;
    if (top) { o[n][0] = o[n][1] = 0u; o[n][2] = 240u; o[n++][3] = (uint32_t)top / 8u; }
    if (bot < 1080) { o[n][0] = 0u; o[n][1] = (uint32_t)bot; o[n][2] = 240u; o[n++][3] = (uint32_t)(1087 - bot) / 8u; }
    const int h = (bot - top + 7) / 8;
    if (x0 > 0) { o[n][0] = 0u; o[n][1] = (uint32_t)top; o[n][2] = (uint32_t)(x0 + band + 7) / 8u; o[n++][3] = (uint32_t)h; }
    if (x1 < 1920) { const int l = (x1 - band) & ~7; o[n][0] = (uint32_t)l; o[n][1] = (uint32_t)top; o[n][2] = (uint32_t)(1920 - l) / 8u; o[n++][3] = (uint32_t)h; }
    return n;
}
#endif

#ifdef CV_SQV
/* A velocity packed into 2_10_10_10 (velfind.h): sqv8 unpacks it in front of the canvas into 960x540 texels of 16_16 FLOAT in memory of ours, and the canvas
   reads that like any target of half the size; its own shaders have no room for another decode. The texels are those the canvas would have read.
   Memory: tables (0x100 a slot, two time stamps at 0xC0), code, the texels. Taken by the io thread when a look has found such a target */
#define CV_SQV_CODE 0x4000u
#define CV_SQV_V    0x10000u
#define CV_SQV_MEM  0x210000u
#define CV_SQV_TRY  5u
_Static_assert(CV_SQV_CODE + sizeof(sqv8_code) <= CV_SQV_V && CV_SQV_V + 960u * 540u * 4u <= CV_SQV_MEM, "packed velocity: memory");
static uint8_t *volatile cv_sqv_mem;
static uint32_t cv_sqv_used, cv_sqv_tn;
static uint64_t cv_sqv_ticks;
static void canvas_sqv_io(void)
{
    static uint32_t tries; static uint64_t next;
    const uint64_t now = sceKernelGetProcessTime();
    if (cv_sqv_mem || !gv_packed_wanted() || now < next) return;
    uint8_t *m = alloc_gv_dm_only(CV_SQV_MEM, 0x10000u, 3 /* WC_GARLIC */);   /* as canvas_rect_io */
    size_t fa = 0;
    if (!m && ((int32_t (*)(size_t *))(void *)sceKernelAvailableFlexibleMemorySize)(&fa) == 0 && fa >= CV_SQV_MEM + (16u << 20)) m = alloc_flex_gpu(CV_SQV_MEM, 0x10000u);
    if (!m) {
        next = now + 10000000u;
        lg("CANVAS: packed velocity: no 0x%x bytes free enough (FlexibleMemory 0x%zx), try %u of %u\n", CV_SQV_MEM, fa, tries + 1u, CV_SQV_TRY);
        if (++tries >= CV_SQV_TRY) gv_packed_ready(-1);
        return;
    }
    memset(m, 0, CV_SQV_MEM);
    memcpy(m + CV_SQV_CODE, sqv8_code, sizeof(sqv8_code));
    CV_SFENCE();
    __atomic_store_n(&cv_sqv_mem, m, __ATOMIC_RELEASE);
    gv_packed_ready(1);
    lg("CANVAS: packed velocity: 0x%x bytes at %p (%s): sqv8 unpacks it in front of the canvas\n", CV_SQV_MEM, (void *)m, fa ? "FlexibleMemory" : "Garlic");
}
/* the ticks sqv8 took in the frame of this slot, once */
static uint64_t canvas_sqv_time(uint32_t slot)
{
    uint8_t *m = cv_sqv_mem;
    if (!m) return 0u;
    volatile uint64_t *s = (volatile uint64_t *)(m + (slot & 7u) * 0x100u + 0xC0u);
    const uint64_t a = s[0], b = s[1];
    if (!a || b <= a) return 0u;
    s[0] = s[1] = 0u;
    cv_sqv_ticks += b - a; cv_sqv_tn++;
    return b - a;
}
#endif

static uint32_t *canvas_stamp(uint32_t *p, uint64_t addr, int counter, uint32_t value)
{
    *p++ = PKT3(0x47, 5, 0);
    *p++ = 0x00000528;
    *p++ = (uint32_t)addr;
    *p++ = (counter ? 0x60000000u : 0x40000000u) | ((uint32_t)(addr >> 32) & 0xffffu);
    *p++ = value;
    *p++ = 0;
    return p;
}
#ifdef CV_VPROBE
/* The candidates for the vectors, measured together (gvprobe.h; nothing of it without the flag file vec_probe). Behind the canvas of a shadow frame, so in the
   same list as the check and its reads: vecp8, one group of 64 lanes a target, reads the target at the place where the check has read the one it judges, and
   writes the bits into the slot's page. No memory of its own: the page is free between the time stamps of the passes and those of cam_mv, and the code lies
   in the free end of the first page.
   table: +0x00 8 T#s, +0x100 V# gmv_stats, +0x110 V# out, +0x120 {mask, -, -, -}, +0x130 flags of the targets; the time stamps; 64 dwords a target */
#define CV_VP_CODE 0x6F00u
#define CV_VP_TAB  0x1580u
#define CV_VP_TS   (CV_VP_TAB + 0x150u)
#define CV_VP_NOTE (CV_VP_TAB + 0x160u)     /* for the harvest: {seq, mask, set, -} */
#define CV_VP_OUT  (CV_VP_TAB + 0x180u)
#define CV_VP_BYTES (8u * 64u * 4u)
_Static_assert(CV_STAMPS + (CV_COUNT + 2u) * 8u <= CV_VP_TAB && CV_VP_OUT + CV_VP_BYTES <= 0x1F00u, "vec_probe: its table and what it reads fit behind the stamps");
_Static_assert(CV_DCB_END + 0x100u <= CV_VP_CODE && CV_VP_CODE + sizeof(vecp8_code) <= 0x7400u && CV_GMV_STATS_BYTES >= 3072u, "vec_probe: the code fits in front of the overlay's tables");
static uint32_t cv_vp_n, cv_vp_tn, cv_vp_room; static uint64_t cv_vp_ticks;
static uint32_t *canvas_vprobe(uint32_t *p, uint8_t *page, uint64_t stats, uint32_t seq)
{
    uint32_t *t = (uint32_t *)(page + CV_VP_TAB), *note = (uint32_t *)(page + CV_VP_NOTE), pack[8] = { 0 }, bytes[8] = { 0 }, set = 0, n = 0;
    uint64_t at[8];
    note[0] = 0;
    /* 7 a target for the flush, 7 + 7 + 6 + 3 + 3 + 3 + 5 + 9 + 6 + 3, the copies and the end of the list with the overlay (cv_two_keep) */
    if ((uint32_t)((uint8_t *)p - page) + (56u + 52u + 35u + 84u + 132u) * 4u > CV_EV_OFF) { cv_vp_room++; return p; }
    memset(t, 0, 0x140u);
    const uint32_t mask = gv_vprobe_targets(t, pack, at, bytes, &set);
    if (!mask) return p;
    memcpy(cv_ctl + CV_VP_CODE, vecp8_code, sizeof(vecp8_code));         /* every time: the same bytes, and the block may be another one */
    make_v(t + 64, stats, CV_GMV_STATS_BYTES);
    make_v(t + 68, (uint64_t)(uintptr_t)(page + CV_VP_OUT), CV_VP_BYTES);
    t[72] = mask;
    for (uint32_t k = 0; k < 8u; ++k) t[76] |= (pack[k] & 1u) << k;
    volatile uint64_t *s = (volatile uint64_t *)(page + CV_VP_TS);
    s[0] = s[1] = 0u;
    const uint64_t ta = (uint64_t)(uintptr_t)t, code = (uint64_t)(uintptr_t)(cv_ctl + CV_VP_CODE);
    p = canvas_stamp(p, (uint64_t)(uintptr_t)s, 1, 0);
    for (uint32_t k = 0; k < 8u; ++k) {   /* as for the target in the check: CB actions over it (CB_META was flushed at the top) */
        if (!(mask >> k & 1u)) continue;
        *p++ = PKT3(0x58, 6, 0); *p++ = 0x86007FC0u; *p++ = (bytes[k] + 255u) >> 8; *p++ = 0;
        *p++ = (uint32_t)(at[k] >> 8); *p++ = (uint32_t)(at[k] >> 40); *p++ = 0x0au;
        n++;
    }
    *p++ = PKT3(0x58, 6, 0); *p++ = 0x88400000u; *p++ = 1; *p++ = 0; *p++ = 0; *p++ = 0; *p++ = 0x0au;   /* the table is new: scalar and code caches too */
    *p++ = PKT3(0x76, 3, 1); *p++ = 0x240; *p++ = (uint32_t)ta; *p++ = (uint32_t)(ta >> 32);
    *p++ = PKT3(0x76, 3, 1); *p++ = 0x20C; *p++ = (uint32_t)(code >> 8); *p++ = (uint32_t)(code >> 40);
    *p++ = PKT3(0x76, 3, 1); *p++ = 0x212; *p++ = VECP8_RSRC1; *p++ = VECP8_RSRC2;
    *p++ = PKT3(0x15, 4, 1); *p++ = 8u; *p++ = 1u; *p++ = 1; *p++ = 1;
    PASS_BARRIER();
    p = canvas_stamp(p, (uint64_t)(uintptr_t)(s + 1), 1, 0);
    const uint64_t back = (uint64_t)(uintptr_t)page;                     /* the canvas table for whatever follows */
    *p++ = PKT3(0x76, 3, 1); *p++ = 0x240; *p++ = (uint32_t)back; *p++ = (uint32_t)(back >> 32);
    note[1] = mask; note[2] = set; note[3] = 0; note[0] = seq;
    if (!cv_vp_n++) lg("CANVAS: VPROBE the first reading: %u targets, mask %02x\n", n, mask);
    return p;
}
static void canvas_vprobe_done(const float *stats, int own)   /* harvest; own: the own flow of the frame is in the stats (a shadow frame that was no cut) */
{
    uint8_t *page = cv_ctl + cv_pending_slot * CV_SLOT_BYTES;
    uint32_t *note = (uint32_t *)(page + CV_VP_NOTE);
    if (!note[0]) return;
    const uint32_t mine = note[0] == cv_pending_seq, mask = note[1];
    cv_np_fresh(page + CV_VP_TS, 16u);
    const volatile uint64_t *s = (const volatile uint64_t *)(page + CV_VP_TS);
    const uint64_t a = s[0], b = s[1];
    note[0] = 0;
    if (!mine || !a || b <= a) return;                                   /* that list has not run */
    cv_vp_ticks += b - a; cv_vp_tn++;
    if (cv_vp_tn == 30u || cv_vp_tn % 600u == 0u)
        lg("CANVAS: VPROBE %u us a reading on the GPU with the flush of its targets (%u measured), %u lists were too long for it\n", cv_rate ? (uint32_t)(cv_vp_ticks * 1000ull / cv_rate / cv_vp_tn) : 0u, cv_vp_tn, cv_vp_room);
    if (!own) return;
    cv_np_fresh(page + CV_VP_OUT, CV_VP_BYTES);
    gv_vprobe_frame(stats, (const uint32_t *)(page + CV_VP_OUT), mask, note[2]);
}
#endif

#ifdef CV_RECT
/* rout8 behind the generated frames of this list. a_there: the history still is A (retain_b, the last pass, makes it B) */
typedef struct { const uint32_t *t; uint8_t *mem; const uint64_t *mids; const float *r, *dec; uint32_t slot, n, pitch, tile, dfmt, nf, band; } cv_rect_out_t;
static uint32_t *canvas_rect_out(uint32_t *p, const cv_rect_out_t *o, uint32_t a_there)
{
    uint32_t st[4][4];
    const uint32_t ns = cv_rect_strips(o->r, o->band ? CV_RECT_BAND : 0, st);
    const uint64_t rc = (uint64_t)(uintptr_t)o->mem + CV_RECT_OUT, table = (uint64_t)(uintptr_t)o->t;
    const float edge[4] = { o->r[0], o->r[1], o->r[0] + o->r[2], o->r[1] + o->r[3] };
    *p++ = PKT3(0x76, 3, 1); *p++ = 0x20C; *p++ = (uint32_t)(rc >> 8); *p++ = (uint32_t)(rc >> 40);
    *p++ = PKT3(0x76, 3, 1); *p++ = 0x212; *p++ = ROUT8_RSRC1; *p++ = ROUT8_RSRC2;
    for (uint32_t m = 0u; m < o->n && m < 3u; ++m) {
        uint32_t *rt = (uint32_t *)(o->mem + (o->slot & 7u) * 0x400u + 0x100u * (m + 1u));
        const uint64_t ra = (uint64_t)(uintptr_t)rt;
        const float ph = (float)(m + 1u) / (float)(o->n + 1u);
        memcpy(rt, o->t, 64u);                             /* A, B */
        canvas_scene_texture(rt + 16, o->mids[m], 1920u, 1080u, o->pitch, o->tile, o->dfmt);
        canvas_float_texture(rt + 24, (uint64_t)(uintptr_t)o->mem + CV_RECT_V, 960u, 540u, 960u, 5u);
        rt[25] = (rt[25] & ~(15u << 26)) | (o->nf << 26);
        memcpy(rt + 32, o->dec, 16u);
        memcpy(rt + 36, edge, 16u);
        memcpy(rt + 40, &ph, 4u); rt[41] = (a_there ? 1u : 0u) | (o->band ? 2u : 0u); rt[42] = rt[43] = 0u;
        memcpy(rt + 44, o->t + 56, 16u);
        *p++ = PKT3(0x76, 3, 1); *p++ = 0x240; *p++ = (uint32_t)ra; *p++ = (uint32_t)(ra >> 32);
        for (uint32_t j = 0u; j < ns; ++j) {
            *p++ = PKT3(0x76, 3, 1); *p++ = 0x242; *p++ = st[j][0]; *p++ = st[j][1];
            *p++ = PKT3(0x15, 4, 1); *p++ = st[j][2]; *p++ = st[j][3]; *p++ = 1; *p++ = 1;
        }
    }
    PASS_BARRIER();
    cv_rect_mids[o->slot & 7u] = o->n;
    *p++ = PKT3(0x76, 3, 1); *p++ = 0x240; *p++ = (uint32_t)table; *p++ = (uint32_t)(table >> 32);
    return p;
}
#endif


#if CV_C236
#include "c236tier.h"
#endif

/* GOVBUSY4: one canvas window is complete (canvas_harvest, at the PASSES line). Generation that yields only copies for
   CV_GOV_COPIES_RUN windows in a row goes off like the busy rule (the same counter: the FG-off notice and, the second
   time, the classic memo of busy_memo.h), with the verdict "the game's own load" so that the probe up runs on the
   normal pause also while the game is late without generation (a 20-27 fps title would never be on time).
   GOVDEPTH2: with the gov_depth flag, a run whose last window had busy skips not counted (cheap canvas, the game keeps
   frames in flight: every built frame cold after a skip, so copies) still switches FG off, but not as a busy OFF: no
   cv_gov_busy_off_count, so no classic memo / .nopool from busy_memo.h (the cheapest tier is not too slow there) */
static void cv_gov_copies_window(void)
{
    uint32_t n = cv_samples, cp = cv_copies > cv_copies_static ? cv_copies - cv_copies_static : 0u;
    uint32_t dwin = cv_gov_depth_win, dcnt = cv_gov_depth_cwin;
    cv_gov_depth_win = cv_gov_depth_cwin = 0u;
    int over30 = cv_gov_over30() && cv_gov_last_nm == 1u;   /* x2 over 30: nothing of ours is seen, whatever the own frames are; two windows on the same tier tell */
    if (over30 && cv_gov_copies_tier != cv_gov_tier) cv_gov_copies_run = 0u;
    cv_gov_copies_tier = cv_gov_tier;
    int ok = n >= CV_WINDOW && cp * 100u >= n * 95u && cv_win_stall * 10u <= n && g_cv_lite < 3 && (over30 || !cv_gov_is60) &&
             cv_gov_tier != CV_GOV_OFF && !__atomic_load_n(&cv_gov_pin, __ATOMIC_ACQUIRE);
    cv_gov_copies_run = ok ? cv_gov_copies_run + 1u : 0u;
    if (cv_gov_copies_run < (over30 ? (uint32_t)CV_GOV_BUSY_WINS : (uint32_t)CV_GOV_COPIES_RUN)) return;
    cv_gov_copies_run = 0u;
    uint32_t prev = cv_gov_down(CV_GOV_OFF, sceKernelGetProcessTime());
    cv_gov_off_why = CV_GOV_WHY_NOTHING;
    cv_gov_bound = 1u; cv_gov_verdict = 0; cv_gov_trial = 0u;
    if (__atomic_load_n(&cv_gov_depth_on, __ATOMIC_RELAXED) && dwin && !dcnt) {
        cv_gov_gen_t = 0ull;   /* as cv_gov_busy_off_count: no probe kept since this OFF */
        __atomic_add_fetch(&cv_gov_depth_off_n, 1u, __ATOMIC_RELEASE);   /* the FG-off notice, not the memo count */
        lg("CANVAS: gov_depth: copies OFF without memo (%u busy skips not counted in the last window: the game keeps "
           "frames in flight, not the canvas cost)\n", dwin);
    } else
        cv_gov_busy_off_count(sceKernelGetProcessTime());
    __atomic_store_n(&cv_need_cold, 1, __ATOMIC_RELEASE);
    lg("CANVAS: budget governor: %u windows in a row with >= 95 %% copies of the real frame (%u of %u, %u static): "
       "generation yields nothing, the GPU has no time for a picture: tier %u -> 3 (FG off, a probe up after the pause)\n", over30 ? CV_GOV_BUSY_WINS : CV_GOV_COPIES_RUN, cp, n,
       cv_copies_static, prev);
}

static void __attribute__((unused)) canvas_unshown(void)   /* vout_ahead_ps4.h: the canvas under way was made of another picture than the game shows: it is no evidence about vectors, depth or cost */
{
    cv_gov_pend_cold = 1u;
#if CV_MV_FG
    cv_mv_pend = 0u;
#endif
#if CV_CFZ
    cv_cfz_pend = 0u;
#endif
#if CV_DEPTH_FG
    cv_zpend_read = 0u;
#endif
}
static void canvas_harvest(void)
{
    if (!cv_pending_seq || !cv_label || *cv_label != cv_pending_seq) return;
    const int late = cv_next_seq != 0u;   /* two_canvas: another one was built and sent behind it, and may be writing the pool now */
    const uint8_t *ev = cv_ctl + cv_pending_slot * CV_SLOT_BYTES;
    const uint8_t *ev_reset = late ? ev + CV_EV_OFF : g_work + CV_O(RESET);
#if CV_MV_FG
    const float *ev_stats = (const float *)(late ? ev + CV_EV_STATS : g_work + CV_O(GMV_STATS));
#endif
    volatile uint64_t *t = (volatile uint64_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES + CV_STAMPS);
    /* stamp k + 1 follows the k-th dispatched pass (cv_pend_order[k], or pass k) */
    if (t[cv_pend_count] <= t[0]) return;
    uint64_t before_gather = t[CV_COUNT + 1u];
    uint64_t fence = before_gather > t[cv_pend_wait] ? before_gather - t[cv_pend_wait] : 0;
    const int studied = cv_pend_keep == 2u;   /* STUDY: in none of the figures of the frames that are shown */
#ifdef CV_VPROBE
    if (studied) { cv_st_ticks += t[cv_pend_count] - t[0] - (fence < t[cv_pend_count] - t[0] ? fence : 0u); cv_st_done++; }
#endif
    if (!studied) cv_fence_ticks += fence;
    if (cv_two_on && cv_rate && !studied) tc_done(&cv_tc, cv_pend_behind, (uint32_t)((fence * 1000ull) / cv_rate), cv_pending_dt);
    if (cv_two_held && cv_rate && !studied) {
        const uint64_t end = t[cv_pend_count], all = end - t[0], tail = before_gather && end > before_gather ? end - before_gather : 0u;
        const uint64_t at = cv_th.end && end > cv_th_tick ? cv_th.end + (end - cv_th_tick) * 1000ull / cv_rate : 1ull;
        th_done(&cv_th, cv_pending_seq, at, (uint32_t)(fence * 1000ull / cv_rate), (uint32_t)((all > fence ? all - fence : 0u) * 1000ull / cv_rate),
                (uint32_t)(tail * 1000ull / cv_rate), cv_pend_behind != 0u, !cv_pend_keep, cv_gov_vb_us);
        cv_th_tick = end;
    }
#if CV_C236
    if (cv_pend_c236) cv_c236_harvest(t, before_gather, fence);   /* its own pass list, not the net's passes */
    else
#endif
    for (uint32_t k = 0; k < cv_pend_count && !studied; ++k) {
        uint32_t i = cv_pend_order ? cv_pend_order[k] : k;
        uint64_t start = k == cv_pend_wait ? before_gather : t[k];
        if (t[k + 1] >= start) cv_pass_ticks[i] += t[k + 1] - start;
    }
    if (!cv_samples && !studied) {
        cv_first_cpu = cv_cpu;
        cv_first_gpu = t[0];
    }
    if (!studied) { cv_last_cpu = cv_cpu; cv_last_gpu = t[0]; }
    uint64_t gov_ticks = 0;
    if (!studied) {   /* netpool statistics: GPU time of this canvas DCB without the wait for the flip */
        uint64_t ft = t[cv_pend_count] - t[0];
        ft = ft > fence ? ft - fence : 0;
        gov_ticks = ft;
        __atomic_store_n(&cv_lp_frame_us, cv_rate ? (uint32_t)((ft * 1000ull) / cv_rate) : 0u, __ATOMIC_RELAXED);
        __atomic_store_n(&cv_lp_fence_us, cv_rate ? (uint32_t)((fence * 1000ull) / cv_rate) : 0u, __ATOMIC_RELAXED);
        __atomic_add_fetch(&cv_np_gpu_sum, ft, __ATOMIC_RELAXED);
        if (ft > __atomic_load_n(&cv_np_gpu_max, __ATOMIC_RELAXED)) __atomic_store_n(&cv_np_gpu_max, ft, __ATOMIC_RELAXED);
        __atomic_add_fetch(&cv_np_gpu_n, 1u, __ATOMIC_RELAXED);
    }
#if CV_DEPTH_FG
    if (cv_zpend_read) {
        int zpl = -1;   /* a flat depth: good for the next frame, no vote for the target */
        uint32_t marks = 0u;
        if (!cv_zpend_flat) zpl = canvas_depth_plausible(cv_ptr(cv_zpend_slot), &marks);
#ifdef GV_HAS_ZNOISE
        int noise = cv_zpend_flat ? 0 : cv_znoise_step(zpl, marks, cv_zpend_gen);
        if (noise) zpl = -1;
        if (noise == 2) gv_zfg_noise(cv_zpend_gen);
        if (cv_zpend_look) {   /* canvas_look: the drawn surface, and a copy to look at or the one in use (this frame's depth) */
            const uint8_t *drawn = cv_ptr(CV_DEPTH_OTHER(cv_zpend_slot)), *copy = g_work + CV_O(GMV_KEY);
            uint32_t real = 0u, equal = 0u;
            if (cv_zpend_look == 2 || !cv_zpend_flat) cv_depth_same(drawn, cv_zpend_look == 2 ? copy : cv_ptr(cv_zpend_slot), &real, &equal);
            uint32_t dmarks = 0u;
            int depth = canvas_depth_plausible(drawn, &dmarks);
            marks = dmarks;
            if (cv_zpend_look == 2) depth = canvas_depth_plausible(copy, &marks);
            gv_zfg_looked(depth, marks, dmarks, real, equal);
        }
#endif
        if (zpl > 0 || cv_zpend_flat) {
            cv_zok_seq = cv_pending_seq; cv_zok_gen = cv_zpend_gen;
            if (zpl > 0) gv_zfg_good();   /* gvcache: confirmation */
        } else {
            cv_zn_bad++;
            if (cv_zok_seq == cv_pending_seq) cv_zok_seq = 0u;   /* two_canvas: taken as good before it was looked at (cv_two_assume) */
        }
        uint32_t zrun = cv_zcheck(zpl, cv_zpend_gen);
#ifdef GV_HAS_ZSTALE
        int zst = zrun ? 0 : cv_zstale_step(zpl, cv_zpend_gen);
        if (zst) gv_zfg_stale(cv_zpend_gen, zst > 0);
#endif
        if (zrun) {
            lg("CANVAS: game depth implausible for %u frames: FG without depth until gv finds the target again\n", zrun);
            gv_zfg_invalid(cv_zpend_gen);
        }
        cv_zpend_read = 0;
    }
#endif
    cv_np_fresh(ev_reset, 12u);
    float reason = *(const volatile float *)ev_reset;
#if CV_C236
    if (cv_pend_c236) reason = cv_pend_c236 == 2u ? 1.f : 0.f;   /* the net did not run: its reset flag is from before */
#endif
#if CV_EDGE_HISTORY
    cv_moved = reason != 0.f ? 0.f :   /* FREE60: by it the clock of the game is found (f60_motion) */
#if CV_C236
        cv_pend_c236 ? cv_c236_moved(cv_pending_slot) :
#endif
        *((const volatile float *)ev_reset + 2);
    cv_moved_seq = cv_pending_seq;
#endif
#if CV_EDGE_HISTORY && defined(GV_HAS_NOTE_MOTION)
    /* observed motion for gv_wide's re-search: cut_pause's luminance distance of the net, or on a 2.36 frame its own
       statistics (dominant motion, foreground blocks; review canvas_live.h:2013) */
    if (reason == 0.f &&
#if CV_C236
        (cv_pend_c236 ? cv_c236_moving(cv_pending_slot) :
#endif
        *((const volatile float *)ev_reset + 2) >= .02f
#if CV_C236
        )
#endif
        )
        gv_mvfg_note_motion(cv_pending_dt);
#endif
#if CV_C2
    cv_c2_warm = (cv_c2_pend && reason == 0.f) ? 1u : 0u;
    cv_c2_pend = 0u;
#endif
#if CV_MV_FG
#ifdef CV_SQV
    gov_ticks += canvas_sqv_time(cv_pending_slot);
#endif
    if (cv_mv_pend) cv_np_fresh(ev_stats, CV_GMV_STATS_BYTES);
#ifdef CV_VPROBE
    int vp_own = cv_mv_pend && cv_mv_spend && cv_mv_wpend;
#if CV_CFZ
    vp_own = vp_own || (cv_mv_pend && cv_cfz_pend);
#endif
    if (gv_vprobe_on()) canvas_vprobe_done(ev_stats, vp_own && reason == 0.f);
#endif
#if CV_CFZ
    if (cv_cfz_pend) {   /* a camfit depth stand-in frame: only the own flow and the depth go out, no game-vector state */
        if (reason == 0.f) gv_camfit_z_stats(ev_stats);
        cv_cfz_pend = 0;
        cv_mv_pend = 0;
    }
#endif
#if CV_CAMMV
    if (cv_cam_pend) {   /* a camera frame: its own trust (canvas_cam_judge), none of the game-vector state below */
        if (reason == 0.f) {
            const float *cst = ev_stats;
            int r = canvas_mv_check(cst);
            if (r == 0 && cv_cam_spend && gv_cam_mv_static() >= CV_CAM_STATIC_N && canvas_cam_frozen(cst)) {
                r = -1; cv_cam_frozen++;   /* CAMNET-b Z1 / F1 */
            }
            canvas_cam_judge(r);
        }
        volatile uint64_t *cs = (volatile uint64_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES + CV_CAM_STAMP);
        if (cs[1] > cs[0]) { uint64_t ct = cs[1] - cs[0]; cv_cam_ticks += ct; gov_ticks += ct; cv_cam_tn++; }
        cs[0] = cs[1] = 0;
        cv_cam_pend = 0;
        cv_mv_pend = 0;
    }
#endif
#if CV_EGOMO
    if (cv_ego_pend) {   /* an egomo frame: its own trust (canvas_ego_judge), none of the game-vector state below */
        if (reason == 0.f) {
            const uint8_t *es = (const uint8_t *)cv_ego_buf + ((cv_ego_spar ^ 1u) ? 0x158000u : 0x148000u);
            cv_np_fresh(es, CV_EGO_SAMP_BYTES);
            gv_egomo_submit_samples(es, cv_ego_pseq);
            const float *cst = ev_stats;
            canvas_ego_judge(canvas_mv_check(cst));
        }
        volatile uint64_t *es = (volatile uint64_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES + CV_EGO_STAMP);
        if (es[1] > es[0]) {
            uint64_t etick = es[1] - es[0];
            cv_ego_ticks += etick;
            gov_ticks += etick;
            cv_ego_tn++;
            if (cv_ego_pprobe) {
                uint64_t cur = es[0];
                for (uint32_t ei = 0u; ei < 6u; ++ei) {
                    uint64_t tp = es[2u + 2u * ei], tb = es[3u + 2u * ei];
                    if (tp >= cur) { cv_ego_pticks[ei] += tp - cur; cur = tp; }
                    if (tb >= cur) { cv_ego_bticks += tb - cur; cur = tb; }
                }
                cv_ego_pn++;
            }
        }
        for (uint32_t si = 0u; si < CV_EGO_NSTAMPS; ++si) es[si] = 0u;
        cv_ego_pend = cv_ego_spend = cv_ego_pprobe = 0u;
        cv_mv_pend = 0;
    }
#endif
    if (cv_mv_pend && reason == 0.f) {
        const float *mst = ev_stats;
        int r = canvas_mv_check(mst);
#if CV_WIDE && CV_TRUST && defined(GV_HAS_FIT)
        if (r > 0 && (cv_mv_wpstrict & 1u)) r = canvas_mv_check_k(mst, .5f);
        if (r < 0 && (cv_mv_spend || cv_mv_hear) && (cv_mv_wpstrict & 24u) && canvas_mv_own_no_better(mst)) r = 0;
#endif
#if CV_TRUST
        int sure = r > 0 && canvas_mv_sure(mst);
#if CV_WIDE && defined(GV_HAS_FIT)
        const int weak = (cv_mv_wpstrict & 2u) != 0u;   /* gv_mvfg_wide_strict: 1 a px scale, 2 weak */
#else
        const int weak = 0;
#endif
        if (weak && r > 0 && !sure) r = 0;   /* a target of scan_heavy may hold normals or light: 98 % of the checks of right vectors are sure, 5 % of another buffer's */
        cv_mvn_sure += (uint32_t)sure;
#if defined(GV_HAS_SURE)
        if (sure) gv_mvfg_sure();
#endif
        if (cv_mv_pid || gv_mvfg_trusted(cv_mv_pgen)) {
            /* Identified target: photometric check decides ONLY for this frame (bad -> fallback next frame).
               Revoked only by identity in scanner or long-term statistical incompatibility (>= 360 checks, < 10% good). */
            if (r > 0) { cv_mvn_good++; gv_mvfg_good(); cv_mv_id_good++; }
            else if (r == 0) cv_mvn_neutral++;
            else {
                cv_mvn_bad++; cv_mv_id_bad++;
#if defined(GV_HAS_SURE)
                gv_mvfg_late_bad();
#endif
            }
            int out = 0;
#if CV_WIDE && defined(GV_HAS_HEAR)
            if (cv_mv_hearing) {
                cv_mv_id_good = cv_mv_id_bad = 0u;
                if (cv_mv_hear) {   /* not the pair that was built before it began */
                    gv_mvfg_fit(mst, cv_mv_pgen);
                    if (cv_mv_hear_step(r)) {
                        lg("CANVAS: the game vectors explain the picture again (since the pause %u checks good, %u failed): they make the middle frame\n", cv_mv_hgood, cv_mv_hbad);
                        cv_mv_hearing = 0u;
                    } else if ((out = gv_mvfg_convicts(cv_mv_pgen, cv_mv_hgood, cv_mv_hbad)) != 0)
                        lg("CANVAS: proven game vectors are wrong now (since the pause %u checks good, %u failed, the fit %s): out\n", cv_mv_hgood, cv_mv_hbad,
                           out == 1 ? "speaks against the decode" : "does not name the decode any more");
                }
            } else
#endif
            {
                uint32_t nfb, nbad = cv_mv_fb_step(cv_mv_fb_bad, r, CV_MV_FB_K, &nfb);
                if (nbad == CV_MV_FB_K) lg("CANVAS: vector check failed %u in a row -> fallback\n", nbad);
                cv_mv_fb_bad = nbad;
                cv_mv_fb = nfb;
#if defined(GV_HAS_VSTALE)
            if (!cv_mv_fb && cv_mv_fb_run >= 90u) gv_mvfg_stale(cv_mv_pgen, 0);
            cv_mv_fb_run = cv_mv_fb ? cv_mv_fb_run + 1u : 0u;
            if (cv_mv_fb_run == 90u) gv_mvfg_stale(cv_mv_pgen, 1);
#endif
            if (cv_mv_id_good >= cv_mv_id_bad && cv_mv_id_good >= 15u) cv_mv_id_good = cv_mv_id_bad = 0u;
            else if (cv_mv_id_good + cv_mv_id_bad >= (weak ? 90u : 360u) * cv_mv_hold && cv_mv_id_good * (weak ? 1u : 9u) < cv_mv_id_bad) {
#if CV_WIDE && defined(GV_HAS_HEAR)
                if (CV_MV_NAMED && g_cv_lite < 3 && cv_shadow_build() && gv_mvfg_hear(cv_mv_pgen)) {
                    lg("CANVAS: the picture moves in a way the proven game vectors do not hold (%u checks good, %u failed): paused, own flow; the target and its record stay\n",
                       cv_mv_id_good, cv_mv_id_bad);
                    cv_mv_hearing = 1u;
                    cv_mv_hear_anew();
                    if (cv_mv_hold < 8u) cv_mv_hold *= 2u;
                    cv_mv_id_good = cv_mv_id_bad = cv_mv_fb = cv_mv_fb_run = cv_mv_fb_bad = 0u;
#if defined(GV_HAS_VSTALE)
                    gv_mvfg_stale(cv_mv_pgen, 0);   /* no scan for another one meanwhile */
#endif
                } else
#endif
                {
                    lg("CANVAS: identified game vectors incompatible over %u checks (good %u, bad %u): revoking identification\n",
                       cv_mv_id_good + cv_mv_id_bad, cv_mv_id_good, cv_mv_id_bad);
                    out = 1;
                }
            }
            }
            if (out) {
                cv_mv_id_good = cv_mv_id_bad = cv_mv_fb = cv_mv_fb_run = cv_mv_fb_bad = 0u;
#if defined(GV_HAS_VSTALE)
                gv_mvfg_stale(cv_mv_pgen, 0);
#endif
#if defined(GV_HAS_SCAN)
                gv_mvfg_fail_why(1u);
#endif
#if defined(GV_HAS_FIT)
                gv_mvfg_invalid_gen(cv_mv_pgen);
#else
                gv_mvfg_invalid();
#endif
            }
        } else
#endif
        {   /* CHECKING (pre-identification only): fast reject of wrong candidates / decodes */
            int silent = 0, srep = 0;   /* srep: this drop is a silent report, not a failed check */
#if CV_TRUST && defined(GV_HAS_KNOWN)
            if (cv_mv_pgen == cv_mv_fb_gen && gv_mvfg_known(cv_mv_pgen)) cv_mv_lead_step(r, sure, gv_mvfg_moving(mst));
#endif
#if CV_WIDE
#if CV_TRUST && defined(GV_HAS_FIT)
            if (cv_mv_pgen != cv_mv_bgen) {
                cv_mv_bgen = cv_mv_pgen;
                cv_mv_bad = cv_mv_subpx = cv_mv_sgood = cv_mv_sbad = cv_mv_dmov = 0u;
                cv_mv_hear_anew();
            }
            if (CV_MV_NAMED) (void)cv_mv_hear_step(r);
            if (gv_mvfg_moving(mst)) cv_mv_dmov++;
#endif
#if CV_TRUST && defined(GV_HAS_FIT) && CV_GMV_STATS_BYTES >= 3072u
            silent = cv_mv_wpend && r == 0 && canvas_mv_raw_silent(mst, cv_mv_wpstrict & 96u);
#endif
            if (cv_mv_wpend && cv_mv_wgen != cv_mv_wpgen) { cv_mv_wgen = cv_mv_wpgen; cv_mv_wgood = 0; cv_mv_zrun = 0; cv_mv_srun = 0; }
            if (silent) {
                /* no evidence about the decode; 90 such frames while the picture moves hand the trial to another
                   candidate (gv keeps the decode index: why 4) */
                if (gv_mvfg_moving(mst) && !CV_MV_NAMED && ++cv_mv_srun >= 90u) { cv_mv_srun = 0; cv_mv_bad = 14u; r = -1; srep = 1; CV_MV_WHY(4u); }
            } else if (cv_mv_wpend) {
                cv_mv_srun = 0;
                if (r > 0) { cv_mv_wgood++; cv_mv_zrun = 0; }
                else if (r < 0) cv_mv_zrun = 0;
                else if (cv_mv_wgood < 30u && !CV_MV_PROVEN && gv_mvfg_check_wide(mst)) {
                    if (++cv_mv_zrun >= 45u) { cv_mv_zrun = 0; cv_mv_bad = 14u; r = -1; CV_MV_WHY(3u); }
                } else cv_mv_zrun = 0;
#if CV_TRUST && defined(GV_HAS_FIT) && CV_GMV_STATS_BYTES >= 3072u
                if (cv_mv_spend && cv_mv_wgood < 30u && !CV_MV_PROVEN) {
                    if (r > 0) cv_mv_subpx = 0;
                    else if (r == 0) {
                        int sp = canvas_mv_subpx_moving(mst);
                        if (sp < 0) cv_mv_subpx = 0;
                        else if (sp > 0 && ++cv_mv_subpx >= 15u) { cv_mv_subpx = 0; cv_mv_bad = 14u; r = -1; CV_MV_WHY(3u); }
                    }
                }
#endif
            }
#endif
#if CV_TRUST
            if (cv_mv_pgen != cv_mv_qgen) { cv_mv_qgen = cv_mv_pgen; cv_mv_quiet = 0; cv_mv_sgood = cv_mv_sbad = 0; }
            if (!silent) {   /* a LEAD's frames too, they are no shadow frames */
                if (r > 0) cv_mv_sgood++;
                else if (r < 0 && ++cv_mv_sbad >= 30u && cv_mv_sbad * (CV_MV_BACKED ? 1u : 3u) > cv_mv_sgood && cv_mv_bad < 14u)
                    cv_mv_bad = 14u;
            }
            if (r > 0) cv_mv_quiet = 0;
            else if (r == 0 && !silent && !CV_MV_BACKED && !CV_MV_NAMED && cv_mv_spend && gv_mvfg_moving(mst) && ++cv_mv_quiet >= GV_MV_QUIET_MAX) {
                lg("CANVAS: unconfirmed game vectors: %u moving frames without one good check: the decode fails\n", cv_mv_quiet);
                cv_mv_quiet = 0; cv_mv_bad = 14u; r = -1; CV_MV_WHY(2u);
            }
#endif
#if CV_TRUST && CV_WIDE && defined(GV_HAS_FIT)
            if (cv_mv_spend && cv_mv_wpend) gv_mvfg_fit(mst, cv_mv_wpgen);
#endif
            if (r > 0) { cv_mvn_good++; cv_mv_bad = 0; gv_mvfg_good(); }
            else if (r == 0) cv_mvn_neutral++;
            else {
                cv_mvn_bad++;
#if defined(GV_HAS_BAD)
                if (!srep) gv_mvfg_bad();
#endif
                /* #81: a gvcache entry with fails 0 stays in the shadow through a bad streak (CUSA13323: 15 bad in a row
                   on right vectors); the rules above that set cv_mv_bad = 14 still drop it */
                if (gv_mvfg_seeded() == 1 && cv_mv_bad < 14u) {}
#if CV_WIDE && CV_TRUST && defined(GV_HAS_FIT)
                else if (CV_MV_BACKED && cv_mv_bad < 14u && ++cv_mv_bkrun % 3u) {}   /* 45 in a row, not 15 */
#endif
#if CV_WIDE && CV_TRUST && defined(GV_HAS_HEAR)
                else if (cv_mv_bad >= 14u && CV_MV_NAMED && !gv_mvfg_convicts(cv_mv_pgen, cv_mv_hgood, cv_mv_hbad)) {
                    if (cv_mv_hgood + cv_mv_hbad >= cv_mv_hsaid) {   /* each time twice as many */
                        cv_mv_hsaid = 2u * (cv_mv_hgood + cv_mv_hbad);
                        lg("CANVAS: the picture moves in a way the proven game vectors do not hold (%u checks good, %u failed): own flow until they pass; the target and its record stay\n",
                           cv_mv_hgood, cv_mv_hbad);
                    }
                    cv_mv_bad = cv_mv_sgood = cv_mv_sbad = 0u;
                }
#endif
                else if (++cv_mv_bad == 15u) {
                    cv_mv_bad = 0;
                    if (!srep) {
#if CV_WIDE
                        if (cv_mv_wpend) { gv_mvfg_wide_note(cv_mvn_good, cv_mvn_neutral, cv_mvn_bad); cv_mv_wgood = 0; }
#endif
                        lg("CANVAS: %sgame vectors failed the check for 15 frames: own flow until gv finds the target again\n",
                           gv_mvfg_seeded() ? "seeded " : "");
                    }
#if defined(GV_HAS_SCAN)
                    {
                        uint32_t fwhy = cv_mv_why ? cv_mv_why : 1u;
#if CV_WIDE && CV_TRUST && defined(GV_HAS_FIT)
                        uint32_t dmov = cv_mv_dmov < 0xFFFFu ? cv_mv_dmov : 0xFFFFu;
                        fwhy |= 0x8000u | (dmov << 16);
                        cv_mv_dmov = 0u;
#endif
                        gv_mvfg_fail_why(fwhy);
                    }
                    cv_mv_why = 0;
#endif
#if CV_TRUST && defined(GV_HAS_FIT)
                    gv_mvfg_invalid_gen(cv_mv_pgen);
#else
                    gv_mvfg_invalid();
#endif
                }
            }
        }
    }
    cv_mv_pend = 0;
#endif
#ifdef CV_OTABLE
    if (late) cv_own_pend_active = 0u;   /* cv_two_assume has done the rest, and the newer canvas went on from there */
    if (cv_own_pend_active) {
        cv_own_enc_stale = (cv_own_pend_tier == 2u) ? 1u : 0u;
        cv_own_zev_stale = (cv_own_pend_tier > 0u) ? 1u : 0u;
        if (reason == 0.f && cv_own_pend_tier > 0u) cv_own_pyr_seq = cv_pending_seq;
        cv_own_pend_active = 0u;
    }
#endif
    if (reason == 0.f && !cv_gov_pend_cold && (!cv_two_on || cv_pend_tier == cv_gov_tier) && !cv_pend_keep   /* two_canvas: a step may lie between; a pair left out was counted then */
#if CV_C236
        && !cv_pend_c236x   /* a shadow check on the 2.36 tier's ladder: not the tier's cost */
#endif
        ) {
        uint32_t est_us = cv_pend_order == cv_mv_order ? 2000u : 5500u;
#if CV_C236
        if (cv_pend_c236) est_us = 3000u;   /* a 2.36 frame: route 0 (no game vectors), measured like every tier */
#endif
#ifdef CV_OTABLE
        if (cv_pend_order == cv_lite_order) est_us = 2800u;
        else if (cv_pend_order == cv_cheap_order) est_us = 1500u;
#if CV_MV_FG && CV_TRUST
        else if (cv_pend_order == cv_sh_lite_order) est_us = 2800u;
        else if (cv_pend_order == cv_sh_cheap_order) est_us = 1500u;
#endif
#endif
        uint32_t gpu_us = cv_rate ? (uint32_t)((gov_ticks * 1000ull) / cv_rate) : est_us;
        uint32_t slk_us = cv_rate ? (uint32_t)((fence * 1000ull) / cv_rate) : 0u;
        uint32_t route = cv_pend_order ? 1u : 0u;   /* NULL: the base own-flow order */
#ifdef CV_OTABLE
        if (cv_pend_order == cv_lite_order || cv_pend_order == cv_cheap_order) route = 0u;
#endif
#if CV_MV_FG && CV_TRUST
        if (cv_pend_order == cv_sh_order) route = 0u;
#ifdef CV_OTABLE
        if (cv_pend_order == cv_sh_lite_order || cv_pend_order == cv_sh_cheap_order) route = 0u;
#endif
#endif
        uint32_t gt0 = cv_gov_tier;
        cv_gov_route(route);
        cv_gov_sample(sceKernelGetProcessTime(), cv_pending_dt, gpu_us, slk_us);
        cv_gov_c236_track(gt0);
    }
    if (studied) {   /* and no frame of the windows either */
        __atomic_store_n(&cv_pending_seq, 0, __ATOMIC_RELEASE);
        return;
    }
    if (cv_pend_lost) {   /* PICTURES: the copy behind a skip. cut_pause compares it with the last canvas all the same */
        cv_still = 0u;
#if CV_EDGE_HISTORY
        cv_still = *((const volatile float *)ev_reset + 2) == 0.f;
#if CV_C236
        if (cv_pend_c236) cv_still = 0u;   /* the net did not run */
#endif
#endif
        if (!cv_still && cv_pend_tier == cv_gov_tier) cv_gov_lose_frame(cv_pending_dt);
    } else if (!cv_gov_pend_cold && (reason <= 1.f || cv_pending_load)) cv_still = reason != 0.f;
    cv_lr_done++;
    if (reason == 1.f || (reason != 0.f && cv_pending_load)) { cv_copies_static++; cv_lr_still++; }   /* GOVBUSY4: static-scene and menu/loading-gate (#81) copies are intentional, not failed generation */
    else if (reason != 0.f) cv_lr_copies++;
    if (reason != 0.f) {
        __atomic_add_fetch(&cv_np_gpu_copies, 1u, __ATOMIC_RELAXED);
        cv_copies++;
        if (!late) cv_last_dt = 0;
        if (cv_copies == 1 || (cv_pending_seq % CV_WINDOW) == 0)
            lg("CANVAS: real B copied to mid, reset=%u seq=%u\n", (unsigned)reason, cv_pending_seq);
    } else if (!cv_reported_mid) {
        lg("CANVAS: computed midpoint completed seq=%u scanout_idx=%u\n", cv_pending_seq, cv_pending_mid);
        cv_reported_mid = 1;
    }
#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE
    shot_on_gpu_done(cv_pending_seq, (reason > 0.f && reason < 1000.f) ? (uint32_t)reason : 0u);
#endif
    __atomic_store_n(&cv_pending_seq, 0, __ATOMIC_RELEASE);
    if (++cv_samples < CV_WINDOW || cv_last_cpu <= cv_first_cpu || cv_last_gpu <= cv_first_gpu) return;
    double freq = (double)(cv_last_gpu - cv_first_gpu) * 1000.0 / (double)(cv_last_cpu - cv_first_cpu);
    if (freq >= 1000.0 && freq <= 10000000.0) cv_rate = (uint32_t)(freq + .5);
    if (!cv_rate) return;
    double scale = (double)cv_rate * cv_samples;
    double total = 0;
    for (uint32_t i = 0; i < CV_COUNT; ++i) total += (double)cv_pass_ticks[i] / scale;
#if CV_C236
    total += (double)cv_c236_win / scale;   /* the 2.36 frames of the window (their retain_b is in its column) */
    cv_c236_win = 0;
#endif
    __atomic_store_n(&cv_lp_canvas_us, (uint32_t)(total * 1000.0), __ATOMIC_RELAXED);
    if (__atomic_load_n(&cv_gov_depth_on, __ATOMIC_RELAXED) && total > 0.0)
        cv_gov_depth_last_us = (uint32_t)(total * 1000.0);   /* GOVDEPTH2: the last known cost of this pool */
    double sg_ticks = (double)cv_pass_ticks[CV_WAIT_PASS];
#ifdef CV_OTABLE
    sg_ticks += (double)cv_pass_ticks[cv_lite_order[CV_LITE_WAIT]];
#endif
    lg("PASSES ms: mode %s canvas %.3f fence %.3f screen_gather %.3f retain_b %.3f frames %u real_copies %u pool %s gpu_busy_skips %u"
       " | gov tier %u is60 %u free %u bound %u seen %u blocks %u | stuck frames %u\n",
       canvas_mode_name(), total, (double)cv_fence_ticks / scale, sg_ticks / scale,
       (double)cv_pass_ticks[CV_RETAIN_PASS] / scale, cv_samples, cv_copies,
       g_cv_lite == 0 ? "full" : g_cv_lite == 1 ? "lite history (weights+code in flex)" :
       g_cv_lite == 2 ? "lite ring (weights+code in flex)" : g_cv_lite == 3 ? "pc-lite Y + CoCg history (DirectMemory)" :
       "pc-lite ring (DirectMemory)", cv_busy_skips, cv_gov_tier, cv_gov_is60, cv_gov_free, cv_gov_bound, cv_gov_calls, cv_gov_nblk, cv_stuck_n);
    cv_gov_calls = 0u;
    if (cv_two_on)
        lg("TWO CANVASES: %u went behind another one, %u pairs left out for a queue too long, %u times a full GPU, %u labels lost, %u frames without a picture of ours\n",
           cv_tc.sent, cv_tc.left, cv_tc.full, cv_tc.lost, cv_gov_lost_n);
    if (cv_two_held)
        lg("TWO CANVASES, a held game: %u pairs left out so that the game loses no refresh (the next one has its vectors) | the GPU is %.1f ms ahead of the display%s, a frame and its canvas take %.1f ms, the canvas %.1f\n",
           cv_th.kept, cv_th.ahead / 1000.0, cv_th.known ? "" : " (not known)", cv_th.work / 1000.0, cv_th.own / 1000.0);
    if (cv_lt_on)
        lg("LIGHT PASS: %u of %u frames without the net, %u times down, %u tries of the net failed, the pause is %u frames\n", cv_lt.lights, cv_lt.frames, cv_lt.downs, cv_lt.fails, cv_lt.hold);
    cv_lt.lights = cv_lt.frames = cv_lt.downs = cv_lt.fails = 0u;
    cv_gov_lost_n = 0u;
#if CV_MV_FG
    if (cv_mvn_used || cv_mvn_bad || cv_mvn_sure)
        lg("CANVAS: game vectors used %u frames (check good %u, no evidence %u, failed %u), own flow %u (of %u), sure %u\n",
           cv_mvn_used, cv_mvn_good, cv_mvn_neutral, cv_mvn_bad,
           cv_samples > cv_mvn_used ? cv_samples - cv_mvn_used : 0u,   /* used is counted at the build, the window at the harvest: one more at times */
           cv_samples, cv_mvn_sure);
#if CV_TRUST
    if (cv_mvn_shadow) gv_mvfg_window(cv_mvn_shadow, cv_mvn_good, cv_mvn_neutral, cv_mvn_bad, cv_mv_quiet);
    cv_mvn_shadow = 0;
#endif
    cv_mvn_used = cv_mvn_good = cv_mvn_neutral = cv_mvn_bad = cv_mvn_sure = 0;
#if CV_PC
    if (cv_pcn_used || cv_pcn_noa)
        lg("CANVAS: pcnet vq made %u frames, gather %u frames for want of A's vectors / depth (of %u)\n",
           cv_pcn_used, cv_pcn_noa, cv_samples);
    cv_pcn_used = cv_pcn_noa = 0;
#endif
#endif
#if CV_C2
    if (cv_c2_used)
        lg("CANVAS: c2_nonvec made %u frames (%u cold, out=%s, c2_out %.3f ms) of %u\n",
           cv_c2_used, cv_c2_cold_n, __atomic_load_n(&cv_c2_bic, __ATOMIC_ACQUIRE) ? "bicubic" : "bilinear",
           (double)cv_pass_ticks[cv_c2_order[CV_C2_WAIT]] / scale, cv_samples);
    cv_c2_used = cv_c2_cold_n = 0;
#endif
#if CV_CAMMV
    if (cv_cam_frames) {
        lg("CANVAS: cam_mv camera frames %u (used %u, shadow %u), xcam8 %.3f ms, confirmed %u (check good %u, no evidence %u, "
           "bad %u in the window)\n", cv_cam_frames, cv_cam_used, cv_cam_shadow_n,
           cv_cam_tn && cv_rate ? (double)cv_cam_ticks / ((double)cv_rate * cv_cam_tn) : 0.0, cv_cam_conf, cv_cam_wgood,
           cv_cam_wneutral, cv_cam_wbad);
        if (cv_cam_frozen) lg("CANVAS: cam_mv %u frozen-vector checks (image moves, |v| < 0.5)\n", cv_cam_frozen);
        canvas_cam_window(1);
    } else if (cv_cam_conf) {
        canvas_cam_window(0);
    }
    cv_cam_frozen = 0;
    cv_cam_frames = cv_cam_used = cv_cam_shadow_n = 0; cv_cam_ticks = 0; cv_cam_tn = 0;
#endif
#if CV_EGOMO
    if (cv_ego_frames) {
        double ego_ms = (cv_ego_tn && cv_rate) ? (double)cv_ego_ticks / ((double)cv_rate * cv_ego_tn) : 0.0;
        lg("CANVAS: egomo frames %u (used %u, shadow %u), egomo %.3f ms, confirmed %u (check good %u, no evidence %u, "
           "bad %u in the window)\n", cv_ego_frames, cv_ego_used, cv_ego_shadow_n,
           ego_ms, cv_ego_conf, cv_ego_wgood, cv_ego_wneutral, cv_ego_wbad);
        {
            uint32_t cpu_us = 0u, cpu_max = 0u, cpu_n = 0u;
            gv_egomo_cpu_stats(&cpu_us, &cpu_max, &cpu_n);
            double ps = (cv_ego_pn && cv_rate) ? 1.0 / ((double)cv_rate * (double)cv_ego_pn) : 0.0;
            lg("EGOMO pass: pyr %.3f bm %.3f solve1 %.3f solve2 %.3f ref %.3f vec %.3f bar %.3f cpu %.2f (max %.2f, fits %u)\n",
               ps * (double)cv_ego_pticks[0], ps * (double)cv_ego_pticks[1],
               ps * (double)cv_ego_pticks[2], ps * (double)cv_ego_pticks[3],
               ps * (double)cv_ego_pticks[5], ps * (double)cv_ego_pticks[4],
               ps * (double)cv_ego_bticks,
               cpu_n ? (double)cpu_us / (1000.0 * (double)cpu_n) : 0.0,
               (double)cpu_max / 1000.0, cpu_n);
        }
        canvas_ego_window(1);
    } else if (cv_ego_conf) {
        canvas_ego_window(0);
    }
    cv_ego_frames = cv_ego_used = cv_ego_shadow_n = 0; cv_ego_ticks = 0; cv_ego_tn = 0;
    memset(cv_ego_pticks, 0, sizeof(cv_ego_pticks)); cv_ego_bticks = 0; cv_ego_pn = 0;
#endif
#if CV_DEPTH_FG
    if (cv_zn_read || cv_zn_bad)
        lg("CANVAS: game depth %u frames read, %u used by depth_mbs, %u implausible (of %u)\n", cv_zn_read, cv_zn_used,
           cv_zn_bad, cv_samples);
    cv_zn_read = cv_zn_used = cv_zn_bad = 0;
#endif
    if (g_log) {
        for (uint32_t i = 0; i < CV_COUNT; i += 8u) {
            char line[240] = {0};
            size_t at = 0;
            for (uint32_t j = i; j < CV_COUNT && j < i + 8u; ++j) {
                int written = snprintf(line + at, sizeof(line) - at, "%s %.3f ", cv_pass[j].name, (double)cv_pass_ticks[j] / scale);
                if (written < 0 || (size_t)written >= sizeof(line) - at) break;
                at += (size_t)written;
            }
            lg("NET pass: %s\n", line);
        }
    }
    memset(cv_pass_ticks, 0, sizeof(cv_pass_ticks));
    cv_gov_copies_window();
    cv_samples = cv_copies = cv_busy_skips = 0;
    cv_copies_static = cv_win_stall = 0u;
    cv_fence_ticks = 0;
}

// loading-screen gate (#81, gv.h gv_loading_now): 1 = armed for this title (plugin_load: load_gate_mode, flag file
// /data/bb_probe/load_gate; default the CUSA18723 family only, "0" off, "all" every title)
static int g_load_gate = 0;
/* A hitch: the frame took much longer or shorter than the ones before it (a stall, another rate). Its pair is made of copies of the real
   frame. It has to differ from both of the last two: frames that come long and short in turn are a pace, no hitch. We make such a turn
   ourselves: a pair of copies costs the GPU 5..10 ms less, a game that waits for the GPU comes that much earlier with its next frame,
   the one behind that is late again and was the next hitch. Half of all pairs were copies until the scene changed (console 2026-12-23,
   x4: frames of 24 and 43 ms, 45 copies of 90; x2 in many runs before). Such a turn stays under 50 ms: a longer frame is a stall each time.
   A frame that makes up for the late one before it is none either: the two took as long as two frames of the pace (a game with its own
   60 fps beat, 6 ms late: 23 and 10 ms). */
static int cv_dt_step(uint32_t dt_us, uint32_t from_us)
{
    return (uint64_t)dt_us * 100u < (uint64_t)from_us * 67u || (uint64_t)dt_us * 100u > (uint64_t)from_us * 150u;
}
static int cv_caught_up(uint32_t dt_us, uint32_t late_us, uint32_t pace_us)
{
    uint32_t took = late_us + dt_us, two = 2u * pace_us;
    return late_us > pace_us && late_us <= 50000u && (took > two ? took - two : two - took) * 100u <= two * 15u;
}
static int cv_hitch(uint32_t dt_us)
{
    uint32_t before = cv_dt_seen[0];
    cv_dt_seen[0] = cv_dt_seen[1]; cv_dt_seen[1] = dt_us;
    if (cv_fill60) return dt_us > 58000u;   /* one and two refreshes in any order are its rule */
    return dt_us > 66667u || (cv_last_dt && cv_dt_step(dt_us, cv_last_dt) && (dt_us > 50000u || !before || (cv_dt_step(dt_us, before) && !cv_caught_up(dt_us, cv_last_dt, before))));
}

#if CV_DEPTH_FG && defined(GV_HAS_ZNOISE)
/* ZNOISE, a look (gv_zfg_look): after the last pass of the frame depth_near runs once more, on the real words of the surface gv names (the
   target, or a copy of it). Nobody else sees them: it has a table of its own, a window of the canvas table with the depth T#, the two flags and the output (its base is
   moved back, so the shader finds the window at the usual offsets), and it writes into A's depth, which no pass needs any more and
   the next frame overwrites. A copy goes into the bytes of gmv_key, as dead by then. canvas_harvest counts there */
#define CV_LOOK_TAB CV_DCB_END                                      /* free up to 0x7400 (main.c, canvas osd tables) */
#define CV_LOOK_AT (CV_BUFFER_BASE + CV_DEPTH_A_INDEX * 16u)        /* depth_a, depth_b, zflags, ztex, gtable flags */
#define CV_LOOK_BYTES (CV_GTABLE + 16u - CV_LOOK_AT)
_Static_assert(CV_LOOK_AT < CV_ZFLAGS && CV_ZFLAGS < CV_ZTEX && CV_ZTEX < CV_GTABLE && CV_LOOK_BYTES <= 0x80u && CV_LOOK_TAB + 0x100u <= 0x7400u &&
               CV_DEPTH_B_INDEX == CV_DEPTH_A_INDEX + 1u, "table window of a look");
static uint32_t *canvas_look(uint32_t *p, uint8_t *page, const uint32_t *t, uint32_t look_t[2][8], int n, int look_rev, uint32_t zslot,
                             uint64_t copy, uint64_t gb)
{
    uint32_t z = 0u;
    uint64_t table = (uint64_t)(uintptr_t)t;
    while (z < CV_COUNT && strcmp(cv_pass[z].name, "depth_near") != 0) z++;
    if (z == CV_COUNT) return p;
    SET_PASS(cv_pass[z].offset, cv_pass[z].r1, cv_pass[z].r2);
    for (int j = 0; j < n; ++j) {
        uint32_t *w = (uint32_t *)(page + CV_LOOK_TAB + (uint32_t)j * 0x80u);
        uint64_t base = (uint64_t)(uintptr_t)w - CV_LOOK_AT;
        memcpy(w, t + CV_LOOK_AT / 4u, CV_LOOK_BYTES);
        make_v(w + 4, j ? copy : cv_addr(CV_DEPTH_OTHER(zslot)), CV_DEPTH_BYTES);
        memcpy(w + (CV_ZTEX - CV_LOOK_AT) / 4u, look_t[j], 32u);
        w[(CV_ZFLAGS - CV_LOOK_AT) / 4u + 2u] = (uint32_t)(look_rev != 0);
        w[(CV_GTABLE - CV_LOOK_AT) / 4u] = 0u;                      /* no F1q index */
        *p++ = PKT3(0x76, 3, 1); *p++ = 0x240; *p++ = (uint32_t)base; *p++ = (uint32_t)(base >> 32);
        *p++ = PKT3(0x15, 4, 1); *p++ = cv_pass[z].gx; *p++ = cv_pass[z].gy; *p++ = 1; *p++ = 1;
    }
    PASS_BARRIER();
    *p++ = PKT3(0x76, 3, 1); *p++ = 0x240; *p++ = (uint32_t)table; *p++ = (uint32_t)(table >> 32);
    return p;
}
#endif

#if CV_MV_FG && CV_PC && defined(CV_FLOW_T_PASS)
/* x3 / x4 in the net order, in place of pc_out: pc_still once, then pc_out_t for the first and the last generated frame
   (ft_ctrl[0 / 1] and the T#s mid0 / mid1, as flow_t + gather_t have them) and for the middle one of x4 (ft_ctrl[2], pc_out's T#) */
static uint32_t *canvas_net_phases(uint32_t *p, uint64_t gb, uint32_t n_mids, int layers)
{
#define CV_RUN_PASS(i) do { SET_PASS(cv_pass[i].offset, cv_pass[i].r1, cv_pass[i].r2); \
    *p++ = PKT3(0x15, 4, 1); *p++ = cv_pass[i].gx; *p++ = cv_pass[i].gy; *p++ = 1; *p++ = 1; PASS_BARRIER(); } while (0)
    uint32_t v = CV_720_COUNT;
    if (g_cv_720) for (v = 0u; v < CV_720_COUNT && cv_720_of[v] != CV_PC_OUT_T_PASS; ++v) {}
    CV_RUN_PASS(CV_PC_STILL_PASS);
    if (layers) CV_RUN_PASS(CV_PC_T_PREP_PASS);
    for (uint32_t m = 0u; m < n_mids; ++m) {
        if (layers) {   /* who lands where at this t, with which vector, and what every source may show there */
            *p++ = PKT3(0x76, 2, 1); *p++ = 0x242; *p++ = m;
            CV_RUN_PASS(CV_PC_T_SPLAT_PASS);
            CV_RUN_PASS(CV_PC_T_RES_PASS);
            CV_RUN_PASS(CV_PC_T_LAY_PASS);
        }
        if (!m || layers) {
            if (v < CV_720_COUNT) SET_PASS(cv_pass720[v].offset, cv_pass720[v].r1, cv_pass720[v].r2);
            else SET_PASS(cv_pass[CV_PC_OUT_T_PASS].offset, cv_pass[CV_PC_OUT_T_PASS].r1, cv_pass[CV_PC_OUT_T_PASS].r2);
        }
        *p++ = PKT3(0x76, 2, 1); *p++ = 0x242; *p++ = m;
        *p++ = PKT3(0x15, 4, 1); *p++ = v < CV_720_COUNT ? cv_pass720[v].gx : cv_pass[CV_PC_OUT_T_PASS].gx;
        *p++ = v < CV_720_COUNT ? cv_pass720[v].gy : cv_pass[CV_PC_OUT_T_PASS].gy; *p++ = 1; *p++ = 1;
        PASS_BARRIER();
    }
    return p;
}
#endif

static void canvas_submit_error(int32_t status);

/* The canvas frame has been pending for CV_STUCK_FRAMES game frames or more. canvas_harvest waits for its label and its
   timestamps; when they never come (console 2026-12-24, CUSA00512: native for the rest of the session, the game's own
   flips went on) the pair is given up, but only once the GPU is provably past it. Two passes: the first may have begun
   before the count was noted. Without GPU flips (VideoOut) there is no such proof: native, as before */
static void canvas_stuck_check(void)
{
    uint32_t passed = __atomic_load_n(&cv_gpu_passed, __ATOMIC_ACQUIRE);
    if (cv_busy_run == CV_STUCK_FRAMES) {
        cv_stuck_passed = passed;
        cv_stuck_n++;
        volatile uint64_t *t = (volatile uint64_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES + CV_STAMPS);
        lg("CANVAS: canvas frame seq %u still on the GPU after %u frames: native frames until it finishes (slot %u label %u "
           "stamp first %llu last %llu of %u, wait pass %u, tier %u, %s, control block in %s)\n", cv_pending_seq, cv_busy_run,
           cv_pending_slot, cv_label ? *cv_label : 0u, (unsigned long long)t[0], (unsigned long long)t[cv_pend_count],
           cv_pend_count, cv_pend_wait, cv_gov_tier, cv_last_used_c236 ? "2.36 passes" : "net passes",
           cv_ctl_phys < 0 ? "FlexibleMemory" : "DirectMemory");
        return;
    }
    if (passed - cv_stuck_passed < 2u) return;
    lg("CANVAS: canvas frame seq %u given up after %u frames, the GPU is past it (label %u): FG goes on, stuck frames %u\n",
       cv_pending_seq, cv_busy_run, cv_label ? *cv_label : 0u, cv_stuck_n);
    cv_busy_run = 0;
    cv_gov_busy = 0u;   /* a lost frame says nothing about GPU load */
    __atomic_store_n(&cv_next_seq, 0, __ATOMIC_RELEASE);   /* the GPU is past both */
    canvas_submit_error(0);
    if (++cv_lost_n == CV_LOST_MAX) {   /* it keeps happening: each time costs seconds of FG, so stop trying */
        lg("CANVAS: %u canvas frames never reported back: native only for this session\n", cv_lost_n);
        __atomic_store_n(&cv_fault, 1, __ATOMIC_RELEASE);
    }
}

/* TWO CANVASES: what a pending canvas leaves for its harvest. All of it is written at the end of a build and by the 2.36 tier's emit, read by
   the harvest, and by the next build as "the frame before". */
#define CV_PEND_CORE(X) X(cv_pending_mid) X(cv_pending_dt) X(cv_pending_load) X(cv_gov_pend_cold) X(cv_pend_order) X(cv_pend_count) \
    X(cv_pend_wait) X(cv_cpu) X(cv_pend_behind) X(cv_pend_alone) X(cv_pend_rep) X(cv_pend_tier) \
    X(cv_pend_lost) X(cv_pend_keep)
#if CV_C236
#define CV_PEND_C236(X) X(cv_pend_c236) X(cv_pend_c236x) X(cv_c236_ordp) X(cv_c236_zcp) X(cv_c236_tb_fc) X(cv_c236_tb_fp) X(cv_c236_tb_sent)
#if CV_CAMCAP
#define CV_PEND_CAMCAP(X) X(cv_c236_cv_pend) X(cv_c236_cvv_seq) X(cv_c236_cvv_gen) X(cv_c236_cr_seq) X(cv_c236_cr_l2) X(cv_c236_cr_l2p) \
    X(cv_c236_cr_fc) X(cv_c236_cr_zb)
#else
#define CV_PEND_CAMCAP(X)
#endif
#else
#define CV_PEND_C236(X)
#define CV_PEND_CAMCAP(X)
#endif
#ifdef CV_OTABLE
#define CV_PEND_OWN(X) X(cv_own_pend_active) X(cv_own_pend_tier)
#else
#define CV_PEND_OWN(X)
#endif
#if CV_MV_FG
#define CV_PEND_MV(X) X(cv_mv_pend)
#if CV_TRUST
#define CV_PEND_TRUST(X) X(cv_mv_spend) X(cv_mv_pid) X(cv_mv_pgen) X(cv_mv_hear)
#else
#define CV_PEND_TRUST(X)
#endif
#if CV_WIDE
#define CV_PEND_WIDE(X) X(cv_mv_wpend) X(cv_mv_wpgen)
#else
#define CV_PEND_WIDE(X)
#endif
#if CV_WIDE && defined(GV_HAS_FIT)
#define CV_PEND_FIT(X) X(cv_mv_wpstrict)
#else
#define CV_PEND_FIT(X)
#endif
#else
#define CV_PEND_MV(X)
#define CV_PEND_TRUST(X)
#define CV_PEND_WIDE(X)
#define CV_PEND_FIT(X)
#endif
#if CV_CAMMV
#define CV_PEND_CAM(X) X(cv_cam_pend) X(cv_cam_spend)
#else
#define CV_PEND_CAM(X)
#endif
#if CV_EGOMO
#define CV_PEND_EGO(X) X(cv_ego_pend) X(cv_ego_spend) X(cv_ego_pprobe) X(cv_ego_pseq) X(cv_ego_spar)
#else
#define CV_PEND_EGO(X)
#endif
#if CV_DEPTH_FG
#define CV_PEND_Z(X) X(cv_zpend_read) X(cv_zpend_slot) X(cv_zpend_gen) X(cv_zpend_flat) X(cv_zpend_look)
#else
#define CV_PEND_Z(X)
#endif
#if CV_C2
#define CV_PEND_C2(X) X(cv_c2_pend)
#else
#define CV_PEND_C2(X)
#endif
#if CV_CFZ
#define CV_PEND_CFZ(X) X(cv_cfz_pend)
#else
#define CV_PEND_CFZ(X)
#endif
#define CV_PEND_ALL(X) CV_PEND_CORE(X) CV_PEND_C236(X) CV_PEND_CAMCAP(X) CV_PEND_OWN(X) CV_PEND_MV(X) CV_PEND_TRUST(X) CV_PEND_WIDE(X) \
    CV_PEND_FIT(X) CV_PEND_CAM(X) CV_PEND_EGO(X) CV_PEND_Z(X) CV_PEND_C2(X) CV_PEND_CFZ(X)
#define CV_PEND_FIELD(v) __typeof__(v) v;
typedef struct { CV_PEND_ALL(CV_PEND_FIELD) } CvPend;
#undef CV_PEND_FIELD
static CvPend cv_next, cv_older;   /* the newer canvas; the older one while the newer is built */
static int cv_two_behind;          /* this build goes behind a canvas that still waits */
static void cv_pend_save(CvPend *r)
{
#define X(v) r->v = v;
    CV_PEND_ALL(X)
#undef X
}
static void cv_pend_load(const CvPend *r)
{
#define X(v) v = r->v;
    CV_PEND_ALL(X)
#undef X
}

/* The older canvas is through, or lost: the newer one takes its place. */
static void canvas_harvest_two(void)
{
    canvas_harvest();
    uint32_t seq = cv_next_seq;
    if (!seq) return;
    if (cv_pending_seq) {
        if (cv_next_open()) return;
        /* the ring is in order: the newer one is through, so the GPU is past the older one, whose label or stamps never came */
        if (++cv_tc.lost <= 20u)
            lg("CANVAS: canvas frame seq %u never reported back, the one behind it (seq %u) did: dropped\n", cv_pending_seq, seq);
        canvas_invalidate();
    }
    cv_pend_load(&cv_next);
    cv_label = cv_next_label;
    cv_pending_slot = cv_next_slot;
    __atomic_store_n(&cv_pending_seq, seq, __ATOMIC_RELEASE);
    __atomic_store_n(&cv_next_seq, 0, __ATOMIC_RELEASE);
    canvas_harvest();
}

/* May this frame go behind the canvas that still waits? TC_GO: yes. TC_ONE: native, as without the flag. TC_LEAVE: native, the queue is too long.
   TC_KEEP: native too, but a canvas without a picture goes behind: the next pair has its A, with vectors and depth, and is no copy. */
static int cv_two_ask(uint32_t slot, uint32_t n_mids, uint32_t route, uint32_t seq)
{
    uint32_t vb_us = __atomic_load_n(&cv_gov_vb_us, __ATOMIC_RELAXED), idle = __atomic_load_n(&cv_want_idle, __ATOMIC_RELAXED);
    if (!cv_two_on) return TC_ONE;
    if (idle) { __atomic_store_n(&cv_want_idle, idle - 1u, __ATOMIC_RELAXED); return TC_ONE; }
    /* x2 at 60 Hz, flips on the GPU: with VideoOut's own flips the hook waits a refresh for the canvas, from 100 Hz on it waits for a finished one.
       A held game: only with two_held. One that is held before its submit never gets a longer queue short again (cadence rig: 59.9 -> 49 pictures/s) */
    if (!cv_two_free || cv_next_seq || cv_pend_alone || slot == cv_pending_slot || n_mids != 1u || route != 1u || vb_us < 12500u || cv_plan_multi || cv_fill60 ||
        cv_keep_only || cv_gov_tier == CV_GOV_OFF) return TC_ONE;
#if CV_C2
    if (canvas_c2_active()) return TC_ONE;   /* its next frame starts from what the harvest finds */
#endif
#if CV_DEPTH_FG && defined(GV_HAS_ZLOOKING)
    if (gv_zfg_looking()) return TC_ONE;     /* canvas_look writes into the depth of the frame before */
#endif
    if (cv_tc_tier != cv_gov_tier) { cv_tc_tier = cv_gov_tier; tc_again(&cv_tc); }
    const int go = tc_ask(&cv_tc, sceKernelGetProcessTime(), 2u * vb_us);
    if (go == TC_LEAVE) return cv_two_held ? TC_KEEP : go;
    return cv_two_free == 2 ? th_ask(&cv_th, seq, cv_pend_keep != 0u, vb_us) : go;
}

/* LIGHT PASS (light_pass.h): once for every canvas, before its passes are chosen */
static void cv_light(uint32_t n_mids, uint32_t dt_us)
{
    const uint32_t vb_us = __atomic_load_n(&cv_gov_vb_us, __ATOMIC_RELAXED);
    if (!cv_lt_on) return;
    if (n_mids != 1u || vb_us < 12500u || cv_plan_multi || cv_fill60 || cv_gov_tier != CV_GOV_FULL || cv_gov_probing || cv_gov_own60_was || g_cv_lite >= 3 || !cv_gov_net) {
        lt_reset(&cv_lt);   /* no net to leave out, or another rule has its hand on the passes */
        return;
    }
    /* STEP: a game with two buffers loses a refresh of its own instead. Everywhere else a late frame is the budget governor's */
    const uint32_t n = cv_lt.n + 1u, lost = lt_bits(cv_lt.hist) + 1u;
    const int late = cv_gov_step_on() && dt_us > vb_us * 5u / 2u && dt_us <= 100000u;
    if (!lt_frame(&cv_lt, late, __atomic_load_n(&cv_lp_fence_us, __ATOMIC_RELAXED))) return;
    if (cv_lt.light)
        lg("LIGHT PASS: %u of the last %u canvases %s: the game's vectors without the net, the net is tried again after %u frames\n", lost, n < 32u ? n : 32u,
           cv_lt.by_late ? "made the game a refresh late" : "were still on the GPU at the next frame, two pairs lost each time", cv_lt.hold);
    else if (cv_lt.trying) lg("LIGHT PASS: no pair lost in the last %u frames: the net is tried\n", n < 32u ? n : 32u);
    else lg("LIGHT PASS: as many frames late without the net: not our work, the net is back, not asked again for %u frames\n", cv_lt.rest);
}

/* The frame before is not harvested yet: what its harvest leaves for this one, as far as the CPU knows it. */
static void cv_two_assume(void)
{
    if (cv_pend_rep) cv_last_dt = 0;
#ifdef CV_OTABLE
    if (cv_own_pend_active) {
        cv_own_enc_stale = cv_own_pend_tier == 2u;
        cv_own_zev_stale = cv_own_pend_tier > 0u;
        cv_own_pyr_seq = 0u;   /* a picture that stood still has built none: it is built again */
    }
#endif
#if CV_DEPTH_FG
    /* its depth is as good as the one before it, or the net would never see two in a row. When it is not, the harvest takes that back */
    if (cv_zpend_read && cv_zok_seq && cv_zok_gen == cv_zpend_gen && cv_pending_seq - cv_zok_seq <= 2u) cv_zok_seq = cv_pending_seq;
#endif
}

/* The end of a canvas that may get one behind it: what its harvest reads out of the pool goes into the slot. *kept: it is there. */
static uint32_t *cv_two_keep(uint32_t *p, uint8_t *page, uint64_t pool, int stats, uint64_t zcm, uint32_t *kept)
{
    const struct { uint64_t from; uint32_t to, bytes; } c[4] = {
        { pool + CV_O(RESET), CV_EV_OFF, 12u },
#if CV_MV_FG
        { stats ? pool + CV_O(GMV_STATS) : 0u, CV_EV_STATS, CV_GMV_STATS_BYTES },
#endif
        { zcm, CV_EV_ZCM, 64u },
        { zcm ? zcm + 0x88F00u : 0u, CV_EV_ZCM + 64u, 4u },
    };
    (void)stats;
    /* 7 + 4 x 7 for this, 84 for the end of the list, 4 x 33 for the overlay's passes (main.c) */
    *kept = (uint32_t)((uint8_t *)p - page) + (35u + 84u + 132u) * 4u <= CV_EV_OFF;
    if (!*kept) return p;
    *p++ = PKT3(0x58, 6, 0); *p++ = 0x80c40000u; *p++ = 1; *p++ = 0; *p++ = 0; *p++ = 0; *p++ = 0x0au;   /* L2 to memory: the CP reads there */
    for (uint32_t i = 0; i < 4u; ++i) {
        if (!c[i].from) continue;
        uint64_t to = (uint64_t)(uintptr_t)(page + c[i].to);
        *p++ = PKT3(0x50, 6, 0);   /* DMA_DATA, memory to memory */
        *p++ = 0x80000000u; *p++ = (uint32_t)c[i].from; *p++ = (uint32_t)(c[i].from >> 32) & 0xFFFFu;
        *p++ = (uint32_t)to; *p++ = (uint32_t)(to >> 32) & 0xFFFFu; *p++ = 0x40000000u | c[i].bytes;
    }
    return p;
}
_Static_assert(CV_GMV_STATS_BYTES <= CV_DCB_END - CV_EV_STATS, "two_canvas: the vector check fits");

#ifdef CV_VPROBE
/* STUDY: the budget governor has FG off for the cost of the own flow, and the vectors that would end that are not looked for, because the frames that look for them
   are those with FG. So while a target is in the check a frame now and then is measured and not shown: the shadow order of the cheapest tier without the passes that
   write or hand on a picture. Its A is the game's own last picture, still whole in the buffer that is on the screen, so no frame in front of it has work.
   Console (1228, CUSA02532, the same passes): 2.00 ms with hud_anchor 0.147 and retain_b 0.172, which are left out here: 1.68. One in CV_ST_GAP frames at most: 0.42 a
   frame, and never two in a row. Whose frames are late behind it? When the two behind such a frame are late more often than the others by an eighth, the gap
   doubles, up to CV_ST_MOST; the player's frames come first */
static void canvas_study_note(uint32_t seq, uint32_t dt_us)   /* every frame while FG is off: what do they cost the game */
{
    const uint32_t t = cv_gov_cur_tnat, late = t && dt_us > t + t / 4u;
    if (!cv_st_last || dt_us > 100000u) return;
    if (seq - cv_st_last <= 2u) { cv_st_near++; cv_st_near_late += late; } else { cv_st_far++; cv_st_far_late += late; }
    if (cv_st_n < CV_ST_WIN) return;
    const uint32_t a = cv_st_near ? cv_st_near_late * 64u / cv_st_near : 0u, b = cv_st_far ? cv_st_far_late * 64u / cv_st_far : 0u;
    const uint32_t was = cv_st_gap;
    if (a >= b + 8u) { if (cv_st_gap < CV_ST_MOST) cv_st_gap *= 2u; }
    lg("CANVAS: STUDY %u frames without a picture so far, FG is paused: %u us each on the GPU, one in %u; late behind them %u of %u, else %u of %u%s\n", cv_st_all,
       cv_st_done && cv_rate ? (uint32_t)(cv_st_ticks * 1000ull / cv_rate / cv_st_done) : 0u, was, cv_st_near_late, cv_st_near, cv_st_far_late, cv_st_far,
       cv_st_gap != was ? ": less often" : "");
    cv_st_n = cv_st_near = cv_st_near_late = cv_st_far = cv_st_far_late = 0u;
}
/* tier OFF by a verdict, a frame without anything of ours: 1 = this one may be studied */
static int canvas_study_ask(uint32_t seq, uint32_t route, uint32_t n_mids, uint32_t dt_us, int ring)
{
    uint64_t name = 0ull;
    if (cv_gov_meas || cv_gov_pin || cv_gov_own60_was || cv_gov_planned || cv_fill60 || cv_gov_route_id || route != 1u || n_mids != 1u || g_cv_lite >= 3) return 0;
#if CV_C2
    if (canvas_c2_active()) return 0;
#endif
    const int s = gv_vprobe_study(&name);
    if (s == 2) cv_gov_proven(name); else cv_gov_new = 0ull;   /* the trust is gone, or another target is in the check: no reason any more */
    if (s != 1) return 0;
    canvas_study_note(seq, dt_us);
    return ring >= 0 && dt_us <= 66667u && !cv_pending_seq && seq - cv_st_last >= cv_st_gap && __atomic_load_n(&g_cv_gv_on, __ATOMIC_ACQUIRE);
}
#endif
static uint32_t canvas_build_locked(uint32_t **out, uint64_t B, const uint64_t *mid_addrs, uint32_t n_mids_out,
                                    uint32_t pitch, uint32_t tile, uint32_t slot, uint32_t seq, uint32_t dt_us,
                                    uint32_t route, int32_t handle, const uint32_t *mid_indices, const uint32_t *tail)
{
    uint32_t dfmt = __atomic_load_n(&g_t_dfmt, __ATOMIC_ACQUIRE), sfmt = __atomic_load_n(&g_cv_scanout_fmt, __ATOMIC_ACQUIRE);
    uint32_t b_index = g_flip_ring_cnt ? g_flip_ring_hist[(g_flip_ring_cnt - 1u) & 7u] : 0xFFFFu;   /* on_flip_2buf_track(B) ran just before */
    if (!seq || !B || !mid_addrs || !mid_indices || n_mids_out < 1u) return 0;
    if (n_mids_out > 3u) n_mids_out = 3u;
    for (uint32_t mi = 0u; mi < n_mids_out; ++mi)
        if (!mid_addrs[mi] || B == mid_addrs[mi]) return 0;
    uint64_t mid = mid_addrs[0];
    uint32_t mid_index = mid_indices[0];
#if CV_CAMCAP
    if (gv_camraw_on()) gv_camraw_seq(seq);   /* camraw (dev): this game frame's canvas seq */
#endif
    if (g_bw != 1920u || g_bh != 1080u || !cv_dfmt_ok(dfmt, sfmt) || pitch < 1920u || g_is_neo) {
        if (!__atomic_load_n(&g_mem_hibernating, __ATOMIC_ACQUIRE)) canvas_stop_note(pitch < 1920u ? 2u : 1u, pitch);
        return 0;
    }
    if (__atomic_load_n(&g_mem_hibernating, __ATOMIC_ACQUIRE) || !canvas_setup()) return 0;
    if (cv_stop_why) {
        lg("CANVAS: running again after %u native frames (%s)\n", cv_stop_n, canvas_stop_name(cv_stop_why));
        cv_stop_why = 0;
    }
    canvas_harvest_two();
    cv_gov_own60_step(sceKernelGetProcessTime());
#if CV_C2
    if (__atomic_load_n(&cv_c2_loading, __ATOMIC_SEQ_CST)) return 0;
#endif
    if (cv_gov_tier != CV_GOV_OFF) cv_gov_own_note(dt_us);   /* OWN30: every frame of the game, skipped ones and copies too */
    if (cv_two_free && route == 1u) cv_two_was = 1;
    int two = cv_pending_seq ? cv_two_ask(slot, n_mids_out, route, seq) : TC_ONE;
    if (two == TC_GO || two == TC_KEEP) {
        cv_pend_save(&cv_older);
        cv_two_behind = 1;
        cv_two_assume();
        if (two == TC_KEEP) {
            cv_keep_only = 1u;
            if (!cv_still) cv_gov_lose_frame(dt_us);   /* PICTURES */
        }
    } else if (two == TC_LEAVE) {   /* no sign of load */
        cv_busy_seq = seq;
        return 0;
#ifdef CV_VPROBE
    } else if (cv_pending_seq && cv_pend_keep == 2u) {   /* STUDY: behind the game's own work, as everything. No skip of ours, nothing was to be shown */
        if (cv_gov_tier == CV_GOV_OFF) {
            uint64_t name = 0ull;
            if (gv_vprobe_study(&name) == 2 && !cv_gov_route_id) cv_gov_proven(name);
            canvas_study_note(seq, dt_us);
            cv_gov_sample(sceKernelGetProcessTime(), dt_us, 0u, 0u);
            cv_gov_c236_track(CV_GOV_OFF);
        }
        cv_last_dt = dt_us;
        if (++cv_busy_run >= CV_STUCK_FRAMES) canvas_stuck_check();
        return 0;
#endif
    } else if (cv_pending_seq) {   /* the previous canvas frame is still on the GPU: native frame, the next one is cold */
        cv_busy_skips++;
        cv_busy_seq = seq;
        /* one tier cheaper, by the same list of tiers as the late-frame rule (review: pc-lite stepped to LITE here) */
        /* a leaky count (betafix2): +2 per skip, -1 per built frame. 4 skips in a row step down as before; a strict
           alternation (every second game frame native because ours is still on the GPU: every canvas frame cold, the
           2.36 tier re-entered each time) reaches it after 7 skips; one skip per two built frames never does */
        /* GOVBUSY: on the cheapest generating tier the rule goes on to OFF for every title, a 30 fps one too (the
           late-frame rule keeps off for 60 fps / pc-lite only). A skip means our previous frame did not even finish
           before the game's next flip; a strict alternation there makes every built frame cold, so it only copies the
           real frame (console 2026-11-27 CUSA10249: CHEAP, real_copies 89-90 of 90, gpu_busy_skips 45 of 90, 36 flips/s
           of which a third copies, no generated frame for the rest of the session). The late-frame rule never saw it:
           copy frames are not sampled. The probe up from OFF (15 s on time, doubling while it fails) tries again */
        uint32_t busy_next = cv_gov_busy_next();
        /* GOVBUSY5/7: after a busy step the next one needs CV_GOV_BUSY_WINS completed windows of CV_WINDOW built frames
           on the new tier (after the guard) with skips >= a third of built frames, except on a probe up from OFF (its
           own frames failed at once) and the 60 fps / pc-lite step to OFF (as before). Do not grow cv_gov_busy while
           blocked by the window gate, so a light window ending the episode starts clean at 0 */
        int busy_ok = !cv_gov_busy_stepped || cv_gov_probing || cv_gov_busy_wins >= CV_GOV_BUSY_WINS ||
                      (busy_next == CV_GOV_OFF && cv_gov_cheaper(cv_gov_tier) == CV_GOV_OFF);
        int busy_counts = cv_gov_depth_counts(dt_us);   /* GOVDEPTH: 1 without the flag */
        uint32_t passed = __atomic_load_n(&cv_gpu_passed, __ATOMIC_ACQUIRE);
        if (!cv_busy_run) cv_run_passed = passed;
        if (passed - cv_run_passed >= 2u) busy_counts = 0;   /* the GPU is past our frame: it is lost, not slow */
        /* PICTURES: a frame lost to the load of this tier: not to a label that never came, a canvas of the tier before, or somebody who wants the GPU quiet */
        int busy_loss = passed - cv_run_passed < 2u && cv_pend_tier == cv_gov_tier && !__atomic_load_n(&cv_want_idle, __ATOMIC_RELAXED);
        if (!cv_gov_busy_guard && busy_counts) {
            if (cv_gov_busy_stepped && !cv_gov_probing && cv_gov_tier < CV_GOV_OFF) cv_gov_busy_skips++;
            if (busy_ok) cv_gov_busy += 2u;   /* GOVBUSY5/7: not during the guard or before the new tier's windows */
        }
        if (cv_gov_busy >= 8u && busy_next == CV_GOV_OFF && busy_ok && busy_counts && !(cv_gov_probing && cv_gov_off_why == CV_GOV_WHY_NOTHING) &&
            !cv_gov_off_ok()) {   /* OWN30: such a pair is the real frame alone; when all are, cv_gov_copies_window ends it. A probe behind that fails here */
            cv_gov_busy = 0u;
            if (!cv_gov_busy_said) lg("CANVAS: budget governor: 4 gpu_busy_skips on the cheapest tier %u, but the pairs show more than the game alone: FG stays on\n", cv_gov_tier);
            cv_gov_busy_said = 1u;
        }
        if (cv_gov_busy >= 8u && busy_next != cv_gov_tier && busy_ok && busy_counts) {
            uint32_t prev = cv_gov_tier;
            if (cv_gov_src_n) {   /* too dear on the source of these frames: its verdict steps, not the other one's, and one tier from its own */
                cv_gov_src_swap();
                busy_next = cv_gov_tier > prev ? cv_gov_tier : cv_gov_busy_next();
            }
            (void)cv_gov_down(busy_next, sceKernelGetProcessTime());
            if (cv_gov_tier != CV_GOV_OFF) { cv_gov_busy_guard = CV_GOV_BUSY_GUARD; cv_gov_busy_stepped = 1u; }
            cv_gov_c236_track(prev);
            if (cv_gov_tier == CV_GOV_OFF) {
                cv_gov_bound = 2u; cv_gov_trial = 0u;
                cv_gov_busy_off_count(sceKernelGetProcessTime());
                __atomic_store_n(&cv_need_cold, 1, __ATOMIC_RELEASE);
            }
            lg("CANVAS: budget governor: 4 gpu_busy_skips: tier %u -> %u%s\n", prev, cv_gov_tier,
               cv_gov_tier == CV_GOV_OFF ? " (the cheapest tier still cannot finish before the next flip: FG off, a "
                                           "probe up after the pause)" : "");
            cv_gov_busy = 0u;   /* the cheaper tier gets its own evidence */
        }
        if (busy_loss && dt_us <= 66667u) cv_lt.skipped = 1u;   /* LIGHT PASS. A stall is no load */
        if (cv_two_on && busy_loss) {
            cv_lost_seq = seq;
            if (!cv_still) cv_gov_lose_frame(dt_us);
        }
        if (++cv_busy_run >= CV_STUCK_FRAMES) canvas_stuck_check();
        return 0;
    }
    int study = -1;   /* STUDY: the game's buffer with the picture before this one */
    cv_busy_run = 0; if (cv_gov_busy) cv_gov_busy--;
    if (dt_us > 66667u) cv_win_stall++;   /* GOVBUSY4: a stalled game frame of this window (loading) */
    if (cv_gov_tier == CV_GOV_OFF) {
#if CV_MV_FG
        /* "every tier is too dear" was found on the own flow when there were no vectors to wait for. Now there are some: their passes
           were never judged, and only generated frames can confirm them. So the probe up comes after the usual pause, not the long one */
        if (cv_gov_off_all && cv_gov_no_vec() && seq % 64u == 0u && __atomic_load_n(&g_cv_gv_on, __ATOMIC_ACQUIRE)) {
            uint32_t vt[8], vbytes, vgen; uint64_t va; float vscale;
            if (gv_mvfg_target(vt, &va, &vbytes, &vgen, &vscale)) {
                cv_gov_off_all = cv_gov_backoff = 0u; cv_gov_clear_win();
                lg("CANVAS: budget governor: the game has motion vectors now: FG is no longer off for its cost on every tier\n");
            }
        }
#endif
        cv_gov_sample(sceKernelGetProcessTime(), dt_us, 0u, 0u);
        cv_gov_c236_track(CV_GOV_OFF);   /* the end of a measurement window */
        if (cv_gov_tier == CV_GOV_OFF) {
#ifdef CV_VPROBE
            study = canvas_ring_from(b_index, 1);
            if (!canvas_study_ask(seq, route, n_mids_out, dt_us, study)) study = -1;
#endif
            if (study < 0) { cv_last_dt = dt_us; return 0; }
            cv_keep_only = 1u;
        }
    }
    if (study < 0)
        cv_light(n_mids_out, dt_us);
    /* GOVBUSY5/7: guard and completed windows counted purely on frames built on the new tier (never straddling the
       shared PASSES window of the old tier) */
    if (study >= 0) {}
    else if (cv_gov_busy_guard) cv_gov_busy_guard--;
    else if (cv_gov_busy_stepped && !cv_gov_probing && ++cv_gov_busy_built >= CV_WINDOW) {
        if (cv_gov_busy_skips * 3u >= cv_gov_busy_built) {
            if (cv_gov_busy_wins < CV_GOV_BUSY_WINS) cv_gov_busy_wins++;
        } else {
            cv_gov_busy_wins = 0u; cv_gov_busy_stepped = 0u;
        }
        cv_gov_busy_built = cv_gov_busy_skips = 0u;
    }
    uint8_t *page = cv_ctl + slot * CV_SLOT_BYTES;
    uint32_t *t = (uint32_t *)page;
    uint64_t pool = (uint64_t)(uintptr_t)g_work;
    uint64_t history = cv_addr(CV_HISTORY_OFFSET);
    int ringm = g_cv_lite == 2 || g_cv_lite == 4;
    int ring_a = ringm ? canvas_ring_a(b_index) : -1;
    int need = study >= 0 ? 0 : __atomic_exchange_n(&cv_need_cold, 0, __ATOMIC_ACQ_REL), cold = need || cv_last_seq + 1u != seq ||
               cv_last_route != route || cv_last_handle != (uint32_t)handle || cv_last_dfmt != dfmt ||
               (ringm && ring_a < 0);
    if (study >= 0) cold = 0;   /* its A is there */
    const uint32_t dt_pace = cv_dt_seen[0], dt_prev = cv_dt_seen[1];
    int hitch = cv_hitch(dt_us);
    if (hitch && !cold) {
        static uint32_t s_hitches;
        if (++s_hitches <= 20u || s_hitches % 16u == 0u)
            lg("CANVAS: hitch %u: a frame of %u us behind %u and %u us, real B copied, seq %u\n", s_hitches, dt_us, dt_pace, dt_prev, seq);
    }
    int load = g_load_gate && gv_loading_now();   /* a loading screen: every frame is a hitch copy (flicker, #81) */
    {
        static int s_load_prev;
        if (load != s_load_prev) {
            uint32_t ldw = 0, lheld = 0;
            gv_loading_info(&ldw, &lheld);
            lg("CANVAS: loading gate %s seq %u (dw %u, held %u frames)\n", load ? "on" : "off", seq, ldw, lheld);
            s_load_prev = load;
        }
    }
    if (ringm && ring_a < 0 && seq % CV_WINDOW == 0) lg("CANVAS: lite ring: the flips do not rotate over 2/3/4 buffers in turn: real B\n");
    if (g_cv_lite == 3) {   /* pc-lite: A = Y plane + CoCg plane of the history, also cold (pc_out copies B then) */
        canvas_unorm_texture(t, history, 1920u, 1080u, 1920u, 1u);
        canvas_unorm_texture(t + 24, history + CV_PCL_HIST_Y, 960u, 540u, 960u, 3u);
    } else {   /* ring (2, 4): no history, A is the game's previous buffer (same pitch / tile as B), T# history = B,
                  never written (retain_b is not dispatched) */
        uint64_t a_addr = cold ? B : ringm ? g_buf[ring_a < 0 ? 0 : ring_a] : history;
        int as_b = cold || ringm;
        if (study >= 0) { a_addr = g_buf[study]; as_b = 1; }
        canvas_scene_texture(t, a_addr, 1920u, 1080u, as_b ? pitch : 1920u, as_b ? tile : 8u, dfmt);
        canvas_scene_texture(t + 24, ringm ? B : history, 1920u, 1080u, ringm ? pitch : 1920u, ringm ? tile : 8u, dfmt);
    }
    canvas_scene_texture(t + 8, B, 1920u, 1080u, pitch, tile, dfmt);
    /* canvas_720: linear 1280x720 surface (safe_try_activate). On x4 (3 mids), mid_addrs[1] (t=0.5) runs first via the native gather. */
    canvas_scene_texture(t + 16, n_mids_out == 3u ? mid_addrs[1] : mid, g_cv_720 ? 1280u : 1920u, g_cv_720 ? 720u : 1080u,
                         g_cv_720 ? 1280u : pitch, g_cv_720 ? 8u : tile, dfmt);
    /* pc-lite: the names the net order never reads (flow, ga4, gb4, zero_weight, the RIFE mask) point at its pool start */
    canvas_float_texture(t + 32, pool + CV_O(FLOW), 256u, 128u, 256u, 14u);
#if CV_LOWBIT
    /* build.py --lowbit: masktex / zero_weight R8, protect4 / a4 / b4 RGBA8 (UNORM), corrected_flow RGBA16F */
    canvas_unorm_texture(t + 40, pool + CV_O(MASK), 256u, 128u, 256u, 1u);
    canvas_unorm_texture(t + 48, pool + CV_O(HUD), 480u, 270u, 512u, CV_STEADY_ANCHOR ? 10u : 1u);
    canvas_unorm_texture(t + 64, pool + CV_O(A4), 480u, 270u, 480u, 10u);
    canvas_unorm_texture(t + 72, pool + CV_O(B4), 480u, 270u, 480u, 10u);
#else
    canvas_float_texture(t + 40, pool + CV_O(MASK), 256u, 128u, 256u, 4u);
    canvas_float_texture(t + 48, pool + CV_O(HUD), 480u, 270u, 512u, CV_STEADY_ANCHOR ? 12u : 2u);
    canvas_float_texture(t + 64, pool + CV_O(A4), 480u, 270u, 480u, 12u);
    canvas_float_texture(t + 72, pool + CV_O(B4), 480u, 270u, 480u, 12u);
#endif
    canvas_float_texture(t + 80, pool + CV_O(GA4), 480u, 270u, 480u, 12u);
    canvas_float_texture(t + 88, pool + CV_O(GB4), 480u, 270u, 480u, 12u);
    canvas_float_texture(t + 96, pool + CV_O(CORRECTED_FLOW), 480u, 270u, 480u, CV_LOWBIT ? 12u : 14u);
    if (CV_EDGE_HISTORY) canvas_float_texture(t + 104, pool + CV_O(GUIDE), 480u, 270u, 480u, 12u);
#if CV_LOWBIT
    canvas_unorm_texture(t + 112, pool + CV_O(ZERO_WEIGHT), 480u, 270u, 480u, 1u);
#else
    canvas_float_texture(t + 112, pool + CV_O(ZERO_WEIGHT), 480u, 270u, 480u, 4u);
#endif
    t[56] = 2u | (2u << 3) | (2u << 6);   // normalized UV: every canvas sample passes [0,1] coordinates
    t[57] = 0; t[58] = (1u << 20) | (1u << 22); t[59] = 0;
    t[60] = (uint32_t)(cold || hitch);
    if (load) t[60] = 1u;
#if CV_TRUST
    cv_mv_fb_bad = cv_mv_fb_cut(cv_mv_fb_bad, cold || hitch || load);   /* no check on this frame: the run ends */
#endif
    t[61] = (uint32_t)cold;
    t[62] = t[63] = 0;
    for (uint32_t i = 0; i < sizeof(cv_buffer) / sizeof(cv_buffer[0]); ++i) {
        if (g_cv_lite >= 3)   /* bytes 0: not touched by the net order */
            make_v(t + CV_BUFFER_BASE / 4u + i * 4u, cv_addr(cv_buffer_pcl[i].offset), cv_buffer_pcl[i].bytes);
        else
            make_v(t + CV_BUFFER_BASE / 4u + i * 4u, cv_addr(cv_buffer[i].offset), cv_buffer[i].bytes);
    }
#ifdef CV_FT_VBUF
    if (n_mids_out > 1u) make_v(t + CV_FT_VBUF / 4u, pool + CV_O(GMV_VEC), CV_FT_BUF_BYTES);
#endif
    int z1080 = 0;
#ifdef CV_RECT
    float rr[4] = { 0.f, 0.f, 0.f, 0.f }, rdec[4] = { 1.f, 1.f, 0.f, 0.f };
    uint32_t rser = 0u, rzt[8], rvt[8], rnone = 0u, rvel = 0u;
    uint8_t *const rmem = __atomic_load_n(&cv_rect_mem, __ATOMIC_ACQUIRE);
    int rect = rmem && !g_cv_720 ? gv_scene_rect(rr, &rser) : 0;
    if (rect <= 0) rser = 0u;
    if (rser != cv_rect_ser) {   /* what the last frame left (depth and vectors of A) lies in another rectangle */
        cv_rect_ser = rser; cv_zok_seq = 0u;
#if CV_PC && CV_MV_FG
        cv_pc_vseq = 0u;
#endif
    }
#endif
#if CV_DEPTH_FG
    uint64_t zaddr = 0;
    uint32_t zbytes = 0, zgen = 0, zread = 0, zuse = 0, zslot = cv_zpar ? CV_DEPTH_B_OFFSET : CV_DEPTH_A_OFFSET;
    int zrev = 0, zflat = 0, zlook = 0, look_rev = 0;
    uint32_t look_t[2][8] = { { 0 } };
    uint32_t *zf = t + CV_ZFLAGS / 4u;
    zf[0] = zf[1] = zf[2] = zf[3] = 0;
#ifdef CV_LAYER
    memset(t + CV_LAYER / 4u, 0, 16u);   /* off in every order but the net's (C2 runs pc_l5 too) */
#endif
    if (gv_zfg_on() &&
#ifdef CV_RECT
        rect >= 0 &&
#endif
        gv_zfg_target(t + CV_ZTEX / 4u, &zaddr, &zbytes, &zrev, &zgen)) {
        uint32_t c2prev = 0u;
#ifdef CV_RECT
        if (rect > 0) { memcpy(rzt, t + CV_ZTEX / 4u, 32u); canvas_float_texture(t + CV_ZTEX / 4u, (uint64_t)(uintptr_t)rmem + CV_RECT_Z, 960u, 540u, 960u, 4u); }
#endif
#if CV_C2
        c2prev = cv_c2_prev;
#endif
        zread = 1;
        z1080 = ((t[CV_ZTEX / 4u + 2u] & 0x0FFFFFFFu) == ((1079u << 14) | 1919u));
        zuse = !cold && !c2prev && cv_zok_seq && cv_zok_seq + 1u == seq && cv_zok_gen == zgen;
#ifdef GV_HAS_ZNOISE
        zflat = gv_zfg_flat();
        zlook = gv_zfg_look(look_t, &look_rev);
#ifdef CV_RECT
        if (rect > 0) zlook = 0;   /* it compares with the game's own depth, texel by texel */
#endif
#endif
        make_v(t + CV_BUFFER_BASE / 4u + CV_DEPTH_B_INDEX * 4u, cv_addr(zslot), CV_DEPTH_BYTES);
        make_v(t + CV_BUFFER_BASE / 4u + CV_DEPTH_A_INDEX * 4u,
               cv_addr(cv_zpar ? CV_DEPTH_A_OFFSET : CV_DEPTH_B_OFFSET), CV_DEPTH_BYTES);
        zf[0] = 1u; zf[1] = cv_gov_tier ? 0u : zuse; zf[2] = (uint32_t)(zrev != 0);
#if defined(GV_HAS_SCAN)
        if (!gv_zfg_mbs()) zf[1] = 0u;   /* gv_scan: depth_mbs exits (the net order's frame as without depth); the gmv
                                            passes still get zuse (gf[1]) for the check of the vectors */
#endif
        static uint32_t zgen_log;   /* one that moves has another address in every frame */
        if ((zaddr != cv_zaddr_log && zgen != zgen_log) || !cv_zlogged) {
            zgen_log = zgen;
            lg("CANVAS: game depth %010llx (%u bytes, %s Z) -> depth_near + depth_mbs\n", (unsigned long long)zaddr, zbytes,
               zrev ? "reversed" : "normal");
            cv_zaddr_log = zaddr; cv_zlogged = 1;
        }
        cv_zn_read++; cv_zn_used += zuse;
    }
#endif
#if CV_MV_FG
#ifdef CV_SQV
    uint8_t *smem = NULL; uint32_t svt[8]; float sdec[4] = { 0.f, 0.f, 0.f, 0.f };
#endif
    int pcmode = 0;
    int wguard = 0;   /* pcw '0' (gw2 guard): gv_wide target -> no pcnet, the gather (decode); no vprev next frame; pc-lite: native */
    uint32_t mvmode = 0, mbytes = 0, mgen = 0;
    uint64_t maddr = 0;
    float mscale = 1.f;
    uint32_t *gf = t + CV_GTABLE / 4u;
    gf[0] = gf[1] = gf[2] = gf[3] = 0;
    int cv_gv_allow = __atomic_load_n(&g_cv_gv_on, __ATOMIC_ACQUIRE);
    int cv_hud_allow = __atomic_load_n(&g_cv_hud_on, __ATOMIC_ACQUIRE);
#ifdef CV_RECT
    if (rect < 0) cv_gv_allow = 0;
#endif
#ifdef CV_GFLAGS2
    {
        uint32_t *g2 = t + CV_GFLAGS2 / 4u;
        uint32_t fl0 = __atomic_load_n(&cv_gmv_flags, __ATOMIC_ACQUIRE);
        /* Without game vectors/history (non-vector L3 FULL/LITE/gather_t), lean full-res subfix (bit 256)
           can mistake 1-px foliage/twigs against sky for thin glyphs and drop valid sky taps into dark pepper
           speckles (e.g. CUSA08519: 643 speckles, -0.95 dB). Keep bit 256 off on non-vector passes unless
           explicitly forced via /data/bb_probe/gmv_flags; mvmode restores full cv_gmv_flags below. */
        if (!__atomic_load_n(&cv_gmv_flags_file, __ATOMIC_ACQUIRE)) fl0 &= ~256u;
        if (!cv_hud_allow) fl0 &= ~(8u | 256u);   /* the menu's Off, also with a gmv_flags file */
        g2[0] = fl0; g2[1] = g2[2] = g2[3] = 0;
    }
#endif
#if CV_WIDE
    cv_mv_wide = 0;
#endif
    int shadow = 0, vtgt = 0, v_id = 0, vpend = 0;   /* vpend: an unconfirmed velocity target is there, also in a frame it gave away */
    int z_or_depthless = (int)zread || !gv_zfg_on()
#ifdef GV_HAS_DEPTHLESS_OK
                         || gv_zfg_depthless_ok()
#endif
                         ;
    if (cv_gv_allow && z_or_depthless && gv_mvfg_target(t + (CV_GTABLE + 32u) / 4u, &maddr, &mbytes, &mgen, &mscale)) {
        vtgt = 1;
        mvmode = 1;
#if CV_TRUST
        if (mgen != cv_mv_fb_gen) {
            cv_mv_fb_gen = mgen; cv_mv_fb = cv_mv_fb_run = cv_mv_id_good = cv_mv_id_bad = cv_mv_fb_bad = 0u;
            cv_mv_lead = cv_mv_sure = cv_mv_mute = 0u; cv_mv_need = CV_MV_SURE;
            cv_mv_hearing = 0u; cv_mv_hold = 1u; cv_mv_hear_anew();
        }
        v_id = gv_mvfg_trusted(mgen);
        vpend = !v_id;
#if CV_CAM_TURNS
        if (v_id) cv_cam_wait = 0u;
        else if (
#ifdef CV_VPROBE
                 study < 0 &&
#endif
                 canvas_cam_turn(seq)) { vtgt = 0; mvmode = 0; cv_cam_turns++; }
        else if (cv_cam_wait < CV_CAM_WAIT) cv_cam_wait++;
        if (vtgt)
#endif
        if ((!v_id && !cv_mv_lead) || cv_mv_fb || cv_mv_hearing) {   /* CHECKING (without a LEAD), HEARING, or IDENTIFIED per-frame fallback after a bad check */
            int sh_ok = g_cv_lite < 3 && (
#if CV_C2
                canvas_c2_active() ? cv_c2_shadow_build() :
#endif
                cv_shadow_build());
            if (sh_ok) shadow = 1;
            else if (!v_id) mvmode = 0;
            else t[60] = 1u;   /* pc-lite fallback: copy real B this frame while gmv_resolve checks V */
        }
#endif
    }
#if CV_TRUST
    cv_gov_vpend = (uint32_t)vpend;
#endif
#ifdef CV_VPROBE
    if (study >= 0 && (!shadow || v_id)) { cv_last_dt = dt_us; return 0; }   /* no target in this frame, or no order for it: nothing to measure */
#endif
    int cammode = 0;
#if CV_CAMMV
    float camh[16];
#if CV_CAM_TURNS
    /* the target's own frame of the turns: the matrix is read all the same, the next frame needs this one as its previous */
    if (cv_gv_allow && vtgt && vpend && cv_cam_wait >= CV_CAM_WAIT &&
#ifdef CV_VPROBE
        study < 0 &&
#endif
        g_cv_lite < 3 && gv_cam_mv_on() && canvas_cam_ready()) (void)gv_cam_mv_capture(seq, camh);
#endif
    if (cv_gv_allow && !vtgt && g_cv_lite < 3 && gv_cam_mv_on() && canvas_cam_ready() && gv_cam_mv_capture(seq, camh) && z1080 &&
        !zflat) {   /* a camera and one flat depth give one motion for everything, the hero too: no vectors from that, egomo neither */
        cammode = 1;
        vtgt = 1;
        mvmode = 1;
        maddr = (uint64_t)(uintptr_t)cv_cam_buf; mbytes = CV_CAM_BYTES; mgen = CV_CAM_GEN; mscale = 1.f;
        canvas_float_texture(t + (CV_GTABLE + 32u) / 4u, maddr, 480u, 270u, 480u, 5u);   /* 16_16 FLOAT */
        cv_cam_frames++;
#if CV_TRUST
        /* F1: a confirmed camera whose matrix bytes have not changed for CV_CAM_STATIC_N captures gets a shadow frame
           every 15th frame: the net's own flow is then there to tell a still camera from a stale CB */
        int probe = cv_cam_conf && gv_cam_mv_static() >= CV_CAM_STATIC_N && (seq % 15u) == 0u;
        if (!cv_cam_conf || probe) {   /* not confirmed: the shadow (net frame + check), as unconfirmed game vectors */
            int sh_ok =
#if CV_C2
                canvas_c2_active() ? cv_c2_shadow_build() :
#endif
                cv_shadow_build();
            if (!sh_ok) { cammode = 0; mvmode = 0; vtgt = 0; }
            else shadow = 1;
        }
#endif
    }
#endif
    int egomode = 0;
#if CV_EGOMO
    int vtgt_unconf = vtgt && !cammode && !v_id && (shadow || !mvmode);
    if (cv_gv_allow && gv_egomo_on()) {
        /* egomo runs whenever the midpoint frame would otherwise be built on own flow (no game vectors, or game-vector
           candidate still unconfirmed / failed check) and yields only to confirmed game vectors (or active cam_mv). */
        if (!cv_ego_buf) cv_ego_sh_armed = 0u;
        uint32_t ego_why = 0u;
        if (cammode) ego_why = 2u;
        else if (vtgt && !vtgt_unconf) ego_why = 1u;
        else if (g_cv_lite >= 3) ego_why = 3u;
        else if (!z1080 || zflat) ego_why = 4u;
        else if (cold) ego_why = 5u;
        else if (cv_ego_drops >= CV_EGO_MAX_DROPS) ego_why = 6u;
        else if (!canvas_ego_ready()) ego_why = 7u;
        if (ego_why) {
            if (ego_why == 1u || ego_why == 2u) cv_ego_logged = 0u;
            if (ego_why != cv_ego_why_logged) {
                if (ego_why == 1u)
                    lg("CANVAS: egomo off: yielding to confirmed game vectors %010llx (seq=%u)\n",
                       (unsigned long long)maddr, seq);
                else
                    lg("CANVAS: egomo off: %s (seq=%u)\n",
                       ego_why == 2u ? "cam_mv camera vectors active" :
                       ego_why == 3u ? "pc-lite mode" :
                       ego_why == 4u ? "no depth target yet" :
                       ego_why == 5u ? "cold frame" :
                       ego_why == 6u ? "dropped 5 times this session" :
                                       "FlexibleMemory unavailable", seq);
                cv_ego_why_logged = ego_why;
            }
        } else {
            if (!cv_ego_conf && !cv_ego_sh_armed) { cv_ego_sh_seq0 = seq; cv_ego_sh_armed = 1u; }
            uint32_t sh_take = cv_gov_tier >= CV_GOV_CHEAP ? 1u : cv_gov_tier ? 2u : CV_EGO_SH_TAKE;
            int ego_take = cv_ego_conf ? 1 : (((seq - cv_ego_sh_seq0) & 31u) < sh_take);
            if (vtgt_unconf && mvmode) {
                if (!cv_ego_coex_conf) cv_ego_coex_seq0 = seq;
                if (cv_ego_coex_addr != maddr || cv_ego_coex_conf != (1u + cv_ego_conf)) {
                    lg("CANVAS: egomo active while game vectors %010llx are unconfirmed (%s)\n",
                       (unsigned long long)maddr,
                       cv_ego_conf ? "egomo builds midpoint; 32/128 shadow slices check game vectors"
                                   : "4/32 shadow slices shared with game vectors");
                    cv_ego_coex_addr = maddr;
                    cv_ego_coex_conf = 1u + cv_ego_conf;
                }
                if (cv_ego_conf) ego_take = (((seq - cv_ego_conf_seq) & 127u) < 96u);
            } else {
                cv_ego_coex_addr = 0;
                cv_ego_coex_conf = 0;
            }
            if (ego_take) {
                int ego_sh = !cv_ego_conf;
                int sh_ok = 1;
#if CV_TRUST
                if (ego_sh) {   /* not confirmed: the shadow (net frame + check), as unconfirmed game vectors */
                    sh_ok =
#if CV_C2
                        canvas_c2_active() ? cv_c2_shadow_build() :
#endif
                        cv_shadow_build();
                }
#endif
                if (!sh_ok) {
                    if (cv_ego_why_logged != 8u) {
                        lg("CANVAS: egomo off: shadow order unavailable (seq=%u)\n", seq);
                        cv_ego_why_logged = 8u;
                    }
                } else {
                    cv_ego_why_logged = 0u;
                    egomode = 1;
                    vtgt = 1;
                    mvmode = 1;
                    shadow = ego_sh;
                    maddr = (uint64_t)(uintptr_t)cv_ego_buf; mbytes = CV_EGO_VEC_BYTES; mgen = CV_EGO_GEN; mscale = 1.f;
                    canvas_float_texture(t + (CV_GTABLE + 32u) / 4u, maddr, 480u, 270u, 480u, 5u);   /* 16_16 FLOAT */
                    cv_ego_frames++;
                }
            } else {
                cv_ego_why_logged = 0u;   /* interleaved shadow check slice for unconfirmed game vectors */
            }
        }
        uint32_t ego_src = !mvmode ? 0u : egomode ? 3u : cammode ? 2u : 1u;
        if (ego_src != cv_ego_last_src) {
            if (cv_ego_last_src == 3u || ego_src == 3u) {
                if (cv_two_behind) return 0;   /* not under a canvas that reads them: native, the next frame does it */
                canvas_ego_clear_targets();   /* GPU idle after canvas_harvest: zero 480x270 targets + pose on switch */
#if CV_PC
                if (cv_ego_last_src && ego_src) { cv_pc_vseq = 0u; cv_pc_vgen = 0u; }
#endif
                if (cv_ego_last_src != 3u && !cv_mv_prev && ego_src == 3u && !shadow)
                    t[60] = t[61] = 1u;   /* shadow / own flow -> active egomo: cold copy-B frame avoids gmv_gather step */
            }
            cv_ego_last_src = ego_src;
        }
    } else if (!cv_gv_allow && cv_ego_last_src != 0u) {
        cv_ego_last_src = 0u;
    }
#endif
    int cfzmode = 0;
#if CV_CFZ
    /* the camfit depth stand-in: no vector target of any kind this frame (vtgt and mvmode clear), the game's full-screen
       depth read (not the scene rectangle's copy), and gv still waiting for a matrix fit. The depth T# goes where the
       velocity T# goes; maddr / mbytes are the depth's own (gv_zfg_target), only read by gmv_splat / gmv_resolve */
    if (cv_gv_allow && !vtgt && !mvmode && zread && !cold && g_cv_lite < 3 &&
#ifdef CV_RECT
        rect <= 0 &&
#endif
        gv_camfit_want_z()) {
        int sh_ok =
#if CV_C2
            canvas_c2_active() ? cv_c2_shadow_build() :
#endif
            cv_shadow_build();
        if (sh_ok) {
            cfzmode = 1;
            mvmode = 1;
            shadow = 1;
            memcpy(t + (CV_GTABLE + 32u) / 4u, t + CV_ZTEX / 4u, 32u);
            maddr = zaddr; mbytes = zbytes; mgen = CV_CFZ_GEN; mscale = 1.f;
            cv_cfz_frames++;
            if (!cv_cfz_logged) {
                lg("CANVAS: camfit depth stand-in: the game's depth %010llx in the velocity slot of a shadow frame "
                   "(own flow + depth per cell for the camera-matrix fit, seq=%u)\n", (unsigned long long)zaddr, seq);
                cv_cfz_logged = 1u;
            }
        }
    }
#endif
    __atomic_store_n(&cv_mvg_zread, zread, __ATOMIC_RELAXED);
    __atomic_store_n(&cv_mvg_shadow, (uint32_t)(shadow && !cfzmode), __ATOMIC_RELAXED);   /* the stand-in is no vector frame */
    __atomic_store_n(&cv_mvg_mvmode, mvmode && !cfzmode, __ATOMIC_RELAXED);
    __atomic_store_n(&cv_mvg_vtgt, (uint32_t)vtgt, __ATOMIC_RELAXED);
    __atomic_add_fetch(&cv_mvg_seq, 1u, __ATOMIC_RELEASE);
#if CV_WIDE
    if (mvmode) {
        float wd[4];
        if (cammode || egomode) { wd[0] = wd[1] = 1.f; wd[2] = wd[3] = 0.f; cv_mv_wide = 1u; }   /* cam_mv / egomo: v = 1 * raw + 0 */
        else if (cfzmode) { wd[0] = wd[1] = 1.f; wd[2] = wd[3] = 0.f; cv_mv_wide = 0u; }   /* camfit stand-in: depth, no decode */
        else cv_mv_wide = (uint32_t)(gv_mvfg_wide(wd) == 1);
        if (cv_mv_wide && !cv_passw_staged) {
            if (!cv_passw_warned) {
                cv_passw_warned = 1u;
                lg("CANVAS: gmv_splat_w code slot was not staged at startup: refusing wide dispatch (own flow)\n");
            }
            cv_mv_wide = 0u; mvmode = 0u; vtgt = 0; shadow = 0;
#if CV_CAMMV
            cammode = 0;
#endif
#if CV_EGOMO
            egomode = 0;
#endif
            __atomic_store_n(&cv_mvg_shadow, 0u, __ATOMIC_RELAXED);
            __atomic_store_n(&cv_mvg_mvmode, 0u, __ATOMIC_RELAXED);
            __atomic_store_n(&cv_mvg_vtgt, 0u, __ATOMIC_RELAXED);
        }
#ifdef CV_SQV
        if (mvmode && !cammode && !egomode && !cfzmode && gv_mvfg_packed()) {   /* unpacked by sqv8: half the size, 16_16 FLOAT. The rectangle below reads that one */
            uint8_t *const sm = __atomic_load_n(&cv_sqv_mem, __ATOMIC_ACQUIRE);
            if (sm && cv_mv_wide) {
                memcpy(svt, t + (CV_GTABLE + 32u) / 4u, 32u); smem = sm;
                canvas_float_texture(t + (CV_GTABLE + 32u) / 4u, (uint64_t)(uintptr_t)sm + CV_SQV_V, 960u, 540u, 960u, 5u);
                memcpy(sdec, wd, sizeof(sdec));
            } else { mvmode = 0u; vtgt = 0; shadow = 0; cv_mv_wide = 0u; }
        }
#endif
#ifdef CV_RECT
        if (rect > 0 && mvmode && !cammode && !egomode && !cfzmode) {   /* the velocity comes from rin8: half the size, the game's bits */
            uint32_t *vt = t + (CV_GTABLE + 32u) / 4u;
            const uint32_t df = (vt[1] >> 20) & 63u, nf = (vt[1] >> 26) & 15u;
            if ((df == 5u || df == 12u) && (nf == 0u || nf == 1u || nf == 7u) && cv_passw_staged) {
                const float k[2] = { rr[2] * (1.f / 1920.f), rr[3] * (1.f / 1080.f) };
                const int px = cv_mv_wide ? gv_mvfg_wide_px() : 0;
                if (!cv_mv_wide) { wd[0] = wd[1] = mscale; wd[2] = wd[3] = 0.f; cv_mv_wide = 1u; }
                for (int j = 0; j < 4 && !px; ++j) wd[j] *= k[j & 1];
                memcpy(rvt, vt, 32u); memcpy(rdec, wd, sizeof(rdec));
                rnone = cv_rect_raw0(nf, wd); rvel = 1u;
                canvas_float_texture(vt, (uint64_t)(uintptr_t)rmem + CV_RECT_V, 960u, 540u, 960u, 5u);
                vt[1] = (vt[1] & ~(15u << 26)) | (nf << 26);
            } else { mvmode = 0u; vtgt = 0; shadow = 0; cv_mv_wide = 0u; }   /* 2 x 32 bits: the own flow */
        }
#endif
        if (cv_mv_wide) memcpy(t + CV_GWIDE / 4u, wd, sizeof(wd));
    }
#endif
    if (mvmode) {
#if CV_DEPTH_FG
        if (!zread) {
            make_v(t + CV_BUFFER_BASE / 4u + CV_DEPTH_B_INDEX * 4u, cv_addr(CV_DEPTH_B_OFFSET), CV_DEPTH_BYTES);
            make_v(t + CV_BUFFER_BASE / 4u + CV_DEPTH_A_INDEX * 4u, cv_addr(CV_DEPTH_A_OFFSET), CV_DEPTH_BYTES);
        }
#endif
        gf[0] = 1u; gf[1] = zuse; memcpy(&gf[2], &mscale, 4);
        gf[3] = g_hud_packed;   /* gmv_gather: v2.36 hud file rectangle / circle (8 px units), 0 = none */
#ifdef CV_GFLAGS2
        {
            uint32_t *g2 = t + CV_GFLAGS2 / 4u;
            uint32_t flm = __atomic_load_n(&cv_gmv_flags, __ATOMIC_ACQUIRE);
            if (shadow && !__atomic_load_n(&cv_gmv_flags_file, __ATOMIC_ACQUIRE)) flm &= ~256u;
            if (!cv_hud_allow) flm &= ~(8u | 256u);
            g2[0] = flm; g2[1] = g2[2] = g2[3] = 0;
#ifdef CV_F1Q
#if CV_PC
            g2[1] = __atomic_load_n(&cv_f1q, __ATOMIC_ACQUIRE);   /* zidx already written by depth_near: keep F1q on at tier 2 */
#else
            g2[1] = cv_gov_tier >= CV_GOV_CHEAP ? 0u : __atomic_load_n(&cv_f1q, __ATOMIC_ACQUIRE);   /* F1q on / off */
#endif
#endif
        }
#endif
        make_v(t + (CV_GTABLE + 64u) / 4u, pool + CV_O(GMV_KEY), CV_GMV_KEY_BYTES);
        make_v(t + (CV_GTABLE + 80u) / 4u, pool + CV_O(GMV_VEC), CV_GMV_VEC_BYTES);
        make_v(t + (CV_GTABLE + 96u) / 4u, pool + CV_O(GMV_MASK), CV_GMV_MASK_BYTES);
        make_v(t + (CV_GTABLE + 112u) / 4u, pool + CV_O(GMV_STATS), CV_GMV_STATS_BYTES);
#if CV_PC
        {
            uint32_t fl = __atomic_load_n(&cv_gmv_flags, __ATOMIC_ACQUIRE);
            int vok = !cold && cv_pc_vseq && cv_pc_vseq + 1u == seq && cv_pc_vgen == mgen;
            cv_pc_vprev = (uint32_t)vok;
#ifdef CV_PCW
            wguard = cv_mv_wide && !__atomic_load_n(&cv_pcw, __ATOMIC_ACQUIRE);
            if (!shadow && (uint32_t)wguard != cv_pcw_glogged) {   /* not for the shadow's hypothesis */
                float *wd4 = (float *)(t + CV_GWIDE / 4u);
                if (wguard)
                    lg("CANVAS: gv_wide target: pcnet off, gmv gather (decode x %.4f * raw %+.4f, y %.4f * raw %+.4f)\n",
                       (double)wd4[0], (double)wd4[2], (double)wd4[1], (double)wd4[3]);
                else
                    lg("CANVAS: pcnet allowed again (%s)\n", cv_mv_wide ? "gv_wide target, pcw not '0': pcnet with the decode"
                                                                    : "standard target");
                cv_pcw_glogged = (uint32_t)wguard;
            }
#endif
            int gov_gather = (cv_gov_tier > CV_GOV_FULL || cv_lt.light) && g_cv_lite < 3;
            pcmode = !shadow && !wguard && (fl & 16u) && vok && zuse;
            cv_gov_net = pcmode ? CV_WINDOW : cv_gov_net ? cv_gov_net - 1u : 0u;
            if (gov_gather) pcmode = 0;
            uint32_t *pf = t + CV_PTABLE / 4u;
            pf[0] = pcmode; pf[1] = (fl >> 5) & 3u; pf[2] = pf[3] = 0;
#ifdef CV_LAYER
            if (pcmode) {
                uint32_t lx = __atomic_load_n(&cv_layer_x10, __ATOMIC_ACQUIRE);
                uint32_t gap = lx >> 10 & 1023u, wid = lx >> 20;
                float amt = (float)(n_mids_out == 1u ? lx & 1023u : __atomic_load_n(&cv_layer_t_x10, __ATOMIC_ACQUIRE)) * .1f;
                /* x2: pc_layer, the layers of t = 1/2, taken off the logits. x3 / x4: at another t another surface may be seen, so pc_t_*
                   judge every t itself and pc_out_t takes the penalties off (canvas_net_phases) */
                memcpy(t + CV_LAYER / 4u + (n_mids_out == 1u ? 0u : 3u), &amt, 4);
                t[CV_LAYER / 4u + 1u] = (4u * gap + wid) * 1024u / 40u;        /* a quarter of the strength from here on, */
                t[CV_LAYER / 4u + 2u] = (4u * gap + 3u * wid) * 1024u / 40u;   /* all of it from here on (log2 x 1024) */
            }
#endif
#if CV_WIDE
            if (cv_mv_wide) {   /* F4: pcnet._vel decodes this frame: target size / display per axis (as gmv_splat_w) */
                const uint32_t t2 = t[(CV_GTABLE + 32u) / 4u + 2u];
                float sx = (float)((t2 & 16383u) + 1u) * (1.f / 1920.f), sy = (float)(((t2 >> 14) & 16383u) + 1u) * (1.f / 1080.f);
                memcpy(&pf[2], &sx, 4); memcpy(&pf[3], &sy, 4);
            }
#endif
            /* the 12 logits: three RGBA FP16 textures on the quarter grid (pc_l5 -> pc_out) */
            canvas_float_texture(t + (CV_PTABLE + 32u) / 4u, pool + CV_O(PC_LG0), 480u, 270u, 480u, 12u);
            canvas_float_texture(t + (CV_PTABLE + 64u) / 4u, pool + CV_O(PC_LG1), 480u, 270u, 480u, 12u);
            canvas_float_texture(t + (CV_PTABLE + 96u) / 4u, pool + CV_O(PC_LG2), 480u, 270u, 480u, 12u);
#ifdef CV_LAYER
            /* pc_out_t: the penalties of its own t (pc_t_lay, two RGBA8 pictures side by side) and the splat vectors (pc_t_res) */
            canvas_unorm_texture(t + CV_LAYER / 4u + 4u, pool + CV_O(PC_H1) + 16u * 480u * 270u, 960u, 270u, 960u, 10u);
            canvas_float_texture(t + CV_LAYER / 4u + 12u, pool + CV_O(CORRECTED_FLOW), 480u, 270u, 480u, 12u);
#endif
            for (uint32_t j = 0; j < CV_PC_NBUF; ++j) {
                const uint32_t *pb = g_cv_lite >= 3 ? cv_pc_buf_pcl[j] : cv_pc_buf[j];
                make_v(t + (CV_PTABLE + 128u) / 4u + j * 4u, pool + pb[0], pb[1]);
            }
            make_v(t + CV_PC_WB / 4u, cv_pc_wb_addr(CV_PC_WB_VQ_OFFSET), CV_PC_WB_BYTES);
            if (pcmode) cv_pcn_used++;
            else if ((fl & 16u) && !shadow && !wguard) cv_pcn_noa++;
            if (gov_gather && (fl & 16u) && !shadow && !wguard) cv_pcn_noa--;
            if ((uint32_t)pcmode != cv_pc_logged && (pcmode || (fl & 16u) || cv_pc_logged == 1u)) {
                lg("CANVAS: pcnet vq %s (net flag %u, A vectors %s, depth A %s) seq=%u\n", pcmode ? "on" : "off",
                   (fl >> 4) & 1u, vok ? "valid" : "not valid", zuse ? "valid" : "not valid", seq);
                cv_pc_logged = (uint32_t)pcmode;
            }
            cv_pc_vseq = shadow || wguard ? 0u : seq; cv_pc_vgen = mgen;   /* pc_vcopy runs in both mv orders (not the shadow) */
        }
#endif
        /* the gather's mask (weight of A) comes from gmv_resolve on the quarter grid. Not in the shadow: slot 40 is the
           net's 'mask' T# (lk_mix / screen_gather read it there; review of 10a2977: GMV_MASK overlaps net buffers);
           gmv_resolve writes the gmv mask through its own V# at CV_GTABLE + 96, gmv_gather does not run */
#ifdef CV_GFLAGS2
        if (pcmode || shadow) t[CV_GFLAGS2 / 4u + 2u] = 1u;   /* skip unused 9-tap edge_guide4 in gmv_resolve */
        if (!shadow) {   /* gmv.py scene_word: what stands still (HUD, the player's car) keeps one place, and the sides end at the edge of the game's
                            picture. The net is told which side to leave out (4) */
            uint32_t w = pcmode ? 6u : 2u;
#if CV_PC
            w |= cv_pc_vprev;
#endif
#ifdef CV_RECT
            if (rect > 0) {
                const float mx = rr[0] > 1920.f - rr[0] - rr[2] ? rr[0] : 1920.f - rr[0] - rr[2], my = rr[1] > 1080.f - rr[1] - rr[3] ? rr[1] : 1080.f - rr[1] - rr[3];
                w |= (uint32_t)(mx + .5f) << 8 | (uint32_t)(my + .5f) << 20;
            }
#endif
            t[CV_GFLAGS2 / 4u + 3u] = w;
        }
#endif
        if (!shadow) canvas_float_texture(t + 40, pool + CV_O(GMV_MASK), 480u, 270u, 480u, 4u);
#if CV_CAMMV
        if (cammode) {
            /* an F1 probe of a confirmed still camera is a shadow frame too, but the camera stays confirmed: no line */
            if (!(shadow && cv_cam_conf)) {
                if (cv_cam_logged != 1u + (uint32_t)shadow)
                    lg(shadow ? "CANVAS: cam_mv camera vectors NOT confirmed yet: checked in the shadow, the middle frame "
                                "from the own flow\n"
                              : "CANVAS: cam_mv camera vectors -> the game-vector passes (gmv / pcnet) instead of the own "
                                "flow\n");
                cv_cam_logged = 1u + (uint32_t)shadow;
            }
            if (!vpend) { cv_mv_addr_log = maddr; cv_mv_logged = 1u + (uint32_t)shadow; }   /* taking turns: the target's log keeps its state */
        } else
#endif
#if CV_EGOMO
        if (egomode) {
            if (cv_ego_logged != 1u + (uint32_t)shadow)
                lg(shadow ? "CANVAS: egomo vectors NOT confirmed yet: checked in the shadow, the middle frame from "
                            "the own flow\n"
                          : "CANVAS: egomo vectors -> the game-vector passes (gmv / pcnet) instead of the own flow\n");
            cv_ego_logged = 1u + (uint32_t)shadow;
            if (!vtgt_unconf) { cv_mv_addr_log = maddr; cv_mv_logged = 1u + (uint32_t)shadow; }
            else if (cv_mv_logged == 1u) cv_mv_logged = 0u;
        } else
#endif
        if (cfzmode) {
            /* camfit stand-in: logged once where it is set; the game-vector log keeps its state */
        } else
        if ((maddr != cv_mv_addr_log && mgen != cv_mv_gen_log) || cv_mv_logged != 1u + (uint32_t)(shadow && !v_id)) {
            lg((shadow && !v_id) ? "CANVAS: game vectors %010llx (%u bytes, scale %.3f) NOT confirmed yet: checked in the shadow, the "
                                   "middle frame from the own flow\n"
                                 : "CANVAS: game vectors %010llx (%u bytes, scale %.3f) -> gmv passes instead of the net\n",
               (unsigned long long)maddr, mbytes, (double)mscale);
            cv_mv_addr_log = maddr; cv_mv_gen_log = mgen; cv_mv_logged = 1u + (uint32_t)(shadow && !v_id);
        }
#if CV_TRUST
        if (shadow) {
            if (!cammode && !egomode && !cfzmode && !v_id) cv_mvn_shadow++;
#if CV_CAMMV
            else if (cammode) cv_cam_shadow_n++;
#endif
#if CV_EGOMO
            else if (egomode) cv_ego_shadow_n++;
#endif
            if (cv_mv_prev) t[60] = t[61] = 1u;   /* the previous frame skipped the net: one real B, as below */
        } else
#endif
        if (!cammode && !egomode) cv_mvn_used++;
#if CV_CAMMV
        else if (cammode) cv_cam_used++;
#endif
#if CV_EGOMO
        else if (egomode) cv_ego_used++;
#endif
    } else if (cv_mv_prev) {
#if CV_PC
        cv_pc_vseq = 0;
#endif
        t[60] = t[61] = 1u;   /* back to the net: one real B (zero_q evidence reset), encode_0 sees A again */
        lg("CANVAS: game vectors not available this frame (depth %u): own flow\n", zread);
    }
#endif
#if CV_PC
    if (g_cv_lite >= 3) {   /* pc-lite: the net order only */
        if (!mvmode || !(__atomic_load_n(&cv_gmv_flags, __ATOMIC_ACQUIRE) & 16u) || wguard) {   /* no vectors, the net off, gv_wide */
            cv_mv_prev = 0;
            if (seq % CV_WINDOW == 0) lg("CANVAS: pc-lite: no game vectors this frame (depth %u): no generated frame\n", zread);
            return 0;
        }
        if (!pcmode) t[60] = t[61] = 1u;   /* cold: pc_out copies B; pc_vcopy, depth_near, retain_b set up the next frame */
    }
#endif
#if CV_C2
    int c2mode = 0, c2shadow = 0;
    {
        uint32_t mv_confirmed = 0u;
#if CV_MV_FG
        mv_confirmed = mvmode && !shadow;
        c2shadow = mvmode && shadow;
#endif
        c2mode = !mv_confirmed && g_cv_lite < 3 && canvas_c2_active();
    }
    if (c2mode) {
#if CV_DEPTH_FG
        if (c2shadow) {
            /* C2 shadow: qfp_by occupies [CV_DEPTH_A_OFFSET..CV_POOL_BYTES), so depth_near writes game depth B into
               unused zero_evidence4 (259 200 B == CV_DEPTH_BYTES) for gmv_splat(_w) and canvas_harvest; zuse is 0
               (no depth A), edge_guide4 V# size is 0 so gmv_resolve does not touch c2:key_b/key_a. */
            uint32_t zsh_off = cv_buffer[CV_C2_SH_ZBUF_INDEX].offset;
            cv_zn_used -= zuse;
            zuse = 0u; zslot = zsh_off;
            zf[1] = 0u;
            make_v(t + CV_BUFFER_BASE / 4u + CV_DEPTH_B_INDEX * 4u, cv_addr(zsh_off), CV_DEPTH_BYTES);
            make_v(t + CV_BUFFER_BASE / 4u + CV_DEPTH_A_INDEX * 4u, cv_addr(zsh_off), CV_DEPTH_BYTES);
            make_v(t + CV_BUFFER_BASE / 4u + CV_C2_SH_GUIDE_INDEX * 4u, pool, 0u);
        } else if (zread) {   /* C2 uses flat Z0=0.5 and stores persistent qfp_by in [CV_DEPTH_A_OFFSET..CV_POOL_BYTES) */
            cv_zn_read--; cv_zn_used -= zuse;
            zread = 0u; zuse = 0u;
            zf[0] = zf[1] = 0u;
        }
#endif
        uint32_t fl = 0u;
#if CV_MV_FG
        if (c2shadow) {
            gf[1] = 0u;
#ifdef CV_GFLAGS2
            fl = __atomic_load_n(&cv_gmv_flags, __ATOMIC_ACQUIRE);
#endif
        } else {
            gf[0] = gf[1] = gf[2] = 0u; gf[3] = g_hud_packed;
#ifdef CV_GFLAGS2
            fl = __atomic_load_n(&cv_gmv_flags, __ATOMIC_ACQUIRE);
            if (!__atomic_load_n(&cv_gmv_flags_file, __ATOMIC_ACQUIRE)) fl &= ~256u;
            if (!cv_hud_allow) fl &= ~(8u | 256u);
            { uint32_t *g2 = t + CV_GFLAGS2 / 4u; g2[0] = fl; g2[1] = g2[2] = g2[3] = 0u; }
#endif
        }
#endif
        int c2_cold = t[60] || !cv_c2_warm;
        if (c2_cold && n_mids_out > 1u) t[60] = 1u;
        uint32_t *pf = t + CV_PTABLE / 4u;
        pf[0] = (uint32_t)c2_cold;
        pf[1] = ((fl >> 5) & 3u) | ((__atomic_load_n(&cv_c2_bic, __ATOMIC_ACQUIRE) && !cv_gov_tier) ? 4u : 0u);
        pf[2] = pf[3] = 0u;
        canvas_float_texture(t + (CV_PTABLE + 32u) / 4u, pool + cv_pc_buf_c2[10][0], 480u, 270u, 480u, 12u);
        canvas_float_texture(t + (CV_PTABLE + 64u) / 4u, pool + cv_pc_buf_c2[11][0], 480u, 270u, 480u, 12u);
        canvas_float_texture(t + (CV_PTABLE + 96u) / 4u, pool + cv_pc_buf_c2[12][0], 480u, 270u, 480u, 12u);
        for (uint32_t j = 0; j < CV_PC_NBUF; ++j)
            make_v(t + (CV_PTABLE + 128u) / 4u + j * 4u, pool + cv_pc_buf_c2[j][0], cv_pc_buf_c2[j][1]);
        make_v(t + CV_PC_WB / 4u, cv_pc_wb_addr(CV_PC_WB_C2_OFFSET), CV_PC_WB_BYTES);
        for (uint32_t j = 0; j < CV_C2_NVBUF; ++j)
            make_v(t + CV_CTABLE / 4u + j * 4u, cv_addr(cv_c2_vbuf[j][0]), cv_c2_vbuf[j][1]);
        cv_c2_used++;
        if (c2_cold) cv_c2_cold_n++;
        if (cv_c2_logged != 1u) {
            lg("CANVAS: c2_nonvec order active (out=%s) seq=%u\n", (pf[1] & 4u) ? "bicubic" : "bilinear", seq);
            cv_c2_logged = 1u;
        }
    } else if (cv_c2_prev) {
        t[60] = t[61] = 1u;
        if (cv_c2_logged == 1u) {
            lg("CANVAS: c2_nonvec paused seq=%u\n", seq);
            cv_c2_logged = 0u;
        }
    }
#endif
#if CV_MV_FG
    /* a cold frame has no vectors whatever the source is: it ends no trial (after every window without FG) */
    if (cv_mv_prev && (!mvmode || shadow) && !cold && g_cv_lite < 3
#if CV_C2
        && !c2mode
#endif
        )
        cv_gov_route(0u);
#endif
#if CV_C236
    /* the 2.36 tier: a frame without game vectors (no target, no cam_mv / egomo frame, no shadow check), no c2, and the
       budget governor on its top tier (tier 0; tier 1 = own-flow LITE) */
    int c236 = 0, c236_cold = 0, c236_rep = 0, c236_fresh = 0, c236_exc = 0, c236_ladder = 0, c236_shx = 0;
    uint32_t c236_zd = 0u;
    uint32_t c236_par = 0u;
    {
        static int s_c236_uoff_prev = -1, s_user = -1;
        int user = __atomic_load_n(&cv_c236_user_off, __ATOMIC_ACQUIRE);
        if (s_user >= 0 && user != s_user) cv_gov_step_forget();   /* STEP: the player has chosen another mode */
        s_user = user;
        int uoff_now = __atomic_load_n(&cv_c236_user_off, __ATOMIC_ACQUIRE) && __atomic_load_n(&cv_c236_low, __ATOMIC_ACQUIRE) != 1;
        if (s_c236_uoff_prev == 1 && uoff_now == 0 && !cv_gov_c236_dear && cv_gov_no_vec() &&
            cv_gov_tier != CV_GOV_FULL && cv_gov_tier != CV_GOV_OFF) {
            cv_gov_tier = CV_GOV_FULL;
            cv_gov_bound = 0u; cv_gov_clear_win(); cv_gov_busy_clear();
        }
        s_c236_uoff_prev = uoff_now;
        uint32_t vec = 0u, c2 = 0u;
#if CV_MV_FG
        vec = mvmode ? (shadow ? 2u : 1u) : 0u;
#endif
#if CV_C2
        c2 = (uint32_t)c2mode;
#endif
        /* main.c io thread: the tier's work is taken now, if it has none. A frame that only checks vectors counts too: it runs on the tier's ladder when
           the work is there. A candidate without evidence is checked for minutes, every frame of them, and all that time FG mode Performance ran
           the net: 6.0 ms of the GPU instead of 3 (console 2026-12-29: 35 s until the candidate was dropped) */
        if (n_mids_out == 1u && !cv_plan_multi && vec != 1u && !c2 && cv_gov_tier == CV_GOV_FULL)
            __atomic_store_n(&cv_c236_ask, 1u, __ATOMIC_RELEASE);
        {   /* 5.5 MB of FlexibleMemory. Once the vectors have held for 120 frames they go back, unless a frame of the tier has run: then it is a game that has both
               kinds, and the work stays as ever */
            static uint32_t s_ran, s_held;
            if (__atomic_load_n(&g_cv_c236, __ATOMIC_ACQUIRE) != 2) s_ran = 0u;
            else if (cv_c236_prev) s_ran = 1u;
            s_held = vec == 1u ? s_held + (s_held < 120u) : 0u;
            __atomic_store_n(&cv_c236_idle, s_held >= 120u && !s_ran, __ATOMIC_RELEASE);
        }
        int ok = (n_mids_out == 1u) && !cv_plan_multi && cv_c236_frame_ok();
        c236_ladder = ok && cv_gov_tier == CV_GOV_FULL;
        c236 = !vec && !c2 && c236_ladder;
        c236_shx = vec == 2u && !c2 && c236_ladder;   /* a shadow check on the tier's ladder */
        int cont = (cv_c236_prev || cv_c236_keep) && cv_c236_pseq + 1u == seq;   /* seq - 1 wrote the 2.36 pyramid */
        c236_exc = c236_shx && cont && !t[61] && cv_c236_keep < CV_C236_KEEP_MAX;
        if (c236) {
            c236_cold = t[61] != 0u;   /* no valid history: P = B */
            c236_fresh = c236_cold || !cont;   /* a real entry: the field history of an older episode is cleared */
            c236_rep = c236_fresh || dt_us > 66667u || load;   /* the classic repeat guard; a warm return after an excursion is not one */
        }
        if (c236 && c236_fresh) {   /* every real switch, with its frame number (excursions are counted, not logged).
                                       GOVBUSY: a cold re-entry right after a busy skip (a strict alternation re-enters
                                       every second frame) is logged once per C236 window; the rest are counted in the
                                       window line (switches on) */
            static uint64_t s_on_log_t;
            uint64_t on_now = sceKernelGetProcessTime();
            cv_c236_on_n++;
            if (cv_busy_seq + 1u != seq || !s_on_log_t || on_now - s_on_log_t >= CV_C236_LOG_US) {
                if (cv_busy_seq + 1u == seq) s_on_log_t = on_now;
                lg("C236: seq %u: tier on: no game vectors, the 2.36 passes build the middle frame (budget governor tier "
                   "%u, measured; first frame repeats P, the field history cleared)\n", seq, cv_gov_tier);
            }
        } else if (!c236 && !c236_exc && (cv_c236_prev || cv_c236_keep) && ok) {
            cv_c236_off_n++;
            lg("C236: seq %u: tier off: %s\n", seq,
               vec == 1u ? "game vectors (one real B: the net starts cold)" :
               vec == 2u ? "unconfirmed game vectors / egomo for longer than an excursion (warm, A = the history)" :
               c2 ? "c2_nonvec (one real B)" :
               cv_gov_tier == CV_GOV_LITE ? "the budget governor's cheaper tier: own-flow LITE (warm, A = the history)" :
                                            "the budget governor's cheaper tier: own-flow CHEAP (warm, A = the history)");
        }
        if (c236_exc) cv_c236_exc_n++;
        if (!c236 && cv_c236_prev) {
#ifdef CV_OTABLE
            if (!vec || vec == 2u) {   /* to the own flow: warm (review canvas_live.h:2891: no copy-B before every egomo
                                          check slice); the encode of A and zero_evidence4 are refreshed in place */
                cv_own_enc_stale = cv_own_zev_stale = 1u;
                cv_own_pyr_seq = 0u;
            } else
#endif
            t[60] = t[61] = 1u;   /* to game vectors / c2: one real B, as leaving the vectors */
        }
        if (c236) {
#if CV_DEPTH_FG
            /* depth_near runs after retain_b (review canvas_live.h:2896: the plausibility check goes on); depth_mbs not */
            if (zread && cv_c236_depth_pass() >= CV_COUNT) { cv_zn_read--; zread = 0u; z1080 = 0; zf[0] = 0u; }
            c236_zd = zread ? 1u + (zuse ? 1u : 0u) : 0u;   /* ZCAM: B's depth this frame (1), A's too (2: the frame before read it) */
            cv_zn_used -= zuse; zuse = 0u; zf[1] = 0u;
#endif
        }
    }
#endif
#ifdef CV_OTABLE
    int own_active = g_cv_lite < 3
#if CV_MV_FG
                     && (!mvmode || shadow)
#endif
#if CV_C2
                     && !c2mode
#endif
#if CV_C236
                     && !c236
#endif
                     ;
    uint32_t own_tier = 0u;
    if (own_active) {
        own_tier = cv_gov_tier >= CV_GOV_CHEAP ? 2u : (cv_gov_tier == CV_GOV_LITE ? 1u : 0u);
#if CV_C236
        if (c236_shx) own_tier = 2u;   /* a shadow check on the 2.36 ladder: the cheapest own flow (its output is one frame) */
#endif
        if (cv_keep_only) own_tier = 2u;   /* the same: nothing of it is shown */
        if (!t[61]) {   /* warm frame: refresh stale history state in place without copy-B blinking */
            if (own_tier < 2u && cv_own_enc_stale) t[62] |= 1u;     /* CHEAP -> LITE/FULL: re-encode A in encode_0 */
            if (own_tier == 0u && cv_own_zev_stale) t[62] |= 2u;    /* LITE/CHEAP -> FULL: ignore stale zero_evidence4 */
        }
        if (own_tier > 0u) {
            uint32_t prev_valid = (!t[60] && cv_own_pyr_seq && cv_own_pyr_seq + 1u == seq) ? 1u : 0u;
            uint32_t *of = t + CV_OTABLE / 4u;
            of[0] = own_tier; of[1] = prev_valid; of[2] = of[3] = 0u;
            for (uint32_t j = 0; j < CV_TR_NVBUF; ++j)
                make_v(t + (CV_OTABLE + 16u) / 4u + j * 4u, cv_addr(cv_tr_vbuf[j][0]), cv_tr_vbuf[j][1]);
        } else {
            memset(t + CV_OTABLE / 4u, 0, 128u);
        }
        if (1u + own_tier != cv_own_logged && !cv_keep_only) {
            static const char *tnames[3] = { "FULL (RIFE 5-block + 2xLK + JBU)", "LITE (RIFE b0..1 + pyr_lk + 1xLK + gather_fast)",
                                             "CHEAP (pure pyr_lk + gather_fast)" };
            lg("CANVAS: own-flow synthesis tier %u: %s (shadow=%d, seq=%u)\n", own_tier, tnames[own_tier],
#if CV_MV_FG
               shadow,
#else
               0,
#endif
               seq);
            cv_own_logged = 1u + own_tier;
        }
    } else {
        cv_own_enc_stale = cv_own_zev_stale = cv_own_pyr_seq = 0u;
        memset(t + CV_OTABLE / 4u, 0, 128u);
    }
#endif

    uint8_t *slotb = g_gpu + SLOT0 + slot * SLOT_SZ;
    uint64_t label = (uint64_t)(uintptr_t)(slotb + 0x900u);
    uint64_t ts = (uint64_t)(uintptr_t)(page + CV_STAMPS);
    uint32_t *start = (uint32_t *)(page + CV_DCB);
    uint32_t *p = start;
    *p++ = PKT3(0x46, 1, 0); *p++ = 0x2Eu;
    *p++ = PKT3(0x46, 1, 0); *p++ = 0x407u;
    p = canvas_stamp(p, label + 8u, 0, seq);
    *p++ = PKT3(0x3C, 6, 0); *p++ = 0x13u; *p++ = (uint32_t)(label + 8u);
    *p++ = (uint32_t)((label + 8u) >> 32); *p++ = seq; *p++ = 0xffffffffu; *p++ = 0x0au;
    *p++ = PKT3(0x58, 6, 0); *p++ = 0x82003fc0u;   /* all of B: tiled on a Neo it covers more (main.c, neo_tiled_scan_bytes) */
    *p++ = (g_t_is_neo > 0 && tile != 8u ? ((pitch + 255u) & ~255u) * 1152u : pitch * 1088u) * 4u >> 8; *p++ = 0;
    *p++ = (uint32_t)(B >> 8); *p++ = (uint32_t)(B >> 40); *p++ = 0x0au;
#if CV_DEPTH_FG
    if (zread
#if CV_CFZ
        || cfzmode   /* the stand-in reads the depth in gmv_splat / gmv_resolve even when c236 took zread back */
#endif
        ) {   /* the game's depth: flush the DB metadata (HTILE) and DB caches over the target (gv emit_capture) */
        *p++ = PKT3(0x46, 1, 0); *p++ = 0x2Cu;
        *p++ = PKT3(0x58, 6, 0); *p++ = 0x86007FC0u; *p++ = (zbytes + 255u) >> 8; *p++ = 0;
        *p++ = (uint32_t)(zaddr >> 8); *p++ = (uint32_t)(zaddr >> 40); *p++ = 0x0au;
    }
#endif
#if CV_MV_FG
    if (mvmode && !cammode && !egomode && !cfzmode) {  /* the game's velocity target: CB actions over it (CB_META was flushed at the top) */
        *p++ = PKT3(0x58, 6, 0); *p++ = 0x86007FC0u; *p++ = (mbytes + 255u) >> 8; *p++ = 0;
        *p++ = (uint32_t)(maddr >> 8); *p++ = (uint32_t)(maddr >> 40); *p++ = 0x0au;
    }
#endif
    *p++ = PKT3(0x58, 6, 0); *p++ = 0x80c40000u; *p++ = 1; *p++ = 0; *p++ = 0; *p++ = 0; *p++ = 0x0au;
    *p++ = PKT3(0x58, 6, 0); *p++ = 0x88400000u; *p++ = 1; *p++ = 0; *p++ = 0; *p++ = 0; *p++ = 0x0au;
#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE
    int shot_entered = 0, shot_active = 0;
    ShotFrameInfo shot_fi;
    uint32_t *shot_dcb_end = (uint32_t *)(page + CV_DCB_END);
    {
        memset(&shot_fi, 0, sizeof(shot_fi));
        uint32_t scan_bytes = (tile == 8u) ? (pitch * 1080u * 4u) : (pitch * 1088u * 4u);
        shot_fi.seq = seq;
        shot_fi.format = sfmt ? sfmt : g_attr.format;
        shot_fi.dfmt = dfmt;
        shot_fi.width = g_bw; shot_fi.height = g_bh; shot_fi.pitch = pitch;
        shot_fi.tiling_mode = g_attr.tilingMode; shot_fi.tile_idx = tile;
        shot_fi.neo = g_is_neo > 0 ? 1u : 0u;
        if (g_cv_lite == 3) {
            shot_fi.a_addr = history;
            shot_fi.a_w = 1920u; shot_fi.a_h = 1080u; shot_fi.a_pitch = 1920u;
            shot_fi.a_tiling = 1u; shot_fi.a_tile_idx = 8u; shot_fi.a_layout = 1u;
            shot_fi.a_bytes = CV_PCL_HIST_BYTES;
        } else if (cold || ringm) {
            shot_fi.a_addr = cold ? B : g_buf[ring_a < 0 ? 0 : ring_a];
            shot_fi.a_w = 1920u; shot_fi.a_h = 1080u; shot_fi.a_pitch = pitch;
            shot_fi.a_tiling = g_attr.tilingMode; shot_fi.a_tile_idx = tile; shot_fi.a_layout = 0u;
            shot_fi.a_bytes = scan_bytes;
        } else {
            shot_fi.a_addr = history;
            shot_fi.a_w = 1920u; shot_fi.a_h = 1080u; shot_fi.a_pitch = 1920u;
            shot_fi.a_tiling = 1u; shot_fi.a_tile_idx = 8u; shot_fi.a_layout = 0u;
            shot_fi.a_bytes = 1920u * 1080u * 4u;
        }
        shot_fi.g_addr = mid;
        if (g_cv_720) {
            shot_fi.g_w = 1280u; shot_fi.g_h = 720u; shot_fi.g_pitch = 1280u;
            shot_fi.g_tiling = 1u; shot_fi.g_tile_idx = 8u; shot_fi.g_bytes = 1280u * 720u * 4u;
        } else if (mid >= g_scan_lin_lo && mid < g_scan_lin_hi) {   /* main.c scan_lin: our linear Neo scanout */
            shot_fi.g_w = 1920u; shot_fi.g_h = 1080u; shot_fi.g_pitch = pitch;
            shot_fi.g_tiling = 1u; shot_fi.g_tile_idx = 8u; shot_fi.g_bytes = pitch * 1080u * 4u;
        } else {
            shot_fi.g_w = 1920u; shot_fi.g_h = 1080u; shot_fi.g_pitch = pitch;
            shot_fi.g_tiling = g_attr.tilingMode; shot_fi.g_tile_idx = tile; shot_fi.g_bytes = scan_bytes;
        }
        shot_fi.b_addr = B;
        shot_fi.b_w = 1920u; shot_fi.b_h = 1080u; shot_fi.b_pitch = pitch;
        shot_fi.b_tiling = g_attr.tilingMode; shot_fi.b_tile_idx = tile; shot_fi.b_bytes = scan_bytes;
        shot_fi.gov_tier = cv_gov_tier == CV_GOV_FULL && cv_lt.light ? (uint32_t)CV_GOV_LITE : cv_gov_tier;
        shot_fi.lite_level = g_cv_lite;
        shot_fi.cv_720 = g_cv_720;
#if CV_MV_FG
        shot_fi.pcmode = (uint32_t)pcmode;
        shot_fi.mvmode = mvmode && !cfzmode;   /* the camfit stand-in is no vector frame */
        shot_fi.shadow = (uint32_t)(shadow && !cfzmode);
#endif
#if CV_C2
        shot_fi.c2mode = (uint32_t)c2mode;
#endif
#if CV_CAMMV
        shot_fi.cammode = (uint32_t)cammode;
#endif
#if CV_EGOMO
        shot_fi.egomode = (uint32_t)egomode;
#endif
        shot_fi.cold = t[61];
        shot_fi.hitch_or_cold = t[60];
#if CV_MV_FG && defined(CV_GFLAGS2)
        shot_fi.gmv_flags = __atomic_load_n(&cv_gmv_flags, __ATOMIC_ACQUIRE);
#endif
        shot_fi.flip_period_us = dt_us;
        shot_fi.route = route;
        shot_fi.out_pass = "unknown";
        if (!cv_keep_only) p = shot_emit_pre(p, shot_dcb_end, &shot_fi, &shot_entered);
        shot_active = shot_entered;
    }
#endif
    *p++ = PKT3(0x76, 4, 1); *p++ = 0x207; *p++ = 64; *p++ = 1; *p++ = 1;
#if CV_MV_FG && defined(CV_SQV)
    if (smem && mvmode) {
        uint32_t *st = (uint32_t *)(smem + (slot & 7u) * 0x100u);
        const uint64_t sa = (uint64_t)(uintptr_t)st, sc = (uint64_t)(uintptr_t)smem + CV_SQV_CODE;
        const uint32_t sw = (svt[2] & 16383u) + 1u, sh = ((svt[2] >> 14) & 16383u) + 1u;
        const float k[2] = { (float)sw * (1.f / 1920.f), (float)sh * (1.f / 1080.f) };
        memcpy(st, svt, 32u);
        make_v(st + 8, (uint64_t)(uintptr_t)smem + CV_SQV_V, 960u * 540u * 4u);
        memcpy(st + 12, k, 8u); st[14] = sw - 1u; st[15] = sh - 1u;
        p = canvas_stamp(p, sa + 0xC0u, 1, 0);
        *p++ = PKT3(0x76, 3, 1); *p++ = 0x240; *p++ = (uint32_t)sa; *p++ = (uint32_t)(sa >> 32);
        *p++ = PKT3(0x76, 3, 1); *p++ = 0x20C; *p++ = (uint32_t)(sc >> 8); *p++ = (uint32_t)(sc >> 40);
        *p++ = PKT3(0x76, 3, 1); *p++ = 0x212; *p++ = SQV8_RSRC1; *p++ = SQV8_RSRC2;
        *p++ = PKT3(0x15, 4, 1); *p++ = 120u; *p++ = 68u; *p++ = 1; *p++ = 1;
        PASS_BARRIER();
        p = canvas_stamp(p, sa + 0xC8u, 1, 0);
        const uint32_t un = cv_sqv_used++;
        if (!un || un == 300u || un % 9000u == 8999u)
            lg("CANVAS: PACKED VELOCITY USED in %u frames: %010llx %ux%u 2_10_10_10, channels %u %u, decode x %.4f * v, y %.4f * v, %s | sqv8 %u us a frame on the GPU (%u measured)\n", un + 1u,
               (unsigned long long)maddr, sw, sh, (svt[3] & 7u) - 4u, ((svt[3] >> 3) & 7u) - 4u, (double)sdec[0], (double)sdec[1], shadow ? "in the check" : "for the picture",
               cv_sqv_tn && cv_rate ? (uint32_t)(cv_sqv_ticks * 1000ull / cv_rate / cv_sqv_tn) : 0u, cv_sqv_tn);
    }
#endif
#ifdef CV_RECT
    if (rect > 0 && (zread || rvel)) {
        uint32_t *rt = (uint32_t *)(rmem + (slot & 7u) * 0x400u);
        const uint64_t ra = (uint64_t)(uintptr_t)rt, rc = (uint64_t)(uintptr_t)rmem + CV_RECT_IN;
        const uint32_t *zt = zread ? rzt : rvt;
        const float c[4] = { rr[0], rr[1], 1.f / rr[2], 1.f / rr[3] }, far = zrev ? 0.f : 1.f;
        memcpy(rt, zt, 32u);
        memcpy(rt + 8, rvel ? rvt : rzt, 32u);
        rt[9] = (rt[9] & ~(15u << 26)) | (4u << 26);          /* UINT: the bits */
        make_v(rt + 16, (uint64_t)(uintptr_t)rmem + CV_RECT_Z, CV_RECT_PX * 4u);
        make_v(rt + 20, (uint64_t)(uintptr_t)rmem + CV_RECT_V, CV_RECT_PX * 4u);
        memcpy(rt + 24, c, 16u);
        rt[28] = zread | (uint32_t)(zrev != 0) << 1; rt[29] = rnone; memcpy(rt + 30, &far, 4u); rt[31] = 0u;
        memcpy(rt + 32, t + 56, 16u);
        for (int j = 0; j < 2; ++j) {
            const uint32_t s2 = (j ? rt[10] : zt[2]);
            const float wh[2] = { (float)((s2 & 16383u) + 1u), (float)(((s2 >> 14) & 16383u) + 1u) };
            memcpy(rt + 36 + 2 * j, wh, 8u);
            if (!j) { const float i[2] = { 1.f / wh[0], 1.f / wh[1] }; memcpy(rt + 40, i, 8u); }
        }
        *p++ = PKT3(0x76, 3, 1); *p++ = 0x240; *p++ = (uint32_t)ra; *p++ = (uint32_t)(ra >> 32);
        *p++ = PKT3(0x76, 3, 1); *p++ = 0x20C; *p++ = (uint32_t)(rc >> 8); *p++ = (uint32_t)(rc >> 40);
        *p++ = PKT3(0x76, 3, 1); *p++ = 0x212; *p++ = RIN8_RSRC1; *p++ = RIN8_RSRC2;
        *p++ = PKT3(0x15, 4, 1); *p++ = 120u; *p++ = 68u; *p++ = 1; *p++ = 1;
        PASS_BARRIER();
        if (rvel && ++cv_rect_used == 1u)
            lg("CANVAS: RECT USED: the scene %ux%u lies at (%u, %u) %ux%u of the picture, decode x %.4f * raw %+.4f, y %.4f * raw %+.4f\n", (rvt[2] & 16383u) + 1u, ((rvt[2] >> 14) & 16383u) + 1u,
               (unsigned)rr[0], (unsigned)rr[1], (unsigned)rr[2], (unsigned)rr[3], (double)rdec[0], (double)rdec[2], (double)rdec[1], (double)rdec[3]);
    }
#endif
#if CV_CAMMV && CV_MV_FG
    if (cammode) {   /* xcam8: the camera vectors of this frame (its own table; the canvas table is set right after) */
        uint32_t *ct = (uint32_t *)(page + CV_CAM_TAB);
        memcpy(ct, t + CV_ZTEX / 4u, 32u);                 /* T# of the game's depth (gv_zfg_target) */
        make_v(ct + 8, maddr, CV_CAM_BYTES);
        ct[12] = (uint32_t)(zrev != 0); ct[13] = ct[14] = ct[15] = 0;
        memcpy(ct + 16, camh, sizeof(camh));
        uint64_t ctab = (uint64_t)(uintptr_t)ct, cpg = (uint64_t)(uintptr_t)(g_gpu + g_xcam_off);
        uint64_t cts = (uint64_t)(uintptr_t)(page + CV_CAM_STAMP);
        p = canvas_stamp(p, cts, 1, 0);
        *p++ = PKT3(0x76, 3, 1); *p++ = 0x240; *p++ = (uint32_t)ctab; *p++ = (uint32_t)(ctab >> 32);
        *p++ = PKT3(0x76, 3, 1); *p++ = 0x20C; *p++ = (uint32_t)(cpg >> 8); *p++ = (uint32_t)(cpg >> 40);
        *p++ = PKT3(0x76, 3, 1); *p++ = 0x212; *p++ = XCAM8_RSRC1; *p++ = XCAM8_RSRC2;
        *p++ = PKT3(0x15, 4, 1); *p++ = 60u; *p++ = 34u; *p++ = 1; *p++ = 1;
        PASS_BARRIER();
        p = canvas_stamp(p, cts + 8u, 1, 0);
    }
#endif
#if CV_EGOMO && CV_MV_FG
    if (egomode) {   /* egomo: 5 GCN passes (pyr -> bm -> solve -> vec -> ref) write maddr (480x270 16_16 FLOAT) */
        uint32_t *et = (uint32_t *)(page + CV_EGO_TAB);
        uint64_t ebase = (uint64_t)(uintptr_t)cv_ego_buf;
        float efx = 1.303225f, efy = 2.316845f;
        gv_egomo_fx_fy(&efx, &efy);
        memcpy(et + 0,  t + 0, 32u);                                                      /* +0x00 T# A */
        memcpy(et + 8,  t + 8, 32u);                                                      /* +0x20 T# B */
        memcpy(et + 16, t + CV_ZTEX / 4u, 32u);                                           /* +0x40 T# Z */
        memcpy(et + 24, t + 56, 16u);                                                     /* +0x60 S# normalized */
        _Static_assert(0x0C8000u <= CV_HUD_OFFSET && 0x0C8000u <= CV_A4_OFFSET && 0x0C8000u <= CV_GMV_VEC_OFFSET, "egomo garlic scratch");
        int ego_garlic = pool && !(g_cv_np & CV_NP_SCRATCH);                              /* transient pyramids & raw vectors in WB_GARLIC scratch (0 B extra DM) */
        uint64_t esrc = ego_garlic ? pool : ebase + 0x080000u;                            /* flex fallback: the arena's own +0x080000.. (never aliases ego_vec_out at +0) */
        uint32_t ego_lite = (cv_gov_tier || shadow) ? 2u : 0u;
        uint32_t ego_warm = (!cold && cv_ego_pseq != 0u && seq == cv_ego_pseq + 1u) ? 0u : 4u;
        et[28] = (uint32_t)(zrev != 0) | ego_lite | ego_warm; et[29] = seq;
        memcpy(&et[30], &efx, 4u); memcpy(&et[31], &efy, 4u);                             /* +0x70 {flags, seq, fx, fy} */
        make_v(et + 32, esrc + 0x080000u, 480u * 270u);                                   /* +0x80 V# A4_y */
        make_v(et + 36, esrc + 0x0A0000u, 480u * 270u);                                   /* +0x90 V# B4_y */
        make_v(et + 40, esrc + 0x0C0000u, 0x3100u);                                       /* +0xA0 V# A16_y */
        make_v(et + 44, esrc + 0x0C4000u, 0x3100u);                                       /* +0xB0 V# B16_y */
        make_v(et + 48, ebase + (cv_ego_spar ? 0x158000u : 0x148000u), CV_EGO_SAMP_BYTES);/* +0xC0 V# ego_samp */
        make_v(et + 52, ebase + 0x168000u, 0x2800u);                                      /* +0xD0 V# ego_pose (+10 KB scratch) */
        make_v(et + 56, esrc + 0x000000u, CV_EGO_VEC_BYTES);                              /* +0xE0 V# ego_vec_raw */
        make_v(et + 60, maddr, CV_EGO_VEC_BYTES);                                         /* +0xF0 V# ego_vec_out */
        static const struct { uint8_t sh; uint32_t r1, r2, gx, gy; } ep[6] = {
            { 0u, EGOMO_PYR_RSRC1,   EGOMO_PYR_RSRC2,   30u, 34u },
            { 1u, EGOMO_BM_RSRC1,    EGOMO_BM_RSRC2,    40u, 23u },
            { 2u, EGOMO_SOLVE_RSRC1, EGOMO_SOLVE_RSRC2, 17u,  1u },
            { 2u, EGOMO_SOLVE_RSRC1, EGOMO_SOLVE_RSRC2,  1u,  2u },
            { 3u, EGOMO_VEC_RSRC1,   EGOMO_VEC_RSRC2,   60u, 34u },
            { 4u, EGOMO_REF_RSRC1,   EGOMO_REF_RSRC2,   60u, 34u },
        };
        uint64_t etab = (uint64_t)(uintptr_t)et, ets = (uint64_t)(uintptr_t)(page + CV_EGO_STAMP);
        uint32_t eprobe = (uint32_t)((cv_ego_frames & CV_EGO_PROBE_MASK) == 1u);
        memset(page + CV_EGO_STAMP, 0, CV_EGO_NSTAMPS * 8u);
        p = canvas_stamp(p, ets, 1, 0);
        *p++ = PKT3(0x76, 3, 1); *p++ = 0x240; *p++ = (uint32_t)etab; *p++ = (uint32_t)(etab >> 32);
        for (uint32_t ei = 0; ei < 6u; ++ei) {
            uint64_t epg = ebase + cv_ego_off[ep[ei].sh];
            uint32_t egx = (ei == 2u && ego_lite) ? 9u : ep[ei].gx;
            *p++ = PKT3(0x76, 3, 1); *p++ = 0x20C; *p++ = (uint32_t)(epg >> 8); *p++ = (uint32_t)(epg >> 40);
            *p++ = PKT3(0x76, 3, 1); *p++ = 0x212; *p++ = ep[ei].r1; *p++ = ep[ei].r2;
            *p++ = PKT3(0x15, 4, 1); *p++ = egx; *p++ = ep[ei].gy; *p++ = 1; *p++ = 1;
            if (eprobe) p = canvas_stamp(p, ets + (2u + 2u * ei) * 8u, 1, 0);
            if (ei < 5u) {
                PASS_BARRIER();   /* post-egomo_ref barrier omitted: maddr is read only after box8..gmv_clear barriers */
                if (eprobe) p = canvas_stamp(p, ets + (3u + 2u * ei) * 8u, 1, 0);
            }
        }
        p = canvas_stamp(p, ets + 8u, 1, 0);
        cv_ego_pprobe = eprobe;
    }
#endif
    uint64_t table = (uint64_t)(uintptr_t)t;
    *p++ = PKT3(0x76, 3, 1); *p++ = 0x240; *p++ = (uint32_t)table; *p++ = (uint32_t)(table >> 32);
    p = canvas_stamp(p, ts, 1, 0);
    uint64_t gb = cv_addr(CV_CODE_OFFSET);  /* SET_PASS adds the compiled code offset. */
    const uint8_t *order = NULL;
    uint32_t count = CV_COUNT, wait = CV_WAIT_PASS;
#if CV_MV_FG
    count = CV_BASE_COUNT;   /* the gmv passes only in mv mode */
#endif
#ifdef CV_OTABLE
    if (own_active && own_tier == 1u) { order = cv_lite_order; count = CV_LITE_COUNT; wait = CV_LITE_WAIT; }
    else if (own_active && own_tier == 2u) { order = cv_cheap_order; count = CV_CHEAP_COUNT; wait = CV_CHEAP_WAIT; }
#endif
#if CV_MV_FG
    if (mvmode) { order = cv_mv_order; count = CV_MV_COUNT; wait = CV_MV_WAIT; }
#if CV_PC
    if (mvmode && !shadow && (pcmode || g_cv_lite >= 3)) { order = cv_pc_order; count = CV_PC_COUNT; wait = CV_PC_WAIT; }
#endif
#if CV_TRUST
    if (shadow) {
#ifdef CV_OTABLE
        if (own_tier == 1u) { order = cv_sh_lite_order; count = cv_sh_lite_count; wait = CV_LITE_WAIT; }
        else if (own_tier == 2u) { order = cv_sh_cheap_order; count = cv_sh_cheap_count; wait = CV_CHEAP_WAIT; }
        else
#endif
        { order = cv_sh_order; count = cv_sh_count; wait = CV_WAIT_PASS; }
    }
#endif
#endif
#if CV_C2
    if (c2mode) {
        order = cv_c2_order; count = CV_C2_COUNT; wait = CV_C2_WAIT;
#if CV_MV_FG && CV_TRUST
        if (c2shadow) { order = cv_c2_sh_order; count = cv_c2_sh_count; wait = cv_c2_sh_wait; }
#endif
    }
#endif
    if (ringm) {   /* retain_b (last in every order) copies B into the history: none in ring mode (2, 4) */
        if ((order ? order[count - 1u] : count - 1u) != CV_RETAIN_PASS) {
            lg("CANVAS: lite ring: the last pass is not retain_b, native only\n");
            __atomic_store_n(&cv_fault, 1, __ATOMIC_RELEASE);
#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE
            shot_on_build_abort(&shot_entered);
#endif
            return 0;
        }
        count--;
    }
#if CV_WIDE
    uint32_t wof = mvmode && cv_mv_wide ? cv_passw[0].of : 0xffffffffu;   /* gmv_splat -> gmv_splat_w */
#endif
#if CV_C236
    if (c236) {   /* the 2.36 passes (their own table and code in g_gpu), then retain_b on the canvas table */
        int32_t wst = 0;
        cv_c236_zc_t zc = { (uint32_t *)(page + CV_EGO_TAB), 0u, 0u, 0u, 0u };
#if CV_DEPTH_FG
        zc.mode = c236_zd ? __atomic_load_n(&cv_c236_zc, __ATOMIC_ACQUIRE) : 0u;
        if (zc.mode) {   /* ZCAM: depth_near of B first (the canvas table is current), so the camera fit and zc8 see it */
            uint32_t zp = cv_c236_depth_pass();
            zc.depth = c236_zd;
            zc.zb = cv_addr(zslot);
            zc.za = cv_addr(zslot == CV_DEPTH_B_OFFSET ? CV_DEPTH_A_OFFSET : CV_DEPTH_B_OFFSET);
            SET_PASS(cv_pass[zp].offset, cv_pass[zp].r1, cv_pass[zp].r2);
            *p++ = PKT3(0x15, 4, 1); *p++ = cv_pass[zp].gx; *p++ = cv_pass[zp].gy; *p++ = 1; *p++ = 1;
            PASS_BARRIER();
        }
#endif
#if CV_CAMCAP
        cv_c236_cv_zt = z1080 ? t + CV_ZTEX / 4u : NULL;   /* CAMVEC (dev): 1080p game depth T# (cv8 loads at display px) */
        cv_c236_cv_zrev = (uint32_t)(zrev != 0);
        cv_c236_cv_page = page;   /* R7b: the cv8 table + counters live in the canvas page (0xF00..0xFC0) */
#endif
        uint32_t *q = cv_c236_emit_multi(p, ts, B, history, mid_addrs, n_mids_out, pitch, tile, dfmt, slot, seq,
                                         handle, mid_indices, c236_cold, c236_rep, c236_fresh, &c236_par, &wst, &zc);
        if (!q) {
            lg("CANVAS: WaitFlipDone rejected 0x%08x, native only\n", (unsigned)wst);
            __atomic_store_n(&cv_fault, 1, __ATOMIC_RELEASE);
#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE
            shot_on_build_abort(&shot_entered);
#endif
            return 0;
        }
        p = q;
        *p++ = PKT3(0x58, 6, 0); *p++ = 0x88400000u; *p++ = 1; *p++ = 0; *p++ = 0; *p++ = 0; *p++ = 0x0au;
        *p++ = PKT3(0x76, 3, 1); *p++ = 0x240; *p++ = (uint32_t)table; *p++ = (uint32_t)(table >> 32);
        SET_PASS(cv_pass[CV_RETAIN_PASS].offset, cv_pass[CV_RETAIN_PASS].r1, cv_pass[CV_RETAIN_PASS].r2);
        *p++ = PKT3(0x15, 4, 1); *p++ = cv_pass[CV_RETAIN_PASS].gx; *p++ = cv_pass[CV_RETAIN_PASS].gy; *p++ = 1; *p++ = 1;
        PASS_BARRIER();
#if CV_DEPTH_FG
        if (zread && !zc.mode) {   /* the game's depth into depth B for the plausibility check in canvas_harvest (and A of the next frame) */
            uint32_t zp = cv_c236_depth_pass();
            SET_PASS(cv_pass[zp].offset, cv_pass[zp].r1, cv_pass[zp].r2);
            *p++ = PKT3(0x15, 4, 1); *p++ = cv_pass[zp].gx; *p++ = cv_pass[zp].gy; *p++ = 1; *p++ = 1;
            PASS_BARRIER();
        }
#endif
        p = canvas_stamp(p, ts + CV_C236_N * 8u, 1, 0);
        order = NULL; count = CV_C236_N; wait = CV_C236_WAIT;
#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE
        shot_fi.out_pass = "c236 warp8";
#endif
    }
#endif
#ifdef CV_FLOW_T_PASS
    uint32_t ft_mode = 0u, sf_kind = 0u, ft_is_gv = 0u;
    int net_t = 0;   /* x3 / x4: every generated frame from pc_out_t, not from flow_t + gather_t (and pc_out) */
#if CV_MV_FG && CV_PC
    net_t = pcmode && g_cv_lite < 3;
#endif
    uint32_t fp_i = CV_FLOW_T_PASS, gp_i = CV_GATHER_T_PASS;
    uint32_t fp_y = CV_HY_COUNT, gp_y = CV_HY_COUNT, gp_v = CV_720_COUNT;
    if (n_mids_out >= 2u) {
#if CV_C2
        if (c2mode) { ft_mode = 3u; sf_kind = 0u; ft_is_gv = 0u; }
        else
#endif
#if CV_MV_FG && CV_PC
        if (mvmode && !shadow && (pcmode || g_cv_lite >= 3)) { ft_mode = 2u; sf_kind = 0u; ft_is_gv = 1u; }
        else
#endif
#ifdef CV_OTABLE
        if ((own_active || (
#if CV_MV_FG
            shadow
#else
            0
#endif
            )) && own_tier > 0u) {
            ft_mode = 1u;
            ft_is_gv = 0u;
#ifdef CV_GFLAGS2
            sf_kind = ((t[CV_GFLAGS2 / 4u] & 256u) != 0u) ? 2u : 0u;
#else
            sf_kind = 0u;
#endif
        }
        else
#endif
        {
            ft_mode = 0u;
#if CV_MV_FG
            ft_is_gv = (mvmode && !shadow) ? 1u : 0u;
#endif
#ifdef CV_GFLAGS2
            sf_kind = (!ft_is_gv && ((t[CV_GFLAGS2 / 4u] & 256u) != 0u)) ? 1u : 0u;
#else
            sf_kind = 0u;
#endif
        }
        if (g_cv_lite == 3) {
            for (fp_y = 0u; fp_y < CV_HY_COUNT && !(cv_passy[fp_y].of == fp_i && !cv_passy[fp_y].m720); ++fp_y) {}
            for (gp_y = g_cv_720 ? 0u : CV_HY_COUNT; gp_y < CV_HY_COUNT && !(cv_passy[gp_y].of == gp_i && cv_passy[gp_y].m720); ++gp_y) {}
            if (gp_y >= CV_HY_COUNT)
                for (gp_y = 0u; gp_y < CV_HY_COUNT && !(cv_passy[gp_y].of == gp_i && !cv_passy[gp_y].m720); ++gp_y) {}
        } else if (g_cv_720) {
            for (gp_v = 0u; gp_v < CV_720_COUNT && cv_720_of[gp_v] != gp_i; ++gp_v) {}
        }
#ifdef CV_FT_CTRL
        uint32_t ft_fl = (ft_mode << 16) | (sf_kind << 18) | (ft_is_gv ? (1u << 20) : 0u);
        uint32_t *fc = t + CV_FT_CTRL / 4u;
        /* the phases of an even pair; canvas_set_phases replaces them right before the submit, when the refreshes this
           pair will be shown on are known */
        fc[0] = (65536u + (n_mids_out + 1u) / 2u) / (n_mids_out + 1u) | ft_fl;
        fc[1] = (65536u * n_mids_out + (n_mids_out + 1u) / 2u) / (n_mids_out + 1u) | ft_fl;
        fc[2] = 32768u | ft_fl;   /* the middle one of x4 (pc_out_t only) */
        fc[3] = 0u;
        canvas_scene_texture(t + CV_FT_MID0 / 4u, mid_addrs[0], g_cv_720 ? 1280u : 1920u, g_cv_720 ? 720u : 1080u,
                             g_cv_720 ? 1280u : pitch, g_cv_720 ? 8u : tile, dfmt);
        canvas_scene_texture(t + CV_FT_MID1 / 4u, mid_addrs[n_mids_out == 2u ? 1u : 2u],
                             g_cv_720 ? 1280u : 1920u, g_cv_720 ? 720u : 1080u,
                             g_cv_720 ? 1280u : pitch, g_cv_720 ? 8u : tile, dfmt);
#endif
    }
#endif
#ifdef CV_RECT
    int rout = 0;
    const cv_rect_out_t ro = { t, rmem, mid_addrs, rr, rdec, slot, n_mids_out, pitch, tile, dfmt, rvel ? (rvt[1] >> 26) & 15u : 7u, rvel && !shadow && !t[60] &&
                               !((t[CV_GFLAGS2 / 4u + 3u] & 2u) && (t[CV_GFLAGS2 / 4u] & 128u)) };   /* the passes know the edge themselves */
    cv_rect_mids[slot & 7u] = 0u;
#endif
    uint32_t keep_to = wait;   /* cv_keep_only: from here to the pass that writes the generated frame nothing is dispatched */
#if CV_MV_FG && CV_PC
    if (order == cv_pc_order || order == cv_mv_order)   /* with game vectors: from the first pass that only one of the two has */
        for (keep_to = 0u; keep_to < wait && cv_pc_order[keep_to] == cv_mv_order[keep_to]; ++keep_to) {}
#endif
#if CV_C236
    for (uint32_t k = 0; !c236 && k < count; ++k) {
#else
    for (uint32_t k = 0; k < count; ++k) {
#endif
        uint32_t i = order ? order[k] : k;
#ifdef CV_RECT
        if (rect > 0 && !cv_keep_only && k == wait + 1u) { p = canvas_rect_out(p, &ro, g_cv_lite != 3 && !cold); rout = 1; }
#endif
        if (k == wait || (k == 0u && g_cv_fence0)) {   /* cv_fence0: also before the first pass (stamp rewritten at wait) */
            uint32_t nw = cv_keep_only ? 0u : (k == wait && n_mids_out > 1u) ? n_mids_out : 1u;
            for (uint32_t wi = 0u; wi < nw; ++wi) {
                uint32_t wait_idx = (k == wait && n_mids_out > 1u) ? mid_indices[wi] : mid_index;
                int32_t status = insert_wait_flip_done(p, 7, handle, wait_idx);
                if (status != 0) {
                    lg("CANVAS: WaitFlipDone rejected 0x%08x, native only\n", (unsigned)status);
                    __atomic_store_n(&cv_fault, 1, __ATOMIC_RELEASE);
#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE
                    shot_on_build_abort(&shot_entered);
#endif
                    return 0;
                }
                p += 7;
            }
            p = canvas_stamp(p, ts + (CV_COUNT + 1u) * 8u, 1, 0);
        }
        if ((cv_keep_only && k <= wait && k >= keep_to) || (study >= 0 && (i == cv_mv_order[4] || i == CV_RETAIN_PASS))) { p = canvas_stamp(p, ts + (k + 1u) * 8u, 1, 0); continue; }
#ifdef CV_FLOW_T_PASS
        if (k == wait && (n_mids_out == 2u || (net_t && n_mids_out == 3u))) {   /* x3 (30 -> 90 / 33 -> 100): emit t = 1/3 (mid0) and t = 2/3 (mid1) */
            if (net_t) p = canvas_net_phases(p, gb, n_mids_out, t[CV_LAYER / 4u + 3u] != 0u);
            for (uint32_t m = net_t ? 2u : 0u; m < 2u; ++m) {
#ifdef CV_FLOW_T_CLEAR_PASS
                SET_PASS(cv_pass[CV_FLOW_T_CLEAR_PASS].offset, cv_pass[CV_FLOW_T_CLEAR_PASS].r1, cv_pass[CV_FLOW_T_CLEAR_PASS].r2);
                *p++ = PKT3(0x15, 4, 1); *p++ = cv_pass[CV_FLOW_T_CLEAR_PASS].gx; *p++ = cv_pass[CV_FLOW_T_CLEAR_PASS].gy; *p++ = 1; *p++ = 1;
                PASS_BARRIER();
#endif
                *p++ = PKT3(0x76, 2, 1); *p++ = 0x242; *p++ = m;
                if (fp_y < CV_HY_COUNT) {
                    SET_PASS(cv_passy[fp_y].offset, cv_passy[fp_y].r1, cv_passy[fp_y].r2);
                    *p++ = PKT3(0x15, 4, 1); *p++ = cv_passy[fp_y].gx; *p++ = cv_passy[fp_y].gy; *p++ = 1; *p++ = 1;
                } else {
                    SET_PASS(cv_pass[fp_i].offset, cv_pass[fp_i].r1, cv_pass[fp_i].r2);
                    *p++ = PKT3(0x15, 4, 1); *p++ = cv_pass[fp_i].gx; *p++ = cv_pass[fp_i].gy; *p++ = 1; *p++ = 1;
                }
                PASS_BARRIER();
                *p++ = PKT3(0x76, 2, 1); *p++ = 0x242; *p++ = m;
                if (gp_y < CV_HY_COUNT) {
                    SET_PASS(cv_passy[gp_y].offset, cv_passy[gp_y].r1, cv_passy[gp_y].r2);
                    *p++ = PKT3(0x15, 4, 1); *p++ = cv_passy[gp_y].gx; *p++ = cv_passy[gp_y].gy; *p++ = 1; *p++ = 1;
                } else if (gp_v < CV_720_COUNT) {
                    SET_PASS(cv_pass720[gp_v].offset, cv_pass720[gp_v].r1, cv_pass720[gp_v].r2);
                    *p++ = PKT3(0x15, 4, 1); *p++ = cv_pass720[gp_v].gx; *p++ = cv_pass720[gp_v].gy; *p++ = 1; *p++ = 1;
                } else {
                    SET_PASS(cv_pass[gp_i].offset, cv_pass[gp_i].r1, cv_pass[gp_i].r2);
                    *p++ = PKT3(0x15, 4, 1); *p++ = cv_pass[gp_i].gx; *p++ = cv_pass[gp_i].gy; *p++ = 1; *p++ = 1;
                }
                PASS_BARRIER();
            }
            p = canvas_stamp(p, ts + (k + 1u) * 8u, 1, 0);
            continue;
        }
#endif
        uint32_t v = CV_720_COUNT, y = CV_HY_COUNT;
        if (g_cv_lite == 3) {   /* pc-lite Y + CoCg history: every pass that touches A runs its _y variant; with 720p the
                                   _720_y one where there is one (pc_out writes mid), else the 1080p _y one */
            for (y = g_cv_720 ? 0u : CV_HY_COUNT; y < CV_HY_COUNT && !(cv_passy[y].of == i && cv_passy[y].m720); ++y) {}
            if (y >= CV_HY_COUNT)
                for (y = 0; y < CV_HY_COUNT && !(cv_passy[y].of == i && !cv_passy[y].m720); ++y) {}
        }
        if (g_cv_720 && y == CV_HY_COUNT)
            for (v = 0; v < CV_720_COUNT && cv_720_of[v] != i; ++v) {}
#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE
        if (k == wait) {
            shot_fi.out_pass = (y < CV_HY_COUNT) ? cv_passy[y].name :
                               (v < CV_720_COUNT) ? cv_pass720[v].name : cv_pass[i].name;
        }
#endif
#if CV_WIDE
        if (i == wof) {
            SET_PASS(cv_passw[0].offset, cv_passw[0].r1, cv_passw[0].r2);
            *p++ = PKT3(0x15, 4, 1); *p++ = cv_passw[0].gx; *p++ = cv_passw[0].gy; *p++ = 1; *p++ = 1;
        } else
#endif
        if (y < CV_HY_COUNT) {
            SET_PASS(cv_passy[y].offset, cv_passy[y].r1, cv_passy[y].r2);
            *p++ = PKT3(0x15, 4, 1); *p++ = cv_passy[y].gx; *p++ = cv_passy[y].gy; *p++ = 1; *p++ = 1;
        } else if (v < CV_720_COUNT) {   /* the 720p variant of a pass that writes the middle frame (stamps stay under i) */
            SET_PASS(cv_pass720[v].offset, cv_pass720[v].r1, cv_pass720[v].r2);
            *p++ = PKT3(0x15, 4, 1); *p++ = cv_pass720[v].gx; *p++ = cv_pass720[v].gy; *p++ = 1; *p++ = 1;
        } else {
            SET_PASS(cv_pass[i].offset, cv_pass[i].r1, cv_pass[i].r2);
            *p++ = PKT3(0x15, 4, 1); *p++ = cv_pass[i].gx; *p++ = cv_pass[i].gy; *p++ = 1; *p++ = 1;
        }
        PASS_BARRIER();
#ifdef CV_FLOW_T_PASS
        if (k == wait && n_mids_out == 3u) {   /* x4 (30 -> 120): mid1 (t=0.5) ran above; now emit mid0 (1/4) & mid2 (3/4) */
            for (uint32_t s = 0u; s < 2u; ++s) {
#ifdef CV_FLOW_T_CLEAR_PASS
                SET_PASS(cv_pass[CV_FLOW_T_CLEAR_PASS].offset, cv_pass[CV_FLOW_T_CLEAR_PASS].r1, cv_pass[CV_FLOW_T_CLEAR_PASS].r2);
                *p++ = PKT3(0x15, 4, 1); *p++ = cv_pass[CV_FLOW_T_CLEAR_PASS].gx; *p++ = cv_pass[CV_FLOW_T_CLEAR_PASS].gy; *p++ = 1; *p++ = 1;
                PASS_BARRIER();
#endif
                *p++ = PKT3(0x76, 2, 1); *p++ = 0x242; *p++ = s;
                if (fp_y < CV_HY_COUNT) {
                    SET_PASS(cv_passy[fp_y].offset, cv_passy[fp_y].r1, cv_passy[fp_y].r2);
                    *p++ = PKT3(0x15, 4, 1); *p++ = cv_passy[fp_y].gx; *p++ = cv_passy[fp_y].gy; *p++ = 1; *p++ = 1;
                } else {
                    SET_PASS(cv_pass[fp_i].offset, cv_pass[fp_i].r1, cv_pass[fp_i].r2);
                    *p++ = PKT3(0x15, 4, 1); *p++ = cv_pass[fp_i].gx; *p++ = cv_pass[fp_i].gy; *p++ = 1; *p++ = 1;
                }
                PASS_BARRIER();
                *p++ = PKT3(0x76, 2, 1); *p++ = 0x242; *p++ = s;
                if (gp_y < CV_HY_COUNT) {
                    SET_PASS(cv_passy[gp_y].offset, cv_passy[gp_y].r1, cv_passy[gp_y].r2);
                    *p++ = PKT3(0x15, 4, 1); *p++ = cv_passy[gp_y].gx; *p++ = cv_passy[gp_y].gy; *p++ = 1; *p++ = 1;
                } else if (gp_v < CV_720_COUNT) {
                    SET_PASS(cv_pass720[gp_v].offset, cv_pass720[gp_v].r1, cv_pass720[gp_v].r2);
                    *p++ = PKT3(0x15, 4, 1); *p++ = cv_pass720[gp_v].gx; *p++ = cv_pass720[gp_v].gy; *p++ = 1; *p++ = 1;
                } else {
                    SET_PASS(cv_pass[gp_i].offset, cv_pass[gp_i].r1, cv_pass[gp_i].r2);
                    *p++ = PKT3(0x15, 4, 1); *p++ = cv_pass[gp_i].gx; *p++ = cv_pass[gp_i].gy; *p++ = 1; *p++ = 1;
                }
                PASS_BARRIER();
            }
        }
#endif
        p = canvas_stamp(p, ts + (k + 1u) * 8u, 1, 0);
    }
#ifdef CV_VPROBE
    int vprobe = shadow && !v_id && mvmode && cv_mv_wide && (!cv_keep_only || study >= 0) && gv_vprobe_on();
#if CV_CFZ
    /* a depth stand-in frame has the own flow at the same places: the candidates are read there too, so the camera's turns cost the search nothing
       (CUSA10213, session 343: named 27 s after the first turn of the player, 9 s before there were turns) */
    vprobe = vprobe || (cfzmode && (!cv_keep_only || study >= 0) && gv_vprobe_on());
#endif
#if CV_CAMMV
    vprobe = vprobe && !cammode;
#endif
#if CV_EGOMO
    vprobe = vprobe && !egomode;
#endif
#ifdef CV_RECT
    vprobe = vprobe && rect <= 0;   /* a scene in a part of the picture: the cells do not lie where the targets have them */
#endif
    if (vprobe) p = canvas_vprobe(p, page, pool + CV_O(GMV_STATS), seq);
#endif
#ifdef CV_RECT
    if (rect > 0 && !cv_keep_only && !rout) p = canvas_rect_out(p, &ro, 0);   /* the 2.36 tier, or nothing behind the generated frame: A may be B by now */
#endif
#if CV_DEPTH_FG && defined(GV_HAS_ZNOISE)
    if (zread && zlook) p = canvas_look(p, page, t, look_t, zlook, look_rev, zslot, pool + CV_O(GMV_KEY), gb);
#endif
#if CV_C236
    if (c236_exc) p = cv_c236_keep_emit(p, B, history, mid, pitch, tile, dfmt, slot, seq, mid_index, &c236_par);
#endif
#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE
    if (shot_active) p = shot_emit_post(p, shot_dcb_end, &shot_fi, &shot_active);
#endif
    uint32_t alone = 1u;   /* two_canvas: nothing may go behind this one */
    if (cv_two_on) {
        uint32_t kept = 0u;
        int stats = 0;
        uint64_t zcm = 0u;
#if CV_MV_FG
        stats = mvmode != 0u;
#endif
#if CV_C236
        if (c236 && cv_c236_zcp) zcm = (uint64_t)(uintptr_t)cv_c236_work + CV_C236_ZCM;   /* the tier's work: there while one of its frames is made */
#endif
        p = cv_two_keep(p, page, pool, stats, zcm, &kept);
        cv_dcb_end = kept ? CV_EV_OFF : CV_DCB_END;
        alone = !kept || n_mids_out != 1u;
#if CV_DEPTH_FG
        alone |= zlook != 0;
#endif
#if CV_C236 && CV_CAMCAP
        alone |= cv_c236_cvv_seq == seq || gv_camraw_on();   /* the CPU reads whole pictures of it */
#endif
#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE
        alone |= shot_entered != 0;
#endif
    }
    p = canvas_stamp(p, label, 0, seq);
    *p++ = PKT3(0x3C, 6, 0); *p++ = 0x13u; *p++ = (uint32_t)label; *p++ = (uint32_t)(label >> 32);
    *p++ = seq; *p++ = 0xffffffffu; *p++ = 0x0au;
    *p++ = PKT3(0x58, 6, 0); *p++ = 0x80c40000u; *p++ = 1; *p++ = 0; *p++ = 0; *p++ = 0; *p++ = 0x0au;
    for (uint32_t i = 0; i < 64u; ++i) *p++ = tail[i];
    if ((uint32_t)((uint8_t *)p - page) > CV_DCB_END) {
        static int s_dcb_ovf_logged = 0;
        if (!s_dcb_ovf_logged) {
            s_dcb_ovf_logged = 1;
            lg("CANVAS: ERROR DCB overflow (%u > %u), latching canvas fault\n",
               (unsigned)((uint8_t *)p - page), (unsigned)CV_DCB_END);
        }
        cv_fault = 1;
#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE
        if (shot_active) shot_on_build_abort(&shot_active);
#endif
        return 0;
    }
    memset(page + CV_STAMPS, 0, (CV_COUNT + 2u) * 8u);
    *(volatile uint64_t *)(slotb + 0x900u) = 0;
    *(volatile uint64_t *)(slotb + 0x908u) = 0;
    CV_SFENCE();
    if (!cv_two_behind) {
        cv_label = (volatile uint32_t *)(uintptr_t)label;
        cv_pending_slot = slot;
    }
    cv_pend_keep = study >= 0 ? 2u : two == TC_KEEP;
#ifdef CV_VPROBE
    cv_st_now = study >= 0;
    if (study >= 0) { cv_st_last = seq; cv_st_n++; cv_st_all++; if (cv_st_all == 1u) lg("CANVAS: STUDY FG is paused and a target is in the check: a frame in %u is measured, not shown, seq %u\n", cv_st_gap, seq); }
#endif
    cv_pend_behind = (uint32_t)cv_two_behind; cv_pend_alone = alone; cv_pend_rep = t[60]; cv_pend_tier = cv_gov_tier;
    cv_pending_mid = mid_index;
    cv_last_seq = seq;
    cv_last_route = route;
    cv_last_handle = (uint32_t)handle;
    cv_last_dfmt = dfmt;
    cv_last_dt = dt_us;
    cv_pending_dt = dt_us;
    cv_pending_load = (uint32_t)load;
    cv_gov_pend_cold = t[61];
    cv_pend_lost = cold && !need && !hitch && !load && cv_lost_seq && cv_lost_seq + 1u == seq;   /* PICTURES */
    cv_pend_order = order; cv_pend_count = count; cv_pend_wait = wait;
#if CV_C236
    cv_pend_c236 = c236 ? (c236_rep ? 2u : 1u) : 0u;
    cv_pend_c236x = (uint32_t)c236_shx;
    if (cv_pend_c236 == 2u) cv_pend_rep = 1u;
    if (c236 || c236_exc) { cv_c236_pseq = seq; cv_c236_par = c236_par; }
    cv_c236_keep = c236_exc ? cv_c236_keep + 1u : 0u;
    cv_c236_prev = (uint32_t)c236;
    __atomic_store_n(&cv_last_used_c236, (uint32_t)c236, __ATOMIC_RELAXED);
#else
    __atomic_store_n(&cv_last_used_c236, 0u, __ATOMIC_RELAXED);
#endif
#ifdef CV_OTABLE
    cv_own_pend_active = (uint32_t)own_active;
    cv_own_pend_tier = own_tier;
#endif
#if CV_MV_FG
    cv_mv_pend = mvmode; cv_mv_prev = mvmode && !shadow;
#if CV_TRUST
    cv_mv_hear = (uint32_t)(shadow && v_id && cv_mv_hearing);
    cv_mv_spend = (uint32_t)(shadow && !v_id && !cfzmode); cv_mv_pid = (uint32_t)v_id; cv_mv_pgen = mgen;
#endif
#if CV_CFZ
    cv_cfz_pend = (uint32_t)cfzmode;   /* canvas_harvest: gv_camfit_z_stats, and cv_mv_pend off before the game-vector checks */
#endif
#if CV_CAMMV
    cv_cam_pend = (uint32_t)cammode;
    cv_cam_spend = (uint32_t)(cammode && shadow);
#endif
#if CV_EGOMO
    cv_ego_pend = (uint32_t)egomode;
    cv_ego_spend = (uint32_t)(egomode && shadow);
    if (egomode) { cv_ego_pseq = seq; cv_ego_spar ^= 1u; }
    else cv_ego_pprobe = 0u;
#endif
#if CV_WIDE
    cv_mv_wpend = mvmode && cv_mv_wide && !cammode && !egomode && !cfzmode;   /* cam_mv / egomo: no gv_wide calibration / fit */
    cv_mv_wpgen = mgen;
#if defined(GV_HAS_FIT)
    cv_mv_wpstrict = cv_mv_wpend ? (uint32_t)gv_mvfg_wide_strict() : 0u;
#endif
#endif
#endif
#if CV_DEPTH_FG
    cv_zpend_read = zread; cv_zpend_slot = zslot; cv_zpend_gen = zgen; cv_zpend_flat = zflat; cv_zpend_look = zlook;
#if CV_C2
    if (zread && !c2mode) cv_zpar ^= 1u;
#else
    if (zread) cv_zpar ^= 1u;   /* this frame's B depth is the next frame's A */
#endif
#endif
#if CV_C2
    cv_c2_pend = (uint32_t)c2mode; cv_c2_prev = (uint32_t)c2mode;
    if (!c2mode) cv_c2_warm = 0u;
#endif
    cv_cpu = sceKernelGetProcessTime();
    __atomic_store_n(&cv_lp_sub_t, cv_cpu, __ATOMIC_RELAXED);
    __atomic_store_n(&cv_lp_sub_seq, cv_pend_keep ? 0u : seq, __ATOMIC_RELEASE);   /* LOOP waits for its picture on the screen: this one has none */
    if (cv_two_behind) {   /* the older one keeps its place, this one waits for its harvest */
        cv_pend_save(&cv_next);
        cv_pend_load(&cv_older);
        cv_next_label = (volatile uint32_t *)(uintptr_t)label;
        cv_next_slot = slot;
        __atomic_store_n(&cv_next_seq, seq, __ATOMIC_RELEASE);
    } else __atomic_store_n(&cv_pending_seq, seq, __ATOMIC_RELEASE);
#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE
    if (shot_entered) shot_on_submit(seq, (volatile uint32_t *)(uintptr_t)label, shot_active);
#endif
    *out = start;
    return (uint32_t)(p - start);
}

/* The phases (Q16, in display order) of the pair just built in this slot, before its submit: main.c pll_canvas_pair knows
   which refreshes it will be shown on. x3 / x4: the first and the last generated frame through ft_ctrl (pc_out_t, or
   flow_t + gather_t without the net), the middle one of x4 too with the net. Without it that one, and the only one of x2 always,
   come from writers whose field is built for t = 1/2 and have no phase input. The 2.36 tier (x2): phase8's override (its own
   limits 1/4..3/4), not on a repeat (its t is 0). */
static void canvas_set_phases(uint32_t slot, const uint32_t *t_q16, uint32_t n_mids)
{
#ifdef CV_RECT
    for (uint32_t m = 0u; n_mids >= 2u && m < n_mids && m < 3u && cv_rect_mids[slot & 7u] == n_mids; ++m) {
        const float ph = (float)(t_q16[m] & 0xFFFFu) * (1.f / 65536.f);
        memcpy(cv_rect_mem + (slot & 7u) * 0x400u + 0x100u * (m + 1u) + 160u, &ph, 4u);
    }
#endif
#if CV_C236
    if (cv_pend_c236) {
        uint32_t *tb = (uint32_t *)(g_gpu + SLOT0 + slot * SLOT_SZ + 0xB00u);
        if (cv_pend_c236 == 1u) tb[29] = (tb[29] & 0xFFFFu) | (t_q16[0] << 16);
        CV_SFENCE();
        return;
    }
#endif
#ifdef CV_FT_CTRL
    if (n_mids >= 2u) {
        uint32_t *fc = (uint32_t *)(cv_ctl + slot * CV_SLOT_BYTES + CV_FT_CTRL);
        fc[0] = (fc[0] & ~0xFFFFu) | (t_q16[0] & 0xFFFFu);
        fc[1] = (fc[1] & ~0xFFFFu) | (t_q16[n_mids - 1u] & 0xFFFFu);
        if (n_mids > 2u) fc[2] = (fc[2] & ~0xFFFFu) | (t_q16[1] & 0xFFFFu);
        CV_SFENCE();
    }
#else
    (void)slot; (void)t_q16; (void)n_mids;
#endif
}

static uint32_t canvas_build_multi(uint32_t **out, uint64_t B, const uint64_t *mid_addrs, uint32_t n_mids_out,
                                   uint32_t pitch, uint32_t tile, uint32_t slot, uint32_t seq, uint32_t dt_us,
                                   uint32_t route, int32_t handle, const uint32_t *mid_indices, const uint32_t *tail)
{
    if (__atomic_exchange_n(&cv_busy, 1, __ATOMIC_SEQ_CST)) return 0;
    cv_two_behind = 0;
    if (!cv_fill60) cv_keep_only = 0u;   /* that of the frame before (TC_KEEP); FREE60 says it before each build */
    uint32_t n = canvas_build_locked(out, B, mid_addrs, n_mids_out, pitch, tile, slot, seq, dt_us, route, handle,
                                     mid_indices, tail);
    if (!n && !cv_fill60) cv_keep_only = 0u;
    if (!n && cv_two_behind) cv_pend_load(&cv_older);   /* given up on the way: the one before is still there to be harvested */
    __atomic_store_n(&cv_busy, 0, __ATOMIC_SEQ_CST);
    return n;
}

static uint32_t canvas_build(uint32_t **out, uint64_t B, uint64_t mid, uint32_t pitch, uint32_t tile,
                             uint32_t slot, uint32_t seq, uint32_t dt_us, uint32_t route,
                             int32_t handle, uint32_t mid_index, const uint32_t *tail)
{
    return canvas_build_multi(out, B, &mid, 1u, pitch, tile, slot, seq, dt_us, route, handle, &mid_index, tail);
}

/* status 0: the pair just built is not sent at all (the memory valve closed the gate after canvas_build). The GPU never
   sees it, so its label never comes: without this the canvas would wait for it, native, for the rest of the session. */
static void canvas_submit_error(int32_t status)
{
    static uint32_t errs;
    if (status) errs++;
    /* An ambiguous API failure can leave work in the ring. Keep its allocation. A retry (canvas_retry_check) only
       after the failed canvas frame finished on the GPU, at most CV_RETRY_MAX times per session. */
    int fcur = __atomic_load_n(&cv_fault, __ATOMIC_RELAXED);
    if (!status) {   /* the one built last; an older one is on the GPU all the same */
        __atomic_store_n(cv_next_seq ? &cv_next_seq : &cv_pending_seq, 0, __ATOMIC_RELEASE);
    } else if (fcur == 1) {   /* already native for the session: the log at most every 300 failures */
        if (errs % 300u == 1u) lg("CANVAS: submit failed 0x%08x, native only (%u failures)\n", (unsigned)status, errs);
    } else if (fcur == 2) {   /* another failure while the retry waits: wait again, quietly */
        cv_fault_t = sceKernelGetProcessTime();
    } else if (cv_retries < CV_RETRY_MAX) {
        lg("CANVAS: submit failed 0x%08x, native until a retry in %u s (if the canvas frame finishes on the GPU)\n",
           (unsigned)status, (unsigned)(2u << cv_retries));
        cv_fault_t = sceKernelGetProcessTime();
        __atomic_compare_exchange_n(&cv_fault, &fcur, 2, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE);   // a 1 that came meanwhile stays
    } else {
        lg("CANVAS: submit failed 0x%08x, native only\n", (unsigned)status);
        lg("CANVAS: no retry after the submit failure (%u retries used): native only for this session\n", cv_retries);
        __atomic_store_n(&cv_fault, 1, __ATOMIC_RELEASE);
    }
    canvas_invalidate();
#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE
    shot_on_submit_error();
#endif
}

static int cv_no_wait;   /* SUBMIT HOLD 0 (main.c g_submit_free): the label is looked at once, nobody waits for it */
static int canvas_wait_screen(uint32_t slot, uint32_t seq)
{
    volatile uint32_t *label = (volatile uint32_t *)(g_gpu + SLOT0 + slot * SLOT_SZ + 0x900u);
    /* VideoOut's own flips (no flip packet the GPU waits for): one refresh of 60 Hz. At 100 / 120 Hz x3 and x4 are made for games that take longer
       than that: one refresh there was a real frame alone every time the game's GPU work and the canvas passed 16.7 ms together */
    uint64_t deadline = sceKernelGetProcessTime() + (__atomic_load_n(&cv_gov_vb_us, __ATOMIC_RELAXED) < 12500u ? 33366u : 16683u);
    while (*label != seq && !cv_no_wait && sceKernelGetProcessTime() < deadline) sceKernelUsleep(50);
    if (*label == seq) return 1;
    canvas_invalidate();
    if (seq % CV_WINDOW == 0) lg("CANVAS: missed screen deadline, showing real B\n");
    return 0;
}
