// FROM60 (flag file LOG_DIR/from60, off without it), 60 Hz output: a game that frame 120 took for a native 60, by its menu or its logo, and that plays
// at 40 to 47 fps. The rate class had a hole there: over 48 a game of 60, under 40 a game of 30, between them nothing, so no late start and no way
// back from native 60 (fg60) for as long as it played like that. Players' records of 2.38, base console, 1080p: 5.5 hours between 35 and 48 fps in
// starts refused as native 60 or left by fg60, some of them there for most of their time (CUSA34386, CUSA16746, CUSA33387, CUSA00265).
//
//  - 48 is the one line: under it the pairs of 30 + 30 show a quarter more frames than the game alone. A game is under it when it has been so for the
//    8 s of the late start: the smoothed rate under 48 and no window at 53 and more, which is the rate at which fg60 calls it a 60.
//  - The pairs hold a game at 30, and nothing tells that it could make 60 again: a heavy scene of 8 s kept a true 60 at 30 + 30 to the end of the start.
//    With a line at 48 that would happen to more of them (the recorded frame rates of 45 such starts: 2000 s of 60 fps held at 30 with the line at 40,
//    3758 with 48). So the pairs of a start that was a native 60 once pause for a second, as cls60.h does it for the classic engine: after 4 s, a
//    minute later, then after twice the time each, 8 minutes at most, 2 for a game that has shown more than 33 fps, no limiter. One that makes 53 is
//    let go by the rules there are (the same frame rates: 1356 s, and 3400 s with pairs under 48 instead of 2916).
#ifndef FROM60_H
#define FROM60_H
#include <stdint.h>

#define FR60_LINE_X10 480u
#define FR60_FREE_X10 330u

// One rate window of 0.5 s: the row of windows under the line, 0 when this one breaks it (60, a loading that stands or spins).
static inline int fr60_win(int wins, uint32_t smooth10, uint32_t raw10)
{
    return smooth10 >= 120u && smooth10 < FR60_LINE_X10 && raw10 >= 120u && raw10 < FG60_KEEP_X10 ? wins + 1 : 0;
}
#endif
