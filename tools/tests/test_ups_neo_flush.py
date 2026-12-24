#!/usr/bin/env python3
"""upscale.h ups_bytes: the flush over the game's picture before our pass reads it covers all of it on a PS4 Pro.

A tiled picture takes align256(pitch) * align128(height) * 4 bytes there (main.c neo_tiled_scan_bytes, seen on a console), and pitch *
align64(height) * 4 on a base console. With the smaller number the last rows of tiles were not flushed (review 17). The real function
against both rules; on a base console, and for a linear picture, every number is the one of before. Both passes use it."""
import pathlib
import subprocess
import sys

import host_cc

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "ups_neo_flush"
UPS = (SRC / "upscale.h").read_text(encoding="utf-8")
MAIN = (SRC / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")


def fn(s: str, head: str) -> str:
    i = s.index(head)
    return s[i:s.index("\n}\n", i) + 3]


C = r"""
#include <stdio.h>
#include <stdint.h>
typedef struct { int tilingMode; uint32_t width, height, pitchInPixel; } VoAttr;
static int g_t_is_neo;
#define MAIN_C @MAIN@
@FN@
int main(void)
{
    static const uint32_t s[][3] = { { 1280, 720, 1280 }, { 1440, 810, 1472 }, { 1600, 900, 1600 }, { 1696, 954, 1728 }, { 1920, 1080, 1920 }, { 1536, 864, 1536 } };
    int bad = 0;
    for (unsigned i = 0; i < sizeof(s) / sizeof(s[0]); i++) for (int k = 0; k < 6; k++) {
        const int neo = k % 3 == 2 ? -1 : k % 3, linear = k / 3;
        const VoAttr a = { linear, s[i][0], s[i][1], s[i][2] };
        g_t_is_neo = neo;
        const uint32_t before = a.pitchInPixel * (linear ? a.height : (a.height + 63u) / 64u * 64u) * 4u;
        const uint32_t whole = (a.pitchInPixel + 255u) / 256u * 256u * ((a.height + 127u) / 128u * 128u) * 4u;
        const uint32_t want = neo > 0 && !linear ? whole : before, got = ups_bytes(&a, a.height);
        if (MAIN_C && linear) continue;   /* main.c keeps its rows on 16 for a linear picture */
        if (got != want || (neo > 0 && !linear && got < before)) { bad++; printf("%ux%u neo %d linear %d: 0x%x, not 0x%x\\n", s[i][0], s[i][1], neo, linear, got, want); }
    }
    return bad != 0;
}
"""


def run(f: str, *warn: str, main: int = 0) -> subprocess.CompletedProcess:
    OUT.mkdir(parents=True, exist_ok=True)
    c, exe = OUT / "t.c", OUT / "t.exe"
    c.write_text(C.replace("@FN@", f).replace("@MAIN@", str(main)), encoding="utf-8")
    subprocess.run(host_cc.cmd("-std=gnu11", "-O1", *(warn or ("-Wall", "-Werror")), str(c), "-o", str(exe)), check=True)
    return subprocess.run([str(exe)], capture_output=True, text=True)


def main() -> int:
    f = fn(UPS, "static uint32_t ups_bytes(")
    r = run(f)
    assert r.returncode == 0, r.stdout
    for a, b in (("g_t_is_neo > 0", "0"), ("+ 127u) & ~127u", "+ 63u) & ~63u"), ("g_t_is_neo > 0", "g_t_is_neo")):
        assert f.count(a) == 1 and run(f.replace(a, b), "-w").returncode, ("not caught", a)
    neo = fn(MAIN, "static size_t neo_tiled_scan_bytes(void)")
    assert "((g_pitch + 255u) & ~255u) * (size_t)((g_bh + 127u) & ~127u) * 4u" in neo, "the rule that was seen on a console"
    assert "src, ups_bytes(a, a->height), wait," in fn(UPS, "static uint32_t ups_pass(")
    assert "src, ups_bytes(a, UPS_OUT_H), wait," in fn(UPS, "static uint32_t shp_pass(")
    # main.c, every pass of 2.36, the post pass and the overlay of a canvas session (review block 14, 2): the same rule
    p = fn(MAIN, "static uint32_t pic_flush_bytes(uint32_t pitch, uint32_t h, uint32_t tidx)")
    p += "static uint32_t ups_bytes(const VoAttr *a, uint32_t h) { return pic_flush_bytes(a->pitchInPixel, h, a->tilingMode ? 8u : 10u); }\n"
    r = run(p.replace("return g_t_is_neo ?", "return g_t_is_neo > 0 ?"), main=1)   # -1 = not known yet: tile_idx_now has run before each call
    assert r.returncode == 0, r.stdout
    assert run(p.replace("+ 127u) & ~127u", "+ 15u) & ~15u"), "-w", main=1).returncode, "not caught"
    calls = [ln for ln in MAIN.split("\n") if "build_dcb_post8(mine" in ln or "build_dcb_canvas_osd(&mine" in ln or ("tail64, (int32_t)handle, mi1" in ln) or
             ("k_nop64_pkt, handle, mi1" in ln)]
    assert len(calls) == 6 and all("tidx, pic_flush_bytes(" in ln for ln in calls), calls
    print("test_ups_neo_flush: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
