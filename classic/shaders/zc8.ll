; user_sgprs=2
; tgid_y=1
; zc8 (ZCAM mode 2, 2.36 canvas tier only): the ZCHEAP depth rule h2 + cp + zq + raw, policy D3, with the gate gate8, as
; one pass AFTER warp8z and BEFORE rcas8 that rewrites the scanout T#out in place. Model / formula table:
; E:/ngfg/port/scan/zc8/zc8ref.py run_gpu (GPU form of zcheap/zk.py; bit-checked on the host: zc8/bitcheck_zc8.py).
; Dispatch 240 x 135 groups of 8x8 lanes, lane = output px (x = 8 gx + tid % 8, y = 8 gy + tid / 8). Each lane reads and
; writes ONLY its own px of T#out (one image.load, one image.store at (x, y)). The 2x2 decision is made at the quad's
; top-left px and applied per px: the 4 lanes of a quad compute it redundantly (same inputs, same result; no LDS).
; table (the slot's 2.36 table): +0x00 T#prev = A, +0x20 T#cur = B, +0x40 T#out, +0x60 S# (bilinear, clamp, unnorm.),
;   +0xF0 V#V2 (60x34 int16 x2, L2 px), +0x100 V#F cur, +0x110 V#F prev (120x68 packed), +0x230 V#ZA, +0x240 V#ZB
;   (480x270 FP16 near depth of A / B, larger = nearer, 0 = far), +0x250 V#ZCW = the ZCAM work region: +0 the model,
;   16 floats {H[9] row-major, t[3], rs, inl, ok, 0} (x_A ~ H x_B + (rho / rs) t, 1920x1080 px), +0x1000 + 8 g warp8z's
;   stat_w > .5 bits, +0x41000 + 8 g warp8z's cut | hud | marker bits (g = gy * 240 + gx, bit = lane), +0x2F0 flags dword
;   (bit 0 = F prev is the previous pair's field: else the dynamic-object clause is off; bit 1 = model present).
; Model not present (bit 1 clear) or ok == 0: every group returns before any store (output = warp8z's, bit for bit).
; Depth taps: NaN -> 0, clamped [0, 1]; log2 of max(z, 2^-30). e (static vector of depth rho at the px centre): 3 fixed-
; point steps v = H(x_B) - x_B, x_B = p - v / 2, |den| < 1e-6 -> 1e-6, rcp (no float division). sqrt: |v - e| and |e| per static
; test, |d| and |pv| of the dynamic clause. Phases (s.barrier between, LDS = reductions only):
;   ph0 flags / ok   ph1 field vectors D of the tile + each lane's quad state (2.36's vector state recomputed from F as
;   warp8t: coh, bilinear vector, 4 corners -> layers at v = 0, of the vector, of the corners)   ph2 gate taps of D
;   ph3 per-vector bound   ph4 8 e evaluations   ph5 e box taps   ph6 gate   ph7 the rule (9 candidates) + the px.
; GATE gate8 (conservative): hi = max over D (zero, V2, prim / sec of the 3x3 blocks around the tile's block = every
; candidate and 2.36 corner) of min(max qA over the cells of the deciding px + v/2, max qB over - v/2), and of the same
; over the box of e at the tile's 4 corner deciding px x {rho 0, rho_hi} + 1 px (rho_hi = max of every D tap);
; lo = min over the quads of min(layer at 0, coh ? layer of the bilinear vector : layer of the 4 corners) (<= zcur for
; either stat_w); run iff box not finite / > 192 cells, or log2(hi) > log2(lo) + .3.
; ASSUMPTION of the gate (GUESS, as zcheap/zk.py gate_map): e(p, rho) is monotone in rho per axis on [0, rho_hi] and
; near-affine in p over the 6 px of a tile, so the 8 evaluations + 1 px bound every e candidate's taps. Brute force on
; the check frames: zc8/mono_check.py (e at 8 depths per tile at all 16 deciding px).
target triple = "amdgcn--"
declare <4 x float> @llvm.amdgcn.image.sample.lz.2d.v4f32.f32(i32 immarg, float, float, <8 x i32>, <4 x i32>, i1 immarg, i32 immarg, i32 immarg)
declare <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 immarg, i32, i32, <8 x i32>, i32 immarg, i32 immarg)
declare void @llvm.amdgcn.image.store.2d.v4f32.i32(<4 x float>, i32 immarg, i32, i32, <8 x i32>, i32 immarg, i32 immarg)
declare <2 x float> @llvm.amdgcn.raw.buffer.load.v2f32(<4 x i32>, i32, i32, i32 immarg)
declare i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32>, i32, i32, i32 immarg)
declare <4 x float> @llvm.amdgcn.s.buffer.load.v4f32(<4 x i32>, i32, i32 immarg)
declare <2 x i32> @llvm.amdgcn.s.buffer.load.v2i32(<4 x i32>, i32, i32 immarg)
declare float @llvm.amdgcn.rcp.f32(float)
declare void @llvm.amdgcn.s.barrier()
declare float @llvm.floor.f32(float)
declare float @llvm.fabs.f32(float)
declare float @llvm.maxnum.f32(float, float)
declare float @llvm.minnum.f32(float, float)
declare float @llvm.log2.f32(float)
declare float @llvm.sqrt.f32(float)
declare i32 @llvm.smax.i32(i32, i32)
declare i32 @llvm.smin.i32(i32, i32)

; LDS (i32 slots): [0..39] D vectors (x, y), [40..79] per (vector, map) max, [80] hi_d, [81] rho_hi, [82] box max A,
; [83] box max B, [84] lo, [85] box open, [88..103] e (x, y) x 8, [104..167] layer at 0, [168..231] layer of the
; bilinear vector, [232..295] layer of the corners, [296..359] coh (per lane, its quad's top-left px). Depth values are
; >= +0, so the float bits order like u32 (atomic umax / umin).
@lds = internal addrspace(3) global [360 x i32] undef, align 16

define internal void @bar() alwaysinline {
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  ret void
}

define internal float @lf(i32 %i) alwaysinline {
  %p = getelementptr [360 x i32], ptr addrspace(3) @lds, i32 0, i32 %i
  %v = load float, ptr addrspace(3) %p, align 4
  ret float %v
}

define internal void @sf(i32 %i, float %v) alwaysinline {
  %p = getelementptr [360 x i32], ptr addrspace(3) @lds, i32 0, i32 %i
  store float %v, ptr addrspace(3) %p, align 4
  ret void
}

define internal void @si(i32 %i, i32 %v) alwaysinline {
  %p = getelementptr [360 x i32], ptr addrspace(3) @lds, i32 0, i32 %i
  store i32 %v, ptr addrspace(3) %p, align 4
  ret void
}

define internal void @amax(i32 %i, float %v) alwaysinline {
  %p = getelementptr [360 x i32], ptr addrspace(3) @lds, i32 0, i32 %i
  %b = bitcast float %v to i32
  %o = atomicrmw umax ptr addrspace(3) %p, i32 %b syncscope("workgroup") monotonic, align 4
  ret void
}

define internal void @amin(i32 %i, float %v) alwaysinline {
  %p = getelementptr [360 x i32], ptr addrspace(3) @lds, i32 0, i32 %i
  %b = bitcast float %v to i32
  %o = atomicrmw umin ptr addrspace(3) %p, i32 %b syncscope("workgroup") monotonic, align 4
  ret void
}

define internal <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 %o) alwaysinline {
  %p = getelementptr i8, ptr addrspace(4) %tbl, i64 %o
  %v = load <4 x i32>, ptr addrspace(4) %p, align 16, !invariant.load !0
  ret <4 x i32> %v
}

define internal <8 x i32> @tsh(ptr addrspace(4) %tbl, i64 %o) alwaysinline {
  %p = getelementptr i8, ptr addrspace(4) %tbl, i64 %o
  %v = load <8 x i32>, ptr addrspace(4) %p, align 32, !invariant.load !0
  ret <8 x i32> %v
}

