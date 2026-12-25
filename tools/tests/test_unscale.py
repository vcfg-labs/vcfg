#!/usr/bin/env python3
"""UNSCALE (classic/shaders/ups4.ll, fourth path): a 1920x1080 frame a game made from a scene of 1280x720 with a bilinear scaler.

The real shader runs on the host (harness of test_upscale_filter.py), its numbers come from upscale.h (compiled here).
 - the numbers are the fitted weights folded with the undoing of the scaler, folded here on their own
 - the shader equals the formula: filter, clamp, check, dead zone
 - a frame of a bilinear scaler comes back closer to the frame at full size, and nothing in it is refused
 - a HUD drawn on it at full size stays, a scene at full size is refused nearly everywhere; the counters say both
 - the fifth path gives the frame back bit for bit
"""
import pathlib
import re
import sys

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
src = (HERE / "test_upscale_filter.py").read_text(encoding="utf-8")
src = src[:src.index("\nhost_build()\n")]
for a, b in (("float f[32]; int i[32];", "float f[64]; int i[64];"),
             ("t.f[22] = c;", "t.f[22] = c; t.i[28] = atoi(argv[8]); for (int k = 0; k < 6; k++) t.f[40 + k] = (float)atof(argv[9 + k]);"),
             ('f = fopen(argv[5], "wb");', 'printf("%d %d\\n", t.i[56], t.i[57]); f = fopen(argv[5], "wb");'),
             ("    run([LLVM / \"lli.exe\"", "    global COUNT\n    COUNT = run([LLVM / \"lli.exe\""),
             ('OUT / "out.f32", OW, OH])', 'OUT / "out.f32", OW, OH, PATH, *K]).split()')):
    assert src.count(a) == 1, a
    src = src.replace(a, b)
exec(compile(src, "test_upscale_filter.py", "exec"))
OUT = OUT.parent / "unscale"
PATH, K, COUNT = 2, [0] * 6, None

# the numbers and the two small decisions, from upscale.h
OUT.mkdir(parents=True, exist_ok=True)
head = (HERE.parents[1] / "classic" / "source" / "upscale.h").read_text(encoding="utf-8")


def cut(start):
    i = head.index(start)
    return head[i:head.index("\n}\n", i) + 3]


(OUT / "n.c").write_text("#include <stdio.h>\n#include <stdint.h>\n#include <stdlib.h>\n#include <string.h>\n"
                         + "typedef struct { int on; uint32_t c100; } UpsCfg;\n" + cut("static UpsCfg ups_parse(") + cut("static int uns_parse(")
                         + re.search(r"static int uns_foreign.*\n", head)[0] + cut("static void uns_numbers(") + r"""
int main(void) {
    float k[6]; static const uint32_t s[5] = { 71, 80, 89, 97, 84 };
    for (int i = 0; i < 5; i++) { uns_numbers(k, s[i]); for (int j = 0; j < 6; j++) printf("%.7f ", (double)k[j]); }
    printf("%d %d %d %d %d %d %d %d %d ", uns_parse(NULL), uns_parse("0"), uns_parse(""), uns_parse("1\n"), uns_parse("80"), uns_parse(" 97"), uns_parse("98"), uns_parse("70"), uns_parse("999999999999"));
    printf("%d %d %d %d\n", uns_foreign(4999, 4999), uns_foreign(100000, 59000), uns_foreign(100000, 61000), uns_foreign(100000, 0)); return 0; }
""", encoding="utf-8")
run([LLVM / "clang.exe", "--target=x86_64-pc-windows-msvc", "-O2", "-w", "-emit-llvm", "-c", OUT / "n.c", "-o", OUT / "n.bc"])
said = run([LLVM / "lli.exe", "--dlopen=msvcrt.dll", OUT / "n.bc"]).split()
numbers = np.array([float(v) for v in said[:30]]).reshape(5, 6)
check(said[30:39] == "-1 0 89 89 80 97 89 89 89".split(), f"flag: no file, 0, empty, 1, 80, 97, and three unusable numbers: {said[30:39]}")
check(said[39:] == "-1 0 1 0".split(), "at rest from 60 % refused on, no verdict from few pixels")

