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
//  - on the way back they first leave the range (ml_leave), so no new pair uses them: between two pairs when they are no
//    longer needed, behind the closed FG gate when the game needs the memory. Then, once the GPU is done and no flip of
//    ours is left (ml_off_screen), the group is unregistered and only then the memory freed (ml_put_away). What cannot go
//    yet stays registered and ours, unused, and the io thread goes on looking.
// Every change is made under g_ml_lock. Back at x2 or 60 Hz they are kept for ML_IDLE_US, longer than it takes to try the
// settings of the menu; taking them again later costs a second, giving them back is not visible.
#define ML_BLOCKS 2                  // x2 -> x3 -> x4 in two steps, or both at once in one block
#define ML_MARGIN 0x800000u          // free DirectMemory left for the game, as beside the buffers of the start (hfr_margin)
#define ML_QUIET_US 30000000ull      // a game that asked for no DirectMemory this long needs no margin: ml_give_back is there
#define ML_STAND_US 700000ull        // the setting stands this long before memory is taken: x4 is picked by way of x3
#define ML_IDLE_US 30000000ull       // not needed this long: given back
#define ML_HOOK_US 2000000ull        // a flip hook that ran while they left the range is long through
#define ML_AGAIN_US 60000000ull      // the game took them back once: not again for this long; twice: not again this session
#define ML_NO 5                      // g_ml_no: refused for good, or busy that often
#define ML_WAITS 4                    // x 150 ms: longer than any screen stands still that will move again
#define ML_WAIT 800                  // x 0.5 ms for the lock: longer than ml_give_back or clearing new memory holds it
typedef struct { void *va; long phys; size_t sz; int n, idx, slot; int32_t handle; } MlBlock;   // slot -1: not with VideoOut
enum { ML_STEADY,    // nothing under way: the blocks in use are registered and in the range
       ML_TAKEN,     // g_ml[g_ml_n] has memory: the thread that flips registers it
       ML_REFUSED,   // VideoOut refused it: the io thread frees it
       ML_ADDED,     // it was just registered: the io thread writes that down
       ML_LEAVE,     // not needed: the thread that flips takes all blocks out of the range
       ML_OUT };     // all blocks are out of the range, freed as soon as nothing shows them
static MlBlock g_ml[ML_BLOCKS];
static volatile int g_ml_n;          // blocks registered: g_ml[0 .. g_ml_n - 1], the newest has the lowest indices
static volatile int g_ml_step;       // ML_*
static volatile int g_ml_lock;       // the flip thread never waits for it
static volatile int g_ml_row;        // OPT_ML_* for the menu row
static volatile int32_t g_ml_rc;     // what RegisterBuffers or UnregisterBuffers returned
static uint32_t g_ml_back_at;        // dev flag mids_live: the flip at which they are given back
static int g_ml_asked;               // buffers the settings of this start asked for (safe_try_activate), 0: not started
static int g_ml_no, g_ml_backs;      // refusals of VideoOut; how often the game took the buffers back
static int g_ml_waited;              // ML_OUT: how often a request of the game waited in vain (ML_WAITS: the next ones only look)
static int g_ml_f0_have;             // g_ml_f0: the flip queue when they had left the range
static VoFlipStatus g_ml_f0;
static uint64_t g_ml_back_t, g_ml_look_t;   // when the game took them back; ML_OUT: not looked at before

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
    if (!g_canvas_mode || !g_cfg.framegen || g_fg_off || g_ov_only || (ohz < 100 && !free60_want())) return 0;
    if (ohz < 100) return 2;   // FREE60: a generated frame may be on screen while the next one is made
    if (fm == FG_MULT_AUTO && __atomic_load_n(&g_slotplan, __ATOMIC_RELAXED) && g_cfg.fps_lock != 20) return 3;
    if (cv_gov_nm_cap) return 0;
    if (fm == FG_MULT_AUTO) fm = (int)__atomic_load_n(&g_am_most, __ATOMIC_RELAXED);
    if (ohz >= 120 && fm == 4) return 3;
    return fm == 3 || fm == 4 || (ohz < 120 && player_lock() == 30 && !g_auto_route) ? 2 : 0;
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
    g_ml_frees++;
}

static size_t ml_bytes(void)
{
    size_t s = 0;
    for (int i = 0; i < ML_BLOCKS; i++) if (g_ml[i].va) s += g_ml[i].sz;
    return s;
}

