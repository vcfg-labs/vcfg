"""Frame generation from the game's own motion vectors (mv_fg titles; tools/gmv_eval/gmv.py is the torch model).

The runtime dispatches these four passes instead of the net, the LK chain, depth_mbs and zero_q when the title is in
/data/bb_probe/mv_fg, gv found its velocity target and the game's depth is read this frame (depth_near runs before
them). Otherwise they are never dispatched and the generated frame is the old one exactly.

gmv_clear:   key buffer = 0.
gmv_splat:   one lane per quarter cell s of B: the game's vector at the cell centre (F1q: at the nearest depth sample,
             depth.f1q_sample; display px, current -> previous,
             i.e. B -> A, times the per-title scale) -> D in quarter cells, stored in gmv_vec; then B's cell is
             forward-splatted to the middle time (s + D / 2) on its 2x2 nearest cells with atomicMax on
             key = (near depth of s, 14 bits) << 18 | s: the nearest surface wins.
gmv_resolve: one lane per middle cell m: winner s (no key: disocclusion, the farthest key on rings 1..4, else the cell
             itself; A only) -> corrected_flow = (D / 2, -D / 2) of s; mask (weight of A) 0.5, 1 at a disocclusion,
             0 where A shows something nearer at m + D / 2 (depth A) or the A sample leaves the frame; edge guide as
             lk_mix writes it; 64 fixed sample cells write a photometric check for the CPU (gmv_stats block 0) and,
             for gvfit (classic/source/gvfit.h), the cell's own flow, the raw velocity value at its B point (block 1)
             and the own flow's photometric error (block 2).
gmv_post:    zero_weight = 0 (it shares its bytes with gmv_key, which gmv_resolve reads; f4x, before: with a4).
Table (built by build.py after the depth descriptors): gflags {on, depth A valid, scale (float bits), 0}, the
velocity T#, V#s of gmv_key / gmv_vec / gmv_mask / gmv_stats (pool memory of the skipped passes)."""
from emit import f, QW, QH, QN, q_sample
from depth import f1q_sample

DECLS = """declare i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32>,i32,i32,i32 immarg)
declare void @llvm.amdgcn.raw.buffer.store.i32(i32,<4 x i32>,i32,i32,i32 immarg)
declare i32 @llvm.amdgcn.raw.buffer.atomic.umax.i32(i32,<4 x i32>,i32,i32,i32 immarg)
declare i32 @llvm.umin.i32(i32,i32)
declare i32 @llvm.amdgcn.ds.swizzle(i32,i32 immarg)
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


def _start_f1q(k, s, on):
    """_start, then the F1q sample; with a zidx buffer (pcnet builds) the index depth_near stored this frame.
    speed4: B's near depth of the cell (depth_b, the splat key) is loaded first: it does not depend on the F1q index or
    the vector, so it no longer costs a memory round trip of its own after them (same value, read before the f1q
    branch; only the load moved). When zflags.x == 0 (depthless mvmode), uses neutral 0.5f instead of stale depth_b.
    Returns i, x, y, (ox, oy), the depth_b value"""
    i, x, y = _start(k, on)
    zb = k.read('depth_b', i)
    if s.get('zflags') is not None:
        zread_on = k.compare('ne', k.v(f'extractelement <4 x i32> {k.desc(s["zflags"])},i32 0'), 0)
        zb = k.sel(zread_on, zb, f(.5))
    return i, x, y, f1q_sample(k, s, i, x, y, 'load' if s.get('zidx') else 'compute'), zb


# still_owner / overlay_mark: the thing that stands on the screen while the picture moves
STILL_MIN = 1.       # quarter cells (4 px): a vector below it makes no second picture
STILL_FEW = .25      # a cell stands if its own vector is below this share of the vector used
OV_CONF = .5         # hud_anchor's structure that stands (protect4.z)
OV_SAME = .02        # A = B in the pixels of the cell (a4.w), and over the pair before (still_history4 above OV_SEEN)
OV_SEEN = .3
OV_OFF = .05         # so far A at the vector's place is from B: it is not there
OV_FLAT = .10         # the same without a shape, on A = B alone: the shadow under a car stands too, and is no overlay
OV_GONE = 1 / 6        # the same for a cell that stood and has changed now (still_history4 = -1): a digit
OV_LOST = 1 / 3        # the same for a cell with no other sign: the second mark, it only helps the first (a digit that changes in every frame)
OV_CELLS = 3         # marks among the cells of STENCIL; or 1, with OV_LOST marks on the cell itself and 3 of them
OV_NET = 5           # the net finds a HUD beside itself too: it is told of the cells inside one, and of what stands by the game's own vectors
CLASH = .03          # A and B at the two places are two things; twice that: the picture at m is not what its own vector says
STAND = 4.           # quarter cells: a vector of A below it; the one of B is below STILL_FEW of the winner's: the thing stands on the screen, it may shake
FAST = 8.            # quarter cells: a winner that such things are looked for against
STAND_A, STAND_M = 3, 5     # cells of STENCIL that stand: A shows it at p / it is at m (grass in front of the car has the ground's vector)
STENCIL = [(0, 0), (-2, -2), (2, -2), (-2, 2), (2, 2), (5, 0), (-5, 0), (0, 5), (0, -5)]
SPREAD = 1 | 1 << 6 | 1 << 15     # x SPREAD & 0x10101: bit 0 stays, bit 2 goes to 8, bit 1 to 16
RING, SHADOW = 16, .3      # beside a thing that stands: A loses this much weight per cell of STENCIL (and of a ring, cells) that stands


def scene_word(k, g2):
    """gflags2.w (0 in the shadow): bit 0 A's vectors (vprev) are valid, bit 1 on, bit 2 the net's order: corrected_flow stays as it is and
    says in the last two mantissa bits of x what the net leaves out (pc_l5; 1 A, 2 B, 3 all but B(m)); bits 8..18 / 20..30 the margin beside / above
    the game's picture in px (scene_rect.h; the picture is centred). Returns the word and the margins as floats"""
    w = k.v(f'extractelement <4 x i32> {g2},i32 3')
    if k.mid720 or getattr(k, 'ay', False):
        return w, f(0), f(0)                    # no rectangle there (canvas_live.h)
    return w, k.cf(k.op('and', k.op('lshr', w, 8), 2047)), k.cf(k.op('and', k.op('lshr', w, 20), 2047))


def _still_run(k, g2, word):
    return k.op('and', k.compare('ne', k.op('and', k.v(f'extractelement <4 x i32> {g2},i32 0'), 256), 0),
                k.compare('ne', k.op('and', word, 2), 0), 'i1')


def _big(k, p, q):
    return _max(k, k.fn('fabs', p), k.fn('fabs', q))


def _cell_at(k, px, py):
    at = lambda v, n: k.clip(k.cast('fptosi', k.fn('floor', k.fa(k.clampf(v, -1, n), f(.5))), 'float', 'i32'), 0, n - 1)  # noqa: E731
    return at(px, QW), at(py, QH)


def _vec_a(k, s, q):
    """A's own vector of the cell, quarter cells (vprev: what pc_vcopy left; a build without the net has none, and vok is 0)"""
    if s.get('ptable') is None:
        return [f(0), f(0)]
    from pcnet import _ldh, _vdesc
    vp = _vdesc(k, s, 'vprev')
    return [k.fm(_ldh(k, vp, k.op('add', k.op('shl', q, 2), 2 * c)), f(.25)) for c in (0, 1)]


def _off3(k, p, q):
    """sum of the three differences: compared with 3 x the mean"""
    return _sum3(k, [k.fn('fabs', k.fs(k.channel(p, c), k.channel(q, c))) for c in range(3)])


