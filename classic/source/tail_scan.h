// TAILSCAN: our picture in the direct memory behind the title's own display buffer. Flag LOG_DIR/tail_scan ("0" = off), OFF without it: proven on no
// console yet. For the titles without DirectMemory at plugin_load (mempool_probe.h): their memory is a kernel pool, VideoOut takes no picture out of
// it (0x80290013), and 8 MB are all that is missing. They map a display buffer in a block of its own that is larger than the picture: 32.36 MB lie
// behind each 4K buffer of CUSA23978 (type 3, prot 0x33, PS4 Pro, 2026-12-25), 8.09 MB behind a 1080p one where they stand 16 MB apart (some 14
// titles in a week of testers' logs, not looked at yet).
//  * Asked at frame 120, only where the whole canvas is in the pool and the title has no memory for the picture (canvas_np_choose, main.c).
//  * The END of the block behind the last display buffer, on the 64 KB grid: the start holds the padding of the tiled picture and what belongs to it.
//    Every page of it has to be 0, and so has the same place behind another display buffer, its twin.
//  * The scan-out is the title's memory: never cleared, unmapped or released by us (g_np_mem, as for a picture in the pool).
//  * The twin is looked at every 10 s: once the title writes there it uses such places, so generation ends for this session and the picture is not put
//    there again in this version (tailscan-<title>.lost). The same after a refusal by VideoOut.
#pragma once
/* tail scan core (pure: tools/tests/test_tail_scan.py) */
#define TAIL_GRID 0x10000ull
// b: the region with the display buffer, t: the one behind it. 0 = no room.
static uint64_t tail_place(const MppVq *b, const MppVq *t, uint64_t need)
{
    need = (need + TAIL_GRID - 1u) & ~(TAIL_GRID - 1u);
    if (!b->direct || b->pooled || !t->direct || t->pooled || t->flex || t->start != b->end || t->type != b->type || t->type != 3) return 0;
    if ((t->prot & 0x30) != 0x30 || !(t->prot & 1) || t->end <= t->start || t->end - t->start < need) return 0;
    const uint64_t at = (t->end - need) & ~(TAIL_GRID - 1u);
    return at >= t->start ? at : 0;
}
/* end tail scan core */
static int g_tail_scan;              // the scan-out of this session lies there
static uint64_t g_tail_twin, g_tail_len;
static void tail_lost_path(char *p, size_t n) { snprintf(p, n, LOG_DIR "/tailscan-%s.lost", g_title_id); }
static int tail_on(void)
{
    char p[64], t[96];
    if (g_is_neo > 0 || !flag_fd_text(sceKernelOpen(LOG_DIR "/tail_scan", 0, 0), t, sizeof(t)) || t[0] == '0') return 0;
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
static uint64_t tail_used(uint64_t at, uint64_t len)   // the first page that is not 0, 0 = none. One look every 4 KB
{
    for (uint64_t o = 0; o < len; o += 0x1000u) {
        uint64_t v[2] = { 1, 1 };
        if (!vcfg_probe_copy(v, (const void *)(uintptr_t)(at + o), sizeof(v)) || v[0] || v[1]) return at + o;
    }
    return 0;
}
static uint64_t tail_find(size_t one)
{
    uint64_t at[8] = { 0 };
    const uint64_t len = ((uint64_t)one + TAIL_GRID - 1u) & ~(TAIL_GRID - 1u);
    int pick = -1, twin = -1;
    for (int i = 0; i < g_ngame && i < 8; i++) {
        MppVq b, t;
        memset(&b, 0, sizeof(b)); memset(&t, 0, sizeof(t));
        if (!g_buf[i] || mpp_ps4_vq(g_buf[i], &b) != 0 || mpp_ps4_vq(b.end, &t) != 0) continue;
        const uint64_t a = tail_place(&b, &t, one), u = a ? tail_used(a, len) : 0;
        STAGE("TAILSCAN buffer %d: behind it 0x%llx..0x%llx type %d prot 0x%x direct %d pooled %d, 0x%llx wanted -> 0x%llx%s", i, (unsigned long long)t.start,
              (unsigned long long)t.end, t.type, (unsigned)t.prot, t.direct, t.pooled, (unsigned long long)len, (unsigned long long)a, !a ? " no room" : u ? " IN USE" : " free");
        if (!a) continue;
        if (u) return 0;   // the title writes to such places
        at[i] = a; twin = pick; pick = i;
    }
    if (twin < 0) return 0;   // nothing to watch
    g_tail_twin = at[twin]; g_tail_len = len;
    return at[pick];
}
static void tail_io(uint64_t now)
{
    static uint64_t next;
    if (!g_tail_scan || !g_np_mem || now < next) return;
    next = now + 10000000ull;
    const uint64_t u = tail_used(g_tail_twin, g_tail_len);
    if (!u) return;
    g_tail_scan = 0;
    STAGE("TAILSCAN: the title has written to 0x%llx, behind its other display buffer", (unsigned long long)u);
    tail_lost("the title uses the memory behind its display buffers");
    __atomic_store_n(&cv_fault, 1, __ATOMIC_RELEASE);   // native for the session
}
