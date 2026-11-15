; user_sgprs=2
; tgid_y=1
; EGOMO pass 3 (egomo_solve): single-workgroup (64-lane) GPU SO(3)/SE(3) RANSAC + Huber Gauss-Newton camera pose solver.
; Dispatch (1, 1) group of 64 lanes. Zero frame lag: solves ego_pose_t for the current frame from V# ego_samp[0..3599].
; Stage 1: compacts <= 256 spatially uniform static-world samples into LDS (dropping static HUD on moving scenes).
; Stage 2: 64-lane parallel exact 2-ray SO(3) triad Procrustes RANSAC (lane 0 tests Identity).
; Stage 3: 4 parallel Huber Gauss-Newton IRLS iterations (2 x 3-DoF rotation, then 2 x 6-DoF rotation + translation),
;          selecting 6-DoF only when it beats 3-DoF and keeps depth positive. Writes 64 B ego_pose_t to V# ego_pose.
; Pure 7-bit ASCII, own code (MIT), <= 24 VGPRs, 0 fdiv / 0 sqrt / 0 scratch / 0 int-div.
; table (CV_EGO_TAB): +0x70 {zrev, seq, fx, fy}, +0xC0 V# ego_samp, +0xD0 V# ego_pose
target triple = "amdgcn--"
declare <4 x float> @llvm.amdgcn.raw.buffer.load.v4f32(<4 x i32>, i32, i32, i32 immarg)
declare void @llvm.amdgcn.raw.buffer.store.v4f32(<4 x float>, <4 x i32>, i32, i32, i32 immarg)
declare void @llvm.amdgcn.s.barrier()
declare float @llvm.fabs.f32(float)
declare float @llvm.maxnum.f32(float, float)
declare float @llvm.minnum.f32(float, float)
declare float @llvm.amdgcn.rcp.f32(float)
declare float @llvm.amdgcn.rsq.f32(float)

@s_rx  = internal addrspace(3) global [256 x float] undef, align 16
@s_ry  = internal addrspace(3) global [256 x float] undef, align 16
@s_u   = internal addrspace(3) global [256 x float] undef, align 16
@s_v   = internal addrspace(3) global [256 x float] undef, align 16
@s_rho = internal addrspace(3) global [256 x float] undef, align 16
@s_ok  = internal addrspace(3) global [256 x i32] undef, align 16
@s_c1  = internal addrspace(3) global [64 x i32] undef, align 16
@s_c2  = internal addrspace(3) global [64 x i32] undef, align 16
@s_f   = internal addrspace(3) global [64 x float] undef, align 16
@s_R   = internal addrspace(3) global [576 x float] undef, align 16
@s_jac = internal addrspace(3) global [1152 x float] undef, align 16
@s_Hg  = internal addrspace(3) global [32 x float] undef, align 16
@s_mat = internal addrspace(3) global [48 x float] undef, align 16
@s_cur = internal addrspace(3) global [16 x float] undef, align 16
@s_r3  = internal addrspace(3) global [12 x float] undef, align 16
@s_ctl = internal addrspace(3) global [8 x i32] undef, align 16
@s_cf  = internal addrspace(3) global [8 x float] undef, align 16

@s_vzero = internal addrspace(3) global i32 undef, align 4
define internal i32 @vbar(i32 %x) alwaysinline {
  %z = load volatile i32, ptr addrspace(3) @s_vzero, align 4
  %r = or i32 %x, %z
  ret i32 %r
}
define internal void @st_cur(i32 %idx, float %val) alwaysinline {
  %i = call i32 @vbar(i32 %idx)
  %p = getelementptr [16 x float], ptr addrspace(3) @s_cur, i32 0, i32 %i
  store float %val, ptr addrspace(3) %p, align 4
  ret void
}
define internal float @ld_cur(i32 %idx) alwaysinline {
  %i = call i32 @vbar(i32 %idx)
  %p = getelementptr [16 x float], ptr addrspace(3) @s_cur, i32 0, i32 %i
  %v = load float, ptr addrspace(3) %p, align 4
  ret float %v
}
define internal void @st_mat(i32 %idx, float %val) alwaysinline {
  %i = call i32 @vbar(i32 %idx)
  %p = getelementptr [48 x float], ptr addrspace(3) @s_mat, i32 0, i32 %i
  store float %val, ptr addrspace(3) %p, align 4
  ret void
}
define internal float @ld_mat(i32 %idx) alwaysinline {
  %i = call i32 @vbar(i32 %idx)
  %p = getelementptr [48 x float], ptr addrspace(3) @s_mat, i32 0, i32 %i
  %v = load float, ptr addrspace(3) %p, align 4
  ret float %v
}
define internal void @st_j(i32 %jb, i32 %k, float %val) alwaysinline {
  %b = call i32 @vbar(i32 %jb)
  %i = or i32 %b, %k
  %p = getelementptr [1152 x float], ptr addrspace(3) @s_jac, i32 0, i32 %i
  store float %val, ptr addrspace(3) %p, align 4
  ret void
}
define internal float @ld_j(i32 %jb, i32 %k) alwaysinline {
  %b = call i32 @vbar(i32 %jb)
  %i = or i32 %b, %k
  %p = getelementptr [1152 x float], ptr addrspace(3) @s_jac, i32 0, i32 %i
  %v = load float, ptr addrspace(3) %p, align 4
  ret float %v
}

; Upper-triangular (a, b) 3-bit packed lookup for 21 symmetric 6x6 entries (zero .rodata relocations)
define internal i32 @get_ha(i32 %idx) alwaysinline {
  %sh3 = mul i32 %idx, 3
  %sh64 = zext i32 %sh3 to i64
  %v64 = lshr i64 6420841298313609216, %sh64
  %v32 = trunc i64 %v64 to i32
  %r = and i32 %v32, 7
  ret i32 %r
}
define internal i32 @get_hb(i32 %idx) alwaysinline {
  %sh3 = mul i32 %idx, 3
  %sh64 = zext i32 %sh3 to i64
  %v64 = lshr i64 6569755928097638024, %sh64
  %v32 = trunc i64 %v64 to i32
  %r = and i32 %v32, 7
  ret i32 %r
}

define internal float @fast_sqrt(float %x) alwaysinline {
  %ok = fcmp ogt float %x, 0.0
  %inv = call float @llvm.amdgcn.rsq.f32(float %x)
  %s = fmul float %x, %inv
  %r = select i1 %ok, float %s, float 0.0
  ret float %r
}

define internal <3 x float> @v3_cross(<3 x float> %a, <3 x float> %b) alwaysinline {
  %ax = extractelement <3 x float> %a, i32 0
  %ay = extractelement <3 x float> %a, i32 1
  %az = extractelement <3 x float> %a, i32 2
  %bx = extractelement <3 x float> %b, i32 0
  %by = extractelement <3 x float> %b, i32 1
  %bz = extractelement <3 x float> %b, i32 2
  %p0 = fmul float %ay, %bz
  %q0 = fmul float %az, %by
  %cx = fsub float %p0, %q0
  %p1 = fmul float %az, %bx
  %q1 = fmul float %ax, %bz
  %cy = fsub float %p1, %q1
  %p2 = fmul float %ax, %by
  %q2 = fmul float %ay, %bx
  %cz = fsub float %p2, %q2
  %r0 = insertelement <3 x float> undef, float %cx, i32 0
  %r1 = insertelement <3 x float> %r0, float %cy, i32 1
  %r2 = insertelement <3 x float> %r1, float %cz, i32 2
  ret <3 x float> %r2
}

define internal <3 x float> @v3_norm(<3 x float> %v) alwaysinline {
  %x = extractelement <3 x float> %v, i32 0
  %y = extractelement <3 x float> %v, i32 1
  %z = extractelement <3 x float> %v, i32 2
  %x2 = fmul float %x, %x
  %y2 = fmul float %y, %y
  %z2 = fmul float %z, %z
  %s0 = fadd float %x2, %y2
  %n2 = fadd float %s0, %z2
  %ir = call float @llvm.amdgcn.rsq.f32(float %n2)
  %nx = fmul float %x, %ir
  %ny = fmul float %y, %ir
  %nz = fmul float %z, %ir
  %r0 = insertelement <3 x float> undef, float %nx, i32 0
  %r1 = insertelement <3 x float> %r0, float %ny, i32 1
  %r2 = insertelement <3 x float> %r1, float %nz, i32 2
  ret <3 x float> %r2
}

define internal void @st_v3_jac(i32 %base, <3 x float> %v) alwaysinline {
  %v0 = extractelement <3 x float> %v, i32 0
  %v1 = extractelement <3 x float> %v, i32 1
  %v2 = extractelement <3 x float> %v, i32 2
  %p0 = getelementptr [1152 x float], ptr addrspace(3) @s_jac, i32 0, i32 %base
  %i1 = add i32 %base, 1
  %p1 = getelementptr [1152 x float], ptr addrspace(3) @s_jac, i32 0, i32 %i1
  %i2 = add i32 %base, 2
  %p2 = getelementptr [1152 x float], ptr addrspace(3) @s_jac, i32 0, i32 %i2
  store float %v0, ptr addrspace(3) %p0, align 4
  store float %v1, ptr addrspace(3) %p1, align 4
  store float %v2, ptr addrspace(3) %p2, align 4
  ret void
}

