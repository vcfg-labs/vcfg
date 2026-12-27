// UPSMETER (feat120 UPS): how long does the GPU work on the game's own frame? DEV BUILDS ONLY (#if VCFG_DEV_REMOTE).
// Switch: LOG_DIR/ups_meter, looked for every 2 s on the io thread; absent or text "0" = one integer test per submit.
// Every submit of the game gets a time stamp in front (everything before it has finished) and one behind its last command
// (in front of the flip tail, so before our upscale and generation passes). busy = the sum over the submits of a frame, the
// gaps in which the GPU waits for the CPU are not in it; span = first stamp to last. A wait INSIDE a submit counts as busy; the
// usual one, for the frame's buffer to leave the screen, is taken in front of the stamp when the flip submit is the only one
// of the frame. Compute queues are not seen.
#pragma once
#define UPM_RECS 512u                  // 0x80 each: stamps 0x00, front buffer 0x10, end buffer 0x48
#define UPM_FRAMES 16u                 // 0x200 each, behind the records: the flip submit's end buffer with the flip tail
#define UPM_PER_FRAME 31u
static struct {
    volatile int on;
    uint8_t *ctl;
    uint32_t rec, fr, open, first[UPM_FRAMES], num[UPM_FRAMES];
    uint64_t busy, span, subs, cal_ts, cal_cpu;
    uint32_t n, mn, mx;
    volatile uint32_t ready; float avg, lo, hi, spn, period, spf;
} g_upm;

