// HZ WORLD: a game that counts the display's refreshes sees 60 a second, whatever VCFG has made of the output.
//
// Why: with the output at 100 / 120 Hz VideoOut counts 100 / 120 refreshes a second, and so does every game that asks it: the counter
// of sceVideoOutGetVblankStatus, the vblank events of a queue, sceVideoOutWaitVblank. A game that takes one of them for 1/60 s runs up
// to twice as fast. A player reported that (2026-12-27, PS4 Pro, 120 Hz, no generated frames, its own 60 flips a second as before);
// which of the clocks that title uses is NOT known, the lines below will say it.
//
// Switch: LOG_DIR/hz_world, read once in plugin_load ("0" = off). No file: nothing is searched, written or hooked.
// How: the game's own import slots (game_imports.h) of the four calls get functions of ours. The calls of this plugin and of the
// system's libraries stay as they are, and no code is changed. A slot that is not there: the game does not make that call.
//   GetVblankStatus       count, and the time stamps of the refresh that was counted last (at 100 Hz 20, 20 and 10 ms apart: the refreshes
//                         the display has)
//   WaitVblank            waits until that count goes on
//   AddVblankEvent        only notes the queue
//   WaitEqueue            only with a vblank event in the image: an event of a noted queue in whose refresh the count stood still is
//                         kept back, and the wait goes on for what is left of its time. All other events pass, in their order
//   GetResolutionStatus   the refresh rate reads 59.94
// NOT covered: calls from another module of the game, the event before a vblank, the flip counter (it has our generated flips in it at
// 60 Hz as well), and the flip rate: SetFlipRate(1) means 60 pictures at 120 Hz where the game wanted 30.
//
// Not a part of the FPS lock 120 (pace_policy.h FPS_LOCK_FREE): a game that waits for the display with these calls is held at 60 by this file again.
//
// Only while VCFG raised the output by itself (the rate of the output is the one of the menu when it changes). A game that sets 120 Hz
// itself, or a console that does, is told the truth. The count never goes back and never jumps when the rate changes: it goes on from
// where it was, at the new pace. A new video output handle starts with the count the game has seen on it.
#pragma once
/* hzw core (pure: tools/tests/test_hz_world.py compiles it on the PC) */
typedef struct {
    int32_t handle;          // the game's output, -1 = none yet
    uint32_t num, den;       // the game sees num refreshes for den of the display; the same number: nothing is changed
    uint32_t per_us, gen;    // a refresh of the display; the number of this world
    uint64_t raw0, virt0;    // the display's count at the last change, and the game's
} HzWorld;
typedef struct { volatile uint64_t key; volatile int32_t handle; volatile uint64_t last; } HzQueue;   // key: 1 << 32 | queue; last: gen << 56 | count given last
#define HZW_QUEUES 8
#define HZW_KEEP 3           // so many refreshes in a row at the most: then the counter is not what it was taken for
#define HZW_FILTER (-13)     // events of the video output
#define HZW_VBLANK 7u

