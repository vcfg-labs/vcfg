; user_sgprs=4
; tgid_y=1
; rout8 (scene_rect.h), behind a generated frame of a game whose scene fills a rectangle of the picture: over four strips, the border and a band
; inside it. Outside the rectangle: the pixels of the real frame B. Inside, a pixel whose place in A or in B lies outside the rectangle comes
; from the other frame alone, unless a HUD stands there; when nothing is left, from B as it stands. All other pixels are not written.
; user data: s0-1 table, s2 / s3 = the strip's first pixel. table: +0x00 T# A, +0x20 T# B, +0x40 T# generated frame, +0x60 T# velocity (rin8's), +0x80 decode
; {ax, ay, bx, by} to pixels, +0x90 rectangle {x0, y0, x1, y1}, +0xA0 {t as a float; bit 0: A may be read, bit 1: the band; 0; 0}, +0xB0 S#
target triple = "amdgcn--"
declare <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 immarg, i32, i32, <8 x i32>, i32 immarg, i32 immarg)
declare <4 x float> @llvm.amdgcn.image.sample.lz.2d.v4f32.f32(i32 immarg, float, float, <8 x i32>, <4 x i32>, i1 immarg, i32 immarg, i32 immarg)
declare void @llvm.amdgcn.image.store.2d.v4f32.i32(<4 x float>, i32 immarg, i32, i32, <8 x i32>, i32 immarg, i32 immarg)
declare float @llvm.fabs.f32(float)
declare i32 @llvm.smax.i32(i32, i32)
declare i32 @llvm.smin.i32(i32, i32)
declare float @llvm.maxnum.f32(float, float)
declare float @llvm.minnum.f32(float, float)

define internal float @clean(float %v) alwaysinline {
  %a = call float @llvm.fabs.f32(float %v)
  %o = fcmp olt float %a, 1024.0
  %r = select i1 %o, float %v, float 0.0
  ret float %r
}
define internal i1 @within(float %x, float %y, <4 x float> %r) alwaysinline {
  %x0 = extractelement <4 x float> %r, i32 0
  %y0 = extractelement <4 x float> %r, i32 1
  %x1 = extractelement <4 x float> %r, i32 2
  %y1 = extractelement <4 x float> %r, i32 3
  %a = fcmp oge float %x, %x0
  %b = fcmp oge float %y, %y0
  %c = fcmp olt float %x, %x1
  %d = fcmp olt float %y, %y1
  %e = and i1 %a, %b
  %f = and i1 %c, %d
  %g = and i1 %e, %f
  ret i1 %g
}
; vector of the pixel at (x, y), pixels of the picture
define internal <2 x float> @vec(<8 x i32> %t, <4 x float> %d, float %x, float %y) alwaysinline {
  %hx = fmul float %x, 0.5
  %hy = fmul float %y, 0.5
  %mx = call float @llvm.minnum.f32(float %hx, float 959.0)
  %my = call float @llvm.minnum.f32(float %hy, float 539.0)
  %nx = call float @llvm.maxnum.f32(float %mx, float 0.0)
  %ny = call float @llvm.maxnum.f32(float %my, float 0.0)
  %ix = fptoui float %nx to i32
  %iy = fptoui float %ny to i32
  %c = call <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 3, i32 %ix, i32 %iy, <8 x i32> %t, i32 0, i32 0)
  %c0 = extractelement <4 x float> %c, i32 0
  %c1 = extractelement <4 x float> %c, i32 1
  %ax = extractelement <4 x float> %d, i32 0
  %ay = extractelement <4 x float> %d, i32 1
  %bx = extractelement <4 x float> %d, i32 2
  %by = extractelement <4 x float> %d, i32 3
  %p = fmul float %c0, %ax
  %q = fmul float %c1, %ay
  %vx = fadd float %p, %bx
  %vy = fadd float %q, %by
  %wx = call float @clean(float %vx)
  %wy = call float @clean(float %vy)
  %r0 = insertelement <2 x float> undef, float %wx, i32 0
  %r = insertelement <2 x float> %r0, float %wy, i32 1
  ret <2 x float> %r
}
; bilinear, no texel from outside the rectangle
define internal <4 x float> @pick(<8 x i32> %t, <4 x i32> %s, <4 x float> %r, float %x, float %y) alwaysinline {
  %x0 = extractelement <4 x float> %r, i32 0
  %y0 = extractelement <4 x float> %r, i32 1
  %x1 = extractelement <4 x float> %r, i32 2
  %y1 = extractelement <4 x float> %r, i32 3
  %lx = fadd float %x0, 0.5
  %ly = fadd float %y0, 0.5
  %hx = fadd float %x1, -0.5
  %hy = fadd float %y1, -0.5
  %a = call float @llvm.maxnum.f32(float %x, float %lx)
  %b = call float @llvm.minnum.f32(float %a, float %hx)
  %c = call float @llvm.maxnum.f32(float %y, float %ly)
  %d = call float @llvm.minnum.f32(float %c, float %hy)
  %u = fmul float %b, 0x3F41111120000000
  %v = fmul float %d, 0x3F4E573AC0000000
  %o = call <4 x float> @llvm.amdgcn.image.sample.lz.2d.v4f32.f32(i32 15, float %u, float %v, <8 x i32> %t, <4 x i32> %s, i1 false, i32 0, i32 0)
  ret <4 x float> %o
}

