"""The one vq retrain: m2q's recipe (pcnet train.py, args of runs/m2q: --v2 --nofull --norefine --ce 0.01, c 12, ce 16,
40000 iters, bs 12, lr 2e-3, seed 0) on cache2 with the vq inputs from the delta cache (prep_vq.py).
PC_ABPEN = mu > 0: + mu * mean over the crop of (w_A0 + w_B0) where both unwarped candidates are > 8/255 off the truth,
outside the minimap circle (core.HUD_C, HUD_R + 8; the minimap turns with the camera, there the A0 / B0 blend is the best
there is): the net may still take A0 / B0 where they are right (static HUD, static scene) but pays for them on moving
content (the silhouette copies of 75670726 on the console, fast thin objects).
Usage: train_vq.py DELTA_DIR RUN_DIR"""
import json, random, sys, time
from pathlib import Path
import numpy as np
import torch
import vq            # (puts pcnet on sys.path)
import core as C
import model as M
import train as T

DELTA, OUT = Path(sys.argv[1]), Path(sys.argv[2])
import os
VARIANT = os.environ.get('PC_VARIANT', 'vq')
ABPEN = float(os.environ.get('PC_ABPEN', '0'))
ARGS = dict(tag=VARIANT, variant=VARIANT, abpen=ABPEN, iters=40000, c=12, ce=16, rh=6, norefine=True, bs=12, lr=0.002, seed=0, v2=True, nofull=True,
            lam=0.01, delta=str(DELTA))


class Pool(T.Pool):
    def load(self, n):
        u = np.load(T.CACHE / f'{n}.npy')
        f = np.load(T.CACHE / f'{n}_f.npy')
        d = np.load(DELTA / f'{n}_d.npy')
        df = np.load(DELTA / f'{n}_df.npy')
        u[:, 12:15] = d                       # WA1
        f[:, 2:4] = df[:, 0:2]                # vA
        f[:, 5] = df[:, 2]                    # zA
        f[:, 8:11] = df[:, 3:6]               # zAb1, zAb2, zAa1
        meta = json.loads((T.CACHE / f'{n}.json').read_text())
        ok = [i for i, m in enumerate(meta) if self.keep.get((n, m['k']), False)]
        return (u[ok], f[ok], [(meta[i]['x0'], meta[i]['y0']) for i in ok])

    def batch(self, bs):
        """T.Pool.batch + the crop corners (for the minimap mask)"""
        with self.lock:
            src = [x for x in self.items if len(x[0])]
            us, fs, xy = [], [], []
            for _ in range(bs):
                u, f, c = random.choice(src)
                j = random.randrange(len(u))
                us.append(u[j]); fs.append(f[j]); xy.append(c[j])
        self.want.set()
        return np.stack(us), np.stack(fs), xy


def hud_mask(xy, s, flip):
    """(bs, 1, s, s) minimap circle (+8 px) of the crops, flipped with them"""
    yy, xx = torch.meshgrid(torch.arange(s, device=C.DEV), torch.arange(s, device=C.DEV), indexing='ij')
    m = torch.stack([((xx + x0 - C.HUD_C[0]) ** 2 + (yy + y0 - C.HUD_C[1]) ** 2 <= (C.HUD_R + 8) ** 2) for x0, y0 in xy])
    m = torch.where(flip[:, None, None], m.flip(-1), m)
    return m[:, None].float()


def main():
    a = ARGS
    T.V2 = True
    T.CACHE = T.ROOT / 'cache2'
    C.low_priority()
    torch.set_num_threads(2)
    random.seed(a['seed']); torch.manual_seed(a['seed'])
    OUT.mkdir(parents=True, exist_ok=True)
    logf = open(OUT / 'train.log', 'a')

    def log(s):
        print(s, flush=True); logf.write(s + '\n'); logf.flush()
    keep = T.keep_table()
    names = sorted({b for (b, k), v in keep.items() if v and (T.CACHE / f'{b}.npy').exists()})
    log(f'{a} train bursts {len(names)} kept triplets {sum(keep.values())}')
    pool = Pool(names, keep)
    net = (vq.NetCB if VARIANT == 'vq2' else M.Net2)(a['c'], a['ce'], a['rh'], not a['norefine']).to(C.DEV)
    log(f'cost {json.dumps(net.cost())}')
    opt = torch.optim.AdamW(net.parameters(), a['lr'], weight_decay=1e-4)
    sch = torch.optim.lr_scheduler.OneCycleLR(opt, a['lr'], total_steps=a['iters'], pct_start=.05)
    t0, acc = time.time(), []
    for it in range(a['iters']):
        u, f, xy = pool.batch(a['bs'])
        flip = torch.rand(a['bs'], device=C.DEV) < .5
        c, g, f, hl = T.to_dev(u, f, flip)
        c = torch.cat((c[:, :27], c[:, 21:27], c[:, 33:36]), 1)
        hl = torch.cat((hl[:, 0:1], hl[:, 0:1], hl[:, 2:3]), 1)
        o, w = net(c, f, hl)
        wt = T.edge_weight(f)
        err = torch.sqrt((o - g) ** 2 + 1e-6).mean(1, keepdim=True)
        loss = (err * wt).mean() / wt.mean()
        nc = c.shape[1] // 3
        good = torch.cat([((c[:, 3 * k:3 * k + 3] - g).abs().mean(1, keepdim=True) < 8 / 255) for k in range(nc)], 1).float()
        sel = (wt > 1).float() * (good.amax(1, keepdim=True))
        ce = -torch.log((w * good).sum(1, keepdim=True) + 1e-4)
        loss = loss + a['lam'] * (ce * sel).sum() / sel.sum().clamp_min(1)
        if ABPEN > 0:
            bad = 1 - torch.maximum(good[:, M.I_A0:M.I_A0 + 1], good[:, M.I_B0:M.I_B0 + 1])
            pen = (w[:, M.I_A0:M.I_A0 + 1] + w[:, M.I_B0:M.I_B0 + 1]) * bad * (1 - hud_mask(xy, c.shape[-1], flip))
            loss = loss + ABPEN * pen.mean()
        opt.zero_grad(set_to_none=True); loss.backward()
        torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
        opt.step(); sch.step()
        acc.append(loss.item())
        if it % 1000 == 0 or it == a['iters'] - 1:
            log(f'it {it} loss*255 {np.mean(acc) * 255:.3f} {time.time() - t0:.0f}s wmean '
                + ' '.join(f'{x:.2f}' for x in w.mean((0, 2, 3)).tolist()))
            acc = []
            torch.save(dict(state=net.state_dict(), args=a), OUT / 'net.pt')
    torch.save(dict(state=net.state_dict(), args=a), OUT / 'net.pt')
    log('done')


if __name__ == '__main__':
    main()
