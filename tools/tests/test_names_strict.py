#!/usr/bin/env python3
"""pm4_names_t (pm4scan.c): the strict verdict beside today's, on small lists.

Strict (sst) differs from st in one way: a draw whose write is not proven never makes an overwritten target whole again (2 -> 1), and a depth target of
unknown size or address counts as one over everything it may cover. Not proven: CB_TARGET_MASK, CB_SHADER_MASK or CB_COLOR_CONTROL not set in this frame,
a scissor (screen, window, generic, viewport 0 when PA_SC_MODE_CNTL_0 enables it) smaller than the target.
1. a mask that is not set: today lifts, strict does not
2. a scissored draw: refused; a scissor alone set wide behind it: the next draw lifts; the viewport scissor only when enabled
3. DB_DEPTH_SLICE not set: today one byte, strict every target from the base on within the largest one; DB_Z_INFO not set: strict, everything
4. a normal frame: both the same, nothing would change; the counters
Broken copies fail."""
import pathlib
import subprocess
import sys

import host_cc
import test_velfind as tv

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "names_strict"

C = tv.C[:tv.C.index("static pm4_find_t key(void)")] + r"""
#define N0 0x1524c80000ull
#define OTHER (N0 + 0x100000ull)
static pm4_names_t K;
static void one(void)
{
    memset(&K, 0, sizeof(K)); K.n = 8; K.readable = rd; K.clock = clk;
    K.key[2].base = N0; K.key[2].fmt = 5; K.key[2].num = 7; K.key[2].pitch = PITCH; K.key[2].rows = ROWS;
}
static void go(void) { pm4_names_begin(&K); pm4_names_list(&K, m, at); }
static int wc(void) { return K.st[2] == 1u && K.sst[2] == 2u; }
#define KNOWN() do { ctx(0x08E, 0xFu); ctx(0x08F, 0xFu); ctx(0x202, 0xCC0010u); ctx(0x200, 0); } while (0)
#define OVER() do { cb(0, OTHER, 10, 0); draw(); } while (0)
int main(void)
{
    one();
    /* 1. no mask in this frame */
    at = 0; ctx(0x202, 0xCC0010u); ctx(0x200, 0); cb(0, N0, 5, 7); draw(); go(); OK(K.st[2] == 1 && K.sst[2] == 1);   /* 0 -> 1 is allowed */
    OVER(); go(); OK(K.st[2] == 2 && K.sst[2] == 2);
    cb(0, N0, 5, 7); draw(); go(); OK(K.st[2] == 1 && K.sst[2] == 2 && wc() && K.cnt.lift == 1 && K.cnt.lift_unproven == 1 && K.cnt.mask_unseen == 3 && !K.cnt.cc_unseen);
    at = 0; ctx(0x08E, 0xFu); ctx(0x08F, 0xFu); ctx(0x200, 0); cb(0, N0, 5, 7); draw(); OVER(); cb(0, N0, 5, 7); draw(); go();
    OK(K.st[2] == 1 && K.sst[2] == 2 && K.cnt.cc_unseen == 3 && !K.cnt.mask_unseen);
    /* 2. a scissor */
    at = 0; KNOWN(); cb(0, N0, 5, 7); draw(); OVER(); ctx(0x091, (ROWS / 2u) << 16 | PITCH); cb(0, N0, 5, 7); draw(); go();
    OK(K.st[2] == 1 && K.sst[2] == 2 && K.cnt.sciss == 1 && K.cnt.lift_unproven == 1);
    ctx(0x091, 0x40004000u); draw(); go(); OK(K.st[2] == 1 && K.sst[2] == 1 && K.cnt.sciss == 1 && K.cnt.draws == 4);   /* no new target: the scissor alone */
    at = 0; KNOWN(); cb(0, N0, 5, 7); draw(); OVER(); ctx(0x090, 8u); cb(0, N0, 5, 7); draw(); go(); OK(K.st[2] == 1 && K.sst[2] == 2);   /* TL */
    at = 0; KNOWN(); cb(0, N0, 5, 7); draw(); OVER(); ctx(0x082, ROWS << 16 | (PITCH - 128u)); cb(0, N0, 5, 7); draw(); go(); OK(K.st[2] == 1 && K.sst[2] == 2);
    at = 0; KNOWN(); cb(0, N0, 5, 7); draw(); OVER(); ctx(0x082, (ROWS - 8u) << 16 | (PITCH - 64u)); cb(0, N0, 5, 7); draw(); go(); OK(K.st[2] == 1 && K.sst[2] == 1);   /* the padding of a tiled target: whole */
    at = 0; KNOWN(); cb(0, N0, 5, 7); draw(); OVER(); ctx(0x095, 64u << 16 | 64u); cb(0, N0, 5, 7); draw(); go(); OK(K.st[2] == 1 && K.sst[2] == 1 && !K.cnt.sciss);
    at = 0; KNOWN(); cb(0, N0, 5, 7); draw(); OVER(); ctx(0x095, 64u << 16 | 64u); ctx(0x292, 2u); cb(0, N0, 5, 7); draw(); go(); OK(K.st[2] == 1 && K.sst[2] == 2);
    at = 0; KNOWN(); ctx(0x00D, ROWS << 16 | PITCH); ctx(0x082, ROWS << 16 | PITCH); ctx(0x091, ROWS << 16 | PITCH); cb(0, N0, 5, 7); draw(); OVER(); cb(0, N0, 5, 7); draw(); go();
    OK(K.st[2] == 1 && K.sst[2] == 1 && !K.cnt.sciss && !K.cnt.sciss_unseen);   /* just as large */
    /* 3. depth */
    at = 0; KNOWN(); cb(0, N0, 5, 7); draw(); ctx(0x010, 3u); ctx(0x014, (uint32_t)((N0 - 0x1000u) >> 8)); ctx(0x200, 6u); draw(); go();
    OK(K.st[2] == 1 && K.sst[2] == 2 && K.cnt.zslice_unseen == 1 && wc());
    ctx(0x017, 15u); draw(); go(); OK(K.st[2] == 1 && K.sst[2] == 1);   /* drawn again with 1024 texels in front of it: proven, whole again */
    at = 0; KNOWN(); cb(0, N0, 5, 7); draw(); ctx(0x010, 3u); ctx(0x014, (uint32_t)((N0 - 0x1000u) >> 8)); ctx(0x017, 15u); ctx(0x200, 6u); draw(); go();
    OK(K.st[2] == 1 && K.sst[2] == 1 && !K.cnt.zslice_unseen);
    at = 0; KNOWN(); cb(0, N0, 5, 7); draw(); ctx(0x010, 3u); ctx(0x014, (uint32_t)((N0 + 0x10000000u) >> 8)); ctx(0x200, 6u); draw(); go();
    OK(K.st[2] == 1 && K.sst[2] == 1 && K.cnt.zslice_unseen == 1);   /* farther than the largest target */
    at = 0; KNOWN(); cb(0, N0, 5, 7); draw(); ctx(0x200, 6u); draw(); go(); OK(K.st[2] == 1 && K.sst[2] == 2 && K.cnt.zinfo_unseen == 1);
    at = 0; KNOWN(); cb(0, N0, 5, 7); draw(); ctx(0x010, 0u); ctx(0x200, 6u); draw(); go(); OK(K.st[2] == 1 && K.sst[2] == 1 && !K.cnt.zinfo_unseen);   /* no depth target */
    at = 0; KNOWN(); cb(0, N0, 5, 7); draw(); ctx(0x010, 3u); ctx(0x200, 6u); draw(); go(); OK(K.st[2] == 1 && K.sst[2] == 2 && K.cnt.zinfo_unseen == 1);   /* no base */
    at = 0; KNOWN(); ctx(0x200, 1u); ctx(0x015, 0x1234u); cb(0, N0, 5, 7); draw(); go(); OK(K.cnt.stencil_w == 1 && K.sst[2] == 1);
    /* 4. a normal frame */
    at = 0; KNOWN(); zb(0x1700000000ull, 1); cb(0, N0, 5, 7); draw(); OVER(); cb(0, N0, 5, 7); draw(); go();
    OK(K.st[2] == 1 && K.sst[2] == 1 && !wc() && K.cnt.lift == 1 && !K.cnt.lift_unproven && !K.cnt.mask_unseen && !K.cnt.cc_unseen && !K.cnt.zslice_unseen && !K.cnt.zinfo_unseen &&
       K.cnt.sciss_unseen == 3 && K.cnt.draws == 3);
    OVER(); go(); OK(K.st[2] == 2 && K.sst[2] == 2);
    printf("strict %s\n", bad ? "FAIL" : "ok");
    return bad != 0;
}
"""
BROKEN = [
    ("strict lifts as today", "if (k->sst[i] == 2u && (un || narrow)) k->cnt.lift_unproven++; else k->sst[i] = 1u;", "k->sst[i] = 1u;"),
    ("the scissor is not asked", "const uint32_t narrow = x0 || y0 || x1 + 128u <= n->pitch || y1 + 64u <= n->rows;", "const uint32_t narrow = 0;"),
    ("the viewport scissor always", "if (j == 3u && !(k->mode0 & 2u)) continue;", ""),
    ("a scissor alone is not seen", "else if (k->sdirty) names_draw(k, 0u);", ""),
    ("a depth slice not set is one byte", "k->at[i] - za < k->zmax) k->sst[i] = 2u;", "k->at[i] - za < 1u) k->sst[i] = 2u;"),
    ("a depth base not set is nothing", "k->cnt.zinfo_unseen++;\n        for (uint32_t i = 0; i < PM4_NAMES; i++) if (k->sst[i] == 1u) k->sst[i] = 2u;", "k->cnt.zinfo_unseen++;"),
]