; Solve dim x dim linear system in @s_mat (stride 7: [row * 7 + col], rhs at [row * 7 + dim]), result in @s_mat[42 + i]
define internal i1 @solve_lds(i32 %dim) alwaysinline {
entry:
  br label %elim
elim:
  %col = phi i32 [ 0, %entry ], [ %coln, %elim_next ]
  %cdone = icmp uge i32 %col, %dim
  br i1 %cdone, label %back_init, label %piv_init

piv_init:
  %c7 = mul i32 %col, 7
  %pdiag = add i32 %c7, %col
  %ppd = getelementptr [48 x float], ptr addrspace(3) @s_mat, i32 0, i32 %pdiag
  %dv = load float, ptr addrspace(3) %ppd, align 4
  %adv = call float @llvm.fabs.f32(float %dv)
  %pok = fcmp ogt float %adv, 0x3EB0C6F7A0000000
  br i1 %pok, label %norm_row_init, label %fail

norm_row_init:
  %idv = call float @llvm.amdgcn.rcp.f32(float %dv)
  %dim1 = add i32 %dim, 1
  br label %norm_row
norm_row:
  %j = phi i32 [ %col, %norm_row_init ], [ %jn, %norm_row ]
  %pj = add i32 %c7, %j
  %ppj = getelementptr [48 x float], ptr addrspace(3) @s_mat, i32 0, i32 %pj
  %vj = load float, ptr addrspace(3) %ppj, align 4
  %vjn = fmul float %vj, %idv
  store float %vjn, ptr addrspace(3) %ppj, align 4
  %jn = add i32 %j, 1
  %jmore = icmp ult i32 %jn, %dim1
  br i1 %jmore, label %norm_row, label %rloop_init

rloop_init:
  br label %rloop
rloop:
  %row = phi i32 [ 0, %rloop_init ], [ %rown, %rloop_next ]
  %rdone = icmp uge i32 %row, %dim
  br i1 %rdone, label %elim_next, label %rchk
rchk:
  %same = icmp eq i32 %row, %col
  br i1 %same, label %rloop_next, label %relim_init
relim_init:
  %r7 = mul i32 %row, 7
  %prc = add i32 %r7, %col
  %pprc = getelementptr [48 x float], ptr addrspace(3) @s_mat, i32 0, i32 %prc
  %fac = load float, ptr addrspace(3) %pprc, align 4
  br label %relim
relim:
  %k = phi i32 [ %col, %relim_init ], [ %kn, %relim ]
  %prk = add i32 %r7, %k
  %pck = add i32 %c7, %k
  %pprk = getelementptr [48 x float], ptr addrspace(3) @s_mat, i32 0, i32 %prk
  %ppck = getelementptr [48 x float], ptr addrspace(3) @s_mat, i32 0, i32 %pck
  %vrk = load float, ptr addrspace(3) %pprk, align 4
  %vck = load float, ptr addrspace(3) %ppck, align 4
  %prd = fmul float %fac, %vck
  %vrkn = fsub float %vrk, %prd
  store float %vrkn, ptr addrspace(3) %pprk, align 4
  %kn = add i32 %k, 1
  %kmore = icmp ult i32 %kn, %dim1
  br i1 %kmore, label %relim, label %rloop_next
rloop_next:
  %rown = add i32 %row, 1
  br label %rloop

elim_next:
  %coln = add i32 %col, 1
  br label %elim

back_init:
  br label %back
back:
  %bi = phi i32 [ 0, %back_init ], [ %bin, %back ]
  %bi7 = mul i32 %bi, 7
  %prhs = add i32 %bi7, %dim
  %pprhs = getelementptr [48 x float], ptr addrspace(3) @s_mat, i32 0, i32 %prhs
  %xr = load float, ptr addrspace(3) %pprhs, align 4
  %pxo = add i32 42, %bi
  %ppxo = getelementptr [48 x float], ptr addrspace(3) @s_mat, i32 0, i32 %pxo
  store float %xr, ptr addrspace(3) %ppxo, align 4
  %bin = add i32 %bi, 1
  %bmore = icmp ult i32 %bin, %dim
  br i1 %bmore, label %back, label %ok_out

ok_out:
  ret i1 true
fail:
  ret i1 false
}

define amdgpu_cs void @main(ptr addrspace(4) inreg %tbl, i32 inreg %gx, i32 inreg %gy, i32 %tid) #0 {
entry:
  %pc = getelementptr i8, ptr addrspace(4) %tbl, i64 112
  %cn = load <4 x i32>, ptr addrspace(4) %pc, align 16, !invariant.load !0
  %psmp = getelementptr i8, ptr addrspace(4) %tbl, i64 192
  %vsmp = load <4 x i32>, ptr addrspace(4) %psmp, align 16, !invariant.load !0
  %pp = getelementptr i8, ptr addrspace(4) %tbl, i64 208
  %vp = load <4 x i32>, ptr addrspace(4) %pp, align 16, !invariant.load !0

  %fxi = extractelement <4 x i32> %cn, i32 2
  %fyi = extractelement <4 x i32> %cn, i32 3
  %fx = bitcast i32 %fxi to float
  %fy = bitcast i32 %fyi to float

  ; Pass 1: count valid & moving samples + max rho across 3600 blocks
  br label %cnt_loop
cnt_loop:
  %ci = phi i32 [ 0, %entry ], [ %cin, %cnt_loop ]
  %nv_l = phi i32 [ 0, %entry ], [ %nv_ln, %cnt_loop ]
  %nm_l = phi i32 [ 0, %entry ], [ %nm_ln, %cnt_loop ]
  %rm_l = phi float [ 0.0, %entry ], [ %rm_ln, %cnt_loop ]
  %ci64 = shl i32 %ci, 6
  %bidx = add i32 %ci64, %tid
  %inb = icmp ult i32 %bidx, 3600
  %boff = shl i32 %bidx, 4
  %bo_s = select i1 %inb, i32 %boff, i32 0
  %sv = call <4 x float> @llvm.amdgcn.raw.buffer.load.v4f32(<4 x i32> %vsmp, i32 %bo_s, i32 0, i32 0)
  %sw = extractelement <4 x float> %sv, i32 3
  %sr = extractelement <4 x float> %sv, i32 2
  %vok0 = fcmp ogt float %sw, 0.5
  %vok = and i1 %inb, %vok0
  %mok0 = fcmp ogt float %sw, 0x3FF051EB80000000
  %mok = and i1 %inb, %mok0
  %add_v = zext i1 %vok to i32
  %add_m = zext i1 %mok to i32
  %nv_ln = add i32 %nv_l, %add_v
  %nm_ln = add i32 %nm_l, %add_m
  %rsel = select i1 %vok, float %sr, float 0.0
  %rm_ln = call float @llvm.maxnum.f32(float %rm_l, float %rsel)
  %cin = add i32 %ci, 1
  %cmore = icmp ult i32 %cin, 57
  br i1 %cmore, label %cnt_loop, label %cnt_red

cnt_red:
  %pc1_0 = getelementptr [64 x i32], ptr addrspace(3) @s_c1, i32 0, i32 %tid
  %pc2_0 = getelementptr [64 x i32], ptr addrspace(3) @s_c2, i32 0, i32 %tid
  %prf_0 = getelementptr [64 x float], ptr addrspace(3) @s_f, i32 0, i32 %tid
  store i32 %nv_ln, ptr addrspace(3) %pc1_0, align 4
  store i32 %nm_ln, ptr addrspace(3) %pc2_0, align 4
  store float %rm_ln, ptr addrspace(3) %prf_0, align 4
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  %is0_a = icmp eq i32 %tid, 0
  br i1 %is0_a, label %cnt_fin, label %sync_cnt
cnt_fin:
  br label %cr_loop
cr_loop:
  %ri = phi i32 [ 0, %cnt_fin ], [ %rin, %cr_loop ]
  %tv = phi i32 [ 0, %cnt_fin ], [ %tvn, %cr_loop ]
  %tm = phi i32 [ 0, %cnt_fin ], [ %tmn, %cr_loop ]
  %rmx = phi float [ 0.0, %cnt_fin ], [ %rmxn, %cr_loop ]
  %prc1 = getelementptr [64 x i32], ptr addrspace(3) @s_c1, i32 0, i32 %ri
  %prc2 = getelementptr [64 x i32], ptr addrspace(3) @s_c2, i32 0, i32 %ri
  %prrf = getelementptr [64 x float], ptr addrspace(3) @s_f, i32 0, i32 %ri
  %lv = load i32, ptr addrspace(3) %prc1, align 4
  %lm = load i32, ptr addrspace(3) %prc2, align 4
  %lr = load float, ptr addrspace(3) %prrf, align 4
  %tvn = add i32 %tv, %lv
  %tmn = add i32 %tm, %lm
  %rmxn = call float @llvm.maxnum.f32(float %rmx, float %lr)
  %rin = add i32 %ri, 1
  %rmore = icmp ult i32 %rin, 64
  br i1 %rmore, label %cr_loop, label %cnt_st
cnt_st:
  %tm4 = shl i32 %tmn, 2
  %mov_ge = icmp uge i32 %tm4, %tvn
  %mov_32 = icmp uge i32 %tmn, 32
  %is_mov = and i1 %mov_ge, %mov_32
  %wthr = select i1 %is_mov, float 0x3FF0189380000000, float 0.5
  %rs0 = fmul float %rmxn, 0.75
  %rscale = call float @llvm.maxnum.f32(float %rs0, float 0x3EE4F8B580000000)
  %irscale = call float @llvm.amdgcn.rcp.f32(float %rscale)
  %pcf6 = getelementptr [8 x float], ptr addrspace(3) @s_cf, i32 0, i32 6
  %pcf7 = getelementptr [8 x float], ptr addrspace(3) @s_cf, i32 0, i32 7
  store float %wthr, ptr addrspace(3) %pcf6, align 4
  store float %irscale, ptr addrspace(3) %pcf7, align 4
  store i32 0, ptr addrspace(3) @s_vzero, align 4
  br label %sync_cnt

sync_cnt:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  ; Pass 2: 256 uniform strips of 14 blocks (4 strips per lane) -> up to 256 samples
  %pcf6r = getelementptr [8 x float], ptr addrspace(3) @s_cf, i32 0, i32 6
  %pcf7r = getelementptr [8 x float], ptr addrspace(3) @s_cf, i32 0, i32 7
  %wmin = load float, ptr addrspace(3) %pcf6r, align 4
  %irs0 = load float, ptr addrspace(3) %pcf7r, align 4
  %ifx = call float @llvm.amdgcn.rcp.f32(float %fx)
  %ify = call float @llvm.amdgcn.rcp.f32(float %fy)
  br label %strip_loop
strip_loop:
  %st = phi i32 [ 0, %sync_cnt ], [ %stn, %strip_end ]
  %st64 = shl i32 %st, 6
  %slot = add i32 %st64, %tid
  %psok0 = getelementptr [256 x i32], ptr addrspace(3) @s_ok, i32 0, i32 %slot
  store i32 0, ptr addrspace(3) %psok0, align 4
  %base_b = mul i32 %slot, 14
  ; Compute initial (ix, iy) of base_b without udiv/urem: iy = (base_b * 3277) >> 18 (exact for 0..3600 / 80!)
  %bmul = mul i32 %base_b, 3277
  %iy0 = lshr i32 %bmul, 18
  %iy80 = mul i32 %iy0, 80
  %ix0 = sub i32 %base_b, %iy80
  br label %scan14
scan14:
  %sk = phi i32 [ 0, %strip_loop ], [ %skn, %scan14_nx ]
  %ixc = phi i32 [ %ix0, %strip_loop ], [ %ixn, %scan14_nx ]
  %iyc = phi i32 [ %iy0, %strip_loop ], [ %iyn, %scan14_nx ]
  %fnd = phi i32 [ 0, %strip_loop ], [ %fndn, %scan14_nx ]
  %bi = add i32 %base_b, %sk
  %bi16 = shl i32 %bi, 4
  %ldv = call <4 x float> @llvm.amdgcn.raw.buffer.load.v4f32(<4 x i32> %vsmp, i32 %bi16, i32 0, i32 0)
  %lw = extractelement <4 x float> %ldv, i32 3
  %lok = fcmp ogt float %lw, %wmin
  %need = icmp eq i32 %fnd, 0
  %take = and i1 %lok, %need
  br i1 %take, label %take_blk, label %scan14_nx

