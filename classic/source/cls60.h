// CLS60 (flag file cls60_<CUSA>, off by default): a game on the classic path that could run at 60 by itself. The pairs
// hold it at 30 on a 60 Hz output, and that looks the same as a game with a limit of 30. fg60 (main.c) asks only on the
// canvas path, so here the generation pauses for a moment and the game's own rate decides.
//
//   30 fps in pairs for 4 s, and a sign that the game can do more (below)                      a pause of two windows (1 s)
//   the pause shows 48 fps or more                                                             fg60_step: >= 53 for 5 s
//   fg60_step says so                                                                          native 60, FG off
//   anything less                                                                              pairs again, next try later
//
// The next try comes after 60 s, then after twice the time each, 8 min at most: a game with a limit of its own shows one
// pause a minute and soon hardly any. A game that left for 60 and came back begins at 60 s again.
//
// Two signs. The next frame is there well before the pair ends. Or the game has just taken its VideoOut flip rate from 30 to
// 60: UFC 3 CUSA06534 asks for 30 in its menus and for 60 in the fight, and there it waits for the pair inside its frame, so
// its time per frame reads 33 ms and tells nothing. Such a change is good for one try, at once. A try that saw 48 fps and then a slow window is not
// spent, the next one comes after the usual time. After a try that saw nothing the next change has to wait as well: a game with
// a limit of 30 may change its rate with every menu.
#ifndef CLS60_H
#define CLS60_H
#include <stdint.h>

#define C60_PAIR_LO_X10 285u
#define C60_PAIR_HI_X10 315u
#define C60_PAIR_WINS   8       // windows of 0.5 s
// Release of a flip to the next submit is wall time, so a wait for a refresh inside the frame counts too.
#define C60_CPU_US      25000u
#define C60_PAUSE_WINS  2       // the first one still holds a paced frame
#define C60_GAP_MIN     120u    // windows: 60 s
#define C60_GAP_MAX     960u    // 8 min

typedef struct { int pairs, pause, asked, seen, vain; uint32_t gap, wait; fg60_t f; } cls60_t;
enum { C60_NONE = 0, C60_PAUSE, C60_WATCH, C60_BACK, C60_LEAVE };

// Once a rate window. setup: classic FG is set up at 60 Hz and nothing else decides; fg_on: frames are generated now;
// raw10: the game's own flips of this window; cpu_us: the time from the release of a flip to the next submit;
// ask: 1 = the game's flip rate went from 30 to 60 in this window, -1 = the game asks for 30 or less, 0 = nothing new.
// PAUSE / WATCH: no generated frames. BACK: they return. LEAVE: the game runs at 60.
static int cls60_step(cls60_t *s, int setup, int fg_on, uint32_t raw10, uint32_t cpu_us, int ask)
{
    if (s->wait) s->wait--;
    if (ask < 0) s->asked = 0;
    if (ask > 0) { s->asked = 1; if (!s->vain) s->wait = 0; }   // kept while the menu is open or a scene loads
    if (!setup) {
        int was = s->pause;
        s->pairs = s->pause = s->seen = 0;
        s->f.wins = s->f.hold = 0;
        if (was) s->wait = C60_GAP_MIN;   // a pause cut short proves nothing; do not start the next one at once
        return was ? C60_BACK : C60_NONE;
    }
    if (!s->pause) {
        int pair = fg_on && raw10 >= C60_PAIR_LO_X10 && raw10 <= C60_PAIR_HI_X10 &&
                   ((cpu_us && cpu_us < C60_CPU_US) || s->asked);
        s->pairs = pair ? s->pairs + 1 : 0;
        if (s->pairs < C60_PAIR_WINS || s->wait) return C60_NONE;
        s->pairs = 0;
        s->pause = 1;
        return C60_PAUSE;
    }
    int a = fg60_step(&s->f, 1, raw10, raw10);
    if (a == FG60_HOLD) { s->seen = 1; return C60_WATCH; }
    if (a == FG60_LEAVE) { s->pause = s->asked = s->seen = s->vain = 0; s->gap = s->wait = 0; return C60_LEAVE; }
    if (a == FG60_NONE && s->pause++ < C60_PAUSE_WINS) return C60_PAUSE;
    if (s->asked) s->vain = !s->seen;
    if (!s->seen) s->asked = 0;
    s->pause = s->seen = 0;
    s->gap = !s->gap ? C60_GAP_MIN : s->gap * 2u > C60_GAP_MAX ? C60_GAP_MAX : s->gap * 2u;
    s->wait = s->gap;
    return C60_BACK;
}
#endif
