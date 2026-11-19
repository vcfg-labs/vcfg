/* Live frame capture (shot K [tier]): DEV BUILDS ONLY (#if VCFG_DEV_REMOTE).
 *
 * Captures K consecutive live generated frames (A, G, B) exactly as the live canvas path produces them:
 *  - A is copied by GPU PACKET3_DMA_DATA at the start of the canvas DCB (after initial CB/L2 flush, BEFORE
 *    any canvas pass or retain_b overwrites history, and BEFORE ts[0] so governor GPU timing is unpolluted).
 *  - G (mid) and B are copied by GPU PACKET3_DMA_DATA right after the pass loop + L2 writeback (AFTER the
 *    output pass including HUD guard and retain_b, AFTER ts[count], and BEFORE the EOP completion label).
 *  - Zero file IO and zero CPU pixel reads on the submit/flip thread; the IO thread computes SHA-256, writes
 *    shot-<TITLE>-<n>-{a,g,b}.raw + shot-<TITLE>-<n>.json atomically, and frees the staging buffer right after.
 *  - Staging memory is allocated ONLY when `shot` arrives, from WB_ONION DirectMemory (or FlexibleMemory if
 *    larger) ONLY when >= 64 MiB headroom stays free for the game; refused with one log line otherwise.
 */
#pragma once
#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE

#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>

#ifndef PKT3
#define PKT3(op, nbody, st) (0xC0000000u | (((uint32_t)(nbody) - 1u) << 16) | ((uint32_t)(op) << 8) | ((uint32_t)(st) << 1))
#endif

#ifndef SHOT_FRAME_INFO_DEFINED
#define SHOT_FRAME_INFO_DEFINED
typedef struct {
    uint64_t a_addr, g_addr, b_addr;
    uint32_t seq, format, dfmt, width, height, pitch, tiling_mode, tile_idx, neo;
    uint32_t a_w, a_h, a_pitch, a_tiling, a_tile_idx, a_bytes;
    uint8_t  a_layout; /* 0 = rgba (4 B/px), 1 = ycocg420 (pc-lite history) */
    uint32_t g_w, g_h, g_pitch, g_tiling, g_tile_idx, g_bytes;
    uint32_t b_w, b_h, b_pitch, b_tiling, b_tile_idx, b_bytes;
    uint32_t gov_tier, pcmode, mvmode, shadow, c2mode, cammode, egomode;
    uint32_t cold, hitch_or_cold, gmv_flags, flip_period_us, route;
    int32_t  lite_level, cv_720;
    const char *out_pass;
} ShotFrameInfo;
#endif

#define SHOT_MAX_K          8u
#define SHOT_DEFAULT_K      3u
#define SHOT_TIER_WAIT_US   20000000ull  /* 20 s max wait for governor tier > 0 */
#define SHOT_CAP_TIMEOUT_US 10000000ull  /* 10 s timeout if no generated frames arrive */
#define SHOT_GPU_TIMEOUT_US 5000000ull   /* 5 s timeout waiting for final GPU label */
#define SHOT_DM_HEADROOM    (64ull << 20)
#define SHOT_FLEX_HEADROOM  (64ull << 20)

enum {
    SHOT_IDLE      = 0u,
    SHOT_WAIT_TIER = 1u,
    SHOT_CAPTURING = 2u,
    SHOT_WAIT_GPU  = 3u,
    SHOT_WRITING   = 4u,
};

enum {
    SHOT_TRIG_IMMEDIATE    = 0u,
    SHOT_TRIG_TIER         = 1u,
    SHOT_TRIG_TIER_TIMEOUT = 2u,
};

typedef struct {
    uint32_t width, height, pitch, tiling_mode, tile_idx, bytes;
    uint8_t  layout;
} ShotPlane;

typedef struct {
    uint32_t index;
    uint32_t shot_frame;
    uint32_t seq;
    uint64_t time_us;
    uint32_t format, dfmt;
    uint32_t width, height, pitch, tiling_mode, tile_idx, neo;
    uint32_t gov_tier;
    int32_t  lite_level, cv_720;
    uint32_t pcmode, mvmode, shadow, c2mode, cammode, egomode;
    uint32_t cold, hitch_or_cold, reset_reason;
    uint32_t gmv_flags;
    uint32_t hud_file_packed, hud_active_packed;
    int32_t  hud_protect;
    uint32_t flip_period_us, route;
    char     out_pass[32];
    ShotPlane plane[3];
    size_t   buf_off[3];
} ShotFrameMeta;

typedef struct {
    uint32_t k;
    int      wait_tier;
    char     title[24];
    char     req[24];
} ShotCmd;

