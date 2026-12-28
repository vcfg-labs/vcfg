#!/usr/bin/env python3
"""The menu and the counter have their own colours in every scan-out format.

Seen on 2026-12-25 on a capture card and on a TV: in CUSA08519 the plate was cyan where it is yellow. That game's buffers are
A8B8G8R8 (0x80002200), red in the lowest byte; the palette was always written for A8R8G8B8 (0x80000000), blue there. In the players' logs
of 2.38-beta2 39 consoles and 16 titles have 0x80002200.

The real overlay/vov.c draws the menu and the counter; the palette goes the way of the frame: byte k of an entry -> component k (osd8.ll) ->
component k of the picture (the T# maps x, y, z, w one to one, fg8_table.h) -> the colour VideoOut reads there. It must be the design's.
Also: a game that changes its format gets the panel drawn anew, though nothing on it has changed, in every one of the ring's bitmaps.
"""
import json
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLANG = str(Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"]) / "clang.exe")
SRC = ROOT / "classic" / "source"
MAIN = (SRC / "main.c").read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
VOV = (ROOT / "overlay" / "vov.c").read_text(encoding="utf-8")

# the way of an entry through the shader and the T#: one to one, in both copies of osd8 and for both paths (canvas_scene_texture = make_t)
for ll in ("classic/shaders/osd8.ll", "overlay/osd8.ll"):
    t = (ROOT / ll).read_text(encoding="utf-8")
    for k, shift in enumerate((0, 8, 16)):
        src = "%pc" if not shift else f"%c{k}s"
        assert not shift or f"%c{k}s = lshr i32 %pc, {shift}\n" in t, (ll, k)
        assert f"%c{k}i = and i32 {src}, 255\n" in t and f"%c{k} = uitofp i32 %c{k}i to float\n" in t, (ll, k)
        assert f"%s{k} = extractelement <4 x float> %cc0, i32 {k}\n" in t and f"%d{k} = fsub float %r{k}, %s{k}\n" in t, (ll, k)
        assert re.search(rf"%v{k} = insertelement <4 x float> \S+, float %o{k}, i32 {k}\n", t), (ll, k)
FG8 = (SRC / "fg8_table.h").read_text(encoding="utf-8").replace("\r\n", "\n")
assert "t[3] = 4u | (5u << 3) | (6u << 6) | (7u << 9) | (tidx << 20) | (9u << 28);" in FG8[FG8.index("static inline void make_t_ex("):], "the T# swizzle"
hook = MAIN[MAIN.index("int32_t sceVideoOutRegisterBuffers_hook("):]
call = re.search(r"\n +(vov_set_\w+\([^;]*\);)", hook)
assert call, "RegisterBuffers tells the overlay the format"

C = r"""
#include <stdio.h>
#include <string.h>
#include "vov.c"
typedef struct { uint32_t format; } VoAttr;
static void registered(uint32_t format) { const VoAttr a = { format }, *attr = &a; @CALL@ }
/* what VideoOut takes for red, green, blue: the component of the T# (8_8_8_8 and 2_10_10_10, x = the lowest bits) */
static const struct { uint32_t fmt; int r, g, b, pq; } F[] = {
    { 0x80000000u, 2, 1, 0, 0 },   /* A8R8G8B8 */
    { 0x80002200u, 0, 1, 2, 0 },   /* A8B8G8R8 */
    { 0x88000000u, 2, 1, 0, 0 },   /* A2R10G10B10, sRGB */
    { 0x88060000u, 2, 1, 0, 0 },   /* A2R10G10B10 */
    { 0x88740000u, 2, 1, 0, 1 },   /* A2R10G10B10, BT.2020 PQ */
};
static uint8_t mem[VOV_MEM_SZ];
static uint32_t shown(const uint8_t *pal, int i, int f) { const uint8_t *e = pal + 4 * i; return (uint32_t)e[F[f].r] << 16 | (uint32_t)e[F[f].g] << 8 | e[F[f].b]; }
static int bad;
static void look(const uint8_t *pal, int f, const char *what)
{
    for (int i = 1; i < C_N; i++) {
        const uint32_t s = shown(pal, i, f), want = F[f].pq ? to_hdr(k_rgb[i]) : k_rgb[i];
        if (s != want || pal[4 * i + 3] != 255) { printf("0x%08x %s: colour %d is %06x on the screen, not %06x\n", F[f].fmt, what, i, s, want); bad++; }
    }
    if (F[f].pq && !((shown(pal, C_YELLOW, f) >> 16) > (shown(pal, C_YELLOW, f) & 255u))) { printf("PQ yellow has more blue than red\n"); bad++; }
}
static void draw(int f, int menu)
{
    const uint8_t *pal, *pix; unsigned w, h;
    VovMenu m; VovCounter k;
    memset(&m, 0, sizeof(m)); memset(&k, 0, sizeof(k));
    strcpy(m.title, "GAME"); m.nrows = 1; strcpy(m.rows[0].label, "Frame generation"); m.rows[0].kind = VOV_TOGGLE; m.rows[0].on = 1;
    k.out_fps_x10 = 600; k.frame_ms_x10 = 30; k.detailed = 1;
    if (!(menu ? vov_menu(&m, &pal, &pix, &w, &h) : vov_counter(&k, &pal, &pix, &w, &h))) { printf("nothing drawn\n"); bad++; return; }
    look(pal, f, menu ? "menu" : "counter");
    /* a text blend: pair 0 of the counter is yellow on ink; its last level is the full text colour */
    if (!menu && !F[f].pq && shown(pal, 16 + 15, f) != k_rgb[C_YELLOW]) { printf("0x%08x: the text is %06x\n", F[f].fmt, shown(pal, 16 + 15, f)); bad++; }
}
int main(void)
{
    const int n = (int)(sizeof(F) / sizeof(F[0]));
    vov_init(mem);
    draw(0, 0); draw(0, 1);                                   /* nothing registered yet: A8R8G8B8 */
    for (int a = 0; a < n; a++) for (int b = 0; b < n; b++) { /* every change of the format, with the same menu and counter before and after */
        registered(F[a].fmt); draw(a, 0); draw(a, 1); draw(a, 0);
        registered(F[b].fmt); draw(b, 0); draw(b, 1); draw(b, 0);
    }
    /* the same format again (a game that registers a second group) draws nothing anew: the ring keeps its bitmaps */
    const int before = g_cur; const uint32_t h0 = g_hash[before];
    registered(F[n - 1].fmt); draw(n - 1, 0);
    if (g_cur != before || g_hash[before] != h0) { printf("drawn anew without need\n"); bad++; }
    printf("%d wrong\n", bad);
    return bad != 0;
}
""".replace("@CALL@", call[1])


def run(vov: str):
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "vov.c").write_text(vov, encoding="utf-8")
        (d / "t.c").write_text(C, encoding="utf-8")
        subprocess.run([CLANG, "-O0", "-w", "-I", str(d), "-I", str(ROOT / "overlay"), str(d / "t.c"), "-o", str(d / "t.exe")], check=True)
        return subprocess.run([str(d / "t.exe")], capture_output=True, text=True)


r = run(VOV)
print(r.stdout, end="")
assert r.returncode == 0, "wrong colours"
for a, b in (("if (g_red_low) rgb", "if (0) rgb"), ("for (unsigned i = 0; i < VOV_NBUF; i++) g_hash[i] = 0;\n}\n\nstatic uint32_t pack", "}\n\nstatic uint32_t pack")):
    assert VOV.count(a) == 1, a
    assert run(VOV.replace(a, b)).returncode != 0, ("a broken copy passes", a)
print("PASS test_overlay_colours")
