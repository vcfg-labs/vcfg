; user_sgprs=2
; tgid_y=1
; EGOMO pass 2 (egomo_bm): coarse-to-fine 80x45 static-world block matching + Z32F depth & texture gating.
; Dispatch (80, 45) groups of 64 lanes (1 group = 1 block of 24x24 display px = 6x6 L4 cells).
; Stage 1: 1024-offset coarse search on L16 (120x68, [-240..+256] x [-240..+256] display px; [-248..+264] px after L4)
;          with 34x34 LDS tile preload, zero-mean 3x3 SAD, and non-adjacent second-peak uniqueness ratio.
; Stage 2: 5x5 quarter-cell refinement on L4 (480x270, 6x6 block MAE) + 1D parabolic sub-pixel interpolation.
; Stage 3: 2x2 game depth (T# Z) nearest/range check -> writes ego_samp_t {u, v, rho, w} to V# ego_samp.
; Pure 7-bit ASCII, own code (MIT), 0 fdiv / 0 sqrt / 0 scratch / 0 int-div.
; table (CV_EGO_TAB): +0x40 T# Z, +0x70 {zrev, seq, fx, fy}, +0x80 V# A4_y, +0x90 V# B4_y,
;                     +0xA0 V# A16_y, +0xB0 V# B16_y, +0xC0 V# ego_samp
target triple = "amdgcn--"
declare <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 immarg, i32, i32, <8 x i32>, i32 immarg, i32 immarg)
declare i8 @llvm.amdgcn.raw.buffer.load.i8(<4 x i32>, i32, i32, i32 immarg)
declare void @llvm.amdgcn.raw.buffer.store.v4f32(<4 x float>, <4 x i32>, i32, i32, i32 immarg)
declare void @llvm.amdgcn.s.barrier()
declare float @llvm.fabs.f32(float)
declare float @llvm.maxnum.f32(float, float)
declare float @llvm.minnum.f32(float, float)
declare float @llvm.amdgcn.rcp.f32(float)
declare i32 @llvm.smax.i32(i32, i32)
declare i32 @llvm.smin.i32(i32, i32)
declare i32 @llvm.abs.i32(i32, i1 immarg)

@b16z = internal addrspace(3) global [12 x float] undef, align 16
@a16t = internal addrspace(3) global [1224 x float] undef, align 16
@csad = internal addrspace(3) global [1024 x float] undef, align 16
@r_s  = internal addrspace(3) global [64 x float] undef, align 16
@r_k  = internal addrspace(3) global [64 x i32] undef, align 16
@b4b  = internal addrspace(3) global [48 x float] undef, align 16
@a4z  = internal addrspace(3) global [48 x float] undef, align 16
@fsad = internal addrspace(3) global [40 x float] undef, align 16
@win  = internal addrspace(3) global [4 x i32] undef, align 16
@winf = internal addrspace(3) global [4 x float] undef, align 16

define internal float @ld_u8(<4 x i32> %v, i32 %x, i32 %y, i32 %w, i32 %hm1, i32 %wm1) alwaysinline {
  %xc0 = call i32 @llvm.smax.i32(i32 %x, i32 0)
  %xc = call i32 @llvm.smin.i32(i32 %xc0, i32 %wm1)
  %yc0 = call i32 @llvm.smax.i32(i32 %y, i32 0)
  %yc = call i32 @llvm.smin.i32(i32 %yc0, i32 %hm1)
  %row = mul i32 %yc, %w
  %off = add i32 %row, %xc
  %b = call i8 @llvm.amdgcn.raw.buffer.load.i8(<4 x i32> %v, i32 %off, i32 0, i32 0)
  %u = zext i8 %b to i32
  %f = uitofp i32 %u to float
  %n = fmul float %f, 0x3F70101020000000
  ret float %n
}

define internal float @zld(<8 x i32> %t, i32 %x, i32 %y) alwaysinline {
  %v = call <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 1, i32 %x, i32 %y, <8 x i32> %t, i32 0, i32 0)
  %z = extractelement <4 x float> %v, i32 0
  ret float %z
}

