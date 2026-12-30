// WAITMAP: what the game waits for between two flips (DEV BUILDS ONLY, #if VCFG_DEV_REMOTE). Included by main.c inside the
// pad hook block, after padhook_prologue_bad / padhook_hex.
// Switch: LOG_DIR/waitmap, read once in plugin_load. No file: nothing is hooked, one "WAITMAP: off" line.
//
// The question is which wait holds a game at its frame rate. So every wait the game's threads make is counted by thread,
// kind and caller: how often per real frame, for how long, from where. Every 5 s the io thread prints one line for the
// thread that flips, one for the main thread, and up to three for other threads that look at the display:
//   WAITMAP flip RenderThread 33.4 ms x150: wait 24.9 cpu 8.2 vcfg 0.0 rest 0.3 | eq-vbl 2.00/f 22.1ms +1a2b3c | ...
//   wait   time in the calls below          cpu    the thread's own CPU time (a loop that watches a clock is here)
//   vcfg   sleeps of this plugin on that thread (its pacer)        rest   none of them: a wait this file does not know
//   2.00/f calls per real frame; the address counts from the start of the game's image (patch files add 0x400000)
// Kinds: eq-vbl, eq-flip, eq-gpu, eq-user, eq-timer, eq-oth, eq-tmo = sceKernelWaitEqueue by the event it brought (tmo: none).
// The calls the plugin makes itself, and those a system library makes inside a call counted here, are passed through.
// A call whose first bytes cannot be moved (firmware 11.02: sceKernelUsleep, sceVideoOutWaitVblank, sceVideoOutGetVblankStatus and three more) is taken at
// the game's own import slot instead (game_imports.h). Then only the calls of the game's own image are seen, and the sleeps of this plugin are not: "vcfg" is 0.
// The hooks touch only atomics and the tables, never lg(). They stay in place when the plugin is unloaded, because threads
// are blocked in them (the same rule as sceKernelWaitEqueue in avtrace_voev.h); with g_wm_on = 0 they pass through.
#pragma once
#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE

int32_t sceVideoOutWaitVblank(int32_t handle);
int32_t sceVideoOutIsFlipPending(int32_t handle);
int nanosleep(const struct timespec *a, struct timespec *b);

#define WM_NT 64          // threads (a power of two)
#define WM_NE 1024        // (thread, kind, caller) entries (a power of two)
#define WM_PERIOD_US 5000000u
#define WM_ETIMEDOUT 0x8002003Cu
enum { WM_EQ_VBL = 1, WM_EQ_FLIP, WM_EQ_GPU, WM_EQ_USER, WM_EQ_TIMER, WM_EQ_OTH, WM_EQ_TMO, WM_VBLANK, WM_USLEEP, WM_NSLEEP, WM_COND,
       WM_CONDT, WM_SEMA, WM_EVF, WM_DONE, WM_P_VBL, WM_P_FLIP, WM_P_PEND, WM_GPUWAIT, WM_KINDS };
static const char *const k_wm_kind[WM_KINDS] = { "?", "eq-vbl", "eq-flip", "eq-gpu", "eq-user", "eq-timer", "eq-oth", "eq-tmo", "vblank",
    "usleep", "nanosleep", "cond", "cond-t", "sema", "evflag", "submitdone", "poll-vbl", "poll-flip", "poll-pend", "gpuwaitflip" };
// kinds that look at the display: a thread that uses one is worth a line of its own
#define WM_DISPLAY(k) ((k) == WM_EQ_VBL || (k) == WM_EQ_FLIP || (k) == WM_VBLANK || ((k) >= WM_P_VBL && (k) <= WM_P_PEND))

