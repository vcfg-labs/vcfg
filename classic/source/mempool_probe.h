// MEMPOOL: does the title keep its memory in the kernel's memory pool, and how much of that pool is not in use while it plays?
// Seen in the logs of 63 titles: 0 bytes of DirectMemory free when the plugin loads, no Allocate or Map call afterwards, the
// display buffers at 0x40_00000000. sceKernelMemoryPoolExpand moves DirectMemory into a pool of the process for good; pieces of
// 64 KB are then committed to and taken from reserved addresses (sceKernelMemoryPoolCommit, Decommit, Batch), and none of our
// hooks sees it. If that is so, a scan-out for us could be committed out of the same pool like one of the title's own.
// READ ONLY: asks the system (VirtualQuery, DirectMemoryQuery, GetBlockStats) and looks for the title's imports. Nothing is
// allocated, reserved, committed, hooked or written but the log. On with the file /data/bb_probe/mempool_probe ("0" = off).
// Without the file: one walk and the display buffers, once, in a title that has no DirectMemory left when the plugin loads. 15 of the 39 titles
// without room for the canvas are of that kind (testers' logs of 2026-12-24), and 8 MB are all they lack; no log says yet whether it is a pool.
// io thread. All of it goes to boot-<title>.txt, lines "MEMPOOL ..".
#pragma once
/* mpp core (pure: tools/tests/test_mempool_probe.py) */
#define MPP_BLOCK 0x10000ull             // one block of the pool
typedef struct { uint64_t start, end; int prot, type, flex, direct, pooled, committed; } MppVq;
typedef struct { int32_t free_flushed, free_cached, used_flushed, used_cached; } MppStats;   // blocks, as GetBlockStats gives them
#define MPP_WINS 12
typedef struct { uint64_t base, lo, hi, committed, reserved; uint32_t parts; int type, prot; } MppWin;   // pooled memory by 64 GB of addresses
typedef struct {
    uint32_t regions, nwin, lost;
    uint64_t pool_committed, pool_reserved, direct, flexible;
    int complete;
    MppWin w[MPP_WINS];
} MppWalk;
// Walks the address space from the bottom: vq(va, q) = the region that holds va or the next one above it, 0 = there is one.
static void mpp_walk(int (*vq)(uint64_t va, MppVq *q), uint32_t most, MppWalk *o)
{
    memset(o, 0, sizeof(*o));
    uint64_t va = 0;
    for (uint32_t i = 0; i < most; i++) {
        MppVq q;
        memset(&q, 0, sizeof(q));
        if (vq(va, &q) != 0) { o->complete = o->regions > 0; return; }
        if (q.end <= q.start || q.end <= va) return;
        const uint64_t n = q.end - q.start;
        o->regions++;
        va = q.end;
        if (!q.pooled) {
            if (q.flex) o->flexible += n;
            else if (q.direct) o->direct += n;
            continue;
        }
        if (q.committed) o->pool_committed += n; else o->pool_reserved += n;
        uint32_t k = 0;
        while (k < o->nwin && o->w[k].base != q.start >> 36) k++;
        if (k == o->nwin) {
            if (k == MPP_WINS) { o->lost++; continue; }
            o->nwin++;
            o->w[k].base = q.start >> 36;
            o->w[k].lo = q.start;
            o->w[k].type = o->w[k].prot = -1;
        }
        MppWin *w = &o->w[k];
        w->hi = q.end;
        if (!q.committed) { w->reserved += n; continue; }
        w->committed += n;
        w->parts++;
        if (w->type == -1) { w->type = q.type; w->prot = q.prot; }
        else if (w->type != q.type) w->type = -2;   // more than one
    }
}
// Do the numbers of GetBlockStats mean what we think: is the used part what the walk found committed (to 1 part in 16)?
static int mpp_agree(const MppStats *s, uint64_t committed)
{
    if (s->free_flushed < 0 || s->free_cached < 0 || s->used_flushed < 0 || s->used_cached < 0) return 0;
    uint64_t used = ((uint64_t)s->used_flushed + (uint64_t)s->used_cached) * MPP_BLOCK, d = used > committed ? used - committed : committed - used;
    return used > 0 && d <= used / 16u + 4u * MPP_BLOCK;
}
static uint32_t mpp_free_mb(const MppStats *s) { return (uint32_t)((((uint64_t)(uint32_t)s->free_flushed + (uint32_t)s->free_cached) * MPP_BLOCK) >> 20); }
/* end mpp core */

