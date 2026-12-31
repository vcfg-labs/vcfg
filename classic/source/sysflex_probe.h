// beta21 item 1a: system flexible memory ("sysflex") probe. Does the game process get GPU-usable memory from the system
// flexible pool (sceKernelMapNamedSystemFlexibleMemory, name from the public SDK headers) that is not charged to the
// game's flex or DirectMemory? Flag /data/bb_probe/sysflex_probe (beta default on, 0/off file = off, CUSA list = those
// titles); mem_on(MEM_SYSFLEX_PROBE) also applies mem_stage and the per-title strike.
// Runs once per boot on the io thread at g_flips >= SF_FRAME, never in plugin_load. The risky stages (map, CPU, GPU,
// size ladder) run ONCE PER CONSOLE: /data/bb_probe/sysflex.ok holds the result (PASS / FAIL(stage)); later boots only
// read it. "RUNNING" is written before the first map; a boot that finds RUNNING turns it into FAIL(crash) and never
// runs the stages again (a crash or a quit in the middle of the probe both end that way). The item is armed in
// g_mem_armed for the crash header MEM: line while it runs, so a crash also strikes it for the title (design 0.4).
// GPU check: physhm stage C reused (ph_c_dcb, phc.ll, own 0x8000 block from ph_ps4_own_alloc, ph_c_moment): one
// 64-thread group per 16 KB page reads the sysflex block (sum, first dwords) and writes 0x50484332 ^ dword index.
// Lab rules (LAB_MEMORY_KNOWLEDGE.md conflicts 2-4): the VA alignment is logged, not required to be 64 KiB; CPU reads
// through the 0x33 view are slow (~22 MB/s), so only SF_SAMPLES dwords are read back; the submit waits for a quiet
// moment right after a g_flips change; blocks the GPU touched are freed only after the label plus SF_FRAMES_AFTER flips.
// The core below talks to the system only through SfOps, so tools/tests/test_sysflex_probe.py runs it on a PC.
#pragma once

/* sysflex core */
#define SF_FRAME 150u
#define SF_PAGE 0x4000u
#define SF_TRIAL 0x400000u                  /* S2..S7 trial block: 4 MiB = 256 pages */
#define SF_OWN 0x8000u                      /* plugin-owned block: shader, DCB, label, GPU results */
#define SF_O_CODE 0x0u
#define SF_O_DCB 0x400u
#define SF_O_LABEL 0x800u
#define SF_O_OUT 0x1000u                    /* out[0] sum, out[1] threads, out[16 + 2 * page + k] first dwords */
#define SF_PAT 0xA5C30000u                  /* CPU pattern: SF_PAT + dword index */
#define SF_NEW 0x50484332u                  /* what phc.ll writes: SF_NEW ^ dword index */
#define SF_SEQ 0x53460001u
#define SF_GPU_MS 3000u                     /* label poll in gpu_run */
#define SF_BUSY_US 10000000ull              /* after a timeout: label wait up to 10 s from the submit, then leak */
#define SF_FRAMES_AFTER 4u                  /* flips after the label before a GPU-touched block is freed */
#define SF_FRAMES_US 10000000ull
#define SF_SAMPLES 4096u
#define SF_KEEP 0x1000000ull                /* 16 MiB of the system pool always left to the system */
#define SF_FAR 0x4000000ull                 /* 64 MiB from any other GPU mapping */
#define SF_AWAY 0x1000000000ull             /* 64 GiB above the game's highest GPU mapping ... */
#define SF_HOLE 0x200000000ull              /* ... with 8 GiB of nothing on both sides (more than a game can map) */
#define SF_TOP 0xF000000000ull              /* and below this: the user area ends at 0xFC00000000 */
#define SF_VQ_MAX 8192
#define SF_NAME "vcfg_sf"

typedef struct {
    uint64_t lo, hi;
    int prot, flex;
    char name[32];
} SfVq;