static uint32_t *upm_eop(uint32_t *p, uint64_t a)
{
    *p++ = PKT3(0x47, 5, 0); *p++ = 0x00000528; *p++ = (uint32_t)a; *p++ = 0x60000000u | ((uint32_t)(a >> 32) & 0xFFFFu); *p++ = 0; *p++ = 0;
    return p;
}
static void upm_collect(uint32_t f)
{
    uint64_t sum = 0, first = 0, last = 0;
    uint32_t k = g_upm.num[f];
    if (!k || k > UPM_PER_FRAME) return;
    for (uint32_t i = 0; i < k; i++) {
        volatile uint64_t *t = (volatile uint64_t *)(void *)(g_upm.ctl + ((g_upm.first[f] + i) % UPM_RECS) * 0x80u);
        if (!t[0] || t[1] <= t[0]) return;
        if (!i) first = t[0];
        sum += t[1] - t[0]; last = t[1];
    }
    if (last - first > 100000000ull) return;
    uint64_t cpu = sceKernelGetProcessTime();
    uint32_t d = (uint32_t)sum;
    if (!g_upm.cal_ts) { g_upm.cal_ts = last; g_upm.cal_cpu = cpu; g_upm.mn = ~0u; }
    g_upm.busy += d; g_upm.span += last - first; g_upm.subs += k; g_upm.n++;
    if (d < g_upm.mn) g_upm.mn = d;
    if (d > g_upm.mx) g_upm.mx = d;
    if (g_upm.n >= 120u && cpu > g_upm.cal_cpu && !__atomic_load_n(&g_upm.ready, __ATOMIC_ACQUIRE)) {
        float per_ms = (float)(last - g_upm.cal_ts) * 1000.0f / (float)(cpu - g_upm.cal_cpu), n = (float)g_upm.n;
        if (per_ms > 0.0f) {
            g_upm.avg = (float)g_upm.busy / n / per_ms; g_upm.lo = (float)g_upm.mn / per_ms; g_upm.hi = (float)g_upm.mx / per_ms;
            g_upm.spn = (float)g_upm.span / n / per_ms; g_upm.period = (float)(last - g_upm.cal_ts) / (n - 1.0f) / per_ms; g_upm.spf = (float)g_upm.subs / n;
            __atomic_store_n(&g_upm.ready, 1u, __ATOMIC_RELEASE);
        }
        g_upm.busy = 0; g_upm.span = 0; g_upm.subs = 0; g_upm.n = 0; g_upm.mx = 0; g_upm.cal_ts = 0;
    }
}
// 1 = L is the caller's list with our stamps around it. flip_idx < 0: a submit without a flip.
static int upm_wrap(UpsList *L, uint32_t *count, void **dcb, uint32_t *dcbSz, void **ccb, uint32_t *ccbSz, int32_t handle, int flip_idx)
{
    uint32_t n = *count, alone = !g_upm.open, tail = 0, e = 0;
    if (!n || n > GV_MAXE - 6u) return 0;
    if (alone) {
        uint32_t f = ++g_upm.fr % UPM_FRAMES;
        upm_collect(f);
        g_upm.first[f] = g_upm.rec % UPM_RECS; g_upm.num[f] = 0; g_upm.open = 1;
    }
    uint32_t f = g_upm.fr % UPM_FRAMES;
    const uint32_t *ld = (const uint32_t *)dcb[n - 1u];
    uint32_t nd = dcbSz[n - 1u] / 4u;
    if (flip_idx >= 0) {
        g_upm.open = 0;
        tail = ld && nd >= 16u && dcb_mem_ok((uintptr_t)ld, dcbSz[n - 1u]) ? ups_tail_dw(ld, nd) : 0u;
    }
    if (g_upm.num[f] >= UPM_PER_FRAME || (flip_idx >= 0 && !tail)) { g_upm.num[f] = UPM_PER_FRAME + 1u; return 0; }
    uint8_t *sb = g_upm.ctl + (__atomic_fetch_add(&g_upm.rec, 1u, __ATOMIC_RELAXED) % UPM_RECS) * 0x80u;
    __atomic_fetch_add(&g_upm.num[f], 1u, __ATOMIC_RELAXED);
    ((volatile uint64_t *)(void *)sb)[0] = 0; ((volatile uint64_t *)(void *)sb)[1] = 0;
    uint32_t *q = (uint32_t *)(void *)(sb + 0x10u), *p = q;
    if (alone && flip_idx >= 0 && insert_wait_flip_done(p, 7, handle, (uint32_t)flip_idx) == 0) p += 7;
    p = upm_eop(p, (uint64_t)(uintptr_t)sb);
    L->d[e] = q; L->s[e] = (uint32_t)(p - q) * 4u; L->c[e] = NULL; L->cs[e++] = 0u;
    for (uint32_t i = 0; i < n; i++, e++) { L->d[e] = dcb[i]; L->s[e] = dcbSz[i]; L->c[e] = ccb ? ccb[i] : NULL; L->cs[e] = ccbSz ? ccbSz[i] : 0u; }
    if (tail && tail == nd) e--;                   // only the tail: ours takes its place and keeps its constant buffer
    else { L->s[e - 1u] = (nd - tail) * 4u; L->c[e] = NULL; L->cs[e] = 0u; }
    q = p = (uint32_t *)(void *)(flip_idx >= 0 ? g_upm.ctl + 0x10000u + f * 0x200u : sb + 0x48u);
    *p++ = PKT3(0x46, 1, 0); *p++ = 0x0000002E;
    *p++ = PKT3(0x46, 1, 0); *p++ = 0x00000407;
    p = upm_eop(p, (uint64_t)(uintptr_t)sb + 8u);
    if (tail) { memcpy(p, ld + (nd - tail), tail * 4u); p += tail; }
    L->d[e] = q; L->s[e++] = (uint32_t)(p - q) * 4u;
    *count = e;
    return 1;
}
// In the two submit hooks (their gn / gd / gs / gc / gcs: the list that goes out instead of the caller's, gn = 0 none).
#define UPM_SUBMIT() UpsList um; uint32_t umn = gn ? gn : count; \
    if (g_upm.on && upm_wrap(&um, &umn, gn ? gd : dcb, gn ? gs : dcbSz, gn ? gc : ccb, gn ? gcs : ccbSz, 0, -1)) { \
        gn = umn; gd = um.d; gs = um.s; gc = um.c; gcs = um.cs; }
static void upm_io(uint64_t now)
{
    static uint64_t next;
    if (__atomic_load_n(&g_upm.ready, __ATOMIC_ACQUIRE)) {
        lg("UPSMETER: the game's frame on the GPU: busy %.2f ms avg (%.2f..%.2f), span %.2f, one every %.2f ms, %.1f submits a frame\n", (double)g_upm.avg,
           (double)g_upm.lo, (double)g_upm.hi, (double)g_upm.spn, (double)g_upm.period, (double)g_upm.spf);
        __atomic_store_n(&g_upm.ready, 0u, __ATOMIC_RELEASE);
    }
    if (now < next) return;
    next = now + 2000000ull;
    int fd = sceKernelOpen(LOG_DIR "/ups_meter", 0, 0);
    char c = 0;
    if (fd >= 0) { if (sceKernelRead(fd, &c, 1) != 1) c = '1'; sceKernelClose(fd); }
    int on = fd >= 0 && c != '0';
    if (on && !g_upm.ctl) g_upm.ctl = (uint8_t *)alloc_flex_gpu(0x20000u, 0x10000u);
    g_upm.on = on && g_upm.ctl;
}
