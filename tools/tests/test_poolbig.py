#!/usr/bin/env python3
"""poolbig (main.c "poolbig core" np_fit_scan, canvas_np_choose, safe_try_activate): the scanout in the pool.

1. Decision on the console numbers of the frame-120 lines (port/scan/wave4/netpool-*.txt, 32 MB pools, the real view
   addresses): CUSA00207, CUSA05571, CUSA08519 (no reserve) and CUSA13323 (display reserve) give NP_FIT_ALL exactly as
   before; CUSA10249 (DirectMemory free 0x800000 = the 8 MB scanout, FlexibleMemory 0x500000, view 20051c000) gives
   NP_FIT_NONE before poolbig and NP_FIT_SCAN after it, with the scanout inside the pool, after the five groups, on the
   64 KB grid by absolute address.
2. Byte-for-byte: on a grid of inputs (pool sizes 0..32 MB, view offsets, free memory, reserve on / off) the decision
   equals np_fit (netpool.h, unchanged since BASE) whenever that one is not NP_FIT_NONE; NP_FIT_SCAN only for all five groups in the
   pool, no reserve, room for the scanout and own + 4 MB margin of game DirectMemory.
3. Source guards on main.c: np_fit_scan only behind np_fit == NP_FIT_NONE; the pool scanout is never freed (released
   = forgotten), never g_pre_mem, never the one-group path; a refused RegisterBuffers ends as CANVAS LOWMEM did.

POOLBIG_REV=<rev> runs 1 against main.c of that revision (3299672: fails on CUSA10249, as it must).
"""
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import test_netpool as tn  # noqa: E402

ROOT = tn.ROOT
BASE = "3299672"


def show(rev, path):
    return subprocess.run(["git", "-C", str(ROOT), "show", f"{rev}:{path}"], capture_output=True, text=True,
                          encoding="utf-8", check=True).stdout


def np_core_at(rev):
    """netpool core (netpool.h) + the poolbig core of main.c (absent before poolbig)"""
    np_h = tn.NP_H if rev is None else show(rev, "classic/source/netpool.h")
    main = tn.MAIN_C if rev is None else show(rev, "classic/source/main.c")
    core = tn.between(np_h, "/* netpool core */", "/* end netpool core */")
    if "/* poolbig core */" in main:
        core += tn.between(main, "/* poolbig core */", "/* end poolbig core */")
    return core