#ifndef SHOT_HOST_TEST
static inline uint64_t shot_now_us(void) { return sceKernelGetProcessTime(); }
static inline size_t shot_dm_avail(void) { return dm_avail(0x10000u); }
static inline size_t shot_flex_avail(void)
{
    size_t fa = 0;
    if (((int32_t (*)(size_t *))(void *)sceKernelAvailableFlexibleMemorySize)(&fa) != 0) return 0;
    return fa;
}
static inline void *shot_alloc_dm_onion(size_t sz, long *phys_out)
{
    long phys = 0;
    void *va = NULL;
    size_t dm_sz = sceKernelGetDirectMemorySize();
    g_own_alloc++;
    int32_t r = sceKernelAllocateDirectMemory(0, (long)dm_sz, sz, 0x10000u, 0 /* WB_ONION */, &phys);
    if (r == 0) {
        r = sceKernelMapDirectMemory(&va, sz, 0x33 /* PROT_CPU_RW | PROT_GPU_RW */, 0, phys, 0x10000u);
        if (r != 0 || !va) {
            sceKernelReleaseDirectMemory(phys, sz);
            va = NULL;
        }
    }
    g_own_alloc--;
    if (va && (((uintptr_t)va & 0xFFu) != 0 || ((uintptr_t)va >> 48) != 0 || (((uintptr_t)va + sz - 1u) >> 48) != 0)) {
        g_own_alloc++;
        sceKernelMunmap(va, sz);
        sceKernelReleaseDirectMemory(phys, sz);
        g_own_alloc--;
        return NULL;
    }
    if (va && phys_out) *phys_out = phys;
    return va;
}
static inline void *shot_alloc_flex(size_t sz)
{
    void *va = NULL;
    g_own_alloc++;
    int32_t r = sceKernelMapFlexibleMemory(&va, sz, 0x33 /* PROT_CPU_RW | PROT_GPU_RW */, 0);
    g_own_alloc--;
    if (r != 0 || !va) return NULL;
    if (((uintptr_t)va & 0xFFu) != 0 || ((uintptr_t)va >> 48) != 0 || (((uintptr_t)va + sz - 1u) >> 48) != 0) {
        g_own_alloc++;
        sceKernelMunmap(va, sz);
        g_own_alloc--;
        return NULL;
    }
    return va;
}
static inline void shot_free_mem_raw(void *va, long phys, size_t sz, int is_flex)
{
    if (!va || !sz) return;
    g_own_alloc++;
    int32_t um = sceKernelMunmap(va, sz);
    if (!is_flex && um == 0) sceKernelReleaseDirectMemory(phys, sz);
    g_own_alloc--;
}
static inline void shot_fg_ready(uint32_t *w, uint32_t *h, uint32_t *pitch, int *canvas, int *fg_off, int *fault, int *mbuf)
{
    *w = g_bw; *h = g_bh; *pitch = g_pitch;
    *canvas = g_canvas_mode;
    *fg_off = __atomic_load_n(&g_fg_off, __ATOMIC_ACQUIRE);
    *fault  = __atomic_load_n(&cv_fault, __ATOMIC_ACQUIRE);
    *mbuf   = (g_work != NULL && g_mbuf_state == 1) ? 1 : 0;
}
static inline uint32_t shot_read_reset_reason(void)
{
    if (!g_work) return 0u;
    cv_np_fresh(g_work + CV_O(RESET), 12u);
    float r = *(volatile float *)(g_work + CV_O(RESET));
    return (r > 0.f && r < 1000.f) ? (uint32_t)r : 0u;
}
static inline void shot_hud_state(uint32_t *file_p, uint32_t *act_p, int32_t *prot)
{
    *file_p = g_hud_file_packed;
    *act_p  = g_hud_packed;
    *prot   = g_cfg.hud_protect;
}
static inline const char *shot_title(void) { return g_title_id; }
static inline void shot_unlink(const char *p) { sceKernelUnlink(p); }
static inline void shot_usleep(uint32_t us) { sceKernelUsleep(us); }
#define SHOT_DIR LOG_DIR
#define shot_log(...) lg(__VA_ARGS__)
#endif

/* ---- FIPS 180-4 SHA-256 (IO thread only, never on submit/flip thread) ---- */
static const uint32_t g_shot_sha_k[64] = {
    0x428a2f98u, 0x71374491u, 0xb5c0fbcfu, 0xe9b5dba5u, 0x3956c25bu, 0x59f111f1u, 0x923f82a4u, 0xab1c5ed5u,
    0xd807aa98u, 0x12835b01u, 0x243185beu, 0x550c7dc3u, 0x72be5d74u, 0x80deb1feu, 0x9bdc06a7u, 0xc19bf174u,
    0xe49b69c1u, 0xefbe4786u, 0x0fc19dc6u, 0x240ca1ccu, 0x2de92c6fu, 0x4a7484aau, 0x5cb0a9dcu, 0x76f988dau,
    0x983e5152u, 0xa831c66du, 0xb00327c8u, 0xbf597fc7u, 0xc6e00bf3u, 0xd5a79147u, 0x06ca6351u, 0x14292967u,
    0x27b70a85u, 0x2e1b2138u, 0x4d2c6dfcu, 0x53380d13u, 0x650a7354u, 0x766a0abbu, 0x81c2c92eu, 0x92722c85u,
    0xa2bfe8a1u, 0xa81a664bu, 0xc24b8b70u, 0xc76c51a3u, 0xd192e819u, 0xd6990624u, 0xf40e3585u, 0x106aa070u,
    0x19a4c116u, 0x1e376c08u, 0x2748774cu, 0x34b0bcb5u, 0x391c0cb3u, 0x4ed8aa4au, 0x5b9cca4fu, 0x682e6ff3u,
    0x748f82eeu, 0x78a5636fu, 0x84c87814u, 0x8cc70208u, 0x90befffau, 0xa4506cebu, 0xbef9a3f7u, 0xc67178f2u
};

static inline uint32_t shot_rotr32(uint32_t x, uint32_t n) { return (x >> n) | (x << (32u - n)); }

static void shot_sha256_block(uint32_t st[8], const uint8_t blk[64])
{
    uint32_t w[64];
    for (int i = 0; i < 16; ++i) {
        w[i] = ((uint32_t)blk[i * 4 + 0] << 24) | ((uint32_t)blk[i * 4 + 1] << 16) |
               ((uint32_t)blk[i * 4 + 2] << 8)  | ((uint32_t)blk[i * 4 + 3]);
    }
    for (int i = 16; i < 64; ++i) {
        uint32_t s0 = shot_rotr32(w[i - 15], 7u) ^ shot_rotr32(w[i - 15], 18u) ^ (w[i - 15] >> 3);
        uint32_t s1 = shot_rotr32(w[i - 2], 17u) ^ shot_rotr32(w[i - 2], 19u) ^ (w[i - 2] >> 10);
        w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }
    uint32_t a = st[0], b = st[1], c = st[2], d = st[3], e = st[4], f = st[5], g = st[6], h = st[7];
    for (int i = 0; i < 64; ++i) {
        uint32_t S1 = shot_rotr32(e, 6u) ^ shot_rotr32(e, 11u) ^ shot_rotr32(e, 25u);
        uint32_t ch = (e & f) ^ ((~e) & g);
        uint32_t t1 = h + S1 + ch + g_shot_sha_k[i] + w[i];
        uint32_t S0 = shot_rotr32(a, 2u) ^ shot_rotr32(a, 13u) ^ shot_rotr32(a, 22u);
        uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
        uint32_t t2 = S0 + maj;
        h = g; g = f; f = e; e = d + t1;
        d = c; c = b; b = a; a = t1 + t2;
    }
    st[0] += a; st[1] += b; st[2] += c; st[3] += d;
    st[4] += e; st[5] += f; st[6] += g; st[7] += h;
}

