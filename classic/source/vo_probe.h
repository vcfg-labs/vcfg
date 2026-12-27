// VOPROBE (dev builds): which scan-out sizes does VideoOut take on this console? Flag LOG_DIR/voprobe, once per launch, right
// after the game's first set 0.. is registered. Every size of the list is registered as one buffer at a spare index of its own
// and unregistered at once; nothing is flipped to it, the game's groups are not touched. One STAGE line per size (boot file).
//
// The buffer is the one VideoOut shows for the game; a size that needs more bytes takes 8 MB of DirectMemory for the time of
// the probe (none free: that size is skipped, so start it with the game at its own 1080p). The first line is the control: the
// size VideoOut has just taken. Refused there, the answers would say nothing about sizes: our memory is tried, then it stops.
// It also stops when a set cannot be taken back.
//
// FLEXPROBE, flag LOG_DIR/flexprobe, at the same place: does VideoOut take a buffer in the title's own FlexibleMemory? The
// logs have the refusal (0x80290013) for the netpool (physhm) and for a buffer that was only partly in FlexibleMemory (CUSA13801,
// 2.36, 3200x1800: 8 MB of DirectMemory, the rest shaved). One wholly in FlexibleMemory has not been tried. Same control, then one
// buffer of the game's size there. TAKEN means registered, not shown: nothing is flipped to it here either.
#pragma once
#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE
#define VOP_BYTES 0x800000u
typedef struct { uint16_t w, h, pitch; } VopSize;   // pitch 0 = the width on the grid of 128
// The list: 16:9 from 960x540 (known to be refused) to 1920x1080, each also with its rows rounded up to 4, 8 and 16; then wider
// pitches, and 1600x900 at 1600, which was refused once.
static int vop_list(VopSize *o)
{
    static const uint8_t u[] = { 60, 64, 72, 80, 84, 88, 90, 92, 96, 100, 104, 108, 112, 116, 120 };
    static const VopSize more[] = { { 1280, 720, 1408 }, { 1280, 720, 1536 }, { 1440, 810, 1664 }, { 1440, 810, 1920 }, { 1600, 900, 1600 }, { 1600, 900, 1920 } };
    int n = 0;
    for (uint32_t i = 0; i < sizeof(u); i++)
        for (uint32_t r = 1, last = 0; r <= 16u; r = r == 1u ? 4u : r * 2u) {
            uint32_t h = (u[i] * 9u + r - 1u) & ~(r - 1u);
            if (h == last) continue;
            last = h;
            o[n++] = (VopSize){ (uint16_t)(u[i] * 16u), (uint16_t)h, 0 };
        }
    for (uint32_t i = 0; i < sizeof(more) / sizeof(more[0]); i++) o[n++] = more[i];
    return n;
}
#define VOP_MAX 66
static size_t vop_bytes(const VoAttr *a) { return (size_t)a->pitchInPixel * ((a->height + 63u) & ~63u) * 4u; }
// 1 = go on; *r = VideoOut's answer
static int vop_one(int32_t handle, int idx, void *buf, const VoAttr *a, const char *what, int32_t *r)
{
    void *const ad[1] = { buf };
    int32_t u = 0;
    *r = vo_register_try(handle, idx, ad, 1, a);
    if (*r >= 0) u = sceVideoOutUnregisterBuffers(handle, *r);
    STAGE("VOPROBE %ux%u pitch %u%s: 0x%08x %s%s", a->width, a->height, a->pitchInPixel, what, (unsigned)*r, *r >= 0 ? "TAKEN" : "refused",
          u ? ", NOT TAKEN BACK: the probe stops" : "");
    return u == 0;
}
// The size and format VideoOut has just taken, at the first free index from 15 down; refused in the game's buffer: once more in
// sz bytes of ours (*own, the caller gives it back). 1 = go on, the answers that follow mean something.
static int vop_control(int32_t handle, int used, void *buf, const VoAttr *g, size_t sz, int *idx, void **own, long *phys, int32_t *r)
{
    int go;
    while ((go = vop_one(handle, *idx, buf, g, " (control)", r)) && *r == (int32_t)0x80290010 && *idx - 1 >= used) --*idx;   // index taken
    if (!go || *r >= 0) return go;
    *own = alloc_dm_range(0x10000, (long)sceKernelGetDirectMemorySize(), sz, 0x200000u, 3, phys);
    return *own && vop_one(handle, *idx, *own, g, " (control, our memory)", r) && *r >= 0;
}
static void vop_run(int32_t handle, int used, void *buf, const VoAttr *g)
{
    static VopSize l[VOP_MAX];
    VoAttr a = *g;
    size_t have = vop_bytes(g), sz = VOP_BYTES;
    void *own = NULL;
    long phys = 0;
    int idx = 15, n = vop_list(l), go, tried;
    int32_t r;
    STAGE("VOPROBE: fmt 0x%x tiling %u, %d sizes, the game's indices end at %d", g->format, g->tilingMode, n, used);
    go = vop_control(handle, used, buf, g, sz, &idx, &own, &phys, &r);
    tried = own != NULL;
    if (own) have = 0;
    for (int i = 0; go && i < n; i++) {
        a.width = l[i].w; a.height = l[i].h;
        a.pitchInPixel = l[i].pitch ? l[i].pitch : (l[i].w + 127u) & ~127u;
        int big = vop_bytes(&a) > have;
        if (big && !tried) { own = alloc_dm_range(0x10000, (long)sceKernelGetDirectMemorySize(), sz, 0x200000u, 3, &phys); tried = 1; }
        if (big && !own) STAGE("VOPROBE %ux%u pitch %u: skipped, no memory", a.width, a.height, a.pitchInPixel);
        else go = vop_one(handle, idx, big ? own : buf, &a, "", &r);
    }
    if (own && (go || r < 0)) free_dm_block(&own, &phys, &sz, "voprobe");   // kept when VideoOut still holds it
    STAGE("VOPROBE: %s at index %d", go ? "done, nothing left registered" : "STOPPED", idx);
}
#define FXP_LEAVE (16u << 20)   // FlexibleMemory left to the game
static void fxp_run(int32_t handle, int used, void *buf, const VoAttr *g)
{
    size_t sz = (vop_bytes(g) + 0x1FFFFFu) & ~(size_t)0x1FFFFFu, fa = 0;
    void *own = NULL, *flex;
    long phys = 0;
    int idx = 15, go, slot = 0;
    int32_t r;
    if (g->format >> 24 != 0x80u && g->format >> 24 != 0x88u) {   // vop_bytes counts 4 bytes a pixel
        STAGE("FLEXPROBE: no answer, format 0x%x is not a 32-bit one we know", g->format);
        return;
    }
    while (slot < FLEX_GPU_MAX && g_flex_gpu_slots[slot].aligned_va) slot++;
    if (slot == FLEX_GPU_MAX) { STAGE("FLEXPROBE: no answer, no free slot to give the block back whole"); return; }
    go = vop_control(handle, used, buf, g, sz, &idx, &own, &phys, &r);
    if (own && (go || r < 0)) free_dm_block(&own, &phys, &sz, "flexprobe control");
    if (!go) { STAGE("FLEXPROBE: no answer, the control failed (0x%08x)", (unsigned)r); return; }
    sz = (vop_bytes(g) + 0x1FFFFFu) & ~(size_t)0x1FFFFFu;   // free_dm_block clears it
    int fq = ((int32_t (*)(size_t *))(void *)sceKernelAvailableFlexibleMemorySize)(&fa);
    if (fq != 0 || fa < sz + 0x200000u + FXP_LEAVE) {   // 2 MB: what the alignment may cost
        STAGE("FLEXPROBE: no answer, 0x%zx of FlexibleMemory free (query 0x%08x), 0x%zx wanted", fa, (unsigned)fq, sz + 0x200000u + FXP_LEAVE);
        return;
    }
    flex = alloc_flex_gpu(sz, 0x200000u);
    if (!flex) { STAGE("FLEXPROBE: no answer, no FlexibleMemory block of 0x%zx", sz); return; }
    go = vop_one(handle, idx, flex, g, " (FlexibleMemory)", &r);
    phys = -1;   // free_dm_block: a FlexibleMemory block
    if (go) free_dm_block(&flex, &phys, &sz, "flexprobe");   // kept when VideoOut still holds it
    STAGE("FLEXPROBE: VideoOut %s FlexibleMemory (0x%08x), 0x%zx was free", r >= 0 ? "TAKES" : "REFUSES", (unsigned)r, fa);
}
static int vop_flag(const char *path)
{
    int fd = sceKernelOpen(path, 0, 0);
    if (fd < 0) return 0;
    sceKernelClose(fd);
    return 1;
}
// The set VideoOut has just taken for 0..num-1: the game's own where ours stay off the screen.
static void vop_note(int32_t handle, void *const *addresses, int32_t num, const VoAttr *attr)
{
    static int done;
    if (done || !addresses || !attr || num < 1) return;
    int sizes = vop_flag(LOG_DIR "/voprobe"), flex = vop_flag(LOG_DIR "/flexprobe");
    if (!sizes && !flex) return;
    done = 1;
    VoAttr a = *attr;
    int apart = g_ups.shared && g_ups.fn;
    if (apart) a = g_ups.fgame;
    if (apart && g_ups.small) { a.width = UPS_SMALL_W; a.height = UPS_SMALL_H; a.pitchInPixel = g_ups.small; }
    void *buf = apart ? (g_ups.small ? g_ups.show[0] : g_ups.fsrc[0]) : addresses[0];
    if (sizes) vop_run(handle, num, buf, &a);
    if (flex) fxp_run(handle, num, buf, &a);
}
#endif
