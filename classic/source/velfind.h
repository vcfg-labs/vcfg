// velfind.h - the velocity in an integer target that lies at another address in every other frame (part of gv.c, CUSA08609).
//
// Some engines keep their targets in one block of transient memory and place them anew for every frame. The scan names an address that is
// true for its own frame alone. What does not move is the pass: the lists set colour slot k to a target of the same format, pitch and size
// once a frame. So the lists of every frame are asked for that one register write (pm4_find_cb: packets are hopped over, nothing is decoded),
// the list it was in the last time first. It runs at the end of the frame, behind the game's last list, on the thread that submits.
//
// Which target it is, and whether something else of the frame lies in its memory behind its last draw, a look of the io thread says
// (gvlook.h): one whole frame in one walk. The pieces of a scan are of several frames, and in each of them the layout may be another one.
// This part only looks and writes two kinds of lines, VELUINT (the looks) and VELFIND (the search in every frame), into the log of dev builds.
#pragma once
#ifndef VF_ON
#if VCFG_DEV_REMOTE
#define VF_ON 1
#else
#define VF_ON 0
#endif
#endif
#define VF_US     1500u           // the search of one frame stops there
#define VF_LOOK   5000000u        // between two looks ..
#define VF_LOOKS  60u             // .. of which there are so many in a start
#define VF_SET    8u
#define VF_RING   64u
static struct {
    volatile uint32_t lock, on;                       // on: the key is known
    pm4_defer_t dq;                                   // the lists of the frame that is being submitted
    pm4_find_t k;
    mcache_t mc;
    uint32_t at, full;                                // the list it was in; lists of a frame that found no room
    volatile uint32_t seq;                            // frames ended
    uint64_t base[VF_RING];                           // by seq; 0 = not found
    uint32_t frames, found, first, late, us, us_max, dw, dw_max, moved, lists;   // since the last line
    uint64_t set[VF_SET]; uint32_t hits[VF_SET], nset;   // the addresses of this start
    char last[41];                                    // which of them, frame by frame
    uint32_t looks;
} g_vf;