take_blk:
  %lu = extractelement <4 x float> %ldv, i32 0
  %lvv = extractelement <4 x float> %ldv, i32 1
  %lrh = extractelement <4 x float> %ldv, i32 2
  %ixf = uitofp i32 %ixc to float
  %iyf = uitofp i32 %iyc to float
  %px0 = fmul float %ixf, 24.0
  %py0 = fmul float %iyf, 24.0
  %px = fadd float %px0, 12.0
  %py = fadd float %py0, 12.0
  %xn0 = fmul float %px, 0x3F51111120000000
  %xn = fadd float %xn0, -1.0
  %yn0 = fmul float %py, 0x3F5E573AC0000000
  %yn = fsub float 1.0, %yn0
  %rx_c = fmul float %xn, %ifx
  %ry_c = fmul float %yn, %ify
  %rh_s = fmul float %lrh, %irs0
  %psok = getelementptr [256 x i32], ptr addrspace(3) @s_ok, i32 0, i32 %slot
  %psrx = getelementptr [256 x float], ptr addrspace(3) @s_rx, i32 0, i32 %slot
  %psry = getelementptr [256 x float], ptr addrspace(3) @s_ry, i32 0, i32 %slot
  %psu  = getelementptr [256 x float], ptr addrspace(3) @s_u, i32 0, i32 %slot
  %psv  = getelementptr [256 x float], ptr addrspace(3) @s_v, i32 0, i32 %slot
  %psrh = getelementptr [256 x float], ptr addrspace(3) @s_rho, i32 0, i32 %slot
  store i32 1, ptr addrspace(3) %psok, align 4
  store float %rx_c, ptr addrspace(3) %psrx, align 4
  store float %ry_c, ptr addrspace(3) %psry, align 4
  store float %lu,   ptr addrspace(3) %psu, align 4
  store float %lvv,  ptr addrspace(3) %psv, align 4
  store float %rh_s, ptr addrspace(3) %psrh, align 4
  br label %scan14_nx

scan14_nx:
  %fndn = phi i32 [ %fnd, %scan14 ], [ 1, %take_blk ]
  %ix1 = add i32 %ixc, 1
  %wrap = icmp uge i32 %ix1, 80
  %ixn = select i1 %wrap, i32 0, i32 %ix1
  %iy1 = add i32 %iyc, 1
  %iyn = select i1 %wrap, i32 %iy1, i32 %iyc
  %skn = add i32 %sk, 1
  %smore14 = icmp ult i32 %skn, 14
  br i1 %smore14, label %scan14, label %strip_end
strip_end:
  %stn = add i32 %st, 1
  %stmore = icmp ult i32 %stn, 4
  br i1 %stmore, label %strip_loop, label %sync_comp

sync_comp:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  %is0_b = icmp eq i32 %tid, 0
  br i1 %is0_b, label %compact, label %sync_n
compact:
  br label %cploop
cploop:
  %cpi = phi i32 [ 0, %compact ], [ %cpin, %cpnext ]
  %cpn = phi i32 [ 0, %compact ], [ %cpnn, %cpnext ]
  %pokp = getelementptr [256 x i32], ptr addrspace(3) @s_ok, i32 0, i32 %cpi
  %okv = load i32, ptr addrspace(3) %pokp, align 4
  %cok = icmp ne i32 %okv, 0
  br i1 %cok, label %cpmove, label %cpnext
cpmove:
  %srxp = getelementptr [256 x float], ptr addrspace(3) @s_rx, i32 0, i32 %cpi
  %sryp = getelementptr [256 x float], ptr addrspace(3) @s_ry, i32 0, i32 %cpi
  %sup  = getelementptr [256 x float], ptr addrspace(3) @s_u, i32 0, i32 %cpi
  %svp  = getelementptr [256 x float], ptr addrspace(3) @s_v, i32 0, i32 %cpi
  %srhp = getelementptr [256 x float], ptr addrspace(3) @s_rho, i32 0, i32 %cpi
  %vrx = load float, ptr addrspace(3) %srxp, align 4
  %drxp = getelementptr [256 x float], ptr addrspace(3) @s_rx, i32 0, i32 %cpn
  store float %vrx, ptr addrspace(3) %drxp, align 4
  %vry = load float, ptr addrspace(3) %sryp, align 4
  %dryp = getelementptr [256 x float], ptr addrspace(3) @s_ry, i32 0, i32 %cpn
  store float %vry, ptr addrspace(3) %dryp, align 4
  %vu  = load float, ptr addrspace(3) %sup, align 4
  %dup  = getelementptr [256 x float], ptr addrspace(3) @s_u, i32 0, i32 %cpn
  store float %vu,  ptr addrspace(3) %dup, align 4
  %vv  = load float, ptr addrspace(3) %svp, align 4
  %dvp  = getelementptr [256 x float], ptr addrspace(3) @s_v, i32 0, i32 %cpn
  store float %vv,  ptr addrspace(3) %dvp, align 4
  %vrh = load float, ptr addrspace(3) %srhp, align 4
  %drhp = getelementptr [256 x float], ptr addrspace(3) @s_rho, i32 0, i32 %cpn
  store float %vrh, ptr addrspace(3) %drhp, align 4
  %cpn1 = add i32 %cpn, 1
  br label %cpnext
cpnext:
  %cpnn = phi i32 [ %cpn1, %cpmove ], [ %cpn, %cploop ]
  %cpin = add i32 %cpi, 1
  %cpmore = icmp ult i32 %cpin, 256
  br i1 %cpmore, label %cploop, label %cpdone
cpdone:
  %pctl7 = getelementptr [8 x i32], ptr addrspace(3) @s_ctl, i32 0, i32 7
  store i32 %cpnn, ptr addrspace(3) %pctl7, align 4
  br label %sync_n

sync_n:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  %pctl7r = getelementptr [8 x i32], ptr addrspace(3) @s_ctl, i32 0, i32 7
  %npts0 = load i32, ptr addrspace(3) %pctl7r, align 4
  %enough = icmp uge i32 %npts0, 16
  br i1 %enough, label %ransac, label %fail_pose

fail_pose:
  %is0_f = icmp eq i32 %tid, 0
  br i1 %is0_f, label %write_fail, label %exit
write_fail:
  %id3a = insertelement <4 x float> undef, float %fx, i32 0
  %id3b = insertelement <4 x float> %id3a, float %fy, i32 1
  %id3c = insertelement <4 x float> %id3b, float 0.0, i32 2
  %id3d = insertelement <4 x float> %id3c, float 0.0, i32 3
  call void @llvm.amdgcn.raw.buffer.store.v4f32(<4 x float> <float 1.0, float 0.0, float 0.0, float 0.0>, <4 x i32> %vp, i32 0, i32 0, i32 0)
  call void @llvm.amdgcn.raw.buffer.store.v4f32(<4 x float> <float 1.0, float 0.0, float 0.0, float 0.0>, <4 x i32> %vp, i32 16, i32 0, i32 0)
  call void @llvm.amdgcn.raw.buffer.store.v4f32(<4 x float> <float 1.0, float 0.0, float 0.0, float 0.0>, <4 x i32> %vp, i32 32, i32 0, i32 0)
  call void @llvm.amdgcn.raw.buffer.store.v4f32(<4 x float> %id3d, <4 x i32> %vp, i32 48, i32 0, i32 0)
  br label %exit

ransac:
  ; 64 parallel exact 2-ray SO(3) triad hypotheses (tid == 0 -> Identity)
  %is0_r = icmp eq i32 %tid, 0
  br i1 %is0_r, label %hyp_id, label %hyp_pair

hyp_pair:
  %i0_raw = mul i32 %tid, 3
  br label %w0loop
w0loop:
  %i0c = phi i32 [ %i0_raw, %hyp_pair ], [ %i0s, %w0sub ]
  %w0ge = icmp uge i32 %i0c, %npts0
  br i1 %w0ge, label %w0sub, label %w0done
w0sub:
  %i0s = sub i32 %i0c, %npts0
  br label %w0loop
w0done:
  %nhalf = lshr i32 %npts0, 1
  %t7 = and i32 %tid, 7
  %off1 = add i32 %nhalf, %t7
  %i1_raw = add i32 %i0c, %off1
  br label %w1loop
w1loop:
  %i1c = phi i32 [ %i1_raw, %w0done ], [ %i1s, %w1sub ]
  %w1ge = icmp uge i32 %i1c, %npts0
  br i1 %w1ge, label %w1sub, label %w1done
w1sub:
  %i1s = sub i32 %i1c, %npts0
  br label %w1loop
w1done:
  ; Stage B-triad first (only rx0, ry0, rx1, ry1 live) -> store b0, b1, b2 into @s_jac[jb18 + 0..8]
  %jb18 = mul i32 %tid, 18
  %p_rx0 = getelementptr [256 x float], ptr addrspace(3) @s_rx, i32 0, i32 %i0c
  %p_ry0 = getelementptr [256 x float], ptr addrspace(3) @s_ry, i32 0, i32 %i0c
  %p_rx1 = getelementptr [256 x float], ptr addrspace(3) @s_rx, i32 0, i32 %i1c
  %p_ry1 = getelementptr [256 x float], ptr addrspace(3) @s_ry, i32 0, i32 %i1c
  %rx0 = load float, ptr addrspace(3) %p_rx0, align 4
  %ry0 = load float, ptr addrspace(3) %p_ry0, align 4
  %rx1 = load float, ptr addrspace(3) %p_rx1, align 4
  %ry1 = load float, ptr addrspace(3) %p_ry1, align 4
  %db0_a = insertelement <3 x float> undef, float %rx0, i32 0
  %db0_b = insertelement <3 x float> %db0_a, float %ry0, i32 1
  %db0_c = insertelement <3 x float> %db0_b, float 1.0, i32 2
  %b0 = call <3 x float> @v3_norm(<3 x float> %db0_c)
  %db1_a = insertelement <3 x float> undef, float %rx1, i32 0
  %db1_b = insertelement <3 x float> %db1_a, float %ry1, i32 1
  %db1_c = insertelement <3 x float> %db1_b, float 1.0, i32 2
  %cb = call <3 x float> @v3_cross(<3 x float> %b0, <3 x float> %db1_c)
  %cbx = extractelement <3 x float> %cb, i32 0
  %cby = extractelement <3 x float> %cb, i32 1
  %cbz = extractelement <3 x float> %cb, i32 2
  %cb2a = fmul float %cbx, %cbx
  %cb2b = fmul float %cby, %cby
  %cb2c = fmul float %cbz, %cbz
  %cb2s = fadd float %cb2a, %cb2b
  %cb2 = fadd float %cb2s, %cb2c
  %ok_cb = fcmp ogt float %cb2, 0x3F1A36E2E0000000
  br i1 %ok_cb, label %tri_a, label %hyp_id

