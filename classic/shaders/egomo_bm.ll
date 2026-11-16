; user_sgprs=2
; tgid_y=1
; EGOMO pass 2 (egomo_bm): hierarchical 3-level (L32 -> L16 -> L4) tiled luma-SAD matcher for 80x45 (24x24 px) blocks.
; Dispatch (40, 23) = 920 groups of 64 lanes. Each group covers a 2x2 quad of 24x24 px blocks (48x48 display px):
;   1) Coarse L32 (60x34, 1 px = 32 display px): 5x5 zero-mean SAD over [-8..+7]^2 = 256 offsets (+-256 px) in 4 passes
;      of 64 lanes, extracting Peak 1 via a parallel 6-step butterfly reduction (0 serial loops).
;   2) Mid L16 (120x68, 1 px = 16 display px): 4 sub-blocks x 16 lanes in parallel evaluate 4x4 = 16 candidates per block
;      around 2*Peak1 using 3x3 zero-mean SAD + coarse non-adjacent uniqueness.
;   3) Fine L4 (480x270, 1 px = 4 display px): coalesced LDS preload of 12x12 B4, 12x12 A4_zero, and four 10x10 A4
;      search tiles; 4 sub-blocks x 16 lanes evaluate 5x5 = 25 offsets purely in LDS (0 global byte loads in SAD loop)
;      + parabolic subpixel + 2x2 Z flatness check. Emits w > 1.0 for static pose+flow blocks, w = -1.0 for valid
;      foreground optical-flow-only blocks (used by Stage A per-cell pose|flow in egomo_ref), or w = 0.0.
; Pure 7-bit ASCII, own code (MIT), 0 fdiv / 0 sqrt / 0 scratch, <= 24 VGPRs.
; table (CV_EGO_TAB): +0x40 T# Z, +0x70 {zrev, seq, fx, fy}, +0x80 V# A4_y, +0x90 V# B4_y,
;                     +0xA0 V# A16_y (+L32@0x2000), +0xB0 V# B16_y (+L32@0x2000), +0xC0 V# ego_samp
target triple = "amdgcn--"
declare <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 immarg, i32, i32, <8 x i32>, i32 immarg, i32 immarg)
declare i8 @llvm.amdgcn.raw.buffer.load.i8(<4 x i32>, i32, i32, i32 immarg)
declare i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32>, i32, i32, i32 immarg)
declare void @llvm.amdgcn.raw.buffer.store.v4f32(<4 x float>, <4 x i32>, i32, i32, i32 immarg)
declare float @llvm.amdgcn.rcp.f32(float)
declare void @llvm.amdgcn.s.barrier()
declare float @llvm.fabs.f32(float)
declare float @llvm.maxnum.f32(float, float)
declare float @llvm.minnum.f32(float, float)
declare i32 @llvm.smax.i32(i32, i32)
declare i32 @llvm.smin.i32(i32, i32)
declare i32 @llvm.abs.i32(i32, i1 immarg)

@s_a32 = internal addrspace(3) global [440 x float] undef, align 16
@s_b32 = internal addrspace(3) global [32 x float] undef, align 16
@s_c256 = internal addrspace(3) global [256 x float] undef, align 16
@s_rval = internal addrspace(3) global [64 x float] undef, align 16
@s_ridx = internal addrspace(3) global [64 x i32] undef, align 16
@s_pk32 = internal addrspace(3) global [8 x i32] undef, align 16
@s_b4 = internal addrspace(3) global [192 x float] undef, align 16
@s_a4z = internal addrspace(3) global [192 x float] undef, align 16
@s_a4t = internal addrspace(3) global [576 x float] undef, align 16
@s_fsad = internal addrspace(3) global [128 x float] undef, align 16
@s_sbmeta = internal addrspace(3) global [16 x float] undef, align 16

define internal float @ld_l32(<4 x i32> %v16, i1 %has32, i32 %x, i32 %y) alwaysinline {
entry:
  %xc0 = call i32 @llvm.smax.i32(i32 %x, i32 0)
  %xc = call i32 @llvm.smin.i32(i32 %xc0, i32 59)
  %yc0 = call i32 @llvm.smax.i32(i32 %y, i32 0)
  %yc = call i32 @llvm.smin.i32(i32 %yc0, i32 33)
  br i1 %has32, label %fast32, label %fb16
fast32:
  %row32 = mul i32 %yc, 60
  %idx32 = add i32 %row32, %xc
  %pair = lshr i32 %idx32, 1
  %off = shl i32 %pair, 2
  %off8 = add i32 %off, 8192
  %w32 = call i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32> %v16, i32 %off8, i32 0, i32 0)
  %odd = and i32 %idx32, 1
  %bsh = shl i32 %odd, 4
  %u16 = lshr i32 %w32, %bsh
  %u16m = and i32 %u16, 65535
  %f32 = uitofp i32 %u16m to float
  %n32 = fmul float %f32, 0x3F50101020000000
  ret float %n32
fb16:
  %x2 = shl i32 %xc, 1
  %y2 = shl i32 %yc, 1
  %r0 = mul i32 %y2, 120
  %o0 = add i32 %r0, %x2
  %o1 = add i32 %o0, 120
  %al0 = and i32 %o0, -4
  %sh0 = shl i32 %x2, 3
  %sh0m = and i32 %sh0, 16
  %w0 = call i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32> %v16, i32 %al0, i32 0, i32 0)
  %al1 = and i32 %o1, -4
  %w1 = call i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32> %v16, i32 %al1, i32 0, i32 0)
  %p0 = lshr i32 %w0, %sh0m
  %p1 = lshr i32 %w1, %sh0m
  %b00 = and i32 %p0, 255
  %p0s = lshr i32 %p0, 8
  %b10 = and i32 %p0s, 255
  %b01 = and i32 %p1, 255
  %p1s = lshr i32 %p1, 8
  %b11 = and i32 %p1s, 255
  %s0 = add i32 %b00, %b10
  %s1 = add i32 %b01, %b11
  %sm = add i32 %s0, %s1
  %fsm = uitofp i32 %sm to float
  %nsm = fmul float %fsm, 0x3F50101020000000
  ret float %nsm
}

define internal float @ld_l16_f(<4 x i32> %v16, i32 %x, i32 %y) alwaysinline {
  %xc0 = call i32 @llvm.smax.i32(i32 %x, i32 0)
  %xc = call i32 @llvm.smin.i32(i32 %xc0, i32 119)
  %yc0 = call i32 @llvm.smax.i32(i32 %y, i32 0)
  %yc = call i32 @llvm.smin.i32(i32 %yc0, i32 67)
  %row = mul i32 %yc, 120
  %off = add i32 %row, %xc
  %b = call i8 @llvm.amdgcn.raw.buffer.load.i8(<4 x i32> %v16, i32 %off, i32 0, i32 0)
  %u = zext i8 %b to i32
  %f = uitofp i32 %u to float
  %n = fmul float %f, 0x3F70101020000000
  ret float %n
}

define internal float @ld_l4_f(<4 x i32> %v4, i32 %x, i32 %y) alwaysinline {
  %xc0 = call i32 @llvm.smax.i32(i32 %x, i32 0)
  %xc = call i32 @llvm.smin.i32(i32 %xc0, i32 479)
  %yc0 = call i32 @llvm.smax.i32(i32 %y, i32 0)
  %yc = call i32 @llvm.smin.i32(i32 %yc0, i32 269)
  %row = mul i32 %yc, 480
  %off = add i32 %row, %xc
  %b = call i8 @llvm.amdgcn.raw.buffer.load.i8(<4 x i32> %v4, i32 %off, i32 0, i32 0)
  %u = zext i8 %b to i32
  %f = uitofp i32 %u to float
  %n = fmul float %f, 0x3F70101020000000
  ret float %n
}