#define MPP_FIRST 200u                    // the frame from which it looks: the title's own set-up is over
#define MPP_WALK_MAX 20000u
#define MPP_FNS 9
typedef int32_t (*MppStatsFn)(MppStats *out, size_t size);
static struct { int on; uint64_t next, walk_at; uint32_t samples, walks, printed; uint32_t least, last; MppStatsFn stats; int rc; } g_mpp;

static int mpp_ps4_vq(uint64_t va, MppVq *q)
{
    OrbisKernelVirtualQueryInfo vq;
    memset(&vq, 0, sizeof(vq));
    int32_t rc = g_vquery_hooked
        ? ((int32_t (*)(const void *, int, OrbisKernelVirtualQueryInfo *, size_t))Detour_sceKernelVirtualQuery.StubPtr)(
              (const void *)(uintptr_t)va, 1, &vq, sizeof(vq))
        : sceKernelVirtualQuery((const void *)(uintptr_t)va, 1, &vq, sizeof(vq));
    if (rc != 0) return rc;
    q->start = (uint64_t)(uintptr_t)vq.unk01;
    q->end = (uint64_t)(uintptr_t)vq.unk02;
    q->prot = vq.unk04;
    q->type = vq.unk05;
    q->flex = vq.isFlexibleMemory;
    q->direct = vq.isDirectMemory;
    q->pooled = vq.isPooledMemory;
    q->committed = vq.isCommitted;
    return 0;
}

static void mpp_functions(void)   // which of the calls the system has, and which of them the title has in its import table
{
    static const char *const name[MPP_FNS] = { "sceKernelMemoryPoolGetBlockStats", "sceKernelMemoryPoolExpand", "sceKernelMemoryPoolReserve",
        "sceKernelMemoryPoolCommit", "sceKernelMemoryPoolDecommit", "sceKernelMemoryPoolBatch", "sceKernelMemoryPoolMove",
        "sceKernelAllocateDirectMemory", "sceKernelBatchMap" };
    static GiImp im[MPP_FNS];
    static OrbisKernelModuleInfo mi;
    int32_t hs[2] = { (int32_t)sceKernelLoadStartModule("libkernel.sprx", 0, NULL, 0, NULL, NULL), 0x2001 };
    for (int i = 0; i < MPP_FNS; i++)
        for (int k = 0; k < 2 && !im[i].fn; k++) {
            void *f = NULL;
            if (hs[k] >= 0 && sceKernelDlsym(hs[k], name[i], &f) == 0 && f) im[i].fn = (uintptr_t)f;
        }
    g_mpp.stats = (MppStatsFn)im[0].fn;
    uint32_t stubs = 0;
    if (rs_image(&mi)) {
        const uint8_t *text = (const uint8_t *)mi.segmentInfo[0].address;
        size_t len = rs_readable((uintptr_t)text, mi.segmentInfo[0].size, vcfg_va_readable);
        if (len > 256u) gi_slots(im, MPP_FNS, text, text + len, vcfg_va_readable, &stubs);
    }
    for (int i = 0; i < MPP_FNS; i++)
        STAGE("MEMPOOL %s: %s, %s", name[i], im[i].fn ? "in the system" : "NOT FOUND", !stubs ? "imports not readable" : im[i].slot ? "the title imports it" : "not imported");
}

static int mpp_stats(MppStats *s)
{
    memset(s, 0, sizeof(*s));
    if (!g_mpp.stats) return -1;
    int32_t b[8];   // more than the call is told of: a system that writes more must not reach our stack
    memset(b, 0x5A, sizeof(b));
    int rc = g_mpp.stats((MppStats *)b, sizeof(*s));
    if (rc == 0) memcpy(s, b, sizeof(*s));
    return rc;
}