static void shot_sha256_hex(const uint8_t *data, size_t len, char out[65])
{
    uint32_t st[8] = {
        0x6a09e667u, 0xbb67ae85u, 0x3c6ef372u, 0xa54ff53au,
        0x510e527fu, 0x9b05688cu, 0x1f83d9abu, 0x5be0cd19u
    };
    size_t pos = 0;
    while (len - pos >= 64u) {
        shot_sha256_block(st, data + pos);
        pos += 64u;
    }
    uint8_t tail[128];
    memset(tail, 0, sizeof(tail));
    size_t rem = len - pos;
    if (rem) memcpy(tail, data + pos, rem);
    tail[rem] = 0x80u;
    size_t tlen = (rem < 56u) ? 64u : 128u;
    uint64_t bits = (uint64_t)len * 8ull;
    for (int i = 0; i < 8; ++i) tail[tlen - 1u - (size_t)i] = (uint8_t)(bits >> (8 * i));
    shot_sha256_block(st, tail);
    if (tlen == 128u) shot_sha256_block(st, tail + 64);
    static const char hex[16] = "0123456789abcdef";
    for (int i = 0; i < 8; ++i) {
        for (int j = 0; j < 8; ++j) {
            out[i * 8 + j] = hex[(st[i] >> (28 - 4 * j)) & 0xFu];
        }
    }
    out[64] = 0;
}

/* ---- Shot state ---- */
static volatile uint32_t g_shot_state;
static volatile uint32_t g_shot_in_build;
static volatile uint32_t g_shot_want_k;
static volatile uint32_t g_shot_captured;
static volatile uint32_t g_shot_inflight_seq;
static volatile uint32_t *g_shot_inflight_label;
static volatile uint32_t g_shot_trigger;
static volatile uint32_t g_shot_start_tier;
static volatile uint32_t g_shot_start_logged;
static volatile uint64_t g_shot_cmd_t;
static volatile uint64_t g_shot_start_t;
static volatile uint64_t g_shot_last_frame_t;
static volatile uint32_t g_shot_submit_err;

static uint8_t *g_shot_mem;
static long     g_shot_phys;
static size_t   g_shot_mem_sz;
static size_t   g_shot_plane_stride;
static int      g_shot_mem_is_flex;
static uint32_t g_shot_next_n;
static char     g_shot_req[24];
static ShotFrameMeta g_shot_meta[SHOT_MAX_K];

static const char *shot_trigger_name(uint32_t trig)
{
    return trig == SHOT_TRIG_TIER ? "tier" : trig == SHOT_TRIG_TIER_TIMEOUT ? "tier_timeout" : "immediate";
}

/* Parse the argument string after "shot " (e.g. "CUSA08519 3 tier req=a1b2c3d4").
 * Returns:
 *   0  ok
 *  -1  wrong title (out->title filled with token 0 if present)
 *  -2  bad K / invalid argument syntax
 */
static int shot_parse_args(const char *arg, const char *expected_title, ShotCmd *out)
{
    memset(out, 0, sizeof(*out));
    out->k = SHOT_DEFAULT_K;
    snprintf(out->req, sizeof(out->req), "%s", "none");
    if (!arg) return -2;

    const char *p = arg;
    int got_title = 0, got_k = 0, got_tier = 0, got_req = 0;
    while (*p) {
        while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n') p++;
        if (!*p) break;
        const char *s = p;
        while (*p && *p != ' ' && *p != '\t' && *p != '\r' && *p != '\n') p++;
        size_t len = (size_t)(p - s);
        if (!got_title) {
            size_t cp = len < sizeof(out->title) - 1u ? len : sizeof(out->title) - 1u;
            memcpy(out->title, s, cp);
            out->title[cp] = 0;
            got_title = 1;
            if (!expected_title || strcmp(out->title, expected_title) != 0) return -1;
            continue;
        }
        if (len == 4u && memcmp(s, "tier", 4) == 0) {
            if (got_tier) return -2;
            out->wait_tier = 1;
            got_tier = 1;
            continue;
        }
        if (len > 4u && memcmp(s, "req=", 4) == 0) {
            if (got_req) return -2;
            size_t rlen = len - 4u;
            if (rlen == 0u || rlen >= sizeof(out->req)) return -2;
            for (size_t i = 0; i < rlen; ++i) {
                char c = s[4u + i];
                int ok = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_' || c == '-';
                if (!ok) return -2;
            }
            memcpy(out->req, s + 4u, rlen);
            out->req[rlen] = 0;
            got_req = 1;
            continue;
        }
        /* Numeric K (1..SHOT_MAX_K) */
        if (got_k || len > 3u) return -2;
        uint32_t v = 0;
        for (size_t i = 0; i < len; ++i) {
            if (s[i] < '0' || s[i] > '9') return -2;
            v = v * 10u + (uint32_t)(s[i] - '0');
        }
        if (v < 1u || v > SHOT_MAX_K) return -2;
        out->k = v;
        got_k = 1;
    }
    if (!got_title) return -1;
    return 0;
}

static void shot_free_mem(void)
{
    uint8_t *va = g_shot_mem;
    long phys = g_shot_phys;
    size_t sz = g_shot_mem_sz;
    int fl = g_shot_mem_is_flex;
    g_shot_mem = NULL;
    g_shot_phys = 0;
    g_shot_mem_sz = 0;
    g_shot_plane_stride = 0;
    g_shot_mem_is_flex = 0;
    if (va && sz) shot_free_mem_raw(va, phys, sz, fl);
}

static int shot_quiesce_build(void)
{
    for (int i = 0; i < 200; ++i) {
        if (__atomic_load_n(&g_shot_in_build, __ATOMIC_SEQ_CST) == 0u) return 1;
        shot_usleep(1000u);
    }
    return __atomic_load_n(&g_shot_in_build, __ATOMIC_SEQ_CST) == 0u;
}

