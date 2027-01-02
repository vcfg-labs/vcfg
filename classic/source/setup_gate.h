#pragma once
// Is the console free for the set-up of frame 120? While a game loads its libraries, the system's linker lock is taken: our look at the list of modules waits for
// it, and so does every thread we make. In CUSA10213 that is 4 to 6 s in every start, on the game's flip thread, so the picture stood still; our files can wait
// behind the game's loading in the same way. A thread of its own makes these calls first, a few flips earlier; the set-up waits for its answer and the game goes
// on without us meanwhile. At most GATE_WAIT_US, then the set-up runs as it always has.
#define GATE_WAIT_US 30000000u
#define GATE_ASK_AT (INJECT_AFTER_FLIPS - 4u)   // just before: an older answer says nothing about now
enum { GATE_NONE, GATE_PARKED, GATE_ASKED, GATE_FREE };
static volatile int g_gate;
static volatile uint64_t g_gate_t;
static int crash_rotate_stale(void);
static void gate_marks(void)   // what frame 120 writes about this start, before the set-up as ever: it was reached, and the old crash report is an old one
{
    crash_rotate_stale();
    if (g_late60_active || !g_safe_early) return;
    safe_marker(2);
    safe_arrived();
    if (!g_ss_miss_new) ss_miss_drop();   // vout_fg_ctx_init says why not always
}
static void *gate_thread(void *arg)
{
    (void)arg;
    while (__atomic_load_n(&g_gate, __ATOMIC_ACQUIRE) == GATE_PARKED) {
        sceKernelUsleep(10000);
        if (!(g_flips + g_vo_submit_flips)) continue;   // stdio is not usable before the game runs (boot_stage.h)
        g_lg_early = 1;
        lg_drain();
    }
    const uint64_t t = sceKernelGetProcessTime();
    char c[64];
    int fd = sceKernelOpen(LOG_DIR "/config.ini", 0, 0);
    if (fd >= 0) { (void)sceKernelRead(fd, c, sizeof(c)); sceKernelClose(fd); }
    fd = sceKernelOpen(LOG_DIR "/gate.tmp", 0x601, 0666);
    if (fd >= 0) { (void)sceKernelWrite(fd, "1", 1); sceKernelClose(fd); sceKernelUnlink(LOG_DIR "/gate.tmp"); }
    gate_marks();
    crash_load_modules();   // the set-up would do it, and need not any more (gate_done)
    const uint32_t ms = (uint32_t)((sceKernelGetProcessTime() - t) / 1000u);
    g_lg_early = 0;
    lg_drain();   // what the flips have said meanwhile, before the lines of the set-up
    __atomic_store_n(&g_gate, GATE_FREE, __ATOMIC_RELEASE);
    if (ms >= 100u) lg("SET-UP: the system was busy with the game for %u ms, frame %u waited for it\n", ms, (unsigned)INJECT_AFTER_FLIPS);
    return NULL;
}
static void gate_park(void)   // plugin_load: a thread made in play can wait as long as a file
{
    if (__atomic_load_n(&g_gate, __ATOMIC_ACQUIRE) != GATE_NONE) return;
    __atomic_store_n(&g_gate, GATE_PARKED, __ATOMIC_RELEASE);
    OrbisPthread th;
    if (scePthreadCreate(&th, NULL, gate_thread, NULL, "bb_gate") != 0) __atomic_store_n(&g_gate, GATE_NONE, __ATOMIC_RELEASE);
}
static void gate_ask(void)
{
    int was = GATE_PARKED;
    if (__atomic_load_n(&g_gate, __ATOMIC_ACQUIRE) != GATE_PARKED) return;
    __atomic_store_n(&g_gate_t, sceKernelGetProcessTime(), __ATOMIC_RELEASE);
    __atomic_compare_exchange_n(&g_gate, &was, GATE_ASKED, 0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED);
}
static int gate_busy(uint32_t n)   // 1 = the set-up waits; n: the counter that has come to it
{
    gate_ask();
    const int busy = __atomic_load_n(&g_gate, __ATOMIC_ACQUIRE) == GATE_ASKED && sceKernelGetProcessTime() - __atomic_load_n(&g_gate_t, __ATOMIC_ACQUIRE) < GATE_WAIT_US;
    if (busy && n >= INJECT_AFTER_FLIPS) g_gate_late = n + 1u - INJECT_AFTER_FLIPS;   // gate_flips: the frames behind the set-up
    return busy;
}
static int gate_done(void) { return __atomic_load_n(&g_gate, __ATOMIC_ACQUIRE) == GATE_FREE; }