; packed F word of block (ix, iy) (both already in range)
define internal <2 x float> @ldF(<4 x i32> %vf, i32 %ix, i32 %iy) alwaysinline {
  %r = mul i32 %iy, 120
  %i = add i32 %r, %ix
  %o = shl i32 %i, 3
  %v = call <2 x float> @llvm.amdgcn.raw.buffer.load.v2f32(<4 x i32> %vf, i32 %o, i32 0, i32 0)
  ret <2 x float> %v
}

; packed word -> {prim x, prim y, sec x, sec y} (zw.decode_blocks)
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

; 8x8 sub-corner (qx, qy) in {0..3}^2 of the 2x2 loaded blocks (vcfg_warp._eval_sub_corner)
define internal <2 x float> @subc(<2 x float> %r00, <2 x float> %r10, <2 x float> %r01, <2 x float> %r11, i32 %qx, i32 %qy) alwaysinline {
  %ux = icmp sge i32 %qx, 2
  %uy = icmp sge i32 %qy, 2
  %rt = select i1 %ux, <2 x float> %r10, <2 x float> %r00
  %rb = select i1 %ux, <2 x float> %r11, <2 x float> %r01
  %raw = select i1 %uy, <2 x float> %rb, <2 x float> %rt
  %qxa = and i32 %qx, 1
  %qya = and i32 %qy, 1
  %qys = shl i32 %qya, 1
  %qb = or i32 %qxa, %qys
  %x = extractelement <2 x float> %raw, i32 0
  %bx = bitcast float %x to i32
  %m = and i32 %bx, 15
  %mm = lshr i32 %m, %qb
  %u2 = and i32 %mm, 1
  %use2 = icmp ne i32 %u2, 0
  %d = call <4 x float> @dec(<2 x float> %raw)
  %ps = shufflevector <4 x float> %d, <4 x float> undef, <2 x i32> <i32 0, i32 1>
  %ss = shufflevector <4 x float> %d, <4 x float> undef, <2 x i32> <i32 2, i32 3>
  %v = select i1 %use2, <2 x float> %ss, <2 x float> %ps
  ret <2 x float> %v
}

; 480x270 cell index of a full-res coordinate: floor((x + .5) / 4), clamped in float (NaN -> 0)
define internal i32 @qcell(float %x, float %hi) alwaysinline {
  %a = fadd float %x, 0.5
  %b = fmul float %a, 0.25
  %f = call float @llvm.floor.f32(float %b)
  %m = call float @llvm.maxnum.f32(float %f, float 0.0)
  %c = call float @llvm.minnum.f32(float %m, float %hi)
  %i = fptosi float %c to i32
  ret i32 %i
}

; raw near depth of cell (ix, iy): FP16, NaN -> 0, clamped [0, 1], +0
define internal float @qtc(<4 x i32> %vz, i32 %ix, i32 %iy) alwaysinline {
  %r = mul i32 %iy, 480
  %i = add i32 %r, %ix
  %o0 = shl i32 %i, 1
  %o = and i32 %o0, -4
  %w = call i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32> %vz, i32 %o, i32 0, i32 0)
  %s0 = and i32 %i, 1
  %s = shl i32 %s0, 4
  %ws = lshr i32 %w, %s
  %h = trunc i32 %ws to i16
  %hf = bitcast i16 %h to half
  %f = fpext half %hf to float
  %a = call float @llvm.maxnum.f32(float %f, float 0.0)
  %b = call float @llvm.minnum.f32(float %a, float 1.0)
  %c = fadd float %b, 0.0
  ret float %c
}

define internal float @qt(<4 x i32> %vz, float %x, float %y) alwaysinline {
  %ix = call i32 @qcell(float %x, float 479.0)
  %iy = call i32 @qcell(float %y, float 269.0)
  %z = call float @qtc(<4 x i32> %vz, i32 %ix, i32 %iy)
  ret float %z
}

; layer of vector v at (X, Y): min(qA(p + v/2), qB(p - v/2)), raw
define internal float @lay(<4 x i32> %za, <4 x i32> %zb, float %X, float %Y, float %vx, float %vy) alwaysinline {
  %hx = fmul float %vx, 0.5
  %hy = fmul float %vy, 0.5
  %xa = fadd float %X, %hx
  %ya = fadd float %Y, %hy
  %xb = fsub float %X, %hx
  %yb = fsub float %Y, %hy
  %a = call float @qt(<4 x i32> %za, float %xa, float %ya)
  %b = call float @qt(<4 x i32> %zb, float %xb, float %yb)
  %m = call float @llvm.minnum.f32(float %a, float %b)
  ret float %m
}

define internal float @lz(float %z) alwaysinline {
  %m = call float @llvm.maxnum.f32(float %z, float 0x3E10000000000000)
  %l = call float @llvm.log2.f32(float %m)
  ret float %l
}

define internal float @nrm(float %x, float %y) alwaysinline {
  %a = fmul float %x, %x
  %b = fmul float %y, %y
  %c = fadd float %a, %b
  %s = call float @llvm.sqrt.f32(float %c)
  ret float %s
}

; static vector of raw depth rho at mid px centre (X, Y) (zc8ref.e_vec 'px', NIT 3)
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

; ---------------------------------------------------------------- ph0: model present and ok (uniform)
define internal i32 @ph0(ptr addrspace(4) %tbl) alwaysinline {
  %pfl = getelementptr i8, ptr addrspace(4) %tbl, i64 752
  %fl = load i32, ptr addrspace(4) %pfl, align 4, !invariant.load !0
  %b1 = and i32 %fl, 2
  %on = icmp ne i32 %b1, 0
  %vz = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 592)
  %m3 = call <4 x float> @llvm.amdgcn.s.buffer.load.v4f32(<4 x i32> %vz, i32 48, i32 0)
  %ok = extractelement <4 x float> %m3, i32 2
  %okb = fcmp une float %ok, 0.0
  %r = and i1 %on, %okb
  %ri = zext i1 %r to i32
  ret i32 %ri
}

; ---------------------------------------------------------------- ph1: init, D vectors, quad state
define internal void @ph1(ptr addrspace(4) %tbl, i32 %gx, i32 %gy, i32 %tid) alwaysinline {
entry:
  %vf = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 256)
  %vfp = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 272)
  %za = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 560)
  %zb = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 576)
  ; reductions: [40..85] = 0, lo [84] = +inf
  %ini = icmp ult i32 %tid, 46
  br i1 %ini, label %init, label %dvec0
init:
  %ii = add i32 %tid, 40
  %islo = icmp eq i32 %tid, 44
  %iv = select i1 %islo, i32 2139095040, i32 0
  call void @si(i32 %ii, i32 %iv)
  br label %dvec0
dvec0:
  %isd = icmp ult i32 %tid, 20
  br i1 %isd, label %dvec, label %quad
dvec:
  %is0 = icmp eq i32 %tid, 0
  %is1 = icmp eq i32 %tid, 1
  br i1 %is1, label %dv2, label %dblk
dv2:
  %vv2 = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 240)
  %v2y0 = lshr i32 %gy, 2
  %v2x0 = lshr i32 %gx, 2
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
  br label %dst
dblk:
  %tm = add i32 %tid, -2
  %tmc = call i32 @llvm.smax.i32(i32 %tm, i32 0)
  %j = lshr i32 %tmc, 1
  %sel = and i32 %tmc, 1
  %j3 = udiv i32 %j, 3
  %j3m = mul i32 %j3, 3
  %jx = sub i32 %j, %j3m
  %oby = lshr i32 %gy, 1
  %obx = lshr i32 %gx, 1
  %by0 = add i32 %oby, %j3
  %bx0 = add i32 %obx, %jx
  %by1 = add i32 %by0, -1
  %bx1 = add i32 %bx0, -1
  %by2 = call i32 @llvm.smax.i32(i32 %by1, i32 0)
  %bx2 = call i32 @llvm.smax.i32(i32 %bx1, i32 0)
  %by3 = call i32 @llvm.smin.i32(i32 %by2, i32 67)
  %bx3 = call i32 @llvm.smin.i32(i32 %bx2, i32 119)
  %dw = call <2 x float> @ldF(<4 x i32> %vf, i32 %bx3, i32 %by3)
  %dd = call <4 x float> @dec(<2 x float> %dw)
  %dsec = icmp ne i32 %sel, 0
  %dpx = extractelement <4 x float> %dd, i32 0
  %dpy = extractelement <4 x float> %dd, i32 1
  %dsx = extractelement <4 x float> %dd, i32 2
  %dsy = extractelement <4 x float> %dd, i32 3
  %dvx0 = select i1 %dsec, float %dsx, float %dpx
  %dvy0 = select i1 %dsec, float %dsy, float %dpy
  %dvx = select i1 %is0, float 0.0, float %dvx0
  %dvy = select i1 %is0, float 0.0, float %dvy0
  br label %dst
