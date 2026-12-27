// borrow (beta21 memory item, flag LOG_DIR/borrow, off without the file): a classic start for which no scan-out of our own fits
// uses a display buffer the game has registered and never shows as the target of the one generated frame. No new DirectMemory.
//  * Idle means, for BR_IDLE flips in a row: registered, not flipped, and its samples have not changed (the IO thread reads
//    BR_SAMPLES places every 250 ms, br_find reads them once more). BR_IDLE is far longer than any flip queue, so the display
//    cannot be reading it. That the game will not draw into it later cannot be proven from here: hence off by default.
//  * The buffer becomes our late group at a free index (g_np_mem: never cleared, unmapped or released by us).
//  * It goes back at the first flip after the game shows it, registers buffers again, or its memory changes: generation ends for
//    the session before anything of this flip is built. A game that did show it is not asked again in this version.
// The idle buffers are counted and logged in every build and with the flag off: one store per flip, two log lines.
// Host-tested: tools/tests/test_borrow.py.
/* borrow core */
#define BR_N 16
#define BR_IDLE 90u        // flips without a sign of use
#define BR_WATCHED 60u     // flips between the first sample and the decision
#define BR_SAMPLES 64u
typedef struct { uint32_t fmt, tiling, w, h, pitch; } BrKey;
typedef struct { uint64_t va, sig; uint32_t since, last, changed, sig0, nsig, seen; BrKey key; } BrBuf;
typedef struct { BrBuf b[BR_N]; uint32_t n; int cur; } BrT;   // n: flips of the game, cur: the index of the last one + 1

static void br_put(BrT *t, int i, uint64_t va, const BrKey *k)
{
    if (i < 0 || i >= BR_N) return;
    BrBuf b;
    memset(&b, 0, sizeof(b));
    b.va = va; b.since = t->n; b.key = *k;
    t->b[i] = b;
}
static void br_shown(BrT *t, int i)
{
    t->n++;
    if (i < 0 || i >= BR_N) return;
    t->b[i].last = t->n; t->b[i].seen = 1; t->cur = i + 1;
}
static void br_sampled(BrT *t, int i, int ok, uint64_t sig)   // ok 0: not readable, so nothing is known about it
{
    BrBuf *b = &t->b[i];
    if (!ok) { b->nsig = 0; return; }
    if (!b->nsig) b->sig0 = t->n;
    else if (b->sig != sig) b->changed = t->n;
    b->sig = sig; b->nsig++;
}
static uint32_t br_idle(const BrT *t, int i)   // flips since the last sign of use, 0 = no buffer
{
    const BrBuf *b = &t->b[i];
    if (!b->va) return 0;
    uint32_t at = b->since > b->last ? b->since : b->last;
    if (b->changed > at) at = b->changed;
    return t->n - at;
}
static const char *br_why_not(const BrT *t, int i, uint64_t one)   // NULL: buffer i may be borrowed
{
    const BrBuf *b = &t->b[i];
    int turning = 0;
    if (!b->va) return "no buffer";
    if (!t->cur) return "nothing shown yet";
    if (br_idle(t, i) < BR_IDLE) return b->seen && t->n - b->last < BR_IDLE ? "shown" : "used or new";
    if (b->nsig < 2 || t->n - b->sig0 < BR_WATCHED) return "not watched long enough";
    if (memcmp(&b->key, &t->b[t->cur - 1].key, sizeof(b->key)) != 0) return "another size or format";
    for (int k = 0; k < BR_N; k++) {
        const BrBuf *o = &t->b[k];
        if (k == i || !o->va) continue;
        if (o->va < b->va + one && b->va < o->va + one) return "shares memory with another buffer";
        if (o->seen && t->n - o->last < BR_IDLE) turning++;
    }
    return turning >= 2 ? NULL : "the game does not turn between two others";   // one still picture: a loading screen, the rest comes later
}
static int br_list(const BrT *t, char *s, size_t cap, int *all)   // "idx 2 for 512 flips (never shown)", the count of idle ones
{
    int n = 0;
    size_t k = 0;
    s[0] = 0; *all = 0;
    for (int i = 0; i < BR_N; i++) {
        if (!t->b[i].va) continue;
        ++*all;
        if (br_idle(t, i) < BR_IDLE) continue;
        const int w = k < cap ? snprintf(s + k, cap - k, "%sidx %d for %u flips%s", n ? ", " : "", i, br_idle(t, i), t->b[i].seen ? "" : " (never shown)") : 0;
        if (w > 0) k += (size_t)w;
        n++;
    }
    return n;
}
/* end borrow core */
#ifndef BR_HOST_TEST
#ifdef VCFG_NETPOOL
enum { BR_OFF, BR_ON, BR_ENDED };
static struct { BrT t; int state, idx; uint64_t va, one, lo, hi; uint32_t from; volatile int moved, lost; } g_br;

