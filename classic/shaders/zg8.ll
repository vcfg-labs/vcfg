; user_sgprs=2
; tgid_y=1
; zg8 (ZCAM mode 2, 2.36 canvas tier only, after zm8, before the warp): the tile gate of zc8, one LANE per 8 px tile.
; Dispatch 30 x 17 groups of 8x8 lanes; tile (tx, ty) = (8 gx + tid % 8, 8 gy + tid / 8), ty < 135.
; Writes one byte per tile to V#ZCW (+0x250) +0x81000 + ty * 240 + tx: 1 = zc8 runs the rule there, 0 = zc8's group returns.
; Model not present (flags +0x2F0 bit 1) or ok == 0 -> every byte 0 (zc8 then changes nothing).
; Conservative bound (model: E:/ngfg/port/scan/zc8/zc8ref.py zg8, checked 0 overrides lost on the check frames):
;   D = {0, V2 of the tile's 32 px block, prim + sec of the 3x3 16 px blocks around the tile's block} holds every field
;   candidate and every 2.36 corner vector. Per v in D: max / min of qA over the cells of the tile's deciding px + v/2
;   and of qB over - v/2 (<= 3x3 cells) -> hi_D = max_v min(max A, max B), rho_hi = max of every such max.
;   eA / eB / eW: the box of e over the tile's 4 corner deciding px x {rho 0, rho_hi} (8 e evaluations) + 1 px:
;   hi_E = min(max qA over A + box, max qB over B - box). hi = max(hi_D, hi_E).
;   lo (lower bound of the current layer): min of the v = 0 windows and of ONE box per map: the bounding box of the
;   18 block vectors' windows grown by g = max(Mx / 8, 1) px (Mx = max |component| over them), via the mips: a 2.36
;   corner is a block vector, and 2.36's bilinear vector on a coherent px is within spr / 2 <= max(vm4 / 16, 1) <= g
;   px of each of its corners. A D vector whose two cell windows were already queried is skipped (per-lane LDS list).
;   gate = e not finite or log2(hi) > log2(lo) + .3 (the rule's own comparison form).
;   ASSUMPTION (GUESS, as zk.gate_map): e is monotone in rho per axis on [0, rho_hi] and near-affine over a tile
;   (brute force: zc8/mono_check.py).
; Box queries: level 0 (the FP16 map) if the box spans <= 3x3 cells, else zm8's level 2 (4x4 cells) if <= 3x3 of those,
; else level 4 (16x16 cells), else (max 1, min 0) = open. No division.
target triple = "amdgcn--"
declare <2 x float> @llvm.amdgcn.raw.buffer.load.v2f32(<4 x i32>, i32, i32, i32 immarg)
declare i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32>, i32, i32, i32 immarg)
declare void @llvm.amdgcn.raw.buffer.store.i8(i8, <4 x i32>, i32, i32, i32 immarg)
declare <4 x float> @llvm.amdgcn.s.buffer.load.v4f32(<4 x i32>, i32, i32 immarg)
declare float @llvm.amdgcn.rcp.f32(float)
declare float @llvm.floor.f32(float)
declare float @llvm.fabs.f32(float)
declare float @llvm.maxnum.f32(float, float)
declare float @llvm.minnum.f32(float, float)
declare float @llvm.log2.f32(float)
declare i32 @llvm.smax.i32(i32, i32)
declare i32 @llvm.smin.i32(i32, i32)

; per lane [60 tid + 3 j + 0..2]: packed cell windows (A x0 x1 y0, A y1 B x0 x1, B y0 y1) of the D vectors handled so far
@lds = internal addrspace(3) global [3840 x float] undef, align 16

define internal float @lf(i32 %i) alwaysinline {
  %p = getelementptr [3840 x float], ptr addrspace(3) @lds, i32 0, i32 %i
  %v = load float, ptr addrspace(3) %p, align 4
  ret float %v
}

define internal void @sf(i32 %i, float %v) alwaysinline {
  %p = getelementptr [3840 x float], ptr addrspace(3) @lds, i32 0, i32 %i
  store float %v, ptr addrspace(3) %p, align 4
  ret void
}

define internal i32 @li(i32 %i) alwaysinline {
  %p = getelementptr [3840 x float], ptr addrspace(3) @lds, i32 0, i32 %i
  %v = load i32, ptr addrspace(3) %p, align 4
  ret i32 %v
}

define internal void @si(i32 %i, i32 %v) alwaysinline {
  %p = getelementptr [3840 x float], ptr addrspace(3) @lds, i32 0, i32 %i
  store i32 %v, ptr addrspace(3) %p, align 4
  ret void
}

define internal <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 %o) alwaysinline {
  %p = getelementptr i8, ptr addrspace(4) %tbl, i64 %o
  %v = load <4 x i32>, ptr addrspace(4) %p, align 16, !invariant.load !0
  ret <4 x i32> %v
}

