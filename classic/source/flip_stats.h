#pragma once
// Counters of flips that carry many command buffers (flip64, FLIP_MAXE in main.c): how many come, how many get a
// generated frame, how many are over the limit, and what the memory check of their lists costs. They answer from a log
// whether the limit holds in a title; wrong pictures do not show here.
// The flip hook writes (relaxed atomics), io_thread and the crash handler read. No SDK calls: tools/tests/test_flip64.py.
#include <stdint.h>
#include <stdio.h>

#define FLST_BIG 24u     // GV_MAXE: from here a flip needs the large lists
#define FLST_MID 64u     // the limit of beta 2
#define FLST_FIRST_US 10000000ull
#define FLST_GAP_MAX_US 300000000ull

typedef struct {
    volatile uint32_t last, max;            // command buffers of the latest flip / most in one flip
    volatile uint32_t mid, mid_gen;         // flips of FLST_BIG..FLST_MID, of them sent with a generated frame
    volatile uint32_t high, high_gen;       // flips above FLST_MID, the same
    volatile uint32_t refused, rc;          // large flips with our work that the driver did not take, its latest answer
    volatile uint32_t over;                 // flips above the limit in force, also counted in mid or high
    volatile uint32_t chk_n, chk_max_us;    // memory checks of large flips, the slowest
    volatile uint64_t chk_us;
} FlipStats;
static FlipStats g_flst;

static inline void flst_max(volatile uint32_t *m, uint32_t v)
{
    uint32_t o = __atomic_load_n(m, __ATOMIC_RELAXED);
    while (v > o && !__atomic_compare_exchange_n(m, &o, v, 1, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) {}
}
static inline void flst_note(uint32_t count, uint32_t limit)   // every flip as the game sent it, also those we leave alone
{
    __atomic_store_n(&g_flst.last, count, __ATOMIC_RELAXED);
    flst_max(&g_flst.max, count);
    if (count < FLST_BIG) return;
    __atomic_fetch_add(count > FLST_MID ? &g_flst.high : &g_flst.mid, 1u, __ATOMIC_RELAXED);
    if (count > limit) __atomic_fetch_add(&g_flst.over, 1u, __ATOMIC_RELAXED);
}
static inline void flst_sent(uint32_t count, int32_t rc, int generated)   // the driver's answer to the flip with our work
{
    if (count < FLST_BIG) return;
    if (rc != 0) {
        __atomic_store_n(&g_flst.rc, (uint32_t)rc, __ATOMIC_RELAXED);
        __atomic_fetch_add(&g_flst.refused, 1u, __ATOMIC_RELAXED);
    } else if (generated) __atomic_fetch_add(count > FLST_MID ? &g_flst.high_gen : &g_flst.mid_gen, 1u, __ATOMIC_RELAXED);
}
static inline void flst_check(uint64_t us)
{
    __atomic_fetch_add(&g_flst.chk_us, us, __ATOMIC_RELAXED);
    __atomic_fetch_add(&g_flst.chk_n, 1u, __ATOMIC_RELAXED);
    flst_max(&g_flst.chk_max_us, us > 0xFFFFFFFFull ? 0xFFFFFFFFu : (uint32_t)us);
}
// io_thread: 1 = b holds a line to log. The first one 10 s after the first large flip, then at growing gaps of up to 5
// minutes, only when more large flips came: a game closed from the home screen runs nothing of ours at its end.
static inline int flst_line(uint64_t now, uint32_t limit, char *b, size_t cap)
{
    static uint64_t next, gap;
    static uint32_t said;
    const uint32_t mid = __atomic_load_n(&g_flst.mid, __ATOMIC_RELAXED), high = __atomic_load_n(&g_flst.high, __ATOMIC_RELAXED);
    if (mid + high == said) return 0;
    if (!gap) { gap = FLST_FIRST_US; next = now + gap; }
    if (now < next) return 0;
    said = mid + high;
    gap = gap * 3u > FLST_GAP_MAX_US ? FLST_GAP_MAX_US : gap * 3u;
    next = now + gap;
    const uint32_t n = __atomic_load_n(&g_flst.chk_n, __ATOMIC_RELAXED);
    const uint64_t us = __atomic_load_n(&g_flst.chk_us, __ATOMIC_RELAXED);
    snprintf(b, cap, "flip64: most %u command buffers in one flip, last %u | 24-64: %u flips, %u generated | 65+: %u flips, %u generated | "
             "over the limit of %u: %u | refused %u (0x%08x) | memory check avg %u us, max %u us",
             g_flst.max, g_flst.last, mid, g_flst.mid_gen, high, g_flst.high_gen, limit, g_flst.over, g_flst.refused, g_flst.rc,
             n ? (uint32_t)(us / n) : 0u, g_flst.chk_max_us);
    return 1;
}
