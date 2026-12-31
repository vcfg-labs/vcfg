#!/usr/bin/env python3
"""The New Year theme of 2.38-beta5 (overlay/season.h) can be taken out without a trace, can be read, and its snow breaks nothing.

1. Switched off (VCFG_NEW_YEAR 0) every screen of the app, dark and light, and the in-game menu are the pictures of f5cb2c73, byte for byte.
2. Switched on: the same texts at the same places; every text has a contrast of 4.5:1 or more on what is under it. The FPS counter is unchanged.
3. The snow (newyear_snow.h), on real screens and with two buffers: outside the boxes of the flakes a buffer is the finished picture, a flake is
   painted on plain background only and not beside a text, nothing is written outside the buffer, the places stay in range over 2 million steps,
   and a step touches few pixels.
4. The loop (newyear_loop.h and present() of main.c) against a model of the display: the buffer on the screen is never written, no turn is longer
   than a frame, 30 steps a second; without a flip event or with a failing flip the snow stops for good and one clean picture is asked for.
Broken copies fail.

A screen of the app was changed on purpose: look at it, then `python tools/tests/test_new_year.py --hashes [ROOT]` prints the table SCREENS anew.
Pictures: `python tools/tests/test_new_year.py --png DIR` (with a little snow, as PNG).
The file goes when the theme goes.
"""
import ctypes
import hashlib
import os
import pathlib
import subprocess
import sys
import tempfile

import host_cc

ROOT = pathlib.Path(__file__).resolve().parents[2]
W, H = 1920, 1080
SCENES = [s + light for s in range(30) for light in (0, 100)]   # preview.c; + 100 = the light theme
SCREENS = (
    "2122931c ab003b62 a719b8b0 ae6b0072 fd7cb2fc a0e98c9d 2a589fc7 8b92881d df5be609 fb295f51 7a9bf1bf 8cf50195 55578092 8011424b d4f691f9 "
    "b48bf142 3cb4a607 17308c80 8011424b 8011424b 72f5295e 2b8e017c 01f0e924 81b87e6c 7c45b9bf 681a1307 9db671e2 f38fba9e f38fba9e f38fba9e "
    "2e719e30 394c5f48 a3122907 2b7e4086 aee46048 6aa85f6b 2c5feaec cf9791d9 e5bcdf9a eb0e160a b6124192 ebdef89b 8162f1ff 2b373b0f 27683b63 "
    "d883670e 16bccd70 89d90f38 96d3a955 5ed9285d da934e90 e1cc3df0 484bcca2 0fbe0e57 33d652ae 89da0168 abb5ea33 d452506d 0aec2cb2 e297f143 ")
MENU = "583a25c6 38234e58 d005b16d 7981d58b 1ff57e95 528ba9d3"
NT = os.name == "nt"
SO = ".dll" if NT else ".so"
DECL = [] if NT else ["-D__declspec(x)="]

SEEN = r'''
#include "ui.h"
#undef draw_text
#include <string.h>
#include <math.h>
/* every text: where it stands, and its smallest contrast against the pixels it covers */
typedef struct { char s[64]; int x, y, px; float c; uint32_t col, under; } Seen;
__declspec(dllexport) Seen seen[400];
__declspec(dllexport) int nseen;
int draw_text(Canvas *c, Face *f, int x, int base, const char *s, uint32_t col, int tracking);
static uint32_t was[1920 * 400];
static double lin(unsigned v) { double c = v / 255.0; return c <= 0.04045 ? c / 12.92 : pow((c + 0.055) / 1.055, 2.4); }
static double lum(uint32_t c) { return 0.2126 * lin(c >> 16 & 255) + 0.7152 * lin(c >> 8 & 255) + 0.0722 * lin(c & 255); }
int seen_text(Canvas *c, Face *f, int x, int base, const char *s, uint32_t col, int tracking)
{
    int y0 = base - 180 < 0 ? 0 : base - 180, y1 = base + 60 > c->h ? c->h : base + 60;
    memcpy(was, c->px + (size_t)y0 * c->pitch, (size_t)(y1 - y0) * c->pitch * 4);
    int r = draw_text(c, f, x, base, s, col, tracking);
    double lt = lum(col), low = 99; uint32_t under = 0, last = 1; double ll = 0;
    for (int i = 0; i < (y1 - y0) * c->pitch; i++) if (c->px[(size_t)y0 * c->pitch + i] != was[i]) {
        if (was[i] != last) { last = was[i]; ll = lum(last); }
        double k = lt > ll ? (lt + .05) / (ll + .05) : (ll + .05) / (lt + .05);
        if (k < low) { low = k; under = last; }
    }
    if (low == 99 && r > 0 && x < c->w && x + r > 0) low = 1;   /* the colour of what is under it: nobody sees it */
    if (low < 99 && nseen < 400) { Seen *e = &seen[nseen++]; strncpy(e->s, s, 63); e->x = x; e->y = base; e->px = f->px; e->c = (float)low; e->col = col; e->under = under; }
    return r;
}
'''

