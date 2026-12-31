#!/usr/bin/env python3
"""LIGHT PASS (classic/source/light_pass.h, canvas_live.h cv_light; flag light_pass, off): pairs lost to a full GPU, and the net rests until there is room.

  - the rule alone: down, up, the pause, late frames that are not ours
  - on the cadence rig with the times of the console (net 5.4 ms, the passes without it 2.5, a copy 1.3): a heavy scene, a swing of 1.5 s, the 152 s of
    CUSA10249 of 2026-12-30 played again; to and fro no more than the pause allows; a game with room is the same line for line
  - a game with two display buffers (CUSA08609: 30 fps alone, 20 behind a net that comes late), on the rig and with the real budget governor
  - in the real canvas: the passes of tier 1 on the vectors, no cold frame at either change, the net at once behind it
Broken copies fail.
"""
import os
import pathlib
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
SRC = HERE.parents[1] / "classic" / "source"
os.environ.setdefault("VCFG_TEST_OUT", str(HERE.parents[1] / "build" / "tests" / "light_pass_gov"))
sys.path.insert(0, str(HERE))
import cadence_rig as rig  # noqa: E402

CORE = r"""
#include <stdio.h>
#include <string.h>
#include "light_pass.h"
#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); return 1; } } while (0)
static LightPass s;
static uint32_t turns, wait;
static void run(uint32_t n, uint32_t every, uint32_t what) { for (uint32_t i = 1; i <= n; i++) { uint32_t w = every && i % every == 0u ? what : LT_IN_TIME; s.skipped = w == LT_SKIP; turns += (uint32_t)lt_frame(&s, w == LT_LATE, wait); } }
int main(void)
{
    /* nothing lost, or a pair now and then: never */
    run(5000, 0, 0); run(5000, 30, LT_SKIP); CHECK(!turns && !s.light && s.frames == 10000u && !s.lights);
    wait = LT_WAIT_US; run(3000, 2, LT_SKIP); CHECK(!turns); wait = LT_WAIT_US - 1u;            /* they waited for their buffer */
    lt_reset(&s); s.frames = 0u;
    /* every third canvas: down with the third, tried after 32 frames without a loss */
    run(9, 3, LT_SKIP); CHECK(turns == 1u && s.light && s.hold == LT_HOLD);
    run(31, 0, 0); CHECK(s.light); run(1, 0, 0); CHECK(!s.light && s.trying);
    /* the try fails with the second loss, and the pause doubles up to LT_MOST */
    uint32_t hold = LT_HOLD;
    for (int i = 0; i < 6; i++) {
        run(3, 3, LT_SKIP); CHECK(!s.light); run(3, 3, LT_SKIP); CHECK(s.light);
        hold = hold * 2u > LT_MOST ? LT_MOST : hold * 2u; CHECK(s.hold == hold);
        run(hold - 1u, 0, 0); CHECK(s.light); run(1, 0, 0); CHECK(!s.light);
    }
    CHECK(s.fails == 6u && s.downs == 7u);
    /* one loss does not end a try; it holds, and after LT_CALM the short pause is back */
    run(20, 20, LT_SKIP); CHECK(!s.light); run(LT_CALM, 0, 0); CHECK(!s.trying && !s.hold);
    run(9, 3, LT_SKIP); CHECK(s.light && s.hold == LT_HOLD);
    /* pairs are lost down there too: it stays */
    run(3000, 20, LT_SKIP); CHECK(s.light); run(32, 0, 0); CHECK(!s.light);
    /* late frames: helped, it stays the whole pause */
    lt_reset(&s); s.downs = 0;
    run(3, 1, LT_LATE); CHECK(s.light && s.by_late); run(31, 0, 0); CHECK(s.light); run(1, 0, 0); CHECK(!s.light && s.trying);
    /* not helped: back after 32 frames, and not asked again for 300, 600 ... frames; a skip still counts then */
    lt_reset(&s);
    uint32_t rest = LT_REST;
    for (int i = 0; i < 6; i++) {
        run(3, 1, LT_LATE); CHECK(s.light && s.by_late); run(31, 1, LT_LATE); CHECK(s.light); run(1, 1, LT_LATE); CHECK(!s.light && !s.trying && s.rest == rest);
        run(rest, 1, LT_LATE); CHECK(!s.light);
        rest = rest * 2u > LT_REST_MOST ? LT_REST_MOST : rest * 2u;
    }
    lt_reset(&s); run(35, 1, LT_LATE); CHECK(!s.light && s.rest); run(9, 3, LT_SKIP); CHECK(s.light && !s.by_late);
    /* skips sent it down: late frames do not keep it there, the try tells whose they are */
    lt_reset(&s); run(9, 3, LT_SKIP); run(32, 1, LT_LATE); CHECK(!s.light && s.trying); run(2, 1, LT_LATE); CHECK(s.light && s.by_late); run(32, 1, LT_LATE); CHECK(!s.light && s.rest);
    return 0;
}
"""

