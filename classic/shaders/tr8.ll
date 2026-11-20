; user_sgprs=2
; c236fix (2.36 canvas tier only, never the classic path): the static arbiter map for warp8t, after mf8, before warp8t.
; Endpoint transport conservation x layer prior (E:/ngfg/port/scan/C236FIX_REPORT.md, model trfix.py wmap, opt
; f0 .022 m .022 w .025 cap .068 grid 16 pr 1 pr_d 16 pr_lo .65 pr_w .20). One thread per 16-px F block (120x68 =
; 8160 threads, 1D dispatch of 128 groups x 64; lanes past 8160 return). Per 8x8 sub-block q of the block (the
; unpacked 2.36 field: the split layer of a quadrant, else the block vector, as warp8's @sub_corner), 16 points on a
; 2-px lattice, each a 2x2 bilinear average (unnormalised coordinate = index + 1.0):
;   d0 = mad3(A(p), B(p)),  tr = min(mad3(A(p), B(p - v)), mad3(B(p), A(p + v))),  E0 / ET = means of the 16
;   w8 = ramp((ET - max(.022, E0 + .022)) / .025) * ramp((.068 - E0) / .025)          (v moves A onto B worse than zero)
;   prior = ramp((min(max(p(+16, 0), p(-16, 0)), max(p(0, +16), p(0, -16))) - .65) / .20), p = <v_n, v> / max(|v|^2, .25)
;           over the sub-block vectors 16 sub-blocks (128 px) away (clamped to the 240x136 grid)
;   W16 = max over the 4 sub-blocks of w8 * prior   (mad3 = mean |RGB| difference, 0..1)
; table (the slot's 2.36 table): +0x00 T#prev, +0x20 T#cur, +0x60 S# (bilinear, clamp-to-edge, unnormalised),
;        +0x100 V#F cur (120x68 float2, mf8's output), +0x160 V#W16 (120x68 float, written here, read by warp8t).
target triple = "amdgcn--"
declare <4 x float> @llvm.amdgcn.image.sample.lz.2d.v4f32.f32(i32 immarg, float, float, <8 x i32>, <4 x i32>, i1 immarg, i32 immarg, i32 immarg)
declare <2 x float> @llvm.amdgcn.raw.buffer.load.v2f32(<4 x i32>, i32, i32, i32 immarg)
declare void @llvm.amdgcn.raw.buffer.store.f32(float, <4 x i32>, i32, i32, i32 immarg)
declare float @llvm.amdgcn.rcp.f32(float)
declare i32 @llvm.smax.i32(i32, i32)
declare i32 @llvm.smin.i32(i32, i32)
declare float @llvm.fabs.f32(float)
declare float @llvm.maxnum.f32(float, float)
declare float @llvm.minnum.f32(float, float)

define internal float @sat(float %x) alwaysinline {
  %a = call float @llvm.maxnum.f32(float %x, float 0.0)
  %b = call float @llvm.minnum.f32(float %a, float 1.0)
  ret float %b
}

; mean |RGB| difference of two samples
define internal float @mad3(<4 x float> %a, <4 x float> %b) alwaysinline {
  %d = fsub <4 x float> %a, %b
  %d0 = extractelement <4 x float> %d, i32 0
  %d1 = extractelement <4 x float> %d, i32 1
  %d2 = extractelement <4 x float> %d, i32 2
  %a0 = call float @llvm.fabs.f32(float %d0)
  %a1 = call float @llvm.fabs.f32(float %d1)
  %a2 = call float @llvm.fabs.f32(float %d2)
  %s0 = fadd float %a0, %a1
  %s1 = fadd float %s0, %a2
  %m = fmul float %s1, 0x3FD5555560000000 ; 1/3
  ret float %m
}

define internal <4 x float> @smp(<8 x i32> %t, <4 x i32> %sm, float %u, float %v) alwaysinline {
  %r = call <4 x float> @llvm.amdgcn.image.sample.lz.2d.v4f32.f32(i32 15, float %u, float %v, <8 x i32> %t, <4 x i32> %sm, i1 false, i32 0, i32 0)
  ret <4 x float> %r
}

; the vector of 8x8 sub-block (sbx, sby) of the 240x136 grid: quadrant q = (sbx & 1) + 2 (sby & 1) of F block
; (sbx >> 1, sby >> 1); a split block (mask bits in x & 15) gives its second layer (cx2, cy2) on the quadrants of its
; mask, else the first layer (low mantissa bits cleared, |v| <= 1/16 -> 0); an unsplit block its vector (vm.unpack_f_8x8)
define internal <2 x float> @subv(<4 x i32> %vf, i32 %sbx, i32 %sby) alwaysinline {
  %bx = lshr i32 %sbx, 1
  %by = lshr i32 %sby, 1
  %r = mul i32 %by, 120
  %i = add i32 %r, %bx
  %o = shl i32 %i, 3
  %raw = call <2 x float> @llvm.amdgcn.raw.buffer.load.v2f32(<4 x i32> %vf, i32 %o, i32 0, i32 0)
  %fx = extractelement <2 x float> %raw, i32 0
  %fy = extractelement <2 x float> %raw, i32 1
  %bxi = bitcast float %fx to i32
  %byi = bitcast float %fy to i32
  %m = and i32 %bxi, 15
  %qx = and i32 %sbx, 1
  %qy0 = and i32 %sby, 1
  %qy = shl i32 %qy0, 1
  %q = or i32 %qx, %qy
  %mq = lshr i32 %m, %q
  %u2b = and i32 %mq, 1
  %use2 = icmp ne i32 %u2b, 0
  %cxs = shl i32 %bxi, 20
  %cxa = ashr i32 %cxs, 24
  %cx2i = shl i32 %cxa, 1
  %cys = shl i32 %byi, 24
  %cya = ashr i32 %cys, 24
  %cy2i = shl i32 %cya, 1
  %cx2 = sitofp i32 %cx2i to float
  %cy2 = sitofp i32 %cy2i to float
  %v1xi = and i32 %bxi, -4096
  %v1yi = and i32 %byi, -256
  %v1x0 = bitcast i32 %v1xi to float
  %v1y0 = bitcast i32 %v1yi to float
  %ax = call float @llvm.fabs.f32(float %v1x0)
  %ay = call float @llvm.fabs.f32(float %v1y0)
  %zx = fcmp ole float %ax, 0x3FB0000000000000 ; 0.0625
  %zy = fcmp ole float %ay, 0x3FB0000000000000
  %v1x1 = select i1 %zx, float 0.0, float %v1x0
  %v1y1 = select i1 %zy, float 0.0, float %v1y0
  %spl = icmp ne i32 %m, 0
  %v1x = select i1 %spl, float %v1x1, float %fx
  %v1y = select i1 %spl, float %v1y1, float %fy
  %ox = select i1 %use2, float %cx2, float %v1x
  %oy = select i1 %use2, float %cy2, float %v1y
  %r0 = insertelement <2 x float> undef, float %ox, i32 0
  %r1 = insertelement <2 x float> %r0, float %oy, i32 1
  ret <2 x float> %r1
}

; projection of the vector of sub-block (nx, ny) (clamped to the grid) onto v: <v_n, v> * inv
define internal float @proj(<4 x i32> %vf, i32 %nx, i32 %ny, float %vx, float %vy, float %inv) alwaysinline {
  %x0 = call i32 @llvm.smax.i32(i32 %nx, i32 0)
  %x1 = call i32 @llvm.smin.i32(i32 %x0, i32 239)
  %y0 = call i32 @llvm.smax.i32(i32 %ny, i32 0)
  %y1 = call i32 @llvm.smin.i32(i32 %y0, i32 135)
  %n = call <2 x float> @subv(<4 x i32> %vf, i32 %x1, i32 %y1)
  %nxv = extractelement <2 x float> %n, i32 0
  %nyv = extractelement <2 x float> %n, i32 1
  %p0 = fmul float %nxv, %vx
  %p1 = fmul float %nyv, %vy
  %p = fadd float %p0, %p1
  %r = fmul float %p, %inv
  ret float %r
}

; w8 * prior of sub-block (sbx, sby)
define internal float @tr_sub(<8 x i32> %tp, <8 x i32> %tc, <4 x i32> %sm, <4 x i32> %vf, i32 %sbx, i32 %sby) alwaysinline {
entry:
  %v = call <2 x float> @subv(<4 x i32> %vf, i32 %sbx, i32 %sby)
  %vx = extractelement <2 x float> %v, i32 0
  %vy = extractelement <2 x float> %v, i32 1
  %x0i = shl i32 %sbx, 3
  %y0i = shl i32 %sby, 3
  %x0 = sitofp i32 %x0i to float
  %y0 = sitofp i32 %y0i to float
  br label %row
row:
  %j = phi i32 [ 0, %entry ], [ %j1, %rowend ]
  %e0r = phi float [ 0.0, %entry ], [ %e0c, %rowend ]
  %etr = phi float [ 0.0, %entry ], [ %etc, %rowend ]
  %jf0 = sitofp i32 %j to float
  %jf = fmul float %jf0, 2.0
  %py0 = fadd float %y0, %jf
  %py = fadd float %py0, 1.0            ; index y0 + 2 j + 0.5, unnormalised + 0.5
  br label %col
col:
  %i = phi i32 [ 0, %row ], [ %i1, %col ]
  %e0 = phi float [ %e0r, %row ], [ %e0n, %col ]
  %et = phi float [ %etr, %row ], [ %etn, %col ]
  %if0 = sitofp i32 %i to float
  %if = fmul float %if0, 2.0
  %px0 = fadd float %x0, %if
  %px = fadd float %px0, 1.0
  %a0 = call <4 x float> @smp(<8 x i32> %tp, <4 x i32> %sm, float %px, float %py)
  %b0 = call <4 x float> @smp(<8 x i32> %tc, <4 x i32> %sm, float %px, float %py)
  %pxm = fsub float %px, %vx
  %pym = fsub float %py, %vy
  %pxp = fadd float %px, %vx
  %pyp = fadd float %py, %vy
  %bm = call <4 x float> @smp(<8 x i32> %tc, <4 x i32> %sm, float %pxm, float %pym)
  %ap = call <4 x float> @smp(<8 x i32> %tp, <4 x i32> %sm, float %pxp, float %pyp)
  %d0 = call float @mad3(<4 x float> %a0, <4 x float> %b0)
  %t1 = call float @mad3(<4 x float> %a0, <4 x float> %bm)
  %t2 = call float @mad3(<4 x float> %b0, <4 x float> %ap)
  %tm = call float @llvm.minnum.f32(float %t1, float %t2)
  %e0n = fadd float %e0, %d0
  %etn = fadd float %et, %tm
  %i1 = add i32 %i, 1
  %ic = icmp ult i32 %i1, 4
  br i1 %ic, label %col, label %rowend, !llvm.loop !1
rowend:
  %e0c = phi float [ %e0n, %col ]
  %etc = phi float [ %etn, %col ]
  %j1 = add i32 %j, 1
  %jc = icmp ult i32 %j1, 4
  br i1 %jc, label %row, label %done, !llvm.loop !3
done:
  %e0s = phi float [ %e0c, %rowend ]
  %ets = phi float [ %etc, %rowend ]
  %E0 = fmul float %e0s, 0.0625
  %ET = fmul float %ets, 0.0625
  %lim0 = fadd float %E0, 0x3F96872B00000000 ; 0.022
  %lim = call float @llvm.maxnum.f32(float %lim0, float 0x3F96872B00000000)
  %g0 = fsub float %ET, %lim
  %g1 = fmul float %g0, 40.0                   ; / 0.025
  %wa = call float @sat(float %g1)
  %c0 = fsub float 0x3FB16872C0000000, %E0     ; 0.068
  %c1 = fmul float %c0, 40.0
  %wb = call float @sat(float %c1)
  %w8 = fmul float %wa, %wb
  ; layer prior
  %vv0 = fmul float %vx, %vx
  %vv1 = fmul float %vy, %vy
  %vv = fadd float %vv0, %vv1
  %vvm = call float @llvm.maxnum.f32(float %vv, float 0.25)
  %inv = call float @llvm.amdgcn.rcp.f32(float %vvm)
  %xp = add i32 %sbx, 16
  %xm = sub i32 %sbx, 16
  %yp = add i32 %sby, 16
  %ym = sub i32 %sby, 16
  %pxa = call float @proj(<4 x i32> %vf, i32 %xp, i32 %sby, float %vx, float %vy, float %inv)
  %pxb = call float @proj(<4 x i32> %vf, i32 %xm, i32 %sby, float %vx, float %vy, float %inv)
  %pya = call float @proj(<4 x i32> %vf, i32 %sbx, i32 %yp, float %vx, float %vy, float %inv)
  %pyb = call float @proj(<4 x i32> %vf, i32 %sbx, i32 %ym, float %vx, float %vy, float %inv)
  %pxm2 = call float @llvm.maxnum.f32(float %pxa, float %pxb)
  %pym2 = call float @llvm.maxnum.f32(float %pya, float %pyb)
  %pmin = call float @llvm.minnum.f32(float %pxm2, float %pym2)
  %pr0 = fsub float %pmin, 0x3FE4CCCCC0000000  ; 0.65
  %pr1 = fmul float %pr0, 5.0                   ; / 0.20
  %pr = call float @sat(float %pr1)
  %w = fmul float %w8, %pr
  ret float %w
}

; W16 of F block blk (0..8159): max over its 4 sub-blocks
define internal float @tr16(<8 x i32> %tp, <8 x i32> %tc, <4 x i32> %sm, <4 x i32> %vf, i32 %blk) alwaysinline {
  %fby = udiv i32 %blk, 120
  %fr = mul i32 %fby, 120
  %fbx = sub i32 %blk, %fr
  %sx0 = shl i32 %fbx, 1
  %sy0 = shl i32 %fby, 1
  br label %q
q:
  %k = phi i32 [ 0, %0 ], [ %k1, %q ]
  %m = phi float [ 0.0, %0 ], [ %mn, %q ]
  %kx = and i32 %k, 1
  %ky = lshr i32 %k, 1
  %sx = or i32 %sx0, %kx
  %sy = or i32 %sy0, %ky
  %w = call float @tr_sub(<8 x i32> %tp, <8 x i32> %tc, <4 x i32> %sm, <4 x i32> %vf, i32 %sx, i32 %sy)
  %mn = call float @llvm.maxnum.f32(float %m, float %w)
  %k1 = add i32 %k, 1
  %kc = icmp ult i32 %k1, 4
  br i1 %kc, label %q, label %qd, !llvm.loop !4
qd:
  %r = phi float [ %mn, %q ]
  ret float %r
}

define amdgpu_cs void @main(ptr addrspace(4) inreg %tbl, i32 inreg %gx, i32 %tid) #0 {
entry:
  %g64 = shl i32 %gx, 6
  %blk = add i32 %g64, %tid
  %in = icmp ult i32 %blk, 8160
  br i1 %in, label %work, label %exit
work:
  %tp = load <8 x i32>, ptr addrspace(4) %tbl, align 32, !invariant.load !0
  %ptc = getelementptr i8, ptr addrspace(4) %tbl, i64 32
  %tc = load <8 x i32>, ptr addrspace(4) %ptc, align 32, !invariant.load !0
  %psm = getelementptr i8, ptr addrspace(4) %tbl, i64 96
  %sm = load <4 x i32>, ptr addrspace(4) %psm, align 16, !invariant.load !0
  %pf = getelementptr i8, ptr addrspace(4) %tbl, i64 256
  %vf = load <4 x i32>, ptr addrspace(4) %pf, align 16, !invariant.load !0
  %pw = getelementptr i8, ptr addrspace(4) %tbl, i64 352
  %vw = load <4 x i32>, ptr addrspace(4) %pw, align 16, !invariant.load !0
  %w = call float @tr16(<8 x i32> %tp, <8 x i32> %tc, <4 x i32> %sm, <4 x i32> %vf, i32 %blk)
  %o = shl i32 %blk, 2
  call void @llvm.amdgcn.raw.buffer.store.f32(float %w, <4 x i32> %vw, i32 %o, i32 0, i32 0)
  br label %exit
exit:
  ret void
}

attributes #0 = { "amdgpu-flat-work-group-size"="64,64" "denormal-fp-math-f32"="preserve-sign,preserve-sign" }
!0 = !{}
!1 = distinct !{!1, !2}
!2 = !{!"llvm.loop.unroll.disable"}
!3 = distinct !{!3, !2}
!4 = distinct !{!4, !2}