typedef struct {
    int (*resolve)(int *rc);                                       /* S0: 1 = the map export was found */
    int (*sf_map)(void **va, uint64_t len, int prot, uint64_t hint);   /* 0 or SCE error; hint 0 = none */
    int (*mprotect)(void *va, uint64_t len, int prot);             /* 0 or error (-1: not resolved) */
    int (*unmap)(void *va, uint64_t len);
    int64_t (*flex_av)(void);                                      /* game flex available, -1 refused */
    int64_t (*dm_av)(void);                                        /* largest free 2 MiB-aligned DirectMemory */
    int (*vq)(uint64_t va, int next, SfVq *q);                     /* 0 ok; next = 1: the first mapping at/after va */
    int (*own_alloc)(uint64_t len, void **va);                     /* game-flex prot 0x33 block (proven path) */
    int (*own_free)(void *va, uint64_t len);
    void (*load_code)(uint32_t *dst);                              /* phc shader words */
    uint32_t (*dcb)(uint32_t *p, uint64_t code, uint64_t pool, uint32_t pool_sz, uint64_t out, uint32_t out_sz,
                    uint64_t lbl, uint32_t seq);
    /* 0 label seen (gpu_us = submit to label), 1 timeout, 2 not submitted (no quiet moment), else submit error */
    int (*gpu_run)(uint32_t *dcb, uint32_t ndw, volatile uint32_t *label, uint32_t seq, uint32_t ms, uint32_t *gpu_us);
    void (*cache_flush)(const volatile void *va, uint64_t len);
    uint64_t (*now_us)(void);
    void (*nap)(uint32_t us);
    uint32_t (*flips)(void);
    int (*read_text)(const char *path, char *buf, int n);          /* bytes, < 0: no file */
    int (*write_text)(const char *path, const char *text);         /* 0 ok */
    void (*log)(const char *line);
    void (*stage)(int s);                                          /* crash header SF stage; s > 0 arms the item, 0 none, -1 leaked */
} SfOps;

typedef struct {
    int api, gpu_prot /*0 none, 1 direct, 2 mprotect*/, place_ok, budget_ok, cpu_ok;
    int gpu_rc;                    /* -1 not run, 0 ok, 1 timeout, 2 nosubmit, 3 mismatch, 4 submit error */
    int leaked, cached;
    uint32_t gpu_match, gpu_us, cpu_rd_us;
    uint64_t best_mb, va_lo, va_hi;
    int64_t flex0, flex1, dm0, dm1;
    char fail[16];                 /* "" = PASS */
    char line[160];                /* the result text after "SYSFLEX result: " */
} SfResult;

static void sf_log(const SfOps *o, const char *fmt, ...) __attribute__((format(printf, 2, 3)));
static void sf_log(const SfOps *o, const char *fmt, ...)
{
    char b[320];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(b, sizeof(b), fmt, ap);
    va_end(ap);
    o->log(b);
}

// dword index of sample i in a block of n dwords: one per (n / SF_SAMPLES) stride, moved inside the stride
static uint32_t sf_sample(uint32_t i, uint32_t n)
{
    uint32_t stride = n / SF_SAMPLES;
    return i * stride + (stride > 1u ? (i * 37u) % stride : 0u);
}

// End of the highest mapping with GPU access (prot 0x10/0x20) below 2^47; 0 if the walk found none.
static uint64_t sf_gpu_top(const SfOps *o)
{
    uint64_t va = 0, top = 0;
    SfVq q;
    for (int n = 0; n < SF_VQ_MAX; n++) {
        memset(&q, 0, sizeof(q));
        if (o->vq(va, 1, &q) != 0 || q.hi <= q.lo || q.hi <= va) break;
        if ((q.prot & 0x30) && q.hi <= (1ull << 47) && q.hi > top) top = q.hi;
        va = q.hi;
    }
    return top;
}

// Where a block of ours may lie: far from everything the game has. It was 64 MiB above the game's highest mapping, and a game that maps its memory at
// addresses of its own, one above the other (RE Engine, 4 reports: CUSA09171, 33387, 33388, dead at flips 157 to 193), put the next piece over it; our
// unmap then took the game's piece away. 0 = no such place.
static uint64_t sf_hint(const SfOps *o, uint64_t top, uint64_t len)
{
    const uint64_t c[5] = { top ? top + SF_AWAY : 0, 0x3000000000ull, 0x6000000000ull, 0x9000000000ull, 0xC000000000ull };
    for (int i = 0; i < 5; i++) {
        const uint64_t at = (c[i] + 0x1FFFFFull) & ~0x1FFFFFull;
        SfVq q;
        memset(&q, 0, sizeof(q));
        if (!c[i] || at + len + SF_HOLE > SF_TOP) continue;
        if (o->vq(at - SF_HOLE, 1, &q) == 0 && q.hi > at - SF_HOLE && q.lo < at + len + SF_HOLE) continue;
        return at;
    }
    return 0;
}