// From here on no new pair uses the added buffers: the tables are those of the start again. At the top of a flip hook, or
// behind the closed gate, or when ours were dropped altogether.
static void ml_leave(uint64_t look_t)
{
    int n = g_ml_add;
    const MlBlock *b = &g_ml[g_ml_n - 1];
    if (g_mbuf_state == 1 && g_mbase == b->idx) {
        g_nmid -= n;   // first: that many from the old base are still registered
        __atomic_store_n(&g_mbase, g_mbase + n, __ATOMIC_RELEASE);
        for (int i = 0; i < n; i++) g_buf[b->idx + i] = 0;
    }
    if (g_ext_nm > n && g_ext_va[0] == b->va) {
        g_ext_nm -= n;
        for (int i = 0; i < g_ext_nm; i++) g_ext_va[i] = g_ext_va[i + n];
    }
    g_ml_add = 0;
    g_ml_f0_have = g_ml_waited = 0;
    g_ml_look_t = look_t;
    __atomic_store_n(&g_ml_step, ML_OUT, __ATOMIC_RELEASE);
}

// The thread that flips, at the top of its hook: VideoOut gets the new group, then every table is switched at once.
static void ml_flip(int32_t handle)
{
    int step = __atomic_load_n(&g_ml_step, __ATOMIC_ACQUIRE);
    if ((step != ML_TAKEN && step != ML_LEAVE) || handle != g_handle || g_mbuf_state != 1 ||
        __atomic_load_n(&g_mem_hibernating, __ATOMIC_ACQUIRE) || !ml_lock(1)) return;
    if (g_ml_step == ML_LEAVE) {
        ml_leave(sceKernelGetProcessTime() + ML_HOOK_US);
    } else if (g_ml_step == ML_TAKEN) {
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
            __atomic_store_n(&g_nmid, g_nmid + b->n, __ATOMIC_RELEASE);
            g_ml_n++;
        } else g_ml_no += (uint32_t)r == 0x80290009u ? 1 : ML_NO;   // busy: asked again
        __atomic_store_n(&g_ml_step, r >= 0 ? ML_ADDED : ML_REFUSED, __ATOMIC_RELEASE);
    }
    ml_unlock();
}

// One look, in ML_OUT: the GPU is done, the flips that were queued at the first look are through and VideoOut shows none of
// the added buffers.
static int ml_off_screen(void)
{
    VoFlipStatus fs;
    if (!fg_gpu_done() || canvas_release_blocked()) return 0;
    if (g_ml[0].slot < 0) return 1;   // the game closed VideoOut
    if (read_flip_status(g_ml[0].handle, &fs) != 0) return 0;
    if (!g_ml_f0_have) { g_ml_f0 = fs; g_ml_f0_have = 1; }
    int64_t queued = (int64_t)g_ml_f0.flipPendingNum + g_ml_f0.gcQueueNum;
    return ((fs.flipPendingNum <= 0 && fs.gcQueueNum <= 0) || (int64_t)(fs.count - g_ml_f0.count) > queued) &&
           !(fs.currentBuffer >= g_ml[g_ml_n - 1].idx && fs.currentBuffer < g_ml[0].idx + g_ml[0].n);
}

// ML_OUT: frees the blocks, the newest first, when nothing shows them and VideoOut lets them go. 1: all are gone.
static int ml_put_away(int tries)
{
    for (;;) {
        while (ml_off_screen()) {
            MlBlock *b = &g_ml[g_ml_n - 1];
            if (b->slot >= 0 && (g_ml_rc = sceVideoOutUnregisterBuffers(b->handle, b->slot)) != 0) break;
            g_ml_n--;
            g_scan_lin_add[g_ml_n][0] = g_scan_lin_add[g_ml_n][1] = 0;
            ml_free(b);
            if (!g_ml_n) { g_ml_step = ML_STEADY; return 1; }
        }
        if (--tries <= 0) return 0;
        sceKernelUsleep(500);
    }
}

// The game needs the memory, the indices or the slots now: everything goes back. Under the lock, any thread; waits 150 ms at
// most for the screen (a pair at 15 fps is 67 ms). FG stays gated afterwards and comes back as after every hibernation
// (try_recover_hibernated_work_at), with the buffers of the start.
static void ml_give_back(const char *why)
{
    int had = g_ml_n, took = 0;
    if (g_ml_step == ML_TAKEN || g_ml_step == ML_REFUSED) {   // never registered: nobody has seen it
        ml_free(&g_ml[g_ml_n]);
        g_ml_step = ML_STEADY;
        took = 1;
    }
    if (had && g_ml_step == ML_OUT && g_ml_waited >= ML_WAITS) {
        ml_put_away(1);
    } else if (had && valve_gate_submits()) {   // ml_put_away waits for the GPU itself, and io goes on when it is stuck
        if (g_ml_step != ML_OUT) { ml_leave(0); took = 1; }
        if (!ml_put_away(300)) g_ml_waited++;
    }
    if (took) { g_ml_backs++; g_ml_back_t = sceKernelGetProcessTime(); }
    else if (had == g_ml_n) return;
    STAGE("MIDS LIVE: %s -> %d of %d added block(s) given back (unregister 0x%08x), %d generated-frame buffer(s) from index %d, "
          "free 0x%zx", why, had - g_ml_n, had, (unsigned)g_ml_rc, g_nmid, g_mbase, dm_avail(0x200000u));
}
static void ml_make_room(const char *why)
{
    if (!ml_lock(ML_WAIT)) return;
    ml_give_back(why);
    ml_unlock();
}