typedef struct { volatile int32_t tid; char name[20]; volatile uint64_t cpu, cpu_t; uint64_t cpu0, cpu_t0; } WmThr;
typedef struct {
    volatile uint64_t key;     // 0 free; else (thread slot + 1) << 56 | kind << 48 | caller
    volatile uint32_t n, tmo;  // calls; calls that ended by their timeout
    volatile uint64_t us, ask; // time inside; the time asked for (sleeps)
} WmEnt;
static WmThr g_wm_t[WM_NT];
static WmEnt g_wm_e[WM_NE];
static volatile int g_wm_on, g_wm_main, g_wm_flip_tid;
static volatile uint32_t g_wm_flips, g_wm_lost;
static volatile uint64_t g_wm_own_us;
static uintptr_t g_wm_lo[4], g_wm_hi[4];   // code of: this plugin, libkernel, libSceVideoOut, libSceGnmDriver
static uintptr_t g_wm_img, g_wm_img_hi;    // the game's own image

static uint64_t wm_cpu_us(void)   // CPU time of the calling thread
{
    struct timespec ts;
    memset(&ts, 0, sizeof(ts));
    if (((int32_t (*)(int32_t, struct timespec *))(void *)sceKernelClockGettime)(CC_CLK_THREAD, &ts)) return 0u;
    return (uint64_t)ts.tv_sec * 1000000u + (uint64_t)ts.tv_nsec / 1000u;
}
static int wm_slot(void)   // the calling thread's slot, -1 = the table is full
{
    int tid = scePthreadGetthreadid();
    for (uint32_t i = 0, h = (uint32_t)tid; i < WM_NT; i++, h++) {
        WmThr *t = &g_wm_t[h & (WM_NT - 1u)];
        int32_t z = 0, was = __atomic_load_n(&t->tid, __ATOMIC_ACQUIRE);
        if (was == tid) return (int)(h & (WM_NT - 1u));
        if (was || !__atomic_compare_exchange_n(&t->tid, &z, tid, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) continue;
        char nm[64];
        memset(nm, 0, sizeof(nm));
        scePthreadGetname(scePthreadSelf(), nm);
        memcpy(t->name, nm, sizeof(t->name) - 1u);
        return (int)(h & (WM_NT - 1u));
    }
    return -1;
}
// Whose call is it? 1 the game's, 0 to pass through. A sleep of this plugin on the flip thread is its hold on the game.
static int wm_game(const void *ra)
{
    if (!__atomic_load_n(&g_wm_on, __ATOMIC_ACQUIRE)) return 0;
    for (int i = 0; i < 4; i++) if ((uintptr_t)ra >= g_wm_lo[i] && (uintptr_t)ra < g_wm_hi[i]) return 0;
    return 1;
}
static void wm_add(int kind, const void *ra, uint64_t us, uint64_t ask, int tmo)
{
    int s = wm_slot();
    if (s < 0) { __atomic_add_fetch(&g_wm_lost, 1u, __ATOMIC_RELAXED); return; }
    WmThr *t = &g_wm_t[s];
    uint64_t now = sceKernelGetProcessTime();
    if (now - t->cpu_t > 200000u) {   // only its own thread writes these
        t->cpu = wm_cpu_us();
        if (!t->cpu_t) { t->cpu0 = t->cpu; t->cpu_t0 = now; }
        t->cpu_t = now;
    }
    uint64_t key = (uint64_t)(s + 1) << 56 | (uint64_t)kind << 48 | ((uintptr_t)ra & 0xFFFFFFFFFFFFull);
    uint32_t h = (uint32_t)((key * 0x9E3779B97F4A7C15ull) >> 40);
    for (uint32_t i = 0; i < 32u; i++, h++) {
        WmEnt *e = &g_wm_e[h & (WM_NE - 1u)];
        uint64_t z = 0, was = __atomic_load_n(&e->key, __ATOMIC_ACQUIRE);
        if (was != key && (was || (!__atomic_compare_exchange_n(&e->key, &z, key, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE) && z != key))) continue;
        __atomic_add_fetch(&e->n, 1u, __ATOMIC_RELAXED);
        __atomic_add_fetch(&e->us, us, __ATOMIC_RELAXED);
        if (ask) __atomic_add_fetch(&e->ask, ask, __ATOMIC_RELAXED);
        if (tmo) __atomic_add_fetch(&e->tmo, 1u, __ATOMIC_RELAXED);
        return;
    }
    __atomic_add_fetch(&g_wm_lost, 1u, __ATOMIC_RELAXED);
}
static void wm_flip(void)   // the game's thread, at the flip of a real frame
{
    if (!__atomic_load_n(&g_wm_on, __ATOMIC_ACQUIRE)) return;
    __atomic_store_n(&g_wm_flip_tid, scePthreadGetthreadid(), __ATOMIC_RELAXED);
    __atomic_add_fetch(&g_wm_flips, 1u, __ATOMIC_RELAXED);
    uc_vbl_flip();
}
static void wm_poll(int kind, const void *ra) { if (wm_game(ra)) wm_add(kind, ra, 0, 0, 0); }
static void wm_status_poll(const void *ra) { wm_poll(WM_P_FLIP, ra); }   // sceVideoOutGetFlipStatus: hooked in two_buffer_test.h

static int wm_eq_kind(int32_t r, const OrbisKernelEvent *ev, const int32_t *out)
{
    if (r != 0 || !ev || !out || *out <= 0) return WM_EQ_TMO;
    int k = 0;
    for (int32_t i = 0; i < *out && i < 16 && k != WM_EQ_VBL; i++)   // several events at once: the display's go first
        if (ev[i].filter == -13) k = (uint32_t)ev[i].ident == 7u ? WM_EQ_VBL : ((uint32_t)ev[i].ident == 6u ? WM_EQ_FLIP : k);
    if (k) return k;
    return ev->filter == -14 ? WM_EQ_GPU : ev->filter == -11 ? WM_EQ_USER : ev->filter == -15 || ev->filter == -7 ? WM_EQ_TIMER : WM_EQ_OTH;
}
static int wm_eq_note(int kind, OrbisKernelEqueue q, const OrbisKernelEvent *ev, const int32_t *out)
{
    if (kind == WM_EQ_VBL && *out == 1) uc_vbl_note((uint64_t)(uintptr_t)q, ev);   // uncap.h: one refresh and nothing else
    return kind;
}
enum { WM_H_EQ, WM_H_VBLANK, WM_H_USLEEP, WM_H_PUSLEEP, WM_H_NSLEEP, WM_H_PNSLEEP, WM_H_COND, WM_H_CONDT, WM_H_SEMA, WM_H_EVF,
       WM_H_DONE, WM_H_PVBL, WM_H_PEND, WM_H_GPUWAIT, WM_H_N };
static Detour g_wm_d[WM_H_N];
#define WM_RAW(h, type) ((type)g_wm_d[h].StubPtr)
// One waiting call: the time around it, then kind_expr (it may look at r and the arguments).
#define WM_BODY(call, kind_expr, ask, tmo) do { \
    const void *ra = __builtin_return_address(0); \
    int game = wm_game(ra); \
    uint64_t t0 = sceKernelGetProcessTime(); \
    int32_t r = call; \
    if (game) wm_add(kind_expr, ra, sceKernelGetProcessTime() - t0, ask, tmo); \
    return r; \
} while (0)
#define WM_TMO ((uint32_t)r == WM_ETIMEDOUT)