// Takes [va, va + len) away, but only what is still ours: a piece that somebody has mapped over it stays. 1 = it was all ours.
static int sf_unmap_ours(const SfOps *o, void *va, uint64_t len)
{
    const uint64_t lo = (uint64_t)(uintptr_t)va, hi = lo + len;
    int all = 1;
    for (uint64_t at = lo; at < hi;) {
        SfVq q;
        memset(&q, 0, sizeof(q));
        if (o->vq(at, 1, &q) != 0 || q.hi <= at || q.lo >= hi) { all = 0; break; }
        const uint64_t a = q.lo > at ? q.lo : at, b = q.hi < hi ? q.hi : hi;
        q.name[sizeof(q.name) - 1] = 0;
        if (!strcmp(q.name, SF_NAME)) o->unmap((void *)(uintptr_t)a, b - a); else all = 0;
        if (q.lo > at) all = 0;
        at = q.hi;
    }
    return all;
}

// Nearest other mapping with GPU access within SF_FAR of [lo, hi); 0 = none. *dist = its distance in bytes.
static uint64_t sf_gpu_near(const SfOps *o, uint64_t lo, uint64_t hi, uint64_t *dist)
{
    uint64_t va = lo > SF_FAR ? lo - SF_FAR : 0, found = 0, best = ~0ull;
    SfVq q;
    for (int n = 0; n < SF_VQ_MAX && va < hi + SF_FAR; n++) {
        memset(&q, 0, sizeof(q));
        if (o->vq(va, 1, &q) != 0 || q.hi <= q.lo || q.hi <= va || q.lo >= hi + SF_FAR) break;
        if ((q.prot & 0x30) && (q.hi <= lo || q.lo >= hi)) {
            uint64_t d = q.hi <= lo ? lo - q.hi : q.lo - hi;
            if (d < best) { best = d; found = q.lo; }
        }
        va = q.hi;
    }
    *dist = found ? best : 0;
    return found;
}

// Map len bytes GPU-visible: prot 0x33 at once, else 0x03 + mprotect 0x33. 0 ok (*via 1 direct, 2 mprotect).
static int sf_map_gpu(const SfOps *o, void **va, uint64_t len, uint64_t hint, int *via, int *rc2)
{
    *va = NULL;
    *via = 0;
    *rc2 = 0;
    int rc = o->sf_map(va, len, 0x33, hint);
    if (rc == 0 && *va) { *via = 1; return 0; }
    *va = NULL;
    rc = o->sf_map(va, len, 0x03, hint);
    if (rc != 0 || !*va) { *va = NULL; return rc ? rc : -1; }
    *rc2 = o->mprotect(*va, len, 0x33);
    if (*rc2 == 0) { *via = 2; return 0; }
    o->unmap(*va, len);
    *va = NULL;
    return 1;   /* mapped CPU-only, GPU prot refused */
}

// Wait up to us microseconds for n flips (the frames that may still hold commands that saw the block). 1 = seen.
static int sf_wait_flips(const SfOps *o, uint32_t n, uint64_t us)
{
    uint32_t f0 = o->flips();
    uint64_t t0 = o->now_us();
    while (o->flips() - f0 < n) {
        if (o->now_us() - t0 >= us) return 0;
        o->nap(2000);
    }
    return 1;
}

static void sf_finish(const SfOps *o, SfResult *r, const char *title_path, const char *ok_path)
{
    snprintf(r->line, sizeof(r->line), "%s%s%s api=%d prot=%d place=%d budget=%d cpu=%d gpu=%d best=%lluM",
             r->fail[0] ? "FAIL(" : "PASS", r->fail, r->fail[0] ? ")" : "", r->api, r->gpu_prot, r->place_ok,
             r->budget_ok, r->cpu_ok, r->gpu_rc, (unsigned long long)r->best_mb);
    sf_log(o, "SYSFLEX result: %s", r->line);
    char t[192];
    snprintf(t, sizeof(t), "SYSFLEX result: %s\n", r->line);
    o->write_text(title_path, t);
    snprintf(t, sizeof(t), "%s\n", r->line);
    o->write_text(ok_path, t);
}

#define SF_FAIL(s) do { snprintf(r->fail, sizeof(r->fail), "%s", (s)); } while (0)