define internal float @para1d(float %l, float %m, float %r) alwaysinline {
  %lpr = fadd float %l, %r
  %m2 = fmul float %m, 2.0
  %den = fsub float %lpr, %m2
  %ok = fcmp ogt float %den, 0x3EE4F8B580000000
  %lmr = fsub float %l, %r
  %num = fmul float %lmr, 0.5
  %inv = call float @llvm.amdgcn.rcp.f32(float %den)
  %raw = fmul float %num, %inv
  %c0 = call float @llvm.maxnum.f32(float %raw, float 0xBFDCCCCCC0000000)
  %c1 = call float @llvm.minnum.f32(float %c0, float 0x3FDCCCCCC0000000)
  %res = select i1 %ok, float %c1, float 0.0
  ret float %res
}

define amdgpu_cs void @main(ptr addrspace(4) inreg %tbl, i32 inreg %gx, i32 inreg %gy, i32 %tid) #0 {
entry:
  %pz = getelementptr i8, ptr addrspace(4) %tbl, i64 64
  %tz = load <8 x i32>, ptr addrspace(4) %pz, align 32, !invariant.load !0
  %pc = getelementptr i8, ptr addrspace(4) %tbl, i64 112
  %cn = load <4 x i32>, ptr addrspace(4) %pc, align 16, !invariant.load !0
  %pa4 = getelementptr i8, ptr addrspace(4) %tbl, i64 128
  %va4 = load <4 x i32>, ptr addrspace(4) %pa4, align 16, !invariant.load !0
  %pb4 = getelementptr i8, ptr addrspace(4) %tbl, i64 144
  %vb4 = load <4 x i32>, ptr addrspace(4) %pb4, align 16, !invariant.load !0
  %pa16 = getelementptr i8, ptr addrspace(4) %tbl, i64 160
  %va16 = load <4 x i32>, ptr addrspace(4) %pa16, align 16, !invariant.load !0
  %pb16 = getelementptr i8, ptr addrspace(4) %tbl, i64 176
  %vb16 = load <4 x i32>, ptr addrspace(4) %pb16, align 16, !invariant.load !0
  %psmp = getelementptr i8, ptr addrspace(4) %tbl, i64 192
  %vsmp = load <4 x i32>, ptr addrspace(4) %psmp, align 16, !invariant.load !0

  %gx6 = mul i32 %gx, 6
  %gy6 = mul i32 %gy, 6
  %gx6c = add i32 %gx6, 3
  %gy6c = add i32 %gy6, 3
  %x16 = lshr i32 %gx6c, 2
  %y16 = lshr i32 %gy6c, 2

  ; Preload 3x3 B16 patch into @b16z (indices 0,1,2, 4,5,6, 8,9,10)
  %in11 = icmp ult i32 %tid, 11
  %c3 = and i32 %tid, 3
  %ok3 = icmp ult i32 %c3, 3
  %ld_b16 = and i1 %in11, %ok3
  br i1 %ld_b16, label %do_b16, label %pre_a16
do_b16:
  %r3 = lshr i32 %tid, 2
  %dx3 = add i32 %c3, -1
  %dy3 = add i32 %r3, -1
  %bx16 = add i32 %x16, %dx3
  %by16 = add i32 %y16, %dy3
  %bv16 = call float @ld_u8(<4 x i32> %vb16, i32 %bx16, i32 %by16, i32 120, i32 67, i32 119)
  %pb16s = getelementptr [12 x float], ptr addrspace(3) @b16z, i32 0, i32 %tid
  store float %bv16, ptr addrspace(3) %pb16s, align 4
  br label %pre_a16

pre_a16:
  ; Coalesced 64-lane preload of 34x34 A16 search tile (ox, oy in [-16..+17]) into @a16t (stride 36)
  br label %a16_loop
a16_loop:
  %li = phi i32 [ 0, %pre_a16 ], [ %lin, %a16_nx ]
  %li64 = shl i32 %li, 6
  %tidx = add i32 %li64, %tid
  %in_tile = icmp ult i32 %tidx, 1156
  br i1 %in_tile, label %do_a16, label %a16_nx
