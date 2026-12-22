// UPSCALE (feat120 UPS): a game that scans out below 1080p is shown through our own 1080p buffers, enlarged by
// classic/shaders/ups4.ll on the game's GPU queue, instead of by the display controller. Two orders:
//
// FRONT (generation AFTER the upscale). When the game registers its low-resolution buffers, ours of 1920x1080 are
// registered in their place, one for one at the same indices (ups_front_register). Every flip first gets our pass, the
// game's buffer i -> our buffer i, between the game's rendering and its flip tail (ups_front_take, top of flip_inner_ex).
// Everything behind it - both generators, the overlay, the pacers, 100 / 120 Hz - sees a game with a 1080p scan-out. The
// game's own "buffer i has left the screen" wait protects our buffer i, so no ring, index or status mapping is needed.
//
// FRONT, SHARED: a game that leaves no 8 MB of DirectMemory per buffer. Our 1080p buffers then live in FlexibleMemory, which
// cannot be scanned out: the plugin works on them, but VideoOut keeps the game's own low-resolution buffers under the same
// indices (vo_register_raw), so a real frame is enlarged by the display controller and a generated one comes from the canvas.
// Only for the canvas (g_safe): 2.36 registers its buffers in one group with the game's. The overlay is not on real frames.
//
// RING (generation BEFORE the upscale). One place, gnm_submit_and_flip_raw, through which every flip of the Gnm path goes:
// a flip of a low-resolution buffer - real or generated - becomes: the game's command buffers without their flip tail, our
// pass into the next buffer of our ring, the tail, a flip of the ring buffer. The count and the order of the flips do not
// change; "which buffer is on the screen" is mapped back in read_flip_status and in the status the game polls.
// VideoOutSubmitFlip titles: FRONT only, the pass is submitted alone and waited for on the CPU (ups_front_vout).
//
// Switch: LOG_DIR/upscale, absent = nothing below runs beyond integer tests per flip. Text "<c * 100> <buffers> <show>
// <front>", every field optional: sharpness of the cubic (default 80, 50 = Catmull-Rom); ring size 3 or 4 (default 3, read at
// the set-up only); show 0 = the ring's pass is off and the display controller scales the game's own buffer (live A/B);
// front 1 = the FRONT order (read when the game registers its buffers). Re-read every 2 s on the io thread.
//
// Memory, all of it the game's DirectMemory (scan-outs are accepted from nowhere else): FRONT 8 MB per buffer of the game,
// at its registration (SHARED: the same in FlexibleMemory, 16 MB left free); RING 8 MB x ring size, on the first flip after the frame-120 set-up. Both + 64 KB FlexibleMemory,
// taken once, and only when 64 MB stay free for the game.
#pragma once

#define UPS_OUT_W 1920u
#define UPS_OUT_H 1080u
#define UPS_BUF_BYTES 0x800000u        // 1920 x 1088 x 4 rounded up to the 64 KB grid, both tilings
#define UPS_KEEP_FREE 0x4000000u       // left to the game after the ring
#define UPS_RING_MAX 4u
#define UPS_KEEP_FLEX (16u << 20)
#define UPS_FRONT_MAX 4u               // the most game buffers FRONT stands in for (4 x 8 MB)
#define UPS_SLOTS 16u                  // command buffers in flight: up to 4 flips per frame, 4 frames
#define UPS_SLOT_BYTES 0x800u          // table 0x00..0x7F, stamps 0x80..0x9F, command buffer 0x100..
#define UPS_SLOT_DCB 0x100u
#define UPS_DCB_DW ((UPS_SLOT_BYTES - UPS_SLOT_DCB) / 4u)
#define UPS_CODE_OFF 0x0u
#define UPS_SLOTS_OFF 0x2000u
#define UPS_CTL_BYTES 0x10000u
#define UPS_HEAD_DW 128u               // the most ups_build writes before the tail (measured by the test)
_Static_assert(UPS4_NWORDS * 4u <= UPS_SLOTS_OFF, "ups4 fits in front of the slots");
_Static_assert(UPS_SLOTS_OFF + UPS_SLOTS * UPS_SLOT_BYTES <= UPS_CTL_BYTES, "the slots fit the control block");
_Static_assert(UPS_HEAD_DW + 128u <= UPS_DCB_DW, "our pass + the longest flip tail fit a slot");

typedef struct { int on; uint32_t c100, bufs, show, front; } UpsCfg;

