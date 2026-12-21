// Shared per-thread own-allocation guard (single definition for main.c, debug_hooks.h, and host tests).
#ifndef VCFG_OWN_ALLOC_DEFINED
#define VCFG_OWN_ALLOC_DEFINED 1
static volatile int g_own_alloc;            // total active own-alloc depth (diag/logs); ownership checks are per-TID
static volatile int g_own_alloc_ovf;        // overflow fallback when > OWN_ALLOC_SLOTS threads allocate concurrently
static volatile int g_own_alloc_ovf_logged; // once-latched overflow diagnostic guard
#define OWN_ALLOC_SLOTS 16
static volatile int g_own_alloc_tid[OWN_ALLOC_SLOTS];
static volatile int g_own_alloc_cnt[OWN_ALLOC_SLOTS];
#ifndef OWN_ALLOC_ON_OVERFLOW
#define OWN_ALLOC_ON_OVERFLOW() ((void)0)
#endif
static inline void own_alloc_inc(void)
{
    int tid = scePthreadGetthreadid();
    if (tid <= 0) tid = 1;
    __atomic_add_fetch(&g_own_alloc, 1, __ATOMIC_ACQ_REL);
    for (int i = 0; i < OWN_ALLOC_SLOTS; i++) {
        if (__atomic_load_n(&g_own_alloc_tid[i], __ATOMIC_ACQUIRE) == tid) {
            __atomic_add_fetch(&g_own_alloc_cnt[i], 1, __ATOMIC_ACQ_REL);
            return;
        }
    }
    for (int i = 0; i < OWN_ALLOC_SLOTS; i++) {
        int exp = 0;
        if (__atomic_compare_exchange_n(&g_own_alloc_tid[i], &exp, tid, 0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED)) {
            __atomic_store_n(&g_own_alloc_cnt[i], 1, __ATOMIC_RELEASE);
            return;
        }
    }
    if (__atomic_fetch_add(&g_own_alloc_ovf, 1, __ATOMIC_ACQ_REL) == 0) {
        if (__atomic_exchange_n(&g_own_alloc_ovf_logged, 1, __ATOMIC_ACQ_REL) == 0)
            OWN_ALLOC_ON_OVERFLOW();
    }
}
static inline void own_alloc_dec(void)
{
    int tid = scePthreadGetthreadid();
    if (tid <= 0) tid = 1;
    int found = 0;
    for (int i = 0; i < OWN_ALLOC_SLOTS; i++) {
        if (__atomic_load_n(&g_own_alloc_tid[i], __ATOMIC_ACQUIRE) == tid) {
            found = 1;
            if (__atomic_sub_fetch(&g_own_alloc_cnt[i], 1, __ATOMIC_ACQ_REL) <= 0) {
                __atomic_store_n(&g_own_alloc_cnt[i], 0, __ATOMIC_RELAXED);
                __atomic_store_n(&g_own_alloc_tid[i], 0, __ATOMIC_RELEASE);
            }
            break;
        }
    }
    if (!found && __atomic_load_n(&g_own_alloc_ovf, __ATOMIC_ACQUIRE) > 0)
        __atomic_sub_fetch(&g_own_alloc_ovf, 1, __ATOMIC_ACQ_REL);
    __atomic_sub_fetch(&g_own_alloc, 1, __ATOMIC_ACQ_REL);
}
static inline int own_alloc_now(void)
{
    int tid = scePthreadGetthreadid();
    if (tid <= 0) tid = 1;
    for (int i = 0; i < OWN_ALLOC_SLOTS; i++) {
        if (__atomic_load_n(&g_own_alloc_tid[i], __ATOMIC_ACQUIRE) == tid &&
            __atomic_load_n(&g_own_alloc_cnt[i], __ATOMIC_RELAXED) > 0)
            return 1;
    }
    return __atomic_load_n(&g_own_alloc_ovf, __ATOMIC_ACQUIRE) > 0;
}
#endif