dst:
  %vx = phi float [ %v2xv, %dv2 ], [ %dvx, %dblk ]
  %vy = phi float [ %v2yv, %dv2 ], [ %dvy, %dblk ]
  %i2 = shl i32 %tid, 1
  call void @sf(i32 %i2, float %vx)
  %i2y = add i32 %i2, 1
  call void @sf(i32 %i2y, float %vy)
  br label %quad
quad:
  ; 2.36's vector state at the quad's top-left px (warpzw.py:57-121, t = .5)
  %lx = and i32 %tid, 7
  %ly = lshr i32 %tid, 3
  %lxq = and i32 %lx, 6
  %lyq = and i32 %ly, 6
  %gx8 = shl i32 %gx, 3
  %gy8 = shl i32 %gy, 3
  %xq = add i32 %gx8, %lxq
  %yq = add i32 %gy8, %lyq
  %X = uitofp i32 %xq to float
  %Y = uitofp i32 %yq to float
  %cbx0 = lshr i32 %xq, 4
  %cby0 = lshr i32 %yq, 4
  %cbx = call i32 @llvm.smin.i32(i32 %cbx0, i32 119)
  %cby = call i32 @llvm.smin.i32(i32 %cby0, i32 67)
  %fc = call <2 x float> @ldF(<4 x i32> %vf, i32 %cbx, i32 %cby)
  %fcx = extractelement <2 x float> %fc, i32 0
  %fcy = extractelement <2 x float> %fc, i32 1
  %u = fadd float %X, 0.5
  %v = fadd float %Y, 0.5
  %ub0 = fadd float %u, %fcx
  %vb0 = fadd float %v, %fcy
  %ub1 = fmul float %ub0, 0.0625
  %vb1 = fmul float %vb0, 0.0625
  %ubi = fptosi float %ub1 to i32
  %vbi = fptosi float %vb1 to i32
  %ubx0 = call i32 @llvm.smax.i32(i32 %ubi, i32 0)
  %uby0 = call i32 @llvm.smax.i32(i32 %vbi, i32 0)
  %ubx = call i32 @llvm.smin.i32(i32 %ubx0, i32 119)
  %uby = call i32 @llvm.smin.i32(i32 %uby0, i32 67)
  %fp = call <2 x float> @ldF(<4 x i32> %vfp, i32 %ubx, i32 %uby)
  %fpx = extractelement <2 x float> %fp, i32 0
  %fpy = extractelement <2 x float> %fp, i32 1
  %axq = fsub float %fcx, %fpx
  %ayq = fsub float %fcy, %fpy
  %afcx = call float @llvm.fabs.f32(float %fcx)
  %afcy = call float @llvm.fabs.f32(float %fcy)
  %afpx = call float @llvm.fabs.f32(float %fpx)
  %afpy = call float @llvm.fabs.f32(float %fpy)
  %vmc = fadd float %afcx, %afcy
  %vmp = fadd float %afpx, %afpy
  %vmin = call float @llvm.minnum.f32(float %vmc, float %vmp)
  %dt1 = fmul float %fcx, %fpx
  %dt2 = fmul float %fcy, %fpy
  %dot = fadd float %dt1, %dt2
  %q1 = fcmp ogt float %dot, 0.0
  %q2 = fcmp ogt float %vmin, 2.0
  %aax = call float @llvm.fabs.f32(float %axq)
  %aay = call float @llvm.fabs.f32(float %ayq)
  %am = fadd float %aax, %aay
  %vml = fmul float %vmin, 1.25
  %q3 = fcmp ole float %am, %vml
  %q12 = and i1 %q1, %q2
  %qok = and i1 %q12, %q3
  %dqx0 = fmul float %axq, -0.125
  %dqy0 = fmul float %ayq, -0.125
  %dqx1 = call float @llvm.maxnum.f32(float %dqx0, float -4.0)
  %dqy1 = call float @llvm.maxnum.f32(float %dqy0, float -4.0)
  %dqx2 = call float @llvm.minnum.f32(float %dqx1, float 4.0)
  %dqy2 = call float @llvm.minnum.f32(float %dqy1, float 4.0)
  %dqx = select i1 %qok, float %dqx2, float 0.0
  %dqy = select i1 %qok, float %dqy2, float 0.0
  %xfs = fadd float %X, %dqx
  %yfs = fadd float %Y, %dqy
  %fbx0 = fmul float %xfs, 0.0625
  %fby0 = fmul float %yfs, 0.0625
  %fbx = fsub float %fbx0, 0.46875
  %fby = fsub float %fby0, 0.46875
  %flx = call float @llvm.floor.f32(float %fbx)
  %fly = call float @llvm.floor.f32(float %fby)
  %wx0 = fsub float %fbx, %flx
  %wy0 = fsub float %fby, %fly
  %ixr = fptosi float %flx to i32
  %iyr = fptosi float %fly to i32
  %ixr1 = add i32 %ixr, 1
  %iyr1 = add i32 %iyr, 1
  %ix0a = call i32 @llvm.smax.i32(i32 %ixr, i32 0)
  %ix0 = call i32 @llvm.smin.i32(i32 %ix0a, i32 119)
  %ix1a = call i32 @llvm.smax.i32(i32 %ixr1, i32 0)
  %ix1 = call i32 @llvm.smin.i32(i32 %ix1a, i32 119)
  %iy0a = call i32 @llvm.smax.i32(i32 %iyr, i32 0)
  %iy0 = call i32 @llvm.smin.i32(i32 %iy0a, i32 67)
  %iy1a = call i32 @llvm.smax.i32(i32 %iyr1, i32 0)
  %iy1 = call i32 @llvm.smin.i32(i32 %iy1a, i32 67)
  %r00 = call <2 x float> @ldF(<4 x i32> %vf, i32 %ix0, i32 %iy0)
  %r10 = call <2 x float> @ldF(<4 x i32> %vf, i32 %ix1, i32 %iy0)
  %r01 = call <2 x float> @ldF(<4 x i32> %vf, i32 %ix0, i32 %iy1)
  %r11 = call <2 x float> @ldF(<4 x i32> %vf, i32 %ix1, i32 %iy1)
  %e00 = extractelement <2 x float> %r00, i32 0
  %e10 = extractelement <2 x float> %r10, i32 0
  %e01 = extractelement <2 x float> %r01, i32 0
  %e11 = extractelement <2 x float> %r11, i32 0
  %k00 = bitcast float %e00 to i32
  %k10 = bitcast float %e10 to i32
  %k01 = bitcast float %e01 to i32
  %k11 = bitcast float %e11 to i32
  %ko1 = or i32 %k00, %k10
  %ko2 = or i32 %k01, %k11
  %ko = or i32 %ko1, %ko2
  %km = and i32 %ko, 15
  %split = icmp ne i32 %km, 0
  %fx80 = fmul float %wx0, 2.0
  %fy80 = fmul float %wy0, 2.0
  %fx8 = fadd float %fx80, 0.5
  %fy8 = fadd float %fy80, 0.5
  %ffx = call float @llvm.floor.f32(float %fx8)
  %ffy = call float @llvm.floor.f32(float %fy8)
  %wx8 = fsub float %fx8, %ffx
  %wy8 = fsub float %fy8, %ffy
  %sx = fptosi float %ffx to i32
  %sy = fptosi float %ffy to i32
  %sx1 = add i32 %sx, 1
  %sy1 = add i32 %sy, 1
  %s00 = call <2 x float> @subc(<2 x float> %r00, <2 x float> %r10, <2 x float> %r01, <2 x float> %r11, i32 %sx, i32 %sy)
  %s10 = call <2 x float> @subc(<2 x float> %r00, <2 x float> %r10, <2 x float> %r01, <2 x float> %r11, i32 %sx1, i32 %sy)
  %s01 = call <2 x float> @subc(<2 x float> %r00, <2 x float> %r10, <2 x float> %r01, <2 x float> %r11, i32 %sx, i32 %sy1)
  %s11 = call <2 x float> @subc(<2 x float> %r00, <2 x float> %r10, <2 x float> %r01, <2 x float> %r11, i32 %sx1, i32 %sy1)
  %f00 = select i1 %split, <2 x float> %s00, <2 x float> %r00
  %f10 = select i1 %split, <2 x float> %s10, <2 x float> %r10
  %f01 = select i1 %split, <2 x float> %s01, <2 x float> %r01
  %f11 = select i1 %split, <2 x float> %s11, <2 x float> %r11
  %wx = select i1 %split, float %wx8, float %wx0
  %wy = select i1 %split, float %wy8, float %wy0
  %f00x = extractelement <2 x float> %f00, i32 0
  %f00y = extractelement <2 x float> %f00, i32 1
  %f10x = extractelement <2 x float> %f10, i32 0
  %f10y = extractelement <2 x float> %f10, i32 1
  %f01x = extractelement <2 x float> %f01, i32 0
  %f01y = extractelement <2 x float> %f01, i32 1
  %f11x = extractelement <2 x float> %f11, i32 0
  %f11y = extractelement <2 x float> %f11, i32 1
  %mxa = call float @llvm.maxnum.f32(float %f00x, float %f10x)
  %mxb = call float @llvm.maxnum.f32(float %f01x, float %f11x)
  %mxx = call float @llvm.maxnum.f32(float %mxa, float %mxb)
  %mya = call float @llvm.maxnum.f32(float %f00y, float %f10y)
  %myb = call float @llvm.maxnum.f32(float %f01y, float %f11y)
  %mxy = call float @llvm.maxnum.f32(float %mya, float %myb)
  %nxa = call float @llvm.minnum.f32(float %f00x, float %f10x)
  %nxb = call float @llvm.minnum.f32(float %f01x, float %f11x)
  %nnx = call float @llvm.minnum.f32(float %nxa, float %nxb)
  %nya = call float @llvm.minnum.f32(float %f00y, float %f10y)
  %nyb = call float @llvm.minnum.f32(float %f01y, float %f11y)
  %nny = call float @llvm.minnum.f32(float %nya, float %nyb)
  %spx = fsub float %mxx, %nnx
  %spy = fsub float %mxy, %nny
  %spr = call float @llvm.maxnum.f32(float %spx, float %spy)
  %amxx = call float @llvm.fabs.f32(float %mxx)
  %annx = call float @llvm.fabs.f32(float %nnx)
  %amxy = call float @llvm.fabs.f32(float %mxy)
  %anny = call float @llvm.fabs.f32(float %nny)
  %vm4a = call float @llvm.maxnum.f32(float %amxx, float %annx)
  %vm4b = call float @llvm.maxnum.f32(float %amxy, float %anny)
  %vm4 = fadd float %vm4a, %vm4b
  %ct0 = fmul float %vm4, 0.125
  %ct = call float @llvm.maxnum.f32(float %ct0, float 2.0)
  %coh = fcmp ole float %spr, %ct
  %iwx = fsub float 1.0, %wx
  %iwy = fsub float 1.0, %wy
  %w00 = fmul float %iwx, %iwy
  %w10 = fmul float %wx, %iwy
  %w01 = fmul float %iwx, %wy
  %w11 = fmul float %wx, %wy
  %bx1a = fmul float %f00x, %w00
  %bx1b = fmul float %f10x, %w10
  %qbx1 = fadd float %bx1a, %bx1b
  %bx2a = fmul float %f01x, %w01
  %bx2b = fmul float %f11x, %w11
  %qbx2 = fadd float %bx2a, %bx2b
  %vbx = fadd float %qbx1, %qbx2
  %by1a = fmul float %f00y, %w00
  %by1b = fmul float %f10y, %w10
  %by1s = fadd float %by1a, %by1b
  %by2a = fmul float %f01y, %w01
  %by2b = fmul float %f11y, %w11
  %by2s = fadd float %by2a, %by2b
  %vby = fadd float %by1s, %by2s
  br label %lyl
