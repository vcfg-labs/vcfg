#!/usr/bin/env python3
"""x3 / x4: a still overlay on a moving picture at t = 1/3 and 2/3 (flow_t + gather_t with the game's vectors).

The real passes run on the host (tools/canvas_equiv), from the same generator run that must give the words of the committed headers.
 - icons, a thin ring and text on a texture that moves 48 px: they stay whole, and no copy of them shows beside them, in the first pair
   (the passes get no history here)
 - the moving picture itself is the known one, everywhere else
 - a periodic texture that moved by one period is no overlay: it moves on (still_overlay must not fire)
 - the hud file: no edge of its shape in the picture around the overlay it protects, the nearer real frame inside
 - gmv flag 256 off: the frame without the rule, so the test itself sees the defect it is about
"""
import ctypes
import json
import pathlib
import re
import subprocess
import sys

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "build" / "tests" / "phase_hud"
sys.path[:0] = [str(ROOT / "tools" / "canvas_equiv"), str(ROOT / "classic" / "canvas")]
import cpuir                                    # noqa: E402
from equiv import linker                        # noqa: E402
from emit import BUFFER_BASE, TEXTURES          # noqa: E402

FH, FW, QH, QW = 1080, 1920, 270, 480
PASSES = ("flow_t_clear", "flow_t", "gather_t")
fails = 0


def check(ok, what):
    global fails
    fails += not ok
    print(("ok   " if ok else "FAIL ") + what, flush=True)


OUT.mkdir(parents=True, exist_ok=True)
gen = OUT / "gen"
r = subprocess.run([sys.executable, str(ROOT / "classic" / "canvas" / "build.py"), "--llc",
                    "C:/vcfg-work/toolchain_22_1_8_codex/llvm-amd/bin/llc.exe", "--weights",
                    "E:/ngfg/review23/final_generated/weights.fp16", "--out", str(gen), "--thin-mid", "--stationary", "--edge-history",
                    "--depth-fg", "--mv-fg", "--pcnet", "--pcfeat-geom1", "--pcfeat-batch"], capture_output=True, text=True)
assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
for h in ("canvas_shaders.h", "canvas_plan.h"):
    check((gen / h).read_text() == (ROOT / "classic" / "source" / h).read_text(), f"{h}: the generator gives the committed file")

man = json.loads((gen / "manifest.json").read_text())
D = {k: int(v) for k, v in re.findall(r"#define (CV_\w+) (\d+)u", (gen / "canvas_plan.h").read_text())}
lib = ctypes.CDLL(str(cpuir.build_dll(gen / "ir", PASSES, OUT / "dll", linker(OUT))))
lib.rt_run.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int]
lib.rt_set_texture.argtypes = [ctypes.c_uint32, ctypes.c_void_p] + [ctypes.c_uint32] * 4
pool = np.zeros(man["pool_bytes"] + 64, np.uint8)
ctypes.c_void_p.in_dll(lib, "g_pool").value = pool.ctypes.data
ctypes.c_uint64.in_dll(lib, "g_pool_bytes").value = man["pool_bytes"]
T = np.ctypeslib.as_array((ctypes.c_uint32 * 1024).in_dll(lib, "g_table"))
step = {s["name"]: s for s in man["steps"]}


