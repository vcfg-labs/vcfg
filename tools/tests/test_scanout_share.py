#!/usr/bin/env python3
"""scanout_share (main.c "scanout_share core", plugin_load, debug_hooks.h canvas boot reserve).

The generated-frame scanout of a netpool canvas must be in game DirectMemory (VideoOut refused the pool scanout with
0x80290013 on CUSA10249, wave5 trace 18.72 s). With /data/bb_probe/scanout_share a canvas start with the netpool armed
takes the 2.36 display reserve (8 MB, 2 MB aligned, WC_GARLIC, top of DirectMemory) in plugin_load, before the game's
arenas, as classic 2.36 does (boot-CUSA10249.prev.txt: pre_mem 0x800000 @0x136a00000, RegisterBuffers extended 3 -> 4).

1. Decision (clang -> lli): ss_flag_text / ss_want truth table; on the console numbers of CUSA10249 the netpool fit
   goes NP_FIT_NONE (13.11: free 0x800000, no reserve; then the refused pool scanout) -> NP_FIT_ALL with the reserve
   (2.36 numbers at frame 120: free 64K 0x1f0000 beside the held 8 MB), and never takes a pool scanout with a reserve.
2. Flag off = the old code: the debug hook's canvas boot reserve reduces to the 571903c expression when g_ss_held is 0,
   the plugin_load block allocates nothing unless the flag reads on, and nothing else in main.c changed.
SS_REV=<rev> runs 1 against that revision (571903c: fails, no scanout_share core).
"""
import os
import subprocess
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import test_netpool as tn  # noqa: E402
import test_poolbig as tp  # noqa: E402

ROOT = tn.ROOT
BASE = "571903c"

