#!/usr/bin/env python3
"""HUD hold bench: a host model of the planned slow HUD mask, run on recorded frame pairs. Prints numbers only.

Input folder: one subfolder per pair (any name, e.g. pair_0001/), each with

  a.rgba       W x H RGBA8 raw, row-major, frame A (the earlier frame)
  b.rgba       W x H RGBA8 raw, frame B
  cam.bin      (W/4) x (H/4) texels x 2 float16 little-endian (x, y), row-major: the console cam buffer as xcam8 writes
               it (classic/shaders/xcam8.ll:71-72 and 152-157, CV_CAM_BYTES 480x270x4 in classic/source/canvas_live.h:71).
               Per texel of the B grid: the position in A minus the position in B, in 1920x1080 DISPLAY pixels, y down
               (A(p + v) = B(p) for a static world point). NaN = no vector. For W != 1920 the bench scales by W / 1920.
  depth_a.bin  (W/4) x (H/4) float16, depth of A as the canvas keeps it (classic/canvas/depth.py:3-6: the nearest of
  depth_b.bin  four samples, bigger = nearer in both Z conventions; 480x270x2 bytes, canvas_plan.h:32-35)
  meta.json    {"frame_a": int, "frame_b": int, "w": 1920, "h": 1080,
                optional "fps": 60, optional "text_rect": [x0, y0, x1, y1] (x1/y1 exclusive, W x H px) or a list of such
                rects marking known text / HUD areas}

W and H must be multiples of 32 / 4 (texel grid W/4 x H/4, cells of 8x8 texels: 60x34 cells at 1080p, the last row
partial). Pairs are sorted by frame_a; frame_a != previous frame_b counts as a gap and resets the mask (like a cut).

Model (per pair; units: colour 0..1, luma = .299 .587 .114 as emit.py:227):
  per pixel   stand = mean_rgb |A - B| < --eps-stand; fit = mean_rgb |warp_cam(A) - B| < --eps-fit (bilinear, vector of
              the pixel's texel, out of frame or NaN = unknown)
  per texel   contrast = min(std_A, std_B) > --contrast, std of luma over the 3x3 texels of the 4x4 box means (hud_anchor,
              emit.py:851-858) or over the 16 pixels of the texel (--contrast-src full)
              standing edge = contrast and >= --px pixels (stand and not fit)
              against       = contrast and >= --px pixels (fit and not stand) and fewer than --px (stand and not fit)
  per cell    NO-MOTION when the mean |cam| over the cell < --motion display px (or no vector);
              HIT >= --k standing edges; VETO a HIT whose standing edges sit on standing depth (|zA - zB| <= --ztol *
              max(zA, zB)) for >= --veto-frac of them (a screen-static hero); AGAINST no standing edge and >= --k against
              texels; else NEITHER. --vote whole-cell is the old rule (cell mean |A - B| < --eps-stand) for comparison.
  slow mask   counter 0..63: HIT +4, AGAINST -1, else 0; enters at >= 32, leaves under 8; read dilated by 1 cell.
              Reset to 0 on a cut (mean |boxA - boxB| over the frame > --cut) or a frame gap.
  hold        a pixel of a dilated mask cell is held when stand (|A - B| < --eps-hold).
  letters     texels inside text_rect with >= 1 pixel (stand and not fit): how many pass --contrast measured on the
              16 full-res pixels and on the 3x3 box means.

Output: one line per pair, then totals (toggles/s = cell leaves + re-enters of a cell that left, per second at meta fps or 60; first enters apart).
"""
import argparse
import json
import pathlib
import sys

import numpy as np

CELL = 8          # texels per cell side
LUMA = np.array([.299, .587, .114], np.float32)