def stand_mark(k, s, i, dy, zb):
    """dy with its last mantissa bit telling that the thing in the cell of A hardly moved on the screen (the player's car, shaking). B's cell says it with its vector"""
    g2 = k.desc(s['gtable'] + 128)
    word = k.v(f'extractelement <4 x i32> {g2},i32 3')
    ok = k.op('and', k.compare('olt', _big(k, *_vec_a(k, s, i)), f(STAND), 'float'), k.compare('eq', k.op('and', word, 3), 3), 'i1')
    ok = k.op('and', ok, k.compare('ogt', zb, f(0), 'float'), 'i1')        # not a sky, nor what lies outside the game's picture
    marked = k.op('or', k.op('and', k.cast('bitcast', dy, 'float', 'i32'), -2), k.sel(ok, 1, 0, 'i32'))
    return k.sel(k.compare('ne', k.op('and', word, 2), 0), k.cast('bitcast', marked, 'i32', 'float'), dy)


def overlay_mark(k, s, x, y, dx, dy, zb):
    """dx with its last mantissa bit telling whether the cell shows an overlay (HUD, map, subtitle: no game writes a velocity for it):
    the field says the cell moves, the picture stands, and A at the place the vector tells is something else. The last part is what a
    bush, a wall or a sky that only looks the same twice does not pass; where A had a nearer thing, or one that moved otherwise, at
    that place, the cell was behind it, and that proves nothing. Not in a pair without A's vectors"""
    g2 = k.desc(s['gtable'] + 128)
    word = k.v(f'extractelement <4 x i32> {g2},i32 3')
    k.e('  br label %mark_pre')
    k.e('mark_pre:')
    far = k.compare('ogt', _big(k, dx, dy), f(STILL_MIN), 'float')
    run = k.op('and', k.compare('ne', k.op('and', k.v(f'extractelement <4 x i32> {g2},i32 0'), 256), 0), k.compare('eq', k.op('and', word, 3), 3), 'i1')
    k.e(f'  br i1 {k.op("and", run, far, "i1")},label %mark,label %mark_done')
    k.e('mark:')
    a, bb = k.tex('a4', x, y), k.tex('b4', x, y, mask=7)
    seen = k.read('still_history4', k.op('add', k.op('mul', y, QW), x))
    off = _off3(k, bb, q_sample(k, 'a4', x, y, dx, dy, 7))
    shape = k.op('and', k.compare('ogt', k.channel(k.tex('hud', x, y, mask=7), 2), f(OV_CONF), 'float'), k.compare('ogt', off, f(3 * OV_OFF), 'float'), 'i1')
    flat = k.op('and', k.compare('olt', k.channel(a, 3), f(OV_SAME), 'float'), k.compare('ogt', seen, f(OV_SEEN), 'float'), 'i1')
    flat = k.op('and', flat, k.compare('ogt', off, f(3 * OV_FLAT), 'float'), 'i1')
    stands = k.op('or', shape, flat, 'i1')
    gone = k.op('and', k.compare('olt', seen, f(0), 'float'), k.compare('ogt', off, f(3 * OV_GONE), 'float'), 'i1')
    qx, qy = _cell_at(k, k.fa(k.cf(x), dx), k.fa(k.cf(y), dy))
    q = k.op('add', k.op('mul', qy, QW), qx)
    zuse = k.compare('ne', k.v(f'extractelement <4 x i32> {k.desc(s["gtable"])},i32 1'), 0)
    behind = k.op('and', k.compare('ogt', k.read('depth_a', q), k.fm(zb, f(1 + ZTOL)), 'float'), zuse, 'i1')
    was = _vec_a(k, s, q)
    other = k.compare('ogt', _big(k, k.fs(was[0], dx), k.fs(was[1], dy)), k.fm(_big(k, dx, dy), f(.5)), 'float')
    seen_a = k.op('xor', k.op('or', behind, other, 'i1'), 'true', 'i1')
    mark = k.op('and', k.op('or', stands, gone, 'i1'), seen_a, 'i1')
    lost = k.op('and', k.compare('ogt', off, f(3 * OV_LOST), 'float'), seen_a, 'i1')
    bits = k.op('or', k.op('and', k.cast('bitcast', dx, 'float', 'i32'), -8), k.op('or', k.sel(mark, 1, 0, 'i32'), k.sel(lost, 2, 0, 'i32')))
    bits = k.op('or', bits, k.sel(k.op('and', mark, k.op('xor', shape, 'true', 'i1'), 'i1'), 4, 0, 'i32'))
    marked = k.cast('bitcast', bits, 'i32', 'float')
    k.e('  br label %mark_done')
    k.e('mark_done:')
    return k.v(f'phi float [{dx},%mark_pre],[{marked},%mark]')


def gmv_splat(k, s):
    on, _, scale, b = _setup(k, s)
    i, x, y, (ox, oy), zb = _start_f1q(k, s, on)
    t = k.desc(s['gtable'] + 32, 8)
    px = k.op('add', k.op('shl', x, 2), ox)
    py = k.op('add', k.op('shl', y, 2), oy)
    c = k.v(f'call <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 3,i32 {px},i32 {py},<8 x i32> {t},i32 0,i32 0)')
    vx, vy = k.channel(c, 0), k.channel(c, 1)
    # NaN fails both compares -> no vector
    ok = k.op('and', k.compare('olt', k.fn('fabs', vx), f(VMAX), 'float'),
              k.compare('olt', k.fn('fabs', vy), f(VMAX), 'float'), 'i1')
    q = k.fm(scale, f(.25))
    dx = k.sel(ok, k.fm(vx, q), f(0))
    dy = k.sel(ok, k.fm(vy, q), f(0))
    _stf(k, b['gmv_vec'], k.op('shl', i, 1), overlay_mark(k, s, x, y, dx, dy, zb))
    _stf(k, b['gmv_vec'], k.op('add', k.op('shl', i, 1), 1), stand_mark(k, s, i, dy, zb))
    z = k.clampf(zb, 0, 1)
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


DW, DH = 1920, 1080   # display grid of the canvas (the quarter cells are 4x4 display px)


