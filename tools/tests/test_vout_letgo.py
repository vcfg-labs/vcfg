#!/usr/bin/env python3
"""Games that flip with sceVideoOutSubmitFlip when the GPU is through with a frame: the list of their next frame is in the ring by then, and
whatever we send in the hook lies behind it. With two display buffers that list waits for the very flip the hook holds back.

The cadence rig with such a game (eop=1) and the code of this tree:
  1. the counter alone (a frame without a generated one): the game goes on. 2.38-beta3 and beta4 let the GPU flip behind the counter's pass, and
     the game stood still for good at the first such frame (players' logs: CUSA00035 at flip 326, CUSA01069 at flip 122).
  2. vout_letgo.h by itself: what is a row, what ends it, how long the pauses are.
  3. generated frames that are never ready for their flip stop after eight, and the game runs as it does without us (it was held at 20 of 30 and 29
     of 52 fps for minutes); tried again after 1, 5, 20, 60, 120, 240 s; VideoOut hears the game's own flip rate meanwhile. A game whose pairs
     reach the screen gets every one of them, and one that has a heavy scene now and then most of them.
     The driver holds what we send for half a second (CUSA01069, and CUSA01715 with the 2.36 engine, where nobody waits for a pair: 1.9 fps): two tries
     a minute apart, then none in this start. A game that goes on with SubmitAndFlip has its pairs again.
  4. the words: the menu's row, the log, CHECK-UP's file.
  5. Upscaling and Sharpness (upscale.h) send a pass of their own there and waited 40 ms for it, every frame: the same rule.
"""
import pathlib
import random
import re
import shutil
import subprocess
import sys
import tempfile

import cadence_rig as rig
import host_cc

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
            t = load(1500, cpu, gpu)   # long enough for the tries after 1, 5 and 20 s to be a small part of it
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
    CHECK(!late(&s, 7, 16700) && !vl_paused(&s) && late(&s, 1, 16700) == 1 && vl_paused(&s) && !s.dark && !s.slow && s.until == now + 1 * S);   /* eight in a row: a second */
    now = s.until; CHECK(vl_over(&s, now) && !late(&s, 7, 16700) && late(&s, 1, 16700) == 1 && s.dark);     /* and at once again: 5 s, and the menu says so */
    uint64_t t = now;
    CHECK(!late(&s, 50, 0) && s.until == t + 5 * S);                                     /* nothing counts in a pause */
    CHECK(!vl_over(&s, t + 5 * S - 1) && vl_over(&s, t + 5 * S) && !vl_paused(&s) && s.dark && !vl_over(&s, t + 6 * S));
    static const uint32_t more[6] = { 20, 60, 120, 240, 240, 240 };
    for (int i = 0; i < 6; i++) {
        CHECK(late(&s, 8, 16700) == 1 && s.until - now == more[i] * S && !vl_ended(&s));
        now = s.until; CHECK(vl_over(&s, now));
    }
    CHECK(!vl_waited(&s, now, 900, 1, 1, 0u) && !s.dark);                                /* one in time: the words go */
    now += 9 * S; CHECK(late(&s, 8, 16700) == 1 && s.until - now == 240 * S);            /* ... in time for less than 10 s: the long pause stays */
    now = s.until; vl_over(&s, now); vl_waited(&s, now, 900, 1, 1, 0u); now += 10 * S;
    CHECK(late(&s, 8, 16700) == 1 && s.until - now == 1 * S && !s.dark);                 /* for longer: from the first one again */
    s = (VoLetgo){ 0 };
    for (int i = 0; i < 1000; i++) { CHECK(!late(&s, 7, 16700)); vl_waited(&s, now, 5000, 1, 1, 0u); }   /* never eight in a row */
    s = (VoLetgo){ 0 };
    for (int i = 0; i < 100; i++) CHECK(!vl_waited(&s, now += 50000, 16700, 0, 0, 0u));  /* a loading screen says nothing */
    CHECK(!late(&s, 7, 16700) && !vl_waited(&s, now, 16700, 0, 0, 0u) && late(&s, 1, 16700) == 1);   /* ... nor does it end a row */
    s = (VoLetgo){ 0 };
    CHECK(!late(&s, 2, 520000) && late(&s, 1, 520000) == 1 && s.slow && s.dark && s.until - now == 60 * S && !vl_ended(&s));   /* half a second each: three are enough, a minute at once */
    now = s.until; CHECK(vl_over(&s, now) && late(&s, 3, 520000) == 1 && vl_ended(&s) && vl_paused(&s) && s.dark);   /* and the same again: that was the last try */
    now += 100000 * S; CHECK(!vl_over(&s, now) && vl_paused(&s));
    vl_forget(&s); CHECK(!vl_paused(&s) && !s.dark && vl_ended(&s) && !vl_over(&s, now) && vl_paused(&s) && s.dark && s.slow);   /* not even when the player asks, or behind a film */
    s = (VoLetgo){ 0 }; late(&s, 3, 520000); now = s.until; vl_over(&s, now); vl_waited(&s, now, 900, 1, 1, 0u); now += 10 * S;
    CHECK(late(&s, 3, 520000) == 1 && !vl_ended(&s) && s.until - now == 60 * S);         /* in time for 10 s in between: from the first one again */
    s = (VoLetgo){ 0 }; late(&s, 3, 520000); now = s.until; vl_over(&s, now);
    CHECK(late(&s, 8, 16700) == 1 && s.until - now == 120 * S); now = s.until; vl_over(&s, now); CHECK(late(&s, 3, 520000) == 1 && !vl_ended(&s));   /* only one behind the other */
    s = (VoLetgo){ 0 }; late(&s, 8, 16700); vl_forget(&s); CHECK(!vl_paused(&s) && !vl_ended(&s) && !s.pauses);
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


