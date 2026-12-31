// SF_FAST: a pool of system flexible memory (sysflex.h) that the GPU reads and writes at full speed.
// Flexible memory is mapped cached and coherent for the CPU (type 0, WB_ONION): the GPU reaches it over the coherent bus, and
// the canvas took 17 ms on it instead of 5 to 9 (console, 2026-12-24). The creator's pool is the same kind of memory mapped as
// type 3 (WC_GARLIC). This tries to get type 3 for ours, one way after the other: first on a small piece that nobody uses, then,
// with the way that worked, on the whole pool. A way that is refused leaves nothing mapped, and in the end there is the pool as
// before. Every return code and what the system then says about the memory go to the log.
// Off unless /data/bb_probe/sysflex_fast exists: "1" = all ways in their order; names of ways (tp3 cpu3 bm3 tp10 own) = only
// those; "log" beside them = only the small piece, the pool stays as it is; "0" = off.
// Runs on the pool's own thread (sfp_open), before the first byte is written and before any GPU command knows the pool.
#pragma once
/* sff core (pure: tools/tests/test_sf_fast.py) */
enum { SFF_TP3 = 0,   // sceKernelMtypeprotect to type 3
       SFF_CPU3,      // mapped for the CPU alone, GPU access comes with the type
       SFF_BM3,       // the same request through sceKernelBatchMap (operation 4)
       SFF_TP10,      // type 10 (WB_GARLIC): cached for the CPU, the fast bus for the GPU
       SFF_OWN,       // a physhm object of type 3 made by the title's own process: paid out of the title's FlexibleMemory
       SFF_N };
#define SFF_PIECE 0x100000ull            // the small piece: 1 MB
#define SFF_KEEP_PIECE 0x100000ull       // own: FlexibleMemory left to the title beside the piece (it is back after some ms)
#define SFF_KEEP_POOL 0x3000000ull       // own: and beside the whole pool (sysflex.h MP_OWN_SPARE says why)
static uint64_t sff_keep = SFF_KEEP_POOL;   // ... or what the title's note says (x3_least.h)
#define SFF_PAT 0x5AFE0000u
typedef struct { uint64_t start, end; int prot, type, flex; } SffVq;
typedef struct {
    int (*map)(void **va, uint64_t len, int prot, uint64_t hint);          // system flexible memory
    int (*unmap)(void *va, uint64_t len);
    int (*type_prot)(void *va, uint64_t len, int type, int prot);          // -1: this system does not have it
    int (*batch_type)(void *va, uint64_t len, int type, int prot);
    int (*own)(void **va, uint64_t len, char *why, int whyn);              // maps 0x33, keeps nothing on failure
    int (*vq)(uint64_t va, SffVq *q);
    int64_t (*flex_av)(void);
    void (*flush)(const volatile void *va, uint64_t len);
    void (*log)(const char *line);
    int (*view)(void *va, uint64_t len, int fd);                           // the object fd mapped 0x33 at va, over what is there
    int (*fill)(void *va, uint64_t len);                                   // system flexible memory at va, where nothing is
    void (*nap)(void);                                                     // some ms
} SffOps;