SNOW = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "newyear_snow.h"
#define PX ((size_t)NY_W * NY_H)
#define PAD ((size_t)NY_W * 8)
static NySnow s;
static uint32_t *fb[2], *mem[2];
static uint8_t near_[NY_W * NY_H];     /* 1 = something other than background within 3 pixels */
static char msg[200];
#define NO(...) do { snprintf(msg, sizeof(msg), __VA_ARGS__); return msg; } while (0)
static int guard(void) { for (int n = 0; n < 2; n++) for (size_t i = 0; i < PAD; i++) if (mem[n][i] != 0xA5A5A5A5u || mem[n][PAD + PX + i] != 0xA5A5A5A5u) return 0; return 1; }
static int painted;
static const char *look(const uint32_t *back, int n, int dark, int calm)
{
    static uint8_t in[NY_W * NY_H];
    memset(in, 0, sizeof(in));
    for (int i = 0; i < NY_FLAKES; i++) {
        const NyBox *b = &s.box[n][i];
        if (b->x < 0 || b->y < 0 || b->w < 0 || b->h < 0 || b->x + b->w > NY_W || b->y + b->h > NY_H) NO("flake %d has the box %d %d %d %d", i, b->x, b->y, b->w, b->h);
        for (int y = b->y; y < b->y + b->h; y++) memset(in + (size_t)y * NY_W + b->x, 1, (size_t)b->w);
    }
    for (size_t i = 0; i < PX; i++) if (fb[n][i] != back[i]) {
        const int x = (int)(i % NY_W), y = (int)(i / NY_W);
        painted++;
        if (!in[i]) NO("%d,%d: a rest of a flake", x, y);
        if (back[i] != ny_bg(dark, y)) NO("%d,%d: snow on something that is not background", x, y);
        if (calm && near_[i]) NO("%d,%d: snow beside a text or a panel", x, y);
    }
    return guard() ? 0 : "written outside the buffer";
}
__declspec(dllexport) const char *run(const uint32_t *back, const uint32_t *back2, int dark, int steps, int *most)
{
    int n = 0; const char *e;
    *most = 0; painted = 0;
    for (int k = 0; k < 2; k++) if (!mem[k]) { mem[k] = malloc((PX + 2 * PAD) * 4); fb[k] = mem[k] + PAD; }
    for (int k = 0; k < 2; k++) for (size_t i = 0; i < PX + 2 * PAD; i++) mem[k][i] = 0xA5A5A5A5u;
    ny_start(&s);
    for (int t = 0; t < 2; t++, back = back2) {          /* a screen, then a redraw with another one */
        memset(near_, 0, sizeof(near_));
        for (int y = 0; y < NY_H; y++) for (int x = 0; x < NY_W; x++) if (back[(size_t)y * NY_W + x] != ny_bg(dark, y))
            for (int j = y < 3 ? -y : -3; j <= 3 && y + j < NY_H; j += 3) { int a = x < 3 ? 0 : x - 3, b = x + 3 >= NY_W ? NY_W - 1 : x + 3; memset(near_ + (size_t)(y + j) * NY_W + a, 1, (size_t)(b - a + 1)); }
        memcpy(fb[n], back, PX * 4);
        ny_full(&s, fb[n], back, n, dark);
        if ((e = look(back, n, dark, 1))) return e;
        n ^= 1;
        int bands = 0;
        while (ny_band(&s, fb[n], back, n)) bands++;
        if (bands != NY_BANDS) return "not the whole picture in the other buffer";
        if ((e = look(back, n, dark, 1))) return e;
        for (int i = 0; i < steps; i++) {
            const int px = ny_step(&s, fb[n], back, n);
            if (px > *most) *most = px;
            if ((e = look(back, n, dark, 1))) return e;
            n ^= 1;
        }
    }
    return painted > 100 * steps ? 0 : "hardly any snow";
}
__declspec(dllexport) void plain(uint32_t *p) { for (int y = 0; y < NY_H; y++) for (int x = 0; x < NY_W; x++) p[(size_t)y * NY_W + x] = ny_bg(1, y); }
__declspec(dllexport) const char *far_(int steps)
{
    ny_start(&s);
    for (int t = 0; t < steps; t++) {
        ny_move(&s);
        if (t % 16) continue;
        for (int i = 0; i < NY_FLAKES; i++) {
            const int x = ny_x(&s, i), y = s.f[i].y;
            if (x < -13 * 16 || x > (NY_W + 13) * 16 || y < -NY_R * 16 || y >= (NY_H + NY_R) * 16) NO("step %d: flake %d is at %d,%d", t, i, x / 16, y / 16);
        }
    }
    return 0;
}
'''

LOOP = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define W 1920
#define H 1080
typedef struct { int e; } OrbisKernelEvent; typedef uint32_t OrbisKernelUseconds; typedef int OrbisKernelEqueue;
static int g_vo, g_cur; static void *g_fb[2]; static OrbisKernelEqueue g_q;
/* the display: a picture every 16667 us; a flip that was asked for takes place at the next one, and leaves one event */
static uint64_t now; static int shown = -1, asked = -1, event, dead, refuse, flips, twice;
static void pass(uint64_t us)
{
    const uint64_t a = now / 16667, b = (now + us) / 16667; now += us;
    if (b > a && asked >= 0) { shown = asked; asked = -1; if (!dead) event = 1; flips++; }
}
static int sceKernelUsleep(unsigned us) { pass(us); return 0; }
static int sceVideoOutSubmitFlip(int h, int i, int mode, int64_t arg) { if (refuse) return -1; if (asked >= 0) twice++; asked = i; return 0; }
static int sceKernelWaitEqueue(OrbisKernelEqueue q, OrbisKernelEvent *ev, int num, int *out, OrbisKernelUseconds *to)
{
    uint64_t left = *to; *out = 0;
    while (!event && left) { uint64_t k = left > 100 ? 100 : left; pass(k); left -= k; }
    if (!event) return -1;
    event = 0; *out = 1; return 0;
}
@PRESENT@
static uint32_t *keep; static uint32_t *pic;
static int die(const char *m) { puts(m); return 1; }
static int turns(int k, int *redraw, uint64_t *longest)
{
    for (int i = 0; i < k; i++) {
        const uint64_t t0 = now; const int on = shown;
        const int changed = now / 16667 != 0 && i % 7 == 0;       /* the buffer on the screen is compared now and then: 8 MB */
        if (changed) memcpy(keep, g_fb[on], (size_t)W * H * 4);
        if (g_cur == shown) return die("the buffer on the screen is the one to draw in");
        now += 1500;                                              /* what a step costs at most */
        if (!ny_turn(pic, redraw)) sceKernelUsleep(16000);
        if (changed && memcmp(keep, g_fb[on], (size_t)W * H * 4)) return die("the buffer on the screen was written");
        if (now - t0 > *longest) *longest = now - t0;
        if (*redraw) return 0;
    }
    return 0;
}
int main(void)
{
    int redraw = 0; uint64_t longest = 0;
    pic = malloc((size_t)W * H * 4); keep = malloc((size_t)W * H * 4);
    for (int i = 0; i < 2; i++) g_fb[i] = calloc((size_t)W * H, 4);
    for (int y = 0; y < H; y++) for (int x = 0; x < W; x++) pic[y * W + x] = ny_bg(1, y);
    present(pic);
    if (ny_turn(pic, &redraw) || redraw) return die("snow before the first picture of the loop");
    ny_flakes_on(1); present(pic);
    event = 1;                                                    /* an event nobody has taken, of the time before */
    if (turns(400, &redraw, &longest)) return 1;
    const int f0 = flips; const uint64_t t0 = now;
    if (turns(900, &redraw, &longest)) return 1;
    const double rate = (flips - f0) * 1e6 / (double)(now - t0);
    if (redraw || ny_off) return die("it stopped by itself");
    if (rate < 28 || rate > 30.1) { printf("%.1f steps a second\n", rate); return 1; }
    if (longest > 18200) { printf("a turn of %d us\n", (int)longest); return 1; }
    for (int i = 0; i < 12; i++) {                                /* inputs at any moment: the next picture is the app's, whole, but for flakes */
        if (turns(1 + i * 5, &redraw, &longest)) return 1;
        const int hid = g_cur;
        if (hid == shown) return die("present() would write on the screen");
        if (i & 1) { ny_flakes_on(1); present(pic); } else { present(pic); if (memcmp(g_fb[hid], pic, (size_t)W * H * 4)) return die("flakes in a picture of the app's work"); ny_flakes_on(1); present(pic); }
    }
    if (twice) return die("two flips on their way");
    if (FAIL) refuse = 1; else dead = 1;
    if (turns(60, &redraw, &longest)) return 1;
    if (!redraw || !ny_off) return die("a flip that failed did not stop the snow");
    refuse = dead = 0; pass(20000);
    ny_flakes_on(1); const int last = g_cur; present(pic); redraw = 0;
    if (memcmp(g_fb[last], pic, (size_t)W * H * 4)) return die("flakes in the last picture");
    const int f1 = flips;
    for (int i = 0; i < 200; i++) if (ny_turn(pic, &redraw) || redraw) return die("snow after the stop"); else sceKernelUsleep(16000);
    if (flips != f1) return die("flips after the stop");
    printf("%.1f steps a second, longest turn %d us\n", rate, (int)longest);
    return 0;
}
'''


