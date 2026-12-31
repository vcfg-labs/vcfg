#!/usr/bin/env python3
"""tools/bench/hud_hold_bench.py on made-up pairs (640x360, grid 160x90, 20x12 cells of 32x32 px).

Scene: grass (blurred noise, its own varying depth) panning +6 px a frame (cam = -18 display px in x), white strokes
2-3 px wide and 20 px high fixed on screen with no panel, an opaque dark panel with a white mark, a screen-static
textured hero blob with its own constant depth, a cut (new scene colours) at pair CUT.

Checks: text and panel cells enter within 10 pairs, hero cells are vetoed and never enter, grass cells 2+ cells away
from those never enter, few grass pixels held inside mask cells, no cell leaves (no flicker), the cut zeroes the mask
and the text comes back, the CLI prints its lines. The old whole-cell rule (--vote whole-cell) must NOT get the text
cells in: that shows the checks catch a broken vote.
"""
import json
import pathlib
import subprocess
import sys
import tempfile

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BENCH = ROOT / 'tools' / 'bench' / 'hud_hold_bench.py'
sys.path.insert(0, str(BENCH.parent))
import hud_hold_bench as HB  # noqa: E402

W, H = 640, 360
FLOW = 6                     # recording px a frame, content moves right
NPAIR = 30
CUT = 15                     # pair index whose B is the new scene
TEXT_BOX = (40, 30, 150, 52)
PANEL = (420, 270, 540, 322)
HERO = (280, 130, 352, 230)


def blur(x, r):
    for ax in (0, 1):
        acc = np.zeros_like(x)
        for d in range(-r, r + 1):
            acc += np.roll(x, d, axis=ax)
        x = acc / (2 * r + 1)
    return x


def world(seed, tint):
    rng = np.random.default_rng(seed)
    ww = W + FLOW * (NPAIR + 2) + 8
    n = blur(rng.random((H, ww)).astype(np.float32), 1)
    n = (n - n.mean()) / n.std()
    c = np.clip(np.asarray(tint, np.float32)[None, None, :] + .12 * n[..., None] *
                np.array([.8, 1, .6], np.float32), 0, 1)
    z = .3 + .2 * blur(rng.random((H, ww)).astype(np.float32), 1)
    return c, z


def strokes():
    """white glyph-like strokes, 2-3 px wide, 20 px high, inside TEXT_BOX; plus a mark for the panel"""
    m = np.zeros((H, W), bool)
    x0, y0 = TEXT_BOX[0] + 2, TEXT_BOX[1] + 1
    for i in range(6):
        x = x0 + i * 17
        wv = 2 + (i % 2)
        m[y0:y0 + 20, x:x + wv] = True                    # left bar
        m[y0:y0 + 20, x + 10:x + 10 + wv] = i % 3 != 2     # right bar on most
        m[y0 + 9:y0 + 9 + wv, x:x + 12] = True             # middle bar
        if i % 2:
            m[y0:y0 + wv, x:x + 12] = True                 # top bar
    p = np.zeros((H, W), bool)
    px, py = PANEL[0] + 20, PANEL[1] + 14
    p[py:py + 20, px:px + 3] = True
    p[py:py + 3, px:px + 60] = True
    p[py + 17:py + 20, px:px + 60] = True
    return m, p


def frame(t, scene):
    c, z = scene
    off = c.shape[1] - W - FLOW * t - 4                    # screen x = world x - FLOW * t
    img = c[:, off:off + W].copy()
    dep = z[:, off:off + W].copy()
    tm, pm = strokes()
    x0, y0, x1, y1 = PANEL
    img[y0:y1, x0:x1] = (.08, .08, .1)
    img[pm] = 1.0
    hx0, hy0, hx1, hy1 = HERO
    rng = np.random.default_rng(99)
    yy, xx = np.mgrid[hy0:hy1, hx0:hx1]
    blob = ((xx - (hx0 + hx1) / 2) / ((hx1 - hx0) / 2)) ** 2 + ((yy - (hy0 + hy1) / 2) / ((hy1 - hy0) / 2)) ** 2 < 1
    tex = .3 + .6 * blur(rng.random((hy1 - hy0, hx1 - hx0)).astype(np.float32), 1)
    sub = img[hy0:hy1, hx0:hx1]
    sub[blob] = np.stack([tex, tex * .5, tex * .4], -1)[blob]
    dsub = dep[hy0:hy1, hx0:hx1]
    dsub[blob] = .8
    img[tm] = 1.0
    return img, dep


def write_pairs(root: pathlib.Path):
    s1, s2 = world(1, (.25, .45, .2)), world(2, (.6, .45, .2))
    w4, h4 = W // 4, H // 4
    cam = np.zeros((h4, w4, 2), np.float16)
    cam[..., 0] = -FLOW * 1920 / W
    for i in range(NPAIR):
        sa = s1 if i <= CUT else s2
        sb = s1 if i < CUT else s2
        a, za = frame(i, sa)
        b, zb = frame(i + 1, sb)
        d = root / f'pair_{i:04d}'
        d.mkdir()
        for name, img in (('a.rgba', a), ('b.rgba', b)):
            rgba = np.concatenate([np.round(img * 255), np.full((H, W, 1), 255.)], -1).astype(np.uint8)
            rgba.tofile(d / name)
        cam.tofile(d / 'cam.bin')
        HB.box4(za).astype('<f2').tofile(d / 'depth_a.bin')
        HB.box4(zb).astype('<f2').tofile(d / 'depth_b.bin')
        (d / 'meta.json').write_text(json.dumps({'frame_a': i, 'frame_b': i + 1, 'w': W, 'h': H, 'fps': 60,
                                                 'text_rect': [list(TEXT_BOX), list(PANEL)]}))