AT = {71: 0.289, 80: 0.38, 89: 0.467, 97: 0.55}
FIT = {  # DEV_SR.md section 10, "the 6 numbers": p0 p1 p2 p3 r0 r1
    71: (-0.0089, -0.9109, 1.9249, -1.0188, 1.6313, -2.5721), 80: (-0.0224, -1.0247, 2.2419, -1.2079, 1.7819, -3.0267),
    89: (-0.0418, -1.1132, 2.5118, -1.3661, 1.9419, -3.4275), 97: (-0.0663, -1.1773, 2.7343, -1.4942, 2.1079, -3.7814)}


def fold(p):
    """3 outputs x weights of the pixels m-2, m-1, m+1, m+2: the kernel on the small texels, each made of two pixels"""
    o = np.zeros((3, 4))
    for r in range(3):
        x, m = 300 + r, 301
        s = (x + 0.5) / 1.5 - 0.5
        i = int(np.floor(s))
        f = s - i
        a, b = (p[0] + t * (p[1] + t * (p[2] + t * p[3])) for t in (f, 1 - f))
        half, odd = (1 - a - b) / 2, (0.5 - f) * (p[4] + p[5] * (0.5 - f) ** 2)
        for k, w in zip(range(i - 1, i + 3), (a, half + odd, half - odd, b)):
            q = (k + 1) // 2
            for px, c in ((3 * q - 1, 1.25 if k == 2 * q - 1 else -0.25), (3 * q, -0.25 if k == 2 * q - 1 else 1.25)):
                d = px - m
                o[r, {-2: 0, -1: 1, 1: 2, 2: 3}.get(d, 0 if d < 0 else 3)] += w * c
    return o


def unfold(k):
    return np.array([[k[0] + k[1] * p * p + p * k[2], k[3] + k[4] * p * p + p * k[5], k[3] + k[4] * p * p - p * k[5], k[0] + k[1] * p * p - p * k[2]] for p in (-1, 0, 1)])


FIT = {n: [np.interp(n / 100 - 0.42, list(AT.values()), [FIT[k][j] for k in AT]) for j in range(6)] for n in AT}   # 89 = .47, fitted at .467
for n, k in zip((71, 80, 89, 97), numbers):
    e = np.abs(unfold(k) - fold(FIT[n])).max()
    check(e < 2e-5 and np.abs(unfold(k).sum(1) - 1).max() < 1e-6, f"numbers for {n}: the fitted weights folded with the undoing (largest difference {e:.1e}), sum 1")
check((np.minimum(numbers[1], numbers[2]) <= numbers[4] + 1e-6).all() and (numbers[4] <= np.maximum(numbers[1], numbers[2]) + 1e-6).all(), "84 lies between 80 and 89")

O = (-2, -1, 1, 2)


def formula(img, w):
    g = img[..., 1].astype(np.float64)
    y, x = np.arange(OH), np.arange(OW)
    my, mx = y // 3 * 3 + 1, x // 3 * 3 + 1
    at = lambda j, i: take(g[..., None], my + j, mx + i)[..., 0]
    new = sum(w[y - my + 1, a][:, None] * w[x - mx + 1, b][None] * at(O[a], O[b]) for a in range(4) for b in range(4))
    near = np.stack([at(j, i) for j in (-1, 1) for i in (-1, 1)])
    lo, hi = near.min(0), near.max(0)
    new = np.clip(new, lo - (hi - lo) / 2, hi + (hi - lo) / 2)
    line = lambda p: 0.625 * (p(-1) + p(1)) - 0.125 * (p(-2) + p(2)) - p(0)
    err = np.max([np.abs(line(lambda t: at(o, t))) for o in O] + [np.abs(line(lambda t: at(t, o))) for o in O], 0) * 255
    keep = np.clip((5 - err) / 2.5, 0, 1)
    d = new - g
    d = d * np.clip((np.abs(d) * 255 - 1) / 2, 0, 1) * keep
    pick = np.zeros((OH, OW), bool)
    pick[::16, ::16] = True
    edge = pick & ((hi - lo) * 255 > 6.5)
    return np.clip(img + d[..., None], 0, 1), keep, int(edge.sum()), int((edge & (keep == 0)).sum())


def scaled(low):                                      # what the game does: bilinear, 8 bits
    iy, fy = axis(low.shape[0], OH)
    ix, fx = axis(low.shape[1], OW)
    fx, fy = fx[None, :, None], fy[:, None, None]
    a = ((take(low, iy, ix) * (1 - fx) + take(low, iy, ix + 1) * fx) * (1 - fy) + (take(low, iy + 1, ix) * (1 - fx) + take(low, iy + 1, ix + 1) * fx) * fy)
    return np.round(a * 255) / 255