def build(name: str, edit=None) -> pathlib.Path:
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    t = (SRC / "pm4scan.c").read_text(encoding="utf-8", errors="replace")
    if edit:
        assert t.count(edit[1]) == 1, edit
        t = t.replace(edit[1], edit[2])
    (d / "pm4scan.c").write_text(t, encoding="utf-8")
    (d / "t.c").write_text("#include <stdarg.h>\n" + C, encoding="utf-8")
    subprocess.run(host_cc.cmd("-O1", "-Wall", "-Wno-unused-function", "-Wno-unused-variable", "-I", str(d), "-I", str(SRC), str(d / "t.c"), "-o", str(d / "t.exe")), check=True)
    return d / "t.exe"


def main() -> int:
    r = subprocess.run([str(build("real"))], capture_output=True, text=True, timeout=60)
    print(r.stdout, end="")
    ok = r.returncode == 0
    for i, e in enumerate(BROKEN):
        if subprocess.run([str(build(f"broken{i}", e))], capture_output=True, timeout=60).returncode == 0:
            print(f"FAIL: broken copy '{e[0]}' passes")
            ok = False
    print("test_names_strict:", f"OK, {len(BROKEN)} broken copies fail" if ok else "FAIL")
    return not ok


if __name__ == "__main__":
    sys.exit(main())
