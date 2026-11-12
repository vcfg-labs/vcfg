#!/usr/bin/env python3
"""C2PORT-A host verification (< 1 min on Pi, OMP_NUM_THREADS=2, no torch).

1. Pure NumPy C2 forward pass vs all 6 golden dumps in c2ref/dumps/*.npz (scene3, scene12 of CUSA05571 + synth,
   cold step0 + warm step1), plus packed weight checks (c2_r1.fp16 == 4,827,520 B, pc_wb_c2 == 8,448 B).
2. Host shader emulation (tools/canvas_equiv) of c2.py + pcnet.py on 3 64x64 crops (CUSA05571 scene3, CUSA05571
   scene12, synth) across cold + warm and bilinear + bicubic: max |gpu - numpy| <= 1e-3 (fp16), g_oob == 0.
3. Bitwise identity of vq2zf pc_l1..pc_l5 (CV_PC_WB s_buffer_load vs e82ce57 ISA literals) + binary identity of all
   untouched shaders and zero pool / flex / pc-lite memory growth vs e82ce57.
4. Host C runtime test of canvas_live.h + main.c (gating on /data/bb_probe/c2_nonvec, external c2_r1.fp16 streaming,
   cold/warm/cut transitions, zread suppression, mvmode handoff, bilinear/bicubic runtime flag, lite/720p/ring/netpool).
"""
import os

os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")

import ctypes
import importlib
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
CANVAS_DIR = ROOT / "classic" / "canvas"


def find_nonvec_dir() -> pathlib.Path:
    env = os.environ.get("VCFG_NONVEC_DIR")
    if env:
        p = pathlib.Path(env)
        if (p / "c2ref").is_dir():
            return p
    cand = ROOT.parent.parent / "vcfg-pipeline" / "runtime" / "research" / "np11" / "speed" / "nonvec"
    if (cand / "c2ref").is_dir():
        return cand
    cand2 = ROOT / "build" / "nonvec"
    if (cand2 / "c2ref").is_dir():
        return cand2
    raise FileNotFoundError("c2ref directory not found (set VCFG_NONVEC_DIR)")


def host_cc() -> str:
    for c in ("clang-22", "clang", "cc", "gcc"):
        p = shutil.which(c)
        if p:
            return p
    raise RuntimeError("no host C compiler found")


# --------------------------------------------------------------------------- 1. Pure NumPy C2 reference
def q8(x: np.ndarray) -> np.ndarray:
    return np.floor(np.clip(x, 0.0, 1.0) * 255.0 + 0.5).astype(np.float32) * np.float32(1.0 / 255.0)


def grid_nearest_border(img: np.ndarray, sx: np.ndarray, sy: np.ndarray) -> np.ndarray:
    """img (C, H, W), sx/sy (OH, OW) in pixel-centre coords -> (C, OH, OW), ties to even like rint."""
    _, h, w = img.shape
    ix = np.clip(np.rint(np.clip(sx, 0.0, float(w - 1))).astype(np.int32), 0, w - 1)
    iy = np.clip(np.rint(np.clip(sy, 0.0, float(h - 1))).astype(np.int32), 0, h - 1)
    return img[:, iy, ix]


def grid_bilinear_border(img: np.ndarray, sx: np.ndarray, sy: np.ndarray) -> np.ndarray:
    """img (C, H, W), sx/sy (OH, OW) in pixel-centre coords -> (C, OH, OW), border clamp."""
    _, h, w = img.shape
    cx = np.clip(sx.astype(np.float32), 0.0, float(w - 1))
    cy = np.clip(sy.astype(np.float32), 0.0, float(h - 1))
    fx_fl = np.floor(cx)
    fy_fl = np.floor(cy)
    tx = (cx - fx_fl)[None]
    ty = (cy - fy_fl)[None]
    x0 = np.clip(fx_fl.astype(np.int32), 0, w - 1)
    y0 = np.clip(fy_fl.astype(np.int32), 0, h - 1)
    x1 = np.clip(x0 + 1, 0, w - 1)
    y1 = np.clip(y0 + 1, 0, h - 1)
    v00, v01 = img[:, y0, x0], img[:, y0, x1]
    v10, v11 = img[:, y1, x0], img[:, y1, x1]
    top = v00 + (v01 - v00) * tx
    bot = v10 + (v11 - v10) * tx
    return top + (bot - top) * ty


def keys75_weights(t: np.ndarray):
    t = t.astype(np.float32)
    t2 = t * t
    w0 = ((-0.75 * t + 1.5) * t - 0.75) * t
    w1 = (1.25 * t - 2.25) * t2 + 1.0
    w2 = ((-1.25 * t + 1.5) * t + 0.75) * t
    w3 = (0.75 * t - 0.75) * t2
    return (w0, w1, w2, w3)


def grid_bicubic_border(img: np.ndarray, sx: np.ndarray, sy: np.ndarray) -> np.ndarray:
    """torch F.grid_sample(..., mode='bicubic', padding_mode='border', align_corners=False), Keys a = -0.75."""
    c, h, w = img.shape
    sx = sx.astype(np.float32)
    sy = sy.astype(np.float32)
    fx_fl = np.floor(sx)
    fy_fl = np.floor(sy)
    ix = fx_fl.astype(np.int32)
    iy = fy_fl.astype(np.int32)
    wx = keys75_weights(sx - fx_fl)
    wy = keys75_weights(sy - fy_fl)
    out = np.zeros((c, *sx.shape), dtype=np.float32)
    for dy in range(4):
        yy = np.clip(iy + (dy - 1), 0, h - 1)
        wyd = wy[dy][None]
        row = np.zeros_like(out)
        for dx in range(4):
            xx = np.clip(ix + (dx - 1), 0, w - 1)
            row += wx[dx][None] * img[:, yy, xx]
        out += wyd * row
    return out


def up_bilinear(x: np.ndarray, H: int, W: int) -> np.ndarray:
    _, h, w = x.shape
    sy = (np.arange(H, dtype=np.float32) + 0.5) * np.float32(h / H) - 0.5
    sx = (np.arange(W, dtype=np.float32) + 0.5) * np.float32(w / W) - 0.5
    yy, xx = np.meshgrid(sy, sx, indexing="ij")
    return grid_bilinear_border(x, xx, yy)


def box_avg_trunc(x: np.ndarray, k: int) -> np.ndarray:
    """F.avg_pool2d(x, k, stride=1, padding=k//2, count_include_pad=False) on (C, H, W)."""
    c, h, w = x.shape
    r = k // 2
    out = np.zeros_like(x, dtype=np.float32)
    cnt = np.zeros((1, h, w), dtype=np.float32)
    for dy in range(-r, r + 1):
        y0 = max(0, -dy)
        y1 = min(h, h - dy)
        for dx in range(-r, r + 1):
            x0 = max(0, -dx)
            x1 = min(w, w - dx)
            out[:, y0:y1, x0:x1] += x[:, y0 + dy:y1 + dy, x0 + dx:x1 + dx]
            cnt[:, y0:y1, x0:x1] += 1.0
    return out / cnt


def avg_pool3_zero(x: np.ndarray) -> np.ndarray:
    """F.avg_pool2d(x, 3, stride=1, padding=1, count_include_pad=True) -> divisor 9."""
    p = np.pad(x.astype(np.float32), ((0, 0), (1, 1), (1, 1)))
    _, h, w = x.shape
    s = np.zeros((x.shape[0], h, w), dtype=np.float32)
    for dy in range(3):
        for dx in range(3):
            s += p[:, dy:dy + h, dx:dx + w]
    return s / np.float32(9.0)


def c2_tprior_np(a4: np.ndarray, b4: np.ndarray, q: np.ndarray, qf_prev, ratio: float = 0.8):
    if qf_prev is None:
        return q.astype(np.float32), None, None, None, None
    _, qh, qw = q.shape
    yy, xx = np.meshgrid(np.arange(qh, dtype=np.float32), np.arange(qw, dtype=np.float32), indexing="ij")
    mvx = qf_prev[2] - qf_prev[0]
    mvy = qf_prev[3] - qf_prev[1]
    qt = grid_nearest_border(qf_prev, xx - mvx, yy - mvy)
    ah = a4.astype(np.float16).astype(np.float32)
    bh = b4.astype(np.float16).astype(np.float32)

    def pcost(f):
        wa = grid_bilinear_border(ah, xx + f[0], yy + f[1])
        wb = grid_bilinear_border(bh, xx + f[2], yy + f[3])
        pix = np.abs(wa - wb).mean(0, keepdims=True)
        return box_avg_trunc(pix, 5)[0]

    c0 = pcost(q)
    ct = pcost(qt)
    better = (ct < np.float32(ratio) * c0).astype(np.float32)[None]
    pick = (avg_pool3_zero(better)[0] > 0.5)
    qf = np.where(pick[None], qt, q).astype(np.float32)
    return qf, qt, c0, ct, pick.astype(np.uint8)


