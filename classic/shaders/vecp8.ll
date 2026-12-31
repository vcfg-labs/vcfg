; user_sgprs=2
; vecp8 (gvprobe.h, canvas_live.h CV_VPROBE): the raw values of up to eight targets of the game in the 64 check cells of gmv_stats, behind the check of a shadow
; frame. Group gx reads target gx, lane j the cell (7 + 59 (j & 7), 5 + 33 (j >> 3)) of the quarter grid, at the place in the new picture the own flow of the cell
; has come from: its middle minus half of the flow of block 1, mapped to the texels of the target as gmv_resolve does it for the target in the check.
; The T#s are UINT, one or two words a texel: the first word has the first two channels of 16 bits, whatever number type they are. A target of two 32 bit
; FLOATs (its bit in the flags) is packed into two halves. A target whose bit is not in the mask is not touched. Dispatch (8, 1, 1).
; table: +0x00 T# x 8, +0x100 V# gmv_stats, +0x110 V# out (64 words a target), +0x120 mask, +0x130 flags
target triple = "amdgcn--"
declare <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 immarg, i32, i32, <8 x i32>, i32 immarg, i32 immarg)
declare float @llvm.amdgcn.raw.buffer.load.f32(<4 x i32>, i32, i32, i32 immarg)
declare void @llvm.amdgcn.raw.buffer.store.i32(i32, <4 x i32>, i32, i32, i32 immarg)
declare float @llvm.maxnum.f32(float, float)
declare float @llvm.minnum.f32(float, float)
declare float @llvm.floor.f32(float)

define amdgpu_cs void @main(ptr addrspace(4) inreg %tbl, i32 inreg %gx, i32 %tid) #0 {
entry:
  %pm = getelementptr i8, ptr addrspace(4) %tbl, i64 288
  %mask = load i32, ptr addrspace(4) %pm, align 32, !invariant.load !0
  %bit = shl i32 1, %gx
  %mine = and i32 %mask, %bit
  %on = icmp ne i32 %mine, 0
  br i1 %on, label %work, label %exit
work:
  %go = zext i32 %gx to i64
  %pt = getelementptr <8 x i32>, ptr addrspace(4) %tbl, i64 %go
  %tv = load <8 x i32>, ptr addrspace(4) %pt, align 32, !invariant.load !0
  %ps = getelementptr i8, ptr addrspace(4) %tbl, i64 256
  %sv = load <4 x i32>, ptr addrspace(4) %ps, align 16, !invariant.load !0
  %po = getelementptr i8, ptr addrspace(4) %tbl, i64 272
  %ov = load <4 x i32>, ptr addrspace(4) %po, align 16, !invariant.load !0
  %pf = getelementptr i8, ptr addrspace(4) %tbl, i64 304
  %flags = load i32, ptr addrspace(4) %pf, align 16, !invariant.load !0
  %cx = and i32 %tid, 7
  %cy = lshr i32 %tid, 3
  %j16 = shl i32 %tid, 4
  %ox = call float @llvm.amdgcn.raw.buffer.load.f32(<4 x i32> %sv, i32 %j16, i32 1024, i32 0)
  %oy = call float @llvm.amdgcn.raw.buffer.load.f32(<4 x i32> %sv, i32 %j16, i32 1028, i32 0)
  %cx236 = mul i32 %cx, 236
  %cy132 = mul i32 %cy, 132
  %mxi = add i32 %cx236, 30
  %myi = add i32 %cy132, 22
  %mx = uitofp i32 %mxi to float
  %my = uitofp i32 %myi to float
  %hx = fmul float %ox, 0.5
  %hy = fmul float %oy, 0.5
  %bx = fsub float %mx, %hx
  %by = fsub float %my, %hy
  %bx0 = call float @llvm.maxnum.f32(float %bx, float -64.0)
  %by0 = call float @llvm.maxnum.f32(float %by, float -64.0)
  %bx1 = call float @llvm.minnum.f32(float %bx0, float 1984.0)
  %by1 = call float @llvm.minnum.f32(float %by0, float 1144.0)
  %t2 = extractelement <8 x i32> %tv, i32 2
  %twm = and i32 %t2, 16383
  %t2h = lshr i32 %t2, 14
  %thm = and i32 %t2h, 16383
  %tw = add i32 %twm, 1
  %th = add i32 %thm, 1
  %twf = uitofp i32 %tw to float
  %thf = uitofp i32 %th to float
  %kx = fmul float %twf, 0x3F41111120000000
  %ky = fmul float %thf, 0x3F4E573AC0000000
  %bxc = fadd float %bx1, 0.5
  %byc = fadd float %by1, 0.5
  %fx = fmul float %bxc, %kx
  %fy = fmul float %byc, %ky
  %fxl = call float @llvm.floor.f32(float %fx)
  %fyl = call float @llvm.floor.f32(float %fy)
  %ix = fptosi float %fxl to i32
  %iy = fptosi float %fyl to i32
  %nx = icmp slt i32 %ix, 0
  %ny = icmp slt i32 %iy, 0
  %ix0 = select i1 %nx, i32 0, i32 %ix
  %iy0 = select i1 %ny, i32 0, i32 %iy
  %qx = icmp ult i32 %ix0, %twm
  %qy = icmp ult i32 %iy0, %thm
  %tx = select i1 %qx, i32 %ix0, i32 %twm
  %ty = select i1 %qy, i32 %iy0, i32 %thm
  %c = call <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 3, i32 %tx, i32 %ty, <8 x i32> %tv, i32 0, i32 0)
  %c0 = extractelement <4 x float> %c, i32 0
  %c1 = extractelement <4 x float> %c, i32 1
  %w0 = bitcast float %c0 to i32
  %h0 = fptrunc float %c0 to half
  %h1 = fptrunc float %c1 to half
  %b0 = bitcast half %h0 to i16
  %b1 = bitcast half %h1 to i16
  %z0 = zext i16 %b0 to i32
  %z1 = zext i16 %b1 to i32
  %s1 = shl i32 %z1, 16
  %hh = or i32 %z0, %s1
  %fb = and i32 %flags, %bit
  %two = icmp ne i32 %fb, 0
  %v = select i1 %two, i32 %hh, i32 %w0
  %g64 = shl i32 %gx, 6
  %idx = add i32 %g64, %tid
  %o4 = shl i32 %idx, 2
  call void @llvm.amdgcn.raw.buffer.store.i32(i32 %v, <4 x i32> %ov, i32 %o4, i32 0, i32 0)
  br label %exit
exit:
  ret void
}

attributes #0 = { "amdgpu-flat-work-group-size"="64,64" "denormal-fp-math-f32"="preserve-sign,preserve-sign" }
!0 = !{}
