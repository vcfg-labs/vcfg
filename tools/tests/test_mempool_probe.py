#!/usr/bin/env python3
"""mempool_probe.h: the walk of the address space and the reading of the block counts, on made-up address spaces; and that the
probe only reads: none of the calls that take, give, map or write memory stands in it."""
import pathlib
import re
import subprocess
import sys

import host_cc

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "mempool_probe"
HDR = (SRC / "mempool_probe.h").read_text(encoding="utf-8")
CORE = HDR[HDR.index("/* mpp core"):HDR.index("/* end mpp core */")] + "#define MPP_PAGE 0x4000u\n" + HDR[HDR.index("/* mpp runs core"):HDR.index("/* end mpp runs core */")]
MAIN = (SRC / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
C = r"""
#include <stdio.h>
#include <stdint.h>
#include <string.h>
@CORE@
#define MB 0x100000ull
static MppVq r[64]; static int n; static uint32_t asked; static int stuck, endless;
static int vq(uint64_t va, MppVq *q)
{
    asked++;
    if (endless) { *q = (MppVq){ va, va + 0x4000, 3, 0, 0, 1, 0, 1 }; return 0; }
    if (stuck && asked > 3) { *q = r[0]; return 0; }
    for (int i = 0; i < n; i++) if (r[i].end > va) { *q = r[i]; return 0; }
    return -1;
}
static void pool(uint64_t at, uint64_t len, int type, int on) { r[n++] = (MppVq){ at, at + len, on ? 0x33 : 0, type, 0, 0, 1, on }; }
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); return 1; } } while (0)
int main(void)
{
    static MppWalk w;
    r[n++] = (MppVq){ 0x400000, 0x400000 + 50 * MB, 5, 0, 1, 0, 0, 1 };                    /* the program: flexible */
    r[n++] = (MppVq){ 0x880000000, 0x880000000 + 8 * MB, 0x33, 3, 0, 1, 0, 1 };            /* direct */
    r[n++] = (MppVq){ 0x890000000, 0x890000000 + 7 * MB, 0, 0, 0, 0, 0, 0 };               /* a bare reservation: nothing of these */
    pool(0x1000000000, 100 * MB, 0, 1); pool(0x1000000000 + 100 * MB, 900 * MB, 0, 0);
    pool(0x4000000000, 8 * MB, 3, 1); pool(0x4000000000 + 8 * MB, 8 * MB, 3, 0); pool(0x4001000000, 8 * MB, 3, 1);
    pool(0x5000000000, MB, 3, 1); pool(0x5000000000 + MB, MB, 10, 1);
    mpp_walk(vq, 1000, &w);
    CHECK(w.complete && w.regions == 10 && w.nwin == 3 && !w.lost);
    CHECK(w.flexible == 50 * MB && w.direct == 8 * MB && w.pool_committed == 118 * MB && w.pool_reserved == 908 * MB);
    CHECK(w.w[1].lo == 0x4000000000 && w.w[1].hi == 0x4001800000 && w.w[1].committed == 16 * MB && w.w[1].parts == 2 && w.w[1].type == 3 && w.w[1].prot == 0x33);
    CHECK(w.w[0].type == 0 && w.w[0].reserved == 900 * MB && w.w[2].type == -2);
    /* a cap, an answer that does not move on, an answer without end, nothing at all */
    asked = 0; mpp_walk(vq, 4, &w); CHECK(!w.complete && w.regions == 4 && asked == 4);
    asked = 0; stuck = 1; mpp_walk(vq, 1000, &w); CHECK(!w.complete && w.regions == 3); stuck = 0;
    asked = 0; endless = 1; mpp_walk(vq, 500, &w); CHECK(!w.complete && asked == 500); endless = 0;
    n = 0; mpp_walk(vq, 1000, &w); CHECK(!w.complete && !w.regions);
    for (int i = 0; i < 14; i++) pool((uint64_t)(i + 1) << 36, MB, 3, 1);                   /* more windows than there is room for: the sums hold */
    mpp_walk(vq, 1000, &w); CHECK(w.complete && w.nwin == MPP_WINS && w.lost == 2 && w.pool_committed == 14 * MB);
    /* the counts: 118 MB used = 1888 blocks */
    MppStats s = { 100, 60, 1800, 88 };
    CHECK(mpp_agree(&s, 118 * MB) && mpp_agree(&s, 120 * MB) && !mpp_agree(&s, 59 * MB) && !mpp_agree(&s, 236 * MB) && mpp_free_mb(&s) == 10);
    MppStats z = { 0, 0, 0, 0 }, neg = { 1, 1, -5, 1900 }; CHECK(!mpp_agree(&z, 0) && !mpp_agree(&neg, 118 * MB));
    MppStats big = { 70000, 0, 1, 0 }; CHECK(mpp_free_mb(&big) == 4375);
    static MppRuns r; memset(&r, 0, sizeof(r));   /* used pages 0..14, 100, the last two of 2071 */
    for (uint64_t o = 0; o < 2071; o++) mpp_run_add(&r, o * MPP_PAGE, o < 15 || o == 100 || o >= 2069);
    mpp_run_end(&r);
    CHECK(r.used == 18 && r.runs == 3 && !strcmp(r.t, " 0x0+0x3c000 0x190000+0x4000 0x2054000+0x8000"));
    memset(&r, 0, sizeof(r)); for (uint64_t o = 0; o < 5000; o++) mpp_run_add(&r, o * MPP_PAGE, o & 1); mpp_run_end(&r); CHECK(r.used == 2500 && r.runs == 2500 && strlen(r.t) < sizeof(r.t));
    memset(&r, 0, sizeof(r)); mpp_run_end(&r); CHECK(!r.used && !r.runs && !r.t[0]);
    puts("ok");
    return 0;
}
"""


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    c, exe = OUT / "t.c", OUT / "t.exe"
    c.write_text(C.replace("@CORE@", CORE), encoding="utf-8")
    subprocess.run(host_cc.cmd("-std=c11", "-O1", "-Wall", "-Werror", str(c), "-o", str(exe)), check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout
    print("walk and counts:", r.stdout.strip())
    code = re.sub(r"//[^\n]*", "", HDR)
    calls = set(re.findall(r"\b(sce\w+|alloc_\w+|vcfg_hook_\w+|gi_put|ph_ps4_\w+|vcfg_probe_copy|memset|memcpy)\s*\(", re.sub(r'"[^"\n]*"', '""', code)))
    allowed = {"sceKernelVirtualQuery", "sceKernelLoadStartModule", "sceKernelDlsym", "sceKernelGetProcessTime",
               "sceKernelGetDirectMemorySize", "sceKernelOpen", "memset", "memcpy", "vcfg_probe_copy"}
    assert calls <= allowed, f"not read only: {calls - allowed}"
    # the only function it calls by address is GetBlockStats
    assert re.findall(r"= \((\w+)\)im\[(\d)\]\.fn", code) == [("MppStatsFn", "0")] and '{ "sceKernelMemoryPoolGetBlockStats",' in code
    print("read only: it calls", ", ".join(sorted(calls)))
    assert MAIN.index("mpp_io_tick(sceKernelGetProcessTime());") > MAIN.index("static void *io_thread(")
    assert "if (!g_bench_enabled) mpp_boot();" in MAIN and "if (!g_mpp.on ||" in code
    print("test_mempool_probe: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
