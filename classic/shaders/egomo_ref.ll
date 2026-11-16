; user_sgprs=2
; tgid_y=1
; EGOMO pass 5 (egomo_ref): quarter-grid (480x270) 3x3 candidate luma-SAD edge refinement (FlowRefine idea from
; VEYRA_CARBON.md, clean-room MIT implementation). Dispatch (60, 34) groups of 64 lanes.
; Preloads the 10x10 tile of B4_y and ego_vec_raw into LDS; on smooth camera-motion cells where all 3x3 neighbour
; candidates agree within 1.5 px, copies the centre vector with zero global A4_y reads; at depth edges, picks the 3x3
; neighbour vector with minimum 3x3 bilinear A4_y vs B4_y luma SAD (centre candidate biased by -0.004 per tap).
; Pure 7-bit ASCII, own code (MIT), 0 fdiv / 0 sqrt / 0 scratch, <= 24 VGPRs.
; table (CV_EGO_TAB): +0x80 V# A4_y, +0x90 V# B4_y, +0xE0 V# ego_vec_raw, +0xF0 V# ego_vec_out
target triple = "amdgcn--"
declare i8 @llvm.amdgcn.raw.buffer.load.i8(<4 x i32>, i32, i32, i32 immarg)
declare i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32>, i32, i32, i32 immarg)
declare void @llvm.amdgcn.raw.buffer.store.i32(i32, <4 x i32>, i32, i32, i32 immarg)
declare void @llvm.amdgcn.s.barrier()
declare float @llvm.fabs.f32(float)
declare float @llvm.floor.f32(float)
declare float @llvm.maxnum.f32(float, float)
declare float @llvm.minnum.f32(float, float)
declare i32 @llvm.smax.i32(i32, i32)
declare i32 @llvm.smin.i32(i32, i32)

@btile = internal addrspace(3) global [160 x float] undef, align 16
@vtile = internal addrspace(3) global [160 x i32] undef, align 16

define internal float @ld_a4_u8(<4 x i32> %va4, i32 %x, i32 %y) alwaysinline {
  %xc0 = call i32 @llvm.smax.i32(i32 %x, i32 0)
  %xc = call i32 @llvm.smin.i32(i32 %xc0, i32 479)
  %yc0 = call i32 @llvm.smax.i32(i32 %y, i32 0)
  %yc = call i32 @llvm.smin.i32(i32 %yc0, i32 269)
  %row = mul i32 %yc, 480
  %off = add i32 %row, %xc
  %al = and i32 %off, -4
  %rem = and i32 %off, 3
  %sh = shl i32 %rem, 3
  %dw = call i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32> %va4, i32 %al, i32 0, i32 0)
  %bs = lshr i32 %dw, %sh
  %u = and i32 %bs, 255
  %f = uitofp i32 %u to float
  %n = fmul float %f, 0x3F70101020000000
  ret float %n
}

define internal float @bili_a4(<4 x i32> %va4, float %xf, float %yf) alwaysinline {
  %xc0 = call float @llvm.maxnum.f32(float %xf, float 0.0)
  %xc = call float @llvm.minnum.f32(float %xc0, float 479.0)
  %yc0 = call float @llvm.maxnum.f32(float %yf, float 0.0)
  %yc = call float @llvm.minnum.f32(float %yc0, float 269.0)
  %xfl = call float @llvm.floor.f32(float %xc)
  %yfl = call float @llvm.floor.f32(float %yc)
  %fx = fsub float %xc, %xfl
  %fy = fsub float %yc, %yfl
  %ix0 = fptosi float %xfl to i32
  %iy0 = fptosi float %yfl to i32
  %ix1 = add i32 %ix0, 1
  %iy1 = add i32 %iy0, 1
  %s00 = call float @ld_a4_u8(<4 x i32> %va4, i32 %ix0, i32 %iy0)
  %s10 = call float @ld_a4_u8(<4 x i32> %va4, i32 %ix1, i32 %iy0)
  %s01 = call float @ld_a4_u8(<4 x i32> %va4, i32 %ix0, i32 %iy1)
  %s11 = call float @ld_a4_u8(<4 x i32> %va4, i32 %ix1, i32 %iy1)
  %dx0 = fsub float %s10, %s00
  %mx0 = fmul float %dx0, %fx
  %r0 = fadd float %s00, %mx0
  %dx1 = fsub float %s11, %s01
  %mx1 = fmul float %dx1, %fx
  %r1 = fadd float %s01, %mx1
  %dy = fsub float %r1, %r0
  %my = fmul float %dy, %fy
  %r = fadd float %r0, %my
  ret float %r
}

