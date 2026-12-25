#!/usr/bin/env python3
"""SHARPEN (classic/shaders/ups4.ll, sixth path with 5): a finished 1920x1080 frame whose scene the game drew smaller and enlarged itself.

The real shader runs on the host (harness of test_upscale_filter.py, with the alpha channel), the weights come from upscale.h.
 - the shader equals its formula: 13 texels, a quarter of the range of the centre and the 4 beside it, 6 levels at most
 - for every render mode the frame comes closer to the one at full size
 - text drawn at full size gets no halo, grain drawn at full size does not grow by more than half
 - in place (paths 13 and 12): the same picture as written whole, up to changes of less than a level; blocks without a change are not
   touched, the others carry the mark, in eight and in two bits of alpha
 - a pixel with the mark stays as it is: a frame shown again and again does not get sharper
 - every other path writes the alpha 1
"""
import pathlib
import re
import sys

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
src = (HERE / "test_upscale_filter.py").read_text(encoding="utf-8")
src = src[:src.index("\nhost_build()\n")]
for a, b in (("t.f[22] = c;", "t.f[22] = c; t.i[28] = atoi(argv[8]); for (int k = 0; k < 3; k++) t.f[29 + k] = (float)atof(argv[9 + k]);\n"
              "    if (t.i[28] & 8) { float u = (float)atof(argv[14]); t.f[16] = u; t.f[17] = 1 / u; mem = malloc(0x210000); f = fopen(argv[15], \"rb\"); if (!f || fread(mem, 1, 0x210000, f) != 0x210000) return 4; fclose(f); memcpy(&t.i[18], &mem, 8); }\n"
              "    al = malloc((size_t)W * H * 4); oa = calloc((size_t)OW * OH, 4); f = fopen(argv[12], \"rb\"); if (!f || fread(al, 4, (size_t)W * H, f) != (size_t)W * H) return 3; fclose(f);\n"
              "    if (t.i[28] == 12) { memcpy(out, in, (size_t)W * H * 12); memcpy(oa, al, (size_t)W * H * 4); }"),
             ("float f[32]; int i[32];", "float f[64]; int i[64];"), ("#include <math.h>", "#include <math.h>\n#include <string.h>"),
             ("static float *in, *out;", "static float *in, *out, *al, *oa; static unsigned char *mem;"),
             ("o[3] = 1; }", "o[3] = al[y * W + x]; }"),
             ("void c_store(int x, int y, float r, float g, float b) {", "void c_store(int x, int y, float r, float g, float b, float a) {"),
             ("p[2] = b; }", "p[2] = b; oa[y * OW + x] = a; }"),
             ("fclose(f); return 0; }", "fclose(f); f = fopen(argv[13], \"wb\"); fwrite(oa, 4, (size_t)OW * OH, f); fclose(f);\n"
              "    if (mem) { f = fopen(argv[15], \"wb\"); fwrite(mem, 1, 0x210000, f); fclose(f); printf(\"%d\\n\", t.i[56]); } return 0; }"),
             ("declare void @c_store(i32, i32, float, float, float)", "declare void @c_store(i32, i32, float, float, float, float)"),
             ("  call void @c_store(i32 %x, i32 %y, float %r, float %g, float %b)", "  %a = extractelement <4 x float> %c, i32 3\n  call void @c_store(i32 %x, i32 %y, float %r, float %g, float %b, float %a)"),
             ("    run([LLVM / \"lli.exe\"", "    global SAID\n    SAID = run([LLVM / \"lli.exe\""),
             ('OUT / "out.f32", OW, OH])', 'OUT / "out.f32", OW, OH, PATH, *W, OUT / "al.f32", OUT / "oa.f32", UNIT, OUT / "mem.bin"]).strip()')):
    assert src.count(a) == 1, a
    src = src.replace(a, b)
exec(compile(src, "test_upscale_filter.py", "exec"))
OUT = OUT.parent / "sharpen"
COUNTED = []
PATH, W, UNIT, SAID = 5, [0, 0, 0], 255.0, ""
head = (HERE.parents[1] / "classic" / "source" / "upscale.h").read_text(encoding="utf-8")
m = re.search(r"static const float w\[4\]\[3\] = \{(.*?)\};", head)
SETS = np.array(re.findall(r"-?[0-9.]+(?=f)", m[1]), float).reshape(4, 3)


def go(img, mark, alpha=None, path=5, w=(0, 0, 0)):
    """the shader on img: picture, alpha"""
    global PATH, W
    PATH, W = path, list(w)
    OUT.mkdir(parents=True, exist_ok=True)
    (np.ones(img.shape[:2]) if alpha is None else alpha).astype(np.float32).tofile(OUT / "al.f32")
    return shader(img, mark), np.fromfile(OUT / "oa.f32", np.float32).reshape(OH, OW)


