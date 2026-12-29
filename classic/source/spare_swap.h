// spare_swap (flag LOG_DIR/spare_swap: 1 = on, default off): with it a title that comes to the piece of spare.h gets other memory of
// its own that it does not use, and generation goes on. CUSA08308 fills its memory up to 27..34 free granules of 2 MB and comes to the
// piece after 23 to 56 minutes (measured 2026-12-28). A picture made of pieces is no way out: VideoOut refuses it (0x80290014, measured).
//  * The unit is a granule of 2 MB. sub[t] = the real granule for granule t of the title, who[] = the way back. Without an entry the
//    title gets what it asks for. No two granules of the title ever share a real one.
//  * One real granule is lent only while no mapping shows it and no call of the title is on its way to it (used, fresh). The title's
//    Map, BatchMap and Release calls run one after another under the lock, from the decision to the kernel's answer.
//  * An entry stays while the title has the granule mapped, so a second mapping of it shows the same memory. When nothing is left, entries
//    of granules that are not mapped are taken back: what the title had written there is gone (counted as lost).
//  * Nothing left at all: our picture is given back as without the swap, and the title gets the piece.
//  * VirtualQuery answers with the title's own physical addresses, and mappings that we have split are one again.
//  * Release of memory that is part of a swap: only the rest is released, the title sees a success.
//  * Known limit: display buffers that the title registers from swapped memory may be refused by VideoOut (not one physical run).
// Host-tested: tools/tests/test_spare_swap.py (threads, random calls, compared with a title without the swap).
#define SW_BATCH 24u                  // entries in one call to the kernel, on the title's stack
#define SW_FRESH_US 10000000ull       // the list of used memory is read anew this often
static struct {
    uint16_t sub[SP_BITS], who[SP_BITS];                       // granule + 1, 0 = none
    uint8_t own[SP_BITS / 8], used[SP_BITS / 8], fresh[SP_BITS / 8], ever[SP_BITS / 8];   // of real granules; fresh: mapped since the last walk began
    uint32_t on, ready, hold, lock, walk, active;              // hold: the piece counts as taken although our picture is away
    int owner;                                                 // the thread that has the lock: the kernel library may call a hooked function again
    uint32_t moved, split, stale, gives, lost, kept, failed, unknown, odd;   // counters for the log
    int type;                                                  // the memory type of the piece: only such memory is lent
    uint64_t next;
} g_sw;

static void sp_clr(uint8_t *b, uint64_t i) { b[i >> 3] &= (uint8_t)~(1u << (i & 7u)); }
static void sw_lock(void)
{
    for (uint32_t n = 0; __atomic_exchange_n(&g_sw.lock, 1u, __ATOMIC_ACQUIRE); n++) sceKernelUsleep(n < 20u ? 20 : 200);
    __atomic_store_n(&g_sw.owner, scePthreadGetthreadid(), __ATOMIC_RELAXED);
}
static void sw_unlock(void)
{
    __atomic_store_n(&g_sw.owner, 0, __ATOMIC_RELAXED);
    __atomic_store_n(&g_sw.lock, 0u, __ATOMIC_RELEASE);
}
static int sw_ready(void) { return (int)__atomic_load_n(&g_sw.ready, __ATOMIC_ACQUIRE); }
static uint32_t sw_active(void) { return __atomic_load_n(&g_sw.active, __ATOMIC_RELAXED); }
// Does this call of the title go through here? Not our own calls, and not a call inside one that is here already.
static int spare_swap_on(void)
{
    return __atomic_load_n(&g_sw.on, __ATOMIC_ACQUIRE) && !own_alloc_now() && __atomic_load_n(&g_sw.owner, __ATOMIC_RELAXED) != scePthreadGetthreadid();
}
static void sw_lost_path(char *p, size_t n) { snprintf(p, n, LOG_DIR "/spare_swap-%s.lost", g_title_id); }
static int sw_wanted(void)
{
    char p[72], t[96];
    if (!(flag_fd_text(sceKernelOpen(LOG_DIR "/spare_swap", 0, 0), t, sizeof(t)) ? t[0] != '0' : beta_default("spare_swap"))) return 0;
    sw_lost_path(p, sizeof(p));
    return !(flag_fd_text(sceKernelOpen(p, 0, 0), t, sizeof(t)) && mark_holds(t, VCFG_TRACE_VERSION));
}
static int sw_crashed(void)   // the crash handler: 1 = memory was swapped, so only the swap goes off and spare.h stays on
{
    if (!sw_active()) return 0;
    char p[72];
    sw_lost_path(p, sizeof(p));
    sp_mark(p, "a session with swapped memory crashed");
    return 1;
}