def load_pair(d: pathlib.Path) -> dict:
    meta = json.loads((d / 'meta.json').read_text())
    w, h = int(meta.get('w', 1920)), int(meta.get('h', 1080))
    if w % 4 or h % 4:
        raise SystemExit(f'{d}: w and h must be multiples of 4')
    w4, h4 = w // 4, h // 4

    def rgb(name):
        raw = np.fromfile(d / name, np.uint8)
        if raw.size != w * h * 4:
            raise SystemExit(f'{d / name}: {raw.size} bytes, want {w * h * 4}')
        return raw.reshape(h, w, 4)[..., :3].astype(np.float32) / 255.0

    def half(name, n):
        v = np.fromfile(d / name, '<f2')
        if v.size != w4 * h4 * n:
            raise SystemExit(f'{d / name}: {v.size} halves, want {w4 * h4 * n}')
        return v.astype(np.float32).reshape(h4, w4, n) if n > 1 else v.astype(np.float32).reshape(h4, w4)

    rects = meta.get('text_rect')
    if rects and not isinstance(rects[0], (list, tuple)):
        rects = [rects]
    return dict(name=d.name, meta=meta, w=w, h=h, a=rgb('a.rgba'), b=rgb('b.rgba'), cam=half('cam.bin', 2),
                za=half('depth_a.bin', 1), zb=half('depth_b.bin', 1), rects=rects or [],
                fa=int(meta['frame_a']), fb=int(meta['frame_b']))