def gmv_splat_w(k, s):
    """gv_wide variant of gmv_splat (gv.h; dispatched instead of it only for a gv_wide target): the velocity target is
    a 16_16 UNORM / SNORM / FLOAT of 1/2 .. 2 x the display size. The cell centre (display px) maps onto the target
    by the T#'s own width / height (nearest texel), the value read through the T# (normalised for UNORM / SNORM) is
    decoded per axis with gwide {ax, ay, bx, by}: v = a * raw + b in display px, current -> previous (B -> A), as
    gvcal; the rest is gmv_splat."""
    on, _, _, b = _setup(k, s)
    i, x, y, (ox, oy), zb = _start_f1q(k, s, on)
    t = k.desc(s['gtable'] + 32, 8)
    wd = k.desc(s['gwide'])
    ax, ay, bx, by = (k.cast('bitcast', k.v(f'extractelement <4 x i32> {wd},i32 {j}'), 'i32', 'float') for j in range(4))
    t2 = k.v(f'extractelement <8 x i32> {t},i32 2')
    tw = k.op('add', k.op('and', t2, 16383), 1)
    th = k.op('add', k.op('and', k.op('lshr', t2, 14), 16383), 1)
    px = k.op('add', k.op('shl', x, 2), ox)
    py = k.op('add', k.op('shl', y, 2), oy)
    # nearest texel under the display pixel centre: floor((p + 0.5) * size / display), clamped to the target
    fx = k.fm(k.fa(k.cf(px), f(.5)), k.fm(k.cf(tw), f(1 / DW)))
    fy = k.fm(k.fa(k.cf(py), f(.5)), k.fm(k.cf(th), f(1 / DH)))
    tx = k.clip(k.cast('fptosi', k.fn('floor', fx), 'float', 'i32'), 0, k.op('sub', tw, 1))
    ty = k.clip(k.cast('fptosi', k.fn('floor', fy), 'float', 'i32'), 0, k.op('sub', th, 1))
    c = k.v(f'call <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 3,i32 {tx},i32 {ty},<8 x i32> {t},i32 0,i32 0)')
    vx = k.fa(k.fm(k.channel(c, 0), ax), bx)
    vy = k.fa(k.fm(k.channel(c, 1), ay), by)
    # NaN fails both compares -> no vector
    ok = k.op('and', k.compare('olt', k.fn('fabs', vx), f(VMAX), 'float'),
              k.compare('olt', k.fn('fabs', vy), f(VMAX), 'float'), 'i1')
    dx = k.sel(ok, k.fm(vx, f(.25)), f(0))
    dy = k.sel(ok, k.fm(vy, f(.25)), f(0))
    _stf(k, b['gmv_vec'], k.op('shl', i, 1), overlay_mark(k, s, x, y, dx, dy, zb))
    _stf(k, b['gmv_vec'], k.op('add', k.op('shl', i, 1), 1), stand_mark(k, s, i, dy, zb))
    z = k.clampf(zb, 0, 1)
    zq = k.cast('fptosi', k.fm(z, f(16382)), 'float', 'i32')
    key = k.op('or', k.op('shl', k.op('add', zq, 1), KEY_SHIFT), i)
    mx = k.fa(k.cf(x), k.fm(dx, f(.5)))
    my = k.fa(k.cf(y), k.fm(dy, f(.5)))
    fx = k.cast('fptosi', k.fn('floor', k.clampf(mx, -8, QW + 8)), 'float', 'i32')
    fy = k.cast('fptosi', k.fn('floor', k.clampf(my, -8, QH + 8)), 'float', 'i32')
    for oy in (0, 1):
        for ox in (0, 1):
            ttx, tty = k.op('add', fx, ox), k.op('add', fy, oy)
            inside = k.op('and', k.compare('ult', ttx, QW), k.compare('ult', tty, QH), 'i1')
            tag = f'splat{oy}{ox}'
            k.e(f'  br i1 {inside},label %{tag},label %after_{tag}')
            k.e(f'{tag}:')
            dst = k.op('add', k.op('mul', tty, QW), ttx)
            k.v(f'call i32 @llvm.amdgcn.raw.buffer.atomic.umax.i32(i32 {key},<4 x i32> {b["gmv_key"]},'
                f'i32 {k.op("shl", dst, 2)},i32 0,i32 0)')
            k.e(f'  br label %after_{tag}')
            k.e(f'after_{tag}:')


def _late(k, off, n):
    """a descriptor loaded where it is used, not at the start: for the few cells of the last block it need not lie in the SGPRs all the way"""
    k.n += 1
    k.e(f'  %late{k.n} = getelementptr i8,ptr addrspace(4) %tbl,i64 {off}')
    return k.v(f'load <{n} x i32>,ptr addrspace(4) %late{k.n},align 16,!invariant.load !0')


def ring_fill(k, i, x, y, load, inside=None):
    """disocclusion: the farthest (smallest) key on rings 1..RINGS around a cell without one, 8 directions; nothing near: the cell itself.
    In the block %fill, leaves in %ringed. inside(xx, yy): the cells that count, the whole grid without it"""
    k.e('  br label %ring')
    k.e('ring:')
    k.e('  %ring_i = phi i32 [1,%fill],[%ring_n,%ring]')
    at = len(k.code)
    k.e('  %ring_b = phi i32 [-1,%fill],[@,%ring]')
    best = '%ring_b'
    for sy in (-1, 0, 1):
        for sx in (-1, 0, 1):
            if sx == 0 and sy == 0:
                continue
            xx = x if sx == 0 else k.op('add' if sx > 0 else 'sub', x, '%ring_i')
            yy = y if sy == 0 else k.op('add' if sy > 0 else 'sub', y, '%ring_i')
            there = inside(xx, yy) if inside else k.op('and', k.compare('ult', xx, QW), k.compare('ult', yy, QH), 'i1')
            n = load(k.op('add', k.op('mul', k.clip(yy, 0, QH - 1), QW), k.clip(xx, 0, QW - 1)))
            n = k.sel(k.op('and', there, k.compare('ne', n, 0), 'i1'), n, '-1', 'i32')
            best = k.v(f'call i32 @llvm.umin.i32(i32 {best},i32 {n})')
    k.code[at] = k.code[at].replace('@', best)
    k.e('  %ring_n = add i32 %ring_i,1')
    k.e(f'  br i1 {k.compare("ule", "%ring_n", RINGS)},label %ring,label %ringed')
    k.e('ringed:')
    return k.sel(k.compare('ne', best, '-1'), best, i, 'i32')