// All below with the lock.
static int sw_piece(uint64_t g)
{
    const uint64_t n = __atomic_load_n(&g_unmapped.len, __ATOMIC_ACQUIRE), at = __atomic_load_n(&g_unmapped.at, __ATOMIC_SEQ_CST);
    if (!n || (__atomic_load_n(&g_unmapped.out, __ATOMIC_SEQ_CST) && !__atomic_load_n(&g_sw.hold, __ATOMIC_SEQ_CST))) return 0;
    return g >= at / SP_GRID && g < (at + n) / SP_GRID;
}
static int sw_taken(uint64_t g) { return g_sw.who[g] || sw_piece(g); }
static uint64_t sw_real(uint64_t g) { return g < SP_BITS && g_sw.sub[g] ? g_sw.sub[g] - 1u : g; }
static uint64_t sw_title(uint64_t phys)   // a real address as the title knows it
{
    const uint64_t g = phys / SP_GRID;
    return g < SP_BITS && g_sw.who[g] ? (g_sw.who[g] - 1u) * SP_GRID + phys % SP_GRID : phys;
}
static uint64_t sw_end(uint64_t phys, uint64_t len) { return (phys + len + SP_GRID - 1u) / SP_GRID; }
static int sw_plain(uint64_t phys, uint64_t len)
{
    for (uint64_t g = phys / SP_GRID; g < sw_end(phys, len); g++)
        if (g < SP_BITS && (g_sw.sub[g] || sw_taken(g))) return 0;
    return 1;
}
static void sw_fresh(uint64_t phys, uint64_t len)   // before the kernel call
{
    for (uint64_t g = phys / SP_GRID; g < sw_end(phys, len) && g < SP_BITS; g++) sp_set(g_sw.fresh, sw_real(g), sw_real(g) + 1u);
}
static int sw_idle(uint64_t f, int clean)   // may real granule f be lent? clean: only one that the title has never mapped
{
    return f < SP_BITS && sp_bit(g_sw.own, f) && !sp_bit(g_sw.used, f) && !sp_bit(g_sw.fresh, f) && !sw_taken(f) && !(clean && sp_bit(g_sw.ever, f));
}
static uint64_t sw_find(uint64_t want, uint64_t s, uint64_t e)   // the first granule of the best run, not inside [s, e); SP_BITS = none
{
    for (int clean = 1; clean >= 0; clean--) {
        uint64_t best = SP_BITS, bn = 0;
        for (uint64_t i = SP_BITS, n = 0; i-- > 0 && bn < want; ) {   // from the top: heaps grow upwards
            n = sw_idle(i, clean) && (i < s || i >= e) ? n + 1u : 0;
            if (n > bn) { bn = n; best = i; }
        }
        if (bn) return best;
    }
    return SP_BITS;
}
static void sw_drop(uint64_t t)
{
    g_sw.who[g_sw.sub[t] - 1u] = 0;
    g_sw.sub[t] = 0;
    __atomic_sub_fetch(&g_sw.active, 1u, __ATOMIC_RELAXED);
}
static int sw_assign(uint64_t phys, uint64_t len)   // each granule of the range gets a real one. 0 = not enough, nothing changed
{
    const uint64_t s = phys / SP_GRID, e = sw_end(phys, len);
    if (e > SP_BITS) return 0;
    uint64_t want = 0, prev = SP_BITS, g;
    for (g = s; g < e; g++) want += !g_sw.sub[g] && sw_taken(g);
    uint8_t was[SP_BITS / 8];
    memset(was, 0, sizeof(was));
    for (g = s; g < e; g++) {
        if (g_sw.sub[g] || !sw_taken(g)) { prev = sw_real(g); continue; }
        uint64_t f = prev + 1u;
        if ((f >= s && f < e) || !sw_idle(f, 0)) f = sw_find(want, s, e);
        if (f >= SP_BITS) break;
        g_sw.sub[g] = (uint16_t)(f + 1u);
        g_sw.who[f] = (uint16_t)(g + 1u);
        __atomic_add_fetch(&g_sw.active, 1u, __ATOMIC_RELAXED);
        sp_set(was, g, g + 1u);
        prev = f;
        want--;
    }
    const int ok = g == e;
    for (g = s; g < e; g++) {
        if (!sp_bit(was, g)) continue;
        if (!ok) { sw_drop(g); continue; }
        g_sw.moved++;
        if (sp_bit(g_sw.ever, sw_real(g))) g_sw.stale++;
    }
    return ok;
}
static void sw_reclaim(uint64_t phys, uint64_t len)   // entries whose memory is not mapped, but not those of the call that needs one
{
    for (uint64_t t = 0; t < SP_BITS; t++) {
        const uint64_t f = sw_real(t);
        if (!g_sw.sub[t] || sp_bit(g_sw.used, f) || sp_bit(g_sw.fresh, f) || (t >= phys / SP_GRID && t < sw_end(phys, len))) continue;
        sw_drop(t);
        g_sw.lost++;
    }
}
// The walk of spare.h with the swap on. What the title maps meanwhile is in fresh, what is lent counts as used for the caller.
static const char *sw_walk(SpMap *m, int type, int past_pool)
{
    while (__atomic_exchange_n(&g_sw.walk, 1u, __ATOMIC_ACQUIRE)) sceKernelUsleep(200);
    sw_lock();
    for (uint32_t i = 0; i < SP_BITS / 8; i++) { g_sw.used[i] |= g_sw.fresh[i]; g_sw.fresh[i] = 0; }
    const uint32_t gone = g_sw.kept;
    sw_unlock();
    const char *why = sp_walk(m, type, past_pool);
    sw_lock();
    for (uint32_t i = 0; !why && i < SP_BITS / 8; i++) {
        g_sw.used[i] = m->used[i] | g_sw.fresh[i];
        g_sw.own[i] = gone == g_sw.kept ? m->own[i] : m->own[i] & g_sw.own[i];   // the title has released something in between
        m->own[i] = g_sw.own[i];
        g_sw.ever[i] |= g_sw.used[i];
        m->used[i] = g_sw.used[i];
    }
    for (uint64_t g = 0; !why && g < SP_BITS; g++) if (g_sw.who[g]) sp_set(m->used, g, g + 1u);
    sw_unlock();
    __atomic_store_n(&g_sw.walk, 0u, __ATOMIC_RELEASE);
    return why;
}
static void sw_refresh(void)
{
    SpMap m;
    sw_walk(&m, g_sw.type, 0);
    __atomic_store_n(&g_sw.next, sceKernelGetProcessTime() + SW_FRESH_US, __ATOMIC_RELAXED);
}
// Memory for a call of the title that needs a swap. The lock is let go meanwhile. 0 = there is none, the kernel will refuse the call.
static int sw_prepare(uint64_t phys, uint64_t len)
{
    for (int step = 0; ; step++) {
        if (sw_assign(phys, len)) return 1;
        if (step) {
            sw_reclaim(phys, len);
            if (sw_assign(phys, len)) return 1;
        }
        if (step == 3) { g_sw.failed++; return 0; }
        const int there = g_unmapped.len && (!g_unmapped.out || g_sw.hold);
        sw_unlock();
        if (step == 1 && there) {   // everything is in use: the title gets the piece itself
            __atomic_add_fetch(&g_sw.gives, 1u, __ATOMIC_RELAXED);
            sp_come(phys, 0, 1);
        }
        sw_refresh();
        sw_lock();
    }
}
static uint64_t sw_run(uint64_t phys, uint64_t end, uint64_t *real)   // the first part of [phys, end) that is one physical run
{
    uint64_t g = phys / SP_GRID;
    *real = sw_real(g) * SP_GRID + phys % SP_GRID;
    while ((g + 1u) * SP_GRID < end && sw_real(g + 1u) == sw_real(g) + 1u) g++;
    return ((g + 1u) * SP_GRID < end ? (g + 1u) * SP_GRID : end) - phys;
}
static void sw_undo(uint64_t va, uint64_t len)
{
    if (!len) return;
    own_alloc_inc();
    sceKernelMunmap((void *)(uintptr_t)va, len);
    own_alloc_dec();
}
static int32_t sw_entry(const OrbisBatchMapEntry *e, int flags, int is_bm2)   // one MAP_DIRECT entry as several
{
    OrbisBatchMapEntry part[SW_BATCH];
    const uint64_t phys = (uint64_t)e->offset, end = phys + e->length, va = (uint64_t)(uintptr_t)e->start;
    uint64_t at = phys, done = phys;
    uint32_t parts = 0;
    while (at < end) {
        uint32_t n = 0;
        for (; n < SW_BATCH && at < end; n++) {
            uint64_t real = 0;
            const uint64_t len = sw_run(at, end, &real);
            part[n] = *e;
            part[n].start = (void *)(uintptr_t)(va + (at - phys));
            part[n].offset = (off_t)real;
            part[n].length = len;
            at += len;
        }
        int did = 0;
        const int32_t r = call_orig_batch_map(part, (int)n, &did, flags, is_bm2);
        if (r != 0) {
            for (int i = 0; i < did && i < (int)n; i++) done += part[i].length;
            sw_undo(va, done - phys);
            return r;
        }
        done = at;
        parts += n;
    }
    if (parts > 1u) g_sw.split++;
    return 0;
}
static int32_t spare_swap_batch(void *entries, int num, int *out, int flags, int is_bm2)
{
    OrbisBatchMapEntry *e = entries;
    int done = 0;
    int32_t r = 0;
    sw_lock();
    if (!e || num <= 0) {
        r = call_orig_batch_map(entries, num, out, flags, is_bm2);
        sw_unlock();
        return r;
    }
    while (done < num && r == 0) {
        int j = done;
        for (; j < num; j++) {
            const int op = e[j].operation;
            if (op < 0 || op > 4) { g_sw.unknown++; g_sw.odd = (uint32_t)op; }
            if (op != 0 || !e[j].length) continue;
            if (sw_ready() && e[j].start && !sw_plain((uint64_t)e[j].offset, e[j].length)) break;
            sw_fresh((uint64_t)e[j].offset, e[j].length);
        }
        if (j > done) {
            int did = 0;
            r = call_orig_batch_map(&e[done], j - done, &did, flags, is_bm2);
            done = r == 0 ? j : done + did;
            continue;
        }
        const int ok = sw_prepare((uint64_t)e[j].offset, e[j].length);
        sw_fresh((uint64_t)e[j].offset, e[j].length);
        if (ok) r = sw_entry(&e[j], flags, is_bm2);
        else { int did = 0; r = call_orig_batch_map(&e[j], 1, &did, flags, is_bm2); }
        if (r == 0) done++;
    }
    sw_unlock();
    if (out) *out = done;
    return r;
}
static int32_t spare_swap_map(void **addr, size_t len, int type, int prot, int flags, long phys, size_t align, const char *name, int kind)
{
    int32_t r;
    sw_lock();
    if (!sw_ready() || !addr || !len || phys < 0 || sw_plain((uint64_t)phys, len) || !sw_prepare((uint64_t)phys, len)) {
        if (len && phys >= 0) sw_fresh((uint64_t)phys, len);
        r = call_orig_map(addr, len, type, prot, flags, phys, align, name, kind);
        sw_unlock();
        return r;
    }
    sw_fresh((uint64_t)phys, len);
    const uint64_t s = (uint64_t)phys, end = s + len;
    uint64_t real = 0;
    if (sw_run(s, end, &real) == len) {
        r = call_orig_map(addr, len, type, prot, flags, (long)real, align, name, kind);
        sw_unlock();
        return r;
    }
    void *base = *addr;
    r = 0;
    if (!(flags & 0x10 /*MAP_FIXED*/)) {   // the kernel chooses the place: all of it first, then the parts into it
        int32_t (*reserve)(void **, size_t, int, size_t) = NULL;
        if (sceKernelDlsym(0x2001, "sceKernelReserveVirtualRange", (void **)&reserve) != 0 || !reserve) r = (int32_t)0x8002000C;
        else r = reserve(&base, len, 0, align > SP_GRID ? align : SP_GRID);
    }
    const int held = r == 0 && !(flags & 0x10), into = held ? (flags | 0x10) & ~0x80 /*NO_OVERWRITE*/ : flags;
    uint64_t at = s;
    while (r == 0 && at < end) {
        const uint64_t n = sw_run(at, end, &real);
        void *va = (uint8_t *)base + (at - s);
        r = call_orig_map(&va, n, type, prot, into, (long)real, 0, name, kind);
        if (r == 0) at += n;
    }
    if (r == 0) { *addr = base; g_sw.split++; }
    else sw_undo((uint64_t)(uintptr_t)base, held ? len : at - s);
    sw_unlock();
    return r;
}