// The flag's text; NULL or an unusable text = off / the defaults. "0" alone is off, as with the other flags.
static UpsCfg ups_parse(const char *s)
{
    UpsCfg c = { 0, 80u, 3u, 1u, 0u };
    if (!s) return c;
    uint32_t v[4] = { c.c100, c.bufs, c.show, c.front }, seen[4] = { 0, 0, 0, 0 };
    int k = 0;
    while (*s && k < 4) {
        while (*s == ' ' || *s == '\t' || *s == '\r' || *s == '\n') s++;
        if (*s < '0' || *s > '9') break;
        uint32_t n = 0;
        while (*s >= '0' && *s <= '9') { if (n < 100000u) n = n * 10u + (uint32_t)(*s - '0'); s++; }
        v[k] = n; seen[k++] = 1;
    }
    if (seen[0] && v[0] == 0u && !seen[1]) return c;
    c.on = 1;
    if (v[0] >= 10u && v[0] <= 150u) c.c100 = v[0];
    if (v[1] >= 3u && v[1] <= UPS_RING_MAX) c.bufs = v[1];
    c.show = v[2] != 0u;
    c.front = v[3] != 0u;
    return c;
}
// Which scan-outs the stage takes: both sides below 1080p, not a side pane or a postage stamp.
static int ups_size_ok(uint32_t w, uint32_t h, uint32_t pitch)
{
    return w >= 640u && h >= 360u && w < UPS_OUT_W && h < UPS_OUT_H && pitch >= w && pitch <= 4096u;
}
// First index of our group of n: below the top four, which the generated frames' group takes (now or later), else at the
// top; never on an index of the game (0 .. game_hi - 1) or of the plugin's own group (mb .. me - 1). -1 = no room.
static int ups_base_index(int game_hi, int mb, int me, int n)
{
    for (int k = 0; k < 2; k++) {
        int b = (k == 0 ? 12 : 16) - n;
        if (b >= game_hi && b >= 0 && (me <= mb || b + n <= mb || b >= me)) return b;
    }
    return -1;
}
// The flip tail of a command buffer: the driver's NOP packet (0x687507xx) that ends it. 0 = none.
static uint32_t ups_tail_dw(const uint32_t *dw, uint32_t nd)
{
    uint32_t s = nd > 128u ? nd - 128u : 0u;
    for (uint32_t i = s; i + 16u <= nd; i++) {
        uint32_t len = ((dw[i] >> 16) & 0x3FFFu) + 2u;
        if ((dw[i] & 0xC000FF00u) == 0xC0001000u && (dw[i + 1u] >> 8) == 0x687507u && i + len == nd && len <= 128u) return len;
    }
    return 0u;
}
static void ups_fill_table(uint32_t *t, uint64_t src, uint32_t w, uint32_t h, uint32_t pitch, uint64_t dst, uint32_t tidx,
                           uint32_t c100)
{
    float *f = (float *)(void *)t;
    for (int i = 0; i < 32; i++) t[i] = 0u;
    make_t(t, src, w, h, pitch, tidx);
    make_t(t + 8, dst, UPS_OUT_W, UPS_OUT_H, UPS_OUT_W, tidx);
    f[16] = 1.0f / (float)UPS_OUT_W; f[17] = 1.0f / (float)UPS_OUT_H; f[18] = (float)w; f[19] = (float)h;
    f[20] = 1.0f / (float)w; f[21] = 1.0f / (float)h; f[22] = (float)c100 / 100.0f;
    t[24] = 2u | (2u << 3) | (2u << 6);                   // S#: clamp to edge, normalised, bilinear, no mips
    t[26] = (1u << 20) | (1u << 22);
}
// Our pass: wait for the game's rendering, wait until the ring buffer has left the screen, enlarge, write back.
// The same packets as build_dcb_post8 (main.c). `wait` = what sceGnmInsertWaitFlipDone wrote (7 dwords). Returns dwords.
static uint32_t ups_build(uint32_t *p0, uint64_t ctl, uint32_t slot, uint32_t seq, uint64_t src, uint32_t src_bytes,
                          const uint32_t wait[7])
{
    uint64_t sb = ctl + UPS_SLOTS_OFF + (uint64_t)slot * UPS_SLOT_BYTES, ts = sb + 0x80u, l1 = sb + 0x90u, l2 = sb + 0x98u;
    uint64_t pg = ctl + UPS_CODE_OFF;
    uint32_t *p = p0;
#define UPS_EOP(a_, sel_, v_) do { *p++ = PKT3(0x47, 5, 0); *p++ = 0x00000528; *p++ = (uint32_t)(a_); \
        *p++ = (sel_) | ((uint32_t)((a_) >> 32) & 0xFFFFu); *p++ = (v_); *p++ = 0; } while (0)