define internal <2 x float> @ldF(<4 x i32> %vf, i32 %ix, i32 %iy) alwaysinline {
  %r = mul i32 %iy, 120
  %i = add i32 %r, %ix
  %o = shl i32 %i, 3
  %v = call <2 x float> @llvm.amdgcn.raw.buffer.load.v2f32(<4 x i32> %vf, i32 %o, i32 0, i32 0)
  ret <2 x float> %v
}

define internal <4 x float> @dec(<2 x float> %w) alwaysinline {
  %x = extractelement <2 x float> %w, i32 0
  %y = extractelement <2 x float> %w, i32 1
  %bx = bitcast float %x to i32
  %by = bitcast float %y to i32
  %m = and i32 %bx, 15
  %ms = icmp ne i32 %m, 0
  %v1xb = and i32 %bx, -4096
  %v1yb = and i32 %by, -256
  %v1x = bitcast i32 %v1xb to float
  %v1y = bitcast i32 %v1yb to float
  %ax = call float @llvm.fabs.f32(float %v1x)
  %ay = call float @llvm.fabs.f32(float %v1y)
  %zx = fcmp ole float %ax, 0.0625
  %zy = fcmp ole float %ay, 0.0625
  %v1xz = select i1 %zx, float 0.0, float %v1x
  %v1yz = select i1 %zy, float 0.0, float %v1y
  %px = select i1 %ms, float %v1xz, float %x
  %py = select i1 %ms, float %v1yz, float %y
  %cxs = shl i32 %bx, 20
  %cxa = ashr i32 %cxs, 24
  %cx2 = shl i32 %cxa, 1
  %cxf = sitofp i32 %cx2 to float
  %cys = shl i32 %by, 24
  %cya = ashr i32 %cys, 24
  %cy2 = shl i32 %cya, 1
  %cyf = sitofp i32 %cy2 to float
  %sx = select i1 %ms, float %cxf, float %px
  %sy = select i1 %ms, float %cyf, float %py
  %r0 = insertelement <4 x float> undef, float %px, i32 0
  %r1 = insertelement <4 x float> %r0, float %py, i32 1
  %r2 = insertelement <4 x float> %r1, float %sx, i32 2
  %r3 = insertelement <4 x float> %r2, float %sy, i32 3
  ret <4 x float> %r3
}

define internal i32 @qcell(float %x, float %hi) alwaysinline {
  %a = fadd float %x, 0.5
  %b = fmul float %a, 0.25
  %f = call float @llvm.floor.f32(float %b)
  %m = call float @llvm.maxnum.f32(float %f, float 0.0)
  %c = call float @llvm.minnum.f32(float %m, float %hi)
  %i = fptosi float %c to i32
  ret i32 %i
}

define internal float @h2f(i32 %w) alwaysinline {
  %h = trunc i32 %w to i16
  %hf = bitcast i16 %h to half
  %f = fpext half %hf to float
  %a = call float @llvm.maxnum.f32(float %f, float 0.0)
  %b = call float @llvm.minnum.f32(float %a, float 1.0)
  %c = fadd float %b, 0.0
  ret float %c
}

; {max, min} over the cells hit by full-res x in [xl, xh], y in [yl, yh] of map m (0 = A, 1 = B)
define internal <2 x float> @query(<4 x i32> %za, <4 x i32> %zb, <4 x i32> %vz, i32 %m, float %xl, float %xh, float %yl, float %yh) alwaysinline {
entry:
  %cx0 = call i32 @qcell(float %xl, float 479.0)
  %cx1 = call i32 @qcell(float %xh, float 479.0)
  %cy0 = call i32 @qcell(float %yl, float 269.0)
  %cy1 = call i32 @qcell(float %yh, float 269.0)
  %dx0 = sub i32 %cx1, %cx0
  %dy0 = sub i32 %cy1, %cy0
  %l0x = icmp ule i32 %dx0, 2
  %l0y = icmp ule i32 %dy0, 2
  %l0 = and i1 %l0x, %l0y
  %a2x = lshr i32 %cx0, 2
  %b2x = lshr i32 %cx1, 2
  %a2y = lshr i32 %cy0, 2
  %b2y = lshr i32 %cy1, 2
  %d2x = sub i32 %b2x, %a2x
  %d2y = sub i32 %b2y, %a2y
  %l2x = icmp ule i32 %d2x, 2
  %l2y = icmp ule i32 %d2y, 2
  %l2 = and i1 %l2x, %l2y
  %a4x = lshr i32 %cx0, 4
  %b4x = lshr i32 %cx1, 4
  %a4y = lshr i32 %cy0, 4
  %b4y = lshr i32 %cy1, 4
  %d4x = sub i32 %b4x, %a4x
  %d4y = sub i32 %b4y, %a4y
  %l4x = icmp ule i32 %d4x, 2
  %l4y = icmp ule i32 %d4y, 2
  %l4 = and i1 %l4x, %l4y
  %any = or i1 %l2, %l4
  %use = or i1 %l0, %any
  br i1 %use, label %setup, label %done
setup:
  ; level code: 0 / 2 / 4 -> start, end, row pitch, base
  %x0a = select i1 %l2, i32 %a2x, i32 %a4x
  %x1a = select i1 %l2, i32 %b2x, i32 %b4x
  %y0a = select i1 %l2, i32 %a2y, i32 %a4y
  %y1a = select i1 %l2, i32 %b2y, i32 %b4y
  %x0 = select i1 %l0, i32 %cx0, i32 %x0a
  %x1 = select i1 %l0, i32 %cx1, i32 %x1a
  %y0 = select i1 %l0, i32 %cy0, i32 %y0a
  %y1 = select i1 %l0, i32 %cy1, i32 %y1a
  %pa = select i1 %l2, i32 120, i32 30
  %ba0 = select i1 %l2, i32 561152, i32 626688
  %m4 = shl i32 %m, 2
  %ba = add i32 %ba0, %m4
  %mb = icmp ne i32 %m, 0
  %zm = select i1 %mb, <4 x i32> %zb, <4 x i32> %za
  br label %ly
ly:
  %y = phi i32 [ %y0, %setup ], [ %yn, %lyn ]
  %mx0 = phi float [ 0.0, %setup ], [ %mxx, %lyn ]
  %mn0 = phi float [ 1.0, %setup ], [ %mnx, %lyn ]
  br label %lx
lx:
  %x = phi i32 [ %x0, %ly ], [ %xn, %lxe ]
  %mx1 = phi float [ %mx0, %ly ], [ %mx2, %lxe ]
  %mn1 = phi float [ %mn0, %ly ], [ %mn2, %lxe ]
  br i1 %l0, label %t0, label %tm
t0:
  %r0 = mul i32 %y, 480
  %i0 = add i32 %r0, %x
  %o0a = shl i32 %i0, 1
  %o0 = and i32 %o0a, -4
  %w0 = call i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32> %zm, i32 %o0, i32 0, i32 0)
  %s0a = and i32 %i0, 1
  %s0 = shl i32 %s0a, 4
  %w0s = lshr i32 %w0, %s0
  %v0 = call float @h2f(i32 %w0s)
  br label %lxe
