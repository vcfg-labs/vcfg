#!/usr/bin/env python3
"""SUBMIT HOLD (submit_hold.h, pace_policy.h OwnPace, main.c lock_hold; flag LOG_DIR/submit_hold).

A game with a thread of its own for the submits, on the cadence rig (sub=1): whoever holds that thread at the game's own pace keeps it behind by
the whole queue for good, and it still reads the lists of frame k when the main loop makes frame k + 2 (CUSA04529 died of that). Checked here:
  - the fault as it is without the flag (so the rig shows it at all);
  - "1": a game that keeps the pairs' pace by itself is not held, the thread is never behind, the picture is not less even;
  - "1" and a game of 30 that gets faster for a while (a load, a save dialog): once it is known to be one it is never held to its pairs again;
  - a stop in the held thread: the crash report says so, and the next start does not hold it that way;
  - "1" and a game that is a little faster than 30: behind the look at its pace it is held as today, no later on the screen;
  - "3" and a lock below the game's own rate: the main loop's wait for the display takes the hold; a wait that does not slow the game is dropped
    and the flip thread is held as before;
  - "0": nothing waits in the hook;
  - no flag: not one decision is different (the same output with and without the measuring).
"""
import pathlib
import random
import re
import statistics
import subprocess
import tempfile
import unittest

import cadence_rig as rig

