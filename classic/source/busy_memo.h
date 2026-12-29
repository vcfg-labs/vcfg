// GOVBUSY3: when the canvas cannot generate on a title, the next start takes the classic 2.36 path.
// No console API here: compiled into main.c (IO thread) and, unchanged, into tools/tests/test_busy_memo.py.
//
// The budget governor's busy-skip rule (canvas_live.h, cv_gov_busy_off_n) switches generation off when even the
// cheapest tier cannot finish before the game's next flip. The first time can be a loading screen; the probe up comes
// only after 15 s of the game on time (canvas_live.h probe rule), so a second busy OFF in the same session means the
// cheapest tier failed the same way in play (console 2026-11-28 CUSA10249, auto-20261128-002820: OFF at line 697, the
// 15 s probe back to OFF 24 lines later at 30.0 flips/s, then 30 / 60 / 120 s alike). Then the IO thread writes the
// persistent fallback the CANVAS LOWMEM refusal writes (classic-<title>.auto, netpool-<title>.nopool when the pool was
// armed), once per session, only where the next start would honour it and classic can start.
#pragma once
#include <stdint.h>
#include <string.h>
#include <stdio.h>

enum { GBM_NONE = 0, GBM_WRITE = 1, GBM_SKIP = 2 };
#define GBM_WHY "CANVAS GPU BUSY"
#define GBM_OFFS 2u   // busy OFFs in one session: the first one plus a failed probe up

// GBM_SKIP names why the memo is not written (once, for the log); the reasons are the cases where the next start
// would ignore the memo or classic cannot run there:
//   neo        a PS4 Pro never boots classic from a memo (main.c plugin_load: default Pro policy, has_memo = 0)
//   bench      the bench mode has no classic choice (classic_memo_boots: !bench)
//   late60     a late60 start: its memory refusal writes the fallback itself (gbm_late_decide, BETAFIX4)
//   60fps      a 60 fps title: classic refuses it at frame 120 (safe_refuse "60FPS NATIVE")
//   no_auto    auto_canvas off: plugin_load does not read the memo (classic_memo_boots, the cv_classic_title branch)
//   no_canvas  not a canvas session (nothing to fall back from)
static inline int gbm_decide(uint32_t off_n, int done, int neo, int bench, int late60, int is60, int auto_canvas,
                             int canvas_mode, const char **skip_why)
{
    if (done || off_n < GBM_OFFS) return GBM_NONE;
    const char *w = neo > 0 ? "neo" : bench ? "bench" : late60 ? "late60" : is60 ? "60fps" : !auto_canvas ? "no_auto"
                  : !canvas_mode ? "no_canvas" : 0;
    if (skip_why) *skip_why = w;
    return w ? GBM_SKIP : GBM_WRITE;
}

// BETAFIX4 A: a late60 start (native 60 at frame 120, then 8 s at 30) refused for memory (CANVAS LOWMEM) wrote no
// fallback, so every launch ended native + scan-only (console 2026-11-27 CUSA05952: late60 failed, short 21.1 MB).
// It now writes the frame-120 fallback (classic-<title>.auto, plus netpool-<title>.nopool when the pool is armed)
// where the next start can boot classic: not on a PS4 Pro (plugin_load never boots classic from a memo there), not in
// the bench mode, only with auto_canvas, only for a memory refusal (format / resolution refusals are static and the
// late start's scope never reaches them by default). Classic 2.36 at 60 fps is inert (no refusal, no generated frame
// while g_detected_60fps) and generates when the game holds the 30 fps class, as 2.36 did.
#define GBM_LATE_WHY "LATE60 LOWMEM"
static inline int gbm_late_decide(int neo, int bench, int auto_canvas, int late60, int lowmem)
{
    return late60 && lowmem && neo <= 0 && !bench && auto_canvas;
}
// plugin_load: the pool flag (the launcher kit lists '*') arms the pool for every title. A title off the classic list with
// a classic-<title>.auto skips the pool, so the memo boots classic (owner 2026-12-22: under FG PATH AUTO the memo is
// always honoured). Until then a .nopool was needed too: a frame-120 refusal under the kit's flag writes only the memo,
// the pool was armed again and the canvas refused on every start. A listed title has the .nopool rule of np_install.
static inline int gbm_pool_yields(int memo, int cls_title)
{
    return memo && !cls_title;
}