tm:
  %rm = mul i32 %y, %pa
  %im = add i32 %rm, %x
  %om8 = shl i32 %im, 3
  %om = add i32 %om8, %ba
  %wm = call i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32> %vz, i32 %om, i32 0, i32 0)
  %wmh = lshr i32 %wm, 16
  %vmx = call float @h2f(i32 %wm)
  %vmn = call float @h2f(i32 %wmh)
  br label %lxe
lxe:
  %tx = phi float [ %v0, %t0 ], [ %vmx, %tm ]
  %tn = phi float [ %v0, %t0 ], [ %vmn, %tm ]
  %mx2 = call float @llvm.maxnum.f32(float %mx1, float %tx)
  %mn2 = call float @llvm.minnum.f32(float %mn1, float %tn)
  %xn = add i32 %x, 1
  %xm = icmp sle i32 %xn, %x1
  br i1 %xm, label %lx, label %lyn
lyn:
  %mxx = phi float [ %mx2, %lxe ]
  %mnx = phi float [ %mn2, %lxe ]
  %yn = add i32 %y, 1
  %ym = icmp sle i32 %yn, %y1
  br i1 %ym, label %ly, label %done
done:
  %rmx = phi float [ 1.0, %entry ], [ %mxx, %lyn ]
  %rmn = phi float [ 0.0, %entry ], [ %mnx, %lyn ]
  %o1 = insertelement <2 x float> undef, float %rmx, i32 0
  %o2 = insertelement <2 x float> %o1, float %rmn, i32 1
  ret <2 x float> %o2
}

define internal <2 x float> @ev(<4 x float> %m0, <4 x float> %m1, <4 x float> %m2, float %ri, float %X, float %Y, float %rho) alwaysinline {
entry:
  %r = fmul float %rho, %ri
  %h0 = extractelement <4 x float> %m0, i32 0
  %h1 = extractelement <4 x float> %m0, i32 1
  %h2 = extractelement <4 x float> %m0, i32 2
  %h3 = extractelement <4 x float> %m0, i32 3
  %h4 = extractelement <4 x float> %m1, i32 0
  %h5 = extractelement <4 x float> %m1, i32 1
  %h6 = extractelement <4 x float> %m1, i32 2
  %h7 = extractelement <4 x float> %m1, i32 3
  %h8 = extractelement <4 x float> %m2, i32 0
  %h9 = extractelement <4 x float> %m2, i32 1
  %h10 = extractelement <4 x float> %m2, i32 2
  %h11 = extractelement <4 x float> %m2, i32 3
  br label %it
it:
  %i = phi i32 [ 0, %entry ], [ %in, %it ]
  %xb = phi float [ %X, %entry ], [ %xbn, %it ]
  %yb = phi float [ %Y, %entry ], [ %ybn, %it ]
  %d1 = fmul float %h6, %xb
  %d2 = fmul float %h7, %yb
  %d3 = fadd float %d1, %d2
  %d4 = fadd float %d3, %h8
  %d5 = fmul float %h11, %r
  %dn0 = fadd float %d4, %d5
  %adn = call float @llvm.fabs.f32(float %dn0)
  %sml = fcmp olt float %adn, 0x3EB0C6F7A0000000
  %dn = select i1 %sml, float 0x3EB0C6F7A0000000, float %dn0
  %rd = call float @llvm.amdgcn.rcp.f32(float %dn)
  %a1 = fmul float %h0, %xb
  %a2 = fmul float %h1, %yb
  %a3 = fadd float %a1, %a2
  %a4 = fadd float %a3, %h2
  %a5 = fmul float %h9, %r
  %ax = fadd float %a4, %a5
  %vx0 = fmul float %ax, %rd
  %vx = fsub float %vx0, %xb
  %b1 = fmul float %h3, %xb
  %b2 = fmul float %h4, %yb
  %b3 = fadd float %b1, %b2
  %b4 = fadd float %b3, %h5
  %b5 = fmul float %h10, %r
  %ay = fadd float %b4, %b5
  %vy0 = fmul float %ay, %rd
  %vy = fsub float %vy0, %yb
  %hx = fmul float %vx, 0.5
  %hy = fmul float %vy, 0.5
  %xbn = fsub float %X, %hx
  %ybn = fsub float %Y, %hy
  %in = add i32 %i, 1
  %more = icmp ult i32 %in, 3
  br i1 %more, label %it, label %done, !llvm.loop !1
done:
  %o0 = insertelement <2 x float> undef, float %vx, i32 0
  %o1 = insertelement <2 x float> %o0, float %vy, i32 1
  ret <2 x float> %o1
}

