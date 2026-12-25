// memprobe: read-only memory forensics for finding game DirectMemory the game holds but does not use.
// Off unless /data/bb_probe/memprobe_<TITLE> (or /data/bb_probe/memprobe for every title) exists. The file may hold
// words: "dmsize" also logs the game's sceKernelGetDirectMemorySize calls (one more libkernel hook), "scan" also
// samples whole-mapped CPU-readable arenas for an all-zero tail at the summaries (reads game memory, never writes).
// Nothing is allocated, mapped, released or changed for the game: the hooks only observe what already passes them.
// POOL lines (plugin_load and every summary): a read-only VirtualQuery walk of the whole address space (flags 1) marks the
// DirectMemory the game has mapped now; with the Map/BatchMap history it gives the allocated-but-not-seen-mapped runs, also
// for a pool the game took before the plugin loaded (no MpAlloc for it).
// Output: /data/bb_probe/mem-<TITLE>.txt (own file, own line cap: probe.log is cut to first/last 200 lines in traces).
// Included at the top of debug_hooks.h (outside the parts the host replay tests cut out of it). Hook bodies call it
// through MP_CALL(); without this header (host replay harness) debug_hooks.h defines MP_CALL as a no-op.
#pragma once

#define MP_CALL(x) do { if (g_mp_on) { x; } } while (0)

// Defined further down in debug_hooks.h.
static size_t dm_avail_range(long s, long e, size_t align, off_t *start_out);
static int crash_resolve_addr(uintptr_t addr, char *out, size_t out_sz);
static size_t total_shaved_bytes(void);
static int g_shave_n;
static Detour Detour_sceKernelVirtualQuery;   // scan: the original VirtualQuery, not our answer for shaved arenas
static int g_vquery_hooked;

/* mp core */
// Pure part (no kernel, no logging): bitmaps of 64 KB pages of the DirectMemory pool, the walk of the virtual address
// space through an injected VirtualQuery, the not-seen-mapped run computation and the log line formatting. Host tests
// compile this block alone (tools/tests/test_memprobe_pool.py).
#define MP_PAGE_SHIFT 16                          // 64 KB pages
#define MP_POOL_MAX 0x180000000ull                // 6 GB covers base (4.5-5 GB) and Pro (5.6 GB) pools
#define MP_BITS ((size_t)(MP_POOL_MAX >> MP_PAGE_SHIFT))
#define MP_RUNS 8
#define MP_WALK_MAX 16384u                        // VirtualQuery calls of one walk
#define MP_END_RC 0x8002000Du                     // ORBIS_KERNEL_ERROR_EACCES: nothing at or above (VirtualQuery flags 1, DirectMemoryQuery flags 1)

static uint8_t g_mp_ever_direct[MP_BITS / 8];   // 64 KB page ever mapped by Map(Named)DirectMemory(2)
static uint8_t g_mp_ever_batch[MP_BITS / 8];    // 64 KB page ever mapped by BatchMap(2) op 0 (map direct)
static uint8_t g_mp_ever_walk[MP_BITS / 8];     // 64 KB page seen mapped by any VA walk (cumulative)
static uint8_t g_mp_now[MP_BITS / 8];           // 64 KB page mapped at the last VA walk (cleared before each walk)
static uint8_t g_mp_alloc[MP_BITS / 8];         // 64 KB page wholly inside an allocation of the last DMQ walk
static uint8_t g_mp_alloc_ty[MP_BITS];          // its DirectMemoryQuery memory type

// Outward rounding: a partly covered page counts as mapped (never over-reports free memory). The Map hooks run on game
// threads while the walk runs on the flip thread, so a bit is set with an atomic or.
static void mp_mark(uint8_t *bm, long phys, size_t len)
{
    if (phys < 0 || !len) return;
    uint64_t s = (uint64_t)phys >> MP_PAGE_SHIFT;
    uint64_t e = ((uint64_t)phys + len + (1u << MP_PAGE_SHIFT) - 1u) >> MP_PAGE_SHIFT;
    if (e > MP_BITS) e = MP_BITS;
    for (uint64_t p = s; p < e; p++) __atomic_fetch_or(&bm[p >> 3], (uint8_t)(1u << (p & 7u)), __ATOMIC_RELAXED);
}

static inline int mp_bit(const uint8_t *bm, uint64_t p) { return (bm[p >> 3] >> (p & 7u)) & 1; }

// Inward rounding: only pages wholly inside the allocation count as allocated.
static void mp_mark_alloc(uint64_t phys, uint64_t len, int32_t type)
{
    uint64_t s = (phys + (1u << MP_PAGE_SHIFT) - 1u) >> MP_PAGE_SHIFT, e = (phys + len) >> MP_PAGE_SHIFT;
    if (e > MP_BITS) e = MP_BITS;
    for (uint64_t p = s; p < e; p++) { g_mp_alloc[p >> 3] |= (uint8_t)(1u << (p & 7u)); g_mp_alloc_ty[p] = (uint8_t)type; }
}

static inline int mp_ever_bit(uint64_t p)
{
    return mp_bit(g_mp_now, p) | mp_bit(g_mp_ever_walk, p) | mp_bit(g_mp_ever_direct, p) | mp_bit(g_mp_ever_batch, p);
}

