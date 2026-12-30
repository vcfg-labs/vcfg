#!/usr/bin/env python3
"""The upper line of the DETAIL counter (classic/source/osd_game.h): the game's own frames, the size of its scene, who enlarges it.

A size that nobody has measured is left out, one from before a change of the render mode does not count, a menu is no scene, the line is
never wider than the longest one below it, and SMALL and a start without a size draw exactly what they drew before."""
import json, re, subprocess, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
CLANG = str(Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"]) / "clang.exe")
SRC = ROOT / "classic" / "source"
C = r'''
#include <string.h>
#include "osd_game.h"
#include "vov.c"
static int bad;
static void is(uint32_t own, uint32_t w, uint32_t h, uint32_t ow, uint32_t oh, int by, const char *want)
{
    char b[40]; ogl_line(b, sizeof(b), own, w << 16 | h, ow, oh, by);
    if (strcmp(b, want)) { printf("[%s] not [%s]\n", b, want); bad++; }
}
#define CK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); bad++; } } while (0)
static uint8_t mem[VOV_MEM_SZ];
static uint32_t draw(int det, const char *badge, const char *game, unsigned *w, unsigned *h)
{
    const uint8_t *pal, *pix; uint32_t s = 2166136261u;
    vov_init(mem); vov_set_format(0x80000000u);
    VovCounter k; memset(&k, 0, sizeof(k)); k.out_fps_x10 = 1200; k.frame_ms_x10 = 102; k.detailed = det; snprintf(k.badge, sizeof(k.badge), "%s", badge); snprintf(k.game, sizeof(k.game), "%s", game);
    CK(vov_counter(&k, &pal, &pix, w, h));
    for (unsigned i = 0; i < *w * *h; i++) s = (s ^ pix[i]) * 16777619u;
    return s;
}
int main(void)
{
    is(300, 1742, 980, 1920, 1080, OGL_GAME, "GAME 30 \xc2\xb7 980P \xe2\x86\x92 1080P");
    is(400, 1280, 720, 1920, 1080, OGL_SHARP, "GAME 40 \xc2\xb7 720P \xe2\x86\x92 1080P SHARP");
    is(400, 1280, 720, 1920, 1080, OGL_SOFT, "GAME 40 \xc2\xb7 720P \xe2\x86\x92 1080P SOFT");
    is(300, 1920, 1080, 1920, 1080, OGL_SHARP, "GAME 30 \xc2\xb7 1080P");
    is(300, 1920, 1072, 1920, 1080, OGL_GAME, "GAME 30 \xc2\xb7 1072P");
    is(300, 0, 0, 1920, 1080, OGL_SHARP, "GAME 30");
    is(0, 1742, 980, 1920, 1080, OGL_GAME, "980P \xe2\x86\x92 1080P");
    is(0, 0, 0, 1920, 1080, OGL_GAME, "");
    is(300, 1440, 1080, 1920, 1080, OGL_SHARP, "GAME 30 \xc2\xb7 1440X1080 \xe2\x86\x92 1080P");       /* the filter does not fit: left out */
    is(1196, 1920, 2160, 3840, 2160, OGL_SHARP, "GAME 120 \xc2\xb7 1920X2160 \xe2\x86\x92 2160P");
    is(300, 2560, 1440, 1920, 1080, OGL_GAME, "GAME 30 \xc2\xb7 1440P \xe2\x86\x92 1080P");
    is(1200, 1440, 1080, 2560, 1080, OGL_GAME, "GAME 120 \xc2\xb7 1440X1080");                          /* two odd sizes: the output is left out */
    OglSize s; memset(&s, 0, sizeof(s));
    CK(ogl_size(&s, 0, 1920, 1080, 500, 0) == 0);                          /* no frame seen */
    CK(ogl_size(&s, 1, 1920, 1080, 9, 0) == 0);                            /* a menu */
    CK(ogl_size(&s, 2, 1742, 980, 900, 0) == (1742u << 16 | 980u));
    CK(ogl_size(&s, 3, 512, 288, 20, 0) == (1742u << 16 | 980u));          /* a menu later: what was known stays */
    CK(ogl_size(&s, 4, 0, 0, 0, 0) == 0);                                  /* but not for ever: a film */
    CK(ogl_size(&s, 5, 1742, 980, 900, 0) == (1742u << 16 | 980u));
    CK(ogl_size(&s, 5, 1742, 980, 900, 2) == 0);                           /* another mode: the old frame does not count */
    CK(ogl_size(&s, 6, 1280, 720, 900, 2) == (1280u << 16 | 720u));
    unsigned w0, h0, w, h, wl, hl;
    const uint32_t plain = draw(1, "QUALITY", "", &w0, &h0), small = draw(0, "", "", &w, &h), small2 = draw(0, "", "GAME 30", &wl, &hl);
    CK(h0 == 64 && small == small2 && w == wl && h == hl);                 /* SMALL never has the line */
    CK(draw(1, "QUALITY", "GAME 30", &w, &h) != plain && w == w0 && h == 64);
    (void)draw(1, "PERFORMANCE X4 120HZ", "", &wl, &hl);
    (void)draw(1, "PERFORMANCE X4 120HZ", "GAME 30 \xc2\xb7 1440X1080 \xe2\x86\x92 1080P", &w, &h);
    { const uint8_t *pal, *pix; unsigned a, b, c;                          /* never narrower again, and drawn over its whole width */
      VovCounter k; memset(&k, 0, sizeof(k)); vov_init(mem); k.out_fps_x10 = 1200; CK(vov_counter(&k, &pal, &pix, &a, &h)); k.out_fps_x10 = 600; CK(vov_counter(&k, &pal, &pix, &b, &h));
      CK(a > 80 && b == a && pix[32 * b + 4] == C_YELLOW && pix[32 * b + b - 5] == C_YELLOW);
      k.detailed = 1; CK(vov_counter(&k, &pal, &pix, &c, &h)); snprintf(k.game, sizeof(k.game), "GAME 30 \xc2\xb7 1742X980"); CK(vov_counter(&k, &pal, &pix, &a, &h)); k.game[0] = 0; CK(vov_counter(&k, &pal, &pix, &b, &h));
      CK(a > c && b == a && pix[32 * b + 4] == C_INK); }
    CK(w == wl && h == 64 && w <= VOV_W);                                  /* never wider than the longest line below it */
    printf(bad ? "%d wrong\n" : "test_osd_game: OK\n", bad);
    return bad != 0;
}
'''
main = (SRC / "main.c").read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
io = main[main.index("static uint32_t ogl_io(uint32_t every)"):]
io = io[:io.index("\n}\n")]
assert "if (g_cfg.overlay <= 0 || (g_cfg.overlay & 1) || g_flips + g_vo_submit_flips < OGL_FLIPS) return every;" in io, "no look when the line is not on the screen"
assert main.count("ogl_io(ua_looking(rm_looking()))") == 1
with tempfile.TemporaryDirectory() as d:
    for ny in (0, 1):
        (Path(d) / "t.c").write_text(C, encoding="utf-8")
        exe = Path(d) / f"t{ny}.exe"
        subprocess.run([CLANG, "-O1", "-Wall", "-Wno-unused-function", f"-DVCFG_NEW_YEAR={ny}", f"-I{SRC}", f"-I{ROOT / 'overlay'}", str(Path(d) / "t.c"), "-o", str(exe)], check=True)
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
        print(r.stdout, end="")
        assert r.returncode == 0