static void shot_reset_idle(int free_buf)
{
    __atomic_store_n(&g_shot_state, SHOT_IDLE, __ATOMIC_SEQ_CST);
    int quiet = shot_quiesce_build();
    __atomic_store_n(&g_shot_inflight_seq, 0u, __ATOMIC_RELEASE);
    g_shot_inflight_label = NULL;
    __atomic_store_n(&g_shot_captured, 0u, __ATOMIC_RELEASE);
    __atomic_store_n(&g_shot_want_k, 0u, __ATOMIC_RELEASE);
    __atomic_store_n(&g_shot_submit_err, 0u, __ATOMIC_RELEASE);
    if (free_buf && quiet) {
        shot_free_mem();
    } else {
        /* GPU or flip thread may still hold VA after ambiguous error/timeout: drop pointer, never unmap */
        g_shot_mem = NULL;
        g_shot_phys = 0;
        g_shot_mem_sz = 0;
        g_shot_plane_stride = 0;
        g_shot_mem_is_flex = 0;
    }
}

static void shot_handle_cmd(const char *arg, uint64_t now)
{
    ShotCmd c;
    int pr = shot_parse_args(arg, shot_title(), &c);
    if (pr == -1) {
        shot_log("REMOTE: 'shot' is for '%s', not for this game: not obeyed\n", c.title);
        return;
    }
    if (pr != 0) {
        shot_log("REMOTE: shot refused req=%s: invalid arguments '%s' (expected: shot <TITLE> [1..8] [tier] [req=<id>])\n",
                 c.req, arg ? arg : "");
        return;
    }
    uint32_t st = __atomic_load_n(&g_shot_state, __ATOMIC_ACQUIRE);
    if (st != SHOT_IDLE) {
        shot_log("REMOTE: shot ignored req=%s: capture already in progress (state %u)\n", c.req, st);
        return;
    }
    uint32_t bw = 0, bh = 0, pitch = 0;
    int canvas_on = 0, fg_off = 0, fault = 0, mbuf_ok = 0;
    shot_fg_ready(&bw, &bh, &pitch, &canvas_on, &fg_off, &fault, &mbuf_ok);
    if (!canvas_on || fg_off || fault != 0 || !mbuf_ok || bw != 1920u || bh != 1080u || pitch < 1920u) {
        shot_log("REMOTE: shot refused req=%s: frame generation is not active (canvas=%d fg_off=%d fault=%d mbuf=%d %ux%u pitch=%u)\n",
                 c.req, canvas_on, fg_off, fault, mbuf_ok, bw, bh, pitch);
        return;
    }

    size_t h_al = ((size_t)bh + 63u) & ~(size_t)63u;
    size_t plane_bytes = (size_t)pitch * h_al * 4u;
    size_t plane_stride = (plane_bytes + 0xFFFFu) & ~(size_t)0xFFFFu;
    if (plane_stride < 0x800000u) plane_stride = 0x800000u;
    size_t need = (size_t)c.k * 3u * plane_stride;

    size_t dm_free = shot_dm_avail();
    size_t flex_free = shot_flex_avail();
    int dm_ok = dm_free >= need + SHOT_DM_HEADROOM;
    int flex_ok = flex_free >= need + SHOT_FLEX_HEADROOM;
    if (!dm_ok && !flex_ok) {
        shot_log("REMOTE: shot refused req=%s: insufficient memory (need %zu MB, dm_free %zu MB, flex_free %zu MB, headroom 64 MB)\n",
                 c.req, need >> 20, dm_free >> 20, flex_free >> 20);
        return;
    }

    void *va = NULL;
    long phys = 0;
    int is_flex = 0;
    if (dm_ok && (!flex_ok || dm_free >= flex_free)) {
        va = shot_alloc_dm_onion(need, &phys);
        if (!va && flex_ok) { va = shot_alloc_flex(need); is_flex = 1; }
    } else {
        va = shot_alloc_flex(need);
        is_flex = 1;
        if (!va && dm_ok) { va = shot_alloc_dm_onion(need, &phys); is_flex = 0; }
    }
    if (!va) {
        shot_log("REMOTE: shot refused req=%s: staging allocation failed (need %zu MB, dm_free %zu MB, flex_free %zu MB)\n",
                 c.req, need >> 20, dm_free >> 20, flex_free >> 20);
        return;
    }

    g_shot_mem = (uint8_t *)va;
    g_shot_phys = phys;
    g_shot_mem_sz = need;
    g_shot_plane_stride = plane_stride;
    g_shot_mem_is_flex = is_flex;
    snprintf(g_shot_req, sizeof(g_shot_req), "%s", c.req);
    __atomic_store_n(&g_shot_want_k, c.k, __ATOMIC_RELEASE);
    __atomic_store_n(&g_shot_captured, 0u, __ATOMIC_RELEASE);
    __atomic_store_n(&g_shot_inflight_seq, 0u, __ATOMIC_RELEASE);
    g_shot_inflight_label = NULL;
    __atomic_store_n(&g_shot_submit_err, 0u, __ATOMIC_RELEASE);
    __atomic_store_n(&g_shot_trigger, c.wait_tier ? SHOT_TRIG_TIER : SHOT_TRIG_IMMEDIATE, __ATOMIC_RELEASE);
    __atomic_store_n(&g_shot_start_logged, 0u, __ATOMIC_RELEASE);
    __atomic_store_n(&g_shot_cmd_t, now, __ATOMIC_RELEASE);
    __atomic_store_n(&g_shot_start_t, now, __ATOMIC_RELEASE);
    __atomic_store_n(&g_shot_last_frame_t, now, __ATOMIC_RELEASE);
    __atomic_store_n(&g_shot_state, c.wait_tier ? SHOT_WAIT_TIER : SHOT_CAPTURING, __ATOMIC_RELEASE);

    shot_log("REMOTE: shot armed req=%s K=%u wait_tier=%d mem=%s %zu MB (dm_free=%zu MB, flex_free=%zu MB)\n",
             g_shot_req, c.k, c.wait_tier, is_flex ? "flex" : "dm_onion", need >> 20, dm_free >> 20, flex_free >> 20);
}