// One answer of a VirtualQuery with flags = 1 (the region holding va, or the next one above it).
typedef struct { uint64_t start, end, phys; int direct, committed, pooled; } MpVq;
typedef int32_t (*MpVqFn)(uint64_t va, int flags, MpVq *out, void *ctx);
typedef struct {
    uint32_t regions, direct_regions;
    uint32_t pooled_regions;    // pooled regions are not mapped into the pool bitmap: their physical pages are unknown
    uint64_t direct_bytes, pooled_bytes, last_va;
    int32_t last_rc;
    int complete;               // 1 only when the walk ended by the query's "nothing above" answer (MP_END_RC)
    const char *why;
} MpWalk;

// Read-only walk of the virtual address space. Clears g_mp_now, then marks the physical range of every non-pooled
// DirectMemory region, committed or not (the safe direction). Pooled regions are only counted. Bounded (MP_WALK_MAX
// queries) and forward only (the next va is the region end, which must be above the va queried); anything else leaves
// complete = 0 and a reason.
static void mp_walk(MpVqFn fn, void *ctx, MpWalk *w)
{
    memset(w, 0, sizeof(*w));
    memset(g_mp_now, 0, sizeof(g_mp_now));
    uint64_t va = 0;
    for (uint32_t i = 0; i < MP_WALK_MAX; i++) {
        MpVq q;
        memset(&q, 0, sizeof(q));
        int32_t rc = fn(va, 1, &q, ctx);
        if (rc != 0) {
            w->last_rc = rc;
            w->complete = w->regions > 0 && (uint32_t)rc == MP_END_RC;
            w->why = !w->regions ? "first query failed" : w->complete ? "end" : "unexpected rc";
            return;
        }
        w->last_va = va;
        if (q.end <= q.start || q.end <= va) { w->why = "no forward progress"; return; }
        w->regions++;
        if (q.pooled) {
            w->pooled_regions++;
            w->pooled_bytes += q.end - q.start;
        } else if (q.direct) {   // committed or not: an uncommitted direct region may still hold its pages
            w->direct_regions++;
            w->direct_bytes += q.end - q.start;
            mp_mark(g_mp_now, (long)q.phys, (size_t)(q.end - q.start));
        }
        va = q.end;
    }
    w->why = "iteration cap";
}

typedef struct { uint64_t start, len; int32_t type; uint32_t pad; } MpRun;   // physical bytes
typedef struct {
    uint64_t pool_pages, alloc_pages, now_pages, ever_pages, never_pages;      // never = allocated and never mapped
    uint64_t never_bytes[2];                                                    // [0] any alignment, [1] 2 MB aligned runs
    MpRun runs[2][MP_RUNS];                                                     // largest first
    uint32_t nruns[2];
} MpPoolRes;

static void mp_run_add(MpRun *out, uint32_t *n, uint64_t start, uint64_t len, int32_t type)
{
    uint32_t i = *n < MP_RUNS ? *n : MP_RUNS - 1u;
    if (*n >= MP_RUNS && out[i].len >= len) return;
    if (*n < MP_RUNS) (*n)++;
    while (i > 0 && out[i - 1].len < len) { out[i] = out[i - 1]; i--; }
    out[i].start = start; out[i].len = len; out[i].type = type; out[i].pad = 0;
}

// Runs of allocated pages that were never mapped, one DirectMemoryQuery type per run, trimmed to align_pages.
static void mp_runs_scan(uint64_t npages, uint64_t align_pages, MpRun *out, uint32_t *n, uint64_t *total)
{
    uint64_t rs = 0;
    int in = 0;
    int32_t rt = 0;
    for (uint64_t p = 0; p <= npages; p++) {
        int cond = p < npages && mp_bit(g_mp_alloc, p) && !mp_ever_bit(p);
        int32_t ty = cond ? (int32_t)g_mp_alloc_ty[p] : 0;
        if (in && (!cond || ty != rt)) {
            uint64_t a = (rs + align_pages - 1u) / align_pages * align_pages, b = p / align_pages * align_pages;
            if (b > a) {
                *total += (b - a) << MP_PAGE_SHIFT;
                mp_run_add(out, n, a << MP_PAGE_SHIFT, (b - a) << MP_PAGE_SHIFT, rt);
            }
            in = 0;
        }
        if (!in && cond) { in = 1; rs = p; rt = ty; }
    }
}

// Pool-wide numbers from g_mp_now, the cumulative bitmaps and g_mp_alloc (call after mp_walk and the DMQ walk).
static void mp_pool_calc(uint64_t pool_bytes, MpPoolRes *r)
{
    memset(r, 0, sizeof(*r));
    uint64_t np = pool_bytes >> MP_PAGE_SHIFT;
    if (np > MP_BITS) np = MP_BITS;
    r->pool_pages = np;
    for (uint64_t p = 0; p < np; p++) {
        int al = mp_bit(g_mp_alloc, p), ev = mp_ever_bit(p);
        r->alloc_pages += (uint64_t)al;
        r->now_pages += (uint64_t)mp_bit(g_mp_now, p);
        r->ever_pages += (uint64_t)ev;
        if (al && !ev) r->never_pages++;
    }
    mp_runs_scan(np, 1u, r->runs[0], &r->nruns[0], &r->never_bytes[0]);
    mp_runs_scan(np, 32u, r->runs[1], &r->nruns[1], &r->never_bytes[1]);   // 2 MB = 32 pages
}

