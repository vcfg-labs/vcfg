#!/usr/bin/env python3
"""UPSCALE SHARED (classic/shaders/ups4.ll, second path): our picture lies on the one the display controller makes of the same frame.

In SHARED the controller enlarges the real frames and our pass the ones the generated frames are made of. The real shader runs
on the host (harness of test_upscale_filter.py) against
 - its documented formula, written here on its own
 - the controller: Lanczos-3, 6 taps each way, 16 phases, the phase cut off (measured on captures: DEV_UPS.md)
No shift, the same detail in every band, the same colours on coloured letters; the first path is measured beside it.
"""
import pathlib
import re
import sys

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
src = (HERE / "test_upscale_filter.py").read_text(encoding="utf-8")
src = src[:src.index("\nhost_build()\n")]
src = src.replace("t.f[22] = c;", "t.f[22] = c; t.f[23] = (float)atof(argv[8]);").replace('OUT / "out.f32", OW, OH])', 'OUT / "out.f32", OW, OH, CUT])')
exec(compile(src, "test_upscale_filter.py", "exec"))
OUT = OUT.parent / "upscale_vout"
CUT = 0.0


def table_cut(w):                                     # as ups_fill_table
    return 0.01 if (w << 20) % OW == 0 else -0.01


def controller(img, cut):
    for ax, o in ((0, OH), (1, OW)):
        i, f = axis(img.shape[ax], o)
        f = np.maximum(np.floor(f * 16 + cut), 0) / 16
        w = np.stack([np.sinc(t - f) * np.sinc((t - f) / 3) for t in range(-2, 4)])
        w /= w.sum(0)
        img = sum(np.take(img, np.clip(i + t - 2, 0, img.shape[ax] - 1), ax) * w[t].reshape([-1 if a == ax else 1 for a in range(3)]) for t in range(6))
    return np.clip(img, 0, 1)


def formula(img, cut):
    """4 taps each way, the product of the outer ones (corners) moved to the middle four in their own proportion."""
    a0, a1, b2, b3 = -0.6168, 0.4720, -2.2118, 1.1876
    p = []
    for ax, o in ((0, OH), (1, OW)):
        i, f = axis(img.shape[ax], o)
        f = np.maximum(np.floor(f * 16 + cut), 0) / 16
        wa, wb, wd = f * (1 - f) * (a0 + a1 * f), 1 + f * f * (b2 + b3 * f), f * (1 - f) * (a0 + a1 * (1 - f))
        p.append((i, [wa, wb, 1 - wa - wb - wd, wd]))
    (iy, wy), (ix, wx) = p
    out, mid, corner = 0, 0, 0
    for k in range(4):
        for i in range(4):
            w = (wy[k][:, None] * wx[i][None, :])[..., None]
            if k in (0, 3) and i in (0, 3):
                corner = corner + w
                continue
            v = w * take(img, iy + k - 1, ix + i - 1)
            out = out + v
            if k in (1, 2) and i in (1, 2):
                mid = mid + v
    m = ((wy[1] + wy[2])[:, None] * (wx[1] + wx[2])[None, :])[..., None]
    return np.clip(out + mid / m * corner, 0, 1)


def against(a, b):
    """a against b: rms of green and of the colour in grey levels, shift in px (x, y), energy in dB per band of .1-.17, .17-.24, .24-.33"""
    a = a.astype(np.float64)
    col = np.sqrt(((a - a[..., 1:2] - b + b[..., 1:2])[..., ::2] ** 2).mean()) * 255
    a, b = a[..., 1], b[..., 1]
    d, gx, gy = a - b, np.gradient(b, axis=1), np.gradient(b, axis=0)
    sh = np.linalg.solve([[(gx * gx).sum(), (gx * gy).sum()], [(gx * gy).sum(), (gy * gy).sum()]], [-(gx * d).sum(), -(gy * d).sum()])
    fa, fb = (np.abs(np.fft.fft2(z - z.mean())) ** 2 for z in (a, b))
    fr = np.hypot(np.fft.fftfreq(OH)[:, None], np.fft.fftfreq(OW)[None])
    e = [10 * np.log10(fa[(fr >= lo) & (fr < hi)].sum() / fb[(fr >= lo) & (fr < hi)].sum()) for lo, hi in ((.1, .17), (.17, .24), (.24, .33))]
    return np.sqrt((d * d).mean()) * 255, col, sh, np.array(e)


full = scene()
y, x = np.mgrid[0:OH, 0:OW]
full[820:1060][((x // 9 + y // 9) % 3 == 0)[820:1060]] = [0.65, 0.0, 0.0]          # red blocks with green at 0
sizes = ((1280, 720), (1440, 810), (1600, 900))
low = {s: down(full, *s) for s in sizes}
host_build()
old = shader(low[1280, 720], 0.8)                     # CUT 0: the first path
for s in sizes:
    CUT = table_cut(s[0])
    want, got = controller(low[s], CUT), shader(low[s], 0.8)
    e = np.abs(got - formula(low[s], CUT)).max()
    check(e < 3e-3, f"{s[0]}x{s[1]}: shader equals the formula (largest difference {e:.2e})")
    g, c, sh, en = against(got, want)
    check(g < 1.5 and c < 1.2 and np.abs(sh).max() < 0.012 and np.abs(en).max() < 0.6,
          f"{s[0]}x{s[1]}: against the controller: green {g:.2f}, colour {c:.2f} levels, shift {sh[0]:+.3f} {sh[1]:+.3f} px, energy {en.round(2)} dB")
    if s == (1280, 720):
        g4, c4, sh4, en4 = against(old, want)
        check(g < 0.5 * g4 and c < 0.3 * c4 and np.abs(sh4).max() > 0.05,
              f"          the first path there: green {g4:.2f}, colour {c4:.2f} levels, shift {sh4[0]:+.3f} {sh4[1]:+.3f} px, energy {en4.round(2)} dB")
flat = np.full((720, 1280, 3), [0.25, 0.5, 0.75])
CUT = -0.01
e = np.abs(shader(flat, 0.8) - flat[0, 0]).max()
check(e < 1e-6, f"a flat picture stays flat ({e:.1e})")

asm = run([cfg["llc_gfx700"], "-mcpu=gfx700", "-O2", "-filetype=asm", LL, "-o", "-"])
n, block, narrow = {}, "main", set()
for ln in asm.splitlines():
    if (m := re.match(r"(?:\.LBB\d+_\d+:|; %bb\.\d+:)\s+; %(\w+)", ln)):
        block = m[1]
    if "saveexec" in ln:                              # some pixels of the wave only
        narrow.add(block)
    for k, p in (("v", r"\s+v_"), ("read", r"\s+image_(?:sample|gather)"), ("store", r"\s+image_store")):
        n[block, k] = n.get((block, k), 0) + bool(re.match(p, ln))
path = {b: [n["main", k] + n[b, k] + n["write", k] for k in ("v", "read", "store")] for b in ("keys", "controller")}
check(path["controller"][1:] == [5, 1] and path["keys"][1:] == [5, 1] and path["controller"][0] <= path["keys"][0], f"cost of each path (vector instructions, reads, writes): {path}")
# keep3: the first pixel of a block writes the one byte that stands for the block (in place)
check(narrow <= {"undo", "count", "count2", "keep3"}, f"the path is picked for the whole dispatch, only the counters of UNSCALE and the byte of a block take single pixels ({sorted(narrow)})")
sys.exit("FAILED: %d" % len(fails) if fails else print("PASS"))