// The probe. ok_path = console-wide sysflex.ok, title_path = sysflex-<TITLE>.txt.
static void sf_run(const SfOps *o, const char *title, uint32_t flips, const char *ok_path, const char *title_path,
                   SfResult *r)
{
    memset(r, 0, sizeof(*r));
    r->gpu_rc = -1;
    char t[96];
    int n = o->read_text(ok_path, t, (int)sizeof(t));
    if (n >= 0) {   /* n < 0: no file, never ran */
        t[n < (int)sizeof(t) ? n : (int)sizeof(t) - 1] = 0;
        for (int i = 0; t[i]; i++) if (t[i] == '\n' || t[i] == '\r') { t[i] = 0; break; }
        r->cached = 1;
        if (strncmp(t, "RUNNING", 7) == 0) {
            snprintf(r->fail, sizeof(r->fail), "crash");
            snprintf(r->line, sizeof(r->line), "FAIL(crash) previous probe did not finish (%s)", t);
            o->write_text(ok_path, "FAIL(crash) previous probe did not finish\n");
            sf_log(o, "SYSFLEX result: %s; never retried", r->line);
            return;
        }
        if (strncmp(t, "PASS", 4) == 0 || strncmp(t, "FAIL", 4) == 0) {
            snprintf(r->line, sizeof(r->line), "%s", t);
            if (t[0] == 'F') snprintf(r->fail, sizeof(r->fail), "cached");
            sf_log(o, "SYSFLEX cached: %s (sysflex.ok; the stages run once per console)", t);
            return;
        }
        /* an empty or unreadable marker: the probe was cut off while writing it, same as RUNNING */
        snprintf(r->fail, sizeof(r->fail), "crash");
        snprintf(r->line, sizeof(r->line), "FAIL(crash) previous probe did not finish (marker: '%.24s')", t);
        o->write_text(ok_path, "FAIL(crash) previous probe did not finish\n");
        sf_log(o, "SYSFLEX result: %s; never retried", r->line);
        return;
    }
    /* S1 budget before (also logged in the start line) */
    r->flex0 = o->flex_av();
    r->dm0 = o->dm_av();
    sf_log(o, "SYSFLEX probe start: title=%s flips=%u flex=%lldK dm2m=%lldK", title, flips, (long long)r->flex0 / 1024,
           (long long)r->dm0 / 1024);
    /* S0 resolve */
    int rrc = 0;
    r->api = o->resolve(&rrc) ? 1 : 0;
    sf_log(o, "SYSFLEX api: map=%s (rc=%d)", r->api ? "found" : "missing", rrc);
    if (!r->api) { SF_FAIL("api"); sf_finish(o, r, title_path, ok_path); return; }
    if (r->flex0 < 0 || r->dm0 < 0) {   /* nothing risky ran: no marker, no sysflex.ok, a later boot may try again */
        SF_FAIL("budget");
        snprintf(r->line, sizeof(r->line), "FAIL(budget) no flex/dm reading");
        sf_log(o, "SYSFLEX stop: %s", r->line);
        return;
    }
    /* from here a crash must not repeat: the marker first, nothing runs if it cannot be written */
    if (o->write_text(ok_path, "RUNNING\n") != 0) {
        sf_log(o, "SYSFLEX stop: cannot write %s (the probe runs only with its once-per-console marker)", ok_path);
        return;
    }
    o->stage(2);
    uint64_t top = sf_gpu_top(o);
    uint64_t hint = sf_hint(o, top, 0x10000000ull);
    void *va = NULL, *own = NULL;
    int via = 0, rc2 = 0, rc = 0;
    /* S2..S4, at most twice: a flex/DM change that stays after the unmap was the game's, not the block's */
    for (int attempt = 0; attempt < 2; attempt++) {
        r->flex0 = o->flex_av();
        r->dm0 = o->dm_av();
        rc = sf_map_gpu(o, &va, SF_TRIAL, hint, &via, &rc2);
        if (rc != 0) {
            sf_log(o, "SYSFLEX trial: %uK map refused: prot 0x33 / 0x03 rc=0x%08x mprotect rc=0x%08x hint=0x%llx",
                   SF_TRIAL >> 10, (unsigned)rc, (unsigned)rc2, (unsigned long long)hint);
            SF_FAIL(rc == 1 ? "noprot" : "map");
            o->stage(0);
            sf_finish(o, r, title_path, ok_path);
            return;
        }
        r->gpu_prot = via;
        r->flex1 = o->flex_av();
        r->dm1 = o->dm_av();
        r->budget_ok = r->flex1 == r->flex0 && r->dm1 == r->dm0;
        if (r->budget_ok || attempt == 1) break;
        sf_unmap_ours(o, va, SF_TRIAL);
        va = NULL;
        via = 0;
        int64_t f2 = o->flex_av(), d2 = o->dm_av();
        sf_log(o, "SYSFLEX trial: flex %lldK -> %lldK dm %lldK -> %lldK, after unmap flex %lldK dm %lldK: %s",
               (long long)r->flex0 / 1024, (long long)r->flex1 / 1024, (long long)r->dm0 / 1024,
               (long long)r->dm1 / 1024, (long long)f2 / 1024, (long long)d2 / 1024,
               f2 == r->flex1 && d2 == r->dm1 ? "the game changed it, again" : "the block was charged");
        if (f2 != r->flex1 || d2 != r->dm1) break;
    }
    /* S3 placement */
    o->stage(3);
    SfVq q;
    memset(&q, 0, sizeof(q));
    uint64_t v = (uint64_t)(uintptr_t)va, dist = 0, gnear = 0;
    if (va) {
        int qrc = o->vq(v, 0, &q);
        r->va_lo = v;
        r->va_hi = v + SF_TRIAL;
        gnear = sf_gpu_near(o, v, v + SF_TRIAL, &dist);
        r->place_ok = qrc == 0 && q.lo <= v && q.hi >= v + SF_TRIAL && !((v + SF_TRIAL - 1u) >> 48) &&
                      !(v & (SF_PAGE - 1u)) && !gnear;
        sf_log(o, "SYSFLEX place: va=0x%llx align64k=%d hint=0x%llx gpu_top=0x%llx near=0x%llx at %lluK vq=%d prot=0x%x "
               "flex=%d -> %s", (unsigned long long)v, !(v & 0xFFFFu), (unsigned long long)hint,
               (unsigned long long)top, (unsigned long long)gnear, (unsigned long long)(dist >> 10), qrc, q.prot, q.flex,
               r->place_ok ? "OK" : "BAD");
    }
    q.name[sizeof(q.name) - 1] = 0;
    sf_log(o, "SYSFLEX trial: %uK prot=0x%x via=%s va=0x%llx..0x%llx name='%s' flex %lldK -> %lldK dm %lldK -> %lldK",
           SF_TRIAL >> 10, q.prot, via == 1 ? "direct" : (via == 2 ? "mprotect" : "none"), (unsigned long long)r->va_lo,
           (unsigned long long)r->va_hi, q.name, (long long)r->flex0 / 1024, (long long)r->flex1 / 1024,
           (long long)r->dm0 / 1024, (long long)r->dm1 / 1024);
    if (!va || !r->budget_ok) { SF_FAIL("budget"); goto release; }
    if (!r->place_ok) { SF_FAIL("place"); goto release; }
    /* S5 CPU check: every dword written, SF_SAMPLES read back (reads through the 0x33 view are slow) */
    o->stage(5);
    {
        volatile uint32_t *d = (volatile uint32_t *)va;
        const uint32_t nd = SF_TRIAL / 4u;
        for (uint32_t i = 0; i < nd; i++) d[i] = SF_PAT + i;
        uint32_t bad = 0;
        uint64_t t0 = o->now_us();
        for (uint32_t i = 0; i < SF_SAMPLES; i++) {
            uint32_t k = sf_sample(i, nd);
            if (d[k] != SF_PAT + k) bad++;
        }
        r->cpu_rd_us = (uint32_t)(o->now_us() - t0);
        r->cpu_ok = bad == 0;
        sf_log(o, "SYSFLEX cpu: %u/%u sampled dwords wrong, read %u us", bad, SF_SAMPLES, r->cpu_rd_us);
        if (!r->cpu_ok) { SF_FAIL("cpu"); goto release; }
    }
    /* S6 GPU check */
    o->stage(6);
    rc = o->own_alloc(SF_OWN, &own);
    if (rc || !own || ((uint64_t)(uintptr_t)own & 0xFFu) || (((uint64_t)(uintptr_t)own + SF_OWN - 1u) >> 48)) {
        sf_log(o, "SYSFLEX gpu: own block 0x%x refused rc=0x%08x va=%p", SF_OWN, (unsigned)rc, own);
        if (!rc && own) o->own_free(own, SF_OWN);
        own = NULL;
        SF_FAIL("own");
        goto release;
    }
    {
        uint8_t *b = (uint8_t *)own;
        for (uint32_t i = 0; i < SF_OWN; i++) b[i] = 0;
        uint32_t *code = (uint32_t *)(b + SF_O_CODE);
        o->load_code(code);
        volatile uint32_t *out = (volatile uint32_t *)(b + SF_O_OUT);
        volatile uint32_t *label = (volatile uint32_t *)(b + SF_O_LABEL);
        const uint32_t pages = SF_TRIAL / SF_PAGE, nd = SF_TRIAL / 4u;
        uint32_t *dcb = (uint32_t *)(b + SF_O_DCB);
        uint32_t ndw = o->dcb(dcb, (uint64_t)(uintptr_t)code, v, SF_TRIAL, (uint64_t)(uintptr_t)out, 64u + pages * 8u,
                              (uint64_t)(uintptr_t)label, SF_SEQ);
        o->cache_flush(va, SF_TRIAL);
        o->cache_flush(own, SF_OWN);
        uint64_t ts = o->now_us();
        uint32_t gus = 0;
        rc = o->gpu_run(dcb, ndw, label, SF_SEQ, SF_GPU_MS, &gus);
        if (rc == 2) {   /* the GPU got nothing: everything can go */
            r->gpu_rc = 2;
            sf_log(o, "SYSFLEX gpu: FAIL(nosubmit) match=0/%u gpu_us=0 cpu_rd_us=%u", SF_SAMPLES, r->cpu_rd_us);
            SF_FAIL("nosubmit");
            goto release;
        }
        if (rc != 0) {   /* timeout or an unclear submit error: nothing the GPU may still write is freed early */
            while (*label != SF_SEQ && o->now_us() - ts < SF_BUSY_US) o->nap(1000);
            r->gpu_rc = rc == 1 ? 1 : 4;
            sf_log(o, "SYSFLEX gpu: FAIL(%s) match=0/%u gpu_us=%u cpu_rd_us=%u rc=0x%08x label=0x%08x",
                   rc == 1 ? "timeout" : "submit", SF_SAMPLES, (uint32_t)(o->now_us() - ts), r->cpu_rd_us,
                   (unsigned)rc, *label);
            SF_FAIL(rc == 1 ? "timeout" : "submit");
            if (*label != SF_SEQ) {
                r->leaked = 1;
                sf_log(o, "SYSFLEX leak: gpu still busy (the trial block and the own block stay mapped)");
            } else if (!sf_wait_flips(o, SF_FRAMES_AFTER, SF_FRAMES_US)) {   /* late label: free only after label + 4 flips */
                r->leaked = 1;
                sf_log(o, "SYSFLEX leak: no %u flips after the label in %llu s (blocks stay mapped)", SF_FRAMES_AFTER,
                       (unsigned long long)(SF_FRAMES_US / 1000000ull));
            }
            goto release;
        }
        r->gpu_us = gus;
        o->cache_flush(own, SF_OWN);
        o->cache_flush(va, SF_TRIAL);
        uint32_t want_sum = nd * SF_PAT + (uint32_t)((uint64_t)nd * (nd - 1u) / 2u), copy_bad = 0, match = 0;
        for (uint32_t i = 0; i < pages; i++)
            for (uint32_t k = 0; k < 2u; k++)
                if (out[16u + 2u * i + k] != SF_PAT + i * (SF_PAGE / 4u) + k) copy_bad++;
        volatile uint32_t *d = (volatile uint32_t *)va;
        uint64_t t0 = o->now_us();
        for (uint32_t i = 0; i < SF_SAMPLES; i++) {
            uint32_t k = sf_sample(i, nd);
            if (d[k] == (SF_NEW ^ k)) match++;
        }
        uint32_t rd = (uint32_t)(o->now_us() - t0);
        r->gpu_match = match;
        int ok = out[0] == want_sum && out[1] == pages * 64u && !copy_bad && match == SF_SAMPLES;
        r->gpu_rc = ok ? 0 : 3;
        sf_log(o, "SYSFLEX gpu read: sum 0x%08x (want 0x%08x) threads %u/%u first-dword copies wrong %u/%u", out[0],
               want_sum, out[1], pages * 64u, copy_bad, pages * 2u);
        /* S7 timing */
        o->stage(7);
        sf_log(o, "SYSFLEX gpu: %s match=%u/%u gpu_us=%u cpu_rd_us=%u", ok ? "PASS" : "FAIL(mismatch)", match,
               SF_SAMPLES, r->gpu_us, rd);
        if (!ok) SF_FAIL("mismatch");
        if (!sf_wait_flips(o, SF_FRAMES_AFTER, SF_FRAMES_US)) {
            r->leaked = 1;
            sf_log(o, "SYSFLEX leak: no %u flips after the label in %llu s (blocks stay mapped)", SF_FRAMES_AFTER,
                   (unsigned long long)(SF_FRAMES_US / 1000000ull));
            if (!r->fail[0]) SF_FAIL("frames");
        }
    }
release:
    if (!r->leaked) {
        if (own) o->own_free(own, SF_OWN);
        if (va && !sf_unmap_ours(o, va, SF_TRIAL)) sf_log(o, "SYSFLEX: somebody has mapped over the trial block, that piece stays");
        own = va = NULL;
    }
    /* S8 size ladder: CPU/GPU never touch these maps; N + 16 MiB must map so 16 MiB stay for the system */
    if (!r->fail[0]) {
        static const uint32_t k_mb[5] = { 96u, 64u, 48u, 32u, 24u };
        o->stage(8);
        for (int i = 0; i < 5 && !r->best_mb; i++) {
            uint64_t len = ((uint64_t)k_mb[i] << 20) + SF_KEEP;
            void *lv = NULL;
            int lvia = 0, lrc2 = 0;
            int64_t fb = o->flex_av(), db = o->dm_av();
            int lrc = sf_map_gpu(o, &lv, len, hint, &lvia, &lrc2);
            int64_t fa = lrc == 0 ? o->flex_av() : fb, da = lrc == 0 ? o->dm_av() : db;
            if (lrc == 0 && !sf_unmap_ours(o, lv, len)) sf_log(o, "SYSFLEX: somebody has mapped over the block of the size try, that piece stays");
            sf_log(o, "SYSFLEX size try: %uM+16M rc=0x%08x flex %lldK -> %lldK dm %lldK -> %lldK", k_mb[i], (unsigned)lrc,
                   (long long)fb / 1024, (long long)fa / 1024, (long long)db / 1024, (long long)da / 1024);
            if (lrc != 0) continue;
            if (fa != fb || da != db) { r->budget_ok = 0; SF_FAIL("budget"); break; }
            r->best_mb = k_mb[i];
        }
        if (!r->fail[0]) {
            sf_log(o, "SYSFLEX size: best=%lluM kept_for_system=16M", (unsigned long long)r->best_mb);
            if (!r->best_mb) SF_FAIL("size");
        }
    }
    /* S9 result */
    sf_finish(o, r, title_path, ok_path);
    o->stage(r->leaked ? -1 : 0);   /* -1: blocks stay mapped, the item is disarmed so a later crash is not blamed on it */
}
/* end sysflex core */

