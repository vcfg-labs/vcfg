#!/usr/bin/env python3
"""x3 / x4: the frames at t = 1/3 and 2/3, and a still overlay on a moving picture in them. Two ways to make them: flow_t + gather_t with the
game's vectors, and pc_out_t (net order: pc_still once, then the frame at any t from the net's one evaluation at 1/2).

The real passes run on the host (tools/canvas_equiv), from the same generator run that must give the words of the committed headers.
 - icons, a thin ring and text on a texture that moves 48 px: they stay whole, and no copy of them shows beside them, in the first pair
   (the passes get no history here)
 - the moving picture itself is the known one, everywhere else
 - a periodic texture that moved by one period is no overlay: it moves on (still_overlay must not fire)
 - the hud file: no edge of its shape in the picture around the overlay it protects, the nearer real frame inside
 - the net's way with fixed logits: every candidate is sampled at t, the logits are read where the piece of the picture is at 1/2, the nearer
   real frame weighs more where the two sides differ, and the packets of canvas_net_phases (canvas_live.h, compiled here)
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
import pcnet as PC                              # noqa: E402

FH, FW, QH, QW = 1080, 1920, 270, 480
PASSES = ("flow_t_clear", "flow_t", "gather_t")
NET = ("pc_still", "pc_out_t")
SMALL = dict(gather_t="gather_t_720", pc_out_t="pc_out_t_720")      # the same frames on the 1280x720 surface
CAND = ("WB1", "WB2", "WAB1", "WAB2", "WA1", "A0", "B0", "SA", "SB", "SA", "SB", "SAA")      # pcnet.CAND12
fails = 0


def check(ok, what):
    global fails
    fails += not ok
    print(("ok   " if ok else "FAIL ") + what, flush=True)


OUT.mkdir(parents=True, exist_ok=True)
gen = OUT / "gen"
r = subprocess.run([sys.executable, str(ROOT / "classic" / "canvas" / "build.py"), "--llc",
                    json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llc_gfx700"], "--weights",
                    str(ROOT / "classic" / "source" / "canvas_weights.h"), "--out", str(gen), "--thin-mid", "--stationary", "--edge-history",
                    "--depth-fg", "--mv-fg", "--pcnet", "--pcfeat-geom1", "--pcfeat-batch"], capture_output=True, text=True)
assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
for h in ("canvas_shaders.h", "canvas_plan.h"):
    check((gen / h).read_text() == (ROOT / "classic" / "source" / h).read_text(), f"{h}: the generator gives the committed file")

man = json.loads((gen / "manifest.json").read_text())
D = {k: int(v) for k, v in re.findall(r"#define (CV_\w+) (\d+)u", (gen / "canvas_plan.h").read_text())}
lib = ctypes.CDLL(str(cpuir.build_dll(gen / "ir", PASSES + NET + tuple(SMALL.values()), OUT / "dll", linker(OUT))))
lib.rt_run.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int]
lib.rt_set_texture.argtypes = [ctypes.c_uint32, ctypes.c_void_p] + [ctypes.c_uint32] * 4
pool = np.zeros(man["pool_bytes"] + 64, np.uint8)
ctypes.c_void_p.in_dll(lib, "g_pool").value = pool.ctypes.data
ctypes.c_uint64.in_dll(lib, "g_pool_bytes").value = man["pool_bytes"]
T = np.ctypeslib.as_array((ctypes.c_uint32 * 1024).in_dll(lib, "g_table"))
step = {s["name"]: s for s in man["steps"]}
for n, x_, y_ in re.findall(r'\{ "(\w+_720)", \w+, \d+u, \w+, \w+, (\d+)u, (\d+)u, ', (gen / "canvas_plan.h").read_text()):
    step[n] = dict(gx=int(x_), gy=int(y_))


def vsharp(at, off, size):
    T[at // 4:at // 4 + 4] = [off, 0, size, 0x27FAC]


def frames(A, B, v, hud=0, flags=413, ts=(1 / 3, 2 / 3), net=None, va=None, layers=None, small=False):
    """gather order: middle -> A = v / 2 (display px), both sources seen; -> the generated frames, float RGB
    net: (270, 480, 12) logits -> the same frames by pc_still + pc_out_t; va: A's own vector, if it is not v
    small: by the 720p variants
    layers: (sources that may not show what they show, the splat vector) as pc_t_lay and pc_t_res leave them for every t"""
    va = va or v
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
    mh, mw = (720, 1280) if small else (FH, FW)
    mids = [np.zeros((mh, mw, 4), np.float32) for _ in range(3)]
    # first and last generated frame, and the middle one of x4 at pc_out's own T#
    for m, i, at in zip(mids, (8, 9, 14), (D["CV_FT_MID0"], D["CV_FT_MID1"], TEXTURES["mid"])):
        lib.rt_set_texture(i, m.ctypes.data, mw, mh, mw, 1)
        T[at // 4] = i
    g = D["CV_GTABLE"] // 4
    T[g:g + 4] = [1, 0, np.float32(1).view(np.uint32), hud]
    T[D["CV_GFLAGS2"] // 4] = flags
    vsharp(D["CV_FT_VBUF"], D["CV_GMV_VEC_OFFSET"], D["CV_FT_BUF_BYTES"])
    T[D["CV_FT_CTRL"] // 4:D["CV_FT_CTRL"] // 4 + len(ts)] = [int(t * 65536 + .5) | 1 << 20 for t in ts]
    if net is not None:
        P, bufs = D["CV_PTABLE"], man["pc_buffers"]
        T[P // 4] = 1
        for j, (off, size) in enumerate(bufs.values()):
            vsharp(P + 128 + 16 * j, off, size)
        for j in range(3):
            T[(P + 32 * (j + 1)) // 4] = 10 + j
            tex(10 + j, net[..., 4 * j:4 * j + 4].astype(np.float32), 1)
        vel = np.zeros((FH, FW, 4), np.float32)
        vel[..., 0], vel[..., 1] = v
        T[(D["CV_GTABLE"] + 32) // 4] = 13
        tex(13, vel, 1)
        off = bufs["vprev"][0]                   # A's own vectors: the same motion
        pool[off:off + QH * QW * 4] = np.tile(np.array(va, np.float16), QH * QW).view(np.uint8)
        flow[..., 2], flow[..., 3] = -va[0] / 8, -va[1] / 8
    if layers is not None:
        out_, vec = layers
        at, lay = bufs["h1"][0] + PC.T_PEN, D["CV_LAYER"] // 4
        px = np.zeros((QH, 2, QW, 4), np.uint8)
        for c, ns in enumerate(PC.T_CAND):
            if set(ns) & set(out_):
                px[:, c // 4, :, c % 4] = 255
        pool[at:at + px.size] = px.ravel()
        vq = np.zeros((QH, QW, 4), np.float16)
        vq[..., 0], vq[..., 1], vq[..., 2], vq[..., 3] = vec[0] / 8, vec[1] / 8, -vec[0] / 8, -vec[1] / 8
        keep.append(vq)
        T[lay:lay + 4] = [0, 1280, 1792, np.float32(12).view(np.uint32)]
        lib.rt_set_texture(15, pool.ctypes.data + at, 2 * QW, QH, 2 * QW, 4)
        lib.rt_set_texture(16, vq.ctypes.data, QW, QH, QW, 2)
        T[lay + 4], T[lay + 12] = 15, 16
    for j in range(len(ts)):
        T[1023] = j                              # %ft_step (cpuir.lower)
        for n in PASSES if net is None else NET[j > 0:]:
            n = SMALL.get(n, n) if small else n
            assert lib.rt_run(ctypes.cast(getattr(lib, "k_" + n), ctypes.c_void_p), step[n]["gx"], step[n]["gy"], 0) == 0
    assert ctypes.c_uint64.in_dll(lib, "g_oob").value == 0
    return [m[..., :3].copy() for m in mids[:len(ts)]]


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

# ---- the net's way
def logits(**want):
    L = np.full((QH, QW, 12), -20., np.float32)
    for n, x_ in want.items():
        L[..., [i for i, c in enumerate(CAND) if c == n]] = np.asarray(x_, np.float32)[..., None] if np.ndim(x_) else x_
    return L


# one candidate per stripe of 200 px, from x = 160 on
WARPED = ("WB1", "WB2", "WAB1", "WAB2", "WA1", "SA", "SB", "SAA")
stripe = {}
for i, n in enumerate(WARPED):
    stripe[n] = np.full((QH, QW), -20.)
    stripe[n][:, 40 + 50 * i:90 + 50 * i] = 0
g = frames(world(0), world(V), (-V, 0), net=logits(**stripe))
for i, n in enumerate(WARPED):
    e = [np.abs(m - world(V * t))[60:-60, 180 + 200 * i:340 + 200 * i].mean() * 255 for t, m in zip((1 / 3, 2 / 3), g)]
    check(max(e) < 1.5, f"net, {n} alone: sampled at t, {e[0]:.2f} and {e[1]:.2f} levels off")
g = frames(A, B, (-V, 0), net=logits(WAB1=0., WB1=0.))        # the trained net itself also trusts A0 / B0 on an overlay
for t, m in zip((1 / 3, 2 / 3), g):
    one, any_ = halo(t)
    one[900:] = False
    e = np.abs(m - world(V * t)).mean(-1)
    a = np.abs(m - col).mean(-1)[on].mean() * 255, (e[one] > .1).mean() * 100, e[inner & ~any_].mean() * 255
    check(a[0] < 12 and a[1] < 12 and a[2] < 1.5, f"net, t {t:.2f}: overlay {a[0]:.1f} levels off, copy on {a[1]:.1f} % beside it, picture {a[2]:.2f} off")
# the flat red inside an icon: no contrast in the middle of it
xx, yy = np.meshgrid(np.arange(FW), np.arange(FH))
rad = np.hypot(xx - 900, yy - 700)
RED = np.float32((.72, .03, .03))
icon = lambda I: np.select([(rad < 13)[..., None], (rad < 15)[..., None], (rad < 19)[..., None]], [RED, np.float32((.05,) * 3), np.float32((.95,) * 3)], I)
for how, net in (("gather", None), ("net", logits(WAB1=0., WB1=0.))):
    for t, m in zip((1 / 3, 2 / 3), frames(icon(world(0)), icon(world(V)), (-V, 0), net=net)):
        hollow = (np.abs(m - RED).mean(-1)[rad < 12] > .15).mean() * 100
        stray = ((m[..., 0] - m[..., 1:].max(-1) > .3) & (rad > 20)).sum()
        check(hollow < 2 and stray < 20, f"{how}, t {t:.2f}: the red of an icon hollow on {hollow:.1f} %, {stray} red px beside it")
# the camera speeds up: A's own vector (24 px) puts WA1 on the overlay where the pair's vector (48 px) does not
g = frames(A, B, (-V, 0), net=logits(WA1=0., WB1=-3.), va=(-V / 2, 0))
for t, m in zip((1 / 3, 2 / 3), g):
    lands = np.roll(on, round(V / 2 * t), 1) & ~halo(t)[1]
    lands[900:] = False
    c = np.abs(m - np.roll(col, round(V / 2 * t), 1)).mean(-1)[lands]
    check((c < .1).mean() < .15, f"net, t {t:.2f}: a copy of the overlay by A's own vector on {(c < .1).mean() * 100:.1f} % of its place")
g = frames(np.full_like(A, .2), np.full_like(A, .8), (-V, 0), net=logits(WAB1=0., WB1=0.))
check(abs(g[0][500, 900, 0] - .4) < .01 and abs(g[1][500, 900, 0] - .6) < .01, "net: where the sides differ the nearer real frame weighs 2 : 1")
# the net trusts A in the columns left of x = 960 at t = 1/2, B right of them: that border moves with the picture
left = np.zeros((QH, QW))
left[:, 240:] = -20
g = frames(np.full_like(A, .2), np.full_like(A, .8), (-V, 0), net=logits(WAB1=left, WB1=-20 - left))
for t, m in zip((1 / 3, 2 / 3), g):
    at = int(np.argmax(m[500, 200:-200, 0] > .5)) + 200
    check(abs(at - (960 + V * (t - .5))) < 4, f"net, t {t:.2f}: its decision for x = 960 at 1/2 is used at x = {at}")

# x4: the middle frame is step 2, with the same rule for the overlays
g = frames(A, B, (-V, 0), net=logits(WAB1=0., WB1=0.), ts=(1 / 4, 3 / 4, 1 / 2))
off = [np.abs(m - world(V * t)).mean(-1)[inner & ~halo(t)[1]].mean() * 255 for t, m in zip((1 / 4, 3 / 4, 1 / 2), g)]
hud = [np.abs(m - col).mean(-1)[on].mean() * 255 for m in g]
check(max(off) < 1.5 and max(hud) < 12 and min(hud[:2]) - .5 < hud[2] < max(hud[:2]) + .5, f"net, x4: the middle one between the others, picture {off[0]:.2f} {off[2]:.2f} {off[1]:.2f} off, overlay {hud[0]:.1f} {hud[2]:.1f} {hud[1]:.1f}")

# the layers of t itself (pc_t_*, test_net_layer): a source that may not show what it shows there is out; SA, SB go by the splat vectors of t
def off_by(want, layers):
    return [np.abs(m - world(V * t))[60:-60, 200:-200].mean() * 255 for t, m in zip((1 / 3, 2 / 3), frames(world(0), world(V), (-V, 0), net=logits(**want), layers=layers))]


some = dict(A0=0., B0=0., WAB1=0., WB1=0.)
a, b, c = off_by(some, None), off_by(some, ((), (-V, 0))), off_by(some, (("A0", "B0"), (-V, 0)))
check(min(a) > 3 and np.abs(np.subtract(a, b)).max() < .01 and max(c) < 1.5, f"net, the layers of t: without a word against A0, B0 {max(b):.2f} levels off as before, with one {max(c):.2f}")
a, b = off_by(dict(SA=0., SB=0.), ((), (-V, 0))), off_by(dict(SA=0., SB=0.), ((), (-V / 2, 0)))
check(max(a) < 1.5 and min(b) > 3, f"net, the layers of t: SA, SB by the vector of the splat at t, {max(a):.2f} levels off, by a wrong one {min(b):.2f}")

# the 720p surface: its pixel is shown at 1.5 i + .25 (stretched by the scanout), and that is what it holds: the 1080p frame read there. No
# move against it, and an edge of the still overlay is not lost with a third of the rows and columns
def at_720(m):
    for ax, n in ((0, 720), (1, 1280)):
        i = np.arange(n)
        k, w = (3 * i + 1) // 2 - i % 2, np.where(i % 2, .75, .25).astype(np.float32)
        w = w.reshape((-1, 1, 1) if ax == 0 else (1, -1, 1))
        m = np.take(m, k, ax) * (1 - w) + np.take(m, k + 1, ax) * w
    return m


def moved(a, b):
    a, b = a.mean(-1), b.mean(-1)
    gy, gx = [g_[8:-8, 8:-8].ravel() for g_ in np.gradient((a + b) / 2)]
    return np.linalg.lstsq(np.stack([gx, gy], 1), (a - b)[8:-8, 8:-8].ravel(), rcond=None)[0]


for how, net in (("gather", None), ("net", logits(WAB1=0., WB1=0.))):
    for t, m, s in zip((1 / 3, 2 / 3), frames(A, B, (-V, 0), net=net), frames(A, B, (-V, 0), net=net, small=True)):
        want_ = at_720(m)
        e, d = np.abs(s - want_).mean() * 255, np.abs(moved(want_, s)).max()
        drop = np.arange(FH)[np.arange(FH) % 3 != 1], np.arange(FW)[np.arange(FW) % 3 != 1]
        cut = np.abs(m[np.ix_(*drop)] - want_).mean() * 255
        check(e < .6 * cut and d < .02, f"{how}, 720p, t {t:.2f}: {e:.2f} levels off the 1080p frame at the place of its pixels ({cut:.2f} with a third left out), moved by {d:.3f} px")

src = (ROOT / "classic" / "source" / "canvas_live.h").read_text(encoding="utf-8")
fn = re.search(r"static uint32_t \*canvas_net_phases\(.*?\n\}\n", src, re.S)[0]
(OUT / "n.c").write_text("""#include <stdint.h>
#include <stdio.h>
static int g_cv_720;
""" + (gen / "canvas_plan.h").read_text() + r"""
#define PKT3(op, n, c) (0xC0000000u | (n) << 16 | (op) << 8 | (c) << 1)
#define PASS_BARRIER() (printf("| "))
#define SET_PASS(off, a, b) (printf("%s ", name(off)))
static const char *name(uint32_t off)
{
    for (unsigned i = 0; i < CV_COUNT; i++) if (cv_pass[i].offset == off) return cv_pass[i].name;
    for (unsigned i = 0; i < CV_720_COUNT; i++) if (cv_pass720[i].offset == off) return cv_pass720[i].name;
    return "?";
}
""" + fn + r"""
int main(void)
{
    uint32_t b[1024];
    for (int i = 0; i < 3; i++) {   /* x3; x4 at 720p; x3 with the layers of every t */
        g_cv_720 = i == 1;
        uint32_t *e = canvas_net_phases(b, 0, 2u + (uint32_t)g_cv_720, i == 2);
        for (uint32_t *p = b; p < e; p += ((*p >> 16) & 0x3FFFu) + 1u) printf("%x:%u ", (*p >> 8) & 255u, (*p >> 8 & 255u) == 0x76u ? p[2] : p[1]);
        printf("\n");
    }
    return 0;
}
""", encoding="utf-8")
llvm = pathlib.Path(json.loads((ROOT / "config.json").read_text())["llvm_bin"])
subprocess.run([str(llvm / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O1", "-w", "-I", str(gen), "-emit-llvm", "-c", str(OUT / "n.c"), "-o", str(OUT / "n.bc")], check=True)
said = subprocess.run([str(llvm / "lli.exe"), "--dlopen=msvcrt.dll", str(OUT / "n.bc")], capture_output=True, text=True, check=True).stdout.splitlines()
want = ["pc_still | pc_out_t | | 15:2025 76:0 15:32400 76:1 15:32400", "pc_still | pc_out_t_720 | | | 15:2025 76:0 15:14400 76:1 15:14400 76:2 15:14400",
        "pc_still | pc_t_prep | " + "pc_t_splat | pc_t_res | pc_t_lay | pc_out_t | " * 2 + "15:2025 15:2025 76:0 15:2025 15:2025 15:2025 76:0 15:32400 76:1 15:2025 15:2025 15:2025 76:1 15:32400"]
check([x_.strip() for x_ in said] == want, f"packets of the net's way: {said}")

print("FAILED" if fails else "all ok", fails)
sys.exit(bool(fails))
