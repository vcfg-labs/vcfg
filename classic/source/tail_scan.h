// TAILSCAN: our picture in the direct memory behind the title's own display buffer. On in a beta build, off in a release without the file
// LOG_DIR/tail_scan ("0" = off). Works in CUSA23978 on a PS4 Pro, classic path, 120 Hz (a tester, 2026-12-25); a base console has not run it. For the titles without DirectMemory at plugin_load (mempool_probe.h): their memory is a kernel pool, VideoOut takes no picture out of
// it (0x80290013), and 8 MB are all that is missing. They map a display buffer in a block of its own that is larger than the picture: 32.36 MB lie
// behind each 4K buffer of CUSA23978 (type 3, prot 0x33, PS4 Pro, 2026-12-25), 8.09 MB behind a 1080p one where they stand 16 MB apart (some 14
// titles in a week of testers' logs, not looked at yet).
//  * CUSA23978, seven minutes, a level loaded and walked (a tester, 2026-12-25): only the first 0x50000 bytes behind each buffer are used, always the same.
//  * Asked at frame 120, where the title has no memory for the picture: with the whole canvas in the pool on a base console (canvas_np_choose, main.c),
//    and on the classic path before it refuses with NO DISPLAY MEM (safe_try_activate; the way of a PS4 Pro).
//  * A PS4 Pro at 1080p with the linear scan-out (scan_lin_want) asks on the classic path too: the picture is 0x800000 bytes then, not the tiled 0x900000
//    (CUSA14650, CUSA18886: 0x790000 behind buffer 0, so ARENA). Until 2.38-beta2 a linear start did not ask. The canvas path stays a base console's:
//    on a Pro its refusal writes the classic memo, and that start may still find DirectMemory of its own; it is no start that would refuse.
//  * The END of the block behind the last display buffer, on the 64 KB grid: the start holds the padding of the tiled picture and what belongs to it.
//    The block has to be one of its own: less than a second picture behind the first, and the same behind every buffer. A large block behind
//    the last buffer alone (8.03 MB behind buffer 0, 104 MB behind buffer 1: CUSA14835, CUSA14655) counts only up to the distance of the buffers, which
//    is the place that matches the one behind the twin; what lies beyond it is the title's heap and is never used. Every page has to be 0, and so has the same place behind the twin.
//  * The scan-out is the title's memory: never cleared, unmapped or released by us (g_np_mem, as for a picture in the pool).
//  * The twin is looked at every second, a sixteenth of its pages each time: once the title writes there it uses such places, so generation ends for this
//    session and the picture is not put there again in this version (tailscan-<title>.lost). The same after a refusal by VideoOut and after a crash of a
//    session with it (debug_hooks.h). Registers the title its buffers elsewhere, generation ends for the session.
//
// ARENA: the same for a title that keeps its buffers in one block set aside for them. On in a beta build, off in a release without the file
// LOG_DIR/tail_arena ("0" = off), only where TAILSCAN is on. Testers' logs of December 2026, 26 titles with a kernel pool and no memory for the picture:
// 8 have room for TAILSCAN, 16 for this, 2 have none (CUSA08025, CUSA12529: a block of 16 MB).
//  * What it is: the title has a kernel pool, and ALL the direct memory of the process is the one block with the display buffers (64, 128 or 512 MB). Where the
//    pool is missing or there is other direct memory (CUSA08308, CUSA17761), what lies behind the buffers is the title's heap: never taken.
//  * The picture goes to the end of the first 64 MB behind the last buffer, the part mempool_probe.h looks at in every log. All of its pages, 64 KB on
//    either side and one page in 64 KB of what lies between the last buffer and it have to be 0.
//  * There is no twin. tail_io watches what lies between the last buffer and the picture instead, a sixteenth of its pages each second, and every flip
//    looks at both edges of the picture and at the title's buffers before anything of ours is built. The first page that is not 0 ends generation for
//    the session, and the place is not used again in this version.
//  * What that cannot see: a block of the title that lies inside our picture and touches neither edge. One that crosses an edge is seen at the next flip once
//    it holds something there; until then the generated frames go over it. A crash of such a session ends the use of the place in this version.
//  * With the file or without, in every start with such a pool: the line "arena: would take .." (arena_note), three times in the first six minutes.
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
/* arena core (pure: tools/tests/test_tail_scan.py) */
#define ARENA_LOOK 0x4000000ull      // MPP_BEHIND of mempool_probe.h
#define ARENA_SKIP 0x100000ull       // the padding of the last buffer and what belongs to it: 0x50000 bytes in CUSA23978
#define ARENA_OTHER 0x100000ull      // direct memory elsewhere that is no second block
typedef struct { uint64_t lo, at, len; } ArenaPlace;   // free from lo on, the picture at at
// b, t: as in tail_cap, t as it is. pool, direct: what the whole process has of it, in bytes. NULL = o is the place, else why not
static const char *arena_place(const MppVq *b, const MppVq *t, int n, uint64_t need, uint64_t pool, uint64_t direct, ArenaPlace *o)
{
    int hi = -1, lo = -1, have = 0;
    for (int i = 0; i < n; i++) {
        if (!b[i].end) continue;
        have++;
        if (!b[i].direct || b[i].pooled || b[i].type != 3) return "a buffer is not in direct memory of its own";
        if (hi < 0 || b[i].start > b[hi].start) hi = i;
        if (lo < 0 || b[i].start < b[lo].start) lo = i;
    }
    if (have < 2) return "fewer than two buffers";
    if (!pool) return "the title has no kernel pool";
    const MppVq *const e = &t[hi];
    if (!e->direct || e->pooled || e->flex || e->start != b[hi].end || e->type != 3 || (e->prot & 0x30) != 0x30 || !(e->prot & 1) || e->end <= e->start)
        return "nothing of the kind behind the last buffer";
    const uint64_t block = e->end - b[lo].start;
    if (direct < block || direct - block >= ARENA_OTHER) return "the title has other direct memory";
    need = (need + TAIL_GRID - 1u) & ~(TAIL_GRID - 1u);
    const uint64_t end = (e->end - e->start > ARENA_LOOK ? e->start + ARENA_LOOK : e->end) & ~(TAIL_GRID - 1u);
    o->lo = (e->start + ARENA_SKIP + TAIL_GRID - 1u) & ~(TAIL_GRID - 1u);
    if (end < o->lo + 2u * TAIL_GRID + need) return "no room";
    o->at = end - TAIL_GRID - need;
    o->len = need;
    return NULL;
}
/* end arena core */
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
static struct { ArenaPlace p; uint64_t buf[8]; volatile uint64_t hit; volatile int out; } g_arena;   // p.len: the picture of this start lies there
static int arena_on(void)
{
    char t[16];
    return flag_fd_text(sceKernelOpen(LOG_DIR "/tail_arena", 0, 0), t, sizeof(t)) ? t[0] != '0' : beta_default("tail_arena");
}
typedef struct { uint32_t free, looked; uint64_t first; } ArenaSeen;   // first: the first page that is not 0
static void arena_pages(uint64_t at, uint64_t len, uint32_t step, ArenaSeen *s)
{
    for (uint64_t o = 0; o < len; o += step * 0x1000ull) {
        const uint64_t u = tail_used(at + o, 0x1000u, 0, 1);
        s->looked++;
        if (!u) s->free++;
        else if (!s->first) s->first = u;
    }
}
static const char *arena_look(const MppVq *vb, const MppVq *vt, size_t one, MppWalk *w, ArenaPlace *o, ArenaSeen *s)
{
    memset(s, 0, sizeof(*s));
    mpp_walk(mpp_ps4_vq, MPP_WALK_MAX, w);
    const char *no = w->complete ? arena_place(vb, vt, 8, one, w->pool_committed, w->direct, o) : "the address space was not read to its end";
    if (no) return no;
    arena_pages(o->lo, o->at - TAIL_GRID - o->lo, 16, s);
    arena_pages(o->at - TAIL_GRID, o->len + 2u * TAIL_GRID, 1, s);
    return NULL;
}
static void arena_regions(MppVq *vb, MppVq *vt)
{
    memset(vb, 0, 8 * sizeof(*vb)); memset(vt, 0, 8 * sizeof(*vt));
    for (int i = 0; i < g_ngame && i < 8; i++)
        if (!g_buf[i] || mpp_ps4_vq(g_buf[i], &vb[i]) != 0 || mpp_ps4_vq(vb[i].end, &vt[i]) != 0) memset(&vb[i], 0, sizeof(vb[i]));
}
static uint64_t arena_find(size_t one)   // the flip thread, at the set-up; the walk takes 1.4 to 3.9 ms (testers' logs)
{
    static MppWalk w;
    static MppVq vb[8], vt[8];
    ArenaPlace p;
    ArenaSeen s;
    arena_regions(vb, vt);
    const char *no = arena_look(vb, vt, one, &w, &p, &s);
    if (no) { STAGE("arena: not taken, %s", no); return 0; }
    STAGE("arena: 0x%llx, free %u of %u looked at%s", (unsigned long long)p.at, s.free, s.looked, s.free == s.looked ? "" : " -> not taken, the title uses it");
    if (s.free != s.looked) return 0;
    for (int i = 0; i < 8; i++) g_arena.buf[i] = i < g_ngame ? g_buf[i] : 0;
    g_arena.p = p;
    g_tail_twin = p.lo; g_tail_len = p.at - p.lo; g_tail_buf0 = g_buf[0];   // tail_io watches this as it watches a twin
    return p.at;
}
// Every flip with the picture there, before anything of ours is built: 0 = both edges are empty and the title's buffers are the ones we know
static uint64_t arena_touched(void)
{
    const ArenaPlace *const p = &g_arena.p;
    static const uint32_t off[2] = { 0, TAIL_GRID - 0x1000u };
    for (int i = 0; i < g_ngame && i < 8; i++)
        if (g_buf[i] != g_arena.buf[i] && g_buf[i] < p->at + p->len + TAIL_GRID && g_buf[i] + p->len > p->at - TAIL_GRID) return g_buf[i];
    for (int i = 0; i < 2; i++) {
        uint64_t u = tail_used(p->at - TAIL_GRID + off[i], 0x1000u, 0, 1);
        if (!u) u = tail_used(p->at + p->len + off[i], 0x1000u, 0, 1);
        if (u) return u;
    }
    return 0;
}
static void arena_note(void)   // io thread, mempool_probe.h, a title without DirectMemory of its own: what the arena would give. Reads and logs, decides nothing
{
    static MppWalk w;
    static MppVq vb[8], vt[8];
    ArenaPlace p;
    ArenaSeen s;
    if (g_tail_scan) return;   // a picture of ours is there
    const size_t one = scan_surface_stride();
    if (one < TAIL_GRID) return;
    arena_regions(vb, vt);
    const char *no = arena_look(vb, vt, one, &w, &p, &s);
    if (no) STAGE("arena: would take nothing: %s (pooled %llu MB, direct %llu MB)", no, (unsigned long long)(w.pool_committed >> 20), (unsigned long long)(w.direct >> 20));
    else STAGE("arena: would take 0x%llx (free %u of %u looked at, first in use 0x%llx), 0x%llx bytes, free from 0x%llx on", (unsigned long long)p.at, s.free, s.looked,
               (unsigned long long)s.first, (unsigned long long)p.len, (unsigned long long)p.lo);
}
// io thread, with a picture of ours in the arena: who uses the block of the display buffers from there to its end. One page in 64 KB, inside our picture all
// pages until the first generated frame. A line when the count has changed, 40 in a session. Reads and logs, decides nothing
static void arena_watch(uint64_t now)
{
    static uint64_t next;
    static uint32_t said = ~0u, lines;
    static int ours;
    if (!g_arena.p.len || lines >= 40u) return;
    if (__atomic_load_n(&g_st_fg_on, __ATOMIC_RELAXED)) ours = 1;
    if (now < next) return;
    next = now + 5000000ull;
    MppVq q;
    memset(&q, 0, sizeof(q));
    if (mpp_ps4_vq(g_arena.p.at, &q) != 0 || q.start > g_arena.p.at ||   /* the query finds the next region too */ mpp_ps4_vq(g_arena.p.at + g_arena.p.len, &q) != 0) { STAGE("arena watch: the block is GONE"); lines = 40u; return; }
    const uint64_t in = g_arena.p.at, out = in + g_arena.p.len;
    ArenaSeen a = { 0 }, b = { 0 }, c = { 0 };
    arena_pages(g_arena.p.lo, in - g_arena.p.lo, 16, &a);
    if (!ours) arena_pages(in, out - in, 1, &b);
    if (q.end > out) arena_pages(out, q.end - out, 16, &c);
    const uint32_t used = (a.looked - a.free) + (b.looked - b.free) + (c.looked - c.free);
    if (used == said) return;
    said = used; lines++;
    STAGE("arena watch f=%u: used before our picture %u of %u (first 0x%llx), %s %u of %u (first 0x%llx), behind it up to 0x%llx %u of %u (first 0x%llx)", g_flips, a.looked - a.free, a.looked,
          (unsigned long long)a.first, ours ? "in it not looked at:" : "in it", b.looked - b.free, b.looked, (unsigned long long)b.first, (unsigned long long)q.end,
          c.looked - c.free, c.looked, (unsigned long long)c.first);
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
    if (twin < 0 && arena_on()) return arena_find(one);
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
    if (g_arena.p.len && g_tail_scan && g_np_mem && !g_arena.hit) {
        const uint64_t a = arena_touched();
        if (a) { g_arena.hit = a; tail_native(); }   // this flip goes out native already; the file is written on the io thread
    }
    const uint64_t s = __atomic_load_n(&g_tail_stop, __ATOMIC_ACQUIRE);
    if (s && !g_canvas_mode && g_np_mem && g_cv_np_scan == s && g_mbuf_state == 1) { g_mbuf_state = -1; g_mid1080 = 0; }
}
static void tail_io(uint64_t now)
{
    static uint64_t next;
    static uint32_t turn;
    arena_watch(now);
    if (g_arena.hit && !g_arena.out) {
        g_arena.out = 1;
        g_tail_scan = 0;
        STAGE("arena: the title uses 0x%llx, at our picture 0x%llx: generation has ended for this session", (unsigned long long)g_arena.hit, (unsigned long long)g_arena.p.at);
        tail_lost("the title uses the end of its display memory");
        return;
    }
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
    STAGE("TAILSCAN: the title has written to 0x%llx, %s", (unsigned long long)u, g_arena.p.len ? "between its last display buffer and our picture" : "behind its other display buffer");
    tail_lost("the title uses the memory behind its display buffers");
    tail_native();
}