// What lies behind a display buffer? VideoOut takes no picture out of a pool (0x80290013, CUSA23978, 2026-12-25), but these titles map 128 MB as
// direct memory for two buffers of 32 MB that stand 64 MB apart (at 1080p 8 MB, 16 MB apart in some 14 titles): room for one more behind each, if
// it is there and nobody writes to it. CUSA23978: it is there (32.36 MB, type 3, prot 0x33), 2 of 128 samples were not 0 at frame 200.
// One sample every 16 KB. Where the used ones lie, as runs of used pages ("0x0+0x3c000"), and again 2 and 6 minutes later in the game.
#define MPP_BEHIND 0x4000000ull
#define MPP_PAGE 0x4000u
/* mpp runs core (pure: tools/tests/test_mempool_probe.py) */
typedef struct { char t[160]; size_t n; uint32_t used, runs; uint64_t from, to; } MppRuns;   // [from, to): the run that is open
static void mpp_run_end(MppRuns *r)
{
    if (r->to == r->from) return;
    if (r->runs++ < 8u && r->n < sizeof(r->t)) r->n += (size_t)snprintf(r->t + r->n, sizeof(r->t) - r->n, " 0x%llx+0x%llx", (unsigned long long)r->from, (unsigned long long)(r->to - r->from));
    r->from = r->to = 0;
}
static void mpp_run_add(MppRuns *r, uint64_t off, int used)
{
    if (!used) { mpp_run_end(r); return; }
    if (r->to == r->from) r->from = off;
    r->to = off + MPP_PAGE;
    r->used++;
}
/* end mpp runs core */
static void mpp_behind(int i, uint64_t from)
{
    uint64_t va = from;
    for (int k = 0; k < 3; k++) {
        MppVq q;
        memset(&q, 0, sizeof(q));
        if (mpp_ps4_vq(va, &q) != 0 || q.end <= va || q.start >= from + MPP_BEHIND) return;
        static MppRuns r;
        memset(&r, 0, sizeof(r));
        const char *no = "";
        if (q.direct && (q.prot & 1)) {
            for (uint64_t off = 0; off + MPP_PAGE <= q.end - q.start && off < MPP_BEHIND; off += MPP_PAGE) {
                uint64_t v[2] = { 0, 0 };
                if (!vcfg_probe_copy(v, (const void *)(uintptr_t)(q.start + off), sizeof(v))) { no = ", GIVEN BACK while it was read"; break; }
                mpp_run_add(&r, off, v[0] || v[1]);
            }
            mpp_run_end(&r);
        } else no = ", not read";
        STAGE("MEMPOOL behind display buffer %d: 0x%llx..0x%llx prot 0x%x type %d pooled %d direct %d flexible %d committed %d, used pages %u in %u runs:%s%s", i,
              (unsigned long long)q.start, (unsigned long long)q.end, (unsigned)q.prot, q.type, q.pooled, q.direct, q.flex, q.committed, r.used, r.runs, r.t, no);
        va = q.end;
        for (int b = 0; b < g_ngame && b < 8; b++) if (va == g_buf[b]) return;   // the next buffer
    }
}
static void mpp_buffers(void)   // what kind of memory VideoOut has taken from the title
{
    for (int i = 0; i < g_ngame && i < 8; i++) {
        MppVq q;
        memset(&q, 0, sizeof(q));
        int rc = g_buf[i] ? mpp_ps4_vq(g_buf[i], &q) : -1;
        STAGE("MEMPOOL display buffer %d at 0x%llx: 0x%08x range 0x%llx..0x%llx prot 0x%x type %d pooled %d direct %d flexible %d committed %d",
              i, (unsigned long long)g_buf[i], (unsigned)rc, (unsigned long long)q.start, (unsigned long long)q.end, (unsigned)q.prot, q.type,
              q.pooled, q.direct, q.flex, q.committed);
        if (rc == 0 && q.end > q.start) mpp_behind(i, q.end);
    }
}

