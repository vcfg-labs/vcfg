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
;
; Third path, taken when the word 0x70 is not 0 (and 0x5C is): 20 texels instead of 16, a plus of five 2x2 quads round the sample
; point, with weights fitted on finished frames of 12 games to undo their softness as well (DEV_SR.md section 10). 16 numbers in
; the table make the weights for any ratio. Per axis at fraction f: c(f) c(1-f) the texels 0 and 1, h(f) h(1-f) the same beside an
; outer quad, o1(f) texel -1, o1(1-f) texel 2, o2(f) texel -2, o2(1-f) texel 3, each function a cubic of f. Middle quad c(y) c(x),
; above and below o(y) h(x), at the sides h(y) o(x). What the 20 leave to 1 is the weight of the bilinear green, so the sum is 1
; at every phase. Held inside the range of the four nearest texels widened by a quarter on both sides. 6 fetches.
;
; Fourth path (0x70 is 2): the frame is 1920x1080, but the game made it from a scene of 1280x720 with a bilinear scaler. Then every
; small pixel comes back exactly from two neighbours an axis (1.25 and -0.25), and undoing the scaler and enlarging with 4 fitted
; taps an axis (DEV_SR.md sections 10 and 11) are one filter on the frame. Around the middle pixel m of every three (x mod 3 = 1)
; all three outputs read the pixels m-2, m-1, m+1, m+2. The middle row and column are not read by the filter: a bilinear scaler
; leaves .625 (a + b) - .125 (c + d) there, so they say whether these pixels come from it. Where one is off by 2.5 levels the change
; fades, at 5 the pixel stays as the game made it (HUD, a menu, a scene at full size). A change under 1 level is dropped, one of 3
; levels is whole: rounding noise. 1 load + 8 gather4. One pixel in 256 is counted at 0xE0.
; Fifth path (0x70 is 4): the frame as it is.
;
; Sixth path (0x70 is 3 or 5): the frame at its own size, sharper: for the display controller to enlarge (3, SHARED), or a frame
; the game has enlarged itself (5, SHARPEN). 13 texels: the centre, 4 beside it, 4 diagonal, 4 at distance two, the weights in the
; table (DEV_UPS.md, A2; DEV_SHARP.md). Green, red and blue follow it. Not further than a quarter of the range of the centre and the
; 4 beside it, and with 5 not further than 6 levels: the HUD is drawn at full size there and must not get halos. A pixel whose alpha is the one at 0x58 stays: it has been sharpened already, and the game has not drawn it anew.
; 1 load + 4 gather4.
;
; In place (8 more in 0x70: 11 and 13 the sixth path, 12 the way back): the result has to end up in the picture that was read, and
; the neighbours still need the old one. Written and read back whole, that is 33 MB of traffic at 1080p (console 2026-12-23: 0.70 ms
; in a title whose memory is busy). So the sixth path writes the changes of green only, one signed byte a pixel, 64 in a row for a
; block of 8x8 pixels, and nothing for a block without any; a change of less than one step (a level of 255, half of one in 2_10_10_10) counts as none. The way back
; visits every block, leaves at once where nothing changed, and adds the changes elsewhere: 1 load, 1 store.
; table:
;   +0x00 T#in (the frame to enlarge)      +0x20 T#out (the frame to show)
;   +0x40 f32x4 { 1 / out_w, 1 / out_h, in_w, in_h }
;   +0x50 f32x4 { 1 / in_w, 1 / in_h, c, cut }   cut: 0 = the first path; else added to 16 x the phase before it is cut off:
;                                                -0.01 where the step in / out is not exact in binary, +0.01 where it is
;   +0x60 S# bilinear, clamp to edge, normalised coordinates
;   +0x70 u32 0 = the first path, 1 the third, 2 the fourth, 4 the fifth, 3 or 5 the sixth; 11, 13, 12: in place
;   +0x40 f32x2 in place: steps of a change per 1.0, and the reciprocal; +0x48 u64: the changes, and 240 x 135 x 64 behind them a byte
;         for every block: is there any
;   +0x58 sixth path: the alpha of a pixel that stays, 2 = there is no such pixel
;   +0x74 f32x3 sixth path: the weight of one texel beside, diagonal, at two; the centre has the rest to 1
;   +0x74 f32 fifth path and the way back: the alpha to write, 0 = 1 as all the others do
;   +0xA0 f32x16 third path: its numbers c, h, o1, o2 as { e0, e1, d0, d1 }, with t = f - 1/2:
;                the function at f and 1 - f = (e0 + e1 t^2) +- t (d0 + d1 t^2)
;   +0xA0 f32x6 fourth path: with p = x - m, the weights of m-+2 = (e0 + e1 p^2) +- p d, then the same of m-+1
;   +0xE0 u32 path 13, written: of one block in sixteen, how many have a change
;   +0xE0 u32x2 fourth path, written: pixels counted that have an edge near them, and those of them left as they are
; Dispatch: ceil(out_w / 8) x ceil(out_h / 8) groups of 8x8 (a store outside T#out is dropped by the hardware).
target triple = "amdgcn--"
declare <3 x float> @llvm.amdgcn.image.sample.lz.2d.v3f32.f32(i32 immarg, float, float, <8 x i32>, <4 x i32>, i1 immarg, i32 immarg, i32 immarg)
declare <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 immarg, float, float, <8 x i32>, <4 x i32>, i1 immarg, i32 immarg, i32 immarg)
declare void @llvm.amdgcn.image.store.2d.v4f32.i32(<4 x float>, i32 immarg, i32, i32, <8 x i32>, i32 immarg, i32 immarg)
declare float @llvm.floor.f32(float)
declare float @llvm.maxnum.f32(float, float)
declare float @llvm.minnum.f32(float, float)
declare <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 immarg, i32, i32, <8 x i32>, i32 immarg, i32 immarg)
declare float @llvm.fabs.f32(float)
declare float @llvm.rint.f32(float)
declare i64 @llvm.amdgcn.ballot.i64(i1)
declare i32 @llvm.amdgcn.readfirstlane.i32(i32)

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

