// SUBMIT HOLD, the console side of submit_hold.h: the game's own waits for the display (its import slots of WaitEqueue and WaitVblank).
// The slots are shared with hz_world.h and flip_events.h: whatever stands in them when we come is what we call.
#pragma once
typedef int32_t (*ShEq)(OrbisKernelEqueue, OrbisKernelEvent *, int32_t, int32_t *, OrbisKernelUseconds *);
typedef int32_t (*ShVbl)(int32_t);
static ShEq g_sh_eq;                          // what stood in the slots
static ShVbl g_sh_vbl;
static struct { uintptr_t at, was; int prot, ours; } g_sh_slot[2];

static void sh_display(void)                  // the calling thread has waited for the display
{
    const int flip = __atomic_load_n(&g_sh_flip_tid, __ATOMIC_ACQUIRE);
    if (!flip || scePthreadGetthreadid() == flip || !g_freq) return;
    const uint64_t now = sceKernelGetProcessTimeCounter(), due = sh_wake(&g_sh, now);
    const uint32_t us = due > now ? (uint32_t)((due - now) * 1000000ull / g_freq) : 0u;
    if (us && us < 100000u) sceKernelUsleep(us);
    __atomic_store_n(&g_sh.held_us, us, __ATOMIC_RELAXED);
}
static int32_t sh_eq_hook(OrbisKernelEqueue q, OrbisKernelEvent *ev, int32_t num, int32_t *out, OrbisKernelUseconds *to)
{
    const int32_t r = g_sh_eq(q, ev, num, out, to);
    if (r == 0 && ev && out)
        for (int32_t i = 0; i < *out && i < num; i++)
            if (ev[i].filter == -13) { sh_display(); break; }   // -13: the video output
    return r;
}
static int32_t sh_vbl_hook(int32_t handle)
{
    const int32_t r = g_sh_vbl(handle);
    if (r == 0) sh_display();
    return r;
}
// The last crash report of this game: crash-<T>.txt, or .prev when frame 120 of a later start or the launcher has put it aside.
static int sh_stop_last(void)
{
    static const char *const f[2] = { LOG_DIR "/crash-%s.txt", LOG_DIR "/crash-%s.prev.txt" };
    static char t[4096];
    for (int i = 0; i < 2; i++) {
        char p[64];
        snprintf(p, sizeof(p), f[i], g_title_id);
        if (mem_read_text(p, t, sizeof(t))) return sh_stop_read(t, VCFG_TRACE_VERSION);
    }
    return 0;
}
static void sh_boot(void)   // plugin_load, behind hzw_boot and fo_boot: the game has not started yet
{
    if (!g_submit_there) return;
    OrbisKernelModuleInfo mi;
    memset(&mi, 0, sizeof(mi));
    if (!rs_image(&mi)) { STAGE("SUBMIT HOLD: no eboot.bin among the modules, the flip thread is held as ever"); return; }
    const uint64_t t0 = sceKernelGetProcessTime();
    uint32_t stubs = 0;
    GiImp im[2] = { { (uintptr_t)sceKernelWaitEqueue, g_hzw_imp[HZW_EQ].slot ? g_hzw_imp[HZW_EQ].slot : g_fo_slot },   // they have looked for it already, and may have
                    { (uintptr_t)sceVideoOutWaitVblank, g_hzw_imp[HZW_WAIT].slot } };                                   // functions of their own there
    if (!im[0].slot || !im[1].slot) {
        const uint8_t *text = (const uint8_t *)mi.segmentInfo[0].address;
        const size_t len = rs_readable((uintptr_t)text, mi.segmentInfo[0].size, vcfg_va_readable);
        if (len > 256u) gi_slots(im, 2u, text, text + len, vcfg_va_readable, &stubs);
    }
    const uintptr_t hk[2] = { (uintptr_t)&sh_eq_hook, (uintptr_t)&sh_vbl_hook };
    for (int i = 0; i < 2; i++) {
        if (!im[i].slot) continue;
        memcpy(&g_sh_slot[i].was, (const void *)im[i].slot, 8);
        if (i == 0) g_sh_eq = (ShEq)g_sh_slot[i].was; else g_sh_vbl = (ShVbl)g_sh_slot[i].was;   // before a call can come through it
        g_sh_slot[i].at = im[i].slot;
        g_sh_slot[i].prot = gi_prot(&mi, im[i].slot);
        g_sh_slot[i].ours = gi_put(im[i].slot, &hk[i], 8, g_sh_slot[i].prot);
    }
    STAGE("SUBMIT HOLD: the game's image has WaitEqueue %d WaitVblank %d, ours %d %d, %u import slots seen, %u us", im[0].slot != 0, im[1].slot != 0,
          g_sh_slot[0].ours, g_sh_slot[1].ours, stubs, (unsigned)(sceKernelGetProcessTime() - t0));
}
static void sh_unload(void)   // before fo_unload and hzw_unload
{
    for (int i = 0; i < 2; i++)
        if (g_sh_slot[i].ours && gi_put(g_sh_slot[i].at, &g_sh_slot[i].was, 8, g_sh_slot[i].prot)) g_sh_slot[i].ours = 0;
}
