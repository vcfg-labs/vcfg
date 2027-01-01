#pragma once
// Is the disk free for us? While a game loads, one small read of ours can wait for seconds (CUSA10213, frame 120: 4.2 s for the config files), and the set-up
// of frame 120 reads and writes a dozen files on the game's flip thread: the picture stands still meanwhile. A thread of its own asks first, with the same
// calls, a few flips earlier; the set-up waits for its answer and the game goes on without us. At most DK_WAIT_US, then the set-up runs as it always has.
#define DK_WAIT_US 30000000u
#define DK_ASK_AT (INJECT_AFTER_FLIPS - 4u)   // just before: an older answer says nothing about now
enum { DK_NONE, DK_PARKED, DK_ASKED, DK_FREE };
static volatile int g_dk;
static volatile uint64_t g_dk_t;
static void *disk_thread(void *arg)
{
    (void)arg;
    while (__atomic_load_n(&g_dk, __ATOMIC_ACQUIRE) == DK_PARKED) sceKernelUsleep(10000);
    const uint64_t t = sceKernelGetProcessTime();
    char c[64];
    int fd = sceKernelOpen(LOG_DIR "/config.ini", 0, 0);
    if (fd >= 0) { (void)sceKernelRead(fd, c, sizeof(c)); sceKernelClose(fd); }
    fd = sceKernelOpen(LOG_DIR "/disk.tmp", 0x601, 0666);
    if (fd >= 0) { (void)sceKernelWrite(fd, "1", 1); sceKernelClose(fd); sceKernelUnlink(LOG_DIR "/disk.tmp"); }
    const uint32_t ms = (uint32_t)((sceKernelGetProcessTime() - t) / 1000u);
    __atomic_store_n(&g_dk, DK_FREE, __ATOMIC_RELEASE);
    if (ms >= 100u) lg("DISK: busy with the game for %u ms, the set-up of frame %u waits for it\n", ms, (unsigned)INJECT_AFTER_FLIPS);
    return NULL;
}
static void disk_park(void)   // plugin_load: a thread made in play can wait as long as a file
{
    if (__atomic_load_n(&g_dk, __ATOMIC_ACQUIRE) != DK_NONE) return;
    __atomic_store_n(&g_dk, DK_PARKED, __ATOMIC_RELEASE);
    OrbisPthread th;
    if (scePthreadCreate(&th, NULL, disk_thread, NULL, "bb_disk") != 0) __atomic_store_n(&g_dk, DK_NONE, __ATOMIC_RELEASE);
}
static void disk_ask(void)
{
    int was = DK_PARKED;
    if (__atomic_load_n(&g_dk, __ATOMIC_ACQUIRE) != DK_PARKED) return;
    __atomic_store_n(&g_dk_t, sceKernelGetProcessTime(), __ATOMIC_RELEASE);
    __atomic_compare_exchange_n(&g_dk, &was, DK_ASKED, 0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED);
}
static int disk_busy(void)   // 1 = the set-up waits
{
    disk_ask();
    return __atomic_load_n(&g_dk, __ATOMIC_ACQUIRE) == DK_ASKED && sceKernelGetProcessTime() - __atomic_load_n(&g_dk_t, __ATOMIC_ACQUIRE) < DK_WAIT_US;
}