TEST = r"""
#define MB 0x100000ull
static const uint64_t GRP[NP_NG] = { CV_WEIGHT_OFFSET, CV_HISTORY_OFFSET - CV_WEIGHT_OFFSET, CV_CODE_OFFSET - CV_HISTORY_OFFSET,
                                     CV_DEPTH_A_OFFSET - CV_CODE_OFFSET, CV_POOL_BYTES - CV_DEPTH_A_OFFSET };
static void fill(NpFitIn *in, uint64_t dm64, uint64_t dmbig, uint64_t flex, int res)
{
    memset(in, 0, sizeof(*in));
    in->scan = 0x800000; in->dm_64k = dm64; in->dm_big = dmbig; in->flex = flex; in->own = 0x40000;
    in->hist = GRP[NP_G_HISTORY]; in->lite_ring = CV_LITE_POOL_RING; in->lite_flex = CV_LITE_FLEX_BYTES;
    in->flex_margin = 0x800000; in->have_reserve = res;
}
int main(void)
{
#ifndef SS_RESERVE
    ASSERT(!"no scanout_share core in main.c");
#else
    /* flag file text */
    ASSERT(ss_flag_text("") == 1); ASSERT(ss_flag_text("1\n") == 1); ASSERT(ss_flag_text("all") == 1);
    ASSERT(ss_flag_text("0") == 0); ASSERT(ss_flag_text(" \r\n0\n") == 0); ASSERT(ss_flag_text(NULL) == 0);
    /* who takes the reserve: only flag + canvas + netpool, no bench, no reserve yet, no failed start, not late alloc */
    ASSERT(ss_want(1, 1, 1, 0, 0, 0, 0, 0) == 1);   /* CUSA10249: shave_mode 0 reg_mode 0 (boot-CUSA10249.txt line 1) */
    ASSERT(ss_want(1, 1, 1, 0, 3, 0, 0, 0) == 1);
    ASSERT(ss_want(1, 1, 1, 0, 1, 1, 0, 0) == 1);
    long n = 0, on = 0;
    for (int f = 0; f < 2; f++) for (int c = 0; c < 2; c++) for (int np = 0; np < 2; np++) for (int b = 0; b < 2; b++)
    for (int sm = 0; sm < 4; sm++) for (int rm = 0; rm < 3; rm++) for (int pf = 0; pf < 2; pf++) for (int hp = 0; hp < 2; hp++) {
        int w = ss_want(f, c, np, b, sm, rm, pf, hp);
        int late = sm == 2 || (sm == 1 && rm == 2);   /* 2.36 late alloc (main.c plugin_load late_alloc) */
        ASSERT(w == (f && c && np && !b && !pf && !hp && !late));
        n++; on += w;
    }
    printf("ss_want: %ld inputs, %ld take the reserve\n", n, on);
    ASSERT(on == 8);   /* shave_mode 0 / 3 x reg_mode 0..2 (6) + shave_mode 1 x reg_mode 0..1 (2) */
    /* CUSA10249 memory, port/scan/wave5: the netpool view 0x20051c000, 32 MB, all five groups */
    NpPlan p; NpFitIn in;
    np_plan_at(&p, 0x20051c000ull, 32 * MB, GRP);
    ASSERT(p.mask == NP_ALL);
    /* 13.11 canvas start (trace-CUSA10249.txt 18.72): free 0x800000 = the scanout, no reserve -> no fit */
    fill(&in, 0x800000, 0x800000, 0x500000, 0);
    ASSERT(np_fit(&p, &in) == NP_FIT_NONE);
    ASSERT(!np_dm_fits(&in, 0));   /* 0x800000 < 0x800000 + 4 MB margin + own 0x40000 */
    /* boot arithmetic: after the arenas the canvas start had 0xe00000 free (boot-CUSA10249.txt:23), 2.36 with its 8 MB
       early reserve 0x600000 (boot-CUSA10249.prev.txt:24): the reserve is the whole difference */
    ASSERT(0xe00000 - SS_RESERVE == 0x600000);
    /* with the reserve, frame 120 (2.36: DM free 64K=0x1f0000 2M=0x0 ours=0x800000, boot-CUSA10249.prev.txt:120) */
    fill(&in, 0x1f0000, 0x0, 0x500000, 1);
    ASSERT(np_fit(&p, &in) == NP_FIT_ALL);
    ASSERT(np_dm_fits(&in, 0));
    ASSERT(0x1f0000 - 0x40000 == 0x1b0000);   /* left to the game: more than the 0x30000 2.36 left (f120..f600) */
#ifdef NP_SCAN_MARGIN
    ASSERT(np_fit_scan(&p, &in, 0x20051c000ull, 32 * MB, 0x7f8000) == NP_FIT_NONE);   /* never a pool scanout */
#endif
    /* the edge: the reserve needs only own (control + base) in 64 KB blocks */
    fill(&in, 0x3ffff, 0, 0, 1); ASSERT(np_fit(&p, &in) == NP_FIT_NONE);
    fill(&in, 0x40000, 0, 0, 1); ASSERT(np_fit(&p, &in) == NP_FIT_ALL);
    /* the reserve fits the 1080p scanout (have_reserve = g_pre_mem && g_pre_size >= one, one = 0x7f8000) */
    ASSERT(SS_RESERVE >= 0x7f8000);
#endif
    printf(g_fail ? "scanout_share decision: FAILED\n" : "scanout_share decision: passed\n");
    return g_fail;
}
"""


def core_at(rev):
    main = tn.MAIN_C if rev is None else tp.show(rev, "classic/source/main.c")
    core = tp.np_core_at(rev)
    if "/* scanout_share core */" in main:
        core += tn.between(main, "/* scanout_share core */", "/* end scanout_share core */")
    return core


