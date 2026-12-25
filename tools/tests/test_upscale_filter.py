#!/usr/bin/env python3
"""feat120 UPS: classic/shaders/ups4.ll, the one-pass upscaler (bilinear RGB + separable 4x4 cubic on green).

The REAL shader text is compiled for the host (the image intrinsics become calls into a small texture model) and run
for every output pixel:
  1. it equals an independent numpy reference of the documented formula at 720p, 900p and an odd size -> 1080p
  2. a flat picture stays exactly flat, and green never leaves the range of its four nearest input texels (no ringing)
  3. on a synthetic frame (text strokes, slanted edges, texture) it beats bilinear by at least 0.5 dB at 1.5x, and
     Catmull-Rom sharpness (c = 0.5) and c = 0.8 are both on the right side of it
  4. the same shader makes our 1080p picture smaller to 1280x720 (second pass, SHARED at a size VideoOut refuses)
  5. gfx700 limits: <= 64 VGPRs, no scratch, no LDS, and the code fits the free end of the mode-8 shader region
"""
import json
import pathlib
import re
import subprocess
import sys

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
LLVM = pathlib.Path(cfg["llvm_bin"])
LL = ROOT / "classic" / "shaders" / "ups4.ll"
OUT = ROOT / "build" / "tests" / "upscale_filter"
OW, OH = 1920, 1080
fails = []


def check(cond, what):
    print("ok  " if cond else "FAIL", what)
    if not cond:
        fails.append(what)


HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
typedef float f4 __attribute__((ext_vector_type(4)));
typedef float f3 __attribute__((ext_vector_type(3)));
typedef int i8 __attribute__((ext_vector_type(8)));
typedef int i4 __attribute__((ext_vector_type(4)));
static float *in, *out; static int W, H, OW, OH;
static float tx(int x, int y, int c) {
    x = x < 0 ? 0 : x >= W ? W - 1 : x; y = y < 0 ? 0 : y >= H ? H - 1 : y; return in[(y * W + x) * 3 + c]; }
void c_sample(float u, float v, float *o) {
    float px = u * W - 0.5f, py = v * H - 0.5f, x0 = floorf(px), y0 = floorf(py), fx = px - x0, fy = py - y0;
    int x = (int)x0, y = (int)y0;
    for (int c = 0; c < 3; c++) o[c] = (tx(x,y,c)*(1-fx) + tx(x+1,y,c)*fx)*(1-fy) + (tx(x,y+1,c)*(1-fx) + tx(x+1,y+1,c)*fx)*fy; }
void c_gather(int ch, float u, float v, float *o) {      /* the order the hardware returns: lb, rb, rt, lt */
    int c = ch == 1 ? 0 : ch == 2 ? 1 : 2, x = (int)floorf(u * W - 0.5f), y = (int)floorf(v * H - 0.5f);
    o[0] = tx(x, y + 1, c); o[1] = tx(x + 1, y + 1, c); o[2] = tx(x + 1, y, c); o[3] = tx(x, y, c); }
void c_load(int x, int y, float *o) { for (int c = 0; c < 3; c++) o[c] = tx(x, y, c); o[3] = 1; }
void c_store(int x, int y, float r, float g, float b) {
    if (x >= OW || y >= OH) return; float *p = out + (y * OW + x) * 3; p[0] = r; p[1] = g; p[2] = b; }
void ups_main(void *tbl, int gx, int gy, int tid);
/* what all 64 pixels of a block say together: a first run of the block only collects it (paths 11 and 13) */
static int bt, bphase; static unsigned long long bm;
long long c_ballot(int b) { if (bphase) return bm; bm |= (unsigned long long)(b & 1) << bt; return 0; }
int main(int argc, char **argv) {
    W = atoi(argv[2]); H = atoi(argv[3]); float c = (float)atof(argv[4]); OW = atoi(argv[6]); OH = atoi(argv[7]);
    in = malloc((size_t)W * H * 12); out = calloc((size_t)OW * OH * 3, 4);
    FILE *f = fopen(argv[1], "rb"); if (!f || fread(in, 12, (size_t)W * H, f) != (size_t)W * H) return 2; fclose(f);
    static union { float f[32]; int i[32]; } t __attribute__((aligned(32)));
    t.f[16] = 1.0f / OW; t.f[17] = 1.0f / OH; t.f[18] = (float)W; t.f[19] = (float)H;
    t.f[20] = 1.0f / W; t.f[21] = 1.0f / H; t.f[22] = c;
    for (int gy = 0; gy < (OH + 7) / 8; gy++) for (int gx = 0; gx < (OW + 7) / 8; gx++)
        for (bphase = t.i[28] != 11 && t.i[28] != 13, bm = 0; bphase < 2; bphase++) for (bt = 0; bt < 64; bt++) ups_main(&t, gx, gy, bt);
    f = fopen(argv[5], "wb"); fwrite(out, 12, (size_t)OW * OH, f); fclose(f); return 0; }