; third path: one function of an axis at f and at 1 - f
define internal <2 x float> @pair(<16 x float> %k, i32 %i, float %t, float %t2) alwaysinline {
  %i1 = add i32 %i, 1
  %i2 = add i32 %i, 2
  %i3 = add i32 %i, 3
  %e0 = extractelement <16 x float> %k, i32 %i
  %e1 = extractelement <16 x float> %k, i32 %i1
  %d0 = extractelement <16 x float> %k, i32 %i2
  %d1 = extractelement <16 x float> %k, i32 %i3
  %a = fmul float %e1, %t2
  %e = fadd float %a, %e0
  %b = fmul float %d1, %t2
  %c = fadd float %b, %d0
  %d = fmul float %c, %t
  %p = fadd float %e, %d
  %m = fsub float %e, %d
  %r0 = insertelement <2 x float> undef, float %p, i32 0
  %r1 = insertelement <2 x float> %r0, float %m, i32 1
  ret <2 x float> %r1
}

; fourth path: what a bilinear scaler leaves in the middle of c a . b d, against the pixel m there
define internal float @off(float %c, float %a, float %b, float %d, float %m) alwaysinline {
  %ab = fadd float %a, %b
  %cd = fadd float %c, %d
  %x = fmul float %ab, 6.250000e-01
  %y = fmul float %cd, 1.250000e-01
  %p = fsub float %x, %y
  %e = fsub float %p, %m
  %r = call float @llvm.fabs.f32(float %e)
  ret float %r
}

define internal float @sat(float %x) alwaysinline {
  %a = call float @llvm.maxnum.f32(float %x, float 0.0)
  %b = call float @llvm.minnum.f32(float %a, float 1.0)
  ret float %b
}

; in place: where the changes of a block lie, and its byte
define internal { ptr addrspace(1), ptr addrspace(1) } @block(ptr addrspace(4) %tbl, i32 %gx, i32 %gy) alwaysinline {
  %p = getelementptr i8, ptr addrspace(4) %tbl, i64 72
  %a = load i64, ptr addrspace(4) %p, align 8, !invariant.load !0
  %r = mul i32 %gy, 240
  %n = add i32 %r, %gx
  %b = shl i32 %n, 6
  %bo = zext i32 %b to i64
  %no = zext i32 %n to i64
  %d = add i64 %a, %bo
  %f0 = add i64 %a, %no
  %f1 = add i64 %f0, 2073600
  %dp = inttoptr i64 %d to ptr addrspace(1)
  %fp = inttoptr i64 %f1 to ptr addrspace(1)
  %r0 = insertvalue { ptr addrspace(1), ptr addrspace(1) } undef, ptr addrspace(1) %dp, 0
  %r1 = insertvalue { ptr addrspace(1), ptr addrspace(1) } %r0, ptr addrspace(1) %fp, 1
  ret { ptr addrspace(1), ptr addrspace(1) } %r1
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
  br i1 %second, label %controller, label %own

own:
  %p7 = getelementptr i8, ptr addrspace(4) %tbl, i64 112
  %third = load i32, ptr addrspace(4) %p7, align 4, !invariant.load !0
  %is3 = icmp eq i32 %third, 1
  br i1 %is3, label %plus, label %own2

own2:
  %is4 = icmp eq i32 %third, 2
  br i1 %is4, label %undo, label %own3

own3:
  %is5 = icmp eq i32 %third, 4
  br i1 %is5, label %copy, label %own5

own5:
  %is7 = icmp eq i32 %third, 12
  br i1 %is7, label %back, label %own4

own4:
  %is6 = icmp ne i32 %third, 0
  br i1 %is6, label %pre, label %keys

copy:
  %k.rgb = call <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 15, i32 %x, i32 %y, <8 x i32> %ti, i32 0, i32 0)
  %k.r = extractelement <4 x float> %k.rgb, i32 0
  %k.g = extractelement <4 x float> %k.rgb, i32 1
  %k.b = extractelement <4 x float> %k.rgb, i32 2
  %pa = getelementptr i8, ptr addrspace(4) %tbl, i64 116
  %k.ai = load i32, ptr addrspace(4) %pa, align 4, !invariant.load !0
  %k.a0 = bitcast i32 %k.ai to float
  %k.no = icmp eq i32 %k.ai, 0
  %k.al = select i1 %k.no, float 1.0, float %k.a0
  br label %write

back:
  %b.g = call { ptr addrspace(1), ptr addrspace(1) } @block(ptr addrspace(4) %tbl, i32 %gx, i32 %gy)
  %b.d = extractvalue { ptr addrspace(1), ptr addrspace(1) } %b.g, 0
  %b.f = extractvalue { ptr addrspace(1), ptr addrspace(1) } %b.g, 1
  %b.f8 = load volatile i8, ptr addrspace(1) %b.f, align 1
  %b.fi = zext i8 %b.f8 to i32
  %b.fu = call i32 @llvm.amdgcn.readfirstlane.i32(i32 %b.fi)
  %b.none = icmp eq i32 %b.fu, 0
  br i1 %b.none, label %end, label %back2

back2:
  %b.i = zext i32 %tid to i64
  %b.p = getelementptr i8, ptr addrspace(1) %b.d, i64 %b.i
  %b.c = load volatile i8, ptr addrspace(1) %b.p, align 1
  %b.ci = sext i8 %b.c to i32
  %b.cf = sitofp i32 %b.ci to float
  %b.ch = fmul float %b.cf, %roh
  %b.rgb = call <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 15, i32 %x, i32 %y, <8 x i32> %ti, i32 0, i32 0)
  %b.r0 = extractelement <4 x float> %b.rgb, i32 0
  %b.g0 = extractelement <4 x float> %b.rgb, i32 1
  %b.b0 = extractelement <4 x float> %b.rgb, i32 2
  %b.r = fadd float %b.r0, %b.ch
  %b.gr = fadd float %b.g0, %b.ch
  %b.b = fadd float %b.b0, %b.ch
  %pb = getelementptr i8, ptr addrspace(4) %tbl, i64 116
  %b.al = load float, ptr addrspace(4) %pb, align 4, !invariant.load !0
  br label %write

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