def c2_anchor_later_np(f: np.ndarray) -> np.ndarray:
    _, qh, qw = f.shape
    cy, cx = np.meshgrid(np.arange(qh, dtype=np.float32), np.arange(qw, dtype=np.float32), indexing="ij")
    mx, my = cx.copy(), cy.copy()
    for _ in range(3):
        s = grid_bilinear_border(f[2:4], mx, my)
        mx = cx - s[0]
        my = cy - s[1]
    s = grid_bilinear_border(f, mx, my)
    return np.float32(4.0) * (s[0:2] - s[2:4])


def c2_splat_flow_np(vq: np.ndarray):
    """Flat-depth (zq = 8191) quarter forward splat + ring 1..4 umin hole fill (core._splat)."""
    _, qh, qw = vq.shape
    qn = qh * qw
    ok = (np.abs(vq[0]) < 1024.0) & (np.abs(vq[1]) < 1024.0)
    dx = np.where(ok, vq[0] * np.float32(0.25), np.float32(0.0))
    dy = np.where(ok, vq[1] * np.float32(0.25), np.float32(0.0))
    cy, cx = np.meshgrid(np.arange(qh, dtype=np.float32), np.arange(qw, dtype=np.float32), indexing="ij")
    fx = np.floor(cx + 0.5 * dx).astype(np.int32)
    fy = np.floor(cy + 0.5 * dy).astype(np.int32)
    keys = np.zeros(qn, dtype=np.uint32)
    src_ids = np.arange(qn, dtype=np.uint32) | np.uint32(8192 << 18)
    fx_f, fy_f = fx.ravel(), fy.ravel()
    for oy in (0, 1):
        for ox in (0, 1):
            tx = fx_f + ox
            ty = fy_f + oy
            m = (tx >= 0) & (tx < qw) & (ty >= 0) & (ty < qh)
            dst = ty[m] * qw + tx[m]
            np.maximum.at(keys, dst, src_ids[m])
    k2d = keys.reshape(qh, qw)
    hole = (k2d == 0)
    if hole.any():
        best = np.full((qh, qw), 0xFFFFFFFF, dtype=np.uint32)
        for r in range(1, 5):
            for sy in (-r, 0, r):
                for sx in (-r, 0, r):
                    if sx == 0 and sy == 0:
                        continue
                    yy = np.arange(qh)[:, None] + sy
                    xx = np.arange(qw)[None, :] + sx
                    ins = (yy >= 0) & (yy < qh) & (xx >= 0) & (xx < qw)
                    yc = np.clip(yy, 0, qh - 1)
                    xc = np.clip(xx, 0, qw - 1)
                    nk = k2d[yc, xc]
                    cand = np.where(ins & (nk != 0), nk, np.uint32(0xFFFFFFFF))
                    best = np.minimum(best, cand)
        self_idx = np.arange(qn, dtype=np.uint32).reshape(qh, qw)
        fill = np.where(best != np.uint32(0xFFFFFFFF), best, self_idx)
        wkey = np.where(hole, fill, k2d)
    else:
        wkey = k2d
    src = np.minimum(wkey & np.uint32((1 << 18) - 1), np.uint32(qn - 1))
    flow = np.stack([0.5 * dx.ravel()[src], 0.5 * dy.ravel()[src]], axis=0).astype(np.float32)
    return flow, hole.astype(np.float32), src


def nbr_dis_np(vq: np.ndarray) -> np.ndarray:
    p = np.pad(vq, ((0, 0), (1, 1), (1, 1)), mode="edge")
    _, qh, qw = vq.shape
    mx = np.zeros((qh, qw), dtype=np.float32)
    for dy in range(3):
        for dx in range(3):
            if dy == 1 and dx == 1:
                continue
            nb = p[:, dy:dy + qh, dx:dx + qw]
            d = np.hypot(vq[0] - nb[0], vq[1] - nb[1])
            mx = np.maximum(mx, d)
    return mx


