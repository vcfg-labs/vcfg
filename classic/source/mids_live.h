// MIDS LIVE: more generated-frame buffers while the game runs. safe_try_activate takes as many as the settings of that
// moment need (60 Hz, x2: one). When the player then picks 120 Hz and x3 or x4, the missing ones are taken here instead
// of at the next start. Included by main.c after fg_eff_mult_now.
//
// A buffer never moves and is never freed while VideoOut may show it:
//  - the buffers of the start keep their index and address. New ones get the indices right below (g_mbase - n ..
//    g_mbase - 1), a VideoOut group and a DirectMemory block of their own, so g_mbase .. g_nbuf - 1 stays one range and
//    only grows over buffers that no flip and no command buffer has used yet.
//  - the io thread takes and clears the memory (ml_step_io). The thread that flips registers it and switches at the top
//    of a flip hook (ml_flip): all flips of a pair leave in one hook call, so this is always between two pairs.
//  - given back (ml_give_back: the game's own allocation fails, or it registers over them) in this order: FG gated and
//    its submitter out, GPU done, no flip of ours left, the group unregistered, the range shrunk, only then the memory
//    freed. What VideoOut refuses to drop stays ours and registered.
// Back at x2 or 60 Hz they are kept: the ring just uses more buffers than it needs, as after a start at 120 Hz.
#define ML_BLOCKS 2                  // x2 -> x3 -> x4 in two steps, or both at once in one block
#define ML_MARGIN 0x800000u          // free DirectMemory left for the game, as beside the buffers of the start (hfr_margin)
#define ML_QUIET_US 30000000ull      // a game that asked for no DirectMemory this long needs no margin: ml_give_back is there
#define ML_STAND_US 700000ull        // the setting stands this long before memory is taken: x4 is picked by way of x3
#define ML_AGAIN_US 60000000ull      // given back once: not again for this long; given back twice: not again this session
typedef struct { void *va; long phys; size_t sz; int n, idx, slot; int32_t handle; } MlBlock;
static MlBlock g_ml[ML_BLOCKS];
static volatile int g_ml_n;          // blocks in use: g_ml[0 .. g_ml_n - 1], the newest has the lowest indices
static volatile int g_ml_step;       // g_ml[g_ml_n]: 0 nothing, 1 memory there, 2 VideoOut refused it; 3: the newest block was just switched on
static volatile int g_ml_lock;       // held over every change of the blocks; the flip thread never waits for it
static volatile int g_ml_row;        // OPT_ML_* for the menu row
static volatile int32_t g_ml_rc;     // what RegisterBuffers returned
static uint32_t g_ml_back_at;        // dev flag mids_live: the flip at which they are given back
static int g_ml_no, g_ml_backs;      // refused for this session; times given back to the game
static uint64_t g_ml_back_t, g_ml_retry_t;

static int ml_lock(int tries)
{
    while (__atomic_exchange_n(&g_ml_lock, 1, __ATOMIC_ACQUIRE)) {
        if (--tries <= 0) return 0;
        sceKernelUsleep(500);
    }
    return 1;
}
static void ml_unlock(void) { __atomic_store_n(&g_ml_lock, 0, __ATOMIC_RELEASE); }

// Buffers the settings need right now, by the rules of fg_eff_mult_now and slotplan_on; 0: x2 is all they ask for.
static int ml_want(void)
{
    int ohz = __atomic_load_n(&g_out_hz, __ATOMIC_RELAXED), fm = g_cfg.fg_mult;
    if (!g_canvas_mode || !g_cfg.framegen || g_fg_off || g_ov_only || g_cfg.fps_lock == 20 || ohz < 100) return 0;
    if (fm == FG_MULT_AUTO && __atomic_load_n(&g_slotplan, __ATOMIC_RELAXED)) return 3;
    if (__atomic_load_n(&g_hfr_60_regime, __ATOMIC_RELAXED) || cv_gov_nm_cap) return 0;
    if (ohz >= 120 && fm == 4) return 3;
    return fm == 3 || fm == 4 || (ohz < 120 && g_cfg.fps_lock == 30 && !g_auto_route) ? 2 : 0;
}

