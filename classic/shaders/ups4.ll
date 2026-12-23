; user_sgprs=2
; tgid_y=1
; ups4 (feat120 UPS): one-pass spatial upscale of a finished frame, any input size to any output size.
; Written for this project from the public formula of the Keys cubic (no third-party code).
;   out = bilinear RGB + (G4x4 - bilinear G), G4x4 = separable 4x4 cubic on green, held inside the range of the four
;   nearest texels (no halo around text). The cubic's parameter is the sharpness: c = 0.5 is Catmull-Rom.
; 5 fetches: 1 bilinear RGB + 4 gather4 on green. No LDS, no branch on the picture: the cost does not depend on it.
;
; Second path, taken when the word 0x5C of the table is not 0: the picture the display controller makes of the same frame. In
; SHARED the controller enlarges the real frames and this pass the ones the generated frames are made of; both are on the screen
; in turn. The controller (measured on captures, DEV_UPS.md "UPS4 AGAINST THE DISPLAY CONTROLLER"): Lanczos-3, 6 taps each way,
; 16 phases, the phase cut off. Here: the same cut, 4 taps each way that come closest to its 6, on red, green and blue alike, no
; clamp. 5 bilinear reads as well: the two middle taps of an axis have one sign and share a read, the four corners (at most
; 0.013 each) go to the centre.
; table:
;   +0x00 T#in (the frame to enlarge)      +0x20 T#out (the frame to show)
;   +0x40 f32x4 { 1 / out_w, 1 / out_h, in_w, in_h }
;   +0x50 f32x4 { 1 / in_w, 1 / in_h, c, cut }   cut: 0 = the first path; else added to 16 x the phase before it is cut off:
;                                                -0.01 where the step in / out is not exact in binary, +0.01 where it is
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

; second path, one axis: position p in texels -> { weight of texel -1, of the middle pair, of texel 2, where to read the pair }
;   f = the phase, cut to a sixteenth; w(-1) = f (1 - f) (a0 + a1 f), w(2) the same mirrored, the middle pair the rest to 1;
;   a0 -0.6168, a1 0.4720 (fitted together with w(0) = 1 + f^2 (-2.2118 + 1.1876 f))
;   the pair is read at texel 0 + w(1) / (w(0) + w(1)), here f (0.7928 + 0.5929 f - 0.3613 f^2): within 0.0011 texel
define internal <4 x float> @axis(float %p, float %cut) alwaysinline {
  %i = call float @llvm.floor.f32(float %p)
  %f0 = fsub float %p, %i
  %f1 = fmul float %f0, 16.0
  %f2 = fadd float %f1, %cut
  %f3 = call float @llvm.floor.f32(float %f2)
  %f4 = call float @llvm.maxnum.f32(float %f3, float 0.0)
  %f = fmul float %f4, 0.0625
  %m = fsub float 1.0, %f
  %fm = fmul float %f, %m
  %a = fmul float %f, 0x3FDE353F80000000
  %b = fadd float %a, 0xBFE3BCD360000000
  %wa = fmul float %fm, %b
  %c = fmul float %m, 0x3FDE353F80000000
  %d = fadd float %c, 0xBFE3BCD360000000
  %wd = fmul float %fm, %d
  %n0 = fsub float 1.0, %wa
  %mid = fsub float %n0, %wd
  %o0 = fmul float %f, 0xBFD71F8A00000000
  %o1 = fadd float %o0, 0x3FE2F90960000000
  %o2 = fmul float %f, %o1
  %o3 = fadd float %o2, 0x3FE95E9E20000000
  %o = fmul float %f, %o3
  %x = fadd float %i, %o
  %r0 = insertelement <4 x float> undef, float %wa, i32 0
  %r1 = insertelement <4 x float> %r0, float %mid, i32 1
  %r2 = insertelement <4 x float> %r1, float %wd, i32 2
  %r3 = insertelement <4 x float> %r2, float %x, i32 3
  ret <4 x float> %r3
}

