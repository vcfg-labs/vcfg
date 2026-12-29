// spare (flag LOG_DIR/spare: 0 = off, default on in a beta build): a classic start for which no scan-out of our own fits takes
// physical memory that the title has allocated and has not mapped. Titles with their own heap allocate the whole DirectMemory
// pool at boot and map pieces of it later. CUSA08308 on a Pro: 5757 of 5758 MB allocated, 2041 MB mapped at frame 120 and
// 2490 MB ever mapped at frame 1800 (measured 2026-12-28), so a picture of 32 MB fits and no launch before this one is needed.
//  * We only add a mapping. The physical memory stays the title's and is never released by us (g_np_mem, as for a picture in the pool).
//  * The piece lies in the largest unmapped run, away from the side the title's heap grows from.
//  * That the title never comes there cannot be proven. Every Map, BatchMap and Release of the title is compared with it: within
//    SP_ZONE generation stops before its next submit, and at the next flip our picture is unregistered and unmapped. The kernel
//    refuses a second mapping of the same memory (0x80020010), and CUSA08308 crashes on that (measured 2026-12-28), so a call on
//    the piece itself waits until it is unmapped, SP_GPU_US at most.
//  * g_mbuf_state stays 1 meanwhile (as with FG off): only mbufs_ready says no.
//  * Generation comes back at the same address and index, checked against a new walk. On other physical memory if a large enough
//    unmapped run is elsewhere (1 s after the last call near the piece, later after each further stop), else on the same piece once
//    the title has left it (5 s, later after each further stop). CUSA08308 fills the run up to 0x160200000 in a load and then gives
//    2 GB back, and after 28 minutes in one scene it stays on the piece (measured).
//  * What the title has released is not its own any more: the walk leaves it out.
//  * Stops and returns also go to probe.log: the boot log ends after BOOT_STAGE_MAX lines.
//  * A title with a kernel memory pool is refused: the pool owns memory that no mapping shows.
// Host-tested: tools/tests/test_spare.py.
/* spare core */
#define SP_GRID 0x200000ull
#define SP_BITS 4096u                 // 8 GB
#define SP_ZONE 0x1000000ull          // generation stops when the title maps this close
#define SP_GAP SP_ZONE                // kept free at the far end of the run
#define SP_ROOM 0x18000000ull         // a run must have this much more than the picture
#define SP_ROOM_BACK 0x4000000ull     // the same for a new place after a stop
#define SP_DRAIN_US 100000ull         // our last frame is off the display
#define SP_GPU_US 400000ull           // a call of the title on the piece is held up this long at most
#define SP_SETUP_US 2000000ull        // the same while a set-up is running
#define SP_QUIET_US 100000ull         // a new place waits this long for the title's calls that are under way
#define SP_TRIES 8u                   // attempts to map the picture again in one stop
#define SP_MOVE_US 1000000ull         // times the number of stops (at most 12): from the last call near the piece to another place
#define SP_BACK_US 5000000ull         // times the number of stops (at most 12): from the last call near the piece to the way back
typedef struct { uint8_t own[SP_BITS / 8], used[SP_BITS / 8]; } SpMap;
static int sp_bit(const uint8_t *b, uint64_t i) { return b[i >> 3] >> (i & 7u) & 1; }
static void sp_set(uint8_t *b, uint64_t s, uint64_t e)   // granules [s, e)
{
    for (uint64_t i = s; i < e && i < SP_BITS; i++) b[i >> 3] |= (uint8_t)(1u << (i & 7u));
}
static void sp_own(SpMap *m, uint64_t s, uint64_t e) { sp_set(m->own, (s + SP_GRID - 1u) / SP_GRID, e / SP_GRID); }     // whole granules only
static void sp_used(SpMap *m, uint64_t s, uint64_t e) { if (e > s) sp_set(m->used, s / SP_GRID, (e + SP_GRID - 1u) / SP_GRID); }
// The same in the units of spare_swap.h. One granule less than SP_BITS: a unit + 1 has 16 bits there.
#ifndef SW_UNIT
#define SW_UNIT 0x20000ull
#endif
#define SW_WALK_MAX 65536u            // regions of the address space that a walk reads: the swap makes more of them
#define SW_UNITS ((uint32_t)((SP_BITS - (SW_UNIT < SP_GRID)) * (SP_GRID / SW_UNIT)))
typedef struct { uint8_t own[SW_UNITS / 8], used[SW_UNITS / 8]; } SwMap;
static void sw_set(uint8_t *b, uint64_t s, uint64_t e)   // units [s, e)
{
    for (uint64_t i = s; i < e && i < SW_UNITS; i++) b[i >> 3] |= (uint8_t)(1u << (i & 7u));
}
static int sp_near(uint64_t at, uint64_t len, uint64_t s, uint64_t n, uint64_t zone)   // does [s, s + n) come within zone of the piece?
{
    return n && s < at + len + zone && at < s + n + zone;
}
// The place for need bytes in a run with room bytes more, 0 = none. run: the largest unmapped run.
static uint64_t sp_pick(const SpMap *m, uint64_t need, uint64_t room, uint64_t run[2])
{
    uint64_t s = 0, bs = 0, be = 0;
    for (uint64_t i = 0; i <= SP_BITS; i++) {
        if (i < SP_BITS && sp_bit(m->own, i) && !sp_bit(m->used, i)) continue;
        if (i - s > be - bs) { bs = s; be = i; }
        s = i + 1u;
    }
    run[0] = bs * SP_GRID; run[1] = be * SP_GRID;
    need = (need + SP_GRID - 1u) & ~(SP_GRID - 1u);
    if (run[1] - run[0] < need + room) return 0;
    uint64_t below = 0, above = 0;   // mapped granules in the 512 MB on each side: the heap grows from the fuller one
    for (uint64_t k = 1; k <= 256u; k++) {
        if (bs >= k) below += (uint64_t)sp_bit(m->used, bs - k);
        if (be + k - 1u < SP_BITS) above += (uint64_t)sp_bit(m->used, be + k - 1u);
    }
    if (below >= 4u * above) return run[1] - SP_GAP - need;
    if (above >= 4u * below) return run[0] + SP_GAP;
    return (run[0] + (run[1] - run[0] - need) / 2u) & ~(SP_GRID - 1u);
}
/* end spare core */
static SpMap g_sp_map;
// at, len: physical; len 0 = no piece. The title's calls count near up; generation runs only while near == clear.
static struct {
    uint64_t at, len, va, hit, near_us, sent_us;   // hit: the last call near it, sent_us: our last frame that writes to it was sent
    uint64_t gave_us;                              // how long the title's call or the stop has waited for the unmapping
    uint32_t near, clear, stops, told, tries, lates, held, gone, rel, in, vain, late, theirs, out, lock;   // gone: VideoOut has refused the picture; rel: the last call was a Release; in: such a frame is being sent now, vain: a call has waited in vain; late: a call went on with our picture still mapped; theirs: so the title may have its data there by now; out: unregistered and unmapped
    int32_t rc;                                    // the last answer of UnregisterBuffers
    int type;
} g_unmapped;
static const char *spare_walk(SpMap *m, int type, int past_pool);
static uint32_t g_sw_calls[3];                 // for the log: mappings of the title of less than 2 MB, 2 MB, more
// spare_swap.h: the title gets other memory instead of the piece. Off: nothing below changes anything.
static void sw_arm(int type);
static void sw_go(void), sw_off(void);
static int sw_armed(void), sw_ready(void), sw_crashed(void), sw_held(void);
static const char *sw_walk(SpMap *m, int type, int past_pool);
static void sw_place(uint64_t at, uint64_t len), sw_hold(uint64_t at), sw_hold_end(void), sw_io(void);
#define SP_SAY(fmt, ...) do { STAGE(fmt, __VA_ARGS__); lg(fmt "\n", __VA_ARGS__); } while (0)
static int spare_free(uint64_t at, uint64_t need);
static int spare_clear(void) { return __atomic_load_n(&g_unmapped.near, __ATOMIC_SEQ_CST) == __atomic_load_n(&g_unmapped.clear, __ATOMIC_SEQ_CST); }