define internal i1 @same(<8 x i32> %ta, <8 x i32> %tb, i32 %x, i32 %y, i32 %dx, i32 %dy) alwaysinline {
  %a0 = add i32 %x, %dx
  %b0 = add i32 %y, %dy
  %a1 = call i32 @llvm.smax.i32(i32 %a0, i32 0)
  %b1 = call i32 @llvm.smax.i32(i32 %b0, i32 0)
  %a2 = call i32 @llvm.smin.i32(i32 %a1, i32 1919)
  %b2 = call i32 @llvm.smin.i32(i32 %b1, i32 1079)
  %pa = call <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 7, i32 %a2, i32 %b2, <8 x i32> %ta, i32 0, i32 0)
  %pb = call <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 7, i32 %a2, i32 %b2, <8 x i32> %tb, i32 0, i32 0)
  %df = fsub <4 x float> %pa, %pb
  %d0 = extractelement <4 x float> %df, i32 0
  %d1 = extractelement <4 x float> %df, i32 1
  %d2 = extractelement <4 x float> %df, i32 2
  %e0 = call float @llvm.fabs.f32(float %d0)
  %e1 = call float @llvm.fabs.f32(float %d1)
  %e2 = call float @llvm.fabs.f32(float %d2)
  %m0 = call float @llvm.maxnum.f32(float %e0, float %e1)
  %m1 = call float @llvm.maxnum.f32(float %m0, float %e2)
  %r = fcmp olt float %m1, 0x3F847AE140000000
  ret i1 %r
}

; green of A at a pixel, and whether B is within 1/16 of it in every channel
define internal { float, i1 } @near(<8 x i32> %ta, <8 x i32> %tb, i32 %x, i32 %y, i32 %dx, i32 %dy) alwaysinline {
  %a0 = add i32 %x, %dx
  %b0 = add i32 %y, %dy
  %a1 = call i32 @llvm.smax.i32(i32 %a0, i32 0)
  %b1 = call i32 @llvm.smax.i32(i32 %b0, i32 0)
  %a2 = call i32 @llvm.smin.i32(i32 %a1, i32 1919)
  %b2 = call i32 @llvm.smin.i32(i32 %b1, i32 1079)
  %pa = call <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 7, i32 %a2, i32 %b2, <8 x i32> %ta, i32 0, i32 0)
  %pb = call <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 7, i32 %a2, i32 %b2, <8 x i32> %tb, i32 0, i32 0)
  %df = fsub <4 x float> %pa, %pb
  %d0 = extractelement <4 x float> %df, i32 0
  %d1 = extractelement <4 x float> %df, i32 1
  %d2 = extractelement <4 x float> %df, i32 2
  %e0 = call float @llvm.fabs.f32(float %d0)
  %e1 = call float @llvm.fabs.f32(float %d1)
  %e2 = call float @llvm.fabs.f32(float %d2)
  %m0 = call float @llvm.maxnum.f32(float %e0, float %e1)
  %m1 = call float @llvm.maxnum.f32(float %m0, float %e2)
  %q = fcmp olt float %m1, 6.250000e-02
  %g = extractelement <4 x float> %pa, i32 1
  %r0 = insertvalue { float, i1 } undef, float %g, 0
  %r = insertvalue { float, i1 } %r0, i1 %q, 1
  ret { float, i1 } %r
}
; the place (x, y) shows the same thing in A and in B, and a thing with contrast (3/16): the pixel and two corners
; of one side of a 7x7 patch. A HUD, no matter what the vector says
define internal i1 @stands(<8 x i32> %ta, <8 x i32> %tb, float %x, float %y) alwaysinline {
  %xp = call float @llvm.maxnum.f32(float %x, float 0.0)
  %yp = call float @llvm.maxnum.f32(float %y, float 0.0)
  %xi = fptoui float %xp to i32
  %yi = fptoui float %yp to i32
  %n0 = call { float, i1 } @near(<8 x i32> %ta, <8 x i32> %tb, i32 %xi, i32 %yi, i32 0, i32 0)
  %g0 = extractvalue { float, i1 } %n0, 0
  %s0 = extractvalue { float, i1 } %n0, 1
  %n1 = call { float, i1 } @near(<8 x i32> %ta, <8 x i32> %tb, i32 %xi, i32 %yi, i32 -3, i32 -3)
  %g1 = extractvalue { float, i1 } %n1, 0
  %s1 = extractvalue { float, i1 } %n1, 1
  %n2 = call { float, i1 } @near(<8 x i32> %ta, <8 x i32> %tb, i32 %xi, i32 %yi, i32 3, i32 -3)
  %g2 = extractvalue { float, i1 } %n2, 0
  %s2 = extractvalue { float, i1 } %n2, 1
  %n3 = call { float, i1 } @near(<8 x i32> %ta, <8 x i32> %tb, i32 %xi, i32 %yi, i32 -3, i32 3)
  %g3 = extractvalue { float, i1 } %n3, 0
  %s3 = extractvalue { float, i1 } %n3, 1
  %n4 = call { float, i1 } @near(<8 x i32> %ta, <8 x i32> %tb, i32 %xi, i32 %yi, i32 3, i32 3)
  %g4 = extractvalue { float, i1 } %n4, 0
  %s4 = extractvalue { float, i1 } %n4, 1
  %h1 = call float @llvm.maxnum.f32(float %g0, float %g1)
  %l1 = call float @llvm.minnum.f32(float %g0, float %g1)
  %h2 = call float @llvm.maxnum.f32(float %h1, float %g2)
  %l2 = call float @llvm.minnum.f32(float %l1, float %g2)
  %h3 = call float @llvm.maxnum.f32(float %h2, float %g3)
  %l3 = call float @llvm.minnum.f32(float %l2, float %g3)
  %h4 = call float @llvm.maxnum.f32(float %h3, float %g4)
  %l4 = call float @llvm.minnum.f32(float %l3, float %g4)
  %w = fsub float %h4, %l4
  %c = fcmp ogt float %w, 1.875000e-01
  %p1 = and i1 %s1, %s2
  %p2 = and i1 %s3, %s4
  %p3 = and i1 %s1, %s3
  %p4 = and i1 %s2, %s4
  %o1 = or i1 %p1, %p2
  %o2 = or i1 %p3, %p4
  %o3 = or i1 %o1, %o2
  %a = and i1 %s0, %o3
  %r = and i1 %a, %c
  ret i1 %r
}

