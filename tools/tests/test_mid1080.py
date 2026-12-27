#!/usr/bin/env python3
"""GH-106 beta21 mid1080: a classic title with a large game buffer (even W x H, W >= 2560, H >= 1440) whose native
mids do not fit in DirectMemory (INERT: NO MBUF) gets one 1920x1080 pitch 1920 mid in a VideoOut group of its own (the
mid1080_probe size; VideoOut refused 1600x900 with 0x80290005); the warp writes it from the native inputs with a nearest
mapping src = floor(out * W / 1920) (CUSA13801 3200x1800 HDR PQ: scale 5/3; 3840x2160: exactly 2x).

A. host-compiled main.c helpers: beta_flag_eff as the flag reads /data/bb_probe/mid1080 (no file / "" / "1" = on,
   "0" / "off" = off), mid1080_fit (3200x1800 and 3840x2160 in; 1920x1080, 2560x1080 and odd sides out),
   mid1080_pitch / mid1080_stride (linear and Neo tiled), mid1080_res_ok, mid1080_mask, and mid1080_scale: the shader's
   mulhi(4 * out, S) equals floor(out * W / Wout) for every W in 2560..3840, H in 1440..2160 and every output coord.
B. main.c wiring: the safe_try_activate retry (gate, DirectMemory rule, one mid), the 1080p group attr, no one-group
   path, native history, the FG gates, the watchdog byte count, the RegisterBuffers-time reset, the re-register attr,
   the plugin_load flag read, the 1920x1080 warp grid, T#out at 1080p and the scale at +0x230 in tb and tb2, rcas8 /
   osd8 off the mid, g_mid1080 cleared on every refusal and wherever g_mbuf_state goes -1.
C. warp8 / warp8g IR: dims from T#cur, dne from T#out != T#cur width, sample at mulhi(4 * out, S) only when dne (the
   equal-size path keeps x = out), store at the output coord; shaders.h carries warp8 / warp8g at the baseline VGPRs.
"""
import json
import pathlib
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
LLVM = pathlib.Path(cfg["llvm_bin"])
SRC = ROOT / "classic" / "source"
SH = ROOT / "classic" / "shaders"
OUT = ROOT / "build" / "tests" / "mid1080"
MAIN_C = (SRC / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
SHADERS_H = (SRC / "shaders.h").read_text(encoding="utf-8")
fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL:", what)


def run_c(name, src):
    OUT.mkdir(parents=True, exist_ok=True)
    c = OUT / f"{name}.c"
    bc = OUT / f"{name}.bc"
    c.write_text(src, encoding="utf-8", newline="\n")
    r = subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-fno-builtin", "-w", "-I", str(SRC),
                        "-emit-llvm", "-c", str(c), "-o", str(bc)], capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr[-3000:])
        fails.append(f"{name}: compile failed")
        return ""
    r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True)
    out = r.stdout.decode("utf-8", "replace")
    if r.returncode != 0:
        print(out[-3000:])
        fails.append(f"{name}: exit {r.returncode}")
    return out


def func(src, sig):
    i = src.index(sig)
    j = src.index("\n}\n", i)
    return src[i:j + 2]


def line(src, sig):
    i = src.index(sig)
    return src[i:src.index("\n", i)]