// The first index the game does not use; ours must stay above it.
static int ml_low(void)
{
    return g_game_idx_hi > g_ngame ? g_game_idx_hi : g_ngame;
}
static int ml_idx_free(int n)
{
    if (n < 1 || g_mbase - n < ml_low() || g_ext_nm + n > 8) return 0;
    for (int i = 1; i <= n; i++)
        if (g_buf[g_mbase - i]) return 0;
    return 1;
}

static void ml_free(MlBlock *b)
{
    own_alloc_inc();
    free_dm_block(&b->va, &b->phys, &b->sz, "generated-frame buffers");
    own_alloc_dec();
    b->n = 0;
}

static size_t ml_bytes(void)
{
    size_t s = 0;
    for (int i = 0; i < ML_BLOCKS; i++) if (g_ml[i].va) s += g_ml[i].sz;
    return s;
}

// The thread that flips, at the top of its hook: VideoOut gets the new group, then every table is switched at once.
static void ml_flip(int32_t handle)
{
    if (__atomic_load_n(&g_ml_step, __ATOMIC_ACQUIRE) != 1) return;
    if (handle != g_handle || g_mbuf_state != 1 || __atomic_load_n(&g_mem_hibernating, __ATOMIC_ACQUIRE) || !ml_lock(1)) return;
    if (g_ml_step == 1) {
        MlBlock *b = &g_ml[g_ml_n];
        void *va[ML_BLOCKS] = { b->va, (uint8_t *)b->va + g_ext_one };
        int base = g_mbase - b->n;
        int32_t r = HOOK_CONTINUE(sceVideoOutRegisterBuffers, int32_t (*)(int32_t, int32_t, void *const *, int32_t, const VoAttr *),
                                  handle, base, va, b->n, &g_ext_attr);   // refuses an index the game took meanwhile
        g_ml_rc = r;
        if (r >= 0) {
            b->handle = handle; b->slot = r; b->idx = base;
            if (g_scan_lin) {
                g_scan_lin_add[g_ml_n][0] = (uint64_t)(uintptr_t)b->va;
                g_scan_lin_add[g_ml_n][1] = (uint64_t)(uintptr_t)b->va + (uint64_t)b->n * g_ext_one;
            }
            for (int i = g_ext_nm - 1; i >= 0; i--) g_ext_va[i + b->n] = g_ext_va[i];
            for (int i = 0; i < b->n; i++) { g_ext_va[i] = va[i]; g_buf[base + i] = (uint64_t)(uintptr_t)va[i]; }
            g_ext_nm += b->n;
            g_ml_add += b->n;
            g_mbase = base;
            g_nmid += b->n;
            g_ml_n++;
        } else g_ml_no = 1;
        __atomic_store_n(&g_ml_step, r >= 0 ? 3 : 2, __ATOMIC_RELEASE);
    }
    ml_unlock();
}

// Our generated frames are off the screen: the GPU is done, the flips that were queued when we came are through and
// VideoOut shows none of the added buffers. Bounded: 150 ms (a pair at 15 fps is 67 ms).
static int ml_off_screen(void)
{
    VoFlipStatus fs, f0;
    int have = 0;
    for (int i = 0; i < 300; i++) {
        volatile uint32_t *done = (volatile uint32_t *)__atomic_load_n(&g_done, __ATOMIC_ACQUIRE);
        if ((!done || *done == __atomic_load_n(&g_last_seq, __ATOMIC_ACQUIRE)) && !canvas_release_blocked() &&
            read_flip_status(g_ml[0].handle, &fs) == 0) {
            if (!have) { f0 = fs; have = 1; }
            int64_t queued = (int64_t)f0.flipPendingNum + f0.gcQueueNum;
            if (((fs.flipPendingNum <= 0 && fs.gcQueueNum <= 0) || (int64_t)(fs.count - f0.count) > queued) &&
                !(fs.currentBuffer >= g_ml[g_ml_n - 1].idx && fs.currentBuffer < g_ml[0].idx + g_ml[0].n)) return 1;
        }
        sceKernelUsleep(500);
    }
    return 0;
}

