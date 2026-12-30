// SUBMIT HOLD: where a game is held that has to be slower than it is (the player's FPS lock, a game faster than its pairs).
//
// lock_hold (main.c) holds the thread that flips. In a game with a thread of its own for the submits that is the wrong one: the main loop goes
// on, hands over frames until its queue is full, the submit thread is behind by all of them for good, and the memory of a frame can be taken
// back while it still reads it (CUSA04529: dead some seconds after such a hold began, with the FPS lock alone too). So the wait is made where
// the game itself waits for the display, when that is another thread than the one that flips: its next frame starts later, the submit thread
// gets it later and is never held.
//
// Switch: LOG_DIR/submit_hold "3", read once in plugin_load (main.c); "1" is the rule of pace_policy.h without this. Console 28.12.2026: in
// CUSA10249 the place was taken and given up every 3 s (even pairs 95 % instead of 99.8, 12 ms later on screen), CUSA04529 has none. How: the import slots of the game (game_imports.h) of WaitEqueue and
// WaitVblank get functions of ours behind whatever stands in them (hz_world.h, flip_events.h). The first event of the display that another
// thread than the flipping one gets after each frame is given back later. Is there no such wait, or does the game not get slower by it (the
// thread waits for the display for some other reason), the flip thread is held as ever.
// NOT covered: a main loop that watches GetFlipStatus or a clock, a wait from another module of the game.
#pragma once
/* shold core (pure: tools/tests/test_submit_hold.py compiles it on the PC, behind pace_policy.h) */
#define SH_ON    8            // frames in a row with such a wait: from here on it is the place
#define SH_OFF   4
#define SH_MAX   16
#define SH_PROOF 64u          // so many frames have to take the time that was asked for
typedef struct {
    volatile uint32_t frames;     // the game's frames, counted by the thread that flips ...
    volatile uint32_t heard;      // ... and the last one another thread woke up behind
    volatile uint32_t wakes;      // how often one did
    volatile uint64_t period;     // ticks per frame that are asked for, 0: none
    volatile uint32_t held_us;    // the last wait
    volatile int64_t move;        // the grid is to be moved by so many ticks
    uint64_t next;                // the grid: the waiting thread
    int score, on, no_use;        // the flipping thread, to the end
    uint32_t less;                // frames of a pair that had no place in the flip queue: its pace is asked for all the same
    uint32_t wakes_was, n;
    uint64_t t0, asked;
} SubmitHold;
// The thread that flips, one frame of the game. period: how long a frame is to take, 0 = as long as it likes. 1: the other thread waits, no hold here.
static inline int sh_frame(SubmitHold *h, uint64_t now, uint64_t period)
{
    const uint32_t w = __atomic_load_n(&h->wakes, __ATOMIC_ACQUIRE);
    h->score += w != h->wakes_was ? 1 : -2;
    h->score = h->score < 0 ? 0 : h->score > SH_MAX ? SH_MAX : h->score;
    h->wakes_was = w;
    h->on = !h->no_use && h->score >= (h->on ? SH_OFF : SH_ON);
    const uint64_t off = period > h->asked ? period - h->asked : h->asked - period;   // the refresh is measured, so the last digits move
    if (!h->on || !period || off > period / 64u) h->n = 0u;
    else if (!h->n++) h->t0 = now;
    else if (h->n > SH_PROOF) {
        if (now - h->t0 < (uint64_t)SH_PROOF * period / 16u * 15u) { h->no_use = 1; h->on = 0; }
        h->n = 0u;
    }
    h->asked = h->on ? period : 0ull;
    __atomic_store_n(&h->period, h->asked, __ATOMIC_RELEASE);
    __atomic_add_fetch(&h->frames, 1u, __ATOMIC_RELEASE);
    return h->on && period;
}
// Another thread has got an event of the display. When it is let go, ticks; 0: at once.
static inline uint64_t sh_wake(SubmitHold *h, uint64_t now)
{
    const uint32_t f = __atomic_load_n(&h->frames, __ATOMIC_ACQUIRE);
    uint32_t was = __atomic_load_n(&h->heard, __ATOMIC_ACQUIRE);
    if (f == was || !__atomic_compare_exchange_n(&h->heard, &was, f, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) return 0ull;   // once per frame
    __atomic_add_fetch(&h->wakes, 1u, __ATOMIC_RELEASE);
    const uint64_t p = __atomic_load_n(&h->period, __ATOMIC_ACQUIRE);
    if (!p) { h->next = 0ull; return 0ull; }
    const uint64_t due = fps_lock_due(&h->next, now, p);
    h->next += (uint64_t)__atomic_exchange_n(&h->move, 0, __ATOMIC_ACQ_REL);
    return due;
}
// What the last crash report of the game says about it (crash_facts.h, line HOLD): it stopped in the thread that flips, less than SH_STOP_US
// behind a hold of ours there. 1: held to the pace of its pairs, 2: held to the player's lock. The next start does not hold it that way
// again. A stop in that thread with no hold takes it back, one anywhere else says nothing new. Of this version only: ours may be better.
#define SH_STOP_US 2000000u
#define SH_STOP_KEY " | stopped under a hold of ours: "
static inline int sh_stop_kind(int in_flip_thread, uint64_t held_at, uint64_t now, int kind, int memo)
{
    if (!in_flip_thread) return memo;
    return held_at && now - held_at < SH_STOP_US ? (kind > memo ? kind : memo) : 0;
}
static inline int sh_stop_read(const char *t, const char *version)
{
    const char *v = strstr(t, "BUILD: version="), *k = strstr(t, SH_STOP_KEY);
    const size_t n = strlen(version);
    if (!v || !k || strncmp(v + 15, version, n) || v[15 + n] != ' ') return 0;
    const char d = k[sizeof(SH_STOP_KEY) - 1u];
    return d == '1' || d == '2' ? d - '0' : 0;
}
/* end shold core */
static volatile uint64_t g_sh_held_at;     // when the flip thread was held last, and by what (sh_stop_kind)
static volatile int g_sh_held_kind;
static volatile int g_warm_held;           // the flip thread is being held: what the proof in fgok-<T> says (main.c, WARM OFF) ...
static volatile int g_pair_late;           // ... and the pairs of the last two seconds took longer than theirs (pace_resync.h PairWatch)
static int g_sh_stop;                      // what the last crash report said: 1 it is not held to its pairs, 2 nor to the player's lock