/* ---- GPU DCB DMA_DATA helpers (called from canvas_build_locked on flip/submit thread; ZERO file IO) ---- */
static uint32_t *shot_emit_dma(uint32_t *p, uint32_t *end, uint64_t src, uint64_t dst, uint32_t bytes)
{
    const uint32_t chunk_max = 0x100000u; /* 1 MiB per packet (< 21-bit limit 0x1FFFFF) */
    while (bytes) {
        if (p + 7 > end) return NULL;
        uint32_t n = bytes > chunk_max ? chunk_max : bytes;
        *p++ = PKT3(0x50, 6, 0);                              /* PACKET3_DMA_DATA */
        *p++ = 0x80000000u;                                   /* CP_SYNC=1, SRC_SEL=0 (mem), DST_SEL=0 (mem), ENGINE=ME */
        *p++ = (uint32_t)src;
        *p++ = (uint32_t)(src >> 32) & 0xFFFFu;
        *p++ = (uint32_t)dst;
        *p++ = (uint32_t)(dst >> 32) & 0xFFFFu;
        *p++ = 0x40000000u | (n & 0x1FFFFFu);                 /* RAW_WAIT=1 */
        src += n;
        dst += n;
        bytes -= n;
    }
    return p;
}

static uint32_t *shot_emit_pre(uint32_t *p, uint32_t *dcb_end, const ShotFrameInfo *fi, int *active_out)
{
    *active_out = 0;
    __atomic_add_fetch(&g_shot_in_build, 1u, __ATOMIC_SEQ_CST);
    uint32_t st = __atomic_load_n(&g_shot_state, __ATOMIC_SEQ_CST);
    if (st != SHOT_WAIT_TIER && st != SHOT_CAPTURING) {
        __atomic_sub_fetch(&g_shot_in_build, 1u, __ATOMIC_SEQ_CST);
        return p;
    }
    if (__atomic_load_n(&g_shot_inflight_seq, __ATOMIC_ACQUIRE) != 0u) {
        __atomic_sub_fetch(&g_shot_in_build, 1u, __ATOMIC_SEQ_CST);
        return p;
    }
    uint8_t *mem = g_shot_mem;
    if (!mem) {
        __atomic_sub_fetch(&g_shot_in_build, 1u, __ATOMIC_SEQ_CST);
        return p;
    }

    uint64_t now = shot_now_us();
    if (st == SHOT_WAIT_TIER) {
        if (fi->gov_tier > 0u) {
            __atomic_store_n(&g_shot_trigger, SHOT_TRIG_TIER, __ATOMIC_RELEASE);
            __atomic_store_n(&g_shot_start_tier, fi->gov_tier, __ATOMIC_RELEASE);
            __atomic_store_n(&g_shot_start_t, now, __ATOMIC_RELEASE);
            __atomic_store_n(&g_shot_last_frame_t, now, __ATOMIC_RELEASE);
            __atomic_store_n(&g_shot_state, SHOT_CAPTURING, __ATOMIC_RELEASE);
            st = SHOT_CAPTURING;
        } else if (now >= g_shot_cmd_t && (now - g_shot_cmd_t) >= SHOT_TIER_WAIT_US) {
            __atomic_store_n(&g_shot_trigger, SHOT_TRIG_TIER_TIMEOUT, __ATOMIC_RELEASE);
            __atomic_store_n(&g_shot_start_tier, fi->gov_tier, __ATOMIC_RELEASE);
            __atomic_store_n(&g_shot_start_t, now, __ATOMIC_RELEASE);
            __atomic_store_n(&g_shot_last_frame_t, now, __ATOMIC_RELEASE);
            __atomic_store_n(&g_shot_state, SHOT_CAPTURING, __ATOMIC_RELEASE);
            st = SHOT_CAPTURING;
        } else {
            __atomic_sub_fetch(&g_shot_in_build, 1u, __ATOMIC_SEQ_CST);
            return p;
        }
    }

    uint32_t idx = __atomic_load_n(&g_shot_captured, __ATOMIC_ACQUIRE);
    uint32_t want = __atomic_load_n(&g_shot_want_k, __ATOMIC_ACQUIRE);
    if (idx >= want || idx >= SHOT_MAX_K ||
        !fi->a_addr || !fi->g_addr || !fi->b_addr ||
        (fi->a_addr & 3ull) || (fi->g_addr & 3ull) || (fi->b_addr & 3ull) ||
        !fi->a_bytes || !fi->g_bytes || !fi->b_bytes ||
        fi->a_bytes > g_shot_plane_stride || fi->g_bytes > g_shot_plane_stride || fi->b_bytes > g_shot_plane_stride) {
        __atomic_sub_fetch(&g_shot_in_build, 1u, __ATOMIC_SEQ_CST);
        return p;
    }

    if (idx == 0u && __atomic_load_n(&g_shot_trigger, __ATOMIC_ACQUIRE) == SHOT_TRIG_IMMEDIATE) {
        __atomic_store_n(&g_shot_start_tier, fi->gov_tier, __ATOMIC_RELEASE);
        __atomic_store_n(&g_shot_start_t, now, __ATOMIC_RELEASE);
    }

    ShotFrameMeta *m = &g_shot_meta[idx];
    memset(m, 0, sizeof(*m));
    m->index = g_shot_next_n + idx;
    m->shot_frame = idx;
    m->seq = fi->seq;
    m->time_us = now;
    m->format = fi->format;
    m->dfmt = fi->dfmt;
    m->width = fi->width;
    m->height = fi->height;
    m->pitch = fi->pitch;
    m->tiling_mode = fi->tiling_mode;
    m->tile_idx = fi->tile_idx;
    m->neo = fi->neo;
    m->gov_tier = fi->gov_tier;
    m->lite_level = fi->lite_level;
    m->cv_720 = fi->cv_720;
    m->pcmode = fi->pcmode;
    m->mvmode = fi->mvmode;
    m->shadow = fi->shadow;
    m->c2mode = fi->c2mode;
    m->cammode = fi->cammode;
    m->egomode = fi->egomode;
    m->cold = fi->cold;
    m->hitch_or_cold = fi->hitch_or_cold;
    m->gmv_flags = fi->gmv_flags;
    shot_hud_state(&m->hud_file_packed, &m->hud_active_packed, &m->hud_protect);
    m->flip_period_us = fi->flip_period_us;
    m->route = fi->route;
    snprintf(m->out_pass, sizeof(m->out_pass), "%s", fi->out_pass ? fi->out_pass : "unknown");

    m->plane[0].width = fi->a_w; m->plane[0].height = fi->a_h; m->plane[0].pitch = fi->a_pitch;
    m->plane[0].tiling_mode = fi->a_tiling; m->plane[0].tile_idx = fi->a_tile_idx;
    m->plane[0].bytes = fi->a_bytes; m->plane[0].layout = fi->a_layout;

    m->plane[1].width = fi->g_w; m->plane[1].height = fi->g_h; m->plane[1].pitch = fi->g_pitch;
    m->plane[1].tiling_mode = fi->g_tiling; m->plane[1].tile_idx = fi->g_tile_idx;
    m->plane[1].bytes = fi->g_bytes; m->plane[1].layout = 0u;

    m->plane[2].width = fi->b_w; m->plane[2].height = fi->b_h; m->plane[2].pitch = fi->b_pitch;
    m->plane[2].tiling_mode = fi->b_tiling; m->plane[2].tile_idx = fi->b_tile_idx;
    m->plane[2].bytes = fi->b_bytes; m->plane[2].layout = 0u;

    size_t base_off = (size_t)idx * 3u * g_shot_plane_stride;
    m->buf_off[0] = base_off + 0u * g_shot_plane_stride;
    m->buf_off[1] = base_off + 1u * g_shot_plane_stride;
    m->buf_off[2] = base_off + 2u * g_shot_plane_stride;

    uint32_t *p0 = p;
    uint64_t dst_a = (uint64_t)(uintptr_t)(mem + m->buf_off[0]);
    p = shot_emit_dma(p, dcb_end, fi->a_addr, dst_a, fi->a_bytes);
    if (!p) {
        __atomic_sub_fetch(&g_shot_in_build, 1u, __ATOMIC_SEQ_CST);
        return p0;
    }

    *active_out = 1;
    return p;
}