// pool_fallback: CANVAS LOWMEM in a launch without any pool says "no pool was there", not "the title does not fit". The
// memo then carries " pool=0 ", and the first start that can have a pool (sysflex.ok says PASS) tries the canvas once more:
// plugin_load turns the 0 into a 1 on the disk before that start, so a start that is refused, crashes or is closed early
// leaves an ordinary memo and the next one is classic. The canvas set-up removes the file when it succeeds.
#define GBM_POOL0 " pool=0 "
static inline int gbm_memo_retry(const char *memo, int pool_now)
{
    const char *w = "CANVAS LOWMEM ";
    if (!memo || !pool_now || !strstr(memo, GBM_POOL0)) return 0;
    while (*w && *memo == *w) { w++; memo++; }
    return *w == 0;
}

// GOVBUSY6: the busy memo writes netpool-<title>.nopool whenever the pool is on in this session (np_on = g_np.on),
// as BETAFIX4's late60 writer does. A listed title boots classic because the .nopool stops its forced pool; an unlisted
// one boots classic from the .auto alone (gbm_pool_yields; before 2026-12-22 it needed the .nopool too, console
// 2026-11-29 CUSA16799 auto-20261129-194953 -> -200403). test_engsel feeds these files into the start model
static inline int gbm_busy_nopool(int np_on) { return np_on != 0; }

/* mark core (pure: tools/tests/test_marks.py) */
// A mark on the disk that keeps something out ("netpool-<title>.nopool", "netpool_scan.refused") was right about the plugin that wrote it: what the
// next version needs, and where it puts it, is another question. So it ends with " v=<version>" and holds for that version only; one without
// a version (all of them up to 2.37-beta22) holds no longer. A new version pays with one start of a title that still does not fit, and marks it again.
static inline int mark_holds(const char *content, const char *ver)
{
    const char *at = 0;
    if (!content || !ver || !*ver) return 0;
    for (const char *c = content; *c; c++) if (c[0] == ' ' && c[1] == 'v' && c[2] == '=') at = c + 3;
    if (!at) return 0;
    while (*ver && *at == *ver) { at++; ver++; }
    return !*ver && (!*at || *at == ' ' || *at == '\n' || *at == '\r');
}
/* end mark core */

// memo_retry: a memo written for a passing reason (the GPU was busy in one scene, no memory at one start) is no verdict
// for good; only a new plugin version cleared it. The memo carries " left=N next=N ": classic for `left` starts, then one
// start tries the canvas again. The doubled pause is on the disk before that start, so a start that fails, crashes or is
// closed early leaves classic for the next 8, 16 .. 64 starts. Format / resolution / hardware refusals are not waited out.
#define GBM_WAIT_MAX 64u
static inline unsigned gbm_wait_first(const char *memo)
{
    static const char *const k[2] = { GBM_WHY, "CANVAS LOWMEM" };
    for (int i = 0; memo && i < 2; i++) {
        size_t n = strlen(k[i]);
        if (!strncmp(memo, k[i], n) && (memo[n] == ' ' || !memo[n])) return i ? 8u : 4u;
    }
    return 0u;
}
static inline unsigned gbm_num(const char *m, const char *key, unsigned none)
{
    const char *p = strstr(m, key);
    unsigned v = 0u;
    if (!p || p[strlen(key)] < '0' || p[strlen(key)] > '9') return none;
    for (p += strlen(key); *p >= '0' && *p <= '9' && v < 1000u; p++) v = v * 10u + (unsigned)(*p - '0');
    return v;
}
enum { GBW_NONE = 0, GBW_CLASSIC = 1, GBW_TRY = 2 };
static inline int gbm_wait_step(const char *memo, unsigned *left, unsigned *next)
{
    unsigned first = gbm_wait_first(memo);
    if (!first) return GBW_NONE;
    *next = gbm_num(memo, " next=", first);
    if (*next < first) *next = first;
    if (*next > GBM_WAIT_MAX) *next = GBM_WAIT_MAX;
    *left = gbm_num(memo, " left=", *next);
    if (*left > *next) *left = *next;
    if (*left) { --*left; return GBW_CLASSIC; }
    *next = *next * 2u > GBM_WAIT_MAX ? GBM_WAIT_MAX : *next * 2u;
    *left = *next;
    return GBW_TRY;
}
// the memo line with other counters (before " fmt=", where a memo of an older build gets them)
static inline int gbm_wait_line(char *out, size_t cap, const char *memo, unsigned left, unsigned next)
{
    const char *tail = strstr(memo, " fmt="), *head = strstr(memo, " left=");
    if (!tail) return 0;
    if (!head || head > tail) head = tail;
    int n = snprintf(out, cap, "%.*s left=%u next=%u%s", (int)(head - memo), memo, left, next, tail);
    return n > 0 && (size_t)n < cap;
}