plus:
  %pn = getelementptr i8, ptr addrspace(4) %tbl, i64 160
  %n = load <16 x float>, ptr addrspace(4) %pn, align 16, !invariant.load !0
  %p.t1 = call float @llvm.floor.f32(float %px)
  %p.t2 = fsub float %px, %p.t1
  %p.t3 = fadd float %p.t2, -0.5
  %p.t4 = fmul float %p.t3, %p.t3
  %p.cx = call <2 x float> @pair(<16 x float> %n, i32 0, float %p.t3, float %p.t4)
  %p.cx0 = extractelement <2 x float> %p.cx, i32 0
  %p.cx1 = extractelement <2 x float> %p.cx, i32 1
  %p.hx = call <2 x float> @pair(<16 x float> %n, i32 4, float %p.t3, float %p.t4)
  %p.hx0 = extractelement <2 x float> %p.hx, i32 0
  %p.hx1 = extractelement <2 x float> %p.hx, i32 1
  %p.o1x = call <2 x float> @pair(<16 x float> %n, i32 8, float %p.t3, float %p.t4)
  %p.o1x0 = extractelement <2 x float> %p.o1x, i32 0
  %p.o1x1 = extractelement <2 x float> %p.o1x, i32 1
  %p.o2x = call <2 x float> @pair(<16 x float> %n, i32 12, float %p.t3, float %p.t4)
  %p.o2x0 = extractelement <2 x float> %p.o2x, i32 0
  %p.o2x1 = extractelement <2 x float> %p.o2x, i32 1
  %p.t5 = call float @llvm.floor.f32(float %py)
  %p.t6 = fsub float %py, %p.t5
  %p.t7 = fadd float %p.t6, -0.5
  %p.t8 = fmul float %p.t7, %p.t7
  %p.cy = call <2 x float> @pair(<16 x float> %n, i32 0, float %p.t7, float %p.t8)
  %p.cy0 = extractelement <2 x float> %p.cy, i32 0
  %p.cy1 = extractelement <2 x float> %p.cy, i32 1
  %p.hy = call <2 x float> @pair(<16 x float> %n, i32 4, float %p.t7, float %p.t8)
  %p.hy0 = extractelement <2 x float> %p.hy, i32 0
  %p.hy1 = extractelement <2 x float> %p.hy, i32 1
  %p.o1y = call <2 x float> @pair(<16 x float> %n, i32 8, float %p.t7, float %p.t8)
  %p.o1y0 = extractelement <2 x float> %p.o1y, i32 0
  %p.o1y1 = extractelement <2 x float> %p.o1y, i32 1
  %p.o2y = call <2 x float> @pair(<16 x float> %n, i32 12, float %p.t7, float %p.t8)
  %p.o2y0 = extractelement <2 x float> %p.o2y, i32 0
  %p.o2y1 = extractelement <2 x float> %p.o2y, i32 1
  ; five quads: the middle, above, below, left, right; each read at the common corner of its four texels
  %p.t9 = fadd float %p.t1, 1.0
  %p.t10 = fmul float %p.t9, %riw
  %p.t11 = fadd float %p.t1, -1.0
  %p.t12 = fmul float %p.t11, %riw
  %p.t13 = fadd float %p.t1, 3.0
  %p.t14 = fmul float %p.t13, %riw
  %p.t15 = fadd float %p.t5, 1.0
  %p.t16 = fmul float %p.t15, %rih
  %p.t17 = fadd float %p.t5, -1.0
  %p.t18 = fmul float %p.t17, %rih
  %p.t19 = fadd float %p.t5, 3.0
  %p.t20 = fmul float %p.t19, %rih
  %p.qm = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 2, float %p.t10, float %p.t16, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %p.gm01 = extractelement <4 x float> %p.qm, i32 0
  %p.gm11 = extractelement <4 x float> %p.qm, i32 1
  %p.gm10 = extractelement <4 x float> %p.qm, i32 2
  %p.gm00 = extractelement <4 x float> %p.qm, i32 3
  %p.qt = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 2, float %p.t10, float %p.t18, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %p.gt01 = extractelement <4 x float> %p.qt, i32 0
  %p.gt11 = extractelement <4 x float> %p.qt, i32 1
  %p.gt10 = extractelement <4 x float> %p.qt, i32 2
  %p.gt00 = extractelement <4 x float> %p.qt, i32 3
  %p.qb = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 2, float %p.t10, float %p.t20, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %p.gb01 = extractelement <4 x float> %p.qb, i32 0
  %p.gb11 = extractelement <4 x float> %p.qb, i32 1
  %p.gb10 = extractelement <4 x float> %p.qb, i32 2
  %p.gb00 = extractelement <4 x float> %p.qb, i32 3
  %p.ql = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 2, float %p.t12, float %p.t16, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %p.gl01 = extractelement <4 x float> %p.ql, i32 0
  %p.gl11 = extractelement <4 x float> %p.ql, i32 1
  %p.gl10 = extractelement <4 x float> %p.ql, i32 2
  %p.gl00 = extractelement <4 x float> %p.ql, i32 3
  %p.qr = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 2, float %p.t14, float %p.t16, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %p.gr01 = extractelement <4 x float> %p.qr, i32 0
  %p.gr11 = extractelement <4 x float> %p.qr, i32 1
  %p.gr10 = extractelement <4 x float> %p.qr, i32 2
  %p.gr00 = extractelement <4 x float> %p.qr, i32 3
  %p.rgb = call <3 x float> @llvm.amdgcn.image.sample.lz.2d.v3f32.f32(i32 7, float %u, float %v, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %p.br = extractelement <3 x float> %p.rgb, i32 0
  %p.bg = extractelement <3 x float> %p.rgb, i32 1
  %p.bb = extractelement <3 x float> %p.rgb, i32 2
  ; the middle quad
  %p.t21 = fmul float %p.cx0, %p.gm00
  %p.t22 = fmul float %p.cx1, %p.gm10
  %p.t23 = fadd float %p.t22, %p.t21
  %p.t24 = fmul float %p.cx0, %p.gm01
  %p.t25 = fmul float %p.cx1, %p.gm11
  %p.t26 = fadd float %p.t25, %p.t24
  %p.t27 = fmul float %p.cy0, %p.t23
  %p.t28 = fmul float %p.cy1, %p.t26
  %p.t29 = fadd float %p.t28, %p.t27
  ; above and below: the four rows of a column first, then the two columns; the sides the same way
  %p.t30 = fmul float %p.o2y0, %p.gt00
  %p.t31 = fmul float %p.o1y0, %p.gt01
  %p.t32 = fadd float %p.t31, %p.t30
  %p.t33 = fmul float %p.o1y1, %p.gb00
  %p.t34 = fadd float %p.t33, %p.t32
  %p.t35 = fmul float %p.o2y1, %p.gb01
  %p.t36 = fadd float %p.t35, %p.t34
  %p.t37 = fmul float %p.o2y0, %p.gt10
  %p.t38 = fmul float %p.o1y0, %p.gt11
  %p.t39 = fadd float %p.t38, %p.t37
  %p.t40 = fmul float %p.o1y1, %p.gb10
  %p.t41 = fadd float %p.t40, %p.t39
  %p.t42 = fmul float %p.o2y1, %p.gb11
  %p.t43 = fadd float %p.t42, %p.t41
  %p.t44 = fmul float %p.hx0, %p.t36
  %p.t45 = fadd float %p.t44, %p.t29
  %p.t46 = fmul float %p.hx1, %p.t43
  %p.t47 = fadd float %p.t46, %p.t45
  %p.t48 = fmul float %p.o2x0, %p.gl00
  %p.t49 = fmul float %p.o1x0, %p.gl10
  %p.t50 = fadd float %p.t49, %p.t48
  %p.t51 = fmul float %p.o1x1, %p.gr00
  %p.t52 = fadd float %p.t51, %p.t50
  %p.t53 = fmul float %p.o2x1, %p.gr10
  %p.t54 = fadd float %p.t53, %p.t52
  %p.t55 = fmul float %p.o2x0, %p.gl01
  %p.t56 = fmul float %p.o1x0, %p.gl11
  %p.t57 = fadd float %p.t56, %p.t55
  %p.t58 = fmul float %p.o1x1, %p.gr01
  %p.t59 = fadd float %p.t58, %p.t57
  %p.t60 = fmul float %p.o2x1, %p.gr11
  %p.t61 = fadd float %p.t60, %p.t59
  %p.t62 = fmul float %p.hy0, %p.t54
  %p.t63 = fadd float %p.t62, %p.t47
  %p.t64 = fmul float %p.hy1, %p.t61
  %p.t65 = fadd float %p.t64, %p.t63
  ; what the 20 weights leave to 1 goes to the bilinear green
  %p.t66 = fadd float %p.cx0, %p.cx1
  %p.t67 = fadd float %p.hx0, %p.hx1
  %p.t68 = fadd float %p.o1x0, %p.o1x1
  %p.t69 = fadd float %p.o2x0, %p.o2x1
  %p.t70 = fadd float %p.t68, %p.t69
  %p.t71 = fadd float %p.cy0, %p.cy1
  %p.t72 = fadd float %p.hy0, %p.hy1
  %p.t73 = fadd float %p.o1y0, %p.o1y1
  %p.t74 = fadd float %p.o2y0, %p.o2y1
  %p.t75 = fadd float %p.t73, %p.t74
  %p.t76 = fmul float %p.t66, %p.t71
  %p.t77 = fsub float 1.0, %p.t76
  %p.t78 = fmul float %p.t75, %p.t67
  %p.t79 = fsub float %p.t77, %p.t78
  %p.t80 = fmul float %p.t70, %p.t72
  %p.t81 = fsub float %p.t79, %p.t80
  %p.t82 = fmul float %p.t81, %p.bg
  %p.t83 = fadd float %p.t82, %p.t65
  ; the range of the four nearest texels, a quarter wider on both sides
  %p.t84 = call float @llvm.minnum.f32(float %p.gm00, float %p.gm10)
  %p.t85 = call float @llvm.minnum.f32(float %p.gm01, float %p.gm11)
  %p.t86 = call float @llvm.minnum.f32(float %p.t84, float %p.t85)
  %p.t87 = call float @llvm.maxnum.f32(float %p.gm00, float %p.gm10)
  %p.t88 = call float @llvm.maxnum.f32(float %p.gm01, float %p.gm11)
  %p.t89 = call float @llvm.maxnum.f32(float %p.t87, float %p.t88)
  %p.t90 = fsub float %p.t89, %p.t86
  %p.t91 = fmul float %p.t90, 0.25
  %p.t92 = fsub float %p.t86, %p.t91
  %p.t93 = call float @llvm.maxnum.f32(float %p.t83, float %p.t92)
  %p.t94 = fadd float %p.t89, %p.t91
  %p.t95 = call float @llvm.minnum.f32(float %p.t93, float %p.t94)
  %p.t96 = fsub float %p.t95, %p.bg
  %p.r = fadd float %p.br, %p.t96
  %p.b = fadd float %p.bb, %p.t96
  br label %write

undo:
  %pq = getelementptr i8, ptr addrspace(4) %tbl, i64 160
  %nq = load <8 x float>, ptr addrspace(4) %pq, align 16, !invariant.load !0
  %q.n0 = extractelement <8 x float> %nq, i32 0
  %q.n1 = extractelement <8 x float> %nq, i32 1
  %q.n2 = extractelement <8 x float> %nq, i32 2
  %q.n3 = extractelement <8 x float> %nq, i32 3
  %q.n4 = extractelement <8 x float> %nq, i32 4
  %q.n5 = extractelement <8 x float> %nq, i32 5
  ; x: the middle pixel of the three, the place in them (-1, 0, 1) and the weights
  %q.t1 = fmul float %xh, 0x3FD5555560000000
  %q.t2 = call float @llvm.floor.f32(float %q.t1)
  %q.t3 = fmul float %q.t2, 3.0
  %q.t4 = fadd float %q.t3, 1.0
  %q.t5 = fsub float %xf, %q.t4
  %q.t6 = fmul float %q.t5, %q.t5
  %q.t7 = fmul float %q.n1, %q.t6
  %q.t8 = fadd float %q.t7, %q.n0
  %q.t9 = fmul float %q.t5, %q.n2
  %q.t10 = fadd float %q.t8, %q.t9
  %q.t11 = fsub float %q.t8, %q.t9
  %q.t12 = fmul float %q.n4, %q.t6
  %q.t13 = fadd float %q.t12, %q.n3
  %q.t14 = fmul float %q.t5, %q.n5
  %q.t15 = fadd float %q.t13, %q.t14
  %q.t16 = fsub float %q.t13, %q.t14
  %q.t17 = fadd float %q.t4, -1.0
  %q.t18 = fmul float %q.t17, %riw
  %q.t19 = fadd float %q.t4, 1.0
  %q.t20 = fmul float %q.t19, %riw
  %q.t21 = fadd float %q.t4, 2.0
  %q.t22 = fmul float %q.t21, %riw
  ; y: the middle pixel of the three, the place in them (-1, 0, 1) and the weights
  %q.t23 = fmul float %yh, 0x3FD5555560000000
  %q.t24 = call float @llvm.floor.f32(float %q.t23)
  %q.t25 = fmul float %q.t24, 3.0
  %q.t26 = fadd float %q.t25, 1.0
  %q.t27 = fsub float %yf, %q.t26
  %q.t28 = fmul float %q.t27, %q.t27
  %q.t29 = fmul float %q.n1, %q.t28
  %q.t30 = fadd float %q.t29, %q.n0
  %q.t31 = fmul float %q.t27, %q.n2
  %q.t32 = fadd float %q.t30, %q.t31
  %q.t33 = fsub float %q.t30, %q.t31
  %q.t34 = fmul float %q.n4, %q.t28
  %q.t35 = fadd float %q.t34, %q.n3
  %q.t36 = fmul float %q.t27, %q.n5
  %q.t37 = fadd float %q.t35, %q.t36
  %q.t38 = fsub float %q.t35, %q.t36
  %q.t39 = fadd float %q.t26, -1.0
  %q.t40 = fmul float %q.t39, %rih
  %q.t41 = fadd float %q.t26, 1.0
  %q.t42 = fmul float %q.t41, %rih
  %q.t43 = fadd float %q.t26, 2.0
  %q.t44 = fmul float %q.t43, %rih
  ; four quads round the middle row and column, two on each of these; at the common corner of the four texels
  %q.lt = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 2, float %q.t18, float %q.t40, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %q.lt0 = extractelement <4 x float> %q.lt, i32 0
  %q.lt1 = extractelement <4 x float> %q.lt, i32 1
  %q.lt2 = extractelement <4 x float> %q.lt, i32 2
  %q.lt3 = extractelement <4 x float> %q.lt, i32 3
  %q.rt = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 2, float %q.t22, float %q.t40, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %q.rt0 = extractelement <4 x float> %q.rt, i32 0
  %q.rt1 = extractelement <4 x float> %q.rt, i32 1
  %q.rt2 = extractelement <4 x float> %q.rt, i32 2
  %q.rt3 = extractelement <4 x float> %q.rt, i32 3
  %q.lb = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 2, float %q.t18, float %q.t44, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %q.lb0 = extractelement <4 x float> %q.lb, i32 0
  %q.lb1 = extractelement <4 x float> %q.lb, i32 1
  %q.lb2 = extractelement <4 x float> %q.lb, i32 2
  %q.lb3 = extractelement <4 x float> %q.lb, i32 3
  %q.rb = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 2, float %q.t22, float %q.t44, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %q.rb0 = extractelement <4 x float> %q.rb, i32 0
  %q.rb1 = extractelement <4 x float> %q.rb, i32 1
  %q.rb2 = extractelement <4 x float> %q.rb, i32 2
  %q.rb3 = extractelement <4 x float> %q.rb, i32 3
  %q.ct = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 2, float %q.t20, float %q.t40, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %q.ct0 = extractelement <4 x float> %q.ct, i32 0
  %q.ct3 = extractelement <4 x float> %q.ct, i32 3
  %q.cb = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 2, float %q.t20, float %q.t44, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %q.cb0 = extractelement <4 x float> %q.cb, i32 0
  %q.cb3 = extractelement <4 x float> %q.cb, i32 3
  %q.lm = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 2, float %q.t18, float %q.t42, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %q.lm2 = extractelement <4 x float> %q.lm, i32 2
  %q.lm3 = extractelement <4 x float> %q.lm, i32 3
  %q.rm = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 2, float %q.t22, float %q.t42, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %q.rm2 = extractelement <4 x float> %q.rm, i32 2
  %q.rm3 = extractelement <4 x float> %q.rm, i32 3
  %q.rgb = call <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 15, i32 %x, i32 %y, <8 x i32> %ti, i32 0, i32 0)
  %q.ir = extractelement <4 x float> %q.rgb, i32 0
  %q.ig = extractelement <4 x float> %q.rgb, i32 1
  %q.ib = extractelement <4 x float> %q.rgb, i32 2
  ; the filter
  %q.t45 = fmul float %q.t10, %q.lt3
  %q.t46 = fmul float %q.t15, %q.lt2
  %q.t47 = fadd float %q.t46, %q.t45
  %q.t48 = fmul float %q.t16, %q.rt3
  %q.t49 = fadd float %q.t48, %q.t47
  %q.t50 = fmul float %q.t11, %q.rt2
  %q.t51 = fadd float %q.t50, %q.t49
  %q.t52 = fmul float %q.t32, %q.t51
  %q.t53 = fmul float %q.t10, %q.lt0
  %q.t54 = fmul float %q.t15, %q.lt1
  %q.t55 = fadd float %q.t54, %q.t53
  %q.t56 = fmul float %q.t16, %q.rt0
  %q.t57 = fadd float %q.t56, %q.t55
  %q.t58 = fmul float %q.t11, %q.rt1
  %q.t59 = fadd float %q.t58, %q.t57
  %q.t60 = fmul float %q.t37, %q.t59
  %q.t61 = fadd float %q.t60, %q.t52
  %q.t62 = fmul float %q.t10, %q.lb3
  %q.t63 = fmul float %q.t15, %q.lb2
  %q.t64 = fadd float %q.t63, %q.t62
  %q.t65 = fmul float %q.t16, %q.rb3
  %q.t66 = fadd float %q.t65, %q.t64
  %q.t67 = fmul float %q.t11, %q.rb2
  %q.t68 = fadd float %q.t67, %q.t66
  %q.t69 = fmul float %q.t38, %q.t68
  %q.t70 = fadd float %q.t69, %q.t61
  %q.t71 = fmul float %q.t10, %q.lb0
  %q.t72 = fmul float %q.t15, %q.lb1
  %q.t73 = fadd float %q.t72, %q.t71
  %q.t74 = fmul float %q.t16, %q.rb0
  %q.t75 = fadd float %q.t74, %q.t73
  %q.t76 = fmul float %q.t11, %q.rb1
  %q.t77 = fadd float %q.t76, %q.t75
  %q.t78 = fmul float %q.t33, %q.t77
  %q.t79 = fadd float %q.t78, %q.t70
  ; not further than half the range of the four pixels round the middle
  %q.t80 = call float @llvm.minnum.f32(float %q.lt1, float %q.lb2)
  %q.t81 = call float @llvm.minnum.f32(float %q.rt0, float %q.rb3)
  %q.t82 = call float @llvm.minnum.f32(float %q.t80, float %q.t81)
  %q.t83 = call float @llvm.maxnum.f32(float %q.lt1, float %q.lb2)
  %q.t84 = call float @llvm.maxnum.f32(float %q.rt0, float %q.rb3)
  %q.t85 = call float @llvm.maxnum.f32(float %q.t83, float %q.t84)
  %q.t86 = fsub float %q.t85, %q.t82
  %q.t87 = fmul float %q.t86, 0.5
  %q.t88 = fsub float %q.t82, %q.t87
  %q.t89 = call float @llvm.maxnum.f32(float %q.t79, float %q.t88)
  %q.t90 = fadd float %q.t85, %q.t87
  %q.t91 = call float @llvm.minnum.f32(float %q.t89, float %q.t90)
  ; the check: the middle column in four rows, the middle row in four columns
  %q.t92 = call float @off(float %q.lt3, float %q.lt2, float %q.rt3, float %q.rt2, float %q.ct3)
  %q.t93 = call float @off(float %q.lt3, float %q.lt0, float %q.lb3, float %q.lb0, float %q.lm3)
  %q.t94 = call float @llvm.maxnum.f32(float %q.t92, float %q.t93)
  %q.t95 = call float @off(float %q.lt0, float %q.lt1, float %q.rt0, float %q.rt1, float %q.ct0)
  %q.t96 = call float @llvm.maxnum.f32(float %q.t94, float %q.t95)
  %q.t97 = call float @off(float %q.lt2, float %q.lt1, float %q.lb2, float %q.lb1, float %q.lm2)
  %q.t98 = call float @llvm.maxnum.f32(float %q.t96, float %q.t97)
  %q.t99 = call float @off(float %q.lb3, float %q.lb2, float %q.rb3, float %q.rb2, float %q.cb3)
  %q.t100 = call float @llvm.maxnum.f32(float %q.t98, float %q.t99)
  %q.t101 = call float @off(float %q.rt3, float %q.rt0, float %q.rb3, float %q.rb0, float %q.rm3)
  %q.t102 = call float @llvm.maxnum.f32(float %q.t100, float %q.t101)
  %q.t103 = call float @off(float %q.lb0, float %q.lb1, float %q.rb0, float %q.rb1, float %q.cb0)
  %q.t104 = call float @llvm.maxnum.f32(float %q.t102, float %q.t103)
  %q.t105 = call float @off(float %q.rt2, float %q.rt1, float %q.rb2, float %q.rb1, float %q.rm2)
  %q.t106 = call float @llvm.maxnum.f32(float %q.t104, float %q.t105)
  ; 1 up to an error of 2.5 levels, 0 from 5 on
  %q.t107 = fmul float %q.t106, 102.0
  %q.t108 = fsub float 2.0, %q.t107
  %q.t109 = call float @sat(float %q.t108)
  ; nothing up to a change of 1 level, all from 3 on
  %q.t110 = fsub float %q.t91, %q.ig
  %q.t111 = call float @llvm.fabs.f32(float %q.t110)
  %q.t112 = fmul float %q.t111, 127.5
  %q.t113 = fsub float %q.t112, 0.5
  %q.t114 = call float @sat(float %q.t113)
  %q.t115 = fmul float %q.t110, %q.t114
  %q.t116 = fmul float %q.t115, %q.t109
  %q.r = fadd float %q.ir, %q.t116
  %q.g = fadd float %q.ig, %q.t116
  %q.b = fadd float %q.ib, %q.t116
  ; one pixel of every fourth group is counted: has it an edge near it (over 6 levels), and is it left as it is
  %q.gi = or i32 %gx, %gy
  %q.g1 = and i32 %q.gi, 1
  %q.g2 = or i32 %q.g1, %tid
  %q.pick = icmp eq i32 %q.g2, 0
  %q.edge = fcmp ogt float %q.t86, 0x3F9A1A1A20000000
  %q.cnt = and i1 %q.pick, %q.edge
  br i1 %q.cnt, label %count, label %undone