def build(out, *args):
    r = subprocess.run(host_cc.cmd("-w", *args, "-o", str(out), "-lm"), capture_output=True, text=True, errors="replace")
    assert r.returncode == 0, r.stderr[-3000:]
    return out


def app_dll(d, name, *flags, root=ROOT, seen=False, src=None):
    lp = root / "launcher"
    f = ["-O1", "-shared", "-fPIC", *DECL, *flags, f"-I{lp / 'third_party'}", f"-I{lp / 'src'}"]
    app = src or lp / "src" / "app.c"
    if seen:
        (d / "seen.c").write_text(SEEN)
        o = d / f"{name}.o"
        build(o, "-O1", "-c", "-fPIC", *flags, "-Ddraw_text=seen_text", f"-I{lp / 'src'}", str(app))
        return ctypes.CDLL(str(build(d / (name + SO), *f, str(ROOT / "launcher/preview/preview.c"), str(o), str(d / "seen.c"), str(lp / "src/ui.c"))))
    return ctypes.CDLL(str(build(d / (name + SO), *f, str(ROOT / "launcher/preview/preview.c"), str(app), str(lp / "src/ui.c"))))


FONT = [(ROOT / "launcher/assets/fonts" / n).read_bytes() for n in ("InterDisplay-Medium.ttf", "Inter-Medium.ttf", "JetBrainsMono-Medium.ttf")]
MEM = ctypes.create_string_buffer(64 << 20)
ICON = (ctypes.c_ubyte * (64 * 64 * 4))(*[v for y in range(64) for x in range(64) for v in (40 + 2 * x, 70 + y, 150 - x, 255)])