tri_a:
  %b2 = call <3 x float> @v3_norm(<3 x float> %cb)
  %b1 = call <3 x float> @v3_cross(<3 x float> %b2, <3 x float> %b0)
  call void @st_v3_jac(i32 %jb18, <3 x float> %b0)
  %jb18_3 = add i32 %jb18, 3
  call void @st_v3_jac(i32 %jb18_3, <3 x float> %b1)
  %jb18_6 = add i32 %jb18, 6
  call void @st_v3_jac(i32 %jb18_6, <3 x float> %b2)

  ; Stage A-triad -> store a0, a1, a2 into @s_jac[jb18 + 9..17]
  %sx_t = fmul float %fx, 960.0
  %sy_t = fmul float %fy, 540.0
  %isx = call float @llvm.amdgcn.rcp.f32(float %sx_t)
  %isy = call float @llvm.amdgcn.rcp.f32(float %sy_t)
  %p_rx0a = getelementptr [256 x float], ptr addrspace(3) @s_rx, i32 0, i32 %i0c
  %p_ry0a = getelementptr [256 x float], ptr addrspace(3) @s_ry, i32 0, i32 %i0c
  %p_u0   = getelementptr [256 x float], ptr addrspace(3) @s_u, i32 0, i32 %i0c
  %p_v0   = getelementptr [256 x float], ptr addrspace(3) @s_v, i32 0, i32 %i0c
  %rx0a = load float, ptr addrspace(3) %p_rx0a, align 4
  %ry0a = load float, ptr addrspace(3) %p_ry0a, align 4
  %u0   = load float, ptr addrspace(3) %p_u0, align 4
  %v0   = load float, ptr addrspace(3) %p_v0, align 4
  %dux0 = fmul float %u0, %isx
  %dvy0 = fmul float %v0, %isy
  %qx0  = fadd float %rx0a, %dux0
  %qy0  = fsub float %ry0a, %dvy0
  %da0_a = insertelement <3 x float> undef, float %qx0, i32 0
  %da0_b = insertelement <3 x float> %da0_a, float %qy0, i32 1
  %da0_c = insertelement <3 x float> %da0_b, float 1.0, i32 2
  %a0 = call <3 x float> @v3_norm(<3 x float> %da0_c)

  %p_rx1a = getelementptr [256 x float], ptr addrspace(3) @s_rx, i32 0, i32 %i1c
  %p_ry1a = getelementptr [256 x float], ptr addrspace(3) @s_ry, i32 0, i32 %i1c
  %p_u1   = getelementptr [256 x float], ptr addrspace(3) @s_u, i32 0, i32 %i1c
  %p_v1   = getelementptr [256 x float], ptr addrspace(3) @s_v, i32 0, i32 %i1c
  %rx1a = load float, ptr addrspace(3) %p_rx1a, align 4
  %ry1a = load float, ptr addrspace(3) %p_ry1a, align 4
  %u1   = load float, ptr addrspace(3) %p_u1, align 4
  %v1   = load float, ptr addrspace(3) %p_v1, align 4
  %dux1 = fmul float %u1, %isx
  %dvy1 = fmul float %v1, %isy
  %qx1  = fadd float %rx1a, %dux1
  %qy1  = fsub float %ry1a, %dvy1
  %da1_a = insertelement <3 x float> undef, float %qx1, i32 0
  %da1_b = insertelement <3 x float> %da1_a, float %qy1, i32 1
  %da1_c = insertelement <3 x float> %da1_b, float 1.0, i32 2
  %ca = call <3 x float> @v3_cross(<3 x float> %a0, <3 x float> %da1_c)
  %cax = extractelement <3 x float> %ca, i32 0
  %cay = extractelement <3 x float> %ca, i32 1
  %caz = extractelement <3 x float> %ca, i32 2
  %ca2a = fmul float %cax, %cax
  %ca2b = fmul float %cay, %cay
  %ca2c = fmul float %caz, %caz
  %ca2s = fadd float %ca2a, %ca2b
  %ca2 = fadd float %ca2s, %ca2c
  %ok_ca = fcmp ogt float %ca2, 0x3F1A36E2E0000000
  br i1 %ok_ca, label %tri_store, label %hyp_id

tri_store:
  %a2 = call <3 x float> @v3_norm(<3 x float> %ca)
  %a1 = call <3 x float> @v3_cross(<3 x float> %a2, <3 x float> %a0)
  %jb18_9 = add i32 %jb18, 9
  call void @st_v3_jac(i32 %jb18_9, <3 x float> %a0)
  %jb18_12 = add i32 %jb18, 12
  call void @st_v3_jac(i32 %jb18_12, <3 x float> %a1)
  %jb18_15 = add i32 %jb18, 15
  call void @st_v3_jac(i32 %jb18_15, <3 x float> %a2)
  %rb_t = mul i32 %tid, 9
  br label %tmat_loop
tmat_loop:
  %mi = phi i32 [ 0, %tri_store ], [ %min_t, %tmat_loop ]
  %mr = phi i32 [ 0, %tri_store ], [ %mrn, %tmat_loop ]
  %mc = phi i32 [ 0, %tri_store ], [ %mcn, %tmat_loop ]
  %ia0 = add i32 %jb18_9, %mr
  %ib0 = add i32 %jb18, %mc
  %ia1 = add i32 %jb18_12, %mr
  %ib1 = add i32 %jb18_3, %mc
  %ia2 = add i32 %jb18_15, %mr
  %ib2 = add i32 %jb18_6, %mc
  %pa0r = getelementptr [1152 x float], ptr addrspace(3) @s_jac, i32 0, i32 %ia0
  %pb0c = getelementptr [1152 x float], ptr addrspace(3) @s_jac, i32 0, i32 %ib0
  %pa1r = getelementptr [1152 x float], ptr addrspace(3) @s_jac, i32 0, i32 %ia1
  %pb1c = getelementptr [1152 x float], ptr addrspace(3) @s_jac, i32 0, i32 %ib1
  %pa2r = getelementptr [1152 x float], ptr addrspace(3) @s_jac, i32 0, i32 %ia2
  %pb2c = getelementptr [1152 x float], ptr addrspace(3) @s_jac, i32 0, i32 %ib2
  %a0r = load float, ptr addrspace(3) %pa0r, align 4
  %b0c = load float, ptr addrspace(3) %pb0c, align 4
  %a1r = load float, ptr addrspace(3) %pa1r, align 4
  %b1c = load float, ptr addrspace(3) %pb1c, align 4
  %a2r = load float, ptr addrspace(3) %pa2r, align 4
  %b2c = load float, ptr addrspace(3) %pb2c, align 4
  %t00 = fmul float %a0r, %b0c
  %t11 = fmul float %a1r, %b1c
  %t22 = fmul float %a2r, %b2c
  %ts0 = fadd float %t00, %t11
  %trv = fadd float %ts0, %t22
  %rbi = add i32 %rb_t, %mi
  %prbi = getelementptr [576 x float], ptr addrspace(3) @s_R, i32 0, i32 %rbi
  store float %trv, ptr addrspace(3) %prbi, align 4
  %mc1 = add i32 %mc, 1
  %mcw = icmp uge i32 %mc1, 3
  %mcn = select i1 %mcw, i32 0, i32 %mc1
  %mr1 = add i32 %mr, 1
  %mrn = select i1 %mcw, i32 %mr1, i32 %mr
  %min_t = add i32 %mi, 1
  %tmore = icmp ult i32 %min_t, 9
  br i1 %tmore, label %tmat_loop, label %score_hyp

hyp_id:
  %rb_i = mul i32 %tid, 9
  br label %id_loop
id_loop:
  %ii = phi i32 [ 0, %hyp_id ], [ %iin, %id_loop ]
  %isd = icmp eq i32 %ii, 0
  %isd4 = icmp eq i32 %ii, 4
  %isd8 = icmp eq i32 %ii, 8
  %is04 = or i1 %isd, %isd4
  %isdg = or i1 %is04, %isd8
  %idv_f = select i1 %isdg, float 1.0, float 0.0
  %rbii = add i32 %rb_i, %ii
  %prbii = getelementptr [576 x float], ptr addrspace(3) @s_R, i32 0, i32 %rbii
  store float %idv_f, ptr addrspace(3) %prbii, align 4
  %iin = add i32 %ii, 1
  %imore = icmp ult i32 %iin, 9
  br i1 %imore, label %id_loop, label %score_hyp

score_hyp:
  %rb = mul i32 %tid, 9
  %rbi8 = add i32 %rb, 8
  %p8 = getelementptr [576 x float], ptr addrspace(3) @s_R, i32 0, i32 %rbi8
  %r22_chk = load float, ptr addrspace(3) %p8, align 4
  ; Reject wild rotations (> ~40 deg: r22 < 0.75)
  %r_sane = fcmp ogt float %r22_chk, 0.75
  br i1 %r_sane, label %scloop_init, label %bad_hyp

bad_hyp:
  %tb_v = call i32 @vbar(i32 %tid)
  %prf_b = getelementptr [64 x float], ptr addrspace(3) @s_f, i32 0, i32 %tb_v
  store float 1000.0, ptr addrspace(3) %prf_b, align 4
  br label %sync_ransac

scloop_init:
  %pctl7s = getelementptr [8 x i32], ptr addrspace(3) @s_ctl, i32 0, i32 7
  %npts_s = load i32, ptr addrspace(3) %pctl7s, align 4
  %sx_s = fmul float %fx, 960.0
  %sy_s = fmul float %fy, 540.0
  %rbi1 = add i32 %rb, 1
  %rbi2 = add i32 %rb, 2
  %rbi3 = add i32 %rb, 3
  %rbi4 = add i32 %rb, 4
  %rbi5 = add i32 %rb, 5
  %rbi6 = add i32 %rb, 6
  %rbi7 = add i32 %rb, 7
  br label %scloop
