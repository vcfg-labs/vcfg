"""Frame generation from the game's own motion vectors (mv_fg titles; tools/gmv_eval/gmv.py is the torch model).

The runtime dispatches these four passes instead of the net, the LK chain, depth_mbs and zero_q when the title is in
/data/bb_probe/mv_fg, gv found its velocity target and the game's depth is read this frame (depth_near runs before
them). Otherwise they are never dispatched and the generated frame is the old one exactly.

gmv_clear:   key buffer = 0.
gmv_splat:   one lane per quarter cell s of B: the game's vector at the cell centre (display px, current -> previous,
             i.e. B -> A, times the per-title scale) -> D in quarter cells, stored in gmv_vec; then B's cell is
             forward-splatted to the middle time (s + D / 2) on its 2x2 nearest cells with atomicMax on
             key = (near depth of s, 14 bits) << 18 | s: the nearest surface wins.
gmv_resolve: one lane per middle cell m: winner s (no key: disocclusion, the farthest key on rings 1..4, else the cell
             itself; A only) -> corrected_flow = (D / 2, -D / 2) of s; mask (weight of A) 0.5, 1 at a disocclusion,
             0 where A shows something nearer at m + D / 2 (depth A) or the A sample leaves the frame; edge guide as
             lk_mix writes it; 64 fixed sample cells write a photometric check for the CPU (gmv_stats).
gmv_post:    zero_weight = 0 (it shares its bytes with a4, which gmv_resolve reads).
Table (built by build.py after the depth descriptors): gflags {on, depth A valid, scale (float bits), 0}, the
velocity T#, V#s of gmv_key / gmv_vec / gmv_mask / gmv_stats (pool memory of the skipped passes)."""
from emit import f, QW, QH, QN, q_sample

DECLS = """declare i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32>,i32,i32,i32 immarg)
declare void @llvm.amdgcn.raw.buffer.store.i32(i32,<4 x i32>,i32,i32,i32 immarg)
declare i32 @llvm.amdgcn.raw.buffer.atomic.umax.i32(i32,<4 x i32>,i32,i32,i32 immarg)
declare i32 @llvm.umin.i32(i32,i32)
"""
KEY_SHIFT = 18
RINGS = 4
VMAX = 1024.0       # |vector| in display px above which the cell counts as without a vector (garbage / NaN)
ZTOL = .20          # depth A nearer than the surface by more than 20 %: occluded in A


def _setup(k, s):
    k.decls = DECLS
    t = s['gtable']
    fl = k.desc(t)
    on = k.v(f'extractelement <4 x i32> {fl},i32 0')
    zuse = k.v(f'extractelement <4 x i32> {fl},i32 1')
    scale = k.cast('bitcast', k.v(f'extractelement <4 x i32> {fl},i32 2'), 'i32', 'float')
    bufs = {n: k.desc(t + 64 + 16 * j) for j, n in enumerate(('gmv_key', 'gmv_vec', 'gmv_mask', 'gmv_stats'))}
    return on, zuse, scale, bufs


def _start(k, on):
    i, x, y = k.init(QW, QH, 1, 'reset_flag', label='gate')
    good = k.compare('ne', on, 0)
    k.e(f'  br i1 {good},label %work,label %exit')
    k.e('work:')
    return i, x, y


def _ld(k, d, idx):
    return k.v(f'call i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32> {d},i32 {k.op("shl", idx, 2)},i32 0,i32 0)')


def _st(k, d, idx, value):
    k.e(f'  call void @llvm.amdgcn.raw.buffer.store.i32(i32 {value},<4 x i32> {d},i32 {k.op("shl", idx, 2)},i32 0,i32 0)')


def _ldf(k, d, idx):
    return k.v(f'call float @llvm.amdgcn.raw.buffer.load.f32(<4 x i32> {d},i32 {k.op("shl", idx, 2)},i32 0,i32 0)')


def _stf(k, d, idx, value):
    k.e(f'  call void @llvm.amdgcn.raw.buffer.store.f32(float {value},<4 x i32> {d},i32 {k.op("shl", idx, 2)},i32 0,i32 0)')


def gmv_clear(k, s):
    on, _, _, b = _setup(k, s)
    i, _, _ = _start(k, on)
    _st(k, b['gmv_key'], i, 0)