CANVAS = r"""
static uint32_t skipped_pair(void)   /* the net of one frame is late: the next frame has no canvas, the one behind it is a copy */
{
    ASSERT(frame());
    uint32_t net = tab()[CV_PTABLE / 4u];
    ASSERT(!frame());
    gpu_frame();
    ASSERT(frame() && tab()[61] == 1u && !tab()[CV_PTABLE / 4u]);
    gpu_frame();
    return net;
}
static void t_light(void)
{
    cv_two_on = 0; flip_wait_us = 100u;
    for (int on = 0; on < 2; on++) {
        cv_lt_on = on; lt_reset(&cv_lt);
        vectors();
        ASSERT(cv_gov_tier == CV_GOV_FULL && cv_gov_net && !cv_lt.light);
        for (int i = 0; i < 40; i++) { ASSERT(frame() && tab()[CV_PTABLE / 4u] == 1u && !cv_lt.light); gpu_frame(); }
        uint32_t cop = cv_copies;
        for (int i = 0; i < 2; i++) ASSERT(skipped_pair() == 1u);
        ASSERT(!cv_lt.light);
        ASSERT(skipped_pair() == 1u && cv_lt.light == (uint32_t)on);
        /* the next canvas: the passes of tier 1, warm, its vectors used, and the governor's tier as it was */
        cop = cv_copies;
        ASSERT(frame() && tab()[CV_PTABLE / 4u] == (on ? 0u : 1u) && !tab()[60] && !tab()[61] && cv_gov_tier == CV_GOV_FULL);
        ASSERT(cv_pend_order == (on ? cv_mv_order : cv_pc_order));
        gpu_frame();
        if (!on) { quiet(); continue; }
        uint32_t n = 1u, light_us = 0u;
        for (; n < 100u; n++) {
            ASSERT(frame());
            if (!cv_lt.light) break;
            ASSERT(!tab()[60] && !tab()[61] && !tab()[CV_PTABLE / 4u]);
            light_us = cv_lp_frame_us;
            gpu_frame();
        }
        ASSERT(n + 1u == LT_HOLD && cv_lt.trying);
        ASSERT(tab()[CV_PTABLE / 4u] == 1u && !tab()[60] && !tab()[61] && cv_pend_order == cv_pc_order);   /* the net at once: the last frame left its vectors and depth */
        gpu_frame(); ASSERT(frame() && cv_lp_frame_us > light_us); gpu_frame();
        canvas_harvest_two();
        ASSERT(cv_copies - cop <= 1u || cv_copies < cop);
        /* they waited for their buffer: not our passes */
        lt_reset(&cv_lt); flip_wait_us = 3000u;
        for (int i = 0; i < 8; i++) ASSERT(skipped_pair() == 1u);
        ASSERT(!cv_lt.light); flip_wait_us = 100u;
        /* another tier, a probe, a 120 Hz output: the rule is out, and forgets */
        for (int k = 0; k < 3; k++) {
            lt_reset(&cv_lt); for (int i = 0; i < 3; i++) skipped_pair();
            ASSERT(cv_lt.light);
            if (k == 0) cv_gov_tier = CV_GOV_LITE; else if (k == 1) cv_gov_probing = 1u; else cv_gov_vb_us = 8342u;
            ASSERT(frame() && !cv_lt.light); gpu_frame(); quiet();
            cv_gov_tier = CV_GOV_FULL; cv_gov_probing = 0u; cv_gov_vb_us = 16683u;
            for (int i = 0; i < 6; i++) { frame(); gpu_frame(); }
        }
        quiet();
    }
    /* without vectors there is no net to leave out */
    ownflow(); lt_reset(&cv_lt); cv_gov_net = 0u;
    for (int i = 0; i < 8; i++) { ASSERT(frame() && !frame()); gpu_frame(); ASSERT(frame()); gpu_frame(); }
    ASSERT(!cv_lt.light);
    cv_lt_on = 0;
}
"""
GOVERNOR = r"""
    #define ONE(s, g) RUN(s, g); printf("light %d %5d us %3d s: %5.1f s at 20 fps, %5.1f no pairs, %5.1f the net, %5.1f light, %5.1f tier 1\n", on, g, s, slow / 1e6, none_t / 1e6, net_t / 1e6, light_t / 1e6, lite_t / 1e6)
    for (int on = 0; on < 2; on++) {
        static const int gs[] = { 27500, 29000, 30000, 31200 };
        for (int k = 0; k < 4; k++) {
            const int heavy = k == 1 || k == 2;
            NEW(1u); lite_c = 2450u; cv_lt_on = on; lt_reset(&cv_lt);
            ONE(20, 22000); ASSERT(!slow && !light_t);
            ONE(3, gs[k]); if (heavy) { if (on) ASSERT(slow < 400000ull && !none_t); else ASSERT(slow > 1000000ull && none_t > 1000000ull); }
            if (!k) ASSERT(!slow && !light_t);
            ONE(10, 22000); if (heavy) { if (on) ASSERT(net_t > 9000000ull); else ASSERT(!net_t); }
            ONE(60, gs[k]); if (heavy && on) ASSERT(slow < 1500000ull && !none_t && cv_gov_tier == CV_GOV_FULL);
            if (k == 3) ASSERT(light_t < 6000000ull);
            ONE(200, 22000); ASSERT(!slow && cv_gov_tier == CV_GOV_FULL && !cv_lt.light);
        }
    }
    return 0;
}
"""