static const char *sff_name(int w)
{
    static const char *const n[SFF_N] = { "tp3", "cpu3", "bm3", "tp10", "own" };
    return w >= 0 && w < SFF_N ? n[w] : "none";
}
// The flag file: bit w = way w may be tried, bit SFF_N = only on the small piece. 0 = off.
static unsigned sff_parse(const char *t)
{
    unsigned m = 0, log = 0;
    while (t && *t) {
        char w[8];
        int n = 0;
        while (*t == ' ' || *t == '\t' || *t == '\n' || *t == '\r' || *t == ',') t++;
        for (; *t && *t != ' ' && *t != '\t' && *t != '\n' && *t != '\r' && *t != ','; t++) if (n < 7) w[n++] = *t;
        w[n] = 0;
        if (!n) break;
        if (!strcmp(w, "0") || !strcmp(w, "off")) return 0;
        if (!strcmp(w, "1") || !strcmp(w, "on")) m |= (1u << SFF_N) - 1u;
        if (!strcmp(w, "log")) log = 1u << SFF_N;
        for (int i = 0; i < SFF_N; i++) if (!strcmp(w, sff_name(i))) m |= 1u << i;
    }
    if (log && !m) m = (1u << SFF_N) - 1u;
    return m ? m | log : 0u;
}
static void sff_log(const SffOps *o, const char *fmt, ...) __attribute__((format(printf, 2, 3)));
static void sff_log(const SffOps *o, const char *fmt, ...)
{
    char b[256];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(b, sizeof(b), fmt, ap);
    va_end(ap);
    o->log(b);
}
// What the system says about [va, va + len): 1 = all of it CPU + GPU read and write and of this type; 0 = the type differs or is
// not shown; -1 = a part is not mapped or lost its access: not to be used.
static int sff_look(const SffOps *o, void *va, uint64_t len, int type, const char *when)
{
    uint64_t a = (uint64_t)(uintptr_t)va, e = a + len, at = a;
    int ok = 1, parts = 0;
    SffVq q;
    memset(&q, 0, sizeof(q));
    for (; at < e && parts < 4096; parts++) {
        memset(&q, 0, sizeof(q));
        if (o->vq(at, &q) != 0 || q.start > at || q.end <= at) { ok = -1; break; }
        if ((q.prot & 0x33) != 0x33) ok = -1;
        else if (q.type != type && ok > 0) ok = 0;
        at = q.end;
    }
    if (at < e) ok = -1;
    sff_log(o, "SF_FAST   %s: %d part(s), last prot 0x%x type %d flexible %d -> %s", when, parts, (unsigned)q.prot, q.type, q.flex,
            ok > 0 ? "as wanted" : ok ? "NOT USABLE" : "another type is shown");
    return ok;
}
// len bytes the way w: 0 = *va is mapped 0x33 (*seen: the system shows the wanted type), else nothing is left mapped.
static int sff_get(const SffOps *o, int w, void **va, uint64_t len, uint64_t hint, int *seen)
{
    const int type = w == SFF_TP10 ? 10 : 3;
    int rc;
    *va = NULL;
    *seen = 0;
    if (w == SFF_OWN) {
        char why[96];
        why[0] = 0;
        int64_t f = o->flex_av(), keep = (int64_t)(len > 2u * SFF_PIECE ? sff_keep : SFF_KEEP_PIECE);
        if (f < (int64_t)len + keep) {
            sff_log(o, "SF_FAST   own: the title has %lld KB of FlexibleMemory left, %lld KB are needed: not tried", (long long)(f / 1024),
                    (long long)(((int64_t)len + keep) / 1024));
            return -2;
        }
        rc = o->own(va, len, why, (int)sizeof(why));
        sff_log(o, "SF_FAST   own: %s -> 0x%08x va %p, FlexibleMemory of the title %lld -> %lld KB", why, (unsigned)rc, *va,
                (long long)(f / 1024), (long long)(o->flex_av() / 1024));
        if (rc || !*va) { *va = NULL; return rc ? rc : -1; }
    } else {
        rc = o->map(va, len, w == SFF_CPU3 ? 0x03 : 0x33, hint);
        if (rc || !*va) {
            sff_log(o, "SF_FAST   map 0x%llx -> 0x%08x", (unsigned long long)len, (unsigned)rc);
            *va = NULL;
            return rc ? rc : -1;
        }
        o->flush(*va, len);   // cached lines of the old type must not come back over what is written through the new one
        rc = w == SFF_BM3 ? o->batch_type(*va, len, type, 0x33) : o->type_prot(*va, len, type, 0x33);
        sff_log(o, "SF_FAST   %s(%p, 0x%llx, type %d, prot 0x33) -> 0x%08x%s", w == SFF_BM3 ? "BatchMap op 4" : "Mtypeprotect", *va,
                (unsigned long long)len, type, (unsigned)rc, rc == -1 ? " (not in this system)" : "");
    }
    int look = rc ? -1 : sff_look(o, *va, len, type, "after");
    if (look < 0) {
        o->unmap(*va, len);
        *va = NULL;
        return rc ? rc : -3;
    }
    *seen = look;
    return 0;
}
// The small piece holds what the CPU writes into it.
static int sff_holds(const SffOps *o, void *va)
{
    volatile uint32_t *p = (volatile uint32_t *)va;
    const uint32_t step = 0x4000u / 4u, n = (uint32_t)(SFF_PIECE / 0x4000u);
    uint32_t bad = 0;
    for (uint32_t i = 0; i < n; i++) p[i * step] = SFF_PAT + i;
    o->flush(va, SFF_PIECE);
    for (uint32_t i = 0; i < n; i++) if (p[i * step] != SFF_PAT + i) bad++;
    if (bad) sff_log(o, "SF_FAST   %u of %u pages do not hold what was written", bad, n);
    return !bad;
}
// The pool, len bytes: the way that gave it (*va), or -1: none, nothing is mapped, the caller takes it as before. A way whose type
// the system shows goes before one that was only not refused.
static int sff_open(const SffOps *o, unsigned ways, void **va, uint64_t len, uint64_t hint)
{
    int good[SFF_N], shown[SFF_N], n = 0;
    *va = NULL;
    for (int w = 0; w < SFF_N; w++) {
        if (!(ways >> w & 1u)) continue;
        void *p = NULL;
        int seen = 0;
        sff_log(o, "SF_FAST way %s, a piece of %llu KB", sff_name(w), (unsigned long long)(SFF_PIECE >> 10));
        int rc = sff_get(o, w, &p, SFF_PIECE, hint, &seen);
        int ok = rc == 0 && sff_holds(o, p);
        if (p) o->unmap(p, SFF_PIECE);
        sff_log(o, "SF_FAST way %s: %s", sff_name(w), !ok ? "no" : seen ? "yes, the type is shown" : "not refused, but the type is not shown");
        if (!ok) continue;
        shown[n] = seen;
        good[n++] = w;
    }
    if (ways >> SFF_N & 1u) { sff_log(o, "SF_FAST: only the piece was asked for, the pool stays as it was"); return -1; }
    for (int s = 1; s >= 0; s--)
        for (int i = 0; i < n; i++) {
            int seen = 0;
            if (shown[i] != s) continue;
            if (sff_get(o, good[i], va, len, hint, &seen) == 0) {
                sff_log(o, "SF_FAST: the pool of %llu MB is made by %s at %p, type %s", (unsigned long long)(len >> 20), sff_name(good[i]),
                        *va, seen ? "shown" : "NOT shown");
                return good[i];
            }
        }
    sff_log(o, "SF_FAST: no way for the whole pool: it is taken as before (slow for the GPU)");
    return -1;
}
// The title's memory goes back while its addresses stay. [va, va + len) gets views of one spare piece (fd), one after the other from *at on;
// the object that was there goes with its last view. The memory of the new view exists before the call, so nobody can take it in between; that
// the call puts it there and takes the old view away under one lock of the map is how FreeBSD does it, GUESS for this system. Whether the
// result is right is asked first (sff_lay_works). 0 = all of it, else the refusal, *at = where: the rest keeps what it had. A call that was
// refused and left a hole after all is said once more, then the hole is filled.
static int sff_lay(const SffOps *o, int fd, void *va, uint64_t len, uint64_t *at)
{
    for (; *at < len; *at += SFF_PIECE) {
        void *p = (uint8_t *)va + *at;
        int rc = o->view(p, SFF_PIECE, fd);
        if (rc == 0) continue;
        if (sff_look(o, p, SFF_PIECE, 3, "refused") >= 0) return rc;
        if (o->view(p, SFF_PIECE, fd) == 0) continue;
        int f = o->fill(p, SFF_PIECE);
        sff_log(o, "SF_FAST   a hole at %p after 0x%08x: filled 0x%08x", p, (unsigned)rc, (unsigned)f);
        return rc;
    }
    return 0;
}
// Does that work here? p = two pieces that nobody uses, s = another view of the spare. 1 = the first shows the spare's memory while the second
// still has its own, then both do, and the title has the memory of both back.
static int sff_lay_works(const SffOps *o, int fd, void *s, void *p)
{
    volatile uint32_t *a = (volatile uint32_t *)s, *b = (volatile uint32_t *)p, *c = (volatile uint32_t *)((uint8_t *)p + SFF_PIECE);
    const int64_t f0 = o->flex_av();
    int64_t f1 = f0;
    uint64_t at = 0;
    *a = SFF_PAT;
    *b = *c = 1u;
    o->flush(a, 4);
    o->flush(b, 4);
    o->flush(c, 4);
    int rc = sff_lay(o, fd, p, SFF_PIECE, &at);
    int ok = rc == 0 && *b == SFF_PAT && *c == 1u;
    if (ok) rc = sff_lay(o, fd, p, 2u * SFF_PIECE, &at);
    ok = ok && rc == 0 && sff_look(o, p, 2u * SFF_PIECE, 3, "laid over") >= 0 && *b == SFF_PAT && *c == SFF_PAT;
    for (int i = 0; ok && i < 20; i++) {
        f1 = o->flex_av();
        if (f1 - f0 > (int64_t)SFF_PIECE) break;
        o->nap();
    }
    ok = ok && f1 - f0 > (int64_t)SFF_PIECE;
    sff_log(o, "SF_FAST   laid over: 0x%08x, FlexibleMemory of the title %lld -> %lld KB: %s", (unsigned)rc, (long long)(f0 / 1024),
            (long long)(f1 / 1024), ok ? "as wanted" : "no");
    return ok;
}
/* end sff core */