static int hzw_same(const HzWorld *w) { return w->num == w->den; }
static uint64_t hzw_count(const HzWorld *w, uint64_t raw)
{
    if (hzw_same(w) && w->virt0 == w->raw0) return raw;   // the output was never raised on this handle: the truth, to the refresh
    return raw <= w->raw0 ? w->virt0 : w->virt0 + (raw - w->raw0) * w->num / w->den;   // before raw0: read before the change, used after it
}
static uint32_t hzw_past(const HzWorld *w, uint64_t raw)   // refreshes of the display since the last one the game has counted
{
    if (raw <= w->raw0 || hzw_same(w)) return 0u;
    const uint64_t d = raw - w->raw0, n = d * w->num / w->den;
    return (uint32_t)(d - (n * w->den + w->num - 1u) / w->num);
}
// The world after w. raw: the display's count now. The change is one refresh ahead, so that a call that has just read raw + 1 with the
// old world is not told less afterwards.
static HzWorld hzw_next(const HzWorld *w, int32_t handle, uint64_t raw, int hz, int ours)
{
    HzWorld n = *w;
    n.gen = w->gen + 1u;
    n.handle = handle;
    n.raw0 = raw + 1u;
    n.virt0 = w->handle == handle ? hzw_count(w, raw + 1u) : raw + 1u;
    n.num = n.den = 1u;
    n.per_us = 16683u;
    if (ours && hz == 120) { n.den = 2u; n.per_us = 8342u; }
    if (ours && hz == 100) { n.num = 3u; n.den = 5u; n.per_us = 10000u; }
    return n;
}
static void hzw_status(const HzWorld *w, uint64_t tsc_hz, uint64_t *count, uint64_t *time_us, uint64_t *tsc)
{
    const uint64_t back = (uint64_t)hzw_past(w, *count) * w->per_us, ticks = back * tsc_hz / 1000000u;
    *count = hzw_count(w, *count);
    if (*time_us > back) *time_us -= back;
    if (*tsc > ticks) *tsc -= ticks;
}
static HzQueue *hzw_queue(HzQueue *t, uint64_t eq, int add)   // the queue's place; the upper half of a queue is not always clean (avtrace_voev.h)
{
    const uint64_t key = 1ull << 32 | (uint32_t)eq;
    for (int i = 0; i < HZW_QUEUES; i++) {
        uint64_t is = __atomic_load_n(&t[i].key, __ATOMIC_ACQUIRE);
        if (is == key) return &t[i];
        if (is) continue;
        if (!add) return 0;
        if (__atomic_compare_exchange_n(&t[i].key, &is, key, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE) || is == key) return &t[i];
    }
    return 0;
}
// A vblank event that came when the display's count was raw. 1: the game gets it, *data with the number of its refreshes since the last
// one in the four bits the system uses for that; 0: its count has not moved.
static int hzw_event(const HzWorld *w, HzQueue *q, uint64_t raw, int64_t *data)
{
    const uint64_t v = hzw_count(w, raw), was_n = (uint64_t)*data >> 12 & 15u;
    uint64_t was = __atomic_load_n(&q->last, __ATOMIC_ACQUIRE), n;
    const uint64_t now = (uint64_t)(w->gen & 255u) << 56 | (v & 0xFFFFFFFFFFFFFFull);
    do {
        if (was >> 56 == (w->gen & 255u)) {
            const uint64_t old = was & 0xFFFFFFFFFFFFFFull;
            if (v <= old) return 0;
            n = v - old;
            if (n > was_n + 1u) n = was_n + 1u;   // never more than one refresh was kept back: the rest was taken out of the queue without us
        } else n = was_n * w->num / w->den;   // the first one in this world
    } while (!__atomic_compare_exchange_n(&q->last, &was, now, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE));
    n = !n ? 1u : n > 15u ? 15u : n;
    *data = (int64_t)(((uint64_t)*data & ~0xF000ull) | n << 12);
    return 1;
}
/* end hzw core */

typedef struct {   // the game's calls, and what became of them; since the last line
    volatile uint32_t status, waits, more, events, kept, res;
} HzwStat;
static HzWorld g_hzw_w[8] = { { -1, 1u, 1u, 16683u, 0u, 0ull, 0ull } };   // written by the io thread only, the next place each time: a reader is done long before it comes round
static volatile uint32_t g_hzw_at;
static HzQueue g_hzw_q[HZW_QUEUES];
static HzwStat g_hzw_n;
static int g_hzw_on;                    // slots of the game that are ours
enum { HZW_STATUS, HZW_WAIT, HZW_ADD, HZW_EQ, HZW_RES, HZW_IMPS };
static const char *const k_hzw_name[HZW_IMPS] = { "GetVblankStatus", "WaitVblank", "AddVblankEvent", "WaitEqueue", "GetResolutionStatus" };
static GiImp g_hzw_imp[HZW_IMPS];
static OrbisKernelModuleInfo g_hzw_mi;

int32_t sceVideoOutWaitVblank(int32_t handle);
#define HZW_ETIMEDOUT ((int32_t)0x8002003C)
#define HZW_COUNT(f) __atomic_add_fetch(&g_hzw_n.f, 1u, __ATOMIC_RELAXED)

