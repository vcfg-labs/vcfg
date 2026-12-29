; user_sgprs=2
; tgid_y=1
; rin8 (scene_rect.h): the game's scene fills a rectangle of the picture. Its velocity and depth, laid out as the whole picture at 960x540:
; one lane per 2x2 pixels, dispatch (120, 68) groups of 8x8 lanes. The corner the four pixels share is taken to the scene, the nearest of
; the four depth texels around it is the depth, and the velocity is that texel's: point sampled, nothing is averaged over an edge. The
; velocity's bits are copied as they are (the canvas reads them through a T# of the game's number format and decodes them as ever).
; Outside: the bits that decode to no motion, and the farthest depth.
; table: +0x00 T# depth, +0x20 T# velocity as UINT, +0x40 V# depth out (4 B), +0x50 V# velocity out (4 B), +0x60 rectangle {x0, y0, 1 / w, 1 / h},
; +0x70 {bit 0 depth is there, bit 1 reversed Z; the bits of no motion; far depth; 0}, +0x80 S#, +0x90 depth size {w, h}, velocity size {w, h},
; +0xA0 {1 / w, 1 / h} of the depth
target triple = "amdgcn--"
declare <4 x i32> @llvm.amdgcn.image.load.2d.v4i32.i32(i32 immarg, i32, i32, <8 x i32>, i32 immarg, i32 immarg)
declare <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 immarg, float, float, <8 x i32>, <4 x i32>, i1 immarg, i32 immarg, i32 immarg)
declare void @llvm.amdgcn.raw.buffer.store.i32(i32, <4 x i32>, i32, i32, i32 immarg)
declare float @llvm.floor.f32(float)
declare float @llvm.maxnum.f32(float, float)
declare float @llvm.minnum.f32(float, float)

define internal i32 @texel(float %u, float %n) alwaysinline {
  %a = fmul float %u, %n
  %l = fadd float %n, -1.0
  %m = call float @llvm.minnum.f32(float %a, float %l)
  %c = call float @llvm.maxnum.f32(float %m, float 0.0)
  %i = fptoui float %c to i32
  ret i32 %i
}

define amdgpu_cs void @main(ptr addrspace(4) inreg %tbl, i32 inreg %gx, i32 inreg %gy, i32 %tid) #0 {
entry:
  %tz = load <8 x i32>, ptr addrspace(4) %tbl, align 32, !invariant.load !0
  %p1 = getelementptr i8, ptr addrspace(4) %tbl, i64 32
  %tv = load <8 x i32>, ptr addrspace(4) %p1, align 32, !invariant.load !0
  %p2 = getelementptr i8, ptr addrspace(4) %tbl, i64 64
  %oz = load <4 x i32>, ptr addrspace(4) %p2, align 16, !invariant.load !0
  %p3 = getelementptr i8, ptr addrspace(4) %tbl, i64 80
  %ov = load <4 x i32>, ptr addrspace(4) %p3, align 16, !invariant.load !0
  %p4 = getelementptr i8, ptr addrspace(4) %tbl, i64 96
  %rc = load <4 x float>, ptr addrspace(4) %p4, align 16, !invariant.load !0
  %p5 = getelementptr i8, ptr addrspace(4) %tbl, i64 112
  %fl = load <4 x i32>, ptr addrspace(4) %p5, align 16, !invariant.load !0
  %p6 = getelementptr i8, ptr addrspace(4) %tbl, i64 128
  %sm = load <4 x i32>, ptr addrspace(4) %p6, align 16, !invariant.load !0
  %p7 = getelementptr i8, ptr addrspace(4) %tbl, i64 144
  %dm = load <4 x float>, ptr addrspace(4) %p7, align 16, !invariant.load !0
  %p8 = getelementptr i8, ptr addrspace(4) %tbl, i64 160
  %rd = load <2 x float>, ptr addrspace(4) %p8, align 16, !invariant.load !0
  %rzw = extractelement <2 x float> %rd, i32 0
  %rzh = extractelement <2 x float> %rd, i32 1
  %f0 = extractelement <4 x i32> %fl, i32 0
  %none = extractelement <4 x i32> %fl, i32 1
  %far = extractelement <4 x i32> %fl, i32 2
  %b0 = and i32 %f0, 1
  %zon = icmp ne i32 %b0, 0
  %b1 = and i32 %f0, 2
  %rev = icmp ne i32 %b1, 0
  %lx = and i32 %tid, 7
  %ly = lshr i32 %tid, 3
  %gx8 = shl i32 %gx, 3
  %gy8 = shl i32 %gy, 3
  %x = add i32 %gx8, %lx
  %y = add i32 %gy8, %ly
  %inx = icmp ult i32 %x, 960
  %iny = icmp ult i32 %y, 540
  %in = and i1 %inx, %iny
  br i1 %in, label %work, label %exit