# ---------------------------------------------------------------------------------------------------------------- A
flag = func(MAIN_C, "static int beta_flag_eff(const char *t, int def, int zero_off)")
fit = func(MAIN_C, "static int mid1080_fit(uint32_t bw, uint32_t bh)")
pitch = line(MAIN_C, "static uint32_t mid1080_pitch(uint32_t w)")
stride = func(MAIN_C, "static size_t mid1080_stride(uint32_t pitch, uint32_t h, int neo_tiled)")
late_ok = line(MAIN_C, "static uint32_t g_late_w, g_late_h, g_late_pitch;") + "\n" + line(MAIN_C, "static int late_size_ok(void) {") + "\n"
res_ok = late_ok + line(MAIN_C, "static int mid1080_res_ok(void)")
scale = func(MAIN_C, "static uint32_t mid1080_scale(uint32_t cur, uint32_t out_n)")
mask = line(MAIN_C, "static uint32_t mid1080_mask(uint32_t mask)")
CA = r'''
#include <stdio.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
static int g_mid1080 = 0;
static uint32_t g_bw = 0, g_bh = 0, g_pitch = 0;
static uint32_t g_mid1080_w, g_mid1080_h, g_mid1080_pitch;
static uint32_t g_mid1080_bw, g_mid1080_bh;
''' + flag + fit + pitch + "\n" + stride + res_ok + "\n" + mask + "\n" + scale + r'''
/* the safe_try_activate choice: 0 = no mid1080 */
static size_t pick(uint32_t bw, uint32_t bh, int neo_tiled) {
    if (!mid1080_fit(bw, bh)) return 0;
    uint32_t hw = 1920u, hh = 1080u, hp = mid1080_pitch(hw);
    g_mid1080 = 1; g_mid1080_w = hw; g_mid1080_h = hh; g_mid1080_pitch = hp; g_bw = bw; g_bh = bh;
    g_mid1080_bw = bw; g_mid1080_bh = bh;
    return mid1080_stride(hp, hh, neo_tiled);
}
/* warp8 / warp8g: x = mulhi(4 * out, S) */
static uint32_t wmap(uint32_t o, uint32_t S) { return (uint32_t)(((uint64_t)(o << 2) * (uint64_t)S) >> 32); }
/* every output coord of a 0..n-1 axis maps to floor(o * cur / n), inside the native axis */
static int axis_ok(uint32_t cur, uint32_t n) {
    uint32_t S = mid1080_scale(cur, n);
    for (uint32_t o = 0; o < n; o++) {
        uint32_t want = (uint32_t)(((uint64_t)o * cur) / n), got = wmap(o, S);
        if (got != want || got >= cur) { printf("FAIL map %u -> %u at %u: %u != %u\n", cur, n, o, got, want); return 0; }
    }
    return 1;
}
int main(void) {
    int bad = 0;
    static const struct { const char *t; int want; } F[] = {
        { NULL, 1 }, { "", 1 }, { "1", 1 }, { "on", 1 }, { "1\n", 1 },
        { "0", 0 }, { "0\n", 0 }, { " 0", 0 }, { "off", 0 }, { "off\r\n", 0 }, { "\toff", 0 },
    };
    for (unsigned i = 0; i < sizeof(F) / sizeof(F[0]); i++)
        if (beta_flag_eff(F[i].t, 1, 1) != F[i].want) { printf("FAIL flag '%s'\n", F[i].t ? F[i].t : "(no file)"); bad = 1; }
    /* CUSA13801: 3200x1800 HDR PQ, tiling 0 -> 1920x1080 pitch 1920 (VideoOut refused 1600x900), scale 5/3 */
    size_t s = pick(3200u, 1800u, 0);
    if (g_mid1080_w != 1920u || g_mid1080_h != 1080u || g_mid1080_pitch != 1920u || s != 0x880000u) { printf("FAIL 3200x1800 %ux%u p%u 0x%zx\n", g_mid1080_w, g_mid1080_h, g_mid1080_pitch, s); bad = 1; }
    if (!mid1080_res_ok()) { printf("FAIL res 3200x1800\n"); bad = 1; }
    if (mid1080_scale(3200u, 1920u) != 1789569707u || mid1080_scale(1800u, 1080u) != 1789569707u) { printf("FAIL scale 5/3 %u %u\n", mid1080_scale(3200u, 1920u), mid1080_scale(1800u, 1080u)); bad = 1; }
    if (wmap(3u, mid1080_scale(3200u, 1920u)) != 5u || wmap(1919u, mid1080_scale(3200u, 1920u)) != 3198u || wmap(1079u, mid1080_scale(1800u, 1080u)) != 1798u) { printf("FAIL 5/3 coords\n"); bad = 1; }
    s = pick(3200u, 1800u, 1);
    if (s != 0x900000u) { printf("FAIL 3200x1800 tiled 0x%zx\n", s); bad = 1; }
    /* 3840x2160 -> 1920x1080 pitch 1920: the mid1080_probe sizes */
    s = pick(3840u, 2160u, 0);
    if (g_mid1080_w != 1920u || g_mid1080_h != 1080u || g_mid1080_pitch != 1920u || s != 0x880000u) { printf("FAIL 3840x2160 0x%zx\n", s); bad = 1; }
    s = pick(3840u, 2160u, 1);
    if (s != 0x900000u) { printf("FAIL 3840x2160 tiled 0x%zx\n", s); bad = 1; }
    if (mid1080_scale(3840u, 1920u) != 0x80000000u || mid1080_scale(2160u, 1080u) != 0x80000000u) { printf("FAIL scale 2\n"); bad = 1; }
    for (uint32_t o = 0; o < 1920u; o++)   /* exactly 2x */
        if (wmap(o, 0x80000000u) != 2u * o) { printf("FAIL 2x at %u\n", o); bad = 1; break; }
    if (!mid1080_res_ok() || mid1080_mask(1u) != 0u || mid1080_mask(3u) != 2u || mid1080_mask(2u) != 2u) { printf("FAIL on\n"); bad = 1; }
    g_bw = 3200u; g_bh = 1800u;   /* the game re-registers another size: no generated frames */
    if (mid1080_res_ok()) { printf("FAIL res changed size\n"); bad = 1; }
    g_bw = 1920u; g_bh = 1080u;
    if (mid1080_res_ok()) { printf("FAIL res 1920x1080\n"); bad = 1; }
    g_bw = 3840u; g_bh = 2176u;
    if (mid1080_res_ok()) { printf("FAIL res 3840x2176\n"); bad = 1; }
    /* rejects: small buffers, odd sides */
    static const uint32_t R[][2] = { { 1920u, 1080u }, { 2560u, 1080u }, { 1920u, 1440u }, { 2558u, 1440u },
                                     { 3201u, 1800u }, { 3200u, 1799u }, { 2560u, 1441u } };
    for (unsigned i = 0; i < sizeof(R) / sizeof(R[0]); i++)
        if (mid1080_fit(R[i][0], R[i][1])) { printf("FAIL fit %ux%u\n", R[i][0], R[i][1]); bad = 1; }
    if (!mid1080_fit(2560u, 1440u)) { printf("FAIL fit 2560x1440\n"); bad = 1; }
    for (uint32_t w = 2560u; w <= 3840u; w += 2u)   /* every even size fits; the shader map is exact on each axis */
        for (uint32_t h = 1440u; h <= 2160u; h += 2u)
            if (!mid1080_fit(w, h)) { printf("FAIL fit %ux%u\n", w, h); bad = 1; h = 9999u; w = 9999u; }
    for (uint32_t w = 2560u; w <= 3840u && !bad; w += 2u) if (!axis_ok(w, 1920u)) bad = 1;
    for (uint32_t h = 1440u; h <= 2160u && !bad; h += 2u) if (!axis_ok(h, 1080u)) bad = 1;
    if (mid1080_pitch(1920u) != 1920u) { printf("FAIL pitch 1920\n"); bad = 1; }
    g_mid1080 = 0; g_bw = 2560u; g_bh = 1440u;
    if (!mid1080_res_ok() || mid1080_mask(1u) != 1u || mid1080_mask(3u) != 3u) { printf("FAIL off\n"); bad = 1; }
    /* a late start (frame 120) at 1920x1080: 4K, 1440p or another pitch later must not be written into those buffers */
    g_late_w = 1920u; g_late_h = 1080u; g_late_pitch = 1920u;
    static const struct { uint32_t w, h, p; int ok; } L[] = { { 1920u, 1080u, 1920u, 1 }, { 3840u, 2160u, 3840u, 0 }, { 2560u, 1440u, 2560u, 0 },
                                                             { 1280u, 720u, 1280u, 0 }, { 1920u, 1080u, 2048u, 0 }, { 1920u, 1080u, 1920u, 1 } };
    for (unsigned i = 0; i < sizeof(L) / sizeof(L[0]); i++) {
        g_bw = L[i].w; g_bh = L[i].h; g_pitch = L[i].p;
        if (mid1080_res_ok() != L[i].ok) { printf("FAIL late size %ux%u pitch %u\n", g_bw, g_bh, g_pitch); bad = 1; }
    }
    printf(bad ? "A: FAILED\n" : "A: OK\n");
    return bad;
}
'''
outA = run_c("mid1080_a", CA)
check("A: OK" in outA, "A: beta_flag_eff for the flag text, mid1080_stride, mid1080_res_ok, mid1080_mask")