DECIDE = r"""
#define MB 0x100000ull
static const uint64_t GRP[NP_NG] = { CV_WEIGHT_OFFSET, CV_HISTORY_OFFSET - CV_WEIGHT_OFFSET, CV_CODE_OFFSET - CV_HISTORY_OFFSET,
                                     CV_DEPTH_A_OFFSET - CV_CODE_OFFSET, CV_POOL_BYTES - CV_DEPTH_A_OFFSET };
/* canvas_np_choose without the kernel: np_fit, then (poolbig) np_fit_scan */
static int decide(const NpPlan *p, const NpFitIn *in, uint64_t size, uint64_t one, uint64_t *at)
{
    int f = np_fit(p, in);
    *at = 0;
#ifdef NP_SCAN_MARGIN
    if (f == NP_FIT_NONE) { f = np_fit_scan(p, in, size, one); if (f == NP_FIT_SCAN) *at = np_scan_at(p, size, one); }
#else
    (void)size; (void)one;
#endif
    return f;
}
static void fill(NpFitIn *in, uint64_t dm64, uint64_t dmbig, uint64_t flex, int res)
{
    memset(in, 0, sizeof(*in));
    in->scan = 0x800000; in->dm_64k = dm64; in->dm_big = dmbig; in->flex = flex; in->own = 0x40000;
    in->hist = GRP[NP_G_HISTORY]; in->lite_ring = CV_LITE_POOL_RING; in->lite_flex = CV_LITE_FLEX_BYTES;
    in->flex_margin = 0x800000; in->have_reserve = res;
}
int main(void)
{
    static const struct { const char *t; uint64_t va, dm64, dmbig, flex; int res; } C[5] = {
        { "CUSA00207", 0x2142a8000ull, 0x1100000, 0x1000000, 0x1a00000, 0 },
        { "CUSA05571", 0x201fe8000ull, 0x61b0000, 0x6000000, 0x7200000, 0 },
        { "CUSA08519", 0x20ba18000ull, 0x2bd00000, 0x2bc00000, 0x3600000, 0 },
        { "CUSA13323", 0x2014b4000ull, 0x1d0000, 0x0, 0x300000, 1 },
        { "CUSA10249", 0x20051c000ull, 0x800000, 0x800000, 0x500000, 0 } };
    const uint64_t one = 0x7f8000;   /* safe_surface_stride of the 1080p titles (trace: scanout 0x7f8000) */
    for (int i = 0; i < 5; i++) {
        NpPlan p; NpFitIn in; uint64_t at;
        np_plan_at(&p, C[i].va, 32 * MB, GRP);
        fill(&in, C[i].dm64, C[i].dmbig, C[i].flex, C[i].res);
        int f = decide(&p, &in, 32 * MB, one, &at);
        printf("CASE %s mask 0x%x used 0x%llx fit %d at 0x%llx\n", C[i].t, p.mask, (unsigned long long)p.used, f,
               (unsigned long long)at);
        if (i < 4) { ASSERT(p.mask == NP_ALL); ASSERT(f == NP_FIT_ALL); ASSERT(at == 0); }
        else {
            ASSERT(p.mask == NP_ALL); ASSERT(p.used == 0x4000 + CV_POOL_BYTES);   /* the trace: 24854528 bytes placed */
            ASSERT(np_fit(&p, &in) == NP_FIT_NONE);                          /* as on the console */
            ASSERT(f == 4);                                                  /* NP_FIT_SCAN */
            ASSERT(at >= p.used); ASSERT(((C[i].va + at) & 0xFFFFull) == 0); ASSERT(at + 0x800000 <= 32 * MB);
            for (int g = 0; g < NP_NG; g++) ASSERT(p.off[g] + p.bytes[g] <= at);
        }
    }
#ifdef NP_SCAN_MARGIN
    /* grid: identical to np_fit whenever it said yes; SCAN only in its own corner */
    static const uint64_t sizes[7] = { 0, 4 * MB, 8 * MB, 16 * MB, 24 * MB, 0x2000000 - 0x7f8000 + CV_POOL_BYTES / 2, 32 * MB };
    static const uint64_t vas[4] = { 0x200000000ull, 0x203fe8000ull, 0x20051c000ull, 0x2014b4000ull };
    static const uint64_t dms[9] = { 0, 0x30000, 0x1d0000, 0x43ffff, 0x440000, 0x800000, 0xA00000, 0xC40000, 0x4000000 };
    static const uint64_t flexs[3] = { 0, 0x500000, 0x7200000 };
    long n = 0, nscan = 0;
    for (int s = 0; s < 7; s++) for (int v = 0; v < 4; v++) for (int a = 0; a < 9; a++) for (int b = 0; b < 9; b++)
    for (int x = 0; x < 3; x++) for (int r = 0; r < 2; r++) for (int o = 0; o < 3; o++) {
        uint64_t ones[3] = { 0x7f8000, 0x800000, 0x3fc000 };
        NpPlan p; NpFitIn in; uint64_t at;
        np_plan_at(&p, vas[v], sizes[s], GRP);
        fill(&in, dms[a], dms[b], flexs[x], r);
        int old = np_fit(&p, &in), f = decide(&p, &in, sizes[s], ones[o], &at);
        n++;
        if (old != NP_FIT_NONE) { ASSERT(f == old); ASSERT(at == 0); continue; }
        if (f == NP_FIT_NONE) continue;
        nscan++;
        ASSERT(f == NP_FIT_SCAN); ASSERT(p.mask == NP_ALL); ASSERT(!r); ASSERT(dms[a] >= 0x40000 + 0x400000);
        ASSERT(((vas[v] + at) & 0xFFFFull) == 0); ASSERT(at >= p.used);
        ASSERT(at + ((ones[o] + 0xFFFF) & ~0xFFFFull) <= sizes[s]);
    }
    printf("grid: %ld inputs, %ld NP_FIT_SCAN, the rest as np_fit\n", n, nscan);
    ASSERT(nscan > 0);
#endif
    printf(g_fail ? "poolbig decision: FAILED\n" : "poolbig decision: passed\n");
    return g_fail;
}
"""