static void spare_lost_path(char *p, size_t n) { snprintf(p, n, LOG_DIR "/spare-%s.lost", g_title_id); }
static int spare_on(void)
{
    char p[64], t[96];
    if (!(flag_fd_text(sceKernelOpen(LOG_DIR "/spare", 0, 0), t, sizeof(t)) ? t[0] != '0' : beta_default("spare"))) return 0;
    spare_lost_path(p, sizeof(p));
    return !(flag_fd_text(sceKernelOpen(p, 0, 0), t, sizeof(t)) && mark_holds(t, VCFG_TRACE_VERSION));
}
static void sp_mark(const char *p, const char *why)   // not again in this version. Also called by the crash handler: no lock, no log
{
    char t[128];
    const int n = snprintf(t, sizeof(t), "%.60s v=%s\n", why, VCFG_TRACE_VERSION), fd = sceKernelOpen(p, 0x601, 0666);
    if (fd >= 0) { sceKernelWrite(fd, t, (size_t)n); sceKernelClose(fd); }
}
static void spare_lost(const char *why)
{
    char p[64];
    spare_lost_path(p, sizeof(p));
    sp_mark(p, why);
}

// Up while a set-up or a RegisterBuffers call of the title is running: the piece, the slot and g_ext_va belong together only afterwards,
// so nothing is given back or taken back in between, and a call of the title on the piece waits for the end.
static uint32_t g_sp_busy;
static int sp_trylock(void) { return !__atomic_exchange_n(&g_unmapped.lock, 1u, __ATOMIC_ACQUIRE); }
static void sp_lock(void) { while (!sp_trylock()) sceKernelUsleep(500); }
static void sp_unlock(void) { __atomic_store_n(&g_unmapped.lock, 0u, __ATOMIC_RELEASE); }
static void sp_unmap(uint64_t va)
{
    own_alloc_inc();
    sceKernelMunmap((void *)(uintptr_t)va, g_unmapped.len);
    own_alloc_dec();
}
// With the lock, after near went up: our picture off the display and out of the address space. 0 = not yet.
static int sp_give(void)
{
    if (__atomic_load_n(&g_sp_busy, __ATOMIC_SEQ_CST)) return 0;
    if (g_unmapped.out || !g_unmapped.va) return 1;
    if (spare_clear()) __atomic_add_fetch(&g_unmapped.near, 1u, __ATOMIC_SEQ_CST);   // the way back has overtaken the call that waits here
    if (__atomic_load_n(&g_unmapped.in, __ATOMIC_SEQ_CST)) return 0;
    const uint64_t sent = __atomic_load_n(&g_unmapped.sent_us, __ATOMIC_SEQ_CST), now = sceKernelGetProcessTime();
    if (sent && (now < sent + SP_DRAIN_US || !fg_gpu_done())) return 0;
    if (g_ext_attr_slot > 0 && (uint64_t)(uintptr_t)g_ext_va[0] == g_unmapped.va) {
        VoFlipStatus fs;
        if (read_flip_status(g_handle, &fs) == 0 && fs.currentBuffer == g_mbase) return 0;
        g_unmapped.rc = sceVideoOutUnregisterBuffers(g_handle, g_ext_attr_slot);
        if (g_unmapped.rc != 0 && g_unmapped.rc != (int32_t)0x8029000A && g_unmapped.rc != (int32_t)0x8029000B) return 0;   // no such slot, handle: the title has done it
        g_ext_attr_slot = -1;
    }
    // The title gets this memory as if nobody had written to it. The call that is about to map it waits for the lock meanwhile.
    if (!g_unmapped.theirs) memset((void *)(uintptr_t)g_unmapped.va, 0, g_unmapped.len);
    g_unmapped.theirs = 0;
    sp_unmap(g_unmapped.va);
    const uint64_t gone_at = sceKernelGetProcessTime(), from = g_unmapped.near_us;
    g_unmapped.gave_us = gone_at > from ? gone_at - from : 0;   // another call may have come in the meantime
    __atomic_store_n(&g_unmapped.vain, 0u, __ATOMIC_RELAXED);   // the next stop waits again
    __atomic_store_n(&g_unmapped.out, 1u, __ATOMIC_SEQ_CST);
    return 1;
}
// With the lock: the way back, everything as it was. 0 = not now.
static int sp_take(uint32_t near)
{
    if (g_unmapped.gone || g_mbuf_state != 1 || __atomic_load_n(&g_sp_busy, __ATOMIC_SEQ_CST)) return 0;   // the walk before took a while
    if (!g_unmapped.out) return 1;
    void *va = (void *)(uintptr_t)g_unmapped.va;
    own_alloc_inc();
    const int32_t m = sceKernelMapDirectMemory(&va, g_unmapped.len, 0x33, 0, (off_t)g_unmapped.at, SP_GRID);
    own_alloc_dec();
    if (m != 0) return 0;
    int ok = (uint64_t)(uintptr_t)va == g_unmapped.va;   // the descriptors have the old address
    for (uint64_t o = 0; ok && o < g_unmapped.len; o += SP_GRID) {
        memset((uint8_t *)va + o, 0, SP_GRID);
        ok = __atomic_load_n(&g_unmapped.near, __ATOMIC_SEQ_CST) == near;
    }
    if (ok) {
        const int32_t r = HOOK_CONTINUE(sceVideoOutRegisterBuffers, int32_t (*)(int32_t, int32_t, void *const *, int32_t, const VoAttr *),
                                        g_handle, g_mbase, g_ext_va, g_ext_nm, &g_ext_attr);
        if (r >= 0) {
            g_ext_attr_slot = r;
            __atomic_store_n(&g_unmapped.out, 0u, __ATOMIC_SEQ_CST);
            return 1;
        }
        g_unmapped.gone = 1;
        STAGE("SPARE: VideoOut does not take the picture back: 0x%08x, no generation for this session", (unsigned)r);
    }
    sp_unmap((uint64_t)(uintptr_t)va);
    return 0;
}
static void spare_busy(int on)
{
    if (!on) { __atomic_sub_fetch(&g_sp_busy, 1u, __ATOMIC_SEQ_CST); return; }
    __atomic_add_fetch(&g_sp_busy, 1u, __ATOMIC_SEQ_CST);
    sp_lock();   // one that is on its way is through
    sp_unlock();
}
static void spare_reg_end(int *on) { (void)on; spare_busy(0); }
// The title has closed VideoOut: no slot of ours any more, only the mapping.
static void spare_closed(int32_t h)
{
    if (__atomic_load_n(&g_unmapped.va, __ATOMIC_ACQUIRE) && h == g_handle) g_ext_attr_slot = -1;
}
// Start of RegisterBuffers, up to spare_reg_end. The title registers its buffers anew while ours is away: the code there would register
// an address that is not mapped.
static int spare_rereg(void)
{
    spare_busy(1);
    if (!__atomic_load_n(&g_unmapped.va, __ATOMIC_ACQUIRE)) return 1;
    sp_lock();
    if (g_unmapped.out && g_mbuf_state == 1) {
        g_unmapped.gone = 1;
        g_mbuf_state = -1; g_mid1080 = 0;
        g_buf[g_mbase] = 0;
        g_nbuf = g_mbase;
        STAGE("SPARE: the title registers its buffers while our picture is given back: no generation for this session");
    }
    sp_unlock();
    return 1;
}
// A call of the title comes near the piece (on_it: to the piece itself, then this waits until it is free).
static void sp_come(uint64_t phys, int release, int on_it)
{
    const uint64_t t0 = sceKernelGetProcessTime();
    __atomic_store_n(&g_unmapped.rel, (uint32_t)release, __ATOMIC_RELAXED);
    __atomic_store_n(&g_unmapped.near_us, t0, __ATOMIC_SEQ_CST);
    __atomic_store_n(&g_unmapped.hit, phys, __ATOMIC_SEQ_CST);
    __atomic_add_fetch(&g_unmapped.near, 1u, __ATOMIC_SEQ_CST);   // spare_flip stops, spare_find gives a piece up that is not in use yet
    if (!on_it || (!__atomic_load_n(&g_unmapped.va, __ATOMIC_SEQ_CST) && !__atomic_load_n(&g_sp_busy, __ATOMIC_SEQ_CST))) return;
    // No frame of ours starts from here on (spare_enter). So this waits once, however many calls and batch entries follow.
    for (;;) {
        sp_lock();
        const int ok = sp_give() && !sw_held();
        const int over = !ok && (__atomic_load_n(&g_unmapped.vain, __ATOMIC_RELAXED) || sceKernelGetProcessTime() >= t0 + (__atomic_load_n(&g_sp_busy, __ATOMIC_SEQ_CST) ? SP_SETUP_US : SP_GPU_US));
        if (over && !g_unmapped.out) g_unmapped.theirs = 1;   // with the lock: a flip that gives the picture back right after this does not wipe the title's data
        sp_unlock();
        if (ok) return;
        if (over) {
            __atomic_store_n(&g_unmapped.vain, 1u, __ATOMIC_RELAXED);
            __atomic_store_n(&g_unmapped.late, 1u, __ATOMIC_RELAXED);   // said by spare_io
            return;
        }
        sceKernelUsleep(2000);
    }
}
// From the title's Map / BatchMap / Release calls, before the call is made.
static void spare_game_mem(uint64_t phys, uint64_t len, int release)
{
    const uint64_t n = __atomic_load_n(&g_unmapped.len, __ATOMIC_ACQUIRE), at = __atomic_load_n(&g_unmapped.at, __ATOMIC_SEQ_CST);
    if (!n || sw_ready() || !sp_near(at, n, phys, len, SP_ZONE)) return;
    sp_come(phys, release, sp_near(at, n, phys, len, 0));
}
// A Map, BatchMap or Release call of the title, from before spare_game_mem to after the kernel's answer. A call that was compared with
// the old place, or with none, may still be on its way to the new one: sp_quiet waits for those before the walk that decides.
static uint32_t g_sp_calls;
static int spare_call(int ours)
{
    if (!ours) __atomic_add_fetch(&g_sp_calls, 1u, __ATOMIC_SEQ_CST);
    return !ours;
}
static void spare_call_end(int *on) { if (*on) __atomic_sub_fetch(&g_sp_calls, 1u, __ATOMIC_SEQ_CST); }
static int sp_quiet(void)
{
    const uint64_t t0 = sceKernelGetProcessTime();
    while (__atomic_load_n(&g_sp_calls, __ATOMIC_SEQ_CST)) {
        if (sceKernelGetProcessTime() >= t0 + SP_QUIET_US) return 0;
        sceKernelUsleep(200);
    }
    return 1;
}
static int spare_used(void) { return __atomic_load_n(&g_unmapped.va, __ATOMIC_ACQUIRE) != 0; }   // mids_live.h
static int spare_crashed(void)   // the crash handler: our picture lay in the title's memory, or a call of the title came too late for it
{
    if (sw_crashed()) return 1;
    if (!spare_used() && !g_unmapped.late && !g_unmapped.lates) return 0;
    spare_lost("a session with it crashed");
    return 1;
}
// Around the submit of a frame that writes to our picture: 0 = the title has come near it since the frame was built.
static int spare_enter(void)
{
    if (!__atomic_load_n(&g_unmapped.va, __ATOMIC_ACQUIRE)) return 1;
    __atomic_store_n(&g_unmapped.in, 1u, __ATOMIC_SEQ_CST);   // up before the look at near: spare_game_mem does it the other way round
    if (spare_clear()) return 1;
    __atomic_store_n(&g_unmapped.in, 0u, __ATOMIC_SEQ_CST);
    return 0;
}
static void spare_left(void)
{
    if (!__atomic_load_n(&g_unmapped.in, __ATOMIC_RELAXED)) return;
    __atomic_store_n(&g_unmapped.sent_us, sceKernelGetProcessTime(), __ATOMIC_SEQ_CST);
    __atomic_store_n(&g_unmapped.in, 0u, __ATOMIC_SEQ_CST);
}
static void spare_seen(void) { __atomic_store_n(&g_unmapped.in, 0u, __ATOMIC_SEQ_CST); }   // after spare_enter, when nothing was sent
static int spare_held(void) { return g_unmapped.held && g_np_mem && g_cv_np_scan == g_unmapped.va; }
// Top of both flip hooks: stops generation while the title is near the piece and takes it up again afterwards.
static void spare_flip(void)
{
    if (!__atomic_load_n(&g_unmapped.va, __ATOMIC_ACQUIRE)) return;
    if (!spare_clear()) {
        g_unmapped.held = 1;
        if (!g_unmapped.out && sp_trylock()) { sp_give(); sp_unlock(); }
        return;
    }
    if (g_unmapped.held) pyr_cache_invalidate();   // the last frame is seconds old
    g_unmapped.held = 0;
}