static int vf_readable(const void *p, size_t n, void *u) { (void)u; return mem_okc(&g_vf.mc, (uintptr_t)p, n, PROT_CPU_READ); }
// submit thread(s): every call of the game, whatever the scanner does
static void vf_submit(uint32_t count, void *const dcb[], const uint32_t *sz)
{
    if (!VF_ON || !g_vf.on || !count || !dcb || !sz || __atomic_exchange_n(&g_vf.lock, 1u, __ATOMIC_ACQUIRE)) return;
    if (!pm4_defer_call(&g_vf.dq, count, dcb, sz)) {   // frames that ended without gv_frame_end: the newest lists are the ones that count
        g_vf.full++;
        pm4_defer_reset(&g_vf.dq);
        (void)pm4_defer_call(&g_vf.dq, count, dcb, sz);
    }
    __atomic_store_n(&g_vf.lock, 0u, __ATOMIC_RELEASE);
}
static void vf_note(uint64_t b)   // b = 0: not in this frame
{
    uint32_t i = 0;
    while (b && i < g_vf.nset && g_vf.set[i] != b) i++;
    if (b && i == g_vf.nset && i < VF_SET) { g_vf.set[i] = b; g_vf.hits[i] = 0; g_vf.nset++; }
    if (b && i < VF_SET) g_vf.hits[i]++;
    memmove(g_vf.last, g_vf.last + 1, sizeof(g_vf.last) - 2u);
    g_vf.last[sizeof(g_vf.last) - 2u] = !b ? '-' : i < VF_SET ? (char)('a' + i) : '?';
}
// submit thread, the end of a frame
static void vf_frame_end(void)
{
    if (!VF_ON || !g_vf.on) return;
    if (__atomic_exchange_n(&g_vf.lock, 1u, __ATOMIC_ACQUIRE)) return;
    pm4_defer_t *q = &g_vf.dq;
    const uint32_t n = q->n, at = n && g_vf.at < n ? g_vf.at : 0u;
    if (n) {
        const uint64_t t0 = pm4_clock(NULL);
        volatile char here = 0;
        uint32_t hit = ~0u;
        g_vf.mc.n = 0;
        g_vf.k.have = 0; g_vf.k.dw = 0; g_vf.k.late = 0; g_vf.k.base = 0; g_vf.k.until = t0 + VF_US;
        __atomic_store_n(&g_walk_sp, (uintptr_t)&here, __ATOMIC_RELEASE);
        for (uint32_t i = 0; i < n && hit == ~0u && !g_vf.k.late; i++) {   // the list of the last frame, the ones behind it, then the ones in front
            const uint32_t j = (at + i) % n;
            g_vf.k.have = 0;
            if (pm4_find_cb(&g_vf.k, (const uint32_t *)q->p[j], q->bytes[j] / 4u)) hit = j;
        }
        __atomic_store_n(&g_walk_sp, (uintptr_t)0, __ATOMIC_RELEASE);
        const uint32_t us = (uint32_t)(pm4_clock(NULL) - t0);
        const uint64_t b = hit != ~0u ? g_vf.k.base : 0u, was = g_vf.base[g_vf.seq % VF_RING];
        g_vf.frames++; g_vf.lists = n;
        g_vf.us += us; if (us > g_vf.us_max) g_vf.us_max = us;
        g_vf.dw += g_vf.k.dw; if (g_vf.k.dw > g_vf.dw_max) g_vf.dw_max = g_vf.k.dw;
        g_vf.late += g_vf.k.late;
        if (b) { g_vf.found++; g_vf.first += hit == at; g_vf.at = hit; g_vf.moved += was && was != b; }
        vf_note(b);
        g_vf.base[(g_vf.seq + 1u) % VF_RING] = b;
        __atomic_store_n(&g_vf.seq, g_vf.seq + 1u, __ATOMIC_RELEASE);
        pm4_defer_reset(q);
    }
    __atomic_store_n(&g_vf.lock, 0u, __ATOMIC_RELEASE);
}
static const char *vf_kind(uint32_t k, char *o, size_t n)
{
    if (k == ~0u) snprintf(o, n, "a DMA");
    else snprintf(o, n, "%s target %s %s", k >> 16 ? "depth" : "colour", pm4_fmt_name(k >> 16, k & 0xFFu), pm4_num_name((k >> 8) & 0xFFu));
    return o;
}
// io thread: a look has gone through one frame. seq: the frame it was, as vf_frame_end counts; whole: read to its end, and in time
static void vf_look(const pm4_frame_t *f, uint32_t nlists, uint32_t seq, int whole)
{
    if (!VF_ON) return;
    const pm4_uv_t *u = NULL;
    for (uint32_t i = 0; i < f->nuv; i++) if (!u || f->uv[i].draws > u->draws) u = &f->uv[i];
    g_vf.looks++;
    if (!u) {
        if (f->draws >= 64u) lg("VELUINT look %u: no 16_16 integer target of a depth pass in %u draws%s\n", g_vf.looks, f->draws, whole ? "" : " (not the whole frame)");
        return;
    }
    char by[80], end[200], own[96] = "";
    if (u->by_draw) snprintf(end, sizeof(end), "overwritten by %s %ux%u at %010llx (%llu bytes) at draw %u of %u", vf_kind(u->by_kind, by, sizeof(by)), u->by_w, u->by_h,
                             (unsigned long long)u->by, (unsigned long long)u->by_size, u->by_draw, f->draws);
    else snprintf(end, sizeof(end), whole ? "whole: no draw and no DMA writes there up to the end, draw %u" : "NOT KNOWN: the look ended at draw %u", f->draws);
    if (g_vf.on && g_vf.seq - seq < VF_RING) {
        const uint64_t b = g_vf.base[seq % VF_RING];
        snprintf(own, sizeof(own), " | the search of that frame: %010llx, %s", (unsigned long long)b, b == u->base ? "the same" : b ? "ANOTHER" : "not found");
    }
    lg("VELUINT look %u: %010llx 16_16 %s %ux%u pitch %u rows %u tile %u, colour %u of %u with depth, %u draws, the last is %u (list %u of %u, dword %u; %u such targets) | %s | "
       "read by %u passes and %u dispatches, the last behind draw %u%s\n", g_vf.looks, (unsigned long long)u->base, pm4_num_name(u->d.num), u->w, u->h, u->d.pitch, u->d.alloc_h,
       u->d.tile, u->slot, u->ncol, u->draws, u->last, u->entry, nlists, u->dw, f->nuv, end, u->rd_ps, u->rd_cs, u->rd_last, own);
    if (u->cs) lg("VELUINT look %u: a dispatch behind draw %u binds %010llx, which lies in its memory: it may write there\n", g_vf.looks, u->cs_draw, (unsigned long long)u->cs);
    if (g_vf.on && g_vf.k.slot == u->slot && g_vf.k.num == u->d.num && g_vf.k.pitch == u->cb_pitch && g_vf.k.slice == u->cb_slice) return;   // as published below
    if (u->draws < 8u) return;
    while (__atomic_exchange_n(&g_vf.lock, 1u, __ATOMIC_ACQUIRE)) {}
    memset(&g_vf.k, 0, sizeof(g_vf.k));
    g_vf.k.slot = u->slot; g_vf.k.fmt = 5u; g_vf.k.num = u->d.num; g_vf.k.pitch = u->cb_pitch; g_vf.k.slice = u->cb_slice;
    g_vf.k.readable = vf_readable; g_vf.k.clock = pm4_clock;
    pm4_defer_reset(&g_vf.dq);
    if (!g_vf.on) { memset(g_vf.last, '.', sizeof(g_vf.last) - 1u); g_vf.last[sizeof(g_vf.last) - 1u] = 0; }
    __atomic_store_n(&g_vf.on, 1u, __ATOMIC_RELEASE);
    __atomic_store_n(&g_vf.lock, 0u, __ATOMIC_RELEASE);
    lg("VELFIND the lists of every frame are searched for that write from now on (at most %u us)\n", VF_US);
}
// io thread: a line every 10 s. Returns the time between two looks this part asks for, 0 = none
static uint32_t vf_io(uint64_t now)
{
    static uint64_t next;
    if (!VF_ON) return 0;
    if (g_vf.on && now >= next) {
        next = now + 10000000u;
        while (__atomic_exchange_n(&g_vf.lock, 1u, __ATOMIC_ACQUIRE)) {}
        const uint32_t fr = g_vf.frames, found = g_vf.found, first = g_vf.first, late = g_vf.late, us = g_vf.us, um = g_vf.us_max, dw = g_vf.dw, dm = g_vf.dw_max,
                       mv = g_vf.moved, li = g_vf.lists, full = g_vf.full, ns = g_vf.nset;
        uint64_t set[VF_SET]; uint32_t hits[VF_SET]; char last[sizeof(g_vf.last)];
        memcpy(set, g_vf.set, sizeof(set)); memcpy(hits, g_vf.hits, sizeof(hits)); memcpy(last, g_vf.last, sizeof(last));
        g_vf.frames = g_vf.found = g_vf.first = g_vf.late = g_vf.us = g_vf.us_max = g_vf.dw = g_vf.dw_max = g_vf.moved = g_vf.full = 0;
        __atomic_store_n(&g_vf.lock, 0u, __ATOMIC_RELEASE);
        if (fr) {
            char a[VF_SET * 28u + 8u] = "";
            for (uint32_t i = 0, o = 0; i < ns && i < VF_SET && o < sizeof(a); i++) o += (uint32_t)snprintf(a + o, sizeof(a) - o, " %c=%010llx x%u", 'a' + (int)i, (unsigned long long)set[i], hits[i]);
            lg("VELFIND %u frames: found in %u (%u in the list of the frame before), out of time %u | %u us a frame, most %u | %u dwords, most %u | %u lists%s | moved %u times | "
               "addresses%s | last 40: %s\n", fr, found, first, late, us / fr, um, dw / fr, dm, li, full ? ", some calls found no room" : "", mv, a, last);
        }
    }
    return g_vf.looks < VF_LOOKS ? VF_LOOK : 0u;
}