def letgo(exe):
    for hz in (60, 120):
        for nbuf, depth, cpu, gpu, lim, _ in GAMES:
            t = load(4500, cpu, gpu)
            kw = dict(depth=depth, limit_us=lim, nbuf=nbuf)
            alone, r = play(exe, hz, t, fg=0, **kw), play(exe, hz, t, **kw)
            what = f"{hz} Hz, {nbuf} buffers, {depth} ahead, CPU {cpu / 1000:.0f} GPU {gpu / 1000:.0f} limit {lim / 1000:.0f}"
            if not r.end["miss"]:
                check(rate(r, hz)[1] > 29 and not r.end["letgo"], what + ": pairs reach the screen, nothing is let go")
                continue
            a, (b, mids) = rate(alone, hz, 32, 74)[0], rate(r, hz, 32, 74)          # between the tries at 28 and 88 s
            check(b > a - 0.3 and not mids, f"{what}: {b:.1f} fps, {a:.1f} without us")
            secs, own = ((x.game[-1][1] - x.game[0][1]) / 1e6 for x in (r, alone))
            check(secs - own < r.end["letgo"] * 8 * (0.0334 if hz > 60 else 0.0167) + r.end["letgo"] * 8 / hz, f"{what}: {secs - own:.1f} s of {secs:.0f} lost by the tries")   # a late frame: its deadline, and a refresh when the flip misses one by that
            steps = sum(secs > x for x in (0.3, 1.5, 7, 28, 89, 210))               # each pause begins some tenths of a second behind the end of the one before
            check(r.end["letgo"] in (steps, steps - 1) and r.end["miss"] == 8 * r.end["letgo"], f"{what}: {r.end['miss']} frames were tried, {r.end['letgo']} pauses")
    # 1, 5, 20, 60, 120 s: and the flip rate the game asked for (1: 30 a second) in all but the first, 0 while pairs are tried
    t = load(30 * 200, 8000, 22000)
    r = play(exe, 60, t, depth=2, limit_us=33366, nbuf=2, game_rate=1)
    check(r.end["letgo"] == 5 and r.end["miss"] == 40, f"200 s: {r.end['letgo']} pauses, {r.end['miss']} frames tried")
    own = [g[5] for g in r.game]
    turns = [round((r.game[i][1] - r.game[0][1]) / 1e6) for i in range(1, len(own)) if own[i] != own[i - 1]]
    check(set(own) == {0, 1} and own[0] == 0 and own[-1] == 1 and len(turns) == 7, f"VideoOut's flip rate changed at {turns} s")
    check(all(abs(a - b) <= 2 for a, b in zip(turns, (2, 7, 8, 28, 29, 89, 90))), "tried again after 1, 5, 20 and 60 s")
    # pairs that are late in a heavy scene of 4 s only, every 24 or 64 s: the longer pauses are for a game where they are never in time (develop: 24.8 and 28.4)
    for light, least in ((20, 19), (60, 26)):
        r = play(exe, 60, [(c, 36000 if i / 30 % (light + 4) >= light else g) for i, (c, g) in enumerate(load(7200, 8000, 14000))], depth=3, limit_us=33366, nbuf=3)
        check(rate(r, 60)[1] > least, f"a heavy scene of 4 s behind {light} s: {rate(r, 60)[1]:.1f} generated a second, {r.end['letgo']} pauses")
    # a frame takes the GPU 45 ms now and then. With two buffers that begins the circle in a game whose pairs are in time otherwise: a second without them ends it
    for nbuf, every, least in ((2, 150, 26), (3, 150, 28), (3, 30, 27)):
        t = [(c, 45000 if i % every == every - 1 else g) for i, (c, g) in enumerate(load(3000, 8000, 14000))]
        r = play(exe, 60, t, depth=2, limit_us=33366, nbuf=nbuf)
        own, mids = rate(r, 60)
        check(r.end["miss"] >= 3000 // every - 1 and own > 29.5 and mids > least and (nbuf == 2 or not r.end["letgo"]),
              f"{nbuf} buffers, one frame of {every} is long: {r.end['miss']} late, {r.end['letgo']} pauses, {own:.1f} + {mids:.1f} a second")
    # pairs that are ready for their flip: never a pause, whatever the load of the game
    for hz, nbuf, depth, (cpu, gpu, lim) in ((h, n, d, g) for h in (60, 120) for n in (2, 3) for d in (1, 2) for g in ((8000, 3000, 33366), (8000, 14000, 33366), (8000, 22000, 33366))):
        r = play(exe, hz, load(600, cpu, gpu), depth=depth, limit_us=lim, nbuf=nbuf)
        if not r.end["miss"]:
            own, mids = rate(r, hz)
            check(not r.end["letgo"] and mids > own - 0.5 > 24, f"{hz} Hz, {nbuf} buffers, {depth} ahead, GPU {gpu / 1000:.0f}: {own:.0f} + {mids:.0f} a second")