#ifndef SFF_HOST_ONLY
typedef int32_t (*SffTypeFn)(const void *addr, size_t len, int type, int prot);
static SffTypeFn g_sff_type_fn;
static int sff_ps4_type_prot(void *va, uint64_t len, int type, int prot)
{
    return g_sff_type_fn ? g_sff_type_fn(va, (size_t)len, type, prot) : -1;
}
static int sff_ps4_batch_type(void *va, uint64_t len, int type, int prot)
{
    OrbisBatchMapEntry e;
    int done = 0;
    memset(&e, 0, sizeof(e));
    e.start = va;
    e.length = (size_t)len;
    e.protection = (uint8_t)prot;
    e.type = (uint8_t)type;
    e.operation = 4;   // change type and protection
    if (!g_batch_map_hooked && !g_batch_map2_hooked) return -1;
    int rc = call_orig_batch_map(&e, 1, &done, 0, 0);
    return rc ? rc : done == 1 ? 0 : -1;
}
// physhm, as the creator makes it (physhm_probe.h, stage A: it opens in a title's process, the title's flexible memory pays).
static int sff_own_make(void **va, uint64_t len, char *why, int whyn, int *keep)   // keep: the fd stays open here when the object is mapped
{
    char name[40];
    int err = 0, mode = 0;
    static uint8_t used[PH_FD_SCAN];
    int64_t sz = -1;
    for (int i = 0; i < PH_FD_SCAN; i++) used[i] = (uint8_t)(ph_ps4_fd_used(i) != 0);
    snprintf(name, sizeof(name), "/vcfg-sff-%d", ph_ps4_pid());
    long fd = ph_ps4_open(name, 0xa02, 0600, 3, &err);
    if (fd < 0) { snprintf(why, (size_t)whyn, "physhm_open errno %d", err); return err ? err : -1; }
    int st = ph_ps4_fstat((int)fd, &sz, &mode);
    if (st != 0 || sz != 0 || fd >= PH_FD_SCAN || used[fd]) {   // not a new empty object: somebody else's, left alone
        snprintf(why, (size_t)whyn, "physhm_open gave fd %ld (stat 0x%x size %lld): not a new object", fd, (unsigned)st, (long long)sz);
        return -1;
    }
    ph_ps4_unlink(name, &err);
    int rc = ph_ps4_ftrunc((int)fd, len), rm = -1;
    if (rc == 0) rm = ph_ps4_map(len, PH_PROT_GPU, PH_MAP_SHARED, (int)fd, va);
    if (keep && rc == 0 && rm == 0) *keep = (int)fd;
    else ph_ps4_close((int)fd);   // a view keeps the object
    snprintf(why, (size_t)whyn, "physhm type 3: size 0x%x, map 0x%x", (unsigned)rc, (unsigned)rm);
    return rc ? rc : rm;
}
static int sff_ps4_own(void **va, uint64_t len, char *why, int whyn) { return sff_own_make(va, len, why, whyn, NULL); }
static int sff_ps4_view(void *va, uint64_t len, int fd)
{
    void *at = NULL;
    int rc = sceKernelMmap(va, (size_t)len, PH_PROT_GPU, PH_MAP_SHARED | 0x10 /*MAP_FIXED*/, fd, 0, &at);
    if (rc == 0 && at != va) { ph_ps4_unmap(at, len); return -2; }
    return rc;
}
static int sff_ps4_fill(void *va, uint64_t len)
{
    void *at = va;
    int rc = 0;
    if (!g_sf_map_fn && !sf_ps4_resolve(&rc)) return rc ? rc : -1;
    rc = g_sf_map_fn(&at, (size_t)len, 0x33, 0x10 /*MAP_FIXED*/, SF_NAME);
    return rc ? rc : at == va ? 0 : -2;
}
static void sff_ps4_nap(void) { sceKernelUsleep(5000); }
static int sff_ps4_vq(uint64_t va, SffVq *q)
{
    PhVq p;
    memset(&p, 0, sizeof(p));
    int rc = ph_ps4_vquery((const void *)(uintptr_t)va, &p);
    q->start = p.start;
    q->end = p.end;
    q->prot = p.prot;
    q->type = p.type;
    q->flex = p.flex;
    return rc;
}
static void sff_ps4_log(const char *line) { np_logf("%s", line); }
static const SffOps g_sff_ops = { sf_ps4_map, ph_ps4_unmap, sff_ps4_type_prot, sff_ps4_batch_type, sff_ps4_own, sff_ps4_vq, ph_ps4_flex,
                                  ph_ps4_cache_flush, sff_ps4_log, sff_ps4_view, sff_ps4_fill, sff_ps4_nap };