static uint32_t *shot_emit_post(uint32_t *p, uint32_t *dcb_end, const ShotFrameInfo *fi, int *active_io)
{
    if (!*active_io) return p;
    uint32_t idx = __atomic_load_n(&g_shot_captured, __ATOMIC_ACQUIRE);
    uint8_t *mem = g_shot_mem;
    if (!mem || idx >= SHOT_MAX_K) { *active_io = 0; return p; }

    ShotFrameMeta *m = &g_shot_meta[idx];
    if (fi->out_pass && fi->out_pass[0]) snprintf(m->out_pass, sizeof(m->out_pass), "%s", fi->out_pass);

    uint32_t *p0 = p;
    if (p + 21 > dcb_end) { *active_io = 0; return p0; }
    /* Flush GPU L2 writeback + K$/L1 invalidate so DMA_DATA reads the freshly written mid (G) and B from DRAM. */
    *p++ = PKT3(0x58, 6, 0); *p++ = 0x80C40000u; *p++ = 1u; *p++ = 0u; *p++ = 0u; *p++ = 0u; *p++ = 0x0Au;
    *p++ = PKT3(0x58, 6, 0); *p++ = 0x88400000u; *p++ = 1u; *p++ = 0u; *p++ = 0u; *p++ = 0u; *p++ = 0x0Au;

    uint64_t dst_g = (uint64_t)(uintptr_t)(mem + m->buf_off[1]);
    uint64_t dst_b = (uint64_t)(uintptr_t)(mem + m->buf_off[2]);
    p = shot_emit_dma(p, dcb_end - 7, fi->g_addr, dst_g, fi->g_bytes);
    if (!p) { *active_io = 0; return p0; }
    p = shot_emit_dma(p, dcb_end - 7, fi->b_addr, dst_b, fi->b_bytes);
    if (!p) { *active_io = 0; return p0; }
    *p++ = PKT3(0x58, 6, 0); *p++ = 0x80C40000u; *p++ = 1u; *p++ = 0u; *p++ = 0u; *p++ = 0u; *p++ = 0x0Au;
    return p;
}

static void shot_on_build_abort(int *active_io)
{
    if (*active_io) {
        *active_io = 0;
        __atomic_sub_fetch(&g_shot_in_build, 1u, __ATOMIC_SEQ_CST);
    }
}

static void shot_on_submit(uint32_t seq, volatile uint32_t *label, int active)
{
    if (active) {
        uint32_t st = __atomic_load_n(&g_shot_state, __ATOMIC_ACQUIRE);
        if (st == SHOT_CAPTURING) {
            uint32_t idx = __atomic_load_n(&g_shot_captured, __ATOMIC_ACQUIRE);
            uint32_t want = __atomic_load_n(&g_shot_want_k, __ATOMIC_ACQUIRE);
            g_shot_inflight_label = label;
            __atomic_store_n(&g_shot_last_frame_t, shot_now_us(), __ATOMIC_RELEASE);
            __atomic_store_n(&g_shot_inflight_seq, seq, __ATOMIC_RELEASE);
            if (idx + 1u >= want) {
                __atomic_store_n(&g_shot_state, SHOT_WAIT_GPU, __ATOMIC_RELEASE);
            }
        }
    }
    __atomic_sub_fetch(&g_shot_in_build, 1u, __ATOMIC_SEQ_CST);
}

static void shot_on_gpu_done(uint32_t seq, uint32_t reset_reason)
{
    if (!seq) return;
    uint32_t expected = seq;
    if (!__atomic_compare_exchange_n(&g_shot_inflight_seq, &expected, 0u, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE))
        return;
    uint32_t idx = __atomic_load_n(&g_shot_captured, __ATOMIC_ACQUIRE);
    uint32_t want = __atomic_load_n(&g_shot_want_k, __ATOMIC_ACQUIRE);
    if (idx < SHOT_MAX_K) g_shot_meta[idx].reset_reason = reset_reason;
    g_shot_inflight_label = NULL;
    uint32_t next = idx + 1u;
    __atomic_store_n(&g_shot_captured, next, __ATOMIC_RELEASE);
    if (next >= want) {
        __atomic_store_n(&g_shot_state, SHOT_WRITING, __ATOMIC_RELEASE);
    }
}

static void shot_on_submit_error(void)
{
    if (__atomic_load_n(&g_shot_inflight_seq, __ATOMIC_ACQUIRE) != 0u) {
        __atomic_store_n(&g_shot_submit_err, 1u, __ATOMIC_RELEASE);
    }
}