define internal <2 x float> @unpk_f16(i32 %pk) alwaysinline {
  %vh = bitcast i32 %pk to <2 x half>
  %h0 = extractelement <2 x half> %vh, i32 0
  %h1 = extractelement <2 x half> %vh, i32 1
  %f0 = fpext half %h0 to float
  %f1 = fpext half %h1 to float
  %v0 = insertelement <2 x float> undef, float %f0, i32 0
  %v1 = insertelement <2 x float> %v0, float %f1, i32 1
  ret <2 x float> %v1
}

define internal i1 @vec_ok(float %vx, float %vy) alwaysinline {
  %ax = call float @llvm.fabs.f32(float %vx)
  %ay = call float @llvm.fabs.f32(float %vy)
  %ox = fcmp ole float %ax, 512.0
  %oy = fcmp ole float %ay, 512.0
  %ok = and i1 %ox, %oy
  ret i1 %ok
}

define internal void @load_tile_elem(<4 x i32> %vb4, <4 x i32> %vraw, i32 %gx8, i32 %gy8, i32 %idx) alwaysinline {
entry:
  %tx16 = and i32 %idx, 15
  %ty10 = lshr i32 %idx, 4
  %in10 = icmp ult i32 %tx16, 10
  br i1 %in10, label %ld, label %done
ld:
  %x0 = add i32 %gx8, -1
  %y0 = add i32 %gy8, -1
  %xr = add i32 %x0, %tx16
  %yr = add i32 %y0, %ty10
  %fn = call float @ld_a4_u8(<4 x i32> %vb4, i32 %xr, i32 %yr)
  %xc0 = call i32 @llvm.smax.i32(i32 %xr, i32 0)
  %xc = call i32 @llvm.smin.i32(i32 %xc0, i32 479)
  %yc0 = call i32 @llvm.smax.i32(i32 %yr, i32 0)
  %yc = call i32 @llvm.smin.i32(i32 %yc0, i32 269)
  %row = mul i32 %yc, 480
  %off = add i32 %row, %xc
  %off4 = shl i32 %off, 2
  %vp = call i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32> %vraw, i32 %off4, i32 0, i32 0)
  %pb = getelementptr [160 x float], ptr addrspace(3) @btile, i32 0, i32 %idx
  %pv = getelementptr [160 x i32], ptr addrspace(3) @vtile, i32 0, i32 %idx
  store float %fn, ptr addrspace(3) %pb, align 4
  store i32 %vp, ptr addrspace(3) %pv, align 4
  br label %done
done:
  ret void
}

define amdgpu_cs void @main(ptr addrspace(4) inreg %tbl, i32 inreg %gx, i32 inreg %gy, i32 %tid) #0 {
entry:
  %pa4 = getelementptr i8, ptr addrspace(4) %tbl, i64 128
  %va4 = load <4 x i32>, ptr addrspace(4) %pa4, align 16, !invariant.load !0
  %pb4 = getelementptr i8, ptr addrspace(4) %tbl, i64 144
  %vb4 = load <4 x i32>, ptr addrspace(4) %pb4, align 16, !invariant.load !0
  %prw = getelementptr i8, ptr addrspace(4) %tbl, i64 224
  %vraw = load <4 x i32>, ptr addrspace(4) %prw, align 16, !invariant.load !0
  %pot = getelementptr i8, ptr addrspace(4) %tbl, i64 240
  %vout = load <4 x i32>, ptr addrspace(4) %pot, align 16, !invariant.load !0

  %gx8 = shl i32 %gx, 3
  %gy8 = shl i32 %gy, 3
  call void @load_tile_elem(<4 x i32> %vb4, <4 x i32> %vraw, i32 %gx8, i32 %gy8, i32 %tid)
  %id1 = add i32 %tid, 64
  call void @load_tile_elem(<4 x i32> %vb4, <4 x i32> %vraw, i32 %gx8, i32 %gy8, i32 %id1)
  %id2 = add i32 %tid, 128
  %in160 = icmp ult i32 %id2, 160
  br i1 %in160, label %ld2, label %sync