def still_owner(k, s, b, i, x, y, d, pa, pb, m, no_a, no_b, ab, vok, is_hole, b_out, edge, net):
    """Which side shows at m what the vector d says, and not a thing that stands still on the screen? No game writes a velocity for its
    HUD, and what stands while the ground flows past it (the player's car) covers in A the ground that B shows: depth cannot tell
    them where both are equally near, the motion can. Everything is judged on quarter cells, never on single pixels.
    A's place p = m + d / 2, B's place q = m - d / 2 (pa, pb: their cells).
    covered: at p a thing stood in A (its own vector there, vprev) and stands in B (gmv_vec): A does not count. B needs no such
             test, q is where d was read.
    overlay: overlay_mark on the cells around the place, and the two places show two things. At p only: B counts. At q only: A. At m,
             where the picture is not what its own vector says: B(m)
    stands:  the thing at m hardly moves against the winner, in A and in B, and the two places do not show one thing that passes in front of
             it: it goes its own way. The ground that comes nearer won the splat with the depth it has in B, below the car
    no_a / no_b: the side has nothing anyway (outside the picture, a hole in B). No side left: B(m). Beside a thing that stands
    A shows its shadow: less of A, and close to the edge of the picture B comes to rest. Returns flow and mask, -1: B(m) alone"""
    dx, dy = d
    ax, ay, bx, by = ab
    own = [_ldf(k, b['gmv_vec'], k.op('add', k.op('shl', i, 1), c)) for c in (0, 1)]
    both = lambda p_, q_: k.op('and', p_, q_, 'i1')  # noqa: E731
    either = lambda p_, q_: k.op('or', p_, q_, 'i1')  # noqa: E731
    neg = lambda p_: k.op('xor', p_, 'true', 'i1')  # noqa: E731

    def only(on, tag, body, idle, last=None):      # most of a picture is where its vector says: the marks are read where it is not
        k.e(f'  br label %{tag}_ask')
        k.e(f'{tag}_ask:')
        k.e(f'  br i1 {on},label %{tag},label %{tag}_end')
        k.e(f'{tag}:')
        got = body()
        k.e(f'  br label %{tag}_end')
        k.e(f'{tag}_end:')
        return [k.v(f'phi {t} [{z},%{tag}_ask],[{v},%{last or tag}]') for v, (t, z) in zip(got, idle)]
    zero = ('i32', '0')
    k.e('  br label %still_pre')
    k.e('still_pre:')
    k.e(f'  br i1 {k.compare("ogt", _max(k, _big(k, dx, dy), _big(k, *own)), f(STILL_MIN), "float")},label %still,label %still_done')
    k.e('still:')
    fx, fy = k.cf(x), k.cf(y)
    ia = k.op('add', k.op('mul', pa[1], QW), pa[0])
    now = [_ldf(k, b['gmv_vec'], k.op('add', k.op('shl', ia, 1), c)) for c in (0, 1)]
    few = k.fm(_big(k, dx, dy), f(STILL_FEW))
    fast = k.compare('ogt', few, f(FAST * STILL_FEW), 'float')
    slow = lambda w: k.compare('olt', _big(k, *w), few, 'float')  # noqa: E731
    stood = lambda w, q: both(both(slow(w), slow(_vec_a(k, s, q))), vok)  # noqa: E731
    covered, stands = stood(now, ia), stood(own, i)

    def marks(c, ring):
        """(overlay cells | those without a shape << 8 | the cell's own second mark << 12 | second marks << 16, cells that stand, the vector of one of them)"""
        n, first, way = [0, 0], None, ['0', '0']
        far_ = {v: 0 if not v else k.sel(ring, RING if v > 0 else -RING, v, 'i32') for v in (0, 2, -2, 5, -5)}
        for ox, oy in STENCIL:
            ox, oy = far_[ox], far_[oy]
            q = k.op('add', k.op('mul', k.clip(k.op('add', c[1], oy), 0, QH - 1), QW), k.clip(k.op('add', c[0], ox), 0, QW - 1))
            two = k.v(f'call <2 x i32> @llvm.amdgcn.raw.buffer.load.v2i32(<4 x i32> {b["gmv_vec"]},i32 {k.op("shl", q, 3)},i32 0,i32 0)')
            w0, w1 = (k.v(f'extractelement <2 x i32> {two},i32 {c_}') for c_ in (0, 1))
            first = first or w0
            n = [k.op('add', k.op('and', k.op('mul', k.op('and', w0, 7), SPREAD), 0x10101), n[0]), n[1]]
            u = [k.cast('bitcast', w, 'i32', 'float') for w in (w0, w1)]
            it = both(slow(u), k.compare('ne', k.op('and', w1, 1), 0))
            n[1] = k.op('add', n[1], k.cast('zext', it, 'i1', 'i32'))
            way = [k.sel(it, a_, b_, 'i32') for a_, b_ in zip((w0, w1), way)]
        return [k.op('or', n[0], k.op('shl', k.op('and', first, 2), 11)), n[1], *way]
    some = lambda v, n: k.compare('uge', v, n)  # noqa: E731

    def over(v):
        n, second = k.op('and', v, 255), k.op('lshr', v, 16)
        return either(some(n, OV_CELLS), both(both(some(n, 1), some(second, 3)), k.compare('ne', k.op('and', v, 4096), 0)))

    def around(start, end):
        """marks() of p, q, m and the ring around p, one after the other (one copy of the code), from place number start on"""
        k.e('  br label %still_at')
        k.e('still_at:')
        k.e(f'  %still_i = phi i32 [{start},%still_marks],[%still_n,%still_at]')
        names = [f'%still_{w}{j}' for w in 'os' for j in range(4)] + ['%still_x2', '%still_y2']
        for v in names:
            k.e(f'  {v} = phi i32 [0,%still_marks],[{v}n,%still_at]')
        is_ = [k.compare('eq', '%still_i', j) for j in range(4)]
        at = [k.sel(is_[1], v, k.sel(is_[2], w, u, 'i32'), 'i32') for u, v, w in zip(pa, pb, (x, y))]
        got = marks(at, is_[3])
        for v, n, on in zip(names, [got[0]] * 4 + [got[1]] * 4 + got[2:], is_ * 2 + [is_[2]] * 2):
            k.e(f'  {v}n = select i1 {on},i32 {n},i32 {v}')
        k.e('  %still_n = add i32 %still_i,1')
        k.e(f'  br i1 {k.compare("ult", "%still_n", end)},label %still_at,label %still_at_done')
        k.e('still_at_done:')
        return [v + 'n' for v in names]
    clash = k.compare('ogt', _off3(k, q_sample(k, 'a4', x, y, ax, ay, 7), q_sample(k, 'b4', x, y, bx, by, 7)), f(3 * CLASH), 'float')
    ask = either(either(clash, covered), either(no_a, no_b))
    gather = neg(net)
    wrong = k.compare('ogt', _off3(k, k.tex('b4', x, y, mask=7), q_sample(k, 'a4', x, y, own[0], own[1], 7)), f(6 * CLASH), 'float')
    ask_g = both(ask, either(gather, fast))
    ringed = k.sel(fast, 4, 3, 'i32')
    oa, ob, om, _, ta, _, tm, wide, wx, wy = only(either(ask_g, wrong), 'still_marks', lambda: around(k.sel(ask_g, 0, 2, 'i32'), ringed), (zero,) * 10, 'still_at_done')
    over_a, bad_b = both(over(oa), gather), both(over(ob), gather)
    behind = either(covered, both(some(ta, STAND_A), fast))      # a thing that stands covers p in A
    bad_a = either(behind, over_a)
    flat_b = both(bad_b, some(k.op('and', k.op('lshr', ob, 8), 15), 2))
    over_m = both(wrong, either(both(over(om), gather), some(k.op('and', om, 255), OV_NET)))
    here = either(over_m, flat_b)    # a flat thing at q may be the light beside a shadow that stands: A would show the shadow
    # the thing at m stands: it goes its own way, not the winner's
    own_way = both(both(ask_g, either(both(some(tm, STAND_M), fast), stands)), neg(here))
    stay = either(here, both(neg(own_way), both(either(bad_a, bad_b), both(either(bad_a, no_a), either(bad_b, no_b)))))
    no_way = either(bad_b, both(is_hole, neg(b_out)))
    # close to the edge of the picture B has no more of the ground than up to there, a stretched piece in another light: there it comes to rest,
    # and the shadow of A counts further around
    room = f(4)                      # to the edge, in units of the way to q; 0 / 0 is no room to speak of: minnum leaves the other one
    for p_, d_, lo, hi in ((fx, bx, edge[0], edge[2]), (fy, by, edge[1], edge[3])):
        r = k.sel(k.compare('ogt', d_, f(0), 'float'), k.fs(hi, p_), k.fs(p_, lo))
        room = _min(k, room, k.fm(r, k.fn('amdgcn.rcp', k.fn('fabs', d_))))
    close = _sat(k, k.fs(f(2), k.fm(room, f(.5))))
    # beside and behind the thing: 1 where A is covered
    part = k.sel(both(fast, neg(no_way)), k.sel(behind, f(1), _sat(k, k.fm(k.fa(k.cf(ta), k.fm(k.cf(wide), close)), f(SHADOW)))), f(0))
    rest = k.fs(f(1), k.fm(part, close))
    # -1: B at rest, nothing else
    m1 = k.sel(either(stay, k.compare('olt', rest, f(.5), 'float')), f(-1), k.sel(bad_a, f(0), k.sel(bad_b, f(1), k.fm(m, k.fs(f(1), part)))))
    way = [k.cast('bitcast', w, 'i32', 'float') for w in (wx, wy)]
    way = [k.fm(w, f(h)) for h in (.5, -.5) for w in way]
    out = [k.sel(own_way, w, k.sel(stay, f(0), v)) for w, v in zip(way, [ax, ay, k.fm(bx, rest), k.fm(by, rest)])] + [k.sel(own_way, f(.5), m1)]
    k.e('  br label %still_last')
    k.e('still_last:')
    k.e('  br label %still_done')
    k.e('still_done:')
    out = [k.v(f'phi float [{o},%still_pre],[{n},%still_last]') for o, n in zip([*ab, m], out)]
    return out[:4], out[4]