; {max, min} over the <= 3x3 level-0 cells [cx0, cx1] x [cy0, cy1] (a 6 px tap span: always <= 3 cells per axis)
define internal <2 x float> @q0(<4 x i32> %zm, i32 %cx0, i32 %cx1, i32 %cy0, i32 %cy1) alwaysinline {
entry:
  br label %l
l:
  %i = phi i32 [ 0, %entry ], [ %in, %l ]
  %mx = phi float [ 0.0, %entry ], [ %mxn, %l ]
  %mn = phi float [ 1.0, %entry ], [ %mnn, %l ]
  %iy = lshr i32 %i, 2
  %ix = and i32 %i, 3
  %y0 = add i32 %cy0, %iy
  %x0 = add i32 %cx0, %ix
  %y = call i32 @llvm.smin.i32(i32 %y0, i32 %cy1)
  %x = call i32 @llvm.smin.i32(i32 %x0, i32 %cx1)
  %r0 = mul i32 %y, 480
  %c = add i32 %r0, %x
  %oa = shl i32 %c, 1
  %o = and i32 %oa, -4
  %w = call i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32> %zm, i32 %o, i32 0, i32 0)
  %s0 = and i32 %c, 1
  %s = shl i32 %s0, 4
  %ws = lshr i32 %w, %s
  %v = call float @h2f(i32 %ws)
  %mxn = call float @llvm.maxnum.f32(float %mx, float %v)
  %mnn = call float @llvm.minnum.f32(float %mn, float %v)
  ; i over {0, 1, 2, 4, 5, 6, 8, 9, 10}: (iy, ix) in 3x3
  %i1 = add i32 %i, 1
  %ixe = and i32 %i1, 3
  %skip = icmp eq i32 %ixe, 3
  %i2 = add i32 %i, 2
  %in = select i1 %skip, i32 %i2, i32 %i1
  %more = icmp ult i32 %in, 11
  br i1 %more, label %l, label %done, !llvm.loop !6
done:
  %o1 = insertelement <2 x float> undef, float %mxn, i32 0
  %o2 = insertelement <2 x float> %o1, float %mnn, i32 1
  ret <2 x float> %o2
}

define internal i32 @ph1(ptr addrspace(4) %tbl, i32 %gx, i32 %gy, i32 %tid) alwaysinline {
entry:
  %lx = and i32 %tid, 7
  %ly = lshr i32 %tid, 3
  %gx8 = shl i32 %gx, 3
  %gy8 = shl i32 %gy, 3
  %tx = add i32 %gx8, %lx
  %ty = add i32 %gy8, %ly
  %vt = icmp ult i32 %ty, 135
  br i1 %vt, label %chk, label %out
chk:
  %vz = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 592)
  %pfl = getelementptr i8, ptr addrspace(4) %tbl, i64 752
  %fl = load i32, ptr addrspace(4) %pfl, align 4, !invariant.load !0
  %b1 = and i32 %fl, 2
  %on = icmp ne i32 %b1, 0
  %m3 = call <4 x float> @llvm.amdgcn.s.buffer.load.v4f32(<4 x i32> %vz, i32 48, i32 0)
  %okf = extractelement <4 x float> %m3, i32 2
  %okb = fcmp une float %okf, 0.0
  %run = and i1 %on, %okb
  br i1 %run, label %go, label %wr
