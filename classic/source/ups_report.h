// UPSREP (feat120 UPS, experiment E1): what does a game do when the console reports a smaller display?
// DEV BUILDS ONLY (#if VCFG_DEV_REMOTE). Included by main.c after the pad hook block (padhook_prologue_bad, padhook_hex).
// Switch: LOG_DIR/ups_report, read once in plugin_load. First line "<width>x<height>": the size the game is told;
// "observe" (or any text without a size): the calls are only logged. No file: nothing is hooked.
//
// Hooked: the calls through which a game can learn the output resolution
//  - sceVideoOutGetResolutionStatus: width / height and the pane size are replaced by the wanted size (only when the
//    console reports a larger one); the refresh rate, screen size and flags stay the console's own
//  - sceVideoOutGetDeviceCapabilityInfo_ and sceSystemServiceGetDisplaySafeAreaInfo: logged only
// and, for the question "does this game turn to HDR behind our back?" (2026-12-28), logged only as well:
//  - sceVideoOutSubmitChangeBufferAttribute: another format for buffers that are registered already. RegisterBuffers does not see it: our own
//    buffers stay as they were, and the display gets an HDR and an SDR picture in turn (CUSA02299; CUSA08519 and one more title suspected)
//  - sceVideoOutConfigureOutputMode_: the colorimetry a game asks for (0xff = any)
// A game that never calls the first one cannot be steered this way: the count per call is in the STAGE lines, and
// "0 calls" at the RegisterBuffers line says so.
#pragma once
#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE

static uint32_t g_upsrep_w, g_upsrep_h;     // 0 = observe
static int g_upsrep_on, g_upsrep_h1, g_upsrep_h2, g_upsrep_h3, g_upsrep_h4, g_upsrep_h5;
static volatile uint32_t g_upsrep_n[5];     // calls: resolution status, device capability, safe area, buffer attribute, output mode

// "1280x720" -> 1 and the size; anything else -> 0. Only sizes the video output takes (>= 640x360, even).
static int upsrep_parse(const char *s, uint32_t *w, uint32_t *h)
{
    uint32_t v[2] = { 0u, 0u };
    int k = 0, digits = 0;
    for (; *s && k < 2; s++) {
        if (*s >= '0' && *s <= '9') {
            if (++digits > 4) return 0;
            v[k] = v[k] * 10u + (uint32_t)(*s - '0');
        } else if ((*s == 'x' || *s == 'X') && k == 0 && digits) { k = 1; digits = 0; }
        else break;
    }
    if (k != 1 || !digits || v[0] < 640u || v[1] < 360u || v[0] > 3840u || v[1] > 2160u || ((v[0] | v[1]) & 1u)) return 0;
    *w = v[0];
    *h = v[1];
    return 1;
}
// The answer the game gets; 1 = changed. A console that already reports this size or a smaller one is left alone.
static int upsrep_apply(VoResStatus *st, uint32_t w, uint32_t h)
{
    if (!w || !h || (st->width <= w && st->height <= h)) return 0;
    st->width = w; st->height = h;
    st->paneWidth = w; st->paneHeight = h;
    return 1;
}
/* end upsrep core */

int32_t sceVideoOutGetDeviceCapabilityInfo_(int32_t handle, uint64_t *info, uint64_t size);
int32_t sceSystemServiceGetDisplaySafeAreaInfo(float *info);
HOOK_INIT(sceVideoOutGetResolutionStatus);
HOOK_INIT(sceVideoOutGetDeviceCapabilityInfo_);
HOOK_INIT(sceSystemServiceGetDisplaySafeAreaInfo);
int32_t sceVideoOutSubmitChangeBufferAttribute(int32_t handle, int32_t slot, const VoAttr *attr, uint64_t a3, uint64_t a4, uint64_t a5);
int32_t sceVideoOutConfigureOutputMode_(int32_t handle, uint32_t reserved, const VoModeHfr *mode, const void *opt, uint64_t mode_sz, uint64_t opt_sz);
HOOK_INIT(sceVideoOutSubmitChangeBufferAttribute);
HOOK_INIT(sceVideoOutConfigureOutputMode_);