def governor():
    """The real cv_gov_sample and cv_light, closed loop with a game of two display buffers on its vectors (test_gov_step.py)."""
    import test_gov_step as S
    T, P, body, real = S.T, S.P, S.T.C_BODY, S.T.SRC
    head = S.MAIN[:S.MAIN.index("    NEW(0u); RUN(8, 28500);")]
    for old, new in (("uint32_t q = cv_gov_tier, c =", "uint32_t q = cv_gov_tier; cv_gov_net = 90u; uint32_t c = q == 0u && cv_gov_route_id && cv_lt.light ? 2450u :"),
                     ("lite_c : 6000u", "lite_c : 5300u"), ("c == 6000u", "c == 5300u"), ("lite_t = 0ull;", "lite_t = light_t = 0ull;"), ("static uint64_t hash, lite_t;", "static uint64_t hash, lite_t, light_t;"),
                     ("cv_gov_sample(sim_now, d, c, 10u);", "cv_gov_sample(sim_now, d, c, 10u); light_t += cv_lt.light ? d : 0u; if (cv_gov_tier != 3u) cv_light(1u, d);")):
        assert head.count(old) == 1, old
        head = head.replace(old, new)
    a, b = body.index("int main(int argc, char **argv)"), body.index("    /* Optional CLI replay mode")
    try:
        T.C_BODY = body[:a] + P.HELP + body[a:b] + head + GOVERNOR
        live = S.source((real / "canvas_live.h").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as d:
            T.SRC = pathlib.Path(d)
            for h in [*real.glob("*.h"), *real.glob("*.c")]:
                shutil.copy(h, d)
            (T.SRC / "canvas_live.h").write_text(live, encoding="utf-8")
            return S.run()
    finally:
        T.C_BODY, T.SRC = body, real


COST = dict(c1=5450, w1=1350, copy=1270, keep=1000, cl=2500)       # us, CUSA10249; the passes without the net as measured in CUSA08609
CREW = dict(mult=2, nmid=1, vout=1, eop=2, ahead=1, nbuf=2, limit_us=33366, c1=5300, cl=2450, w1=1350, copy=900, step=1)
# CUSA10249, 2026-12-30, the seconds 132 to 283 of the start: pairs with a picture of their own in every 60 frames of the game
OWN = (18, 17, 15, 19, 20, 20, 17, 16, 9, 5, 5, 6, 15, 5, 15, 19, 15, 10, 20, 18, 6, 20, 15, 14, 19, 16, 18, 19, 20, 20, 20, 17, 20, 19, 20, 20, 21, 45, 60, 36, 20, 20, 44, 28, 56, 60,
       60, 32, 21, 20, 20, 22, 52, 37, 20, 20, 20, 22, 37, 52, 60, 53, 20, 20, 20, 26, 23, 50, 52, 60, 36, 42, 31, 35, 24, 20)


def pictures(r, a, b):
    """Per frame: - nothing generated, c a copy, G the net, l without it."""
    mids = {f: t for f, kind, _, t in r.shown if kind}
    return "".join("-" if f not in mids else "c" if mids[f] >= .999 else "l" if f in r.light else "G" for f in range(a, b))


def own(p):
    return (p.count("G") + p.count("l")) / len(p)


def turns(p):
    q = [c for c in p if c in "Gl"]
    return sum(x != y for x, y in zip(q, q[1:]))


class TestLightPass(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = rig.build()

    def play(self, gpu, on, jitter=.4, seed=1, exe=None, **kw):
        """gpu: the game's own GPU work per frame, ms."""
        rnd = random.Random(seed)
        tr = [(1e3 * max(.3, rnd.gauss(8, .5)), 1e3 * rnd.gauss(g, jitter)) for g in gpu]
        return rig.run(exe or self.exe, 60, tr, **{**dict(mult=2, nmid=1, limit_us=33366.7, inject=120, fg_from=120, two=1, light=on), **COST, **kw})

    def test_core(self):
        with tempfile.TemporaryDirectory() as td:
            c, exe = pathlib.Path(td) / "core.c", pathlib.Path(td) / "core.exe"
            c.write_text(CORE, encoding="utf-8")
            subprocess.run(["clang", "-O1", "-Wall", "-Werror", "-Wno-unknown-warning-option", "-D_CRT_SECURE_NO_WARNINGS", f"-I{SRC}", str(c), "-o", str(exe)], check=True)
            p = subprocess.run([str(exe)], capture_output=True, text=True, timeout=20)
            self.assertEqual(p.returncode, 0, p.stdout)

    def test_a_heavy_scene(self):
        """100 seconds of it. The console's pattern is the net's column: one pair of three."""
        for gpu, jitter, was, now in ((29.5, .1, .35, .92), (28.5, .4, .45, .85), (27.5, .4, .7, .9), (30, .4, .36, .52)):
            a, b = (pictures(self.play([gpu] * 3000, q, jitter), 150, 2980) for q in (0, 1))
            self.assertLess(own(a), was, gpu)
            self.assertGreater(own(b), now, gpu)
            self.assertLessEqual(turns(b), 2 * (2830 / 256 + 5), gpu)        # a try in 8.5 s, no more
            self.assertLess(b.count("G"), .06 * len(b), gpu)

    def test_the_game_keeps_its_rate(self):
        for gpu in (27, 29, 31, 34):
            a, b = (rig.metrics(self.play([gpu] * 1500, q), 300, 1480) for q in (0, 1))
            self.assertGreater(b["fps"], a["fps"] - .05, gpu)
            self.assertLess(b["lat"], a["lat"] + 8, gpu)

    def test_a_swing(self):
        """1.5 s in a scene with room: in half a second it is down, and two seconds behind the swing the net is back for good."""
        for kw in ({}, dict(sub=1, depth=2)):
            for jitter in (.1, .5):
                a, b = (pictures(self.play([24] * 400 + [29.2] * 45 + [24] * 400, q, jitter, **kw), 0, 830) for q in (0, 1))
                self.assertIn("l", b[400:415], b[395:460])
                self.assertGreater(own(b[400:447]), own(a[400:447]) + .3, (a[395:460], b[395:460]))
                self.assertNotIn("l", b[250:400] + b[512:], b[395:540])
                self.assertLessEqual(turns(b[250:]), 4)

    def test_room_to_spare(self):
        """The same pictures, the same game, line for line. A burst of skips from a queue that is too long for once (the first game at 20 ms has one) costs the net a second."""
        same = 0
        for hz, kw in ((60, {}), (60, dict(sub=1, stall_at=120, stall_us=380000)), (60, dict(vout=1)), (120, dict(submit_own=1))):
            for gpu in (12, 20, 24):
                rnd = random.Random(5)
                tr = [(1e3 * max(.3, rnd.gauss(8, 1)), 1e3 * rnd.gauss(gpu, .4)) for _ in range(700)]
                a, b = (rig.run(self.exe, hz, tr, **{**dict(mult=2, nmid=1, limit_us=33366.7, two=1, light=q), **COST, **kw}) for q in (0, 1))
                if a.end["busy"] < 3:
                    self.assertEqual((a.shown, a.game, b.light), (b.shown, b.game, set()), (hz, gpu, kw))
                    same += 1
                else:
                    self.assertLessEqual(len(b.light), 2 * 34, (hz, gpu, kw))
        self.assertGreaterEqual(same, 6)

    def test_the_recorded_play(self):
        """152 s of CUSA10249. The game's own GPU time is not in the log: it is the time at which the rig loses as many pairs. The windows of exactly one pair in three were
        as regular as a clock there: 28.1 to 31 ms do that, the upper part of it here."""
        gs = [24 + .5 * i for i in range(19)]
        cur = [own(pictures(self.play([g] * 900, 0), 150, 880)) for g in gs]

        def gpu(o):
            for a, b, x, y in zip(gs, gs[1:], cur, cur[1:]):
                if x >= o / 60 >= y:
                    return a + (x - o / 60) / (x - y + 1e-9) * .5
            return gs[0] if o / 60 > cur[0] else 33.0
        rnd = random.Random(1)
        tr = [(8e3, 24e3)] * 180
        for o in OWN:
            g, j = (30.2, .1) if 19 <= o <= 21 else (gpu(o), .4)
            tr += [(1e3 * max(.3, rnd.gauss(8, .5)), 1e3 * rnd.gauss(g, j)) for _ in range(60)]
        a, b = (pictures(rig.run(self.exe, 60, tr, mult=2, nmid=1, limit_us=33366.7, inject=120, fg_from=120, two=1, light=q, **COST), 180, len(tr) - 5) for q in (0, 1))
        print(f"\nCUSA10249, 152 s, pictures of their own a second: console {30 * sum(OWN) / 60 / len(OWN):.1f}, rig {30 * own(a):.1f}, light {30 * own(b):.1f}; "
              f"pairs without one {30 * a.count('-') / len(a):.1f} -> {30 * b.count('-') / len(b):.1f}, copies {30 * a.count('c') / len(a):.1f} -> {30 * b.count('c') / len(b):.1f}, "
              f"changes a minute {turns(b) / len(b) * 1800:.1f}")
        self.assertAlmostEqual(own(a), sum(OWN) / 60 / len(OWN), delta=.06)
        self.assertGreater(own(b), own(a) + .2)
        self.assertLess(turns(b) / len(b) * 1800, 20)

    def crew(self, gpu, on, exe=None):
        rnd = random.Random(1)
        return rig.run(exe or self.exe, 60, [(1e3 * max(.3, rnd.gauss(4, .3)), 1e3 * rnd.gauss(g, .5)) for g in gpu], light=on, **CREW)

    def test_two_display_buffers(self):
        for gpu, was, now in ((24, 29.9, 29.9), (28, 25, 29.7), (29, 21, 29.7), (33, 20.1, 19.9)):
            a, b = (self.crew([gpu] * 1500, q) for q in (0, 1))
            fa, fb = (rig.metrics(r, 300, 1480)["fps"] for r in (a, b))
            (self.assertGreater if gpu == 24 else self.assertLess)(fa, was, gpu)
            self.assertGreater(fb, now, gpu)
            self.assertEqual(b.end["ah_late"], 0)
            if gpu == 24: self.assertFalse([f for f in b.light if f > 150])      # before that the passes do not go ahead yet
            if gpu == 33: self.assertLess(sum(300 <= f < 1480 for f in b.light), 200)      # it does not help: the net

    def test_the_budget_governor(self):
        """A heavy place of 3 s: 1.2 s at 20 fps, 1.6 s without generation and a minute on tier 1 before; 0.3 s at 20 now, and the net is back behind it. Where the lighter
        passes do not fit either the governor does what it did."""
        r = governor()
        print("\n" + r.stdout[-3600:])
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])

    def test_the_real_canvas(self):
        import test_two_canvas as W
        gpu = W.GPU.replace("\nint main(int argc, char **argv)", CANVAS + "\nint main(int argc, char **argv)").replace('{ "held", t_held }', '{ "held", t_held }, { "light", t_light }')
        self.assertIn('"light"', gpu)
        W.C2.C_BODY, W.C2.OUT = gpu, W.C2.ROOT / "build" / "tests" / "light_pass"
        self.assertIn("light ok", W.C2.run(W.C2.build(1), ["light"]))

    def test_broken_copies(self):
        broken = (
            ("the pause never grows", "s->hold = s->hold * 2u > LT_MOST ? LT_MOST : s->hold * 2u;", ";", lambda t, x: turns(pictures(t.play([29.5] * 3000, 1, .1, exe=x), 150, 2980)) <= 32),
            ("it never comes back", "if (s->n < s->hold || lost) return 0;", "return 0;", lambda t, x: "l" not in pictures(t.play([24] * 400 + [29.2] * 45 + [24] * 400, 1, exe=x), 512, 830)),
            ("one pair is enough", "#define LT_LOST  3u", "#define LT_LOST  1u", lambda t, x: pictures(t.play([26] * 1800, 1, exe=x), 250, 1780).count("l") < 100),
            ("late frames for ever", "lost * 2u > s->before", "0", lambda t, x: sum(300 <= f < 1480 for f in t.crew([33] * 1500, 1, x).light) < 200),
        )
        for what, old, new, good in broken:
            with self.subTest(what), tempfile.TemporaryDirectory() as td:
                self.assertTrue(good(self, self.exe), what)
                root = pathlib.Path(td)
                shutil.copytree(SRC, root / "classic" / "source")
                p = root / "classic" / "source" / "light_pass.h"
                t = p.read_bytes()
                self.assertEqual(t.count(old.encode()), 1, what)
                p.write_bytes(t.replace(old.encode(), new.encode()))
                self.assertFalse(good(self, rig.build(root)), what)

    def test_wiring(self):
        live, main = ((SRC / n).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n") for n in ("canvas_live.h", "main.c"))
        self.assertIn('cv_lt_on = flag_fd_text(sceKernelOpen(LOG_DIR "/light_pass", 0, 0), t, sizeof(t)) && t[0] == \'1\';', main)
        self.assertEqual((main + live).count("cv_lt_on = "), 1)
        self.assertEqual((live.count("    cv_light("), live.count("cv_lt.skipped = 1u;")), (1, 1))
        self.assertIn("cv_gov_step_on() && dt_us", live[live.index("static void cv_light("):live.index("static void cv_two_assume(")])


if __name__ == "__main__":
    unittest.main()
