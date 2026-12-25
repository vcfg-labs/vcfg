#!/usr/bin/env python3
"""The menu and the FPS counter have one size on real and on generated frames.

With Render scale and shared buffers the screen shows the game's own smaller picture on every real frame and a full one on every
generated frame. Seen on the console on 2026-12-24 (1440x810 next to 1920x1080, 120 Hz): the panel jumped between two sizes, 11 %
apart. Runs osd_xy_fit of the plugin and the lines of osd8.ll that turn a pixel of the picture into one of the panel.
"""
import json, re, subprocess, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLANG = str(Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"]) / "clang.exe")
MAIN = (ROOT / "classic/source/main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
LL = (ROOT / "classic/shaders/osd8.ll").read_text(encoding="utf-8").replace("\r\n", "\n")
at = MAIN.index("static uint32_t osd_xy_fit(")
FIT = MAIN[at:MAIN.index("\n}\n", at) + 3]
body = LL[LL.index("  %ss0 = lshr i32 %xy, 12"):LL.index("  %inx = icmp")]
IR = "target triple = \"x86_64-pc-windows-msvc\"\ndefine i32 @panel_px(i32 %xy, i32 %qx, i32 %qy) {\n" + body + "  %r0 = shl i32 %sy, 16\n  %r = or i32 %r0, %sx\n  ret i32 %r\n}\n"
C = r"""
#include <stdint.h>
#include <stdio.h>
static uint32_t g_bw;
""" + FIT + r"""
extern uint32_t panel_px(uint32_t xy, uint32_t qx, uint32_t qy);
static uint32_t width(uint32_t xy, uint32_t pw) { uint32_t q = 0; while ((panel_px(xy, q, 0) & 0xFFFFu) < pw) q++; return q; }
int main(void)
{
    static const struct { uint32_t W, w; } s[] = { { 1920, 1600 }, { 1920, 1440 }, { 1920, 1280 }, { 1920, 960 }, { 3840, 3200 }, { 3840, 2880 }, { 3840, 2560 }, { 3840, 1920 }, { 3200, 2400 }, { 2560, 1920 } };
    int bad = 0;
    for (unsigned i = 0; i < sizeof(s) / sizeof(s[0]); i++) {
        g_bw = s[i].W;
        const uint32_t full = 64u | 64u << 16, xy = osd_xy_fit(full, s[i].w);
        if (osd_xy_fit(full, s[i].W) != full) { printf("FAIL the full picture is changed\n"); bad++; }
        for (uint32_t pw = 16; pw <= 1024; pw += 16) {        /* every panel width, and its place, on the screen in pixels of the full picture */
            const double a = width(xy, pw) * (double)s[i].W / s[i].w, x = (xy & 0xFFFu) * (double)s[i].W / s[i].w, y = (xy >> 16 & 0xFFFu) * (double)s[i].W / s[i].w;
            if (a < pw - 0.01 || a > pw + 2.0 || x < 62.0 || x > 64.0 || y < 62.0 || y > 64.0) { printf("FAIL %u of %u: a panel of %u is %.1f wide at %.1f, %.1f\n", s[i].w, s[i].W, pw, a, x, y); bad++; break; }
        }
        for (uint32_t q = 0; q < 1024; q++) {                 /* the exact fraction, both ways alike */
            const uint32_t r = panel_px(xy, q, q), want = (uint32_t)((uint64_t)q * s[i].W / s[i].w);
            if ((r & 0xFFFFu) != want || r >> 16 != want) { printf("FAIL %u of %u: pixel %u takes %u, not %u\n", s[i].w, s[i].W, q, r & 0xFFFFu, want); bad++; break; }
        }
    }
    for (uint32_t q = 0; q < 1024; q++) if ((panel_px(32u | 2u << 12 | 32u << 16, q, q) & 0xFFFFu) != q * 3u / 2u || (panel_px(64u, q, q) & 0xFFFFu) != q) { printf("FAIL the 1280x720 generated frame, pixel %u\n", q); bad++; break; }
    g_bw = 1920;
    for (uint32_t w = 400; w < 1920; w++) { const uint32_t xy = osd_xy_fit(64u | 64u << 16, w); if (width(xy, 464) * 1920.0 / w > 464.0 * 1.02 + 1920.0 / w) { printf("FAIL %u wide\n", w); bad++; break; } }
    printf("%d wrong\n", bad);
    return bad != 0;
}
"""
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    (d / "s.ll").write_text(IR, encoding="utf-8"); (d / "t.c").write_text(C, encoding="utf-8")
    subprocess.run([CLANG, "-O1", "-w", str(d / "s.ll"), str(d / "t.c"), "-o", str(d / "t.exe")], check=True)
    r = subprocess.run([str(d / "t.exe")], capture_output=True, text=True)
print(r.stdout, end="")
assert r.returncode == 0
assert re.search(r"%y00 = lshr i32 %xy, 16\n  %y0 = and i32 %y00, 4095\n", LL), "the place does not take the bits of the scale"
print("PASS test_osd_fit")