def run_decision(rev):
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    llvm = pathlib.Path(cfg["llvm_bin"])
    out = pathlib.Path(tempfile.mkdtemp(prefix="poolbig_test_"))
    src = out / "t.c"
    src.write_text(tn.PRELUDE + tn.PH_SHADER_H.replace("#pragma once", "") + tn.PH_CORE + tn.CV_DEFS + np_core_at(rev) + DECIDE,
                   encoding="utf-8")
    bc = out / "t.bc"
    subprocess.run([str(llvm / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-Wall", "-Wextra", "-Werror",
                    "-Wno-format", "-Wno-unused-function", "-Wno-unused-variable", "-fno-builtin", "-emit-llvm", "-c", str(src),
                    "-o", str(bc)], check=True)
    r = subprocess.run([str(llvm / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True, text=True)
    print(r.stdout, end="")
    return r.returncode


def static_checks():
    m = tn.MAIN_C
    assert tn.NP_H == show(BASE, "classic/source/netpool.h"), "netpool.h (np_fit, the plan) unchanged since " + BASE
    choose = tn.between(m, "static int canvas_np_choose(size_t one)", "// Once per launch, after the activation")
    assert choose.count("np_fit_scan(") == 1 and "if (form == NP_FIT_NONE && !np_scan_refused())" in choose, \
        "np_fit_scan only where np_fit said no"
    assert choose.find("form = np_fit(pl, &in);") < choose.find("np_fit_scan("), "np_fit first"
    rel = tn.between(m, "static void release_early_mem(void)", "static void canvas_work_free(")
    assert rel.find("if (g_np_mem)") < rel.find("free_dm_block(&g_pre_mem"), "the pool scanout is forgotten, never freed"
    act = tn.between(m, "static void safe_try_activate(uint32_t handle)", "static uint64_t g_pace_next")
    blk = tn.between(act, "if (g_canvas_mode && g_cv_np_scan && !g_pre_mem) {", "#endif")
    blk = re.sub(r"//[^\n]*", "", blk)
    assert "g_pre_mem" not in blk.split("{", 1)[1] and "alloc_mbufs" not in blk, "the pool scanout is never g_pre_mem"
    assert "if (!m && g_pre_mem && g_pre_size >= one) {" in act
    assert "int og = g_np_mem ? 0 : safe_one_group(" in act, "no one-group re-registration of the game's buffers"
    ref = tn.between(act, "if (r1 < 0 && g_np_mem) {", 'if (r1 < 0) { g_attr = game_attr; canvas_lite_drop(); safe_refuse("REGISTER FAILED")')
    assert 'ladder_memo_classic_step4("CANVAS LOWMEM")' in ref and 'safe_refuse("CANVAS LOWMEM")' in ref
    assert "np_scan_refused_write(r1);" in ref
    assert m.count("g_mbuf_state == 1 && g_pre_mem == NULL && !g_np_mem") == 1
    assert m.count("g_mbuf_state == 1 && !g_pre_mem && !g_np_mem") == 1
    drop = tn.between(m, "static void canvas_np_drop(void)", "#endif")
    assert "g_cv_np_scan = 0; g_np_mem = 0;" in drop
    # no new kernel memory call in the poolbig lines (the pool is mapped once by the service)
    for ln in m.splitlines():
        if "poolbig" in ln.lower() or "g_np_mem" in ln or "g_cv_np_scan" in ln:
            for bad in ("sceKernelMunmap", "sceKernelMapDirectMemory", "sceKernelAllocateDirectMemory", "sceKernelReleaseDirectMemory",
                        "alloc_flex_gpu", "alloc_dm_range"):
                assert bad not in ln, f"poolbig line with {bad}: {ln.strip()}"
    print("poolbig static checks: passed")


def main():
    rev = os.environ.get("POOLBIG_REV")
    if rev:
        rc = run_decision(rev)
        print(f"revision {rev}: exit {rc}")
        sys.exit(rc)
    static_checks()
    rc = run_decision(None)
    if rc:
        sys.exit(rc)
    print("poolbig tests: all passed")


if __name__ == "__main__":
    main()