def n7_core_np(feat: np.ndarray, wt: dict) -> np.ndarray:
    x = feat.astype(np.float64)

    def conv1x1(inp, w, b):
        return np.einsum("oc,chw->ohw", w[:, :, 0, 0], inp) + b[:, None, None]

    def dw(inp, name, dil=1):
        w, b = wt[name + ".dw.weight"], wt[name + ".dw.bias"]
        p = np.pad(inp, ((0, 0), (dil, dil), (dil, dil)))
        _, hh, ww = inp.shape
        o = np.zeros_like(inp)
        for ky in range(3):
            for kx in range(3):
                o += w[:, 0, ky, kx][:, None, None] * p[:, ky * dil:ky * dil + hh, kx * dil:kx * dil + ww]
        o += b[:, None, None]
        return np.maximum(conv1x1(o, wt[name + ".pw.weight"], wt[name + ".pw.bias"]), 0.0)

    h = np.maximum(conv1x1(x, wt["l0.weight"], wt["l0.bias"]), 0.0)
    h = dw(h, "l1")
    c, hh, ww = h.shape
    h2, w2 = -(-hh // 2), -(-ww // 2)
    pad = np.zeros((c, 2 * h2, 2 * w2))
    cnt = np.zeros((1, 2 * h2, 2 * w2))
    pad[:, :hh, :ww] = h
    cnt[:, :hh, :ww] = 1.0
    e = pad.reshape(c, h2, 2, w2, 2).sum((2, 4)) / cnt.reshape(1, h2, 2, w2, 2).sum((2, 4))
    e = dw(e, "d1")
    e = e + dw(e, "d2", 2)
    e = e + dw(e, "d3", 4)
    u = up_bilinear(conv1x1(e, wt["up.weight"], wt["up.bias"]).astype(np.float32), hh, ww).astype(np.float64)
    h = dw(np.maximum(h + u, 0.0), "l5")
    return conv1x1(h, wt["head.weight"], wt["head.bias"]).astype(np.float32)


def c2_forward_np(A_u8: np.ndarray, B_u8: np.ndarray, a4: np.ndarray, b4: np.ndarray,
                  q: np.ndarray, qf_prev, wt: dict):
    """Complete pure-NumPy C2 forward from (A_u8, B_u8, a4, b4, q, qf_prev)."""
    H, W = A_u8.shape[:2]
    QH, QW = q.shape[1:]
    A = A_u8.transpose(2, 0, 1).astype(np.float32) / 255.0
    B = B_u8.transpose(2, 0, 1).astype(np.float32) / 255.0

    qf, qt, c0, ct, tp_pick = c2_tprior_np(a4, b4, q, qf_prev)
    vB_q = c2_anchor_later_np(qf)
    vA_q = vB_q.copy() if qf_prev is None else c2_anchor_later_np(qf_prev)
    vA_h = vA_q.astype(np.float16).astype(np.float32)

    fb_q, hb_q, _ = c2_splat_flow_np(vB_q)
    fa_q, ha_q, _ = c2_splat_flow_np(-vA_h)
    cf_q = np.concatenate([fb_q, fa_q], axis=0)
    cf = up_bilinear(cf_q, H, W)
    holes = q8(up_bilinear(np.stack([hb_q, hb_q, ha_q], axis=0), H, W))

    py, px = np.meshgrid(np.arange(H, dtype=np.float32), np.arange(W, dtype=np.float32), indexing="ij")
    vB_full = np.repeat(np.repeat(vB_q, 4, axis=1), 4, axis=2)
    q1x, q1y = px - 0.5 * vB_full[0], py - 0.5 * vB_full[1]
    v1 = grid_nearest_border(vB_full, q1x, q1y)
    q2x, q2y = px - 0.5 * v1[0], py - 0.5 * v1[1]
    v2 = grid_nearest_border(vB_full, q2x, q2y)
    va = up_bilinear(vA_h, H, W)

    coords = [
        ("b", q1x, q1y),
        ("b", q2x, q2y),
        ("a", q1x + v1[0], q1y + v1[1]),
        ("a", q2x + v2[0], q2y + v2[1]),
        ("a", px + 0.5 * va[0], py + 0.5 * va[1]),
        ("a", px + 4.0 * cf[0], py + 4.0 * cf[1]),
        ("b", px - 4.0 * cf[0], py - 4.0 * cf[1]),
        ("a", px - 4.0 * cf[2], py - 4.0 * cf[3]),
    ]
    slots = (0, 1, 2, 3, 4, 7, 8, 11)
    cb_u, cc_u = {}, {}
    for slot, (tn, sx, sy) in zip(slots, coords):
        src = A if tn == "a" else B
        cb_u[slot] = q8(grid_bilinear_border(src, sx, sy))
        cc_u[slot] = q8(grid_bicubic_border(src, sx, sy))
    for d in (cb_u, cc_u):
        d[5], d[6] = A, B
        d[9], d[10] = d[7], d[8]
    cands_bil = [cb_u[k] for k in range(12)]
    cands_bic = [cc_u[k] for k in range(12)]

    cb_mask = (((np.arange(H)[:, None] + np.arange(W)[None, :]) & 1) == 0).astype(np.float32)

    def pool4cb(arr):
        p = arr * cb_mask[None]
        return p.reshape(arr.shape[0], QH, 4, QW, 4).mean((2, 4)) * np.float32(2.0)

    def dif(i, j):
        d = np.abs(cands_bil[i] - cands_bil[j]).mean(0, keepdims=True)
        return np.float32(4.0) * pool4cb(d)[0]

    feat = np.zeros((45, QH, QW), dtype=np.float32)
    feat[0:3] = pool4cb(cands_bil[0]) - np.float32(0.5)
    for k_idx in range(1, 12):
        feat[2 + k_idx] = dif(k_idx, 0)
    for idx_p, (i, j) in enumerate(((1, 3), (4, 2), (5, 6), (7, 8), (9, 10), (11, 8))):
        feat[14 + idx_p] = dif(i, j)
    feat[20:23] = pool4cb(holes)
    feat[23:25] = np.clip(vB_q * np.float32(1.0 / 32.0), -4.0, 4.0)
    feat[25:27] = np.clip(vA_h * np.float32(1.0 / 32.0), -4.0, 4.0)
    feat[27] = np.clip(np.hypot(vB_q[0] - vA_h[0], vB_q[1] - vA_h[1]) * np.float32(1.0 / 16.0), 0.0, 4.0)
    feat[28] = np.clip(nbr_dis_np(vB_q) * np.float32(1.0 / 8.0), 0.0, 4.0)
    feat[29] = np.clip(nbr_dis_np(vA_h) * np.float32(1.0 / 8.0), 0.0, 4.0)
    # feat[30:45] = 0.0 identically for flat depth Z0 = 0.5

    logits_q = n7_core_np(feat, wt)
    L = up_bilinear(logits_q, H, W).astype(np.float64)
    L -= L.max(0, keepdims=True)
    w = np.exp(L)
    w = (w / w.sum(0, keepdims=True)).astype(np.float32)
    out_bil = np.clip(sum(w[k] * cands_bil[k] for k in range(12)), 0.0, 1.0).astype(np.float32)
    out_bic = np.clip(sum(w[k] * cands_bic[k] for k in range(12)), 0.0, 1.0).astype(np.float32)
    return dict(
        qf=qf, tp_carry=qt, tp_cost0=c0, tp_costt=ct, tp_pick=tp_pick,
        vB_q=vB_q, vA_q=vA_q, holes=holes, cands_bil=cands_bil, cands_bic=cands_bic,
        feat=feat, logits_q=logits_q, w=w, out_bil=out_bil, final=out_bic,
    )


def part1_numpy_vs_c2ref(nonvec_dir: pathlib.Path) -> dict:
    t0 = time.monotonic()
    c2ref = nonvec_dir / "c2ref"
    wt = {k.replace("__", "."): v.astype(np.float64) for k, v in np.load(c2ref / "c2_n7.npz").items()}
    assert sum(v.size for v in wt.values()) == 2656

    # Verify external packed R1 weights (c2_r1.fp16) and embedded N7 constant buffer (pc_wb_c2)
    r1_fp16 = nonvec_dir / "c2_r1.fp16"
    assert r1_fp16.is_file() and r1_fp16.stat().st_size == 4827520, r1_fp16
    r1_npz = np.load(c2ref / "c2_r1.npz")
    assert sum(r1_npz[k].size for k in r1_npz.files) == 1220680

    sys.path.insert(0, str(CANVAS_DIR))
    import c2 as C2_MOD
    wb_c2 = C2_MOD.pack_c2_wb()
    assert wb_c2.nbytes == 8448
    sh_txt = (SRC / "canvas_shaders.h").read_text(encoding="utf-8")
    m = re.search(r"static const uint32_t pc_wb_c2\[\] = \{(.*?)\};", sh_txt, re.S)
    assert m is not None
    committed_wb = np.array([int(x, 16) for x in re.findall(r"0x[0-9a-fA-F]+", m.group(1))], dtype=np.uint32)
    assert np.array_equal(wb_c2, committed_wb), "pc_wb_c2 != committed canvas_shaders.h"

    worst = {}
    for scene in ("scene3", "scene12", "synth"):
        qf_prev = None
        for step in (0, 1):
            d = np.load(c2ref / "dumps" / f"{scene}_step{step}.npz")
            assert np.all(d["feat"][30:45] == 0.0), f"{scene}_step{step}: non-zero depth features"
            out = c2_forward_np(d["A_u8"], d["B_u8"], d["a4"], d["b4"], d["q"], qf_prev, wt)
            if step == 1:
                assert int((out["tp_pick"] != d["tp_pick"]).sum()) == 0, f"{scene}_step1 tp_pick mismatch"
                for k in ("tp_carry", "tp_cost0", "tp_costt"):
                    err = float(np.abs(out[k] - d[k]).max())
                    assert err <= 1e-5, (scene, step, k, err)
            # 1a. Exact N7 + bicubic blend from dumped feat & cand_bic (matches c2ref/ref_check.py)
            lg_from_dump = n7_core_np(d["feat"], wt)
            assert float(np.abs(lg_from_dump - d["logits_q"]).max()) <= 1e-5
            L_dump = up_bilinear(lg_from_dump, d["A_u8"].shape[0], d["A_u8"].shape[1]).astype(np.float64)
            L_dump -= L_dump.max(0, keepdims=True)
            w_dump = np.exp(L_dump); w_dump /= w_dump.sum(0, keepdims=True)
            s_bic = {k: d["cand_bic"][3 * j:3 * j + 3] for j, k in enumerate((0, 1, 2, 3, 4, 7, 8, 11))}
            s_bic[5], s_bic[6] = d["A_u8"].transpose(2, 0, 1), d["B_u8"].transpose(2, 0, 1)
            s_bic[9], s_bic[10] = s_bic[7], s_bic[8]
            fin_dump = np.clip(sum(w_dump[k] * (s_bic[k].astype(np.float64) / 255.0) for k in range(12)), 0.0, 1.0)
            assert float(np.abs(fin_dump - d["final"]).max()) <= 1e-5
            assert int(np.abs(np.floor(fin_dump * 255.0 + 0.5) - d["final_u8"]).max()) <= 1

            # 1b. End-to-end NumPy C2 forward from (A_u8, B_u8, a4, b4, q) (q8 .5 ties from CUDA grid_sample <= 1 LSB)
            for k, lim in (("qf", 1e-5), ("vB_q", 1e-4), ("vA_q", 1e-4), ("holes", 1e-5),
                           ("feat", 1e-3), ("logits_q", 3e-2), ("w", 3e-3), ("final", 3e-3)):
                ref_arr = d[k].astype(np.float32) / 255.0 if k == "holes" else d[k].astype(np.float32)
                err = float(np.abs(out[k] - ref_arr).max())
                worst[k] = max(worst.get(k, 0.0), err)
                assert err <= lim, (scene, step, k, err)
            assert float(np.abs(out["final"] - d["final"]).mean()) <= 1e-5
            qf_prev = out["qf"]
    dt = time.monotonic() - t0
    print(f"[1/4] PASS ({dt:.2f}s): pure NumPy C2 vs 6 c2ref dumps: "
          f"max|qf|={worst['qf']:.2e} max|feat|={worst['feat']:.2e} "
          f"max|logits|={worst['logits_q']:.2e} max|final|={worst['final']:.2e}; R1=4827520B, N7=8448B")
    return wt


# --------------------------------------------------------------------------- 2. Host shader emulation on 3 64x64 crops
def emit_crop_shaders(ir_dir: pathlib.Path):
    """Emit C2 + shared pc_l1..pc_l5 kernels for 64x64 (QW=16, QH=16, EW=8, EH=8) with console table offsets."""
    for mod in ("c2", "pcnet", "gmv", "depth", "emit", "graph"):
        sys.modules.pop(mod, None)
    import graph as GR
    GR.FULL_W, GR.FULL_H = 64, 64
    GR.W, GR.H = 16, 16
    import emit as EM
    EM.FULL_W, EM.FULL_H = 64, 64
    EM.QW, EM.QH = 16, 16
    EM.QN = 256
    import pcnet as PC
    PC.FW, PC.FH = 64, 64
    PC.TGX = PC.FW // PC.TW
    PC.EW, PC.EH = 8, 8
    PC.EN = 64
    PC.TENSORS = {
        "h0": ([("h0a", 0, 4), ("h0b", 4, 8)], 256),
        "h1": ([("h1", 0, 12)], 256),
        "e0": ([("e0", 0, 12)], 64),
        "e1": ([("e1", 0, 16)], 64),
        "e2": ([("e2", 0, 16)], 64),
        "u": ([("u", 0, 12)], 64),
    }
    import c2 as C2
    C2.FW, C2.FH = 64, 64

    plan_txt = (SRC / "canvas_plan.h").read_text(encoding="utf-8")
    defs = {k: int(v) for k, v in re.findall(r"#define (CV_\w+) (\d+)u", plan_txt)}

    class Buf:
        def __init__(self, offset, size, itemsize=4):
            self.offset, self.size, self.itemsize = offset, size, itemsize

    buffers = {
        "corrected_flow": Buf(defs["CV_CORRECTED_FLOW_OFFSET"], 256 * 16, 4),
        "reset_flag": Buf(defs["CV_RESET_OFFSET"], 12, 4),
    }
    idx = {"corrected_flow": 0, "reset_flag": 1}
    step_meta = {}
    ir_dir.mkdir(parents=True, exist_ok=True)
    order_names = [
        "c2_tp_cost", "c2_tp_pick", "c2_anchor", "c2_splat", "c2_resolve", "c2_feat",
        "pc_l1", "pc_pool", "pc_d1", "pc_d2", "pc_d3", "pc_l5a", "pc_l5",
        "c2_vb", "c2_cf", "c2_out",
    ]
    for name in order_names:
        ir = EM.IR(buffers, idx)
        step = dict(
            name=name, kind=name,
            gtable=defs["CV_GTABLE"], ptable=defs["CV_PTABLE"],
            pcwb=defs["CV_PC_WB"], ctable=defs["CV_CTABLE"],
            ztex=defs["CV_ZTEX"], zflags=defs["CV_ZFLAGS"], gwide=defs["CV_GWIDE"],
        )
        fn = getattr(C2, name) if name.startswith("c2_") else getattr(PC, name)
        fn(ir, step)
        ll_txt = ir.finish()
        (ir_dir / f"{name}.ll").write_text(ll_txt, encoding="utf-8")
        has_bar = any(c in ll_txt.split("define")[1] for c in ("@llvm.amdgcn.s.barrier()", "@llvm.amdgcn.ds.swizzle("))
        step_meta[name] = (ir.gx, ir.gy, int(has_bar))

    wb_c2 = C2.pack_c2_wb()
    wb_vq = PC.pack_pc_wb()
    # Restore default modules so later imports see 1920x1080
    for mod in ("c2", "pcnet", "gmv", "depth", "emit", "graph"):
        sys.modules.pop(mod, None)
    return order_names, step_meta, defs, wb_c2, wb_vq


def part2_shader_equiv_crops(nonvec_dir: pathlib.Path, wt: dict, tmpdir: pathlib.Path) -> None:
    t0 = time.monotonic()
    sys.path.insert(0, str(ROOT / "tools" / "canvas_equiv"))
    import cpuir
    from equiv import linker

    ir_dir = tmpdir / "c2_crop_ir"
    order_names, step_meta, defs, wb_c2, _ = emit_crop_shaders(ir_dir)
    dll = cpuir.build_dll(ir_dir, order_names, tmpdir / "c2_crop_dll", linker(tmpdir))
    lib = ctypes.CDLL(str(dll))
    if cpuir.WIN:
        k32 = ctypes.windll.kernel32
        lib.rt_fiber_api(*[ctypes.cast(getattr(k32, n), ctypes.c_void_p) for n in
                           ("ConvertThreadToFiber", "ConvertFiberToThread", "CreateFiber", "SwitchToFiber", "DeleteFiber")])
    lib.rt_run.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int]
    lib.rt_set_texture.argtypes = [ctypes.c_uint32, ctypes.c_void_p] + [ctypes.c_uint32] * 4
    kerns = {n: ctypes.cast(getattr(lib, "k_" + n), ctypes.c_void_p).value for n in order_names}

    pool_bytes = defs["CV_POOL_BYTES"]
    pool = np.zeros(pool_bytes + 64, dtype=np.uint8)
    ctypes.c_void_p.in_dll(lib, "g_pool").value = pool.ctypes.data
    ctypes.c_uint64.in_dll(lib, "g_pool_bytes").value = pool_bytes
    table = np.ctypeslib.as_array((ctypes.c_uint32 * 1024).in_dll(lib, "g_table"))
    oob = ctypes.c_uint64.in_dll(lib, "g_oob")

    plan_txt = (SRC / "canvas_plan.h").read_text(encoding="utf-8")
    pc_buf_c2 = [(int(a), int(b)) for a, b in re.findall(r"\{ (\d+)u, (\d+)u \}",
                 plan_txt.split("cv_pc_buf_c2[][2] = {")[1].split("};")[0])]
    c2_vbuf = [(int(a), int(b)) for a, b in re.findall(r"\{ (\d+)u, (\d+)u \}",
               plan_txt.split("cv_c2_vbuf[][2] = {")[1].split("};")[0])]

    def vsharp(at, off, sz):
        table[at // 4:at // 4 + 4] = [off, 0, sz, 0x27FAC]

    wb_off = defs["CV_WEIGHT_OFFSET"] + defs["CV_PC_WB_C2_OFFSET"]
    pool[wb_off:wb_off + wb_c2.nbytes] = wb_c2.view(np.uint8)

    # Crops selected to cover real CUSA05571 motion + tprior pick=1 cells + synthetic occlusion holes
    crops = [
        ("scene3", 96, 56),    # CUSA05571 crop 1 (64x64, quarter 16x16 at (24, 14))
        ("scene12", 64, 64),   # CUSA05571 crop 2 (64x64, quarter 16x16 at (16, 16))
        ("synth", 128, 64),    # synth moving block crop (quarter 16x16 at (32, 16))
    ]
    TID = dict(a=1, b=2, mid=3, corrected=4, a4=5, b4=6, lg0=7, lg1=8, lg2=9)
    TEX_OFF = dict(a=0, b=32, mid=64, a4=256, b4=288, corrected=384)

    max_bil, max_bic, max_lg, max_qf = 0.0, 0.0, 0.0, 0.0
    c2ref = nonvec_dir / "c2ref" / "dumps"

    for bic_flag in (0, 4):
        for scene, x0, y0 in crops:
            pool[:defs["CV_WEIGHT_OFFSET"]] = 0
            pool[defs["CV_DEPTH_A_OFFSET"]:] = 0
            qx0, qy0 = x0 // 4, y0 // 4
            qf_prev_np = None

            for step in (0, 1):
                d = np.load(c2ref / f"{scene}_step{step}.npz")
                A_crop = np.ascontiguousarray(d["A_u8"][y0:y0 + 64, x0:x0 + 64])
                B_crop = np.ascontiguousarray(d["B_u8"][y0:y0 + 64, x0:x0 + 64])
                a4_crop = np.ascontiguousarray(d["a4"][:, qy0:qy0 + 16, qx0:qx0 + 16])
                b4_crop = np.ascontiguousarray(d["b4"][:, qy0:qy0 + 16, qx0:qx0 + 16])
                q_crop = np.ascontiguousarray(d["q"][:, qy0:qy0 + 16, qx0:qx0 + 16])

                ref = c2_forward_np(A_crop, B_crop, a4_crop, b4_crop, q_crop, qf_prev_np, wt)
                qf_prev_np = ref["qf"]

                # Pack textures for rt.c (kind 0 = RGBA16 UNORM, kind 1 = RGBA32F, kind 2 = RGBA16F)
                ta = np.zeros((64, 64, 4), dtype=np.uint16)
                ta[:, :, :3] = A_crop.astype(np.uint16) * 257
                ta[:, :, 3] = 65535
                tb = np.zeros((64, 64, 4), dtype=np.uint16)
                tb[:, :, :3] = B_crop.astype(np.uint16) * 257
                tb[:, :, 3] = 65535
                tmid = np.zeros((64, 64, 4), dtype=np.float32)
                ta4 = np.zeros((16, 16, 4), dtype=np.float16)
                tb4 = np.zeros((16, 16, 4), dtype=np.float16)
                ta4[:, :, :3] = a4_crop.transpose(1, 2, 0).astype(np.float16); ta4[:, :, 3] = 1.0
                tb4[:, :, :3] = b4_crop.transpose(1, 2, 0).astype(np.float16); tb4[:, :, 3] = 1.0

                # Seed initial canvas flow q into corrected_flow (RGBA32F, 16x16) as lk_mix does
                cf_off = defs["CV_CORRECTED_FLOW_OFFSET"]
                cf_buf = pool[cf_off:cf_off + 256 * 16].view(np.float32).reshape(16, 16, 4)
                cf_buf[:] = q_crop.transpose(1, 2, 0)
                pool[defs["CV_RESET_OFFSET"]:defs["CV_RESET_OFFSET"] + 12] = 0

                table[:] = 0
                vsharp(480 + 0, cf_off, 256 * 16)
                vsharp(480 + 16, defs["CV_RESET_OFFSET"], 12)
                for n, ofs in TEX_OFF.items():
                    table[ofs // 4] = TID[n]
                gt, pt, ct = defs["CV_GTABLE"], defs["CV_PTABLE"], defs["CV_CTABLE"]
                table[gt // 4:gt // 4 + 4] = [0, 0, 0, 0]
                table[(gt + 128) // 4:(gt + 128) // 4 + 4] = [8, 0, 0, 0]
                table[pt // 4:pt // 4 + 4] = [1 if step == 0 else 0, bic_flag, 0, 0]
                for j in range(3):
                    table[(pt + 32 * (j + 1)) // 4] = TID[f"lg{j}"]
                    lib.rt_set_texture(TID[f"lg{j}"], pool.ctypes.data + pc_buf_c2[10 + j][0], 16, 16, 16, 2)
                for j, (bo, bsz) in enumerate(pc_buf_c2):
                    vsharp(pt + 128 + 16 * j, bo, bsz)
                vsharp(defs["CV_PC_WB"], wb_off, defs["CV_PC_WB_BYTES"])
                for j, (bo, bsz) in enumerate(c2_vbuf):
                    vsharp(ct + 16 * j, bo, bsz)

                lib.rt_set_texture(TID["a"], ta.ctypes.data, 64, 64, 64, 0)
                lib.rt_set_texture(TID["b"], tb.ctypes.data, 64, 64, 64, 0)
                lib.rt_set_texture(TID["mid"], tmid.ctypes.data, 64, 64, 64, 1)
                lib.rt_set_texture(TID["corrected"], pool.ctypes.data + cf_off, 16, 16, 16, 1)
                lib.rt_set_texture(TID["a4"], ta4.ctypes.data, 16, 16, 16, 2)
                lib.rt_set_texture(TID["b4"], tb4.ctypes.data, 16, 16, 16, 2)

                for name in order_names:
                    gx, gy, bar = step_meta[name]
                    before = oob.value
                    rc = lib.rt_run(kerns[name], gx, gy, bar)
                    assert rc == 0 and oob.value == before, (scene, step, bic_flag, name, rc, oob.value - before)
                    if name == "c2_tp_pick":
                        gpu_qf = cf_buf.transpose(2, 0, 1).copy()
                        max_qf = max(max_qf, float(np.abs(gpu_qf - ref["qf"]).max()))

                # Check 12 quarter logits written by pc_l5 (stored scaled by log2(e) for exp2 softmax)
                log2e = np.float32(1.4426950408889634)
                lg_gpu = np.zeros((12, 16, 16), dtype=np.float32)
                for j in range(3):
                    lo = pc_buf_c2[10 + j][0]
                    lg_gpu[4 * j:4 * j + 4] = (
                        pool[lo:lo + 256 * 8].view(np.float16).reshape(16, 16, 4).transpose(2, 0, 1).astype(np.float32)
                    ) / log2e
                max_lg = max(max_lg, float(np.abs(lg_gpu - ref["logits_q"]).max()))

                # Compare float RGBA32F output mid (and UNORM8 rounding) against NumPy reference
                gpu_f = tmid[:, :, :3].transpose(2, 0, 1).copy()
                ref_f = ref["final"] if bic_flag else ref["out_bil"]
                err_f = float(np.abs(gpu_f - ref_f).max())
                err_u8 = float(np.abs(q8(gpu_f) - q8(ref_f)).max())
                if bic_flag:
                    max_bic = max(max_bic, err_f)
                else:
                    max_bil = max(max_bil, err_f)
                assert err_f <= 1e-3, (scene, step, bic_flag, "float mid err", err_f)
                assert err_u8 <= (1.0 / 255.0 + 1e-6), (scene, step, bic_flag, "u8 mid err", err_u8)

    assert max_qf <= 1e-4 and max_lg <= 2e-2, (max_qf, max_lg)
    dt = time.monotonic() - t0
    print(f"[2/4] PASS ({dt:.2f}s): canvas_equiv on 3 64x64 crops (cold+warm, bil+bic, g_oob=0): "
          f"max|qf|={max_qf:.2e} max|mid_bil|={max_bil:.2e} max|mid_bic|={max_bic:.2e} (<= 1e-3)")


# --------------------------------------------------------------------------- 3. vq2zf bitwise identity vs e82ce57
def part3_vq2zf_bitwise(tmpdir: pathlib.Path) -> None:
    t0 = time.monotonic()
    wb_passes = ["pc_l1", "pc_pool", "pc_d1", "pc_d2", "pc_d3", "pc_l5a", "pc_l5"]
    repo = os.environ.get("VCFG_GIT_DIR", str(ROOT))

    def git_show(rel: str) -> str:
        return subprocess.run(
            ["git", "-C", repo, "show", f"e82ce57:{rel}"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        ).stdout

    def sh_arrays(txt: str) -> dict:
        return {m.group(1): m.group(2) for m in re.finditer(r"static const uint32_t cv_(\w+)\[\] = \{(.*?)\};", txt, re.S)}

    sh_old = sh_arrays(git_show("classic/source/canvas_shaders.h"))
    sh_new = sh_arrays((SRC / "canvas_shaders.h").read_text(encoding="utf-8"))
    for name, body in sh_old.items():
        if name not in wb_passes:
            assert sh_new.get(name) == body, f"untouched shader cv_{name} changed vs e82ce57"
    defs_old = dict(re.findall(r"#define (CV_\w+) (\S+)", git_show("classic/source/canvas_plan.h")))
    defs_new = dict(re.findall(r"#define (CV_\w+) (\S+)", (SRC / "canvas_plan.h").read_text(encoding="utf-8")))
    for k in ("CV_POOL_BYTES", "CV_WEIGHT_OFFSET", "CV_WEIGHT_BYTES", "CV_HISTORY_OFFSET",
              "CV_CODE_OFFSET", "CV_DEPTH_A_OFFSET", "CV_DEPTH_B_OFFSET", "CV_PCL_SCRATCH_BYTES"):
        assert defs_old[k] == defs_new[k], (k, defs_old[k], defs_new[k])
    r64 = lambda v: (int(v.rstrip("u")) + 0xFFFF) & ~0xFFFF  # noqa: E731
    assert r64(defs_old["CV_CODE_ALL_BYTES"]) == r64(defs_new["CV_CODE_ALL_BYTES"])
    assert (int(defs_old["CV_CODE_ALL_BYTES"].rstrip("u")) + int(defs_old["CV_CODE_HY_BYTES"].rstrip("u")) + 0xFFFF) & ~0xFFFF == (
           (int(defs_new["CV_CODE_ALL_BYTES"].rstrip("u")) + int(defs_new["CV_CODE_HY_BYTES"].rstrip("u")) + 0xFFFF) & ~0xFFFF)

    sys.path.insert(0, str(ROOT / "tools" / "canvas_equiv"))
    import cpuir
    from equiv import linker

    old_pc_src = git_show("classic/canvas/pcnet.py")

    old_pkg = tmpdir / "old_canvas"
    old_pkg.mkdir(parents=True, exist_ok=True)
    for f_name in ("graph.py", "emit.py", "depth.py", "gmv.py", "pcnet_weights.json"):
        shutil.copy2(CANVAS_DIR / f_name, old_pkg / f_name)
    (old_pkg / "pcnet.py").write_text(old_pc_src, encoding="utf-8")

    def build_wb_side(pkg_dir: pathlib.Path, tag: str, has_pcwb: bool):
        for mod in ("pcnet", "gmv", "depth", "emit", "graph"):
            sys.modules.pop(mod, None)
        sys.path.insert(0, str(pkg_dir))
        try:
            import graph as GR
            GR.FULL_W, GR.FULL_H = 64, 64
            GR.W, GR.H = 16, 16
            import emit as EM
            EM.FULL_W, EM.FULL_H = 64, 64
            EM.QW, EM.QH = 16, 16
            EM.QN = 256
            import pcnet as PC
            PC.FW, PC.FH = 64, 64
            PC.TGX = PC.FW // PC.TW
            PC.EW, PC.EH = 8, 8
            PC.EN = 64
            PC.TENSORS = {
                "h0": ([("h0a", 0, 4), ("h0b", 4, 8)], 256),
                "h1": ([("h1", 0, 12)], 256),
                "e0": ([("e0", 0, 12)], 64),
                "e1": ([("e1", 0, 16)], 64),
                "e2": ([("e2", 0, 16)], 64),
                "u": ([("u", 0, 12)], 64),
            }

            class Buf:
                def __init__(self, offset, size, itemsize=4):
                    self.offset, self.size, self.itemsize = offset, size, itemsize

            buffers = {"reset_flag": Buf(0, 12)}
            idx = {"reset_flag": 0}
            ir_d = tmpdir / f"ir_{tag}"
            ir_d.mkdir(parents=True, exist_ok=True)
            meta = {}
            for name in wb_passes:
                ir = EM.IR(buffers, idx)
                step = dict(name=name, kind=name, gtable=2752, ptable=2912, ztex=2720, zflags=2688, gwide=2896)
                if has_pcwb:
                    step["pcwb"] = 3264
                getattr(PC, name)(ir, step)
                (ir_d / f"{name}.ll").write_text(ir.finish(), encoding="utf-8")
                meta[name] = (ir.gx, ir.gy)
            wb_arr = PC.pack_pc_wb() if has_pcwb else None
        finally:
            sys.path.remove(str(pkg_dir))
            for mod in ("pcnet", "gmv", "depth", "emit", "graph"):
                sys.modules.pop(mod, None)
        dll = cpuir.build_dll(ir_d, wb_passes, tmpdir / f"dll_{tag}", linker(tmpdir))
        return dll, meta, wb_arr

    dll_old, meta_old, _ = build_wb_side(old_pkg, "old", False)
    dll_new, meta_new, wb_vq = build_wb_side(CANVAS_DIR, "new", True)
    assert meta_old == meta_new

    rng = np.random.default_rng(0xC207A)
    h0a_init = rng.standard_normal(256 * 4).astype(np.float16)
    h0b_init = rng.standard_normal(256 * 8).astype(np.float16)
    h0a_init[:8] = np.array([0.0, -0.0, 0.5, -0.5, 4.0, -4.0, 1e-3, -1e-3], dtype=np.float16)

    def run_side(dll_path, wb_arr):
        lib = ctypes.CDLL(str(dll_path))
        lib.rt_run.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int]
        lib.rt_set_texture.argtypes = [ctypes.c_uint32, ctypes.c_void_p] + [ctypes.c_uint32] * 4
        pool = np.zeros(1024 * 1024, dtype=np.uint8)
        ctypes.c_void_p.in_dll(lib, "g_pool").value = pool.ctypes.data
        ctypes.c_uint64.in_dll(lib, "g_pool_bytes").value = pool.nbytes
        table = np.ctypeslib.as_array((ctypes.c_uint32 * 1024).in_dll(lib, "g_table"))
        oob = ctypes.c_uint64.in_dll(lib, "g_oob")
        table[480 // 4:480 // 4 + 4] = [0, 0, 12, 0x27FAC]
        offs = []
        cur = 4096
        sizes = [256 * 4, 256 * 16, 256 * 8, 256 * 8, 256 * 16, 256 * 24,
                 64 * 24, 64 * 32, 64 * 32, 64 * 24, 256 * 8, 256 * 8, 256 * 8, 64]
        for j, sz in enumerate(sizes):
            offs.append((cur, sz))
            table[(2912 + 128 + 16 * j) // 4:(2912 + 128 + 16 * j) // 4 + 4] = [cur, 0, sz, 0x27FAC]
            cur += (sz + 255) & ~255
        if wb_arr is not None:
            pool[cur:cur + wb_arr.nbytes] = wb_arr.view(np.uint8)
            table[3264 // 4:3264 // 4 + 4] = [cur, 0, wb_arr.nbytes, 0x27FAC]
        for j in range(3):
            table[(2912 + 32 * (j + 1)) // 4] = 7 + j
            lib.rt_set_texture(7 + j, pool.ctypes.data + offs[10 + j][0], 16, 16, 16, 2)
        pool[offs[3][0]:offs[3][0] + offs[3][1]] = h0a_init.view(np.uint8)
        pool[offs[4][0]:offs[4][0] + offs[4][1]] = h0b_init.view(np.uint8)
        out_map = {
            "pc_l1": (5, 12, 256),
            "pc_pool": (6, 12, 64),
            "pc_d1": (7, 16, 64),
            "pc_d2": (8, 16, 64),
            "pc_d3": (9, 12, 64),
            "pc_l5a": (5, 12, 256),
        }
        snaps = {}
        for name in wb_passes:
            gx, gy = meta_new[name]
            kptr = ctypes.cast(getattr(lib, "k_" + name), ctypes.c_void_p).value
            assert lib.rt_run(kptr, gx, gy, 0) == 0 and oob.value == 0, name
            if name == "pc_l5":
                snaps[name] = np.concatenate([pool[offs[10 + j][0]:offs[10 + j][0] + offs[10 + j][1]].view(np.uint16)
                                              for j in range(3)])
            else:
                bi, ch, nn = out_map[name]
                raw_u16 = pool[offs[bi][0]:offs[bi][0] + offs[bi][1]].view(np.uint16).copy()
                if wb_arr is not None:
                    raw_u16 = raw_u16.reshape(ch // 4, nn, 4).transpose(0, 2, 1).reshape(ch, nn)
                else:
                    raw_u16 = raw_u16.reshape(ch, nn)
                snaps[name] = raw_u16
        return snaps

    s_old = run_side(dll_old, None)
    s_new = run_side(dll_new, wb_vq)
    for name in wb_passes:
        assert np.array_equal(s_old[name], s_new[name]), f"{name}: bit mismatch vs e82ce57"
    dt = time.monotonic() - t0
    print(f"[3/4] PASS ({dt:.2f}s): vq2zf bitwise identity vs e82ce57 (0 bit diffs across {len(wb_passes)} WB passes, "
          f"all other shaders & pool sizes identical)")


# --------------------------------------------------------------------------- 4. Host C runtime & budget test
C_HARNESS = r"""
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static char c2_flag_path[512];
static char c2_r1_path[512];
static char c2_bic_path[512];
#define CV_C2_FILE c2_flag_path
#define CV_C2_R1_FILE c2_r1_path
#define CV_C2_BIC_FILE c2_bic_path

static uint32_t r1_open_count = 0;
static FILE *counting_fopen(const char *path, const char *mode) {
    if (strcmp(path, c2_r1_path) == 0) r1_open_count++;
    return fopen(path, mode);
}
#define fopen counting_fopen

#include "canvas_plan.h"
#define GPU_SZ 0x20000u
#define SLOT0 0x1000u
#define SLOT_SZ 0x1000u
#define GNM_T6_ALT_TILE_MODE_NEO (1u << 24)

static uint32_t g_t_dfmt = 10u;
static int g_t_is_neo, g_t6_bit_override = -1, g_is_neo, g_mem_hibernating;
static int g_canvas_mode = 1, fail_wait = 0;
static uint32_t g_hud_packed = 0x00007f1au;
static uint32_t g_bw = 1920, g_bh = 1080, g_gpu_sz = GPU_SZ;
static size_t g_pre_size = 0xa00000u, g_pre_work_sz = CV_POOL_BYTES;
static _Alignas(256) uint8_t work[CV_POOL_BYTES], gpu[GPU_SZ], ctl[0x20000];
static uint8_t *g_gpu = gpu, *g_work = work;
static void *g_pre_work = work;
static uint64_t simulated_us = 1000000ull;

static void lg(const char *msg, ...) { (void)msg; }
static uint64_t sceKernelGetProcessTime(void) { return simulated_us += 500u; }
static uint64_t sceKernelGetDirectMemorySize(void) { return 0x10000000u; }
static void sceKernelUsleep(unsigned n) { simulated_us += n; }
static void *alloc_dm_range(long a, long b, size_t n, size_t align, int type, long *phys) {
    (void)a; (void)b; (void)align; (void)type; *phys = 1;
    return n == sizeof(ctl) ? ctl : NULL;
}
static void free_dm_block(void **p, long *a, size_t *b, const char *tag) {
    (void)tag; *p = NULL; *a = 0; *b = 0;
}

static int zfg_mode = 0, mvfg_mode = 0;
static int gv_zfg_on(void) { return zfg_mode; }
static int gv_zfg_target(uint32_t t[8], uint64_t *a, uint32_t *bytes, int *rev, uint32_t *gen) {
    if (!zfg_mode) return 0;
    for (unsigned i = 0; i < 8; i++) t[i] = 0x5a000000u + i;
    *a = 0x8a2710000ull; *bytes = 2048u * 1152u * 4u; *rev = 1; *gen = 2;
    return 1;
}
static void gv_zfg_invalid(void) {}
static void gv_zfg_good(void) {}
static int gv_mvfg_on(void) { return mvfg_mode; }
static int gv_mvfg_target(uint32_t t[8], uint64_t *a, uint32_t *bytes, uint32_t *gen, float *scale) {
    if (!mvfg_mode) return 0;
    for (unsigned i = 0; i < 8; i++) t[i] = 0x6b000000u + i;
    *a = 0x8c2610000ull; *bytes = 1920u * 1088u * 4u; *gen = 4; *scale = 1.f;
    return 1;
}
static void gv_mvfg_invalid(void) { mvfg_mode = 0; }
static void gv_mvfg_good(void) {}
static int gv_mvfg_seeded(void) { return 0; }

static int g_ngame = 2, g_runtime_2buf = 0, g_mbase = 15, g_dm_no_flex = 0;
static char g_title_id[16] = "CUSA05571";
static uint32_t g_flip_ring_hist[8], g_flip_ring_cnt = 0;
static uint64_t g_buf[16];
static size_t cv_pool_need(void);
static int32_t insert_wait_flip_done(uint32_t *p, unsigned n, int32_t handle, uint32_t idx) {
    if (fail_wait || n != 7 || handle != 1 || idx != 15) return -1;
    p[0] = PKT3(0x10, 6, 0);
    for (unsigned i = 1; i < 7; i++) p[i] = 0;
    return 0;
}
"""

C_MAIN = r"""
#include "canvas_live.h"
static _Alignas(256) uint8_t flex_buf[CV_LITE_FLEX_BYTES];
#define CHECK(x) do { if (!(x)) { printf("C2 runtime check failed at line %d: %s\n", __LINE__, #x); return 1; } } while (0)

static size_t cv_pool_need(void) {
    return g_cv_lite == 1 ? CV_LITE_POOL_HIST : g_cv_lite == 2 ? CV_LITE_POOL_RING :
           g_cv_lite == 3 ? CV_PCL_POOL_HY : g_cv_lite == 4 ? CV_PCL_POOL_RING : CV_POOL_BYTES;
}

static void reset_c2_test(void) {
    cv_initialized_pool = NULL;
    cv_pending_seq = 0;
    cv_label = NULL;
    cv_c2_state = 0;
    cv_c2_r1_ok = 0;
    cv_c2_bic_init = 0;
    cv_c2_bic = 0;
    cv_c2_pend = cv_c2_prev = cv_c2_warm = cv_c2_used = cv_c2_cold_n = 0;
    cv_c2_logged = cv_c2_bic_logged = 2u;
    cv_need_cold = 1;
}

static void finish_gpu(uint32_t seq, float reset) {
    volatile uint64_t *t = (volatile uint64_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES + CV_STAMPS);
    for (unsigned i = 0; i <= CV_COUNT; i++) t[i] = 1000u + 100u * i;
    t[CV_COUNT + 1u] = t[cv_pend_wait] + 10u;
    *(float *)(g_work + CV_O(RESET)) = reset;
    *cv_label = seq;
}

static uint32_t count_dispatches(const uint32_t *d, uint32_t n, uint64_t *last_before_retain, uint32_t k_target) {
    uint32_t off = 0, k = 0;
    while (off < n - 64u) {
        uint32_t hdr = d[off], op = (hdr >> 8) & 255u;
        if (op == 0x76u && d[off + 1] == 0x20Cu) {
            if (k == k_target && last_before_retain)
                *last_before_retain = ((uint64_t)d[off + 3] << 40) | ((uint64_t)d[off + 2] << 8);
            k++;
        }
        off += ((hdr >> 16) & 0x3fffu) + 2u;
    }
    return k;
}

static void write_text(const char *p, const char *s) {
    FILE *f = fopen(p, "wb");
    if (f) { fwrite(s, 1, strlen(s), f); fclose(f); }
}

int main(int argc, char **argv) {
    CHECK(argc == 4);
    snprintf(c2_flag_path, sizeof(c2_flag_path), "%s", argv[1]);
    snprintf(c2_r1_path, sizeof(c2_r1_path), "%s", argv[2]);
    snprintf(c2_bic_path, sizeof(c2_bic_path), "%s", argv[3]);

    CHECK(CV_POOL_BYTES == 24838144u && CV_LITE_FLEX_BYTES == 5177344u && CV_TABLE_BYTES <= 4096u);
    CHECK(CV_C2 == 1u && CV_C2_COUNT == 100u && CV_C2_WAIT == 98u && cv_c2_order[CV_C2_COUNT - 1u] == CV_RETAIN_PASS);

    uint32_t tail[64] = { PKT3(0x10, 63, 0) }, *dcb = NULL;
    uint64_t b = 0x123400000ull, mid = 0x125000000ull, code_a = 0;
    uint32_t seq = 1;

    /* 1. No flag file: c2_r1.fp16 is never opened, base 89-pass order runs, zread works as before */
    remove(c2_flag_path); remove(c2_bic_path);
    zfg_mode = 1; r1_open_count = 0;
    reset_c2_test();
    uint32_t n = canvas_build(&dcb, b, mid, 1920, 8, seq % 4u, seq, 33333, 1, 1, 15, tail);
    CHECK(n > 0 && r1_open_count == 0 && cv_pend_order == NULL && cv_pend_count == CV_BASE_COUNT);
    CHECK(count_dispatches(dcb, n, NULL, 0) == CV_BASE_COUNT && cv_zpend_read == 1u);
    CHECK(memcmp(work + CV_WEIGHT_OFFSET, cv_weights, 64) == 0);
    finish_gpu(seq++, 0.f);

    /* 2. Flag lists another title (CUSA99999): still off, r1_open_count == 0 */
    write_text(c2_flag_path, "CUSA99999\n");
    reset_c2_test();
    n = canvas_build(&dcb, b, mid, 1920, 8, seq % 4u, seq, 33333, 1, 1, 15, tail);
    CHECK(n > 0 && r1_open_count == 0 && cv_pend_order == NULL);
    finish_gpu(seq++, 0.f);

    /* 3. Flag lists CUSA05571, but R1 file is truncated: graceful fallback to base canvas */
    write_text(c2_flag_path, "CUSA05571\n");
    write_text(c2_r1_path, "short");
    r1_open_count = 0;
    reset_c2_test();
    n = canvas_build(&dcb, b, mid, 1920, 8, seq % 4u, seq, 33333, 1, 1, 15, tail);
    CHECK(n > 0 && r1_open_count == 1u && !canvas_c2_active() && cv_pend_order == NULL);
    CHECK(memcmp(work + CV_WEIGHT_OFFSET, cv_weights, 64) == 0);
    finish_gpu(seq++, 0.f);

    /* 4. Valid 4,827,520-byte R1 file + CUSA05571 flag: C2 activates (bilinear default, cold -> warm -> cut -> cold) */
    {
        FILE *rf = fopen(c2_r1_path, "wb");
        CHECK(rf != NULL);
        uint8_t pat[4096];
        for (size_t i = 0; i < sizeof(pat); i++) pat[i] = (uint8_t)((i * 37u + 0x5Au) & 0xFFu);
        size_t rem = CV_WEIGHT_BYTES;
        while (rem > 0) {
            size_t wr = rem > sizeof(pat) ? sizeof(pat) : rem;
            CHECK(fwrite(pat, 1, wr, rf) == wr);
            rem -= wr;
        }
        fclose(rf);
    }
    r1_open_count = 0;
    reset_c2_test();
    /* Poison qfp_by at CV_DEPTH_A_OFFSET with NaNs: C2 must suppress zread/canvas_depth_plausible */
    memset(work + CV_DEPTH_A_OFFSET, 0xFF, 4096);
    n = canvas_build(&dcb, b, mid, 1920, 8, seq % 4u, seq, 33333, 1, 1, 15, tail);
    uint32_t *t = (uint32_t *)(ctl + (seq % 4u) * CV_SLOT_BYTES);
    uint32_t *pf = t + CV_PTABLE / 4u;
    CHECK(n > 0 && r1_open_count == 1u && canvas_c2_active());
    CHECK(work[CV_WEIGHT_OFFSET] == 0x5Au);
    CHECK(memcmp(work + CV_WEIGHT_OFFSET + CV_PC_WB_C2_OFFSET, pc_wb_c2, CV_PC_WB_BYTES) == 0);
    CHECK(memcmp(work + CV_WEIGHT_OFFSET + CV_PC_WB_VQ_OFFSET, pc_wb_vq, CV_PC_WB_BYTES) == 0);
    CHECK(cv_pend_order == cv_c2_order && cv_pend_count == CV_C2_COUNT && cv_pend_wait == CV_C2_WAIT);
    CHECK(count_dispatches(dcb, n, &code_a, CV_C2_WAIT) == CV_C2_COUNT);
    CHECK(code_a == (uint64_t)(uintptr_t)g_work + CV_CODE_OFFSET + cv_pass[cv_c2_order[CV_C2_WAIT]].offset);
    CHECK(pf[0] == 1u && (pf[1] & 4u) == 0u);  /* cold = 1, bilinear = 0 */
    CHECK(cv_zpend_read == 0u && t[CV_ZFLAGS / 4u] == 0u && cv_mvg_zread == 1u);
    finish_gpu(seq++, 0.f);

    /* Next consecutive frame: warm (pf[0] == 0) */
    n = canvas_build(&dcb, b, mid, 1920, 8, seq % 4u, seq, 33333, 1, 1, 15, tail);
    t = (uint32_t *)(ctl + (seq % 4u) * CV_SLOT_BYTES);
    pf = t + CV_PTABLE / 4u;
    CHECK(n > 0 && cv_pend_order == cv_c2_order && pf[0] == 0u && (pf[1] & 4u) == 0u);
    /* Simulate scene cut on GPU (reason = 3.0f) -> next frame must be cold (pf[0] == 1) */
    finish_gpu(seq++, 3.f);

    n = canvas_build(&dcb, b, mid, 1920, 8, seq % 4u, seq, 33333, 1, 1, 15, tail);
    t = (uint32_t *)(ctl + (seq % 4u) * CV_SLOT_BYTES);
    pf = t + CV_PTABLE / 4u;
    CHECK(n > 0 && pf[0] == 1u);
    finish_gpu(seq++, 0.f);

    /* Toggle bicubic live via c2_bic file + canvas_flags_io */
    write_text(c2_bic_path, "1\n");
    simulated_us += 3000000ull;
    canvas_flags_io();
    n = canvas_build(&dcb, b, mid, 1920, 8, seq % 4u, seq, 33333, 1, 1, 15, tail);
    t = (uint32_t *)(ctl + (seq % 4u) * CV_SLOT_BYTES);
    pf = t + CV_PTABLE / 4u;
    CHECK(n > 0 && pf[0] == 0u && (pf[1] & 4u) == 4u);
    finish_gpu(seq++, 0.f);

    /* Game vectors appear (mvfg_mode = 1): preempts C2 with mv order, then returns cleanly to cold C2 */
    mvfg_mode = 1;
    n = canvas_build(&dcb, b, mid, 1920, 8, seq % 4u, seq, 33333, 1, 1, 15, tail);
    CHECK(n > 0 && cv_pend_order == cv_mv_order && !cv_c2_pend && !cv_c2_warm);
    finish_gpu(seq++, 0.f);

    mvfg_mode = 0;
    n = canvas_build(&dcb, b, mid, 1920, 8, seq % 4u, seq, 33333, 1, 1, 15, tail);
    t = (uint32_t *)(ctl + (seq % 4u) * CV_SLOT_BYTES);
    pf = t + CV_PTABLE / 4u;
    CHECK(n > 0 && cv_pend_order == cv_c2_order && pf[0] == 1u && t[60] == 1u);
    finish_gpu(seq++, 0.f);

    /* Lite 1 + 720p: c2_out_720 dispatched, qfp_by bound at lite DirectMemory depth tail, weights in flex */
    write_text(c2_flag_path, "1 bic\n");
    remove(c2_bic_path);
    g_cv_lite = 1; g_cv_720 = 1; g_cv_flex = flex_buf;
    g_pre_work_sz = CV_LITE_POOL_HIST;
    reset_c2_test();
    n = canvas_build(&dcb, b, mid, 1920, 8, seq % 4u, seq, 33333, 1, 1, 15, tail);
    t = (uint32_t *)(ctl + (seq % 4u) * CV_SLOT_BYTES);
    pf = t + CV_PTABLE / 4u;
    CHECK(n > 0 && (pf[1] & 4u) == 4u);
    CHECK(count_dispatches(dcb, n, &code_a, CV_C2_WAIT) == CV_C2_COUNT);
    CHECK(code_a == cv_addr(CV_CODE_OFFSET) + cv_pass720[3].offset);
    uint64_t qfp_by_va = (uint64_t)t[CV_CTABLE / 4u + 2u * 4u] | ((uint64_t)(t[CV_CTABLE / 4u + 2u * 4u + 1u] & 0xFFFFu) << 32);
    CHECK(qfp_by_va == cv_addr(CV_DEPTH_A_OFFSET));
    finish_gpu(seq++, 0.f);

    /* Lite 2 ring: drops retain_b (99 dispatches) */
    g_cv_lite = 2; g_cv_720 = 0; g_pre_work_sz = CV_LITE_POOL_RING;
    g_ngame = 3;
    for (unsigned r = 0; r < 8u; r++) { g_buf[r % 3u] = 0x140000000ull + r * 0x1000000ull; g_flip_ring_hist[r] = r % 3u; }
    g_flip_ring_cnt = 8u;
    cv_initialized_pool = NULL;
    n = canvas_build(&dcb, g_buf[1], mid, 1920, 8, seq % 4u, seq, 33333, 1, 1, 15, tail);
    CHECK(n > 0 && cv_pend_count == CV_C2_COUNT - 1u && count_dispatches(dcb, n, NULL, 0) == CV_C2_COUNT - 1u);
    finish_gpu(seq++, 0.f);

    canvas_close();
    return 0;
}
"""


def part4_runtime_and_budgets(tmpdir: pathlib.Path) -> None:
    t0 = time.monotonic()
    # Verify VGPR <= 64, SGPR <= 96, scratch == 0 across all passes via rsrc1/rsrc2 in canvas_plan.h
    plan_txt = (SRC / "canvas_plan.h").read_text(encoding="utf-8")
    pass_re = r'\{ "(\w+)", cv_\w+, (\d+)u, (0x[0-9a-f]+)u, (0x[0-9a-f]+)u,'
    entries = re.findall(pass_re, plan_txt)
    assert len(entries) == 127, len(entries)
    for name, nbytes, r1_s, r2_s in entries:
        r1, r2 = int(r1_s, 16), int(r2_s, 16)
        vgpr_gran = r1 & 0x3F
        sgpr_gran = (r1 >> 6) & 0xF
        scratch_en = (r2 >> 5) & 1
        assert vgpr_gran <= 15, (name, vgpr_gran)   # (64 - 1) // 4 == 15
        assert sgpr_gran <= 12, (name, sgpr_gran)   # <= 96 + spare granule
        assert scratch_en == 0, (name, r2_s)

    main_txt = (SRC / "main.c").read_text(encoding="utf-8")
    desc_txt = (SRC / "fg8_table.h").read_text(encoding="utf-8")

    def macro(mname: str) -> str:
        lines = main_txt.splitlines()
        i = next(i for i, ln in enumerate(lines) if ln.startswith("#define " + mname + "("))
        out = [lines[i]]
        while out[-1].endswith("\\"):
            i += 1
            out.append(lines[i])
        return "\n".join(out) + "\n"

    c_code = (
        macro("PKT3")
        + C_HARNESS
        + desc_txt[desc_txt.index("static inline void make_t_ex"):desc_txt.index("static inline void fill_pcopy8_table")]
        + macro("PASS_BARRIER")
        + macro("SET_PASS")
        + C_MAIN
    )
    c_src = tmpdir / "test_c2_rt.c"
    c_bin = tmpdir / "test_c2_rt"
    c_src.write_text(c_code, encoding="utf-8")
    cc = host_cc()
    subprocess.run([cc, "-O1", "-Wall", "-Wextra", "-Wno-unused-function", "-I", str(SRC), str(c_src), "-o", str(c_bin)], check=True)
    subprocess.run([str(c_bin), str(tmpdir / "c2_nonvec"), str(tmpdir / "c2_r1.fp16"), str(tmpdir / "c2_bic")], check=True)
    dt = time.monotonic() - t0
    print(f"[4/4] PASS ({dt:.2f}s): canvas_live.h host runtime + all 127 shader resource/pool/code budgets verified")


def main() -> None:
    t_start = time.monotonic()
    nonvec_dir = find_nonvec_dir()
    with tempfile.TemporaryDirectory() as td:
        tmpdir = pathlib.Path(td)
        wt = part1_numpy_vs_c2ref(nonvec_dir)
        part2_shader_equiv_crops(nonvec_dir, wt, tmpdir)
        part3_vq2zf_bitwise(tmpdir)
        part4_runtime_and_budgets(tmpdir)
    total = time.monotonic() - t_start
    assert total < 60.0, f"test_c2port exceeded 60s budget: {total:.2f}s"
    print(f"test_c2port: ALL PASSED in {total:.2f}s (< 60s)")


if __name__ == "__main__":
    main()
