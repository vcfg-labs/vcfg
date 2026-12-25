#!/usr/bin/env python3
"""UPSCALE with buffers of our own (classic/shaders/ups4.ll, third path): 20 texels with fitted weights.

The real shader runs on the host (harness of test_upscale_filter.py), its numbers come from upscale.h.
 - upscale.h holds the fits of the study (DEV_SR.md section 10, kern4.log), written here as they were printed
 - the shader equals the formula of the study, written here on its own, at 1280x720, 1600x900, 960x540
 - the weights sum to 1 at every phase: the same on noise at a size with many phases, the clamp taken out
 - green leaves the range of its four nearest texels by a quarter of it at most
 - a picture as soft as the fit assumes comes back better than with the first path
"""
import pathlib
import re
import sys

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
src = (HERE / "test_upscale_filter.py").read_text(encoding="utf-8")
src = src[:src.index("\nhost_build()\n")]
for a, b in (("float f[32]; int i[32];", "float f[64]; int i[64];"),
             ("t.f[22] = c;", "t.f[22] = c; if (argc > 8) { t.i[28] = 1; for (int k = 0; k < 16; k++) t.f[40 + k] = (float)atof(argv[8 + k]); }"),
             ('OUT / "out.f32", OW, OH])', 'OUT / "out.f32", OW, OH, *K])')):
    assert src.count(a) == 1, a
    src = src.replace(a, b)
exec(compile(src, "test_upscale_filter.py", "exec"))
OUT = OUT.parent / "upscale_texels"
K = []                                                # the 16 numbers of the table; empty = the first path

FIT = {  # softness: c, h, o1, o2, each p0 p1 p2 p3 of a cubic in f
       0.289: [0.5568, 1.4672, -5.5515, 3.5721, 0.9328, -0.0486, -2.3661, 1.5262, -0.0275, -1.1988, 2.5707, -1.3721, 0.0139, 0.2046, -0.4755, 0.2646],
       0.38: [0.7105, 1.6628, -6.3243, 3.9757, 0.8429, 0.5296, -3.672, 2.3504, -0.0497, -1.5394, 3.4039, -1.8461, 0.0173, 0.3241, -0.7479, 0.415],
       0.467: [0.8578, 1.7951, -6.9938, 4.34, 0.8478, 0.7978, -4.4151, 2.8113, -0.078, -1.7851, 4.0494, -2.2141, 0.0215, 0.4262, -0.981, 0.5399],
       0.55: [1.0007, 1.8597, -7.5347, 4.6437, 0.9081, 0.8963, -4.8574, 3.0763, -0.1096, -1.9271, 4.4736, -2.4553, 0.027, 0.4938, -1.1367, 0.619],
}
head = (HERE.parents[1] / "classic" / "source" / "upscale.h").read_text(encoding="utf-8")
body = head[head.index("static const float fit[4][16]"):]
rows = [[float(v) for v in re.findall(r"-?\d+\.\d+(?=f)", r)] for r in re.findall(r"\{ (-?\d[^{}]*) \}", body)[:4]]


def table(p):                                         # the cubics about f = 1/2: { even, even t^2, odd, odd t^2 }
    q = np.reshape(p, (4, 4))
    return np.stack([q[:, 0] + q[:, 1] / 2 + q[:, 2] / 4 + q[:, 3] / 8, q[:, 2] + 1.5 * q[:, 3],
                     q[:, 1] + q[:, 2] + 0.75 * q[:, 3], q[:, 3]], 1).ravel()


e = max(np.abs(np.array(r) - table(p)).max() for r, p in zip(rows, FIT.values()))
check(len(rows) == 4 and all(len(r) == 16 for r in rows) and e < 2e-4, f"upscale.h holds the four fits of the study (largest difference {e:.1e})")


def formula(img, p, wide):
    """20 texels: middle c(y) c(x), above and below o(y) h(x), at the sides h(y) o(x); the rest to 1 is bilinear green."""
    c, h, o1, o2 = (lambda f, q=q: q[0] + q[1] * f + q[2] * f * f + q[3] * f ** 3 for q in np.reshape(p, (4, 4)))
    iy, fy = axis(img.shape[0], OH)
    ix, fx = axis(img.shape[1], OW)
    g = img[..., 1:2]
    t = lambda j, i: take(g, iy + j, ix + i)[..., 0]
    mid = {0: lambda f, w: w(f), 1: lambda f, w: w(1 - f)}
    out = {-2: lambda f: o2(f), -1: lambda f: o1(f), 2: lambda f: o1(1 - f), 3: lambda f: o2(1 - f)}
    s, total = 0, 0
    for a in (0, 1):
        for b in (0, 1):
            w = mid[a](fy, c)[:, None] * mid[b](fx, c)[None]
            s, total = s + w * t(a, b), total + w
        for r, o in out.items():
            w = o(fy)[:, None] * mid[a](fx, h)[None]
            s, total = s + w * t(r, a), total + w
            w = mid[a](fy, h)[:, None] * o(fx)[None]
            s, total = s + w * t(a, r), total + w
    fx_, fy_ = fx[None, :, None], fy[:, None, None]
    bil = ((take(img, iy, ix) * (1 - fx_) + take(img, iy, ix + 1) * fx_) * (1 - fy_)
           + (take(img, iy + 1, ix) * (1 - fx_) + take(img, iy + 1, ix + 1) * fx_) * fy_)
    s = s + (1 - total) * bil[..., 1]
    near = np.stack([t(a, b) for a in (0, 1) for b in (0, 1)])
    lo, hi = near.min(0), near.max(0)
    s = np.clip(s, lo - wide * (hi - lo), hi + wide * (hi - lo))
    return np.clip(bil + (s - bil[..., 1])[..., None], 0, 1), lo, hi, total