count:
  %q.ci = ptrtoint ptr addrspace(4) %tbl to i64
  %q.c0 = add i64 %q.ci, 224
  %q.p0 = inttoptr i64 %q.c0 to ptr addrspace(1)
  %q.a0 = atomicrmw add ptr addrspace(1) %q.p0, i32 1 monotonic
  %q.no = fcmp ole float %q.t109, 0.0
  br i1 %q.no, label %count2, label %undone

count2:
  %q.c1 = add i64 %q.ci, 228
  %q.p1 = inttoptr i64 %q.c1 to ptr addrspace(1)
  %q.a1 = atomicrmw add ptr addrspace(1) %q.p1, i32 1 monotonic
  br label %undone

undone:
  br label %write

pre:
  %s.t1 = fadd float %xf, -1.0
  %s.t2 = fmul float %s.t1, %riw
  %s.t3 = fadd float %xf, 0.0
  %s.t4 = fmul float %s.t3, %riw
  %s.t5 = fadd float %xf, 1.0
  %s.t6 = fmul float %s.t5, %riw
  %s.t7 = fadd float %xf, 2.0
  %s.t8 = fmul float %s.t7, %riw
  %s.t9 = fadd float %yf, -1.0
  %s.t10 = fmul float %s.t9, %rih
  %s.t11 = fadd float %yf, 0.0
  %s.t12 = fmul float %s.t11, %rih
  %s.t13 = fadd float %yf, 1.0
  %s.t14 = fmul float %s.t13, %rih
  %s.t15 = fadd float %yf, 2.0
  %s.t16 = fmul float %s.t15, %rih
  ; four quads turned round the centre, each read at the common corner of its texels
  %s.a = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 2, float %s.t6, float %s.t10, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %s.a0 = extractelement <4 x float> %s.a, i32 0
  %s.a1 = extractelement <4 x float> %s.a, i32 1
  %s.a2 = extractelement <4 x float> %s.a, i32 2
  %s.a3 = extractelement <4 x float> %s.a, i32 3
  %s.b = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 2, float %s.t8, float %s.t14, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %s.b0 = extractelement <4 x float> %s.b, i32 0
  %s.b1 = extractelement <4 x float> %s.b, i32 1
  %s.b2 = extractelement <4 x float> %s.b, i32 2
  %s.b3 = extractelement <4 x float> %s.b, i32 3
  %s.c = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 2, float %s.t4, float %s.t16, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %s.c0 = extractelement <4 x float> %s.c, i32 0
  %s.c1 = extractelement <4 x float> %s.c, i32 1
  %s.c2 = extractelement <4 x float> %s.c, i32 2
  %s.c3 = extractelement <4 x float> %s.c, i32 3
  %s.d = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 2, float %s.t2, float %s.t12, <8 x i32> %ti, <4 x i32> %sm, i1 false, i32 0, i32 0)
  %s.d0 = extractelement <4 x float> %s.d, i32 0
  %s.d1 = extractelement <4 x float> %s.d, i32 1
  %s.d2 = extractelement <4 x float> %s.d, i32 2
  %s.d3 = extractelement <4 x float> %s.d, i32 3
  %s.rgb = call <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 15, i32 %x, i32 %y, <8 x i32> %ti, i32 0, i32 0)
  %s.ir = extractelement <4 x float> %s.rgb, i32 0
  %s.ig = extractelement <4 x float> %s.rgb, i32 1
  %s.ib = extractelement <4 x float> %s.rgb, i32 2
  %s.al = extractelement <4 x float> %s.rgb, i32 3
  %ps1 = getelementptr i8, ptr addrspace(4) %tbl, i64 116
  %s.w1 = load float, ptr addrspace(4) %ps1, align 4, !invariant.load !0
  %ps2 = getelementptr i8, ptr addrspace(4) %tbl, i64 120
  %s.w2 = load float, ptr addrspace(4) %ps2, align 4, !invariant.load !0
  %ps3 = getelementptr i8, ptr addrspace(4) %tbl, i64 124
  %s.w3 = load float, ptr addrspace(4) %ps3, align 4, !invariant.load !0
  %s.w12 = fadd float %s.w1, %s.w2
  %s.w123 = fadd float %s.w12, %s.w3
  %s.w4 = fmul float %s.w123, 4.0
  %s.w0 = fsub float 1.0, %s.w4
  %s.t17 = fmul float %s.ig, %s.w0
  %s.t18 = fadd float %s.a0, %s.b3
  %s.t19 = fadd float %s.c2, %s.d1
  %s.t20 = fadd float %s.t18, %s.t19
  %s.t21 = fmul float %s.t20, %s.w1
  %s.t22 = fadd float %s.t21, %s.t17
  %s.t23 = fadd float %s.a1, %s.b0
  %s.t24 = fadd float %s.c3, %s.d2
  %s.t25 = fadd float %s.t23, %s.t24
  %s.t26 = fmul float %s.t25, %s.w2
  %s.t27 = fadd float %s.t26, %s.t22
  %s.t28 = fadd float %s.a3, %s.b2
  %s.t29 = fadd float %s.c1, %s.d0
  %s.t30 = fadd float %s.t28, %s.t29
  %s.t31 = fmul float %s.t30, %s.w3
  %s.t32 = fadd float %s.t31, %s.t27
  %s.t33 = call float @llvm.minnum.f32(float %s.a0, float %s.b3)
  %s.t34 = call float @llvm.minnum.f32(float %s.c2, float %s.d1)
  %s.t35 = call float @llvm.minnum.f32(float %s.t33, float %s.t34)
  %s.t36 = call float @llvm.minnum.f32(float %s.ig, float %s.t35)
  %s.t37 = call float @llvm.maxnum.f32(float %s.a0, float %s.b3)
  %s.t38 = call float @llvm.maxnum.f32(float %s.c2, float %s.d1)
  %s.t39 = call float @llvm.maxnum.f32(float %s.t37, float %s.t38)
  %s.t40 = call float @llvm.maxnum.f32(float %s.ig, float %s.t39)
  %s.t41 = fsub float %s.t40, %s.t36
  %s.t42a = fmul float %s.t41, 0.25
  %s.id = and i32 %third, 7
  %s.is5 = icmp eq i32 %s.id, 5
  %s.cap = select i1 %s.is5, float 0x3F98181820000000, float 1.0
  %s.t42 = call float @llvm.minnum.f32(float %s.t42a, float %s.cap)
  %s.t43 = fsub float %s.t36, %s.t42
  %s.t44 = call float @llvm.maxnum.f32(float %s.t32, float %s.t43)
  %s.t45 = fadd float %s.t40, %s.t42
  %s.t46 = call float @llvm.minnum.f32(float %s.t44, float %s.t45)
  %s.t48 = fsub float %s.t46, %s.ig
  %s.ad = fsub float %s.al, %c
  %s.a4 = call float @llvm.fabs.f32(float %s.ad)
  %s.done = fcmp olt float %s.a4, 0x3F60624DE0000000
  %s.t47 = select i1 %s.done, float 0.0, float %s.t48
  %s.og = fadd float %s.ig, %s.t47
  %s.or = fadd float %s.ir, %s.t47
  %s.ob = fadd float %s.ib, %s.t47
  %s.thru = icmp ugt i32 %third, 7
  br i1 %s.thru, label %keep, label %write