static void spare_watch(void)   // probe.log: the free runs of 16 MB and more (granules of 2 MB), once a minute
{
    static uint64_t next;
    const uint64_t now = sceKernelGetProcessTime();
    if (!g_unmapped.va || now < next) return;
    next = now + 60000000ull;
    const char *why = spare_walk(&g_sp_map, g_unmapped.type, 0);
    char t[400];
    uint32_t total = 0, n = 0;
    t[0] = 0;
    for (uint64_t i = 0, s = 0; i <= SP_BITS; i++) {
        if (i < SP_BITS && sp_bit(g_sp_map.own, i) && !sp_bit(g_sp_map.used, i)) { total++; continue; }
        if (i - s >= 8u && n < sizeof(t) - 24u) n += (uint32_t)snprintf(t + n, sizeof(t) - n, " %llx+%llu", (unsigned long long)s, (unsigned long long)(i - s));
        s = i + 1u;
    }
    lg("SPARE watch: free %u granules, runs:%s | ours %llx, stops %u, walk %llu us%s%s\n", total, t, (unsigned long long)(g_unmapped.at / SP_GRID),
       g_unmapped.stops, (unsigned long long)(sceKernelGetProcessTime() - now), why ? ": " : "", why ? why : "");
}
static void spare_io(void)
{
    static uint64_t next;
    spare_watch();
    sw_io();
    if (!g_unmapped.va || g_mbuf_state != 1) return;   // not in use: refused by VideoOut, or given back
    const uint32_t near = __atomic_load_n(&g_unmapped.near, __ATOMIC_SEQ_CST);
    if (near == g_unmapped.clear) {
        if (g_unmapped.told) SP_SAY("SPARE: the title has left 0x%llx, generation goes on (stop %u)", (unsigned long long)g_unmapped.at, g_unmapped.stops);
        g_unmapped.told = g_unmapped.tries = 0;
        return;
    }
    if (__atomic_exchange_n(&g_unmapped.late, 0u, __ATOMIC_RELAXED)) {
        if (!g_unmapped.lates) spare_lost("a call of the title found our picture still mapped");
        if (g_unmapped.lates++ < 20u) SP_SAY("SPARE: our picture was still mapped after %u ms (sending %u, GPU done %d, unregister 0x%08x), the title's call went on",
        (unsigned)(SP_GPU_US / 1000u), g_unmapped.in, fg_gpu_done(), (unsigned)g_unmapped.rc);
    }
    const uint64_t now = sceKernelGetProcessTime();
    if (!g_unmapped.told) {
        g_unmapped.told = 1;
        g_unmapped.stops++;
        SP_SAY("SPARE: the title %s 0x%llx, our picture is at 0x%llx: generation stops (stop %u)", g_unmapped.rel ? "releases" : "maps", (unsigned long long)g_unmapped.hit,
              (unsigned long long)g_unmapped.at, g_unmapped.stops);
    }
    if (g_unmapped.told == 1 && g_unmapped.out) {
        g_unmapped.told = 2;
        SP_SAY("SPARE: our picture is unregistered and unmapped, %llu ms after the call", (unsigned long long)(g_unmapped.gave_us / 1000u));
    }
    const uint64_t last = g_unmapped.near_us, quiet = now > last ? now - last : 0, times = g_unmapped.stops < 12u ? g_unmapped.stops : 12u;
    if (g_unmapped.gone || now < next || quiet < SP_MOVE_US * times) return;
    next = now + 2000000ull;
    const char *why = spare_walk(&g_sp_map, g_unmapped.type, 0);
    const uint64_t old = g_unmapped.at;
    uint64_t run[2] = { 0, 0 };
    uint64_t at = why || !g_unmapped.out ? 0 : sp_pick(&g_sp_map, g_unmapped.len, sw_ready() ? SP_GAP : SP_ROOM_BACK, run);
    if (!why && (!at || at == old)) {
        at = 0;
        if (!spare_free(old, g_unmapped.len)) why = "the title is on it and no other run is large enough";
        else if (quiet < SP_BACK_US * times) return;
    }
    int back = 0;
    if (!why) {
        if (sw_ready()) {   // near does not tell of the title's calls then, so the old place is checked again as well
            sw_hold(at ? at : old);
            why = spare_walk(&g_sp_map, g_unmapped.type, 0);
            if (!why && !spare_free(at ? at : old, g_unmapped.len)) why = "the title has just mapped the place";
        } else if (at) {   // from here on the title's calls are compared with the new place, and the second walk sees what was mapped before that
            __atomic_store_n(&g_unmapped.at, at, __ATOMIC_SEQ_CST);
            why = sp_quiet() ? spare_walk(&g_sp_map, g_unmapped.type, 0) : "the title's memory calls do not pause";
            if (!why && !spare_free(at, g_unmapped.len)) why = "the title has just mapped the new place";
        }
        if (!why) {
            sp_lock();
            back = sp_take(near);
            if (back) __atomic_store_n(&g_unmapped.clear, near, __ATOMIC_SEQ_CST);   // a call since the walk began has counted near up: no way back yet
            sp_unlock();
            if (!back) {
                why = "the picture cannot be mapped there";
                if (near == __atomic_load_n(&g_unmapped.near, __ATOMIC_SEQ_CST) && !g_unmapped.gone && ++g_unmapped.tries >= SP_TRIES) {
                    g_unmapped.gone = 1;
                    SP_SAY("SPARE: the picture could not be mapped %u times, no generation for this session", SP_TRIES);
                }
            }
        }
        sw_hold_end();
    }
    if (back) {
        if (at) SP_SAY("SPARE: our picture moves from 0x%llx to 0x%llx, unmapped run 0x%llx..0x%llx", (unsigned long long)old, (unsigned long long)at, (unsigned long long)run[0], (unsigned long long)run[1]);
    } else if (g_unmapped.told < 3u) {
        g_unmapped.told = 3;
        SP_SAY("SPARE: no way back yet: %s, largest unmapped run 0x%llx..0x%llx", why, (unsigned long long)run[0], (unsigned long long)run[1]);
    }
}