lyl:
  ; layers of {0, the bilinear vector, f00, f10, f01, f11}
  %k = phi i32 [ 0, %quad ], [ %kn, %lyl ]
  %z4p = phi float [ 1.0, %quad ], [ %z4n, %lyl ]
  %zstp = phi float [ 0.0, %quad ], [ %zstn, %lyl ]
  %zmvp = phi float [ 0.0, %quad ], [ %zmvn, %lyl ]
  %c1 = icmp eq i32 %k, 1
  %c2 = icmp eq i32 %k, 2
  %c3 = icmp eq i32 %k, 3
  %c4 = icmp eq i32 %k, 4
  %c5 = icmp eq i32 %k, 5
  %sx5 = select i1 %c5, float %f11x, float 0.0
  %sy5 = select i1 %c5, float %f11y, float 0.0
  %sx4 = select i1 %c4, float %f01x, float %sx5
  %sy4 = select i1 %c4, float %f01y, float %sy5
  %sx3 = select i1 %c3, float %f10x, float %sx4
  %sy3 = select i1 %c3, float %f10y, float %sy4
  %sx2 = select i1 %c2, float %f00x, float %sx3
  %sy2 = select i1 %c2, float %f00y, float %sy3
  %lvx = select i1 %c1, float %vbx, float %sx2
  %lvy = select i1 %c1, float %vby, float %sy2
  %lyv = call float @lay(<4 x i32> %za, <4 x i32> %zb, float %X, float %Y, float %lvx, float %lvy)
  %is0k = icmp eq i32 %k, 0
  %cor = icmp uge i32 %k, 2
  %z4m = call float @llvm.minnum.f32(float %z4p, float %lyv)
  %z4n = select i1 %cor, float %z4m, float %z4p
  %zstn = select i1 %is0k, float %lyv, float %zstp
  %zmvn = select i1 %c1, float %lyv, float %zmvp
  %kn = add i32 %k, 1
  %km6 = icmp ult i32 %kn, 6
  br i1 %km6, label %lyl, label %lyd, !llvm.loop !3
lyd:
  %o1 = add i32 %tid, 104
  call void @sf(i32 %o1, float %zstn)
  %o2 = add i32 %tid, 168
  call void @sf(i32 %o2, float %zmvn)
  %o3 = add i32 %tid, 232
  call void @sf(i32 %o3, float %z4n)
  %o4 = add i32 %tid, 296
  %cohf = select i1 %coh, float 1.0, float 0.0
  call void @sf(i32 %o4, float %cohf)
  ret void
}

; ---------------------------------------------------------------- ph2: lo, gate taps of the D windows
define internal void @ph2(ptr addrspace(4) %tbl, i32 %gx, i32 %gy, i32 %tid) alwaysinline {
entry:
  %za = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 560)
  %zb = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 576)
  %o1 = add i32 %tid, 104
  %zst = call float @lf(i32 %o1)
  %o2 = add i32 %tid, 168
  %zmv = call float @lf(i32 %o2)
  %o3 = add i32 %tid, 232
  %z4 = call float @lf(i32 %o3)
  %o4 = add i32 %tid, 296
  %cf = call float @lf(i32 %o4)
  %coh = fcmp ogt float %cf, 0.5
  %zc = select i1 %coh, float %zmv, float %z4
  %zl = call float @llvm.minnum.f32(float %zst, float %zc)
  call void @amin(i32 84, float %zl)
  %gx8 = shl i32 %gx, 3
  %gy8 = shl i32 %gy, 3
  %X0 = uitofp i32 %gx8 to float
  %Y0 = uitofp i32 %gy8 to float
  %X6 = fadd float %X0, 6.0
  %Y6 = fadd float %Y0, 6.0
  br label %it
