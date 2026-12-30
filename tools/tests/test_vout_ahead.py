#!/usr/bin/env python3
"""LOG_DIR/vout_ahead (vout_ahead.h, vout_ahead_ps4.h): in a game with two display buffers that sends the list of its next frame and calls the flip of this
one right behind it, our pass goes in front of that list.

The cadence rig with such a game (eop=2) and the code of this tree: the real rule, the real two halves of the flip hook on their own stack, the real route
from the pacer to the last flip.
  1. the rule by itself: what is a right prediction, what takes the passes back, what ends them.
  2. without the file the hooks do byte for byte what they do in a tree where nothing of this exists; "s" sends nothing ahead either.
  3. with it every pair reaches the screen where none does today, one canvas at a time, none late, and never one made of another picture.
  4. another buffer, two lists, a second thread, a list that draws the shown buffer, a canvas that is too long: no pair of that frame is shown, the game
     goes on, and vout_letgo.h takes over.
  5. the look at the list (gvlook.h), and the places of the calls in main.c.
  6. broken copies: each is caught by one of the checks above.
"""
import pathlib
import random
import re
import subprocess
import sys
import tempfile

import cadence_rig as rig
import host_cc

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
bad = 0


def check(ok, what):
    global bad
    bad += not ok
    print(("ok   " if ok else "FAIL ") + what)