static void br_lost_path(char *p, size_t n) { snprintf(p, n, LOG_DIR "/borrow-%s.lost", g_title_id); }
static int br_vq_ok(uint64_t va, uint64_t one, MppVq *q)   // GPU-writable DirectMemory over the whole buffer
{
    return mpp_ps4_vq(va, q) == 0 && q->direct && !q->flex && (q->prot & 0x30) == 0x30 && q->start <= va && q->end >= va + one;
}
static void br_sample(int i, uint64_t one)
{
    const uint64_t va = g_br.t.b[i].va;
    uint64_t h = 0xcbf29ce484222325ull;
    int ok = 1;
    for (uint32_t k = 0; ok && k < BR_SAMPLES; k++) {
        uint64_t v[2];
        ok = vcfg_probe_copy(v, (const void *)(uintptr_t)(va + ((one / BR_SAMPLES * k + k * 0x110ull) & ~15ull) % (one - 16u)), sizeof(v));
        if (ok) { h = (h ^ v[0]) * 0x100000001b3ull; h = (h ^ v[1] ^ (h >> 29)) * 0x100000001b3ull; }
    }
    if (g_br.t.b[i].va == va) br_sampled(&g_br.t, i, ok, h);
}
static void br_reg(int first, int n, void *const *va, const VoAttr *a)   // the game's sceVideoOutRegisterBuffers
{
    if (!va || !a) return;
    const BrKey k = { a->format, a->tilingMode, a->width, a->height, a->pitchInPixel };
    for (int i = 0; i < n; i++) br_put(&g_br.t, first + i, (uint64_t)(uintptr_t)va[i], &k);
    g_br.moved = 1;   // the next flip acts on it: the hook still has to sort out the indices with our group in place
}
static void br_end(const char *why, int lost)
{
    g_br.state = BR_ENDED;
    mem_disarm(MEM_BORROW);
    if (lost) g_br.lost = 1;   // the file is written on the IO thread
    STAGE("borrow: idx %d at flip %u after %u flips: %s -> given back, native for this session", g_br.idx, g_br.t.n, g_br.t.n - g_br.from, why);
}
static void br_flip(int idx)   // top of both flip hooks, before anything of this flip is built
{
    br_shown(&g_br.t, idx);
    if (g_br.state == BR_OFF) return;
    const int ours = g_np_mem && g_cv_np_scan == g_br.va;
    if (g_br.state == BR_ON) {
        MppVq q;
        if (!ours) { br_end("the display memory was released", 0); return; }
        if (idx == g_br.idx) br_end("the game shows it", 1);
        else if (g_br.moved) br_end("the game registered buffers again", 0);
        else if (!br_vq_ok(g_br.va, g_br.one, &q) || q.start != g_br.lo || q.end != g_br.hi) br_end("its memory changed", 0);
        else if (g_br.t.n - g_br.from == 600u) mem_disarm(MEM_BORROW);
    }
    if (g_br.state == BR_ENDED && ours && g_mbuf_state == 1) { g_mbuf_state = -1; g_mid1080 = 0; }   // also after a set-up that turns it on again
}
static uint64_t br_find(size_t one)   // the flip thread, at the set-up: the buffer to use, 0 = none
{
    char s[200], p[96], t[128];
    int all, pick = -1;
    MppVq q;
    if (g_br.state != BR_OFF || one < 0x10000u) return 0;
    br_lost_path(p, sizeof(p));
    if (flag_fd_text(sceKernelOpen(p, 0, 0), t, sizeof(t)) && mark_holds(t, VCFG_TRACE_VERSION)) {
        STAGE("borrow: the game used the buffer in an earlier start of this version -> not borrowed");
        return 0;
    }
    for (int i = 0; i < BR_N; i++) {
        if (!g_br.t.b[i].va) continue;
        if (br_idle(&g_br.t, i) >= BR_IDLE) br_sample(i, one);
        const char *no = br_why_not(&g_br.t, i, one);
        if (!no && !br_vq_ok(g_br.t.b[i].va, one, &q)) no = "not one block of DirectMemory";
        STAGE("borrow: idx %d 0x%llx unused for %u flips, %u samples: %s", i, (unsigned long long)g_br.t.b[i].va, br_idle(&g_br.t, i), g_br.t.b[i].nsig, no ? no : "idle");
        if (!no && pick < 0) { pick = i; g_br.lo = q.start; g_br.hi = q.end; }
    }
    const int n = br_list(&g_br.t, s, sizeof(s), &all);
    STAGE("borrow: %d of %d game buffers idle at flip %u (%s) -> %s", n, all, g_br.t.n, s, pick < 0 ? "none can be borrowed" : "one generated frame, 0 new DM");
    if (pick < 0) return 0;
    g_br.idx = pick; g_br.va = g_br.t.b[pick].va; g_br.one = one; g_br.from = g_br.t.n; g_br.moved = 0;
    g_br.state = BR_ON;
    mem_arm(MEM_BORROW);
    return g_br.va;
}
static int br_refused(int32_t rc)   // VideoOut does not take the address a second time. 0: the scan-out was not a borrowed one
{
    char why[64];
    if (g_br.state != BR_ON) return 0;
    snprintf(why, sizeof(why), "VideoOut refused it (0x%08x)", (unsigned)rc);
    br_end(why, 1);
    return 1;
}
static void br_io_tick(uint64_t now)
{
    static uint64_t next;
    static int said, wrote;
    if (now < next) return;
    next = now + 250000ull;
    if (g_br.lost && !wrote) {
        char p[96], t[96];
        wrote = 1;
        br_lost_path(p, sizeof(p));
        const int n = snprintf(t, sizeof(t), "the game uses the buffer v=%s\n", VCFG_TRACE_VERSION), fd = sceKernelOpen(p, 0x601, 0666);
        if (fd >= 0) { sceKernelWrite(fd, t, (size_t)n); sceKernelClose(fd); }
    }
    if (said < 2 && g_br.t.n >= (said ? 3600u : 600u)) {
        char s[200];
        int all;
        said++;
        const int n = br_list(&g_br.t, s, sizeof(s), &all);
        STAGE("borrow: %d of %d registered game buffers idle at flip %u%s%s", n, all, g_br.t.n, n ? ": " : "", s);
    }
    if (g_br.state != BR_OFF || g_br.t.n >= 600u || g_canvas_mode || !mem_on(MEM_BORROW)) return;
    const size_t one = safe_surface_stride();
    for (int i = 0; one >= 0x10000u && i < BR_N; i++)
        if (g_br.t.b[i].va && !g_br.t.b[i].seen) br_sample(i, one);
}
#else
static void br_reg(int first, int n, void *const *va, const VoAttr *a) { (void)first; (void)n; (void)va; (void)a; }
static void br_flip(int idx) { (void)idx; }
static void br_io_tick(uint64_t now) { (void)now; }
#endif
#endif
