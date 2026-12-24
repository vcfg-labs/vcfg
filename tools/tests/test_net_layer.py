#!/usr/bin/env python3
"""A source of the net may only show the layer that belongs to the place (pc_range, pc_layer, pc_l5; pc_t_*; the real passes on the CPU).

Made scenes on the quarter grid, 0 = the source stays, 2 = it is out:
 1. a beam close to the camera flies past a figure: at the beam only sources that show the beam, beside it the figure from A, where B
    shows the beam in front of him
 2. nobody lands: a place hidden behind the figure in A and behind a fence in B gets the farthest sample, not the figure
 3. A alone lands, but B shows something farther where its content should be by now: A's way was wrong, nothing is said
 4. both land with different depth: everything between the two stays (a near thing that turns around lands where it never was)
 5. twigs of one cell: nothing is said. A sky of depth 0 is a layer like any other: what a figure uncovers comes from the frame that
    shows it, not from him in the other one
 6. pc_l5: the logits minus strength x (0, 1/4, 1), bit for bit the old ones with strength 0 whatever the penalties are; they lie in the
    bytes of A's depth: no pass after pc_layer reads that any more
 7. x3 / x4 (pc_t_*): the same scenes at t = 1/4 and 3/4, one after the other: the beam and the figure are where they are at that t, with
    their own vectors
 8. the gather one tier down (gmv_resolve, gflags.y bit 1): what only A shows has the vector of what stands beside it, not of the figure
    before it; what nobody shows comes from the frame that shows the farther thing
 9. the switch /data/bb_probe/net_layer: default, off, one number for both, nonsense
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
sys.path[:0] = [str(HERE), str(HERE.parent / "canvas_equiv"), str(ROOT / "classic" / "canvas")]
import cpuir                                    # noqa: E402
import graph as G                               # noqa: E402
import gmv as GM                                # noqa: E402
import pcnet as PC                              # noqa: E402
import build as B                               # noqa: E402
from emit import BUFFER_BASE, IR, TEXTURES      # noqa: E402
from equiv import linker                        # noqa: E402
import test_searchmode as SM                    # noqa: E402

OUT = ROOT / "build" / "tests" / "net_layer"
QH, QW = 270, 480
fails = 0


def check(ok, what):
    global fails
    fails += not ok
    print(("ok   " if ok else "FAIL ") + what, flush=True)


# ---- the passes as build.py makes them (same buffers, same places)
buffers, steps = G.make_graph((64, 72, 56, 40, 24), (4, 8, 8, 8, 8), True, True, dict(K=.45, M=.004, NW=(1., 0.), win=1, step=4), True, True)
work = G.allocate(buffers)
gmv = B.place_gmv(buffers, steps, work)
pcb = B.place_pc(buffers, steps, work, gmv)
PZ = (work + 0xFFFF) & ~0xFFFF
buffers["weights"] = G.Buffer("weights", (1, 1, 1024), 2, 0, len(steps), work)
for n, o in (("depth_a", PZ), ("depth_b", PZ + 270 * 480 * 2)):
    buffers[n] = G.Buffer(n, (1, 270, 480), 2, 0, len(steps), o)
names = list(buffers)
base = BUFFER_BASE + 16 * len(names)
GT, PT = (base + 31) & ~31, ((base + 31) & ~31) + 192
WB, LAYER = PT + 128 + 16 * len(PC.PC_BUFFERS), PT + 128 + 16 * len(PC.PC_BUFFERS) + 16
(OUT / "ir").mkdir(parents=True, exist_ok=True)
FTT = LAYER + 80
RUN = ("pc_range", "pc_layer", "pc_l5", "pc_t_prep", "pc_t_splat", "pc_t_res", "pc_t_lay", "gmv_clear", "gmv_splat", "gmv_resolve")
for n in RUN:
    ir = IR(buffers, {k: i for i, k in enumerate(names)})
    st = dict(next(s for s in steps if s["name"] == n), gtable=GT, ptable=PT, pcwb=WB, layer=LAYER, zflags=GT + 160, ztex=GT + 160, fttable=FTT,
              gwide=GT + 144, f1q=n in ("pc_t_prep", "gmv_splat"), zidx=PT + 128 + 16 * [q[0] for q in PC.PC_BUFFERS].index("zidx"))
    {**PC.EMITTERS, **GM.EMITTERS}[n](ir, st)
    (OUT / "ir" / f"{n}.ll").write_text(ir.finish())
lib = ctypes.CDLL(str(cpuir.build_dll(OUT / "ir", list(RUN), OUT / "dll", linker(OUT))))
k32 = ctypes.windll.kernel32
lib.rt_fiber_api(*[ctypes.cast(getattr(k32, n), ctypes.c_void_p) for n in ("ConvertThreadToFiber", "ConvertFiberToThread", "CreateFiber", "SwitchToFiber", "DeleteFiber")])
lib.rt_run.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int]
lib.rt_set_texture.argtypes = [ctypes.c_uint32, ctypes.c_void_p] + [ctypes.c_uint32] * 4
WBYTES = PC.pack_pc_wb()
pool = np.zeros(PZ + 270 * 480 * 4 + 65536 + PC.PC_WB_BYTES, np.uint8)
AT_WB = PZ + 270 * 480 * 4 + 65536 & ~255
pool[AT_WB:AT_WB + len(np.asarray(WBYTES).tobytes())] = np.frombuffer(np.asarray(WBYTES).tobytes(), np.uint8)
ctypes.c_void_p.in_dll(lib, "g_pool").value = pool.ctypes.data
ctypes.c_uint64.in_dll(lib, "g_pool_bytes").value = pool.size
T = np.ctypeslib.as_array((ctypes.c_uint32 * 1024).in_dll(lib, "g_table"))


def vs(at, off, size):
    T[at // 4:at // 4 + 4] = [off, 0, size, 0x27FAC]


def mem(name, dt, *shape):
    off = pcb[name][0] if name in pcb else buffers[name].offset
    return pool[off:off + int(np.prod(shape)) * np.dtype(dt).itemsize].view(dt).reshape(shape)


def table(strength, at_t=0.):
    T[:] = 0
    for i, (n, b) in enumerate(buffers.items()):
        vs(BUFFER_BASE + 16 * i, b.offset, int(np.prod(b.shape)) * b.itemsize)
    for j, (n, _, _) in enumerate(PC.PC_BUFFERS):
        vs(PT + 128 + 16 * j, *pcb[n])
    vs(WB, AT_WB, PC.PC_WB_BYTES)
    T[LAYER // 4:LAYER // 4 + 4] = [np.float32(strength).view(np.uint32), 1280, 1792, np.float32(at_t).view(np.uint32)]      # as canvas_live.h: a gap of 1, over 1
    T[GT // 4:GT // 4 + 3] = [1, 1, np.float32(1).view(np.uint32)]
    T[TEXTURES["corrected"] // 4] = 3


def run(n):
    assert lib.rt_run(ctypes.cast(getattr(lib, "k_" + n), ctypes.c_void_p), QH * QW // 64, 1, 1) == 0
    assert ctypes.c_uint64.in_dll(lib, "g_oob").value == 0, n


Y, X = np.mgrid[0:QH, 0:QW]


def splat(v, z):
    """winner of cells moved by v / 2 (cells): its vector (0 = nobody) and who is there"""
    key, vec = np.zeros((QH, QW), np.float32), np.zeros((QH, QW), np.float32)
    for i in np.argsort(z, axis=None, kind="stable"):
        yy, xx = divmod(i, QW)
        t = int(np.floor(xx + v[yy, xx] / 2))
        for x in (t, t + 1):
            if 0 <= x < QW:
                key[yy, x], vec[yy, x] = 1, v[yy, xx]
    return key == 0, vec


def digits(w):
    return {n: w // 3 ** j % 3 for j, n in enumerate(PC.LAYER_CAND)}


def penalties(A, Bz, va, vb, strength=12.):
    """A, Bz: near depth of the two frames; va, vb: their vectors B -> A along x, in cells. -> {source: penalty 0 .. 2}"""
    pool[:PZ] = 0
    table(strength)
    ha, wa = splat(-va, A)
    hb, wb = splat(vb, Bz)
    cf = np.zeros((QH, QW, 4), np.float32)
    cf[..., 0], cf[..., 2] = np.where(hb, vb, wb) / 2, np.where(ha, -va, wa) / 2
    lib.rt_set_texture(3, cf.ctypes.data, QW, QH, QW, 1)
    c = mem("cellstat", "<f4", QH, QW, 4)
    c[..., 0], c[..., 3] = vb * 4, hb + 2. * ha
    mem("vprev", "<f2", QH, QW, 2)[..., 0] = va * 4
    mem("depth_a", "<f2", QH, QW)[:] = A
    mem("depth_b", "<f2", QH, QW)[:] = Bz
    run("pc_range")
    run("pc_layer")
    return digits(mem("depth_a", "<u2", QH, QW).astype(int))


def scene(*layers):
    """back to front: (depth, vector in cells B -> A, columns in B or None for all) -> A, B, va, vb"""
    r = []
    for k in (1, 0):
        z, v = np.zeros((QH, QW), np.float32), np.zeros((QH, QW), np.float32)
        for d, m, cols in layers:
            on = np.ones(QW, bool) if cols is None else (np.arange(QW) - k * m >= cols[0]) & (np.arange(QW) - k * m < cols[1])
            z[:, on], v[:, on] = d, m
        r += [z, v]
    return r[0], r[2], r[1], r[3]


IN = np.s_[20:250]
allz = lambda p, cols, src: all((p[n][IN][:, cols] == 0).all() for n in src)      # noqa: E731
allo = lambda p, cols, src: all((p[n][IN][:, cols] == 2).all() for n in src)      # noqa: E731
A_, B_ = ("WAB1", "WAB2", "WA1", "A0", "SA", "SAA"), ("WB1", "WB2", "B0", "SB")

# 1: world 30 cells, the figure stands at 200..280, the beam goes from 300.. in A to 200.. in B (100 cells), 60 wide
far, man, beam = .0016, .044, .35
S = scene((far, 30, None), (man, 0, (200, 280)), (beam, 100, (200, 260)))
p = penalties(*S)
at_beam = np.s_[256:304]                                 # the beam in the middle frame: 250..310
check(allz(p, at_beam, ("SA", "SB")) and allo(p, np.s_[264:296], ("A0",)) and allo(p, np.s_[264:300], ("B0",)), "a beam: its own sources stay, what stands behind it is out")
at_man = np.s_[219:244]                                  # the figure, in B behind the beam (from 200); the background's last cell lands at 215
check(allz(p, np.s_[206:244], ("SAA", "A0", "WA1")) and allo(p, at_man, ("B0",)), "the figure behind the beam in B: from A, not the beam from B")
# 2: background 60 cells, the figure at 240..320, a fence that stands in front of what he hides: B 180..212, moving 16
S = scene((far, 60, None), (.02, 16, (176, 212)), (man, 0, (240, 320)))
p = penalties(*S)
hid = np.s_[230:236]                                     # nobody lands in 220..240; both frames show the background right here
check(allo(p, hid, ("SA", "WAB1", "SAA", "WA1")), "hidden in both frames: not the figure from A")
check(allz(p, hid, ("B0",)) and allo(p, hid, ("SB",)), "nor the fence from B, but the farthest sample there is")
# 3: a near thing stands still at 200..240, but the vectors from before A send A's cells 30 to the right: at 243..247 it lands alone, and
# B shows the background where it should be by now
S = scene((far, 20, None), (man, 0, (200, 240)))
turned = lambda v: (S[0], S[1], np.where(S[0] == np.float32(man), v, S[2]).astype(np.float32), S[3])     # noqa: E731
p = penalties(*turned(-60))
check(allz(p, np.s_[243:248], (*A_, *B_)), "A's way was wrong (B shows the background there): nothing is said")
q = penalties(*S)
check(allo(q, np.s_[243:248], ("SB",)) and allz(q, np.s_[243:248], ("SA", "SAA")), "A's way was right: the background it uncovers comes from A, not the figure from B")
# 4: 40 to the left, where B's background lands too
p = penalties(*turned(80))
check(allz(p, np.s_[165:195], (*A_, *B_)), "both land with different depth: nothing is said")
# 5: twigs one cell wide every 7 cells in front of a sky of depth 0, 3 cells of motion; and the edge of the figure
A, Bz, va, vb = scene((0., 3, None))
for k, z in ((3, A), (0, Bz)):
    z[:, [c for c in range(QW) if (c - k) % 7 == 0]] = .02
p = penalties(A, Bz, va, vb)
check(all((q[IN][:, 30:440] == 0).all() for q in p.values()), "twigs in front of the sky: nothing is said")
S = scene((0., 30, None), (man, 0, (200, 280)))
p = penalties(*S)
check(allz(p, np.s_[40:170], (*A_, *B_)) and allz(p, np.s_[204:276], ("SA", "SB", "A0", "B0")) and allz(p, np.s_[199:203], ("SA", "SB")), "a figure before a sky of depth 0: he, his edge and the sky stay")
check(allo(p, np.s_[189:196], ("SA", "WAB1")) and allz(p, np.s_[189:196], ("SB", "B0")) and allo(p, np.s_[284:292], ("SB", "WB1")) and allz(p, np.s_[284:292], ("SA", "A0")),
      "the sky he uncovers: from the frame that shows it, no second figure")
p = penalties(*S, strength=0.)
check(mem("nbr", "<u4", QH, QW, 2).max() == 0 and np.array_equal(mem("depth_a", "<f2", QH, QW), S[0].astype("<f2")), "strength 0: the two passes write nothing")

# 6: pc_l5
rng = np.random.default_rng(4)


def l5(strength, pen):
    pool[:PZ] = 0
    table(strength)
    mem("h1", "<f2", 12 * QH * QW)[:] = rng2.random(12 * QH * QW) * 2
    mem("depth_a", "<u2", QH, QW)[:] = pen
    run("pc_l5")
    return np.concatenate([mem(f"lg{t}", "<f2", QH, QW, 4) for t in range(3)], -1).copy()


none = np.zeros((QH, QW), np.uint16)
some = rng.integers(0, 3 ** 10, (QH, QW)).astype(np.uint16)
some[0, :10], some[0, 10:20] = 3 ** np.arange(10), 3 ** np.arange(1, 11) - 1     # every digit alone, and all below it 2
rng2 = np.random.default_rng(1)
ref = l5(0, none)
rng2 = np.random.default_rng(1)
check(np.array_equal(ref.view(np.uint16), l5(0, some).view(np.uint16)), "pc_l5 with strength 0: the same logits bit for bit, whatever lies in the penalties")
rng2 = np.random.default_rng(1)
got = l5(12, some)
per = {n: q * q * 3. for n, q in digits(some.astype(int)).items()}
want = np.stack([ref[..., c].astype(np.float32) - per[n] for c, n in enumerate(PC.CAND12)], -1)
check(np.abs(got - want).max() < .02 and ref.std() > .1, "pc_l5: every logit minus strength x its own penalty")

order = [steps[i]["name"] for i in B.pc_order(steps)]
later, slot = [], BUFFER_BASE + 16 * names.index("depth_a")
for n in order[order.index("pc_layer") + 1:]:
    if n in PC.EMITTERS:
        ir = IR(buffers, {k: i for i, k in enumerate(names)})
        PC.EMITTERS[n](ir, dict(next(q for q in steps if q["name"] == n), gtable=GT, ptable=PT, pcwb=WB, layer=LAYER, zflags=GT + 160, ztex=GT + 160, fttable=FTT, pens=LAYER + 16, corrt=LAYER + 48))
        later += [n] * bool(re.search(rf"\b{slot}\b", ir.finish()))
check(later == ["pc_l5"], f"after pc_layer A's depth is read by pc_l5 alone, as penalties: {later}")

# 7: the layers of another t. Everything stands at (its columns in B) + (1 - t) x its vector
CH = {n: j for j, ns in enumerate(PC.T_CAND) for n in ns}


def at_t(S, ts, strength=12.):
    """-> per t: {source: 0 .. 255}, the splat vectors (B's, A's: quarter cells, halves)"""
    A, Bz, va, vb = S
    pool[:PZ] = 0
    table(0., strength)
    mem("vprev", "<f2", QH, QW, 2)[..., 0] = va * 4
    mem("depth_a", "<f2", QH, QW)[:] = A
    mem("depth_b", "<f2", QH, QW)[:] = Bz
    vel = np.zeros((4 * QH, 4 * QW, 4), np.float32)
    vel[..., 0] = np.repeat(np.repeat(vb * 4, 4, 0), 4, 1)
    lib.rt_set_texture(4, vel.ctypes.data, 4 * QW, 4 * QH, 4 * QW, 1)
    T[(GT + 32) // 4] = 4
    T[(FTT + 16) // 4:(FTT + 16) // 4 + len(ts)] = [int(t * 65536) for t in ts]
    mem("h1", "<u4", 6 * QH * QW)[:] = 0xffffffff             # what the net left there
    run("pc_t_prep")
    out = []
    for j, t in enumerate(ts):
        T[1023] = j
        for n in ("pc_t_splat", "pc_t_res", "pc_t_lay"):
            run(n)
        pen = mem("h1", "u1", 24 * QH * QW)[PC.T_PEN:].reshape(QH, 2, QW, 4).copy()
        out.append(({n: pen[:, c // 4, :, c % 4].astype(int) for n, c in CH.items()}, mem("corrected_flow", "<f2", QH, QW, 8)[:QH // 2].reshape(-1)[:4 * QH * QW].reshape(QH, QW, 4).copy()))
    T[1023] = 0
    return out


S = scene((far, 30, None), (man, 0, (200, 280)), (beam, 100, (200, 260)))
(p1, v1), (p3, v3) = at_t(S, (.25, .75))
no = lambda p, cols, src: all((p[n][IN][:, cols] == 0).all() for n in src)      # noqa: E731
al = lambda p, cols, src: all((p[n][IN][:, cols] == 255).all() for n in src)    # noqa: E731
check(no(p1, np.s_[280:330], ("SA", "SB")) and (v1[IN][:, 280:330, 0] == 50).all() and no(p3, np.s_[230:280], ("SA", "SB")) and (v3[IN][:, 230:280, 0] == 50).all(),
      "t = 1/4 and 3/4: the beam is where it is then, found by its own splat")
check(al(p3, np.s_[235:275], ("A0",)) and al(p1, np.s_[282:296], ("A0", "B0")), "and what stands behind it is out")
check(no(p3, np.s_[206:220], ("SAA", "A0", "WA1")) and al(p3, np.s_[206:220], ("B0",)), "t = 3/4: the figure beside it from A, not the beam from B")
(q, v), = at_t(S, (.75,))
check(all(np.array_equal(q[n], p3[n]) for n in q) and np.array_equal(v, v3), "what the picture before left in the keys changes nothing")
S = scene((0., 60, None), (man, 0, (200, 280)))              # uncovered at t = 1/4: 185..200
(p, _), = at_t(S, (.25,))
check(al(p, np.s_[190:196], ("SA", "WAB1")) and no(p, np.s_[190:196], ("SB", "B0")), "t = 1/4: the sky he uncovers comes from B, no second figure")
A, Bz, va, vb = scene((0., 3, None))
for k, z in ((3, A), (0, Bz)):
    z[:, [c for c in range(QW) if (c - k) % 7 == 0]] = .02
check(all((q[IN][:, 30:440] == 0).all() for p, _ in at_t((A, Bz, va, vb), (1 / 3, 2 / 3)) for q in p.values()), "twigs in front of the sky at t = 1/3 and 2/3: nothing is said")
at_t(S, (.25,), 0.)
check((mem("h1", "<u4", 6 * QH * QW) == 0xffffffff).all() and not mem("corrected_flow", "<f4", QH, QW, 4).any(), "strength 0 at x3 / x4: the four passes write nothing")

# 8: the gather of tier 1
def middle(S, side):
    """-> (270, 480): x of the vector to A (quarter cells), the weight of A"""
    A, Bz, va, vb = S
    pool[:PZ] = 0
    table(0.)
    for q in TEXTURES.values():
        T[q // 4] = 5
    lib.rt_set_texture(5, grey.ctypes.data, 4 * QW, 4 * QH, 4 * QW, 1)
    T[TEXTURES["corrected"] // 4] = 3
    lib.rt_set_texture(3, grey.ctypes.data, QW, QH, QW, 1)
    mem("depth_a", "<f2", QH, QW)[:] = A
    mem("depth_b", "<f2", QH, QW)[:] = Bz
    vel = np.zeros((4 * QH, 4 * QW, 4), np.float32)
    vel[..., 0] = np.repeat(np.repeat(vb * 4, 4, 0), 4, 1)
    lib.rt_set_texture(4, vel.ctypes.data, 4 * QW, 4 * QH, 4 * QW, 1)
    T[(GT + 32) // 4] = 4
    T[GT // 4 + 1] = 3 if side else 1
    T[(GT + 128) // 4:(GT + 128) // 4 + 4] = [413, 0, 1, 0]
    T[(GT + 160) // 4:(GT + 160) // 4 + 4] = [1, 1, 1, 0]
    for j, n in enumerate(("gmv_key", "gmv_vec", "gmv_mask", "gmv_stats")):
        vs(GT + 64 + 16 * j, *gmv[n])
    for n in ("gmv_clear", "gmv_splat", "gmv_resolve"):
        run(n)
    o, z = gmv["gmv_mask"]
    return mem("corrected_flow", "<f4", QH, QW, 4)[..., 0].copy(), pool[o:o + 4 * QH * QW].view("<f4").reshape(QH, QW).copy()


grey = np.full((4 * QH, 4 * QW, 4), .5, np.float32)
S = scene((far, 20, None), (man, -20, (200, 280)))       # t = 1/2: he at 190..270, only A shows 270..290, B shows him still up to 280
(x0, m0), (x1, m1) = middle(S, False), middle(S, True)
hid = np.s_[30:240, 272:288]
check((x1[hid] == 10).all() and (m1[hid] == 1).all(), "tier 1: what only A shows, 80 px of it, has the background's vector")
check((x0[30:240, 272:278] == -10).all(), "as it was: beside the figure it had the figure's own")
S = scene((far, 60, None), (.02, 16, (176, 212)), (man, 0, (240, 320)))      # nobody lands in 220..240: by the fence's vector A shows the figure from 232 on, B the fence
(x0, m0), (x1, m1) = middle(S, False), middle(S, True)
hid = np.s_[30:240, 233:236]
check((m0[hid] == 1).all() and (m1[hid] == 0).all(), "tier 1: hidden in both frames: from the one that shows the farther thing")

# 9: the switch
src = (ROOT / "classic" / "source" / "canvas_live.h").read_text(encoding="utf-8")
i = src.index("static volatile uint32_t cv_layer_x10")
(OUT / "sw.c").write_text("#include <stdio.h>\n#include <stdint.h>\n#include <string.h>\nstatic const char *F;\n#define fopen(p, m) (F ? (fopen)(F, m) : 0)\nstatic void lg(const char *f, ...) { (void)f; }\n"
                          + src[i:src.index("\n}\n", i) + 3]
                          + "int main(int c, char **v) { for (int k = 0; k < c; k++) { F = k ? v[k] : 0; cv_layer_io(); uint32_t x = cv_layer_x10; "
                          "printf(\"%u %u %u %u\\n\", x & 1023u, x >> 10 & 1023u, x >> 20, cv_layer_t_x10); } return 0; }\n", encoding="utf-8")
_, cc, lli = SM.find_toolchain()
subprocess.run([cc, "--target=x86_64-pc-windows-msvc", "-O1", "-w", "-emit-llvm", "-c", str(OUT / "sw.c"), "-o", str(OUT / "sw.bc")], check=True)
files = []
for k, t in enumerate(("0\n", "6\n", "8 1.5 2\n", "abc", "-3", "12 99 0", "", "12 1 1 0")):
    (OUT / f"sw{k}.txt").write_text(t)
    files.append(str(OUT / f"sw{k}.txt"))
said = [tuple(map(int, q.split())) for q in subprocess.run([lli, "--dlopen=msvcrt.dll", str(OUT / "sw.bc"), *files], capture_output=True, text=True, check=True).stdout.splitlines()]
DEF = (120, 10, 10, 120)
check(said == [DEF, (0, 10, 10, 0), (60, 10, 10, 60), (80, 15, 20, 80), DEF, DEF, DEF, DEF, (120, 10, 10, 0)], f"the file net_layer: none, 0, 6, 8 1.5 2, nonsense, 12 1 1 0: {said}")
print("FAILED" if fails else "all ok", fails)
sys.exit(bool(fails))