scloop:
  %si = phi i32 [ 0, %scloop_init ], [ %sin, %scloop ]
  %sc = phi float [ 0.0, %scloop_init ], [ %scn, %scloop ]
  %psrx_s = getelementptr [256 x float], ptr addrspace(3) @s_rx, i32 0, i32 %si
  %psry_s = getelementptr [256 x float], ptr addrspace(3) @s_ry, i32 0, i32 %si
  %rx = load float, ptr addrspace(3) %psrx_s, align 4
  %ry = load float, ptr addrspace(3) %psry_s, align 4
  %p6 = getelementptr [576 x float], ptr addrspace(3) @s_R, i32 0, i32 %rbi6
  %p7 = getelementptr [576 x float], ptr addrspace(3) @s_R, i32 0, i32 %rbi7
  %r20 = load float, ptr addrspace(3) %p6, align 4
  %r21 = load float, ptr addrspace(3) %p7, align 4
  %r22 = load float, ptr addrspace(3) %p8, align 4
  %pz0 = fmul float %r20, %rx
  %pz1 = fmul float %r21, %ry
  %pzs = fadd float %pz0, %pz1
  %pz  = fadd float %pzs, %r22
  %pzok = fcmp ogt float %pz, 0x3F50624DE0000000
  %ipz = call float @llvm.amdgcn.rcp.f32(float %pz)

  %p0 = getelementptr [576 x float], ptr addrspace(3) @s_R, i32 0, i32 %rb
  %p1 = getelementptr [576 x float], ptr addrspace(3) @s_R, i32 0, i32 %rbi1
  %p2 = getelementptr [576 x float], ptr addrspace(3) @s_R, i32 0, i32 %rbi2
  %r00 = load float, ptr addrspace(3) %p0, align 4
  %r01 = load float, ptr addrspace(3) %p1, align 4
  %r02 = load float, ptr addrspace(3) %p2, align 4
  %px0_h = fmul float %r00, %rx
  %px1_h = fmul float %r01, %ry
  %pxs_h = fadd float %px0_h, %px1_h
  %px_h  = fadd float %pxs_h, %r02
  %qxh = fmul float %px_h, %ipz
  %dxr = fsub float %qxh, %rx
  %uh  = fmul float %dxr, %sx_s

  %p3 = getelementptr [576 x float], ptr addrspace(3) @s_R, i32 0, i32 %rbi3
  %p4 = getelementptr [576 x float], ptr addrspace(3) @s_R, i32 0, i32 %rbi4
  %p5 = getelementptr [576 x float], ptr addrspace(3) @s_R, i32 0, i32 %rbi5
  %r10 = load float, ptr addrspace(3) %p3, align 4
  %r11 = load float, ptr addrspace(3) %p4, align 4
  %r12 = load float, ptr addrspace(3) %p5, align 4
  %py0_h = fmul float %r10, %rx
  %py1_h = fmul float %r11, %ry
  %pys_h = fadd float %py0_h, %py1_h
  %py_h  = fadd float %pys_h, %r12
  %qyh = fmul float %py_h, %ipz
  %dyr = fsub float %ry, %qyh
  %vh  = fmul float %dyr, %sy_s

  %psu_s  = getelementptr [256 x float], ptr addrspace(3) @s_u, i32 0, i32 %si
  %psv_s  = getelementptr [256 x float], ptr addrspace(3) @s_v, i32 0, i32 %si
  %u  = load float, ptr addrspace(3) %psu_s, align 4
  %v  = load float, ptr addrspace(3) %psv_s, align 4
  %eu  = fsub float %u, %uh
  %ev  = fsub float %v, %vh
  %eu2 = fmul float %eu, %eu
  %ev2 = fmul float %ev, %ev
  %e2  = fadd float %eu2, %ev2
  %uu2 = fmul float %u, %u
  %vv2 = fmul float %v, %v
  %uv2 = fadd float %uu2, %vv2
  %mag = call float @fast_sqrt(float %uv2)
  %tl0 = fmul float %mag, 0x3FB47AE140000000
  %tl  = fadd float %tl0, 2.5
  %tl2 = fmul float %tl, %tl
  %itl2 = call float @llvm.amdgcn.rcp.f32(float %tl2)
  %q0  = fmul float %e2, %itl2
  %q1  = call float @llvm.minnum.f32(float %q0, float 1.0)
  %q   = select i1 %pzok, float %q1, float 1.0
  %scn = fadd float %sc, %q
  %sin = add i32 %si, 1
  %smore = icmp ult i32 %sin, %npts_s
  br i1 %smore, label %scloop, label %scdone

scdone:
  %nptsf = uitofp i32 %npts_s to float
  %inptsf = call float @llvm.amdgcn.rcp.f32(float %nptsf)
  %sc_mean = fmul float %scn, %inptsf
  %tg_v = call i32 @vbar(i32 %tid)
  %prf_g = getelementptr [64 x float], ptr addrspace(3) @s_f, i32 0, i32 %tg_v
  store float %sc_mean, ptr addrspace(3) %prf_g, align 4
  br label %sync_ransac

sync_ransac:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  %is0_p = icmp eq i32 %tid, 0
  br i1 %is0_p, label %pick_r, label %sync_pick
pick_r:
  br label %prloop
prloop:
  %pri = phi i32 [ 0, %pick_r ], [ %prin, %prloop ]
  %bsc = phi float [ 1000.0, %pick_r ], [ %bscn, %prloop ]
  %btid = phi i32 [ 0, %pick_r ], [ %btidn, %prloop ]
  %pprf = getelementptr [64 x float], ptr addrspace(3) @s_f, i32 0, i32 %pri
  %svf = load float, ptr addrspace(3) %pprf, align 4
  %swin = fcmp olt float %svf, %bsc
  %bscn = select i1 %swin, float %svf, float %bsc
  %btidn = select i1 %swin, i32 %pri, i32 %btid
  %prin = add i32 %pri, 1
  %prmore = icmp ult i32 %prin, 64
  br i1 %prmore, label %prloop, label %copy_r
copy_r:
  %brb = mul i32 %btidn, 9
  br label %cr9
cr9:
  %ci9 = phi i32 [ 0, %copy_r ], [ %cin9, %cr9 ]
  %brbi = add i32 %brb, %ci9
  %psrc9 = getelementptr [576 x float], ptr addrspace(3) @s_R, i32 0, i32 %brbi
  %pdst9 = getelementptr [16 x float], ptr addrspace(3) @s_cur, i32 0, i32 %ci9
  %vr9 = load float, ptr addrspace(3) %psrc9, align 4
  store float %vr9, ptr addrspace(3) %pdst9, align 4
  %cin9 = add i32 %ci9, 1
  %cmore9 = icmp ult i32 %cin9, 9
  br i1 %cmore9, label %cr9, label %zero_t
zero_t:
  %pt9  = getelementptr [16 x float], ptr addrspace(3) @s_cur, i32 0, i32 9
  %pt10 = getelementptr [16 x float], ptr addrspace(3) @s_cur, i32 0, i32 10
  %pt11 = getelementptr [16 x float], ptr addrspace(3) @s_cur, i32 0, i32 11
  store float 0.0, ptr addrspace(3) %pt9, align 4
  store float 0.0, ptr addrspace(3) %pt10, align 4
  store float 0.0, ptr addrspace(3) %pt11, align 4
  br label %sync_pick

sync_pick:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  ; 4 Gauss-Newton Huber IRLS iterations: it = 0,1 (3-DoF) -> save @s_r3; it = 2,3 (6-DoF)
  br label %gn_iter
gn_iter:
  %it = phi i32 [ 0, %sync_pick ], [ %itn, %sync_gn ]
  %in32_hg = icmp ult i32 %tid, 32
  br i1 %in32_hg, label %zero_hg, label %sync_zhg
zero_hg:
  %tz_hg = call i32 @vbar(i32 %tid)
  %phg0 = getelementptr [32 x float], ptr addrspace(3) @s_Hg, i32 0, i32 %tz_hg
  store float 0.0, ptr addrspace(3) %phg0, align 4
  br label %sync_zhg
sync_zhg:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  br label %batch_loop
batch_loop:
  %bt = phi i32 [ 0, %sync_zhg ], [ %btn, %batch_end ]
  %tj_v = call i32 @vbar(i32 %tid)
  %bt64 = shl i32 %bt, 6
  %pi_g = add i32 %bt64, %tj_v
  %jb = shl i32 %tj_v, 4
  %pctl7j = getelementptr [8 x i32], ptr addrspace(3) @s_ctl, i32 0, i32 7
  %npts_j = load i32, ptr addrspace(3) %pctl7j, align 4
  %valid_p = icmp ult i32 %pi_g, %npts_j
  br i1 %valid_p, label %jac_calc, label %jac_zero

jac_zero:
  br label %jzloop
jzloop:
  %jzi = phi i32 [ 0, %jac_zero ], [ %jzin, %jzloop ]
  %jzo = add i32 %jb, %jzi
  %pjz = getelementptr [1152 x float], ptr addrspace(3) @s_jac, i32 0, i32 %jzo
  store float 0.0, ptr addrspace(3) %pjz, align 4
  %jzin = add i32 %jzi, 1
  %jzmore = icmp ult i32 %jzin, 14
  br i1 %jzmore, label %jzloop, label %sync_jac

jac_calc:
  %jrxp = getelementptr [256 x float], ptr addrspace(3) @s_rx, i32 0, i32 %pi_g
  %jryp = getelementptr [256 x float], ptr addrspace(3) @s_ry, i32 0, i32 %pi_g
  %jrhp = getelementptr [256 x float], ptr addrspace(3) @s_rho, i32 0, i32 %pi_g
  %jrx = load float, ptr addrspace(3) %jrxp, align 4
  %jry = load float, ptr addrspace(3) %jryp, align 4
  %jrh = load float, ptr addrspace(3) %jrhp, align 4

  ; Row 2 first -> check P2 > 1e-3 before computing rows 0 & 1!
  %cr6 = call float @ld_cur(i32 6)
  %cr7 = call float @ld_cur(i32 7)
  %cr8 = call float @ld_cur(i32 8)
  %ct2 = call float @ld_cur(i32 11)
  %rrz0 = fmul float %cr6, %jrx
  %rrz1 = fmul float %cr7, %jry
  %rrzs = fadd float %rrz0, %rrz1
  %Rr2  = fadd float %rrzs, %cr8
  %rt2  = fmul float %jrh, %ct2
  %P2   = fadd float %Rr2, %rt2
  %jpok = fcmp ogt float %P2, 0x3F50624DE0000000
  br i1 %jpok, label %jac_store, label %jac_zero

