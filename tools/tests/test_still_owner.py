#!/usr/bin/env python3
"""The generated frame of gmv_gather where something stands still on the screen while the game's vectors say that the picture moves (gmv.py overlay_mark,
still_owner, scene_word): a HUD, for which no game writes a velocity, and the player's car, as near as the ground that flows past it.

The passes of the mv order run on the host (tools/canvas_equiv), from the generator run that must give the committed headers. Three real frames of a made
scene, the last pair is judged:
 - a dial, letters, a flat half transparent map and digits that change in the last frame: each of them once, none beside itself by the ground's motion
 - the ground beside the standing car: no second bumper
 - the car itself, with grass in front of its lower part that has the ground's vector and is nearer: whole
 - a scene that fills a rectangle of the picture: nothing of the border inside it
 - the moving ground as before; a texture that moved by its own period, and a sky beside a trunk that uncovers it, are no overlay
 - the net's order: corrected_flow keeps its flow and tells which side to leave out
 - gflags2.w = 0 (the shadow): the switch is really off; every part alone switched off, and two broken copies of the code: the test sees it
"""
import ctypes
import json
import pathlib
import re
import shutil
import subprocess
import sys

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "build" / "tests" / "still_owner"
sys.path[:0] = [str(ROOT / "tools" / "canvas_equiv"), str(ROOT / "classic" / "canvas")]
import cpuir                                    # noqa: E402
from equiv import linker                        # noqa: E402
from emit import BUFFER_BASE, TEXTURES          # noqa: E402

FH, FW, QH, QW = 1080, 1920, 270, 480
RECT = 96, 54
BROKEN = {
    "no cell is ever an overlay": ("OV_CELLS = 3 ", "OV_CELLS = 10 "),
    "a cell that was covered in A is proof enough": ("k.op('xor', k.op('or', behind, other, 'i1'), 'true', 'i1')", "k.op('or', k.op('or', behind, other, 'i1'), 'true', 'i1')"),
}
fails = 0


def check(ok, what):
    global fails
    fails += not ok
    print(("ok   " if ok else "FAIL ") + what, flush=True)