go:
  %vf = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 256)
  %za = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 560)
  %zb = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 576)
  %m0 = call <4 x float> @llvm.amdgcn.s.buffer.load.v4f32(<4 x i32> %vz, i32 0, i32 0)
  %m1 = call <4 x float> @llvm.amdgcn.s.buffer.load.v4f32(<4 x i32> %vz, i32 16, i32 0)
  %m2 = call <4 x float> @llvm.amdgcn.s.buffer.load.v4f32(<4 x i32> %vz, i32 32, i32 0)
  %rs = extractelement <4 x float> %m3, i32 0
  %ri = call float @llvm.amdgcn.rcp.f32(float %rs)
  %txf0 = shl i32 %tx, 3
  %tyf0 = shl i32 %ty, 3
  %X0 = uitofp i32 %txf0 to float
  %Y0 = uitofp i32 %tyf0 to float
  %X6 = fadd float %X0, 6.0
  %Y6 = fadd float %Y0, 6.0
  %oby = lshr i32 %ty, 1
  %obx = lshr i32 %tx, 1
  %oby1 = call i32 @llvm.smin.i32(i32 %oby, i32 67)
  %obx1 = call i32 @llvm.smin.i32(i32 %obx, i32 119)
  %lb = mul i32 %tid, 60
  br label %dl
dl:
  ; k = 0: zero, 1: V2, 2..19: block (k - 2) / 2 of the 3x3 (dx fastest), prim (even k) / sec (odd k)
  %k = phi i32 [ 0, %go ], [ %kn, %dnext ]
  %bjx = phi i32 [ -1, %go ], [ %bjxn, %dnext ]
  %bjy = phi i32 [ -1, %go ], [ %bjyn, %dnext ]
  %nd = phi i32 [ 0, %go ], [ %ndn, %dnext ]
  %hiD = phi float [ 0.0, %go ], [ %hiDn, %dnext ]
  %rho = phi float [ 0.0, %go ], [ %rhon, %dnext ]
  %lo = phi float [ 1.0, %go ], [ %lon, %dnext ]
  %mxa = phi float [ 0.0, %go ], [ %mxan, %dnext ]
  %hl = phi float [ 0x7FF0000000000000, %go ], [ %hln, %dnext ]
  %hh = phi float [ 0xFFF0000000000000, %go ], [ %hhn, %dnext ]
  %vl = phi float [ 0x7FF0000000000000, %go ], [ %vln, %dnext ]
  %vh = phi float [ 0xFFF0000000000000, %go ], [ %vhn, %dnext ]
  %isz = icmp eq i32 %k, 0
  %isv2 = icmp eq i32 %k, 1
  %isblk = icmp uge i32 %k, 2
  br i1 %isv2, label %kv2, label %kblk
kv2:
  %vv2 = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 240)
  %v2y0 = lshr i32 %ty, 2
  %v2x0 = lshr i32 %tx, 2
  %v2y = call i32 @llvm.smin.i32(i32 %v2y0, i32 33)
  %v2x = call i32 @llvm.smin.i32(i32 %v2x0, i32 59)
  %v2r = mul i32 %v2y, 60
  %v2i = add i32 %v2r, %v2x
  %v2o = shl i32 %v2i, 2
  %v2w = call i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32> %vv2, i32 %v2o, i32 0, i32 0)
  %v2xs = shl i32 %v2w, 16
  %v2xa = ashr i32 %v2xs, 16
  %v2ya = ashr i32 %v2w, 16
  %v2xf = sitofp i32 %v2xa to float
  %v2yf = sitofp i32 %v2ya to float
  %v2xv = fmul float %v2xf, 4.0
  %v2yv = fmul float %v2yf, 4.0
  br label %kv
kblk:
  br i1 %isz, label %kv, label %kb
kb:
  %kbb = and i32 %k, 1
  %ksec = icmp ne i32 %kbb, 0
  %bbx0 = add i32 %obx1, %bjx
  %bby0 = add i32 %oby1, %bjy
  %bbx1 = call i32 @llvm.smax.i32(i32 %bbx0, i32 0)
  %bby1 = call i32 @llvm.smax.i32(i32 %bby0, i32 0)
  %bbx = call i32 @llvm.smin.i32(i32 %bbx1, i32 119)
  %bby = call i32 @llvm.smin.i32(i32 %bby1, i32 67)
  %bw = call <2 x float> @ldF(<4 x i32> %vf, i32 %bbx, i32 %bby)
  %bd = call <4 x float> @dec(<2 x float> %bw)
  %bpx = extractelement <4 x float> %bd, i32 0
  %bpy = extractelement <4 x float> %bd, i32 1
  %bsx = extractelement <4 x float> %bd, i32 2
  %bsy = extractelement <4 x float> %bd, i32 3
  %bvx = select i1 %ksec, float %bsx, float %bpx
  %bvy = select i1 %ksec, float %bsy, float %bpy
  br label %kv
