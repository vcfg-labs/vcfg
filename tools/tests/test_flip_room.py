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
   The console's menu or another television for 12 or 40 s: the game's frame waits, is shown, and pairs go on; the last picture is a real one.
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
#define lg(...) (void)snprintf(said, sizeof(said), __VA_ARGS__)
#define STAGE(...) ((void)0)
typedef struct { int32_t flipPendingNum; } VoFlipStatus;
static char said[256];
static volatile int g_fg_submitting, g_mem_hibernating;
static int32_t g_handle = 1;
static int g_hib_sub_vain, g_gpu_state = 1;
static uint32_t g_flips = 500, g_vo_submit_flips, g_hibernated_at_flip, g_hibernated_releases_base, g_dbg_releases, g_gpu_drain_waits;
static void *g_work = &g_work;
static uint32_t done = 7; static volatile uint32_t *g_done = &done; static uint32_t g_last_seq = 7;
static uint64_t now, moves_at = ~0ull, valve_at = ~0ull, valve_us; static int pend = 6, rc, valve_ok = -1, in_valve;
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
static int32_t read_flip_status(int32_t h, VoFlipStatus *s) { (void)h; s->flipPendingNum = now >= moves_at ? 5 : pend; return rc; }
@FNS@
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: %s (%llu us)\n", __LINE__, #c, (unsigned long long)now); return 1; } } while (0)
int main(void)
{
    CHECK(fg_submit_try_enter(1, 0) && g_fg_submitting == 1);
    pend = 5; CHECK(flip_place(1, 1) && flip_place(1, 0) && now == 0);                     /* there is a place */
    pend = 6; moves_at = 8000; CHECK(flip_place(1, 1) && now >= 8000 && now < 8300);
    moves_at = ~0ull; now = 0; CHECK(!flip_place(1, 1) && now >= 30000 && now < 34000);              /* a generated frame is dropped */
    moves_at = now + 200000; CHECK(flip_place(1, 0) && now >= moves_at && now < moves_at + 300);     /* the game's own waits */
    CHECK(strstr(said, "the flip queue was full for 18") );               /* in sleeps: 200 us are 220 here */
    moves_at = ~0ull; rc = -1; uint64_t t = now; CHECK(flip_place(1, 0) && now == t); rc = 0;        /* VideoOut does not say */
    CHECK(flip_place(2, 0) && flip_room(2, 0) && now == t);                                          /* another display: not our frames */
    moves_at = now + 60000000; CHECK(flip_place(1, 0) && now >= moves_at && now < moves_at + 300);   /* a minute in the console's menu */
    moves_at = ~0ull;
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

    def test_a_long_pause_of_the_display(self) -> None:
        exe, rnd = rig.build(), random.Random(7)
        for vout in (0, 1):
            for mult, fps in ((2, 51.5), (3, 39.96), (4, 29.97)):
                tr = [(1e3 * max(.1, rnd.gauss(.5, .1)), 1e3 * rnd.gauss(12.0, .4)) for _ in range(400)]
                for still, off, ahead, at in ((12e6, 3000, 1, 200), (12e6, 14000, 3, 200), (40e6, 22000, 3, 200), (12e6, 3000, 1, 399), (12e6, 9000, 3, 399), (40e6, 16000, 3, 399)):
                    kw = dict(still_at=at, still_us=still, still_off=off)
                    ahead = 2 if vout else ahead      # on VideoOut's own flips a game flips what the GPU has finished
                    r = rig.run(exe, 120, tr, mult=mult, nmid=3, c1=6870, c2=9000, c3=11100, w1=900, w2=3000, w3=5600, vout=vout, early=vout,
                                inflight=ahead, nbuf=4 if ahead > 2 else 3, **kw)
                    e, what = r.end, f"x{mult}, vout {vout}, {kw}, {ahead} ahead: {r.end}"
                    self.assertEqual((e["over"], e["lost"], e["twice"], e["orphan"], e["again"], e["fault"]), (0, 0, 0, 0, 0, 0), what)
                    self.assertEqual(len({f for f, kind, _, _ in r.shown if kind == 0}), 400, what)
                    self.assertEqual(r.shown[-1][:2], (399, 0), "the picture that stays is the game's last frame, " + what)
                    if at < 300:
                        self.assertGreater(rig.metrics(r, 260, 390)["fps"], fps - 0.6, what)

    def test_a_refusal_all_the_same(self) -> None:
        """What VideoOut takes is its own word, so the ways behind a refusal stay; here they are reached by a wait cut to 5 s. Refused first submit: the
        pair ends there and the game sends its frame again. Refused flip behind it: only that flip is repeated."""
        read, cut = rig._read, "if (n >= (gen ? 150u : 25000u)) return 0;"
        rig._read = lambda p: read(p).replace("if (gen && n >= 150u) return 0;", cut)
        try:
            self.assertIn(cut, rig.source())
            exe = rig.build()
        finally:
            rig._read = read
        rnd, refused = random.Random(7), 0
        for vout in (0, 1):
            for mult in (2, 3, 4):
                tr = [(1e3 * max(.1, rnd.gauss(.5, .1)), 1e3 * rnd.gauss(12.0, .4)) for _ in range(400)]
                for still, off, ahead in ((5900000, 3000, 1), (5900000, 6000, 1), (5900000, 14000, 1), (8000000, 3000, 3), (8000000, 14000, 3), (8000000, 22000, 3)):
                    kw = dict(still_at=300, still_us=still, still_off=off)       # ahead: frames the game has in flight, 3 with 4 buffers
                    r = rig.run(exe, 120, tr, mult=mult, nmid=3, c1=6870, c2=9000, c3=11100, w1=900, w2=3000, w3=5600, vout=vout, early=vout,
                                inflight=max(ahead, 1 + vout), nbuf=4 if ahead > 2 else 3, **kw)
                    e = r.end
                    self.assertEqual((e["lost"], e["twice"], e["orphan"]), (0, 0, 0), f"x{mult}, vout {vout}, {kw}: {e}")
                    self.assertEqual(e["fault"], 0, f"the canvas is told of an error of its own, x{mult}, vout {vout}, {kw}: {e}")
                    self.assertEqual(len({f for f, kind, _, _ in r.shown if kind == 0 and f < 390}), 390, f"x{mult}, vout {vout}, {kw}")
                    refused += e["over"]
        self.assertGreater(refused, 6)      # the cases are what they say
        # VideoOut's own flips, 5 and 6 buffers of the game: one flip gets through, so the pair is sent and its second flip refused. An error would have
        # the game flip again, and the pair made a second time
        refused = 0
        for mult, nmid, nbuf in ((2, 4, 5), (2, 4, 6), (3, 4, 5)):
            tr = [(1e3 * max(.1, rnd.gauss(.5, .1)), 1e3 * rnd.gauss(8.0, .3)) for _ in range(400)]
            for off, gap in ((1000, 60000), (5000, 150000), (9000, 400000)):
                kw = dict(mult=mult, nmid=nmid, nbuf=nbuf, still_at=300, still_us=8000000, still_off=off, still_gap=gap)
                e = rig.run(exe, 120, tr, c1=4000, c2=5000, c3=9000, w1=900, w2=2000, w3=4500, vout=1, early=1, inflight=4, **kw).end
                self.assertEqual((e["lost"], e["again"]), (0, 0), f"{kw}: {e}")
                refused += e["over"]
        self.assertGreater(refused, 4)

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
                         rig.between(m, "static int flip_full(int32_t handle)\n", "// vout: VideoOut's own flips."),
                         rig.func(d, "static int valve_hibernate_and_drain_gpu(void)")])
        with tempfile.TemporaryDirectory() as td:
            c, exe = pathlib.Path(td) / "valve.c", pathlib.Path(td) / "valve.exe"
            c.write_text(VALVE.replace("@FNS@", fns), encoding="utf-8")
            subprocess.run(["clang", "-O1", "-Wall", "-Werror", "-Wno-unknown-warning-option", "-Wno-unused-but-set-global", "-D_CRT_SECURE_NO_WARNINGS", str(c), "-o", str(exe)], check=True)
            p = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stdout)

    def test_every_flip_of_the_hooks_goes_through_it(self) -> None:
        m = (SRC / "main.c").read_text(encoding="utf-8")
        for name in ("static int32_t vo_submit_flip_raw(int32_t handle, int32_t index", "static int32_t gnm_submit_and_flip_raw(int has_wl"):
            self.assertIn("if (g_inject_on == 8 && !g_fg_submitting) flip_room(", rig.func(m, name))
        gnm = m[m.index("static int32_t flip_inner_ex(int has_wl"):m.index("int32_t sceVideoOutSubmitFlip_hook(")]
        vo = m[m.index("int32_t sceVideoOutSubmitFlip_hook("):]
        for hook, own in ((gnm, "show_idx = index;"), (vo, "show_idx = u_idx;")):
            self.assertLess(hook.index("flip_room("), hook.index("if (!fg_submit_try_enter(can_fg8, hib_skip))"))   # outside the section
            self.assertEqual(len(re.findall(r"flip_place\((?:\(int32_t\))?handle, 1\)", hook)), 2)
            self.assertIn("if (%s != 0) %sthird_flip = fourth_flip = mid_again = 0;" % (("rc", "second_flip = ") if hook is gnm else ("vr1", "")), hook)
            if hook is gnm:                      # the repeat keeps what late_tail put in front of the flip packet
                self.assertIn("{ show_idx = index; d3[0] = fb; s3[0] = tail_dw * 4u; }\n", hook)
                self.assertIn("uint32_t *fp = (uint32_t *)d3[0] + s3[0] / 4u - tail_dw;", hook)
            self.assertEqual("vr1 = vr2;" in hook, hook is vo)      # on VideoOut's own flips the result is that of the game's flip
            self.assertIn(own, hook[hook.index("flip_place(", hook.index("if (fourth_flip && flip_place(") + 40):][:200])


if __name__ == "__main__":
    unittest.main()