// The walk and the DirectMemoryQuery walk can each be partial: the line says so, so a number is never read as proof.
static int mp_walk_ok(const MpWalk *w, int dmq_ok) { return w->complete && dmq_ok && !w->pooled_regions; }
static int mp_fmt_pool(char *o, size_t n, const char *tag, const MpWalk *w, int dmq_ok, const MpPoolRes *r)
{
    int ok = mp_walk_ok(w, dmq_ok);
    return snprintf(o, n, "POOL %s: %s | mapped now %llu MiB, ever %llu MiB, allocated but not seen mapped since plugin load "
                    "%llu MiB (2M-aligned %llu MiB) | alloc %llu MiB of pool %llu MiB | walk %s, pooled %u, DMQ %s", tag,
                    ok ? "complete" : "INCOMPLETE, NOT PROOF OF FREE MEMORY",
                    (unsigned long long)(r->now_pages >> 4), (unsigned long long)(r->ever_pages >> 4),
                    (unsigned long long)(r->never_bytes[0] >> 20), (unsigned long long)(r->never_bytes[1] >> 20),
                    (unsigned long long)(r->alloc_pages >> 4), (unsigned long long)(r->pool_pages >> 4),
                    w->complete ? "complete" : "INCOMPLETE", w->pooled_regions, dmq_ok ? "complete" : "INCOMPLETE");
}

// The details of both walks, on a line of their own so that no line outgrows the mp_log buffer.
static int mp_fmt_walk(char *o, size_t n, const char *tag, const MpWalk *w, int dmq_ok, int32_t dmq_rc)
{
    return snprintf(o, n, "POOL %s walk detail: %s | VA walk %s (%s, regions %u, direct %u/%llu KB, pooled %u/%llu KB, last rc "
                    "0x%08x at 0x%llx) | DMQ %s (last rc 0x%08x)", tag,
                    mp_walk_ok(w, dmq_ok) ? "complete" : "INCOMPLETE, NOT PROOF OF FREE MEMORY",
                    w->complete ? "complete" : "INCOMPLETE", w->why ? w->why : "?", w->regions, w->direct_regions,
                    (unsigned long long)(w->direct_bytes >> 10), w->pooled_regions, (unsigned long long)(w->pooled_bytes >> 10),
                    (unsigned)w->last_rc, (unsigned long long)w->last_va, dmq_ok ? "complete" : "INCOMPLETE", (unsigned)dmq_rc);
}

static int mp_fmt_run(char *o, size_t n, const char *tag, int two_m, uint32_t i, const MpRun *run, int ok)
{
    return snprintf(o, n, "POOL %s not-seen-mapped run %s #%u: phys 0x%llx len 0x%llx (%llu MiB) DMQ type %d%s", tag,
                    two_m ? "2M" : "any", i + 1u, (unsigned long long)run->start, (unsigned long long)run->len,
                    (unsigned long long)(run->len >> 20), (int)run->type, ok ? "" : " [walk INCOMPLETE]");
}
/* end mp core */

#define MP_ALLOC_MAX 256
#define MP_LINES_MAX 4000
#define MP_AVAIL_LOG 64
#define MP_DMSIZE_LOG 16

typedef struct {
    long phys;
    size_t len;
    size_t align;
    void *caller;
    uintptr_t va;              // VA of a whole-range MapDirectMemory of this allocation (0: none seen)
    int prot;
    int type;
    uint32_t flip_alloc;
    uint32_t flip_release;     // 0 = alive
    uint32_t seq;
    uint32_t map_calls;        // MapDirectMemory calls that fell inside
    uint32_t bm_calls;         // BatchMap op-0 entries that fell inside
} MpAlloc;

static int g_mp_on = 0, g_mp_dmsize = 0, g_mp_scan = 0;
static size_t g_mp_dm = 0;
static MpAlloc g_mp_allocs[MP_ALLOC_MAX];
static volatile uint32_t g_mp_nalloc = 0;
static volatile uint32_t g_mp_seq = 0;
static volatile uint32_t g_mp_lines = 0;
static volatile uint32_t g_mp_lock = 0;
static volatile uint32_t g_mp_avail_n = 0, g_mp_dmsize_n = 0, g_mp_flexq_n = 0;
static uint64_t g_mp_bm_bytes[8];               // BatchMap bytes by operation (0..6, 7 = other)
static uint32_t g_mp_bm_ops[8];
static uintptr_t g_mp_own_lo = 0, g_mp_own_hi = 0;   // our own text mapping: calls from here are not the game's
static uint32_t g_mp_next_summary = 120;