typedef int32_t (*WmEqFn)(OrbisKernelEqueue, OrbisKernelEvent *, int32_t, int32_t *, OrbisKernelUseconds *);
static int32_t wm_eq_hook(OrbisKernelEqueue q, OrbisKernelEvent *ev, int32_t num, int32_t *out, OrbisKernelUseconds *to)
{
    if (ev && num > 0 && wm_game(__builtin_return_address(0)) && uc_vbl_skip((uint64_t)(uintptr_t)q, ev, out)) return 0;
    WM_BODY(WM_RAW(WM_H_EQ, WmEqFn)(q, ev, num, out, to), wm_eq_note(wm_eq_kind(r, ev, out), q, ev, out), 0u, 0);
}
static int32_t wm_vblank_hook(int32_t h)
{
    if (wm_game(__builtin_return_address(0)) && uc_vbl_skip((uint64_t)h, 0, 0)) return 0;
    WM_BODY(WM_RAW(WM_H_VBLANK, int32_t (*)(int32_t))(h), (uc_vbl_note((uint64_t)h, 0), WM_VBLANK), 0u, 0);
}
static int32_t wm_usleep_hook(uint32_t us)
{
    const void *ra = __builtin_return_address(0);
    int game = wm_game(ra);
    uint64_t t0 = sceKernelGetProcessTime();
    int32_t r = WM_RAW(WM_H_USLEEP, int32_t (*)(uint32_t))(game ? uc_sleep_us(ra, us) : us);
    if (game) wm_add(WM_USLEEP, ra, sceKernelGetProcessTime() - t0, us, 0);
    else if ((uintptr_t)ra >= g_wm_lo[0] && (uintptr_t)ra < g_wm_hi[0] &&
             scePthreadGetthreadid() == __atomic_load_n(&g_wm_flip_tid, __ATOMIC_RELAXED))
        __atomic_add_fetch(&g_wm_own_us, sceKernelGetProcessTime() - t0, __ATOMIC_RELAXED);
    return r;
}
static int32_t wm_pusleep_hook(uint32_t us)
{ WM_BODY(WM_RAW(WM_H_PUSLEEP, int32_t (*)(uint32_t))(game ? uc_sleep_us(ra, us) : us), WM_USLEEP, us, 0); }
static uint64_t wm_ts_us(const struct timespec *t) { return t ? (uint64_t)t->tv_sec * 1000000u + (uint64_t)t->tv_nsec / 1000u : 0u; }
typedef int32_t (*WmNsFn)(const struct timespec *, struct timespec *);
// uncap_wait.h may shorten a sleep of the game: a, or the shorter time in *s
static const struct timespec *wm_ns(const void *ra, int game, const struct timespec *a, uint64_t ask, struct timespec *s)
{
    uint32_t us = game && ask < 0xFFFFFFFFu ? uc_sleep_us(ra, (uint32_t)ask) : (uint32_t)ask;
    if (us == (uint32_t)ask) return a;
    s->tv_sec = 0;
    s->tv_nsec = (long)us * 1000;
    while (s->tv_nsec >= 1000000000l) { s->tv_nsec -= 1000000000l; s->tv_sec++; }
    return s;
}
static int32_t wm_nsleep_hook(const struct timespec *a, struct timespec *b)
{ uint64_t ask = wm_ts_us(a); struct timespec s; WM_BODY(WM_RAW(WM_H_NSLEEP, WmNsFn)(wm_ns(ra, game, a, ask, &s), b), WM_NSLEEP, ask, 0); }
static int32_t wm_pnsleep_hook(const struct timespec *a, struct timespec *b)
{ uint64_t ask = wm_ts_us(a); struct timespec s; WM_BODY(WM_RAW(WM_H_PNSLEEP, WmNsFn)(wm_ns(ra, game, a, ask, &s), b), WM_NSLEEP, ask, 0); }
static int32_t wm_cond_hook(void *c, void *m) { WM_BODY(WM_RAW(WM_H_COND, int32_t (*)(void *, void *))(c, m), WM_COND, 0u, 0); }
static int32_t wm_condt_hook(void *c, void *m, uint32_t us)
{ WM_BODY(WM_RAW(WM_H_CONDT, int32_t (*)(void *, void *, uint32_t))(c, m, us), WM_CONDT, 0u, WM_TMO); }
static int32_t wm_sema_hook(void *s, int32_t n, uint32_t *to)
{ WM_BODY(WM_RAW(WM_H_SEMA, int32_t (*)(void *, int32_t, uint32_t *))(s, n, to), WM_SEMA, 0u, WM_TMO); }
static int32_t wm_evf_hook(void *f, uint64_t bits, uint32_t mode, uint64_t *res, uint32_t *to)
{ WM_BODY(WM_RAW(WM_H_EVF, int32_t (*)(void *, uint64_t, uint32_t, uint64_t *, uint32_t *))(f, bits, mode, res, to), WM_EVF, 0u, WM_TMO); }
static int32_t wm_done_hook(void) { WM_BODY(WM_RAW(WM_H_DONE, int32_t (*)(void))(), WM_DONE, 0u, 0); }
static int32_t wm_pvbl_hook(int32_t h, VoVblankStatus *s)
{
    wm_poll(WM_P_VBL, __builtin_return_address(0));
    return WM_RAW(WM_H_PVBL, int32_t (*)(int32_t, VoVblankStatus *))(h, s);
}
static int32_t wm_pend_hook(int32_t h)
{
    wm_poll(WM_P_PEND, __builtin_return_address(0));
    return WM_RAW(WM_H_PEND, int32_t (*)(int32_t))(h);
}
static int32_t wm_gpuwait_hook(uint32_t *p, uint32_t n, int32_t h, uint32_t i)
{
    wm_poll(WM_GPUWAIT, __builtin_return_address(0));
    return WM_RAW(WM_H_GPUWAIT, int32_t (*)(uint32_t *, uint32_t, int32_t, uint32_t))(p, n, h, i);
}