jac_store:
  call void @st_j(i32 %jb, i32 14, float %Rr2)
  %iP2 = call float @llvm.amdgcn.rcp.f32(float %P2)

  %cr0 = call float @ld_cur(i32 0)
  %cr1 = call float @ld_cur(i32 1)
  %cr2 = call float @ld_cur(i32 2)
  %ct0 = call float @ld_cur(i32 9)
  %rrx0 = fmul float %cr0, %jrx
  %rrx1 = fmul float %cr1, %jry
  %rrxs = fadd float %rrx0, %rrx1
  %Rr0  = fadd float %rrxs, %cr2
  %rt0  = fmul float %jrh, %ct0
  %P0   = fadd float %Rr0, %rt0
  %jqx  = fmul float %P0, %iP2
  call void @st_j(i32 %jb, i32 15, float %Rr0)

  %cr3 = call float @ld_cur(i32 3)
  %cr4 = call float @ld_cur(i32 4)
  %cr5 = call float @ld_cur(i32 5)
  %ct1 = call float @ld_cur(i32 10)
  %rry0 = fmul float %cr3, %jrx
  %rry1 = fmul float %cr4, %jry
  %rrys = fadd float %rry0, %rry1
  %Rr1  = fadd float %rrys, %cr5
  %rt1  = fmul float %jrh, %ct1
  %P1   = fadd float %Rr1, %rt1
  %jqy  = fmul float %P1, %iP2

  %sx_j = fmul float %fx, 960.0
  %sy_j = fmul float %fy, 540.0
  %jdx = fsub float %jqx, %jrx
  %jdy = fsub float %jry, %jqy
  %juh = fmul float %jdx, %sx_j
  %jvh = fmul float %jdy, %sy_j
  %jup = getelementptr [256 x float], ptr addrspace(3) @s_u, i32 0, i32 %pi_g
  %jvp = getelementptr [256 x float], ptr addrspace(3) @s_v, i32 0, i32 %pi_g
  %ju  = load float, ptr addrspace(3) %jup, align 4
  %jv  = load float, ptr addrspace(3) %jvp, align 4
  %ru  = fsub float %juh, %ju
  %rv  = fsub float %jvh, %jv
  %ru2 = fmul float %ru, %ru
  %rv2 = fmul float %rv, %rv
  %re2 = fadd float %ru2, %rv2
  %re  = call float @fast_sqrt(float %re2)
  %in_hub = fcmp ole float %re, 1.5
  %ire = call float @llvm.amdgcn.rcp.f32(float %re)
  %hw0 = fmul float 1.5, %ire
  %sw_h = call float @fast_sqrt(float %hw0)
  %sw_w = select i1 %in_hub, float 1.0, float %sw_h

  %nru = fsub float 0.0, %ru
  %wru = fmul float %sw_w, %nru
  call void @st_j(i32 %jb, i32 12, float %wru)
  %nrv = fsub float 0.0, %rv
  %wrv = fmul float %sw_w, %nrv
  call void @st_j(i32 %jb, i32 13, float %wrv)

  %ksx = fmul float %sx_j, %iP2
  %w_ksx = fmul float %sw_w, %ksx
  %jqx_r1 = fmul float %jqx, %Rr1
  %ju0_r  = fsub float 0.0, %jqx_r1
  %ju0    = fmul float %w_ksx, %ju0_r
  call void @st_j(i32 %jb, i32 0, float %ju0)

  %Rr0_l = call float @ld_j(i32 %jb, i32 15)
  %Rr2_l = call float @ld_j(i32 %jb, i32 14)
  %nRr0 = fsub float 0.0, %Rr0_l
  %jqx_nr0 = fmul float %jqx, %nRr0
  %ju1_r = fsub float %Rr2_l, %jqx_nr0
  %ju1   = fmul float %w_ksx, %ju1_r
  call void @st_j(i32 %jb, i32 1, float %ju1)

  %nRr1 = fsub float 0.0, %Rr1
  %ju2  = fmul float %w_ksx, %nRr1
  call void @st_j(i32 %jb, i32 2, float %ju2)

  %ju3 = fmul float %w_ksx, %jrh
  call void @st_j(i32 %jb, i32 3, float %ju3)
  call void @st_j(i32 %jb, i32 4, float 0.0)

  %jqx_rh = fmul float %jqx, %jrh
  %ju5_r  = fsub float 0.0, %jqx_rh
  %ju5    = fmul float %w_ksx, %ju5_r
  call void @st_j(i32 %jb, i32 5, float %ju5)

  %ksy = fmul float %sy_j, %iP2
  %nw_ksy = fsub float 0.0, %ksy
  %w_nksy = fmul float %sw_w, %nw_ksy
  %nRr2 = fsub float 0.0, %Rr2_l
  %jqy_r1 = fmul float %jqy, %Rr1
  %jv0_r  = fsub float %nRr2, %jqy_r1
  %jv0    = fmul float %w_nksy, %jv0_r
  call void @st_j(i32 %jb, i32 6, float %jv0)

  %jqy_nr0 = fmul float %jqy, %nRr0
  %jv1_r   = fsub float 0.0, %jqy_nr0
  %jv1     = fmul float %w_nksy, %jv1_r
  call void @st_j(i32 %jb, i32 7, float %jv1)

  %jv2 = fmul float %w_nksy, %Rr0_l
  call void @st_j(i32 %jb, i32 8, float %jv2)
  call void @st_j(i32 %jb, i32 9, float 0.0)

  %jv4 = fmul float %w_nksy, %jrh
  call void @st_j(i32 %jb, i32 10, float %jv4)

  %jqy_rh = fmul float %jqy, %jrh
  %jv5_r  = fsub float 0.0, %jqy_rh
  %jv5    = fmul float %w_nksy, %jv5_r
  call void @st_j(i32 %jb, i32 11, float %jv5)
  br label %sync_jac

sync_jac:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  ; 27 lanes accumulate @s_Hg[0..26] (0..20 = upper H, 21..26 = rhs g)
  %in27 = icmp ult i32 %tid, 27
  br i1 %in27, label %acc27, label %batch_end
acc27:
  %ta_v = call i32 @vbar(i32 %tid)
  %is_h = icmp ult i32 %ta_v, 21
  %ht_idx = select i1 %is_h, i32 %ta_v, i32 0
  %ha = call i32 @get_ha(i32 %ht_idx)
  %hb = call i32 @get_hb(i32 %ht_idx)
  %ga = sub i32 %ta_v, 21
  %ca_idx = select i1 %is_h, i32 %ha, i32 %ga
  %cb_idx = select i1 %is_h, i32 %hb, i32 12
  %ca_v = add i32 %ca_idx, 6
  %cb_v = select i1 %is_h, i32 6, i32 1
  %cb_v2 = add i32 %cb_idx, %cb_v
  %phgt = getelementptr [32 x float], ptr addrspace(3) @s_Hg, i32 0, i32 %ta_v
  %hg_cur = load float, ptr addrspace(3) %phgt, align 4
  br label %k64_loop
k64_loop:
  %kk = phi i32 [ 0, %acc27 ], [ %kkn, %k64_loop ]
  %hgs = phi float [ %hg_cur, %acc27 ], [ %hgsn, %k64_loop ]
  %kk16 = shl i32 %kk, 4
  %ou_a = add i32 %kk16, %ca_idx
  %ou_b = add i32 %kk16, %cb_idx
  %ov_a = add i32 %kk16, %ca_v
  %ov_b = add i32 %kk16, %cb_v2
  %pua = getelementptr [1152 x float], ptr addrspace(3) @s_jac, i32 0, i32 %ou_a
  %pub = getelementptr [1152 x float], ptr addrspace(3) @s_jac, i32 0, i32 %ou_b
  %pva = getelementptr [1152 x float], ptr addrspace(3) @s_jac, i32 0, i32 %ov_a
  %pvb = getelementptr [1152 x float], ptr addrspace(3) @s_jac, i32 0, i32 %ov_b
  %vua = load float, ptr addrspace(3) %pua, align 4
  %vub = load float, ptr addrspace(3) %pub, align 4
  %vva = load float, ptr addrspace(3) %pva, align 4
  %vvb = load float, ptr addrspace(3) %pvb, align 4
  %pu_ab = fmul float %vua, %vub
  %pv_ab = fmul float %vva, %vvb
  %p_ab = fadd float %pu_ab, %pv_ab
  %hgsn = fadd float %hgs, %p_ab
  %kkn = add i32 %kk, 1
  %kkmore = icmp ult i32 %kkn, 64
  br i1 %kkmore, label %k64_loop, label %acc27_st
acc27_st:
  store float %hgsn, ptr addrspace(3) %phgt, align 4
  br label %batch_end

batch_end:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  %btn = add i32 %bt, 1
  %btmore = icmp ult i32 %btn, 4
  br i1 %btmore, label %batch_loop, label %gn_solve

gn_solve:
  %is0_g = icmp eq i32 %tid, 0
  br i1 %is0_g, label %do_solve, label %sync_gn
do_solve:
  %is6 = icmp uge i32 %it, 2
  %dim = select i1 %is6, i32 6, i32 3
  ; Clear @s_mat[0..47]
  br label %zm_mat
zm_mat:
  %zmi = phi i32 [ 0, %do_solve ], [ %zmin_n, %zm_mat ]
  %pzm = getelementptr [48 x float], ptr addrspace(3) @s_mat, i32 0, i32 %zmi
  store float 0.0, ptr addrspace(3) %pzm, align 4
  %zmin_n = add i32 %zmi, 1
  %zmmore = icmp ult i32 %zmin_n, 48
  br i1 %zmmore, label %zm_mat, label %fill_h

fill_h:
  br label %fh_loop
fh_loop:
  %fhi = phi i32 [ 0, %fill_h ], [ %fhin, %fh_next ]
  %fa = call i32 @get_ha(i32 %fhi)
  %fb = call i32 @get_hb(i32 %fhi)
  %fb_in = icmp ult i32 %fb, %dim
  br i1 %fb_in, label %fh_st, label %fh_next
fh_st:
  %phgf = getelementptr [32 x float], ptr addrspace(3) @s_Hg, i32 0, i32 %fhi
  %hv = load float, ptr addrspace(3) %phgf, align 4
  %is_dg = icmp eq i32 %fa, %fb
  %is_tr = icmp uge i32 %fa, 3
  %dmp = select i1 %is_tr, float 0.25, float 0x3F50624DE0000000
  %hvd = fadd float %hv, %dmp
  %hvf = select i1 %is_dg, float %hvd, float %hv
  %fa7 = mul i32 %fa, 7
  %mab = add i32 %fa7, %fb
  %fb7 = mul i32 %fb, 7
  %mba = add i32 %fb7, %fa
  %pmab = getelementptr [48 x float], ptr addrspace(3) @s_mat, i32 0, i32 %mab
  %pmba = getelementptr [48 x float], ptr addrspace(3) @s_mat, i32 0, i32 %mba
  store float %hvf, ptr addrspace(3) %pmab, align 4
  store float %hvf, ptr addrspace(3) %pmba, align 4
  br label %fh_next
fh_next:
  %fhin = add i32 %fhi, 1
  %fhmore = icmp ult i32 %fhin, 21
  br i1 %fhmore, label %fh_loop, label %fill_g

fill_g:
  br label %fg_loop
fg_loop:
  %fgi = phi i32 [ 0, %fill_g ], [ %fgin, %fg_loop ]
  %hg_gi = add i32 21, %fgi
  %phgg = getelementptr [32 x float], ptr addrspace(3) @s_Hg, i32 0, i32 %hg_gi
  %gv = load float, ptr addrspace(3) %phgg, align 4
  %fgi7 = mul i32 %fgi, 7
  %mrhs = add i32 %fgi7, %dim
  %pmrhs = getelementptr [48 x float], ptr addrspace(3) @s_mat, i32 0, i32 %mrhs
  store float %gv, ptr addrspace(3) %pmrhs, align 4
  %fgin = add i32 %fgi, 1
  %fgmore = icmp ult i32 %fgin, %dim
  br i1 %fgmore, label %fg_loop, label %call_slv

call_slv:
  %slv_ok = call i1 @solve_lds(i32 %dim)
  br i1 %slv_ok, label %upd_pose, label %chk_save3

upd_pose:
  %dw0 = call float @ld_mat(i32 42)
  %dw1 = call float @ld_mat(i32 43)
  %dw2 = call float @ld_mat(i32 44)
  br label %ucol_loop
ucol_loop:
  %uc = phi i32 [ 0, %upd_pose ], [ %ucn, %ucol_loop ]
  %uc3 = add i32 %uc, 3
  %uc6 = add i32 %uc, 6
  %o_r0 = call float @ld_cur(i32 %uc)
  %o_r1 = call float @ld_cur(i32 %uc3)
  %o_r2 = call float @ld_cur(i32 %uc6)
  %ma0 = fmul float %dw2, %o_r1
  %mb0 = fmul float %dw1, %o_r2
  %nr0a = fsub float %o_r0, %ma0
  %nr0  = fadd float %nr0a, %mb0
  %ma1 = fmul float %dw2, %o_r0
  %mb1 = fmul float %dw0, %o_r2
  %nr1a = fadd float %o_r1, %ma1
  %nr1  = fsub float %nr1a, %mb1
  call void @st_mat(i32 %uc, float %nr0)
  call void @st_mat(i32 %uc3, float %nr1)
  %ucn = add i32 %uc, 1
  %ucmore = icmp ult i32 %ucn, 3
  br i1 %ucmore, label %ucol_loop, label %uortho