# ---------------------------------------------------------------------------------------------------------------- B
sta = func(MAIN_C, "static void safe_try_activate(uint32_t handle)")
check(sta.index("g_mid1080 = 0;") < sta.index("if (!m && g_mid1080_on"), "B: safe_try_activate clears g_mid1080 first")
gate = re.search(r"if \(!m && g_mid1080_on && !g_canvas_mode && g_inject_on == 8 && mid1080_fit\(g_bw, g_bh\) && "
                 r"!g_scan_lin && !g_cv_720\) \{", sta)
check(gate is not None, "B: the retry runs only after NO MBUF, classic warp8, a large even buffer, no scan_lin, no 720 canvas")
if gate:
    blk = sta[gate.start():sta.index("\n    }\n", gate.start())]
    check("uint32_t hw = 1920u, hh = 1080u, hp = mid1080_pitch(hw);" in blk, "B: the mid is 1920x1080 pitch 1920")
    check("mid1080_stride(hp, hh, neo_tiled_scan_bytes() != 0)" in blk, "B: the mid's stride follows the Neo tiled pitch")
    check("one %ux%u mid pitch %u" in blk, "B: the STAGE line logs the mid's size")
    check("free2m >= need + scan_margin()" in blk and "alloc_mbufs(need)" in blk, "B: the single-mid DirectMemory rule")
    mset = func(MAIN_C, "static void mid1080_set(")
    check("mid1080_set(&one, &nm);" in blk and "g_mid1080_w = 1920u; g_mid1080_h = 1080u; g_mid1080_pitch = mid1080_pitch(1920u);" in mset and
          "*one = mid1080_stride(g_mid1080_pitch, g_mid1080_h, neo_tiled_scan_bytes() != 0);" in mset and "*nm = 1; g_mid1080 = 1;" in mset and
          "g_mid1080_bw = g_bw; g_mid1080_bh = g_bh;" in mset, "B: exactly one 1080p mid, the game size kept for res_ok")
    # PS4 Pro: the mid in the early reserve, asked before the reserve is given back
    held = sta.index("const size_t held8 = m || g_inject_on != 8 ? 0 : mid1080_in_reserve(one);")
    check(sta.index("g_mid1080 = 0;") < held < sta.index("if (!m && g_t_is_neo && g_pre_mem && g_pre_size < one) {") < gate.start(),
          "B: the reserve is tried for the mid before it is released")
    check(gate.start() < sta.index("if (!m) {"), "B: the retry comes before the NO MBUF refusal")