// Could a refused request fit once the added blocks are back? At most: a block has a free piece on either side, and the
// steps of the valve behind this one add the canvas pool and FlexibleMemory (arena shave).
static int ml_helps(long s, long e, size_t len, size_t align)
{
    size_t bytes = 0, flex = 0;
    int pieces = 1;
    if (align && !(align & (align - 1u))) s = (long)(((size_t)s + align - 1u) & ~(align - 1u));
    if (e <= s || (size_t)(e - s) < len) return 0;
    for (int i = 0; i < ML_BLOCKS; i++)
        if (g_ml[i].va && g_ml[i].phys < e && g_ml[i].phys + (long)g_ml[i].sz > s) { bytes += g_ml[i].sz; pieces++; }
    if (pieces == 1) return 0;
    if (g_pre_work && g_pre_work_phys >= 0) { bytes += g_pre_work_sz; pieces++; }
    ((int32_t (*)(size_t *))(void *)sceKernelAvailableFlexibleMemorySize)(&flex);
    return (size_t)pieces * dm_avail_range(s, e, 0x4000u, NULL) + bytes + flex >= len;
}

#ifndef SHP_GIVE_BACK
#define SHP_GIVE_BACK(s, e, len) 0   // a host harness without upscale.h
#endif
// The kernel refused a DirectMemory request of the game. 1: ask it again, memory of ours was freed since *seen (g_ml_frees
// before the request), here or for another thread of the game that ran short at the same time.
static int ml_game_short(uint32_t *seen, long s, long e, size_t len, size_t align)
{
    if (SHP_GIVE_BACK(s, e, len)) return 1;   // the sharper picture goes before the generated frames
    int mine = ml_lock(ML_WAIT);
    if (mine && ml_helps(s, e, len, align)) ml_give_back("the game needs memory");
    uint32_t n = __atomic_load_n(&g_ml_frees, __ATOMIC_ACQUIRE);
    int freed = n != *seen;
    *seen = n;
    if (mine) ml_unlock();
    return freed;
}

// The game registers its buffers again: the added ones go first when they are in its way or would keep an old format.
static void ml_game_registers(int first, int num, const VoAttr *attr)
{
    int n = g_ml_n;
    if (n && (first + num > g_ml[n - 1].idx || (attr && attr->format != g_ext_attr.format)))
        ml_make_room("the game registers its buffers");
}

// The game closed VideoOut: its groups are gone, and their numbers may soon be those of other groups.
static void ml_closed(int32_t handle)
{
    if (!g_ml_n || g_ml[0].handle != handle || !ml_lock(ML_WAIT)) return;
    for (int i = 0; i < g_ml_n; i++) g_ml[i].slot = -1;
    ml_give_back("VideoOut was closed");
    ml_unlock();
}

// How much of a range the game releases lies in front of the first added block in it: the rest is not the game's.
#ifndef UPS_NOT_OURS
#define UPS_NOT_OURS(start, len) (len)   // a host harness without upscale.h
#endif
static size_t ml_not_ours(long start, size_t len)
{
    len = UPS_NOT_OURS(start, len);
    for (int i = 0; i < ML_BLOCKS; i++)
        if (g_ml[i].va && start < g_ml[i].phys + (long)g_ml[i].sz && start + (long)len > g_ml[i].phys)
            len = g_ml[i].phys > start ? (size_t)(g_ml[i].phys - start) : 0u;
    return len;
}