def vsharp(at, off, size):
    T[at // 4:at // 4 + 4] = [off, 0, size, 0x27FAC]


def frames(A, B, v, hud=0, flags=413, ts=(1 / 3, 2 / 3)):
    """gather order: middle -> A = v / 2 (display px), both sources seen; -> the generated frames, float RGB"""
    keep = []

    def tex(i, a, kind):
        a = np.ascontiguousarray(a)
        keep.append(a)
        lib.rt_set_texture(i, a.ctypes.data, a.shape[1], a.shape[0], a.shape[1], kind)
    T[:] = 0
    for i, (name, b) in enumerate(man["buffers"].items()):
        vsharp(BUFFER_BASE + 16 * i, b["offset"], int(np.prod(b["shape"])) * b["itemsize"])
    pool[:man["work_bytes"]] = 0
    zero = np.zeros((QH, QW, 4), np.float32)
    ids = dict(a=1, b=2, corrected=3, mask=4, zero=5, hud=6, edge_guide=7)
    for n, i in ids.items():
        T[TEXTURES[n] // 4] = i
    for i, I in ((1, A), (2, B)):
        tex(i, np.concatenate([np.rint(np.clip(I, 0, 1) * 255).astype(np.uint16) * 257, np.full((FH, FW, 1), 65535, np.uint16)], 2), 0)
    flow = zero.copy()
    flow[..., 0], flow[..., 1], flow[..., 2], flow[..., 3] = v[0] / 8, v[1] / 8, -v[0] / 8, -v[1] / 8
    tex(3, flow, 1)
    tex(4, zero + .5, 1)
    for i in (5, 6, 7):
        tex(i, zero, 1)
    mids = [np.zeros((FH, FW, 4), np.float32) for _ in range(2)]
    for j, m in enumerate(mids):
        keep.append(m)
        lib.rt_set_texture(8 + j, m.ctypes.data, FW, FH, FW, 1)
        T[(D["CV_FT_MID0"] + 32 * j) // 4] = 8 + j
    g = D["CV_GTABLE"] // 4
    T[g:g + 4] = [1, 0, np.float32(1).view(np.uint32), hud]
    T[D["CV_GFLAGS2"] // 4] = flags
    vsharp(D["CV_FT_VBUF"], D["CV_GMV_VEC_OFFSET"], D["CV_FT_BUF_BYTES"])
    T[D["CV_FT_CTRL"] // 4:D["CV_FT_CTRL"] // 4 + 2] = [int(t * 65536 + .5) | 1 << 20 for t in ts]
    for j in range(len(ts)):
        T[1023] = j                              # %ft_step (cpuir.lower)
        for n in PASSES:
            assert lib.rt_run(ctypes.cast(getattr(lib, "k_" + n), ctypes.c_void_p), step[n]["gx"], step[n]["gy"], 0) == 0
    assert ctypes.c_uint64.in_dll(lib, "g_oob").value == 0
    return [m[..., :3].copy() for m in mids]


rng = np.random.default_rng(7)


def world(shift, seed=3):
    """a smooth random texture of 10 to 40 px detail that has moved by shift px to the right"""
    r_ = np.random.default_rng(seed)
    x, y = np.meshgrid(np.arange(FW) - shift, np.arange(FH))
    I = np.zeros((FH, FW, 3), np.float32) + .45
    for _ in range(24):
        a, p, L = r_.uniform(0, np.pi), r_.uniform(0, 7), r_.uniform(16, 70)
        I += (np.sin((x * np.cos(a) + y * np.sin(a)) * 2 * np.pi / L + p)[..., None] * r_.uniform(.02, .05, 3)).astype(np.float32)
    return np.clip(I, 0, 1)


def overlay():
    x, y = np.meshgrid(np.arange(FW), np.arange(FH))
    col, on = np.zeros((FH, FW, 3), np.float32), np.zeros((FH, FW), bool)
    for cx, cy in ((400, 300), (444, 283), (488, 276), (1500, 800)):
        r_ = np.hypot(x - cx, y - cy)
        on |= r_ < 19
        col[r_ < 19] = .05
        col[(r_ < 19) & (r_ > 14)] = .95
        col[(np.abs(x - cx) < 8) & (np.abs(y - cy) < 3)] = (.75, .05, .05)
    r_ = np.abs(np.hypot(x - 1000, y - 520) - 100)
    on |= r_ < 2.5
    col[r_ < 2.5] = .04
    for k in range(40):                         # letters: strokes 4 px wide, 24 high
        m = (np.abs(x - (700 + 14 * k)) < 2) & (np.abs(y - 960) < 12) | (np.abs(x - (704 + 14 * k)) < 5) & (np.abs(y - (950 + 9 * (k % 3))) < 2)
        on |= m
        col[m] = .97
    return col, on


V = 48
col, on = overlay()
put = lambda I: np.where(on[..., None], col, I)
A, B = put(world(0)), put(world(V))
inner = np.zeros((FH, FW), bool)
inner[60:-60, 100:-100] = True
near = on.copy()
for ax in (0, 1):
    near |= np.roll(near, 1, ax) | np.roll(near, -1, ax)


def halo(t):
    """the picture beside the overlay where exactly one of the two sources lies on the overlay (with both on it nothing is known)"""
    a, b = np.roll(on, round(V * t), 1), np.roll(on, -round(V * (1 - t)), 1)
    return (a ^ b) & ~near, a | b | near

res = {}
for flags in (413, 413 & ~256):
    g = frames(A, B, (-V, 0), flags=flags)       # B -> A: the content of B was 48 px further left
    for t, m in zip((1 / 3, 2 / 3), g):
        e = np.abs(m - world(V * t)).mean(-1)
        one, any_ = halo(t)
        one[900:] = False                        # beside the text both sources lie on a letter or next to one: only the text itself counts
        res[flags, round(t, 2)] = (np.abs(m - col).mean(-1)[on].mean() * 255, (e[one] > .1).mean() * 100, e[inner & ~any_].mean() * 255)
for t in (.33, .67):
    a, b = res[413, t], res[413 & ~256, t]
    check(a[0] < 5 and a[1] < 12, f"t {t}: overlay {a[0]:.1f} levels off, {a[1]:.1f} % of the picture beside it shows a copy (rule off: {b[0]:.1f}, {b[1]:.1f} %)")
    check(b[1] > 20, f"t {t}: without the rule the copies are there")
    check(a[2] < 2.5, f"t {t}: the moving picture is {a[2]:.2f} levels off")

# planks with a period of 48 px (3 harmonics) that move by exactly one period: A == B, and still nothing stands still
x = np.arange(FW)
planks = lambda s: np.repeat(np.repeat((.5 + sum(.16 / k * np.sin((x - s) * 2 * np.pi * k / V + k) for k in (1, 2, 3)))[None, :, None], FH, 0), 3, 2).astype(np.float32)
for s, v in ((V, (-V, 0)), (V - 3, (3 - V, 0))):
    for t, m in zip((1 / 3, 2 / 3), frames(planks(0), planks(s), v)):
        e = np.abs(m - planks(s * t)).mean(-1)[inner]
        check((e > .1).mean() < .002, f"planks moved by {s} of {V} px, t {t:.2f}: {(e > .1).mean() * 100:.2f} % of them stand still")

# hud file: a circle of 112 px around an overlay of 100. Between them the picture is not still
yy, xx = np.mgrid[0:FH, 0:FW]
rad = np.hypot(xx - 1000, yy - 520)
disc = lambda I, c: np.where((rad < 100)[..., None], np.float32(c), I)
a_, b_ = disc(world(0), .30), disc(world(V), .60)
P = 125 | 65 << 8 | 14 << 16
g = frames(a_, b_, (-V, 0), hud=P)
check(abs(g[0][520, 1000].mean() - .30) < .01 and abs(g[1][520, 1000].mean() - .60) < .01, "hud file: the nearer real frame inside")
ring = (rad > 111) & (rad < 112)
out1 = (rad > 113) & (rad < 114)
for t, m in zip((1 / 3, 2 / 3), g):
    w = world(V * t)
    d = np.abs((m - w)[ring].mean(-1)).mean() - np.abs((m - w)[out1].mean(-1)).mean()
    check(abs(d) * 255 < 6, f"hud file, t {t:.2f}: {d * 255:.1f} levels of step at the edge of its shape")

print("FAILED" if fails else "all ok", fails)
sys.exit(bool(fails))