keep:
  %h.w = fmul float %s.t47, %row
  %h.a = call float @llvm.fabs.f32(float %h.w)
  %h.no = fcmp olt float %h.a, 0x3FEFFF2E40000000
  %h.s = select i1 %h.no, float 0.0, float %h.w
  %h.r = call float @llvm.rint.f32(float %h.s)
  %h.lo = call float @llvm.maxnum.f32(float %h.r, float -127.0)
  %h.hi = call float @llvm.minnum.f32(float %h.lo, float 127.0)
  %h.i = fptosi float %h.hi to i32
  %h.yes = icmp ne i32 %h.i, 0
  %h.m = call i64 @llvm.amdgcn.ballot.i64(i1 %h.yes)
  %h.any = icmp ne i64 %h.m, 0
  %h.g = call { ptr addrspace(1), ptr addrspace(1) } @block(ptr addrspace(4) %tbl, i32 %gx, i32 %gy)
  %h.d = extractvalue { ptr addrspace(1), ptr addrspace(1) } %h.g, 0
  %h.f = extractvalue { ptr addrspace(1), ptr addrspace(1) } %h.g, 1
  br i1 %h.any, label %keep2, label %keep3

keep2:
  %h.c = trunc i32 %h.i to i8
  %h.t = zext i32 %tid to i64
  %h.p = getelementptr i8, ptr addrspace(1) %h.d, i64 %h.t
  store i8 %h.c, ptr addrspace(1) %h.p, align 1
  br label %keep3