kv:
  %vx = phi float [ %v2xv, %kv2 ], [ 0.0, %kblk ], [ %bvx, %kb ]
  %vy = phi float [ %v2yv, %kv2 ], [ 0.0, %kblk ], [ %bvy, %kb ]
  %hx = fmul float %vx, 0.5
  %hy = fmul float %vy, 0.5
  ; block vectors: Mx and the bounding box of their half-vectors (for lo)
  %avx = call float @llvm.fabs.f32(float %vx)
  %avy = call float @llvm.fabs.f32(float %vy)
  %av = call float @llvm.maxnum.f32(float %avx, float %avy)
  %mxa1 = call float @llvm.maxnum.f32(float %mxa, float %av)
  %hl1 = call float @llvm.minnum.f32(float %hl, float %hx)
  %hh1 = call float @llvm.maxnum.f32(float %hh, float %hx)
  %vl1 = call float @llvm.minnum.f32(float %vl, float %hy)
  %vh1 = call float @llvm.maxnum.f32(float %vh, float %hy)
  %mxan = select i1 %isblk, float %mxa1, float %mxa
  %hln = select i1 %isblk, float %hl1, float %hl
  %hhn = select i1 %isblk, float %hh1, float %hh
  %vln = select i1 %isblk, float %vl1, float %vl
  %vhn = select i1 %isblk, float %vh1, float %vh
  ; the vector's two windows (A at + v/2, B at - v/2) as cell ranges; a window pair already handled is skipped
  ; (per-lane list of packed keys in LDS: different vectors often hit the same cells)
  %axl = fadd float %X0, %hx
  %axh = fadd float %X6, %hx
  %ayl = fadd float %Y0, %hy
  %ayh = fadd float %Y6, %hy
  %bxl = fsub float %X0, %hx
  %bxh = fsub float %X6, %hx
  %byl = fsub float %Y0, %hy
  %byh = fsub float %Y6, %hy
  %ca0 = call i32 @qcell(float %axl, float 479.0)
  %ca1 = call i32 @qcell(float %axh, float 479.0)
  %ca2 = call i32 @qcell(float %ayl, float 269.0)
  %ca3 = call i32 @qcell(float %ayh, float 269.0)
  %cb0 = call i32 @qcell(float %bxl, float 479.0)
  %cb1 = call i32 @qcell(float %bxh, float 479.0)
  %cb2 = call i32 @qcell(float %byl, float 269.0)
  %cb3 = call i32 @qcell(float %byh, float 269.0)
  %k1a = shl i32 %ca1, 9
  %k2a = shl i32 %ca2, 18
  %k0a = or i32 %ca0, %k1a
  %key0 = or i32 %k0a, %k2a
  %k1b = shl i32 %cb0, 9
  %k2b = shl i32 %cb1, 18
  %k0b = or i32 %ca3, %k1b
  %key1 = or i32 %k0b, %k2b
  %k1c = shl i32 %cb3, 9
  %key2 = or i32 %cb2, %k1c
  br label %dup
dup:
  %j = phi i32 [ 0, %kv ], [ %jn, %dupn ]
  %ju = icmp ult i32 %j, %nd
  br i1 %ju, label %dupc, label %dupe
dupc:
  %j3 = mul i32 %j, 3
  %ja = add i32 %lb, %j3
  %jb = add i32 %ja, 1
  %jc = add i32 %ja, 2
  %w0 = call i32 @li(i32 %ja)
  %w1 = call i32 @li(i32 %jb)
  %w2 = call i32 @li(i32 %jc)
  %e0 = icmp eq i32 %w0, %key0
  %e1 = icmp eq i32 %w1, %key1
  %e2 = icmp eq i32 %w2, %key2
  %e01 = and i1 %e0, %e1
  %eq = and i1 %e01, %e2
  br i1 %eq, label %dnext0, label %dupn
dupn:
  %jn = add i32 %j, 1
  br label %dup
dupe:
  %n3 = mul i32 %nd, 3
  %na = add i32 %lb, %n3
  %nb = add i32 %na, 1
  %nc = add i32 %na, 2
  call void @si(i32 %na, i32 %key0)
  call void @si(i32 %nb, i32 %key1)
  call void @si(i32 %nc, i32 %key2)
  %ndi = add i32 %nd, 1
  br label %ml
ml:
  %m = phi i32 [ 0, %dupe ], [ %mn_, %ml ]
  %ra = phi <2 x float> [ zeroinitializer, %dupe ], [ %r, %ml ]
  %mb = icmp ne i32 %m, 0
  %qx0 = select i1 %mb, i32 %cb0, i32 %ca0
  %qx1 = select i1 %mb, i32 %cb1, i32 %ca1
  %qy0 = select i1 %mb, i32 %cb2, i32 %ca2
  %qy1 = select i1 %mb, i32 %cb3, i32 %ca3
  %zm = select i1 %mb, <4 x i32> %zb, <4 x i32> %za
  %r = call <2 x float> @q0(<4 x i32> %zm, i32 %qx0, i32 %qx1, i32 %qy0, i32 %qy1)
  %mn_ = add i32 %m, 1
  %mmore = icmp ult i32 %mn_, 2
  br i1 %mmore, label %ml, label %md
