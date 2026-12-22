// UPSMETER (feat120 UPS): how long does the GPU work on the game's own frame? DEV BUILDS ONLY (#if VCFG_DEV_REMOTE).
// Switch: LOG_DIR/ups_meter, looked for every 2 s on the io thread; absent = one integer test per submit.
// A time stamp when the first command buffer of a frame starts (everything before it finished) and one when the game's
// rendering is done, in front of the flip tail - so before our upscale and generation passes. A frame that arrives in the flip
// submit alone first waits for its buffer to leave the screen, so the game's own wait costs nothing after the stamp; with
// earlier submits that wait is inside the figure (the line says how many submits a frame has). Compute queues are not seen.
#pragma once
#define UPM_SLOTS 16u
#define UPM_SLOT_BYTES 0x800u          // stamps 0x00, head buffer 0x40, end buffer 0x100
static struct {
    volatile int on;
    uint8_t *ctl;
    uint32_t seq, open, subs, sub_sum;
    uint8_t busy[UPM_SLOTS];
    uint64_t sum, last_t1, per_sum, cal_ts, cal_cpu;
    uint32_t n, mn, mx;
    volatile uint32_t ready; float avg, lo, hi, period, spf;
} g_upm;

static uint32_t *upm_eop(uint32_t *p, uint64_t a, uint32_t sel, uint32_t v)
{
    *p++ = PKT3(0x47, 5, 0); *p++ = 0x00000528; *p++ = (uint32_t)a; *p++ = sel | ((uint32_t)(a >> 32) & 0xFFFFu); *p++ = v; *p++ = 0;
    return p;
}
static void upm_collect(uint32_t slot)
{
    volatile uint64_t *t = (volatile uint64_t *)(void *)(g_upm.ctl + slot * UPM_SLOT_BYTES);
    if (!g_upm.busy[slot]) return;
    g_upm.busy[slot] = 0;
    if (!t[0] || t[1] <= t[0] || t[1] - t[0] > 100000000ull) return;
    uint32_t d = (uint32_t)(t[1] - t[0]);
    uint64_t cpu = sceKernelGetProcessTime();
    if (!g_upm.cal_ts) { g_upm.cal_ts = t[1]; g_upm.cal_cpu = cpu; g_upm.mn = ~0u; }
    g_upm.sum += d; g_upm.n++;
    if (d < g_upm.mn) g_upm.mn = d;
    if (d > g_upm.mx) g_upm.mx = d;
    if (g_upm.n >= 120u && cpu > g_upm.cal_cpu && !__atomic_load_n(&g_upm.ready, __ATOMIC_ACQUIRE)) {
        float per_ms = (float)(t[1] - g_upm.cal_ts) * 1000.0f / (float)(cpu - g_upm.cal_cpu);
        if (per_ms > 0.0f) {
            g_upm.avg = (float)g_upm.sum / (float)g_upm.n / per_ms; g_upm.lo = (float)g_upm.mn / per_ms; g_upm.hi = (float)g_upm.mx / per_ms;
            g_upm.period = (float)(t[1] - g_upm.cal_ts) / (float)(g_upm.n - 1u) / per_ms; g_upm.spf = (float)g_upm.sub_sum / (float)g_upm.n;
            __atomic_store_n(&g_upm.ready, 1u, __ATOMIC_RELEASE);
        }
        g_upm.sum = 0; g_upm.n = 0; g_upm.mx = 0; g_upm.cal_ts = 0; g_upm.sub_sum = 0;
    }
}
// First submit of a frame: 1 = L is the caller's list with our stamp in front. flip_idx < 0: a submit without a flip.
static int upm_head(UpsList *L, uint32_t *count, void **dcb, uint32_t *dcbSz, void **ccb, uint32_t *ccbSz, int32_t handle, int flip_idx)
{
    uint32_t n = *count;
    if (!g_upm.on || !n || n > GV_MAXE - 4u) return 0;
    g_upm.subs++;
    if (g_upm.open) return 0;
    uint32_t slot = ++g_upm.seq % UPM_SLOTS;
    upm_collect(slot);
    uint8_t *sb = g_upm.ctl + slot * UPM_SLOT_BYTES;
    uint32_t *q = (uint32_t *)(void *)(sb + 0x40u), *p = q;
    ((volatile uint64_t *)(void *)sb)[0] = 0; ((volatile uint64_t *)(void *)sb)[1] = 0;
    if (flip_idx >= 0 && insert_wait_flip_done(p, 7, handle, (uint32_t)flip_idx) == 0) p += 7;
    p = upm_eop(p, (uint64_t)(uintptr_t)sb, 0x60000000u, 0u);
    L->d[0] = q; L->s[0] = (uint32_t)(p - q) * 4u; L->c[0] = NULL; L->cs[0] = 0u;
    for (uint32_t i = 0; i < n; i++) { L->d[i + 1u] = dcb[i]; L->s[i + 1u] = dcbSz[i]; L->c[i + 1u] = ccb ? ccb[i] : NULL; L->cs[i + 1u] = ccbSz ? ccbSz[i] : 0u; }
    g_upm.open = 1; *count = n + 1u;
    return 1;
}
// The flip submit: 1 = L is the caller's list with the second stamp in front of the flip tail.
static int upm_end(UpsList *L, uint32_t *count, void **dcb, uint32_t *dcbSz, void **ccb, uint32_t *ccbSz)
{
    uint32_t n = *count;
    if (!g_upm.open || !n || n > GV_MAXE - 3u) return 0;
    const uint32_t *ld = (const uint32_t *)dcb[n - 1u];
    uint32_t nd = dcbSz[n - 1u] / 4u, tail = ld && nd >= 16u && dcb_mem_ok((uintptr_t)ld, dcbSz[n - 1u]) ? ups_tail_dw(ld, nd) : 0u;
    g_upm.open = 0; g_upm.sub_sum += g_upm.subs; g_upm.subs = 0;
    if (!tail) return 0;
    uint32_t slot = g_upm.seq % UPM_SLOTS;
    uint8_t *sb = g_upm.ctl + slot * UPM_SLOT_BYTES;
    uint32_t *q = (uint32_t *)(void *)(sb + 0x100u), *p = q;
    *p++ = PKT3(0x46, 1, 0); *p++ = 0x0000002E;
    *p++ = PKT3(0x46, 1, 0); *p++ = 0x00000407;
    p = upm_eop(p, (uint64_t)(uintptr_t)sb + 8u, 0x60000000u, 0u);
    memcpy(p, ld + (nd - tail), tail * 4u); p += tail;
    for (uint32_t i = 0; i < n; i++) { L->d[i] = dcb[i]; L->s[i] = dcbSz[i]; L->c[i] = ccb ? ccb[i] : NULL; L->cs[i] = ccbSz ? ccbSz[i] : 0u; }
    uint32_t e = n;
    if (nd == tail) e = n - 1u; else L->s[n - 1u] = (nd - tail) * 4u;
    L->d[e] = q; L->s[e] = (uint32_t)(p - q) * 4u; L->c[e] = NULL; L->cs[e] = 0u;
    g_upm.busy[slot] = 1; *count = e + 1u;
    return 1;
}
// In the two submit hooks (their gn / gd / gs / gc / gcs: the list that goes out instead of the caller's, gn = 0 none).
#define UPM_SUBMIT() UpsList um; uint32_t umn = gn ? gn : count; \
    if (g_upm.on && upm_head(&um, &umn, gn ? gd : dcb, gn ? gs : dcbSz, gn ? gc : ccb, gn ? gcs : ccbSz, 0, -1)) { \
        gn = umn; gd = um.d; gs = um.s; gc = um.c; gcs = um.cs; }
static void upm_io(uint64_t now)
{
    static uint64_t next;
    if (__atomic_load_n(&g_upm.ready, __ATOMIC_ACQUIRE)) {
        lg("UPSMETER: the game's frame on the GPU %.2f ms avg (%.2f..%.2f), one every %.2f ms, %.1f submits a frame\n", (double)g_upm.avg,
           (double)g_upm.lo, (double)g_upm.hi, (double)g_upm.period, (double)g_upm.spf);
        __atomic_store_n(&g_upm.ready, 0u, __ATOMIC_RELEASE);
    }
    if (now < next) return;
    next = now + 2000000ull;
    int fd = sceKernelOpen(LOG_DIR "/ups_meter", 0, 0);
    if (fd >= 0) sceKernelClose(fd);
    if (fd >= 0 && !g_upm.ctl) g_upm.ctl = (uint8_t *)alloc_flex_gpu(0x10000u, 0x10000u);
    g_upm.on = fd >= 0 && g_upm.ctl;
}