static void wm_where(uintptr_t a, char *s, size_t n)
{
    if (a >= g_wm_img && a < g_wm_img_hi) { snprintf(s, n, "+%llx", (unsigned long long)(a - g_wm_img)); return; }
    static OrbisKernelModule list[256];   // io thread only
    static OrbisKernelModuleInfo mi;
    size_t nm = 0;
    if (sceKernelGetModuleList(list, 256, &nm) != 0) nm = 0;
    for (size_t i = 0; i < nm && i < 256; i++) {
        memset(&mi, 0, sizeof(mi));
        mi.size = sizeof(mi);
        if (sceKernelGetModuleInfo(list[i], &mi) != 0) continue;
        uintptr_t b = (uintptr_t)mi.segmentInfo[0].address;
        if (a >= b && a < b + mi.segmentInfo[0].size) { snprintf(s, n, "%.14s+%llx", mi.name, (unsigned long long)(a - b)); return; }
    }
    snprintf(s, n, "%llx", (unsigned long long)a);
}
// The window's numbers of one entry, taken out of the table by wm_tick
typedef struct { uint64_t key, us, ask; uint32_t n, tmo; } WmRow;
static WmRow g_wm_row[WM_NE];
static void wm_line(const char *who, int slot, uint32_t rows, uint32_t flips, uint64_t span, uint64_t own)
{
    WmThr *t = &g_wm_t[slot];
    char b[372], at[40];
    double f = (double)flips * 1000.0, wait = 0.0;
    for (uint32_t i = 0; i < rows; i++) if ((int)(g_wm_row[i].key >> 56) == slot + 1) wait += (double)g_wm_row[i].us / f;
    uint64_t c = t->cpu, ct = t->cpu_t;
    double per = (double)span / f, cpu = ct > t->cpu_t0 ? (double)(c - t->cpu0) / (double)(ct - t->cpu_t0) * per : 0.0;
    double hold = (double)own / f, rest = per - wait - cpu - hold;
    t->cpu0 = c; t->cpu_t0 = ct;
    int o = snprintf(b, sizeof(b), "WAITMAP %s %s %.1f ms x%u: wait %.1f cpu %.1f vcfg %.1f rest %.1f", who, t->name[0] ? t->name : "-",
                     per, flips, wait, cpu, hold, rest);
    for (int k = 0; k < 6; k++) {   // the longest waits first; a poll takes no time and counts as 20 us a call
        int best = -1;
        uint64_t bw = 0;
        for (uint32_t i = 0; i < rows; i++) {
            const WmRow *r = &g_wm_row[i];
            uint64_t w = r->us + r->n * 20ull;
            if ((int)(r->key >> 56) == slot + 1 && w > bw) { best = (int)i; bw = w; }
        }
        if (best < 0) break;
        WmRow *r = &g_wm_row[best];
        wm_where((uintptr_t)(r->key & 0xFFFFFFFFFFFFull), at, sizeof(at));
        char x[40] = "";
        if (r->ask) snprintf(x, sizeof(x), " ask %uus", (unsigned)(r->ask / r->n));
        else if (r->tmo) snprintf(x, sizeof(x), " tmo %.2f/f", (double)r->tmo * 1000.0 / f);
        int w = snprintf(b + o, sizeof(b) - (size_t)o, " | %s %.2f/f %.1fms%s %s", k_wm_kind[(r->key >> 48 & 0xFFu) % WM_KINDS],
                         (double)r->n * 1000.0 / f, (double)r->us / f, x, at);
        r->key = 0;
        if (w < 0 || o + w >= (int)sizeof(b)) { b[o] = 0; break; }
        o += w;
    }
    lg("%s\n", b);
}
static void wm_tick(uint64_t now)   // io thread, every pass
{
    static uint64_t t0;
    if (!__atomic_load_n(&g_wm_on, __ATOMIC_ACQUIRE) || (t0 && now < t0 + WM_PERIOD_US)) return;
    uint64_t span = now - t0;
    int first = t0 == 0;
    t0 = now;
    uint32_t rows = 0, flips = __atomic_exchange_n(&g_wm_flips, 0u, __ATOMIC_RELAXED), lost = __atomic_exchange_n(&g_wm_lost, 0u, __ATOMIC_RELAXED);
    uint64_t own = __atomic_exchange_n(&g_wm_own_us, 0ull, __ATOMIC_RELAXED), seen = 0;   // seen: threads that look at the display
    for (uint32_t i = 0; i < WM_NE; i++) {
        WmEnt *e = &g_wm_e[i];
        WmRow r = { __atomic_load_n(&e->key, __ATOMIC_ACQUIRE), 0, 0, 0, 0 };
        if (!r.key || !(r.n = __atomic_exchange_n(&e->n, 0u, __ATOMIC_RELAXED))) continue;
        r.us = __atomic_exchange_n(&e->us, 0ull, __ATOMIC_RELAXED);
        r.ask = __atomic_exchange_n(&e->ask, 0ull, __ATOMIC_RELAXED);
        r.tmo = __atomic_exchange_n(&e->tmo, 0u, __ATOMIC_RELAXED);
        g_wm_row[rows++] = r;
        int k = (int)(r.key >> 48 & 0xFFu);
        if (WM_DISPLAY(k)) seen |= 1ull << ((r.key >> 56) - 1u);
    }
    if (first || flips < 10u) return;   // loading: no frame rate to explain
    int more = 3, ft = g_wm_flip_tid, mt = g_wm_main;
    for (int pass = 0; pass < 3; pass++)   // the flip thread, the main thread, others
        for (int s = 0; s < WM_NT; s++) {
            int tid = g_wm_t[s].tid;
            if (!tid || (pass == 0) != (tid == ft) || (pass == 1) != (tid == mt && tid != ft)) continue;
            if (pass == 2 && (!(seen >> s & 1u) || more-- <= 0)) continue;
            wm_line(pass == 0 ? (tid == mt ? "flip+main" : "flip") : (pass == 1 ? "main" : "other"), s, rows, flips, span, pass == 0 ? own : 0u);
        }
    if (lost) lg("WAITMAP: %u calls not counted (tables full)\n", lost);
}