md:
  %mxA = extractelement <2 x float> %ra, i32 0
  %mnA = extractelement <2 x float> %ra, i32 1
  %mxB = extractelement <2 x float> %r, i32 0
  %mnB = extractelement <2 x float> %r, i32 1
  %hv = call float @llvm.minnum.f32(float %mxA, float %mxB)
  %hiD2 = call float @llvm.maxnum.f32(float %hiD, float %hv)
  %rv = call float @llvm.maxnum.f32(float %mxA, float %mxB)
  %rho2 = call float @llvm.maxnum.f32(float %rho, float %rv)
  %lv = call float @llvm.minnum.f32(float %mnA, float %mnB)
  %lo1 = call float @llvm.minnum.f32(float %lo, float %lv)
  %lo2 = select i1 %isz, float %lo1, float %lo
  br label %dnext0
dnext0:
  %hiDn = phi float [ %hiD, %dupc ], [ %hiD2, %md ]
  %rhon = phi float [ %rho, %dupc ], [ %rho2, %md ]
  %lon = phi float [ %lo, %dupc ], [ %lo2, %md ]
  %ndn = phi i32 [ %nd, %dupc ], [ %ndi, %md ]
  br label %dnext
dnext:
  %kn = add i32 %k, 1
  %kodd = and i32 %kn, 1
  %adv0 = icmp eq i32 %kodd, 0
  %adv1 = icmp uge i32 %kn, 4
  %adv = and i1 %adv0, %adv1
  %bjx1 = add i32 %bjx, 1
  %bwrap = icmp sgt i32 %bjx1, 1
  %bjx2 = select i1 %bwrap, i32 -1, i32 %bjx1
  %bjy1 = add i32 %bjy, 1
  %bjy2 = select i1 %bwrap, i32 %bjy1, i32 %bjy
  %bjxn = select i1 %adv, i32 %bjx2, i32 %bjx
  %bjyn = select i1 %adv, i32 %bjy2, i32 %bjy
  %kmore = icmp ult i32 %kn, 20
  br i1 %kmore, label %dl, label %ebox, !llvm.loop !4
ebox:
  %gg0 = fmul float %mxan, 0.125
  %gg = call float @llvm.maxnum.f32(float %gg0, float 1.0)
  br label %el
el:
  %i = phi i32 [ 0, %ebox ], [ %in, %el ]
  %fin = phi i1 [ true, %ebox ], [ %finn, %el ]
  %exl0 = phi float [ 0x7FF0000000000000, %ebox ], [ %exl0n, %el ]
  %exh0 = phi float [ 0xFFF0000000000000, %ebox ], [ %exh0n, %el ]
  %eyl0 = phi float [ 0x7FF0000000000000, %ebox ], [ %eyl0n, %el ]
  %eyh0 = phi float [ 0xFFF0000000000000, %ebox ], [ %eyh0n, %el ]
  %eb0 = and i32 %i, 1
  %eb1a = lshr i32 %i, 1
  %eb1 = and i32 %eb1a, 1
  %eb0b = icmp ne i32 %eb0, 0
  %eb1b = icmp ne i32 %eb1, 0
  %ehi = icmp uge i32 %i, 4
  %eox = select i1 %eb0b, float 6.5, float 0.5
  %eoy = select i1 %eb1b, float 6.5, float 0.5
  %err = select i1 %ehi, float %rhon, float 0.0
  %epx = fadd float %X0, %eox
  %epy = fadd float %Y0, %eoy
  %e = call <2 x float> @ev(<4 x float> %m0, <4 x float> %m1, <4 x float> %m2, float %ri, float %epx, float %epy, float %err)
  %ex = extractelement <2 x float> %e, i32 0
  %ey = extractelement <2 x float> %e, i32 1
  %aex = call float @llvm.fabs.f32(float %ex)
  %aey = call float @llvm.fabs.f32(float %ey)
  %fx = fcmp olt float %aex, 0x7FF0000000000000
  %fy = fcmp olt float %aey, 0x7FF0000000000000
  %fxy = and i1 %fx, %fy
  %finn = and i1 %fin, %fxy
  %exl0n = call float @llvm.minnum.f32(float %exl0, float %ex)
  %exh0n = call float @llvm.maxnum.f32(float %exh0, float %ex)
  %eyl0n = call float @llvm.minnum.f32(float %eyl0, float %ey)
  %eyh0n = call float @llvm.maxnum.f32(float %eyh0, float %ey)
  %in = add i32 %i, 1
  %emore = icmp ult i32 %in, 8
  br i1 %emore, label %el, label %eqs, !llvm.loop !5
eqs:
  %exla = fmul float %exl0n, 0.5
  %exl = fsub float %exla, 1.0
  %exha = fmul float %exh0n, 0.5
  %exh = fadd float %exha, 1.0
  %eyla = fmul float %eyl0n, 0.5
  %eyl = fsub float %eyla, 1.0
  %eyha = fmul float %eyh0n, 0.5
  %eyh = fadd float %eyha, 1.0
  ; general queries: j = 0 / 1: lo box A / B (min), 2 / 3: e box A / B (max; only with finite e)
  %nqe = select i1 %finn, i32 4, i32 2
  br label %eql
