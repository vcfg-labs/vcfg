#!/usr/bin/env python3
"""PRES-2, the slot planner (slot_plan.h, main.c slotplan_*): how many refreshes a pair spans and how many of them get a
generated frame, decided per real frame. The real code on the virtual console of cadence_rig.py.

  python test_slot_plan.py                 the checks
  python test_slot_plan.py --table         today's pacer (x2, x3, x4) against the planner on the synthetic traces

Columns: fps = real frames per second (a fixed multiplier holds the game to its own grid, the planner does not), pics =
different pictures per second, lat = mean picture age, loc = rms of (shown time - content time) around its 0.5 s mean,
step = rms of (screen step - content step) between two pictures, hold = longest time one picture stayed, in refreshes.
"""
import collections
import math
import pathlib
import random
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cadence_rig as rig   # noqa: E402
import test_cadence_table as pinned   # noqa: E402

N, FIRST = 1500, 300
COST = dict(c1=5200, c2=4000, c3=6650)
AUTO = dict(mult=5, nmid=4, slotplan=4, **COST)
OWN30, OWN60 = dict(limit_us=33366.7), dict(limit_us=16683.3)


def trace(kind, a, b=0.0, gpu=6000.0, seed=3):
    """Per frame (ms of the game's own time, GPU us): const a | jit a +- b | sweep a..b fps in 4 s | spike a, 1 of 45 x 1.5."""
    r, t, out = random.Random(seed), 0.0, []
    for k in range(N):
        ms = {"const": lambda: a, "jit": lambda: max(9.0, r.gauss(a, b)),
              "sweep": lambda: 1000.0 / ((a + b) / 2 + (b - a) / 2 * math.sin(2 * math.pi * t / 4000)),
              "spike": lambda: a * (1.5 if k % 45 == 20 else 1.0)}[kind]()
        t += ms
        out.append((ms * 1000.0, gpu))
    return out


STEADY = [("30 fps", trace("const", 33.3667)), ("40 fps", trace("const", 25.025)), ("60 fps", trace("const", 16.6833)),
          ("24 fps", trace("const", 41.7))]
UNEVEN = [("45 fps", trace("const", 1000 / 45)), ("50 fps", trace("const", 20.0)), ("37 ms", trace("const", 37.0)),
          ("33.4 +- 1 ms", trace("jit", 33.3667, 1)), ("33.4 +- 3 ms", trace("jit", 33.4, 3)), ("22.2 +- 2 ms", trace("jit", 22.2, 2)),
          ("ramp 25-60 fps", trace("sweep", 25, 60)), ("ramp 25-35 fps", trace("sweep", 25, 35)),
          ("30 fps, spikes", trace("spike", 33.3667)), ("60 fps, spikes", trace("spike", 16.6833))]


def measure(exe, tr, hz=120, **kw):
    r = rig.run(exe, hz, tr, **kw)
    m = rig.metrics(r, FIRST, N - 10)
    ps = rig.pairs(r, FIRST, N - 10)
    m["n"] = collections.Counter(n for n, _ in ps)
    m["m"] = collections.Counter(len(x) for _, x in ps)
    m["run"] = r
    return m


def fixed(exe, tr, mult):
    return measure(exe, tr, mult=mult, nmid=4, **COST)


def table(exe) -> str:
    out = [f"{'game':15s} {'pacing':8s} {'fps':>5s} {'pics':>6s} {'lat':>6s} {'loc':>5s} {'step':>5s} {'hold':>4s}  pairs by refreshes"]
    for name, tr in STEADY + UNEVEN:
        for pac, m in [(f"x{k}", fixed(exe, tr, k)) for k in (2, 3, 4)] + [("planner", measure(exe, tr, **AUTO))]:
            ns = " ".join(f"{n}:{c / sum(m['n'].values()):.0%}" for n, c in sorted(m["n"].items()))
            out.append(f"{name:15s} {pac:8s} {m['fps']:5.1f} {m['pics']:6.1f} {m['lat']:6.1f} {m['loc']:5.2f} {m['step']:5.2f} "
                       f"{m['maxhold']:4d}  {ns}{'  (every 2nd frame native)' if m['run'].end['busy'] > N // 5 else ''}")
    return "\n".join(out) + "\n"