/* ---- IO thread file writing + timeouts + cleanup ---- */
static int shot_write_atomic(const char *path, const void *data, size_t size)
{
    char tmp[192];
    int tn = snprintf(tmp, sizeof(tmp), "%s.tmp", path);
    if (tn <= 0 || (size_t)tn >= sizeof(tmp)) return 0;
    FILE *f = fopen(tmp, "wb");
    if (!f) return 0;
    int ok = (size == 0u) || (fwrite(data, 1, size, f) == size);
    if (fflush(f) != 0) ok = 0;
    if (fclose(f) != 0) ok = 0;
    if (ok && rename(tmp, path) != 0) ok = 0;
    if (!ok) shot_unlink(tmp);
    return ok;
}

static int shot_format_json(char *buf, size_t cap, const ShotFrameMeta *m, uint32_t want_k,
                            const char *title, const char *req, uint32_t trig, int is_flex,
                            const char sha[3][65])
{
    return snprintf(buf, cap,
        "{\n"
        "\"schema\":1,\"title\":\"%s\",\"req\":\"%s\",\"index\":%u,\"shot_frame\":%u,\"shot_count\":%u,\n"
        "\"trigger\":\"%s\",\"seq\":%u,\"time_us\":%llu,\n"
        "\"format\":%u,\"format_hex\":\"0x%08x\",\"dfmt\":%u,\n"
        "\"width\":%u,\"height\":%u,\"pitch\":%u,\"tiling_mode\":%u,\"tile_idx\":%u,\"neo\":%u,\n"
        "\"out_pass\":\"%s\",\"gov_tier\":%u,\"lite_level\":%d,\"cv_720\":%d,\n"
        "\"pcmode\":%u,\"mvmode\":%u,\"shadow\":%u,\"c2mode\":%u,\"cammode\":%u,\"egomode\":%u,\n"
        "\"cold\":%u,\"hitch_or_cold\":%u,\"reset_reason\":%u,\n"
        "\"gmv_flags\":%u,\"hud_file_packed\":%u,\"hud_active_packed\":%u,\"hud_protect\":%d,\n"
        "\"flip_period_us\":%u,\"route\":%u,\"mem_source\":\"%s\",\n"
        "\"planes\":{\n"
        "  \"a\":{\"width\":%u,\"height\":%u,\"pitch\":%u,\"tiling_mode\":%u,\"tile_idx\":%u,\"layout\":\"%s\",\"bytes\":%u,\"sha256\":\"%s\"},\n"
        "  \"g\":{\"width\":%u,\"height\":%u,\"pitch\":%u,\"tiling_mode\":%u,\"tile_idx\":%u,\"layout\":\"%s\",\"bytes\":%u,\"sha256\":\"%s\"},\n"
        "  \"b\":{\"width\":%u,\"height\":%u,\"pitch\":%u,\"tiling_mode\":%u,\"tile_idx\":%u,\"layout\":\"%s\",\"bytes\":%u,\"sha256\":\"%s\"}\n"
        "}\n"
        "}\n",
        title, req, m->index, m->shot_frame, want_k,
        shot_trigger_name(trig), m->seq, (unsigned long long)m->time_us,
        m->format, m->format, m->dfmt,
        m->width, m->height, m->pitch, m->tiling_mode, m->tile_idx, m->neo,
        m->out_pass, m->gov_tier, m->lite_level, m->cv_720,
        m->pcmode, m->mvmode, m->shadow, m->c2mode, m->cammode, m->egomode,
        m->cold, m->hitch_or_cold, m->reset_reason,
        m->gmv_flags, m->hud_file_packed, m->hud_active_packed, m->hud_protect,
        m->flip_period_us, m->route, is_flex ? "flex" : "dm_onion",
        m->plane[0].width, m->plane[0].height, m->plane[0].pitch, m->plane[0].tiling_mode, m->plane[0].tile_idx,
        m->plane[0].layout ? "ycocg420" : "rgba", m->plane[0].bytes, sha[0],
        m->plane[1].width, m->plane[1].height, m->plane[1].pitch, m->plane[1].tiling_mode, m->plane[1].tile_idx,
        "rgba", m->plane[1].bytes, sha[1],
        m->plane[2].width, m->plane[2].height, m->plane[2].pitch, m->plane[2].tiling_mode, m->plane[2].tile_idx,
        "rgba", m->plane[2].bytes, sha[2]);
}

static void shot_log_started_once(void)
{
    if (__atomic_exchange_n(&g_shot_start_logged, 1u, __ATOMIC_ACQ_REL)) return;
    uint32_t trig = __atomic_load_n(&g_shot_trigger, __ATOMIC_ACQUIRE);
    uint32_t tier = __atomic_load_n(&g_shot_start_tier, __ATOMIC_ACQUIRE);
    uint64_t t0 = __atomic_load_n(&g_shot_cmd_t, __ATOMIC_ACQUIRE);
    uint64_t ts = __atomic_load_n(&g_shot_start_t, __ATOMIC_ACQUIRE);
    uint32_t wait_ms = (ts > t0) ? (uint32_t)((ts - t0) / 1000ull) : 0u;
    shot_log("REMOTE: shot started req=%s trigger=%s tier=%u wait_ms=%u K=%u\n",
             g_shot_req, shot_trigger_name(trig), tier, wait_ms,
             __atomic_load_n(&g_shot_want_k, __ATOMIC_ACQUIRE));
}

