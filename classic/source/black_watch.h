// A start on a changed constant (render_mode.h, uncap_auto.h) that shows nothing for RM_BLACK_US gets its mark here: the io thread runs from
// frame 120 on, and a black screen has no such frame (found by a tester, 2026-12-25). A small thread, only in such a start, from the first
// RegisterBuffers to frame 120 or the mark. The marks are written by one thread at a time: io_start waits for this one (bw_stop).
#ifndef VCFG_BLACK_WATCH_H
#define VCFG_BLACK_WATCH_H
static volatile int g_bw_busy, g_bw_off;
static int bw_look(uint64_t now)   // 1 = over
{
    if (g_flips + g_vo_submit_flips >= INJECT_AFTER_FLIPS) return 1;
    if (now - g_boot_t0 < RM_BLACK_US) return 0;
    __atomic_store_n(&g_bw_busy, 1, __ATOMIC_SEQ_CST);
    if (!__atomic_load_n(&g_bw_off, __ATOMIC_SEQ_CST)) {
        if (rm_dark()) rm_black();
        if (ua_dark()) ua_black();
    }
    __atomic_store_n(&g_bw_busy, 0, __ATOMIC_SEQ_CST);
    return 1;
}
#ifndef BW_HOST
static void *bw_thread(void *arg)
{
    (void)arg;
    while (!bw_look(sceKernelGetProcessTime())) sceKernelUsleep(500000);
    return NULL;
}
static void bw_start(void)   // the game registers its buffers
{
    static int started = 0;
    if (started || !(rm_dark() || ua_dark()) || g_flips + g_vo_submit_flips >= INJECT_AFTER_FLIPS) return;
    started = 1;
    OrbisPthread th;
    const int r = scePthreadCreate(&th, NULL, bw_thread, NULL, "bb_bw");
    if (r) lg("black watch: no thread (0x%08x)\n", (unsigned)r);
}
static void bw_stop(void)   // io_start
{
    __atomic_store_n(&g_bw_off, 1, __ATOMIC_SEQ_CST);
    for (int i = 0; i < 2000 && __atomic_load_n(&g_bw_busy, __ATOMIC_SEQ_CST); i++) sceKernelUsleep(1000);
}
#endif
#endif