do_a16:
  ; ty = (tidx * 1928) >> 16 is exact tidx / 34 for all tidx in [0..1155] (0 int-div)
  %ymul = mul i32 %tidx, 1928
  %ty16 = lshr i32 %ymul, 16
  %ty34 = mul i32 %ty16, 34
  %tx16 = sub i32 %tidx, %ty34
  %ox16 = add i32 %tx16, -16
  %oy16 = add i32 %ty16, -16
  %ax16p = add i32 %x16, %ox16
  %ay16p = add i32 %y16, %oy16
  %av16p = call float @ld_u8(<4 x i32> %va16, i32 %ax16p, i32 %ay16p, i32 120, i32 67, i32 119)
  %ty36 = mul i32 %ty16, 36
  %toff = add i32 %ty36, %tx16
  %pa16t = getelementptr [1224 x float], ptr addrspace(3) @a16t, i32 0, i32 %toff
  store float %av16p, ptr addrspace(3) %pa16t, align 4
  br label %a16_nx
a16_nx:
  %lin = add i32 %li, 1
  %lmore = icmp ult i32 %lin, 19
  br i1 %lmore, label %a16_loop, label %sync_b16

sync_b16:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  %is0 = icmp eq i32 %tid, 0
  br i1 %is0, label %zm_b16, label %sync_zm
zm_b16:
  br label %zmloop
zmloop:
  %zi = phi i32 [ 0, %zm_b16 ], [ %zin, %zmloop ]
  %zsum = phi float [ 0.0, %zm_b16 ], [ %zsumn, %zmloop ]
  %zc3 = and i32 %zi, 3
  %zok3 = icmp ult i32 %zc3, 3
  %pzb = getelementptr [12 x float], ptr addrspace(3) @b16z, i32 0, i32 %zi
  %zbv = load float, ptr addrspace(3) %pzb, align 4
  %zbs = select i1 %zok3, float %zbv, float 0.0
  %zsumn = fadd float %zsum, %zbs
  %zin = add i32 %zi, 1
  %zmore = icmp ult i32 %zin, 11
  br i1 %zmore, label %zmloop, label %zmsub_init
zmsub_init:
  %bmean = fmul float %zsumn, 0x3FBC71C720000000
  br label %zmsloop
zmsloop:
  %si = phi i32 [ 0, %zmsub_init ], [ %sin, %zmsloop ]
  %sc3 = and i32 %si, 3
  %sok3 = icmp ult i32 %sc3, 3
  %psb = getelementptr [12 x float], ptr addrspace(3) @b16z, i32 0, i32 %si
  %sbv = load float, ptr addrspace(3) %psb, align 4
  %sbzm = fsub float %sbv, %bmean
  %sbs = select i1 %sok3, float %sbzm, float 0.0
  store float %sbs, ptr addrspace(3) %psb, align 4
  %sin = add i32 %si, 1
  %smore = icmp ult i32 %sin, 11
  br i1 %smore, label %zmsloop, label %sync_zm

sync_zm:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  ; 16 passes x 64 lanes = 1024 coarse candidates: dx in [-15..16], dy in [-15..16] ([-240..+256] px in X & Y)
  br label %cpass
cpass:
  %ps = phi i32 [ 0, %sync_zm ], [ %psn, %cpass_end ]
  %lbs = phi float [ 1000.0, %sync_zm ], [ %lbsn, %cpass_end ]
  %lbk = phi i32 [ 495, %sync_zm ], [ %lbkn, %cpass_end ]
  %ps64 = shl i32 %ps, 6
  %k = add i32 %ps64, %tid
  %kx = and i32 %k, 31
  %ky = lshr i32 %k, 5
  %dx = add i32 %kx, -15
  %dy = add i32 %ky, -15
  %tbase0 = mul i32 %ky, 36
  %tbase = add i32 %tbase0, %kx
  br label %amean_loop
amean_loop:
  %ai = phi i32 [ 0, %cpass ], [ %ain, %amean_loop ]
  %asum = phi float [ 0.0, %cpass ], [ %asumn, %amean_loop ]
  %ac3 = and i32 %ai, 3
  %ar3 = lshr i32 %ai, 2
  %aok = icmp ult i32 %ac3, 3
  %ar36 = mul i32 %ar3, 36
  %aoff0 = add i32 %tbase, %ar36
  %aoff = add i32 %aoff0, %ac3
  %pat1 = getelementptr [1224 x float], ptr addrspace(3) @a16t, i32 0, i32 %aoff
  %av = load float, ptr addrspace(3) %pat1, align 4
  %avs = select i1 %aok, float %av, float 0.0
  %asumn = fadd float %asum, %avs
  %ain = add i32 %ai, 1
  %amore = icmp ult i32 %ain, 11
  br i1 %amore, label %amean_loop, label %asad_init