// Gives every added buffer back. Any thread but the plugin's own allocations. Returns 1 when memory was freed (the caller
// tries its allocation again), 0 when there is nothing or it could not be done now. FG stays gated afterwards and comes
// back as after every hibernation (try_recover_hibernated_work_at), with the buffers of the start.
static int ml_give_back(const char *why)
{
    uint64_t now = sceKernelGetProcessTime();
    if ((!g_ml_n && !g_ml_step) || now < g_ml_retry_t || !ml_lock(200)) return 0;   // 100 ms: the io thread clears new memory
    int freed = 0, left = g_ml_n;
    if (g_ml_step == 1 || g_ml_step == 2) {   // taken but never registered: nobody has seen it
        ml_free(&g_ml[g_ml_n]);
        g_ml_step = 0;
        freed = 1;
    } else if (g_ml_n) {
        int32_t ur = -1;
        int off = valve_hibernate_and_drain_gpu() && ml_off_screen();
        while (off && g_ml_n) {
            MlBlock *b = &g_ml[g_ml_n - 1];
            for (int i = 0; i < 4; i++) {
                ur = sceVideoOutUnregisterBuffers(b->handle, b->slot);
                if (ur == 0 || ((uint32_t)ur != 0x80290009u && (uint32_t)ur != 0x80290010u)) break;
                sceKernelUsleep(2000);
            }
            if (ur != 0) break;
            if (g_mbuf_state == 1 && g_mbase == b->idx) {   // else ours were dropped altogether meanwhile
                g_nmid -= b->n;
                g_mbase += b->n;
                g_ext_nm -= b->n;
                for (int i = 0; i < g_ext_nm; i++) g_ext_va[i] = g_ext_va[i + b->n];
                for (int i = 0; i < b->n; i++) g_buf[b->idx + i] = 0;
            }
            g_ml_add -= b->n;
            g_ml_n--;
            g_scan_lin_add[g_ml_n][0] = g_scan_lin_add[g_ml_n][1] = 0;
            ml_free(b);
            freed = 1;
        }
        if (g_ml_n) g_ml_retry_t = now + 1000000u;   // a storm of failing allocations must not wait each time
        STAGE("MIDS LIVE: %s -> %d of %d added block(s) given back (off screen %d, unregister 0x%08x), %d generated-frame "
              "buffer(s) from index %d, free 0x%zx", why, left - g_ml_n, left, off, (unsigned)ur, g_nmid, g_mbase, dm_avail(0x200000u));
    }
    if (freed) { g_ml_backs++; g_ml_back_t = now; }
    ml_unlock();
    return freed;
}

// The game registers its buffers again: the added ones go first when they are in its way or would keep an old format.
static void ml_game_registers(int first, int num, const VoAttr *attr)
{
    if (first + num > g_mbase || (first > 0 && attr && attr->format != g_ext_attr.format)) ml_give_back("the game registers its buffers");
}