def run_decision(rev):
    import json
    import tempfile
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    llvm = pathlib.Path(cfg["llvm_bin"])
    out = pathlib.Path(tempfile.mkdtemp(prefix="scanout_share_test_"))
    src = out / "t.c"
    src.write_text(tn.PRELUDE + tn.PH_SHADER_H.replace("#pragma once", "") + tn.PH_CORE + tn.CV_DEFS + tp.pp_tail_src()
                   + core_at(rev) + TEST, encoding="utf-8")
    bc = out / "t.bc"
    subprocess.run([str(llvm / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-Wall", "-Wextra", "-Werror",
                    "-Wno-format", "-Wno-unused-function", "-Wno-unused-variable", "-fno-builtin", "-emit-llvm", "-c",
                    str(src), "-o", str(bc)], check=True)
    r = subprocess.run([str(llvm / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True, text=True)
    print(r.stdout, end="")
    return r.returncode


def strip_ss(text):
    """main.c minus every scanout_share addition: must equal the base revision"""
    s = text.find("/* scanout_share core */")
    e = text.find("static int mbufs_ready(uint32_t handle)", s)
    text = text[:s] + text[e:]
    text = text.replace("                g_ss_prev_fail = 1;\n", "")
    text = text.replace("static int g_ss_prev_fail = 0;    // scanout_share: the previous start did not reach frame 120 (boot marker)\n", "")
    a = text.find("        {\n            int ss_flag = ")
    b = text.find("                if (want) ss_take_reserve();\n            }\n        }\n", a)
    text = text[:a] + text[b + len("                if (want) ss_take_reserve();\n            }\n        }\n"):]
    a = text.find("    if (g_canvas_mode && g_ss_held)\n")
    b = text.find("#ifdef CV_10BIT_FORMAT", a)
    return text[:a] + text[b:]


def static_checks():
    m = tn.MAIN_C
    base_m = tp.show(BASE, "classic/source/main.c")
    assert strip_ss(m) == base_m, "main.c: only the scanout_share lines differ from " + BASE
    h = (tn.SRC / "debug_hooks.h").read_text(encoding="utf-8")
    base_h = tp.show(BASE, "classic/source/debug_hooks.h")
    # with g_ss_held == 0 the hook is the base expression
    off = h.replace("(!g_pre_mem || g_ss_held) && g_cfg.shave_mode != 1", "!g_pre_mem && g_cfg.shave_mode != 1")
    off = off.replace("CV_BOOT_RESERVE - ((g_ss_held && g_pre_mem) ? g_pre_size : 0u);", "CV_BOOT_RESERVE;")
    for add in ("// scanout_share (main.c \"scanout_share core\"): 1 once plugin_load took the 8 MB display reserve of a canvas start\n"
                "// (g_pre_mem). The canvas boot reserve below then reports only the rest of the canvas budget.\n"
                "static int g_ss_held = 0;\n",
                "                // scanout_share: the scanout part of the budget is already held (g_pre_mem), only the rest is reported\n"):
        assert off.count(add) == 1, add
        off = off.replace(add, "")
    assert off == base_h, "debug_hooks.h: with g_ss_held 0 the base code"
    assert h.count("g_ss_held = 1") == 0 and m.count("g_ss_held = 1;") == 1, "set only after the reserve was mapped"
    blk = tn.between(m, "        {\n            int ss_flag = ", "if (want) ss_take_reserve();")
    assert "(m == 8 && !g_bench_enabled && g_canvas_mode) ? ss_flag_read() : 0" in blk and "if (ss_flag) {" in blk
    pl = m[m.find("s32 attr_public plugin_load("):]
    assert pl.find("ss_take_reserve();") > pl.find("dev override: late_alloc active") > 0
    assert pl.find("ss_take_reserve();") < pl.find("early display memory try"), "before the classic early block"
    assert pl.find("ss_take_reserve();") > pl.find("np_install(cv_classic_title())"), "after the netpool is armed"
    take = tn.between(m, "static void ss_take_reserve(void)", "static int mbufs_ready(")
    assert "0x200000, 3 /*WC_GARLIC*/" in take and "0x33, 0, phys, 0x200000" in take and "g_own_alloc++" in take
    assert "sceKernelReleaseDirectMemory(phys, SS_RESERVE)" in take, "a failed map gives the block back"
    # the frame-120 consumers of the reserve are the existing ones
    act = tn.between(m, "static void safe_try_activate(uint32_t handle)", "static uint64_t g_pace_next")
    assert "if (!m && g_pre_mem && g_pre_size >= one) {" in act
    assert "in.have_reserve = g_pre_mem && g_pre_size >= one;" in m
    assert "if (g_pre_mem && g_pre_size >= one) return dm_avail(0x10000u) >= rest;" in m
    print("scanout_share static checks: passed")


def main():
    rev = os.environ.get("SS_REV")
    if rev:
        rc = run_decision(rev)
        print(f"revision {rev}: exit {rc}")
        sys.exit(rc)
    static_checks()
    rc = run_decision(None)
    if rc:
        sys.exit(rc)
    print("scanout_share tests: all passed")


if __name__ == "__main__":
    main()