uortho:
  %n0 = call float @ld_mat(i32 0)
  %n1 = call float @ld_mat(i32 1)
  %n2 = call float @ld_mat(i32 2)
  %rw0a = insertelement <3 x float> undef, float %n0, i32 0
  %rw0b = insertelement <3 x float> %rw0a, float %n1, i32 1
  %rw0c = insertelement <3 x float> %rw0b, float %n2, i32 2
  %rn0  = call <3 x float> @v3_norm(<3 x float> %rw0c)
  %u00 = extractelement <3 x float> %rn0, i32 0
  %u01 = extractelement <3 x float> %rn0, i32 1
  %u02 = extractelement <3 x float> %rn0, i32 2
  call void @st_cur(i32 0, float %u00)
  call void @st_cur(i32 1, float %u01)
  call void @st_cur(i32 2, float %u02)

  %n3 = call float @ld_mat(i32 3)
  %n4 = call float @ld_mat(i32 4)
  %n5 = call float @ld_mat(i32 5)
  %rw1a = insertelement <3 x float> undef, float %n3, i32 0
  %rw1b = insertelement <3 x float> %rw1a, float %n4, i32 1
  %rw1c = insertelement <3 x float> %rw1b, float %n5, i32 2
  %rc2  = call <3 x float> @v3_cross(<3 x float> %rn0, <3 x float> %rw1c)
  %rn2  = call <3 x float> @v3_norm(<3 x float> %rc2)
  %u20 = extractelement <3 x float> %rn2, i32 0
  %u21 = extractelement <3 x float> %rn2, i32 1
  %u22 = extractelement <3 x float> %rn2, i32 2
  call void @st_cur(i32 6, float %u20)
  call void @st_cur(i32 7, float %u21)
  call void @st_cur(i32 8, float %u22)

  %r0x = call float @ld_cur(i32 0)
  %r0y = call float @ld_cur(i32 1)
  %r0z = call float @ld_cur(i32 2)
  %rr0a = insertelement <3 x float> undef, float %r0x, i32 0
  %rr0b = insertelement <3 x float> %rr0a, float %r0y, i32 1
  %rr0c = insertelement <3 x float> %rr0b, float %r0z, i32 2
  %rn1  = call <3 x float> @v3_cross(<3 x float> %rn2, <3 x float> %rr0c)
  %u10 = extractelement <3 x float> %rn1, i32 0
  %u11 = extractelement <3 x float> %rn1, i32 1
  %u12 = extractelement <3 x float> %rn1, i32 2
  call void @st_cur(i32 3, float %u10)
  call void @st_cur(i32 4, float %u11)
  call void @st_cur(i32 5, float %u12)

  br i1 %is6, label %upd_t, label %chk_save3
upd_t:
  br label %ut_loop
ut_loop:
  %uti = phi i32 [ 0, %upd_t ], [ %utin, %ut_loop ]
  %ut_m = add i32 45, %uti
  %ut_c = add i32 9, %uti
  %dtv = call float @ld_mat(i32 %ut_m)
  %otv = call float @ld_cur(i32 %ut_c)
  %ntv = fadd float %otv, %dtv
  call void @st_cur(i32 %ut_c, float %ntv)
  %utin = add i32 %uti, 1
  %utmore = icmp ult i32 %utin, 3
  br i1 %utmore, label %ut_loop, label %chk_save3

chk_save3:
  %save3 = icmp eq i32 %it, 1
  br i1 %save3, label %do_save3, label %sync_gn
do_save3:
  br label %s3loop
s3loop:
  %s3i = phi i32 [ 0, %do_save3 ], [ %s3in, %s3loop ]
  %ps3s = getelementptr [16 x float], ptr addrspace(3) @s_cur, i32 0, i32 %s3i
  %ps3d = getelementptr [12 x float], ptr addrspace(3) @s_r3, i32 0, i32 %s3i
  %vs3 = load float, ptr addrspace(3) %ps3s, align 4
  store float %vs3, ptr addrspace(3) %ps3d, align 4
  %s3in = add i32 %s3i, 1
  %s3more = icmp ult i32 %s3in, 12
  br i1 %s3more, label %s3loop, label %sync_gn

sync_gn:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  %itn = add i32 %it, 1
  %itmore = icmp ult i32 %itn, 4
  br i1 %itmore, label %gn_iter, label %final_eval

final_eval:
  ; Lane-parallel comparison of 3-DoF (@s_r3) vs 6-DoF (@s_cur) + inlier count
  %pctl7e = getelementptr [8 x i32], ptr addrspace(3) @s_ctl, i32 0, i32 7
  %npts_e = load i32, ptr addrspace(3) %pctl7e, align 4
  %sx_e = fmul float %fx, 960.0
  %sy_e = fmul float %fy, 540.0
  br label %m_loop
m_loop:
  %md = phi i32 [ 0, %final_eval ], [ %mdn, %m_done ]
  %use_6 = icmp eq i32 %md, 1
  %p3_0 = getelementptr [12 x float], ptr addrspace(3) @s_r3, i32 0, i32 0
  %p6_0 = getelementptr [16 x float], ptr addrspace(3) @s_cur, i32 0, i32 0
  %b_ptr0 = select i1 %use_6, ptr addrspace(3) %p6_0, ptr addrspace(3) %p3_0
  br label %ev_loop
ev_loop:
  %eb = phi i32 [ 0, %m_loop ], [ %ebn, %ev_loop ]
  %esc = phi float [ 0.0, %m_loop ], [ %escn, %ev_loop ]
  %einl = phi i32 [ 0, %m_loop ], [ %einln, %ev_loop ]
  %empz = phi float [ 10.0, %m_loop ], [ %empzn, %ev_loop ]
  %tev = call i32 @vbar(i32 %tid)
  %bz = call i32 @vbar(i32 0)
  %b_ptr = getelementptr float, ptr addrspace(3) %b_ptr0, i32 %bz
  %eb64 = shl i32 %eb, 6
  %epi = add i32 %eb64, %tev
  %eok = icmp ult i32 %epi, %npts_e
  %epi_s = select i1 %eok, i32 %epi, i32 0

  %erxp = getelementptr [256 x float], ptr addrspace(3) @s_rx, i32 0, i32 %epi_s
  %eryp = getelementptr [256 x float], ptr addrspace(3) @s_ry, i32 0, i32 %epi_s
  %erhp = getelementptr [256 x float], ptr addrspace(3) @s_rho, i32 0, i32 %epi_s
  %erx = load float, ptr addrspace(3) %erxp, align 4
  %ery = load float, ptr addrspace(3) %eryp, align 4
  %erh = load float, ptr addrspace(3) %erhp, align 4

  %ep6 = getelementptr float, ptr addrspace(3) %b_ptr, i32 6
  %ep7 = getelementptr float, ptr addrspace(3) %b_ptr, i32 7
  %ep8 = getelementptr float, ptr addrspace(3) %b_ptr, i32 8
  %ep11 = getelementptr float, ptr addrspace(3) %b_ptr, i32 11
  %er6 = load float, ptr addrspace(3) %ep6, align 4
  %er7 = load float, ptr addrspace(3) %ep7, align 4
  %er8 = load float, ptr addrspace(3) %ep8, align 4
  %et2 = load float, ptr addrspace(3) %ep11, align 4
  %ez0 = fmul float %er6, %erx
  %ez1 = fmul float %er7, %ery
  %ezt = fmul float %erh, %et2
  %ezs0 = fadd float %ez0, %ez1
  %ezs1 = fadd float %er8, %ezt
  %ePz = fadd float %ezs0, %ezs1
  %epzok = fcmp ogt float %ePz, 0x3F50624DE0000000
  %eiPz = call float @llvm.amdgcn.rcp.f32(float %ePz)

  %er0 = load float, ptr addrspace(3) %b_ptr, align 4
  %ep1 = getelementptr float, ptr addrspace(3) %b_ptr, i32 1
  %er1 = load float, ptr addrspace(3) %ep1, align 4
  %ep2 = getelementptr float, ptr addrspace(3) %b_ptr, i32 2
  %er2 = load float, ptr addrspace(3) %ep2, align 4
  %ep9 = getelementptr float, ptr addrspace(3) %b_ptr, i32 9
  %et0 = load float, ptr addrspace(3) %ep9, align 4
  %ex0 = fmul float %er0, %erx
  %ex1 = fmul float %er1, %ery
  %ext = fmul float %erh, %et0
  %exs0 = fadd float %ex0, %ex1
  %exs1 = fadd float %er2, %ext
  %ePx = fadd float %exs0, %exs1
  %eqx = fmul float %ePx, %eiPz
  %edx = fsub float %eqx, %erx
  %euh = fmul float %edx, %sx_e

  %ep3 = getelementptr float, ptr addrspace(3) %b_ptr, i32 3
  %er3 = load float, ptr addrspace(3) %ep3, align 4
  %ep4 = getelementptr float, ptr addrspace(3) %b_ptr, i32 4
  %er4 = load float, ptr addrspace(3) %ep4, align 4
  %ep5 = getelementptr float, ptr addrspace(3) %b_ptr, i32 5
  %er5 = load float, ptr addrspace(3) %ep5, align 4
  %ep10 = getelementptr float, ptr addrspace(3) %b_ptr, i32 10
  %et1 = load float, ptr addrspace(3) %ep10, align 4
  %ey0 = fmul float %er3, %erx
  %ey1 = fmul float %er4, %ery
  %eyt = fmul float %erh, %et1
  %eys0 = fadd float %ey0, %ey1
  %eys1 = fadd float %er5, %eyt
  %ePy = fadd float %eys0, %eys1
  %eqy = fmul float %ePy, %eiPz
  %edy = fsub float %ery, %eqy
  %evh = fmul float %edy, %sy_e

  %eup  = getelementptr [256 x float], ptr addrspace(3) @s_u, i32 0, i32 %epi_s
  %evp  = getelementptr [256 x float], ptr addrspace(3) @s_v, i32 0, i32 %epi_s
  %eu_v = load float, ptr addrspace(3) %eup, align 4
  %ev_v = load float, ptr addrspace(3) %evp, align 4
  %edu = fsub float %eu_v, %euh
  %edv = fsub float %ev_v, %evh
  %edu2 = fmul float %edu, %edu
  %edv2 = fmul float %edv, %edv
  %ee2  = fadd float %edu2, %edv2
  %euu2 = fmul float %eu_v, %eu_v
  %evv2 = fmul float %ev_v, %ev_v
  %euv2 = fadd float %euu2, %evv2
  %emag = call float @fast_sqrt(float %euv2)
  %etl0 = fmul float %emag, 0x3FA99999A0000000
  %etl  = fadd float %etl0, 3.0
  %etl2 = fmul float %etl, %etl
  %eitl2 = call float @llvm.amdgcn.rcp.f32(float %etl2)
  %eq0  = fmul float %ee2, %eitl2
  %eq1  = call float @llvm.minnum.f32(float %eq0, float 1.0)
  %eq_v = select i1 %epzok, float %eq1, float 1.0
  %eq_s = select i1 %eok, float %eq_v, float 0.0
  %escn = fadd float %esc, %eq_s
  %isin = fcmp olt float %eq0, 1.0
  %isin2 = and i1 %isin, %epzok
  %isin3 = and i1 %isin2, %eok
  %iadd = zext i1 %isin3 to i32
  %einln = add i32 %einl, %iadd
  %pz_s = select i1 %eok, float %ePz, float 10.0
  %empzn = call float @llvm.minnum.f32(float %empz, float %pz_s)
  %ebn = add i32 %eb, 1
  %ebmore = icmp ult i32 %ebn, 4
  br i1 %ebmore, label %ev_loop, label %ev_red