// The spare piece of an own pool: its fd, held as long as the pool may have to go back (1 MB of the title's FlexibleMemory).
static int g_sff_spare = -1;
static int sff_spare_make(void)   // 1 = the pool can go back
{
    void *s = NULL, *p = NULL;
    char why[96];
    int fd = -1, seen = 0, ok = 0;
    why[0] = 0;
    int rc = sff_own_make(&s, SFF_PIECE, why, (int)sizeof(why), &fd);
    if (rc == 0 && sff_get(&g_sff_ops, SFF_OWN, &p, 2u * SFF_PIECE, 0, &seen) == 0) {
        ok = sff_lay_works(&g_sff_ops, fd, s, p);
        ph_ps4_unmap(p, 2u * SFF_PIECE);
    }
    np_logf("own pool: a spare piece laid over two others (%s 0x%08x): %s", why, (unsigned)rc, ok ? "the pool can go back" : "the pool cannot go back");
    if (s) ph_ps4_unmap(s, SFF_PIECE);   // the fd keeps the object
    if (ok) g_sff_spare = fd;
    else if (fd >= 0) ph_ps4_close(fd);
    return ok;
}

static void sff_spare_close(void)   // views that are there keep its memory
{
    if (g_sff_spare >= 0) ph_ps4_close(g_sff_spare);
    g_sff_spare = -1;
}

