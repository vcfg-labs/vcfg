// spare_swap (flag LOG_DIR/spare_swap: 1 = on, default off): with it a title that comes to the piece of spare.h gets other memory of
// its own that it does not use, and generation goes on. CUSA08308 fills its memory up to 27..34 free granules of 2 MB and comes to the
// piece after 23 to 56 minutes (measured 2026-12-28). A picture made of pieces is no way out: VideoOut refuses it (0x80290014, measured).
//  * It works in units of 128 KB, the size of most mappings of CUSA08308: when no granule of 2 MB is free any more, some 300 MB are
//    still free between its mappings (measured 2026-12-29). sub[t] = the real unit for unit t of the title, who[] = the way back.
//    Without an entry the title gets what it asks for. No two units of the title ever share a real one.
//  * One real unit is lent only while no mapping shows it and no call of the title is on its way to it (used, fresh). A call that
//    needs no swap marks its units under the lock and goes to the kernel without it (g_sw_out: such calls). One that needs a swap
//    keeps the lock from the decision to the kernel's answer.
//  * An entry stays while the title has the unit mapped, so a second mapping of it shows the same memory. When nothing is left, entries
//    of units that are not mapped are taken back: what the title had written there is gone (counted as lost).
//  * Nothing left at all: our picture is given back as without the swap, and the title gets the piece.
//  * VirtualQuery answers with the title's own physical addresses, and mappings that we have split are one again.
//  * Release: the title's mappings of swapped memory go, as with the kernel. A unit that is lent is kept (freed) and released later,
//    when it is not lent any more. A release on our picture gives it back.
//  * Our picture is also given back when the title comes to it with a mapping large enough for a display buffer and there is no other
//    memory in one physical run (VideoOut wants that), or after the title has changed the type of memory that is lent.
//    The same for a batch entry without an address, which cannot be split.
//  * No memory for a swap although our picture is gone: the call is refused (EBUSY). It never gets a unit that is lent.
// Known limits: a mapping of 8 MB or more over units that are lent, away from our picture, is split: as a display buffer VideoOut
// would refuse it (counted). A title that changes the type of lent memory loses that real unit for later swaps, so EBUSY comes
// earlier. A unit of a swap that the title releases in two parts stays allocated. A unit that is released while it is lent and still
// mapped cannot be allocated again before the later release. Lent memory has the type of the piece, whatever type the call asks for. A
// mapping that fails half-way leaves a hole where the title had reserved the addresses. A thread that unmaps memory while another one
// releases it may lose what it maps there at that moment. An address space of more than 65536 regions is not read to its end: no swap
// then. A thread that is suspended in a call with a swap stops the title's other calls: after three seconds the mark is written
// (sw_lock).
// Host-tested: tools/tests/test_spare_swap.py (threads, random calls, compared with a title without the swap).
#define SW_BATCH 24u                  // entries in one call to the kernel, on the title's stack
#define SW_BUSY ((int32_t)0x80020010)
#define SW_FRESH_US 10000000ull       // the list of used memory is read anew this often
#define SW_BIG 0x7E0000ull            // a mapping from this size on may be a display buffer (1920x1080)
#define SW_CALLS 32u                  // calls without a swap that are with the kernel at one time
#define SW_DRAIN 25u                  // a walk waits this many times 200 us for them to end
#ifndef SW_HANG
#define SW_HANG 15000u                // turns of 200 us in sw_lock. Counted, not timed: rest mode stops the title, not the clock
#endif
static struct {
    uint16_t sub[SW_UNITS], who[SW_UNITS];                       // unit + 1, 0 = none
    uint8_t own[SW_UNITS / 8], used[SW_UNITS / 8], fresh[SW_UNITS / 8], ever[SW_UNITS / 8];   // of real units; fresh: mapped since the last walk began
    uint8_t freed[SW_UNITS / 8];                                // the title has released it, the kernel has not yet
    uint32_t on, ready, hold, lock, walk, active;              // hold: the piece counts as taken although our picture is away; walk: walks under way
    uint32_t turns, typed;                                     // turns: how often the lock was taken; typed: lent memory has another type now
    uint32_t hung;                                             // the mark of sw_hangs is written
    uint32_t begun, seen;                                      // walks: the number of the last one that began, and of the newest one whose list is in own and used
    int owner;                                                 // the thread that has the lock: the kernel library may call a hooked function again
    uint32_t moved, split, stale, gives, lost, kept, owed, failed, unknown, odd, large, cut;   // counters for the log
    int type, got;                                             // got: the type that lent memory has now. type: the memory type of the piece: only such memory is lent
    uint64_t next;
} g_sw;
static struct { int who; uint32_t rel; } g_sw_out[SW_CALLS];   // who: the thread of a call without a swap that is with the kernel, 0 = free