ev_red:
  %te_v = call i32 @vbar(i32 %tid)
  %prf_e = getelementptr [64 x float], ptr addrspace(3) @s_f, i32 0, i32 %te_v
  %pc1_e = getelementptr [64 x i32], ptr addrspace(3) @s_c1, i32 0, i32 %te_v
  %pc2_e = getelementptr [64 x i32], ptr addrspace(3) @s_c2, i32 0, i32 %te_v
  %empz_i = bitcast float %empzn to i32
  store float %escn, ptr addrspace(3) %prf_e, align 4
  store i32 %einln, ptr addrspace(3) %pc1_e, align 4
  store i32 %empz_i, ptr addrspace(3) %pc2_e, align 4
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  %is0_e = icmp eq i32 %tid, 0
  br i1 %is0_e, label %ev_sum, label %m_done
ev_sum:
  br label %esloop
esloop:
  %esi = phi i32 [ 0, %ev_sum ], [ %esin, %esloop ]
  %st_sc = phi float [ 0.0, %ev_sum ], [ %st_scn, %esloop ]
  %st_in = phi i32 [ 0, %ev_sum ], [ %st_inn, %esloop ]
  %st_pz = phi float [ 10.0, %ev_sum ], [ %st_pzn, %esloop ]
  %pesf = getelementptr [64 x float], ptr addrspace(3) @s_f, i32 0, i32 %esi
  %pesi = getelementptr [64 x i32], ptr addrspace(3) @s_c1, i32 0, i32 %esi
  %pesp = getelementptr [64 x i32], ptr addrspace(3) @s_c2, i32 0, i32 %esi
  %lesf = load float, ptr addrspace(3) %pesf, align 4
  %lesi = load i32, ptr addrspace(3) %pesi, align 4
  %lespi = load i32, ptr addrspace(3) %pesp, align 4
  %lesp = bitcast i32 %lespi to float
  %st_scn = fadd float %st_sc, %lesf
  %st_inn = add i32 %st_in, %lesi
  %st_pzn = call float @llvm.minnum.f32(float %st_pz, float %lesp)
  %esin = add i32 %esi, 1
  %esmore = icmp ult i32 %esin, 64
  br i1 %esmore, label %esloop, label %es_st
es_st:
  %md2 = shl i32 %md, 1
  %md2_1 = or i32 %md2, 1
  %pcf_sc = getelementptr [8 x float], ptr addrspace(3) @s_cf, i32 0, i32 %md2
  %pcf_pz = getelementptr [8 x float], ptr addrspace(3) @s_cf, i32 0, i32 %md2_1
  %pctl_in = getelementptr [8 x i32], ptr addrspace(3) @s_ctl, i32 0, i32 %md
  store float %st_scn, ptr addrspace(3) %pcf_sc, align 4
  store float %st_pzn, ptr addrspace(3) %pcf_pz, align 4
  store i32 %st_inn, ptr addrspace(3) %pctl_in, align 4
  br label %m_done

m_done:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  %mdn = add i32 %md, 1
  %mdmore = icmp ult i32 %mdn, 2
  br i1 %mdmore, label %m_loop, label %write_pose

write_pose:
  %is0_w = icmp eq i32 %tid, 0
  br i1 %is0_w, label %emit_out, label %exit
emit_out:
  %ps3_sc = getelementptr [8 x float], ptr addrspace(3) @s_cf, i32 0, i32 0
  %ps6_sc = getelementptr [8 x float], ptr addrspace(3) @s_cf, i32 0, i32 2
  %ps6_pz = getelementptr [8 x float], ptr addrspace(3) @s_cf, i32 0, i32 3
  %pi3_in = getelementptr [8 x i32], ptr addrspace(3) @s_ctl, i32 0, i32 0
  %pi6_in = getelementptr [8 x i32], ptr addrspace(3) @s_ctl, i32 0, i32 1
  %pctl7w = getelementptr [8 x i32], ptr addrspace(3) @s_ctl, i32 0, i32 7
  %sc3_v = load float, ptr addrspace(3) %ps3_sc, align 4
  %sc6_v = load float, ptr addrspace(3) %ps6_sc, align 4
  %pz6_v = load float, ptr addrspace(3) %ps6_pz, align 4
  %in3_v = load i32, ptr addrspace(3) %pi3_in, align 4
  %in6_v = load i32, ptr addrspace(3) %pi6_in, align 4
  %npts_w = load i32, ptr addrspace(3) %pctl7w, align 4

  %npf = uitofp i32 %npts_w to float
  %inpf = call float @llvm.amdgcn.rcp.f32(float %npf)
  %mrg = fmul float %npf, 0x3F50624DE0000000
  %sc3_m = fsub float %sc3_v, %mrg
  %win6_sc = fcmp olt float %sc6_v, %sc3_m
  %win6_pz = fcmp ogt float %pz6_v, 0x3FB99999A0000000
  %pick6 = and i1 %win6_sc, %win6_pz
  %win_in = select i1 %pick6, i32 %in6_v, i32 %in3_v
  %win_inf = uitofp i32 %win_in to float
  %inl_r = fmul float %win_inf, %inpf

  %p_w3 = getelementptr [12 x float], ptr addrspace(3) @s_r3, i32 0, i32 0
  %p_w6 = getelementptr [16 x float], ptr addrspace(3) @s_cur, i32 0, i32 0
  %w_ptr = select i1 %pick6, ptr addrspace(3) %p_w6, ptr addrspace(3) %p_w3

  %wr0 = load float, ptr addrspace(3) %w_ptr, align 4
  %wp1 = getelementptr float, ptr addrspace(3) %w_ptr, i32 1
  %wr1 = load float, ptr addrspace(3) %wp1, align 4
  %wp2 = getelementptr float, ptr addrspace(3) %w_ptr, i32 2
  %wr2 = load float, ptr addrspace(3) %wp2, align 4
  %wp3 = getelementptr float, ptr addrspace(3) %w_ptr, i32 3
  %wr3 = load float, ptr addrspace(3) %wp3, align 4
  %vo0a = insertelement <4 x float> undef, float %wr0, i32 0
  %vo0b = insertelement <4 x float> %vo0a, float %wr1, i32 1
  %vo0c = insertelement <4 x float> %vo0b, float %wr2, i32 2
  %vo0d = insertelement <4 x float> %vo0c, float %wr3, i32 3
  call void @llvm.amdgcn.raw.buffer.store.v4f32(<4 x float> %vo0d, <4 x i32> %vp, i32 0, i32 0, i32 0)

  %wp4 = getelementptr float, ptr addrspace(3) %w_ptr, i32 4
  %wr4 = load float, ptr addrspace(3) %wp4, align 4
  %wp5 = getelementptr float, ptr addrspace(3) %w_ptr, i32 5
  %wr5 = load float, ptr addrspace(3) %wp5, align 4
  %wp6 = getelementptr float, ptr addrspace(3) %w_ptr, i32 6
  %wr6 = load float, ptr addrspace(3) %wp6, align 4
  %wp7 = getelementptr float, ptr addrspace(3) %w_ptr, i32 7
  %wr7 = load float, ptr addrspace(3) %wp7, align 4
  %vo1a = insertelement <4 x float> undef, float %wr4, i32 0
  %vo1b = insertelement <4 x float> %vo1a, float %wr5, i32 1
  %vo1c = insertelement <4 x float> %vo1b, float %wr6, i32 2
  %vo1d = insertelement <4 x float> %vo1c, float %wr7, i32 3
  call void @llvm.amdgcn.raw.buffer.store.v4f32(<4 x float> %vo1d, <4 x i32> %vp, i32 16, i32 0, i32 0)

  %pcf7w = getelementptr [8 x float], ptr addrspace(3) @s_cf, i32 0, i32 7
  %irs_w = load float, ptr addrspace(3) %pcf7w, align 4
  %wp8 = getelementptr float, ptr addrspace(3) %w_ptr, i32 8
  %wr8 = load float, ptr addrspace(3) %wp8, align 4
  %wp9 = getelementptr float, ptr addrspace(3) %w_ptr, i32 9
  %wt0_n = load float, ptr addrspace(3) %wp9, align 4
  %wp10 = getelementptr float, ptr addrspace(3) %w_ptr, i32 10
  %wt1_n = load float, ptr addrspace(3) %wp10, align 4
  %wp11 = getelementptr float, ptr addrspace(3) %w_ptr, i32 11
  %wt2_n = load float, ptr addrspace(3) %wp11, align 4
  ; Unscale t back to raw rho units: t_raw = t_norm * irs
  %wt0 = fmul float %wt0_n, %irs_w
  %wt1 = fmul float %wt1_n, %irs_w
  %wt2 = fmul float %wt2_n, %irs_w
  %vo2a = insertelement <4 x float> undef, float %wr8, i32 0
  %vo2b = insertelement <4 x float> %vo2a, float %wt0, i32 1
  %vo2c = insertelement <4 x float> %vo2b, float %wt1, i32 2
  %vo2d = insertelement <4 x float> %vo2c, float %wt2, i32 3
  call void @llvm.amdgcn.raw.buffer.store.v4f32(<4 x float> %vo2d, <4 x i32> %vp, i32 32, i32 0, i32 0)

  %ok_inl = fcmp oge float %inl_r, 0x3FC1EB8520000000
  %ok_r22 = fcmp ogt float %wr8, 0.75
  %ok_fin = and i1 %ok_inl, %ok_r22
  %ok_u32 = zext i1 %ok_fin to i32
  %ok_fbits = bitcast i32 %ok_u32 to float
  %vo3a = insertelement <4 x float> undef, float %fx, i32 0
  %vo3b = insertelement <4 x float> %vo3a, float %fy, i32 1
  %vo3c = insertelement <4 x float> %vo3b, float %inl_r, i32 2
  %vo3d = insertelement <4 x float> %vo3c, float %ok_fbits, i32 3
  call void @llvm.amdgcn.raw.buffer.store.v4f32(<4 x float> %vo3d, <4 x i32> %vp, i32 48, i32 0, i32 0)
  br label %exit

exit:
  ret void
}

attributes #0 = { "amdgpu-flat-work-group-size"="64,64" "amdgpu-num-vgpr"="24" "denormal-fp-math-f32"="preserve-sign,preserve-sign" }
!0 = !{}