define amdgpu_cs void @main(ptr addrspace(4) inreg %tbl, i32 inreg %ox, i32 inreg %oy, i32 inreg %gx, i32 inreg %gy, i32 %tid) #0 {
entry:
  %ta = load <8 x i32>, ptr addrspace(4) %tbl, align 32, !invariant.load !0
  %p1 = getelementptr i8, ptr addrspace(4) %tbl, i64 32
  %tb = load <8 x i32>, ptr addrspace(4) %p1, align 32, !invariant.load !0
  %p2 = getelementptr i8, ptr addrspace(4) %tbl, i64 64
  %tm = load <8 x i32>, ptr addrspace(4) %p2, align 32, !invariant.load !0
  %p3 = getelementptr i8, ptr addrspace(4) %tbl, i64 96
  %tv = load <8 x i32>, ptr addrspace(4) %p3, align 32, !invariant.load !0
  %p4 = getelementptr i8, ptr addrspace(4) %tbl, i64 128
  %dc = load <4 x float>, ptr addrspace(4) %p4, align 16, !invariant.load !0
  %p5 = getelementptr i8, ptr addrspace(4) %tbl, i64 144
  %rc = load <4 x float>, ptr addrspace(4) %p5, align 16, !invariant.load !0
  %p6 = getelementptr i8, ptr addrspace(4) %tbl, i64 160
  %fl = load <4 x i32>, ptr addrspace(4) %p6, align 16, !invariant.load !0
  %p7 = getelementptr i8, ptr addrspace(4) %tbl, i64 176
  %sm = load <4 x i32>, ptr addrspace(4) %p7, align 16, !invariant.load !0
  %ti = extractelement <4 x i32> %fl, i32 0
  %t = bitcast i32 %ti to float
  %s = fsub float 1.0, %t
  %f1 = extractelement <4 x i32> %fl, i32 1
  %fa = and i32 %f1, 1
  %aon = icmp ne i32 %fa, 0
  %fb = and i32 %f1, 2
  %band = icmp ne i32 %fb, 0
  %lx = and i32 %tid, 7
  %ly = lshr i32 %tid, 3
  %gx8 = shl i32 %gx, 3
  %gy8 = shl i32 %gy, 3
  %x8 = add i32 %gx8, %lx
  %y8 = add i32 %gy8, %ly
  %x = add i32 %x8, %ox
  %y = add i32 %y8, %oy
  %inx = icmp ult i32 %x, 1920
  %iny = icmp ult i32 %y, 1080
  %in = and i1 %inx, %iny
  br i1 %in, label %work, label %exit