def gmv_resolve(k, s):
    on, zuse, _, b = _setup(k, s)
    k.decls = DECLS + 'declare <2 x i32> @llvm.amdgcn.raw.buffer.load.v2i32(<4 x i32>,i32,i32,i32 immarg)\n'
    i, x, y = _start(k, on)
    g2 = k.desc(s['gtable'] + 128)
    flags = k.v(f'extractelement <4 x i32> {g2},i32 0')
    gfix = k.compare('ne', k.op('and', flags, 128), 0)
    # the cells of the game's picture: [x0, x1] x [y0, y1]; outside it there is nothing to show and nothing to fill from
    word, mgx, mgy = scene_word(k, g2)
    lo_x, lo_y = k.fm(mgx, f(.25)), k.fm(mgy, f(.25))
    hi_x, hi_y = k.fs(f(QW - .5), lo_x), k.fs(f(QH - .5), lo_y)
    lo_x, lo_y = k.fs(lo_x, f(.5)), k.fs(lo_y, f(.5))

    def outside(px, py):
        o = k.op('or', k.compare('olt', px, lo_x, 'float'), k.compare('ogt', px, hi_x, 'float'), 'i1')
        o = k.op('or', o, k.compare('olt', py, lo_y, 'float'), 'i1')
        return k.op('or', o, k.compare('ogt', py, hi_y, 'float'), 'i1')
    kd = b['gmv_key']
    key = _ld(k, kd, i)
    framed = k.compare('ne', k.op('lshr', word, 8), 0)
    own_cell = k.op('and', key, (1 << KEY_SHIFT) - 1)
    alien = outside(k.cf(k.op('urem', own_cell, QW)), k.cf(k.op('udiv', own_cell, QW)))
    hole = k.op('or', k.compare('eq', key, 0), k.op('and', framed, alien, 'i1'), 'i1')
    k.e(f'  br i1 {hole},label %fill,label %have')
    k.e('fill:')
    fkey = ring_fill(k, i, x, y, lambda p: _ld(k, kd, p),
                     lambda xx, yy: k.op('xor', outside(k.cf(xx), k.cf(yy)), 'true', 'i1'))
    k.e('  br label %have_join')
    k.e('have:')
    k.e('  br label %have_join')
    k.e('have_join:')
    wkey = k.v(f'phi i32 [{fkey},%ringed],[{key},%have]')
    is_hole = k.v('phi i1 [true,%ringed],[false,%have]')
    src = k.v(f'call i32 @llvm.umin.i32(i32 {k.op("and", wkey, (1 << KEY_SHIFT) - 1)},i32 {QN - 1})')
    dx0 = _ldf(k, b['gmv_vec'], k.op('shl', src, 1))
    dy0 = _ldf(k, b['gmv_vec'], k.op('add', k.op('shl', src, 1), 1))
    run_h = k.op('and', is_hole, gfix, 'i1')
    k.e(f'  br i1 {run_h},label %hole_gf,label %hole_gf_done')
    k.e('hole_gf:')
    # Bit-7 border-hole fixed-point inversion (s + D(s)/2 = m): when a fast near slanted plane exits frame B,
    # gmv_splat leaves key==0 beyond the projected B edge; after RINGS=4, fkey=i would jump discontinuously to
    # the cell's slower own vector D(m). 4-step clamped inversion converges onto the B border cell when the
    # trajectory truly exits frame B (is_border), eliminating the diagonal/horizontal seam & top-edge notch
    # while leaving interior disocclusion holes (which stay inside frame B) untouched.
    fx0, fy0 = k.cf(x), k.cf(y)
    vx_i = _ldf(k, b['gmv_vec'], k.op('shl', i, 1))
    vy_i = _ldf(k, b['gmv_vec'], k.op('add', k.op('shl', i, 1), 1))

    def invert(_, v):
        rx_i, ry_i = k.fs(fx0, k.fm(v[0], f(.5))), k.fs(fy0, k.fm(v[1], f(.5)))
        cx_i = k.cast('fptosi', k.fn('floor', _min(k, _max(k, k.fa(rx_i, f(.5)), k.fa(lo_x, f(.5))), hi_x)), 'float', 'i32')
        cy_i = k.cast('fptosi', k.fn('floor', _min(k, _max(k, k.fa(ry_i, f(.5)), k.fa(lo_y, f(.5))), hi_y)), 'float', 'i32')
        q_i = k.op('add', k.op('mul', cy_i, QW), cx_i)
        return [_ldf(k, b['gmv_vec'], k.op('add', k.op('shl', q_i, 1), c)) for c in (0, 1)]
    vx_i, vy_i = k.accumulate('hole_inv', 4, [vx_i, vy_i], invert)
    rx_f = k.fs(fx0, k.fm(vx_i, f(.5)))
    ry_f = k.fs(fy0, k.fm(vy_i, f(.5)))
    bo = outside(rx_f, ry_f)
    dx_h = k.sel(bo, vx_i, dx0)
    dy_h = k.sel(bo, vy_i, dy0)
    k.e('  br label %hole_gf_done')
    k.e('hole_gf_done:')
    dx = k.v(f'phi float [{dx0},%have_join],[{dx_h},%hole_inv_done]')
    dy = k.v(f'phi float [{dy0},%have_join],[{dy_h},%hole_inv_done]')
    ax, ay = k.fm(dx, f(.5)), k.fm(dy, f(.5))                     # middle -> A
    bx, by = k.fs(f(0), ax), k.fs(f(0), ay)                       # middle -> B
    # the cell's own flow before this pass overwrites it (gmv_stats blocks 1-2 for gvfit): in the shadow the net order
    # wrote it for screen_gather; in mv order it is the previous frame's game flow (the CPU uses it only in the shadow)
    cf = k.vd('corrected_flow')
    # speed3: only the 64 sample cells read it (2 MB of loads per frame before), still before the store below
    rx, ry = k.op('sub', x, 7), k.op('sub', y, 5)
    sx, sy = k.op('udiv', rx, 59), k.op('udiv', ry, 33)
    on_grid = k.op('and', k.compare('eq', k.op('urem', rx, 59), 0), k.compare('eq', k.op('urem', ry, 33), 0), 'i1')
    on_grid = k.op('and', on_grid, k.op('and', k.compare('ult', rx, 8 * 59), k.compare('ult', ry, 8 * 33), 'i1'), 'i1')
    k.e('  br label %own_pre')
    k.e('own_pre:')
    k.e(f'  br i1 {on_grid},label %own_ld,label %own_done')
    k.e('own_ld:')
    if k.buffers['corrected_flow'].itemsize == 2:      # lowbit (graph.LOWBIT): FP16, same element index
        own_l = [k.read('corrected_flow', k.op('add', k.op('shl', i, 2), c)) for c in range(4)]
    else:
        own_l = [_ldf(k, cf, k.op('add', k.op('shl', i, 2), c)) for c in range(4)]
    k.e('  br label %own_done')
    k.e('own_done:')
    own = [k.v(f'phi float [{v},%own_ld],[0.0,%own_pre]') for v in own_l]
    pax, pay = k.fa(k.cf(x), ax), k.fa(k.cf(y), ay)
    pbx, pby = k.fa(k.cf(x), bx), k.fa(k.cf(y), by)
    a_out, b_out = outside(pax, pay), outside(pbx, pby)
    # A side: depth A at the A sample vs the surface's depth in B (both 'near' values, bigger = nearer)
    ix = k.clip(k.cast('fptosi', k.fn('floor', k.fa(k.clampf(pax, -1, QW), f(.5))), 'float', 'i32'), 0, QW - 1)
    iy = k.clip(k.cast('fptosi', k.fn('floor', k.fa(k.clampf(pay, -1, QH), f(.5))), 'float', 'i32'), 0, QH - 1)
    jbx = k.clip(k.cast('fptosi', k.fn('floor', k.fa(k.clampf(pbx, -1, QW), f(.5))), 'float', 'i32'), 0, QW - 1)
    jby = k.clip(k.cast('fptosi', k.fn('floor', k.fa(k.clampf(pby, -1, QH), f(.5))), 'float', 'i32'), 0, QH - 1)
    za = k.read('depth_a', k.op('add', k.op('mul', iy, QW), ix))
    zs = k.read('depth_b', src)
    zlim = k.fa(k.fm(zs, f(1 + ZTOL)), f(1e-4))
    zuse_on = k.compare('ne', zuse, 0)
    not_hole = k.op('xor', is_hole, 'true', 'i1')
    nearer_old = k.compare('ogt', za, zlim, 'float')
    occl_old = k.op('and', k.op('and', nearer_old, zuse_on, 'i1'), not_hole, 'i1')
    m_old = k.sel(is_hole, f(1), f(.5))
    m_old = k.sel(occl_old, f(0), m_old)
    k.e(f'  br i1 {gfix},label %occl_gf,label %occl_done')
    k.e('occl_gf:')
    # Bit-7 symmetric A+B occlusion with +-1 quarter-cell cross footprint: eliminates bilinear gmv_mask leak
    # on A-occluded edges and unchecked B-side hero silhouettes (thin contour line at +v/2).
    def zany_nearer(buf_name, cx, cy, init_near=None):
        hit = init_near if init_near is not None else k.compare('ogt', k.read(buf_name, k.op('add', k.op('mul', cy, QW), cx)), zlim, 'float')
        for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nx = k.clip(k.op('add', cx, ox), 0, QW - 1)
            ny = k.clip(k.op('add', cy, oy), 0, QH - 1)
            hit = k.op('or', hit, k.compare('ogt', k.read(buf_name, k.op('add', k.op('mul', ny, QW), nx)), zlim, 'float'), 'i1')
        return hit
    near_a = zany_nearer('depth_a', ix, iy, nearer_old)
    near_b = zany_nearer('depth_b', jbx, jby)
    occl_a = k.op('and', k.op('and', near_a, zuse_on, 'i1'), not_hole, 'i1')
    occl_b = k.op('and', k.op('and', near_b, zuse_on, 'i1'), not_hole, 'i1')
    m_gf = k.sel(is_hole, f(1), f(.5))
    m_gf = k.sel(occl_b, f(1), m_gf)
    m_gf = k.sel(occl_a, f(0), m_gf)
    k.e('  br label %occl_done')
    k.e('occl_done:')
    m = k.v(f'phi float [{m_old},%own_done],[{m_gf},%occl_gf]')
    m = k.sel(b_out, f(1), m)
    m = k.sel(a_out, f(0), m)
    run_s = _still_run(k, g2, word)
    k.e('  br label %still_ask')
    k.e('still_ask:')
    k.e(f'  br i1 {run_s},label %still_go,label %still_end')
    k.e('still_go:')
    ab = [ax, ay, bx, by]
    ab_s, m_s = still_owner(k, s, b, i, x, y, (dx, dy), (ix, iy), (jbx, jby), m, a_out, k.op('or', is_hole, b_out, 'i1'), ab, k.compare('ne', k.op('and', word, 1), 0),
                            is_hole, b_out, (lo_x, lo_y, hi_x, hi_y), k.compare('ne', k.op('and', word, 4), 0))
    k.e('  br label %still_end')
    k.e('still_end:')
    before = m
    shown = [k.v(f'phi float [{o},%still_ask],[{n},%still_done]') for o, n in zip([*ab, m], [*ab_s, m_s])]
    ab_s, m = shown[:4], shown[4]
    if k.buffers['corrected_flow'].itemsize == 4:
        net = k.compare('ne', k.op('and', word, 4), 0)
        news = k.op('and', run_s, k.compare('une', m, before, 'float'), 'i1')         # the rest the net judges itself
        what = k.sel(k.op('or', k.compare('olt', m, f(0), 'float'), k.op('and', k.compare('oeq', m, f(0), 'float'), b_out, 'i1'), 'i1'), 3,
                     k.sel(k.compare('oeq', m, f(0), 'float'), 1, k.sel(k.compare('oeq', m, f(1), 'float'), 2, 0, 'i32'), 'i32'), 'i32')
        what = k.op('or', k.sel(news, what, 0, 'i32'), k.op('or', k.sel(k.op('and', framed, a_out, 'i1'), 1, 0, 'i32'), k.sel(k.op('and', framed, b_out, 'i1'), 2, 0, 'i32')))
        tag = k.op('or', k.op('and', k.cast('bitcast', ax, 'float', 'i32'), -4), what)
        ab_s = [k.sel(net, n, o) for n, o in zip([k.cast('bitcast', tag, 'i32', 'float'), ay, bx, by], ab_s)]
    m = _max(k, m, f(0))
    k.store_vector('corrected_flow', i, ab_s)
    _stf(k, b['gmv_mask'], i, m)
    aa = k.tex('a4', x, y)
    bb = k.tex('b4', x, y)
    if s.get('edge_history'):
        need_eg = k.compare('eq', k.v(f'extractelement <4 x i32> {g2},i32 2'), 0)
        k.e(f'  br i1 {need_eg},label %eg_work,label %eg_done')
        k.e('eg_work:')
        la = k.gray([k.channel(aa, c) for c in range(3)])
        # Unboosted 3x3 stride-1 (12x12 px) local contrast score in the unused 4th channel of edge_guide4:
        # 0 on flat moving sky (immune to still_history4 boost), 1 on HUD icons / subtitles / edges.
        def sc_body(it, acc):
            sx = k.op('sub', k.op('urem', it, 3), 1)
            sy = k.op('sub', k.op('udiv', it, 3), 1)
            px = k.clip(k.op('add', x, sx), 0, QW - 1)
            py = k.clip(k.op('add', y, sy), 0, QH - 1)
            ta = k.tex('a4', px, py, mask=7)
            va = k.gray([k.channel(ta, c) for c in range(3)])
            vb = k.channel(k.tex('b4', px, py, mask=15), 3)
            return [k.fa(acc[0], va), k.fa(acc[1], vb), k.fa(acc[2], k.fm(va, va)), k.fa(acc[3], k.fm(vb, vb))]
        s4 = k.accumulate('stat_c', 9, [f(0)] * 4, sc_body)
        ma, mb, saa, sbb = [k.fm(v, f(1 / 9)) for v in s4]
        vaa = _max(k, k.fs(saa, k.fm(ma, ma)), f(0))
        vbb = _max(k, k.fs(sbb, k.fm(mb, mb)), f(0))
        sc_con = _sat(k, k.fm(k.fs(_min(k, k.fn('sqrt', vaa), k.fn('sqrt', vbb)), f(.008)), f(1 / .020)))
        k.store_vector('edge_guide4', i, [la, k.channel(bb, 3), m, sc_con])
        k.e('  br label %eg_done')
        k.e('eg_done:')
    # photometric check on 64 fixed cells (x = 7 + 59 j, y = 5 + 33 j, as canvas_depth_plausible)
    k.e(f'  br i1 {on_grid},label %stat,label %exit')
    k.e('stat:')
    b = dict(b, gmv_stats=_late(k, s['gtable'] + 64 + 48, 4))

    def mad(p, q):
        d = [k.fn('fabs', k.fs(k.channel(p, c), k.channel(q, c))) for c in range(3)]
        return k.fm(k.fa(k.fa(d[0], d[1]), d[2]), f(1 / 3))

    # |A - B| of four pairs of places, one after the other: {the vector's two, both at B's, both at A's, the two of the own flow}
    def pair(it, acc):
        n = [k.compare('eq', it, c) for c in range(4)]
        qa = [k.sel(n[3], o, k.sel(n[1], v, u)) for o, u, v in zip(own[:2], (ax, ay), (bx, by))]
        qb = [k.sel(n[3], o, k.sel(n[2], u, v)) for o, u, v in zip(own[2:], (ax, ay), (bx, by))]
        e = mad(q_sample(k, 'a4', x, y, *qa, 7), q_sample(k, 'b4', x, y, *qb, 7))
        return [k.sel(n[0], e, acc[0]), k.sel(k.op('or', n[1], n[2], 'i1'), k.fa(acc[1], e), acc[1]), k.sel(n[3], e, acc[2])]
    e_ab, e_still, e_own = k.accumulate('stat_e', 4, [f(0)] * 3, pair)
    es = k.fm(e_still, f(.5))
    j = k.op('add', k.op('shl', sy, 3), sx)
    base = k.op('shl', j, 2)
    mag = k.v(f'call float @llvm.maxnum.f32(float {k.fn("fabs", dx)},float {k.fn("fabs", dy)})')
    for c, v in enumerate([e_ab, mad(aa, bb), mag, m]):
        _stf(k, b['gmv_stats'], k.op('add', base, c), v)
    # gvfit (classic/source/gvfit.h): block 1 {own flow B -> A (display px), the raw velocity value at the B point of
    # the own flow, read through the T# before any decode}, block 2 {|A(x + own fA) - B(x + own fB)|, 0, 0, 0}
    ofx = k.fm(k.fs(own[0], own[2]), f(4))
    ofy = k.fm(k.fs(own[1], own[3]), f(4))
    t = _late(k, s['gtable'] + 32, 8)
    t2 = k.v(f'extractelement <8 x i32> {t},i32 2')
    tw = k.op('add', k.op('and', t2, 16383), 1)
    th = k.op('add', k.op('and', k.op('lshr', t2, 14), 16383), 1)
    # B point in display px (cell centre + own middle -> B), clamped first so the int conversion stays defined; the
    # nearest texel as gmv_splat_w maps it (display size: the pixel itself)
    bpx = k.clampf(k.fa(k.cf(k.op('add', k.op('shl', x, 2), 2)), k.fm(own[2], f(4))), -64, DW + 64)
    bpy = k.clampf(k.fa(k.cf(k.op('add', k.op('shl', y, 2), 2)), k.fm(own[3], f(4))), -64, DH + 64)
    tx = k.clip(k.cast('fptosi', k.fn('floor', k.fm(k.fa(bpx, f(.5)), k.fm(k.cf(tw), f(1 / DW)))), 'float', 'i32'), 0,
                k.op('sub', tw, 1))
    ty = k.clip(k.cast('fptosi', k.fn('floor', k.fm(k.fa(bpy, f(.5)), k.fm(k.cf(th), f(1 / DH)))), 'float', 'i32'), 0,
                k.op('sub', th, 1))
    raw = k.v(f'call <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 3,i32 {tx},i32 {ty},<8 x i32> {t},i32 0,i32 0)')
    b1 = k.op('add', base, 256)
    for c, v in enumerate([ofx, ofy, k.channel(raw, 0), k.channel(raw, 1)]):
        _stf(k, b['gmv_stats'], k.op('add', b1, c), v)
    # camfit (classic/source/camfit.h): the B point's offset from the cell centre (4 fB, display px) in the free
    # fourth word of block 2, x in the low and y in the high 16 bits, signed, 1/16 px toward zero (the own flow need not be
    # symmetric: the net order writes fA and fB apart)
    def q16(v):
        return k.op('and', k.cast('fptosi', k.clampf(k.fm(v, f(64)), -32000, 32000), 'float', 'i32'), 65535)
    bofs = k.cast('bitcast', k.op('or', q16(own[2]), k.op('shl', q16(own[3]), 16)), 'i32', 'float')
    b2 = k.op('add', base, 512)
    for c, v in enumerate([e_own, es, f(1), bofs]):
        _stf(k, b['gmv_stats'], k.op('add', b2, c), v)