static void mpp_look(void)   // the address space once; about 2 us for each region, the game goes on
{
    static MppWalk w;
    MppStats s;
    uint64_t t0 = sceKernelGetProcessTime();
    mpp_walk(mpp_ps4_vq, MPP_WALK_MAX, &w);
    uint64_t us = sceKernelGetProcessTime() - t0;
    int rc = g_mpp.on == 1 ? mpp_stats(&s) : -1;
    STAGE("MEMPOOL map: %u regions%s in %llu us: pooled %llu MB committed + %llu MB only reserved; direct %llu MB, flexible %llu MB",
          w.regions, w.complete ? "" : " (NOT complete)", (unsigned long long)us, (unsigned long long)(w.pool_committed >> 20),
          (unsigned long long)(w.pool_reserved >> 20), (unsigned long long)(w.direct >> 20), (unsigned long long)(w.flexible >> 20));
    for (uint32_t i = 0; i < w.nwin; i++)
        STAGE("MEMPOOL map 0x%llx..0x%llx: %llu KB committed in %u parts, %llu MB reserved, type %d%s prot 0x%x", (unsigned long long)w.w[i].lo,
              (unsigned long long)w.w[i].hi, (unsigned long long)(w.w[i].committed >> 10), w.w[i].parts,
              (unsigned long long)(w.w[i].reserved >> 20), w.w[i].type, w.w[i].type == -2 ? " (several)" : "", (unsigned)w.w[i].prot);
    if (g_mpp.on == 1) STAGE("MEMPOOL blocks: 0x%08x free %d flushed + %d cached, used %d + %d (64 KB each): free %u MB; %s the map", (unsigned)rc, s.free_flushed,
          s.free_cached, s.used_flushed, s.used_cached, rc ? 0u : mpp_free_mb(&s), !rc && mpp_agree(&s, w.pool_committed) ? "AGREES with" : "does NOT agree with");
}

static void arena_note(void);   // tail_scan.h: the free end of the display buffers' own block
static void mpp_io_tick(uint64_t now)
{
    if (!g_mpp.on || g_flips + g_vo_submit_flips < MPP_FIRST || now < g_mpp.next) return;
    if (g_mpp.on == 2) {   // the answers to two questions: is it a pool, and is there room behind the display buffers
        static const uint32_t again[3] = { 120u, 240u, 0u };
        mpp_buffers();
        if (!g_mpp.walks) mpp_look();
        arena_note();
        g_mpp.next = now + again[g_mpp.walks] * 1000000ull;
        if (++g_mpp.walks == 3u) g_mpp.on = 0;
        return;
    }
    g_mpp.next = now + 500000ull;
    if (!g_mpp.walks) {
        mpp_functions();
        mpp_buffers();
        STAGE("MEMPOOL DirectMemory free 64K 0x%zx 2M 0x%zx of 0x%zx, FlexibleMemory free 0x%zx", dm_avail(0x10000u), dm_avail(0x200000u),
              (size_t)sceKernelGetDirectMemorySize(), mp_flex_av());
    }
    if (now >= g_mpp.walk_at && g_mpp.walks < 4u) {   // at once, after 1, 4 and 10 minutes
        static const uint32_t after[4] = { 60u, 180u, 360u, 0u };
        mpp_look();
        g_mpp.walk_at = now + (uint64_t)after[g_mpp.walks++] * 1000000ull;
    }
    MppStats s;
    g_mpp.rc = mpp_stats(&s);
    if (g_mpp.rc != 0 || (!s.free_flushed && !s.free_cached && !s.used_flushed && !s.used_cached)) {
        STAGE("MEMPOOL: no block counts (0x%08x): %s", (unsigned)g_mpp.rc, !g_mpp.stats ? "the call is not there" : g_mpp.rc
              ? "the call refuses" : "the title has no memory pool");
        g_mpp.on = 0;
        return;
    }
    uint32_t mb = mpp_free_mb(&s);
    int less = !g_mpp.samples || mb < g_mpp.least;
    if (less) g_mpp.least = mb;
    // a line when the least so far fell by 8 MB or more, and every 30 s
    if ((less && (!g_mpp.samples || g_mpp.last >= mb + 8u)) || g_mpp.samples % 60u == 0u) {
        if (g_mpp.printed++ < 80u)
            STAGE("MEMPOOL free %u MB (least so far %u MB, %u looks, frame %u)", mb, g_mpp.least, g_mpp.samples + 1u, g_flips + g_vo_submit_flips);
        g_mpp.last = g_mpp.least;
    }
    g_mpp.samples++;
}

static void mpp_boot(void)   // plugin_load
{
    static char t[16];
    if (!flag_fd_text(sceKernelOpen(LOG_DIR "/mempool_probe", 0, 0), t, sizeof(t))) {
        if (g_vs.dm_free < 2) g_mpp.on = 2;
        return;
    }
    if (t[0] == '0') return;
    g_mpp.on = 1;
    STAGE("MEMPOOL: on, read only, from frame %u", MPP_FIRST);
}