def screen(dll, scene):
    fb = (ctypes.c_uint32 * (W * H))()
    n = 5
    names = (ctypes.c_char_p * n)(b"Example game one", b"Example game with a long title", b"Example three", b"Example four", b"Example five")
    ids = (ctypes.c_char_p * n)(*[b"CUSA0000%d" % (i + 1) for i in range(n)])
    icons = (ctypes.c_void_p * n)(*[ctypes.addressof(ICON)] * n)
    side = (ctypes.c_int * n)(*[64] * n)
    assert dll.vcfg_preview(fb, W, H, *FONT, MEM, ctypes.c_size_t(64 << 20), scene, n, names, ids, icons, side, side) > 0
    return fb


def menu_dll(d, name, *flags, root=ROOT):
    link = ["-nostdlib", "-Wl,/noentry", "-mno-stack-arg-probe"] if NT else ["-fPIC"]
    return ctypes.CDLL(str(build(d / (name + SO), "-O1", "-ffreestanding", "-fno-stack-protector", "-shared", *link, *DECL, *flags,
                                 str(root / "overlay/preview_main.c"), str(root / "overlay/vov.c"))))


def menu(dll, scene):
    mem = ctypes.create_string_buffer(4 << 20)
    pal, pix, w, h = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_uint(), ctypes.c_uint()
    assert dll.vov_preview(mem, scene, *map(ctypes.byref, (pal, pix, w, h)))
    return w.value, h.value, ctypes.string_at(pal.value, 1024), ctypes.string_at(pix.value, w.value * h.value)