check(sta.index("if (!m && g_mid1080_on") < sta.index("scan_lin_attr(&g_attr);"), "B: the group attr is set after the retry")
check(re.search(r"if \(r1 < 0 && g_mid1080\) \{\s*STAGE\(\"MID1080: VideoOut refused", sta) is not None, "B: a refused group is logged")
check("on_register_buffers_2buf(g_ngame, (g_scan_lin || g_mid1080) ? safe_surface_stride() : one);" in sta, "B: history stays native")
sla = func(MAIN_C, "static void scan_lin_attr(")
check("if (g_mid1080 && a) { a->width = g_mid1080_w; a->height = g_mid1080_h; a->pitchInPixel = g_mid1080_pitch; }" in sla,
      "B: scan_lin_attr gives the mid's size, the game's format (HDR PQ kept) and tiling")
check("format" not in sla.split("// mid1080")[0].split("g_mid1080 && a")[-1], "B: the mid attr keeps the game's format")
check("if (g_mid1080) return 0;" in func(MAIN_C, "static int safe_one_group("), "B: no one-group path in mid1080")
check("g_ext_one = one;\n    g_late_w = g_bw; g_late_h = g_bh; g_late_pitch = g_pitch;" in sta, "B: the size our late buffers were made for")
check("base >= game_hi && late_size_ok()" in func(MAIN_C, "static int og2_game_reregistered("), "B: not registered with another size")
check("g_mid1080 = 0; g_late_w = 0;   // RegisterBuffers-time mids" in MAIN_C, "B: buffers made anew at RegisterBuffers: any size")
check(MAIN_C.count("fg_res_supported(g_bw, g_bh) && mid1080_res_ok() && g_prev_idx < game_idx_end()") == 2, "B: both can_fg8 gates")
check(MAIN_C.count("g_mid1080 ? g_ext_one : (size_t)px * 4u") == 2, "B: the watchdog counts the 1080p mid's bytes")
check(sta.index("g_ext_one = one;") > sta.rindex("mid1080_set(&one, &nm);"), "B: g_ext_one is the mid's stride")
check(re.search(r"g_ext_attr = \*attr;[^\n]*\n(?:[^\n]*\n){0,6}?\s*g_mid1080 = 0;", MAIN_C) is not None, "B: RegisterBuffers-time mids reset g_mid1080")
check("if (g_mid1080) { g_ext_attr = *attr; scan_lin_attr(&g_ext_attr); }" in MAIN_C and
      "g_mbase, g_ext_va, g_ext_nm, &g_ext_attr);" in MAIN_C, "B: the format re-register: new format, 1080p kept")