def box4(x):
    h, w = x.shape[:2]
    return x.reshape(h // 4, 4, w // 4, 4, *x.shape[2:]).mean(axis=(1, 3))


def count4(m):
    h, w = m.shape
    return m.reshape(h // 4, 4, w // 4, 4).sum(axis=(1, 3))


def cell_sum(t, cw, ch):
    p = np.zeros((ch * CELL, cw * CELL), np.float64)
    p[:t.shape[0], :t.shape[1]] = t
    return p.reshape(ch, CELL, cw, CELL).sum(axis=(1, 3))


def std3(l):
    p = np.pad(l, 1, mode='edge')
    h, w = l.shape
    s = np.zeros_like(l)
    s2 = np.zeros_like(l)
    for dy in range(3):
        for dx in range(3):
            v = p[dy:dy + h, dx:dx + w]
            s += v
            s2 += v * v
    m = s / 9
    return np.sqrt(np.maximum(s2 / 9 - m * m, 0))


def std16(l):
    h, w = l.shape
    v = l.reshape(h // 4, 4, w // 4, 4)
    return v.std(axis=(1, 3))


def warp(a, vx, vy):
    """bilinear A(x + vx, y + vy) per pixel; returns image and valid mask"""
    h, w = a.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    sx, sy = xx + vx, yy + vy
    ok = np.isfinite(sx) & np.isfinite(sy) & (sx >= 0) & (sx <= w - 1) & (sy >= 0) & (sy <= h - 1)
    sx = np.where(ok, sx, 0)
    sy = np.where(ok, sy, 0)
    x0 = np.minimum(np.floor(sx).astype(np.int32), w - 2)
    y0 = np.minimum(np.floor(sy).astype(np.int32), h - 2)
    fx = (sx - x0)[..., None]
    fy = (sy - y0)[..., None]
    out = (a[y0, x0] * (1 - fx) * (1 - fy) + a[y0, x0 + 1] * fx * (1 - fy) +
           a[y0 + 1, x0] * (1 - fx) * fy + a[y0 + 1, x0 + 1] * fx * fy)
    return out, ok


def dilate(m):
    p = np.pad(m, 1)
    h, w = m.shape
    out = np.zeros_like(m)
    for dy in range(3):
        for dx in range(3):
            out |= p[dy:dy + h, dx:dx + w]
    return out


def rect_mask(rects, h, w):
    m = np.zeros((h, w), bool)
    for x0, y0, x1, y1 in rects:
        m[max(0, y0):min(h, y1), max(0, x0):min(w, x1)] = True
    return m


class Model:
    def __init__(self, args, w, h):
        self.o = args
        self.w, self.h = w, h
        self.w4, self.h4 = w // 4, h // 4
        self.cw, self.ch = -(-self.w4 // CELL), -(-self.h4 // CELL)
        self.counter = np.zeros((self.ch, self.cw), np.int32)
        self.mask = np.zeros((self.ch, self.cw), bool)
        self.left = np.zeros((self.ch, self.cw), bool)   # cells that left the mask since the last reset
        self.prev_fb = None

    def reset(self):
        self.counter[:] = 0
        self.mask[:] = False
        self.left[:] = False

    def step(self, p):
        o = self.o
        a, b = p['a'], p['b']
        r = dict(name=p['name'], fa=p['fa'], fb=p['fb'], cut=0, enter=0, leave=0, reenter=0)
        a4, b4 = box4(a), box4(b)
        gap = self.prev_fb is not None and p['fa'] != self.prev_fb
        self.prev_fb = p['fb']
        glob = float(np.abs(a4 - b4).mean())
        r['glob'] = glob
        if glob > o.cut or gap:
            self.reset()
            r['cut'] = 2 if gap else 1
        scale = self.w / 1920.0
        cam = p['cam']
        vpx = np.repeat(np.repeat(cam * scale, 4, 0), 4, 1)   # recording px, per pixel
        wa, wok = warp(a, vpx[..., 0], vpx[..., 1])
        dab = np.abs(a - b).mean(axis=2)
        stand = dab < o.eps_stand
        fit = (np.abs(wa - b).mean(axis=2) < o.eps_fit) & wok
        miss = ~fit & wok
        n_sm = count4(stand & miss)
        n_fs = count4(fit & ~stand)
        la, lb = a @ LUMA, b @ LUMA
        con_a4 = np.minimum(std3(a4 @ LUMA), std3(b4 @ LUMA))
        con_full = np.minimum(std16(la), std16(lb))
        con = (con_full if o.contrast_src == 'full' else con_a4) > o.contrast
        edge = con & (n_sm >= o.px)
        against = con & (n_fs >= o.px) & ~edge
        za, zb = p['za'], p['zb']
        zstand = np.abs(za - zb) <= o.ztol * np.maximum(np.maximum(za, zb), 1e-6)
        mag = np.hypot(cam[..., 0], cam[..., 1])
        fin = np.isfinite(mag)
        cw, ch = self.cw, self.ch
        n_fin = cell_sum(fin, cw, ch)
        mot = cell_sum(np.where(fin, mag, 0), cw, ch) / np.maximum(n_fin, 1)
        nomo = (n_fin == 0) | (mot < o.motion)
        n_edge = cell_sum(edge, cw, ch)
        n_ag = cell_sum(against, cw, ch)
        n_ez = cell_sum(edge & zstand, cw, ch)
        if o.vote == 'whole-cell':
            n_tex = cell_sum(np.ones_like(dab[::4, ::4]), cw, ch)
            mean_d = cell_sum(box4(dab), cw, ch) / np.maximum(n_tex, 1)
            anycon = cell_sum(con, cw, ch) >= o.k
            hit = ~nomo & anycon & (mean_d < o.eps_stand)
            ag = ~nomo & anycon & ~hit
            veto = np.zeros_like(hit)
        else:
            wh = ~nomo & (n_edge >= o.k)
            veto = wh & (n_ez >= o.veto_frac * np.maximum(n_edge, 1))
            hit = wh & ~veto
            ag = ~nomo & (n_edge == 0) & (n_ag >= o.k)
        neither = ~nomo & ~hit & ~ag & ~veto
        if r['cut']:
            hit = ag = veto = np.zeros_like(hit)
            neither = ~nomo
        self.counter = np.clip(self.counter + 4 * hit - ag, 0, 63)
        new = np.where(self.counter >= 32, True, np.where(self.counter < 8, False, self.mask))
        r['enter'] = int((new & ~self.mask).sum())
        r['leave'] = int((~new & self.mask).sum())
        r['reenter'] = int((new & ~self.mask & self.left).sum())
        self.left |= ~new & self.mask
        self.mask = new
        dm = dilate(self.mask)
        dm_px = np.repeat(np.repeat(dm, CELL * 4, 0), CELL * 4, 1)[:self.h, :self.w]
        held = dm_px & (dab < o.eps_hold)
        tr = rect_mask(p['rects'], self.h, self.w)
        r.update(hit=int(hit.sum()), ag=int(ag.sum()), nei=int(neither.sum()), nomo=int(nomo.sum()),
                 veto=int(veto.sum()), mask=int(self.mask.sum()), dmask=int(dm.sum()),
                 held=int(held.sum()), held_out=int((held & ~tr).sum()))
        letters = 0
        kf = ka = 0
        if p['rects']:
            tr4 = count4(tr) == 16
            let = tr4 & (n_sm >= 1)
            letters = int(let.sum())
            kf = int((let & (con_full > o.contrast)).sum())
            ka = int((let & (con_a4 > o.contrast)).sum())
        r.update(letters=letters, keep_full=kf, keep_a4=ka)
        self.last = dict(hit=hit, ag=ag, veto=veto, nomo=nomo, held=held, dmask=dm)
        return r


def parse(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('root', type=pathlib.Path, help='folder with one subfolder per pair')
    ap.add_argument('--k', type=int, default=3, help='standing edges for a HIT (and against texels for AGAINST)')
    ap.add_argument('--px', type=int, default=3, help='pixels of 16 a texel needs to count as edge / against')
    ap.add_argument('--contrast', type=float, default=.02, help='min(std_A, std_B) of luma (hud_anchor zero is .012)')
    ap.add_argument('--contrast-src', choices=('a4', 'full'), default='a4')
    ap.add_argument('--eps-stand', type=float, default=.02)
    ap.add_argument('--eps-fit', type=float, default=.04)
    ap.add_argument('--eps-hold', type=float, default=.012)
    ap.add_argument('--motion', type=float, default=4.0, help='min mean |cam| in a cell, 1080p display px')
    ap.add_argument('--ztol', type=float, default=.01)
    ap.add_argument('--veto-frac', type=float, default=.5)
    ap.add_argument('--cut', type=float, default=.15, help='mean |boxA - boxB| over the frame that means a cut')
    ap.add_argument('--vote', choices=('edges', 'whole-cell'), default='edges')
    return ap.parse_args(argv)


def run(args, out=sys.stdout):
    dirs = [d for d in sorted(args.root.iterdir()) if (d / 'meta.json').is_file()]
    if not dirs:
        raise SystemExit(f'{args.root}: no pair folders')
    metas = sorted(((json.loads((d / 'meta.json').read_text())['frame_a'], d) for d in dirs))
    model = None
    tot = dict(hit=0, ag=0, nei=0, nomo=0, veto=0, enter=0, leave=0, reenter=0, held=0, held_out=0, cut=0, letters=0,
               keep_full=0, keep_a4=0)
    fps = 60.0
    rows = []
    for _, d in metas:
        p = load_pair(d)
        fps = float(p['meta'].get('fps', fps))
        if model is None:
            model = Model(args, p['w'], p['h'])
            print(f'# cells {model.cw}x{model.ch}  grid {model.w4}x{model.h4}  vote {args.vote}  k {args.k}', file=out)
            print('# pair fa>fb hit/ag/nei/nomo/veto mask(dil) +in/-out held held_out cut', file=out)
        r = model.step(p)
        rows.append(r)
        for key in tot:
            tot[key] += int(r[key] != 0) if key == 'cut' else r[key]
        print(f"{r['name']} {r['fa']}>{r['fb']} {r['hit']}/{r['ag']}/{r['nei']}/{r['nomo']}/{r['veto']} "
              f"{r['mask']}({r['dmask']}) +{r['enter']}/-{r['leave']} {r['held']} {r['held_out']} {r['cut']}", file=out)
    n = len(rows)
    sec = n / fps
    print(f"# totals pairs {n} fps {fps:g} hit {tot['hit']} ag {tot['ag']} nei {tot['nei']} nomo {tot['nomo']} "
          f"veto {tot['veto']} cuts {tot['cut']}", file=out)
    print(f"# toggles {tot['leave'] + tot['reenter']} ({tot['leave']} out, {tot['reenter']} back in) = "
          f"{(tot['leave'] + tot['reenter']) / sec:.2f}/s; first enters {tot['enter'] - tot['reenter']}", file=out)
    print(f"# held px {tot['held']} (mean {tot['held'] / n:.0f}/pair), outside text_rect {tot['held_out']} "
          f"(mean {tot['held_out'] / n:.0f}/pair)", file=out)
    if tot['letters']:
        print(f"# letter texels {tot['letters']}: contrast kept full-res {tot['keep_full']} "
              f"({100 * tot['keep_full'] / tot['letters']:.1f}%), 4x4 mean {tot['keep_a4']} "
              f"({100 * tot['keep_a4'] / tot['letters']:.1f}%)", file=out)
    return rows, model


if __name__ == '__main__':
    run(parse())