eql:
  %jq = phi i32 [ 0, %eqs ], [ %jqn, %eql ]
  %lq = phi float [ %lon, %eqs ], [ %lqn, %eql ]
  %hE = phi float [ 1.0, %eqs ], [ %hEn, %eql ]
  %jm0 = and i32 %jq, 1
  %jmb = icmp ne i32 %jm0, 0
  %je = icmp uge i32 %jq, 2
  ; lo box: A [X0 + hl - g, X6 + hh + g], B [X0 - hh - g, X6 - hl + g] (y alike)
  %lax0 = fadd float %X0, %hln
  %lax = fsub float %lax0, %gg
  %lbx0 = fsub float %X0, %hhn
  %lbx = fsub float %lbx0, %gg
  %lah0 = fadd float %X6, %hhn
  %lah = fadd float %lah0, %gg
  %lbh0 = fsub float %X6, %hln
  %lbh = fadd float %lbh0, %gg
  %lay0 = fadd float %Y0, %vln
  %lay = fsub float %lay0, %gg
  %lby0 = fsub float %Y0, %vhn
  %lby = fsub float %lby0, %gg
  %layh0 = fadd float %Y6, %vhn
  %layh = fadd float %layh0, %gg
  %lbyh0 = fsub float %Y6, %vln
  %lbyh = fadd float %lbyh0, %gg
  ; e box: A [X0 + exl, X6 + exh], B [X0 - exh, X6 - exl]
  %eax = fadd float %X0, %exl
  %eah = fadd float %X6, %exh
  %eay = fadd float %Y0, %eyl
  %eayh = fadd float %Y6, %eyh
  %ebx = fsub float %X0, %exh
  %ebh = fsub float %X6, %exl
  %eby = fsub float %Y0, %eyh
  %ebyh = fsub float %Y6, %eyl
  %qxl0 = select i1 %jmb, float %lbx, float %lax
  %qxh0 = select i1 %jmb, float %lbh, float %lah
  %qyl0 = select i1 %jmb, float %lby, float %lay
  %qyh0 = select i1 %jmb, float %lbyh, float %layh
  %qxl1 = select i1 %jmb, float %ebx, float %eax
  %qxh1 = select i1 %jmb, float %ebh, float %eah
  %qyl1 = select i1 %jmb, float %eby, float %eay
  %qyh1 = select i1 %jmb, float %ebyh, float %eayh
  %qxl = select i1 %je, float %qxl1, float %qxl0
  %qxh = select i1 %je, float %qxh1, float %qxh0
  %qyl = select i1 %je, float %qyl1, float %qyl0
  %qyh = select i1 %je, float %qyh1, float %qyh0
  %er = call <2 x float> @query(<4 x i32> %za, <4 x i32> %zb, <4 x i32> %vz, i32 %jm0, float %qxl, float %qxh, float %qyl, float %qyh)
  %erx = extractelement <2 x float> %er, i32 0
  %ern = extractelement <2 x float> %er, i32 1
  %hE1 = call float @llvm.minnum.f32(float %hE, float %erx)
  %hEn = select i1 %je, float %hE1, float %hE
  %lq1 = call float @llvm.minnum.f32(float %lq, float %ern)
  %lqn = select i1 %je, float %lq, float %lq1
  %jqn = add i32 %jq, 1
  %jmore = icmp ult i32 %jqn, %nqe
  br i1 %jmore, label %eql, label %gate
gate:
  %hEf = select i1 %finn, float %hEn, float 0.0
  %hi = call float @llvm.maxnum.f32(float %hiDn, float %hEf)
  %hm = call float @llvm.maxnum.f32(float %hi, float 0x3E10000000000000)
  %lm = call float @llvm.maxnum.f32(float %lqn, float 0x3E10000000000000)
  %lh = call float @llvm.log2.f32(float %hm)
  %ll = call float @llvm.log2.f32(float %lm)
  %lt3 = fadd float %ll, 0x3FD3333340000000
  %gt = fcmp ogt float %lh, %lt3
  %nfin = xor i1 %finn, true
  %g = or i1 %nfin, %gt
  br label %wr
wr:
  %gv = phi i1 [ false, %chk ], [ %g, %gate ]
  %gb = zext i1 %gv to i8
  %row = mul i32 %ty, 240
  %gi = add i32 %row, %tx
  %go8 = add i32 %gi, 528384
  call void @llvm.amdgcn.raw.buffer.store.i8(i8 %gb, <4 x i32> %vz, i32 %go8, i32 0, i32 0)
  br label %out
out:
  ret i32 1
}

declare <4 x float> @llvm.fabs.v4f32(<4 x float>)

define amdgpu_cs void @main(ptr addrspace(4) inreg %tbl, i32 inreg %gx, i32 inreg %gy, i32 %tid) #0 {
  %a = call i32 @ph1(ptr addrspace(4) %tbl, i32 %gx, i32 %gy, i32 %tid)
  ret void
}

attributes #0 = { "amdgpu-flat-work-group-size"="64,64" "denormal-fp-math-f32"="preserve-sign,preserve-sign" }
!0 = !{}
!1 = distinct !{!1, !2}
!2 = !{!"llvm.loop.unroll.disable"}
!3 = distinct !{!3, !2}
!4 = distinct !{!4, !2}
!5 = distinct !{!5, !2}
!6 = distinct !{!6, !2}