def formula(img, w):
    g = img[..., 1:2].astype(np.float64)
    y, x = np.arange(img.shape[0]), np.arange(img.shape[1])
    at = lambda j, i: take(g, y + j, x + i)[..., 0]
    side = [at(j, i) for j, i in ((0, 1), (0, -1), (1, 0), (-1, 0))]
    diag = [at(j, i) for j in (-1, 1) for i in (-1, 1)]
    far = [at(j, i) for j, i in ((0, 2), (0, -2), (2, 0), (-2, 0))]
    new = at(0, 0) * (1 - 4 * sum(w)) + w[0] * sum(side) + w[1] * sum(diag) + w[2] * sum(far)
    lo, hi = np.min(side + [at(0, 0)], 0), np.max(side + [at(0, 0)], 0)
    past = np.minimum((hi - lo) / 4, 6 / 255)
    new = np.clip(new, lo - past, hi + past)
    return np.clip(img + (new - at(0, 0))[..., None], 0, 1), lo, hi


def enlarge(low):
    """what a bilinear scaler of the game makes of it"""
    iy, fy = axis(low.shape[0], OH)
    ix, fx = axis(low.shape[1], OW)
    fx, fy = fx[None, :, None], fy[:, None, None]
    p = (take(low, iy, ix) * (1 - fx) + take(low, iy, ix + 1) * fx) * (1 - fy) + (take(low, iy + 1, ix) * (1 - fx) + take(low, iy + 1, ix + 1) * fx) * fy
    return np.round(p * 255) / 255


host_build()
full = scene()
none, grad = 2.0, lambda d: (np.diff(d, axis=0)**2).mean() + (np.diff(d, axis=1)**2).mean()
for (w, h), k in zip(((1600, 900), (1440, 810), (1280, 720), (960, 540)), SETS):
    game = enlarge(down(full, w, h))
    got, a = go(game, none, w=k)
    want, lo, hi = formula(game, k)
    e = np.abs(got - want).max()
    check(e < 1e-4, f"{w}x{h}: shader equals the formula (largest difference {e:.1e})")
    past = np.maximum(got[..., 1] - hi, lo - got[..., 1]).max() * 255
    check(past < 6.01 and (a == 1).all(), f"{w}x{h}: at most 6 levels past its neighbours ({past:.2f}), alpha 1")
    gain, sharp = psnr(got, full) - psnr(game, full), 10 * np.log10(grad(game - full) / grad(got - full))
    check(gain > 0.3 and sharp > 0.2, f"{w}x{h}: closer to the frame at full size, PSNR {gain:+.2f} dB, gradients {sharp:+.2f} dB")
flat = np.full((1080, 1920, 3), [0.25, 0.5, 0.75])
check(np.abs(go(flat, none, w=SETS[3])[0] - flat).max() < 1e-6, "a flat picture stays flat")
rng = np.random.default_rng(3)
grain = np.round((flat + rng.normal(0, 2 / 255, (1080, 1920, 1))) * 255) / 255
for n, k in zip(("1600x900", "1440x810", "1280x720", "960x540"), SETS):
    r = go(grain, none, w=k)[0][..., 1].std() / grain[..., 1].std()
    check(r < 1.5, f"{n}: grain drawn at full size {r:.2f} times as strong")