ld2:
  call void @load_tile_elem(<4 x i32> %vb4, <4 x i32> %vraw, i32 %gx8, i32 %gy8, i32 %id2)
  br label %sync

sync:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  %lx = and i32 %tid, 7
  %ly = lshr i32 %tid, 3
  %cx = add i32 %gx8, %lx
  %cy = add i32 %gy8, %ly
  %inx = icmp ult i32 %cx, 480
  %iny = icmp ult i32 %cy, 270
  %in = and i1 %inx, %iny
  br i1 %in, label %check0, label %exit

check0:
  %lx1 = add i32 %lx, 1
  %ly1 = add i32 %ly, 1
  %ly16 = shl i32 %ly1, 4
  %t0i = add i32 %ly16, %lx1
  %pv0 = getelementptr [160 x i32], ptr addrspace(3) @vtile, i32 0, i32 %t0i
  %pk0 = load i32, ptr addrspace(3) %pv0, align 4
  %vf0 = call <2 x float> @unpk_f16(i32 %pk0)
  %vx0 = extractelement <2 x float> %vf0, i32 0
  %vy0 = extractelement <2 x float> %vf0, i32 1
  %ok0 = call i1 @vec_ok(float %vx0, float %vy0)
  br i1 %ok0, label %scan_diff, label %store_out

scan_diff:
  br label %dloop
dloop:
  %di = phi i32 [ 0, %scan_diff ], [ %din, %dloop ]
  %mx = phi float [ 0.0, %scan_diff ], [ %mxn, %dloop ]
  %ddy0 = lshr i32 %di, 2
  %ddx0 = and i32 %di, 3
  %okd = icmp ult i32 %ddx0, 3
  %ddx = add i32 %ddx0, -1
  %ddy = add i32 %ddy0, -1
  %nlx = add i32 %lx1, %ddx
  %nly = add i32 %ly1, %ddy
  %nly16 = shl i32 %nly, 4
  %nti = add i32 %nly16, %nlx
  %ti_s = select i1 %okd, i32 %nti, i32 %t0i
  %pvn = getelementptr [160 x i32], ptr addrspace(3) @vtile, i32 0, i32 %ti_s
  %pkn = load i32, ptr addrspace(3) %pvn, align 4
  %vfn = call <2 x float> @unpk_f16(i32 %pkn)
  %vxn = extractelement <2 x float> %vfn, i32 0
  %vyn = extractelement <2 x float> %vfn, i32 1
  %okn = call i1 @vec_ok(float %vxn, float %vyn)
  %dvx = fsub float %vxn, %vx0
  %dvy = fsub float %vyn, %vy0
  %avx = call float @llvm.fabs.f32(float %dvx)
  %avy = call float @llvm.fabs.f32(float %dvy)
  %dsum = fadd float %avx, %avy
  %dsel = select i1 %okn, float %dsum, float 0.0
  %mxn = call float @llvm.maxnum.f32(float %mx, float %dsel)
  %din = add i32 %di, 1
  %dmore = icmp ult i32 %din, 11
  br i1 %dmore, label %dloop, label %dcheck

dcheck:
  %need_ref = fcmp oge float %mxn, 1.5
  br i1 %need_ref, label %refine, label %store_out

refine:
  %cxf = uitofp i32 %cx to float
  %cyf = uitofp i32 %cy to float
  br label %cloop

cloop:
  %ci = phi i32 [ 0, %refine ], [ %cin, %cnext ]
  %bcost = phi float [ 1000.0, %refine ], [ %bcost_n, %cnext ]
  %bpk = phi i32 [ %pk0, %refine ], [ %bpk_n, %cnext ]
  %cdy0 = lshr i32 %ci, 2
  %cdx0 = and i32 %ci, 3
  %cok = icmp ult i32 %cdx0, 3
  br i1 %cok, label %ceval_chk, label %cskip

