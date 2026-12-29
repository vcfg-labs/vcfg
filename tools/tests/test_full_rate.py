#!/usr/bin/env python3
"""FPS lock 120 (pace_policy.h FPS_LOCK_FREE, full_rate.h): at 100 / 120 Hz a game may go as fast as the display.

1. The rule of full_rate.h as it is, window by window: the first look, a game that makes the rate, one that does not, one with a limit of
   its own, a menu and play, a loading; and the most that a game made to upset it can bring about in an hour.
2. The virtual console of cadence_rig.py: without generated frames 120 lets the game go to 100 and 120, is 60 at 60 Hz, and nobody else
   sees a difference; with them a light game is left alone, a heavy one gets the pairs of today, a menu at 120 and play at 45 change
   once each way, a scene of 90 fps does not go to and fro. The look at the game under the pairs needs no pairs of its own: x2, x3, x4,
   Auto, two buffers, the classic path.
3. The flip rate of the display (LOG_DIR/lock_rate): 60 at 120 Hz is one, 120 is none.
Then broken copies have to fail.
"""
import collections
import concurrent.futures
import math
import pathlib
import random
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cadence_rig as rig       # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
MAIN = (SRC / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")

CORE = r"""
#include <stdio.h>
#include "full_rate.h"
int main(void)
{
    FullRate f = { 0 };
    FullIn in;
    while (scanf("%d %d %u %u %u", &in.can, &in.skip, &in.hz, &in.fps10, &in.alone_us) == 5) {
        const int r = full_rate_step(&f, &in);
        if (r != f.alone) return 3;
        printf("%d %d %u\n", f.alone, f.look, f.pause);
        fflush(stdout);
    }
    return 0;
}
"""


def cc(src: pathlib.Path, code: str, name: str) -> pathlib.Path:
    exe = src / (name + ".exe")
    (src / (name + ".c")).write_text(code, encoding="utf-8")
    subprocess.run([shutil.which("clang") or "cc", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-D_CRT_SECURE_NO_WARNINGS",
                    f"-I{src}", str(src / (name + ".c")), "-o", str(exe)], check=True)
    return exe


class Rule:
    """full_rate_step against a game. own(t): what the game makes alone at t seconds, fps; under pairs it makes the pairs' rate at most.
    needs(t): the time it shows to need under the pairs, us (default: what own says)"""

    def __init__(self, exe, hz=120, mult=2):
        self.exe, self.hz, self.mult = exe, hz, mult

    def play(self, seconds, own, needs=None, skip=lambda t: 0, can=lambda t: 1):
        p = subprocess.Popen([str(self.exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        got, was, now = [], 0, 0                                         # alone in the window before, and in this one
        for i in range(int(seconds * 2)):
            t = i / 2
            a, pairs = own(t), min(own(t), self.hz / self.mult)
            fps = (a if now else pairs) if now == was else (a + pairs) / 2   # the window in which it changed is half of each
            need = 0 if now else (needs(t) if needs else 1e6 / a)
            p.stdin.write(f"{can(t)} {skip(t)} {self.hz} {round(fps * 10)} {round(need)}\n")
            got.append(tuple(int(x) for x in p.stdout.readline().split()))
            was, now = now, got[-1][0]
        p.stdin.close()
        p.wait()
        return got


def changes(got):
    return sum(a[0] != b[0] for a, b in zip(got, got[1:]))


def rule(exe) -> list:
    bad = []

    def check(ok, what):
        if not ok:
            bad.append(what)
    for hz in (120, 100):
        r = Rule(exe, hz)
        g = r.play(600, lambda t: hz * 0.985)
        check(all(x[0] for x in g) and not g[-1][1] and g[3][1] == 0, f"{hz}: a light game is left alone after a look of 1.5 s: {g[:6]}")
        g = r.play(600, lambda t: hz * 0.375)
        check(changes(g) == 1 and [x[0] for x in g[:5]] == [1, 1, 1, 0, 0], f"{hz}: a heavy game is looked at once: {g[:6]}")
        g = r.play(3600, lambda t: hz * 0.5, needs=lambda t: 4700)      # a limit of its own, and the measure does not see it
        looks = changes(g) // 2
        check(3 <= looks <= 9 and sum(x[0] for x in g) <= 3 * (looks + 2), f"{hz}: a game with a limit at half the rate: {looks} looks in an hour, {sum(x[0] for x in g)} windows")
        g = r.play(3600, lambda t: hz * 0.75, needs=lambda t: 6000)     # not half: there may be more at another place
        check(changes(g) // 2 <= 13, f"{hz}: a game at three quarters whose need looks small: {changes(g) // 2} looks in an hour")
        g = r.play(3600, lambda t: hz * 0.75)                            # the need as it is: nothing to look for
        check(changes(g) == 1, f"{hz}: three quarters of the rate: {changes(g)} changes")
        # a menu at the display's rate, play at 45, the menu again
        g = r.play(180, lambda t: hz if t < 40 or t >= 120 else 45)
        first = next((i for i, x in enumerate(g) if not x[0]), 0) / 2
        back = next((i for i, x in enumerate(g) if i > 240 and x[0]), 0) / 2
        check(changes(g) == 2 and 42 <= first <= 44.5 and 121.5 <= back <= 124.5, f"{hz}: menu, play, menu: {changes(g)} changes, pairs at {first} s, alone at {back} s")
        # a dip of 2.5 s, one that stays above the lower line: nothing
        check(changes(r.play(120, lambda t: 60 if 50 <= t < 52.5 else hz)) == 0, f"{hz}: a short dip")
        check(changes(r.play(120, lambda t: hz * (0.88 if t > 20 else 1))) == 0, f"{hz}: between the two lines it stays")
        # a loading screen, slow or spinning, says nothing; the setting taken back ends it at once
        check(changes(r.play(120, lambda t: 20 if 30 <= t < 60 else hz, skip=lambda t: int(30 <= t < 60))) == 0, f"{hz}: a loading")
        g = r.play(120, lambda t: 700 if t < 30 else 45)
        check(changes(g) == 1 and not g[63][0], f"{hz}: a loading that spins is not the display's rate: {g[58:70]}")
        g = r.play(60, lambda t: hz, can=lambda t: int(20 <= t < 40))
        check([x[0] for x in g[36:44]] == [0] * 4 + [1] * 4 and not any(x[0] for x in g[81:]), f"{hz}: only while it is asked")
    # the worst a game can do: it makes the rate in every look and none behind it
    r = Rule(exe)
    state = {}

    def nasty(period):
        g = r.play(3600, lambda t: 120 if t % period < period * 0.4 else 80, needs=lambda t: 5000)
        state[period] = changes(g)
        return state[period]
    worst = max(nasty(p) for p in (3, 4, 5, 6, 8, 10, 15))
    check(worst <= 40, f"to and fro: {state} changes in an hour")
    # stretches at the rate that last 12 to 45 s, as a scene that swings around the two lines has them: longer pauses there too
    state.clear()
    for p in (20, 30, 45, 60, 75):
        state[p] = changes(r.play(3600, lambda t: 120 if t % p < p * 0.6 else 80, needs=lambda t: 5000))
    state["swing"] = changes(r.play(3600, lambda t: 110 + 15 * math.sin(t * 2 * math.pi / 20), needs=lambda t: 8000))
    check(max(state.values()) <= 40, f"a scene around the lines: {state} changes in an hour")
    return bad


def trace(*seg, seed=5):
    r = random.Random(seed)
    return [(max(300.0, r.gauss(c, c * 0.05)), max(300.0, r.gauss(g, g * 0.05))) for n, c, g in seg for _ in range(n)]


def seconds(r, hz):
    """(frames of the game, generated ones) on the screen in each second"""
    c = collections.defaultdict(lambda: [0, 0])
    for _, kind, vb, _ in r.shown:
        c[vb // hz][1 if kind else 0] += 1
    return [tuple(c[k]) for k in sorted(c)][:-1]


LIGHT, HEAVY = (4000, 2000), (8000, 21000)


def pacing(exe, full=True) -> list:
    bad = []

    def check(ok, what):
        if not ok:
            bad.append(what)

    def go(hz, tr, **kw):
        r = rig.run(exe, hz, tr, **(dict(nmid=4, c1=5200, c3=6650) | kw))
        return r, seconds(r, hz)
    for hz in (60, 100, 120):
        for vout in (0, 1):
            tr = trace((900, *LIGHT))
            for rate in (0, 1):
                r, s = go(hz, tr, fg=0, fps_lock=120, vout=vout, lock_rate=rate, rate_works=1)
                check(all(abs(a - hz) <= 1 and not b for a, b in s[1:]), f"no pairs, {hz} Hz, vout {vout}, lock_rate {rate}: {s}")
                q, s60 = go(hz, tr, fg=0, fps_lock=60, vout=vout, lock_rate=rate, rate_works=1)
                check(all(abs(a - 60) <= 2 for a, _ in s60[1:]), f"no pairs, {hz} Hz, 60 is still 60: {s60}")
                check({g[5] for g in q.game[5:]} == {1 if rate and hz == 120 else 0} and {g[5] for g in r.game[5:]} == {0}, f"the flip rate, {hz} Hz, {rate}")
                if hz == 60:
                    check((r.shown, r.game) == (q.shown, q.game), "at 60 Hz 120 is 60, to the frame")
    for hz in (100, 120):
        s = go(hz, trace((1500, *LIGHT)), fps_lock=120)[1]
        check(all(a >= hz - 1 and not b for a, b in s[2:]), f"a light game with generation on, {hz} Hz: {s}")
        check(all(abs(a - hz / 2) <= 1 and abs(b - hz / 2) <= 1 for a, b in go(hz, trace((600, *LIGHT)), fps_lock=60)[1][2:]), f"... and with 60 its pairs, {hz} Hz")
        s = go(hz, trace((900, *HEAVY)), fps_lock=120)[1]
        q = go(hz, trace((900, *HEAVY)), fps_lock=60)[1]
        check(all(abs(a - c) <= 2 and abs(b - d) <= 3 for (a, b), (c, d) in zip(s[5:-1], q[5:-1])), f"a heavy game gets today's pairs, {hz} Hz: {s} / {q}")
    if not full:
        return bad
    s = go(120, trace((1800, 4700, 1700)), fps_lock=120, limit_us=16683.0)[1]
    check(all(abs(a - 60) <= 1 and abs(b - 60) <= 1 for a, b in s[3:]), f"a limit of its own at 60: {s}")
    both = trace((900, *LIGHT), (700, *HEAVY), (2400, *LIGHT))
    for name, kw in (("x2", {}), ("x2, a dear canvas", dict(c1=8900)), ("x3", dict(mult=3)), ("x4", dict(mult=4)), ("Auto", dict(mult=5)), ("two buffers", dict(nbuf=2)), ("classic", dict(canvas=0, timer=1))):
        s = go(120, both, fps_lock=120, **kw)[1]
        gen = [b > 5 for _, b in s]
        check(sum(a != b for a, b in zip(gen[1:], gen[2:])) == 2 and s[-1] == (120, 0) and s[4] == (120, 0) and max(b for _, b in s) >= 30, f"menu, play, menu, {name}: {s}")
    for cpu, gpu in ((11000, 3000), (3000, 11000)):
        s = go(120, trace((3600, cpu, gpu)), fps_lock=120)[1]
        check(all(b > 50 for _, b in s[4:]), f"a game of 90 is not looked at again and again: {s}")
    for kw in (dict(vout=1), dict(force_fg=1)):                          # not its business: as with 60
        a, b = (go(120, trace((900, *LIGHT)), fps_lock=v, **kw)[1] for v in (120, 60))
        check(all(x[1] > 55 for x in a[2:]) and a[2:] == b[2:], f"{kw}: pairs as ever: {a} / {b}")
    if "static void free60_rest(" in MAIN:                                # Force FG at 60 Hz looks at the game too (free60.h): never both, and 120 is 60 there
        for tr in (trace((900, *LIGHT)), trace((900, 18000, 5000)), trace((700, *HEAVY)), trace((600, *LIGHT), (500, *HEAVY), (900, *LIGHT))):
            x, y = (rig.run(exe, 60, tr, fps_lock=v, force_fg=1, nmid=4, c1=5200) for v in (120, 60))
            check((x.shown, x.game) == (y.shown, y.game), "Force FG at 60 Hz: 120 is 60, to the frame")
        s = go(120, trace((3000, *LIGHT)), fps_lock=120, ff_on=900, ff_off=1800)[1]
        check(s[5] == (120, 0) and all(abs(a - 60) <= 1 and abs(b - 60) <= 1 for a, b in s[10:20]) and s[-1] == (120, 0), f"Force FG on and off at 120 Hz: {s}")
        r = rig.run(exe, 120, trace((2600, *LIGHT)), fps_lock=120, force_fg=1, hz2_at=900, nmid=4, c1=5200)
        t0 = r.game[900][1]
        kinds = [k for f, k, _, _ in r.shown if r.game[f][1] > t0 + 6e6]
        check(sum(k == 0 for k in kinds) > 300 and not any(kinds) and any(k for f, k, _, _ in r.shown if f < 900), "Force FG: pairs at 120 Hz, and the output back at 60: a game of 60 is left alone there")
    a, b = (go(120, trace((900, *LIGHT)), fps_lock=v, game_rate=1)[1] for v in (120, 60))
    check(a == b, f"a game that asked VideoOut for 30: 120 is 60: {a} / {b}")
    return bad


CORE_BROKEN = [
    ("no look", "f->run = f->alone = f->look = 1; return 1;", "f->run = 1; return 0;"),
    ("one window is enough", "#define FULL_LOOK   3u", "#define FULL_LOOK   2u"),
    ("gone with the first slow window", "#define FULL_LOW    6u", "#define FULL_LOW    1u"),
    ("no pause", "f->wait = f->pause;", "f->wait = 0u;"),
    ("10 s alone were right", "#define FULL_STAY   120u", "#define FULL_STAY   20u"),
    ("a limit of its own is looked at for ever", "f->pause = FULL_MOST;  // half", "f->pause = FULL_SOON;  // half"),
    ("the pause does not grow", "f->pause * 2u < FULL_MOST ? f->pause * 2u : FULL_MOST;\n    } else {", "FULL_WAIT;\n    } else {"),
    ("a loading counts", "    if (in->skip) return f->alone;\n", ""),
    ("spinning is fast", "    if (in->fps10 > in->hz * 12u) return 1; ", "    if (0) return 1; "),
    ("a look without a sign", "if (f->wait || f->room < FULL_ROOM) return 0;", "if (f->wait) return 0;"),
    ("it never ends", "    if (!in->can) { *f = (FullRate){ 0 }; return 0; }\n", "    if (!in->can) return f->alone;\n"),
]
RIG_BROKEN = [   # (name, file, what, instead)
    ("120 is 60", "main.c", "    if (lock > FPS_LOCK_MAX && (__atomic", "    if (lock > FPS_LOCK_MAX && (1 || __atomic"),
    ("a game of 30 too", "main.c", " || (g_game_flip_rate >= 1 && !g_cfg.uncap_auto))) lock = FPS_LOCK_MAX;", ")) lock = FPS_LOCK_MAX;"),
    ("under Force FG too", "main.c", "player_lock() > FPS_LOCK_MAX && !g_cfg.force_fg && n >", "player_lock() > FPS_LOCK_MAX && n >"),
    ("VideoOut's flips too", "main.c", "g_mbuf_state == 1 &&\n             g_vo_submit_flips <= g_flips;", "g_mbuf_state == 1;"),
    ("always, whatever the lock", "main.c", "    in.can = player_lock() > FPS_LOCK_MAX && !g_cfg", "    in.can = !g_cfg"),
    ("the measure takes the canvas for the game", "auto_mult.h", "gpu = in->gpu_us > less ? in->gpu_us - less : 0u, us", "gpu = in->gpu_us, us"),
    ("the game's GPU work is left out", "auto_mult.h", "us = in->own_us > gpu ? in->own_us : gpu;", "us = in->own_us;"),
]


def broken_rig(m) -> str:
    name, file, a, b = m
    with tempfile.TemporaryDirectory(prefix="full_") as td:
        dst = pathlib.Path(td) / "classic" / "source"
        shutil.copytree(SRC, dst)
        s = (dst / file).read_bytes().decode("utf-8").replace("\r\n", "\n")
        assert s.count(a) == 1, (name, s.count(a))
        (dst / file).write_bytes(s.replace(a, b).encode("utf-8"))
        return "" if pacing(rig.build(pathlib.Path(td))) else f"the broken copy \"{name}\" passes"


def main() -> None:
    fails = []
    head = (SRC / "full_rate.h").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="full_") as td:
        d = pathlib.Path(td)
        shutil.copy(SRC / "pace_policy.h", d)
        (d / "full_rate.h").write_text(head, encoding="utf-8")
        fails += rule(cc(d, CORE, "core"))
        if not fails:
            print("1 the rule: a look, the menu and play, a limit of its own, a loading, the worst case")
            for i, (name, a, b) in enumerate(CORE_BROKEN):
                assert head.count(a) == 1, (name, head.count(a))
                (d / "full_rate.h").write_text(head.replace(a, b), encoding="utf-8")
                if not rule(cc(d, CORE, f"b{i}")):
                    fails.append(f"the broken copy \"{name}\" passes")
    if MAIN.count("!__atomic_load_n(&g_fg60_hold, __ATOMIC_ACQUIRE);") != 2 or MAIN.count("full_rate_tick(cur_rfps, n);") != 1:
        fails.append("main.c: both hooks ask for the hold, tick() makes it")
    hooks = (SRC / "debug_hooks.h").read_text(encoding="utf-8")
    if MAIN.count("#define LEFT_ALONE() (full_state() == 1 || native60_blocks_fg() || free60_rests() || (vl_paused(&g_vl) && g_vl.dark))") != 1 or hooks.count("&& !left_alone) {") != 2 or MAIN.count("native60_blocks_fg() || full_state() == 1") != 1:
        fails.append("left alone: a crash is not charged to the late start or the Pro try, and nothing is searched")
    if not fails:
        fails += pacing(rig.build(ROOT))
    if not fails:
        print("2 the display's rate without pairs and with them, the pairs of today where they are needed")
        with concurrent.futures.ThreadPoolExecutor(2) as ex:
            fails += [x for x in ex.map(broken_rig, RIG_BROKEN) if x]
        print(f"{len(CORE_BROKEN) + len(RIG_BROKEN)} broken copies")
    for f in fails[:20]:
        print("FAIL:", f)
    print("test_full_rate:", "FAIL" if fails else "PASS")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