class TestSlotPlan(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.exe = rig.build()

    def test_off_is_todays_cadence(self) -> None:
        """The flag file alone (a fixed multiplier) and Auto alone (no file) change nothing: flip for flip."""
        for name, hz, load, kw in pinned.SCENES:
            tr = [load] * 400
            today = rig.run(self.exe, hz, tr, **kw)
            self.assertEqual(today.shown, rig.run(self.exe, hz, tr, **dict(kw, slotplan=4)).shown, name + ", flag file only")
            x2 = rig.run(self.exe, hz, tr, **dict(kw, mult=2))
            self.assertEqual(x2.shown, rig.run(self.exe, hz, tr, **dict(kw, mult=5)).shown, name + ", Auto without the file")
            if kw["nmid"] < 3 or hz < 100 or not kw.get("canvas", 1):   # the planner cannot run there: Auto stays x2
                self.assertEqual(x2.shown, rig.run(self.exe, hz, tr, **dict(kw, mult=5, slotplan=4)).shown, name + ", Auto")

    def test_steady_games_get_the_fixed_patterns(self) -> None:
        for fps, limit, n in (("30", 33366.7, 4), ("40", 25025.0, 3), ("60", 16683.3, 2)):
            for vout in (0, 1):
                m = measure(self.exe, [(5000.0, 3000.0)] * N, **AUTO, vout=vout, limit_us=limit)
                self.assertEqual((set(m["n"]), set(m["m"])), ({n}, {n - 1}), f"{fps} fps, vout {vout}")
                self.assertLess(m["loc"], 0.05, f"{fps} fps")
                want = [k / n for k in range(1, n)]
                for _, mids in rig.pairs(m["run"], FIRST, N - 10):
                    self.assertTrue(all(abs(t - w) < 0.001 for (_, t), w in zip(mids, want)), (fps, mids))

    def test_no_worse_than_any_fixed_multiplier_on_steady_games(self) -> None:
        for name, tr in STEADY:
            p = measure(self.exe, tr, **AUTO)
            for k in (2, 3, 4):
                f = fixed(self.exe, tr, k)
                if f["fps"] > p["fps"] - 0.2 and f["pics"] > p["pics"] - 0.2:
                    self.assertLessEqual(p["loc"], f["loc"] + 0.05, f"{name} against x{k}")
                self.assertGreaterEqual(p["fps"], f["fps"] - 0.1, f"{name} against x{k}")

    def test_better_on_uneven_games(self) -> None:
        for name, tr in UNEVEN:
            p, f = measure(self.exe, tr, **AUTO), {k: fixed(self.exe, tr, k) for k in (2, 3, 4)}
            # nobody else shows as many real frames with a smaller error, and no fixed multiplier shows more of them
            for k, m in f.items():
                self.assertGreaterEqual(p["fps"], m["fps"] - 0.1, f"{name}, x{k}")
                if m["fps"] >= p["fps"] - 0.2:
                    self.assertGreaterEqual(p["pics"], m["pics"] - 0.2, f"{name}, x{k}")
                    if m["pics"] >= p["pics"] - 0.2:
                        self.assertLessEqual(p["loc"], m["loc"] + 0.02, f"{name}, x{k}")
            self.assertGreaterEqual(p["pics"], 107.0, name)
            self.assertLess(p["loc"], 2.9, name)       # the 8.34 ms grid alone: 2.4 for a frame at a random place on it

    def test_hysteresis(self) -> None:
        """The steady span moves only when the average leaves 3/4 refresh (1/2 + SP_HYST) around it."""
        vb = rig.VB_US[120]
        steps = [(4.0, 4), (3.35, 4), (3.15, 3), (3.65, 3), (3.85, 4), (2.6, 3), (3.4, 3), (2.15, 2), (2.65, 2), (2.85, 3)]
        tr = [(s * vb, 3000.0) for s, _ in steps for _ in range(100)]
        r = rig.run(self.exe, 120, tr, **AUTO)
        for i, (s, want) in enumerate(steps):
            got = {g[3] for g in r.game[i * 100 + 40:(i + 1) * 100]}
            self.assertEqual(got, {want}, f"{s} refreshes per frame (step {i})")
        # noise of half a refresh around 4 and around the very border between 3 and 4 (42 s): no flapping of the steady span
        for ms, sigma, most in ((33.3667, 4.0, 0), (29.2, 2.0, 5)):
            em = [g[3] for g in rig.run(self.exe, 120, trace("jit", ms, sigma), **AUTO).game[60:]]
            self.assertLessEqual(sum(a != b for a, b in zip(em, em[1:])), most, f"{ms} +- {sigma} ms")

    def test_never_more_frames_than_buffers(self) -> None:
        for nmid, most in ((3, 2), (4, 3)):
            for name, tr in STEADY + UNEVEN:
                r = rig.run(self.exe, 120, tr, **dict(AUTO, nmid=nmid))
                self.assertLessEqual(max(len(m) for _, m in rig.pairs(r, 1, N - 4)), most, name)
                self.assertEqual(r.end["over"], 0, f"{name}: more than 6 flips queued")
                ref = rig.run(self.exe, 120, tr, mult=nmid, nmid=nmid, **COST).end["stall_us"]
                self.assertLessEqual(r.end["stall_us"], max(ref, 100 * N), f"{name}: the GPU waits for a buffer that is still on screen")

    def test_the_file_and_the_governor_cap_the_multiplier(self) -> None:
        for kw in (dict(slotplan=3), dict(tier=1)):
            m = measure(self.exe, STEADY[0][1], **dict(AUTO, **kw))
            self.assertEqual((set(m["m"]), set(m["n"])), ({2}, {4}), kw)

    def test_the_game_keeps_its_own_rate(self) -> None:
        for name, tr in STEADY + UNEVEN:
            own = 1e6 * (N - 10 - 1 - FIRST) / sum(max(c, 16683.3) for c, _ in tr[FIRST + 1:N - 10])
            self.assertGreaterEqual(measure(self.exe, tr, **AUTO)["fps"], 0.985 * own, name)
        # a game that asked VideoOut for 30 fps, or the player's 30 lock, keeps that cap: x4
        for kw in (dict(game_rate=1), dict(fps_lock=30)):
            m = measure(self.exe, [(10000.0, 6000.0)] * N, **AUTO, **kw)
            self.assertAlmostEqual(m["fps"], 29.97, delta=0.05)
            self.assertEqual(set(m["m"]), {3})

    def test_the_governor_sees_no_change(self) -> None:
        """cv_gov_sample starts its windows again when the pair class changes: never on a planner decision."""
        r = rig.run(self.exe, 120, dict(UNEVEN)["ramp 25-60 fps"], **AUTO)
        self.assertGreater(len({len(m) for _, m in rig.pairs(r, FIRST, N - 10)}), 2)
        self.assertEqual(r.end["gov"], 0)

    def test_the_60_fps_class_is_steady(self) -> None:
        """g_hfr_60_regime is what tells the governor "a native-60 game" (REACH, cv_gov_own60; a change restarts its windows).
        It does not flap with the plan's own span at 45..55 fps, and it leaves when the game falls to 30."""
        for fps in (45, 47, 50, 53, 55):
            for sigma in (0, 2, 5):
                r = rig.run(self.exe, 120, trace("jit", 1000 / fps, sigma), **AUTO)
                self.assertLessEqual(r.end["reg_changes"], 1, (fps, sigma))
        r = rig.run(self.exe, 120, trace("const", 16.7)[:700] + trace("const", 33.4)[:800], **AUTO)
        self.assertEqual((r.end["reg_changes"], r.end["regime"]), (2, 0))

    def test_a_long_gpu_frame_does_not_cost_generated_frames(self) -> None:
        """30 fps, 18-22 ms of the game's own GPU work, begun before the hook (CUSA08519): the frame is handed over while 4
        flips of the pair before are queued, VideoOut takes 6, and pairs of 1 (2) and 3 generated frames took turns: 30 + 54
        per second on the console, 30 + 90 with a fixed x4."""
        def load(cpu, gpu, jc, jg, n=1100):
            r = random.Random(5)
            return [(max(300.0, r.gauss(cpu, jc)), max(500.0, r.gauss(gpu, jg))) for _ in range(n)]
        own = dict(nmid=4, c1=5200, c2=6000, c3=6700, early=1)
        for gpu, jg in ((18000, 500), (18000, 3000), (22000, 1500), (22000, 3000)):
            for name, cpu, jc, kw in (("30 lock", 600, 100, dict(fps_lock=30)), ("30 lock", 12000, 1000, dict(fps_lock=30)),
                                      ("own limiter", 5000, 800, dict(limit_us=33333.3)), ("own limiter", 16500, 1500, dict(limit_us=33333.3)),
                                      ("2 buffers", 600, 100, dict(fps_lock=30, nbuf=2))):
                if name == "2 buffers" and jg > 1500:
                    continue        # its GPU work starts when the last picture leaves: 22 + 7 +- 3 ms do not fit 33 every time
                with self.subTest(game=name, cpu=cpu, gpu=gpu, jitter=jg):
                    r = rig.run(self.exe, 120, load(cpu, gpu, jc, jg), mult=5, slotplan=4, **own, **kw)
                    m = rig.metrics(r, 300, 1090)
                    self.assertAlmostEqual(m["fps"], 30.0, delta=0.1)
                    self.assertGreater(m["pics"] - m["fps"], 89.5)
                    self.assertLess(m["loc"], 0.8)
                    self.assertEqual(r.end["over"], 0)

    def test_waiting_for_room_is_given_up_when_the_game_pays_for_it(self) -> None:
        """No limiter and no lock: every ms in the hook is a ms of the game. It is tried, for longer and longer pauses."""
        r = random.Random(5)
        for cpu, fps in ((33000, 30.3), (28000, 35.7)):
            tr = [(r.gauss(cpu, 500), r.gauss(18000 if cpu > 30000 else 10000, 1000)) for _ in range(3000)]
            m = rig.metrics(rig.run(self.exe, 120, tr, mult=5, slotplan=4, nmid=4, c1=5200, c2=6000, c3=6700, early=1), 300, 2990)
            self.assertGreater(m["fps"], fps - 0.3)

    def test_the_236_tier_never_takes_turns_with_the_net(self) -> None:
        """Without game vectors the 2.36 tier makes pairs of one; each entry is cold (one repeated frame)."""
        r = rig.run(self.exe, 120, trace("jit", 16.0, 0.5, gpu=4000.0), **dict(AUTO, c236=1, c1=3000), **OWN60)
        self.assertGreater(r.end["c236"], N - 20)
        self.assertLessEqual(r.end["c236_in"], 1)
        r = rig.run(self.exe, 120, dict(UNEVEN)["22.2 +- 2 ms"], **dict(AUTO, c236=1))
        self.assertLess(r.end["c236"], 20)
        r = rig.run(self.exe, 120, dict(UNEVEN)["ramp 25-60 fps"], **dict(AUTO, c236=1))
        self.assertLessEqual(r.end["c236_in"], 12)       # once per swing of the game's rate (9 swings of 4 s)


if __name__ == "__main__":
    if "--table" in sys.argv:
        sys.stdout.write(table(rig.build()))
    else:
        unittest.main()