static const char *spare_pool(void)   // blocks of a kernel memory pool: memory in use that no mapping shows
{
    void *f = NULL;
    if (sceKernelDlsym(0x2001, "sceKernelMemoryPoolGetBlockStats", &f) != 0 || !f) return NULL;
    int32_t b[8];
    memset(b, 0, sizeof(b));
    if (((MppStatsFn)f)((MppStats *)b, sizeof(MppStats)) != 0) return NULL;
    return b[0] || b[1] || b[2] || b[3] ? "the title has a kernel memory pool" : NULL;
}

static int32_t sp_vq(uint64_t va, int flags, OrbisKernelVirtualQueryInfo *v)   // the kernel's own answer
{
    return g_vquery_hooked ? ((int32_t (*)(const void *, int, OrbisKernelVirtualQueryInfo *, size_t))Detour_sceKernelVirtualQuery.StubPtr)(
                                 (const void *)(uintptr_t)va, flags, v, sizeof(*v))
                           : sceKernelVirtualQuery((const void *)(uintptr_t)va, flags, v, sizeof(*v));
}
static const char *sp_walk_fine(SpMap *m, int type, int past_pool, SwMap *w)   // fills m, and w if there is one. NULL = whole. past_pool: goes on where the title has a kernel pool
{
    memset(m, 0, sizeof(*m));
    if (w) memset(w, 0, sizeof(*w));
    const uint64_t dm = sceKernelGetDirectMemorySize();
    if (dm > SP_BITS * SP_GRID) return "more memory than the map holds";
    uint64_t s = 0, e = 0, pos = 0;
    int32_t r = 0;
    uint32_t i = 0;
    for (; i < 8192u && pos < dm; i++) {
        struct { uint64_t start, end; int32_t type; uint32_t pad; } q;
        memset(&q, 0, sizeof(q));
        if ((r = sceKernelDirectMemoryQuery((off_t)pos, 1, (void *)&q, sizeof(q))) != 0) break;
        if (q.end <= pos || q.start < pos || q.start >= q.end || q.end > dm) return "the list of allocations is not readable";
        pos = q.end;
        if (q.type != type) continue;
        if (q.start != e) {
            sp_own(m, s, e);
            if (w) sw_set(w->own, (s + SW_UNIT - 1u) / SW_UNIT, e / SW_UNIT);
            s = q.start;
        }
        e = q.end;
    }
    if (pos < dm && (uint32_t)r != 0x8002000Du) return "the list of allocations is not whole";   // EACCES: nothing at or above
    sp_own(m, s, e);
    if (w) sw_set(w->own, (s + SW_UNIT - 1u) / SW_UNIT, e / SW_UNIT);
    uint64_t va = 0;
    for (i = 0; i < SW_WALK_MAX; i++) {
        OrbisKernelVirtualQueryInfo v;
        memset(&v, 0, sizeof(v));
        r = sp_vq(va, 1, &v);
        if (r != 0) return i && (uint32_t)r == 0x8002000Du ? NULL : "the address space is not readable";
        const uint64_t b = (uint64_t)(uintptr_t)v.unk01, t = (uint64_t)(uintptr_t)v.unk02;
        if (t <= b || t <= va) return "the address space is not readable";
        va = t;
        if (v.isPooledMemory && past_pool) continue;
        if (v.isPooledMemory) return "the title has a kernel memory pool";
        if (g_unmapped.va && !g_unmapped.out && b >= g_unmapped.va && t <= g_unmapped.va + g_unmapped.len) continue;   // our own mapping
        if (!v.isDirectMemory) continue;
        sp_used(m, (uint64_t)v.offset, (uint64_t)v.offset + (t - b));
        if (w) sw_set(w->used, (uint64_t)v.offset / SW_UNIT, ((uint64_t)v.offset + (t - b) + SW_UNIT - 1u) / SW_UNIT);
    }
    return "the address space has too many regions";
}
static const char *sp_walk(SpMap *m, int type, int past_pool) { return sp_walk_fine(m, type, past_pool, NULL); }
static const char *spare_walk(SpMap *m, int type, int past_pool) { return sw_armed() ? sw_walk(m, type, past_pool) : sp_walk(m, type, past_pool); }