def generate(name, edit=None):
    src, gen = ROOT / "classic" / "canvas", OUT / name
    if edit:
        src = OUT / (name + "_src")
        shutil.rmtree(src, ignore_errors=True)
        shutil.copytree(ROOT / "classic" / "canvas", src / "canvas", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(ROOT / "classic" / "gen_shaders.py", src)
        src = src / "canvas"
        t = (src / "gmv.py").read_text(encoding="utf-8")
        assert t.count(edit[0]) == 1, (edit[0], t.count(edit[0]))
        (src / "gmv.py").write_text(t.replace(*edit), encoding="utf-8")
    return gen, subprocess.Popen([sys.executable, str(src / "build.py"), "--llc", json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llc_gfx700"],
                                  "--weights", str(ROOT / "classic" / "source" / "canvas_weights.h"), "--out", str(gen), "--thin-mid", "--stationary",
                                  "--edge-history", "--depth-fg", "--mv-fg", "--pcnet", "--pcfeat-geom1", "--pcfeat-batch"], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)


class Stand:
    """box8 .. gmv_gather of one generator run"""
    IDS = {n: i for i, n in enumerate(("z", "a", "b", "mid", "history", "flow", "mask", "hud", "a4", "b4", "ga4", "gb4", "corrected", "edge_guide", "zero", "vel"))}

    def __init__(s, gen):
        plan = (gen / "canvas_plan.h").read_text()
        s.man = json.loads((gen / "manifest.json").read_text())
        s.D = {k: int(v) for k, v in re.findall(r"#define (CV_\w+) (\d+)u", plan)}
        steps = s.man["steps"]
        s.order = [steps[int(i)] for i in re.search(r"cv_mv_order\[\] = \{ ([^}]+) \}", plan)[1].split(",")]
        s.order = [x for x in s.order if x["name"] not in ("retain_b", "pc_vcopy")]
        names = [x["name"] for x in s.order]
        s.lib = lib = ctypes.CDLL(str(cpuir.build_dll(gen / "ir", names, gen / "dll", linker(OUT))))
        if cpuir.WIN:
            k32 = ctypes.windll.kernel32
            lib.rt_fiber_api(*[ctypes.cast(getattr(k32, n), ctypes.c_void_p) for n in ("ConvertThreadToFiber", "ConvertFiberToThread", "CreateFiber", "SwitchToFiber", "DeleteFiber")])
        lib.rt_run.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int]
        lib.rt_set_texture.argtypes = [ctypes.c_uint32, ctypes.c_void_p] + [ctypes.c_uint32] * 4
        body = {n: (gen / "ir" / f"{n}.ll").read_text(encoding="utf-8").split("define")[1] for n in names}
        s.fib = {n: int("@llvm.amdgcn.s.barrier()" in t or "@llvm.amdgcn.ds.swizzle(" in t) for n, t in body.items()}
        s.pool = np.zeros(s.man["pool_bytes"] + 64, np.uint8)
        ctypes.c_void_p.in_dll(lib, "g_pool").value = s.pool.ctypes.data
        ctypes.c_uint64.in_dll(lib, "g_pool_bytes").value = s.man["pool_bytes"]
        s.T = np.ctypeslib.as_array((ctypes.c_uint32 * 1024).in_dll(lib, "g_table"))

    def vsharp(s, at, off, size):
        s.T[at // 4:at // 4 + 4] = [off, 0, size, 0x27FAC]

    def tex(s, n, a, kind, pitch=None):
        s.keep.append(a)
        s.lib.rt_set_texture(s.IDS[n], a.ctypes.data, pitch and QW or a.shape[1], a.shape[0], pitch or a.shape[1], kind)

    def run(s, pics, vel, z, word, flags=413):
        """pics: three real frames; vel(k), z(k): field and depth of frame k; word: gflags2.w. -> the frame between the last two"""
        D, T, B_ = s.D, s.T, s.man["buffers"]
        s.pool[:] = 0
        for k in (1, 2):
            s.keep = []
            T[:] = 0
            size = lambda b: int(np.prod(b["shape"])) * b["itemsize"]  # noqa: E731
            for i, b in enumerate(B_.values()):
                s.vsharp(BUFFER_BASE + 16 * i, b["offset"], size(b))
            for n, at in TEXTURES.items():
                T[at // 4] = s.IDS[n]
            base = s.pool.ctypes.data
            for n, b, kind, p in (("hud", "protect4", 2, 512), ("a4", "a4", 2, QW), ("b4", "b4", 2, QW), ("corrected", "corrected_flow", 1, QW), ("edge_guide", "edge_guide4", 2, QW)):
                s.lib.rt_set_texture(s.IDS[n], base + B_[b]["offset"], QW, QH, p, kind)
            for n, I in (("a", pics[k - 1]), ("b", pics[k])):
                s.tex(n, np.concatenate([np.rint(np.clip(I, 0, 1) * 255).astype(np.uint16) * 257, np.full((FH, FW, 1), 65535, np.uint16)], 2), 0)
            mid, mask, zero, vt = np.zeros((FH, FW, 4), np.float32), np.zeros((QH, QW, 4), np.float32), np.zeros((QH, QW, 4), np.float32), np.zeros((FH, FW, 4), np.float32)
            vt[..., :2] = vel(k)
            for n, a in (("mid", mid), ("mask", mask), ("zero", zero), ("vel", vt)):
                s.tex(n, a, 1)
            g, cold = D["CV_GTABLE"], k == 1
            T[g // 4:g // 4 + 4] = [1, 0 if cold else 1, np.float32(1).view(np.uint32), 0]
            for j, n in enumerate(("KEY", "VEC", "MASK", "STATS")):
                s.vsharp(g + 64 + 16 * j, D[f"CV_GMV_{n}_OFFSET"], D[f"CV_GMV_{n}_BYTES"])
            T[(g + 32) // 4], T[D["CV_ZTEX"] // 4], T[D["CV_ZTEX"] // 4 + 2] = s.IDS["vel"], s.IDS["z"], (FH - 1) << 14 | (FW - 1)
            T[D["CV_GFLAGS2"] // 4:D["CV_GFLAGS2"] // 4 + 4] = [flags, 1, 0, word & ~1 if cold else word]
            for j, (off, n) in enumerate(s.man["pc_buffers"].values()):
                s.vsharp(D["CV_PTABLE"] + 128 + 16 * j, off, n)
            from emit import FLAGS
            T[FLAGS // 4 + 1] = cold
            T[D["CV_ZFLAGS"] // 4:D["CV_ZFLAGS"] // 4 + 4] = [1, 0, 1, 0]
            at = list(B_).index("depth_b")
            zt = np.zeros((FH, FW, 4), np.float32)
            zt[..., 0] = z(k - 1)
            s.tex("z", zt, 1)
            near = next(x for x in s.order if x["name"] == "depth_near")
            s.vsharp(BUFFER_BASE + 16 * at, B_["depth_a"]["offset"], size(B_["depth_a"]))
            s.go(near)
            s.vsharp(BUFFER_BASE + 16 * at, B_["depth_b"]["offset"], size(B_["depth_b"]))
            zt = zt.copy()
            zt[..., 0] = z(k)
            s.tex("z", zt, 1)
            off = s.man["pc_buffers"]["vprev"][0]
            s.pool[off:off + QW * QH * 4] = vel(k - 1)[2::4, 2::4].astype("<f2").ravel().view(np.uint8)
            for x in s.order:
                s.go(x)
                for n, tn, a, o in (("gmv_resolve", "mask", mask, D["CV_GMV_MASK_OFFSET"]), ("gmv_post", "zero", zero, B_["zero_weight"]["offset"])):
                    if x["name"] == n:
                        a[..., 0] = s.pool[o:o + QW * QH * 4].view("<f4").reshape(QH, QW)
        return mid[..., :3]

    def go(s, x):
        n = x["name"]
        assert s.lib.rt_run(ctypes.cast(getattr(s.lib, "k_" + n), ctypes.c_void_p), x["gx"], x["gy"], s.fib[n]) == 0
        assert ctypes.c_uint64.in_dll(s.lib, "g_oob").value == 0, n


# ---- the scene
X, Y = np.meshgrid(np.arange(FW), np.arange(FH))
IN = (X >= RECT[0]) & (X < FW - RECT[0]) & (Y >= RECT[1]) & (Y < FH - RECT[1])
VX, VY = 84, -60                                # B -> A


def ground(t):
    """a random texture of 12 to 70 px detail; at time t (real frames at whole numbers) it has moved by -t * (VX, VY)"""
    r = np.random.default_rng(3)
    x, y = X + t * VX, Y + t * VY
    I = np.zeros((FH, FW, 3), np.float32) + .32
    for _ in range(22):
        a, p, L = r.uniform(0, np.pi), r.uniform(0, 7), r.uniform(14, 70)
        I += (np.sin((x * np.cos(a) + y * np.sin(a)) * 2 * np.pi / L + p)[..., None] * r.uniform(.015, .04, 3)).astype(np.float32)
    return np.clip(I, 0, 1)


DIAL = np.abs(np.hypot(X - 500, Y - 760) - 90) < 4
LETTERS = np.zeros((FH, FW), bool)
for k_ in range(14):
    LETTERS |= (np.abs(X - (1180 + 22 * k_)) < 3) & (np.abs(Y - 250) < 14) | (np.abs(X - (1186 + 22 * k_)) < 8) & (np.abs(Y - (240 + 10 * (k_ % 3))) < 3)
DISC = np.hypot(X - 1500, Y - 760) < 100
DIGIT = [(np.abs(X - 500) < 20) & (np.abs(Y - 760) < 30) & ~((np.abs(X - 500) < 11) & (np.abs(Y - 775) < 9)) & ~((X < 509) & (X > 480) & (np.abs(Y - 745) < 8)),
         (np.abs(X - 500) < 20) & (np.abs(Y - 760) < 30) & ~((np.abs(X - 500) < 11) & (np.abs(Y - 743) < 10)) & ~((X < 491) & (np.abs(Y - 770) < 10))]
CAR = (np.abs(X - 960) < 190) & (Y > 420) & (Y < 700)
HUD = DIAL | LETTERS | DISC | DIGIT[0] | DIGIT[1]


def frame(t, digit, hud=True, car=True):
    I = ground(t)
    if car:
        # smooth paint with light that runs over it, as real ones: no pixel of it is the same twice
        c = np.float32((.62, .12, .1)) * (1 + .3 * np.sin(X / 60 + Y / 45 + 1.1 * t))[..., None]
        I = np.where(CAR[..., None], c, I)
    if hud:
        I = np.where(DISC[..., None], .12 * I + .88 * np.float32((.1, .6, .9)), I)
        I = np.where((DIAL | LETTERS | DIGIT[digit])[..., None], np.float32(.97), I)
    return np.where(IN[..., None], I, 0).astype(np.float32)


def field(k):
    v = np.zeros((FH, FW, 2), np.float32)
    v[IN & ~CAR] = VX, VY
    return v


depth = lambda k: np.where(IN, np.where(CAR, .104, .1), 0).astype(np.float32)  # noqa: E731  the car is hardly nearer than the ground beside it
pics = [frame(0, 0), frame(1, 0), frame(2, 1)]
bare = frame(1.5, 0, hud=False)
grow = lambda m, n: np.lib.stride_tricks.sliding_window_view(np.pad(m, n), (2 * n + 1, 2 * n + 1)).any((2, 3)) if n < 3 else np.logical_or.reduce([np.roll(m, (dy, dx), (0, 1)) for dy in range(-n, n + 1, 2) for dx in range(-n, n + 1, 2)])  # noqa: E731
move = lambda m, s_: np.roll(m, (round(s_ * VY / 2), round(s_ * VX / 2)), (0, 1))  # noqa: E731
near_hud, near_car = grow(HUD, 9), grow(CAR, 9)
copy_hud = (move(HUD, 1) | move(HUD, -1)) & ~near_hud & ~near_car & IN
copy_car = (move(CAR, 1) | move(CAR, -1)) & ~near_car & ~near_hud & IN
plain = IN & ~near_hud & ~near_car & ~grow(copy_hud, 9) & ~grow(copy_car, 9)
edge = (X < RECT[0] + 64) | (X >= FW - RECT[0] - 64) | (Y < RECT[1] + 64) | (Y >= FH - RECT[1] - 64)


def judge(m):
    """% of the places of a second HUD / a second car that show it, HUD levels off B, ground levels off, % of the rim of the picture that is wrong"""
    a = np.abs(m - bare).mean(-1)
    red, blue = m[..., 0] - m[..., 1] > .2, m[..., 2] - m[..., 0] > .3
    return dict(hud=((a > .2) | blue)[copy_hud].mean() * 100, car=red[copy_car].mean() * 100, own=np.abs(m - pics[2])[DIAL | LETTERS | DIGIT[1]].mean() * 255,
                disc=np.abs(m - pics[2])[DISC & ~near_car].mean() * 255, ground=a[plain & ~edge].mean() * 255, rim=(a[plain & edge] > .1).mean() * 100)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    jobs = [("gen", None)] + [(f"broken{i}", e) for i, e in enumerate(BROKEN.values())]
    jobs = [generate(n, e) for n, e in jobs]
    for _, p in jobs:
        err = p.communicate()[1]
        assert p.returncode == 0, err[-2000:]
    gen = jobs[0][0]
    for h in ("canvas_shaders.h", "canvas_plan.h"):
        check((gen / h).read_text() == (ROOT / "classic" / "source" / h).read_text(), f"{h}: the generator gives the committed file")
    S = Stand(gen)
    W = 3 | RECT[0] << 8 | RECT[1] << 20
    say = lambda r: ", ".join(f"{k} {v:.2f}" for k, v in r.items())  # noqa: E731
    on, off = judge(S.run(pics, field, depth, W)), judge(S.run(pics, field, depth, 0))
    print("on: ", say(on), "\noff:", say(off))
    check(on["hud"] < 17 and off["hud"] > 30, "no second HUD, and there is one without the rule")
    check(on["car"] < 4 and off["car"] > 20, "no second car, and there is one without the rule")
    check(on["own"] < 6 and on["disc"] < 7 and off["disc"] > 14, "the HUD itself is whole, the digit that changed too")
    check(on["ground"] < off["ground"] + .3, "the moving ground as before")
    check(on["rim"] < 3 and off["rim"] > 3 * on["rim"], "nothing of the border inside the game's picture")
    grass = CAR & (Y > 560) & (X // 4 % 7 == 3)
    blades = lambda k: np.where(grass[..., None], np.float32((VX, VY)), field(k)).astype(np.float32)  # noqa: E731
    bdepth = lambda k: np.where(grass, .125, depth(k)).astype(np.float32)  # noqa: E731
    body = CAR & (Y < 690) & (np.abs(X - 960) < 180)
    parts = (CAR & (Y // 14 % 2 == 0) & (X // 18 % 2 == 0))[..., None]          # a plate, exhausts: something to damage
    shown = [np.where(parts, I * .3, I).astype(np.float32) for I in pics]
    whole_car = lambda st, w: (np.abs(st.run(shown, blades, bdepth, w) - shown[2]).mean(-1)[body] > .1).mean() * 100  # noqa: E731
    g1, g0 = whole_car(S, W), whole_car(S, 0)
    check(g1 < 1 and g0 > 3 * g1, f"the car behind grass: {g1:.1f} % of it damaged, {g0:.1f} % without the rule")
    S.run(pics, field, depth, W | 4)
    o = S.man["buffers"]["corrected_flow"]["offset"]
    cf = S.pool[o:o + QW * QH * 16].view("<f4").reshape(QH, QW, 4).copy()
    told = cf[..., 0].copy().view("<u4") & 3
    q = lambda m: m[2::4, 2::4]  # noqa: E731
    under = q(move(CAR, -1) & ~near_car & ~near_hud & IN)
    check((told[under] & 1).mean() > .9 and (told[q(plain & ~edge)] > 0).mean() < .02 and (told[q(DISC)] == 3).mean() > .15,
          f"net: A left out on {(told[under] & 1).mean() * 100:.0f} % of the second car's place, B(m) on {(told[q(DISC)] == 3).mean() * 100:.0f} % of the map, "
          f"{(told[q(plain & ~edge)] > 0).mean() * 100:.1f} % of the ground touched")
    check(np.abs(cf[..., :2] + cf[..., 2:]).max() < 1e-4, "net: its flow is the one of the vectors")
    r = judge(S.run(pics, field, depth, W & ~1))
    check(r["car"] > 20, f"without A's vectors the car is there twice ({r['car']:.0f} %): it is they who tell")
    r = judge(S.run(pics, field, depth, 3))
    check(r["rim"] > 1.5 * on["rim"], f"without the margin the border comes in ({r['rim']:.1f} %)")
    r = S.run(pics, field, depth, W & 0xFFFFFFFC)
    check(judge(r)["hud"] > 30, "bit 1 off: off")

    # a texture that moved by its period: A = B everywhere, and it still goes where its vector says
    planks = lambda t: np.repeat((.5 + .3 * np.sin((X + t * VX) * 2 * np.pi / VX))[..., None], 3, 2).astype(np.float32)  # noqa: E731
    whole = lambda k: np.full((FH, FW, 2), (VX, 0), np.float32)  # noqa: E731
    m = [S.run([planks(0), planks(1), planks(2)], whole, lambda k: np.full((FH, FW), .1, np.float32), w) for w in (3, 0)]
    check(np.array_equal(*m), "a texture that moved by its own period is where its vector says: the rule leaves it alone")

    # a dark trunk goes past a sky: the sky it uncovers stood still, but was behind it
    TV = 30
    trunk = lambda t: np.abs(X - (1100 - t * TV)) < 80  # noqa: E731
    sky = lambda t: np.where(trunk(t)[..., None], np.float32(.12) + .03 * (Y // 9 % 2)[..., None], np.float32((.8, .82, .88)) + .02 * np.sin((X + 6 * t) / 90)[..., None]).astype(np.float32)  # noqa: E731
    tf = lambda k: np.where(trunk(k)[..., None], np.float32((TV, 0)), np.float32((6, 0))).astype(np.float32)  # noqa: E731
    tz = lambda k: np.where(trunk(k), .3, .001).astype(np.float32)  # noqa: E731

    def stray(st):
        m_ = st.run([sky(0), sky(1), sky(2)], tf, tz, 3)
        return (np.abs(m_ - sky(1.5)).mean(-1)[100:-100] > .3).mean() * 1e4
    a = stray(S)
    check(a < 1, f"a sky beside a trunk is no overlay ({a:.1f} of 10000 px wrong)")

    B0, B1 = (Stand(j[0]) for j in jobs[1:])
    r = judge(B0.run(pics, field, depth, W))
    check(r["hud"] > on["hud"] + 3, f"broken copy, {list(BROKEN)[0]}: seen ({r['hud']:.1f} % of the second HUD)")
    b = stray(B1)
    check(b > a + 2, f"broken copy, {list(BROKEN)[1]}: seen ({b:.1f} of 10000 px wrong)")
    print("test_still_owner:", "FAIL" if fails else "OK")
    return fails != 0


if __name__ == "__main__":
    sys.exit(main())
