#!/usr/bin/env python3
"""Games that flip with sceVideoOutSubmitFlip when the GPU is through with a frame: the list of their next frame is in the ring by then, and
whatever we send in the hook lies behind it. With two display buffers that list waits for the very flip the hook holds back.

The cadence rig with such a game (eop=1) and the code of this tree:
  1. the counter alone (a frame without a generated one): the game goes on. 2.38-beta3 and beta4 let the GPU flip behind the counter's pass, and
     the game stood still for good at the first such frame (players' logs: CUSA00035 at flip 326, CUSA01069 at flip 122).
  2. vout_letgo.h by itself: what is a row, what ends it, how long the pauses are.
"""
import pathlib
import random
import shutil
import subprocess
import sys
import tempfile

import cadence_rig as rig

ROOT = pathlib.Path(__file__).resolve().parents[2]
bad = 0


def check(ok, what):
    global bad
    bad += not ok
    print(("ok   " if ok else "FAIL ") + what)


def load(n, cpu, gpu, seed=5):
    r = random.Random(seed)
    return [(max(300, r.gauss(cpu, cpu * .05)), max(300, r.gauss(gpu, gpu * .05))) for _ in range(n)]


def rate(r, hz, first=4, last=-1):
    """What the screen shows, a second: frames of the game, generated ones."""
    c = {}
    for _, kind, vb, _ in r.shown:
        c.setdefault(vb // hz, [0, 0])[1 if kind else 0] += 1
    v = [c.get(k, [0, 0]) for k in range(max(c) + 1)][first:last]
    return tuple(sum(x[i] for x in v) / len(v) for i in (0, 1))


def play(exe, hz, trace, **kw):
    """None: the GPU never came to an end of its ring."""
    try:
        return rig.run(exe, hz, trace, vout=1, eop=1, nmid=4, c1=6900, copy=900, **kw)
    except subprocess.CalledProcessError as e:
        assert "the GPU hangs" in e.stdout, e.stdout[-300:]
        return None


GAMES = [  # buffers, frames ahead, CPU and GPU time of a frame, the game's own limit (us), what it makes by itself at 60 Hz
    (2, 2, 6000, 4000, 16683, 60.0), (2, 2, 8000, 22000, 33366, 30.0), (2, 2, 6000, 16000, 0, 52.0), (3, 3, 8000, 20000, 0, 50.0)]


def counter(exe):
    for hz in (60, 120):
        for nbuf, depth, cpu, gpu, lim, _ in GAMES + [(3, 2, 8000, 14000, 33366, 30.0), (3, 2, 8000, 14000, 0, 60.0)]:
            t = load(500, cpu, gpu)
            kw = dict(depth=depth, limit_us=lim, nbuf=nbuf)
            alone, off, on, pairs = (play(exe, hz, t, **kw, **x) for x in (dict(fg=0), dict(fg=0, plate=300), dict(plate=300), {}))
            what = f"{hz} Hz, {nbuf} buffers, {depth} ahead, CPU {cpu / 1000:.0f} GPU {gpu / 1000:.0f} limit {lim / 1000:.0f}"
            check(off is not None and on is not None, what + ": the counter alone never stops the game")
            if off and on:
                a, b, c, d = (rate(x, hz)[0] for x in (alone, off, on, pairs))
                check(b > a - 1.5, f"{what}: {b:.1f} fps with the counter, {a:.1f} without")
                check(c > d - 1.5, f"{what}: with generation on {c:.1f}, {d:.1f}")


RULE = r"""
#include <stdio.h>
#include "vout_letgo.h"
static int bad;
#define CHECK(c) do { if (!(c)) { bad++; printf("line %d: %s\n", __LINE__, #c); } } while (0)
#define S 1000000ull
static uint64_t now = 5 * S;
static int late(VoLetgo *s, int n, uint32_t us) { int r = 0; for (int i = 0; i < n; i++) { now += us; r += vl_waited(s, now, us, 0, 1, 0u); } return r; }
int main(void)
{
    VoLetgo s = { 0 };
    CHECK(!late(&s, 7, 16700) && !vl_paused(&s) && late(&s, 1, 16700) == 1 && vl_paused(&s) && s.dark && !s.slow);   /* eight in a row */
    uint64_t t = now;
    CHECK(!late(&s, 50, 0) && s.until == t + 60 * S);                                    /* nothing counts in a pause */
    CHECK(!vl_over(&s, t + 60 * S - 1) && vl_over(&s, t + 60 * S) && !vl_paused(&s) && s.dark && !vl_over(&s, t + 61 * S));
    for (int i = 0; i < 4; i++) {                                                        /* and again: 120, 240, 240, 240 s */
        CHECK(late(&s, 8, 16700) == 1 && s.until - now == (i ? 240u : 120u) * S);
        now = s.until; CHECK(vl_over(&s, now));
    }
    CHECK(!vl_waited(&s, now, 900, 1, 1, 0u) && !s.dark);                                /* one in time: the words go */
    CHECK(late(&s, 8, 16700) == 1 && s.until - now == 240 * S);                          /* ... in time for less than a minute: the long pause stays */
    now = s.until; vl_over(&s, now); vl_waited(&s, now, 900, 1, 1, 0u); now += 60 * S;
    CHECK(late(&s, 8, 16700) == 1 && s.until - now == 60 * S);                           /* for a minute: from the first one again */
    s = (VoLetgo){ 0 };
    for (int i = 0; i < 1000; i++) { CHECK(!late(&s, 7, 16700)); vl_waited(&s, now, 5000, 1, 1, 0u); }   /* never eight in a row */
    s = (VoLetgo){ 0 };
    for (int i = 0; i < 100; i++) CHECK(!vl_waited(&s, now += 50000, 16700, 0, 0, 0u));  /* a loading screen says nothing */
    CHECK(!late(&s, 7, 16700) && !vl_waited(&s, now, 16700, 0, 0, 0u) && late(&s, 1, 16700) == 1);   /* ... nor does it end a row */
    s = (VoLetgo){ 0 };
    CHECK(!late(&s, 2, 520000) && late(&s, 1, 520000) == 1 && s.slow);                   /* half a second each: three are enough */
    s = (VoLetgo){ 0 }; CHECK(!late(&s, 1, 3000000) && !late(&s, 1, 3000000));           /* one long stop of the game, or two, are not */
    s = (VoLetgo){ 0 }; CHECK(!late(&s, 7, 16700));                                      /* a lighter tier has its own row, once each */
    for (int i = 0; i < 7; i++) CHECK(!vl_waited(&s, now, 16700, 0, 1, 1u));
    int r = 0; for (int i = 0; i < 9 && !r; i++) r = vl_waited(&s, now, 16700, 0, 1, (uint32_t)(i & 1)) * (i + 1);
    CHECK(r == 1);                                                                       /* to and fro does not begin it again */
    s = (VoLetgo){ 0 }; CHECK(!late(&s, 1, 0xFFFFFFFFu) && !late(&s, 1, 0xFFFFFFFFu) && s.lost_us == 0xFFFFFFFFu);
    printf(bad ? "%d wrong\n" : "all right\n", bad);
    return bad != 0;
}
"""


def rule():
    with tempfile.TemporaryDirectory() as d:
        c, exe = pathlib.Path(d, "t.c"), pathlib.Path(d, "t.exe")
        c.write_text(RULE, encoding="utf-8")
        subprocess.run([shutil.which("clang") or shutil.which("cc"), "-O1", "-Wall", "-Werror", "-I" + str(ROOT / "classic/source"), str(c), "-o", str(exe)], check=True)
        r = subprocess.run([str(exe)], capture_output=True, text=True)
    check(r.returncode == 0, "the rule: " + r.stdout.strip())


if __name__ == "__main__":
    rule()
    exe = rig.build()
    counter(exe)
    print("FAILED: %d" % bad if bad else "PASS test_vout_letgo")
    sys.exit(bad != 0)