keep3:
  %h.one = icmp eq i32 %tid, 0
  br i1 %h.one, label %keep4, label %end

keep4:
  %h.b = zext i1 %h.any to i8
  store i8 %h.b, ptr addrspace(1) %h.f, align 1
  %h.gi = or i32 %gx, %gy
  %h.g3 = and i32 %h.gi, 3
  %h.g0 = icmp eq i32 %h.g3, 0
  %h.13 = icmp eq i32 %third, 13
  %h.n0 = and i1 %h.g0, %h.13
  %h.n1 = and i1 %h.n0, %h.any
  br i1 %h.n1, label %keep5, label %end

keep5:
  %h.ci = ptrtoint ptr addrspace(4) %tbl to i64
  %h.c0 = add i64 %h.ci, 224
  %h.q = inttoptr i64 %h.c0 to ptr addrspace(1)
  %h.old = atomicrmw add ptr addrspace(1) %h.q, i32 1 monotonic
  br label %end

write:
  %r = phi float [ %or0, %keys ], [ %c.r0, %controller ], [ %p.r, %plus ], [ %q.r, %undone ], [ %k.r, %copy ], [ %s.or, %pre ], [ %b.r, %back2 ]
  %gg = phi float [ %g2, %keys ], [ %c.g0, %controller ], [ %p.t95, %plus ], [ %q.g, %undone ], [ %k.g, %copy ], [ %s.og, %pre ], [ %b.gr, %back2 ]
  %bl = phi float [ %ob0, %keys ], [ %c.b0, %controller ], [ %p.b, %plus ], [ %q.b, %undone ], [ %k.b, %copy ], [ %s.ob, %pre ], [ %b.b, %back2 ]
  %al = phi float [ 1.0, %keys ], [ 1.0, %controller ], [ 1.0, %plus ], [ 1.0, %undone ], [ %k.al, %copy ], [ 1.0, %pre ], [ %b.al, %back2 ]
  %or = call float @sat(float %r)
  %og = call float @sat(float %gg)
  %ob = call float @sat(float %bl)
  %o0 = insertelement <4 x float> undef, float %or, i32 0
  %o1 = insertelement <4 x float> %o0, float %og, i32 1
  %o2 = insertelement <4 x float> %o1, float %ob, i32 2
  %o3 = insertelement <4 x float> %o2, float %al, i32 3
  %pto = getelementptr i8, ptr addrspace(4) %tbl, i64 32
  %to = load <8 x i32>, ptr addrspace(4) %pto, align 32, !invariant.load !0
  call void @llvm.amdgcn.image.store.2d.v4f32.i32(<4 x float> %o3, i32 15, i32 %x, i32 %y, <8 x i32> %to, i32 0, i32 0)
  br label %end

end:
  ret void
}

attributes #0 = { "amdgpu-flat-work-group-size"="64,64" "denormal-fp-math-f32"="preserve-sign,preserve-sign" "unsafe-fp-math"="true" "no-signed-zeros-fp-math"="true" }
!0 = !{}
