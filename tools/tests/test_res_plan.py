#!/usr/bin/env python3
"""Beta21 P2: classic/source/mem_fit.h (fit margins) and classic/source/res_plan.h (resolution-aware planner).

Compiles the real headers on the PC (host cc) and checks against an independent Python model:
  1. mem_fit: mf_r2m rounding; DM margin 32 MiB (+2 MiB rounding), flex 6 MiB, sysflex 16 MiB, exact boundaries.
  2. buffer bytes: linear 1080p 8 MiB, 1440p 16 MiB, 4K 32 MiB; Neo tiled 1080p 10 MiB (pitch 256, height 128 rule).
  3. tier table: 1080p / 1440p / 4K x neo x free DM: first fit wins, 2 buffers then 1, tiers native > 1080 > 900 > 720.
  4. the 720p x1 floor wins when only that fits; nothing fits -> nbuf 0, "none fits".
  5. no double allocation: a reserve >= total is used as is; a smaller reserve is released first (RP_RELEASE_DM) and
     counted as free; the invariant own_scanout_dm <= plan.total holds in every case.
"""
from __future__ import annotations
import os, pathlib, subprocess, sys

import host_cc  # noqa: E402  (tools/tests)

HERE = pathlib.Path(__file__).resolve().parent
ROOT = pathlib.Path(os.environ.get("VCFG_TEST_ROOT", str(HERE.parents[1]))).resolve()
SRC = ROOT / "classic" / "source"
OUT = pathlib.Path(os.environ.get("VCFG_TEST_OUT", str(ROOT / "build" / "tests" / "res_plan"))).resolve()
MIB = 1 << 20

C = r"""
#include <stdio.h>
#include <stdlib.h>
#include "res_plan.h"
int main(int argc, char **argv)
{
    (void)argc;
    if (argv[1][0] == 'f') {   /* f n big flex sys -> fit flags */
        size_t n = strtoull(argv[2], 0, 0);
        MemAvail a = { strtoull(argv[3], 0, 0), 0, strtoull(argv[4], 0, 0), strtoull(argv[5], 0, 0) };
        printf("%zu %d %d %d\n", mf_r2m(n), mf_fit_dm(&a, n), mf_fit_flex(&a, n), mf_fit_sys(&a, n));
    } else {                   /* p w h neo tiled big reserve */
        MemAvail a = { strtoull(argv[6], 0, 0), 0, 0, 0 };
        size_t res = strtoull(argv[7], 0, 0);
        ResPlan r = res_plan(strtoul(argv[2], 0, 0), strtoul(argv[3], 0, 0), atoi(argv[4]), atoi(argv[5]), &a, res);
        printf("%u %u %u %u %zu %zu %u %s %d\n", r.w, r.h, r.nbuf, r.tiled, r.buf_bytes, r.total, r.where, r.why,
               rp_invariant_ok(&r, r.where == RP_RESERVE ? 0 : r.total));
    }
    return 0;
}
"""

fails = 0
def check(c, msg):
    global fails
    if not c:
        print("CHECK FAILED:", msg); fails += 1

def r2m(n): return (n + 0x1FFFFF) & ~0x1FFFFF
def r64k(n): return (n + 0xFFFF) & ~0xFFFF
def buf(w, h, tiled):
    pa, ha = (255, 127) if tiled else (127, 0)
    return r2m(r64k(((w + pa) & ~pa) * ((h + ha) & ~ha) * 4))

OUT.mkdir(parents=True, exist_ok=True)
(OUT / "t.c").write_text(C, encoding="utf-8")
exe = OUT / "t"
subprocess.run(host_cc.cmd("-O1", "-Wall", "-Werror", "-I", str(SRC), str(OUT / "t.c"), "-o", str(exe)), check=True)

def run(*a): return subprocess.run([str(exe), *map(str, a)], check=True, capture_output=True, text=True).stdout.split()
def plan(w, h, neo, tiled, big, res=0):
    o = run("p", w, h, neo, tiled, big, res)
    return dict(w=int(o[0]), h=int(o[1]), n=int(o[2]), tiled=int(o[3]), buf=int(o[4]), total=int(o[5]),
                where=int(o[6]), why=" ".join(o[7:-1]), inv=int(o[-1]))

def model(w, h, neo, tiled, big, res=0):
    tl = 1 if (neo and tiled) else 0
    tiers = [(w, h, "native")] + [t for t in ((1920, 1080, "1080p"), (1600, 900, "900p"), (1280, 720, "720p"))
                                  if t[0] < w and t[1] < h]
    for tw, th, name in tiers:
        one = buf(tw, th, tl)
        for n in (2, 1):
            tot = one * n
            if res >= tot: return (tw, th, n, tot, 1, name)
            if big + res >= r2m(tot) + 32 * MIB: return (tw, th, n, tot, 3 if res else 2, name)
    return (1280, 720, 0, 0, 0, "none fits")

# 1. mem_fit
for n, big, flex, sys_ in [(10 * MIB, 42 * MIB, 16 * MIB, 26 * MIB), (10 * MIB, 42 * MIB - 1, 16 * MIB - 1, 26 * MIB - 1),
                           (10 * MIB + 1, 44 * MIB, 16 * MIB + 1, 26 * MIB + 1), (10 * MIB + 1, 44 * MIB - 1, 0, 0)]:
    o = list(map(int, run("f", n, big, flex, sys_)))
    check(o[0] == r2m(n), f"r2m {n}")
    check(o[1] == int(big >= r2m(n) + 32 * MIB), f"fit_dm {n} {big}")
    check(o[2] == int(flex >= n + 6 * MIB), f"fit_flex {n} {flex}")
    check(o[3] == int(sys_ >= n + 16 * MIB), f"fit_sys {n} {sys_}")