asad_init:
  %amean = fmul float %asumn, 0x3FBC71C720000000
  br label %asad_loop
asad_loop:
  %bi = phi i32 [ 0, %asad_init ], [ %bin, %asad_loop ]
  %cs = phi float [ 0.0, %asad_init ], [ %csn, %asad_loop ]
  %bc3 = and i32 %bi, 3
  %br3 = lshr i32 %bi, 2
  %bok = icmp ult i32 %bc3, 3
  %br36 = mul i32 %br3, 36
  %boff0 = add i32 %tbase, %br36
  %boff1 = add i32 %boff0, %bc3
  %pat2 = getelementptr [1224 x float], ptr addrspace(3) @a16t, i32 0, i32 %boff1
  %av2 = load float, ptr addrspace(3) %pat2, align 4
  %azm = fsub float %av2, %amean
  %pbz = getelementptr [12 x float], ptr addrspace(3) @b16z, i32 0, i32 %bi
  %bzm = load float, ptr addrspace(3) %pbz, align 4
  %df16 = fsub float %azm, %bzm
  %adf16 = call float @llvm.fabs.f32(float %df16)
  %adfs = select i1 %bok, float %adf16, float 0.0
  %csn = fadd float %cs, %adfs
  %bin = add i32 %bi, 1
  %bmore = icmp ult i32 %bin, 11
  br i1 %bmore, label %asad_loop, label %cpass_end
cpass_end:
  %cs_n = fmul float %csn, 0x3FBC71C720000000
  %adxi = call i32 @llvm.abs.i32(i32 %dx, i1 false)
  %adyi = call i32 @llvm.abs.i32(i32 %dy, i1 false)
  %md = add i32 %adxi, %adyi
  %mdf = uitofp i32 %md to float
  %pen = fmul float %mdf, 0x3F50624DE0000000
  %pen2 = fmul float %pen, 0.25
  %ctot = fadd float %cs_n, %pen2
  %pcs = getelementptr [1024 x float], ptr addrspace(3) @csad, i32 0, i32 %k
  store float %cs_n, ptr addrspace(3) %pcs, align 4
  %cwin = fcmp olt float %ctot, %lbs
  %lbsn = select i1 %cwin, float %ctot, float %lbs
  %lbkn = select i1 %cwin, i32 %k, i32 %lbk
  %psn = add i32 %ps, 1
  %pmore = icmp ult i32 %psn, 16
  br i1 %pmore, label %cpass, label %creduce

creduce:
  %prs = getelementptr [64 x float], ptr addrspace(3) @r_s, i32 0, i32 %tid
  %prk = getelementptr [64 x i32], ptr addrspace(3) @r_k, i32 0, i32 %tid
  store float %lbsn, ptr addrspace(3) %prs, align 4
  store i32 %lbkn, ptr addrspace(3) %prk, align 4
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  br i1 %is0, label %pick_c1, label %sync_c1
pick_c1:
  br label %r1loop
r1loop:
  %ri = phi i32 [ 0, %pick_c1 ], [ %rin, %r1loop ]
  %bs1 = phi float [ 1000.0, %pick_c1 ], [ %bs1n, %r1loop ]
  %bk1 = phi i32 [ 495, %pick_c1 ], [ %bk1n, %r1loop ]
  %prsi = getelementptr [64 x float], ptr addrspace(3) @r_s, i32 0, i32 %ri
  %prki = getelementptr [64 x i32], ptr addrspace(3) @r_k, i32 0, i32 %ri
  %rv = load float, ptr addrspace(3) %prsi, align 4
  %rk = load i32, ptr addrspace(3) %prki, align 4
  %rw = fcmp olt float %rv, %bs1
  %bs1n = select i1 %rw, float %rv, float %bs1
  %bk1n = select i1 %rw, i32 %rk, i32 %bk1
  %rin = add i32 %ri, 1
  %rmore = icmp ult i32 %rin, 64
  br i1 %rmore, label %r1loop, label %st_c1
