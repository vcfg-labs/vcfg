"""m2q on the console's inputs: A's own vector and depth only on the quarter grid (variant 'vq').

The console has no full-resolution copy of the previous frame's game vectors or depth (pool budget, see
classic/canvas/pcnet.py). What it keeps of frame A:
  vAq (2, 270, 480): A's 33 ms game vector at the cell centres (4x + 2, 4y + 2), the raw FP16 texel (pc_vcopy)
  zAn (270, 480):    A's near depth of the cell (depth_near: max of 4 reverse-Z samples, FP16; the gmv 'depth_a')
Every m2q input that used A's full-resolution vector / depth is redefined on them (everything else is m2q):
  vA(p)  -> vAq of the cell of p (nearest-cell upsample)          used by WA1, a1 and the vA features
  zA(q)  -> zAn of the cell of the pixel nearest to q              used by zAb1, zAb2, zAa1 (and the unused zA channel)
pool4 of the nearest-cell vA is vAq itself, so the quarter features see exactly the stored values.
Code: E:/ngfg/work/pcnet (read only) core.py / model.py; this module only replaces core.candidates."""
import sys
import torch
import torch.nn.functional as F

PCNET = 'E:/ngfg/work/pcnet'
if PCNET not in sys.path:
    sys.path.insert(0, PCNET)
import core as C        # noqa: E402


def up4(a):
    """nearest-cell upsample (..., h, w) -> (..., 4h, 4w)"""
    return a.repeat_interleave(4, -1).repeat_interleave(4, -2)


def quarter_a(t):
    vAq = t['vA'][:, 2::4, 2::4].half().float()          # the stored FP16 texel (vA is FP16-exact on the console)
    zAn = C.near_cells(t['zA'])                           # FP16 near depth of the cell, [0, 1]
    return vAq, zAn


def candidates(t):
    """core.candidates with A's vector / depth from the quarter grid (see the module doc)"""
    x, y = C.grid()
    A, B, vB = t['A'], t['B'], t['vB']
    vAq, zAn = quarter_a(t)
    vA = up4(vAq)
    zB, zA = t['zB'][None], up4(zAn)[None]
    q1x, q1y = x - .5 * vB[0], y - .5 * vB[1]
    v1 = C.fetch(vB, q1x, q1y, 'nearest')
    q2x, q2y = x - .5 * v1[0], y - .5 * v1[1]
    v2 = C.fetch(vB, q2x, q2y, 'nearest')
    b1x, b1y = q1x + v1[0], q1y + v1[1]
    b2x, b2y = q2x + v2[0], q2y + v2[1]
    a1x, a1y = x + .5 * vA[0], y + .5 * vA[1]
    c = torch.cat((C.fetch(B, q1x, q1y), C.fetch(B, q2x, q2y), C.fetch(A, b1x, b1y), C.fetch(A, b2x, b2y),
                   C.fetch(A, a1x, a1y), A, B), 0)
    zs = torch.cat((zB, zA, C.fetch(zB, q1x, q1y, 'nearest'), C.fetch(zB, q2x, q2y, 'nearest'),
                    C.fetch(zA, b1x, b1y, 'nearest'), C.fetch(zA, b2x, b2y, 'nearest'),
                    C.fetch(zA, a1x, a1y, 'nearest')), 0)
    return c, C.lz(zs), vA


def q8(x):
    return (x.clamp(0, 1) * 255 + .5).floor() / 255


class rint_nearest:
    """context: core.fetch 'nearest' = round half to even of the clamped pixel coordinate (the shaders' rule) instead
    of grid_sample's normalise / unnormalise round trip (which can flip exact .5 ties)"""
    def __enter__(self):
        self.orig = C.fetch

        def fetch(img, X, Y, mode='bilinear'):
            if mode != 'nearest':
                return self.orig(img, X, Y, mode)
            h, w = img.shape[-2:]
            return img[:, torch.round(Y.clamp(0, h - 1)).long(), torch.round(X.clamp(0, w - 1)).long()]
        C.fetch = fetch
        return self

    def __exit__(self, *a):
        C.fetch = self.orig


def all_inputs(t):
    """the net's inputs as evaluate.py feeds m2q (8-bit candidates / holes, float f), vq definitions:
    c (36, H, W), f (11, H, W), holes (3, H, W) in the m2q (nofull) layout. A's splat (SAA, hole A) uses A's cell
    vectors in FP16 as the console stores them (the training cache2 had them in FP32: < 1e-3 relative)"""
    c, z, vA = candidates(t)
    sc, holes = C.splat_cands(dict(t, vA=t['vA'].half().float()), full=False)
    c, sc, holes = q8(c), q8(sc), q8(holes)
    # nofull: SA1 / SB1 = SA / SB, hole flags (q, q, a); splat_cands(full=False) already duplicates them
    cc = torch.cat((c, sc), 0)
    f = torch.cat((t['vB'], vA, z), 0)
    return cc, f, holes