def soft(img, s):                                     # gaussian of s texels
    k = np.exp(-0.5 * (np.arange(-2, 3) / s) ** 2)
    k /= k.sum()
    for ax in (0, 1):
        img = sum(np.take(img, np.clip(np.arange(img.shape[ax]) + d, 0, img.shape[ax] - 1), ax) * k[d + 2] for d in range(-2, 3))
    return np.round(img * 255) / 255


host_build()
full = scene()
for w, h, s in ((1280, 720, 0.38), (1600, 900, 0.467), (960, 540, 0.38)):
    low = soft(down(full, w, h), s)
    K = [f"{v:.6f}" for v in rows[list(FIT).index(s)]]
    got = shader(low, 0.8)
    ref, lo, hi, total = formula(low, FIT[s], 0.25)
    e = np.abs(got - ref).max()
    check(e < 2e-3, f"{w}x{h}, softness {s}: shader equals the formula (largest difference {e:.2e}); the 20 weights alone sum to {total.min():.3f} .. {total.max():.3f}")
    over = (np.maximum(got[..., 1] - hi, lo - got[..., 1]) - 0.25 * (hi - lo)).max()
    check(over < 1e-3, f"{w}x{h}: green leaves the range of its four nearest texels by a quarter of it at most (excess {over:.1e})")
    if w != 1600:
        K = []
        old = shader(low, 0.8)
        gain = psnr(got, full) - psnr(old, full)
        check(gain > 0.3, f"{w}x{h}: PSNR {psnr(got, full):.2f} dB, first path {psnr(old, full):.2f} dB, gain {gain:.2f}")

ir = LL.read_text(encoding="utf-8")                   # the clamp taken out: a range a thousand times as wide
wide = re.findall(r"  %p\.t\d+ = fmul float %p\.t\d+, 0\.25\n", ir)
check(len(wide) == 1, "the width of the clamp is one number")
OUT = OUT.parent / "upscale_texels_open"
OUT.mkdir(parents=True, exist_ok=True)
LL = OUT / "open.ll"
LL.write_text(ir.replace(wide[0], wide[0].replace("0.25", "1000.0")), encoding="utf-8")
host_build()
low = 0.35 + 0.3 * np.random.default_rng(3).random((766, 1362, 3))
K = [f"{v:.6f}" for v in rows[1]]
got = shader(low, 0.8)
ref = formula(low, FIT[0.38], 1000.0)[0]
e = np.abs(got - ref).max()
check(e < 2e-3, f"1362x766, noise, no clamp: the weights sum to 1 at {len(set(np.round(axis(1362, OW)[1], 6)))} x {len(set(np.round(axis(766, OH)[1], 6)))} phases (largest difference {e:.2e})")

LL = HERE.parents[1] / "classic" / "shaders" / "ups4.ll"
asm = run([cfg["llc_gfx700"], "-mcpu=gfx700", "-O2", "-filetype=asm", LL, "-o", "-"])
stat = {k: int(re.search(r";\s*%s:\s*(\d+)" % k, asm)[1]) for k in ("NumVgprs", "TotalNumSgprs", "ScratchSize", "LDSByteSize")}
check(stat["NumVgprs"] <= 64 and stat["TotalNumSgprs"] <= 96 and stat["ScratchSize"] == 0 and stat["LDSByteSize"] == 0, f"gfx700 limits: {stat}")
n, block = [0, 0, 0], "main"
for ln in asm.splitlines():
    if (m := re.match(r"(?:\.LBB\d+_\d+:|; %bb\.\d+:)\s+; %(\w+)", ln)):
        block = m[1]
    if block in ("main", "entry", "own", "plus", "write"):
        for k, p in enumerate((r"\s+v_", r"\s+image_(?:sample|gather)", r"\s+image_store")):
            n[k] += bool(re.match(p, ln))
# 1152 lanes at 800 MHz: 921.6 instructions of a lane per ns
check(n[0] <= 135 and n[1:] == [6, 1], f"cost: {n[0]} vector instructions, {n[1]} reads, {n[2]} write; {n[0] * OW * OH / 921.6e6:.2f} ms of arithmetic at 1080p")
sys.exit("FAILED: %d" % len(fails) if fails else print("PASS"))
