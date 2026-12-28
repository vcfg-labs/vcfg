#!/usr/bin/env python3
"""The game's own frame never goes into a full flip queue, and the wait for a place never holds the memory valve (main.c flip_room,
flip_place).

VideoOut takes 6 flips and refuses the next one. A pair of x4 is sent with two places free; when the display stood still behind its first
two flips, the third gave up after 30 ms and the game's own flip went into the full queue: lost, and the game waited for it.
1. The real hooks on the virtual console (cadence_rig.py, its queue refuses the 7th flip): the display stands still for 200 ms or 1.5 s
   in a pair, or changes from 120 to 60 Hz there, x2 / x3 / x4, both kinds of flip. Every frame of the game is shown, none is refused,
   the pace of the pairs is back behind it, and the submit section is never held for longer than the valve waits (80 ms).
2. The memory valve comes while a flip waits for its place: it gets the memory at once, the rest of the pair shows no buffer of ours,
   whether it has to wait for a place or not.
   The console's menu, another television, a display that never moves again: with generation on the game's thread stays 10 s at most, once, then
   VideoOut's own refusal goes to it at once. Its frame is shown once when it sends it again, pairs go on by themselves. Off: no wait at all.
   A display that moves is none of these: behind a short stop the queue stays full for minutes (the pairs come as fast as they are shown), every
   pair waits a little, and after 20 s the waits together were 10 s: a frame without its pair, and "stood still" in the log.
3. VideoOut's own flips at x4: the hook waits for the finished canvas frame, so the places come first; the canvas waited for its
   buffers in that time, and with 14 ms of canvas work every second pair or all of them were one real frame alone.
"""
import pathlib
import random
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cadence_rig as rig   # noqa: E402