define internal float @zld(<8 x i32> %tz, i32 %px, i32 %py) alwaysinline {
  %xc = call i32 @llvm.smin.i32(i32 %px, i32 1919)
  %yc = call i32 @llvm.smin.i32(i32 %py, i32 1079)
  %v = call <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 1, i32 %xc, i32 %yc, <8 x i32> %tz, i32 0, i32 0)
  %z = extractelement <4 x float> %v, i32 0
  ret float %z
}

define internal float @para1d(float %sm, float %s0, float %sp) alwaysinline {
  %t0 = fadd float %sm, %sp
  %s02 = fmul float %s0, 2.0
  %den = fsub float %t0, %s02
  %ok = fcmp ogt float %den, 0x3F1A36E2E0000000
  %num = fsub float %sm, %sp
  %hnum = fmul float %num, 0.5
  %inv = call float @llvm.amdgcn.rcp.f32(float %den)
  %d0 = fmul float %hnum, %inv
  %d1 = call float @llvm.maxnum.f32(float %d0, float -0.5)
  %d2 = call float @llvm.minnum.f32(float %d1, float 0.5)
  %res = select i1 %ok, float %d2, float 0.0
  ret float %res
}

define internal float @eval32_patch(i32 %ox, i32 %oy) alwaysinline {
  %r0 = mul i32 %oy, 21
  %i00 = add i32 %r0, %ox
  br label %m_loop
m_loop:
  %mi = phi i32 [ 0, %0 ], [ %min_n, %m_loop ]
  %msum = phi float [ 0.0, %0 ], [ %msumn, %m_loop ]
  %mmul = mul i32 %mi, 13108
  %mr5 = lshr i32 %mmul, 16
  %mr5_5 = mul i32 %mr5, 5
  %mc5 = sub i32 %mi, %mr5_5
  %mr21 = mul i32 %mr5, 21
  %moff0 = add i32 %i00, %mr21
  %moff = add i32 %moff0, %mc5
  %pm = getelementptr [440 x float], ptr addrspace(3) @s_a32, i32 0, i32 %moff
  %mv = load float, ptr addrspace(3) %pm, align 4
  %msumn = fadd float %msum, %mv
  %min_n = add i32 %mi, 1
  %mmore = icmp ult i32 %min_n, 25
  br i1 %mmore, label %m_loop, label %s_init
s_init:
  %amn = fmul float %msumn, 0x3FA47AE140000000
  br label %s_loop
s_loop:
  %si = phi i32 [ 0, %s_init ], [ %sin_n, %s_loop ]
  %ssum = phi float [ 0.0, %s_init ], [ %ssumn, %s_loop ]
  %smul = mul i32 %si, 13108
  %sr5 = lshr i32 %smul, 16
  %sr5_5 = mul i32 %sr5, 5
  %sc5 = sub i32 %si, %sr5_5
  %sr21 = mul i32 %sr5, 21
  %soff0 = add i32 %i00, %sr21
  %soff = add i32 %soff0, %sc5
  %ps = getelementptr [440 x float], ptr addrspace(3) @s_a32, i32 0, i32 %soff
  %av = load float, ptr addrspace(3) %ps, align 4
  %pb = getelementptr [32 x float], ptr addrspace(3) @s_b32, i32 0, i32 %si
  %bv = load float, ptr addrspace(3) %pb, align 4
  %d0 = fsub float %av, %amn
  %e0 = fsub float %d0, %bv
  %f0 = call float @llvm.fabs.f32(float %e0)
  %ssumn = fadd float %ssum, %f0
  %sin_n = add i32 %si, 1
  %smore = icmp ult i32 %sin_n, 25
  br i1 %smore, label %s_loop, label %s_done
s_done:
  %nrm = fmul float %ssumn, 0x3FA47AE140000000
  ret float %nrm
}

define internal float @eval16_patch(<4 x i32> %va16, i32 %ax16, i32 %ay16, i32 %sb12_b16, i32 %tid) alwaysinline {
entry:
  br label %a16_mloop
a16_mloop:
  %mi16 = phi i32 [ 0, %entry ], [ %mi16n, %a16_mloop ]
  %asum16 = phi float [ 0.0, %entry ], [ %asum16n, %a16_mloop ]
  %bsum16 = phi float [ 0.0, %entry ], [ %bsum16n, %a16_mloop ]
  %m16_mul = mul i32 %mi16, 21846
  %m16_r = lshr i32 %m16_mul, 16
  %m16_3r = mul i32 %m16_r, 3
  %m16_c = sub i32 %mi16, %m16_3r
  %m16_dx = add i32 %m16_c, -1
  %m16_dy = add i32 %m16_r, -1
  %m16_qx = add i32 %ax16, %m16_dx
  %m16_qy = add i32 %ay16, %m16_dy
  %va16_m = call float @ld_l16_f(<4 x i32> %va16, i32 %m16_qx, i32 %m16_qy)
  %a16_lds = shl i32 %mi16, 6
  %a16_li = add i32 %a16_lds, %tid
  %pa16_st = getelementptr [576 x float], ptr addrspace(3) @s_a4t, i32 0, i32 %a16_li
  store float %va16_m, ptr addrspace(3) %pa16_st, align 4
  %b16_mi = add i32 %sb12_b16, %mi16
  %pb16_m = getelementptr [192 x float], ptr addrspace(3) @s_b4, i32 0, i32 %b16_mi
  %vb16_m = load float, ptr addrspace(3) %pb16_m, align 4
  %asum16n = fadd float %asum16, %va16_m
  %bsum16n = fadd float %bsum16, %vb16_m
  %mi16n = add i32 %mi16, 1
  %mm16 = icmp ult i32 %mi16n, 9
  br i1 %mm16, label %a16_mloop, label %a16_sinit
a16_sinit:
  %dsum16 = fsub float %asum16n, %bsum16n
  %dm_16 = fmul float %dsum16, 0x3FBC71C720000000
  br label %a16_sloop
a16_sloop:
  %si16 = phi i32 [ 0, %a16_sinit ], [ %si16n, %a16_sloop ]
  %sad16_a = phi float [ 0.0, %a16_sinit ], [ %sad16, %a16_sloop ]
  %s16_lds = shl i32 %si16, 6
  %s16_li = add i32 %s16_lds, %tid
  %pa16_ld = getelementptr [576 x float], ptr addrspace(3) @s_a4t, i32 0, i32 %s16_li
  %va16_s = load float, ptr addrspace(3) %pa16_ld, align 4
  %b16_si = add i32 %sb12_b16, %si16
  %pb16_s = getelementptr [192 x float], ptr addrspace(3) @s_b4, i32 0, i32 %b16_si
  %vb16_s = load float, ptr addrspace(3) %pb16_s, align 4
  %df16_s = fsub float %va16_s, %vb16_s
  %df16_z = fsub float %df16_s, %dm_16
  %ab16_s = call float @llvm.fabs.f32(float %df16_z)
  %sad16 = fadd float %sad16_a, %ab16_s
  %si16n = add i32 %si16, 1
  %ms16 = icmp ult i32 %si16n, 9
  br i1 %ms16, label %a16_sloop, label %a16_sdone
a16_sdone:
  %nrm16 = fmul float %sad16, 0x3FBC71C720000000
  ret float %nrm16
}