host_build()
full = scene()
game = scaled(down(full, 1280, 720))
hud = game.copy()
stroke = np.zeros((OH, OW), bool)
for k in range(24):                                   # letters of 2 px strokes and a ring at full size
    x0 = 100 + 11 * k
    stroke[900:914, x0:x0 + 2] = stroke[900:902, x0:x0 + 8] = stroke[906 + k % 5:908 + k % 5, x0:x0 + 7] = True
yy, xx = np.mgrid[0:OH, 0:OW]
stroke |= np.abs(np.hypot(yy - 700, xx - 250) - 90) < 1.2
hud[stroke] = [0.95, 0.95, 0.9]
hud = np.round(hud * 255) / 255
K = [f"{v:.7f}" for v in numbers[2]]
W = fold(FIT[89])
for name, img in (("scaled scene", game), ("the same with a HUD", hud), ("scene at full size", np.round(full * 255) / 255)):
    got = shader(img, 0.8)
    ref, keep, edges, left = formula(img, W)
    e = np.abs(got - ref).max()
    check(e < 2e-3, f"{name}: shader equals the formula (largest difference {e:.2e})")
    n = [int(v) for v in COUNT]
    check(abs(n[0] - edges) <= 4 and abs(n[1] - left) <= 0.01 * edges, f"{name}: counted {n[0]} pixels with an edge, {n[1]} left as they are (formula {edges}, {left})")
    if img is game:
        inner = np.s_[6:-6, 6:-6]
        check((keep[inner] == 1).all(), "scaled scene: nothing refused")
        gain = psnr(got[inner], full[inner]) - psnr(img[inner], full[inner])
        check(gain > 0.6, f"scaled scene: {psnr(got[inner], full[inner]):.2f} dB to the scene at full size, the game's frame {psnr(img[inner], full[inner]):.2f}, gain {gain:.2f}")
        clean = got
    elif img is hud:
        near = np.abs(got - img).max(-1)[stroke] * 255
        check(np.quantile(near, 0.99) < 1 and near.max() < 12, f"HUD: its strokes stay (99 % within {np.quantile(near, 0.99):.2f} levels, largest change {near.max():.1f})")
        far = np.ones((OH, OW), bool)
        far[600:920, 90:400] = False
        check(np.abs(got - clean)[far].max() < 1e-6, "HUD: away from it the scene is the same as without")
    else:
        check(n[1] > 0.6 * n[0], "scene at full size: most is refused, enough to rest")
PATH = 4
got = shader(hud, 0.8)
check(np.array_equal(got, hud.astype(np.float32)), "fifth path: the frame as it is, bit for bit")

asm = run([cfg["llc_gfx700"], "-mcpu=gfx700", "-O2", "-filetype=asm", LL, "-o", "-"])
stat = {k: int(re.search(r";\s*%s:\s*(\d+)" % k, asm)[1]) for k in ("NumVgprs", "TotalNumSgprs", "ScratchSize", "LDSByteSize")}
check(stat["NumVgprs"] <= 64 and stat["TotalNumSgprs"] <= 96 and stat["ScratchSize"] == 0 and stat["LDSByteSize"] == 0, f"gfx700 limits: {stat}")
n, block = {}, "entry"
for ln in asm.splitlines():
    if (m := re.match(r"(?:\.LBB\d+_\d+:|; %bb\.\d+:)\s+; %(\w+)", ln)):
        block = m[1]
    for k, p in (("v", r"\s+v_"), ("read", r"\s+image_(?:sample|gather|load)")):
        n[block, k] = n.get((block, k), 0) + bool(re.match(p, ln))
v = {b: n["entry", "v"] + n[b, "v"] + n["write", "v"] for b in ("undo", "copy")}
check(v["undo"] <= 145 and n["undo", "read"] == 9, f"cost: {v['undo']} vector instructions, {n['undo', 'read']} reads; {v['undo'] * OW * OH / 921.6e6:.2f} ms of arithmetic")
check(v["copy"] <= 25 and n["copy", "read"] == 1, f"cost of the frame as it is: {v['copy']} vector instructions, 1 read")
sys.exit("FAILED: %d" % len(fails) if fails else print("PASS"))