static struct { int i; uintptr_t fn; void *hk; const char *name; } g_wm_late[WM_H_N];   // refused below: wm_slots
static int g_wm_lates;
// 1 hooked. The rule of voev_hook, and one case more: a relative call among the first bytes, which vcfg_build_stub moves.
static int wm_hook(int i, uintptr_t fn, void *hk, const char *name)
{
    char hex[36];
    size_t len = 0, at = 0, pi = 0;
    padhook_hex(fn, hex, sizeof(hex));
    int bad = fn ? padhook_prologue_bad((const uint8_t *)fn, 14, &len, &at) : 1;
    if (bad == 2 && ((const uint8_t *)fn)[at] == 0xE8u && vcfg_can_patch_pi14(fn, name, &pi)) bad = 0;
    int ok = !bad && vcfg_hook_install(&g_wm_d[i], (uint64_t)fn, hk, name) != NULL;
    lg("WAITMAP: %s %s (reason %d at +%u, first bytes %s)\n", ok ? "hooked" : "NOT hooked", name, bad, (unsigned)at, hex);
    if (!ok && fn && g_wm_lates < WM_H_N) { g_wm_late[g_wm_lates].i = i; g_wm_late[g_wm_lates].fn = fn; g_wm_late[g_wm_lates].hk = hk; g_wm_late[g_wm_lates++].name = name; }
    return ok;
}
// The refused ones at the import slots of the game's image. How many were there. A slot that hz_world.h or submit_hold_ps4.h has taken is not found: not together with those flags.
static int wm_slots(void)
{
    static OrbisKernelModuleInfo mi;
    static GiImp im[WM_H_N];
    uint32_t stubs = 0;
    int n = 0;
    memset(&mi, 0, sizeof(mi));
    if (!g_wm_lates || !rs_image(&mi)) return 0;
    const uint8_t *text = (const uint8_t *)mi.segmentInfo[0].address;
    const size_t len = rs_readable((uintptr_t)text, mi.segmentInfo[0].size, vcfg_va_readable);
    for (int k = 0; k < g_wm_lates; k++) im[k] = (GiImp){ g_wm_late[k].fn, 0 };
    if (len > 256u) gi_slots(im, (uint32_t)g_wm_lates, text, text + len, vcfg_va_readable, &stubs);
    for (int k = 0; k < g_wm_lates; k++) {
        const uintptr_t hk = (uintptr_t)g_wm_late[k].hk;
        g_wm_d[g_wm_late[k].i].StubPtr = (void *)g_wm_late[k].fn;   // before a call can come through the slot
        const int ok = im[k].slot && gi_put(im[k].slot, &hk, 8, gi_prot(&mi, im[k].slot));
        n += ok;
        lg("WAITMAP: %s: %s\n", g_wm_late[k].name, ok ? "at the game's import slot" : im[k].slot ? "its import slot was NOT written" : "the game's image does not call it");
    }
    return n;
}
// The code around an address from the memory map: at plugin_load the console's module list holds the game's own modules only
// (3 of them), neither this plugin nor the system libraries. A hook of ours may have split a library's code into several
// mappings, so executable neighbours without a gap belong to it.
static int wm_code(uintptr_t a, uintptr_t *lo, uintptr_t *hi)
{
    static OrbisKernelVirtualQueryInfo q;
    *lo = *hi = a;
    for (int side = 0; side < 2; side++)
        for (int i = 0; i < 64; i++) {
            uintptr_t at = side ? *hi : *lo - (i > 0);   // the mapping of a itself, then the one below / above
            memset(&q, 0, sizeof(q));
            if (sceKernelVirtualQuery((const void *)at, 0, &q, sizeof(q)) != 0 || !(q.unk04 & 4) ||
                at < (uintptr_t)q.unk01 || at >= (uintptr_t)q.unk02) break;
            if (side) *hi = (uintptr_t)q.unk02; else *lo = (uintptr_t)q.unk01;
        }
    return *hi > a;
}
// plugin_load, after voev_install (the game has not started yet). With LOG_DIR/voev as well, sceKernelWaitEqueue stays with it.
static void wm_install(void)
{
    static OrbisKernelModule list[256];
    static OrbisKernelModuleInfo mi;
    Ps4Stat st;
    size_t nm = 0;
    if (ps4_stat(LOG_DIR "/waitmap", &st) != 0) { lg("WAITMAP: off (no " LOG_DIR "/waitmap)\n"); return; }
    const uintptr_t in[4] = { (uintptr_t)&wm_install, (uintptr_t)sceKernelUsleep, (uintptr_t)sceVideoOutGetVblankStatus, (uintptr_t)sceGnmSubmitDone };
    if (sceKernelGetModuleList(list, 256, &nm) != 0) nm = 0;
    for (size_t i = 0; i < nm && i < 256; i++) {
        memset(&mi, 0, sizeof(mi));
        mi.size = sizeof(mi);
        if (sceKernelGetModuleInfo(list[i], &mi) != 0) continue;
        uintptr_t lo = (uintptr_t)mi.segmentInfo[0].address, hi = lo + mi.segmentInfo[0].size;
        if (!strcmp(mi.name, "eboot.bin")) { g_wm_img = lo; g_wm_img_hi = hi; continue; }
        for (int k = 0; k < 4; k++) if (in[k] >= lo && in[k] < hi) { g_wm_lo[k] = lo; g_wm_hi[k] = hi; }
    }
    for (int k = 0; k < 4; k++) {
        if (!g_wm_lo[k] && !wm_code(in[k], &g_wm_lo[k], &g_wm_hi[k])) g_wm_lo[k] = g_wm_hi[k] = 0;
        lg("WAITMAP: code of %s: %llx..%llx\n", k == 0 ? "this plugin" : k == 1 ? "libkernel" : k == 2 ? "libSceVideoOut" : "libSceGnmDriver",
           (unsigned long long)g_wm_lo[k], (unsigned long long)g_wm_hi[k]);
    }
    if (!g_wm_lo[0] || !g_wm_lo[1]) { lg("WAITMAP: this plugin or libkernel not found (%u modules), nothing hooked\n", (unsigned)nm); return; }
    g_wm_main = scePthreadGetthreadid();
    int n = 0;
    n += wm_hook(WM_H_EQ, (uintptr_t)sceKernelWaitEqueue, (void *)&wm_eq_hook, "sceKernelWaitEqueue");
    n += wm_hook(WM_H_VBLANK, (uintptr_t)sceVideoOutWaitVblank, (void *)&wm_vblank_hook, "sceVideoOutWaitVblank");
    n += wm_hook(WM_H_USLEEP, (uintptr_t)sceKernelUsleep, (void *)&wm_usleep_hook, "sceKernelUsleep");
    n += wm_hook(WM_H_PUSLEEP, (uintptr_t)usleep, (void *)&wm_pusleep_hook, "usleep");
    n += wm_hook(WM_H_NSLEEP, (uintptr_t)sceKernelNanosleep, (void *)&wm_nsleep_hook, "sceKernelNanosleep");
    n += wm_hook(WM_H_PNSLEEP, (uintptr_t)nanosleep, (void *)&wm_pnsleep_hook, "nanosleep");
    n += wm_hook(WM_H_COND, (uintptr_t)scePthreadCondWait, (void *)&wm_cond_hook, "scePthreadCondWait");
    n += wm_hook(WM_H_CONDT, (uintptr_t)scePthreadCondTimedwait, (void *)&wm_condt_hook, "scePthreadCondTimedwait");
    n += wm_hook(WM_H_SEMA, (uintptr_t)sceKernelWaitSema, (void *)&wm_sema_hook, "sceKernelWaitSema");
    n += wm_hook(WM_H_EVF, (uintptr_t)sceKernelWaitEventFlag, (void *)&wm_evf_hook, "sceKernelWaitEventFlag");
    n += wm_hook(WM_H_DONE, (uintptr_t)sceGnmSubmitDone, (void *)&wm_done_hook, "sceGnmSubmitDone");
    n += wm_hook(WM_H_PVBL, (uintptr_t)sceVideoOutGetVblankStatus, (void *)&wm_pvbl_hook, "sceVideoOutGetVblankStatus");
    n += wm_hook(WM_H_PEND, (uintptr_t)sceVideoOutIsFlipPending, (void *)&wm_pend_hook, "sceVideoOutIsFlipPending");
    n += wm_hook(WM_H_GPUWAIT, (uintptr_t)sceGnmInsertWaitFlipDone, (void *)&wm_gpuwait_hook, "sceGnmInsertWaitFlipDone");
    n += wm_slots();
    __atomic_store_n(&g_wm_on, 1, __ATOMIC_RELEASE);
    lg("WAITMAP: on, %d of %d calls hooked, main thread %d, image %p\n", n, WM_H_N, g_wm_main, (void *)g_wm_img);
}
#endif