static HzWorld hzw_world(void) { return g_hzw_w[__atomic_load_n(&g_hzw_at, __ATOMIC_ACQUIRE) & 7u]; }
static int hzw_raw(int32_t handle, uint64_t *raw)   // the display's own count
{
    VoVblankStatus vs;
    memset(&vs, 0, sizeof(vs));
    if (sceVideoOutGetVblankStatus(handle, &vs) != 0 || !vs.processTime) return 0;
    *raw = vs.count;
    return 1;
}
static int32_t hzw_status_hook(int32_t handle, VoVblankStatus *s)
{
    const int32_t r = sceVideoOutGetVblankStatus(handle, s);
    const HzWorld w = hzw_world();
    HZW_COUNT(status);
    if (r == 0 && s && handle == w.handle) hzw_status(&w, g_freq, &s->count, &s->processTime, &s->tsc);   // in a world of its own pace: only what earlier changes left
    return r;
}
static int32_t hzw_wait_hook(int32_t handle)
{
    HzWorld w = hzw_world();
    uint64_t raw = 0, was;
    HZW_COUNT(waits);
    if (handle != w.handle || hzw_same(&w) || !hzw_raw(handle, &raw)) return sceVideoOutWaitVblank(handle);
    was = hzw_count(&w, raw);
    for (int i = 0;; i++) {
        const int32_t r = sceVideoOutWaitVblank(handle);
        w = hzw_world();
        if (r != 0 || i >= HZW_KEEP || hzw_same(&w) || !hzw_raw(handle, &raw) || hzw_count(&w, raw) > was) return r;
        HZW_COUNT(more);
    }
}
static int32_t hzw_add_hook(OrbisKernelEqueue q, int32_t handle, void *udata)
{
    const int32_t r = sceVideoOutAddVblankEvent(q, handle, udata);
    if (r != 0) return r;
    HzQueue *s = hzw_queue(g_hzw_q, (uint64_t)q, 1);
    if (!s) return r;   // no place left: that queue gets every event
    int32_t none = 0;   // handle + 1, so that a free place is 0. Two outputs on one queue: their events look the same, all of them pass
    if (!__atomic_compare_exchange_n(&s->handle, &none, handle + 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE) && none != handle + 1)
        __atomic_store_n(&s->handle, -1, __ATOMIC_RELEASE);
    return r;
}
// The vblank events among ev[0..n) that the game does not get are taken out. The number left.
static int32_t hzw_sift(const HzWorld *w, HzQueue *s, OrbisKernelEvent *ev, int32_t n)
{
    int32_t left = 0;
    uint64_t raw = 0;
    int have = 0;
    for (int32_t i = 0; i < n; i++) {
        if (ev[i].filter == HZW_FILTER && (uint32_t)ev[i].ident == HZW_VBLANK) {
            int64_t data = (int64_t)ev[i].data;
            if (!have) have = hzw_raw(w->handle, &raw) ? 1 : -1;
            if (have > 0) {
                HZW_COUNT(events);
                if (!hzw_event(w, s, raw, &data)) { HZW_COUNT(kept); continue; }
                ev[i].data = data;
            }
        }
        if (left != i) ev[left] = ev[i];
        left++;
    }
    return left;
}
static int32_t hzw_eq_hook(OrbisKernelEqueue q, OrbisKernelEvent *ev, int32_t num, int32_t *out, OrbisKernelUseconds *to)
{
    HzQueue *s = hzw_queue(g_hzw_q, (uint64_t)q, 0);
    if (!s || !ev || !out || num <= 0) return sceKernelWaitEqueue(q, ev, num, out, to);
    const uint32_t all = to ? *to : 0u;
    const uint64_t t0 = to ? sceKernelGetProcessTime() : 0ull;
    OrbisKernelUseconds left = all;
    for (int i = 0;; i++) {
        const int32_t r = sceKernelWaitEqueue(q, ev, num, out, to ? &left : NULL);
        const HzWorld w = hzw_world();   // of now: the rate may have changed in the wait
        if (r != 0 || *out <= 0 || i >= HZW_KEEP || hzw_same(&w) || __atomic_load_n(&s->handle, __ATOMIC_ACQUIRE) != w.handle + 1) return r;
        *out = hzw_sift(&w, s, ev, *out);
        if (*out > 0) return r;
        if (to) {
            const uint64_t gone = sceKernelGetProcessTime() - t0;
            if (gone >= all) return HZW_ETIMEDOUT;
            left = (OrbisKernelUseconds)(all - gone);
        }
    }
}
static int32_t hzw_res_hook(int32_t handle, VoResStatus *st)
{
    const int32_t r = sceVideoOutGetResolutionStatus(handle, st);
    const HzWorld w = hzw_world();
    HZW_COUNT(res);
    if (r == 0 && st && !hzw_same(&w)) st->refreshRate = 3u;   // 59.94
    return r;
}