// One look at the settings and the memory, under the lock. quiet: the game asked for no DirectMemory for a while.
// Returns the time until the next look.
static uint32_t ml_step_io(uint32_t flips, uint64_t now, int quiet)
{
    static int told, want_was;
    static uint64_t want_t;
    if (g_ml_step == 3) {
        STAGE("MIDS LIVE: registered as slot %d at flip %u: %d generated-frame buffer(s) from index %d, 0x%zx bytes added, free 0x%zx",
              (int)g_ml_rc, flips, g_nmid, g_mbase, ml_bytes(), dm_avail(0x200000u));
        g_ml_step = 0;
    } else if (g_ml_step == 2) {
        STAGE("MIDS LIVE: VideoOut refused the buffers (0x%08x) at flip %u: memory freed, %d generated-frame buffer(s) stay",
              (unsigned)g_ml_rc, flips, g_nmid);
        ml_free(&g_ml[g_ml_n]);
        g_ml_step = 0;
    }
    int want = ml_want(), more = want - g_nmid;
    if (want != want_was) { want_was = want; want_t = now; }
    if (more <= 0 || !g_safe_active || g_mbuf_state != 1 || g_gpu_state != 1 || !g_ext_one || g_mid1080 || flips < g_ml_at) {
        g_ml_row = OPT_ML_NONE; told = 0;
        return 100000u;
    }
    if (g_ml_step || __atomic_load_n(&g_mem_hibernating, __ATOMIC_ACQUIRE)) return 100000u;
    // slot -1: ours are in the game's own group, only a start can add to it; fewer mids than buffers: present copy
    if (g_ml_no || g_ext_attr_slot < 0 || g_ext_nm != g_nmid || g_ml_n >= ML_BLOCKS) {
        g_ml_row = OPT_ML_RESTART;
        return 100000u;
    }
    if (g_ml_backs > 1 || (g_ml_backs && now - g_ml_back_t < ML_AGAIN_US)) { g_ml_row = OPT_ML_GAME; return 100000u; }
    if (now - want_t < ML_STAND_US) { g_ml_row = OPT_ML_WAIT; return 100000u; }
    size_t avail = dm_avail(0x200000u), margin = quiet ? 0u : ML_MARGIN, need = 0;
    int least = g_cfg.fg_mult == FG_MULT_AUTO ? more : 1;   // Auto runs with all three or not at all
    for (; more >= least; more--) {
        need = (g_ext_one * (size_t)more + 0x1FFFFFu) & ~(size_t)0x1FFFFFu;
        if (more <= ML_BLOCKS && ml_idx_free(more) && avail >= need + margin) break;
    }
    MlBlock b = { NULL, 0, need, more, 0, -1, -1 };
    if (more >= least) {
        g_dm_no_flex = 1;   // a scan-out is DirectMemory only
        b.va = alloc_dm_range(0, (long)sceKernelGetDirectMemorySize(), need, 0x200000u, 3 /*WC_GARLIC*/, &b.phys);
        g_dm_no_flex = 0;
        if (b.va && b.phys < 0) ml_free(&b);   // the flip thread cleared g_dm_no_flex in between
    }
    if (told != want * 16 + more) {
        told = want * 16 + more;
        STAGE("MIDS LIVE: %d generated-frame buffer(s) wanted at flip %u, %d there: %s (%d x 0x%zx, largest free 0x%zx, margin 0x%zx)",
              want, flips, g_nmid, b.va ? "memory taken" : "no memory for more", b.n, g_ext_one, avail, margin);
    }
    if (!b.va) {   // need: that of the fewest buffers worth taking; without the margin they would fit, so only wait
        g_ml_row = !quiet && avail >= need ? OPT_ML_WAIT : OPT_ML_NOMEM;
        return 2000000u;
    }
    g_ml_row = OPT_ML_WAIT;
    g_ml[g_ml_n] = b;
    __atomic_store_n(&g_ml_step, 1, __ATOMIC_RELEASE);
    return 100000u;
}
static void ml_io_tick(uint64_t now)
{
    static uint64_t next, quiet_t;
    static uint32_t asked;
    if (now < next) return;
    next = now + 100000u;
    uint32_t flips = g_flips + g_vo_submit_flips;
    uint32_t a = __atomic_load_n(&g_dbg_allocs, __ATOMIC_RELAXED) + __atomic_load_n(&g_dbg_releases, __ATOMIC_RELAXED);
    if (a != asked || !quiet_t) { asked = a; quiet_t = now; }
    if (g_ml_back_at && flips >= g_ml_back_at) { g_ml_back_at = 0; ml_give_back("dev flag"); }
    if (!ml_lock(1)) return;
    next = now + ml_step_io(flips, now, now - quiet_t >= ML_QUIET_US);
    ml_unlock();
}

#if VCFG_DEV_REMOTE
// LOG_DIR/mids_live "<flip> [<flip>]" (dev builds): the start takes one buffer whatever the settings ask for, the growth
// is asked for at the first flip and given back at the second (0 or absent: never). For runs without a menu.
static void ml_flag_read(void)
{
    char w[32];
    int fd = sceKernelOpen(LOG_DIR "/mids_live", 0, 0);
    if (fd < 0) return;
    long n = (long)sceKernelRead(fd, w, sizeof(w) - 1u);
    sceKernelClose(fd);
    w[n > 0 ? n : 0] = 0;
    char *p = w;
    g_ml_at = (uint32_t)strtoul(p, &p, 10);
    g_ml_back_at = (uint32_t)strtoul(p, &p, 10);
    STAGE("mids_live: one generated-frame buffer at the start, more at flip %u, given back at flip %u", g_ml_at, g_ml_back_at);
}
#endif