work:
  %row = mul i32 %y, 960
  %idx = add i32 %row, %x
  %o4 = shl i32 %idx, 2
  %x2 = shl i32 %x, 1
  %y2 = shl i32 %y, 1
  %xc = or i32 %x2, 1
  %yc = or i32 %y2, 1
  %xf = uitofp i32 %xc to float
  %yf = uitofp i32 %yc to float
  %x0 = extractelement <4 x float> %rc, i32 0
  %y0 = extractelement <4 x float> %rc, i32 1
  %rw = extractelement <4 x float> %rc, i32 2
  %rh = extractelement <4 x float> %rc, i32 3
  %dx = fsub float %xf, %x0
  %dy = fsub float %yf, %y0
  %u = fmul float %dx, %rw
  %v = fmul float %dy, %rh
  %u0 = fcmp oge float %u, 0.0
  %u1 = fcmp olt float %u, 1.0
  %v0 = fcmp oge float %v, 0.0
  %v1 = fcmp olt float %v, 1.0
  %ua = and i1 %u0, %u1
  %va = and i1 %v0, %v1
  %inside = and i1 %ua, %va
  br i1 %inside, label %scene, label %out
scene:
  br i1 %zon, label %deep, label %flat
deep:
  %zw = extractelement <4 x float> %dm, i32 0
  %zh = extractelement <4 x float> %dm, i32 1
  %g = call <4 x float> @llvm.amdgcn.image.gather4.lz.2d.v4f32.f32(i32 1, float %u, float %v, <8 x i32> %tz, <4 x i32> %sm, i1 false, i32 0, i32 0)
  ; the footprint (x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1) comes as w, z, x, y
  %z0 = extractelement <4 x float> %g, i32 3
  %z1 = extractelement <4 x float> %g, i32 2
  %z2 = extractelement <4 x float> %g, i32 0
  %z3 = extractelement <4 x float> %g, i32 1
  %n0 = fsub float 0.0, %z0
  %n1 = fsub float 0.0, %z1
  %n2 = fsub float 0.0, %z2
  %n3 = fsub float 0.0, %z3
  %k0 = select i1 %rev, float %z0, float %n0
  %k1 = select i1 %rev, float %z1, float %n1
  %k2 = select i1 %rev, float %z2, float %n2
  %k3 = select i1 %rev, float %z3, float %n3
  %g1 = fcmp ogt float %k1, %k0
  %ka = select i1 %g1, float %k1, float %k0
  %za = select i1 %g1, float %z1, float %z0
  %ia = select i1 %g1, float 1.0, float 0.0
  %g2 = fcmp ogt float %k2, %ka
  %kb = select i1 %g2, float %k2, float %ka
  %zb = select i1 %g2, float %z2, float %za
  %ib = select i1 %g2, float 0.0, float %ia
  %jb = select i1 %g2, float 1.0, float 0.0
  %g3 = fcmp ogt float %k3, %kb
  %zc = select i1 %g3, float %z3, float %zb
  %ic = select i1 %g3, float 1.0, float %ib
  %jc = select i1 %g3, float 1.0, float %jb
  %ux = fmul float %u, %zw
  %uy = fmul float %v, %zh
  %hx = fadd float %ux, -0.5
  %hy = fadd float %uy, -0.5
  %fx = call float @llvm.floor.f32(float %hx)
  %fy = call float @llvm.floor.f32(float %hy)
  %cx0 = fadd float %ic, 0.5
  %cy0 = fadd float %jc, 0.5
  %cx = fadd float %fx, %cx0
  %cy = fadd float %fy, %cy0
  %ud = fmul float %cx, %rzw
  %vd = fmul float %cy, %rzh
  %zi = bitcast float %zc to i32
  br label %vel
flat:
  br label %vel
vel:
  %us = phi float [ %ud, %deep ], [ %u, %flat ]
  %vs = phi float [ %vd, %deep ], [ %v, %flat ]
  %zo = phi i32 [ %zi, %deep ], [ %far, %flat ]
  %vw = extractelement <4 x float> %dm, i32 2
  %vh = extractelement <4 x float> %dm, i32 3
  %tx = call i32 @texel(float %us, float %vw)
  %ty = call i32 @texel(float %vs, float %vh)
  %c = call <4 x i32> @llvm.amdgcn.image.load.2d.v4i32.i32(i32 3, i32 %tx, i32 %ty, <8 x i32> %tv, i32 0, i32 0)
  %c0 = extractelement <4 x i32> %c, i32 0
  %c1 = extractelement <4 x i32> %c, i32 1
  %cl = and i32 %c0, 65535
  %ch = shl i32 %c1, 16
  %cv = or i32 %cl, %ch
  br label %put
out:
  br label %put
put:
  %zz = phi i32 [ %zo, %vel ], [ %far, %out ]
  %vv = phi i32 [ %cv, %vel ], [ %none, %out ]
  call void @llvm.amdgcn.raw.buffer.store.i32(i32 %zz, <4 x i32> %oz, i32 %o4, i32 0, i32 0)
  call void @llvm.amdgcn.raw.buffer.store.i32(i32 %vv, <4 x i32> %ov, i32 %o4, i32 0, i32 0)
  br label %exit
exit:
  ret void
}

attributes #0 = { "amdgpu-flat-work-group-size"="64,64" "denormal-fp-math-f32"="preserve-sign,preserve-sign" }
!0 = !{}