static int spare_free(uint64_t at, uint64_t need)
{
    for (uint64_t o = 0; o < need; o += SP_GRID)
        if (!sp_bit(g_sp_map.own, (at + o) / SP_GRID) || sp_bit(g_sp_map.used, (at + o) / SP_GRID)) return 0;
    return 1;
}
static void spare_drop(void)   // a piece that never became the scan-out
{
    sp_lock();
    if (g_unmapped.va && !g_unmapped.out) sp_unmap(g_unmapped.va);
    g_unmapped.out = 0;
    __atomic_store_n(&g_unmapped.va, 0, __ATOMIC_SEQ_CST);
    __atomic_store_n(&g_unmapped.len, 0, __ATOMIC_SEQ_CST);
    sp_unlock();
    sw_off();
}
static void spare_refused(void)   // a start without generation: the piece is the title's again, unless VideoOut may still show it
{
    if (g_mbuf_state != 1 && (uint64_t)(uintptr_t)g_ext_va[0] != g_unmapped.va) spare_drop();
}

// The piece is black at first. in is up meanwhile, so a call of the title on the piece waits, and it ends the work here.
// dirty: samples (one in 64 KB) that were not zero before, for the log.
static int spare_wipe(uint8_t *va, uint64_t n, uint32_t *dirty)
{
    int ok = spare_enter();
    for (uint64_t o = 0; ok && o < n; o += SP_GRID) {
        for (uint64_t k = 0; k < SP_GRID; k += 0x10000u) *dirty += *(volatile uint64_t *)(va + o + k) != 0;
        memset(va + o, 0, SP_GRID);
        ok = spare_clear();
    }
    __atomic_store_n(&g_unmapped.in, 0u, __ATOMIC_SEQ_CST);
    return ok;
}