it:
  %s = phi i32 [ %tid, %entry ], [ %sn, %nx ]
  %k = udiv i32 %s, 18
  %k18 = mul i32 %k, 18
  %rr = sub i32 %s, %k18
  %m = udiv i32 %rr, 9
  %m9 = mul i32 %m, 9
  %c = sub i32 %rr, %m9
  %cy = udiv i32 %c, 3
  %cy3 = mul i32 %cy, 3
  %cx = sub i32 %c, %cy3
  %k2 = shl i32 %k, 1
  %k2y = add i32 %k2, 1
  %vx = call float @lf(i32 %k2)
  %vy = call float @lf(i32 %k2y)
  br label %dl
dl:
  %j = phi i32 [ 0, %it ], [ %jn, %dn ]
  %dup = phi i1 [ false, %it ], [ %dupn, %dn ]
  %jl = icmp ult i32 %j, %k
  br i1 %jl, label %dn, label %dd
dn:
  %j2 = shl i32 %j, 1
  %j2y = add i32 %j2, 1
  %wx = call float @lf(i32 %j2)
  %wy = call float @lf(i32 %j2y)
  %ex = fcmp oeq float %wx, %vx
  %ey = fcmp oeq float %wy, %vy
  %eq = and i1 %ex, %ey
  %dupn = or i1 %dup, %eq
  %jn = add i32 %j, 1
  br label %dl
dd:
  br i1 %dup, label %nx, label %tap
tap:
  %hx = fmul float %vx, 0.5
  %hy = fmul float %vy, 0.5
  %mb = icmp ne i32 %m, 0
  %nhx = fneg float %hx
  %nhy = fneg float %hy
  %sx = select i1 %mb, float %nhx, float %hx
  %sy = select i1 %mb, float %nhy, float %hy
  ; m = 1 (B): X0 - hx = X0 + (-hx) exactly
  %x0 = fadd float %X0, %sx
  %x1 = fadd float %X6, %sx
  %y0 = fadd float %Y0, %sy
  %y1 = fadd float %Y6, %sy
  %cx0 = call i32 @qcell(float %x0, float 479.0)
  %cx1 = call i32 @qcell(float %x1, float 479.0)
  %cy0 = call i32 @qcell(float %y0, float 269.0)
  %cy1 = call i32 @qcell(float %y1, float 269.0)
  %tx0 = add i32 %cx0, %cx
  %ty0 = add i32 %cy0, %cy
  %tx = call i32 @llvm.smin.i32(i32 %tx0, i32 %cx1)
  %ty = call i32 @llvm.smin.i32(i32 %ty0, i32 %cy1)
  %vz = select i1 %mb, <4 x i32> %zb, <4 x i32> %za
  %z = call float @qtc(<4 x i32> %vz, i32 %tx, i32 %ty)
  %mi0 = add i32 %k2, 40
  %mi = add i32 %mi0, %m
  call void @amax(i32 %mi, float %z)
  br label %nx
nx:
  %sn = add i32 %s, 64
  %more = icmp ult i32 %sn, 360
  br i1 %more, label %it, label %done
done:
  ret void
}

; ---------------------------------------------------------------- ph3: per-vector bound min(A, B) -> hi_d, rho_hi
define internal void @ph3(i32 %tid) alwaysinline {
  %on = icmp ult i32 %tid, 20
  br i1 %on, label %go, label %done
go:
  %i0 = shl i32 %tid, 1
  %ia = add i32 %i0, 40
  %ib = add i32 %i0, 41
  %ma = call float @lf(i32 %ia)
  %mb = call float @lf(i32 %ib)
  %mn = call float @llvm.minnum.f32(float %ma, float %mb)
  %mx = call float @llvm.maxnum.f32(float %ma, float %mb)
  call void @amax(i32 80, float %mn)
  call void @amax(i32 81, float %mx)
  br label %done
done:
  ret void
}

; ---------------------------------------------------------------- ph4: e at the tile's 4 corner deciding px x {0, rho_hi}
define internal void @ph4(ptr addrspace(4) %tbl, i32 %gx, i32 %gy, i32 %tid) alwaysinline {
  %on = icmp ult i32 %tid, 8
  br i1 %on, label %go, label %done
go:
  %vz = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 592)
  %m0 = call <4 x float> @llvm.amdgcn.s.buffer.load.v4f32(<4 x i32> %vz, i32 0, i32 0)
  %m1 = call <4 x float> @llvm.amdgcn.s.buffer.load.v4f32(<4 x i32> %vz, i32 16, i32 0)
  %m2 = call <4 x float> @llvm.amdgcn.s.buffer.load.v4f32(<4 x i32> %vz, i32 32, i32 0)
  %m3 = call <4 x float> @llvm.amdgcn.s.buffer.load.v4f32(<4 x i32> %vz, i32 48, i32 0)
  %rs = extractelement <4 x float> %m3, i32 0
  %ri = call float @llvm.amdgcn.rcp.f32(float %rs)
  %rho = call float @lf(i32 81)
  %b0 = and i32 %tid, 1
  %b1a = lshr i32 %tid, 1
  %b1 = and i32 %b1a, 1
  %hi = icmp uge i32 %tid, 4
  %b0b = icmp ne i32 %b0, 0
  %ox = select i1 %b0b, float 6.5, float 0.5
  %b1b = icmp ne i32 %b1, 0
  %oy = select i1 %b1b, float 6.5, float 0.5
  %rr = select i1 %hi, float %rho, float 0.0
  %gx8 = shl i32 %gx, 3
  %gy8 = shl i32 %gy, 3
  %X0 = uitofp i32 %gx8 to float
  %Y0 = uitofp i32 %gy8 to float
  %px = fadd float %X0, %ox
  %py = fadd float %Y0, %oy
  %e = call <2 x float> @ev(<4 x float> %m0, <4 x float> %m1, <4 x float> %m2, float %ri, float %px, float %py, float %rr)
  %ex = extractelement <2 x float> %e, i32 0
  %ey = extractelement <2 x float> %e, i32 1
  %i0 = shl i32 %tid, 1
  %i1 = add i32 %i0, 88
  %i2 = add i32 %i0, 89
  call void @sf(i32 %i1, float %ex)
  call void @sf(i32 %i2, float %ey)
  br label %done
done:
  ret void
}

define internal float @fl4(float %a) alwaysinline {
  %b = fadd float %a, 0.5
  %c = fmul float %b, 0.25
  %f = call float @llvm.floor.f32(float %c)
  ret float %f
}