work:
  %xi = uitofp i32 %x to float
  %yi = uitofp i32 %y to float
  %xf = fadd float %xi, 0.5
  %yf = fadd float %yi, 0.5
  %inside = call i1 @within(float %xf, float %yf, <4 x float> %rc)
  br i1 %inside, label %scene, label %real
scene:
  br i1 %band, label %look, label %exit
look:
  %v1 = call <2 x float> @vec(<8 x i32> %tv, <4 x float> %dc, float %xf, float %yf)
  %vx = extractelement <2 x float> %v1, i32 0
  %vy = extractelement <2 x float> %v1, i32 1
  %adx = fmul float %vx, %t
  %ady = fmul float %vy, %t
  %bdx = fmul float %vx, %s
  %bdy = fmul float %vy, %s
  %ax = fadd float %xf, %adx
  %ay = fadd float %yf, %ady
  %bx = fsub float %xf, %bdx
  %by = fsub float %yf, %bdy
  %ain = call i1 @within(float %ax, float %ay, <4 x float> %rc)
  %bin = call i1 @within(float %bx, float %by, <4 x float> %rc)
  %both = and i1 %ain, %bin
  br i1 %both, label %exit, label %mend
mend:
  ; what stands still on the screen (HUD) stays
  %pb = call <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 15, i32 %x, i32 %y, <8 x i32> %tb, i32 0, i32 0)
  br i1 %aon, label %still, label %place
still:
  ; the pixel, and its two neighbours in a row or in a column: one alone is equal by chance here and there in any moving picture
  %s0 = call i1 @same(<8 x i32> %ta, <8 x i32> %tb, i32 %x, i32 %y, i32 0, i32 0)
  %s1 = call i1 @same(<8 x i32> %ta, <8 x i32> %tb, i32 %x, i32 %y, i32 -1, i32 0)
  %s2 = call i1 @same(<8 x i32> %ta, <8 x i32> %tb, i32 %x, i32 %y, i32 1, i32 0)
  %s3 = call i1 @same(<8 x i32> %ta, <8 x i32> %tb, i32 %x, i32 %y, i32 0, i32 -1)
  %s4 = call i1 @same(<8 x i32> %ta, <8 x i32> %tb, i32 %x, i32 %y, i32 0, i32 1)
  %sh = and i1 %s1, %s2
  %sv = and i1 %s3, %s4
  %sn = or i1 %sh, %sv
  %st = and i1 %s0, %sn
  br i1 %st, label %put, label %place
place:
  br i1 %bin, label %fromb, label %trya
fromb:
  ; the vector of the place in B, one step; one that leads out again is none
  %v2 = call <2 x float> @vec(<8 x i32> %tv, <4 x float> %dc, float %bx, float %by)
  %wx = extractelement <2 x float> %v2, i32 0
  %wy = extractelement <2 x float> %v2, i32 1
  %cdx = fmul float %wx, %s
  %cdy = fmul float %wy, %s
  %cx = fsub float %xf, %cdx
  %cy = fsub float %yf, %cdy
  %cin = call i1 @within(float %cx, float %cy, <4 x float> %rc)
  %ex = select i1 %cin, float %cx, float %bx
  %ey = select i1 %cin, float %cy, float %by
  br i1 %aon, label %hudb, label %takeb
hudb:
  %hb = call i1 @stands(<8 x i32> %ta, <8 x i32> %tb, float %ex, float %ey)
  br i1 %hb, label %put, label %takeb
takeb:
  %qb = call <4 x float> @pick(<8 x i32> %tb, <4 x i32> %sm, <4 x float> %rc, float %ex, float %ey)
  br label %put
trya:
  %aok = and i1 %aon, %ain
  br i1 %aok, label %huda, label %put
huda:
  %ha = call i1 @stands(<8 x i32> %ta, <8 x i32> %tb, float %ax, float %ay)
  br i1 %ha, label %put, label %froma
froma:
  %qa = call <4 x float> @pick(<8 x i32> %ta, <4 x i32> %sm, <4 x float> %rc, float %ax, float %ay)
  br label %put
real:
  %rb = call <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 15, i32 %x, i32 %y, <8 x i32> %tb, i32 0, i32 0)
  br label %put
put:
  %c = phi <4 x float> [ %pb, %still ], [ %pb, %hudb ], [ %qb, %takeb ], [ %pb, %trya ], [ %pb, %huda ], [ %qa, %froma ], [ %rb, %real ]
  call void @llvm.amdgcn.image.store.2d.v4f32.i32(<4 x float> %c, i32 15, i32 %x, i32 %y, <8 x i32> %tm, i32 0, i32 0)
  br label %exit
exit:
  ret void
}

attributes #0 = { "amdgpu-flat-work-group-size"="64,64" "denormal-fp-math-f32"="preserve-sign,preserve-sign" }
!0 = !{}