// Release: 0 = goes on as it is, 1 = done here, rel->r is the answer. The lock stays up to spare_swap_rel_end, after the kernel's answer.
static int spare_swap_rel(uint64_t phys, uint64_t len, int checked, SwRel *rel)
{
    if (!spare_swap_on() || !len) return 0;
    rel->held = 1;
    const uint64_t s = phys / SP_GRID, e = sw_end(phys, len) < SP_BITS ? sw_end(phys, len) : SP_BITS;
    int whole;
    for (int again = 0; ; again = 1) {
        sw_lock();
        if (!sw_ready()) return 0;   // spare_game_mem has dealt with it
        int piece = 0;
        whole = 1;
        for (uint64_t g = s; g < e; g++) {
            piece |= sw_piece(g);
            const int in = g * SP_GRID >= phys && (g + 1u) * SP_GRID <= phys + len;
            const uint64_t f = sw_real(g), t = g_sw.who[g] ? g_sw.who[g] - 1u : g;
            if ((g_sw.sub[g] || g_sw.who[g]) && (!in || f < s || f >= e || t < s || t >= e)) whole = 0;
        }
        if (!piece) break;
        const uint64_t at = g_unmapped.at, n = g_unmapped.len;
        if (!whole || again || at < phys || at + n > phys + len) { whole = 0; break; }
        sw_unlock();
        sp_come(phys, 1, 1);   // all of the piece is released: our picture goes first
    }
    g_sw.kept++;   // for a walk that is under way
    if (whole) {
        for (uint64_t g = s; g < e; g++) {
            if (g_sw.sub[g]) sw_drop(g);
            sp_clr(g_sw.own, g);
        }
        return 0;
    }
    rel->r = 0;
    for (uint64_t g = s; g < e; ) {   // only what is not part of a swap
        uint64_t k = g;
        while (k < e && !g_sw.sub[k] && !sw_taken(k)) sp_clr(g_sw.own, k++);
        if (k == g) { g++; continue; }
        const uint64_t a = g * SP_GRID > phys ? g * SP_GRID : phys, b = k * SP_GRID < phys + len ? k * SP_GRID : phys + len;
        const int32_t q = handle_release_dm_common((off_t)a, b - a, checked, NULL);   // past here, its other checks stay
        if (q != 0) rel->r = q;
        g = k;
    }
    return 1;
}
static void spare_swap_rel_end(SwRel *rel) { if (rel->held) sw_unlock(); }