; ---------------------------------------------------------------- ph5: the e box (both maps)
define internal void @ph5(ptr addrspace(4) %tbl, i32 %gx, i32 %gy, i32 %tid) alwaysinline {
entry:
  br label %rd
rd:
  %i = phi i32 [ 0, %entry ], [ %in, %rd ]
  %fin = phi i1 [ true, %entry ], [ %finn, %rd ]
  %xl = phi float [ 0x7FF0000000000000, %entry ], [ %xln, %rd ]
  %xh = phi float [ 0xFFF0000000000000, %entry ], [ %xhn, %rd ]
  %yl = phi float [ 0x7FF0000000000000, %entry ], [ %yln, %rd ]
  %yh = phi float [ 0xFFF0000000000000, %entry ], [ %yhn, %rd ]
  %i2 = shl i32 %i, 1
  %ia = add i32 %i2, 88
  %ib = add i32 %i2, 89
  %ex = call float @lf(i32 %ia)
  %ey = call float @lf(i32 %ib)
  %aex = call float @llvm.fabs.f32(float %ex)
  %aey = call float @llvm.fabs.f32(float %ey)
  %fx = fcmp olt float %aex, 0x7FF0000000000000
  %fy = fcmp olt float %aey, 0x7FF0000000000000
  %fxy = and i1 %fx, %fy
  %finn = and i1 %fin, %fxy
  %xln = call float @llvm.minnum.f32(float %xl, float %ex)
  %xhn = call float @llvm.maxnum.f32(float %xh, float %ex)
  %yln = call float @llvm.minnum.f32(float %yl, float %ey)
  %yhn = call float @llvm.maxnum.f32(float %yh, float %ey)
  %in = add i32 %i, 1
  %more = icmp ult i32 %in, 8
  br i1 %more, label %rd, label %box, !llvm.loop !4
box:
  %exl0 = fmul float %xln, 0.5
  %exl = fsub float %exl0, 1.0
  %exh0 = fmul float %xhn, 0.5
  %exh = fadd float %exh0, 1.0
  %eyl0 = fmul float %yln, 0.5
  %eyl = fsub float %eyl0, 1.0
  %eyh0 = fmul float %yhn, 0.5
  %eyh = fadd float %eyh0, 1.0
  %gx8 = shl i32 %gx, 3
  %gy8 = shl i32 %gy, 3
  %X0 = uitofp i32 %gx8 to float
  %Y0 = uitofp i32 %gy8 to float
  %X6 = fadd float %X0, 6.0
  %Y6 = fadd float %Y0, 6.0
  %axl = fadd float %X0, %exl
  %axh = fadd float %X6, %exh
  %ayl = fadd float %Y0, %eyl
  %ayh = fadd float %Y6, %eyh
  %fa = call float @fl4(float %axl)
  %fb = call float @fl4(float %axh)
  %fc = call float @fl4(float %ayl)
  %fd = call float @fl4(float %ayh)
  %sxa = fsub float %fb, %fa
  %sx = fadd float %sxa, 1.0
  %sya = fsub float %fd, %fc
  %sy = fadd float %sya, 1.0
  %cells = fmul float %sx, %sy
  %small = fcmp ole float %cells, 192.0
  %ok = and i1 %finn, %small
  %is0 = icmp eq i32 %tid, 0
  br i1 %is0, label %wopen, label %chk
wopen:
  %opn = select i1 %ok, i32 0, i32 1
  call void @si(i32 85, i32 %opn)
  br label %chk
chk:
  br i1 %ok, label %taps, label %done
taps:
  %za = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 560)
  %zb = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 576)
  %ax0 = call i32 @qcell(float %axl, float 479.0)
  %ax1 = call i32 @qcell(float %axh, float 479.0)
  %ay0 = call i32 @qcell(float %ayl, float 269.0)
  %ay1 = call i32 @qcell(float %ayh, float 269.0)
  %bxl = fsub float %X0, %exh
  %bxh = fsub float %X6, %exl
  %byl = fsub float %Y0, %eyh
  %byh = fsub float %Y6, %eyl
  %bx0 = call i32 @qcell(float %bxl, float 479.0)
  %bx1 = call i32 @qcell(float %bxh, float 479.0)
  %by0 = call i32 @qcell(float %byl, float 269.0)
  %by1 = call i32 @qcell(float %byh, float 269.0)
  %wa0 = sub i32 %ax1, %ax0
  %wa = add i32 %wa0, 1
  %ha0 = sub i32 %ay1, %ay0
  %ha = add i32 %ha0, 1
  %wb0 = sub i32 %bx1, %bx0
  %wb = add i32 %wb0, 1
  %hb0 = sub i32 %by1, %by0
  %hb = add i32 %hb0, 1
  %na = mul i32 %wa, %ha
  %nb = mul i32 %wb, %hb
  %n = add i32 %na, %nb
  br label %tl
tl:
  %s = phi i32 [ %tid, %taps ], [ %sn, %tn ]
  %lt = icmp ult i32 %s, %n
  br i1 %lt, label %t1, label %done
t1:
  %isa = icmp ult i32 %s, %na
  %s2 = sub i32 %s, %na
  %ss = select i1 %isa, i32 %s, i32 %s2
  %w = select i1 %isa, i32 %wa, i32 %wb
  %c0x = select i1 %isa, i32 %ax0, i32 %bx0
  %c0y = select i1 %isa, i32 %ay0, i32 %by0
  %vz = select i1 %isa, <4 x i32> %za, <4 x i32> %zb
  %dy = udiv i32 %ss, %w
  %dyw = mul i32 %dy, %w
  %dx = sub i32 %ss, %dyw
  %tx = add i32 %c0x, %dx
  %ty = add i32 %c0y, %dy
  %z = call float @qtc(<4 x i32> %vz, i32 %tx, i32 %ty)
  %slot = select i1 %isa, i32 82, i32 83
  call void @amax(i32 %slot, float %z)
  br label %tn
tn:
  %sn = add i32 %s, 64
  br label %tl
done:
  ret void
}

; ---------------------------------------------------------------- ph6: the gate (same value in every lane)
define internal i32 @ph6() alwaysinline {
  %op = call float @lf(i32 85)
  %opb = bitcast float %op to i32
  %open = icmp ne i32 %opb, 0
  %hid = call float @lf(i32 80)
  %ba = call float @lf(i32 82)
  %bb = call float @lf(i32 83)
  %lo = call float @lf(i32 84)
  %he = call float @llvm.minnum.f32(float %ba, float %bb)
  %he0 = select i1 %open, float 0.0, float %he
  %hi = call float @llvm.maxnum.f32(float %hid, float %he0)
  %lh = call float @lz(float %hi)
  %ll = call float @lz(float %lo)
  %lt = fadd float %ll, 0x3FD3333340000000
  %gt = fcmp ogt float %lh, %lt
  %g = or i1 %open, %gt
  %r = zext i1 %g to i32
  ret i32 %r
}

; ---------------------------------------------------------------- ph7: the rule at the quad, then the lane's px
define internal void @ph7(ptr addrspace(4) %tbl, i32 %gx, i32 %gy, i32 %tid) alwaysinline {
entry:
  %tp = call <8 x i32> @tsh(ptr addrspace(4) %tbl, i64 0)
  %tc = call <8 x i32> @tsh(ptr addrspace(4) %tbl, i64 32)
  %to = call <8 x i32> @tsh(ptr addrspace(4) %tbl, i64 64)
  %sm = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 96)
  %vf = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 256)
  %za = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 560)
  %zb = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 576)
  %vz = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 592)
  %m0 = call <4 x float> @llvm.amdgcn.s.buffer.load.v4f32(<4 x i32> %vz, i32 0, i32 0)
  %m1 = call <4 x float> @llvm.amdgcn.s.buffer.load.v4f32(<4 x i32> %vz, i32 16, i32 0)
  %m2 = call <4 x float> @llvm.amdgcn.s.buffer.load.v4f32(<4 x i32> %vz, i32 32, i32 0)
  %m3 = call <4 x float> @llvm.amdgcn.s.buffer.load.v4f32(<4 x i32> %vz, i32 48, i32 0)
  %rs = extractelement <4 x float> %m3, i32 0
  %ri = call float @llvm.amdgcn.rcp.f32(float %rs)
  %pfl = getelementptr i8, ptr addrspace(4) %tbl, i64 752
  %fl = load i32, ptr addrspace(4) %pfl, align 4, !invariant.load !0
  %fl1 = and i32 %fl, 1
  %trp = icmp ne i32 %fl1, 0
  %lx = and i32 %tid, 7
  %ly = lshr i32 %tid, 3
  %lxq = and i32 %lx, 6
  %lyq = and i32 %ly, 6
  %gx8 = shl i32 %gx, 3
  %gy8 = shl i32 %gy, 3
  %xq = add i32 %gx8, %lxq
  %yq = add i32 %gy8, %lyq
  %X = uitofp i32 %xq to float
  %Y = uitofp i32 %yq to float
  %cx = fadd float %X, 0.5
  %cy = fadd float %Y, 0.5
  ; warp8z's bits: stat_w > .5 at the quad's top-left lane, cut | hud | marker at the own lane
  %g0 = mul i32 %gy, 240
  %g = add i32 %g0, %gx
  %g8 = shl i32 %g, 3
  %ob1 = add i32 %g8, 4096
  %ob2 = add i32 %g8, 266240
  %w1 = call <2 x i32> @llvm.amdgcn.s.buffer.load.v2i32(<4 x i32> %vz, i32 %ob1, i32 0)
  %w2 = call <2 x i32> @llvm.amdgcn.s.buffer.load.v2i32(<4 x i32> %vz, i32 %ob2, i32 0)
  %w1l = bitcast <2 x i32> %w1 to i64
  %w2l = bitcast <2 x i32> %w2 to i64
  %lyq8 = shl i32 %lyq, 3
  %qti = add i32 %lyq8, %lxq
  %qt = zext i32 %qti to i64
  %w1s = lshr i64 %w1l, %qt
  %swb = and i64 %w1s, 1
  %sw = icmp ne i64 %swb, 0
  %tt = zext i32 %tid to i64
  %w2s = lshr i64 %w2l, %tt
  %kpb = and i64 %w2s, 1
  %keep = icmp ne i64 %kpb, 0
  ; current layer
  %o1 = add i32 %tid, 104
  %zst = call float @lf(i32 %o1)
  %o2 = add i32 %tid, 168
  %zmv = call float @lf(i32 %o2)
  %o3 = add i32 %tid, 232
  %z4 = call float @lf(i32 %o3)
  %o4 = add i32 %tid, 296
  %cf = call float @lf(i32 %o4)
  %coh = fcmp ogt float %cf, 0.5
  %zm = select i1 %coh, float %zmv, float %z4
  %zcr = select i1 %sw, float %zst, float %zm
  %zcur = call float @lz(float %zcr)
  ; own block
  %bx0 = lshr i32 %xq, 4
  %by0 = lshr i32 %yq, 4
  %bx = call i32 @llvm.smin.i32(i32 %bx0, i32 119)
  %by = call i32 @llvm.smin.i32(i32 %by0, i32 67)
  %ow = call <2 x float> @ldF(<4 x i32> %vf, i32 %bx, i32 %by)
  %od = call <4 x float> @dec(<2 x float> %ow)
  %ox = extractelement <4 x float> %od, i32 0
  %oy = extractelement <4 x float> %od, i32 1
  %osx = extractelement <4 x float> %od, i32 2
  %osy = extractelement <4 x float> %od, i32 3
  %tA = call float @qt(<4 x i32> %za, float %X, float %Y)
  %tB = call float @qt(<4 x i32> %zb, float %X, float %Y)
  br i1 %trp, label %trc, label %trd