define internal void @reduce64_min(i32 %tid, float %val, i32 %idx) alwaysinline {
entry:
  %pv = getelementptr [64 x float], ptr addrspace(3) @s_rval, i32 0, i32 %tid
  %pi = getelementptr [64 x i32], ptr addrspace(3) @s_ridx, i32 0, i32 %tid
  store float %val, ptr addrspace(3) %pv, align 4
  store i32 %idx, ptr addrspace(3) %pi, align 4
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  br label %rloop
rloop:
  %st = phi i32 [ 32, %entry ], [ %stn, %rsync ]
  %act = icmp ult i32 %tid, %st
  br i1 %act, label %rdo, label %rsync
rdo:
  %ot = add i32 %tid, %st
  %pvo = getelementptr [64 x float], ptr addrspace(3) @s_rval, i32 0, i32 %ot
  %pio = getelementptr [64 x i32], ptr addrspace(3) @s_ridx, i32 0, i32 %ot
  %v0 = load float, ptr addrspace(3) %pv, align 4
  %v1 = load float, ptr addrspace(3) %pvo, align 4
  %i0 = load i32, ptr addrspace(3) %pi, align 4
  %i1 = load i32, ptr addrspace(3) %pio, align 4
  %lt = fcmp olt float %v1, %v0
  %eq = fcmp oeq float %v1, %v0
  %ilt = icmp ult i32 %i1, %i0
  %tie = and i1 %eq, %ilt
  %win = or i1 %lt, %tie
  %vm = select i1 %win, float %v1, float %v0
  %im = select i1 %win, i32 %i1, i32 %i0
  store float %vm, ptr addrspace(3) %pv, align 4
  store i32 %im, ptr addrspace(3) %pi, align 4
  br label %rsync
rsync:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  %stn = lshr i32 %st, 1
  %rmore = icmp ugt i32 %stn, 0
  br i1 %rmore, label %rloop, label %rdone
rdone:
  ret void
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

  %v16_sz = extractelement <4 x i32> %va16, i32 2
  %has32 = icmp uge i32 %v16_sz, 12544

  ; Quad origin on 80x45 blocks: bx0 = gx*2, by0 = gy*2
  ; On L32 (60x34, 1 cell = 32 px): quad center (gx*48+24, gy*48+24) -> cx32 = (gx*3+1)/2, cy32 = (gy*3+1)/2
  %gx3 = mul i32 %gx, 3
  %gx3p = add i32 %gx3, 1
  %cx32 = lshr i32 %gx3p, 1
  %gy3 = mul i32 %gy, 3
  %gy3p = add i32 %gy3, 1
  %cy32 = lshr i32 %gy3p, 1

  ; Preload 20x20 A32 search window around (cx32, cy32): ox in [cx32-10 .. cx32+9], oy in [cy32-10 .. cy32+9]
  ; Stride 21 in @s_a32 (bank-conflict free!): 20*20 = 400 items -> 7 passes of 64 lanes (6*64 + 16)
  %x32_base = add i32 %cx32, -10
  %y32_base = add i32 %cy32, -10
  br label %a32_loop

a32_loop:
  %ai = phi i32 [ %tid, %entry ], [ %ain, %a32_ld ]
  %aok = icmp ult i32 %ai, 400
  br i1 %aok, label %a32_ld, label %a32_done
a32_ld:
  ; Fast div/mod 20 via mul by 6554 >> 17: for ai < 400, (ai * 6554) >> 17 == ai / 20 exact!
  %amul = mul i32 %ai, 6554
  %ay20 = lshr i32 %amul, 17
  %aym = mul i32 %ay20, 20
  %ax20 = sub i32 %ai, %aym
  %gx32 = add i32 %x32_base, %ax20
  %gy32 = add i32 %y32_base, %ay20
  %va32 = call float @ld_l32(<4 x i32> %va16, i1 %has32, i32 %gx32, i32 %gy32)
  %lds32_r = mul i32 %ay20, 21
  %lds32_i = add i32 %lds32_r, %ax20
  %pa32 = getelementptr [440 x float], ptr addrspace(3) @s_a32, i32 0, i32 %lds32_i
  store float %va32, ptr addrspace(3) %pa32, align 4
  %ain = add i32 %ai, 64
  br label %a32_loop

a32_done:
  ; Lanes 0..24 load 5x5 B32 around (cx32, cy32)
  %in25_b = icmp ult i32 %tid, 25
  br i1 %in25_b, label %b32_ld, label %b32_sync
b32_ld:
  %bmul = mul i32 %tid, 13108
  %by5 = lshr i32 %bmul, 16
  %bym = mul i32 %by5, 5
  %bx5 = sub i32 %tid, %bym
  %bx5d = add i32 %bx5, -2
  %by5d = add i32 %by5, -2
  %qx32 = add i32 %cx32, %bx5d
  %qy32 = add i32 %cy32, %by5d
  %vb32 = call float @ld_l32(<4 x i32> %vb16, i1 %has32, i32 %qx32, i32 %qy32)
  %pb32 = getelementptr [32 x float], ptr addrspace(3) @s_b32, i32 0, i32 %tid
  store float %vb32, ptr addrspace(3) %pb32, align 4
  br label %b32_sync

b32_sync:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  %is_t0_b32 = icmp eq i32 %tid, 0
  br i1 %is_t0_b32, label %b32_zm, label %b32_sync2
b32_zm:
  br label %b32_zmloop
b32_zmloop:
  %zbi = phi i32 [ 0, %b32_zm ], [ %zbin, %b32_zmloop ]
  %zbsum = phi float [ 0.0, %b32_zm ], [ %zbsumn, %b32_zmloop ]
  %pzb = getelementptr [32 x float], ptr addrspace(3) @s_b32, i32 0, i32 %zbi
  %zbv = load float, ptr addrspace(3) %pzb, align 4
  %zbsumn = fadd float %zbsum, %zbv
  %zbin = add i32 %zbi, 1
  %zbmore = icmp ult i32 %zbin, 25
  br i1 %zbmore, label %b32_zmloop, label %b32_zmdone
b32_zmdone:
  %zmn32 = fmul float %zbsumn, 0x3FA47AE140000000
  br label %b32_zmsub
b32_zmsub:
  %zsi = phi i32 [ 0, %b32_zmdone ], [ %zsin, %b32_zmsub ]
  %pcur32 = getelementptr [32 x float], ptr addrspace(3) @s_b32, i32 0, i32 %zsi
  %vcur32 = load float, ptr addrspace(3) %pcur32, align 4
  %vzm32 = fsub float %vcur32, %zmn32
  store float %vzm32, ptr addrspace(3) %pcur32, align 4
  %zsin = add i32 %zsi, 1
  %zsmore = icmp ult i32 %zsin, 25
  br i1 %zsmore, label %b32_zmsub, label %b32_sync2

b32_sync2:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  ; Stage 1: Evaluate all 16x16 = 256 L32 offsets (dx32, dy32 in [-8..+7]) in 4 iterations per lane!
  br label %s32_loop

s32_loop:
  %k32 = phi i32 [ 0, %b32_sync2 ], [ %k32n, %s32_loop ]
  %b32_s = phi float [ 1000.0, %b32_sync2 ], [ %b32_sn, %s32_loop ]
  %b32_i = phi i32 [ 136, %b32_sync2 ], [ %b32_in, %s32_loop ]
  %ksh = shl i32 %k32, 6
  %off256 = add i32 %ksh, %tid
  %ox16 = and i32 %off256, 15
  %oy16 = lshr i32 %off256, 4
  %dx32 = add i32 %ox16, -8
  %dy32 = add i32 %oy16, -8
  %sad32 = call float @eval32_patch(i32 %ox16, i32 %oy16)
  %adx32 = call i32 @llvm.abs.i32(i32 %dx32, i1 false)
  %ady32 = call i32 @llvm.abs.i32(i32 %dy32, i1 false)
  %mh32 = add i32 %adx32, %ady32
  %mhf32 = uitofp i32 %mh32 to float
  %pen32 = fmul float %mhf32, 0x3F40624DE0000000
  %cst32 = fadd float %sad32, %pen32
  %pc256 = getelementptr [256 x float], ptr addrspace(3) @s_c256, i32 0, i32 %off256
  store float %cst32, ptr addrspace(3) %pc256, align 4
  %w32 = fcmp olt float %cst32, %b32_s
  %b32_sn = select i1 %w32, float %cst32, float %b32_s
  %b32_in = select i1 %w32, i32 %off256, i32 %b32_i
  %k32n = add i32 %k32, 1
  %m32 = icmp ult i32 %k32n, 4
  br i1 %m32, label %s32_loop, label %s32_red1

s32_red1:
  call void @reduce64_min(i32 %tid, float %b32_sn, i32 %b32_in)
  %pk1_idx = load i32, ptr addrspace(3) @s_ridx, align 4
  %is_t0_pk = icmp eq i32 %tid, 0
  br i1 %is_t0_pk, label %st_pk1, label %s32_sync1
st_pk1:
  %pspk0 = getelementptr [8 x i32], ptr addrspace(3) @s_pk32, i32 0, i32 0
  store i32 %pk1_idx, ptr addrspace(3) %pspk0, align 4
  br label %s32_sync1
s32_sync1:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  ; Stage 2 (L16, 120x68): 4 sub-blocks in parallel (sb = tid >> 4 in 0..3, lt = tid & 15 in 0..15)
  %sb0 = lshr i32 %tid, 4
  %lt0 = and i32 %tid, 15
  %sbx0 = and i32 %sb0, 1
  %sby0 = lshr i32 %sb0, 1
  %gx2 = shl i32 %gx, 1
  %gy2 = shl i32 %gy, 1
  %bx0 = add i32 %gx2, %sbx0
  %by0 = add i32 %gy2, %sby0

  ; Sub-block center on L16 (120x68, 1 cell = 16 px): (bx*24 + 12)/16 = (bx*3 + 1) >> 1
  %bx3_s = mul i32 %bx0, 3
  %bx3_p = add i32 %bx3_s, 1
  %cx16 = lshr i32 %bx3_p, 1
  %by3_s = mul i32 %by0, 3
  %by3_p = add i32 %by3_s, 1
  %cy16 = lshr i32 %by3_p, 1

  ; Preload 3x3 B16 patch per sub-block into @s_b4[sb * 12 + lt] (lt < 9)
  %sb12_b16 = mul i32 %sb0, 12
  %in9_b16 = icmp ult i32 %lt0, 9
  br i1 %in9_b16, label %b16_ld, label %b16_sync1
b16_ld:
  %b16_m = mul i32 %lt0, 21846
  %b16_r = lshr i32 %b16_m, 16
  %b16_3r = mul i32 %b16_r, 3
  %b16_c = sub i32 %lt0, %b16_3r
  %b16_dx = add i32 %b16_c, -1
  %b16_dy = add i32 %b16_r, -1
  %b16_qx = add i32 %cx16, %b16_dx
  %b16_qy = add i32 %cy16, %b16_dy
  %b16_val = call float @ld_l16_f(<4 x i32> %vb16, i32 %b16_qx, i32 %b16_qy)
  %b16_idx = add i32 %sb12_b16, %lt0
  %pb16_st = getelementptr [192 x float], ptr addrspace(3) @s_b4, i32 0, i32 %b16_idx
  store float %b16_val, ptr addrspace(3) %pb16_st, align 4
  br label %b16_sync1
b16_sync1:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  ; Candidate mapping for lt in 0..15 (16 candidates per sub-block, 1 pass):
  ;   lt 0..15: 4x4 around 2*Peak1 - 1 (dx = 2*pk1_dx - 1 + (lt&3), dy = 2*pk1_dy - 1 + (lt>>2))
  %lt_c = and i32 %tid, 15
  %sb_c = lshr i32 %tid, 4
  %sbx_c = and i32 %sb_c, 1
  %sby_c = lshr i32 %sb_c, 1
  %bx_c = add i32 %gx2, %sbx_c
  %by_c = add i32 %gy2, %sby_c
  %bx3_c = mul i32 %bx_c, 3
  %bx3_cp = add i32 %bx3_c, 1
  %cx16_c = lshr i32 %bx3_cp, 1
  %by3_c = mul i32 %by_c, 3
  %by3_cp = add i32 %by3_c, 1
  %cy16_c = lshr i32 %by3_cp, 1
  %sb12_c = mul i32 %sb_c, 12

  %pspk_0 = getelementptr [8 x i32], ptr addrspace(3) @s_pk32, i32 0, i32 0
  %pk1_i = load i32, ptr addrspace(3) %pspk_0, align 4
  %pk1_ix = and i32 %pk1_i, 15
  %pk1_iy = lshr i32 %pk1_i, 4
  %pk1_dx0 = add i32 %pk1_ix, -8
  %pk1_dy0 = add i32 %pk1_iy, -8
  %p1x16 = shl i32 %pk1_dx0, 1
  %p1y16 = shl i32 %pk1_dy0, 1

  %g1_ox = and i32 %lt_c, 3
  %g1_oy = lshr i32 %lt_c, 2
  %g1_dx0 = add i32 %p1x16, %g1_ox
  %dx16_r = add i32 %g1_dx0, -1
  %g1_dy0 = add i32 %p1y16, %g1_oy
  %dy16_r = add i32 %g1_dy0, -1
  %dx16_c0 = call i32 @llvm.smax.i32(i32 %dx16_r, i32 -16)
  %dx16 = call i32 @llvm.smin.i32(i32 %dx16_c0, i32 15)
  %dy16_c0 = call i32 @llvm.smax.i32(i32 %dy16_r, i32 -16)
  %dy16 = call i32 @llvm.smin.i32(i32 %dy16_c0, i32 15)

  ; Evaluate 3x3 A16 vs B16 zero-mean SAD at (cx16 + dx16, cy16 + dy16) via compact 9-tap loops
  %ax16 = add i32 %cx16_c, %dx16
  %ay16 = add i32 %cy16_c, %dy16
  %nrm16 = call float @eval16_patch(<4 x i32> %va16, i32 %ax16, i32 %ay16, i32 %sb12_c, i32 %tid)
  %adx16 = call i32 @llvm.abs.i32(i32 %dx16, i1 false)
  %ady16 = call i32 @llvm.abs.i32(i32 %dy16, i1 false)
  %mh16 = add i32 %adx16, %ady16
  %mhf16 = uitofp i32 %mh16 to float
  %pen16 = fmul float %mhf16, 0x3F30624DE0000000
  %bc16n = fadd float %nrm16, %pen16
  %dx16p = add i32 %dx16, 16
  %dy16p = add i32 %dy16, 16
  %dy16sh = shl i32 %dy16p, 8
  %bmv16n = or i32 %dx16p, %dy16sh
  br label %l16_red_init

l16_red_init:
  %sb = lshr i32 %tid, 4
  %lt = and i32 %tid, 15
  %sbx = and i32 %sb, 1
  %sby = lshr i32 %sb, 1
  %bx = add i32 %gx2, %sbx
  %by = add i32 %gy2, %sby
  ; Pack best (dx16, dy16) into @s_ridx[tid], best cost into @s_rval[tid], and 16-lane reduce per sub-block
  %prv16 = getelementptr [64 x float], ptr addrspace(3) @s_rval, i32 0, i32 %tid
  %pri16 = getelementptr [64 x i32], ptr addrspace(3) @s_ridx, i32 0, i32 %tid
  store float %bc16n, ptr addrspace(3) %prv16, align 4
  store i32 %bmv16n, ptr addrspace(3) %pri16, align 4
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  br label %r16_loop

r16_loop:
  %st16 = phi i32 [ 8, %l16_red_init ], [ %st16n, %r16_sync ]
  %act16 = icmp ult i32 %lt, %st16
  br i1 %act16, label %r16_do, label %r16_sync
r16_do:
  %ot16 = add i32 %tid, %st16
  %pvo16 = getelementptr [64 x float], ptr addrspace(3) @s_rval, i32 0, i32 %ot16
  %pio16 = getelementptr [64 x i32], ptr addrspace(3) @s_ridx, i32 0, i32 %ot16
  %rv0 = load float, ptr addrspace(3) %prv16, align 4
  %rv1 = load float, ptr addrspace(3) %pvo16, align 4
  %ri0 = load i32, ptr addrspace(3) %pri16, align 4
  %ri1 = load i32, ptr addrspace(3) %pio16, align 4
  %w16 = fcmp olt float %rv1, %rv0
  %rvm = select i1 %w16, float %rv1, float %rv0
  %rim = select i1 %w16, i32 %ri1, i32 %ri0
  store float %rvm, ptr addrspace(3) %prv16, align 4
  store i32 %rim, ptr addrspace(3) %pri16, align 4
  br label %r16_sync
r16_sync:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  %st16n = lshr i32 %st16, 1
  %m16 = icmp ugt i32 %st16n, 0
  br i1 %m16, label %r16_loop, label %r16_done

r16_done:
  %sb_base = shl i32 %sb, 4
  %psb_mv = getelementptr [64 x i32], ptr addrspace(3) @s_ridx, i32 0, i32 %sb_base
  %psb_s1 = getelementptr [64 x float], ptr addrspace(3) @s_rval, i32 0, i32 %sb_base
  %sb_mv = load i32, ptr addrspace(3) %psb_mv, align 4
  %sb_s1 = load float, ptr addrspace(3) %psb_s1, align 4
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  %vx16_p = and i32 %sb_mv, 255
  %vy16_p = lshr i32 %sb_mv, 8
  %vx16 = add i32 %vx16_p, -16
  %vy16 = add i32 %vy16_p, -16

  ; Also read coarse uniqueness from @s_c256 around (vx16>>1, vy16>>1) so uniform walls still fail peak > 1.10
  %vx32_e = ashr i32 %vx16, 1
  %vy32_e = ashr i32 %vy16, 1
  %bmv_xp = and i32 %bmv16n, 255
  %bmv_yp = lshr i32 %bmv16n, 8
  %bmv_dx = add i32 %bmv_xp, -16
  %bmv_dy = add i32 %bmv_yp, -16
  %dd32x = sub i32 %bmv_dx, %vx16
  %dd32y = sub i32 %bmv_dy, %vy16
  %ad32x = call i32 @llvm.abs.i32(i32 %dd32x, i1 false)
  %ad32y = call i32 @llvm.abs.i32(i32 %dd32y, i1 false)
  %far16x = icmp ugt i32 %ad32x, 1
  %far16y = icmp ugt i32 %ad32y, 1
  %far16 = or i1 %far16x, %far16y
  ; Plus pull a coarse non-adjacent sample per lane from @s_c256
  %c256_i = shl i32 %lt, 4
  %c256_idx = add i32 %c256_i, %sb
  %c256_x = and i32 %c256_idx, 15
  %c256_y = lshr i32 %c256_idx, 4
  %c256_dx = add i32 %c256_x, -8
  %c256_dy = add i32 %c256_y, -8
  %cdx_e = sub i32 %c256_dx, %vx32_e
  %cdy_e = sub i32 %c256_dy, %vy32_e
  %acdx_e = call i32 @llvm.abs.i32(i32 %cdx_e, i1 false)
  %acdy_e = call i32 @llvm.abs.i32(i32 %cdy_e, i1 false)
  %farc_x = icmp ugt i32 %acdx_e, 1
  %farc_y = icmp ugt i32 %acdy_e, 1
  %farc = or i1 %farc_x, %farc_y
  %pc256_u = getelementptr [256 x float], ptr addrspace(3) @s_c256, i32 0, i32 %c256_idx
  %vc256_u = load float, ptr addrspace(3) %pc256_u, align 4
  %s2_cand_a = select i1 %far16, float %bc16n, float 1000.0
  %s2_cand_b = select i1 %farc, float %vc256_u, float 1000.0
  %s2_cand = call float @llvm.minnum.f32(float %s2_cand_a, float %s2_cand_b)
  store float %s2_cand, ptr addrspace(3) %prv16, align 4
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  br label %r16_u2

r16_u2:
  %stu = phi i32 [ 8, %r16_done ], [ %stun, %r16_usync ]
  %actu = icmp ult i32 %lt, %stu
  br i1 %actu, label %r16_udo, label %r16_usync
r16_udo:
  %otu = add i32 %tid, %stu
  %pvou = getelementptr [64 x float], ptr addrspace(3) @s_rval, i32 0, i32 %otu
  %uv0 = load float, ptr addrspace(3) %prv16, align 4
  %uv1 = load float, ptr addrspace(3) %pvou, align 4
  %uvm = call float @llvm.minnum.f32(float %uv0, float %uv1)
  store float %uvm, ptr addrspace(3) %prv16, align 4
  br label %r16_usync
r16_usync:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  %stun = lshr i32 %stu, 1
  %mu = icmp ugt i32 %stun, 0
  br i1 %mu, label %r16_u2, label %s4_preload

s4_preload:
  %sb_s2 = load float, ptr addrspace(3) %psb_s1, align 4
  %den_pk = fadd float %sb_s1, 0x3F60624DE0000000
  %inv_pk = call float @llvm.amdgcn.rcp.f32(float %den_pk)
  %peak_sb = fmul float %sb_s2, %inv_pk
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  ; Stage 3 (L4, 480x270): Coalesced preload of 12x12 B4 and 12x12 A4_zero for the 2x2 quad (gx*12, gy*12)
  ; 144 pixels across 64 lanes in 3 passes (0..63, 64..127, 128..143)
  %gx12 = mul i32 %gx, 12
  %gy12 = mul i32 %gy, 12
  br label %b4z_loop
b4z_loop:
  %bi4 = phi i32 [ %tid, %s4_preload ], [ %bi4n, %b4z_ld ]
  %in144 = icmp ult i32 %bi4, 144
  br i1 %in144, label %b4z_ld, label %ld_a4_tiles
b4z_ld:
  ; bi4 in 0..143: r12 = (bi4 * 5462) >> 16 == bi4 / 12 exact!
  %bm12 = mul i32 %bi4, 5462
  %r12 = lshr i32 %bm12, 16
  %r12_12 = mul i32 %r12, 12
  %c12 = sub i32 %bi4, %r12_12
  %xb4 = add i32 %gx12, %c12
  %yb4 = add i32 %gy12, %r12
  %vb_s = call float @ld_l4_f(<4 x i32> %vb4, i32 %xb4, i32 %yb4)
  %vz_s = call float @ld_l4_f(<4 x i32> %va4, i32 %xb4, i32 %yb4)
  %b4_row = mul i32 %r12, 13
  %b4_i0 = add i32 %b4_row, %c12
  %pb4_0 = getelementptr [192 x float], ptr addrspace(3) @s_b4, i32 0, i32 %b4_i0
  %pz4_0 = getelementptr [192 x float], ptr addrspace(3) @s_a4z, i32 0, i32 %b4_i0
  store float %vb_s, ptr addrspace(3) %pb4_0, align 4
  store float %vz_s, ptr addrspace(3) %pz4_0, align 4
  %bi4n = add i32 %bi4, 64
  br label %b4z_loop

ld_a4_tiles:
  ; Preload each sub-block's 10x10 A4 search tile around (bx*6 + vx0 - 2, by*6 + vy0 - 2) into @s_a4t[sb*120 + row*12 + col]
  ; 100 pixels per sub-block across 16 lanes in 7 iterations (lt, lt+16, ..., lt+96 < 100)
  %vx0 = shl i32 %vx16, 2
  %vy0 = shl i32 %vy16, 2
  %bx6 = mul i32 %bx, 6
  %by6 = mul i32 %by, 6
  %ax4_base = add i32 %bx6, %vx0
  %ax4_m2 = add i32 %ax4_base, -2
  %ay4_base = add i32 %by6, %vy0
  %ay4_m2 = add i32 %ay4_base, -2
  %sb120 = mul i32 %sb, 120
  br label %a4t_loop

a4t_loop:
  %ti4 = phi i32 [ %lt, %ld_a4_tiles ], [ %ti4n, %a4t_do ]
  %in100 = icmp ult i32 %ti4, 100
  br i1 %in100, label %a4t_do, label %a4t_sync
a4t_do:
  ; ti4 in 0..99: tr10 = (ti4 * 6554) >> 16 == ti4 / 10 exact!
  %tmul10 = mul i32 %ti4, 6554
  %tr10 = lshr i32 %tmul10, 16
  %tr10_10 = mul i32 %tr10, 10
  %tc10 = sub i32 %ti4, %tr10_10
  %xa4 = add i32 %ax4_m2, %tc10
  %ya4 = add i32 %ay4_m2, %tr10
  %va_s = call float @ld_l4_f(<4 x i32> %va4, i32 %xa4, i32 %ya4)
  %tr_off = mul i32 %tr10, 12
  %t_off0 = add i32 %sb120, %tr_off
  %t_i0 = add i32 %t_off0, %tc10
  %pa4_0 = getelementptr [576 x float], ptr addrspace(3) @s_a4t, i32 0, i32 %t_i0
  store float %va_s, ptr addrspace(3) %pa4_0, align 4
  %ti4n = add i32 %ti4, 16
  br label %a4t_loop

a4t_sync:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  ; Compute per-sub-block texture (tex) and zero-motion difference (zdiff) in parallel across lt=0..15 (2 pixels/lane + 4 pixels on lt<4)
  %sbx6 = mul i32 %sbx, 6
  %sby6 = mul i32 %sby, 6
  br label %tz_loop

tz_loop:
  %tzi = phi i32 [ %lt, %a4t_sync ], [ %tzin, %tz_next ]
  %tex_acc = phi float [ 0.0, %a4t_sync ], [ %tex_accn, %tz_next ]
  %zd_acc = phi float [ 0.0, %a4t_sync ], [ %zd_accn, %tz_next ]
  %in_tz = icmp ult i32 %tzi, 36
  br i1 %in_tz, label %tz_do, label %tz_skip
tz_do:
  ; tzi in 0..35: r6 = tzi / 6, c6 = tzi % 6; for tzi < 36, (tzi * 10923) >> 16 == tzi / 6 exact!
  %tzmul = mul i32 %tzi, 10923
  %r6 = lshr i32 %tzmul, 16
  %r6_6 = mul i32 %r6, 6
  %c6 = sub i32 %tzi, %r6_6
  %br = add i32 %sby6, %r6
  %bc = add i32 %sbx6, %c6
  %br13 = mul i32 %br, 13
  %bi0 = add i32 %br13, %bc
  %pb_c = getelementptr [192 x float], ptr addrspace(3) @s_b4, i32 0, i32 %bi0
  %pz_c = getelementptr [192 x float], ptr addrspace(3) @s_a4z, i32 0, i32 %bi0
  %vb_c = load float, ptr addrspace(3) %pb_c, align 4
  %vz_c = load float, ptr addrspace(3) %pz_c, align 4
  %dz0 = fsub float %vz_c, %vb_c
  %adz0 = call float @llvm.fabs.f32(float %dz0)
  %zd_1 = fadd float %zd_acc, %adz0

  %has_gx = icmp ult i32 %c6, 5
  %bi_rx = select i1 %has_gx, i32 1, i32 0
  %bi_r = add i32 %bi0, %bi_rx
  %pb_r = getelementptr [192 x float], ptr addrspace(3) @s_b4, i32 0, i32 %bi_r
  %vb_r = load float, ptr addrspace(3) %pb_r, align 4
  %dgx = fsub float %vb_r, %vb_c
  %agx = call float @llvm.fabs.f32(float %dgx)
  %agxs = select i1 %has_gx, float %agx, float 0.0

  %has_gy = icmp ult i32 %r6, 5
  %bi_dy = select i1 %has_gy, i32 13, i32 0
  %bi_d = add i32 %bi0, %bi_dy
  %pb_d = getelementptr [192 x float], ptr addrspace(3) @s_b4, i32 0, i32 %bi_d
  %vb_d = load float, ptr addrspace(3) %pb_d, align 4
  %dgy = fsub float %vb_d, %vb_c
  %agy = call float @llvm.fabs.f32(float %dgy)
  %agys = select i1 %has_gy, float %agy, float 0.0
  %agxy = fadd float %agxs, %agys
  %tex_1 = fadd float %tex_acc, %agxy
  br label %tz_next
tz_skip:
  br label %tz_next
tz_next:
  %tex_accn = phi float [ %tex_1, %tz_do ], [ %tex_acc, %tz_skip ]
  %zd_accn = phi float [ %zd_1, %tz_do ], [ %zd_acc, %tz_skip ]
  %tzin = add i32 %tzi, 16
  %mtz = icmp ult i32 %tzin, 48
  br i1 %mtz, label %tz_loop, label %f4_eval

f4_eval:
  ; Reduce tex_accn and zd_accn across 16 lanes per sub-block using @s_rval and @s_fsad[0..63]
  store float %tex_accn, ptr addrspace(3) %prv16, align 4
  %pfz = getelementptr [128 x float], ptr addrspace(3) @s_fsad, i32 0, i32 %tid
  store float %zd_accn, ptr addrspace(3) %pfz, align 4
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  br label %rtz_loop

rtz_loop:
  %stz = phi i32 [ 8, %f4_eval ], [ %stzn, %rtz_sync ]
  %actz = icmp ult i32 %lt, %stz
  br i1 %actz, label %rtz_do, label %rtz_sync
rtz_do:
  %otz = add i32 %tid, %stz
  %pvot = getelementptr [64 x float], ptr addrspace(3) @s_rval, i32 0, i32 %otz
  %pfzo = getelementptr [128 x float], ptr addrspace(3) @s_fsad, i32 0, i32 %otz
  %tv0 = load float, ptr addrspace(3) %prv16, align 4
  %tv1 = load float, ptr addrspace(3) %pvot, align 4
  %zv0 = load float, ptr addrspace(3) %pfz, align 4
  %zv1 = load float, ptr addrspace(3) %pfzo, align 4
  %tvs = fadd float %tv0, %tv1
  %zvs = fadd float %zv0, %zv1
  store float %tvs, ptr addrspace(3) %prv16, align 4
  store float %zvs, ptr addrspace(3) %pfz, align 4
  br label %rtz_sync
rtz_sync:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  %stzn = lshr i32 %stz, 1
  %mrz = icmp ugt i32 %stzn, 0
  br i1 %mrz, label %rtz_loop, label %rtz_save

rtz_save:
  %is_lt0 = icmp eq i32 %lt, 0
  br i1 %is_lt0, label %save_meta, label %f25_sync0
save_meta:
  %tex_raw = load float, ptr addrspace(3) %prv16, align 4
  %zd_raw = load float, ptr addrspace(3) %pfz, align 4
  %tex_sb = fmul float %tex_raw, 0x3F8E38E380000000
  %zd_sb = fmul float %zd_raw, 0x3F9C71C720000000
  %sb4 = shl i32 %sb, 2
  %pm0 = getelementptr [16 x float], ptr addrspace(3) @s_sbmeta, i32 0, i32 %sb4
  %sb4_1 = or i32 %sb4, 1
  %sb4_2 = or i32 %sb4, 2
  %pm1 = getelementptr [16 x float], ptr addrspace(3) @s_sbmeta, i32 0, i32 %sb4_1
  %pm2 = getelementptr [16 x float], ptr addrspace(3) @s_sbmeta, i32 0, i32 %sb4_2
  store float %tex_sb, ptr addrspace(3) %pm0, align 4
  store float %zd_sb, ptr addrspace(3) %pm1, align 4
  store float %peak_sb, ptr addrspace(3) %pm2, align 4
  %psb_pk = getelementptr [8 x i32], ptr addrspace(3) @s_pk32, i32 0, i32 %sb
  store i32 %sb_mv, ptr addrspace(3) %psb_pk, align 4
  br label %f25_sync0

f25_sync0:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  ; Evaluate 5x5 = 25 L4 offsets purely in LDS (2 passes of 16 lanes per sub-block: fi = lt, lt + 16)
  %sb32 = shl i32 %sb, 5
  br label %f25_loop

f25_loop:
  %fi = phi i32 [ %lt, %f25_sync0 ], [ %fin, %f25_next ]
  %fb_s = phi float [ 1000.0, %f25_sync0 ], [ %fb_sn, %f25_next ]
  %fb_k = phi i32 [ 12, %f25_sync0 ], [ %fb_kn, %f25_next ]
  %in25 = icmp ult i32 %fi, 25
  br i1 %in25, label %f25_do, label %f25_skip
f25_do:
  ; fi in 0..24: fyi = fi / 5, fxi = fi % 5; for fi < 25, (fi * 13108) >> 16 == fi / 5 exact!
  %fmul5 = mul i32 %fi, 13108
  %fyi = lshr i32 %fmul5, 16
  %fyi5 = mul i32 %fyi, 5
  %fxi = sub i32 %fi, %fyi5
  br label %f6_row

f6_row:
  %f36 = phi i32 [ 0, %f25_do ], [ %f36n, %f6_row ]
  %fs_acc = phi float [ 0.0, %f25_do ], [ %fs_accn, %f6_row ]
  %f36m = mul i32 %f36, 10923
  %ry = lshr i32 %f36m, 16
  %ry6 = mul i32 %ry, 6
  %rx = sub i32 %f36, %ry6
  %ar = add i32 %fyi, %ry
  %ar12 = mul i32 %ar, 12
  %ai_base = add i32 %sb120, %ar12
  %ai0 = add i32 %ai_base, %fxi
  %ai_x = add i32 %ai0, %rx
  %br_f = add i32 %sby6, %ry
  %br_f13 = mul i32 %br_f, 13
  %bi_f0 = add i32 %br_f13, %sbx6
  %bi_fx = add i32 %bi_f0, %rx

  %pa0 = getelementptr [576 x float], ptr addrspace(3) @s_a4t, i32 0, i32 %ai_x
  %ai1 = add i32 %ai_x, 1
  %pa1 = getelementptr [576 x float], ptr addrspace(3) @s_a4t, i32 0, i32 %ai1
  %av0 = load float, ptr addrspace(3) %pa0, align 4
  %av1 = load float, ptr addrspace(3) %pa1, align 4
  %pb0f = getelementptr [192 x float], ptr addrspace(3) @s_b4, i32 0, i32 %bi_fx
  %bi_f1 = add i32 %bi_fx, 1
  %pb1f = getelementptr [192 x float], ptr addrspace(3) @s_b4, i32 0, i32 %bi_f1
  %bv0 = load float, ptr addrspace(3) %pb0f, align 4
  %bv1 = load float, ptr addrspace(3) %pb1f, align 4
  %fd0 = fsub float %av0, %bv0
  %fa0 = call float @llvm.fabs.f32(float %fd0)
  %fd1 = fsub float %av1, %bv1
  %fa1 = call float @llvm.fabs.f32(float %fd1)
  %fs01 = fadd float %fa0, %fa1
  %fs_accn = fadd float %fs_acc, %fs01
  %f36n = add i32 %f36, 2
  %mry = icmp ult i32 %f36n, 36
  br i1 %mry, label %f6_row, label %f6_done

f6_done:
  %fs_nrm = fmul float %fs_accn, 0x3F9C71C720000000
  %fs_idx = add i32 %sb32, %fi
  %pfsad = getelementptr [128 x float], ptr addrspace(3) @s_fsad, i32 0, i32 %fs_idx
  store float %fs_nrm, ptr addrspace(3) %pfsad, align 4
  %wf = fcmp olt float %fs_nrm, %fb_s
  %fb_s1 = select i1 %wf, float %fs_nrm, float %fb_s
  %fb_k1 = select i1 %wf, i32 %fi, i32 %fb_k
  br label %f25_next
f25_skip:
  br label %f25_next
f25_next:
  %fb_sn = phi float [ %fb_s1, %f6_done ], [ %fb_s, %f25_skip ]
  %fb_kn = phi i32 [ %fb_k1, %f6_done ], [ %fb_k, %f25_skip ]
  %fin = add i32 %fi, 16
  %mf25 = icmp ult i32 %fin, 32
  br i1 %mf25, label %f25_loop, label %f25_red

f25_red:
  store float %fb_sn, ptr addrspace(3) %prv16, align 4
  store i32 %fb_kn, ptr addrspace(3) %pri16, align 4
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  br label %rf_loop

rf_loop:
  %stf = phi i32 [ 8, %f25_red ], [ %stfn, %rf_sync ]
  %actf = icmp ult i32 %lt, %stf
  br i1 %actf, label %rf_do, label %rf_sync
rf_do:
  %otf = add i32 %tid, %stf
  %pvof = getelementptr [64 x float], ptr addrspace(3) @s_rval, i32 0, i32 %otf
  %piof = getelementptr [64 x i32], ptr addrspace(3) @s_ridx, i32 0, i32 %otf
  %fv0 = load float, ptr addrspace(3) %prv16, align 4
  %fv1 = load float, ptr addrspace(3) %pvof, align 4
  %fi0 = load i32, ptr addrspace(3) %pri16, align 4
  %fi1 = load i32, ptr addrspace(3) %piof, align 4
  %wfr = fcmp olt float %fv1, %fv0
  %feq = fcmp oeq float %fv1, %fv0
  %filt = icmp ult i32 %fi1, %fi0
  %ftie = and i1 %feq, %filt
  %fwin = or i1 %wfr, %ftie
  %fvm = select i1 %fwin, float %fv1, float %fv0
  %fim = select i1 %fwin, i32 %fi1, i32 %fi0
  store float %fvm, ptr addrspace(3) %prv16, align 4
  store i32 %fim, ptr addrspace(3) %pri16, align 4
  br label %rf_sync
rf_sync:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  %stfn = lshr i32 %stf, 1
  %mrf = icmp ugt i32 %stfn, 0
  br i1 %mrf, label %rf_loop, label %emit_chk

emit_chk:
  ; Lanes 0..3 emit the 4 sub-blocks of the 2x2 quad in parallel!
  %in4 = icmp ult i32 %tid, 4
  br i1 %in4, label %emit_sb, label %exit

emit_sb:
  %ex_sbx = and i32 %tid, 1
  %ex_sby = lshr i32 %tid, 1
  %ex_bx = add i32 %gx2, %ex_sbx
  %ex_by = add i32 %gy2, %ex_sby
  %by_ok = icmp ult i32 %ex_by, 45
  br i1 %by_ok, label %emit_do, label %exit

emit_do:
  %esb16 = shl i32 %tid, 4
  %esb32 = shl i32 %tid, 5
  %esb4 = shl i32 %tid, 2
  %p_fbs = getelementptr [64 x float], ptr addrspace(3) @s_rval, i32 0, i32 %esb16
  %p_fbk = getelementptr [64 x i32], ptr addrspace(3) @s_ridx, i32 0, i32 %esb16
  %fbsn = load float, ptr addrspace(3) %p_fbs, align 4
  %fbk = load i32, ptr addrspace(3) %p_fbk, align 4

  %pm_tex = getelementptr [16 x float], ptr addrspace(3) @s_sbmeta, i32 0, i32 %esb4
  %esb4_1 = or i32 %esb4, 1
  %esb4_2 = or i32 %esb4, 2
  %pm_zd = getelementptr [16 x float], ptr addrspace(3) @s_sbmeta, i32 0, i32 %esb4_1
  %pm_pk = getelementptr [16 x float], ptr addrspace(3) @s_sbmeta, i32 0, i32 %esb4_2
  %tex = load float, ptr addrspace(3) %pm_tex, align 4
  %zdiff = load float, ptr addrspace(3) %pm_zd, align 4
  %peak = load float, ptr addrspace(3) %pm_pk, align 4

  %psb_mv2 = getelementptr [8 x i32], ptr addrspace(3) @s_pk32, i32 0, i32 %tid
  %mv16_pk = load i32, ptr addrspace(3) %psb_mv2, align 4
  %evx16p = and i32 %mv16_pk, 255
  %evy16p = lshr i32 %mv16_pk, 8
  %evx16 = add i32 %evx16p, -16
  %evy16 = add i32 %evy16p, -16
  %evx0 = shl i32 %evx16, 2
  %evy0 = shl i32 %evy16, 2

  ; Parabolic subpixel refinement on 5x5 @s_fsad[esb32 + 0..24]
  %efmul = mul i32 %fbk, 13108
  %efyi = lshr i32 %efmul, 16
  %efyi5 = mul i32 %efyi, 5
  %efxi = sub i32 %fbk, %efyi5
  %inx1 = icmp ugt i32 %efxi, 0
  %inx2 = icmp ult i32 %efxi, 4
  %inx_p = and i1 %inx1, %inx2
  %iny1 = icmp ugt i32 %efyi, 0
  %iny2 = icmp ult i32 %efyi, 4
  %iny_p = and i1 %iny1, %iny2
  %xl_d = select i1 %inx_p, i32 -1, i32 0
  %xr_d = select i1 %inx_p, i32 1, i32 0
  %yl_d = select i1 %iny_p, i32 -5, i32 0
  %yr_d = select i1 %iny_p, i32 5, i32 0
  %k_c = add i32 %esb32, %fbk
  %k_xl = add i32 %k_c, %xl_d
  %k_xr = add i32 %k_c, %xr_d
  %k_yl = add i32 %k_c, %yl_d
  %k_yr = add i32 %k_c, %yr_d
  %pxl = getelementptr [128 x float], ptr addrspace(3) @s_fsad, i32 0, i32 %k_xl
  %pxr = getelementptr [128 x float], ptr addrspace(3) @s_fsad, i32 0, i32 %k_xr
  %pyl = getelementptr [128 x float], ptr addrspace(3) @s_fsad, i32 0, i32 %k_yl
  %pyr = getelementptr [128 x float], ptr addrspace(3) @s_fsad, i32 0, i32 %k_yr
  %sxl = load float, ptr addrspace(3) %pxl, align 4
  %sxr = load float, ptr addrspace(3) %pxr, align 4
  %syl = load float, ptr addrspace(3) %pyl, align 4
  %syr = load float, ptr addrspace(3) %pyr, align 4
  %subx0 = call float @para1d(float %sxl, float %fbsn, float %sxr)
  %suby0 = call float @para1d(float %syl, float %fbsn, float %syr)
  %subx = select i1 %inx_p, float %subx0, float 0.0
  %suby = select i1 %iny_p, float %suby0, float 0.0

  %dfx = add i32 %efxi, -2
  %dfy = add i32 %efyi, -2
  %vxf_i = add i32 %evx0, %dfx
  %vyf_i = add i32 %evy0, %dfy
  %vxf_f = sitofp i32 %vxf_i to float
  %vyf_f = sitofp i32 %vyf_i to float
  %ux4 = fadd float %vxf_f, %subx
  %uy4 = fadd float %vyf_f, %suby
  %u_px = fmul float %ux4, 4.0
  %v_px = fmul float %uy4, 4.0

  ; Border check on 480x270
  %ebx6 = mul i32 %ex_bx, 6
  %eby6 = mul i32 %ex_by, 6
  %ax_min = add i32 %ebx6, %vxf_i
  %ax_max = add i32 %ax_min, 5
  %ay_min = add i32 %eby6, %vyf_i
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
  %px24 = mul i32 %ex_bx, 24
  %py24 = mul i32 %ex_by, 24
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
  %pok_v = fcmp ogt float %peak, 0x3FF19999A0000000
  %pok_f = fcmp ogt float %peak, 0x3FF0A3D700000000
  %sok_v = fcmp olt float %fbsn, 0x3FC70A3D80000000
  %flow_01 = and i1 %b_ok, %tok_v
  %flow_23 = and i1 %pok_f, %sok_v
  %flow_ok = and i1 %flow_01, %flow_23

  %v01 = and i1 %b_ok, %zfin
  %v23 = and i1 %z_flat, %tok_v
  %v45 = and i1 %pok_v, %sok_v
  %v0123 = and i1 %v01, %v23
  %valid = and i1 %v0123, %v45
  %w_pos = fadd float 1.0, %zdiff
  %w_flw = select i1 %flow_ok, float -1.0, float 0.0
  %w_out = select i1 %valid, float %w_pos, float %w_flw

  %out0 = insertelement <4 x float> undef, float %u_px, i32 0
  %out1 = insertelement <4 x float> %out0, float %v_px, i32 1
  %out2 = insertelement <4 x float> %out1, float %rho, i32 2
  %out3 = insertelement <4 x float> %out2, float %w_out, i32 3
  %bidx = mul i32 %ex_by, 80
  %bidx2 = add i32 %bidx, %ex_bx
  %boff = shl i32 %bidx2, 4
  call void @llvm.amdgcn.raw.buffer.store.v4f32(<4 x float> %out3, <4 x i32> %vsmp, i32 %boff, i32 0, i32 0)
  br label %exit

exit:
  ret void
}

attributes #0 = { "amdgpu-flat-work-group-size"="64,64" "amdgpu-waves-per-eu"="8,8" "denormal-fp-math-f32"="preserve-sign,preserve-sign" }
!0 = !{}
