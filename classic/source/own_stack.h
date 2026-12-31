// OWN STACK: the flip and submit hooks run on a stack of ours where the caller's is too small for them.
//
// CUSA08034 and CUSA08809 flip from a job fiber with 16 KB of stack (seven fibers in eight crash reports: their objects lie 0x2d8 apart and the
// tops of their stacks 0x4000). Our deepest chain takes 22 KB (tools/stack_depth.py). It ran over the end, into the stack below, and
// libSceFiber aborted when the fiber was left: it looks at a word it keeps at the end of the stack. Mostly at flip 120, the set-up.
//
// A hook that finds itself short of stack calls itself again on one of ours (OS_HERE, os_run); the second time it fits and goes on as usual.
//  - Every other title: the stack pointer is compared with the ranges learned so far (os_fits), nothing else. A new thread is looked
//    up once: the kernel says what is a stack, the attributes of the thread know one the game brought itself (CUSA03745).
//  - The driver calls our hooks again from inside: the pointer is in our own range then, which fits.
//  - A fiber cannot be switched while it is on our stack: that takes a call of libSceFiber, and nothing we call there is the game's.
//  - Several threads: a stack each. None free, or no memory: on the caller's stack, as before.
//  - The crash handler runs on our stack like on any other and shows the caller's as well (os_from).
// LOG_DIR/own_stack: "0" = never, "all" = always, on every thread (to try it on a console with any game).
#pragma once
#define OS_NEED 0x7000u        // what a hook may use below its caller
#define OS_LIBS 0x1000u        // of that for the system libraries; our own frames get the rest (classic/build.ps1 checks it: tools/stack_depth.py)
#define OS_SLOTS 4
#define OS_GUARD 0x4000u       // pages below each stack that nobody may touch
#define OS_SLOT (OS_GUARD + 0xC000u)
#define OS_KNOWN 16
#define OS_ABI __attribute__((sysv_abi))   // the console's own; for the test on a PC

typedef struct {               // one call of one of the five hooks
    int kind;
    uint32_t workload, count;
    void **dcb; uint32_t *dcb_sz; void **ccb; uint32_t *ccb_sz;
    uint32_t handle, index, mode;
    int64_t arg;
    int32_t rc;
    uintptr_t from;            // the caller's stack pointer
} OsCall;
enum { OS_SUBMIT, OS_SUBMIT_WL, OS_FLIP, OS_FLIP_WL, OS_VO_FLIP };

static struct { volatile uintptr_t lo, len; } g_os_ok[OS_KNOWN];   // [lo, lo + len): there OS_NEED bytes are left. Written once each
static volatile int g_os_lock, g_os_state;    // g_os_state: 0 no stacks yet, 1 being mapped, 2 there, -1 no memory for them
static uint8_t *g_os_pool;
static volatile int g_os_busy[OS_SLOTS];
static volatile uintptr_t g_os_from[OS_SLOTS];   // OsCall.from of the call that runs there
static volatile uint32_t g_os_runs, g_os_without;   // calls on a stack of ours; calls that needed one and got none
static int g_os_mode;                         // 1: always