def sha(*parts):
    h = hashlib.sha256()
    for p in parts:
        h.update(p if isinstance(p, (bytes, ctypes.Array)) else repr(p).encode())
    return h.hexdigest()[:8]


def hashes(d, root, *flags):
    app, m = app_dll(d, "off", *flags, root=root), menu_dll(d, "menu_off", *flags, root=root)
    return " ".join(sha(screen(app, s)) for s in SCENES), " ".join(sha(*menu(m, s)) for s in range(6))


class Seen(ctypes.Structure):
    _fields_ = [("s", ctypes.c_char * 64), ("x", ctypes.c_int), ("y", ctypes.c_int), ("px", ctypes.c_int), ("c", ctypes.c_float), ("col", ctypes.c_uint32), ("under", ctypes.c_uint32)]


def texts(dll):
    n, arr, out = ctypes.c_int.in_dll(dll, "nseen"), (Seen * 400).in_dll(dll, "seen"), {}
    for s in SCENES:
        n.value = 0
        screen(dll, s)
        assert n.value < 400
        out[s] = [(e.s, e.x, e.y, e.px, e.c, e.col, e.under) for e in arr[:n.value]]
    return out


def weak(t):
    return [(s, *e) for s, es in t.items() for e in es if e[4] < 4.5]


def snow_dll(d, name, text):
    (d / name).mkdir()
    (d / name / "newyear_snow.h").write_text(text, encoding="utf-8")
    (d / name / "t.c").write_text(SNOW)
    dll = ctypes.CDLL(str(build(d / (name + SO), "-O2", "-shared", "-fPIC", *DECL, f"-I{d / name}", str(d / name / "t.c"))))
    dll.run.restype = dll.far_.restype = ctypes.c_char_p
    return dll