def read(name):
    return (SRC / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def load(n, cpu, gpu, seed=5):
    r = random.Random(seed)
    return [(max(300, r.gauss(cpu, cpu * .05)), max(300, r.gauss(gpu, gpu * .05))) for _ in range(n)]


def rate(r, first=8, last=-1):
    c = {}
    for _, kind, vb, _ in r.shown:
        c.setdefault(vb // 60, [0, 0])[1 if kind else 0] += 1
    v = [c.get(k, [0, 0]) for k in range(max(c) + 1)][first:last]
    return tuple(sum(x[i] for x in v) / len(v) for i in (0, 1))


def play(exe, trace, **kw):
    """None: the game or the GPU never came to an end."""
    try:
        return rig.run(exe, 60, trace, **{**dict(vout=1, eop=2, nmid=1, nbuf=2, c1=6900, w1=3000, copy=900, limit_us=33366), **kw})
    except subprocess.CalledProcessError:
        return None


def raw(exe, trace, **kw):
    a = [f"{k}={v}" for k, v in {**dict(hz=60, vb_us=rig.VB_US[60], frames=len(trace), vout=1), **kw}.items()]
    p = subprocess.run([str(exe), *a], input="\n".join(f"{x:.3f} {y:.3f}" for x, y in trace), text=True, capture_output=True, timeout=120)
    return p.returncode, re.sub(r" wrong \d+ ah_st.*", "", p.stdout)


def compile_rig(change=None):
    """change: (file, old, new) in a copy of the harness."""
    s = rig.source(ROOT, True)
    for name in ("vout_ahead_ps4.h", "vout_ahead.h"):
        text = read(name).replace("#pragma once\n", "")
        if change and change[0] == name:
            assert text.count(change[1]) == 1, change
            text = text.replace(change[1], change[2])
        assert s.count(f'#include "{name}"') == 1, name
        s = s.replace(f'#include "{name}"', text)
    if change and change[0] == "rig":
        assert s.count(change[1]) == 1, change
        s = s.replace(change[1], change[2])
    d = pathlib.Path(tempfile.mkdtemp(prefix="ahead_"))
    (d / "r.c").write_text(s, encoding="utf-8")
    subprocess.run(host_cc.cmd("-O1", "-w", "-D_CRT_SECURE_NO_WARNINGS", "-I" + str(SRC), str(d / "r.c"), "-o", str(d / "r.exe"), posix=True), check=True)
    return d / "r.exe"


RULE = r"""
#include <stdio.h>
#include "vout_ahead.h"
static int bad;
#define CHECK(c) do { if (!(c)) { bad++; printf("line %d: %s\n", __LINE__, #c); } } while (0)
static uint64_t now = 1000000;
static int frame(VoAhead *s, int lists, int index, uint32_t gap, int tid) { now += 33000; for (int i = 0; i < lists; i++) va_list_in(s, now, tid, 2); now += gap; return va_flip_in(s, now, 7, index); }
static uintptr_t a, b; static int turns; static uint64_t keep;
static void VA_ABI other(void) { volatile uint64_t mine = 1; for (;;) { mine = mine * 3u + (uint64_t)turns; keep = mine; turns++; va_switch(&b, a); } }
int main(void)
{
    VoAhead s = { 0 };
    CHECK(frame(&s, 1, 0, 30, 7) == VA_NO_GUESS && frame(&s, 1, 1, 30, 7) == VA_NO_GUESS);
    for (int i = 0; i < 100; i++) CHECK(frame(&s, 1, i & 1, 30, 7) == VA_RIGHT && s.row == (uint32_t)i + 1u);
    CHECK(frame(&s, 1, 1, 30, 7) == VA_WRONG && !s.row && frame(&s, 1, 0, 30, 7) == VA_NO_GUESS && frame(&s, 1, 1, 30, 7) == VA_RIGHT);
    CHECK(frame(&s, 0, 0, 30, 7) == VA_NO_LIST && frame(&s, 2, 1, 30, 7) == VA_MORE_LISTS && frame(&s, 1, 0, 14000, 7) == VA_FAR && frame(&s, 1, 1, 30, 9) == VA_THREADS);
    CHECK(frame(&s, 1, 0, 30, 7) == VA_RIGHT && !va_list_in(&s, now, 7, 3) && s.guess < 0);                       /* three buffers: nothing is said */
    CHECK(va_flip_in(&s, now, 7, 1) == VA_NO_GUESS && va_list_in(&s, now, 7, 2) && !va_list_in(&s, now, 7, 2));    /* only in front of the first list */
    s = (VoAhead){ .st = VA_GO };
    CHECK(va_judge(&s, VA_RIGHT, 1) && va_judge(&s, VA_FAR, 1) && s.st == VA_GO && !va_judge(&s, VA_RIGHT, 0) && s.st == VA_GO);
    CHECK(!va_judge(&s, VA_MORE_LISTS, 1) && s.st == VA_SHADOW && va_need(&s) == 120);
    for (int i = 0; i < 6; i++) { s.st = VA_GO; CHECK(!va_judge(&s, VA_MORE_LISTS, 1)); } CHECK(va_need(&s) == 960);
    s = (VoAhead){ .st = VA_GO };                                                                                  /* late now and then is right, late every time is another order */
    for (int i = 0; i < 40; i++) { const int f = i % 8 != 7, k = frame(&s, 1, i & 1, f ? 5000 : 30, 7); CHECK(i < 2 || (k == (f ? VA_FAR : VA_RIGHT) && va_judge(&s, k, 1))); s.st = VA_GO; }
    int n = 0; while (n < 20 && va_judge(&s, frame(&s, 1, n & 1, 5000, 7), 1)) n++; CHECK(n == (int)VA_FAR_ROW - 1 && s.st == VA_SHADOW);
    s.st = VA_GO; CHECK(!va_judge(&s, VA_WRONG, 0) && s.st == VA_SHADOW);                                         /* nothing was sent: no harm */
    s.st = VA_GO; CHECK(!va_judge(&s, VA_WRONG, 1) && s.st == VA_ENDED); s.st = VA_GO; CHECK(!va_judge(&s, VA_THREADS, 1) && s.st == VA_ENDED);
    static uint64_t stack[4096]; uint64_t want = 1;
    b = va_begin((void *)((uintptr_t)(stack + 4096) & ~(uintptr_t)15), other);
    for (int i = 0; i < 1000; i++) { want = want * 3u + (uint64_t)i; va_switch(&a, b); CHECK(turns == i + 1 && keep == want); }
    printf(bad ? "%d wrong\n" : "all right\n", bad);
    return bad != 0;
}
"""


def run_c(text, opt="-O1"):
    with tempfile.TemporaryDirectory() as d:
        c, exe = pathlib.Path(d, "t.c"), pathlib.Path(d, "t.exe")
        c.write_text(text, encoding="utf-8")
        subprocess.run(host_cc.cmd(opt, "-Wall", "-Werror", "-Wno-unused-function", "-I" + str(SRC), str(c), "-o", str(exe), posix=True), check=True)
        r = subprocess.run([str(exe)], capture_output=True, text=True)
    return r.returncode, r.stdout.strip()


GAMES = [(6000, 4000, 16683), (6000, 14000, 33366), (8000, 20000, 33366), (8000, 23000, 33366), (6000, 16000, 0)]   # CPU, GPU, the game's own limit


def shown_pairs(exe, games=GAMES):
    out = []
    for cpu, gpu, lim in games:
        t = load(1200, cpu, gpu)
        now, r = play(exe, t, limit_us=lim), play(exe, t, limit_us=lim, ahead=1)
        what = f"CPU {cpu / 1000:.0f} GPU {gpu / 1000:.0f} limit {lim / 1000:.0f}"
        if not r or not now:
            out.append((False, what + ": stands still"))
            continue
        (a, m), (b, n) = rate(now), rate(r)
        e = r.end
        out.append((m == 0 and n > 29 and b > 29, f"{what}: {b:.1f} + {n:.1f} a second, without the file {a:.1f} + {m:.1f}"))
        out.append((e["ah_sent"] == e["ah_shown"] > 1100 and not e["ah_late"] and not e["wrong"] and e["letgo"] <= 2 and not e["lost"] and not e["dup"] and not e["blank"],
                    f"... {e['ah_shown']} of {e['ah_sent']} flips begun at the list had their pair, {e['ah_late']} late, {e['wrong']} of another picture"))
    return out


def odd_things(exe):
    t, out = load(1200, 8000, 20000), []
    for what, kw, st, least in (
            ("the flip shows the other buffer", dict(odd=600), 2, 530), ("two lists in front of a flip", dict(odd_lists=600), 0, 1000), ("the flip comes 5 ms behind the list", dict(odd_wait=600), 0, 1130),
            ("another thread sends lists from there on", dict(other=600), 2, 530), ("another handle", dict(odd_handle=600), 0, 1000),
            ("another thread flips between list and flip", dict(odd_thread=600), 2, 530), ("a SubmitAndFlip between them", dict(gnm_flip=600), 0, 1000), ("other buffers or work memory between them", dict(odd_work=600), 0, 1000), ("another scan-out format between them", dict(odd_format=600), 0, 1000),
            ("the memory gate closes between them", dict(odd_hib=600), 0, 1000), ("the list ahead of our pass draws another buffer", dict(look_go=2), 2, 0), ("a flip of ours is refused now and then", dict(drop=50), 0, 1130),
            ("the display stands still for 0.4 s", dict(still_at=600, still_us=400000), 0, 1100), ("the counter is on", dict(plate=300), 0, 1130),
            ("nothing is generated from there on", dict(fg_until=600), 0, 530)):
        r = play(exe, t, ahead=1, **kw)
        if not r:
            out.append((False, what + ": stands still"))
            continue
        e = r.end
        k = next((v for n, v in kw.items() if n in ("odd", "odd_lists", "other", "odd_handle", "odd_thread", "gnm_flip", "odd_work", "odd_format", "odd_hib")), -1)
        kinds = [kind for f, kind, _, _ in r.shown if f == k]
        said = " ".join(x for _, x in r.said)
        out.append((e["ah_st"] == st and e["ah_shown"] >= least and not e["wrong"] and not e["stale"] and not e["held"] and e["slots"] == (st != 2) and rate(r)[0] > 28.5 and not e["lost"] and not e["dup"], f"{what}: {e['ah_shown']} pairs ahead, state {e['ah_st']}, {e['wrong']} of another picture, {rate(r)[0]:.1f} fps"))
        if k >= 0:
            # cancelled: the hook of the flip itself may make a pair of this frame (the rig's label tells the frame, not the pass, so its canvas counts as finished)
            own = [[0]] + [[1, 0]] * any(n in kw for n in ("odd_handle", "odd_thread", "gnm_flip", "odd_work", "odd_format"))
            out.append((kinds in own and ("given up for this start" in said) == (st == 2), f"... frame {k} is shown by itself{', and that was the end of it' if st == 2 else ''}"))
    for what, kw in (("the look saw the shown buffer in the list", dict(look=0x103)), ("no looks yet", dict(look=0)), ("looks that could not say", dict(look=0x90002)), ("another thread from the beginning", dict(other=0)), ("the file says s", dict(ahead=2)),
                     ("three buffers", dict(nbuf=3))):
        r = play(exe, t, **{**dict(ahead=1), **kw})
        out.append((r is not None and not r.end["ah_sent"] and rate(r)[0] > 28, f"{what}: nothing goes ahead"))
    for what, kw in (("five hitches of 334 ms", dict(odd_waits=5, odd_wait_us=334000)), ("the same with generation off and the counter on: they", dict(odd_waits=5, odd_wait_us=334000, plate=300, fg_until=590))):
        r = play(exe, t, ahead=1, odd_wait=600, **kw)
        out.append((r is not None and r.end["letgo"] <= 2 and not r.end["ah_late"] and not r.end["ah_st"] and not any("counter" in x for _, x in r.said),
                    f"{what} between list and flip are the game's own time: {r.end['ah_late'] if r else '?'} pairs late, {r.end['letgo'] if r else '?'} pauses, both from before"))
    r = play(exe, t, ahead=1, turn=600, limit_us=0)
    out.append((r is not None and not r.end["wrong"] and r.end["stale"] <= 7 and rate(r, 25)[0] > 25, f"from frame 600 on it sends a list, waits, and flips that frame: {r.end['stale'] if r else '?'} canvases of an unfinished picture before it is noticed"))
    r = play(exe, t, ahead=1, c1=24000, w1=3000, limit_us=0)
    out.append((r is not None and r.end["ah_st"] == 2 and not r.end["wrong"] and rate(r, 25)[0] > 29, f"a canvas of 24 ms: late in front of the list too, given up after {r.end['ah_late'] if r else 0}"))
    r = play(exe, load(2400, 8000, 20000), ahead=1, c1=24000, w1=3000, limit_us=0, odd_lists=140)
    out.append((r is not None and r.end["ah_st"] == 2, "... also when a hiccup sends it back to the shadow in between"))
    r = play(exe, [(c, 60000 if i % 60 == 59 else g) for i, (c, g) in enumerate(t)], ahead=1)
    out.append((r is not None and rate(r)[1] > 28 and not r.end["wrong"], f"every 60th frame takes the GPU 60 ms: {rate(r)[1] if r else 0:.1f} generated a second"))
    return out


def without(exe):
    """The harness with the calls taken out, against the one of this tree without the file."""
    s = rig.source(ROOT)
    for a in ("ahead_list();", "if (g_va.on && ahead_flip(handle, index, mode, arg, &rc)) return rc;", "if (g_ahead_front) ahead_raw(&index, &mode, &a);", "    ahead_paused(slot);\n", "if (!g_ahead_ended) "):
        assert a in s, a
        s = s.replace(a, "")
    s, n = re.subn(r" *if \(ahead_wait\(&index, &mode, &arg\)\) \{.*?\n                \}\n", "", s, flags=re.S)
    assert n == 1
    d = pathlib.Path(tempfile.mkdtemp(prefix="ahead_"))
    (d / "r.c").write_text(s, encoding="utf-8")
    subprocess.run(host_cc.cmd("-O1", "-w", "-D_CRT_SECURE_NO_WARNINGS", "-I" + str(SRC), str(d / "r.c"), "-o", str(d / "r.exe"), posix=True), check=True)
    n = same = 0
    for hz in (60, 120):
        for kind in (dict(eop=2, nbuf=2), dict(eop=1, nbuf=2), dict(eop=1, nbuf=3, depth=3), dict(nbuf=3), dict(nbuf=2, early=1), dict(vout=0, nbuf=3)):
            for cpu, gpu, lim in GAMES:
                for x in (dict(), dict(plate=300, nmid=3), dict(canvas=0, pair236=1)):
                    kw = {**dict(hz=hz, vb_us=rig.VB_US[hz], limit_us=lim, c1=6900, w1=3000, nmid=1), **kind, **x}
                    t = load(300, cpu, gpu)
                    n += 1
                    same += raw(exe, t, **kw) == raw(d / "r.exe", t, **kw)
    check(same == n and n == 180, f"without the file {same} of {n} runs are the same byte for byte as with nothing of it in the code")


LOOK = r"""
#include <stdint.h>
#include <stdio.h>
@PART@
int main(void)
{
    static const uint64_t b[2] = { 0x1000, 0x2000 };
    int bad = 0;
#define CHECK(c) do { if (!(c)) { bad++; printf("line %d: %s\n", __LINE__, #c); } } while (0)
    gv_look_pair(b, 2u, 1000u); CHECK(g_look_pair.n == 2u && g_look_pair.buf[1] == 0x2000 && g_look_pair.every == 1000u);
    look_pair_done(1u, 1u); CHECK(!gv_look_pair_got());                                     /* the first look may be of a frame before */
    gv_look_pair(b, 2u, 1000u);                                                             /* the same question: nothing is forgotten */
    look_pair_done(2u, 1u); look_pair_done(2u, 1u); CHECK(gv_look_pair_got() == 2u);       /* another one, twice */
    look_pair_done(0u, 1u); look_pair_done(3u, 1u); CHECK(gv_look_pair_got() == (2u | 2u << 16));   /* neither, both: nothing said */
    look_pair_done(1u, 1u); CHECK(gv_look_pair_got() == 0x100u);                             /* the shown one: all before is worth nothing */
    look_pair_done(1u, 2u); CHECK(gv_look_pair_got() == 1u);
    gv_look_pair(b, 2u, 5000u); CHECK(!gv_look_pair_got() && g_look_pair.skip); look_pair_done(1u, 1u); look_pair_done(1u, 1u); CHECK(gv_look_pair_got() == 0x100u);
    gv_look_pair(b + 0, 1u, 5000u); CHECK(!gv_look_pair_got()); gv_look_pair(0, 0u, 0u); CHECK(!g_look_pair.n);
    printf(bad ? "%d wrong\n" : "all right\n", bad);
    return bad != 0;
}
"""


def places():
    look = read("gvlook.h")
    rc, out = run_c(LOOK.replace("@PART@", rig.between(look, "static struct { uint64_t buf[4];", "static int look_readable(")))
    check(rc == 0, "what a look says: " + out)
    walk = rig.func(look, "static void look_walk(void)")
    check(walk.index("f->nown = g_look.own && __atomic_load_n(&g_own_looks") < walk.index("const uint32_t np = f->nown ? 0u :") < walk.index("pm4_frame_begin(f)"), "the looks of Upscaling come first, and are as they were")
    m = read("main.c")
    for name in ("sceGnmSubmitCommandBuffers_hook", "sceGnmSubmitCommandBuffersForWorkload_hook"):
        h = rig.func(m, f"int32_t {name}(uint32_t")
        at = h.index("ahead_list();")
        check(h.count("ahead_list();") == 1 and h.index("if (vcfg_in_submit_get()) {") < at < min(h.index(x) for x in ("DG_SUBMIT(", "gv_look_submit(", "gv_rewrite(", "g_vo_sub_w", "vcfg_in_submit_inc();")),
              f"{name}: our pass goes before anything is done with the list")
    v = m[m.index("int32_t sceVideoOutSubmitFlip_hook(int32_t handle, int32_t index, uint32_t mode, int64_t arg)\n{"):]
    v = v[:v.index("static void OS_ABI os_again")]
    check(v.index("OS_HERE(") < v.index("ahead_flip(handle, index, mode, arg, &ahead_rc)") < v.index("RS_HOOK_SCOPE("), "a flip that was begun at the list goes on there and nowhere else")
    check(v.index("s_rc = vout_submit_dcb(mine, n);") < v.index("if (ahead_wait(&index, &mode, &arg))") < v.index("const uint64_t vo_t_own = vo_t_s1 + g_ahead_gap;") < v.index("osd_vout_wait(vo_t_own)") < v.index("canvas_wait_screen(slot, vf)") < v.index("vr1 = vo_submit_flip_raw("), "the game's flip is awaited between our list and its deadline")
    check(all(x.startswith("if (!g_ahead_ended") for x in re.findall(r"^ *(.*(?:prof_flip|gv_scan_only_flip|gv_cam_mv_flip)\(\);)", v, re.M)) and "gv_frame_end();\n    g_ahead_ended = 1;" in rig.func(read("vout_ahead_ps4.h"), "static __attribute__((noinline)) void ahead_leave(void)"), "... whatever way the hook leaves: in front of the next list, not behind it")
    check(len(re.findall(r"\bgv_frame_end\(\);", v)) == v.count("if (!g_ahead_ended) gv_frame_end();") == 2, "the scanner's frame is ended once")
    f = rig.func(m, "static int32_t vo_submit_flip_raw(int32_t handle")
    check(f.index("if (g_ahead_front) ahead_raw(&index, &mode, &arg);") < f.index("flip_room("), "no flip goes out before the game has called for it")
    check("vout_submit_and_flip" not in read("vout_ahead_ps4.h") and "WaitFlipDone" not in read("vout_ahead_ps4.h"), "nothing here flips by the GPU or waits for a flip on it")
    check(re.findall(r"g_va\.on\s*=[^=].*", m + read("vout_ahead_ps4.h")) == ["g_va.on = 1;"] and m.index('LOG_DIR "/vout_ahead"') < m.index("g_va.on = 1;"), "one place switches it on: a beta's default on the base PS4, or the file")
    check('if (ahead ? t[0] != \'0\' : g_is_neo <= 0 && beta_default("vout_ahead")) {' in m, "\"0\" in the file switches it off, a PS4 Pro needs the file")


BROKEN = [
    ("vout_ahead.h", "s->before ? s->before - 1 : -1", "s->before ? s->last - 1 : -1"),                       # the buffer shown last
    ("vout_ahead.h", "else if (s->guess != index) r = VA_WRONG;", ""),
    ("vout_ahead.h", "else if (n > 1u) r = VA_MORE_LISTS;", ""),
    ("vout_ahead.h", "if (r == VA_WRONG || r == VA_THREADS) s->st = VA_ENDED;", "if (0) ;"),
    ("vout_ahead.h", "if ((other && !first) || (n && tid != s->list_tid)) r = VA_THREADS;\n    else if", "if"),
    ("vout_ahead_ps4.h", "    g_ah.dropped = !show;\n", ""),                                                  # the pass is shown all the same
    ("vout_ahead_ps4.h", "    g_ah.f.handle = handle; g_ah.f.index = index;", "    g_ah.f.handle = handle;"),  # the expected buffer is flipped, not the game's
    ("vout_ahead_ps4.h", "        if (looks >> 8 & 0xFFu) return", "        if (0) return"),
    ("vout_ahead_ps4.h", "        if (!g_ah.proof) return", "        if (1) return"),
    ("vout_ahead_ps4.h", "        if (g_va.only_look) return", "        if (0) return"),
    ("vout_ahead_ps4.h", "g_ah.pauses >= 3u", "0"),
    ("vout_ahead_ps4.h", "        vl_forget(&g_vl);\n        vl_hold(0);\n", ""),
    ("vout_ahead_ps4.h", "    if (!ahead_here()) return;\n    ahead_leave();", "    return;\n    ahead_leave();"),   # a flip in front of the game's
    ("vout_ahead_ps4.h", "    fg_submit_leave();                      //", "    __atomic_add_fetch(&g_fg_submitting, 1, __ATOMIC_SEQ_CST); __atomic_sub_fetch(&g_fg_submitting, 1, __ATOMIC_SEQ_CST);   //"),   # the memory valve waits for the flip
    ("vout_ahead_ps4.h", "        if (g_ah.strange || !same || handle != g_ah.f.handle ||", "        if ("),
    ("vout_ahead_ps4.h", "g_flip_ring_cnt = g_ah.was.ring;", ""),
    ("vout_ahead_ps4.h", "g_vo_last_submit_enter_t = g_ah.was.enter;", ""),
    ("rig", "const uint64_t vo_t_own = vo_t_s1 + g_ahead_gap;", "const uint64_t vo_t_own = vo_t_s1;"),
    ("vout_ahead_ps4.h", " && g_ah.at.sfmt == g_cv_scanout_fmt", ""),
    ("vout_ahead_ps4.h", " && !(g_va.st == VA_GO && vl_paused(&g_vl))", ""),
    ("vout_ahead_ps4.h", "    if (g_ah.stack && !g_ah.pending) { os_give(g_ah.slot); g_ah.stack = NULL; }\n", ""),
    ("vout_ahead_ps4.h", "            *rc = vo_submit_flip_raw(handle, index, mode, arg);\n            return 1;\n", "            return 0;\n"),   # another thread on that stack
    ("vout_ahead_ps4.h", "    if (g_va.st == VA_GO && (looks & 0xFFu) >= 2u) {", "    if (0) {"),
    ("vout_ahead_ps4.h", " && !__atomic_load_n(&g_mem_hibernating, __ATOMIC_SEQ_CST)) return 0;", ") return 0;"),
    ("vout_ahead_ps4.h", "    if (g_ah.passed) canvas_unshown();\n", ""),
    ("rig", "if (ahead_wait(&index, &mode, &arg)) {", "if (0) {"),                                             # not awaited behind the sending
    ("rig", "    second_flip = third_flip = fourth_flip = 0;\n                }\n                const uint64_t vo_t_own", "\n                }\n                const uint64_t vo_t_own"),
]


def broken():
    for c in BROKEN:
        try:
            exe = compile_rig(c)
        except subprocess.CalledProcessError:
            check(False, f"does not compile: {c[1][:60]}")
            continue
        try:
            wrong = [w for ok, w in shown_pairs(exe, GAMES[2:3]) + odd_things(exe) if not ok]
        except subprocess.TimeoutExpired:
            wrong = ["no end"]
        check(bool(wrong), f"a broken copy is caught ({c[1].strip()[:70]!r}): {wrong[0] if wrong else 'NOT'}")


if __name__ == "__main__":
    for opt in ("-O0", "-O2"):
        rc, text = run_c(RULE, opt)
        check(rc == 0, f"the rule and the switch, {opt}: {text}")
    exe = compile_rig()
    for ok, what in shown_pairs(exe) + odd_things(exe):
        check(ok, what)
    without(exe)
    places()
    broken()
    print("FAILED: %d" % bad if bad else "PASS test_vout_ahead")
    sys.exit(bad != 0)