define internal <3 x float> @add(<3 x float> %s, <3 x float> %v, float %w) alwaysinline {
  %w0 = insertelement <3 x float> undef, float %w, i32 0
  %w1 = shufflevector <3 x float> %w0, <3 x float> undef, <3 x i32> zeroinitializer
  %t = fmul <3 x float> %v, %w1
  %r = fadd <3 x float> %s, %t
  ret <3 x float> %r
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
  %cut = extractelement <4 x float> %j, i32 3
  %cuti = bitcast float %cut to i32
  %second = icmp ne i32 %cuti, 0
  br i1 %second, label %controller, label %keys

keys:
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
  br label %write

controller:
  %c.ax = call <4 x float> @axis(float %px, float %cut)
  %c.ay = call <4 x float> @axis(float %py, float %cut)
  %c.xa = extractelement <4 x float> %c.ax, i32 0
  %c.xm = extractelement <4 x float> %c.ax, i32 1
  %c.xd = extractelement <4 x float> %c.ax, i32 2
  %c.xo = extractelement <4 x float> %c.ax, i32 3
  %c.ya = extractelement <4 x float> %c.ay, i32 0
  %c.ym = extractelement <4 x float> %c.ay, i32 1
  %c.yd = extractelement <4 x float> %c.ay, i32 2
  %c.yo = extractelement <4 x float> %c.ay, i32 3

  ; texel -1, the middle pair, texel 2
  %c.ix = call float @llvm.floor.f32(float %px)
  %c.iy = call float @llvm.floor.f32(float %py)
  %c.x0 = fadd float %c.ix, -0.5
  %c.x1 = fadd float %c.xo, 0.5
  %c.x2 = fadd float %c.ix, 2.5
  %c.y0 = fadd float %c.iy, -0.5
  %c.y1 = fadd float %c.yo, 0.5
  %c.y2 = fadd float %c.iy, 2.5
  %c.u0 = fmul float %c.x0, %riw
  %c.u1 = fmul float %c.x1, %riw
  %c.u2 = fmul float %c.x2, %riw
  %c.v0 = fmul float %c.y0, %rih
  %c.v1 = fmul float %c.y1, %rih
  %c.v2 = fmul float %c.y2, %rih
  %c.sc = call <3 x float> @llvm.amdgcn.image.sample.lz.2d.v3f32.f32(i32 7, float %c.u1, float %c.v1, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %c.sl = call <3 x float> @llvm.amdgcn.image.sample.lz.2d.v3f32.f32(i32 7, float %c.u0, float %c.v1, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %c.sr = call <3 x float> @llvm.amdgcn.image.sample.lz.2d.v3f32.f32(i32 7, float %c.u2, float %c.v1, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %c.st = call <3 x float> @llvm.amdgcn.image.sample.lz.2d.v3f32.f32(i32 7, float %c.u1, float %c.v0, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %c.sb = call <3 x float> @llvm.amdgcn.image.sample.lz.2d.v3f32.f32(i32 7, float %c.u1, float %c.v2, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  ; the corners belong to the centre
  %c.xs = fadd float %c.xa, %c.xd
  %c.ys = fadd float %c.ya, %c.yd
  %c.co = fmul float %c.xs, %c.ys
  %c.mm = fmul float %c.xm, %c.ym
  %c.wc = fadd float %c.mm, %c.co
  %c.wl = fmul float %c.xa, %c.ym
  %c.wr = fmul float %c.xd, %c.ym
  %c.wt = fmul float %c.xm, %c.ya
  %c.wb = fmul float %c.xm, %c.yd
  %c.q0 = call <3 x float> @add(<3 x float> zeroinitializer, <3 x float> %c.sc, float %c.wc)
  %c.q1 = call <3 x float> @add(<3 x float> %c.q0, <3 x float> %c.sl, float %c.wl)
  %c.q2 = call <3 x float> @add(<3 x float> %c.q1, <3 x float> %c.sr, float %c.wr)
  %c.q3 = call <3 x float> @add(<3 x float> %c.q2, <3 x float> %c.st, float %c.wt)
  %c.q = call <3 x float> @add(<3 x float> %c.q3, <3 x float> %c.sb, float %c.wb)
  %c.r0 = extractelement <3 x float> %c.q, i32 0
  %c.g0 = extractelement <3 x float> %c.q, i32 1
  %c.b0 = extractelement <3 x float> %c.q, i32 2
  br label %write

write:
  %r = phi float [ %or0, %keys ], [ %c.r0, %controller ]
  %gg = phi float [ %g2, %keys ], [ %c.g0, %controller ]
  %bl = phi float [ %ob0, %keys ], [ %c.b0, %controller ]
  %or = call float @sat(float %r)
  %og = call float @sat(float %gg)
  %ob = call float @sat(float %bl)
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