SRC = rig.ROOT / "classic" / "source"
MAIN = (SRC / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
FRAMES, FROM, TO = 900, 300, 880

CORE = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "pace_policy.h"
#include "submit_hold.h"
#define CHECK(c) do { if (!(c)) { printf("line %d: %s\n", __LINE__, #c); return 1; } } while (0)
int main(void)
{
    /* OwnPace */
    OwnPace p = { 0 };
    uint64_t t = 1000000;
    CHECK(!own_pace_keeps(&p, 33367u));                                       /* nothing known: held as ever */
    for (int i = 0; i < 41; i++) own_pace_step(&p, t += 33333, 1);
    CHECK(p.us == 33333u && own_pace_keeps(&p, 33367u) && !own_pace_keeps(&p, 50050u) && own_pace_keeps(&p, 22000u));
    own_pace_step(&p, t += 380000, 1);                                        /* the set-up, then three frames that have waited */
    for (int i = 0; i < 3; i++) own_pace_step(&p, t += 700, 0);
    for (int i = 0; i < 200; i++) own_pace_step(&p, t += 33367, 0);           /* held pairs say nothing */
    CHECK(p.us == 33333u);
    for (int i = 0; i < 40; i++) own_pace_step(&p, t += 27000, 1);            /* let go, and faster now */
    CHECK(p.us == 27000u && !own_pace_keeps(&p, 33367u));
    for (int i = 0; i < 300; i++) own_pace_step(&p, t += 33367, 0);
    CHECK(!own_pace_keeps(&p, 33367u));                                       /* at the pairs' pace because it is held */
    t += 20000000 - 300 * 33367; own_pace_step(&p, t, 0);                     /* a load: it is let go and measured again */
    CHECK(own_pace_keeps(&p, 33367u));
    for (int i = 0; i < 50; i++) own_pace_step(&p, t += i < 3 ? 1000 : 33367, 1);
    CHECK(p.us == 33367u && !p.go && own_pace_keeps(&p, 33367u));
    memset(&p, 0, sizeof(p)); t = 1000000; own_pace_step(&p, t, 1); own_pace_step(&p, t += 380000, 1);
    CHECK(p.go == 40u && own_pace_keeps(&p, 33367u));                         /* never measured: a stall begins the look */
    for (int i = 0; i < 41; i++) own_pace_step(&p, t += 16683, 1);
    CHECK(p.us == 16683u && !own_pace_keeps(&p, 33367u));
    /* its own master: four windows on the display's grid, sixteen behind a faster one, never off the grid, never below 30 + 30 */
    #define RUN(n, us) for (int i = 0; i < (n); i++) own_pace_step(&p, t += (us), 1)
    memset(&p, 0, sizeof(p)); own_pace_step(&p, t, 1); p.skip = 0;
    RUN(127, 33367); CHECK(!p.own && !own_pace_master(&p, 33367u));
    RUN(1, 33367); CHECK(p.own && !p.fast && own_pace_master(&p, 33367u) && !own_pace_master(&p, 50050u));
    RUN(64, 22000); CHECK(!own_pace_keeps(&p, 33367u) && own_pace_master(&p, 33367u));
    memset(&p, 0, sizeof(p)); own_pace_step(&p, t, 1); p.skip = 0;
    for (int i = 0; i < 32; i++) own_pace_step(&p, t += i % 8 ? 33367 : 50050, 1);              /* late now and then: still the grid */
    CHECK(p.calm == 1u);
    RUN(32, 16683); CHECK(p.fast && !p.calm);
    RUN(511, 33367); CHECK(!p.own); RUN(1, 33367); CHECK(p.own);
    memset(&p, 0, sizeof(p)); own_pace_step(&p, t, 1); p.skip = 0;
    for (int i = 0; i < 3200; i++) own_pace_step(&p, t += 36000 + i % 7 * 1500, 1);              /* no limit of its own, a heavy scene */
    CHECK(own_pace_keeps(&p, 33367u) && !p.own);
    memset(&p, 0, sizeof(p)); p.vb = 20000u; own_pace_step(&p, t, 1); p.skip = 0;
    RUN(128, 40000); CHECK(p.own && own_pace_master(&p, 40000u));
    /* what a crash report says of it */
    CHECK(sh_stop_kind(1, 5000000u, 5400000u, 1, 0) == 1 && sh_stop_kind(1, 5000000u, 5400000u, 2, 1) == 2 && sh_stop_kind(1, 5000000u, 5400000u, 1, 2) == 2);
    CHECK(!sh_stop_kind(1, 5000000u, 7400000u, 1, 1) && !sh_stop_kind(1, 0u, 1000u, 1, 1) && sh_stop_kind(0, 5000000u, 5400000u, 1, 0) == 0 && sh_stop_kind(0, 0u, 1u, 0, 2) == 2);
    #define REP(v, d) "=== CRASH\n  BUILD: version=" v " engine=classic\n  HOLD: the flip thread tid=7 was held 3 us last" SH_STOP_KEY d "\n"
    CHECK(sh_stop_read(REP("2.38-beta5", "1"), "2.38-beta5") == 1 && sh_stop_read(REP("2.38-beta5", "2"), "2.38-beta5") == 2);
    CHECK(!sh_stop_read(REP("2.38-beta5", "0"), "2.38-beta5") && !sh_stop_read(REP("2.38-beta5", "3"), "2.38-beta5") && !sh_stop_read("", "2.38-beta5"));
    CHECK(!sh_stop_read(REP("2.38-beta4", "1"), "2.38-beta5") && !sh_stop_read(REP("2.38-beta51", "1"), "2.38-beta5"));
    CHECK(!sh_stop_read("  BUILD: version=2.38-beta5 engine=classic\n  HOLD: the flip thread tid=7 was held 3 us last\n", "2.38-beta5"));   /* a report of before */
    /* SubmitHold: ticks are ns here */
    SubmitHold h; memset(&h, 0, sizeof(h));
    const uint64_t per = 50050000;
    uint64_t n = 1000000000; int on = 0;
    for (int i = 0; i < 20; i++) { on = sh_frame(&h, n += 33366667, 0); CHECK(!sh_wake(&h, n + 1000000) && !on); }
    CHECK(h.on && h.score == SH_MAX);
    CHECK(sh_frame(&h, n += 33366667, per));                                  /* asked for: at the other thread */
    CHECK(!sh_wake(&h, n));                                                   /* the first one starts the grid */
    CHECK(!sh_wake(&h, n + 5000000));                                         /* a second event behind the same frame: nothing */
    CHECK(sh_frame(&h, n + 20000000, per) && sh_wake(&h, n + 33000000) == n + per);
    __atomic_store_n(&h.move, 4000000, __ATOMIC_RELEASE);
    CHECK(sh_frame(&h, n + 70000000, per) && sh_wake(&h, n + 83000000) == n + 2 * per && !h.move);
    CHECK(sh_frame(&h, n + 120000000, per) && sh_wake(&h, n + 133000000) == n + 3 * per + 4000000);
    for (int i = 0; i < 10; i++) on = sh_frame(&h, n += per, per);            /* nobody wakes any more */
    CHECK(!on && !h.on && !h.no_use);
    memset(&h, 0, sizeof(h));                                                 /* a thread nobody waits for: the game stays at 30 */
    int asked = 0;
    for (int i = 0; i < 200; i++) { asked += on = sh_frame(&h, n += 33366667, i < 20 ? 0 : per); (void)sh_wake(&h, n + 1000000); }
    CHECK(h.no_use && !on && asked > 60 && asked < 70);
    return 0;
}
"""


class TestSubmitHold(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = rig.build()

    def play(self, hz=60, gpu=24.0, jitter=1.0, cpu=12.0, own=33366.7, seed=1, **kw):
        rnd = random.Random(seed)
        tr = [(1e3 * max(.3, rnd.gauss(cpu, jitter)), 1e3 * max(1, rnd.gauss(gpu, jitter))) for _ in range(FRAMES)]
        r = rig.run(self.exe, hz, tr, **{**dict(sub=1, depth=3, inject=120, fg_from=120, stall_at=120, stall_us=380000, mult=2, nmid=1, limit_us=own), **kw})
        r.m = rig.metrics(r, FROM, TO)
        if not r.lag: return r
        lag = r.lag[FROM:TO]
        r.late = statistics.mean(l[2] - l[1] for l in lag)                                  # a frame waits for the thread, ms
        r.hold = statistics.mean(l[4] - l[3] for l in lag)
        r.over = sum(r.lag[k][3] > r.lag[k + 2][0] for k in range(FROM, TO))                # frame k is still read when k + 2 is begun
        return r

    def test_core(self):
        with tempfile.TemporaryDirectory() as td:
            c, exe = pathlib.Path(td) / "core.c", pathlib.Path(td) / "core.exe"
            c.write_text(CORE, encoding="utf-8")
            subprocess.run(["clang", "-O1", "-Wall", "-Werror", "-Wno-unknown-warning-option", "-Wno-unused-function", "-D_CRT_SECURE_NO_WARNINGS", f"-I{SRC}", str(c), "-o", str(exe)], check=True)
            p = subprocess.run([str(exe)], capture_output=True, text=True, timeout=20)
            self.assertEqual(p.returncode, 0, p.stdout)

    def test_the_fault(self):
        """Without the flag: a lock at 20, and 30 + 30 behind a stall in a game whose GPU has little time left."""
        for kw in (dict(fg=0, fg_from=0, fps_lock=20), dict(fg_from=0, stall_at=120, gpu=26.0)):
            r = self.play(**kw)
            self.assertGreater(r.late, 30, kw)
            self.assertGreater(r.over, 500, kw)

    def test_own_pace_is_not_held(self):
        steps, pics = ([], []), ([], [])
        for seed in (1, 2, 3):
            for gpu in (15.0, 24.0):
                for jitter in (.5, 2.0):
                    for own in (33333.0, 33366.7, 33396.0):
                        kw = dict(gpu=gpu, jitter=jitter, seed=seed, own=own)
                        a, b = self.play(pacefix=0, **kw), self.play(submit_own=1, **kw)      # held as in beta 4: with SUBMIT FIRST the held game is as even as this one
                        self.assertLess(b.late, .1, kw)
                        self.assertLess(b.hold, .1, kw)
                        self.assertEqual((b.over, b.end["over"], b.end["lost"]), (0, 0, 0), kw)
                        self.assertLess(b.m["step"], a.m["step"] + 3.0, kw)      # one game may lie better on the display's grid when it is held
                        for m, s, p in zip((a.m, b.m), steps, pics): s.append(m["step"]); p.append(m["pics"])
        self.assertLess(statistics.mean(steps[1]), .7 * statistics.mean(steps[0]))
        self.assertGreater(statistics.mean(pics[1]), statistics.mean(pics[0]) + 1.0)

    def test_a_fast_stretch(self):
        """CUSA04529 behind its save dialog, 28.12.2026: 45 fps for some seconds, held to 30 + 30 there and for good, dead."""
        for own in (24000.0, 21900.0, 16683.3):
            for gpu in (15.0, 26.0):
                kw = dict(fg_from=120, submit_own=1, gpu=gpu, fast_at=500, fast_to=700, fast_us=own)
                rnd = random.Random(7)
                tr = [(1e3 * max(.3, rnd.gauss(10, 1)), 1e3 * max(1, rnd.gauss(own * .7e-3 if 500 <= k < 700 else gpu, 1))) for k in range(FRAMES)]
                r = rig.run(self.exe, 60, tr, sub=1, depth=3, inject=120, stall_at=120, stall_us=380000, mult=2, nmid=1, limit_us=33366.7, **{k: v for k, v in kw.items() if k != "gpu"})
                part = r.lag[FROM:TO]
                self.assertEqual(sum(r.lag[k][3] > r.lag[k + 2][0] for k in range(FROM, TO)), 0, kw)
                self.assertLess(max(l[4] - l[3] for l in part), .5, kw)                      # never held, neither there nor behind it
                fast, after = rig.metrics(r, 520, 690), rig.metrics(r, 720, TO)
                self.assertGreater(fast["fps"], 38, kw)                                      # the game's own rate
                self.assertGreater(fast["pics"], 57, kw)                                     # and still a generated frame where there is room
                self.assertGreater(after["pics"], 55 if gpu < 20 else 46, kw)                # GPU 26 of 33 ms: one canvas at a time, some pairs go without

    def test_a_lock_by_the_display(self):
        """lock_rate: 30 or 20 at 60 Hz without pairs is VideoOut's own rate. The thread that flips is never held (CUSA00917, 07820, 10249 died of that); 45 is held as ever."""
        for lock, own, held in ((30, 60, 0), (30, 45, 0), (20, 45, 0), (45, 60, 1)):
            for lr in (0, 1):
                rnd = random.Random(1)
                tr = [(1e3 * max(.3, rnd.gauss(3, .3)), 1e3 * max(1, rnd.gauss(1000 / own - 1, .5))) for _ in range(1200)]
                r = rig.run(self.exe, 60, tr, sub=1, depth=3, inject=120, fg=0, fps_lock=lock, lock_rate=lr, rate_works=1, submit_own=1, mult=2, nmid=1)
                ms = sum(l[4] - l[3] for l in r.lag[400:1150]) / 750
                self.assertAlmostEqual(rig.metrics(r, 400, 1150)["fps"], lock, delta=.2, msg=(lock, own, lr))
                self.assertEqual((r.end["over"], r.end["given"], r.end["lost"]), (0, 0, 0))
                (self.assertGreater if held or not lr else self.assertLess)(ms, 10 if held or not lr else .1, (lock, own, lr))

    def test_a_long_load(self):
        """CUSA04529 loads for 29 to 44 s at 46 fps, also right behind its title: it is not held there, nor behind it."""
        for at30, fast, load in ((300, 2000, 1), (1200, 2000, 1), (1300, 2000, 0)):
            total = at30 + fast + 500
            rnd = random.Random(7)
            tr = [(1e3 * max(.3, rnd.gauss(10, 1)), 1e3 * max(1, rnd.gauss(15 if at30 <= k < at30 + fast else 26, 1))) for k in range(total)]
            r = rig.run(self.exe, 60, tr, sub=1, depth=3, inject=120, fg_from=120, stall_at=120, stall_us=380000, mult=2, nmid=1, submit_own=1, limit_us=33366.7,
                        fast_at=at30, fast_to=at30 + fast, fast_us=21700.0, load=load)
            part = range(at30 + 20, total - 20)
            self.assertEqual(sum(r.lag[k][3] > r.lag[k + 2][0] for k in part), 0, (at30, load))
            self.assertLess(max(r.lag[k][4] - r.lag[k][3] for k in part), .5, (at30, load))

    def test_one_thread(self):
        """The games of today, one thread for all: the same rule, and the picture is not worse."""
        steps, pics = ([], []), ([], [])
        for seed in (1, 2, 3):
            for gpu in (15.0, 24.0):
                for jitter in (.5, 2.0):
                    for q, s, p in zip((0, 1), steps, pics):
                        r = self.play(sub=0, gpu=gpu, jitter=jitter, seed=seed, submit_own=q)
                        s.append(r.m["step"]); p.append(r.m["pics"])
        self.assertLessEqual(statistics.mean(steps[1]), statistics.mean(steps[0]))
        self.assertGreaterEqual(statistics.mean(pics[1]), statistics.mean(pics[0]))

    def test_a_lock_the_game_keeps_by_itself(self):
        for hz in (60, 120):
            for fg in (0, 1):
                r = self.play(hz=hz, gpu=18.0, fg=fg, fg_from=120 * fg, fps_lock=30, submit_own=1)
                self.assertLess(r.late, .1)
                self.assertEqual(r.over, 0)
                self.assertAlmostEqual(r.m["fps"], 30.0, delta=.2)

    def test_a_lock_outlives_a_stretch_at_30(self):
        """A game that kept 30 for a while (logos, a cut scene, Unlock FPS before it works) and runs at 60 behind it: the player's lock holds it as ever."""
        for first, slow, total in ((0, 400, 900), (300, 700, 1500)):
            for hz, lock, fg in ((60, 45, 0), (60, 40, 0), (60, 30, 0), (60, 30, 1), (60, 45, 1), (120, 50, 1), (120, 40, 1), (120, 30, 1)):
                fps = []
                for own in (0, 1):
                    rnd = random.Random(3)
                    tr = [(1e3 * max(.3, rnd.gauss(6, .4)), 1e3 * max(1, rnd.gauss(9, .4))) for _ in range(total)]
                    at = dict(limit_us=33366.7, fast_at=slow, fast_to=total, fast_us=16683.3) if not first else dict(limit_us=16683.3, fast_at=first, fast_to=first + slow, fast_us=33366.7)
                    r = rig.run(self.exe, hz, tr, sub=1, depth=3, inject=120, fg=fg, fg_from=120 * fg, stall_at=120, stall_us=380000, mult=2, nmid=1, fps_lock=lock, submit_own=own, **at)
                    fps.append(rig.metrics(r, first + slow + 120, total - 20)["fps"])
                self.assertAlmostEqual(*fps, delta=.6, msg=str((first, hz, lock, fg)))

    def test_logos_at_30_do_not_make_a_30_game(self):
        """A game of 45 without a limit whose logos ran at 30: half a minute of play later it is held to its even pairs again, as ever."""
        for sub in (0, 1):
            total = 3400
            rnd = random.Random(3)
            tr = [(1e3 * max(.3, rnd.gauss(8, .4)), 1e3 * max(1, rnd.gauss(12, .4))) for _ in range(total)]
            r = rig.run(self.exe, 60, tr, sub=sub, depth=3, inject=120, fg_from=120, stall_at=120, stall_us=380000, mult=2, nmid=1, submit_own=1, limit_us=33366.7, fast_at=400, fast_to=total, fast_us=22222.0)
            early, late = rig.metrics(r, 500, 1000), rig.metrics(r, 400 + 55 * 32 + 200, total - 20)
            if sub: self.assertGreater(early["fps"], 40)                                   # let go behind the logos
            self.assertAlmostEqual(late["fps"], 30.0, delta=.3, msg=str(sub))
            self.assertGreater(late["pics"], 59.5, sub)

    def test_the_main_loop_takes_the_hold(self):
        for hz in (60, 120):
            for fg in (0, 1):
                for lock in (20, 25, 30, 45):
                    for own, gpu in ((16683.3, 9.0), (33366.7, 18.0)):
                        if lock * own > 1e6: continue                                       # slower than the lock by itself
                        r = self.play(hz=hz, own=own, gpu=gpu, cpu=8.0, fg=fg, fg_from=120 * fg, fps_lock=lock, submit_own=3, place=1)
                        what = (hz, fg, lock, own, r.m)
                        self.assertAlmostEqual(r.m["fps"], min(lock, hz / 2) if fg else lock, delta=.3, msg=str(what))
                        self.assertLess(r.late, .1, what)
                        self.assertLess(r.hold, 2.5, what)                                  # 120 Hz: the pair's place in the queue
                        self.assertEqual((r.over, r.end["lost"]), (0, 0), what)

    def test_a_wait_that_does_not_slow_the_game(self):
        """Another thread hears of the display, nobody waits for it: the lock works as without the flag."""
        for lock in (20, 45):
            r = self.play(own=16683.3, gpu=9.0, cpu=8.0, fg=0, fg_from=0, fps_lock=lock, submit_own=3, place=2)
            self.assertAlmostEqual(r.m["fps"], lock, delta=.3)
            self.assertGreater(r.hold, 15)

    def test_no_hold_at_all(self):
        for hz, own in ((60, 33366.7), (120, 33366.7), (60, 16683.3)):
            r = self.play(hz=hz, own=own, gpu=9.0, cpu=8.0, submit_free=1, fps_lock=20)
            self.assertEqual((round(r.hold, 3), round(r.late, 3), r.over, r.end["over"], r.end["lost"]), (0, 0, 0, 0, 0), (hz, own))
            self.assertGreater(r.m["fps"], 29.5)                                           # there is no FPS lock then

    def test_wiring(self):
        # no file: a game that has run well under the hold keeps it, unless its last stop was under one; every other game gets the rule
        self.assertRegex(MAIN, r'const int stop = sh_stop_last\(\);\s+if \(!flag_fd_text\(sceKernelOpen\(LOG_DIR "/submit_hold", 0, 0\), t, sizeof\(t\)\) \|\| !t\[0\]\) \{\s+'
                               r"const int well = warm_held\(\);\s+t\[0\] = well && !stop \? '2' : '1';\s+if \(well && stop\) \{[^}]*warm_write\(p, 0\); \}[^}]*\}\s+"
                               r"cv_no_wait = t\[0\] == '0';\s+g_submit_free = cv_no_wait \? 2 : 0;\s+g_submit_there = t\[0\] == '3';\s+g_submit_own = g_submit_there \|\| t\[0\] == '1';")
        self.assertEqual(len(re.findall(r"\bg_submit_own = ", MAIN)), 1)
        self.assertEqual(len(re.findall(r"\bg_submit_free = ", MAIN)), 2)
        self.assertIn("if (g_submit_own) {\n        there = g_submit_there && sh_frame(", MAIN)   # without the flag: 0, nothing is counted
        self.assertIn("if (!g_submit_there) return;", (SRC / "submit_hold_ps4.h").read_text(encoding="utf-8"))   # "1": no slot of the game is touched
        load = MAIN[MAIN.index("plugin_load(s32 argc"):]
        self.assertLess(load.index("crash_old_snapshot();"), load.index("const int stop = sh_stop_last();"))   # the title is known
        self.assertIn("if (g_submit_own && (g_sh_stop = stop)) {\n            g_own_pace.own = 1;", MAIN)
        facts = (SRC / "crash_facts.h").read_text(encoding="utf-8")
        self.assertIn("sh_stop_kind(scePthreadGetthreadid() == g_cf_flip_tid, g_sh_held_at, us, g_sh_held_kind, g_sh_stop)", facts)
        self.assertEqual(len(re.findall(r"g_sh_held_at = ", MAIN)), 3)      # the pacers before the submit, the lock, PHASE60
        self.assertLess(load.index("g_submit_own = "), load.index("sh_boot();"))
        self.assertLess(load.index("hzw_boot();"), load.index("fo_boot();"))
        self.assertLess(load.index("fo_boot();"), load.index("sh_boot();"))                  # the last one in the slot calls the one before
        un = load[load.index("sh_unload();"):]
        self.assertLess(un.index("fo_unload();"), un.index("hzw_unload();"))


if __name__ == "__main__":
    unittest.main()
