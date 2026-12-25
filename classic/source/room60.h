// ROOM60 (HFR60T, the 60 -> 120 regime): does our GPU work of a frame fit between the game's own work and the refresh
// the frame needs? No console API: main.c (monitor thread: one sample per shown pair), canvas_live.h (the governor on the
// game's thread) and tools/tests/test_room60.py compile the same functions.
//
// For a pair: pm = the previous pair's generated frame came on screen, m = this one's, e = our work seen done, g = e minus
// its GPU time: the game's own part of the frame is done. The frame is due at pm + t_nat. The game alone would have it on
// screen at v = the first refresh from the due one on with v >= g + RM_FLIP_US.
// g may lie before pm: a game that hands its frames over early (a deep flip queue) has all the room.
//   room = v - g   the time our work may take without moving the frame by a refresh
//   late           shown after the due refresh
//   ours           shown after v: without our work it would have come at least one refresh sooner
// At 120 Hz a frame that misses by 0.1 ms is shown 8.3 ms later (60 -> 40 fps at once), so the period alone tells that a
// tier is too dear but not which one fits, and a window without FG is needed to see whose load it is; the room tells both
// from the frames themselves (console 2026-12-22 CUSA01113: g = pm + 13.7 ms, room 3.0 ms, LITE 3.4 ms, 40.9 fps).
#pragma once
#include <stdint.h>

#define RM_N 64u
#define RM_FLIP_US 300u      // our work done -> the flip taken by the next refresh
#define RM_LATE (1u << 30)
#define RM_OURS (1u << 29)
#define RM_VALID (1u << 31)
#define RM_ROOM_MASK 0xFFFFFu

typedef struct { volatile uint32_t w, s[RM_N]; } rm_ring_t;               // written by the monitor thread only
typedef struct { uint32_t n, late, ours, med, low; } rm_stat_t;           // low: the third smallest room

// one shown pair; 0 = no sample (times out of order, a gap)
static inline uint32_t rm_sample(uint64_t pm, uint64_t m, uint64_t g, uint32_t vb, uint32_t t_nat)
{
    if (vb < 4000u || t_nat < vb || m <= pm || g + 100000u <= pm || m - pm > 200000u || g > m) return 0u;
    uint64_t due = pm + t_nat, v = due;
    while (v < g + RM_FLIP_US) v += vb;
    uint32_t r = (uint32_t)(v - g);
    return RM_VALID | (m > due + vb / 2u ? RM_LATE : 0u) | (m > v + vb / 2u ? RM_OURS : 0u) | (r < RM_ROOM_MASK ? r : RM_ROOM_MASK);
}

static inline void rm_push(rm_ring_t *q, uint32_t s)
{
    if (!s) return;
    uint32_t w = __atomic_load_n(&q->w, __ATOMIC_RELAXED);
    __atomic_store_n(&q->s[w % RM_N], s, __ATOMIC_RELAXED);
    __atomic_store_n(&q->w, w + 1u, __ATOMIC_RELEASE);
}

// the last n samples (n <= RM_N - 8: the writer may run ahead a little)
static inline void rm_stat(const rm_ring_t *q, uint32_t n, rm_stat_t *o)
{
    uint32_t w = __atomic_load_n(&q->w, __ATOMIC_ACQUIRE), v[RM_N], k = 0u;
    if (n > RM_N - 8u) n = RM_N - 8u;
    if (n > w) n = w;
    o->n = n; o->late = o->ours = o->med = o->low = 0u;
    for (uint32_t i = 0; i < n; ++i) {
        uint32_t s = __atomic_load_n(&q->s[(w - 1u - i) % RM_N], __ATOMIC_RELAXED), r = s & RM_ROOM_MASK, j = k++;
        if (s & RM_LATE) o->late++;
        if (s & RM_OURS) o->ours++;
        while (j && v[j - 1u] > r) { v[j] = v[j - 1u]; --j; }
        v[j] = r;
    }
    if (!n) return;
    o->med = v[n / 2u];
    o->low = v[n > 2u ? 2u : 0u];
}