st_c1:
  %pw0 = getelementptr [4 x i32], ptr addrspace(3) @win, i32 0, i32 0
  store i32 %bk1n, ptr addrspace(3) %pw0, align 4
  %pcs1 = getelementptr [1024 x float], ptr addrspace(3) @csad, i32 0, i32 %bk1n
  %raw_s1 = load float, ptr addrspace(3) %pcs1, align 4
  %pwf0 = getelementptr [4 x float], ptr addrspace(3) @winf, i32 0, i32 0
  store float %raw_s1, ptr addrspace(3) %pwf0, align 4
  br label %sync_c1

sync_c1:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  ; Second non-adjacent coarse peak s2
  %pw0r = getelementptr [4 x i32], ptr addrspace(3) @win, i32 0, i32 0
  %k1 = load i32, ptr addrspace(3) %pw0r, align 4
  %k1x = and i32 %k1, 31
  %k1y = lshr i32 %k1, 5
  br label %s2loop
s2loop:
  %q = phi i32 [ 0, %sync_c1 ], [ %qn, %s2loop ]
  %ls2 = phi float [ 1000.0, %sync_c1 ], [ %ls2n, %s2loop ]
  %q64 = shl i32 %q, 6
  %qk = add i32 %q64, %tid
  %qkx = and i32 %qk, 31
  %qky = lshr i32 %qk, 5
  %ddx = sub i32 %qkx, %k1x
  %ddy = sub i32 %qky, %k1y
  %addx = call i32 @llvm.abs.i32(i32 %ddx, i1 false)
  %addy = call i32 @llvm.abs.i32(i32 %ddy, i1 false)
  %farx = icmp ugt i32 %addx, 1
  %fary = icmp ugt i32 %addy, 1
  %far = or i1 %farx, %fary
  %pqcs = getelementptr [1024 x float], ptr addrspace(3) @csad, i32 0, i32 %qk
  %qs = load float, ptr addrspace(3) %pqcs, align 4
  %qsel = select i1 %far, float %qs, float 1000.0
  %ls2n = call float @llvm.minnum.f32(float %ls2, float %qsel)
  %qn = add i32 %q, 1
  %qmore = icmp ult i32 %qn, 16
  br i1 %qmore, label %s2loop, label %s2red

s2red:
  store float %ls2n, ptr addrspace(3) %prs, align 4
  ; Also preload 6x6 B4 and zero-shift A4 block (tid < 48, tid & 7 < 6)
  %in48 = icmp ult i32 %tid, 48
  %rx8 = and i32 %tid, 7
  %ry6 = lshr i32 %tid, 3
  %ok6 = icmp ult i32 %rx8, 6
  %ld6 = and i1 %in48, %ok6
  br i1 %ld6, label %do_ld6, label %sync_ld6
do_ld6:
  %px4 = add i32 %gx6, %rx8
  %py4 = add i32 %gy6, %ry6
  %bv4 = call float @ld_u8(<4 x i32> %vb4, i32 %px4, i32 %py4, i32 480, i32 269, i32 479)
  %av4z = call float @ld_u8(<4 x i32> %va4, i32 %px4, i32 %py4, i32 480, i32 269, i32 479)
  %pb4s = getelementptr [48 x float], ptr addrspace(3) @b4b, i32 0, i32 %tid
  %pa4s = getelementptr [48 x float], ptr addrspace(3) @a4z, i32 0, i32 %tid
  store float %bv4, ptr addrspace(3) %pb4s, align 4
  store float %av4z, ptr addrspace(3) %pa4s, align 4
  br label %sync_ld6

sync_ld6:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  ; Fine 5x5 quarter-cell refinement around (vx0, vy0)
  %dx1 = add i32 %k1x, -15
  %dy1 = add i32 %k1y, -15
  %vx0 = shl i32 %dx1, 2
  %vy0 = shl i32 %dy1, 2
  %in40 = icmp ult i32 %tid, 40
  %ok5x = icmp ult i32 %rx8, 5
  %do5 = and i1 %in40, %ok5x
  br i1 %do5, label %fine_eval, label %sync_fine

fine_eval:
  %fx5 = add i32 %rx8, -2
  %fy5 = add i32 %ry6, -2
  %vx = add i32 %vx0, %fx5
  %vy = add i32 %vy0, %fy5
  br label %floop