# a HUD drawn at full size: white strokes on a flat ground
hud = np.full((1080, 1920, 3), 0.2)
for x in range(60, 1860, 14):
    hud[300:330, x:x + 1 + x // 14 % 4] = 0.93
got = go(hud, none, w=SETS[3])[0]
d = (got - hud)[..., 1] * 255
check(d.min() > -6.01 and d.max() < 10, f"text: no dark ring round it, nothing gets darker by more than 6 levels ({d.min():.1f}) or brighter by 10 ({d.max():.1f})")


def in_place(img, bits, alpha=None, w=(0, 0, 0), path=13):
    """both passes on the game's buffer, as the display and the generator find it: picture (rounded to the buffer's steps), alpha, share of the blocks with a change"""
    global UNIT
    q, step = (3, 1023) if bits == 2 else (255, 255)
    UNIT, mark = (511.5, 1 / 3) if bits == 2 else (255.0, 254 / 255)
    np.full(0x210000, 77, np.uint8).tofile(OUT / "mem.bin")      # what the last frame left there
    alpha = np.ones(img.shape[:2]) if alpha is None else alpha
    go(img, mark, alpha, path=path, w=w)
    said = SAID
    mem = np.fromfile(OUT / "mem.bin", np.uint8)
    n = (OH + 7) // 8, (OW + 7) // 8
    blocks = mem[240 * 135 * 64:][:240 * 135].reshape(135, 240)[:n[0], :n[1]]
    assert set(np.unique(blocks)) <= {0, 1} and (mem[240 * 135 * 65:] == 77).all()
    if path == 13:
        assert int(said) == blocks[::4, ::4].sum(), said
    got, a = go(img, 0, alpha, path=12, w=(mark, 0, 0))
    COUNTED.append(int(said))
    return np.round(got.astype(np.float64) * step) / step, np.round(a * q) / q, blocks


big = lambda b: np.repeat(np.repeat(b, 8, 0), 8, 1)[:OH, :OW].astype(bool)
game = enlarge(down(full, 1280, 720))
for bits, step, mark in ((8, 255, 254 / 255), (2, 1023, 1 / 3)):
    src = np.round(game * step) / step
    for k in ((SETS[0], SETS[3]) if bits == 8 else (SETS[2],)):
        d = (formula(src, k)[0] - src)[..., 1]
        # green's own change, before it is held inside 0..1 for the three colours together
        g, lo, hi = src[..., 1], *formula(src, k)[1:]
        got, a, blocks = in_place(src, bits, w=k)
        whole = np.clip(src + (np.clip(d, -127 / 255, 127 / 255) if bits == 8 else np.clip(d, -127 / 511.5, 127 / 511.5))[..., None], 0, 1)
        off = np.abs(got - whole)[..., 1]
        step1 = 1 / 255 if bits == 8 else 1 / 511.5              # a change of less than one step is none
        check(off.max() < 1.01 * step1, f"in place, {bits} bits of alpha: as written whole, changes under a step left out ({off.max() * 255:.2f} levels at most, {np.sqrt((off**2).mean()) * 255:.2f} rms)")
        little = np.abs(d) < 0.99 * step1
        check((got[little] == src[little]).all() and (little & (np.abs(d) > 0.6 * step1)).any(), f"  a change of less than {step1 * 255:.1f} levels is none")
        on = big(blocks)
        check((got[~on] == src[~on]).all() and (a[~on] == 1).all() and np.allclose(a[on], mark) and 0.02 < blocks.mean() < 0.98, f"  {100 * blocks.mean():.0f} % of the blocks had a change: these carry the mark, the others are not touched")
    # a pixel beside a block that was changed may get a change of its own at the second showing, once
    again, aa, each = got, a, []
    for i in range(6):
        was = again
        again, aa, _ = in_place(again, bits, aa, w=k)
        each.append(np.sqrt(((again - was)**2).mean()) * 255)
        assert (again[a != 1] == got[a != 1]).all()
    off = np.abs(again - got) * 255
    check(each[-1] == 0 and off.max() < 6.01 and np.sqrt((off**2).mean()) < 0.1,
          f"  shown six times more: what carries the mark stays bit for bit, the rest settles ({(off > 0).mean() * 100:.2f} % of the values, {np.sqrt((off**2).mean()):.3f} levels rms, the last time {each[-1]:.3f})")
    top = np.arange(1080)[:, None] < 540
    third = in_place(np.where(top[..., None], src, got), bits, np.where(top, 1.0, a), w=k)[0]
    check((third[:520] == got[:520]).all() and (third[540:][a[540:] != 1] == got[540:][a[540:] != 1]).all(), "  only what the game has drawn anew is sharpened")
flat = np.full((1080, 1920, 3), [0.25, 0.5, 0.75])
flat = np.round(flat * 255) / 255
got, a, blocks = in_place(flat, 8, w=SETS[3])
check(not blocks.any() and (got == flat).all() and (a == 1).all(), "a flat picture: nothing is written")
# changes larger than a byte holds in half levels: held at the end of the byte, not wrapped round
wild = np.round(np.repeat(rng.integers(0, 2, (1080, 1920, 1)) * 0.5 + rng.random((1080, 1920, 1)) * 0.5, 3, 2) * 1023) / 1023
d = (formula(wild, SETS[3])[0] - wild)[..., 1]
got = in_place(wild, 2, w=SETS[3])[0]
want = np.clip(wild + np.clip(d, -127 / 511.5, 127 / 511.5)[..., None], 0, 1)
check(np.abs(d).max() > 140 / 511.5 and np.abs(got - want).max() < 1.01 / 255, f"changes of up to {np.abs(d).max() * 255:.0f} levels: held at {127 / 511.5 * 255:.0f}")
# SHARED: 1280x720 in place, without the limit of 6 levels, and nothing is counted outside its table
low = down(full, 1280, 720)
OW, OH = 1280, 720
pre = (-0.0768, -0.0053, 0.0174)
want = go(low, 2.0, path=3, w=pre)[0]
got, a, blocks = in_place(low, 8, w=pre, path=11)
check(np.abs(got - want)[..., 1].max() < 1.51 / 255 and COUNTED[-1] == 0 and blocks.any(), f"1280x720 in SHARED: the same as written whole ({np.abs(got - want)[..., 1].max() * 255:.2f} levels at most)")
OW, OH = 1920, 1080
check((go(game, 0, path=4)[1] == 1).all() and (go(game, 0.8, path=0)[1] == 1).all(), "the other paths write 1")
sys.exit("FAILED: %d" % len(fails) if fails else print("PASS"))