def lum(rgb):
    v = [(rgb >> k & 255) / 255 for k in (16, 8, 0)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in v)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def loop_program(d, name, loop, fail):
    main_c = (ROOT / "launcher/src/main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
    i = main_c.index("static void present(const uint32_t *px)\n{")
    p = loop.replace("#pragma once", "") + main_c[i:main_c.index("\n}\n", i) + 3]
    (d / f"{name}.c").write_text(LOOP.replace("@PRESENT@", p), encoding="utf-8")
    exe = build(d / f"{name}.exe", "-O2", "-DVCFG_NEW_YEAR=1", f"-DFAIL={fail}", f"-I{ROOT / 'launcher/src'}", str(d / f"{name}.c"))
    r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout.strip()


def once(text, a, b):
    assert text.count(a) == 1, a
    return text.replace(a, b)


def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        d = pathlib.Path(t)
        # 1. off = as it was
        scr, men = hashes(d, ROOT, "-DVCFG_NEW_YEAR=0")
        bad = [s for s, a, b in zip(SCENES, scr.split(), SCREENS.split(), strict=True) if a != b]
        assert not bad, f"with the theme switched off these scenes of preview.c are not those of f5cb2c73: {bad} (changed on purpose? see the head of this file)"
        assert men == MENU, "with the theme switched off the in-game menu is not that of f5cb2c73"
        print(f"off: {len(SCENES)} screens and 6 overlay pictures are byte for byte the old ones")
        # 2. on: texts, contrast, the counter
        off, on = texts(app_dll(d, "seen_off", "-DVCFG_NEW_YEAR=0", seen=True)), texts(app_dll(d, "seen_on", "-DVCFG_NEW_YEAR=1", seen=True))
        for s in SCENES:
            assert [e[:4] for e in off[s]] == [e[:4] for e in on[s]], f"scene {s}: another text, or at another place"
        w = weak(on)
        assert not w, "contrast below 4.5: " + "; ".join(f"scene {x[0]} {x[1].decode('utf-8', 'replace')!r} {x[5]:.1f} ({x[6]:08x} on {x[7]:08x})" for x in w[:12])
        print(f"on: {sum(map(len, on.values()))} texts at their places, lowest contrast {min(e[4] for v in on.values() for e in v):.2f} (before: {min(e[4] for v in off.values() for e in v):.2f}, {len(weak(off))} below 4.5)")
        m0, m1 = menu_dll(d, "m0", "-DVCFG_NEW_YEAR=0"), menu_dll(d, "m1", "-DVCFG_NEW_YEAR=1")
        for s in range(6):
            a, b = menu(m0, s), menu(m1, s)
            assert a[:2] == b[:2], "the size of the menu"
            assert (a == b) == (s in (1, 2)), f"overlay scene {s}: the counter must stay, the menu must change"
        pal, pix = menu(m1, 3)[2:]
        col = [int.from_bytes(pal[i * 4:i * 4 + 3], "little") for i in range(256)]
        for p in range(15):   # the pairs text / plate that the menu has drawn
            fg, bg = lum(col[31 + p * 16]), lum(col[16 + p * 16])
            if any(16 + p * 16 <= v < 32 + p * 16 for v in set(pix)):
                assert (max(fg, bg) + .05) / (min(fg, bg) + .05) >= 4.5, f"menu: {col[31 + p * 16]:06x} on {col[16 + p * 16]:06x}"
        # a broken copy: without the readable shades
        ny = (ROOT / "launcher/src/newyear.h").read_text(encoding="utf-8")
        (d / "broken").mkdir()
        for f in ("app.c", "newyear_snow.h"):
            (d / "broken" / f).write_text((ROOT / "launcher/src" / f).read_text(encoding="utf-8").replace("../../overlay", (ROOT / "overlay").as_posix()), encoding="utf-8")
        (d / "broken/newyear.h").write_text(once(ny, "ny_text_col(col, c->px[(size_t)py * c->pitch + px])", "col"), encoding="utf-8")
        assert weak(texts(app_dll(d, "seen_broken", "-DVCFG_NEW_YEAR=1", seen=True, src=d / "broken/app.c"))), "a broken copy passes: contrast"
        # 3. snow
        app = app_dll(d, "on", "-DVCFG_NEW_YEAR=1")
        text = (ROOT / "launcher/src/newyear_snow.h").read_text(encoding="utf-8")
        most, dll, pics = ctypes.c_int(), snow_dll(d, "snow", text), {s: screen(app, s) for s in (0, 1, 4, 101, 104, 110)}
        pics[-1] = (ctypes.c_uint32 * (W * H + 8 * W))()   # nothing but background: the flakes reach every edge
        dll.plain(pics[-1])
        top = 0
        for a, b in ((-1, -1), (1, 4), (4, 0), (101, 110), (104, 101)):
            e = dll.run(pics[a], pics[b], int(a < 100), 700, ctypes.byref(most))
            assert not e, (a, b, e)
            top = max(top, most.value)
        assert top < 16000, top
        e = dll.far_(2_000_000)
        assert not e, e
        print(f"snow: 7000 steps on 6 screens and an empty one, a step touches {top} pixels at most; 2 million steps in range")
        for name, a, b in (("rest", "fb[(size_t)y * NY_W + x] = back[(size_t)y * NY_W + x];", ";"), ("over", "if (in <= 0 || q[x] != bg) continue;", "if (in <= 0) continue;"),
                           ("other", "const NyBox *b = &s->box[n][i];", "const NyBox *b = &s->box[n ^ 1][i];"), ("melt", "!s->free_[y][x]", "0"), ("edge", "if (y1 > NY_H) y1 = NY_H;", "")):
            e = snow_dll(d, name, once(text, a, b)).run(pics[-1 if name == "edge" else 1], pics[-1 if name == "edge" else 4], 1, 700, ctypes.byref(most))
            if name == "over" and not e:   # the melting alone keeps flakes away from a standing picture: take it away as well
                e = snow_dll(d, "over2", once(once(text, a, b), "!s->free_[y][x]", "0")).run(pics[1], pics[4], 1, 700, ctypes.byref(most))
            assert e, f"a broken copy passes: {name}"
        # 4. the loop
        loop = (ROOT / "launcher/src/newyear_loop.h").read_text(encoding="utf-8")
        for fail in (0, 1):
            rc, out = loop_program(d, f"loop{fail}", loop, fail)
            assert rc == 0, out
        print("loop:", out)
        for name, a, b in (("noff", "|| n < 1) { ny_off = 1; *redraw = 1; }", "|| n < 1) { }"), ("same", "    g_cur ^= 1;\n    return 1;", "    return 1;")):
            assert loop_program(d, name, once(loop, a, b), 0)[0], f"a broken copy passes: {name}"
        main_c = (ROOT / "launcher/src/main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
        i = main_c.index("        if (redraw) ny_flakes_on(a->dark_theme);")
        assert main_c.index("int act = app_input(a, edge); redraw = 1;") < i < main_c.index("if (redraw) { app_draw(&c, a); present(back); redraw = 0; }"), "an input is served before the snow"
    print("ok")


def png(out):
    from PIL import Image
    out = pathlib.Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        d = pathlib.Path(t)
        app, seen = app_dll(d, "on", "-DVCFG_NEW_YEAR=1"), {}
        (d / "one.c").write_text('#include "newyear_snow.h"\n__declspec(dllexport) void one(uint32_t *fb, const uint32_t *back, int dark) { static NySnow s; ny_start(&s);'
                                 ' for (int i = 0; i < 40; i++) ny_move(&s); ny_full(&s, fb, back, 0, dark); while (ny_band(&s, fb, back, 1)); '
                                 'for (int i = 0; i < 30; i++) ny_step(&s, fb, back, i & 1 ? 0 : 0); }')
        one = ctypes.CDLL(str(build(d / ("one" + SO), "-O2", "-shared", "-fPIC", *DECL, f"-I{ROOT / 'launcher/src'}", str(d / "one.c"))))
        for s, name in ((0, "games"), (1, "game_settings"), (13, "game_all_rows"), (2, "defaults"), (3, "overlay"), (4, "plugin"), (6, "checkup"), (7, "checkup_full"), (10, "beta"),
                        (21, "turned_off"), (22, "crashed"), (24, "send_error"), (26, "update"), (27, "rollback")):
            for light in (0, 100):
                back = screen(app, s + light)
                fb = (ctypes.c_uint32 * (W * H)).from_buffer_copy(back)
                one.one(fb, back, int(not light))
                im = Image.frombuffer("RGBA", (W, H), bytes(fb), "raw", "BGRA", 0, 1).convert("RGB")
                im.save(out / f"{name}_{'light' if light else 'dark'}.png")
                seen[name, light] = im
        m = menu_dll(d, "m", "-DVCFG_NEW_YEAR=1")
        mw, mh, pal, pix = menu(m, 3)
        im = Image.new("RGB", (W, H), (59, 69, 55))
        rgba = b"".join(pal[v * 4 + 2:v * 4 + 3] + pal[v * 4 + 1:v * 4 + 2] + pal[v * 4:v * 4 + 1] + pal[v * 4 + 3:v * 4 + 4] for v in pix)
        p = Image.frombytes("RGBA", (mw, mh), rgba)
        im.paste(p, (60, 60), p)
        im.save(out / "ingame_menu.png")
        seen["menu", 0] = seen["menu", 100] = im
        keys = ["games", "game_settings", "overlay", "plugin", "checkup_full", "beta"]
        sheet = Image.new("RGB", (4 * 960, 3 * 540))
        for i, k in enumerate(keys):
            for j, light in enumerate((0, 100)):
                sheet.paste(seen[k, light].resize((960, 540), Image.LANCZOS), ((i % 2 * 2 + j) * 960, i // 2 * 540))
        sheet.save(out / "newyear_sheet.png")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--hashes"]:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            print("\n".join(hashes(pathlib.Path(tmp), pathlib.Path(sys.argv[2]).resolve() if sys.argv[2:] else ROOT, "-DVCFG_NEW_YEAR=0")))
    elif sys.argv[1:2] == ["--png"]:
        png(sys.argv[2])
    else:
        main()
