#!/usr/bin/env python3
"""A hitch is copied, a turn is not (canvas_live.h cv_hitch).

The pair of a frame that took much longer or shorter than the ones before it shows copies of the real frame. Such a pair costs the GPU 5 to
10 ms less, and a game that waits for the GPU comes that much earlier with its next frame; the one behind it was late again and was the next
hitch. After one late frame every second pair was a copy until the scene changed (console 2026-12-23, x4 at 120 Hz: frames of 24 and 43 ms,
45 copies of 90, still 30 frames per second).
1. That game on the virtual console (cadence_rig.py): x2, x3, x4, one late frame of several lengths, then even frames and no more copies.
2. The rule alone: a stall, a new rate and the first frame of either are hitches, frames long and short in turn are none, nor is a
   frame that makes up for a late one.
"""
import pathlib
import random
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cadence_rig as rig   # noqa: E402

LIVE = rig.ROOT / "classic" / "source" / "canvas_live.h"
RULE = r"""
#include <stdint.h>
#include <stdio.h>
static uint32_t cv_last_dt, cv_dt_seen[2], cv_fill60;
@FNS@
/* frames of these lengths (ms) one after the other; a bit for each that is a hitch. canvas_harvest: a copy forgets the length before it */
static uint32_t run(const char *name, const uint32_t *ms, int n, uint32_t want)
{
    uint32_t got = 0u;
    for (int i = 0; i < 4; i++) { (void)cv_hitch(33367u); cv_last_dt = 33367u; }
    for (int i = 0; i < n; i++) { uint32_t us = ms[i] * 1000u; int h = cv_hitch(us); cv_last_dt = h ? 0u : us; got |= (uint32_t)h << i; }
    if (got != want) printf("%s: %x, not %x\n", name, got, want);
    return got != want;
}
#define RUN(name, want, ...) do { const uint32_t v[] = { __VA_ARGS__ }; bad += run(name, v, (int)(sizeof(v) / sizeof(v[0])), want); } while (0)
int main(void)
{
    uint32_t bad = 0u;
    RUN("even", 0u, 33, 34, 32, 36, 30);
    RUN("a stall", 1u << 1, 33, 60, 33, 33, 33);
    RUN("longer than 66.7 ms", 7u, 80, 80, 80);
    RUN("30 to 60 fps", 1u, 16, 17, 16, 17);
    RUN("60 to 30 fps", 1u | 1u << 3, 16, 17, 17, 33, 33, 34);
    RUN("long and short in turn", 0u, 43, 24, 43, 24, 43, 24, 43);
    RUN("45 fps on a 60 Hz grid", 1u, 16, 33, 16, 33, 16, 33);
    RUN("a stall, then the turn it starts", 1u, 52, 24, 43, 24, 43);
    RUN("two stalls with one frame between", 1u | 1u << 2, 55, 33, 55, 33, 33);
    RUN("a stall in a turn: two copies, no more", 1u << 4 | 1u << 6, 43, 24, 43, 24, 65, 24, 43, 24, 43, 24, 43, 24);
    RUN("late, then caught up", 1u, 17, 17, 23, 10, 17, 17);
    RUN("the same in steps of a 120 Hz refresh", 1u, 17, 17, 24, 8, 17, 17);
    RUN("late, then 60 to 120 fps", 1u | 1u << 4, 17, 17, 23, 17, 8, 8, 8);
    RUN("a dropped frame is not made up for", 1u | 1u << 3, 17, 17, 17, 33, 17, 17);
    RUN("30 fps, late and caught up", 0u, 33, 44, 21, 33, 33);
    RUN("a stall is not made up for", 1u << 3, 40, 40, 59, 12, 40, 40);
    cv_fill60 = 1u;   /* FREE60: one and two refreshes in any order are its pairs, three are a slow frame */
    RUN("45 fps on the beat", 0u, 17, 17, 33, 17, 17, 33, 33, 17);
    RUN("and a stall", 1u << 2 | 1u << 5, 17, 50, 67, 33, 17, 90, 17);
    return (int)bad;
}
"""


class TestHitch(unittest.TestCase):
    def test_one_late_frame_does_not_start_a_turn(self) -> None:
        exe = rig.build()
        for mult, main, cost, pair in ((4, 15.0, 9000, 33.4), (4, 16.5, 10800, 33.4), (4, 18.0, 10800, 33.4), (3, 12.0, 7300, 25.0), (2, 8.0, 6900, 16.7)):
            for late in (0, 6, 9, 12, 16, 24, 40):
                rnd = random.Random(3)
                tr = [(1e3 * max(.1, rnd.gauss(.4, .1)), 1e3 * rnd.gauss(main, .25)) for _ in range(500)]
                tr[200] = (tr[200][0] + late * 1e3, tr[200][1])
                r = rig.run(exe, 120, tr, mult=mult, nmid=4, inflight=1, early=1, copy=1300, w1=900, w2=2200, w3=4500, **{f"c{mult - 1}": cost})
                at = [g[1] / 1e3 for g in r.game]
                dt = [b - a for a, b in zip(at, at[1:])][300:490]
                what = f"x{mult}, canvas {cost} us, {late} ms late: {r.end['copies']} copies, frames of {min(dt):.1f} to {max(dt):.1f} ms"
                self.assertLess(r.end["copies"], 5, what)
                self.assertLess(max(dt) - min(dt), 3.0, what)
                self.assertAlmostEqual(sum(dt) / len(dt), pair, delta=0.3, msg=what)

    def test_the_rule(self) -> None:
        src = LIVE.read_text(encoding="utf-8")
        fns = "\n".join(rig.func(src, f"static int {f}(") for f in ("cv_dt_step", "cv_caught_up", "cv_hitch"))
        with tempfile.TemporaryDirectory() as td:
            c, exe = pathlib.Path(td) / "hitch.c", pathlib.Path(td) / "hitch.exe"
            c.write_text(RULE.replace("@FNS@", fns), encoding="utf-8")
            subprocess.run(["clang", "-O1", "-Wall", "-Werror", str(c), "-o", str(exe)], check=True)
            p = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn("cv_dt_seen[0] = cv_dt_seen[1] = 0u;", rig.func(src, "static void canvas_invalidate(void)\n{"))


if __name__ == "__main__":
    unittest.main()