def gmv_splat(k, s):
    on, _, scale, b = _setup(k, s)
    i, x, y = _start(k, on)
    t = k.desc(s['gtable'] + 32, 8)
    px = k.op('add', k.op('shl', x, 2), 2)
    py = k.op('add', k.op('shl', y, 2), 2)
    c = k.v(f'call <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 3,i32 {px},i32 {py},<8 x i32> {t},i32 0,i32 0)')
    vx, vy = k.channel(c, 0), k.channel(c, 1)
    # NaN fails both compares -> no vector
    ok = k.op('and', k.compare('olt', k.fn('fabs', vx), f(VMAX), 'float'),
              k.compare('olt', k.fn('fabs', vy), f(VMAX), 'float'), 'i1')
    q = k.fm(scale, f(.25))
    dx = k.sel(ok, k.fm(vx, q), f(0))
    dy = k.sel(ok, k.fm(vy, q), f(0))
    _stf(k, b['gmv_vec'], k.op('shl', i, 1), dx)
    _stf(k, b['gmv_vec'], k.op('add', k.op('shl', i, 1), 1), dy)
    z = k.clampf(k.read('depth_b', i), 0, 1)
    zq = k.cast('fptosi', k.fm(z, f(16382)), 'float', 'i32')
    key = k.op('or', k.op('shl', k.op('add', zq, 1), KEY_SHIFT), i)
    mx = k.fa(k.cf(x), k.fm(dx, f(.5)))
    my = k.fa(k.cf(y), k.fm(dy, f(.5)))
    # the 2x2 nearest cells (clamped far outside first so the int conversion stays defined)
    fx = k.cast('fptosi', k.fn('floor', k.clampf(mx, -8, QW + 8)), 'float', 'i32')
    fy = k.cast('fptosi', k.fn('floor', k.clampf(my, -8, QH + 8)), 'float', 'i32')
    for oy in (0, 1):
        for ox in (0, 1):
            tx, ty = k.op('add', fx, ox), k.op('add', fy, oy)
            inside = k.op('and', k.compare('ult', tx, QW), k.compare('ult', ty, QH), 'i1')
            tag = f'splat{oy}{ox}'
            k.e(f'  br i1 {inside},label %{tag},label %after_{tag}')
            k.e(f'{tag}:')
            dst = k.op('add', k.op('mul', ty, QW), tx)
            k.v(f'call i32 @llvm.amdgcn.raw.buffer.atomic.umax.i32(i32 {key},<4 x i32> {b["gmv_key"]},'
                f'i32 {k.op("shl", dst, 2)},i32 0,i32 0)')
            k.e(f'  br label %after_{tag}')
            k.e(f'after_{tag}:')