def cells_of(rect, cw, ch, min_px=1, m=None):
    if m is None:
        m = np.zeros((H, W), bool)
        x0, y0, x1, y1 = rect
        m[y0:y1, x0:x1] = True
    return HB.cell_sum(HB.count4(m), cw, ch) >= min_px


def run(root, *extra):
    args = HB.parse([str(root), *extra])
    rows, model, masks, vetoes, grass_held, grass_in = [], None, [], [], 0, 0
    tm, pm = strokes()
    grass = np.ones((H, W), bool)
    for r in (PANEL, HERO):
        grass[r[1]:r[3], r[0]:r[2]] = False
    grass &= ~tm
    for _, d in sorted((json.loads((d / 'meta.json').read_text())['frame_a'], d) for d in root.iterdir()):
        p = HB.load_pair(d)
        if model is None:
            model = HB.Model(args, W, H)
        rows.append(model.step(p))
        masks.append(model.mask.copy())
        vetoes.append(model.last['veto'].copy())
        dm_px = np.repeat(np.repeat(model.last['dmask'], 32, 0), 32, 1)[:H, :W]
        grass_held += int((model.last['held'] & grass).sum())
        grass_in += int((dm_px & grass).sum())
    return rows, model, masks, vetoes, grass_held, grass_in


def main():
    with tempfile.TemporaryDirectory() as td:
        root = pathlib.Path(td)
        write_pairs(root)
        rows, model, masks, vetoes, gh, gi = run(root)
        cw, ch = model.cw, model.ch
        text = cells_of(None, cw, ch, 60, strokes()[0])
        panel = cells_of(PANEL, cw, ch)
        hero = cells_of(HERO, cw, ch, 300)
        hud = cells_of(TEXT_BOX, cw, ch) | panel | cells_of(HERO, cw, ch)
        far = ~HB.dilate(HB.dilate(hud))
        first = next((i for i, m in enumerate(masks) if (m & text).sum() == text.sum()), NPAIR)
        print(f'text cells {int(text.sum())} all in at pair {first}; panel cells {int(panel.sum())}, '
              f'in or dilated at pair 9: {int((HB.dilate(masks[9]) & panel).sum())}')
        assert first < 10, first
        # a horizontal pan shows only the panel's left edge and its vertical strokes: those cells enter, the flat
        # interior and the top / bottom edges give no vote (dilate covers 1 cell beyond)
        left = cells_of((PANEL[0], PANEL[1] + 8, PANEL[0] + 8, PANEL[3] - 8), cw, ch)
        print(f'panel left-edge cells {int(left.sum())} in at pair 9: {int((masks[9] & left).sum())}')
        assert (masks[9] & left).sum() == left.sum() >= 2
        hv = sum(int((v & hero).sum()) for v in vetoes)
        print(f'hero cells {int(hero.sum())}, vetoed cell-pairs {hv}, hero cells ever in mask '
              f'{int(sum((m & hero).sum() for m in masks))}')
        assert all(sum(int(v[c]) for v in vetoes) >= NPAIR // 2 for c in map(tuple, np.argwhere(hero)))
        assert not any((m & hero).any() for m in masks)
        far_in = sum(int((m & far).sum()) for m in masks)
        print(f'far grass cells {int(far.sum())}, ever in mask {far_in}')
        assert far.sum() >= 50 and far_in == 0
        print(f'grass px held in dilated mask cells {gh} of {gi} ({100 * gh / max(gi, 1):.2f}%)')
        assert gh <= .10 * gi
        leaves = sum(r['leave'] for i, r in enumerate(rows) if i != CUT)
        enters = sum(r['enter'] for r in rows)
        print(f'enters {enters}, leaves outside the cut {leaves}, cut flags {[r["cut"] for r in rows].index(1)}')
        assert leaves == 0
        assert rows[CUT]['cut'] == 1 and masks[CUT].sum() == 0
        assert sum(r['cut'] != 0 for r in rows) == 1
        back = next((i for i in range(CUT + 1, NPAIR) if (masks[i] & text).sum() == text.sum()), NPAIR)
        print(f'text back in {back - CUT} pairs after the cut')
        assert back - CUT <= 10
        assert enters <= 2 * int(HB.dilate(hud).sum())

        _, _, masks_o, *_ = run(root, '--vote', 'whole-cell')
        old_in = max(int((m & text).sum()) for m in masks_o)
        print(f'old whole-cell rule: text cells ever in {old_in} of {int(text.sum())}')
        assert old_in == 0, 'the checks would not catch the old rule'

        out = subprocess.run([sys.executable, str(BENCH), str(root)], capture_output=True, text=True, check=True).stdout
        lines = out.splitlines()
        assert sum(1 for x in lines if x.startswith('pair_')) == NPAIR
        assert any(x.startswith('# toggles') for x in lines) and any(x.startswith('# letter texels') for x in lines)
        print('\n'.join(x for x in lines if x.startswith('# ')))
    print('OK test_hud_hold_bench')


if __name__ == '__main__':
    main()