SRC = rig.ROOT / "classic" / "source"
VALVE = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define SP_FIFO 6u
#define lg(...) (void)snprintf(line, sizeof(line), __VA_ARGS__)
#define STAGE(...) ((void)0)
typedef struct { uint64_t count; int32_t flipPendingNum; } VoFlipStatus;
static int g_submit_free;
static char line[256];
static volatile int g_fg_submitting, g_mem_hibernating;
static int taken_back;
static int spare_enter(void) { return !taken_back; }
static void spare_left(void) {}
static int32_t g_handle = 1;
static int g_mid_last, g_hib_sub_vain, g_gpu_state = 1;
static uint32_t g_flips = 500, g_vo_submit_flips, g_hibernated_at_flip, g_hibernated_releases_base, g_dbg_releases, g_gpu_drain_waits;
static void *g_work = &g_work;
static uint32_t done = 7; static volatile uint32_t *g_done = &done, *g_lt_done; static uint32_t g_last_seq = 7, g_lt_last_seq; static int g_hib_gpu_vain;
static uint64_t now, beat, moves_at = ~0ull, valve_at = ~0ull, valve_us; static int pend = 6, taken, rc, valve_ok = -1, in_valve;
static int valve_hibernate_and_drain_gpu(void);
static void sceKernelUsleep(uint32_t us)      /* the game's other thread runs while this one sleeps */
{
    now += us + 20;
    if (now < valve_at || in_valve) return;
    in_valve = 1; valve_at = ~0ull;
    uint64_t t = now;
    valve_ok = valve_hibernate_and_drain_gpu(); valve_us = now - t;
    in_valve = 0;
}
static int32_t read_flip_status(int32_t h, VoFlipStatus *s) 
{
    (void)h;
    s->count = beat ? now / beat : now >= moves_at;           /* beat: a flip is shown every so often, and the next frame has its place soon */
    s->flipPendingNum = now >= moves_at ? 5 : beat ? (now % beat < 400 && !taken ? 5 : 6) : pend;
    return rc;
}
static void pyr_cache_invalidate(void) {}
static int dcb_mem_ok(uintptr_t a, size_t n) { return a && n; }
@FNS@
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: %s (%llu us)\n", __LINE__, #c, (unsigned long long)now); return 1; } } while (0)
int main(void)
{
    CHECK(fg_submit_try_enter(1, 0) && g_fg_submitting == 1);
    pend = 5; CHECK(flip_place(1, 1) && flip_place(1, 0) && now == 0);                     /* there is a place */
    pend = 6; moves_at = 8000; CHECK(flip_place(1, 1) && now >= 8000 && now < 8300);
    pend = 6; moves_at = now + 8000; taken_back = 1; { const int was = g_fg_submitting; CHECK(!flip_place(1, 1) && g_fg_submitting == was); } taken_back = 0;   /* spare.h: the title took the picture back in the wait */
    moves_at = ~0ull; now = 0; CHECK(!flip_place(1, 1) && now >= 30000 && now < 34000);              /* a generated frame is dropped */
    moves_at = now + 200000; CHECK(flip_place(1, 0) && now >= moves_at && now < moves_at + 300);     /* the game's own waits */
    CHECK(strstr(line, "the flip queue was full for 18") );               /* in sleeps: 200 us are 220 here */
    moves_at = ~0ull; rc = -1; uint64_t t = now; CHECK(flip_place(1, 0) && now == t); rc = 0;        /* VideoOut does not say */
    CHECK(flip_place(2, 0) && flip_room(2, 0) && now == t);                                          /* another display: not our frames */
    g_place_n = 0; t = now; CHECK(!flip_place(1, 0) && now - t > 9000000 && now - t < 11000000);     /* it does not move: ten seconds, once */
    CHECK(strstr(line, "about 10 s")); t = now; CHECK(!pair_room(1) && !flip_place(1, 0) && now == t);
    moves_at = now; CHECK(pair_room(1) && now == t); moves_at = now + 3000000; CHECK(flip_place(1, 0) && now >= moves_at);   /* it moves: as before */
    moves_at = ~0ull; g_place_n = 0;
    /* 60 Hz, the queue full at every pair for five minutes: each waits for its refresh, none is refused; then it stands still: ten seconds */
    line[0] = 0;
    for (beat = 16683, t = now; now - t < 300000000; now += 1500) CHECK(pair_room(1) && flip_place(1, 1) && flip_place(1, 0));
    CHECK(!line[0]);
    taken = 1; moves_at = now + 20000000; CHECK(flip_place(1, 0) && now >= moves_at); taken = 0; moves_at = ~0ull;   /* another thread of the game is faster */
    beat = 0; t = now;
    CHECK(!pair_room(1) && now - t > 9000000 && now - t < 11000000); g_place_n = 0;
    CHECK(g_fg_submitting == 1);
    /* the valve comes 5 ms into the wait of a generated frame, of the game's own: not held up, and told apart */
    for (int gen = 0; gen < 2; gen++) {
        g_mem_hibernating = 0; valve_ok = -1; valve_at = now + 5000; moves_at = now + 20000;
        CHECK(!flip_place(1, gen));
        CHECK(!flip_place(1, 1) && !flip_place(1, 0));                                               /* the next flips of the pair find a place at once */
        CHECK(valve_ok == 1 && valve_us < 1000 && g_mem_hibernating && now >= moves_at && g_fg_submitting == 1 && !g_hib_sub_vain);
    }
    fg_submit_leave();
    CHECK(g_fg_submitting == 0);
    return 0;
}
"""


class TestFlipRoom(unittest.TestCase):
    def test_a_display_that_stands_still_in_a_pair(self) -> None:
        exe, rnd = rig.build(), random.Random(7)
        for vout in (0, 1):
            for mult, fps in ((2, 51.5), (3, 39.96), (4, 29.97)):
                tr = [(1e3 * max(.1, rnd.gauss(.5, .1)), 1e3 * rnd.gauss(12.0, .4)) for _ in range(700)]
                base = dict(mult=mult, nmid=3, c1=6870, c2=9000, c3=11100, w1=900, w2=3000, w3=5600, vout=vout, early=vout, inflight=1 + vout)
                for what in (dict(still_us=200000), dict(still_us=200000, still_off=6000), dict(still_us=200000, still_off=14000),
                             dict(still_us=1500000, still_off=3000), None):
                    kw = dict(still_at=300, **what) if what else dict(hz2_at=300)
                    name = f"x{mult}, vout {vout}, {kw}"
                    try:
                        r = rig.run(exe, 120, tr, **base, **kw)
                    except subprocess.CalledProcessError as e:
                        self.fail(f"{name}: {e.stdout.strip()[-60:]}")
                    self.assertEqual((r.end["lost"], len({f for f, kind, _, _ in r.shown if kind == 0 and f < 690})), (0, 690), name)
                    self.assertLess(r.end["section_us"], 40000, name)
                    if what:
                        self.assertAlmostEqual(rig.metrics(r, 330, 690)["fps"], fps, delta=0.5, msg=name)

    def run_pause(self, exe, vout, mult, still, off, ahead, **kw):
        rnd = random.Random(7)
        tr = [(1e3 * max(.1, rnd.gauss(.5, .1)), 1e3 * rnd.gauss(12.0, .4)) for _ in range(300)]
        r = rig.run(exe, 120, tr, **{**dict(mult=mult, nmid=3, c1=6870, c2=9000, c3=11100, w1=900, w2=3000, w3=5600, vout=vout, early=vout,
                                            inflight=2 if vout else ahead, nbuf=4 if ahead > 2 and not vout else 3, still_at=150, still_us=still, still_off=off), **kw})
        e, what = r.end, f"x{mult}, vout {vout}, still for {still / 1e6} s from {off} us, {ahead} ahead, {kw}: {r.end}"
        # told that all is well and not shown; work sent twice; flips of a refused frame; the canvas at fault; a second pair; shown twice; shown without its work
        self.assertEqual([e[k] for k in ("lost", "twice", "orphan", "fault", "again", "dup", "blank")], [0] * 7, what)
        self.assertLess(e["hook_us"], 10500000, what)
        return r, what

    def test_a_long_pause_of_the_display(self) -> None:
        exe, refused, held = rig.build(), 0, 0
        for vout in (0, 1):
            for mult, fps in ((2, 51.5), (3, 39.96), (4, 29.97)):
                for still in (2e6, 8e6, 12e6, 40e6, 1e9):
                    for off, ahead in ((3000, 1), (14000, 3)):
                        r, what = self.run_pause(exe, vout, mult, still, off, ahead, **({"tries": 20} if still == 1e9 else {}))
                        if still == 1e9:
                            continue                     # it never moves again: the game was not held and not lied to
                        self.assertEqual((r.end["given"], len({f for f, k, _, _ in r.shown if k == 0}), r.shown[-1][:2]), (0, 300, (299, 0)), what)
                        self.assertGreater(rig.metrics(r, 200, 290)["fps"], fps - 0.6, what)
                        refused += r.end["over"] > 0
                        held = max(held, r.end["hook_us"])
        self.assertGreater(refused, 6)                   # the cases are what they say
        self.assertGreater(held, 9000000)
        # the game gives the refused frame up and draws the next one into the same buffer and list memory, with the same flip argument: that is no frame sent again
        for off, ahead in ((3000, 1), (14000, 3)):
            r, what = self.run_pause(exe, 0, 4, 12e6, off, ahead, tries=2)
            self.assertGreater(r.end["given"], 0, what)
            self.assertEqual(r.shown[-1][:2], (299, 0), what)
        # VideoOut's own flips, 5 and 6 buffers of the game: one flip gets through, so the pair is sent and its second flip refused
        refused = 0
        for mult, nbuf in ((2, 5), (2, 6), (3, 5)):
            for off, gap in ((1000, 60000), (5000, 150000), (9000, 400000)):
                r, what = self.run_pause(exe, 1, mult, 16e6, off, 1, nmid=4, nbuf=nbuf, inflight=4, still_gap=gap, c1=4000, c2=5000, w2=2000)
                refused += r.end["over"] > 0
        self.assertGreater(refused, 4)

    def test_a_queue_that_stays_full(self) -> None:
        """A game faster than its pairs, buffers enough, five minutes behind a short stop: no refusal, no frame without its pair."""
        exe = rig.build()
        for hz, vout, still, gpu, c1 in ((100, 1, 120000, 12.0, 5000), (100, 1, 300000, 3.0, 3000), (120, 1, 120000, 8.0, 3000), (100, 0, 300000, 8.0, 3000),
                                         (60, 0, 300000, 3.0, 3000), (60, 0, 1000000, 8.0, 3000), (60, 1, 300000, 8.0, 3000)):
            n, rnd = 150 * hz, random.Random(5)
            tr = [(1e3 * max(.1, rnd.gauss(.5, .1)), 1e3 * rnd.gauss(gpu, .3)) for _ in range(n)]
            r = rig.run(exe, hz, tr, mult=2, nmid=3, c1=c1, w1=900, vout=vout, early=vout, nbuf=6, inflight=5, still_at=100, still_us=still)
            paired, what = {f for f, k, _, _ in r.shown if k}, f"{hz} Hz, vout {vout}, still {still}, game {gpu}: {r.end}"
            self.assertEqual((r.end["qpeak"], r.end["over"], r.end["given"], r.end["lost"]), (6, 0, 0, 0), what)
            self.assertEqual([f for f in range(150, n - 10) if f not in paired], [], what)

    def test_generation_goes_off_in_play(self) -> None:
        """The game's first flips alone come while the queue is still full of the last pairs: for 0.1 s they wait, 30 ms at most, and are not refused."""
        exe = rig.build()
        for vout, ahead in ((0, 1), (0, 3), (1, 2)):
            for mult in (2, 3, 4):
                for gpu in (4.0, 12.0):
                    for at in (100, 107, 114):
                        rnd = random.Random(at)
                        tr = [(1e3 * max(.1, rnd.gauss(.5, .1)), 1e3 * rnd.gauss(gpu, .4)) for _ in range(150)]
                        kw = dict(mult=mult, nmid=3, c1=5150, c2=7600, c3=9430, w1=900, w2=3000, w3=5600, vout=vout, early=vout, inflight=ahead, nbuf=4, fg_until=at)
                        e = rig.run(exe, 120, tr, **kw).end
                        self.assertEqual((e["over"], e["lost"], e["given"]), (0, 0, 0), f"{kw}: {e}")
        for vout in (0, 1):     # off, and the display stands still from there on: 30 ms at a time, and only for 0.1 s
            r, what = self.run_pause(exe, vout, 4, 12e6, 1000, 3, fg_until=150, tries=100000)
            self.assertLess(r.end["hook_us"], 45000, what)

    def test_generation_off_nothing_waits(self) -> None:
        exe = rig.build()
        for vout in (0, 1):
            for still in (2e6, 12e6):
                r, what = self.run_pause(exe, vout, 4, still, 1000, 1, fg=0, nbuf=9, inflight=9, limit_us=17500)      # enough buffers to fill the queue by itself
                self.assertLess(r.end["hook_us"], 17500, what)       # VideoOut's own flips: the player's FPS lock, 60
                self.assertGreater(r.end["over"], 50, what)

    def test_x4_on_videoouts_own_flips(self) -> None:
        exe = rig.build()
        for gpu, c3, w3 in ((8.0, 14000, 8000), (14.0, 14000, 8000), (18.0, 14000, 8000), (20.0, 11100, 5600)):
            rnd = random.Random(7)
            tr = [(1e3 * max(.1, rnd.gauss(.5, .1)), 1e3 * rnd.gauss(gpu, .6)) for _ in range(700)]
            r = rig.run(exe, 120, tr, mult=4, nmid=3, c1=6870, c2=9000, c3=c3, w1=900, w2=3000, w3=w3, vout=1, early=1, inflight=1)
            m = rig.metrics(r, 200, 690)
            self.assertEqual(r.end["miss"], 0, f"game {gpu} ms, canvas {c3} us: {m} {r.end}")
            self.assertGreater(m["pics"], 118.0)

    def test_the_memory_valve_and_the_wait(self) -> None:
        m, d = (SRC / "main.c").read_text(encoding="utf-8"), (SRC / "debug_hooks.h").read_text(encoding="utf-8")
        fns = "\n".join([rig.func(m, "static int __attribute__((unused)) fg_submit_try_enter("),
                         rig.func(m, "static void __attribute__((unused)) fg_submit_leave(void)"),
                         rig.between(m, "#define PLACE_SLEEPS", "// vout: VideoOut's own flips."),
                         rig.between(d, "static int fg_gpu_done(void)", "// The history buffer is read and written by every classic FG frame")])
        with tempfile.TemporaryDirectory() as td:
            c, exe = pathlib.Path(td) / "valve.c", pathlib.Path(td) / "valve.exe"
            c.write_text(VALVE.replace("@FNS@", fns), encoding="utf-8")
            subprocess.run(["clang", "-O1", "-Wall", "-Werror", "-Wno-unknown-warning-option", "-Wno-unused-but-set-global", "-Wno-unused-function", "-D_CRT_SECURE_NO_WARNINGS", str(c), "-o", str(exe)], check=True)
            p = subprocess.run([str(exe)], capture_output=True, text=True, timeout=20)      # a wait without an end
            self.assertEqual(p.returncode, 0, p.stdout)

    def test_every_flip_of_the_hooks_goes_through_it(self) -> None:
        m = (SRC / "main.c").read_text(encoding="utf-8")
        for name in ("static int32_t vo_submit_flip_raw(int32_t handle, int32_t index", "static int32_t gnm_submit_and_flip_raw(int has_wl"):
            self.assertEqual(re.findall(r"flip_room\([^;]*;", rig.func(m, name)), ["flip_room(%shandle, 1);" % ("(int32_t)" if "gnm" in name else "")])
        gnm = m[m.index("static int32_t flip_inner_ex(int has_wl"):m.index("int32_t sceVideoOutSubmitFlip_hook(")]
        vo = m[m.index("int32_t sceVideoOutSubmitFlip_hook("):]
        for hook, own in ((gnm, "show_idx = index;"), (vo, "show_idx = u_idx;")):
            self.assertRegex(hook, r"!pair_room\((\(int32_t\))?handle\)\) \|\| !fg_submit_try_enter\(can_fg8, hib_skip\)")      # outside the section
            self.assertEqual(len(re.findall(r"flip_place\((?:\(int32_t\))?handle, 1\)", hook)), 2)
            self.assertIn("if (%s != 0) %sthird_flip = fourth_flip = mid_again = 0;" % (("rc", "second_flip = ") if hook is gnm else ("vr1", "")), hook)
            self.assertEqual("vr1 = vr2;" in hook, hook is vo)      # on VideoOut's own flips the result is that of the game's flip
            self.assertIn(own, hook[hook.index("flip_place(", hook.index("if (fourth_flip && flip_place(") + 40):][:200])


if __name__ == "__main__":
    unittest.main()