def held(exe):
    """The driver keeps every list of ours back for half a second."""
    kinds = {"canvas": {}, "2.36, nobody waits for the pair": dict(canvas=0, pair236=1), "canvas, in time behind the hold": dict(drv_always=1, depth=1),
             "generation off": dict(fg=0), "generation off, in time behind the hold": dict(fg=0, drv_always=1, depth=1)}
    for what, kind in kinds.items():
        for plate in (0, 300):
            if "fg" in kind and not plate: continue
            kw = {**dict(depth=2, nbuf=2, limit_us=0, plate=plate), **kind}
            t = load(4800, 6000, 16000)
            alone, r = play(exe, 60, t, **{**kw, "plate": 0, "fg": 0}), play(exe, 60, t, drv_hold=500000, **kw)
            at = [g[1] / 1e6 for g in r.game]
            stops = [round(b, 1) for a, b in zip(at, at[1:]) if b - a > 0.4]
            lost = at[-1] - at[0] - (alone.game[-1][1] - alone.game[0][1]) / 1e6
            check(r.end["letgo"] == (0 if "fg" in kw else 2) and at[-1] - at[0] > 90, f"half a second for each list, {what}{', the counter on' if plate else ''}: {len(stops)} stops of the game in {at[-1] - at[0]:.0f} s, two tries")
            check(len(stops) <= (16 if plate else 8) and max(stops) < 75 and lost < (9 if plate else 5), f"... the last one at {max(stops):.0f} s, {lost:.1f} s lost in all")