// An answer of VirtualQuery about direct memory, as the title would get it without the swap.
static void spare_swap_query(uint64_t addr, OrbisKernelVirtualQueryInfo *v)
{
    if (!sw_active() || !v->isDirectMemory || v->isPooledMemory || !spare_swap_on()) return;
    const uint64_t b = (uint64_t)(uintptr_t)v->unk01, t = (uint64_t)(uintptr_t)v->unk02, p = (uint64_t)v->offset;
    uint64_t q = addr;
    if (q < b || q >= t) q = b;
    sw_lock();
    uint64_t lo = q, hi = q + 1u, rb = b, rt = t, rp = p;   // rb, rt, rp: the region of the kernel that lo or hi is in
    for (int i = 0; i < (int)SP_BITS; i++) {   // downwards
        const uint64_t phys = rp + (lo - rb), in = phys % SP_GRID;
        if (lo > rb) {
            if (in && in <= lo - rb) { lo -= in; continue; }
            if (in) { lo = rb; continue; }
            if (sw_title(phys - 1u) + 1u != sw_title(phys)) break;
            lo -= lo - rb < SP_GRID ? lo - rb : SP_GRID;
            continue;
        }
        OrbisKernelVirtualQueryInfo o;
        memset(&o, 0, sizeof(o));
        if (!lo || sp_vq(lo - 1u, 0, &o) != 0 || !o.isDirectMemory || o.isPooledMemory || o.unk04 != v->unk04 || o.unk05 != v->unk05 || (uint64_t)(uintptr_t)o.unk02 != lo) break;
        const uint64_t last = (uint64_t)o.offset + (lo - (uint64_t)(uintptr_t)o.unk01) - 1u;
        if (last + 1u == phys || sw_title(last) + 1u != sw_title(phys)) break;   // a border of the title's own, or not one run for it either
        rb = (uint64_t)(uintptr_t)o.unk01; rp = (uint64_t)o.offset;
        const uint64_t back = last % SP_GRID + 1u;
        lo -= back < lo - rb ? back : lo - rb;
    }
    const uint64_t first = sw_title(rp + (lo - rb));
    rb = b; rp = p;
    for (int i = 0; i < (int)SP_BITS; i++) {   // upwards; hi is the end so far
        const uint64_t last = rp + (hi - rb) - 1u, rest = SP_GRID - 1u - last % SP_GRID;
        if (hi < rt) {
            if (rest) { hi += rest < rt - hi ? rest : rt - hi; continue; }
            if (sw_title(last) + 1u != sw_title(last + 1u)) break;
            hi += SP_GRID < rt - hi ? SP_GRID : rt - hi;
            continue;
        }
        OrbisKernelVirtualQueryInfo o;
        memset(&o, 0, sizeof(o));
        if (sp_vq(hi, 0, &o) != 0 || !o.isDirectMemory || o.isPooledMemory || o.unk04 != v->unk04 || o.unk05 != v->unk05 || (uint64_t)(uintptr_t)o.unk01 != hi) break;
        const uint64_t next = (uint64_t)o.offset;
        if (last + 1u == next || sw_title(last) + 1u != sw_title(next)) break;
        rb = hi; rt = (uint64_t)(uintptr_t)o.unk02; rp = next;
        hi++;
    }
    sw_unlock();
    v->unk01 = (void *)(uintptr_t)lo;
    v->unk02 = (void *)(uintptr_t)hi;
    v->offset = (off_t)first;
}