#define UPS_WAIT(a_, v_) do { *p++ = PKT3(0x3C, 6, 0); *p++ = 0x13; *p++ = (uint32_t)(a_); *p++ = (uint32_t)((a_) >> 32); \
        *p++ = (v_); *p++ = 0xFFFFFFFFu; *p++ = 0x0A; } while (0)
#define UPS_ACQ(c_, n_, b_) do { *p++ = PKT3(0x58, 6, 0); *p++ = (c_); *p++ = (n_); *p++ = 0; *p++ = (uint32_t)((b_) >> 8); \
        *p++ = (uint32_t)((b_) >> 40); *p++ = 0x0A; } while (0)
    *p++ = PKT3(0x46, 1, 0); *p++ = 0x0000002E;           // the game's colour writes out, its shaders done
    *p++ = PKT3(0x46, 1, 0); *p++ = 0x00000407;
    UPS_EOP(l1, 0x40000000u, seq);
    UPS_WAIT(l1, seq);
    UPS_ACQ(0x82003FC0u, src_bytes >> 8, src);
    UPS_ACQ(0x80C40000u, 1u, 0ull);
    UPS_ACQ(0x88400000u, 1u, 0ull);
    for (int i = 0; i < 7; i++) *p++ = wait[i];
    UPS_EOP(ts, 0x60000000u, 0u);
    *p++ = PKT3(0x76, 4, 1); *p++ = 0x207; *p++ = 64; *p++ = 1; *p++ = 1;
    *p++ = PKT3(0x76, 3, 1); *p++ = 0x240; *p++ = (uint32_t)sb; *p++ = (uint32_t)(sb >> 32);
    *p++ = PKT3(0x76, 3, 1); *p++ = 0x20C; *p++ = (uint32_t)(pg >> 8); *p++ = (uint32_t)(pg >> 40);
    *p++ = PKT3(0x76, 3, 1); *p++ = 0x212; *p++ = UPS4_RSRC1; *p++ = UPS4_RSRC2;
    *p++ = PKT3(0x15, 4, 1); *p++ = UPS_OUT_W / 8u; *p++ = UPS_OUT_H / 8u; *p++ = 1; *p++ = 1;
    *p++ = PKT3(0x46, 1, 0); *p++ = 0x00000407;
    UPS_ACQ(0x80400000u, 1u, 0ull);
    UPS_EOP(ts + 8u, 0x60000000u, 0u);
    UPS_EOP(l2, 0x40000000u, seq);
    UPS_WAIT(l2, seq);
    UPS_ACQ(0x80C40000u, 1u, 0ull);
#undef UPS_EOP
#undef UPS_WAIT
#undef UPS_ACQ
    return (uint32_t)(p - p0);
}
/* end upscale core */

static struct {
    volatile int want;                 // the flag, io thread -> game thread
    volatile int at_start;             // the flag was there at the io thread's first look: only then memory is taken
    volatile uint32_t c100, bufs, show;
    int state;                         // 0 not set up, 1 RING ready, 2 FRONT ready, -1 refused for the session
    uint32_t n, base, cur, seq;        // ring size, first index, next ring buffer, pass number (never 0)
    int32_t handle;
    uint8_t *mem, *ctl;
    long phys;
    volatile int8_t src[16];           // RING: our display index -> the buffer it was made from, -1 none
    VoAttr fgame;                      // FRONT: the attributes the game registered
    uint32_t fn, fmax;                 // buffers in use now (0 = the set on the screen is not ours) and allocated
    int shared;                        // FRONT: ours are not on the screen, the game's are
    void *fsrc[UPS_FRONT_MAX];         // the game's buffer behind each index
    void *fdst[UPS_FRONT_MAX];         // ours, registered in its place
    uint8_t busy[UPS_SLOTS];           // the slot's stamps have not been read yet
    // GPU time of the pass, written on the flip thread, printed by the io thread
    uint64_t ts_sum; uint32_t ts_n, ts_max;
    uint64_t cal_ts, cal_cpu;
    uint32_t shown, no_tail, missed;
    uint32_t stale;                    // FRONT: bit i = the last flip of index i went out without our pass
    volatile uint32_t line_ready; float line_avg, line_max; uint32_t line_n;
} g_ups = { .src = { -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1 }, .c100 = 80u, .bufs = 3u, .show = 1u };