static int32_t upsrep_res_hook(int32_t handle, VoResStatus *st)
{
    int32_t r = HOOK_CONTINUE(sceVideoOutGetResolutionStatus, int32_t (*)(int32_t, VoResStatus *), handle, st);
    void *caller = __builtin_return_address(0);
    uintptr_t c = (uintptr_t)caller;
    if (c >= g_self_mod_s && c < g_self_mod_e) return r;   // the plugin's own call (hz_query_active)
    uint32_t n = __atomic_add_fetch(&g_upsrep_n[0], 1u, __ATOMIC_RELAXED);
    if (r != 0 || !st) {
        if (n <= 4u) STAGE("UPSREP resolution status #%u: rc=0x%08x caller=%p", n, (unsigned)r, caller);
        return r;
    }
    VoResStatus was = *st;
    int ch = upsrep_apply(st, g_upsrep_w, g_upsrep_h);
    if (n <= 4u || (n & (n - 1u)) == 0u)
        STAGE("UPSREP resolution status #%u: console %ux%u pane %ux%u hz=%llu flags=0x%x -> told %ux%u%s caller=%p", n,
              was.width, was.height, was.paneWidth, was.paneHeight, (unsigned long long)was.refreshRate,
              (unsigned)was.flags, st->width, st->height, ch ? "" : " (unchanged)", caller);
    return r;
}
static int32_t upsrep_cap_hook(int32_t handle, uint64_t *info, uint64_t size)
{
    int32_t r = HOOK_CONTINUE(sceVideoOutGetDeviceCapabilityInfo_, int32_t (*)(int32_t, uint64_t *, uint64_t), handle, info, size);
    uint32_t n = __atomic_add_fetch(&g_upsrep_n[1], 1u, __ATOMIC_RELAXED);
    if (n <= 4u) STAGE("UPSREP device capability #%u: rc=0x%08x size=%llu value=0x%llx caller=%p", n, (unsigned)r,
                       (unsigned long long)size, (r == 0 && info && size >= 8u) ? (unsigned long long)info[0] : 0ull,
                       __builtin_return_address(0));
    return r;
}
static int32_t upsrep_safe_hook(float *info)
{
    int32_t r = HOOK_CONTINUE(sceSystemServiceGetDisplaySafeAreaInfo, int32_t (*)(float *), info);
    uint32_t n = __atomic_add_fetch(&g_upsrep_n[2], 1u, __ATOMIC_RELAXED);
    if (n <= 2u) STAGE("UPSREP safe area #%u: rc=0x%08x ratio*1000=%d caller=%p", n, (unsigned)r,
                       (r == 0 && info) ? (int)(info[0] * 1000.0f) : -1, __builtin_return_address(0));
    return r;
}
// All six registers go on: the arguments behind the attribute are not known for sure.
static int32_t upsrep_attr_hook(int32_t handle, int32_t slot, const VoAttr *a, uint64_t a3, uint64_t a4, uint64_t a5)
{
    uint32_t n = __atomic_add_fetch(&g_upsrep_n[3], 1u, __ATOMIC_RELAXED), fmt = a ? a->format : 0u, w = a ? a->width : 0u, h = a ? a->height : 0u;
    int32_t r = HOOK_CONTINUE(sceVideoOutSubmitChangeBufferAttribute,
                              int32_t (*)(int32_t, int32_t, const VoAttr *, uint64_t, uint64_t, uint64_t), handle, slot, a, a3, a4, a5);
    if (n <= 8u || (n & (n - 1u)) == 0u)
        STAGE("UPSREP buffer attribute #%u at flip %u: slot %d fmt=0x%08x %ux%u (registered as 0x%08x, ours: slot %d 0x%08x) rc=0x%08x", n,
              g_flips + g_vo_submit_flips, (int)slot, fmt, w, h, g_attr.format, (int)g_ext_attr_slot, g_ext_attr.format, (unsigned)r);
    return r;
}
static int32_t upsrep_mode_hook(int32_t handle, uint32_t reserved, const VoModeHfr *m, const void *opt, uint64_t mode_sz, uint64_t opt_sz)
{
    uint32_t n = __atomic_add_fetch(&g_upsrep_n[4], 1u, __ATOMIC_RELAXED);
    unsigned enc = m ? m->encoding : 0u, range = m ? m->range : 0u, color = m ? m->colorimetry : 0u, depth = m ? m->depth : 0u;
    int32_t r = HOOK_CONTINUE(sceVideoOutConfigureOutputMode_,
                              int32_t (*)(int32_t, uint32_t, const VoModeHfr *, const void *, uint64_t, uint64_t), handle, reserved, m, opt, mode_sz, opt_sz);
    if (n <= 8u) STAGE("UPSREP output mode #%u at flip %u: enc %u range %u color %u depth %u rc=0x%08x caller=%p", n, g_flips + g_vo_submit_flips,
                       enc, range, color, depth, (unsigned)r, __builtin_return_address(0));
    return r;
}
// vcfg_hook_install moves RIP-relative operands and calls; what its stub cannot run is a relative jump among the copied
// instructions. sceVideoOutGetResolutionStatus has one at +13 (console, 2026-12-22): only the 5-byte patch form (E9) is
// right there, so a function with such a jump inside 14 bytes keeps the hook only in that form.
static int upsrep_hook1(Detour *d, uintptr_t fn, void *hk, const char *name)
{
    size_t len = 0, at = 0, at5 = 0;
    char hex[36];
    padhook_hex(fn, hex, sizeof(hex));
    int bad = fn ? padhook_prologue_bad((const uint8_t *)fn, 14, &len, &at) : 1;
    int bad5 = fn ? padhook_prologue_bad((const uint8_t *)fn, 5, &len, &at5) : 1;
    int ok = (bad == 0 || bad == 3 || bad5 == 0) && vcfg_hook_install(d, (uint64_t)fn, hk, name) != NULL;
    if (ok && bad != 0 && bad != 3 && *(const uint8_t *)fn != 0xE9u) { Detour_RestoreFunction(d); ok = 0; }
    STAGE("UPSREP: %s %s at %p (reason %d at +%u), first bytes %s", ok ? "hooked" : "NOT hooked", name, (void *)fn, bad,
          (unsigned)at, hex);
    return ok;
}
// plugin_load, next to the other hooks: the game has not started yet
static void upsrep_install(void)
{
    char t[32];
    int fd = sceKernelOpen(LOG_DIR "/ups_report", 0, 0);
    if (fd < 0) return;
    long n = (long)sceKernelRead(fd, t, sizeof(t) - 1u);
    sceKernelClose(fd);
    t[n > 0 ? n : 0] = 0;
    if (!upsrep_parse(t, &g_upsrep_w, &g_upsrep_h)) g_upsrep_w = g_upsrep_h = 0u;
    g_upsrep_on = 1;
    STAGE("UPSREP: on (" LOG_DIR "/ups_report): the game is told %ux%u (0x0 = observe only)", g_upsrep_w, g_upsrep_h);
    g_upsrep_h1 = upsrep_hook1(&Detour_sceVideoOutGetResolutionStatus, (uintptr_t)sceVideoOutGetResolutionStatus,
                               (void *)&upsrep_res_hook, "sceVideoOutGetResolutionStatus");
    g_upsrep_h2 = upsrep_hook1(&Detour_sceVideoOutGetDeviceCapabilityInfo_, (uintptr_t)sceVideoOutGetDeviceCapabilityInfo_,
                               (void *)&upsrep_cap_hook, "sceVideoOutGetDeviceCapabilityInfo_");
    g_upsrep_h3 = upsrep_hook1(&Detour_sceSystemServiceGetDisplaySafeAreaInfo, (uintptr_t)sceSystemServiceGetDisplaySafeAreaInfo,
                               (void *)&upsrep_safe_hook, "sceSystemServiceGetDisplaySafeAreaInfo");
    g_upsrep_h4 = upsrep_hook1(&Detour_sceVideoOutSubmitChangeBufferAttribute, (uintptr_t)sceVideoOutSubmitChangeBufferAttribute,
                               (void *)&upsrep_attr_hook, "sceVideoOutSubmitChangeBufferAttribute");
    g_upsrep_h5 = upsrep_hook1(&Detour_sceVideoOutConfigureOutputMode_, (uintptr_t)sceVideoOutConfigureOutputMode_,
                               (void *)&upsrep_mode_hook, "sceVideoOutConfigureOutputMode_");
}
static void upsrep_note(const char *where)   // RegisterBuffers and frame 120: how often the game has asked so far
{
    if (g_upsrep_on)
        STAGE("UPSREP at %s: calls so far: resolution status %u, device capability %u, safe area %u, buffer attribute %u, output mode %u", where,
              g_upsrep_n[0], g_upsrep_n[1], g_upsrep_n[2], g_upsrep_n[3], g_upsrep_n[4]);
}
// LOG_DIR/ups_dump (dev, removed as soon as it is seen, asked every 0.5 s on the io thread): the buffer on the screen
// right now goes to LOG_DIR/ups_dump.bin as it lies in memory, one STAGE line says what it is. For still scenes: the
// game keeps running while the file is written.
static void upsrep_dump_io(uint64_t now)
{
    static uint64_t next;
    if (now < next) return;
    next = now + 500000ull;
    int fd = sceKernelOpen(LOG_DIR "/ups_dump", 0, 0);
    if (fd < 0) return;
    sceKernelClose(fd);
    if (sceKernelUnlink(LOG_DIR "/ups_dump") != 0) { next = now + 60000000ull; return; }   // never dump in a loop
    VoFlipStatus st;
    memset(&st, 0, sizeof(st));
    int32_t r = g_status_hooked ? HOOK_CONTINUE(sceVideoOutGetFlipStatus, int32_t (*)(int32_t, VoFlipStatus *), g_handle, &st)
                                : sceVideoOutGetFlipStatus(g_handle, &st);
    int k = (int)st.currentBuffer;
    if (r != 0 || k < 0 || k >= 16 || !g_buf[k]) { STAGE("UPSDUMP: nothing to write (rc=0x%08x, buffer %d)", (unsigned)r, k); return; }
    size_t rows = g_attr.tilingMode == 0 ? ((size_t)g_bh + 63u) & ~(size_t)63u : g_bh;
    size_t len = (size_t)g_pitch * rows * 4u, done = 0;
    fd = sceKernelOpen(LOG_DIR "/ups_dump.bin", 0x601, 0666);
    while (fd >= 0 && done < len) {
        size_t n = len - done > 0x40000u ? 0x40000u : len - done;
        cv_np_fresh((const void *)(uintptr_t)(g_buf[k] + done), (uint32_t)n);   // ups_pool: the netpool is not coherent with the CPU
        if ((long)sceKernelWrite(fd, (const void *)(uintptr_t)(g_buf[k] + done), n) != (long)n) break;
        done += n;
    }
    if (fd >= 0) sceKernelClose(fd);
    STAGE("UPSDUMP: buffer %d of %d (ours from %d) %ux%u pitch %u rows %zu tiling %u fmt 0x%08x, %zu of %zu bytes", k, g_nbuf,
          g_mbase, g_bw, g_bh, g_pitch, rows, g_attr.tilingMode, g_attr.format, done, len);
}
static void upsrep_remove(void)
{
    if (g_upsrep_h1) { g_upsrep_h1 = 0; UNHOOK(sceVideoOutGetResolutionStatus); }
    if (g_upsrep_h2) { g_upsrep_h2 = 0; UNHOOK(sceVideoOutGetDeviceCapabilityInfo_); }
    if (g_upsrep_h3) { g_upsrep_h3 = 0; UNHOOK(sceSystemServiceGetDisplaySafeAreaInfo); }
    if (g_upsrep_h4) { g_upsrep_h4 = 0; UNHOOK(sceVideoOutSubmitChangeBufferAttribute); }
    if (g_upsrep_h5) { g_upsrep_h5 = 0; UNHOOK(sceVideoOutConfigureOutputMode_); }
}
#endif
