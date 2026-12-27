// POOLSCAN: would VideoOut show a picture that lies in the title's own kernel memory pool? Flag LOG_DIR/mempool_scanout ("0" = off), once: the file is
// deleted first. Right after the title's first set of display buffers is registered. For the titles without DirectMemory at plugin_load (mempool_probe.h): all of
// it is in the pool (CUSA23978 on a PS4 Pro, 2026-12-25: 1893 MB committed of some 5 GB), and the 8 MB of a scan-out for us are all that is missing.
// Reserves addresses, commits one picture of type 3 for CPU and GPU, offers it to VideoOut at a spare index of its own, takes it back at once and gives
// everything back. Nothing is flipped to it, the title's groups are not touched. Lines "POOLSCAN" in boot-<title>.txt.
// The calls as shadPS4 has them (src/core/libraries/kernel/memory.cpp, read 2026-12-25; facts only, no code taken).
#pragma once
typedef struct {
    int32_t (*reserve)(void *addr_in, size_t len, size_t align, int flags, void **out);
    int32_t (*commit)(void *addr, size_t len, int type, int prot, int flags);
    int32_t (*decommit)(void *addr, size_t len, int flags);
    MppStatsFn stats;
} PspFns;
#define PSP_GRID 0x200000u
static size_t psp_bytes(const VoAttr *a) { return ((size_t)a->pitchInPixel * a->height * 4u + 0xFFFFu) & ~(size_t)0xFFFFu; }
static void psp_stats(const PspFns *f, const char *when)
{
    int32_t b[8];   // more than the call is told of, as mpp_stats
    memset(b, 0, sizeof(b));
    const int rc = f->stats ? f->stats((MppStats *)b, sizeof(MppStats)) : -1;
    STAGE("POOLSCAN blocks %s: 0x%08x free %d flushed + %d cached, used %d + %d (64 KB each)", when, (unsigned)rc, b[0], b[1], b[2], b[3]);
}
// 1 = nothing of ours is left registered
static int psp_offer(int32_t handle, int used, void *va, const VoAttr *a, const char *what)
{
    void *const ad[1] = { va };
    int idx = 15;
    int32_t r;
    while ((r = vo_register_try(handle, idx, ad, 1, a)) == (int32_t)0x80290010 && idx - 1 >= used) idx--;   // index taken
    const int32_t u = r >= 0 ? sceVideoOutUnregisterBuffers(handle, r) : 0;
    STAGE("POOLSCAN %s %ux%u pitch %u fmt 0x%x tiling %u at index %d: 0x%08x %s%s", what, a->width, a->height, a->pitchInPixel, a->format, a->tilingMode, idx,
          (unsigned)r, r >= 0 ? "TAKEN" : "refused", u ? ", NOT TAKEN BACK" : "");
    return u == 0;
}
static void psp_run(int32_t handle, int used, const VoAttr *g)
{
    static const char *const name[4] = { "sceKernelMemoryPoolReserve", "sceKernelMemoryPoolCommit", "sceKernelMemoryPoolDecommit", "sceKernelMemoryPoolGetBlockStats" };
    void *fn[4] = { 0 }, *va = NULL;
    const int32_t hs[2] = { (int32_t)sceKernelLoadStartModule("libkernel.sprx", 0, NULL, 0, NULL, NULL), 0x2001 };
    for (int i = 0; i < 4; i++)
        for (int k = 0; k < 2 && !fn[i]; k++)
            if (hs[k] >= 0 && sceKernelDlsym(hs[k], name[i], &fn[i]) != 0) fn[i] = NULL;
    PspFns f;
    memcpy(&f, fn, sizeof(f));
    if (!f.reserve || !f.commit || !f.decommit) { STAGE("POOLSCAN: the calls are not there (%d %d %d)", !!f.reserve, !!f.commit, !!f.decommit); return; }
    const size_t sz = psp_bytes(g), rsv = (sz + PSP_GRID - 1u) & ~(size_t)(PSP_GRID - 1u);
    psp_stats(&f, "before");
    int32_t r = f.reserve(NULL, rsv, PSP_GRID, 0, &va);
    STAGE("POOLSCAN reserve 0x%zx: 0x%08x va=%p", rsv, (unsigned)r, va);
    if (r != 0 || !va) return;
    r = f.commit(va, sz, 3, 0x33, 0);
    STAGE("POOLSCAN commit 0x%zx type 3 prot 0x33: 0x%08x", sz, (unsigned)r);
    int back = 1;
    if (r == 0) {
        volatile uint32_t *p = va;
        p[0] = 0xFF000000u; p[sz / 4u - 1u] = 0xFF000000u;   // is it there from end to end?
        MppVq q;
        memset(&q, 0, sizeof(q));
        const int vr = mpp_ps4_vq((uint64_t)(uintptr_t)va, &q);
        STAGE("POOLSCAN block: 0x%08x range 0x%llx..0x%llx prot 0x%x type %d pooled %d direct %d committed %d, reads back 0x%08x 0x%08x", (unsigned)vr,
              (unsigned long long)q.start, (unsigned long long)q.end, (unsigned)q.prot, q.type, q.pooled, q.direct, q.committed, p[0], p[sz / 4u - 1u]);
        VoAttr a = *g;
        back = psp_offer(handle, used, va, &a, "as the title's");
        if (back && a.tilingMode == 0) { a.tilingMode = 1; back = psp_offer(handle, used, va, &a, "linear"); }
        if (back) { r = f.decommit(va, sz, 0); STAGE("POOLSCAN decommit: 0x%08x", (unsigned)r); back = r == 0; }
    }
    if (back) STAGE("POOLSCAN munmap: 0x%08x", (unsigned)sceKernelMunmap(va, rsv));   // else VideoOut or the pool still holds it: it stays
    psp_stats(&f, "after");
}
static void psp_note(int32_t handle, int32_t num, const VoAttr *attr)   // the set VideoOut has just taken for the title
{
    static int done;
    static char t[16];
    if (done || !attr || num < 1) return;
    if (!flag_fd_text(sceKernelOpen(LOG_DIR "/mempool_scanout", 0, 0), t, sizeof(t)) || t[0] == '0') { done = 1; return; }
    done = 1;
    if (sceKernelUnlink(LOG_DIR "/mempool_scanout") < 0) { STAGE("POOLSCAN: the flag file cannot be deleted: not run"); return; }   // one run for one file: what goes wrong is not repeated
    psp_run(handle, num, attr);
}