#ifndef UPS_HOST_TEST
static void ups_refuse(const char *why)
{
    g_ups.state = -1;
    STAGE("UPSCALE: off for this start: %s (scan-out %ux%u pitch %u, game indices %d, ours %d..%d)", why, g_bw, g_bh, g_pitch,
          g_game_idx_hi, g_mbase, g_nbuf);
}
static uint8_t *ups_control(void)
{
    uint8_t *ctl = (uint8_t *)alloc_flex_gpu(UPS_CTL_BYTES, 0x10000u);
    if (ctl) memcpy(ctl + UPS_CODE_OFF, ups4_code, UPS4_NWORDS * 4u);
    return ctl;
}
static void ups_memory_back(void *m, long phys, uint32_t n)
{
    own_alloc_inc();
    sceKernelMunmap(m, (size_t)n * UPS_BUF_BYTES);
    sceKernelReleaseDirectMemory(phys, (size_t)n * UPS_BUF_BYTES);
    own_alloc_dec();
}
// n buffers of 8 MB in the game's DirectMemory and the control block with the shader. NULL = nothing is kept.
static void *ups_memory(uint32_t n, long *phys_out, uint8_t **ctl_out)
{
    size_t need = (size_t)n * UPS_BUF_BYTES, range = sceKernelGetDirectMemorySize();
    long top = (long)(range & ~(size_t)0x1FFFFFu), phys = 0;
    void *m = NULL;
    own_alloc_inc();
    int32_t r = sceKernelAllocateDirectMemory(top > (long)need ? top - (long)need : 0, top, need, 0x200000, 3 /*WC_GARLIC*/, &phys);
    if (r != 0) r = sceKernelAllocateDirectMemory(0, (long)range, need, 0x200000, 3, &phys);
    if (r == 0) {
        r = sceKernelMapDirectMemory(&m, need, 0x33, 0, phys, 0x200000);
        if (r != 0 || !m) { sceKernelReleaseDirectMemory(phys, need); m = NULL; }
    }
    own_alloc_dec();
    uint8_t *ctl = m ? ups_control() : NULL;
    if (m && !ctl) { ups_memory_back(m, phys, n); m = NULL; }
    if (!m) return NULL;
    memset(m, 0, need);
    *phys_out = phys; *ctl_out = ctl;
    return m;
}
// Once, on the flip thread, right after the frame-120 set-up of the frame generator has had its turn.
static void ups_setup(int32_t handle)
{
    uint32_t n = g_ups.bufs;
    size_t need = (size_t)n * UPS_BUF_BYTES, av = dm_avail(0x200000u);
    if (!g_ups.at_start) { ups_refuse("the flag came after the start (no DirectMemory is taken in the middle of a game)"); return; }
    if (g_is_neo > 0) { ups_refuse("PS4 Pro is not covered"); return; }
    if (!ups_size_ok(g_bw, g_bh, g_pitch) || !g_fmt_supported) { ups_refuse("not a scan-out below 1080p"); return; }
    if (g_mid1080 || g_cv_720) { ups_refuse("our own buffers have another size than the game's"); return; }
    int mine = g_mbuf_state == 1 && g_mbase < g_nbuf;
    int base = ups_base_index(g_game_idx_hi > g_ngame ? g_game_idx_hi : g_ngame, mine ? g_mbase : 0, mine ? g_nbuf : 0, (int)n);
    if (base < 0) { ups_refuse("no free display indices"); return; }
    if (av < need + UPS_KEEP_FREE) { ups_refuse("not enough free DirectMemory"); return; }
    long phys = 0;
    uint8_t *ctl = NULL;
    void *m = ups_memory(n, &phys, &ctl);
    int32_t r = -1;
    if (m) {
        void *ad[UPS_RING_MAX];
        for (uint32_t i = 0; i < n; i++) ad[i] = (uint8_t *)m + (size_t)i * UPS_BUF_BYTES;
        VoAttr at = g_attr;
        at.width = UPS_OUT_W; at.height = UPS_OUT_H; at.pitchInPixel = UPS_OUT_W;
        r = HOOK_CONTINUE(sceVideoOutRegisterBuffers, int32_t (*)(int32_t, int32_t, void *const *, int32_t, const VoAttr *),
                          handle, base, ad, (int32_t)n, &at);
    }
    if (r < 0) {
        STAGE("UPSCALE: set-up failed: memory %p rc=0x%08x", m, (unsigned)r);
        if (m) ups_memory_back(m, phys, n);
        ups_refuse("memory or RegisterBuffers");   // the 64 KB control block stays mapped: nothing refers to it
        return;
    }
    g_ups.mem = (uint8_t *)m; g_ups.phys = phys; g_ups.ctl = ctl; g_ups.n = n; g_ups.base = (uint32_t)base;
    g_ups.handle = handle; g_ups.cur = 0; g_ups.seq = 0;
    __atomic_store_n(&g_ups.state, 1, __ATOMIC_RELEASE);
    STAGE("UPSCALE: ready: %ux%u -> %ux%u, ring of %u at index %d (group 0x%x), 0x%zx bytes of DirectMemory, 0x%zx left free, c %u/100",
          g_bw, g_bh, UPS_OUT_W, UPS_OUT_H, n, base, (unsigned)r, need, dm_avail(0x200000u), g_ups.c100);
}
// The GPU time of a finished pass, before its slot is written again. 0 = the pass has not finished: the slot is not free.
static int ups_slot_free(uint32_t slot)
{
    volatile uint64_t *ts = (volatile uint64_t *)(void *)(g_ups.ctl + UPS_SLOTS_OFF + slot * UPS_SLOT_BYTES + 0x80u);
    if (!g_ups.busy[slot]) return 1;
    if ((uint32_t)ts[3] == 0u) return 0;
    if (ts[0] && ts[1] > ts[0] && ts[1] - ts[0] < 100000000ull) {
        uint32_t d = (uint32_t)(ts[1] - ts[0]);
        uint64_t cpu = sceKernelGetProcessTime();
        if (!g_ups.cal_ts) { g_ups.cal_ts = ts[0]; g_ups.cal_cpu = cpu; }
        g_ups.ts_sum += d; g_ups.ts_n++;
        if (d > g_ups.ts_max) g_ups.ts_max = d;
        if (g_ups.ts_n >= 240u && cpu > g_ups.cal_cpu && !__atomic_load_n(&g_ups.line_ready, __ATOMIC_ACQUIRE)) {
            float per_ms = (float)(ts[0] - g_ups.cal_ts) * 1000.0f / (float)(cpu - g_ups.cal_cpu);   // the clock against the CPU's
            g_ups.line_avg = per_ms > 0.0f ? (float)g_ups.ts_sum / (float)g_ups.ts_n / per_ms : 0.0f;
            g_ups.line_max = per_ms > 0.0f ? (float)g_ups.ts_max / per_ms : 0.0f;
            g_ups.line_n = g_ups.ts_n;
            g_ups.ts_sum = 0; g_ups.ts_n = 0; g_ups.ts_max = 0; g_ups.cal_ts = 0;
            __atomic_store_n(&g_ups.line_ready, 1u, __ATOMIC_RELEASE);
        }
    }
    g_ups.busy[slot] = 0;
    return 1;
}
typedef struct { void *d[GV_MAXE + 1]; uint32_t s[GV_MAXE + 1]; void *c[GV_MAXE + 1]; uint32_t cs[GV_MAXE + 1]; } UpsList;
// The submit list with our pass between the game's rendering and its flip tail: L = the game's buffers, the last one without
// its tail, then ours (pass + tail). `out` = the display index of dst. 0 = the list stays as it is.
static int ups_insert(UpsList *L, uint32_t *count, void **dcb, uint32_t *dcbSz, void **ccb, uint32_t *ccbSz, int32_t handle, uint32_t out,
                      uint64_t src, uint32_t w, uint32_t h, uint32_t pitch, uint64_t dst)
{
    uint32_t n = *count;
    const uint32_t *ld = (const uint32_t *)dcb[n - 1u];
    uint32_t nd = dcbSz[n - 1u] / 4u;
    uint32_t tail = ld && nd >= 16u && dcb_mem_ok((uintptr_t)ld, dcbSz[n - 1u]) ? ups_tail_dw(ld, nd) : 0u;
    if (!tail) { g_ups.no_tail++; return 0; }
    uint32_t seq = g_ups.seq + 1u ? g_ups.seq + 1u : 1u, slot = seq % UPS_SLOTS;
    if (!ups_slot_free(slot)) return 0;
    uint32_t wait[7];
    if (insert_wait_flip_done(wait, 7, handle, out) != 0) return 0;
    uint8_t *sb = g_ups.ctl + UPS_SLOTS_OFF + slot * UPS_SLOT_BYTES;
    uint32_t *q = (uint32_t *)(void *)(sb + UPS_SLOT_DCB);
    ups_fill_table((uint32_t *)(void *)sb, src, w, h, pitch, dst, tile_idx_now(), g_ups.c100);
    for (int i = 0; i < 4; i++) ((volatile uint64_t *)(void *)(sb + 0x80u))[i] = 0;
    uint32_t rows = g_attr.tilingMode == 0 ? (h + 63u) & ~63u : h;
    uint32_t m = ups_build(q, (uint64_t)(uintptr_t)g_ups.ctl, slot, seq, src, pitch * rows * 4u, wait);
    memcpy(q + m, ld + (nd - tail), tail * 4u);
    for (uint32_t i = 0; i < n; i++) { L->d[i] = dcb[i]; L->s[i] = dcbSz[i]; L->c[i] = ccb ? ccb[i] : NULL; L->cs[i] = ccbSz ? ccbSz[i] : 0u; }
    uint32_t e = n;
    if (nd == tail) e = n - 1u; else L->s[n - 1u] = (nd - tail) * 4u;
    L->d[e] = q; L->s[e] = (m + tail) * 4u; L->c[e] = NULL; L->cs[e] = 0u;
    g_ups.busy[slot] = 1; g_ups.seq = seq; g_ups.shown++;
    *count = e + 1u;
    return 1;
}
// RING, gnm_submit_and_flip_raw: 1 = the lists and the index are replaced (the caller submits L instead). 0 = submit as it is.
static int ups_take(UpsList *L, int32_t handle, uint32_t *count, void **dcb, uint32_t *dcbSz, void **ccb, uint32_t *ccbSz, uint32_t *index)
{
    uint32_t idx = *index;
    if (g_ups.state == 0) {
#ifdef VCFG_NETPOOL
        if (g_flips < INJECT_AFTER_FLIPS + 2 || g_np_deferred) return 0;
#else
        if (g_flips < INJECT_AFTER_FLIPS + 2) return 0;
#endif
        ups_setup(handle);
    }
    if (g_ups.state != 1 || !__atomic_load_n(&g_ups.want, __ATOMIC_ACQUIRE) || !g_ups.show || handle != g_ups.handle) return 0;
    if (idx >= 16u || idx >= (uint32_t)g_nbuf || !g_buf[idx] || !ups_size_ok(g_bw, g_bh, g_pitch) || !*count || *count > GV_MAXE) return 0;
    uint32_t k = g_ups.cur, out = g_ups.base + k;
    if (!ups_insert(L, count, dcb, dcbSz, ccb, ccbSz, handle, out, g_buf[idx], g_bw, g_bh, g_pitch,
                    (uint64_t)(uintptr_t)(g_ups.mem + (size_t)k * UPS_BUF_BYTES))) return 0;
    g_ups.cur = (k + 1u) % g_ups.n;
    __atomic_store_n(&g_ups.src[out], (int8_t)idx, __ATOMIC_RELEASE);
    *index = out;
    return 1;
}
// FRONT: did our pass go out for this flip of index idx? If not, our buffer still holds the picture of its last turn, 2 to 4
// frames old. The canvas makes nothing from such a buffer (ups_missed, canvas_build_locked): the frame is shown alone, and the
// gap in the frame numbers makes the next one start cold, as after a scene cut.
static int ups_note(uint32_t idx, int ok)
{
    if (ok) { g_ups.stale &= ~(1u << idx); return 1; }
    g_ups.stale |= 1u << idx;
    g_ups.missed++;
    return 0;
}
static int ups_missed(uint64_t buf)
{
    if (!g_ups.stale) return 0;
    for (uint32_t i = 0; i < g_ups.fn; i++) if ((uint64_t)(uintptr_t)g_ups.fdst[i] == buf) return (int)(g_ups.stale >> i & 1u);
    return 0;
}
// FRONT, top of flip_inner_ex: 1 = the caller goes on with L; the index stays, it is our buffer's.
static int ups_front_take(UpsList *L, int32_t handle, uint32_t *count, void **dcb, uint32_t *dcbSz, void **ccb, uint32_t *ccbSz, uint32_t idx)
{
    if (handle != g_ups.handle || idx >= g_ups.fn) return 0;
    return ups_note(idx, *count && *count <= GV_MAXE - 2u &&
                    ups_insert(L, count, dcb, dcbSz, ccb, ccbSz, handle, idx, (uint64_t)(uintptr_t)g_ups.fsrc[idx], g_ups.fgame.width,
                               g_ups.fgame.height, g_ups.fgame.pitchInPixel, (uint64_t)(uintptr_t)g_ups.fdst[idx]));
}
// FRONT for a game that flips with sceVideoOutSubmitFlip, i.e. after it saw its frame finished: our pass goes out as a buffer
// of its own and is waited for (it takes under half a millisecond on a free GPU), at most 40 ms, then the flip goes on.
static void ups_front_vout(int32_t handle, uint32_t idx)
{
    if (handle != g_ups.handle || idx >= g_ups.fn) return;
    uint32_t seq = g_ups.seq + 1u ? g_ups.seq + 1u : 1u, slot = seq % UPS_SLOTS;
    if (!ups_slot_free(slot)) { ups_note(idx, 0); return; }
    uint8_t *sb = g_ups.ctl + UPS_SLOTS_OFF + slot * UPS_SLOT_BYTES;
    uint32_t *q = (uint32_t *)(void *)(sb + UPS_SLOT_DCB), h = g_ups.fgame.height, pitch = g_ups.fgame.pitchInPixel;
    static const uint32_t none[7] = { PKT3(0x10, 6, 0) };   // the buffer has left the screen: the game drew the next frame for it
    volatile uint64_t *ts = (volatile uint64_t *)(void *)(sb + 0x80u);
    uint64_t src = (uint64_t)(uintptr_t)g_ups.fsrc[idx];
    ups_fill_table((uint32_t *)(void *)sb, src, g_ups.fgame.width, h, pitch, (uint64_t)(uintptr_t)g_ups.fdst[idx], tile_idx_now(), g_ups.c100);
    for (int i = 0; i < 4; i++) ts[i] = 0;
    uint32_t rows = g_ups.fgame.tilingMode == 0 ? (h + 63u) & ~63u : h, z = 0;
    uint32_t m = ups_build(q, (uint64_t)(uintptr_t)g_ups.ctl, slot, seq, src, pitch * rows * 4u, none);
    void *d = q, *c = NULL;
    m *= 4u;
    vcfg_in_submit_inc();
    int32_t rc = HOOK_CONTINUE(sceGnmSubmitCommandBuffers, int32_t (*)(uint32_t, void **, uint32_t *, void **, uint32_t *), 1u, &d, &m, &c, &z);
    vcfg_in_submit_dec();
    if (rc != 0) { ups_note(idx, 0); return; }
    g_ups.busy[slot] = 1; g_ups.seq = seq; g_ups.shown++;
    for (uint64_t t0 = sceKernelGetProcessTime(); (uint32_t)ts[3] == 0u && sceKernelGetProcessTime() - t0 < 40000u;) sceKernelUsleep(100);
    ups_note(idx, (uint32_t)ts[3] != 0u);      // not finished after 40 ms: nobody knows what the buffer holds at the flip
}
// Every registration of the plugin and the game ends here. SHARED: the game's set goes to VideoOut as the game made it.
static int32_t vo_register_raw(int32_t handle, int32_t start, void *const *addresses, int32_t num, const VoAttr *attr)
{
    if (g_ups.shared && g_ups.fn && handle == g_ups.handle && addresses && start >= 0 && (uint32_t)start < g_ups.fn && addresses[0] == g_ups.fdst[start]) {
        if (num < 0 || (uint32_t)(start + num) > g_ups.fn) return -1;   // the game's and ours in one group: not possible here
        addresses = g_ups.fsrc + start; attr = &g_ups.fgame;
    }
    return HOOK_CONTINUE(sceVideoOutRegisterBuffers, int32_t (*)(int32_t, int32_t, void *const *, int32_t, const VoAttr *),
                         handle, start, addresses, num, attr);
}
// The flag's text; NULL = no file.
static const char *ups_flag(char *t, size_t cap)
{
    int fd = sceKernelOpen(LOG_DIR "/upscale", 0, 0);
    if (fd < 0) return NULL;
    long n = (long)sceKernelRead(fd, t, cap - 1u);
    sceKernelClose(fd);
    t[n > 0 ? n : 0] = 0;
    return t;
}
// FRONT, first thing in the RegisterBuffers hook: the game's low-resolution set 0..num-1 is registered as ours. The caller
// goes on with the replaced addresses and attributes, so the rest of the plugin records a 1080p scan-out.
static void ups_front_register(int32_t handle, int32_t start, void *const **addresses, int32_t num, const VoAttr **attr)
{
    const VoAttr *a = *attr;
    static VoAttr at;
    if (start != 0 || !a || !*addresses) return;
    if (g_ups.state == 2) g_ups.fn = 0;            // a new primary set: ours only if it is taken below
    if (g_ups.state != 0 && g_ups.state != 2) return;
    if (!ups_size_ok(a->width, a->height, a->pitchInPixel) || num < 2 || (uint32_t)num > UPS_FRONT_MAX) return;
    if ((a->format >> 24) != 0x80u && a->format != 0x88000000u) return;
    if (g_ups.state == 0) {
        char t[48];
        UpsCfg c = ups_parse(ups_flag(t, sizeof(t)));
        if (!c.on || !c.front) return;
        (void)tile_idx_now();                      // learns the console kind on first use
        size_t need = (size_t)num * UPS_BUF_BYTES, av = dm_avail(0x200000u);
        long phys = 0;
        uint8_t *ctl = NULL;
        void *m = g_is_neo > 0 || av < need + UPS_KEEP_FREE ? NULL : ups_memory((uint32_t)num, &phys, &ctl);
        size_t fa = 0;
        if (!m && g_is_neo <= 0 && g_safe) {
            if (((int32_t (*)(size_t *))(void *)sceKernelAvailableFlexibleMemorySize)(&fa) == 0 && fa >= need + UPS_KEEP_FLEX) ctl = ups_control();
            if (ctl) m = alloc_flex_gpu(need, 0x10000u);
            if (m) { memset(m, 0, need); g_ups.shared = 1; }
        }
        if (!m) {
            STAGE("UPSCALE front: off for this start (console neo=%d, 0x%zx needed; DirectMemory 0x%zx free, 0x%x stay the game's; Flexible 0x%zx "
                  "free, 0x%x stay)", g_is_neo, need, av, UPS_KEEP_FREE, fa, UPS_KEEP_FLEX);
            g_ups.state = -1;
            return;
        }
        g_ups.mem = (uint8_t *)m; g_ups.phys = phys; g_ups.ctl = ctl; g_ups.fmax = (uint32_t)num; g_ups.c100 = c.c100;
        for (int32_t i = 0; i < num; i++) g_ups.fdst[i] = (uint8_t *)m + (size_t)i * UPS_BUF_BYTES;
        __atomic_store_n(&g_ups.state, 2, __ATOMIC_RELEASE);
    }
    if ((uint32_t)num > g_ups.fmax) return;
    for (int32_t i = 0; i < num; i++) g_ups.fsrc[i] = (*addresses)[i];
    g_ups.fgame = *a;
    at = *a;
    at.width = UPS_OUT_W; at.height = UPS_OUT_H; at.pitchInPixel = UPS_OUT_W;
    g_ups.handle = handle;
    g_ups.fn = (uint32_t)num;
    g_ups.stale = 0;
    STAGE("UPSCALE front: the game's %d buffers %ux%u pitch %u are %s ours of %ux%u (%p, 0x%zx DirectMemory left free), c %u/100", num,
          a->width, a->height, a->pitchInPixel, g_ups.shared ? "SHARED with" : "registered as", UPS_OUT_W, UPS_OUT_H, (void *)g_ups.mem, dm_avail(0x200000u), g_ups.c100);
    *addresses = g_ups.fdst;
    *attr = &at;
}
// io thread, every 2 s: the switch; and the line with the GPU time of the last 240 passes
static void ups_io(uint64_t now)
{
    static uint64_t next;
    static UpsCfg last = { -1, 0, 0, 0, 0 };
    if (__atomic_load_n(&g_ups.line_ready, __ATOMIC_ACQUIRE)) {
        int fr = g_ups.state == 2;
        lg("UPSCALE%s: GPU %.3f ms avg %.3f max per pass (%u passes, %ux%u -> 1080p, c %u/100) | upscaled %u, without a flip tail %u, flips without our pass %u\n",
           fr ? " front" : "", (double)g_ups.line_avg, (double)g_ups.line_max, g_ups.line_n, fr ? g_ups.fgame.width : g_bw,
           fr ? g_ups.fgame.height : g_bh, g_ups.c100, g_ups.shown, g_ups.no_tail, g_ups.missed);
        __atomic_store_n(&g_ups.line_ready, 0u, __ATOMIC_RELEASE);
    }
    if (now < next) return;
    next = now + 2000000ull;
    char t[48];
    UpsCfg c = ups_parse(ups_flag(t, sizeof(t)));
    if (c.on == last.on && c.c100 == last.c100 && c.bufs == last.bufs && c.show == last.show) return;
    if (c.on || last.on > 0) lg("UPSCALE: flag %s: c %u/100, ring %u, %s\n", c.on ? "on" : "off", c.c100, c.bufs, c.show ? "our pass" : "display scaler");
    if (last.on < 0) g_ups.at_start = c.on;
    last = c;
    g_ups.c100 = c.c100; g_ups.bufs = c.bufs; g_ups.show = c.show;
    __atomic_store_n(&g_ups.want, c.on && !c.front, __ATOMIC_RELEASE);
}
#endif

// The buffer on the screen as the rest of the plugin and the game know it (two_buffer_test.h).
static inline int32_t ups_status_map(int32_t cur)
{
    if (g_ups.state != 1 || cur < 0 || cur >= 16) return cur;
    int s = g_ups.src[cur];
    return s >= 0 ? s : cur;
}