static void shot_write_all_and_finish(void)
{
    shot_log_started_once();
    uint32_t n = __atomic_load_n(&g_shot_captured, __ATOMIC_ACQUIRE);
    uint32_t want = __atomic_load_n(&g_shot_want_k, __ATOMIC_ACQUIRE);
    uint32_t trig = __atomic_load_n(&g_shot_trigger, __ATOMIC_ACQUIRE);
    uint32_t stier = __atomic_load_n(&g_shot_start_tier, __ATOMIC_ACQUIRE);
    const char *title = shot_title();
    static const char *const parts[3] = { "a", "g", "b" };
    int ok = (g_shot_mem != NULL && n > 0u);
    uint32_t saved = 0u, first_idx = 0u, last_idx = 0u;
    char err_path[180] = "";

    for (uint32_t i = 0; ok && i < n && i < SHOT_MAX_K; ++i) {
        const ShotFrameMeta *m = &g_shot_meta[i];
        char sha[3][65];
        for (int p = 0; p < 3; ++p) {
            const uint8_t *src = g_shot_mem + m->buf_off[p];
            shot_sha256_hex(src, m->plane[p].bytes, sha[p]);
            char rpath[180];
            snprintf(rpath, sizeof(rpath), SHOT_DIR "/shot-%s-%u-%s.raw", title, m->index, parts[p]);
            if (!shot_write_atomic(rpath, src, m->plane[p].bytes)) {
                snprintf(err_path, sizeof(err_path), "%s", rpath);
                ok = 0;
                break;
            }
        }
        if (!ok) break;
        char json[2048];
        int jn = shot_format_json(json, sizeof(json), m, want, title, g_shot_req, trig, g_shot_mem_is_flex, sha);
        char jpath[180];
        snprintf(jpath, sizeof(jpath), SHOT_DIR "/shot-%s-%u.json", title, m->index);
        if (jn <= 0 || (size_t)jn >= sizeof(json) || !shot_write_atomic(jpath, json, (size_t)jn)) {
            snprintf(err_path, sizeof(err_path), "%s", jpath);
            ok = 0;
            break;
        }
        if (saved == 0u) first_idx = m->index;
        last_idx = m->index;
        saved++;
    }

    if (saved > 0u) g_shot_next_n = last_idx + 1u;
    shot_reset_idle(1);
    if (ok) {
        shot_log("REMOTE: shot done req=%s saved=%u first=%u last=%u trigger=%s tier=%u dir=%s\n",
                 g_shot_req, saved, first_idx, last_idx, shot_trigger_name(trig), stier, SHOT_DIR);
    } else {
        shot_log("REMOTE: shot failed req=%s: write error on %s (saved=%u/%u)\n",
                 g_shot_req, err_path[0] ? err_path : "unknown", saved, n);
    }
}

static void shot_io_tick(uint64_t now)
{
    uint32_t st = __atomic_load_n(&g_shot_state, __ATOMIC_ACQUIRE);
    if (st == SHOT_IDLE) return;

    if (__atomic_load_n(&g_shot_submit_err, __ATOMIC_ACQUIRE)) {
        uint32_t inf = __atomic_load_n(&g_shot_inflight_seq, __ATOMIC_ACQUIRE);
        volatile uint32_t *lbl = g_shot_inflight_label;
        int retired = (!inf || (lbl && *lbl == inf));
        if (retired || (now >= g_shot_last_frame_t && (now - g_shot_last_frame_t) >= SHOT_GPU_TIMEOUT_US)) {
            shot_log("REMOTE: shot aborted req=%s: canvas submit error (retired=%d)\n", g_shot_req, retired);
            shot_reset_idle(retired);
        }
        return;
    }

    if (st == SHOT_CAPTURING || st == SHOT_WAIT_GPU) {
        if (st == SHOT_CAPTURING && (__atomic_load_n(&g_shot_captured, __ATOMIC_ACQUIRE) > 0u ||
                                     __atomic_load_n(&g_shot_inflight_seq, __ATOMIC_ACQUIRE) > 0u)) {
            shot_log_started_once();
        }
        /* Also poll the GPU label directly from IO thread in case game stopped flipping after the last frame. */
        uint32_t inf = __atomic_load_n(&g_shot_inflight_seq, __ATOMIC_ACQUIRE);
        volatile uint32_t *lbl = g_shot_inflight_label;
        if (inf && lbl && *lbl == inf) {
            shot_on_gpu_done(inf, shot_read_reset_reason());
            st = __atomic_load_n(&g_shot_state, __ATOMIC_ACQUIRE);
        }
    }

    if (st == SHOT_WRITING) {
        shot_write_all_and_finish();
        return;
    }

    if (st == SHOT_WAIT_TIER) {
        if (now >= g_shot_cmd_t && (now - g_shot_cmd_t) >= SHOT_TIER_WAIT_US + SHOT_CAP_TIMEOUT_US) {
            shot_log("REMOTE: shot aborted req=%s: no generated frames during 20 s tier wait + 10 s fallback\n", g_shot_req);
            shot_reset_idle(1);
        }
        return;
    }

    if (st == SHOT_CAPTURING) {
        uint64_t last_t = __atomic_load_n(&g_shot_last_frame_t, __ATOMIC_ACQUIRE);
        if (now >= last_t && (now - last_t) >= SHOT_CAP_TIMEOUT_US) {
            uint32_t inf = __atomic_load_n(&g_shot_inflight_seq, __ATOMIC_ACQUIRE);
            volatile uint32_t *lbl = g_shot_inflight_label;
            int retired = (!inf || (lbl && *lbl == inf));
            uint32_t cap = __atomic_load_n(&g_shot_captured, __ATOMIC_ACQUIRE);
            uint32_t want = __atomic_load_n(&g_shot_want_k, __ATOMIC_ACQUIRE);
            shot_log("REMOTE: shot aborted req=%s: timed out waiting for generated frames (%u/%u, retired=%d)\n",
                     g_shot_req, cap, want, retired);
            shot_reset_idle(retired);
        }
        return;
    }

    if (st == SHOT_WAIT_GPU) {
        uint64_t last_t = __atomic_load_n(&g_shot_last_frame_t, __ATOMIC_ACQUIRE);
        if (now >= last_t && (now - last_t) >= SHOT_GPU_TIMEOUT_US) {
            shot_log("REMOTE: shot aborted req=%s: GPU label timeout (keeping staging VA to avoid GPU fault)\n", g_shot_req);
            shot_reset_idle(0);
        }
    }
}

static void shot_on_quit(void)
{
    uint32_t st = __atomic_load_n(&g_shot_state, __ATOMIC_ACQUIRE);
    if (st == SHOT_IDLE) return;
    /* Stop any further capture on the flip thread first. */
    __atomic_store_n(&g_shot_state, SHOT_IDLE, __ATOMIC_SEQ_CST);
    uint32_t inf = __atomic_load_n(&g_shot_inflight_seq, __ATOMIC_ACQUIRE);
    volatile uint32_t *lbl = g_shot_inflight_label;
    int retired = (!inf || (lbl && *lbl == inf));
    for (int i = 0; !retired && i < 100; ++i) {
        shot_usleep(1000u);
        retired = (lbl && *lbl == inf);
    }
    shot_log("REMOTE: shot cancelled req=%s: quit (was state %u, retired=%d)\n", g_shot_req, st, retired);
    shot_reset_idle(retired);
}

#endif /* VCFG_DEV_REMOTE */
