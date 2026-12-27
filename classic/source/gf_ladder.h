// gf_ladder (LOG_DIR/gf_ladder): the game comes first. The last step of the memory valve (debug_hooks.h, after step 6): the request
// is still refused and the plugin still holds DirectMemory in its range, because every earlier step passes over a block in some
// state (the 2-buffer history while frames are generated, a reserve that is registered or smaller than what was shaved).
// The least that makes the request fit is given back, or nothing at all: a block that would not help stays.

/* gf_ladder core (tools/tests/test_gf_ladder.py) */
#define GFL_PBUF 1      // comes back by itself (ensure_pbuf)
#define GFL_WORK 2      // comes back after 180 flips (try_recover_hibernated_work_at)
#define GFL_RESERVE 4   // gone for the session: no generated frames
typedef struct { long s, e; } GflSpan;
// Does [.., ..) of len at align fit into the free spans together with the blocks of mask? The pieces have to touch.
static int gfl_fits(const GflSpan *fr, int nf, const GflSpan blk[3], int mask, long s, long e, size_t len, size_t align)
{
    GflSpan v[8];
    int n = 0;
    for (int i = 0; i < nf + 3 && n < 8; i++) {
        if (i >= nf && !(mask & (1 << (i - nf)))) continue;
        GflSpan x = i < nf ? fr[i] : blk[i - nf];
        if (x.s < s) x.s = s;
        if (x.e > e) x.e = e;
        if (x.e <= x.s) continue;
        int k = n++;
        for (; k > 0 && v[k - 1].s > x.s; k--) v[k] = v[k - 1];
        v[k] = x;
    }
    for (int i = 0; i < n; i++) {
        long end = v[i].e;
        for (int k = i + 1; k < n && v[k].s <= end; k++) if (v[k].e > end) end = v[k].e;
        const long at = (long)(((size_t)v[i].s + align - 1u) / align * align);
        if (at < end && (size_t)(end - at) >= len) return 1;
    }
    return 0;
}
// 0 = nothing of ours helps, -1 = it fits as it is (freed by another thread meanwhile), else the blocks to give back
static int gfl_pick(const GflSpan *fr, int nf, const GflSpan blk[3], int have, long s, long e, size_t len, size_t align)
{
    static const int order[] = { GFL_PBUF, GFL_WORK, GFL_PBUF | GFL_WORK, GFL_RESERVE, GFL_RESERVE | GFL_PBUF,
                                 GFL_RESERVE | GFL_WORK, GFL_RESERVE | GFL_PBUF | GFL_WORK };
    if (gfl_fits(fr, nf, blk, 0, s, e, len, align)) return -1;
    for (size_t i = 0; i < sizeof(order) / sizeof(order[0]); i++)
        if ((order[i] & ~have) == 0 && gfl_fits(fr, nf, blk, order[i], s, e, len, align)) return order[i];
    return 0;
}
static int gfl_rung(int mask) { return !(mask & GFL_RESERVE) ? 2 : mask == GFL_RESERVE ? 1 : 3; }   // the numbers of the log
/* end gf_ladder core */

static volatile int g_gfl_on = 0;   // plugin_load
static volatile int g_gfl_busy = 0;
static volatile int g_gfl_setup = 0;        // the set-up of the display buffers holds the address of the reserve
static volatile uint32_t g_gfl_flip = 0;    // of the last block given away, 0 = none is on trial

// The flip thread around safe_try_activate. 0 = the ladder is at work: the set-up waits for the next flip.
static int gfl_setup_enter(void)
{
    __atomic_store_n(&g_gfl_setup, 1, __ATOMIC_SEQ_CST);
    if (!__atomic_load_n(&g_gfl_busy, __ATOMIC_SEQ_CST)) return 1;
    __atomic_store_n(&g_gfl_setup, 0, __ATOMIC_SEQ_CST);
    return 0;
}
static void gfl_setup_leave(void) { __atomic_store_n(&g_gfl_setup, 0, __ATOMIC_SEQ_CST); }

