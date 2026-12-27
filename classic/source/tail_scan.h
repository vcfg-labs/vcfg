// TAILSCAN: our picture in the direct memory behind the title's own display buffer. On in a beta build, off in a release without the file
// LOG_DIR/tail_scan ("0" = off). Works in CUSA23978 on a PS4 Pro, classic path, 120 Hz (a tester, 2026-12-25); a base console has not run it. For the titles without DirectMemory at plugin_load (mempool_probe.h): their memory is a kernel pool, VideoOut takes no picture out of
// it (0x80290013), and 8 MB are all that is missing. They map a display buffer in a block of its own that is larger than the picture: 32.36 MB lie
// behind each 4K buffer of CUSA23978 (type 3, prot 0x33, PS4 Pro, 2026-12-25), 8.09 MB behind a 1080p one where they stand 16 MB apart (some 14
// titles in a week of testers' logs, not looked at yet).
//  * CUSA23978, seven minutes, a level loaded and walked (a tester, 2026-12-25): only the first 0x50000 bytes behind each buffer are used, always the same.
//  * Asked at frame 120, where the title has no memory for the picture: with the whole canvas in the pool on a base console (canvas_np_choose, main.c),
//    and on the classic path before it refuses with NO DISPLAY MEM (safe_try_activate; the way of a PS4 Pro).
//  * The END of the block behind the last display buffer, on the 64 KB grid: the start holds the padding of the tiled picture and what belongs to it.
//    The block has to be one of its own: less than a second picture behind the first, and the same behind every buffer. A large block behind
//    the last buffer alone (8.03 MB behind buffer 0, 104 MB behind buffer 1: CUSA14835, CUSA14655) counts only up to the distance of the buffers, which
//    is the place that matches the one behind the twin; what lies beyond it is the title's heap and is never used. Every page has to be 0, and so has the same place behind the twin.
//  * The scan-out is the title's memory: never cleared, unmapped or released by us (g_np_mem, as for a picture in the pool).
//  * The twin is looked at every second, a sixteenth of its pages each time: once the title writes there it uses such places, so generation ends for this
//    session and the picture is not put there again in this version (tailscan-<title>.lost). The same after a refusal by VideoOut and after a crash of a
//    session with it (debug_hooks.h). Registers the title its buffers elsewhere, generation ends for the session.
#pragma once
/* tail scan core (pure: tools/tests/test_tail_scan.py) */
#define TAIL_GRID 0x10000ull
// b: the region with the display buffer, t: the one behind it. 0 = no room.
static uint64_t tail_place(const MppVq *b, const MppVq *t, uint64_t need)
{
    need = (need + TAIL_GRID - 1u) & ~(TAIL_GRID - 1u);
    if (!b->direct || b->pooled || !t->direct || t->pooled || t->flex || t->start != b->end || t->type != b->type || t->type != 3) return 0;
    if ((t->prot & 0x30) != 0x30 || !(t->prot & 1) || t->end <= t->start || t->end - t->start < need || t->end - t->start >= 2u * need) return 0;
    const uint64_t at = (t->end - need) & ~(TAIL_GRID - 1u);
    return at >= t->start ? at : 0;
}
// n regions with a buffer each (b) and the ones behind them (t). A large block behind the highest buffer ends one buffer distance after it, when the
// region behind the buffer before it runs up to that buffer: only then the two places are alike. A large block behind any other buffer stays as it is.
static void tail_cap(const MppVq *b, MppVq *t, int n, uint64_t need)
{
    int hi = -1, lo = -1;
    for (int i = 0; i < n; i++) if (b[i].end && (hi < 0 || b[i].start > b[hi].start)) hi = i;
    for (int i = 0; i < n; i++) if (b[i].end && i != hi && b[i].start < b[hi].start && (lo < 0 || b[i].start > b[lo].start)) lo = i;
    if (lo < 0 || t[lo].end != b[hi].start || t[hi].end <= t[hi].start || t[hi].end - t[hi].start < 2u * need) return;
    const uint64_t end = 2u * b[hi].start - b[lo].start;
    if (end > t[hi].start && end < t[hi].end) t[hi].end = end;
}
/* end tail scan core */
static int g_tail_scan;              // the scan-out of this session lies there
static uint64_t g_tail_twin, g_tail_len, g_tail_buf0;
static void tail_lost_path(char *p, size_t n) { snprintf(p, n, LOG_DIR "/tailscan-%s.lost", g_title_id); }
static int tail_on(void)
{
    char p[64], t[96];
    if (flag_fd_text(sceKernelOpen(LOG_DIR "/tail_scan", 0, 0), t, sizeof(t)) ? t[0] == '0' : !VCFG_IS_BETA) return 0;
    tail_lost_path(p, sizeof(p));
    return !(flag_fd_text(sceKernelOpen(p, 0, 0), t, sizeof(t)) && mark_holds(t, VCFG_TRACE_VERSION));
}
static void tail_lost(const char *why)
{
    char p[64], t[128];
    tail_lost_path(p, sizeof(p));
    const int n = snprintf(t, sizeof(t), "%.60s v=%s\n", why, VCFG_TRACE_VERSION), fd = sceKernelOpen(p, 0x601, 0666);
    if (fd >= 0) { sceKernelWrite(fd, t, (size_t)n); sceKernelClose(fd); }
    STAGE("TAILSCAN: %s -> not again in this version", why);
}
static uint64_t tail_used(uint64_t at, uint64_t len, uint32_t first, uint32_t step)   // the first page that is not 0, 0 = none. Pages of 4 KB
{
    for (uint64_t o = first * 0x1000ull; o < len; o += step * 0x1000ull) {
        uint64_t v[2] = { 1, 1 };
        if (!vcfg_probe_copy(v, (const void *)(uintptr_t)(at + o), sizeof(v)) || v[0] || v[1]) return at + o;
    }
    return 0;
}
static uint64_t tail_find(size_t one)
{
    uint64_t at[8] = { 0 }, span = 0;
    const uint64_t len = ((uint64_t)one + TAIL_GRID - 1u) & ~(TAIL_GRID - 1u);
    int pick = -1, twin = -1;
    MppVq vb[8], vt[8];
    uint64_t real[8] = { 0 };
    memset(vb, 0, sizeof(vb)); memset(vt, 0, sizeof(vt));
    for (int i = 0; i < g_ngame && i < 8; i++) {
        if (!g_buf[i] || mpp_ps4_vq(g_buf[i], &vb[i]) != 0 || mpp_ps4_vq(vb[i].end, &vt[i]) != 0) memset(&vb[i], 0, sizeof(vb[i]));
        real[i] = vt[i].end;
    }
    tail_cap(vb, vt, 8, len);
    for (int i = 0; i < 8; i++) {
        const MppVq b = vb[i], t = vt[i];
        if (!b.end) continue;
        const uint64_t a = tail_place(&b, &t, one), u = a ? tail_used(a, len, 0, 1) : 0;
        STAGE("TAILSCAN buffer %d: behind it 0x%llx..0x%llx type %d prot 0x%x direct %d pooled %d, 0x%llx wanted -> 0x%llx%s", i, (unsigned long long)t.start,
              (unsigned long long)real[i], t.type, (unsigned)t.prot, t.direct, t.pooled, (unsigned long long)len, (unsigned long long)a, !a ? " no room" : u ? " IN USE" : " free");
        if (!a) continue;
        if (u || (span && t.end - b.start != span)) return 0;   // the title writes to such places, or they are not alike
        span = t.end - b.start;
        at[i] = a; twin = pick; pick = i;
    }
    if (twin < 0) return 0;   // nothing to watch
    g_tail_twin = at[twin]; g_tail_len = len; g_tail_buf0 = g_buf[0];
    return at[pick];
}
static uint64_t g_tail_stop;         // the scan-out there that must not be used any more (IO thread -> tail_flip)
static void tail_native(void)           // IO thread: native for the session
{
    __atomic_store_n(&g_tail_stop, g_cv_np_scan, __ATOMIC_RELEASE);
    __atomic_store_n(&cv_fault, 1, __ATOMIC_RELEASE);   // stops a canvas start only
}
static void tail_flip(void)          // top of both flip hooks: stops a classic start, also after a set-up that turns it on again
{
    const uint64_t s = __atomic_load_n(&g_tail_stop, __ATOMIC_ACQUIRE);
    if (s && !g_canvas_mode && g_np_mem && g_cv_np_scan == s && g_mbuf_state == 1) { g_mbuf_state = -1; g_mid1080 = 0; }
}
static void tail_io(uint64_t now)
{
    static uint64_t next;
    static uint32_t turn;
    if (!g_tail_scan || !g_np_mem || now < next) return;
    next = now + 1000000ull;
    if (g_buf[0] != g_tail_buf0) {
        g_tail_scan = 0;
        STAGE("TAILSCAN: the title shows other buffers now, the old block may go: generation ends for this session");
        tail_native();
        return;
    }
    const uint64_t u = tail_used(g_tail_twin, g_tail_len, turn++ & 15u, 16u);
    if (!u) return;
    g_tail_scan = 0;
    STAGE("TAILSCAN: the title has written to 0x%llx, behind its other display buffer", (unsigned long long)u);
    tail_lost("the title uses the memory behind its display buffers");
    tail_native();
}