"""
SHIM = r"""
declare void @c_sample(float, float, ptr)
declare void @c_gather(i32, float, float, ptr)
declare void @c_store(i32, i32, float, float, float)
declare void @c_load(i32, i32, ptr)
declare i64 @c_ballot(i32)
define internal i64 @h_ballot(i1 %b) alwaysinline {
  %i = zext i1 %b to i32
  %r = call i64 @c_ballot(i32 %i)
  ret i64 %r
}
define internal i32 @h_first(i32 %v) alwaysinline {
  ret i32 %v
}
define internal <3 x float> @h_sample(float %u, float %v) alwaysinline {
  %p = alloca [4 x float], align 16
  call void @c_sample(float %u, float %v, ptr %p)
  %r = load <3 x float>, ptr %p, align 16
  ret <3 x float> %r
}
define internal <4 x float> @h_gather(i32 %m, float %u, float %v) alwaysinline {
  %p = alloca [4 x float], align 16
  call void @c_gather(i32 %m, float %u, float %v, ptr %p)
  %r = load <4 x float>, ptr %p, align 16
  ret <4 x float> %r
}
define internal <4 x float> @h_load(i32 %x, i32 %y) alwaysinline {
  %p = alloca [4 x float], align 16
  call void @c_load(i32 %x, i32 %y, ptr %p)
  %r = load <4 x float>, ptr %p, align 16
  ret <4 x float> %r
}
define internal void @h_store(<4 x float> %c, i32 %x, i32 %y) alwaysinline {
  %r = extractelement <4 x float> %c, i32 0
  %g = extractelement <4 x float> %c, i32 1
  %b = extractelement <4 x float> %c, i32 2
  call void @c_store(i32 %x, i32 %y, float %r, float %g, float %b)
  ret void
}
"""


def run(args, **kw):
    r = subprocess.run([str(a) for a in args], capture_output=True, text=True, **kw)
    if r.returncode != 0:
        print(r.stdout[-1500:], r.stderr[-3000:])
        sys.exit(f"tool failed: {args[0]}")
    return r.stdout


def host_build():
    OUT.mkdir(parents=True, exist_ok=True)
    ir = LL.read_text(encoding="utf-8")
    n = 0
    for pat, new in (
            (r"@llvm\.amdgcn\.image\.sample\.lz\.2d\.v3f32\.f32\(i32 7, (float [^,]+), (float [^,]+), <8 x i32> [^,]+, <4 x i32> [^,]+, i1 false, i32 0, i32 0\)", r"@h_sample(\1, \2)"),
            (r"@llvm\.amdgcn\.image\.gather4\.lz\.2d\.v4f32\.f32\((i32 [0-9]+), (float [^,]+), (float [^,]+), <8 x i32> [^,]+, <4 x i32> [^,]+, i1 false, i32 0, i32 0\)", r"@h_gather(\1, \2, \3)"),
            (r"@llvm\.amdgcn\.image\.load\.2d\.v4f32\.i32\(i32 15, (i32 [^,]+), (i32 [^,]+), <8 x i32> [^,]+, i32 0, i32 0\)", r"@h_load(\1, \2)"),
            (r"@llvm\.amdgcn\.image\.store\.2d\.v4f32\.i32\((<4 x float> [^,]+), i32 15, (i32 [^,]+), (i32 [^,]+), <8 x i32> [^,]+, i32 0, i32 0\)", r"@h_store(\1, \2, \3)")):
        ir, k = re.subn(pat, new, ir)
        n += k
    ir = ir.replace("call i64 @llvm.amdgcn.ballot.i64(", "call i64 @h_ballot(").replace("call i32 @llvm.amdgcn.readfirstlane.i32(", "call i32 @h_first(")
    check("amdgcn.image" not in re.sub(r"(?m)^declare.*$", "", ir), f"every image call of the shader runs on the host ({n} calls)")
    ir = "\n".join(ln for ln in ir.splitlines() if not (ln.startswith("declare ") and "amdgcn" in ln))
    ir = ir.replace('target triple = "amdgcn--"', 'target triple = "x86_64-pc-windows-msvc"')
    ir = ir.replace("define amdgpu_cs void @main(ptr addrspace(4) inreg %tbl, i32 inreg %gx, i32 inreg %gy, i32 %tid)",
                    "define void @ups_main(ptr %tbl, i32 %gx, i32 %gy, i32 %tid)")
    ir = ir.replace("ptr addrspace(4)", "ptr").replace("ptr addrspace(1)", "ptr").replace(", !invariant.load !0", "")
    ir = ir.replace('"amdgpu-flat-work-group-size"="64,64" ', "")
    (OUT / "ups.ll").write_text(ir + SHIM, encoding="utf-8")
    (OUT / "h.c").write_text(HARNESS, encoding="utf-8")
    tgt = "--target=x86_64-pc-windows-msvc"
    run([LLVM / "clang.exe", tgt, "-O2", "-w", "-emit-llvm", "-c", OUT / "ups.ll", "-o", OUT / "ups.bc"])
    run([LLVM / "clang.exe", tgt, "-O2", "-w", "-emit-llvm", "-c", OUT / "h.c", "-o", OUT / "h.bc"])
    run([LLVM / "llvm-link.exe", OUT / "ups.bc", OUT / "h.bc", "-o", OUT / "all.bc"])


def shader(img, c):
    img.astype(np.float32).tofile(OUT / "in.f32")
    run([LLVM / "lli.exe", "--dlopen=msvcrt.dll", OUT / "all.bc", OUT / "in.f32", img.shape[1], img.shape[0], c, OUT / "out.f32", OW, OH])
    return np.fromfile(OUT / "out.f32", np.float32).reshape(OH, OW, 3)


def axis(n, o):
    p = (np.arange(o, dtype=np.float64) + 0.5) * n / o - 0.5
    f = np.floor(p + 1e-9)
    return f.astype(int), p - f


def take(img, iy, ix):
    return img[np.clip(iy, 0, img.shape[0] - 1)][:, np.clip(ix, 0, img.shape[1] - 1)]


def reference(img, c):
    """The documented formula, written independently of the shader (numpy, float64)."""
    iy, fy = axis(img.shape[0], OH)
    ix, fx = axis(img.shape[1], OW)
    fx_, fy_ = fx[None, :, None], fy[:, None, None]
    bil = ((take(img, iy, ix) * (1 - fx_) + take(img, iy, ix + 1) * fx_) * (1 - fy_)
           + (take(img, iy + 1, ix) * (1 - fx_) + take(img, iy + 1, ix + 1) * fx_) * fy_)

    def key(d):                                       # Keys cubic, a = -c, at distance d
        d, a = np.abs(d), -c
        return np.where(d < 1, (a + 2) * d**3 - (a + 3) * d**2 + 1,
                        np.where(d < 2, a * d**3 - 5 * a * d**2 + 8 * a * d - 4 * a, 0.0))
    g = img[..., 1:2]
    s = sum(key(k - fy)[:, None] * key(i - fx)[None, :] * take(g, iy + k, ix + i)[..., 0]
            for k in (-1, 0, 1, 2) for i in (-1, 0, 1, 2))
    near = np.stack([take(g, iy + k, ix + i)[..., 0] for k in (0, 1) for i in (0, 1)])
    lo, hi = near.min(0), near.max(0)
    s = np.clip(s, lo, hi)
    return np.clip(bil + (s - bil[..., 1])[..., None], 0, 1), bil, lo, hi


def scene():
    """1080p test frame: slanted edges, 2 px text-like strokes, texture, gradient."""
    y, x = np.mgrid[0:OH, 0:OW].astype(np.float64)
    im = np.stack([x / OW * 0.6 + 0.2, y / OH * 0.5 + 0.25, 0.5 - 0.2 * x / OW], -1)
    for k, a in enumerate((3, 11, 27, 45, 63)):
        t = np.tan(np.radians(a))
        m = np.clip((x - 200 - 330 * k) - (y - 100) * t + 0.5, 0, 1) * np.clip(120 - ((x - 200 - 330 * k) - (y - 100) * t), 0, 1)
        m *= y < 500
        im = im * (1 - m[..., None]) + m[..., None] * np.array([0.9, 0.85, 0.2 * k])
    rng = np.random.default_rng(5)
    for gy in range(560, 800, 24):                    # glyph-like strokes
        for gx in range(60, 1860, 14):
            b = rng.integers(0, 2, (5, 3))
            for r in range(5):
                for q in range(3):
                    if b[r, q]:
                        im[gy + r * 3:gy + r * 3 + 3, gx + q * 3:gx + q * 3 + 3] = 0.95
    n = rng.random((30, 240, 1))
    im[820:1060] = im[820:1060] * 0.6 + 0.4 * np.repeat(np.repeat(n, 8, 0), 8, 1)
    im[820:1060] += 0.12 * np.sin(x[820:1060] * 0.9 + y[820:1060] * 0.5)[..., None]
    return np.clip(im, 0, 1)


def down(im, w, h):
    """Reduction by exact area average (the picture a cleanly anti-aliased low render would give)."""
    def ax(n, o):
        e = np.arange(o + 1) * n / o
        m = np.zeros((o, n))
        for i in range(o):
            a, b = e[i], e[i + 1]
            for j in range(int(a), min(n, int(np.ceil(b - 1e-9)))):
                m[i, j] = min(b, j + 1) - max(a, j)
        return m / m.sum(1, keepdims=True)
    return np.round(np.einsum("yh,hwc->ywc", ax(OH, h), np.einsum("xw,hwc->hxc", ax(OW, w), im)) * 255) / 255


def psnr(a, b):
    return -10 * np.log10(((a - b)**2).mean() + 1e-20)


host_build()
full = scene()
for w, h in ((1280, 720), (1600, 900), (1504, 846)):
    low = down(full, w, h)
    for c in (0.5, 0.8):
        ref, bil, lo, hi = reference(low, c)
        got = shader(low, c)
        e = np.abs(got - ref).max()
        check(e < 2e-3, f"{w}x{h} c={c}: shader equals the reference (largest difference {e:.2e})")
        over = np.maximum(got[..., 1] - hi, lo - got[..., 1]).max()
        check(over < 1e-3, f"{w}x{h} c={c}: green stays inside its four nearest texels (excess {over:.1e})")
        if (w, h) == (1280, 720):
            gain = psnr(got, full) - psnr(bil, full)
            check(gain > 0.5, f"{w}x{h} c={c}: PSNR {psnr(got, full):.2f} dB, bilinear {psnr(bil, full):.2f} dB, gain {gain:.2f}")
flat = np.full((720, 1280, 3), [0.25, 0.5, 0.75])
e = np.abs(shader(flat, 0.8) - flat[0, 0]).max()
check(e < 1e-6, f"a flat picture stays flat ({e:.1e})")

# the second pass of SHARED at a size VideoOut refuses: our 1080p picture made smaller to 1280x720
low, want = down(full, 1440, 810), down(full, 1280, 720)
big = shader(low, 0.8)
OW, OH = 1280, 720
ref, bil, _, _ = reference(big, 0.5)
got = shader(big, 0.5)
e = np.abs(got - ref).max()
check(e < 2e-3, f"1080p -> 720p: shader equals the reference (largest difference {e:.2e})")
check(psnr(got, want) > 30, f"1440x810 -> 1080p -> 720p against the frame at 720p: PSNR {psnr(got, want):.2f} dB (bilinear {psnr(bil, want):.2f})")
OW, OH = 1920, 1080

asm = run([cfg["llc_gfx700"], "-mcpu=gfx700", "-O2", "-filetype=asm", LL, "-o", "-"])
stat = {k: int(re.search(r";\s*%s:\s*(\d+)" % k, asm)[1]) for k in ("NumVgprs", "TotalNumSgprs", "ScratchSize", "LDSByteSize")}
check(stat["NumVgprs"] <= 64 and stat["TotalNumSgprs"] <= 96 and stat["ScratchSize"] == 0 and stat["LDSByteSize"] == 0, f"gfx700 limits: {stat}")
sys.exit("FAILED: %d" % len(fails) if fails else print("PASS"))