static void mp_log(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static void mp_log(const char *fmt, ...)
{
    if (!g_mp_on || g_in_crash) return;
    char buf[340];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    uint64_t us = sceKernelGetProcessTime();
    int got = 0;
    for (int sp = 0; sp < 50000; sp++)
        if (!__atomic_exchange_n(&g_mp_lock, 1u, __ATOMIC_ACQUIRE)) { got = 1; break; }
    static char line[460], path[64];
    int n = snprintf(line, sizeof(line), "%5llu.%03llu f:%u s:%u %s\n", (unsigned long long)(us / 1000000ull),
                     (unsigned long long)(us / 1000ull % 1000ull), g_flips, g_mp_seq, buf);
    if (n <= 0) { if (got) __atomic_store_n(&g_mp_lock, 0u, __ATOMIC_RELEASE); return; }
    if ((size_t)n >= sizeof(line)) n = (int)sizeof(line) - 1;
    uint32_t cur = __atomic_fetch_add(&g_mp_lines, 1u, __ATOMIC_ACQ_REL);
    if (cur < MP_LINES_MAX) {
        snprintf(path, sizeof(path), LOG_DIR "/mem-%s.txt", g_title_id);
        int fd = sceKernelOpen(path, cur == 0 ? 0x601 : 0x209, 0666);
        if (fd >= 0) {
            sceKernelWrite(fd, line, (size_t)n);
            if (cur + 1 == MP_LINES_MAX) sceKernelWrite(fd, "(memprobe line limit reached)\n", 30);
            sceKernelClose(fd);
        }
    }
    if (got) __atomic_store_n(&g_mp_lock, 0u, __ATOMIC_RELEASE);
}

static int mp_is_own(void *caller)
{
    uintptr_t c = (uintptr_t)caller;
    return g_mp_own_lo && c >= g_mp_own_lo && c < g_mp_own_hi;
}

static void mp_caller_str(void *caller, char *out, size_t n)
{
    if (!crash_resolve_addr((uintptr_t)caller, out, n)) snprintf(out, n, "%p", caller);
}

static size_t mp_flex_av(void)
{
    size_t fa = 0;
    if (((int32_t (*)(size_t *))(void *)sceKernelAvailableFlexibleMemorySize)(&fa) != 0) return (size_t)-1;
    return fa;
}

static MpAlloc *mp_find(long phys)
{
    uint32_t n = __atomic_load_n(&g_mp_nalloc, __ATOMIC_ACQUIRE);
    for (uint32_t i = 0; i < n && i < MP_ALLOC_MAX; i++) {
        MpAlloc *a = &g_mp_allocs[i];
        if (!a->flip_release && phys >= a->phys && phys < a->phys + (long)a->len) return a;
    }
    return NULL;
}

// DirectMemory metadata walk (sceKernelDirectMemoryQuery, flag 1 = next chunk at or after pos): what is allocated before
// our hooks (e.g. 384 MB below the first logged allocation of CUSA13323 / CUSA11456) and the layout at the summaries.
typedef struct { uint64_t start, end; int32_t type; uint32_t pad; } MpDmq;
_Static_assert(sizeof(MpDmq) == 24, "DirectMemoryQuery ABI");
// Free holes = gaps between the chunks the walk returns (AvailableDirectMemorySize answers only the largest free
// piece, shadPS4 model): sum and largest hole for 16 KB, 64 KB and 2 MB alignment, next to the Available answers.
static void mp_hole(uint64_t s, uint64_t e, uint64_t sum[3], uint64_t big[3], uint32_t *holes)
{
    static const uint64_t al[3] = { 0x4000u, 0x10000u, 0x200000u };
    if (e <= s) return;
    (*holes)++;
    for (int k = 0; k < 3; k++) {
        uint64_t a = (s + al[k] - 1u) & ~(al[k] - 1u), b = e & ~(al[k] - 1u);
        if (b > a) { sum[k] += b - a; if (b - a > big[k]) big[k] = b - a; }
    }
}

static int32_t g_mp_dmq_rc = 0;   // the rc that ended the last DMQ walk
static int g_mp_dmq_ok = 0;   // the last DMQ walk reached the end of the pool (g_mp_alloc is whole)
static void mp_dmq(const char *tag)
{
    memset(g_mp_alloc, 0, sizeof(g_mp_alloc));
    memset(g_mp_alloc_ty, 0, sizeof(g_mp_alloc_ty));
    uint64_t pos = 0, used = 0, sum[3] = {0, 0, 0}, big[3] = {0, 0, 0};
    uint32_t n = 0, holes = 0, logged = 0;
    int32_t r = 0;
    for (; n < 8192 && pos < g_mp_dm; n++) {
        MpDmq q;
        memset(&q, 0, sizeof(q));
        r = sceKernelDirectMemoryQuery((off_t)pos, 1, &q, sizeof(q));
        if (r != 0) break;
        if (q.end <= pos || q.start >= q.end || q.end > g_mp_dm || q.start < pos) { r = -1; break; }
        mp_hole(pos, q.start, sum, big, &holes);
        used += q.end - q.start;
        mp_mark_alloc(q.start, q.end - q.start, q.type);
        if ((q.end - q.start >= 0x100000u || n < 24) && logged < 64) {
            logged++;
            mp_log("DMQ %s #%u 0x%llx..0x%llx (%llu KB) type %d", tag, n, (unsigned long long)q.start,
                   (unsigned long long)q.end, (unsigned long long)((q.end - q.start) >> 10), q.type);
        }
        pos = q.end;
    }
    // The walk ends by sceKernelDirectMemoryQuery's "nothing at or above" answer (MP_END_RC, EACCES) or by reaching the
    // pool end; any other nonzero rc is a failure and the allocation bitmap is partial.
    int complete = (n < 8192) && (r == 0 ? pos >= g_mp_dm : (uint32_t)r == MP_END_RC);
    g_mp_dmq_ok = complete;
    g_mp_dmq_rc = r;
    if (complete && pos < g_mp_dm) mp_hole(pos, g_mp_dm, sum, big, &holes);
    mp_log("DMQ %s end: %u chunks%s, used 0x%llx of 0x%zx, last rc 0x%08x, flex_av 0x%zx", tag, n,
           complete ? "" : " (walk INCOMPLETE: holes below are partial)", (unsigned long long)used, g_mp_dm, (unsigned)r,
           mp_flex_av());
    mp_log("HOLES %s: %u holes | sum/largest 16K 0x%llx/0x%llx 64K 0x%llx/0x%llx 2M 0x%llx/0x%llx | Available largest "
           "16K 0x%zx 64K 0x%zx 2M 0x%zx", tag, holes,
           (unsigned long long)sum[0], (unsigned long long)big[0], (unsigned long long)sum[1], (unsigned long long)big[1],
           (unsigned long long)sum[2], (unsigned long long)big[2],
           dm_avail_range(0, (long)g_mp_dm, 0x4000u, NULL), dm_avail_range(0, (long)g_mp_dm, 0x10000u, NULL),
           dm_avail_range(0, (long)g_mp_dm, 0x200000u, NULL));
}

// Whole words only ("noscan" or "scanX" do not switch scan on); separators: anything but a letter, digit or '_'.
static int mp_word_ch(char c) { return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_'; }
static int mp_has_word(const char *body, const char *w)
{
    size_t n = strlen(w);
    for (const char *s = body; (s = strstr(s, w)) != NULL; s++) {
        if ((s == body || !mp_word_ch(s[-1])) && !mp_word_ch(s[n])) return 1;
    }
    return 0;
}

static void mp_pool(const char *tag);
static void mp_init(void)
{
    char path[64], body[64];
    int fd = -1;
    snprintf(path, sizeof(path), LOG_DIR "/memprobe_%s", g_title_id);
    fd = sceKernelOpen(path, 0, 0);
    if (fd < 0) fd = sceKernelOpen(LOG_DIR "/memprobe", 0, 0);
    if (fd < 0) return;
    memset(body, 0, sizeof(body));
    sceKernelRead(fd, body, sizeof(body) - 1);
    sceKernelClose(fd);
    g_mp_dmsize = mp_has_word(body, "dmsize");
    g_mp_scan = mp_has_word(body, "scan");
    g_mp_dm = sceKernelGetDirectMemorySize();
    if (g_mp_dm > MP_POOL_MAX) g_mp_dm = MP_POOL_MAX;
    OrbisKernelVirtualQueryInfo vq;
    memset(&vq, 0, sizeof(vq));
    if (sceKernelVirtualQuery((const void *)(uintptr_t)&mp_init, 0, &vq, sizeof(vq)) == 0) {
        g_mp_own_lo = (uintptr_t)vq.unk01;
        g_mp_own_hi = (uintptr_t)vq.unk02;
    }
    g_mp_on = 1;
    mp_log("memprobe on: title %s dm 0x%zx flex_av 0x%zx dmsize %d scan %d own text 0x%lx..0x%lx", g_title_id, g_mp_dm,
           mp_flex_av(), g_mp_dmsize, g_mp_scan, (unsigned long)g_mp_own_lo, (unsigned long)g_mp_own_hi);
    mp_dmq("plugin_load");
    mp_pool("plugin_load");
}

static void mp_on_alloc(int32_t r, long phys, long s, long e, size_t len, size_t align, int type, void *caller)
{
    if (!g_mp_on) return;
    uint32_t seq = __atomic_add_fetch(&g_mp_seq, 1u, __ATOMIC_ACQ_REL);
    if (r == 0) {
        uint32_t i = __atomic_fetch_add(&g_mp_nalloc, 1u, __ATOMIC_ACQ_REL);
        if (i < MP_ALLOC_MAX) {
            MpAlloc *a = &g_mp_allocs[i];
            memset(a, 0, sizeof(*a));
            a->phys = phys; a->len = len; a->align = align; a->type = type; a->caller = caller;
            a->flip_alloc = g_flips; a->seq = seq;
        }
    }
    if (len >= 0x100000u || r != 0) {
        char c[96];
        mp_caller_str(caller, c, sizeof(c));
        mp_log("ALLOC #%u r=0x%08x len=0x%zx al=0x%zx type %d range 0x%lx..0x%lx phys 0x%lx caller %s | free 2M 0x%zx flex 0x%zx",
               g_mp_nalloc, (unsigned)r, len, align, type, s, e, r == 0 ? phys : 0L, c,
               dm_avail_range(0, (long)g_mp_dm, 0x200000u, NULL), len >= 0x1000000u ? mp_flex_av() : 0u);
    }
}

static void mp_on_release(long start, size_t len, int32_t r)
{
    if (!g_mp_on || r != 0) return;
    __atomic_add_fetch(&g_mp_seq, 1u, __ATOMIC_ACQ_REL);
    uint32_t n = __atomic_load_n(&g_mp_nalloc, __ATOMIC_ACQUIRE);
    for (uint32_t i = 0; i < n && i < MP_ALLOC_MAX; i++) {
        MpAlloc *a = &g_mp_allocs[i];
        if (!a->flip_release && a->phys >= start && a->phys + (long)a->len <= start + (long)len) {
            a->flip_release = g_flips ? g_flips : 1u;
            if (a->len >= 0x100000u)
                mp_log("RELEASE alloc seq %u phys 0x%lx len 0x%zx (lived f%u..f%u, maps %u, batch %u)", a->seq, a->phys,
                       a->len, a->flip_alloc, g_flips, a->map_calls, a->bm_calls);
        }
    }
}

static void mp_on_map(int32_t r, long phys, size_t len, uintptr_t va, int prot, void *caller)
{
    if (!g_mp_on || r != 0) return;
    __atomic_add_fetch(&g_mp_seq, 1u, __ATOMIC_ACQ_REL);
    mp_mark(g_mp_ever_direct, phys, len);
    MpAlloc *a = mp_find(phys);
    if (a) {
        a->map_calls++;
        if (phys == a->phys && len == a->len && !a->va) { a->va = va; a->prot = prot; }
    }
    if (len >= 0x1000000u || (a && a->map_calls == 2)) {
        char c[96];
        mp_caller_str(caller, c, sizeof(c));
        mp_log("MAP phys 0x%lx len 0x%zx va 0x%lx prot 0x%x %s (alloc seq %u, map #%u) caller %s", phys, len,
               (unsigned long)va, prot, a ? (phys == a->phys && len == a->len ? "whole" : "part") : "no-alloc",
               a ? a->seq : 0u, a ? a->map_calls : 0u, c);
    }
}

// BatchMap entry layout as in debug_hooks.h (OrbisBatchMapEntry): start, offset, length, protection, type, op.
static void mp_on_batch(const void *entries, int num_entries, int n_done, int32_t r, void *caller)
{
    if (n_done > num_entries) n_done = num_entries;   // *numOut may be stale on an early refusal
    if (!g_mp_on || !entries || n_done <= 0) return;
    __atomic_add_fetch(&g_mp_seq, 1u, __ATOMIC_ACQ_REL);
    const uint8_t *p = (const uint8_t *)entries;
    for (int i = 0; i < n_done && i < 4096; i++, p += 0x20) {
        long off = *(const long *)(p + 8);
        size_t len = *(const size_t *)(p + 16);
        int op = *(const int32_t *)(p + 28);
        int k = (op >= 0 && op < 7) ? op : 7;
        g_mp_bm_ops[k]++;
        g_mp_bm_bytes[k] += len;
        if (op == 0) {
            mp_mark(g_mp_ever_batch, off, len);
            MpAlloc *a = mp_find(off);
            if (a && ++a->bm_calls == 1) {
                char c[96];
                mp_caller_str(caller, c, sizeof(c));
                mp_log("BATCH first map into alloc seq %u (phys 0x%lx len 0x%zx type %d): off 0x%lx len 0x%zx r=0x%08x caller %s",
                       a->seq, a->phys, a->len, a->type, off, len, (unsigned)r, c);
            }
        }
    }
}

// Raw answer (before our 8 MB / canvas reserve changes it): does the game size arenas from it, and when.
static void mp_on_avail(int32_t r, off_t s, off_t e, size_t align, off_t start, size_t size, void *caller)
{
    if (!g_mp_on) return;
    uint32_t seq = __atomic_add_fetch(&g_mp_seq, 1u, __ATOMIC_ACQ_REL);
    uint32_t n = __atomic_add_fetch(&g_mp_avail_n, 1u, __ATOMIC_ACQ_REL);
    if (n <= MP_AVAIL_LOG) {
        char c[96];
        mp_caller_str(caller, c, sizeof(c));
        mp_log("AVAIL #%u seq %u range 0x%lx..0x%lx al 0x%zx -> r=0x%08x start 0x%lx size 0x%zx caller %s", n, seq,
               (long)s, (long)e, align, (unsigned)r, (long)start, size, c);
    }
}

static void mp_on_dmsize(size_t v, void *caller)
{
    if (!g_mp_on || mp_is_own(caller)) return;
    uint32_t seq = __atomic_add_fetch(&g_mp_seq, 1u, __ATOMIC_ACQ_REL);
    uint32_t n = __atomic_add_fetch(&g_mp_dmsize_n, 1u, __ATOMIC_ACQ_REL);
    if (n <= MP_DMSIZE_LOG) {
        char c[96];
        mp_caller_str(caller, c, sizeof(c));
        mp_log("DMSIZE #%u seq %u -> 0x%zx caller %s (allocs so far %u)", n, seq, v, c, g_mp_nalloc);
    }
}

// All-zero tail of a whole-mapped CPU-readable allocation: 8 qwords per 64 KB page, from the top down, until a page
// with a nonzero word. Every 2 MB is checked with VirtualQuery first (still DirectMemory, CPU-readable), so an unmapped
// or GPU-only range is never read. A zero tail is a hint, not proof (cleared render targets are zero too).
#define MP_SCAN_PAGES_MAX 65536u
static int32_t mp_vquery_flags(const void *va, int flags, OrbisKernelVirtualQueryInfo *vq)
{
    if (g_vquery_hooked)
        return ((int32_t (*)(const void *, int, OrbisKernelVirtualQueryInfo *, size_t))Detour_sceKernelVirtualQuery.StubPtr)(
            va, flags, vq, sizeof(*vq));
    return sceKernelVirtualQuery(va, flags, vq, sizeof(*vq));
}
static int32_t mp_vquery_raw(const void *va, OrbisKernelVirtualQueryInfo *vq) { return mp_vquery_flags(va, 0, vq); }

// MpVqFn over the real call: flags 1 = the region holding va or the next one above. vq.offset is the physical offset of
// the region start (as debug_hooks.h sets it for shaved arenas), unk01/unk02 its first and end address.
static int32_t mp_walk_vq(uint64_t va, int flags, MpVq *o, void *ctx)
{
    (void)ctx;
    OrbisKernelVirtualQueryInfo vq;
    memset(&vq, 0, sizeof(vq));
    int32_t rc = mp_vquery_flags((const void *)(uintptr_t)va, flags, &vq);
    if (rc != 0) return rc;
    o->start = (uint64_t)(uintptr_t)vq.unk01;
    o->end = (uint64_t)(uintptr_t)vq.unk02;
    o->phys = (uint64_t)vq.offset;
    o->direct = vq.isDirectMemory;
    o->committed = vq.isCommitted;
    o->pooled = vq.isPooledMemory;
    return 0;
}

// Pool-wide view: what is mapped now (VA walk), ever (walk, Map hooks, BatchMap hooks) and allocated but not seen mapped
// since plugin load (allocation from the latest mp_dmq walk). Read-only, static buffers only.
static MpWalk g_mp_walk;
static MpPoolRes g_mp_res;
static void mp_pool(const char *tag)
{
    mp_walk(mp_walk_vq, NULL, &g_mp_walk);
    for (size_t i = 0; i < sizeof(g_mp_ever_walk); i++) g_mp_ever_walk[i] |= g_mp_now[i];
    mp_pool_calc(g_mp_dm, &g_mp_res);
    char buf[330];
    mp_fmt_pool(buf, sizeof(buf), tag, &g_mp_walk, g_mp_dmq_ok, &g_mp_res);
    mp_log("%s", buf);
    mp_fmt_walk(buf, sizeof(buf), tag, &g_mp_walk, g_mp_dmq_ok, g_mp_dmq_rc);
    mp_log("%s", buf);
    int ok = mp_walk_ok(&g_mp_walk, g_mp_dmq_ok);
    for (int k = 0; k < 2; k++)
        for (uint32_t i = 0; i < g_mp_res.nruns[k]; i++) {
            mp_fmt_run(buf, sizeof(buf), tag, k, i, &g_mp_res.runs[k][i], ok);
            mp_log("%s", buf);
        }
}

static size_t mp_zero_tail(const MpAlloc *a, uint32_t *pages_read)
{
    if (!a->va || !(a->prot & 0x1)) return (size_t)-1;
    size_t pages = a->len >> MP_PAGE_SHIFT;
    size_t zero = 0;
    uintptr_t checked_lo = 0;
    for (size_t pg = pages; pg-- > 0;) {
        if (*pages_read >= MP_SCAN_PAGES_MAX) break;   // the budget of one summary, checked per page
        uintptr_t va = a->va + (pg << MP_PAGE_SHIFT);
        if (!checked_lo || va < checked_lo) {
            OrbisKernelVirtualQueryInfo vq;
            memset(&vq, 0, sizeof(vq));
            if (mp_vquery_raw((const void *)va, &vq) != 0 || !vq.isDirectMemory || !vq.isCommitted ||
                vq.isPooledMemory || !(vq.unk04 & 0x1) || (uintptr_t)vq.unk01 > va)
                return zero ? (zero << MP_PAGE_SHIFT) : (size_t)-2;
            checked_lo = (uintptr_t)vq.unk01 > (va & ~(uintptr_t)0x1FFFFF) ? (uintptr_t)vq.unk01 : (va & ~(uintptr_t)0x1FFFFF);
        }
        const volatile uint64_t *w = (const volatile uint64_t *)va;
        uint64_t acc = 0;
        for (int k = 0; k < 8; k++) acc |= w[k * 1024];   // 8 KB apart
        (*pages_read)++;
        if (acc) break;
        zero++;
    }
    return zero << MP_PAGE_SHIFT;
}

static void mp_summary(const char *why)
{
    mp_pool(why);
    mp_log("SUMMARY %s: allocs %u, free 64K 0x%zx 2M 0x%zx, flex_av 0x%zx, avail queries %u, dmsize calls %u, shaves %d (0x%zx)",
           why, g_mp_nalloc, dm_avail_range(0, (long)g_mp_dm, 0x10000u, NULL), dm_avail_range(0, (long)g_mp_dm, 0x200000u, NULL),
           mp_flex_av(), g_mp_avail_n, g_mp_dmsize_n, g_shave_n, total_shaved_bytes());
    mp_log("SUMMARY %s: BatchMap ops map %u (0x%llx) unmap %u (0x%llx) protect %u map_flex %u type_prot %u other %u",
           why, g_mp_bm_ops[0], (unsigned long long)g_mp_bm_bytes[0], g_mp_bm_ops[1], (unsigned long long)g_mp_bm_bytes[1],
           g_mp_bm_ops[2], g_mp_bm_ops[3], g_mp_bm_ops[4], g_mp_bm_ops[5] + g_mp_bm_ops[6] + g_mp_bm_ops[7]);
    uint32_t n = __atomic_load_n(&g_mp_nalloc, __ATOMIC_ACQUIRE);
    uint32_t scan_pages = 0;
    for (uint32_t i = 0; i < n && i < MP_ALLOC_MAX; i++) {
        const MpAlloc *a = &g_mp_allocs[i];
        if (a->flip_release || a->len < 0x400000u) continue;
        uint64_t s = (uint64_t)a->phys >> MP_PAGE_SHIFT, e = ((uint64_t)a->phys + a->len) >> MP_PAGE_SHIFT;
        if (e > MP_BITS) e = MP_BITS;
        uint64_t dir = 0, bat = 0, none = 0, top_none = 0, run = 0, best = 0;
        int top = 1;
        for (uint64_t p = e; p-- > s;) {
            int d = mp_bit(g_mp_ever_direct, p), b = mp_bit(g_mp_ever_batch, p);
            dir += d; bat += b;
            if (!d && !b) { none++; run++; if (run > best) best = run; if (top) top_none++; }
            else { run = 0; top = 0; }
        }
        char zt[48] = "-";
        if (g_mp_scan && a->len >= 0x1000000u && scan_pages < MP_SCAN_PAGES_MAX) {
            size_t z = mp_zero_tail(a, &scan_pages);
            if (z == (size_t)-1) snprintf(zt, sizeof(zt), "no-cpu-map");
            else if (z == (size_t)-2) snprintf(zt, sizeof(zt), "vq-refused");
            else snprintf(zt, sizeof(zt), "0x%zx", z);
        }
        mp_log("ARENA seq %u phys 0x%lx len 0x%zx (%zu MB) type %d al 0x%zx f%u va 0x%lx prot 0x%x | maps %u batch %u | "
               "ever mapped direct %llu MB batch %llu MB, never %llu MB, never at top %llu MB, longest never run %llu MB | zero tail %s",
               a->seq, a->phys, a->len, a->len >> 20, a->type, a->align, a->flip_alloc, (unsigned long)a->va, a->prot,
               a->map_calls, a->bm_calls, (unsigned long long)(dir >> 4), (unsigned long long)(bat >> 4),
               (unsigned long long)(none >> 4), (unsigned long long)(top_none >> 4), (unsigned long long)(best >> 4), zt);
    }
    if (g_mp_scan) mp_log("SUMMARY %s: zero-tail scan read %u pages", why, scan_pages);
}

// Flip thread, once per frame: summaries at frames 120, 1800 (~1 min at 30 fps), 9000 (~5 min), then every 18000.
static void mp_tick(uint32_t flips)
{
    if (!g_mp_on || flips < g_mp_next_summary) return;
    char why[24];
    snprintf(why, sizeof(why), "f%u", flips);
    mp_dmq(why);
    mp_summary(why);
    g_mp_next_summary = g_mp_next_summary < 1800 ? 1800 : (g_mp_next_summary < 9000 ? 9000 : g_mp_next_summary + 18000);
}

static Detour Detour_mp_dmsize;
static int g_mp_dmsize_hooked = 0;
static size_t mp_dmsize_hook(void)
{
    size_t v = ((size_t (*)(void))(Detour_mp_dmsize.StubPtr))();
    mp_on_dmsize(v, __builtin_return_address(0));
    return v;
}

// debug_hooks_install(), after crash_load_modules() (caller names need the module list).
static void mp_install(void)
{
    mp_init();
    if (g_mp_on && g_mp_dmsize && !g_mp_dmsize_hooked &&
        vcfg_hook_install(&Detour_mp_dmsize, (uint64_t)(uintptr_t)&sceKernelGetDirectMemorySize,
                          (void *)&mp_dmsize_hook, "sceKernelGetDirectMemorySize")) {
        g_mp_dmsize_hooked = 1;
        mp_log("GetDirectMemorySize logger installed");
    }
}

static void mp_remove(void)
{
    if (g_mp_dmsize_hooked) { Detour_RestoreFunction(&Detour_mp_dmsize); g_mp_dmsize_hooked = 0; }
}