static inline int os_fits(uintptr_t sp)
{
    for (int i = 0; i < OS_KNOWN; i++)
        if (sp - g_os_ok[i].lo < __atomic_load_n(&g_os_ok[i].len, __ATOMIC_ACQUIRE)) return 1;
    return 0;
}
static int os_learn(int i, uintptr_t lo, uintptr_t len)   // from entry i on; 0 is for our own stacks. -1: all taken
{
    while (__atomic_exchange_n(&g_os_lock, 1, __ATOMIC_ACQUIRE)) sceKernelUsleep(50);
    while (i < OS_KNOWN && g_os_ok[i].len) i++;
    if (i < OS_KNOWN) {
        g_os_ok[i].lo = lo;
        __atomic_store_n(&g_os_ok[i].len, len, __ATOMIC_RELEASE);
    } else i = -1;
    __atomic_store_n(&g_os_lock, 0, __ATOMIC_RELEASE);
    return i;
}
// The stack this pointer is in: a mapping the kernel made as one, else what the thread was started with. 0: neither, a fiber.
// -1: the system does not say.
static int os_bounds(uintptr_t sp, uintptr_t *lo, uintptr_t *hi)
{
    OrbisKernelVirtualQueryInfo vq;
    memset(&vq, 0, sizeof(vq));
    if (mp_vquery_raw((const void *)sp, &vq) == 0 && vq.isStack) {
        *lo = (uintptr_t)vq.unk01; *hi = (uintptr_t)vq.unk02;
        return 1;
    }
    OrbisPthreadAttr at;
    void *p = NULL;
    size_t n = 0;
    if (scePthreadAttrInit(&at) != 0) return -1;
    const int ok = scePthreadAttrGet(scePthreadSelf(), &at) == 0 && scePthreadAttrGetstack(&at, &p, &n) == 0 && p && n;
    scePthreadAttrDestroy(&at);
    if (!ok) return -1;
    *lo = (uintptr_t)p; *hi = (uintptr_t)p + n;
    return sp >= *lo && sp < *hi;
}
// 1: this call needs a stack of ours.
static __attribute__((noinline)) int os_short(uintptr_t sp)
{
    uintptr_t lo = 0, hi = 0;
    if (g_os_mode == 1) return 1;
    const int in = os_bounds(sp, &lo, &hi);
    if (in < 0) { os_learn(1, sp - 0x8000u, 0x10000u); return 0; }   // as before, and not asked again here
    if (!in || sp < lo + OS_NEED) return 1;
    const int k = os_learn(1, lo + OS_NEED, hi - lo - OS_NEED);
    if (k > 0 && k < 6) STAGE("own stack: sp 0x%lx in the thread's stack 0x%lx..0x%lx, 0x%lx bytes left: not needed", (unsigned long)sp, (unsigned long)lo, (unsigned long)hi, (unsigned long)(sp - lo));
    return 0;
}
static uint8_t *os_stacks(void)
{
    int st = 0;
    if (__atomic_compare_exchange_n(&g_os_state, &st, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        void *p = NULL;
        own_alloc_inc();
        const int r = sceKernelMapFlexibleMemory(&p, OS_SLOTS * OS_SLOT, 0x3 /*CPU RW*/, 0);
        own_alloc_dec();
        for (int i = 0; r == 0 && p && i < OS_SLOTS; i++) sceKernelMprotect((uint8_t *)p + (size_t)i * OS_SLOT, OS_GUARD, 0);
        g_os_pool = p;
        const int fine = r == 0 && p && os_learn(0, (uintptr_t)p, OS_SLOTS * OS_SLOT) == 0;   // from there a hook called again fits
        __atomic_store_n(&g_os_state, st = fine ? 2 : -1, __ATOMIC_RELEASE);
    }
    return st == 2 ? g_os_pool : NULL;
}
// fn(arg) with the stack pointer at top, which is a multiple of 16. The old one waits in rbx, which fn gives back as it was.
static __attribute__((noinline)) void os_switch(void *top, void (OS_ABI *fn)(void *), void *arg)
{
    __asm__ volatile("movq %%rsp, %%rbx\n\t"
                     "movq %[top], %%rsp\n\t"
                     "callq *%[fn]\n\t"
                     "movq %%rbx, %%rsp"
                     : "+D"(arg)
                     : [top] "r"(top), [fn] "r"(fn)
                     : "rax", "rbx", "rcx", "rdx", "rsi", "r8", "r9", "r10", "r11", "cc", "memory", "xmm0", "xmm1", "xmm2", "xmm3", "xmm4", "xmm5",
                       "xmm6", "xmm7", "xmm8", "xmm9", "xmm10", "xmm11", "xmm12", "xmm13", "xmm14", "xmm15", "st", "st(1)", "st(2)", "st(3)",
                       "st(4)", "st(5)", "st(6)", "st(7)");
}
static void OS_ABI os_again(void *call);      // main.c: the same hook once more
// 0: no stack of ours is free, the caller goes on where it is.
static __attribute__((noinline)) int os_run(OsCall *c, uintptr_t sp)
{
    uint8_t *pool = os_stacks();
    for (int i = 0; pool && i < OS_SLOTS; i++) {
        if (__atomic_exchange_n(&g_os_busy[i], 1, __ATOMIC_ACQUIRE)) continue;
        g_os_from[i] = c->from = sp;
        os_switch(pool + (size_t)(i + 1) * OS_SLOT, os_again, c);
        g_os_from[i] = 0;
        __atomic_store_n(&g_os_busy[i], 0, __ATOMIC_RELEASE);
        return 1;
    }
    __atomic_add_fetch(&g_os_without, 1u, __ATOMIC_RELAXED);
    return 0;
}
// One of the stacks for longer than a call (vout_ahead_ps4.h): its top, a multiple of 16. NULL: none is free.
static uint8_t *os_keep(int *slot)
{
    uint8_t *pool = os_stacks();
    for (int i = 0; pool && i < OS_SLOTS; i++)
        if (!__atomic_exchange_n(&g_os_busy[i], 1, __ATOMIC_ACQUIRE)) { *slot = i; return pool + (size_t)(i + 1) * OS_SLOT; }
    return NULL;
}
static void os_caller(int slot, uintptr_t sp) { g_os_from[slot] = sp; }   // who waits for the code that runs there, 0: nobody
static void os_give(int slot) { g_os_from[slot] = 0; __atomic_store_n(&g_os_busy[slot], 0, __ATOMIC_RELEASE); }
// The caller's stack pointer when sp is on a stack of ours, else 0 (crash handler).
static uintptr_t os_from(uintptr_t sp)
{
    const uintptr_t at = sp - (uintptr_t)g_os_pool;
    return __atomic_load_n(&g_os_state, __ATOMIC_ACQUIRE) == 2 && at < OS_SLOTS * OS_SLOT ? g_os_from[at / OS_SLOT] : 0;
}
static void os_said(uintptr_t sp)             // on our stack: once, what the caller's is
{
    static volatile int said;
    if (__atomic_exchange_n(&said, 1, __ATOMIC_ACQ_REL)) return;
    uintptr_t lo = 0, hi = 0;
    const int in = os_bounds(sp, &lo, &hi);
    STAGE("own stack: sp 0x%lx %s 0x%lx..0x%lx: the hooks run on %d stacks of ours, %u KB each, from FlexibleMemory", (unsigned long)sp,
          g_os_mode == 1 ? "(switched on for every thread)" : in == 1 ? "near the end of the thread's stack" : "is not in the thread's stack (a fiber)",
          (unsigned long)lo, (unsigned long)hi, OS_SLOTS, (OS_SLOT - OS_GUARD) >> 10);
}
// First line of a hook, before anything that counts calls.
#define OS_HERE(...) do { \
        const uintptr_t os_sp = (uintptr_t)__builtin_frame_address(0); \
        if (!os_fits(os_sp)) { \
            OsCall os_c = { __VA_ARGS__ }; \
            if (os_short(os_sp) && os_run(&os_c, os_sp)) return os_c.rc; \
        } \
    } while (0)
static void os_boot(const char *flag)         // plugin_load, before the hooks. NULL: no file
{
    if (flag && flag[0] == '0') os_learn(0, 0, ~(uintptr_t)0);   // every pointer fits
    else if (flag && flag[0] == 'a') g_os_mode = 1;
    if (flag) STAGE("own stack: " LOG_DIR "/own_stack \"%s\"", flag);
}
