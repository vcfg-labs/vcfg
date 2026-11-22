; user_sgprs=2
; tgid_y=1
; ORDGPU A1' (2.36 canvas tier only, c236tr "ordA" / "ord"; never the classic path): the L3 colour images of the ORDSEL
; endpoint fields (E:/ngfg/port/scan/newsearch/ns.py EPO.run with ep_l3 = 1: avg_pool2d x 3 of the frame = 8x8 box means,
; RGB), 240 x 135 texels per image, stored as 16_16_16_16 UNORM (r | g << 16, b) at pitch 256 so that ep8 / ok8 / ev8
; sample them with the bilinear sampler through T#s (+0x260 slot 0, +0x280 slot 1).
; Slots: B goes to slot r, A to slot r ^ 1 (r = flags bit 1, the pyramid parity). With flags bit 0 (the previous pair
; ran ordA / ord on seq - 1: its B is this A, already in slot r ^ 1) the dispatch is 30 x 17 and builds only B; else
; 30 x 34 and groups gy >= 17 build A from T#prev.
; One thread per texel, a 64-lane group = 8x8 texels; a texel = 16 bilinear 2x2 averages (L1 texels) at unnormalised
; (8x + 1 + 2i, 8y + 1 + 2j), L2 = ((l00 + l10) + (l01 + l11)) / 4 of each 2x2 of them, L3 = the same of the 4 L2,
; then round(v * 65535).
;   A3: the 4 L2 texels of each L3 texel are stored too (the 'q2' mid cost of ORDSEL's trigger / re-search samples them):
; 480 x 270, 2_10_10_10 UNORM (r | g << 10 | b << 20), pitch 512, the same slots (B: r, A: r ^ 1), V#L2 at +0x1B0.
; A2's event bins (V#ORD +0, 10 x 8160 dwords) are zeroed here, by the B groups (32,640 threads, 3 dwords each), before
; ev8 adds into them.
; table: +0x00 T#prev (A), +0x20 T#cur (B), +0x60 S#, +0x1B0 V#L2 (2 x 0x87000 bytes), +0x2A0 V#L3 (2 x 0x43800 bytes),
;        +0x2C0 flags, +0x2D0 V#ORD
target triple = "amdgcn--"
declare <4 x float> @llvm.amdgcn.image.sample.lz.2d.v4f32.f32(i32 immarg, float, float, <8 x i32>, <4 x i32>, i1 immarg, i32 immarg, i32 immarg)
declare void @llvm.amdgcn.raw.buffer.store.v2i32(<2 x i32>, <4 x i32>, i32, i32, i32 immarg)
declare void @llvm.amdgcn.raw.buffer.store.i32(i32, <4 x i32>, i32, i32, i32 immarg)
declare float @llvm.maxnum.f32(float, float)
declare float @llvm.minnum.f32(float, float)

define internal <4 x float> @smp(<8 x i32> %t, <4 x i32> %sm, float %u, float %v) alwaysinline {
  %r = call <4 x float> @llvm.amdgcn.image.sample.lz.2d.v4f32.f32(i32 15, float %u, float %v, <8 x i32> %t, <4 x i32> %sm, i1 false, i32 0, i32 0)
  ret <4 x float> %r
}

; the L2 texel whose 4x4 full px block starts at (x0, y0): 4 bilinear 2x2 averages, ((s0 + s1) + (s2 + s3)) / 4
define internal <4 x float> @m4(<8 x i32> %t, <4 x i32> %sm, i32 %x0i, i32 %y0i) alwaysinline {
  %x0f = sitofp i32 %x0i to float
  %y0f = sitofp i32 %y0i to float
  %xa = fadd float %x0f, 1.0
  %xb = fadd float %x0f, 3.0
  %ya = fadd float %y0f, 1.0
  %yb = fadd float %y0f, 3.0
  %s0 = call <4 x float> @smp(<8 x i32> %t, <4 x i32> %sm, float %xa, float %ya)
  %s1 = call <4 x float> @smp(<8 x i32> %t, <4 x i32> %sm, float %xb, float %ya)
  %s2 = call <4 x float> @smp(<8 x i32> %t, <4 x i32> %sm, float %xa, float %yb)
  %s3 = call <4 x float> @smp(<8 x i32> %t, <4 x i32> %sm, float %xb, float %yb)
  %a01 = fadd <4 x float> %s0, %s1
  %a23 = fadd <4 x float> %s2, %s3
  %a = fadd <4 x float> %a01, %a23
  %r = fmul <4 x float> %a, <float 0.25, float 0.25, float 0.25, float 0.25>
  ret <4 x float> %r
}

; the L3 texel (x, y): the mean of the 4 L2 texels of its 8x8 full px block
define internal <4 x float> @m8(<8 x i32> %t, <4 x i32> %sm, i32 %x, i32 %y) alwaysinline {
  %x0 = shl i32 %x, 3
  %y0 = shl i32 %y, 3
  %x1 = add i32 %x0, 4
  %y1 = add i32 %y0, 4
  %l00 = call <4 x float> @m4(<8 x i32> %t, <4 x i32> %sm, i32 %x0, i32 %y0)
  %l10 = call <4 x float> @m4(<8 x i32> %t, <4 x i32> %sm, i32 %x1, i32 %y0)
  %l01 = call <4 x float> @m4(<8 x i32> %t, <4 x i32> %sm, i32 %x0, i32 %y1)
  %l11 = call <4 x float> @m4(<8 x i32> %t, <4 x i32> %sm, i32 %x1, i32 %y1)
  %a01 = fadd <4 x float> %l00, %l10
  %a23 = fadd <4 x float> %l01, %l11
  %a = fadd <4 x float> %a01, %a23
  %r = fmul <4 x float> %a, <float 0.25, float 0.25, float 0.25, float 0.25>
  ret <4 x float> %r
}

; the L3 texel (x, y) as @m8, storing its 4 L2 texels
define internal <4 x float> @m8s(<8 x i32> %t, <4 x i32> %sm, <4 x i32> %vl2, i32 %slot, i32 %x, i32 %y) alwaysinline {
  %x0 = shl i32 %x, 3
  %y0 = shl i32 %y, 3
  %x1 = add i32 %x0, 4
  %y1 = add i32 %y0, 4
  %l00 = call <4 x float> @m4(<8 x i32> %t, <4 x i32> %sm, i32 %x0, i32 %y0)
  %l10 = call <4 x float> @m4(<8 x i32> %t, <4 x i32> %sm, i32 %x1, i32 %y0)
  %l01 = call <4 x float> @m4(<8 x i32> %t, <4 x i32> %sm, i32 %x0, i32 %y1)
  %l11 = call <4 x float> @m4(<8 x i32> %t, <4 x i32> %sm, i32 %x1, i32 %y1)
  %x2 = shl i32 %x, 1
  %y2 = shl i32 %y, 1
  %x2p = add i32 %x2, 1
  %y2p = add i32 %y2, 1
  call void @l2st(<4 x i32> %vl2, i32 %slot, i32 %x2, i32 %y2, <4 x float> %l00)
  call void @l2st(<4 x i32> %vl2, i32 %slot, i32 %x2p, i32 %y2, <4 x float> %l10)
  call void @l2st(<4 x i32> %vl2, i32 %slot, i32 %x2, i32 %y2p, <4 x float> %l01)
  call void @l2st(<4 x i32> %vl2, i32 %slot, i32 %x2p, i32 %y2p, <4 x float> %l11)
  %a01 = fadd <4 x float> %l00, %l10
  %a23 = fadd <4 x float> %l01, %l11
  %a = fadd <4 x float> %a01, %a23
  %r = fmul <4 x float> %a, <float 0.25, float 0.25, float 0.25, float 0.25>
  ret <4 x float> %r
}

; unorm10 of a channel: round(sat(v) * 1023)
define internal i32 @u10(float %v) alwaysinline {
  %a = call float @llvm.maxnum.f32(float %v, float 0.0)
  %b = call float @llvm.minnum.f32(float %a, float 1.0)
  %s = fmul float %b, 1023.0
  %h = fadd float %s, 0.5
  %q = fptoui float %h to i32
  ret i32 %q
}

; the 2_10_10_10 word of an L2 texel into slot s at (x2, y2)
define internal void @l2st(<4 x i32> %vl2, i32 %slot, i32 %x2, i32 %y2, <4 x float> %m) alwaysinline {
  %r = extractelement <4 x float> %m, i32 0
  %g = extractelement <4 x float> %m, i32 1
  %b = extractelement <4 x float> %m, i32 2
  %qr = call i32 @u10(float %r)
  %qg = call i32 @u10(float %g)
  %qb = call i32 @u10(float %b)
  %qg1 = shl i32 %qg, 10
  %qb1 = shl i32 %qb, 20
  %w0 = or i32 %qr, %qg1
  %w = or i32 %w0, %qb1
  %row = shl i32 %y2, 9
  %idx = add i32 %row, %x2
  %ib = shl i32 %idx, 2
  %sb = mul i32 %slot, 552960                      ; 0x87000 = 512 * 270 * 4
  %off = add i32 %sb, %ib
  call void @llvm.amdgcn.raw.buffer.store.i32(i32 %w, <4 x i32> %vl2, i32 %off, i32 0, i32 0)
  ret void
}

; unorm16 of a channel: round(sat(v) * 65535)
define internal i32 @u16(float %v) alwaysinline {
  %a = call float @llvm.maxnum.f32(float %v, float 0.0)
  %b = call float @llvm.minnum.f32(float %a, float 1.0)
  %s = fmul float %b, 65535.0
  %h = fadd float %s, 0.5
  %q = fptoui float %h to i32
  ret i32 %q
}

; the packed texel (r | g << 16, b) of L3 texel (x, y) of texture %t; its 4 L2 texels go to slot %slot of V#L2
define internal <2 x i32> @texel(<8 x i32> %t, <4 x i32> %sm, <4 x i32> %vl2, i32 %slot, i32 %x, i32 %y) alwaysinline {
  %m = call <4 x float> @m8s(<8 x i32> %t, <4 x i32> %sm, <4 x i32> %vl2, i32 %slot, i32 %x, i32 %y)
  %r = extractelement <4 x float> %m, i32 0
  %g = extractelement <4 x float> %m, i32 1
  %b = extractelement <4 x float> %m, i32 2
  %qr = call i32 @u16(float %r)
  %qg = call i32 @u16(float %g)
  %qb = call i32 @u16(float %b)
  %qg16 = shl i32 %qg, 16
  %w0 = or i32 %qr, %qg16
  %p0 = insertelement <2 x i32> undef, i32 %w0, i32 0
  %p1 = insertelement <2 x i32> %p0, i32 %qb, i32 1
  ret <2 x i32> %p1
}

; thread tid of group (gx, gy): its texel into slot (B: r, A: r ^ 1); the B groups zero 3 dwords of the bins each
define internal void @el3px(<8 x i32> %tp, <8 x i32> %tc, <4 x i32> %sm, <4 x i32> %vl3, <4 x i32> %vor, <4 x i32> %vl2, i32 %flags, i32 %gx, i32 %gy, i32 %tid) alwaysinline {
entry:
  %isa = icmp uge i32 %gy, 17                       ; groups 17..33: A (cold dispatch only)
  br i1 %isa, label %img, label %zero
zero:
  %gr = mul i32 %gy, 30
  %gi = add i32 %gr, %gx
  %g64 = shl i32 %gi, 6
  %t0 = add i32 %g64, %tid                          ; 0 .. 32639
  %o0 = shl i32 %t0, 2
  call void @llvm.amdgcn.raw.buffer.store.i32(i32 0, <4 x i32> %vor, i32 %o0, i32 0, i32 0)
  %t1 = add i32 %t0, 32640
  %o1 = shl i32 %t1, 2
  call void @llvm.amdgcn.raw.buffer.store.i32(i32 0, <4 x i32> %vor, i32 %o1, i32 0, i32 0)
  %t2 = add i32 %t0, 65280
  %z2 = icmp ult i32 %t2, 81600                     ; 10 channels x 8160 blocks
  br i1 %z2, label %zero2, label %img
zero2:
  %o2 = shl i32 %t2, 2
  call void @llvm.amdgcn.raw.buffer.store.i32(i32 0, <4 x i32> %vor, i32 %o2, i32 0, i32 0)
  br label %img
img:
  %gya = sub i32 %gy, 17
  %gyy = select i1 %isa, i32 %gya, i32 %gy
  %t = select i1 %isa, <8 x i32> %tp, <8 x i32> %tc
  %r0 = lshr i32 %flags, 1
  %r = and i32 %r0, 1
  %ra = xor i32 %r, 1
  %slot = select i1 %isa, i32 %ra, i32 %r
  %lx = and i32 %tid, 7
  %ly = lshr i32 %tid, 3
  %gx8 = shl i32 %gx, 3
  %gy8 = shl i32 %gyy, 3
  %x = add i32 %gx8, %lx
  %y = add i32 %gy8, %ly
  %iny = icmp ult i32 %y, 135
  br i1 %iny, label %wr, label %exit
wr:
  %px = call <2 x i32> @texel(<8 x i32> %t, <4 x i32> %sm, <4 x i32> %vl2, i32 %slot, i32 %x, i32 %y)
  %row = shl i32 %y, 8
  %idx = add i32 %row, %x
  %ib = shl i32 %idx, 3
  %sb = mul i32 %slot, 276480                      ; 0x43800 = 256 * 135 * 8
  %off = add i32 %sb, %ib
  call void @llvm.amdgcn.raw.buffer.store.v2i32(<2 x i32> %px, <4 x i32> %vl3, i32 %off, i32 0, i32 0)
  br label %exit
exit:
  ret void
}

define amdgpu_cs void @main(ptr addrspace(4) inreg %tbl, i32 inreg %gx, i32 inreg %gy, i32 %tid) #0 {
entry:
  %tp = load <8 x i32>, ptr addrspace(4) %tbl, align 32, !invariant.load !0
  %ptc = getelementptr i8, ptr addrspace(4) %tbl, i64 32
  %tc = load <8 x i32>, ptr addrspace(4) %ptc, align 32, !invariant.load !0
  %psm = getelementptr i8, ptr addrspace(4) %tbl, i64 96
  %sm = load <4 x i32>, ptr addrspace(4) %psm, align 16, !invariant.load !0
  %pl3 = getelementptr i8, ptr addrspace(4) %tbl, i64 672
  %vl3 = load <4 x i32>, ptr addrspace(4) %pl3, align 16, !invariant.load !0
  %pfl = getelementptr i8, ptr addrspace(4) %tbl, i64 704
  %flags = load i32, ptr addrspace(4) %pfl, align 4, !invariant.load !0
  %por = getelementptr i8, ptr addrspace(4) %tbl, i64 720
  %vor = load <4 x i32>, ptr addrspace(4) %por, align 16, !invariant.load !0
  %pl2 = getelementptr i8, ptr addrspace(4) %tbl, i64 432
  %vl2 = load <4 x i32>, ptr addrspace(4) %pl2, align 16, !invariant.load !0
  call void @el3px(<8 x i32> %tp, <8 x i32> %tc, <4 x i32> %sm, <4 x i32> %vl3, <4 x i32> %vor, <4 x i32> %vl2, i32 %flags, i32 %gx, i32 %gy, i32 %tid)
  ret void
}

attributes #0 = { "amdgpu-flat-work-group-size"="64,64" "denormal-fp-math-f32"="preserve-sign,preserve-sign" }
!0 = !{}
