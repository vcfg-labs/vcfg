// FLIP EVENTS: the console side of flip_once.h. The game's own wait for a queue (its import slot of sceKernelWaitEqueue, game_imports.h)
// gets a function of ours that takes the repeated flip events out. The slot is shared with hz_world.h: whatever stands in it when we
// come is what we call, so its vblank events are sifted behind ours and nothing is written twice. The plugin's own waits and those of
// the system's libraries stay as they are.
//
// Switch: LOG_DIR/flip_once, read once in plugin_load, "1" = on. Off (the default), or no such slot: flip_args.h keeps generated flips
// out of these games. NOT covered: a wait from another module of the game, sceVideoOutIsFlipPending.
#pragma once
typedef int32_t (*FoWait)(OrbisKernelEqueue, OrbisKernelEvent *, int32_t, int32_t *, OrbisKernelUseconds *);
static FoWait g_fo_next;                   // what stood in the slot
static uintptr_t g_fo_slot;
static int g_fo_prot;
static volatile uint32_t g_fo_given, g_fo_kept;
#define FO_ETIMEDOUT ((int32_t)0x8002003C)

static int32_t fo_sift(OrbisKernelEqueue q, OrbisKernelEvent *ev, int32_t n)   // the number of events left
{
    int32_t left = 0;
    for (int32_t i = 0; i < n; i++) {
        if (ev[i].filter == FO_FILTER && (uint32_t)ev[i].ident == FO_FLIP) {
            int64_t data = (int64_t)ev[i].data;
            if (!fo_event(fo_queue(&g_fo, (uint64_t)q), &data)) { __atomic_add_fetch(&g_fo_kept, 1u, __ATOMIC_RELAXED); continue; }
            __atomic_add_fetch(&g_fo_given, 1u, __ATOMIC_RELAXED);
            ev[i].data = data;
        }
        if (left != i) ev[left] = ev[i];
        left++;
    }
    return left;
}
static int32_t fo_eq_hook(OrbisKernelEqueue q, OrbisKernelEvent *ev, int32_t num, int32_t *out, OrbisKernelUseconds *to)
{
    if (!ev || !out || num <= 0) return g_fo_next(q, ev, num, out, to);
    const uint32_t all = to ? *to : 0u;
    const uint64_t t0 = to ? sceKernelGetProcessTime() : 0ull;
    OrbisKernelUseconds left = all;
    for (;;) {   // each round takes at least one event out of the queue
        const int32_t r = g_fo_next(q, ev, num, out, to ? &left : NULL);
        if (r != 0 || *out <= 0 || !fa_on(&g_fa)) return r;
        *out = fo_sift(q, ev, *out);
        if (*out > 0) return r;
        if (to) {
            const uint64_t gone = sceKernelGetProcessTime() - t0;
            if (gone >= all) return FO_ETIMEDOUT;
            left = (OrbisKernelUseconds)(all - gone);
        }
    }
}

static void fo_boot(void)   // plugin_load, behind hzw_boot: the game has not started yet
{
    char t[8];
    if (!flag_fd_text(sceKernelOpen(LOG_DIR "/flip_once", 0, 0), t, sizeof(t)) || t[0] != '1') return;
    OrbisKernelModuleInfo mi;
    memset(&mi, 0, sizeof(mi));
    if (!rs_image(&mi)) { STAGE("FLIPONCE: no eboot.bin among the modules, nothing done"); return; }
    const uint64_t t0 = sceKernelGetProcessTime();
    uint32_t stubs = 0;
    GiImp im = { (uintptr_t)sceKernelWaitEqueue, g_hzw_imp[HZW_EQ].slot };   // hz_world.h has looked for it already, and may have its own function there
    if (!im.slot) {
        const uint8_t *text = (const uint8_t *)mi.segmentInfo[0].address;
        const size_t len = rs_readable((uintptr_t)text, mi.segmentInfo[0].size, vcfg_va_readable);
        if (len > 256u) gi_slots(&im, 1u, text, text + len, vcfg_va_readable, &stubs);
    }
    if (im.slot) {
        uintptr_t was;
        const uintptr_t v = (uintptr_t)&fo_eq_hook;
        memcpy(&was, (const void *)im.slot, 8);
        g_fo_next = (FoWait)was;                       // before a call can come through it
        g_fo_prot = gi_prot(&mi, im.slot);
        g_fo_slot = im.slot;
        g_fo_on = gi_put(im.slot, &v, 8, g_fo_prot);
    }
    STAGE("FLIPONCE: on (" LOG_DIR "/flip_once): WaitEqueue slot 0x%lx %s, %u import slots seen, %u us", (unsigned long)im.slot,
          g_fo_on ? im.fn == (uintptr_t)g_fo_next ? "is ours" : "is ours, hz_world behind it" : "NOT found or not written: games that count their flips get no generated ones",
          stubs, (unsigned)(sceKernelGetProcessTime() - t0));
}
static void fo_unload(void)   // before hzw_unload
{
    const uintptr_t v = (uintptr_t)g_fo_next;
    if (g_fo_on && gi_put(g_fo_slot, &v, 8, g_fo_prot)) g_fo_on = 0;
}
static void fo_io_tick(uint64_t now)   // io thread, every 10 s
{
    static uint64_t next;
    if (!g_fo_on || !fa_on(&g_fa) || now < next) return;
    if (next) lgd("FLIPONCE 10 s: flip events %u given, %u repeats kept back | last number sent 0x%llx, first pair 0x%llx\n", __atomic_exchange_n(&g_fo_given, 0u, __ATOMIC_RELAXED),
                  __atomic_exchange_n(&g_fo_kept, 0u, __ATOMIC_RELAXED), (unsigned long long)g_fo.sent, (unsigned long long)g_fo.pair);
    next = now + 10000000ull;
}