static uint64_t spare_find(size_t one)   // our mapping of the piece, 0 = none
{
    if (!spare_on()) return 0;
    if (g_unmapped.va) return !spare_clear() || g_unmapped.gone || g_unmapped.len < one ? 0 : g_unmapped.va;   // a second set-up of this session
    const uint64_t t0 = sceKernelGetProcessTime(), need = ((uint64_t)one + SP_GRID - 1u) & ~(SP_GRID - 1u);
    uint64_t run[2] = { 0, 0 }, at = 0;
    void *va = NULL;
    int32_t r = 0;
    uint32_t dirty = 0;
    MppVq q;
    memset(&q, 0, sizeof(q));
    const char *why = NULL;
    if (!g_batch_map_hooked || !g_batch_map2_hooked || !g_map2_dm_hooked || !g_rel_dm_hooked || !g_crel_dm_hooked || !g_dm_hooks)
        why = "a memory call of the title is not hooked";
    else if (mpp_ps4_vq((uint64_t)(uintptr_t)g_buf[0], &q) != 0 || !q.direct || q.pooled) why = "the display buffer is not direct memory";
    if (!why) why = spare_pool();
    if (!why) why = spare_walk(&g_sp_map, q.type, 0);
    if (!why && !(at = sp_pick(&g_sp_map, need, SP_ROOM, run))) why = "no large unmapped run";
#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE
    char want[24];   // dev: spare_at = physical address in hex, to put the picture where the title will come
    if (!why && flag_fd_text(sceKernelOpen(LOG_DIR "/spare_at", 0, 0), want, sizeof(want))) {
        const uint64_t w = strtoull(want, NULL, 16) & ~(SP_GRID - 1u);
        if (w && w + need <= SP_BITS * SP_GRID && spare_free(w, need)) at = w;
        STAGE("SPARE: spare_at asks for 0x%llx -> 0x%llx", (unsigned long long)w, (unsigned long long)at);
    }
#endif
    if (!why) {
        memset(&g_unmapped, 0, sizeof(g_unmapped));
        g_unmapped.type = q.type;
        sw_arm(q.type);
        sw_place(at, need);   // from here on the title's calls are compared with the piece
        why = sp_quiet() ? spare_walk(&g_sp_map, q.type, 0) : "the title's memory calls do not pause";   // and this sees what was mapped before that
        if (!why && !spare_free(at, need)) why = "the title has just mapped it";
        if (!why) sw_go();
    }
    if (!why) {
        own_alloc_inc();
        r = sceKernelMapDirectMemory(&va, need, 0x33, 0, (off_t)at, SP_GRID);
        own_alloc_dec();
        if (r != 0 || !va) why = "it cannot be mapped";
    }
    if (!why) {
        __atomic_store_n(&g_unmapped.va, (uint64_t)(uintptr_t)va, __ATOMIC_SEQ_CST);
        if (!spare_wipe(va, need, &dirty)) why = "the title maps memory next to it";
    }
    if (why) spare_drop();
    STAGE("SPARE: picture 0x%zx, memory type %d, largest unmapped run 0x%llx..0x%llx (%llu MB), piece 0x%llx -> %p in %llu us, %u of %u samples not zero before, rc 0x%08x%s%s", one, q.type,
          (unsigned long long)run[0], (unsigned long long)run[1], (unsigned long long)((run[1] - run[0]) >> 20), (unsigned long long)at,
          why ? NULL : va, (unsigned long long)(sceKernelGetProcessTime() - t0), dirty, (unsigned)(need / 0x10000u), (unsigned)r, why ? ": " : "", why ? why : "");
    return why ? 0 : (uint64_t)(uintptr_t)va;
}
