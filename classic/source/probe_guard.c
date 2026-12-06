// probe_guard.c - see probe_guard.h (PS4 build only; host harnesses use the inline fallback in the header).
#include "probe_guard.h"
#if VCFG_PROBE_GUARD
#include <stdint.h>
#include <stdio.h>

int32_t scePthreadGetthreadid(void);
int pthread_sigmask(int how, const void *set, void *oset);

#define PG_SLOTS 4   // threads guarded at the same time (IO thread today); a busy table runs the read unguarded
typedef struct { volatile int tid; void *jb[5]; } pg_slot_t;   // tid: 0 free, -1 reserved (not armed), > 0 armed
static pg_slot_t g_pg[PG_SLOTS];
static volatile uint32_t g_pg_hits;
static volatile uintptr_t g_pg_self_s, g_pg_self_e;   // the plugin's own module (0, 0 = unknown: that check is skipped)
#define PG_MIN_ADDR 0x10000u                          // below: NULL page (a NULL-based deref), never the race
typedef struct { uintptr_t addr, rip; int tid; volatile int ready; } pg_rec_t;
static pg_rec_t g_pg_rec[VCFG_PROBE_NREC];            // the first recovered faults, written once in the handler
static volatile uint32_t g_pg_nrec;                   // records claimed (may exceed VCFG_PROBE_NREC)

static void pg_unblock(void)
{
    uint32_t set[4] = { (1u << (10 - 1)) | (1u << (11 - 1)), 0u, 0u, 0u };   // SIGBUS, SIGSEGV (FreeBSD sigset_t)
    pthread_sigmask(2 /*SIG_UNBLOCK*/, set, NULL);
}

__attribute__((noinline)) int vcfg_probe_call(void (*fn)(void *), void *arg)
{
    int tid = (int)scePthreadGetthreadid();
    if (tid <= 0) { fn(arg); return 1; }
    for (int i = 0; i < PG_SLOTS; i++)
        if (__atomic_load_n(&g_pg[i].tid, __ATOMIC_ACQUIRE) == tid) { fn(arg); return 1; }   // nested: the outer guard
    pg_slot_t *volatile s = NULL;
    for (int i = 0; i < PG_SLOTS && !s; i++) {
        int z = 0;
        if (__atomic_compare_exchange_n(&g_pg[i].tid, &z, -1, 0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED)) s = &g_pg[i];
    }
    if (!s) { fn(arg); return 1; }
    if (__builtin_setjmp(s->jb)) {   // back from vcfg_probe_recover: fn faulted on this thread
        __atomic_store_n(&s->tid, 0, __ATOMIC_RELEASE);
        __atomic_add_fetch(&g_pg_hits, 1u, __ATOMIC_RELAXED);
        pg_unblock();
        return 0;
    }
    __atomic_store_n(&s->tid, tid, __ATOMIC_RELEASE);   // armed
    fn(arg);
    __atomic_store_n(&s->tid, 0, __ATOMIC_RELEASE);     // disarmed
    return 1;
}

// async-signal-safe: one getter syscall, atomic loads / adds, plain stores to static records, and the jump. Returns
// (no recovery: the normal crash report follows) unless this thread is guarded and the fault looks like the race.
void vcfg_probe_recover(int sig, const void *info, const void *uctx)
{
    if (sig != 10 /*SIGBUS*/ && sig != 11 /*SIGSEGV*/) return;
    int tid = (int)scePthreadGetthreadid();
    if (tid <= 0) return;
    int slot = -1;
    for (int i = 0; i < PG_SLOTS && slot < 0; i++)
        if (__atomic_load_n(&g_pg[i].tid, __ATOMIC_ACQUIRE) == tid) slot = i;
    if (slot < 0) return;
    uintptr_t addr = info ? *(const uintptr_t *)((const uint8_t *)info + 0x18) : 0;   // si_addr (as crash_sig_handler)
    if (addr < PG_MIN_ADDR) return;                                                   // NULL page / no siginfo: a bug
    uintptr_t ss = __atomic_load_n(&g_pg_self_s, __ATOMIC_RELAXED), se = __atomic_load_n(&g_pg_self_e, __ATOMIC_RELAXED);
    if (se > ss && addr >= ss && addr < se) return;                                   // the plugin's own module: a bug
    uint32_t k = __atomic_fetch_add(&g_pg_nrec, 1u, __ATOMIC_RELAXED);
    if (k < VCFG_PROBE_NREC) {
        g_pg_rec[k].addr = addr;
        g_pg_rec[k].rip = uctx ? (uintptr_t)((const uint64_t *)uctx)[28] : 0;          // uc[28] = RIP
        g_pg_rec[k].tid = tid;
        __atomic_store_n(&g_pg_rec[k].ready, 1, __ATOMIC_RELEASE);
    }
    __builtin_longjmp(g_pg[slot].jb, 1);
}

void vcfg_probe_set_self(uintptr_t s, uintptr_t e)
{
    __atomic_store_n(&g_pg_self_s, s, __ATOMIC_RELAXED);
    __atomic_store_n(&g_pg_self_e, e, __ATOMIC_RELAXED);
}

unsigned vcfg_probe_hits(void) { return __atomic_load_n(&g_pg_hits, __ATOMIC_RELAXED); }

size_t vcfg_probe_fault_fmt(char *out, size_t cap, unsigned *cursor)
{
    if (!out || !cap || !cursor) return 0;
    out[0] = 0;
    uint32_t n = __atomic_load_n(&g_pg_nrec, __ATOMIC_RELAXED);
    unsigned c = *cursor;
    if (c >= VCFG_PROBE_NREC || c >= n) return 0;
    int k = snprintf(out, cap, "probe guard: %u fault(s) recovered (first %u logged):", (unsigned)n, (unsigned)VCFG_PROBE_NREC);
    size_t o = k > 0 ? (size_t)k : 0;
    for (; c < VCFG_PROBE_NREC && c < n && o + 64u < cap; c++) {
        if (!__atomic_load_n(&g_pg_rec[c].ready, __ATOMIC_ACQUIRE)) break;   // still being written: next call
        k = snprintf(out + o, cap - o, " [addr 0x%lx rip 0x%lx tid %d]", (unsigned long)g_pg_rec[c].addr,
                     (unsigned long)g_pg_rec[c].rip, g_pg_rec[c].tid);
        if (k > 0) o += (size_t)k;
    }
    if (c == *cursor) { out[0] = 0; return 0; }
    *cursor = c;
    return o < cap ? o : cap - 1;
}
#endif
