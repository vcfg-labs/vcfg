// QUEUE DRAIN: one flip out of a queue that has stayed too long.
// A 60 fps game that keeps its own beat and is late once catches up afterwards: the display held one picture longer, the
// game sent as many as ever, so the queue is one flip longer from then on, and every picture 8 to 16 ms older. A change of
// the multiplier can leave one behind too. So the monitor counts, 2 ms before every refresh, the flips the GPU has finished.
// Two or more before every one of them for 2 s: one is never needed, and one real frame goes without its generated one (the
// canvas has no picture before the next frame then and copies that one: two generated pictures in all).
// Only for a game seen before with a short queue and not held: one that is faster than its pairs is held with a short queue
// too and fills a drained one at once. Frames of another kind of pair in between do not change what was seen before.
// No libc and no main.c state here: tools/tests/cadence_rig.py runs the same code.
#pragma once
#include <stdint.h>
#define QD_MARGIN_US 2000u   // a flip finished later than this before its refresh does not count as spare
#define QD_WIN_MIN 240u      // refreshes, 2 s at 120 Hz
#define QD_WIN_MAX 7680u     // 64 s
#define QD_RUN 16u           // this many refreshes in a row with a spare flip: not the short queue of a game with its own beat
#define QD_HELD_US 1000u     // waits this long per pair, on average: held, by the queue or by the pacer's timer
#define QD_NONE 0xffffffffu
typedef struct {
    // monitor thread
    uint64_t vb;             // the refresh the looks below come after
    uint32_t last;           // finished flips at the last look early enough before the next one, QD_NONE: no such look
    uint32_t n, low;         // refreshes in a row with a spare flip, the fewest finished flips before one of them
    uint32_t seen, drops, off_seen;   // the window they belong to; `dropped` and `off` as last seen
    uint32_t age;            // refreshes since the last drop
    uint32_t since;          // refreshes since the last frame of another kind of pair
    uint32_t calm;           // refreshes without such a run, less those in which the game was held: from QD_WIN_MIN on a long queue is worth a drop
    // written by the monitor, read by the hook
    uint32_t full;           // the window that is full of spare flips, + 1; with it:
    uint32_t full_low, full_from;   // its `low`, its first refresh counted from the last drop
    uint32_t dry;            // refreshes soon after a drop that found no finished flip
    // flip hook
    uint32_t win, need;      // number of the window, its length
    uint32_t off;            // frames of another kind of pair: nothing counts
    uint32_t dropped;        // drops so far, and at the last one:
    uint32_t low0, dry0;
    uint32_t held_us, wait_us;   // how long a pair is held on average; this one so far
} QDrain;

// Every look of the monitor: the last refresh and its time, the flips finished and not shown.
static inline void qd_look(QDrain *d, uint64_t vb, uint64_t vb_us, uint64_t now_us, uint32_t per_us, uint32_t ready)
{
    uint32_t win = __atomic_load_n(&d->win, __ATOMIC_ACQUIRE), need = __atomic_load_n(&d->need, __ATOMIC_RELAXED);
    uint32_t drops = __atomic_load_n(&d->dropped, __ATOMIC_RELAXED);
    if (win != d->seen) { d->seen = win; d->n = 0u; }
    uint32_t off = __atomic_load_n(&d->off, __ATOMIC_RELAXED);
    if (off != d->off_seen) { d->off_seen = off; d->n = d->since = 0u; }
    if (drops != d->drops) { d->drops = drops; d->age = 0u; }
    if (vb != d->vb) {
        if (d->age < QD_NONE) d->age++;
        if (vb == d->vb + 1u && d->last != QD_NONE) {
            if (!d->last && drops && d->age < QD_WIN_MIN) __atomic_store_n(&d->dry, d->dry + 1u, __ATOMIC_RELAXED);
            if (d->last < 2u) d->n = 0u;
            else if (!d->n++ || d->last < d->low) d->low = d->last;
        } else d->n = 0u;    // a refresh nobody looked at
        d->vb = vb;
        d->last = QD_NONE;
        if (d->since < QD_RUN) d->since++;       // what it knew before them still holds
        else if (d->n < QD_RUN) {
            if (__atomic_load_n(&d->held_us, __ATOMIC_RELAXED) >= QD_HELD_US) d->calm -= d->calm > 0u;
            else d->calm += d->calm < 2u * QD_WIN_MIN;
        }
        if (d->calm >= QD_WIN_MIN && d->n >= (need ? need : QD_WIN_MIN) && d->full != win + 1u) {
            __atomic_store_n(&d->full_low, d->low, __ATOMIC_RELAXED);
            __atomic_store_n(&d->full_from, d->age - (d->n < d->age ? d->n : d->age), __ATOMIC_RELAXED);
            __atomic_store_n(&d->full, win + 1u, __ATOMIC_RELEASE);
        }
    }
    if (now_us < vb_us + per_us - QD_MARGIN_US) d->last = ready;
}
// A new window.
static inline void qd_restart(QDrain *d) { __atomic_store_n(&d->win, d->win + 1u, __ATOMIC_RELEASE); }
// No pair, or not the kind this is for: a short queue in that time says nothing either.
static inline void qd_off(QDrain *d) { __atomic_store_n(&d->off, d->off + 1u, __ATOMIC_RELAXED); qd_restart(d); }
// Every pair, once it has its place in the queue: how long it waited for it. The pacer's timer adds its own wait to wait_us.
static inline void qd_pair(QDrain *d, uint32_t us)
{
    __atomic_store_n(&d->held_us, (d->held_us * 15u + (d->wait_us < 20000u ? d->wait_us : 20000u)) / 16u, __ATOMIC_RELAXED);
    d->wait_us = us;
}
// Before a pair: 1 = send this frame without its generated one. The drop before was one too many when the queue ran dry
// after it, and for nothing when the queue was as long again at once: the next one takes twice as long, otherwise half as long, 2 s at least.
static inline int qd_drop(QDrain *d)
{
    if (__atomic_load_n(&d->full, __ATOMIC_ACQUIRE) != d->win + 1u) return 0;
    uint32_t dry = __atomic_load_n(&d->dry, __ATOMIC_RELAXED), low = __atomic_load_n(&d->full_low, __ATOMIC_RELAXED);
    uint32_t need = d->need ? d->need : QD_WIN_MIN;
    if (d->dropped) {
        int again = low >= d->low0 && __atomic_load_n(&d->full_from, __ATOMIC_RELAXED) < QD_WIN_MIN;
        need = dry != d->dry0 || again ? need * 2u : need / 2u;
    }
    need = need < QD_WIN_MIN ? QD_WIN_MIN : need > QD_WIN_MAX ? QD_WIN_MAX : need;
    __atomic_store_n(&d->need, need, __ATOMIC_RELAXED);
    d->low0 = low;
    d->dry0 = dry;
    __atomic_store_n(&d->dropped, d->dropped + 1u, __ATOMIC_RELAXED);
    qd_restart(d);
    return 1;
}