trc:
  %vfp = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 272)
  %pyf0 = fadd float %Y, %oy
  %pxf0 = fadd float %X, %ox
  %pyf1 = fmul float %pyf0, 0.0625
  %pxf1 = fmul float %pxf0, 0.0625
  %pyf = call float @llvm.floor.f32(float %pyf1)
  %pxf = call float @llvm.floor.f32(float %pxf1)
  %pyi = fptosi float %pyf to i32
  %pxi = fptosi float %pxf to i32
  %pyc0 = call i32 @llvm.smax.i32(i32 %pyi, i32 0)
  %pxc0 = call i32 @llvm.smax.i32(i32 %pxi, i32 0)
  %pyc = call i32 @llvm.smin.i32(i32 %pyc0, i32 67)
  %pxc = call i32 @llvm.smin.i32(i32 %pxc0, i32 119)
  %pw = call <2 x float> @ldF(<4 x i32> %vfp, i32 %pxc, i32 %pyc)
  %pd = call <4 x float> @dec(<2 x float> %pw)
  %ppx = extractelement <4 x float> %pd, i32 0
  %ppy = extractelement <4 x float> %pd, i32 1
  %tdx = fsub float %ox, %ppx
  %tdy = fsub float %oy, %ppy
  %tn1 = call float @nrm(float %tdx, float %tdy)
  %tn2 = call float @nrm(float %ox, float %oy)
  %tl0 = fmul float %tn2, 0x3FB47AE140000000
  %tl = fadd float %tl0, 1.5
  %tr = fcmp ole float %tn1, %tl
  br label %trd
trd:
  %trok = phi i1 [ false, %entry ], [ %tr, %trc ]
  %v2y0 = lshr i32 %yq, 5
  %v2x0 = lshr i32 %xq, 5
  %v2y = call i32 @llvm.smin.i32(i32 %v2y0, i32 33)
  %v2x = call i32 @llvm.smin.i32(i32 %v2x0, i32 59)
  br label %cl
cl:
  %c = phi i32 [ 0, %trd ], [ %cn, %cnext ]
  %bz = phi float [ 0xFFF0000000000000, %trd ], [ %bzn, %cnext ]
  %be = phi float [ 0x7FF0000000000000, %trd ], [ %ben, %cnext ]
  %bvx = phi float [ 0.0, %trd ], [ %bvxn, %cnext ]
  %bvy = phi float [ 0.0, %trd ], [ %bvyn, %cnext ]
  %az = phi float [ 0xFFF0000000000000, %trd ], [ %azn, %cnext ]
  %ae = phi float [ 0x7FF0000000000000, %trd ], [ %aen, %cnext ]
  %azr = phi float [ 0.0, %trd ], [ %azrn, %cnext ]
  %isv2 = icmp eq i32 %c, 0
  br i1 %isv2, label %cv2, label %cnb
cv2:
  %vv2 = call <4 x i32> @vsh(ptr addrspace(4) %tbl, i64 240)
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
  br label %cand
cnb:
  %isnb = icmp ult i32 %c, 6
  br i1 %isnb, label %cblk, label %ce
cblk:
  ; c = 1..5: (dy, dx) = (0, 0), (0, -1), (0, 1), (-1, 0), (1, 0)
  %c2 = icmp eq i32 %c, 2
  %c3 = icmp eq i32 %c, 3
  %c4 = icmp eq i32 %c, 4
  %c5 = icmp eq i32 %c, 5
  %ndx0 = select i1 %c2, i32 -1, i32 0
  %ndx = select i1 %c3, i32 1, i32 %ndx0
  %ndy0 = select i1 %c4, i32 -1, i32 0
  %ndy = select i1 %c5, i32 1, i32 %ndy0
  %nbx0 = add i32 %bx, %ndx
  %nby0 = add i32 %by, %ndy
  %nbx1 = call i32 @llvm.smax.i32(i32 %nbx0, i32 0)
  %nby1 = call i32 @llvm.smax.i32(i32 %nby0, i32 0)
  %nbx = call i32 @llvm.smin.i32(i32 %nbx1, i32 119)
  %nby = call i32 @llvm.smin.i32(i32 %nby1, i32 67)
  %nw = call <2 x float> @ldF(<4 x i32> %vf, i32 %nbx, i32 %nby)
  %nd = call <4 x float> @dec(<2 x float> %nw)
  %nvx = extractelement <4 x float> %nd, i32 0
  %nvy = extractelement <4 x float> %nd, i32 1
  br label %cand
ce:
  ; c = 6: eA, 7: eB, 8: eW
  %c6 = icmp eq i32 %c, 6
  %c7 = icmp eq i32 %c, 7
  %azf = fcmp ogt float %az, 0xFFF0000000000000
  %rw = select i1 %azf, float %azr, float 0.0
  %rb = select i1 %c7, float %tB, float %rw
  %ra = select i1 %c6, float %tA, float %rb
  %rho = call float @llvm.maxnum.f32(float %ra, float 0x3E10000000000000)
  %e1 = call <2 x float> @ev(<4 x float> %m0, <4 x float> %m1, <4 x float> %m2, float %ri, float %cx, float %cy, float %rho)
  %evx = extractelement <2 x float> %e1, i32 0
  %evy = extractelement <2 x float> %e1, i32 1
  br label %cand