#define SW_WALKS 3u                   // walks that may run at one time
static SwMap g_sw_map[SW_WALKS];
static uint32_t g_sw_map_in[SW_WALKS];
static void sp_clr(uint8_t *b, uint64_t i) { b[i >> 3] &= (uint8_t)~(1u << (i & 7u)); }
static void sw_lost_path(char *p, size_t n) { snprintf(p, n, LOG_DIR "/spare_swap-%s.lost", g_title_id); }
static void sw_hangs(void)   // one call has the lock for seconds: not again in this version, if the title does not come out of it
{
    if (__atomic_exchange_n(&g_sw.hung, 1u, __ATOMIC_RELAXED)) return;
    char p[72];
    sw_lost_path(p, sizeof(p));
    sp_mark(p, "the title's memory calls stood still");
}
static void sw_lock(void)
{
    uint32_t seen = __atomic_load_n(&g_sw.turns, __ATOMIC_RELAXED), same = 0;
    for (uint32_t n = 0; __atomic_exchange_n(&g_sw.lock, 1u, __ATOMIC_ACQUIRE); n++) {
        sceKernelUsleep(n < 20u ? 20 : 200);
        const uint32_t turns = __atomic_load_n(&g_sw.turns, __ATOMIC_RELAXED);
        same = turns == seen ? same + 1u : 0;
        seen = turns;
        if (same == SW_HANG) sw_hangs();
    }
    __atomic_add_fetch(&g_sw.turns, 1u, __ATOMIC_RELAXED);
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
    if (!__atomic_load_n(&g_sw.on, __ATOMIC_ACQUIRE) || own_alloc_now()) return 0;
    const int me = scePthreadGetthreadid();
    if (__atomic_load_n(&g_sw.owner, __ATOMIC_RELAXED) == me) return 0;
    for (uint32_t i = 0; i < SW_CALLS; i++) if (__atomic_load_n(&g_sw_out[i].who, __ATOMIC_RELAXED) == me) return 0;
    return 1;
}
// A call without a swap, its units are marked: the lock is let go while the kernel works. 0 = no place in the list, the lock stays.
static uint32_t sw_out(uint32_t rel)
{
    for (uint32_t i = 0; i < SW_CALLS; i++) {
        if (__atomic_load_n(&g_sw_out[i].who, __ATOMIC_ACQUIRE)) continue;
        g_sw_out[i].rel = rel;
        __atomic_store_n(&g_sw_out[i].who, scePthreadGetthreadid(), __ATOMIC_RELEASE);
        sw_unlock();
        return i + 1u;
    }
    return 0;
}
static void sw_in(uint32_t out)   // the kernel has answered. Without the lock afterwards
{
    if (out) __atomic_store_n(&g_sw_out[out - 1u].who, 0, __ATOMIC_RELEASE);
    else sw_unlock();
}
static uint32_t sw_calls(uint32_t *rel)   // how many are with the kernel, rel: releases
{
    uint32_t n = 0;
    *rel = 0;
    for (uint32_t i = 0; i < SW_CALLS; i++) {
        if (!__atomic_load_n(&g_sw_out[i].who, __ATOMIC_ACQUIRE)) continue;
        n++;
        *rel += g_sw_out[i].rel;
    }
    return n;
}
static int sw_wanted(void)
{
    char p[72], t[96];
    if (!(flag_fd_text(sceKernelOpen(LOG_DIR "/spare_swap", 0, 0), t, sizeof(t)) ? t[0] != '0' : beta_default("spare_swap"))) return 0;
    sw_lost_path(p, sizeof(p));
    return !(flag_fd_text(sceKernelOpen(p, 0, 0), t, sizeof(t)) && mark_holds(t, VCFG_TRACE_VERSION));
}
static int sw_crashed(void)   // the crash handler: 1 = memory was swapped, so only the swap goes off and spare.h stays on
{
    if (!__atomic_load_n(&g_sw.moved, __ATOMIC_RELAXED)) return 0;   // also when all of it was taken back: the title may have kept an address
    char p[72];
    sw_lost_path(p, sizeof(p));
    sp_mark(p, "a session with swapped memory crashed");
    return 1;
}

