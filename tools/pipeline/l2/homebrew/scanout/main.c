/* Which memory does VideoOut take a display buffer from? OpenOrbis homebrew, own code, no assets.
 * Each case maps one 1080p tiled buffer, registers it and prints the result next to what a PS4 was seen to answer
 * (console logs, 2026-12). A case with want=unmeasured only prints: run it on a console to learn the answer. */
#include <stdint.h>
#include <stdio.h>
#include <orbis/VideoOut.h>
#include <orbis/libkernel.h>

#define LOG(...) do { printf(__VA_ARGS__); printf("\n"); fflush(stdout); } while (0)

#define BUF_SIZE   0x900000ull   /* 1920x1080, tiled */
#define DIRECT_LEN 0x400000ull   /* "mixed": this much direct memory, the rest flexible */
#define POOL_SIZE  0x2000000ull
#define PROT       0x33          /* CPU and GPU, read and write */
#define FIXED      0x10
#define WC_GARLIC  3
#define VA_BASE    0x2400000000ull
#define VA_STEP    0x10000000ull

#define ERR_MEMORY    0x80290013u
#define ERR_ALIGNMENT 0x80290015u
#define WANT_OK       0u
#define UNMEASURED    1u

int32_t sceKernelMemoryPoolExpand(off_t start, off_t end, size_t len, size_t align, off_t *phys);
int32_t sceKernelMemoryPoolReserve(void *in, size_t len, size_t align, int32_t flags, void **out);
int32_t sceKernelMemoryPoolCommit(void *addr, size_t len, int32_t type, int32_t prot, int32_t flags);

static int vo, failed;

/* One direct allocation, mapped at a fixed address; both may be shifted. */
static void *map_direct(int slot, size_t len, size_t va_shift, size_t phys_shift)
{
    off_t phys = 0;
    void *va = (void *)(VA_BASE + slot * VA_STEP + va_shift);
    int rc = sceKernelAllocateDirectMemory(0, sceKernelGetDirectMemorySize(), len + 0x10000, 0x200000, WC_GARLIC, &phys);
    if (rc == 0) rc = sceKernelMapDirectMemory(&va, len, PROT, FIXED, phys + phys_shift, 0x4000);
    LOG("SCANOUT map slot=%d va=%p phys=%#llx rc=%#x", slot, va, (unsigned long long)(phys + phys_shift), rc);
    return rc == 0 ? va : NULL;
}

static void *map_flexible(void *at, size_t len)
{
    void *va = at;
    int rc = sceKernelMapFlexibleMemory(&va, len, PROT, FIXED);
    LOG("SCANOUT flexible va=%p rc=%#x", va, rc);
    return rc == 0 ? va : NULL;
}

static void *map_mixed(int slot)
{
    char *va = map_direct(slot, DIRECT_LEN, 0, 0);
    return va && map_flexible(va + DIRECT_LEN, BUF_SIZE - DIRECT_LEN) ? va : NULL;
}

static void *map_pool(void)
{
    off_t phys = 0;
    void *va = NULL;
    int rc = sceKernelMemoryPoolExpand(0, sceKernelGetDirectMemorySize(), POOL_SIZE, 0x200000, &phys);
    if (rc == 0) rc = sceKernelMemoryPoolReserve(NULL, POOL_SIZE, 0x200000, 0, &va);
    if (rc == 0) rc = sceKernelMemoryPoolCommit(va, BUF_SIZE, WC_GARLIC, PROT, 0);
    LOG("SCANOUT pool va=%p rc=%#x", va, rc);
    return rc == 0 ? va : NULL;
}

/* Registers one buffer; returns its group, or -1. */
static int check(const char *name, void *buf, uint32_t want)
{
    if (!buf) {
        failed++;
        LOG("SCANOUT case=%s NOMEM", name);
        return -1;
    }
    OrbisVideoOutBufferAttribute attr;
    sceVideoOutSetBufferAttribute(&attr, ORBIS_VIDEO_OUT_PIXEL_FORMAT_A8B8G8R8_SRGB, 0, 0, 1920, 1080, 1920);
    int rc = sceVideoOutRegisterBuffers(vo, 0, &buf, 1, &attr);
    if (want == UNMEASURED) {
        LOG("SCANOUT case=%s rc=%#x want=unmeasured", name, rc);
    } else {
        int ok = want == WANT_OK ? rc >= 0 : (uint32_t)rc == want;
        failed += !ok;
        LOG("SCANOUT case=%s rc=%#x want=%#x %s", name, rc, want, ok ? "SAME" : "DIFFERENT");
    }
    return rc >= 0 ? rc : -1;
}

static void check_and_release(const char *name, void *buf, uint32_t want)
{
    int group = check(name, buf, want);
    if (group >= 0) sceVideoOutUnregisterBuffers(vo, group);
}

int main(void)
{
    vo = sceVideoOutOpen(0xFF, 0, 0, NULL);
    LOG("SCANOUT start handle=%d", vo);
    if (vo < 0) return 1;

    check_and_release("aligned", map_direct(0, BUF_SIZE, 0, 0), WANT_OK);
    check_and_release("both-shifted-16k", map_direct(1, BUF_SIZE, 0x4000, 0x4000), WANT_OK);
    check_and_release("phys-shifted-32k", map_direct(2, BUF_SIZE, 0, 0x8000), ERR_ALIGNMENT);
    check_and_release("pool", map_pool(), ERR_MEMORY);
    check_and_release("direct-then-flexible", map_mixed(3), ERR_MEMORY);
    check_and_release("flexible", map_flexible((void *)(VA_BASE + 4 * VA_STEP), BUF_SIZE), UNMEASURED);
    check_and_release("va-shifted-16k", map_direct(5, BUF_SIZE, 0x4000, 0), UNMEASURED);

    /* The refusals must leave the port usable. */
    check("aligned-again", map_direct(6, BUF_SIZE, 0, 0), WANT_OK);
    int flips = 0;
    for (int i = 0; i < 60; i++) {
        flips += sceVideoOutSubmitFlip(vo, 0, 1, i) == 0;
        sceKernelUsleep(33000);
    }
    LOG("SCANOUT done different=%d flips=%d", failed, flips);
    for (;;) sceKernelUsleep(1000000);
}