def gmv_resolve(k, s):
    on, zuse, _, b = _setup(k, s)
    i, x, y = _start(k, on)
    kd = b['gmv_key']
    key = _ld(k, kd, i)
    hole = k.compare('eq', key, 0)
    k.e(f'  br i1 {hole},label %fill,label %have')
    k.e('fill:')
    # disocclusion: the farthest (smallest non-zero) key on rings 1..RINGS, 8 directions
    best = '-1'
    for r in range(1, RINGS + 1):
        for dy in (-r, 0, r):
            for dx in (-r, 0, r):
                if dx == 0 and dy == 0:
                    continue
                xx, yy = k.op('add', x, dx), k.op('add', y, dy)
                inside = k.op('and', k.compare('ult', xx, QW), k.compare('ult', yy, QH), 'i1')
                p = k.op('add', k.op('mul', k.clip(yy, 0, QH - 1), QW), k.clip(xx, 0, QW - 1))
                n = _ld(k, kd, p)
                n = k.sel(k.op('and', inside, k.compare('ne', n, 0), 'i1'), n, '-1', 'i32')
                best = k.v(f'call i32 @llvm.umin.i32(i32 {best},i32 {n})')
    found = k.compare('ne', best, '-1')
    fkey = k.sel(found, best, i, 'i32')                           # nothing near: the cell's own vector
    k.e('  br label %have_join')
    k.e('have:')
    k.e('  br label %have_join')
    k.e('have_join:')
    wkey = k.v(f'phi i32 [{fkey},%fill],[{key},%have]')
    is_hole = k.v('phi i1 [true,%fill],[false,%have]')
    src = k.v(f'call i32 @llvm.umin.i32(i32 {k.op("and", wkey, (1 << KEY_SHIFT) - 1)},i32 {QN - 1})')
    dx = _ldf(k, b['gmv_vec'], k.op('shl', src, 1))
    dy = _ldf(k, b['gmv_vec'], k.op('add', k.op('shl', src, 1), 1))
    ax, ay = k.fm(dx, f(.5)), k.fm(dy, f(.5))                     # middle -> A
    bx, by = k.fs(f(0), ax), k.fs(f(0), ay)                       # middle -> B
    pax, pay = k.fa(k.cf(x), ax), k.fa(k.cf(y), ay)
    pbx, pby = k.fa(k.cf(x), bx), k.fa(k.cf(y), by)

    def outside(px, py):
        o = k.op('or', k.compare('olt', px, f(-.5), 'float'), k.compare('ogt', px, f(QW - .5), 'float'), 'i1')
        o = k.op('or', o, k.compare('olt', py, f(-.5), 'float'), 'i1')
        return k.op('or', o, k.compare('ogt', py, f(QH - .5), 'float'), 'i1')
    a_out, b_out = outside(pax, pay), outside(pbx, pby)
    # A side: depth A at the A sample vs the surface's depth in B (both 'near' values, bigger = nearer)
    ix = k.clip(k.cast('fptosi', k.fn('floor', k.fa(k.clampf(pax, -1, QW), f(.5))), 'float', 'i32'), 0, QW - 1)
    iy = k.clip(k.cast('fptosi', k.fn('floor', k.fa(k.clampf(pay, -1, QH), f(.5))), 'float', 'i32'), 0, QH - 1)
    za = k.read('depth_a', k.op('add', k.op('mul', iy, QW), ix))
    zs = k.read('depth_b', src)
    nearer = k.compare('ogt', za, k.fa(k.fm(zs, f(1 + ZTOL)), f(1e-4)), 'float')
    occl = k.op('and', k.op('and', nearer, k.compare('ne', zuse, 0), 'i1'), k.op('xor', is_hole, 'true', 'i1'), 'i1')
    m = k.sel(is_hole, f(1), f(.5))
    m = k.sel(occl, f(0), m)
    m = k.sel(b_out, f(1), m)
    m = k.sel(a_out, f(0), m)
    k.store_vector('corrected_flow', i, [ax, ay, bx, by])
    _stf(k, b['gmv_mask'], i, m)
    aa = k.tex('a4', x, y, mask=7)
    bb = k.tex('b4', x, y)
    if s.get('edge_history'):
        la = k.gray([k.channel(aa, c) for c in range(3)])
        k.store_vector('edge_guide4', i, [la, k.channel(bb, 3), m, f(0)])
    # photometric check on 64 fixed cells (x = 7 + 59 j, y = 5 + 33 j, as canvas_depth_plausible)
    rx, ry = k.op('sub', x, 7), k.op('sub', y, 5)
    sx, sy = k.op('udiv', rx, 59), k.op('udiv', ry, 33)
    on_grid = k.op('and', k.compare('eq', k.op('urem', rx, 59), 0), k.compare('eq', k.op('urem', ry, 33), 0), 'i1')
    on_grid = k.op('and', on_grid, k.op('and', k.compare('ult', rx, 8 * 59), k.compare('ult', ry, 8 * 33), 'i1'), 'i1')
    k.e(f'  br i1 {on_grid},label %stat,label %exit')
    k.e('stat:')

    def mad(p, q):
        d = [k.fn('fabs', k.fs(k.channel(p, c), k.channel(q, c))) for c in range(3)]
        return k.fm(k.fa(k.fa(d[0], d[1]), d[2]), f(1 / 3))
    wa = q_sample(k, 'a4', x, y, ax, ay, 7)
    wb = q_sample(k, 'b4', x, y, bx, by, 7)
    j = k.op('add', k.op('shl', sy, 3), sx)
    base = k.op('shl', j, 2)
    mag = k.v(f'call float @llvm.maxnum.f32(float {k.fn("fabs", dx)},float {k.fn("fabs", dy)})')
    for c, v in enumerate([mad(wa, wb), mad(aa, bb), mag, m]):
        _stf(k, b['gmv_stats'], k.op('add', base, c), v)


def gmv_post(k, s):
    on, _, _, _ = _setup(k, s)
    i, _, _ = _start(k, on)
    k.store('zero_weight', i, f(0))


EMITTERS = {'gmv_clear': gmv_clear, 'gmv_splat': gmv_splat, 'gmv_resolve': gmv_resolve, 'gmv_post': gmv_post}
PASSES = ('gmv_clear', 'gmv_splat', 'gmv_resolve', 'gmv_post')
# passes the runtime keeps in mv mode (by name, in schedule order), the gmv passes go after depth_near
KEEP = ('box8', 'tiles32', 'hist32', 'cut_pause', 'hud', 'hud_anchor', 'depth_near')
TAIL = ('screen_gather', 'retain_b')