// The way that gave the pool, or -1 (also without the flag file): the caller maps it as before. sf_ps4_resolve has run.
static int sff_pool(void **va, uint64_t len, uint64_t hint)
{
    char t[64];
    *va = NULL;
    int n = ph_ps4_read_text(LOG_DIR "/sysflex_fast", t, (int)sizeof(t));
    if (n < 0) return -1;
    unsigned ways = sff_parse(t);
    if (!ways) { np_logf("SF_FAST: off (flag file)"); return -1; }
    int32_t hs[2] = { (int32_t)sceKernelLoadStartModule("libkernel.sprx", 0, NULL, 0, NULL, NULL), 0x2001 };
    int rc = -1;
    for (int i = 0; i < 2 && !g_sff_type_fn; i++) {
        void *f = NULL;
        if (hs[i] < 0) continue;
        rc = sceKernelDlsym(hs[i], "sceKernelMtypeprotect", &f);
        if (rc == 0 && f) g_sff_type_fn = (SffTypeFn)f;
    }
    np_logf("SF_FAST: flag \"%.20s\", ways 0x%02x; sceKernelMtypeprotect %s (0x%08x)", t, ways, g_sff_type_fn ? "found" : "not found",
            (unsigned)rc);
    return sff_open(&g_sff_ops, ways, va, len, hint);
}
#endif