static int gfl_reserve_free_ok(int boot)
{
    if (__atomic_load_n(&g_gfl_setup, __ATOMIC_SEQ_CST)) return 0;
    if (g_mbuf_state <= 0) return 1;
    // registered: only crisis_release_mid_reserve may take it off the screen, and only from our own group
    return !boot && g_ext_attr_slot >= 0 && g_handle >= 0 && !g_crisis_release_done &&
           (!g_canvas_mode || g_cfg.shave_mode == 1 || g_cfg.shave_mode == 3);
}
static int gfl_release_reserve(int boot)
{
    if (g_mbuf_state == 1) return crisis_release_mid_reserve();
    if (!boot) {
        if (!valve_hibernate_and_drain_gpu()) return 0;
        __atomic_add_fetch(&g_mem_hibernate_count, 1u, __ATOMIC_ACQ_REL);
    }
    own_alloc_inc();
    release_early_mem();
    own_alloc_dec();
    return g_pre_mem == NULL;
}
// 1 = ask the kernel again. bundle: a giant request of an odd size, which steps 5 and 6 leave alone as a probe.
static int gfl_free_for(long s, long e, size_t len, size_t align, int bundle)
{
    if (!g_gfl_on || bundle || is_cusa06782()) return 0;   // CUSA06782 has its own rules for what goes at runtime
    if (__atomic_exchange_n(&g_gfl_busy, 1, __ATOMIC_SEQ_CST)) return 0;
    const int boot = g_flips == 0 && g_gpu_state == 0;
    GflSpan blk[3] = { { 0, 0 }, { 0, 0 }, { 0, 0 } }, fr[4];
    int have = 0, nf = 0;
    if (g_pbuf && g_pbuf_phys > 0) { have |= GFL_PBUF; blk[0].s = g_pbuf_phys; blk[0].e = g_pbuf_phys + (long)g_pbuf_sz; }
    if (g_pre_work && g_pre_work_phys > 0) { have |= GFL_WORK; blk[1].s = g_pre_work_phys; blk[1].e = g_pre_work_phys + (long)g_pre_work_sz; }
    if (g_pre_mem && g_pre_mem_phys > 0 && gfl_reserve_free_ok(boot)) {
        have |= GFL_RESERVE; blk[2].s = g_pre_mem_phys; blk[2].e = g_pre_mem_phys + (long)g_pre_size;
    }
    int mask = 0, freed = 0;
    if (have) {
        // the largest free piece of each gap between our blocks: a piece that touches a block is found even when a larger one,
        // still too small, lies elsewhere
        long at = s;
        for (int step = 0; step < 4 && at < e; step++) {
            long to = e, next = e;
            for (int i = 0; i < 3; i++)
                if (blk[i].e > at && blk[i].s < to) { to = blk[i].s; next = blk[i].e; }
            off_t st = 0;
            const size_t av = to > at ? dm_avail_range(at, to, 0x4000u, &st) : 0;
            if (av) { fr[nf].s = (long)st; fr[nf].e = (long)st + (long)av; nf++; }
            at = next;
        }
        mask = gfl_pick(fr, nf, blk, have, s, e, len, align);
    }
    if (mask > 0) {
        g_gf_rung = gfl_rung(mask);
        mem_arm(MEM_GF_LADDER);
        if (mask & GFL_PBUF) freed |= valve_release_pbuf() ? GFL_PBUF : 0;
        if (mask & GFL_WORK) freed |= hibernate_work_dm(s, e, align) ? GFL_WORK : 0;
        if ((mask & GFL_RESERVE) && (freed | GFL_RESERVE) == mask) freed |= gfl_release_reserve(boot) ? GFL_RESERVE : 0;
        if (freed) __atomic_store_n(&g_gfl_flip, g_flips + g_vo_submit_flips + 1u, __ATOMIC_RELEASE);
        else if (!g_gfl_flip) mem_disarm(MEM_GF_LADDER);   // nothing changed for the game
        STAGE("ladder L%d: game len=0x%zx align=0x%zx refused after the valve at flip %u: to give history %d work %d reserve %d, "
              "given history %d work %d reserve %d", g_gf_rung, len, align, g_flips, mask & 1, (mask >> 1) & 1, (mask >> 2) & 1,
              freed & 1, (freed >> 1) & 1, (freed >> 2) & 1);
    } else if (have && mask == 0) {
        static uint32_t n;
        const uint32_t k = __atomic_add_fetch(&n, 1u, __ATOMIC_RELAXED);
        if (k <= 4u || (k & 255u) == 0u)
            STAGE("ladder: game len=0x%zx refused, nothing of ours would make it fit (held: history %d work %d reserve %d) #%u", len,
                  have & 1, (have >> 1) & 1, (have >> 2) & 1, k);
    }
    __atomic_store_n(&g_gfl_busy, 0, __ATOMIC_RELEASE);
    return mask < 0 || freed != 0;
}
static void gfl_io(void)   // io thread: a crash 600 flips after the last block went is not the ladder's
{
    const uint32_t at = __atomic_load_n(&g_gfl_flip, __ATOMIC_ACQUIRE);
    if (!at || g_flips + g_vo_submit_flips < at + 600u || __atomic_exchange_n(&g_gfl_busy, 1, __ATOMIC_SEQ_CST)) return;
    if (g_gfl_flip == at) {
        g_gfl_flip = 0;
        mem_disarm(MEM_GF_LADDER);
    }
    __atomic_store_n(&g_gfl_busy, 0, __ATOMIC_RELEASE);
}
static void gfl_result(size_t len, int type, int32_t r)
{
    STAGE("ladder: retry of len=0x%zx type=%d -> 0x%08x", len, type, (unsigned)r);
}