static void hzw_put(int on)   // 1: our functions into the slots that were found, 0: the system's back
{
    void *const hk[HZW_IMPS] = { (void *)&hzw_status_hook, (void *)&hzw_wait_hook, (void *)&hzw_add_hook, (void *)&hzw_eq_hook, (void *)&hzw_res_hook };
    for (int i = 0; i < HZW_IMPS; i++) {
        const uintptr_t at = g_hzw_imp[i].slot;
        const uintptr_t v = on ? (uintptr_t)hk[i] : g_hzw_imp[i].fn;
        if (!at || (i == HZW_EQ && !g_hzw_imp[HZW_ADD].slot)) continue;   // without a vblank event nothing of a queue concerns us
        if (gi_put(at, &v, 8, gi_prot(&g_hzw_mi, at))) g_hzw_on += on ? 1 : -1;
        else STAGE("HZWORLD: the slot of %s was NOT written", k_hzw_name[i]);
    }
}
static void hzw_boot(void)   // plugin_load: the game has not started yet
{
    char t[8];
    if (!flag_fd_text(sceKernelOpen(LOG_DIR "/hz_world", 0, 0), t, sizeof(t)) || t[0] == '0') return;
    if (!rs_image(&g_hzw_mi)) { STAGE("HZWORLD: no eboot.bin among the modules, nothing done"); return; }
    const uint64_t t0 = sceKernelGetProcessTime();
    const uint8_t *text = (const uint8_t *)g_hzw_mi.segmentInfo[0].address;
    const size_t len = rs_readable((uintptr_t)text, g_hzw_mi.segmentInfo[0].size, vcfg_va_readable);
    uint32_t stubs = 0;
    g_hzw_imp[HZW_STATUS].fn = (uintptr_t)sceVideoOutGetVblankStatus;
    g_hzw_imp[HZW_WAIT].fn = (uintptr_t)sceVideoOutWaitVblank;
    g_hzw_imp[HZW_ADD].fn = (uintptr_t)sceVideoOutAddVblankEvent;
    g_hzw_imp[HZW_EQ].fn = (uintptr_t)sceKernelWaitEqueue;
    g_hzw_imp[HZW_RES].fn = (uintptr_t)sceVideoOutGetResolutionStatus;
    if (len > 256u) gi_slots(g_hzw_imp, HZW_IMPS, text, text + len, vcfg_va_readable, &stubs);
    hzw_put(1);
    STAGE("HZWORLD: on (" LOG_DIR "/hz_world): the game's image has GetVblankStatus %d WaitVblank %d AddVblankEvent %d WaitEqueue %d GetResolutionStatus %d, %d of them are ours; "
          "%u import slots seen, %u us", g_hzw_imp[HZW_STATUS].slot != 0, g_hzw_imp[HZW_WAIT].slot != 0, g_hzw_imp[HZW_ADD].slot != 0, g_hzw_imp[HZW_EQ].slot != 0,
          g_hzw_imp[HZW_RES].slot != 0, g_hzw_on, stubs, (unsigned)(sceKernelGetProcessTime() - t0));
}
static void hzw_io_tick(uint64_t now)   // io thread, right behind hz_io_tick: a new rate or a new handle, and every 10 s what the game has asked
{
    static int hz_was = 60, ours;
    static uint64_t next;
    if (!g_hzw_on) return;
    const int hz = __atomic_load_n(&g_out_hz, __ATOMIC_ACQUIRE);
    const int32_t h = g_handle;
    const HzWorld w = hzw_world();
    uint64_t raw;
    if ((hz != hz_was || h != w.handle) && h >= 0 && hzw_raw(h, &raw)) {
        if (hz != hz_was) ours = hz > 60 && hz == g_cfg.target_hz;   // asked at the change only: in the menu the row may say something else before it is applied
        const HzWorld n = hzw_next(&w, h, raw, hz, ours);
        const uint32_t at = g_hzw_at + 1u;
        g_hzw_w[at & 7u] = n;
        __atomic_store_n(&g_hzw_at, at, __ATOMIC_RELEASE);
        hz_was = hz;
        lg("HZWORLD: output %d Hz%s on handle %d: the game sees %u of %u refreshes, count %llu -> %llu\n", hz, ours ? " by us" : "", (int)h, n.num, n.den,
           (unsigned long long)n.raw0, (unsigned long long)n.virt0);
    }
    if (now < next) return;
    if (next) {
        const uint32_t a = __atomic_exchange_n(&g_hzw_n.status, 0u, __ATOMIC_RELAXED), b = __atomic_exchange_n(&g_hzw_n.waits, 0u, __ATOMIC_RELAXED);
        const uint32_t c = __atomic_exchange_n(&g_hzw_n.more, 0u, __ATOMIC_RELAXED), d = __atomic_exchange_n(&g_hzw_n.events, 0u, __ATOMIC_RELAXED);
        const uint32_t e = __atomic_exchange_n(&g_hzw_n.kept, 0u, __ATOMIC_RELAXED), f = __atomic_exchange_n(&g_hzw_n.res, 0u, __ATOMIC_RELAXED);
        lgd("HZWORLD 10 s at %d Hz: status %u | waits %u, %u refreshes more | vblank events %u, %u kept back | resolution %u\n", hz, a, b, c, d, e, f);
    }
    next = now + 10000000ull;
}
static void hzw_unload(void) { if (g_hzw_on) hzw_put(0); }