def gmv_post(k, s):
    on, _, _, _ = _setup(k, s)
    i, _, _ = _start(k, on)
    k.store('zero_weight', i, f(0))


# inputs of screen_gather (graph.py): gmv_gather declares none, so no buffer's live range (and offset) changes
GATHER_INPUTS = ('corrected_flow', 'masktex', 'protect4', 'edge_guide4', 'zero_weight', 'reset_flag')
FG_CELLS = 2        # v2.36 hasfg is a 16 px block flag: a near depth layer within +-2 quarter cells (8 px)


def _sat(k, v):
    return k.clampf(v, 0, 1)


def _max(k, a, b):
    return k.v(f'call float @llvm.maxnum.f32(float {a},float {b})')


def _min(k, a, b):
    return k.v(f'call float @llvm.minnum.f32(float {a},float {b})')


def _sum3(k, c):
    return k.fa(k.fa(c[0], c[1]), c[2])


def hud236(k, s, x, y, d, mov):
    """v2.36 warp8 inline static HUD / crosshair / subtitle guard (warp8.ll 1192-1231) and the hud-file rectangle or
    circle (1396-1434) on the gather's colour. v2.36 names: sp = A(x), sc = B(x) (point loads), es = diff3_k(sp, sc),
    mov = the motion-compensated colour, stat = the static colour, dl_s = sum3(stat) - sum3(mov), pos_c = white or
    one channel brighter than mov, vmg = |interpolated vector| (L1, 1080p px), spr = spread of the 4 block vectors
    around the pixel. Here the vectors are the game's (corrected_flow, middle -> A, quarter cells x 4 = 1080p px),
    spr over the 4 quarter cells around the pixel; stat = (A + B) / 2 where A ~ B, B where they start to differ
    (the guard is gone at es >= .08 anyway); hasfg = a nearer depth layer within FG_CELLS (game depth, v2.36 used its
    foreground block flag). The wire-foliage kill has no counterpart (that flag came from warp8's own block search).
    w_hud = sat(2 (vmg + spr)) sat(32 (.08 - es)) sat(64 pos_c) sat(25 (dl_s - .05)), 0 on hasfg; out = lerp(mov,
    stat, w_hud). Hud file (gflags.w, 8 px units, v2.36 packing): inside the rectangle / circle out = B(x)."""
    fl = k.desc(s['gtable'])
    hudw = k.v(f'extractelement <4 x i32> {fl},i32 3')
    a = k.tex('a', x, y, mask=7)
    b = k.tex('b', x, y, mask=7)
    sp = [k.channel(a, c) for c in range(3)]
    sc = [k.channel(b, c) for c in range(3)]
    # diff3_k (warp8.ll 452)
    l_hi = _sum3(k, [_max(k, p, q) for p, q in zip(sp, sc)])
    l_lo = _sum3(k, [_min(k, p, q) for p, q in zip(sp, sc)])
    ex_hi = _max(k, k.fs(l_hi, f(1.95)), f(0))
    ex_lo = _max(k, k.fs(l_lo, f(.90)), f(0))
    den = k.fa(f(1), k.fa(k.fm(ex_hi, f(1.25)), k.fm(ex_lo, f(.75))))
    es = k.fm(k.fs(l_hi, l_lo), k.fn('amdgcn.rcp', den))
    kb = _sat(k, k.fm(k.fs(es, f(.02)), f(1 / .03)))
    stat = [k.lerp(k.fm(k.fa(p, q), f(.5)), q, kb) for p, q in zip(sp, sc)]
    l_stat = _sum3(k, stat)
    dl_s = k.fs(l_stat, _sum3(k, mov))
    dsm = [k.fs(p, q) for p, q in zip(stat, mov)]
    mx_ch = _max(k, _max(k, dsm[0], dsm[1]), dsm[2])
    ch_ex = k.fs(k.fs(k.fm(mx_ch, f(3)), dl_s), f(.60))
    wh_ex = k.fs(l_stat, f(2.56))
    pos_c = _max(k, wh_ex, ch_ex)
    w_he = _sat(k, k.fm(k.fs(f(.08), es), f(32)))
    w_hc = _sat(k, k.fm(pos_c, f(64)))
    w_nd = _sat(k, k.fm(k.fs(dl_s, f(.05)), f(25)))
    pre = k.fm(k.fm(w_he, w_hc), w_nd)
    vmg = k.fm(k.fa(k.fn('fabs', d[0]), k.fn('fabs', d[1])), f(4))
    k.e('  br label %hud236_pre')
    k.e('hud236_pre:')
    fire = k.compare('ogt', pre, f(0), 'float')
    if s.get('_hudflag') is not None:      # runtime flag (gflags2 bit 3): v2.36 guard + hud file off
        fire = k.op('and', fire, s['_hudflag'], 'i1')
    k.e(f'  br i1 {fire},label %hud236,label %hud236_done')
    k.e('hud236:')
    # spr: spread of the 4 quarter-cell vectors around the pixel (the bilinear sampler's cells)
    qx = k.fs(k.fm(k.cf(x), f(.25)), f(.375))
    qy = k.fs(k.fm(k.cf(y), f(.25)), f(.375))
    ix = k.cast('fptosi', k.fn('floor', qx), 'float', 'i32')
    iy = k.cast('fptosi', k.fn('floor', qy), 'float', 'i32')
    vx, vy = [], []
    for sx, sy in ((0, 0), (1, 0), (0, 1), (1, 1)):
        px = k.clip(k.op('add', ix, sx), 0, QW - 1)
        py = k.clip(k.op('add', iy, sy), 0, QH - 1)
        c = k.tex('corrected', px, py, mask=3)
        vx.append(k.channel(c, 0))
        vy.append(k.channel(c, 1))
    def spread(v):
        return k.fs(_max(k, _max(k, v[0], v[1]), _max(k, v[2], v[3])), _min(k, _min(k, v[0], v[1]), _min(k, v[2], v[3])))
    spr = k.fm(_max(k, spread(vx), spread(vy)), f(4))
    w_hv = _sat(k, k.fm(k.fa(vmg, spr), f(2)))
    # hasfg: a nearer game-depth layer within +-FG_CELLS cells (near depth: bigger = nearer)
    cx, cy = k.clip(ix, 0, QW - 1), k.clip(iy, 0, QH - 1)
    zs = []
    for ox, oy in ((0, 0), (-FG_CELLS, -FG_CELLS), (FG_CELLS, -FG_CELLS), (-FG_CELLS, FG_CELLS), (FG_CELLS, FG_CELLS)):
        px = k.clip(k.op('add', cx, ox), 0, QW - 1)
        py = k.clip(k.op('add', cy, oy), 0, QH - 1)
        zs.append(k.read('depth_b', k.op('add', k.op('mul', py, QW), px)))
    zmax = _max(k, _max(k, _max(k, zs[0], zs[1]), _max(k, zs[2], zs[3])), zs[4])
    zmin = _min(k, _min(k, _min(k, zs[0], zs[1]), _min(k, zs[2], zs[3])), zs[4])
    hasfg = k.compare('ogt', zmax, k.fa(k.fm(zmin, f(1 + ZTOL)), f(1e-4)), 'float')
    if s.get('zflags') is not None:
        zread_on = k.compare('ne', k.v(f'extractelement <4 x i32> {k.desc(s["zflags"])},i32 0'), 0)
        hasfg = k.op('and', zread_on, hasfg, 'i1')
    w_hud = k.sel(hasfg, f(0), k.fm(pre, w_hv))
    guarded = [k.lerp(m, t, w_hud) for m, t in zip(mov, stat)]
    k.e('  br label %hud236_done')
    k.e('hud236_done:')
    out = [k.v(f'phi float [{m},%hud236_pre],[{g},%hud236]') for m, g in zip(mov, guarded)]
    # hud file rectangle / circle (uniform: skipped when no hud file)
    hnz = k.compare('ne', hudw, 0)
    if s.get('_hudflag') is not None:
        hnz = k.op('and', hnz, s['_hudflag'], 'i1')
    k.e(f'  br i1 {hnz},label %hud_rect,label %hud_rect_done')
    k.e('hud_rect:')
    hb = [k.op('and', k.op('lshr', hudw, 8 * j), 255) for j in range(4)]
    hx0, hy0, hx1, hy1 = [k.op('shl', v, 3) for v in hb]
    inx = k.op('and', k.compare('uge', x, hx0), k.compare('ult', x, hx1), 'i1')
    iny = k.op('and', k.compare('uge', y, hy0), k.compare('ult', y, hy1), 'i1')
    inr = k.op('and', inx, iny, 'i1')
    cdx, cdy = k.op('sub', x, hx0), k.op('sub', y, hy0)
    cd2 = k.op('add', k.op('mul', cdx, cdx), k.op('mul', cdy, cdy))
    cin = k.compare('ule', cd2, k.op('mul', hx1, hx1))
    inside = k.v(f'select i1 {k.compare("eq", hy1, 0)},i1 {cin},i1 {inr}')
    if s.get('_hudsoft') is not None:
        # gather_t: the still picture is the nearer real frame, and it fades out over the last px inside the shape. The shape is
        # a little larger than the overlay, and a hard edge between the still and the moved picture was a second rim
        near_a, fade = s['_hudsoft']
        ex, ey = k.cf(k.op('sub', x, hx0)), k.cf(k.op('sub', y, hy0))
        dc = k.fs(k.cf(hx1), k.fn('sqrt', k.fa(k.fm(ex, ex), k.fm(ey, ey))))
        dr = _min(k, _min(k, ex, k.cf(k.op('sub', hx1, x))), _min(k, ey, k.cf(k.op('sub', hy1, y))))
        w = _sat(k, k.fm(k.sel(k.compare('eq', hy1, 0), dc, dr), f(1 / fade)))
        rect = [k.lerp(m, k.sel(near_a, p, q), w) for p, q, m in zip(sp, sc, out)]
    else:
        rect = [k.sel(inside, q, m) for q, m in zip(sc, out)]
    k.e('  br label %hud_rect_done')
    k.e('hud_rect_done:')
    return [k.v(f'phi float [{m},%hud236_done],[{r},%hud_rect]') for m, r in zip(out, rect)]


def gmv_gather(k, s):
    """screen_gather (emit.gather, same textures and inputs) + the v2.36 HUD guard; dispatched instead of it in mv mode"""
    from emit import gather
    sd = dict(s, inputs=list(GATHER_INPUTS))
    gather(k, sd, post=lambda k_, s_, x, y, d, o: hud236(k_, sd, x, y, d, o))


EMITTERS = {'gmv_clear': gmv_clear, 'gmv_splat': gmv_splat, 'gmv_resolve': gmv_resolve, 'gmv_post': gmv_post,
            'gmv_gather': gmv_gather, 'gmv_splat_w': gmv_splat_w}
PASSES = ('gmv_clear', 'gmv_splat', 'gmv_resolve', 'gmv_post', 'gmv_gather')
# passes the runtime keeps in mv mode (by name, in schedule order), the gmv passes go after depth_near
KEEP = ('box8', 'tiles32', 'hist32', 'cut_pause', 'hud', 'hud_anchor', 'depth_near')
TAIL = ('retain_b',)