// All below with the lock, sw_title also without.
static int sw_piece(uint64_t g)
{
    const uint64_t n = __atomic_load_n(&g_unmapped.len, __ATOMIC_ACQUIRE), at = __atomic_load_n(&g_unmapped.at, __ATOMIC_SEQ_CST);
    if (!n || (__atomic_load_n(&g_unmapped.out, __ATOMIC_SEQ_CST) && !__atomic_load_n(&g_sw.hold, __ATOMIC_SEQ_CST))) return 0;
    return g >= at / SW_UNIT && g < (at + n) / SW_UNIT;
}
static int sw_taken(uint64_t g) { return g_sw.who[g] || sw_piece(g); }
static uint64_t sw_real(uint64_t g) { return g < SW_UNITS && g_sw.sub[g] ? g_sw.sub[g] - 1u : g; }
static uint64_t sw_title(uint64_t phys)   // a real address as the title knows it
{
    const uint64_t g = phys / SW_UNIT, t = g < SW_UNITS ? __atomic_load_n(&g_sw.who[g], __ATOMIC_RELAXED) : 0;
    return t ? (t - 1u) * SW_UNIT + phys % SW_UNIT : phys;
}
static uint64_t sw_end(uint64_t phys, uint64_t len) { return (phys + len + SW_UNIT - 1u) / SW_UNIT; }
static int sw_plain(uint64_t phys, uint64_t len)
{
    if (phys + len < phys || sw_end(phys, len) > SW_UNITS) return 1;   // no such memory: the kernel says so
    for (uint64_t g = phys / SW_UNIT; g < sw_end(phys, len); g++)
        if (g < SW_UNITS && (g_sw.sub[g] || sw_taken(g))) return 0;
    return 1;
}
static void sw_fresh(uint64_t phys, uint64_t len)   // before the kernel call
{
    for (uint64_t g = phys / SW_UNIT; g < sw_end(phys, len) && g < SW_UNITS; g++) sw_set(g_sw.fresh, sw_real(g), sw_real(g) + 1u);
}
static int sw_idle(uint64_t f, int clean)   // may real unit f be lent? clean: only one that the title has never mapped
{
    return f < SW_UNITS && sp_bit(g_sw.own, f) && !sp_bit(g_sw.used, f) && !sp_bit(g_sw.fresh, f) && !sw_taken(f) && !(clean && sp_bit(g_sw.ever, f));
}
// The first unit of the best run, SW_UNITS = none. Inside [s, e) only what this call does not use itself. Memory that the title has used
// before goes last, except when the call has to get one run (whole).
static uint64_t sw_find(uint64_t want, uint64_t s, uint64_t e, int whole)
{
    for (int clean = 1; clean >= 0; clean--) {
        uint64_t best = SW_UNITS, bn = 0;
        for (uint64_t i = SW_UNITS, n = 0; i-- > 0 && bn < want; ) {   // from the top: heaps grow upwards
            n = sw_idle(i, clean) && (i < s || i >= e || g_sw.sub[i]) ? n + 1u : 0;
            if (n > bn) { bn = n; best = i; }
        }
        if (bn >= want || (bn && !whole)) return best;
    }
    return SW_UNITS;
}
static void sw_drop(uint64_t t)
{
    __atomic_store_n(&g_sw.who[g_sw.sub[t] - 1u], 0, __ATOMIC_RELAXED);
    g_sw.sub[t] = 0;
    __atomic_sub_fetch(&g_sw.active, 1u, __ATOMIC_RELAXED);
}
static uint64_t sw_run(uint64_t phys, uint64_t end, uint64_t *real)   // the first part of [phys, end) that is one physical run
{
    uint64_t g = phys / SW_UNIT;
    *real = sw_real(g) * SW_UNIT + phys % SW_UNIT;
    while ((g + 1u) * SW_UNIT < end && sw_real(g + 1u) == sw_real(g) + 1u) g++;
    return ((g + 1u) * SW_UNIT < end ? (g + 1u) * SW_UNIT : end) - phys;
}
static int sw_assign(uint64_t phys, uint64_t len, int whole)   // each unit of the range gets a real one. 0 = not enough, or not one run (whole): nothing changed
{
    const uint64_t s = phys / SW_UNIT, e = sw_end(phys, len);
    if (e > SW_UNITS) return 0;
    uint64_t want = 0, prev = SW_UNITS, g;
    for (g = s; g < e; g++) want += !g_sw.sub[g] && sw_taken(g);
    static uint8_t was[SW_UNITS / 8];   // under the lock. Too much for the stack of a title's thread
    for (g = s; g < e; g++) sp_clr(was, g);
    for (g = s; g < e; g++) {
        if (g_sw.sub[g] || !sw_taken(g)) { prev = sw_real(g); continue; }
        uint64_t f = prev + 1u;
        if (!sw_idle(f, 0) || (f >= s && f < e && !g_sw.sub[f])) f = sw_find(want, s, e, whole);
        if (f >= SW_UNITS) break;
        g_sw.sub[g] = (uint16_t)(f + 1u);
        __atomic_store_n(&g_sw.who[f], (uint16_t)(g + 1u), __ATOMIC_RELAXED);
        __atomic_add_fetch(&g_sw.active, 1u, __ATOMIC_RELAXED);
        sw_set(was, g, g + 1u);
        prev = f;
        want--;
    }
    uint64_t first;
    const int ok = g == e && (!whole || sw_run(phys, phys + len, &first) == len);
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
    for (uint64_t t = 0; t < SW_UNITS; t++) {
        const uint64_t f = sw_real(t);
        if (!g_sw.sub[t] || sp_bit(g_sw.used, f) || sp_bit(g_sw.fresh, f) || (t >= phys / SW_UNIT && t < sw_end(phys, len))) continue;
        sw_drop(t);
        g_sw.lost++;
    }
}
static int32_t sw_free(uint64_t s, uint64_t e, uint64_t lo, uint64_t hi, int checked)   // releases what [s, e) has inside the bytes [lo, hi)
{
    const uint64_t a = s * SW_UNIT > lo ? s * SW_UNIT : lo, b = e * SW_UNIT < hi ? e * SW_UNIT : hi;
    for (uint64_t g = s; g < e; g++) sp_clr(g_sw.own, g);
    g_sw.kept++;   // for a walk that is under way
    return handle_release_dm_common((off_t)a, b - a, checked, NULL);   // past here, its other checks stay
}
static void sw_settle(void)   // what the title has released and nobody uses any more. After a walk
{
    if (!g_sw.owed) return;
    for (uint64_t t = 0; t < SW_UNITS; t++) {
        if (!sp_bit(g_sw.freed, t) || sp_bit(g_sw.used, t) || sp_bit(g_sw.fresh, t)) continue;
        if (g_sw.who[t]) { sw_drop(g_sw.who[t] - 1u); g_sw.lost++; }
        if (sw_piece(t)) continue;
        sp_clr(g_sw.freed, t);
        g_sw.owed--;
        sw_free(t, t + 1u, 0, ~0ull, 0);
    }
}
static int sw_other_type(uint64_t u)   // the list says that lent unit u is not of our type: ask for this one, the list may be old by now
{
    struct { uint64_t start, end; int32_t type; uint32_t pad; } q;
    memset(&q, 0, sizeof(q));
    if (sceKernelDirectMemoryQuery((off_t)(u * SW_UNIT), 0, (void *)&q, sizeof(q)) != 0 || q.start > u * SW_UNIT || q.end <= u * SW_UNIT) q.type = -1;   // not allocated at all
    if (q.type == g_sw.type) return 0;
    g_sw.got = q.type;
    return 1;
}
// The walk of spare.h with the swap on. What the title maps meanwhile is in fresh, what is lent counts as used for the caller. fresh
// starts anew only when no other walk needs it and no call is on its way to the kernel: this walk may not see what that one maps.
static const char *sw_walk(SpMap *m, int type, int past_pool)
{
    uint32_t rel = 0, out, k = 0, turns = 0;
    while (__atomic_exchange_n(&g_sw_map_in[k], 1u, __ATOMIC_ACQUIRE)) {
        k = (k + 1u) % SW_WALKS;
        if (k) continue;
        if (++turns >= SW_HANG) { sw_hangs(); return "the walks before it do not end"; }
        sceKernelUsleep(200);
    }
    SwMap *w = &g_sw_map[k];
    sw_lock();   // no new call starts
    for (uint32_t n = 0; (out = sw_calls(&rel)) && n < SW_DRAIN; n++) sceKernelUsleep(200);
    const int anew = !out && !g_sw.walk;
    for (uint32_t i = 0; i < SW_UNITS / 8u; i++) {
        g_sw.used[i] |= g_sw.fresh[i];
        g_sw.ever[i] |= g_sw.used[i];
        if (anew) g_sw.fresh[i] = 0;
    }
    g_sw.walk++;
    const uint32_t gone = g_sw.kept, nr = ++g_sw.begun;
    sw_unlock();
    const char *why = sp_walk_fine(m, type, past_pool, w);
    sw_lock();
    const int late = (int32_t)(nr - g_sw.seen) < 0;   // a walk that began after this one has ended before it: its list is the newer one
    if (!why && !late) g_sw.seen = nr;
    for (uint64_t u = 0; !why && !late && !g_sw.typed && u < SW_UNITS; u++)
        if (g_sw.who[u] && !sp_bit(w->own, u) && !sp_bit(g_sw.freed, u)) g_sw.typed = (uint32_t)sw_other_type(u);
    for (uint32_t i = 0; !why && !late && i < SW_UNITS / 8u; i++) {
        g_sw.used[i] = w->used[i] | g_sw.fresh[i];
        g_sw.own[i] = gone == g_sw.kept && !rel ? w->own[i] : w->own[i] & g_sw.own[i];   // the title has released something in between
        g_sw.own[i] &= (uint8_t)~g_sw.freed[i];
        g_sw.ever[i] |= g_sw.used[i];
    }
    for (uint64_t g = 0; !why && g < SP_BITS; g++) {   // for the caller: granules
        int own = 1, used = 0;
        for (uint64_t u = g * (SP_GRID / SW_UNIT); u < (g + 1u) * (SP_GRID / SW_UNIT); u++) {
            own &= u < SW_UNITS && sp_bit(g_sw.own, u);
            used |= u < SW_UNITS && (sp_bit(g_sw.used, u) || g_sw.who[u]);
        }
        if (!own) sp_clr(m->own, g);
        if (used) sp_set(m->used, g, g + 1u);
    }
    g_sw.walk--;
    sw_unlock();
    __atomic_store_n(&g_sw_map_in[k], 0u, __ATOMIC_RELEASE);
    return why;
}
static void sw_refresh(void)
{
    SpMap m;
    if (!sw_walk(&m, g_sw.type, 0)) {
        sw_lock();
        sw_settle();
        sw_unlock();
    }
    __atomic_store_n(&g_sw.next, sceKernelGetProcessTime() + SW_FRESH_US, __ATOMIC_RELAXED);
}
static int sw_on_piece(uint64_t phys, uint64_t len)   // to our picture, where the title has no other memory yet
{
    for (uint64_t g = phys / SW_UNIT; g < sw_end(phys, len) && g < SW_UNITS; g++) if (!g_sw.sub[g] && sw_piece(g)) return 1;
    return 0;
}
static void sw_forget(uint64_t phys, uint64_t len)   // a call that needs one run: entries in it whose memory is not mapped do not bind it
{
    uint64_t first;
    if (sw_end(phys, len) > SW_UNITS || sw_run(phys, phys + len, &first) == len) return;
    for (uint64_t t = phys / SW_UNIT; t < sw_end(phys, len); t++) {
        const uint64_t f = sw_real(t);
        if (!g_sw.sub[t] || sp_bit(g_sw.used, f) || sp_bit(g_sw.fresh, f)) continue;
        sw_drop(t);
        g_sw.lost++;
    }
}
// Memory for a call of the title that needs a swap. The lock is let go meanwhile. 0 = there is none, the call must not go to the kernel.
static int sw_prepare(uint64_t phys, uint64_t len, int one)   // one: the call cannot be split
{
    const int give = g_sw.typed && sw_on_piece(phys, len), large = one || len >= SW_BIG;
    for (int step = give; ; step++) {
        const int here = !(give && step == 1), whole = large && step < 2;   // whole: until our picture is given back
        if (large && step) sw_forget(phys, len);
        if (here && sw_assign(phys, len, whole)) return 1;
        if (here && step && !whole) {
            sw_reclaim(phys, len);
            if (sw_assign(phys, len, 0)) return 1;
        }
        if (step == 3) { g_sw.failed++; return 0; }
        const int there = g_unmapped.len && (!g_unmapped.out || g_sw.hold) && (!large || sw_on_piece(phys, len));   // large: is it our picture that is in the way?
        sw_unlock();
        if (step == 1 && there) {   // everything is in use, or the swap will not do: the title gets the piece itself
            __atomic_add_fetch(&g_sw.gives, 1u, __ATOMIC_RELAXED);
            if (len >= SW_BIG && large) __atomic_add_fetch(&g_sw.large, 1u, __ATOMIC_RELAXED);
            sp_come(phys, 0, 1);
        }
        sw_refresh();
        sw_lock();
    }
}
static int sw_undo(uint64_t va, uint64_t len)   // 1 = it is gone
{
    if (!len) return 1;
    own_alloc_inc();
    const int r = sceKernelMunmap((void *)(uintptr_t)va, len);
    own_alloc_dec();
    return r == 0;
}
static int32_t sw_entry(OrbisBatchMapEntry *e, int flags, int is_bm2)   // one MAP_DIRECT entry as several
{
    OrbisBatchMapEntry part[SW_BATCH];
    const uint64_t phys = (uint64_t)e->offset, end = phys + e->length, va = (uint64_t)(uintptr_t)e->start;
    uint64_t at = phys, done = phys;
    uint32_t parts = 0;
    uint64_t first = 0;
    if (!va) {   // the kernel chooses the place and may write it to the entry: only one part can go there
        if (sw_run(phys, end, &first) != e->length) { g_sw.failed++; return SW_BUSY; }
        int did = 0;
        e->offset = (off_t)first;
        const int32_t r = call_orig_batch_map(e, 1, &did, flags, is_bm2);
        e->offset = (off_t)phys;
        return r;
    }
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
    if (parts > 1u) { g_sw.split++; g_sw.cut += e->length >= SW_BIG; }
    return 0;
}
static int32_t spare_swap_batch(void *entries, int num, int *out, int flags, int is_bm2)
{
    OrbisBatchMapEntry *e = entries;
    int done = 0;
    int32_t r = 0;
    sw_lock();
    if (!e || num <= 0) {
        r = call_orig_batch_map(entries, num, out, flags, is_bm2);   // with the lock, or it would come here again
        sw_unlock();
        return r;
    }
    while (done < num && r == 0) {
        int j = done;
        for (; j < num; j++) {
            const int op = e[j].operation;
            if (op < 0 || op > 4) { g_sw.unknown++; g_sw.odd = (uint32_t)op; }
            if (op != 0 || !e[j].length) continue;
            g_sw_calls[e[j].length < SP_GRID ? 0 : e[j].length == SP_GRID ? 1 : 2]++;
            if (sw_ready() && !sw_plain((uint64_t)e[j].offset, e[j].length)) break;
            sw_fresh((uint64_t)e[j].offset, e[j].length);
        }
        if (j > done) {
            int did = 0;
            const uint32_t way = sw_out(0);
            r = call_orig_batch_map(&e[done], j - done, &did, flags, is_bm2);
            sw_in(way);
            done = r == 0 ? j : done + did;
            sw_lock();
            continue;
        }
        r = SW_BUSY;
        if (sw_prepare((uint64_t)e[j].offset, e[j].length, !e[j].start)) {
            sw_fresh((uint64_t)e[j].offset, e[j].length);
            r = sw_entry(&e[j], flags, is_bm2);
        }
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
    if (!sw_ready() || !addr || !len || phys < 0 || sw_plain((uint64_t)phys, len)) {
        if (len && phys >= 0) sw_fresh((uint64_t)phys, len);
        const uint32_t way = sw_out(0);
        r = call_orig_map(addr, len, type, prot, flags, phys, align, name, kind);
        sw_in(way);
        return r;
    }
    if (!sw_prepare((uint64_t)phys, len, 0)) {
        sw_unlock();
        return SW_BUSY;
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

static int sw_whole(uint64_t g, uint64_t phys, uint64_t len) { return g * SW_UNIT >= phys && (g + 1u) * SW_UNIT <= phys + len; }
static int sw_held_by(uint64_t phys, uint64_t len)   // is all of it allocated, as the title sees it? CheckedRelease refuses the call if not
{
    for (uint64_t g = phys / SW_UNIT; g < sw_end(phys, len); g++) if (g >= SW_UNITS || sp_bit(g_sw.freed, g)) return 0;
    for (uint64_t p = phys; p < phys + len; ) {
        struct { uint64_t start, end; int32_t type; uint32_t pad; } q;
        memset(&q, 0, sizeof(q));
        if (sceKernelDirectMemoryQuery((off_t)p, 0, (void *)&q, sizeof(q)) != 0 || q.start > p || q.end <= p) return 0;
        p = q.end;
    }
    return 1;
}
static int sw_unmap(uint64_t phys, uint64_t len)   // the title's mappings of its swapped units in this range. 0 = some may still be there
{
    uint64_t va = 0;
    int all = 1;
    for (uint32_t i = 0; i < SW_WALK_MAX; i++) {
        OrbisKernelVirtualQueryInfo v;
        memset(&v, 0, sizeof(v));
        const int32_t r = sp_vq(va, 1, &v);
        const uint64_t b = (uint64_t)(uintptr_t)v.unk01, t = (uint64_t)(uintptr_t)v.unk02, p = (uint64_t)v.offset;
        if (r != 0) return all && (uint32_t)r == 0x8002000Du;
        if (t <= b || t <= va) return 0;
        va = t;
        if (!v.isDirectMemory || v.isPooledMemory) continue;
        for (uint64_t f = p / SW_UNIT; f < sw_end(p, t - b) && f < SW_UNITS; f++) {
            if (!g_sw.who[f] || !sw_whole(g_sw.who[f] - 1u, phys, len)) continue;
            const uint64_t lo = f * SW_UNIT > p ? f * SW_UNIT : p, hi = (f + 1u) * SW_UNIT < p + (t - b) ? (f + 1u) * SW_UNIT : p + (t - b);
            // Munmap of the title does not wait for the lock: look again, other memory may be there by now.
            OrbisKernelVirtualQueryInfo now;
            memset(&now, 0, sizeof(now));
            const uint64_t at = b + (lo - p);
            if (sp_vq(at, 0, &now) != 0 || !now.isDirectMemory || (uint64_t)now.offset + (at - (uint64_t)(uintptr_t)now.unk01) != lo) { all = 0; continue; }   // the rest of the unit may still be mapped
            if (!sw_undo(at, hi - lo)) all = 0;
        }
    }
    return 0;
}
// Release: 0 = goes on as it is, 1 = done here, rel->r is the answer. spare_swap_rel_end comes after the kernel's answer.
static int spare_swap_rel(uint64_t phys, uint64_t len, int checked, SwRel *rel)
{
    if (!spare_swap_on() || !len) return 0;
    rel->held = 1;
    sw_lock();
    const uint64_t s = phys / SW_UNIT, e = sw_end(phys, len);
    if (phys + len < phys || e > SW_UNITS) return 0;   // the kernel refuses it
    int on_it = 0;
    for (uint64_t g = s; g < e; g++) on_it |= sw_piece(g);
    if (sw_ready() && on_it) {   // our picture goes first
        sw_unlock();
        sp_come(phys, 1, 1);
        sw_lock();
    }
    int mine = 0, subs = 0, lent = 0;
    for (uint64_t g = s; g < e; g++) lent |= g_sw.who[g] != 0;
    if (sw_ready() && lent) {   // what is lent in it and not mapped any more goes now: the title may allocate it anew at once
        sw_unlock();
        sw_refresh();
        sw_lock();
        for (uint64_t g = s; g < e; g++) {
            if (!g_sw.who[g] || sp_bit(g_sw.used, g) || sp_bit(g_sw.fresh, g)) continue;
            sw_drop(g_sw.who[g] - 1u);
            g_sw.lost++;
        }
    }
    for (uint64_t g = s; g < e; g++) {
        mine |= g_sw.sub[g] || sw_taken(g) || sp_bit(g_sw.freed, g);
        subs |= g_sw.sub[g] != 0;
    }
    if (!sw_ready() || !mine) {   // not ready: spare_game_mem has dealt with it
        for (uint64_t g = s; g < e; g++) sp_clr(g_sw.own, g);
        g_sw.kept++;
        rel->way = sw_out(1);
        return 0;
    }
    rel->r = 0;
    if (checked && !sw_held_by(phys, len)) { rel->r = (int32_t)0x80020002; return 1; }
    const int away = subs && sw_unmap(phys, len);
    for (uint64_t t = s; t < e; t++) {
        if (!g_sw.sub[t] || !sw_whole(t, phys, len)) continue;
        const uint64_t f = sw_real(t);
        if (away) { sp_clr(g_sw.used, f); sp_clr(g_sw.fresh, f); }
        sw_drop(t);   // without away the marks of f stay until a walk sees that it is not mapped
    }
    for (uint64_t g = s; g < e; ) {
        uint64_t k = g;
        while (k < e && !g_sw.sub[k] && !sw_taken(k) && !sp_bit(g_sw.freed, k)) k++;
        if (k > g) {
            const int32_t q = sw_free(g, k, phys, phys + len, checked);
            if (q != 0) rel->r = q;
            g = k;
            continue;
        }
        if (sw_whole(g, phys, len) && !sp_bit(g_sw.freed, g)) {
            sw_set(g_sw.freed, g, g + 1u);
            sp_clr(g_sw.own, g);
            g_sw.owed++;
        }
        g++;
    }
    return 1;
}
static void spare_swap_rel_end(SwRel *rel) { if (rel->held) sw_in(rel->way); }

// An answer of VirtualQuery about direct memory, as the title would get it without the swap. No lock: what is mapped keeps its entry.
static void spare_swap_query(uint64_t addr, OrbisKernelVirtualQueryInfo *v)
{
    if (!sw_active() || !v->isDirectMemory || v->isPooledMemory || !spare_swap_on()) return;
    const uint64_t b = (uint64_t)(uintptr_t)v->unk01, t = (uint64_t)(uintptr_t)v->unk02, p = (uint64_t)v->offset;
    uint64_t q = addr;
    if (q < b || q >= t) q = b;
    uint64_t lo = q, hi = q + 1u, rb = b, rt = t, rp = p;   // rb, rt, rp: the region of the kernel that lo or hi is in
    for (int i = 0; i < (int)SW_UNITS; i++) {   // downwards
        const uint64_t phys = rp + (lo - rb), in = phys % SW_UNIT;
        if (lo > rb) {
            if (in && in <= lo - rb) { lo -= in; continue; }
            if (in) { lo = rb; continue; }
            if (sw_title(phys - 1u) + 1u != sw_title(phys)) break;
            lo -= lo - rb < SW_UNIT ? lo - rb : SW_UNIT;
            continue;
        }
        OrbisKernelVirtualQueryInfo o;
        memset(&o, 0, sizeof(o));
        if (!lo || sp_vq(lo - 1u, 0, &o) != 0 || !o.isDirectMemory || o.isPooledMemory || o.unk04 != v->unk04 || o.unk05 != v->unk05 || (uint64_t)(uintptr_t)o.unk02 != lo) break;
        const uint64_t last = (uint64_t)o.offset + (lo - (uint64_t)(uintptr_t)o.unk01) - 1u;
        if (last + 1u == phys || sw_title(last) + 1u != sw_title(phys)) break;   // a border of the title's own, or not one run for it either
        rb = (uint64_t)(uintptr_t)o.unk01; rp = (uint64_t)o.offset;
        const uint64_t back = last % SW_UNIT + 1u;
        lo -= back < lo - rb ? back : lo - rb;
    }
    const uint64_t first = sw_title(rp + (lo - rb));
    rb = b; rp = p;
    for (int i = 0; i < (int)SW_UNITS; i++) {   // upwards; hi is the end so far
        const uint64_t last = rp + (hi - rb) - 1u, rest = SW_UNIT - 1u - last % SW_UNIT;
        if (hi < rt) {
            if (rest) { hi += rest < rt - hi ? rest : rt - hi; continue; }
            if (sw_title(last) + 1u != sw_title(last + 1u)) break;
            hi += SW_UNIT < rt - hi ? SW_UNIT : rt - hi;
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
// The title's calls go through here from sw_arm on, so that the walk after it misses none. They are changed only after sw_go. Off
// again only while nothing has been swapped (sw_off, a piece that never became our picture). Memory that the plugin has cut from the title's (shave) is not told apart here.
static int sw_armed(void) { return (int)__atomic_load_n(&g_sw.on, __ATOMIC_ACQUIRE); }
static void sw_arm(int type)
{
    if (sw_armed() || g_shave_n || !g_vquery_hooked || !sw_wanted()) return;
    g_sw.type = type;
    __atomic_store_n(&g_sw.on, 1u, __ATOMIC_SEQ_CST);
}
static void sw_go(void)
{
    if (!sw_armed() || sw_ready()) return;
    __atomic_store_n(&g_sw.ready, 1u, __ATOMIC_SEQ_CST);
    STAGE("SPARE SWAP: on, the title gets other memory instead of our picture's (0x%llx)", (unsigned long long)g_unmapped.at);
}
static void sw_off(void)
{
    sw_lock();
    if (!g_sw.moved && !g_sw.owed) {
        __atomic_store_n(&g_sw.ready, 0u, __ATOMIC_SEQ_CST);
        __atomic_store_n(&g_sw.on, 0u, __ATOMIC_SEQ_CST);
    }
    sw_unlock();
}
static void sw_io(void)   // the worker: keeps the list of used memory new and says what has happened
{
    static uint32_t said, odd;
    if (!sw_ready()) return;
    const uint64_t now = sceKernelGetProcessTime();
    if (now >= __atomic_load_n(&g_sw.next, __ATOMIC_RELAXED)) sw_refresh();
    if (g_sw.unknown && !odd) { odd = 1; SP_SAY("SPARE SWAP: a batch entry of a kind that is not known (%u), passed on as it is", g_sw.odd); }
    static uint64_t next;
    static uint32_t typed;
    if (g_sw.typed && !typed) { typed = 1; SP_SAY("SPARE SWAP: the title has changed the type of memory that it got instead of its own (%u pieces now, type %d instead of %d): no more of it, our picture is given back instead", sw_active(), g_sw.got, g_sw.type); }
    const uint32_t sum = g_sw.moved + g_sw.gives + g_sw.failed + g_sw.lost;
    if (sum == said || now < next) return;
    if (!said && g_sw.moved) STAGE("SPARE SWAP: the title came to our picture at 0x%llx and got other memory, generation goes on", (unsigned long long)g_unmapped.at);
    said = sum;
    next = now + 10000000ull;
    uint32_t idle = 0;
    sw_lock();
    for (uint64_t u = 0; u < SW_UNITS; u++) idle += (uint32_t)sw_idle(u, 0);
    sw_unlock();
    lg("SPARE SWAP: free %u of 128 KB, %u swapped now, %u in all, %u of them used before, %u mappings split (%u of 8 MB or more), %u taken back, picture given %u times (%u for a mapping of 8 MB or more), no memory %u times | mappings %u small, %u of 2 MB, %u larger\n",
       idle, sw_active(), g_sw.moved, g_sw.stale, g_sw.split, g_sw.cut, g_sw.lost, g_sw.gives, g_sw.large, g_sw.failed, g_sw_calls[0], g_sw_calls[1], g_sw_calls[2]);
}
