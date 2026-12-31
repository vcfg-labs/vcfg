; user_sgprs=2
; tgid_y=1
; sqv8 (velfind.h, canvas_live.h CV_SQV): a velocity packed into 2_10_10_10 UNORM, laid out as 16_16 FLOAT at 960x540 in memory of ours, in front of the
; canvas. The game writes the root of each axis and the two signs into the alpha: v = q * q, negative where its bit of the alpha is set. The T# has the
; channels in order: x = the root for x, y = the root for y, z = the alpha.
; Texel (x, y) is what the canvas would read of the game's target for the pixel (2x + 1, 2y + 1) of the picture: gmv_splat_w and pc_vcopy read only the
; pixels (1 | 3, 1 | 3) of a 4x4 cell, so they get the same texels as from the target itself. Nothing is averaged. Dispatch (120, 68) groups of 8x8 lanes.
; table: +0x00 T# velocity, +0x20 V# out (4 B a texel), +0x30 {size / 1920, size / 1080} of the target, {width - 1, height - 1}
target triple = "amdgcn--"
declare <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 immarg, i32, i32, <8 x i32>, i32 immarg, i32 immarg)
declare void @llvm.amdgcn.raw.buffer.store.i32(i32, <4 x i32>, i32, i32, i32 immarg)

define amdgpu_cs void @main(ptr addrspace(4) inreg %tbl, i32 inreg %gx, i32 inreg %gy, i32 %tid) #0 {
entry:
  %tv = load <8 x i32>, ptr addrspace(4) %tbl, align 32, !invariant.load !0
  %p1 = getelementptr i8, ptr addrspace(4) %tbl, i64 32
  %ov = load <4 x i32>, ptr addrspace(4) %p1, align 16, !invariant.load !0
  %p2 = getelementptr i8, ptr addrspace(4) %tbl, i64 48
  %sc = load <4 x i32>, ptr addrspace(4) %p2, align 16, !invariant.load !0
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
  %sxi = extractelement <4 x i32> %sc, i32 0
  %syi = extractelement <4 x i32> %sc, i32 1
  %mx = extractelement <4 x i32> %sc, i32 2
  %my = extractelement <4 x i32> %sc, i32 3
  %sx = bitcast i32 %sxi to float
  %sy = bitcast i32 %syi to float
  %x2 = shl i32 %x, 1
  %y2 = shl i32 %y, 1
  %xf = uitofp i32 %x2 to float
  %yf = uitofp i32 %y2 to float
  %xc = fadd float %xf, 1.5
  %yc = fadd float %yf, 1.5
  %fx = fmul float %xc, %sx
  %fy = fmul float %yc, %sy
  %ix = fptoui float %fx to i32
  %iy = fptoui float %fy to i32
  %cx = icmp ult i32 %ix, %mx
  %cy = icmp ult i32 %iy, %my
  %tx = select i1 %cx, i32 %ix, i32 %mx
  %ty = select i1 %cy, i32 %iy, i32 %my
  %c = call <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 7, i32 %tx, i32 %ty, <8 x i32> %tv, i32 0, i32 0)
  %qx = extractelement <4 x float> %c, i32 0
  %qy = extractelement <4 x float> %c, i32 1
  %al = extractelement <4 x float> %c, i32 2
  %a3 = fmul float %al, 3.0
  %ar = fadd float %a3, 0.5
  %ai = fptoui float %ar to i32
  %b0 = and i32 %ai, 1
  %b1 = and i32 %ai, 2
  %n0 = icmp ne i32 %b0, 0
  %n1 = icmp ne i32 %b1, 0
  %ax = fmul float %qx, %qx
  %ay = fmul float %qy, %qy
  %hx = fptrunc float %ax to half
  %hy = fptrunc float %ay to half
  %jx = bitcast half %hx to i16
  %jy = bitcast half %hy to i16
  %kx = zext i16 %jx to i32
  %ky = zext i16 %jy to i32
  %gxs = select i1 %n0, i32 32768, i32 0
  %gys = select i1 %n1, i32 32768, i32 0
  %ox = or i32 %kx, %gxs
  %oy = or i32 %ky, %gys
  %sh = shl i32 %oy, 16
  %v = or i32 %ox, %sh
  %row = mul i32 %y, 960
  %idx = add i32 %row, %x
  %o4 = shl i32 %idx, 2
  call void @llvm.amdgcn.raw.buffer.store.i32(i32 %v, <4 x i32> %ov, i32 %o4, i32 0, i32 0)
  br label %exit
exit:
  ret void
}

attributes #0 = { "amdgpu-flat-work-group-size"="64,64" "denormal-fp-math-f32"="preserve-sign,preserve-sign" }
!0 = !{}