static void sw_place(uint64_t at, uint64_t len)   // the piece is there from now on, for the calls that follow
{
    sw_lock();
    __atomic_store_n(&g_unmapped.at, at, __ATOMIC_SEQ_CST);
    __atomic_store_n(&g_unmapped.len, len, __ATOMIC_SEQ_CST);
    sw_unlock();
}
static void sw_hold(uint64_t at)   // our picture is about to come back to this place
{
    sw_lock();
    __atomic_store_n(&g_unmapped.at, at, __ATOMIC_SEQ_CST);
    __atomic_store_n(&g_sw.hold, 1u, __ATOMIC_SEQ_CST);
    sw_unlock();
}
static void sw_hold_end(void) { __atomic_store_n(&g_sw.hold, 0u, __ATOMIC_SEQ_CST); }
static int sw_held(void) { return (int)__atomic_load_n(&g_sw.hold, __ATOMIC_SEQ_CST); }
// The title's calls go through here from sw_arm on, so that the walk after it misses none. They are changed only after sw_go. There is
// no way back to off: the title may have swapped memory. Memory that the plugin has cut from the title's (shave) is not told apart here.
static int sw_armed(void) { return (int)__atomic_load_n(&g_sw.on, __ATOMIC_ACQUIRE); }
static void sw_arm(int type)
{
    if (sw_armed() || g_shave_n || !sw_wanted()) return;
    g_sw.type = type;
    __atomic_store_n(&g_sw.on, 1u, __ATOMIC_SEQ_CST);
}
static void sw_go(void)
{
    if (!sw_armed() || sw_ready()) return;
    __atomic_store_n(&g_sw.ready, 1u, __ATOMIC_SEQ_CST);
    STAGE("SPARE SWAP: on, the title gets other memory instead of our picture's (0x%llx)", (unsigned long long)g_unmapped.at);
}
static void sw_io(void)   // the worker: keeps the list of used memory new and says what has happened
{
    static uint32_t said, odd;
    if (!sw_ready()) return;
    const uint64_t now = sceKernelGetProcessTime();
    if (now >= __atomic_load_n(&g_sw.next, __ATOMIC_RELAXED)) sw_refresh();
    if (g_sw.unknown && !odd) { odd = 1; SP_SAY("SPARE SWAP: a batch entry of a kind that is not known (%u), passed on as it is", g_sw.odd); }
    static uint64_t next;
    const uint32_t sum = g_sw.moved + g_sw.gives + g_sw.failed + g_sw.lost;
    if (sum == said || now < next) return;
    if (!said) STAGE("SPARE SWAP: the title came to our picture at 0x%llx and got other memory, generation goes on", (unsigned long long)g_unmapped.at);
    said = sum;
    next = now + 10000000ull;
    lg("SPARE SWAP: %u granules swapped now, %u in all, %u of them used before, %u mappings split, %u taken back, picture given %u times, no memory %u times\n",
       sw_active(), g_sw.moved, g_sw.stale, g_sw.split, g_sw.lost, g_sw.gives, g_sw.failed);
}