def films(exe):
    """Films and menus by VideoOut, the play by SubmitAndFlip: no pause goes over."""
    m = (ROOT / "classic/source/main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
    m = m[m.index("static int32_t flip_inner_ex(int has_wl"):m.index("#define OSD_VOUT_US")]
    src = "".join((ROOT / "classic/source" / x).read_text(encoding="utf-8") for x in ("main.c", "uncap_auto.h"))
    bits = [1] + [int(x) for x in re.findall(r"#define (?:\w+_HOLD_BIT|UA_PAUSE) (\d+)", src)]   # 1: fg60's, without a name
    check(len(bits) >= 4 and len(set(bits)) == len(bits) and all(b & (b - 1) == 0 for b in bits), f"every reason to hold generation has its own bit: {sorted(bits)}")
    check(m.count("vout_letgo_gnm();") == 1 and m.index("vout_letgo_gnm();") < m.index("&g_fg60_hold"), "the hook of SubmitAndFlip ends the pause before it reads the hold")
    kw = dict(limit_us=33366, nmid=4, nbuf=3, c1=6900, copy=900)
    for what, first, x in (("a first pause", 60, {}), ("a long one", 400, {}), ("no more tries", 2400, dict(drv_hold=500000, drv_always=1))):
        t = load(first, 8000, 14000) + load(1500, 8000, 8000)
        r = rig.run(exe, 60, t, vout=1, gnm_from=first, gnm_to=first + 900, **kw, **x)
        def made(a, b): return sum(1 for f, kind, _, _ in r.shown if kind and a <= f < b)
        check(r.end["letgo"] >= 1 and made(first + 10, first + 900) >= 880, f"{what} under VideoOut, then SubmitAndFlip: {made(first + 10, first + 900)} of 890 frames have their generated one")
        if x:
            n = r.end["letgo"]
            check(n == 2 and made(first + 910, first + 1500) == 0, "... and VideoOut again: still no more tries")


WORDS = r"""
#include <stdio.h>
#include <string.h>
#include "vcfg_session.h"
#define LR_CORE_ONLY
#include "opt_status.h"
#include "fg_state.h"
#include "last_run.h"
int main(void)
{
    OptState s; char d[128];
    memset(&s, 0, sizeof(s));
    s.framegen = s.started = s.mode8 = s.canvas_mode = s.fg_path = 1; s.nmid = 1; s.out_hz = 60; s.vo_late = 1;
    opt_row_detail(d, sizeof(d), OPT_ROW_FG, opt_fg(&s));
    printf("%s|%s|%s|", d, lr_why_word(opt_fg(&s).why), opt_fg_word(&s, opt_fg(&s)));
    FgsGate g = { 0, 0, 1, 0, 8, 1, 1, 1, 1, 1, 1, 1, 1 };
    printf("%s|", fgs_why_name(fgs_gate_why(&g)));
    g.vout_late = 0; printf("%s|", fgs_why_name(fgs_gate_why(&g)));
    s.vo_late = 0; printf("%d|", opt_fg(&s).st == OPT_ACTIVE);
    s.vo_late = 2; opt_row_detail(d, sizeof(d), OPT_ROW_FG, opt_fg(&s));
    printf("%s|%s|%s\n", d, lr_why_word(opt_fg(&s).why), opt_fg_word(&s, opt_fg(&s)));
    return 0;
}
"""


def words():
    with tempfile.TemporaryDirectory() as d:
        c, exe = pathlib.Path(d, "w.c"), pathlib.Path(d, "w.exe")
        c.write_text(WORDS, encoding="utf-8")
        inc = [f"-I{ROOT / x}" for x in ("classic/source", "overlay")]
        subprocess.run(host_cc.cmd("-O1", "-w", *inc, str(c), "-o", str(exe), posix=True), check=True)
        out = subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout.strip().split("|")
    check(out == ["FG: paused, frames come too late here", "late", "fg paused", "vout_late", "fg60_hold", "1",
                  "FG: off till restart: the game stalled", "stall", "fg inert"], "the words: " + " | ".join(out))
    check(len(out[0]) <= 38 and len(out[6]) <= 38, "they fit the menu's line")


UPS = r"""
#include <stdint.h>
#include <stdio.h>
#include "vout_letgo.h"
static uint64_t now = 1000000;
static uint64_t sceKernelGetProcessTime(void) { return now; }
static void sceKernelUsleep(uint32_t us) { now += us; }
#define lg(...) ((void)0)
static struct { int32_t handle; uint32_t fn, missed; } g_ups = { 7, 2, 0 };
static struct { int in; uint64_t at; uint32_t done; } g_shp;
static uint32_t g_flips, g_vo_submit_flips, sent; static uint64_t stamp[4], send_us; static int never, refused;
static void ups_place(void) {}
static int ups_idle(void) { return 0; }
static int shp_can(int32_t h, uint32_t i) { (void)h; (void)i; return 1; }
static uint64_t shp_room(uint32_t f) { (void)f; return 1; }
static volatile uint64_t *ups_send(uint32_t i) { (void)i; if (refused) return 0; now += send_us; sent++; stamp[3] = !never; return stamp; }
@FUNCS@
static int bad;
#define CHECK(c) do { if (!(c)) { bad++; printf("line %d: %s\n", __LINE__, #c); } } while (0)
static uint64_t run(int (*f)(int32_t, uint32_t), int frames, int *minus)   /* how long the game was held in so many frames of 33 ms */
{
    uint64_t held = 0; *minus = 0;
    for (int i = 0; i < frames; i++) { uint64_t t = now; int r = f(7, (uint32_t)i & 1u); *minus += r < 0; held += now - t; now += 33366; }
    return held;
}
int main(void)
{
    int m;
    for (int k = 0; k < 2; k++) {
        int (*f)(int32_t, uint32_t) = k ? shp_vout : ups_front_vout;
        g_vl_ups = (VoLetgo){ 0 }; sent = never = 0;
        CHECK(!run(f, 3000, &m) && !m && sent == 3000);                      /* through at once: nothing changes */
        never = 1; sent = 0;
        uint64_t held = run(f, 1800, &m);                                    /* a minute of never: four rows of eight (0, 1, 7 and 27 s), 40 ms each, not 1800 times */
        CHECK(held >= 1280000 && held < 1300000);
        CHECK(k ? sent == 32 && m == 32 : sent == 1800 && m == 1800);        /* Sharpness: the game's frame as it is. Upscaling: its picture is the one on the screen, so the pass goes out all the same */
        never = 0; now += 240000000ull; sent = 0;
        CHECK(!run(f, 100, &m) && !m && sent == 100);                        /* back when it is in time again */
        refused = 1; CHECK(!run(f, 100, &m) && m == (k ? 0 : 100)); refused = 0;   /* not sent: as before */
        g_vl_ups = (VoLetgo){ 0 }; send_us = 500000; sent = 0;                /* through, but the driver has kept it back for half a second: two tries for Sharpness */
        held = run(f, 4000, &m); send_us = 0;
        CHECK(k ? sent == 6 && held == 3000000 && vl_ended(&g_vl_ups) : sent == 4000); CHECK(!m);
    }
    CHECK(ups_front_vout(8, 0) == 0 && ups_front_vout(7, 2) == 0);
    printf(bad ? "%d wrong\n" : "all right\n", bad);
    return bad != 0;
}
"""


def upscaling():
    s = (ROOT / "classic/source/upscale.h").read_text(encoding="utf-8").replace("\r\n", "\n")
    code = rig.between(s, "static VoLetgo g_vl_ups;", "// The 2 MB for the changes") + rig.func(s, "static int shp_vout(")
    with tempfile.TemporaryDirectory() as d:
        c, exe = pathlib.Path(d, "u.c"), pathlib.Path(d, "u.exe")
        c.write_text(UPS.replace("@FUNCS@", code), encoding="utf-8")
        subprocess.run([shutil.which("clang") or shutil.which("cc"), "-O1", "-Wall", "-Werror", "-Wno-unused", "-I" + str(ROOT / "classic/source"), str(c), "-o", str(exe)], check=True)
        r = subprocess.run([str(exe)], capture_output=True, text=True)
    check(r.returncode == 0, "Upscaling and Sharpness: " + r.stdout.strip())


if __name__ == "__main__":
    rule()
    exe = rig.build()
    counter(exe)
    letgo(exe)
    held(exe)
    films(exe)
    words()
    upscaling()
    print("FAILED: %d" % bad if bad else "PASS test_vout_letgo")
    sys.exit(bad != 0)