print("mem_fit boundaries ok")

# 2. buffer bytes
check(plan(1920, 1080, 0, 0, 1 << 40)["buf"] == 8 * MIB, "1080p linear 8 MiB")
check(plan(2560, 1440, 0, 0, 1 << 40)["buf"] == 16 * MIB, "1440p linear 16 MiB")
check(plan(3840, 2160, 0, 0, 1 << 40)["buf"] == 32 * MIB, "4K linear 32 MiB")
check(plan(1920, 1080, 1, 1, 1 << 40)["buf"] == 10 * MIB, "1080p Neo tiled 10 MiB")
check(plan(1920, 1080, 0, 1, 1 << 40)["tiled"] == 0, "tiled ignored on a base PS4")

# 3. tier table
for (w, h) in [(1920, 1080), (2560, 1440), (3840, 2160), (1280, 720)]:
    for neo, tiled in [(0, 0), (1, 0), (1, 1)]:
        for big_mib in [0, 34, 42, 48, 66, 74, 80, 100, 130, 200, 400, 1000]:
            p = plan(w, h, neo, tiled, big_mib * MIB)
            m = model(w, h, neo, tiled, big_mib * MIB)
            got = (p["w"], p["h"], p["n"], p["total"], p["where"], p["why"])
            check(got == m, f"{w}x{h} neo={neo} tiled={tiled} big={big_mib}M: {got} != {m}")
            check(p["inv"] == 1, "invariant")
print("tier table ok")
p = plan(2560, 1440, 1, 0, 80 * MIB)    # 2 x 16 + 32 = 64 fits; 4K style tiers above native absent
check((p["w"], p["h"], p["n"]) == (2560, 1440, 2), f"1440p native x2 {p}")
p = plan(2560, 1440, 1, 0, 60 * MIB)    # native x2 needs 64, x1 16+32 = 48 fits
check((p["w"], p["h"], p["n"]) == (2560, 1440, 1), f"1440p native x1 before 1080p x2 {p}")
p = plan(2560, 1440, 1, 0, 40 * MIB)    # 1440 x1 needs 48; 1080p x2 = 16+32 = 48 no; 1080p x1 = 8+32 = 40 yes
check((p["w"], p["h"], p["n"], p["why"]) == (1920, 1080, 1, "1080p"), f"{p}")

# 4. floor and none
p = plan(3840, 2160, 1, 0, 40 * MIB)
check((p["w"], p["h"], p["n"], p["why"]) == (1920, 1080, 1, "1080p"), f"{p}")
p = plan(3840, 2160, 1, 1, 42 * MIB)    # tiled 720p x1: 1280 -> 1280, 720 -> 768 rows: 4 MiB -> 4 + 32 = 36 fits
check(p["n"] >= 1 and p["total"] <= 42 * MIB, f"{p}")
p = plan(3840, 2160, 1, 0, 35 * MIB)    # 720p x1 = 4 MiB (+32 = 36) does not fit
check(p["n"] == 0 and p["why"] == "none fits" and p["total"] == 0 and p["where"] == 0, f"none fits {p}")
p = plan(3840, 2160, 1, 0, 36 * MIB)
check((p["w"], p["h"], p["n"]) == (1280, 720, 1) and p["buf"] == 4 * MIB, f"720p x1 floor {p}")

# 5. reserve: no double allocation
p = plan(2560, 1440, 1, 0, 0, 64 * MIB)
check(p["where"] == 1 and p["n"] == 2 and p["w"] == 2560, f"reserve as is {p}")
p = plan(2560, 1440, 1, 0, 0, 100 * MIB)
check(p["where"] == 1 and p["total"] <= 100 * MIB, f"big reserve as is {p}")
p = plan(2560, 1440, 1, 0, 0, 40 * MIB)    # too small for 1440p: reserve covers 1080p x2 = 16 MiB? no: 1440p x1 = 16 as is
check(p["where"] == 1 and p["total"] <= 40 * MIB and p["inv"] == 1, f"{p}")
p = plan(3840, 2160, 1, 0, 40 * MIB, 20 * MIB)   # 4K x1 = 32 MiB: release the 20 MiB reserve (counts as free) -> 60 MiB
check(p["where"] in (1, 3) and p["inv"] == 1, f"{p}")
p = plan(3840, 2160, 1, 0, 64 * MIB, 28 * MIB)   # released reserve need not merge with the largest range: max(64, 28) >= 64: 4K x1 released first
check((p["w"], p["h"], p["n"], p["where"]) == (3840, 2160, 1, 3), f"release first {p}")
p = plan(3840, 2160, 1, 0, 0, 0)
check(p["where"] == 0 and p["n"] == 0, f"{p}")
for big in range(0, 200, 6):
    for res in (0, 8 * MIB, 20 * MIB, 64 * MIB):
        p = plan(3840, 2160, 1, 1, big * MIB, res)
        check(p["inv"] == 1 and (p["where"] != 1 or res >= p["total"]), f"inv big={big} res={res} {p}")
        check(p["where"] != 3 or res > 0, "release only with a reserve held")
print("reserve cases ok")

print("FAILS:", fails) if fails else print("PASS test_res_plan")
sys.exit(1 if fails else 0)
