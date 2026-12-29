// vout_letgo.h: a pass of ours that never gets its turn in a game that flips with sceVideoOutSubmitFlip. Pure: compiled into main.c and,
// unchanged, into the host tests (tools/tests/test_vout_letgo.py).
//
// That flip is no packet in the GPU's ring, so the hook waits on the CPU until the pass sent in front of it is through, up to a deadline.
// Some games flip a frame when the GPU is through with it, and the list of their next frame is in the ring by then. It begins with a wait
// until its own buffer has left the screen; with two display buffers that is the buffer which this very flip replaces. Our pass lies behind that list,
// the list waits for the flip, and the flip waits in our hook for the pass. Nothing but our deadline ends that, every time, and the pass has
// drawn nothing in time: no generated frame was ever shown, and a game of 30 ran at 20 (players' logs, CUSA09665 and CUSA08600). With
// three buffers and a GPU that is behind there is no circle, but the pass stands behind a whole frame of the game, which is as good as never.
//
// So: a row of passes that all missed their deadline, with none in time between them, and the hook sends no more of them for a second. One long
// frame can begin the circle in a game where pairs are in time otherwise, and a few frames without a pass end it. When the same comes again before
// passes have been in time for 10 s, the pauses get longer step by step: a heavy scene of some seconds must not cost a game its pairs for minutes.
//
// In some games already the sending holds the hook for half a second, each time (the driver keeps a list of ours back when the game has called
// SubmitDone in front of its flip, until the GPU is idle or its patience ends): 2 to 4 fps instead of 20 to 60 in eleven games of the logs, and their own rate again
// as soon as nothing of ours is sent (CUSA00409 with the menu open, CUSA13049). Such a pass is late whatever its label says, three are a
// row, and the next try comes after a minute. When that one goes the same way there is no third in this start: the game calls things in the same order to its end.
//
// Players' logs tell the fate of 280 000 frames one by one: where pairs reach the screen no row was longer than two, where
// they never do it was 51 to thousands in every start.
//
// Never a flip by the GPU behind the pass instead: it has no deadline, and the circle then holds the game and the GPU for good.
#pragma once
#include <stdint.h>
#include <stdio.h>

#define VL_ROW 8u              // so many in a row
#define VL_SLOW_ROW 3u         // or so many that have held the game for ...
#define VL_SLOW_US 1000000u    // ... so long
#define VL_SLOW_TRIES 2u       // so many such rows, one behind the other: no more in this start
#define VL_HELD_US 250000u     // held so long by the sending alone: late, also when the pass was through then
#define VL_PAUSES 5u           // the steps of the pause: 1, 5, 20, 60, 120, 240, 240 ... s
#define VL_SLOW_STEP 3u        // where a slow row begins
#define VL_NEVER (~0ull)
#define VL_GOOD_US 10000000ull    // passes in time for so long: the next pause is a first one again

typedef struct {
    uint32_t row;              // passes in a row that came too late
    uint32_t lost_us;          // what waiting for them has cost
    uint32_t tier;             // the lightest tier among them: a lighter one gets a row of its own
    uint32_t pauses;           // pauses in a row, at most VL_PAUSES
    uint32_t slows;            // of them the slow ones, one behind the other; VL_SLOW_TRIES = that was the last try
    uint64_t until;            // nothing is sent until then; 0 = sent, VL_NEVER = not in this start any more
    uint64_t good;             // since when passes have been in time; 0 = none has been since the last pause
    int slow;                  // the pause of now came from the time they took (VL_SLOW_US), not from their number
    int dark;                  // a long pause, and no pass has been in time since: the words of the menu stay while it tries again
} VoLetgo;

static inline int vl_paused(const VoLetgo *s) { return s->until != 0ull; }
static inline int vl_ended(const VoLetgo *s) { return s->slows >= VL_SLOW_TRIES; }
// Another setting, another way of flipping: what was found is asked again. Not the slow rows: they are counted for the whole start.
static inline void vl_forget(VoLetgo *s)
{
    const uint32_t slows = s->slows;
    *s = (VoLetgo){ 0 };
    s->slows = slows;
}
// A pass went out. us: how long the hook was held for it, the sending included. counts = 0: too late, but it says nothing (a loading
// screen). 1 = the pause begins now.
static inline int vl_waited(VoLetgo *s, uint64_t now, uint32_t us, int in_time, int counts, uint32_t tier)
{
    if (in_time) {
        s->row = s->lost_us = s->tier = 0u;
        s->dark = 0;
        if (!s->good) s->good = now ? now : 1ull;
        return 0;
    }
    if (!counts || s->until) return 0;
    if (tier > s->tier) { s->row = s->lost_us = 0u; s->tier = tier; }
    s->row++;
    s->lost_us += us < 0xFFFFFFFFu - s->lost_us ? us : 0xFFFFFFFFu - s->lost_us;
    s->slow = s->row >= VL_SLOW_ROW && s->lost_us >= VL_SLOW_US;
    if (s->row < VL_ROW && !s->slow) return 0;
    if (s->good && now - s->good >= VL_GOOD_US) s->pauses = s->slows = 0u;
    static const uint8_t pause_s[VL_PAUSES + 1u] = { 1, 5, 20, 60, 120, 240 };
    if (s->slow && s->pauses < VL_SLOW_STEP) s->pauses = VL_SLOW_STEP;
    s->slows = s->slow ? s->slows + 1u : 0u;
    s->until = vl_ended(s) ? VL_NEVER : now + 1000000ull * pause_s[s->pauses];
    s->dark = s->pauses != 0u;
    if (s->pauses < VL_PAUSES) s->pauses++;
    s->row = s->lost_us = s->tier = 0u;
    s->good = 0ull;
    return 1;
}
// How long the pause that has just begun lasts, for the log.
static inline const char *vl_how(const VoLetgo *s, uint64_t now, char *b, size_t n)
{
    if (vl_ended(s)) snprintf(b, n, "in this start");
    else snprintf(b, n, "for %u s", (unsigned)((s->until - now) / 1000000ull));
    return b;
}
// Once a flip. 1 = the pause is over: sent again from this frame on.
static inline int vl_over(VoLetgo *s, uint64_t now)
{
    if (vl_ended(s) && !s->until) {   // forgotten in between: still no third try
        s->until = VL_NEVER;
        s->slow = s->dark = 1;
    }
    if (!s->until || now < s->until) return 0;
    s->until = 0ull;
    return 1;
}