check("g_mid1080 = 0;" in func(MAIN_C, "static void safe_refuse(const char *why)"), "B: every refusal (NO WORK MEM / GPU MEM / INDICES) clears g_mid1080")
check(len(re.findall(r"\n\s*g_mbuf_state = -1;\n", MAIN_C)) == 3 and
      MAIN_C.count("g_mbuf_state = -1; g_mid1080 = 0;") == 8 and "{ g_mbuf_state = -1; g_mid1080 = 0; }" in MAIN_C,
      "B: g_mid1080 cleared where g_mbuf_state goes -1 (2 others follow the RegisterBuffers-time reset, 1 the crisis release)")
# #38 crisis release: release_early_mem() clears g_mid1080 (its mbuf_state == 1 branch) before the bare -1
check(re.search(r"release_early_mem\(\);[^\n]*\n\s*(?:g_own_alloc--|own_alloc_dec\(\));\n\s*g_mbuf_state = -1;\n", MAIN_C) is not None,
      "B: the crisis release's bare -1 follows release_early_mem (which clears g_mid1080)")
check('flag_fd_text(sceKernelOpen(LOG_DIR "/mid1080", 0, 0), mt, sizeof(mt));' in MAIN_C and
      "g_mid1080_on = beta_flag_eff(mhas ? mt : NULL, 1, 1);" in MAIN_C, "B: plugin_load reads the flag, default on")
check(MAIN_C.count('"mid1080: %s"') == 1, "B: the flag state is logged")
flow = func(MAIN_C, "static uint32_t build_dcb_flow8(")
check(re.search(r"if \(g_mid1080\) \{[^\n]*\n\s*make_t\(tb \+ 16, M1, g_mid1080_w, g_mid1080_h, g_mid1080_pitch, tidx\);\s*"
                r"tb\[140\] = mid1080_scale\(g_bw, g_mid1080_w\);\s*tb\[141\] = mid1080_scale\(g_bh, g_mid1080_h\);", flow) is not None,
      "B: T#out of mid1 is 1080p, the scale at +0x230")
check(re.search(r"memcpy\(tb2, tb, 140 \* sizeof\(uint32_t\)\);\s*if \(g_mid1080\) \{[^\n]*\n\s*"
                r"make_t\(tb2 \+ 16, M2, g_mid1080_w, g_mid1080_h, g_mid1080_pitch, tidx\);\s*"
                r"tb2\[140\] = tb\[140\];\s*tb2\[141\] = tb\[141\];", flow) is not None, "B: T#out of mid2 is 1080p, the scale copied")
check("g_bw == 3840u" not in MAIN_C and "g_bw / 2u" not in sta, "B: no 2x-only rule left in mid1080")
check("g_mid1080 ? (g_mid1080_w + 7u) / 8u : D.wx" in flow and "g_mid1080 ? (g_mid1080_h + 7u) / 8u : D.wy" in flow,
      "B: the warp grid covers the whole 1920x1080 mid (240x135 groups)")