cand:
  %vx = phi float [ %v2xv, %cv2 ], [ %nvx, %cblk ], [ %evx, %ce ]
  %vy = phi float [ %v2yv, %cv2 ], [ %nvy, %cblk ], [ %evy, %ce ]
  %hx = fmul float %vx, 0.5
  %hy = fmul float %vy, 0.5
  %xa = fadd float %X, %hx
  %ya = fadd float %Y, %hy
  %xb = fsub float %X, %hx
  %yb = fsub float %Y, %hy
  %za_ = call float @qt(<4 x i32> %za, float %xa, float %ya)
  %zb_ = call float @qt(<4 x i32> %zb, float %xb, float %yb)
  %ua = fadd float %cx, %hx
  %va = fadd float %cy, %hy
  %ub = fsub float %cx, %hx
  %vb = fsub float %cy, %hy
  %ca = call <4 x float> @llvm.amdgcn.image.sample.lz.2d.v4f32.f32(i32 15, float %ua, float %va, <8 x i32> %tp, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %cb = call <4 x float> @llvm.amdgcn.image.sample.lz.2d.v4f32.f32(i32 15, float %ub, float %vb, <8 x i32> %tc, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %ec = call float @mean3(<4 x float> %ca, <4 x float> %cb)
  %la = call float @lz(float %za_)
  %lb = call float @lz(float %zb_)
  %dl0 = fsub float %la, %lb
  %dl = call float @llvm.fabs.f32(float %dl0)
  %s1 = fcmp ole float %ec, 0x3FA99999A0000000
  %s2 = fcmp ole float %dl, 0x3FC3333340000000
  %ss = and i1 %s1, %s2
  %zc = call float @llvm.minnum.f32(float %la, float %lb)
  %zr = call float @llvm.minnum.f32(float %za_, float %zb_)
  ; any-winner fold over the 6 field candidates
  %core = icmp ult i32 %c, 6
  %azp = fadd float %az, 0x3FD3333340000000
  %azm = fsub float %az, 0x3FD3333340000000
  %t1 = fcmp ogt float %zc, %azp
  %t2 = fcmp oge float %zc, %azm
  %t3 = fcmp olt float %ec, %ae
  %t23 = and i1 %t2, %t3
  %t123 = or i1 %t1, %t23
  %tss = and i1 %ss, %t123
  %ttk = and i1 %tss, %core
  %azn = select i1 %ttk, float %zc, float %az
  %aen = select i1 %ttk, float %ec, float %ae
  %azrn = select i1 %ttk, float %zr, float %azr
  ; static test
  %rz = call float @llvm.maxnum.f32(float %zr, float 0x3E10000000000000)
  %e2 = call <2 x float> @ev(<4 x float> %m0, <4 x float> %m1, <4 x float> %m2, float %ri, float %cx, float %cy, float %rz)
  %e2x = extractelement <2 x float> %e2, i32 0
  %e2y = extractelement <2 x float> %e2, i32 1
  %sdx = fsub float %vx, %e2x
  %sdy = fsub float %vy, %e2y
  %sn1 = call float @nrm(float %sdx, float %sdy)
  %sn2 = call float @nrm(float %e2x, float %e2y)
  %sl0 = fmul float %sn2, 0x3FB47AE140000000
  %sl = fadd float %sl0, 1.5
  %stv = fcmp ole float %sn1, %sl
  ; own (tracked dynamic object, D3)
  %q1x = fsub float %vx, %ox
  %q1y = fsub float %vy, %oy
  %q1ax = call float @llvm.fabs.f32(float %q1x)
  %q1ay = call float @llvm.fabs.f32(float %q1y)
  %q1 = fadd float %q1ax, %q1ay
  %q2x = fsub float %vx, %osx
  %q2y = fsub float %vy, %osy
  %q2ax = call float @llvm.fabs.f32(float %q2x)
  %q2ay = call float @llvm.fabs.f32(float %q2y)
  %q2 = fadd float %q2ax, %q2ay
  %own1 = fcmp ole float %q1, 0x3F847AE140000000
  %own2 = fcmp ole float %q2, 0x3F847AE140000000
  %own = or i1 %own1, %own2
  %dyn = and i1 %own, %trok
  %sd = or i1 %stv, %dyn
  %el = and i1 %ss, %sd
  %bzp = fadd float %bz, 0x3FD3333340000000
  %bzm = fsub float %bz, 0x3FD3333340000000
  %k1 = fcmp ogt float %zc, %bzp
  %k2 = fcmp oge float %zc, %bzm
  %k3 = fcmp olt float %ec, %be
  %k23 = and i1 %k2, %k3
  %k123 = or i1 %k1, %k23
  %take = and i1 %el, %k123
  %bzn = select i1 %take, float %zc, float %bz
  %ben = select i1 %take, float %ec, float %be
  %bvxn = select i1 %take, float %vx, float %bvx
  %bvyn = select i1 %take, float %vy, float %bvy
  br label %cnext
cnext:
  %cn = add i32 %c, 1
  %cm = icmp ult i32 %cn, 9
  br i1 %cm, label %cl, label %px
px:
  %zcp = fadd float %zcur, 0x3FD3333340000000
  %nearer = fcmp ogt float %bzn, %zcp
  %x = add i32 %gx8, %lx
  %y = add i32 %gy8, %ly
  %xf = uitofp i32 %x to float
  %yf = uitofp i32 %y to float
  %pu = fadd float %xf, 0.5
  %pv = fadd float %yf, 0.5
  %phx = fmul float %bvxn, 0.5
  %phy = fmul float %bvyn, 0.5
  %pua = fadd float %pu, %phx
  %pva = fadd float %pv, %phy
  %pub = fsub float %pu, %phx
  %pvb = fsub float %pv, %phy
  %wa = call <4 x float> @llvm.amdgcn.image.sample.lz.2d.v4f32.f32(i32 15, float %pua, float %pva, <8 x i32> %tp, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %wb = call <4 x float> @llvm.amdgcn.image.sample.lz.2d.v4f32.f32(i32 15, float %pub, float %pvb, <8 x i32> %tc, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %ws = fadd <4 x float> %wa, %wb
  %colw = fmul <4 x float> %ws, <float 0.5, float 0.5, float 0.5, float 0.5>
  %o = call <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 15, i32 %x, i32 %y, <8 x i32> %to, i32 0, i32 0)
  %mk = call float @mean3(<4 x float> %o, <4 x float> %colw)
  %far = fcmp ogt float %mk, 0x3FA47AE140000000
  %nkeep = xor i1 %keep, true
  %ov0 = and i1 %nearer, %far
  %ov = and i1 %ov0, %nkeep
  br i1 %ov, label %st, label %done
st:
  %oa = extractelement <4 x float> %o, i32 3
  %out = insertelement <4 x float> %colw, float %oa, i32 3
  call void @llvm.amdgcn.image.store.2d.v4f32.i32(<4 x float> %out, i32 15, i32 %x, i32 %y, <8 x i32> %to, i32 0, i32 0)
  br label %done
done:
  ret void
}

; ((|a0 - b0| + |a1 - b1|) + |a2 - b2|) * (1/3)
define internal float @mean3(<4 x float> %a, <4 x float> %b) alwaysinline {
  %d = fsub <4 x float> %a, %b
  %d0 = extractelement <4 x float> %d, i32 0
  %d1 = extractelement <4 x float> %d, i32 1
  %d2 = extractelement <4 x float> %d, i32 2
  %a0 = call float @llvm.fabs.f32(float %d0)
  %a1 = call float @llvm.fabs.f32(float %d1)
  %a2 = call float @llvm.fabs.f32(float %d2)
  %s0 = fadd float %a0, %a1
  %s1 = fadd float %s0, %a2
  %m = fmul float %s1, 0x3FD5555560000000
  ret float %m
}

define amdgpu_cs void @main(ptr addrspace(4) inreg %tbl, i32 inreg %gx, i32 inreg %gy, i32 %tid) #0 {
entry:
  %r = call i32 @ph0(ptr addrspace(4) %tbl)
  %run = icmp ne i32 %r, 0
  br i1 %run, label %go, label %out
go:
  call void @ph1(ptr addrspace(4) %tbl, i32 %gx, i32 %gy, i32 %tid)
  call void @bar()
  call void @ph2(ptr addrspace(4) %tbl, i32 %gx, i32 %gy, i32 %tid)
  call void @bar()
  call void @ph3(i32 %tid)
  call void @bar()
  call void @ph4(ptr addrspace(4) %tbl, i32 %gx, i32 %gy, i32 %tid)
  call void @bar()
  call void @ph5(ptr addrspace(4) %tbl, i32 %gx, i32 %gy, i32 %tid)
  call void @bar()
  %g = call i32 @ph6()
  %gb = icmp ne i32 %g, 0
  br i1 %gb, label %rule, label %out
rule:
  call void @ph7(ptr addrspace(4) %tbl, i32 %gx, i32 %gy, i32 %tid)
  br label %out
out:
  ret void
}

attributes #0 = { "amdgpu-flat-work-group-size"="64,64" "denormal-fp-math-f32"="preserve-sign,preserve-sign" }
!0 = !{}
!1 = distinct !{!1, !2}
!2 = !{!"llvm.loop.unroll.disable"}
!3 = distinct !{!3, !2}
!4 = distinct !{!4, !2}