// One look at the settings and the memory, under the lock. quiet: the game asked for no DirectMemory for a while.
// Returns the time until the next look.
#ifndef SPARE_USED   /* host harnesses without spare.h */
#define SPARE_USED() 0
#endif
// spare.h gives its picture back and takes it again as the first and only buffer of the slot: no more are added to it.
static uint32_t ml_step_io(uint32_t flips, uint64_t now, int quiet)
{
    static int told, want_was;
    static uint64_t want_t;
    if (g_ml_step == ML_ADDED) {
        STAGE("MIDS LIVE: registered as slot %d at flip %u: %d generated-frame buffer(s) from index %d, 0x%zx bytes added, free 0x%zx",
              (int)g_ml_rc, flips, g_nmid, g_mbase, ml_bytes(), dm_avail(0x200000u));
        g_ml_step = ML_STEADY;
    } else if (g_ml_step == ML_REFUSED) {
        STAGE("MIDS LIVE: VideoOut refused the buffers (0x%08x) at flip %u: memory freed, %d generated-frame buffer(s) stay",
              (unsigned)g_ml_rc, flips, g_nmid);
        ml_free(&g_ml[g_ml_n]);
        g_ml_step = ML_STEADY;
        g_ml_row = g_ml_no >= ML_NO ? OPT_ML_RESTART : OPT_ML_WAIT;
        return 2000000u;
    } else if (g_ml_step == ML_OUT && now >= g_ml_look_t && ml_put_away(1)) {
        STAGE("MIDS LIVE: all added blocks freed at flip %u, %d generated-frame buffer(s), free 0x%zx", flips, g_nmid, dm_avail(0x200000u));
    }
    int want = ml_want(), more = want - g_nmid;
    if (want != want_was) { want_was = want; want_t = now; }
    if (g_ml_n && g_ml_step == ML_STEADY) {
        if (g_mbuf_state != 1) ml_leave(now + ML_HOOK_US);   // ours were dropped altogether
        else if (want <= g_nmid - g_ml_add && now - want_t >= ML_IDLE_US) g_ml_step = ML_LEAVE;
    }
    if (more <= 0 || !g_safe_active || g_mbuf_state != 1 || g_gpu_state != 1 || !g_ext_one || g_mid1080 || flips < g_ml_at) {
        g_ml_row = OPT_ML_NONE; told = 0;
        return 100000u;
    }
    // slot -1: ours are in the game's own group, only a start can add to it; fewer mids than buffers: present copy
    // a start that was made for as many already: the next one gets no more
    if (g_ml_no >= ML_NO || g_ext_attr_slot < 0 || g_ext_nm != g_nmid || SPARE_USED()) { g_ml_row = g_ml_asked >= want ? OPT_ML_NONE : OPT_ML_RESTART; return 100000u; }
    if (g_ml_backs > 1 || (g_ml_backs && now - g_ml_back_t < ML_AGAIN_US)) { g_ml_row = OPT_ML_GAME; return 100000u; }
    if (g_ml_step != ML_STEADY || __atomic_load_n(&g_mem_hibernating, __ATOMIC_ACQUIRE) || now - want_t < ML_STAND_US) {
        g_ml_row = OPT_ML_WAIT;
        return 100000u;
    }
    if (g_ml_n >= ML_BLOCKS) { g_ml_row = OPT_ML_RESTART; return 100000u; }
    if (g_mlr_sz && g_ext_one) {   // X3 RESERVE: taken before the game came, cleared then
        const int have = (int)(g_mlr_sz / g_ext_one), n = more < have ? more : have;
        const size_t sz = n >= 1 && ml_idx_free(n) ? __atomic_exchange_n(&g_mlr_sz, 0u, __ATOMIC_ACQ_REL) : 0u;
        if (sz) {
            const MlBlock r = { g_mlr_va, g_mlr_phys, sz, n, 0, -1, -1 };
            STAGE("MIDS LIVE: %d generated-frame buffer(s) wanted at flip %u, %d there: %d from the X3 reserve of 0x%zx", want, flips, g_nmid, n, sz);
            g_ml_row = OPT_ML_WAIT;
            g_ml[g_ml_n] = r;
            __atomic_store_n(&g_ml_step, ML_TAKEN, __ATOMIC_RELEASE);
            return 100000u;
        }
    }
    size_t avail = dm_avail(0x200000u), margin = quiet ? 0u : ML_MARGIN, need = 0;
    int least = g_cfg.fg_mult == FG_MULT_AUTO && __atomic_load_n(&g_slotplan, __ATOMIC_RELAXED) ? more : 1;   // the slot planner runs with all three or not at all
    for (; more >= least; more--) {
        need = (g_ext_one * (size_t)more + 0x1FFFFFu) & ~(size_t)0x1FFFFFu;
        if (more <= ML_BLOCKS && ml_idx_free(more) && avail >= need + margin) break;
    }
    MlBlock b = { NULL, 0, need, more, 0, -1, -1 };
    if (more >= least) {
        // A scan-out is DirectMemory only. Not from 0: only the whole pool falls back to FlexibleMemory, and g_dm_no_flex, which
        // forbids that, is one flag for all threads.
        b.va = alloc_dm_range(0x200000L, (long)sceKernelGetDirectMemorySize(), need, 0x200000u, 3 /*WC_GARLIC*/, &b.phys);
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
    __atomic_store_n(&g_ml_step, ML_TAKEN, __ATOMIC_RELEASE);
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
    if (!g_ml_asked && g_safe_active) g_ml_asked = g_cfg.target_hz >= 120 || g_cfg.fg_mult == 4 ? 3 : g_cfg.target_hz >= 100 || g_cfg.fg_mult == 3 ? 2 : 1;
    if (g_ml_back_at && flips >= g_ml_back_at) { g_ml_back_at = 0; ml_make_room("dev flag"); }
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