floop:
  %fi = phi i32 [ 0, %fine_eval ], [ %fin, %floop ]
  %fsum = phi float [ 0.0, %fine_eval ], [ %fsumn, %floop ]
  %fc8 = and i32 %fi, 7
  %fr6 = lshr i32 %fi, 3
  %fok = icmp ult i32 %fc8, 6
  %ax0 = add i32 %gx6, %fc8
  %ay0 = add i32 %gy6, %fr6
  %axf = add i32 %ax0, %vx
  %ayf = add i32 %ay0, %vy
  %afv = call float @ld_u8(<4 x i32> %va4, i32 %axf, i32 %ayf, i32 480, i32 269, i32 479)
  %pbf = getelementptr [48 x float], ptr addrspace(3) @b4b, i32 0, i32 %fi
  %bfv = load float, ptr addrspace(3) %pbf, align 4
  %fdf = fsub float %afv, %bfv
  %afdf = call float @llvm.fabs.f32(float %fdf)
  %afds = select i1 %fok, float %afdf, float 0.0
  %fsumn = fadd float %fsum, %afds
  %fin = add i32 %fi, 1
  %fmore = icmp ult i32 %fin, 46
  br i1 %fmore, label %floop, label %fine_st
fine_st:
  %fmae = fmul float %fsumn, 0x3F9C71C720000000
  %pfs = getelementptr [40 x float], ptr addrspace(3) @fsad, i32 0, i32 %tid
  store float %fmae, ptr addrspace(3) %pfs, align 4
  br label %sync_fine

sync_fine:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  br i1 %is0, label %finish, label %exit

finish:
  ; Reduce s2 across 64 lanes
  br label %s2rloop
s2rloop:
  %mi = phi i32 [ 0, %finish ], [ %min_n, %s2rloop ]
  %s2m = phi float [ 1000.0, %finish ], [ %s2mn, %s2rloop ]
  %pm = getelementptr [64 x float], ptr addrspace(3) @r_s, i32 0, i32 %mi
  %mv = load float, ptr addrspace(3) %pm, align 4
  %s2mn = call float @llvm.minnum.f32(float %s2m, float %mv)
  %min_n = add i32 %mi, 1
  %mmore = icmp ult i32 %min_n, 64
  br i1 %mmore, label %s2rloop, label %calc_peak

calc_peak:
  %pwf0r = getelementptr [4 x float], ptr addrspace(3) @winf, i32 0, i32 0
  %s1 = load float, ptr addrspace(3) %pwf0r, align 4
  %s1d = fadd float %s1, 0x3F50624DE0000000
  %is1 = call float @llvm.amdgcn.rcp.f32(float %s1d)
  %peak = fmul float %s2mn, %is1

  ; Compute block texture & zero-motion diff on 6x6 L4
  br label %txloop
txloop:
  %ti = phi i32 [ 0, %calc_peak ], [ %tin, %txloop ]
  %tsum = phi float [ 0.0, %calc_peak ], [ %tsumn, %txloop ]
  %zdsum = phi float [ 0.0, %calc_peak ], [ %zdsumn, %txloop ]
  %tc = and i32 %ti, 7
  %tr = lshr i32 %ti, 3
  %tok = icmp ult i32 %tc, 6
  %pbt0 = getelementptr [48 x float], ptr addrspace(3) @b4b, i32 0, i32 %ti
  %pat0 = getelementptr [48 x float], ptr addrspace(3) @a4z, i32 0, i32 %ti
  %b0 = load float, ptr addrspace(3) %pbt0, align 4
  %a0 = load float, ptr addrspace(3) %pat0, align 4
  %zdf = fsub float %a0, %b0
  %azdf = call float @llvm.fabs.f32(float %zdf)
  %azds = select i1 %tok, float %azdf, float 0.0
  %zdsumn = fadd float %zdsum, %azds
  %tc1 = call i32 @llvm.smin.i32(i32 %tc, i32 4)
  %tc_nx = add i32 %tc1, 1
  %tr8 = shl i32 %tr, 3
  %inx_i = add i32 %tr8, %tc_nx
  %tr1 = call i32 @llvm.smin.i32(i32 %tr, i32 4)
  %tr_ny = add i32 %tr1, 1
  %trny8 = shl i32 %tr_ny, 3
  %iny_i = add i32 %trny8, %tc
  %pbx = getelementptr [48 x float], ptr addrspace(3) @b4b, i32 0, i32 %inx_i
  %pby = getelementptr [48 x float], ptr addrspace(3) @b4b, i32 0, i32 %iny_i
  %bxv = load float, ptr addrspace(3) %pbx, align 4
  %byv = load float, ptr addrspace(3) %pby, align 4
  %gx_f = fsub float %bxv, %b0
  %gy_f = fsub float %byv, %b0
  %agx = call float @llvm.fabs.f32(float %gx_f)
  %agy = call float @llvm.fabs.f32(float %gy_f)
  %gxy = fadd float %agx, %agy
  %gxys = select i1 %tok, float %gxy, float 0.0
  %tsumn = fadd float %tsum, %gxys
  %tin = add i32 %ti, 1
  %tmore = icmp ult i32 %tin, 46
  br i1 %tmore, label %txloop, label %pick_fine