// ---- PS4 side ----
#define SF_CALL(x) do { x; } while (0)
_Static_assert(SF_NEW == PH_C_NEW, "phc.ll writes PH_C_NEW ^ dword index");
_Static_assert(SF_PAGE == PH_PAGE, "phc.ll: one group per 16 KB page");

typedef int32_t (*SfMapFn)(void **addr, size_t len, int prot, int flags, const char *name);
typedef int32_t (*SfProtFn)(const void *addr, size_t len, int prot);
static SfMapFn g_sf_map_fn = NULL;
static SfProtFn g_sf_prot_fn = NULL;

// S0: dlsym only (a direct import of a NID the firmware lacks would stop the plugin from loading in every game).
static int sf_ps4_resolve(int *rc)
{
    int32_t hs[2];
    int nh = 0;
    int32_t h = (int32_t)sceKernelLoadStartModule("libkernel.sprx", 0, NULL, 0, NULL, NULL);   /* the loaded one */
    if (h >= 0) hs[nh++] = h;
    hs[nh++] = 0x2001;   /* the usual handle of the libkernel the process already has */
    *rc = -1;
    for (int i = 0; i < nh && !g_sf_map_fn; i++) {
        void *f = NULL;
        *rc = sceKernelDlsym(hs[i], "sceKernelMapNamedSystemFlexibleMemory", &f);
        if (*rc == 0 && f) g_sf_map_fn = (SfMapFn)f;
        f = NULL;
        if (!g_sf_prot_fn && sceKernelDlsym(hs[i], "sceKernelMprotect", &f) == 0 && f) g_sf_prot_fn = (SfProtFn)f;
    }
    return g_sf_map_fn != NULL;
}
static int sf_ps4_map(void **va, uint64_t len, int prot, uint64_t hint)
{
    void *a = (void *)(uintptr_t)hint;
    int32_t rc = g_sf_map_fn(&a, (size_t)len, prot, 0, SF_NAME);
    *va = rc == 0 ? a : NULL;
    return rc;
}
static int sf_ps4_mprotect(void *va, uint64_t len, int prot)
{
    return g_sf_prot_fn ? g_sf_prot_fn(va, (size_t)len, prot) : -1;
}
static int64_t sf_ps4_dm(void) { return (int64_t)dm_avail(0x200000); }
static int sf_ps4_vq(uint64_t va, int next, SfVq *q)
{
    OrbisKernelVirtualQueryInfo vq;
    memset(&vq, 0, sizeof(vq));
    int32_t rc = g_vquery_hooked
        ? ((int32_t (*)(const void *, int, OrbisKernelVirtualQueryInfo *, size_t))Detour_sceKernelVirtualQuery.StubPtr)(
              (const void *)(uintptr_t)va, next, &vq, sizeof(vq))
        : sceKernelVirtualQuery((const void *)(uintptr_t)va, next, &vq, sizeof(vq));
    if (rc == 0) {
        q->lo = (uint64_t)(uintptr_t)vq.unk01;
        q->hi = (uint64_t)(uintptr_t)vq.unk02;
        q->prot = vq.unk04;
        q->flex = vq.isFlexibleMemory;
        memcpy(q->name, vq.name, sizeof(q->name));
        q->name[sizeof(q->name) - 1] = 0;
    }
    return rc;
}
static void sf_ps4_load_code(uint32_t *dst)
{
    for (uint32_t i = 0; i < PHC_NWORDS; i++) dst[i] = phc_code[i];
}
// Submit only at a quiet moment right after a g_flips change (ph_c_moment; up to 5 windows), never on a LIMIT end.
static int sf_ps4_gpu_run(uint32_t *dcb, uint32_t ndw, volatile uint32_t *label, uint32_t seq, uint32_t ms,
                          uint32_t *gpu_us)
{
    PhMoment mo;
    int tries = 0;
    do {
        mo = ph_c_moment(ph_ps4_flips, ph_ps4_in_hook, ph_ps4_now_us, ph_ps4_nap);
    } while (!mo.quiet && ++tries < 5);
    __asm__ volatile("mfence" ::: "memory");
    uint64_t t0 = sceKernelGetProcessTime();
    int32_t rc = mo.quiet ? vout_submit_dcb(dcb, ndw) : 0;   // at once: the log line below takes longer than the quiet moment may last
    lg("SYSFLEX submit: %s after %d window(s), flips %u -> %u, %u busy poll(s)\n",
       mo.quiet ? "QUIET after a flip" : "no quiet moment, not submitted", tries + (mo.quiet ? 1 : 0), mo.f_from,
       mo.f_flip, mo.busy_seen);
    if (!mo.quiet) return 2;
    if (rc != 0) return (rc == 1 || rc == 2) ? -1 : (int)rc;
    uint64_t dl = t0 + (uint64_t)ms * 1000u;
    while (*label != seq && sceKernelGetProcessTime() < dl) sceKernelUsleep(500);
    *gpu_us = (uint32_t)(sceKernelGetProcessTime() - t0);
    return *label == seq ? 0 : 1;
}
static void sf_ps4_log(const char *line) { lg("%s\n", line); }
static void sf_ps4_stage(int s)
{
    g_sf_probe_stage = s;
    if (s > 0) mem_arm(MEM_SYSFLEX_PROBE);
    else mem_disarm(MEM_SYSFLEX_PROBE);
}
static const SfOps g_sf_ops = { sf_ps4_resolve, sf_ps4_map, sf_ps4_mprotect, ph_ps4_unmap, ph_ps4_flex, sf_ps4_dm,
                                sf_ps4_vq, ph_ps4_own_alloc, ph_ps4_own_free, sf_ps4_load_code, ph_c_dcb,
                                sf_ps4_gpu_run, ph_ps4_cache_flush, ph_ps4_now_us, ph_ps4_nap, ph_ps4_flips,
                                ph_ps4_read_text, ph_ps4_write_text, sf_ps4_log, sf_ps4_stage };
static int g_sf_done = 0;
static SfResult g_sf_res;

// io thread: once per boot at g_flips >= SF_FRAME.
static void sf_io_tick(void)
{
    if (g_sf_done || g_in_crash || !mem_on(MEM_SYSFLEX_PROBE)) return;
    uint32_t f = __atomic_load_n(&g_flips, __ATOMIC_ACQUIRE);
    if (f < SF_FRAME) return;
    g_sf_done = 1;
    if (g_ph_on) { lg("SYSFLEX skip: the physhm probe owns the GPU check this boot\n"); return; }
    char tp[64];
    snprintf(tp, sizeof(tp), LOG_DIR "/sysflex-%s.txt", g_title_id);
    sf_run(&g_sf_ops, g_title_id, f, LOG_DIR "/sysflex.ok", tp, &g_sf_res);
}
