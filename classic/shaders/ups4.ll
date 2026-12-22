; user_sgprs=2
; tgid_y=1
; ups4 (feat120 UPS): one-pass spatial upscale of a finished frame, any input size to any output size.
; Written for this project from the public formula of the Keys cubic (no third-party code).
;   out = bilinear RGB + (G4x4 - bilinear G), G4x4 = separable 4x4 cubic on green, held inside the range of the four
;   nearest texels (no halo around text). The cubic's parameter is the sharpness: c = 0.5 is Catmull-Rom.
; 5 fetches: 1 bilinear RGB + 4 gather4 on green. No LDS, no branch on the picture: the cost does not depend on it.
; table:
;   +0x00 T#in (the frame to enlarge)      +0x20 T#out (the frame to show)
;   +0x40 f32x4 { 1 / out_w, 1 / out_h, in_w, in_h }
;   +0x50 f32x4 { 1 / in_w, 1 / in_h, c, 0 }
;   +0x60 S# bilinear, clamp to edge, normalised coordinates
; Dispatch: ceil(out_w / 8) x ceil(out_h / 8) groups of 8x8 (a store outside T#out is dropped by the hardware).
target triple = "amdgcn--"
declare <3 x float> @llvm.amdgcn.image.sample.lz.2d.v3f32.f32(i32 immarg, float, float, <8 x i32>, <4 x i32>, i1 immarg, i32 immarg, i32 immarg)
declare <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 immarg, float, float, <8 x i32>, <4 x i32>, i1 immarg, i32 immarg, i32 immarg)
declare void @llvm.amdgcn.image.store.2d.v4f32.i32(<4 x float>, i32 immarg, i32, i32, <8 x i32>, i32 immarg, i32 immarg)
declare float @llvm.floor.f32(float)
declare float @llvm.maxnum.f32(float, float)
declare float @llvm.minnum.f32(float, float)

; the four weights of the Keys cubic (a = -c) at fraction f, for the texels -1, 0, 1, 2; their sum is exactly 1
define internal <4 x float> @cubic(float %f, float %c) alwaysinline {
  %f2 = fmul float %f, %f
  %f3 = fmul float %f2, %f
  ; w0 = -c * (f3 - 2 f2 + f), w3 = -c * (f2 - f3)
  %tf2 = fmul float %f2, 2.0
  %a0 = fsub float %f3, %tf2
  %a1 = fadd float %a0, %f
  %a2 = fmul float %a1, %c
  %w0 = fneg float %a2
  %b0 = fsub float %f3, %f2
  %w3 = fmul float %b0, %c
  ; w1 = (2 - c) f3 + (c - 3) f2 + 1
  %k0 = fsub float 2.0, %c
  %k1 = fsub float %c, 3.0
  %d0 = fmul float %k0, %f3
  %d1 = fmul float %k1, %f2
  %d2 = fadd float %d1, 1.0
  %w1 = fadd float %d0, %d2
  %s0 = fsub float 1.0, %w0
  %s1 = fsub float %s0, %w1
  %w2 = fsub float %s1, %w3
  %v0 = insertelement <4 x float> undef, float %w0, i32 0
  %v1 = insertelement <4 x float> %v0, float %w1, i32 1
  %v2 = insertelement <4 x float> %v1, float %w2, i32 2
  %v3 = insertelement <4 x float> %v2, float %w3, i32 3
  ret <4 x float> %v3
}

; one gather4 quad weighted: columns wa, wb, rows wt (top), wd (below).
; gather4 returns x = (left, below), y = (right, below), z = (right, top), w = (left, top)
define internal float @quad(<4 x float> %q, float %wa, float %wb, float %wt, float %wd) alwaysinline {
  %x = extractelement <4 x float> %q, i32 0
  %y = extractelement <4 x float> %q, i32 1
  %z = extractelement <4 x float> %q, i32 2
  %w = extractelement <4 x float> %q, i32 3
  %t0 = fmul float %w, %wa
  %t1 = fmul float %z, %wb
  %t = fadd float %t0, %t1
  %d0 = fmul float %x, %wa
  %d1 = fmul float %y, %wb
  %d = fadd float %d0, %d1
  %r0 = fmul float %t, %wt
  %r1 = fmul float %d, %wd
  %r = fadd float %r0, %r1
  ret float %r
}

define internal float @sat(float %x) alwaysinline {
  %a = call float @llvm.maxnum.f32(float %x, float 0.0)
  %b = call float @llvm.minnum.f32(float %a, float 1.0)
  ret float %b
}