pick_fine:
  %tex = fmul float %tsumn, 0x3F9C71C720000000
  %zdiff = fmul float %zdsumn, 0x3F9C71C720000000
  br label %pfloop
pfloop:
  %pi = phi i32 [ 0, %pick_fine ], [ %pin, %pfloop ]
  %fbs = phi float [ 1000.0, %pick_fine ], [ %fbsn, %pfloop ]
  %fbk = phi i32 [ 18, %pick_fine ], [ %fbkn, %pfloop ]
  %px5 = and i32 %pi, 7
  %pok5 = icmp ult i32 %px5, 5
  %pfsi = getelementptr [40 x float], ptr addrspace(3) @fsad, i32 0, i32 %pi
  %fsv = load float, ptr addrspace(3) %pfsi, align 4
  %fssel = select i1 %pok5, float %fsv, float 1000.0
  %fw = fcmp olt float %fssel, %fbs
  %fbsn = select i1 %fw, float %fssel, float %fbs
  %fbkn = select i1 %fw, i32 %pi, i32 %fbk
  %pin = add i32 %pi, 1
  %pfmore = icmp ult i32 %pin, 37
  br i1 %pfmore, label %pfloop, label %subpx

subpx:
  %fxi = and i32 %fbk, 7
  %fyi = lshr i32 %fbk, 3
  %inx_in1 = icmp ugt i32 %fxi, 0
  %inx_in2 = icmp ult i32 %fxi, 4
  %inx_p = and i1 %inx_in1, %inx_in2
  %iny_in1 = icmp ugt i32 %fyi, 0
  %iny_in2 = icmp ult i32 %fyi, 4
  %iny_p = and i1 %iny_in1, %iny_in2
  %xl_i = select i1 %inx_p, i32 -1, i32 0
  %xr_i = select i1 %inx_p, i32 1, i32 0
  %yl_i = select i1 %iny_p, i32 -8, i32 0
  %yr_i = select i1 %iny_p, i32 8, i32 0
  %k_xl = add i32 %fbk, %xl_i
  %k_xr = add i32 %fbk, %xr_i
  %k_yl = add i32 %fbk, %yl_i
  %k_yr = add i32 %fbk, %yr_i
  %pxl = getelementptr [40 x float], ptr addrspace(3) @fsad, i32 0, i32 %k_xl
  %pxr = getelementptr [40 x float], ptr addrspace(3) @fsad, i32 0, i32 %k_xr
  %pyl = getelementptr [40 x float], ptr addrspace(3) @fsad, i32 0, i32 %k_yl
  %pyr = getelementptr [40 x float], ptr addrspace(3) @fsad, i32 0, i32 %k_yr
  %sxl = load float, ptr addrspace(3) %pxl, align 4
  %sxr = load float, ptr addrspace(3) %pxr, align 4
  %syl = load float, ptr addrspace(3) %pyl, align 4
  %syr = load float, ptr addrspace(3) %pyr, align 4
  %subx0 = call float @para1d(float %sxl, float %fbsn, float %sxr)
  %suby0 = call float @para1d(float %syl, float %fbsn, float %syr)
  %subx = select i1 %inx_p, float %subx0, float 0.0
  %suby = select i1 %iny_p, float %suby0, float 0.0

  %dfx = add i32 %fxi, -2
  %dfy = add i32 %fyi, -2
  %vxf_i = add i32 %vx0, %dfx
  %vyf_i = add i32 %vy0, %dfy
  %vxf_f = sitofp i32 %vxf_i to float
  %vyf_f = sitofp i32 %vyf_i to float
  %ux4 = fadd float %vxf_f, %subx
  %uy4 = fadd float %vyf_f, %suby
  %u_px = fmul float %ux4, 4.0
  %v_px = fmul float %uy4, 4.0

  ; Border check on 480x270
  %ax_min = add i32 %gx6, %vxf_i
  %ax_max = add i32 %ax_min, 5
  %ay_min = add i32 %gy6, %vyf_i
  %ay_max = add i32 %ay_min, 5
  %b_ok0 = icmp sge i32 %ax_min, 1
  %b_ok1 = icmp sle i32 %ax_max, 478
  %b_ok2 = icmp sge i32 %ay_min, 1
  %b_ok3 = icmp sle i32 %ay_max, 268
  %b_ok01 = and i1 %b_ok0, %b_ok1
  %b_ok23 = and i1 %b_ok2, %b_ok3
  %b_ok = and i1 %b_ok01, %b_ok23

  ; 2x2 depth check inside 24x24 display block
  %zr = extractelement <4 x i32> %cn, i32 0
  %rev = icmp ne i32 %zr, 0
  %px24 = mul i32 %gx, 24
  %py24 = mul i32 %gy, 24
  %zx0 = add i32 %px24, 6
  %zx1 = add i32 %px24, 18
  %zy0 = add i32 %py24, 6
  %zy1 = add i32 %py24, 18
  %z00 = call float @zld(<8 x i32> %tz, i32 %zx0, i32 %zy0)
  %z10 = call float @zld(<8 x i32> %tz, i32 %zx1, i32 %zy0)
  %z01 = call float @zld(<8 x i32> %tz, i32 %zx0, i32 %zy1)
  %z11 = call float @zld(<8 x i32> %tz, i32 %zx1, i32 %zy1)
  %zmx0 = call float @llvm.maxnum.f32(float %z00, float %z10)
  %zmx1 = call float @llvm.maxnum.f32(float %z01, float %z11)
  %zmx = call float @llvm.maxnum.f32(float %zmx0, float %zmx1)
  %zmn0 = call float @llvm.minnum.f32(float %z00, float %z10)
  %zmn1 = call float @llvm.minnum.f32(float %z01, float %z11)
  %zmn = call float @llvm.minnum.f32(float %zmn0, float %zmn1)
  %zf0 = fcmp oge float %zmn, 0.0
  %zf1 = fcmp ole float %zmx, 1.0
  %zfin = and i1 %zf0, %zf1
  %omz0 = fsub float 1.0, %zmn
  %omz = call float @llvm.maxnum.f32(float %omz0, float 0.0)
  %rho = select i1 %rev, float %zmx, float %omz
  %rhoc = call float @llvm.maxnum.f32(float %rho, float 0x3EE4F8B580000000)
  %zspan = fsub float %zmx, %zmn
  %zlim = fmul float %rhoc, 0x3FC3333340000000
  %z_flat = fcmp ole float %zspan, %zlim

  %tok_v = fcmp ogt float %tex, 0x3F889374C0000000
  %pok_v = fcmp ogt float %peak, 0x3FF1EB8520000000
  %sok_v = fcmp olt float %fbsn, 0x3FC70A3D80000000
  %v01 = and i1 %b_ok, %zfin
  %v23 = and i1 %z_flat, %tok_v
  %v45 = and i1 %pok_v, %sok_v
  %v0123 = and i1 %v01, %v23
  %valid = and i1 %v0123, %v45
  %w_pos = fadd float 1.0, %zdiff
  %w_out = select i1 %valid, float %w_pos, float 0.0

  %out0 = insertelement <4 x float> undef, float %u_px, i32 0
  %out1 = insertelement <4 x float> %out0, float %v_px, i32 1
  %out2 = insertelement <4 x float> %out1, float %rho, i32 2
  %out3 = insertelement <4 x float> %out2, float %w_out, i32 3
  %bidx = mul i32 %gy, 80
  %bidx2 = add i32 %bidx, %gx
  %boff = shl i32 %bidx2, 4
  call void @llvm.amdgcn.raw.buffer.store.v4f32(<4 x float> %out3, <4 x i32> %vsmp, i32 %boff, i32 0, i32 0)
  br label %exit

exit:
  ret void
}

attributes #0 = { "amdgpu-flat-work-group-size"="64,64" "denormal-fp-math-f32"="preserve-sign,preserve-sign" }
!0 = !{}