ceval_chk:
  %cdx = add i32 %cdx0, -1
  %cdy = add i32 %cdy0, -1
  %clx = add i32 %lx1, %cdx
  %cly = add i32 %ly1, %cdy
  %cly16 = shl i32 %cly, 4
  %cti = add i32 %cly16, %clx
  %pvc = getelementptr [160 x i32], ptr addrspace(3) @vtile, i32 0, i32 %cti
  %pkc = load i32, ptr addrspace(3) %pvc, align 4
  %vfc = call <2 x float> @unpk_f16(i32 %pkc)
  %vxc = extractelement <2 x float> %vfc, i32 0
  %vyc = extractelement <2 x float> %vfc, i32 1
  %okc = call i1 @vec_ok(float %vxc, float %vyc)
  br i1 %okc, label %csad_init, label %cskip

csad_init:
  %vxc4 = fmul float %vxc, 0.25
  %vyc4 = fmul float %vyc, 0.25
  %axc = fadd float %cxf, %vxc4
  %ayc = fadd float %cyf, %vyc4
  br label %sloop

sloop:
  %si = phi i32 [ 0, %csad_init ], [ %sin, %sloop ]
  %sad = phi float [ 0.0, %csad_init ], [ %sadn, %sloop ]
  %sdy0 = lshr i32 %si, 2
  %sdx0 = and i32 %si, 3
  %sok = icmp ult i32 %sdx0, 3
  %sdx = add i32 %sdx0, -1
  %sdy = add i32 %sdy0, -1
  %sdxf = sitofp i32 %sdx to float
  %sdyf = sitofp i32 %sdy to float
  %sx = fadd float %axc, %sdxf
  %sy = fadd float %ayc, %sdyf
  %aval = call float @bili_a4(<4 x i32> %va4, float %sx, float %sy)
  %blx = add i32 %lx1, %sdx
  %bly = add i32 %ly1, %sdy
  %bly16 = shl i32 %bly, 4
  %bti0 = add i32 %bly16, %blx
  %bti = select i1 %sok, i32 %bti0, i32 %t0i
  %pbt = getelementptr [160 x float], ptr addrspace(3) @btile, i32 0, i32 %bti
  %bval = load float, ptr addrspace(3) %pbt, align 4
  %df = fsub float %aval, %bval
  %adf = call float @llvm.fabs.f32(float %df)
  %adfs = select i1 %sok, float %adf, float 0.0
  %sadn = fadd float %sad, %adfs
  %sin = add i32 %si, 1
  %smore = icmp ult i32 %sin, 11
  br i1 %smore, label %sloop, label %csad_done

csad_done:
  %iscen = icmp eq i32 %ci, 5
  %sad_b = fsub float %sadn, 0x3FA26E9780000000
  %cost = select i1 %iscen, float %sad_b, float %sadn
  %win = fcmp olt float %cost, %bcost
  %bcost_w = select i1 %win, float %cost, float %bcost
  %bpk_w = select i1 %win, i32 %pkc, i32 %bpk
  br label %cnext

cskip:
  br label %cnext

cnext:
  %bcost_n = phi float [ %bcost_w, %csad_done ], [ %bcost, %cskip ]
  %bpk_n = phi i32 [ %bpk_w, %csad_done ], [ %bpk, %cskip ]
  %cin = add i32 %ci, 1
  %cmore = icmp ult i32 %cin, 11
  br i1 %cmore, label %cloop, label %store_ref

store_ref:
  br label %store_out

store_out:
  %pk_final = phi i32 [ %pk0, %check0 ], [ %pk0, %dcheck ], [ %bpk_n, %store_ref ]
  %orow = mul i32 %cy, 480
  %oidx = add i32 %orow, %cx
  %oo4 = shl i32 %oidx, 2
  call void @llvm.amdgcn.raw.buffer.store.i32(i32 %pk_final, <4 x i32> %vout, i32 %oo4, i32 0, i32 0)
  br label %exit

exit:
  ret void
}

attributes #0 = { "amdgpu-flat-work-group-size"="64,64" "amdgpu-waves-per-eu"="10,10" "denormal-fp-math-f32"="preserve-sign,preserve-sign" }
!0 = !{}