check(flow.count("DISPATCH(wwx, wwy);") == 2, "B: both warp dispatches use the mid grid")
check("mask1 = mid1080_mask(mask1);" in flow and flow.count("rcas_flags1 = 0u;") >= 1 and "if (!(rcas_flags2 & 3u)) rcas_flags2 = 0u;" in flow,
      "B: rcas8 runs off the mid")
check("mid1080_mask(3u) << 24" in flow, "B: osd8 runs off mid2")
check("if (gv_viz_active() && !g_mid1080)" in flow, "B: the debug view is off in mid1080")
check("static void mid1080_probe(int32_t h)" in MAIN_C, "B: mid1080_probe stays")

# ---------------------------------------------------------------------------------------------------------------- C
MAP = (r"%xo4 = shl i32 %xo, 2\s*%yo4 = shl i32 %yo, 2\s*%xo4w = zext i32 %xo4 to i64\s*%yo4w = zext i32 %yo4 to i64\s*"
       r"%mscxw = zext i32 %mscx to i64\s*%mscyw = zext i32 %mscy to i64\s*%xmw = mul i64 %xo4w, %mscxw\s*"
       r"%ymw = mul i64 %yo4w, %mscyw\s*%xmh = lshr i64 %xmw, 32\s*%ymh = lshr i64 %ymw, 32\s*%xm = trunc i64 %xmh to i32\s*"
       r"%ym = trunc i64 %ymh to i32\s*%x = select i1 %dne, i32 %xm, i32 %xo\s*%y = select i1 %dne, i32 %ym, i32 %yo\n")
for name, rsrc in (("warp8", "0x002C020F"), ("warp8g", "0x002C024F")):
    ir = (SH / f"{name}.ll").read_text(encoding="utf-8")
    m = re.search(r"%(\w+) = extractelement <8 x i32> %tc, i32 2\n\s*%wm1 = and i32 %\1, 16383", ir)
    check(m is not None, f"C: {name} reads W-1 from T#cur")
    check(re.search(r"%tow = extractelement <8 x i32> %to, i32 2\s*%tow_w = and i32 %tow, 16383\s*"
                    r"%dne = icmp ne i32 %tow_w, %wm1\s", ir) is not None, f"C: {name} dne from T#out")
    check(re.search(r"%mscp = getelementptr i8, ptr addrspace\(4\) %tbl, i64 560\s*"
                    r"%mscv = load <2 x i32>, ptr addrspace\(4\) %mscp", ir) is not None, f"C: {name} reads the scale at +0x230")
    check(re.search(r"%xo = add i32 %bxp, %lx\s*%yo = add i32 %byp, %ly\s*(?:;[^\n]*\n\s*)?" + MAP, ir) is not None,
          f"C: {name} samples at mulhi(4 * out, S) only when T#out is smaller (else x = out)")
    check("%dsh" not in ir and "%xs = lshr" not in ir, f"C: {name} has no out << 1 left")
    if name == "warp8":
        st = "i32 15, i32 %xo, i32 %yo, <8 x i32> %to," in ir
    else:
        st = (re.search(r"%mlo = call i32 @llvm.amdgcn.mbcnt.lo\(i32 -1, i32 0\)\s*"
                        r"%lane = call i32 @llvm.amdgcn.mbcnt.hi\(i32 -1, i32 %mlo\)\s*%slx = and i32 %lane, 7\s*"
                        r"%sly = lshr i32 %lane, 3\s*%xst = add i32 %bxp, %slx\s*%yst = add i32 %byp, %sly\s*", ir) is not None and
              "i32 15, i32 %xst, i32 %yst, <8 x i32> %to," in ir and 'amdgpu-flat-work-group-size"="64,64"' in ir)
    check(st, f"C: {name} stores at the output coord")
    check(f"#define {name.upper()}_RSRC1 {rsrc}" in SHADERS_H, f"C: shaders.h {name} rsrc1 {rsrc} (baseline VGPRs)")

if fails:
    print(f"test_mid1080: {len(fails)} FAILED")
    sys.exit(1)
print("test_mid1080: all checks passed")