/* hdr memo core (pure: tools/tests/test_hdr_memo.py) */
// "CANVAS HDR PQ": the canvas takes no HDR10 picture, classic 2.36 does, so such a game starts classic. Frame 120 cannot tell whether a game is one:
// in the logs the switch to HDR10 comes at flip 94 to 1607, and in one game at 116 in one start and at 125 in the next (CUSA24705). So the memo
//   - goes only after HDM_SDR_FLIPS flips of a start without HDR10 (the player has turned HDR off);
//   - is written also by a canvas start that shows native frames for HDM_STOP_US because the game has turned to HDR10;
//   - comes back when HDR10 follows after all in the start that took it away.
#define HDM_SDR_FLIPS 3600u
#define HDM_STOP_US   5000000ull   // a game may pass through HDR10 while it sets its display up
enum { HDM_NONE = 0, HDM_WRITE = 1, HDM_JUDGE = 2 };
typedef struct { uint64_t stop_t; int pq, wrote, judged, gone; } HdrMemo;   // gone: the caller has taken the memo away
// pq: the game's buffers are HDR10 now; stop: the canvas runs, shows native frames because of that, and the next start would read the memo
static inline int hdm_step(HdrMemo *m, uint64_t now, uint32_t flips, int pq, int stop)
{
    if (pq) m->pq = 1;
    if (!stop) m->stop_t = 0u;
    else if (!m->stop_t) m->stop_t = now ? now : 1u;
    if (!m->wrote && ((stop && now - m->stop_t >= HDM_STOP_US) || (m->gone && pq))) { m->wrote = 1; return HDM_WRITE; }
    if (!m->judged && !m->pq && flips >= HDM_SDR_FLIPS) { m->judged = 1; return HDM_JUDGE; }
    return HDM_NONE;
}
/* end hdr memo core */

/* fast menu core (pure: tools/tests/test_fast_menu.py) */
// Frame 120 refuses a start for the first thing in its way. A menu of 60 fps is asked for before the picture (HDR10, another size than 1920x1080), so a
// game with such a menu never heard that the canvas cannot take its picture and classic 2.36 can: no classic-<title>.auto, no generated frame in any start,
// whatever it plays at. Players' logs of 2.38, CUSA13186 at 1600x900: two starts behind a menu of 60 without one, the third had a slower menu and wrote the
// memo, the two after it had FG. So a start that has been slow for five minutes and for half of its time writes the memo of frame 120 after all, and
// takes it away again if it goes on as a game of 60. Slow is what classic makes frames for (main.c tick). Five minutes, not two: classic has nothing that
// lets a true 60 go, and a film at 30 behind the menu would send one there for good.
#define FMN_LOW 600u   // windows of 0.5 s
enum { FMN_NONE = 0, FMN_WRITE = 1, FMN_UNDO = 2 };
typedef struct { int wrote; } FastMenu;   // 2: taken away, once is enough
static inline int fmn_step(FastMenu *m, uint32_t low, uint32_t all)
{
    if (!m->wrote && low >= FMN_LOW && low * 2u >= all) { m->wrote = 1; return FMN_WRITE; }
    if (m->wrote == 1 && low * 4u < all) { m->wrote = 2; return FMN_UNDO; }
    return FMN_NONE;
}
/* end fast menu core */