define amdgpu_cs void @main(ptr addrspace(4) inreg %tbl, i32 inreg %gx, i32 inreg %gy, i32 %tid) #0 {
entry:
  %lx = and i32 %tid, 7
  %ly = lshr i32 %tid, 3
  %bx = shl i32 %gx, 3
  %by = shl i32 %gy, 3
  %x = add i32 %bx, %lx
  %y = add i32 %by, %ly
  %ti = load <8 x i32>, ptr addrspace(4) %tbl, align 32, !invariant.load !0
  %pk = getelementptr i8, ptr addrspace(4) %tbl, i64 64
  %k = load <4 x float>, ptr addrspace(4) %pk, align 16, !invariant.load !0
  %pj = getelementptr i8, ptr addrspace(4) %tbl, i64 80
  %j = load <4 x float>, ptr addrspace(4) %pj, align 16, !invariant.load !0
  %ps = getelementptr i8, ptr addrspace(4) %tbl, i64 96
  %sm = load <4 x i32>, ptr addrspace(4) %ps, align 16, !invariant.load !0
  %row = extractelement <4 x float> %k, i32 0
  %roh = extractelement <4 x float> %k, i32 1
  %iw = extractelement <4 x float> %k, i32 2
  %ih = extractelement <4 x float> %k, i32 3
  %riw = extractelement <4 x float> %j, i32 0
  %rih = extractelement <4 x float> %j, i32 1
  %c = extractelement <4 x float> %j, i32 2

  %xf = uitofp i32 %x to float
  %yf = uitofp i32 %y to float
  %xh = fadd float %xf, 0.5
  %yh = fadd float %yf, 0.5
  %u = fmul float %xh, %row
  %v = fmul float %yh, %roh
  %px0 = fmul float %u, %iw
  %py0 = fmul float %v, %ih
  %px = fadd float %px0, -0.5
  %py = fadd float %py0, -0.5
  %fx0 = call float @llvm.floor.f32(float %px)
  %fy0 = call float @llvm.floor.f32(float %py)
  %fx = fsub float %px, %fx0
  %fy = fsub float %py, %fy0
  %wx = call <4 x float> @cubic(float %fx, float %c)
  %wy = call <4 x float> @cubic(float %fy, float %c)
  %wx0 = extractelement <4 x float> %wx, i32 0
  %wx1 = extractelement <4 x float> %wx, i32 1
  %wx2 = extractelement <4 x float> %wx, i32 2
  %wx3 = extractelement <4 x float> %wx, i32 3
  %wy0 = extractelement <4 x float> %wy, i32 0
  %wy1 = extractelement <4 x float> %wy, i32 1
  %wy2 = extractelement <4 x float> %wy, i32 2
  %wy3 = extractelement <4 x float> %wy, i32 3

  ; gather4 at the common corner of the four texels: half a texel away from every other choice, so rounding cannot move it
  %u0 = fmul float %fx0, %riw
  %v0 = fmul float %fy0, %rih
  %fx2 = fadd float %fx0, 2.0
  %fy2 = fadd float %fy0, 2.0
  %u1 = fmul float %fx2, %riw
  %v1 = fmul float %fy2, %rih
  %q00 = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 2, float %u0, float %v0, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %q10 = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 2, float %u1, float %v0, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %q01 = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 2, float %u0, float %v1, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %q11 = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 2, float %u1, float %v1, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %rgb = call <3 x float> @llvm.amdgcn.image.sample.lz.2d.v3f32.f32(i32 7, float %u, float %v, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)

  %s00 = call float @quad(<4 x float> %q00, float %wx0, float %wx1, float %wy0, float %wy1)
  %s10 = call float @quad(<4 x float> %q10, float %wx2, float %wx3, float %wy0, float %wy1)
  %s01 = call float @quad(<4 x float> %q01, float %wx0, float %wx1, float %wy2, float %wy3)
  %s11 = call float @quad(<4 x float> %q11, float %wx2, float %wx3, float %wy2, float %wy3)
  %s0 = fadd float %s00, %s10
  %s1 = fadd float %s01, %s11
  %g = fadd float %s0, %s1

  ; the four texels around the sample point
  %n00 = extractelement <4 x float> %q00, i32 1
  %n10 = extractelement <4 x float> %q10, i32 0
  %n01 = extractelement <4 x float> %q01, i32 2
  %n11 = extractelement <4 x float> %q11, i32 3
  %mn0 = call float @llvm.minnum.f32(float %n00, float %n10)
  %mn1 = call float @llvm.minnum.f32(float %n01, float %n11)
  %mn = call float @llvm.minnum.f32(float %mn0, float %mn1)
  %mx0 = call float @llvm.maxnum.f32(float %n00, float %n10)
  %mx1 = call float @llvm.maxnum.f32(float %n01, float %n11)
  %mx = call float @llvm.maxnum.f32(float %mx0, float %mx1)
  %g1 = call float @llvm.maxnum.f32(float %g, float %mn)
  %g2 = call float @llvm.minnum.f32(float %g1, float %mx)

  %br = extractelement <3 x float> %rgb, i32 0
  %bg = extractelement <3 x float> %rgb, i32 1
  %bb = extractelement <3 x float> %rgb, i32 2
  %d = fsub float %g2, %bg
  %or0 = fadd float %br, %d
  %ob0 = fadd float %bb, %d
  %or = call float @sat(float %or0)
  %og = call float @sat(float %g2)
  %ob = call float @sat(float %ob0)
  %o0 = insertelement <4 x float> undef, float %or, i32 0
  %o1 = insertelement <4 x float> %o0, float %og, i32 1
  %o2 = insertelement <4 x float> %o1, float %ob, i32 2
  %o3 = insertelement <4 x float> %o2, float 1.0, i32 3
  %pto = getelementptr i8, ptr addrspace(4) %tbl, i64 32
  %to = load <8 x i32>, ptr addrspace(4) %pto, align 32, !invariant.load !0
  call void @llvm.amdgcn.image.store.2d.v4f32.i32(<4 x float> %o3, i32 15, i32 %x, i32 %y, <8 x i32> %to, i32 0, i32 0)
  ret void
}

attributes #0 = { "amdgpu-flat-work-group-size"="64,64" "denormal-fp-math-f32"="preserve-sign,preserve-sign" "unsafe-fp-math"="true" "no-signed-zeros-fp-math"="true" }
!0 = !{}
