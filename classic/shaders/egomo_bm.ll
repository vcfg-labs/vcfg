; user_sgprs=2
; tgid_y=1
; EGOMO pass 2 (egomo_bm): 2x2-quad tiled coarse-to-fine (L16 -> L4) static-world block matcher.
; Dispatch (40, 23) = 920 groups of 64 lanes. Each group processes a 2x2 quad of 24x24 px blocks (4 sub-blocks x 16 lanes):
;   1) L16 (120x68, 1 px = 16 display px, NO blurry L32 lock): coalesced aligned-i32 preload of the shared 36x36 A16
;      search tile into LDS (324 dwords in 6 passes of 64 lanes, 0 byte loads). Each sub-block evaluates ALL 32x32 = 1024
;      full-resolution L16 offsets (dx, dy in [-15..+16], [-240..+256] display px) in 32 LDS passes using a 4x3 sliding
;      zero-mean SAD window + 0.00025*manhattan penalty and exact 1024-cell non-adjacent s2 uniqueness ratio.
;   2) L4 (480x270, 1 px = 4 display px): reuses @s_a16 LDS for coalesced aligned-i32 preload of 12x12 B4, 12x12 A4_zero,
;      and four 10x10 A4 tiles; each sub-block evaluates 5x5 = 25 offsets purely in LDS + parabolic subpixel + 2x2 Z32F
;      flatness & peak > 1.12. Emits w > 1.0 for valid static blocks or w = 0.0.
; Pure 7-bit ASCII, own code (MIT), 0 fdiv / 0 sqrt / 0 scratch / 0 i8 loads, <= 24 VGPRs, < 16 KB LDS.
; table (CV_EGO_TAB): +0x40 T# Z, +0x70 {zrev, seq, fx, fy}, +0x80 V# A4_y, +0x90 V# B4_y,
;                     +0xA0 V# A16_y, +0xB0 V# B16_y, +0xC0 V# ego_samp
target triple = "amdgcn--"
declare <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 immarg, i32, i32, <8 x i32>, i32 immarg, i32 immarg)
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

; Stage 1 uses @s_a16[0..1331] (36x37 stride-37 A16 tile); Stage 2 reuses @s_a16 for:
;   [0..191]   = B4 12x12 (stride 13)
;   [192..383] = A4_zero 12x12 (stride 13)
;   [384..863] = A4 4 x 10x10 sub-block tiles (4 x 120, stride 12)
;   [960..1087]= fsad (4 x 32)
@s_a16    = internal addrspace(3) global [1440 x float] undef, align 16
@s_c2048  = internal addrspace(3) global [2048 x i32] undef, align 16
@s_b16z   = internal addrspace(3) global [48 x float] undef, align 16
@s_rkv    = internal addrspace(3) global [128 x i32] undef, align 16
@s_rval   = internal addrspace(3) global [64 x float] undef, align 16
@s_pk16   = internal addrspace(3) global [16 x i32] undef, align 16
@s_sbmeta = internal addrspace(3) global [16 x float] undef, align 16
@s_vzero  = internal addrspace(3) global i32 undef, align 4

define internal i32 @vbar(i32 %x) alwaysinline {
  %z = load volatile i32, ptr addrspace(3) @s_vzero, align 4
  %r = or i32 %x, %z
  ret i32 %r
}

define internal float @ld_u8_via_i32(<4 x i32> %v, i32 %x, i32 %y, i32 %w, i32 %hm1, i32 %wm1) alwaysinline {
  %xc0 = call i32 @llvm.smax.i32(i32 %x, i32 0)
  %xc = call i32 @llvm.smin.i32(i32 %xc0, i32 %wm1)
  %yc0 = call i32 @llvm.smax.i32(i32 %y, i32 0)
  %yc = call i32 @llvm.smin.i32(i32 %yc0, i32 %hm1)
  %row = mul i32 %yc, %w
  %off = add i32 %row, %xc
  %al = and i32 %off, -4
  %rem = and i32 %off, 3
  %sh = shl i32 %rem, 3
  %dw = call i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32> %v, i32 %al, i32 0, i32 0)
  %bs = lshr i32 %dw, %sh
  %u = and i32 %bs, 255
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

; Evaluate TWO adjacent horizontal 3x3 zero-mean L16 SADs at (tx0, ty) and (tx0+1, ty) from @s_a16 (stride 37)
; using a shared 4x3 sliding window (12 LDS reads instead of 18!).
define internal <2 x float> @eval16_pair_lds(i32 %tx0, i32 %ty, i32 %sb12) alwaysinline {
entry:
  %r0 = mul i32 %ty, 37
  %i0 = add i32 %r0, %tx0
  br label %sum_loop

sum_loop:
  %kr = phi i32 [ 0, %entry ], [ %krn, %sum_loop ]
  %as0 = phi float [ 0.0, %entry ], [ %as0n, %sum_loop ]
  %as1 = phi float [ 0.0, %entry ], [ %as1n, %sum_loop ]
  %ro = mul i32 %kr, 37
  %ir0 = add i32 %i0, %ro
  %ir1 = add i32 %ir0, 1
  %ir2 = add i32 %ir0, 2
  %ir3 = add i32 %ir0, 3
  %p0 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %ir0
  %p1 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %ir1
  %p2 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %ir2
  %p3 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %ir3
  %v0 = load float, ptr addrspace(3) %p0, align 4
  %v1 = load float, ptr addrspace(3) %p1, align 4
  %v2 = load float, ptr addrspace(3) %p2, align 4
  %v3 = load float, ptr addrspace(3) %p3, align 4
  %mid = fadd float %v1, %v2
  %s0 = fadd float %v0, %mid
  %s1 = fadd float %mid, %v3
  %as0n = fadd float %as0, %s0
  %as1n = fadd float %as1, %s1
  %krn = add i32 %kr, 1
  %ms = icmp ult i32 %krn, 3
  br i1 %ms, label %sum_loop, label %sad_init, !llvm.loop !1

sad_init:
  %amn0 = fmul float %as0n, 0x3FBC71C720000000
  %amn1 = fmul float %as1n, 0x3FBC71C720000000
  br label %sad_loop

sad_loop:
  %dr = phi i32 [ 0, %sad_init ], [ %drn, %sad_loop ]
  %sd0 = phi float [ 0.0, %sad_init ], [ %sd0n, %sad_loop ]
  %sd1 = phi float [ 0.0, %sad_init ], [ %sd1n, %sad_loop ]
  %dro = mul i32 %dr, 37
  %ar0 = add i32 %i0, %dro
  %ar1 = add i32 %ar0, 1
  %ar2 = add i32 %ar0, 2
  %ar3 = add i32 %ar0, 3
  %qa0 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %ar0
  %qa1 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %ar1
  %qa2 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %ar2
  %qa3 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %ar3
  %a0 = load float, ptr addrspace(3) %qa0, align 4
  %a1 = load float, ptr addrspace(3) %qa1, align 4
  %a2 = load float, ptr addrspace(3) %qa2, align 4
  %a3 = load float, ptr addrspace(3) %qa3, align 4
  %dr3 = mul i32 %dr, 3
  %br0 = add i32 %sb12, %dr3
  %br1 = add i32 %br0, 1
  %br2 = add i32 %br0, 2
  %qb0 = getelementptr [48 x float], ptr addrspace(3) @s_b16z, i32 0, i32 %br0
  %qb1 = getelementptr [48 x float], ptr addrspace(3) @s_b16z, i32 0, i32 %br1
  %qb2 = getelementptr [48 x float], ptr addrspace(3) @s_b16z, i32 0, i32 %br2
  %b0 = load float, ptr addrspace(3) %qb0, align 4
  %b1 = load float, ptr addrspace(3) %qb1, align 4
  %b2 = load float, ptr addrspace(3) %qb2, align 4

  %d00 = fsub float %a0, %amn0
  %e00 = fsub float %d00, %b0
  %f00 = call float @llvm.fabs.f32(float %e00)
  %d01 = fsub float %a1, %amn0
  %e01 = fsub float %d01, %b1
  %f01 = call float @llvm.fabs.f32(float %e01)
  %d02 = fsub float %a2, %amn0
  %e02 = fsub float %d02, %b2
  %f02 = call float @llvm.fabs.f32(float %e02)
  %q0a = fadd float %f00, %f01
  %q0b = fadd float %q0a, %f02
  %sd0n = fadd float %sd0, %q0b

  %d10 = fsub float %a1, %amn1
  %e10 = fsub float %d10, %b0
  %f10 = call float @llvm.fabs.f32(float %e10)
  %d11 = fsub float %a2, %amn1
  %e11 = fsub float %d11, %b1
  %f11 = call float @llvm.fabs.f32(float %e11)
  %d12 = fsub float %a3, %amn1
  %e12 = fsub float %d12, %b2
  %f12 = call float @llvm.fabs.f32(float %e12)
  %q1a = fadd float %f10, %f11
  %q1b = fadd float %q1a, %f12
  %sd1n = fadd float %sd1, %q1b

  %drn = add i32 %dr, 1
  %md = icmp ult i32 %drn, 3
  br i1 %md, label %sad_loop, label %done, !llvm.loop !1

done:
  %n0 = fmul float %sd0n, 0x3FBC71C720000000
  %n1 = fmul float %sd1n, 0x3FBC71C720000000
  %rv0 = insertelement <2 x float> undef, float %n0, i32 0
  %rv1 = insertelement <2 x float> %rv0, float %n1, i32 1
  ret <2 x float> %rv1
}

; Race-free 16-lane min reduction per sub-block using single interleaved @s_rkv [128 x i32]
define internal void @reduce16_min_idx(i32 %tid, float %val, i32 %idx) alwaysinline {
entry:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  %lt = and i32 %tid, 15
  %t2 = shl i32 %tid, 1
  %t2_1 = or i32 %t2, 1
  %pv = getelementptr [128 x i32], ptr addrspace(3) @s_rkv, i32 0, i32 %t2
  %pi = getelementptr [128 x i32], ptr addrspace(3) @s_rkv, i32 0, i32 %t2_1
  %vbits = bitcast float %val to i32
  store i32 %vbits, ptr addrspace(3) %pv, align 8
  store i32 %idx, ptr addrspace(3) %pi, align 4
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  %in4 = icmp ult i32 %lt, 4
  br i1 %in4, label %s1_do, label %s1_sync
s1_do:
  br label %s1_loop
s1_loop:
  %k1 = phi i32 [ 1, %s1_do ], [ %k1n, %s1_loop ]
  %mv1 = phi float [ %val, %s1_do ], [ %mv1n, %s1_loop ]
  %mi1 = phi i32 [ %idx, %s1_do ], [ %mi1n, %s1_loop ]
  %sh1 = shl i32 %k1, 3
  %o1 = add i32 %t2, %sh1
  %o1_1 = or i32 %o1, 1
  %qv1 = getelementptr [128 x i32], ptr addrspace(3) @s_rkv, i32 0, i32 %o1
  %qi1 = getelementptr [128 x i32], ptr addrspace(3) @s_rkv, i32 0, i32 %o1_1
  %cv1_i = load i32, ptr addrspace(3) %qv1, align 8
  %cv1 = bitcast i32 %cv1_i to float
  %ci1 = load i32, ptr addrspace(3) %qi1, align 4
  %lt1 = fcmp olt float %cv1, %mv1
  %eq1 = fcmp oeq float %cv1, %mv1
  %id1 = icmp ult i32 %ci1, %mi1
  %tb1 = and i1 %eq1, %id1
  %wn1 = or i1 %lt1, %tb1
  %mv1n = select i1 %wn1, float %cv1, float %mv1
  %mi1n = select i1 %wn1, i32 %ci1, i32 %mi1
  %k1n = add i32 %k1, 1
  %mk1 = icmp ult i32 %k1n, 4
  br i1 %mk1, label %s1_loop, label %s1_st, !llvm.loop !1
s1_st:
  %mv1_b = bitcast float %mv1n to i32
  store i32 %mv1_b, ptr addrspace(3) %pv, align 8
  store i32 %mi1n, ptr addrspace(3) %pi, align 4
  br label %s1_sync
s1_sync:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  %is0 = icmp eq i32 %lt, 0
  br i1 %is0, label %s2_do, label %s2_done
s2_do:
  %b0_i = load i32, ptr addrspace(3) %pv, align 8
  %b0_f = bitcast i32 %b0_i to float
  %bi0 = load i32, ptr addrspace(3) %pi, align 4
  br label %s2_loop
s2_loop:
  %k2 = phi i32 [ 1, %s2_do ], [ %k2n, %s2_loop ]
  %mv2 = phi float [ %b0_f, %s2_do ], [ %mv2n, %s2_loop ]
  %mi2 = phi i32 [ %bi0, %s2_do ], [ %mi2n, %s2_loop ]
  %sh2 = shl i32 %k2, 1
  %o2 = add i32 %t2, %sh2
  %o2_1 = or i32 %o2, 1
  %qv2 = getelementptr [128 x i32], ptr addrspace(3) @s_rkv, i32 0, i32 %o2
  %qi2 = getelementptr [128 x i32], ptr addrspace(3) @s_rkv, i32 0, i32 %o2_1
  %cv2_i = load i32, ptr addrspace(3) %qv2, align 8
  %cv2 = bitcast i32 %cv2_i to float
  %ci2 = load i32, ptr addrspace(3) %qi2, align 4
  %lt2 = fcmp olt float %cv2, %mv2
  %eq2 = fcmp oeq float %cv2, %mv2
  %id2 = icmp ult i32 %ci2, %mi2
  %tb2 = and i1 %eq2, %id2
  %wn2 = or i1 %lt2, %tb2
  %mv2n = select i1 %wn2, float %cv2, float %mv2
  %mi2n = select i1 %wn2, i32 %ci2, i32 %mi2
  %k2n = add i32 %k2, 1
  %mk2 = icmp ult i32 %k2n, 4
  br i1 %mk2, label %s2_loop, label %s2_st, !llvm.loop !1
s2_st:
  %mv2_b = bitcast float %mv2n to i32
  store i32 %mv2_b, ptr addrspace(3) %pv, align 8
  store i32 %mi2n, ptr addrspace(3) %pi, align 4
  br label %s2_done
s2_done:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  ret void
}

define internal void @s1_l16(ptr addrspace(4) %tbl, i32 %gx, i32 %gy, i32 %tid) alwaysinline {
entry:
  %pa16 = getelementptr i8, ptr addrspace(4) %tbl, i64 160
  %va16 = load <4 x i32>, ptr addrspace(4) %pa16, align 16, !invariant.load !0
  %pb16 = getelementptr i8, ptr addrspace(4) %tbl, i64 176
  %vb16 = load <4 x i32>, ptr addrspace(4) %pb16, align 16, !invariant.load !0

  %is0 = icmp eq i32 %tid, 0
  br i1 %is0, label %init_vz, label %init_vz_done
init_vz:
  store i32 0, ptr addrspace(3) @s_vzero, align 4
  br label %init_vz_done
init_vz_done:
  %cx16_0 = mul i32 %gx, 3
  %cy16_0 = mul i32 %gy, 3
  %x16_min = add i32 %cx16_0, -16
  %y16_min = add i32 %cy16_0, -16
  br label %a16_pre_loop

a16_pre_loop:
  %gi16 = phi i32 [ %tid, %init_vz_done ], [ %gi16n, %a16_pre_nx ]
  %in324 = icmp ult i32 %gi16, 324
  br i1 %in324, label %a16_pre_do, label %b16_pre
a16_pre_do:
  ; gi16 in 0..323: ry36 = (gi16 * 7282) >> 16 == gi16 / 9 exact!
  %gm9 = mul i32 %gi16, 7282
  %ry36 = lshr i32 %gm9, 16
  %ry36_9 = mul i32 %ry36, 9
  %gc9 = sub i32 %gi16, %ry36_9
  %rx36 = shl i32 %gc9, 2
  %ax0 = add i32 %x16_min, %rx36
  %ay0 = add i32 %y16_min, %ry36
  %ay_c0 = call i32 @llvm.smax.i32(i32 %ay0, i32 0)
  %ay_c = call i32 @llvm.smin.i32(i32 %ay_c0, i32 67)
  %lds_r = mul i32 %ry36, 37
  %lds_i0 = add i32 %lds_r, %rx36
  %x_in0 = icmp sge i32 %ax0, 0
  %x_in1 = icmp sle i32 %ax0, 116
  %x_fast = and i1 %x_in0, %x_in1
  br i1 %x_fast, label %a16_fast4, label %a16_clamp4

a16_fast4:
  %r16_off = mul i32 %ay_c, 120
  %o16_0 = add i32 %r16_off, %ax0
  %al16_0 = and i32 %o16_0, -4
  %rm16 = and i32 %o16_0, 3
  %dw16_0 = call i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32> %va16, i32 %al16_0, i32 0, i32 0)
  %is_al16 = icmp eq i32 %rm16, 0
  br i1 %is_al16, label %a16_unpk4, label %a16_ld_hi
a16_ld_hi:
  %al16_1 = add i32 %al16_0, 4
  %dw16_1 = call i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32> %va16, i32 %al16_1, i32 0, i32 0)
  %sh_lo = shl i32 %rm16, 3
  %sh_hi = sub i32 32, %sh_lo
  %part_lo = lshr i32 %dw16_0, %sh_lo
  %part_hi = shl i32 %dw16_1, %sh_hi
  %dw16_m = or i32 %part_lo, %part_hi
  br label %a16_unpk4
a16_unpk4:
  %dw16 = phi i32 [ %dw16_0, %a16_fast4 ], [ %dw16_m, %a16_ld_hi ]
  %u16_0 = and i32 %dw16, 255
  %d16_s1 = lshr i32 %dw16, 8
  %u16_1 = and i32 %d16_s1, 255
  %d16_s2 = lshr i32 %dw16, 16
  %u16_2 = and i32 %d16_s2, 255
  %u16_3 = lshr i32 %dw16, 24
  %f16_0r = uitofp i32 %u16_0 to float
  %f16_1r = uitofp i32 %u16_1 to float
  %f16_2r = uitofp i32 %u16_2 to float
  %f16_3r = uitofp i32 %u16_3 to float
  %f16_0 = fmul float %f16_0r, 0x3F70101020000000
  %f16_1 = fmul float %f16_1r, 0x3F70101020000000
  %f16_2 = fmul float %f16_2r, 0x3F70101020000000
  %f16_3 = fmul float %f16_3r, 0x3F70101020000000
  br label %a16_st4

a16_clamp4:
  %ax1 = add i32 %ax0, 1
  %ax2 = add i32 %ax0, 2
  %ax3 = add i32 %ax0, 3
  %fc_0 = call float @ld_u8_via_i32(<4 x i32> %va16, i32 %ax0, i32 %ay_c, i32 120, i32 67, i32 119)
  %fc_1 = call float @ld_u8_via_i32(<4 x i32> %va16, i32 %ax1, i32 %ay_c, i32 120, i32 67, i32 119)
  %fc_2 = call float @ld_u8_via_i32(<4 x i32> %va16, i32 %ax2, i32 %ay_c, i32 120, i32 67, i32 119)
  %fc_3 = call float @ld_u8_via_i32(<4 x i32> %va16, i32 %ax3, i32 %ay_c, i32 120, i32 67, i32 119)
  br label %a16_st4

a16_st4:
  %sv0 = phi float [ %f16_0, %a16_unpk4 ], [ %fc_0, %a16_clamp4 ]
  %sv1 = phi float [ %f16_1, %a16_unpk4 ], [ %fc_1, %a16_clamp4 ]
  %sv2 = phi float [ %f16_2, %a16_unpk4 ], [ %fc_2, %a16_clamp4 ]
  %sv3 = phi float [ %f16_3, %a16_unpk4 ], [ %fc_3, %a16_clamp4 ]
  %lds_i1 = add i32 %lds_i0, 1
  %lds_i2 = add i32 %lds_i0, 2
  %lds_i3 = add i32 %lds_i0, 3
  %p16_0 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %lds_i0
  %p16_1 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %lds_i1
  %p16_2 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %lds_i2
  %p16_3 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %lds_i3
  store float %sv0, ptr addrspace(3) %p16_0, align 4
  store float %sv1, ptr addrspace(3) %p16_1, align 4
  store float %sv2, ptr addrspace(3) %p16_2, align 4
  store float %sv3, ptr addrspace(3) %p16_3, align 4
  br label %a16_pre_nx
a16_pre_nx:
  %gi16n = add i32 %gi16, 64
  br label %a16_pre_loop

b16_pre:
  %sb = lshr i32 %tid, 4
  %lt = and i32 %tid, 15
  %sbx = and i32 %sb, 1
  %sby = lshr i32 %sb, 1
  %sbx2 = shl i32 %sbx, 1
  %sby2 = shl i32 %sby, 1
  %cx16 = add i32 %cx16_0, %sbx2
  %cy16 = add i32 %cy16_0, %sby2
  %sb12 = mul i32 %sb, 12
  %in9 = icmp ult i32 %lt, 9
  br i1 %in9, label %b16_ld, label %b16_sync1
b16_ld:
  %bm9 = mul i32 %lt, 21846
  %br3 = lshr i32 %bm9, 16
  %br3_3 = mul i32 %br3, 3
  %bc3 = sub i32 %lt, %br3_3
  %bdx = add i32 %bc3, -1
  %bdy = add i32 %br3, -1
  %bqx16 = add i32 %cx16, %bdx
  %bqy16 = add i32 %cy16, %bdy
  %vb16_f = call float @ld_u8_via_i32(<4 x i32> %vb16, i32 %bqx16, i32 %bqy16, i32 120, i32 67, i32 119)
  %b16_i = add i32 %sb12, %lt
  %pb16_s = getelementptr [48 x float], ptr addrspace(3) @s_b16z, i32 0, i32 %b16_i
  store float %vb16_f, ptr addrspace(3) %pb16_s, align 4
  br label %b16_sync1

b16_sync1:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  %is_lt0_b16 = icmp eq i32 %lt, 0
  br i1 %is_lt0_b16, label %b16_zm, label %b16_sync2
b16_zm:
  br label %b16_zsum
b16_zsum:
  %zi = phi i32 [ 0, %b16_zm ], [ %zin, %b16_zsum ]
  %zsum = phi float [ 0.0, %b16_zm ], [ %zsumn, %b16_zsum ]
  %zbi = add i32 %sb12, %zi
  %pzb = getelementptr [48 x float], ptr addrspace(3) @s_b16z, i32 0, i32 %zbi
  %zbv = load float, ptr addrspace(3) %pzb, align 4
  %zsumn = fadd float %zsum, %zbv
  %zin = add i32 %zi, 1
  %zm9 = icmp ult i32 %zin, 9
  br i1 %zm9, label %b16_zsum, label %b16_zsub_init
b16_zsub_init:
  %bmn = fmul float %zsumn, 0x3FBC71C720000000
  br label %b16_zsub
b16_zsub:
  %zsi = phi i32 [ 0, %b16_zsub_init ], [ %zsin, %b16_zsub ]
  %zsbi = add i32 %sb12, %zsi
  %pzsb = getelementptr [48 x float], ptr addrspace(3) @s_b16z, i32 0, i32 %zsbi
  %zsv = load float, ptr addrspace(3) %pzsb, align 4
  %zsd = fsub float %zsv, %bmn
  store float %zsd, ptr addrspace(3) %pzsb, align 4
  %zsin = add i32 %zsi, 1
  %zsm9 = icmp ult i32 %zsin, 9
  br i1 %zsm9, label %b16_zsub, label %b16_sync2

b16_sync2:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  ; Full 32x32 = 1024 L16 offset search per sub-block:
  ; Each lane lt (0..15) evaluates kx0 = 2*lt and kx1 = 2*lt + 1 across ky = 0..31 (dx, dy in [-15..+16])!
  %tid_s1 = call i32 @vbar(i32 %tid)
  %sb_s1 = lshr i32 %tid_s1, 4
  %lt_s1 = and i32 %tid_s1, 15
  %sbx_s1 = and i32 %sb_s1, 1
  %sby_s1 = lshr i32 %sb_s1, 1
  %sbx2_s1 = shl i32 %sbx_s1, 1
  %sby2_s1 = shl i32 %sby_s1, 1
  %kx0 = shl i32 %lt_s1, 1
  %kx1 = or i32 %kx0, 1
  %dx0 = add i32 %kx0, -15
  %dx1 = add i32 %kx1, -15
  %adx0 = call i32 @llvm.abs.i32(i32 %dx0, i1 false)
  %adx1 = call i32 @llvm.abs.i32(i32 %dx1, i1 false)
  %tx0_s1 = add i32 %sbx2_s1, %kx0
  %sb12_s1 = mul i32 %sb_s1, 12
  %sb512 = shl i32 %sb_s1, 9
  br label %c16_loop

c16_loop:
  %ky = phi i32 [ 0, %b16_sync2 ], [ %kyn, %c16_loop ]
  %cb_s = phi float [ 1000.0, %b16_sync2 ], [ %cb_sn, %c16_loop ]
  %cb_r = phi float [ 1000.0, %b16_sync2 ], [ %cb_rn, %c16_loop ]
  %cb_k = phi i32 [ 495, %b16_sync2 ], [ %cb_kn, %c16_loop ]

  %dy = add i32 %ky, -15
  %ady = call i32 @llvm.abs.i32(i32 %dy, i1 false)
  %ty_s1 = add i32 %sby2_s1, %ky
  %pair = call <2 x float> @eval16_pair_lds(i32 %tx0_s1, i32 %ty_s1, i32 %sb12_s1)
  %raw0 = extractelement <2 x float> %pair, i32 0
  %raw1 = extractelement <2 x float> %pair, i32 1

  ; Pack {raw0, raw1} as two 16-bit fixed-point uint16s (scale 32768.0, step 3.05e-5) in @s_c2048[sb*512 + ky*16 + lt]
  %q0_f0 = fmul float %raw0, 32768.0
  %q1_f0 = fmul float %raw1, 32768.0
  %q0_f = fadd float %q0_f0, 0.5
  %q1_f = fadd float %q1_f0, 0.5
  %q0_u = fptoui float %q0_f to i32
  %q1_u = fptoui float %q1_f to i32
  %q1_s = shl i32 %q1_u, 16
  %hpk = or i32 %q0_u, %q1_s
  %ky16 = shl i32 %ky, 4
  %c_off0 = add i32 %sb512, %ky16
  %c_idx = add i32 %c_off0, %lt_s1
  %pc2048 = getelementptr [2048 x i32], ptr addrspace(3) @s_c2048, i32 0, i32 %c_idx
  store i32 %hpk, ptr addrspace(3) %pc2048, align 4

  %mh0 = add i32 %adx0, %ady
  %mhf0 = uitofp i32 %mh0 to float
  %pen0 = fmul float %mhf0, 0x3F30624DE0000000
  %sc0 = fadd float %raw0, %pen0
  %ky32 = shl i32 %ky, 5
  %k0 = add i32 %ky32, %kx0
  %w0 = fcmp olt float %sc0, %cb_s
  %cb_s1 = select i1 %w0, float %sc0, float %cb_s
  %cb_r1 = select i1 %w0, float %raw0, float %cb_r
  %cb_k1 = select i1 %w0, i32 %k0, i32 %cb_k

  %mh1 = add i32 %adx1, %ady
  %mhf1 = uitofp i32 %mh1 to float
  %pen1 = fmul float %mhf1, 0x3F30624DE0000000
  %sc1 = fadd float %raw1, %pen1
  %k1 = or i32 %k0, 1
  %w1 = fcmp olt float %sc1, %cb_s1
  %cb_sn = select i1 %w1, float %sc1, float %cb_s1
  %cb_rn = select i1 %w1, float %raw1, float %cb_r1
  %cb_kn = select i1 %w1, i32 %k1, i32 %cb_k1

  %kyn = add i32 %ky, 1
  %mc32 = icmp ult i32 %kyn, 32
  br i1 %mc32, label %c16_loop, label %c16_red, !llvm.loop !1

c16_red:
  ; Save exact f32 raw SAD of lane's winner in @s_rval[tid], tag idx = (cb_kn << 6) | tid
  %prw_ln = getelementptr [64 x float], ptr addrspace(3) @s_rval, i32 0, i32 %tid_s1
  store float %cb_rn, ptr addrspace(3) %prw_ln, align 4
  %k_sh6 = shl i32 %cb_kn, 6
  %k_tag = or i32 %k_sh6, %tid_s1
  call void @reduce16_min_idx(i32 %tid_s1, float %cb_sn, i32 %k_tag)

  %tid_ex = call i32 @vbar(i32 %tid_s1)
  %sb_ex = lshr i32 %tid_ex, 4
  %lt_ex = and i32 %tid_ex, 15
  %sb512_ex = shl i32 %sb_ex, 9
  %sb_kv0_ex = shl i32 %sb_ex, 5
  %sb_kv1_ex = or i32 %sb_kv0_ex, 1
  %ppk_tag = getelementptr [128 x i32], ptr addrspace(3) @s_rkv, i32 0, i32 %sb_kv1_ex
  %win_tag = load i32, ptr addrspace(3) %ppk_tag, align 4
  %win_ln = and i32 %win_tag, 63
  %pk1_k = lshr i32 %win_tag, 6
  %ps1_f = getelementptr [64 x float], ptr addrspace(3) @s_rval, i32 0, i32 %win_ln
  %s1_best = load float, ptr addrspace(3) %ps1_f, align 4

  %wkx = and i32 %pk1_k, 31
  %wky = lshr i32 %pk1_k, 5
  %ekx0 = shl i32 %lt_ex, 1
  %ekx1 = or i32 %ekx0, 1
  %ddx0 = sub i32 %ekx0, %wkx
  %ddx1 = sub i32 %ekx1, %wkx
  %addx0 = call i32 @llvm.abs.i32(i32 %ddx0, i1 false)
  %addx1 = call i32 @llvm.abs.i32(i32 %ddx1, i1 false)
  %far_x0 = icmp ugt i32 %addx0, 1
  %far_x1 = icmp ugt i32 %addx1, 1
  br label %s2_loop

s2_loop:
  %ky_e = phi i32 [ 0, %c16_red ], [ %ky_en, %s2_loop ]
  %s2_e = phi float [ 1000.0, %c16_red ], [ %s2_en, %s2_loop ]
  %ddy_e = sub i32 %ky_e, %wky
  %addy_e = call i32 @llvm.abs.i32(i32 %ddy_e, i1 false)
  %far_y = icmp ugt i32 %addy_e, 1
  %far0 = or i1 %far_x0, %far_y
  %far1 = or i1 %far_x1, %far_y

  %kye16 = shl i32 %ky_e, 4
  %ce_off = add i32 %sb512_ex, %kye16
  %ce_idx = add i32 %ce_off, %lt_ex
  %pce = getelementptr [2048 x i32], ptr addrspace(3) @s_c2048, i32 0, i32 %ce_idx
  %hpk_e = load i32, ptr addrspace(3) %pce, align 4
  %ue0 = and i32 %hpk_e, 65535
  %ue1 = lshr i32 %hpk_e, 16
  %fe0_r = uitofp i32 %ue0 to float
  %fe1_r = uitofp i32 %ue1 to float
  %fe0 = fmul float %fe0_r, 0.000030517578125
  %fe1 = fmul float %fe1_r, 0.000030517578125
  %se0 = select i1 %far0, float %fe0, float 1000.0
  %se1 = select i1 %far1, float %fe1, float 1000.0
  %sm01 = call float @llvm.minnum.f32(float %se0, float %se1)
  %s2_en = call float @llvm.minnum.f32(float %s2_e, float %sm01)

  %ky_en = add i32 %ky_e, 1
  %me32 = icmp ult i32 %ky_en, 32
  br i1 %me32, label %s2_loop, label %s2_red, !llvm.loop !1

s2_red:
  call void @reduce16_min_idx(i32 %tid_ex, float %s2_en, i32 0)
  %psb_s2 = getelementptr [128 x i32], ptr addrspace(3) @s_rkv, i32 0, i32 %sb_kv0_ex
  %sb_s2_i = load i32, ptr addrspace(3) %psb_s2, align 8
  %sb_s2 = bitcast i32 %sb_s2_i to float
  %den_pk = fadd float %s1_best, 0x3F50624DE0000000
  %inv_pk = call float @llvm.amdgcn.rcp.f32(float %den_pk)
  %peak_sb = fmul float %sb_s2, %inv_pk

  %is_lt0_s1 = icmp eq i32 %lt_ex, 0
  br i1 %is_lt0_s1, label %st_pk_early, label %s2_l4_pre
st_pk_early:
  %sb4_e = shl i32 %sb_ex, 2
  %sb4_e2 = or i32 %sb4_e, 2
  %pm2_e = getelementptr [16 x float], ptr addrspace(3) @s_sbmeta, i32 0, i32 %sb4_e2
  store float %peak_sb, ptr addrspace(3) %pm2_e, align 4
  %psb_pke = getelementptr [16 x i32], ptr addrspace(3) @s_pk16, i32 0, i32 %sb_ex
  store i32 %pk1_k, ptr addrspace(3) %psb_pke, align 4
  br label %s2_l4_pre

s2_l4_pre:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  ret void
}

define amdgpu_cs void @main(ptr addrspace(4) inreg %tbl, i32 inreg %gx, i32 inreg %gy, i32 %tid_0) #0 {
entry:
  call void @s1_l16(ptr addrspace(4) %tbl, i32 %gx, i32 %gy, i32 %tid_0)
  %tid = call i32 @vbar(i32 %tid_0)
  %pa4 = getelementptr i8, ptr addrspace(4) %tbl, i64 128
  %va4 = load <4 x i32>, ptr addrspace(4) %pa4, align 16, !invariant.load !0
  %pb4 = getelementptr i8, ptr addrspace(4) %tbl, i64 144
  %vb4 = load <4 x i32>, ptr addrspace(4) %pb4, align 16, !invariant.load !0
  %gx2 = shl i32 %gx, 1
  %gy2 = shl i32 %gy, 1

  ; Stage 2 (L4, 480x270): Reuse @s_a16 for B4 [0..191], A4_zero [192..383], A4_tiles [384..863], fsad [960..1087]
  %gx12 = mul i32 %gx, 12
  %gy12 = mul i32 %gy, 12
  %in36_b4 = icmp ult i32 %tid, 36
  br i1 %in36_b4, label %b4z_dw, label %ld_a4_tiles
b4z_dw:
  %bm3 = mul i32 %tid, 21846
  %r12 = lshr i32 %bm3, 16
  %r12_3 = mul i32 %r12, 3
  %dw3 = sub i32 %tid, %r12_3
  %c12_0 = shl i32 %dw3, 2
  %xb4 = add i32 %gx12, %c12_0
  %yb4 = add i32 %gy12, %r12
  %yb4_c = call i32 @llvm.smin.i32(i32 %yb4, i32 269)
  %row4_b = mul i32 %yb4_c, 480
  %off4_b = add i32 %row4_b, %xb4
  %dwb = call i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32> %vb4, i32 %off4_b, i32 0, i32 0)
  %b4_row = mul i32 %r12, 13
  %b4_i0 = add i32 %b4_row, %c12_0
  %b4_i1 = add i32 %b4_i0, 1
  %b4_i2 = add i32 %b4_i0, 2
  %b4_i3 = add i32 %b4_i0, 3

  %ub0 = and i32 %dwb, 255
  %dwb1 = lshr i32 %dwb, 8
  %ub1 = and i32 %dwb1, 255
  %dwb2 = lshr i32 %dwb, 16
  %ub2 = and i32 %dwb2, 255
  %ub3 = lshr i32 %dwb, 24
  %fb0_r = uitofp i32 %ub0 to float
  %fb1_r = uitofp i32 %ub1 to float
  %fb2_r = uitofp i32 %ub2 to float
  %fb3_r = uitofp i32 %ub3 to float
  %fb0 = fmul float %fb0_r, 0x3F70101020000000
  %fb1 = fmul float %fb1_r, 0x3F70101020000000
  %fb2 = fmul float %fb2_r, 0x3F70101020000000
  %fb3 = fmul float %fb3_r, 0x3F70101020000000

  %pb4_0 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %b4_i0
  %pb4_1 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %b4_i1
  %pb4_2 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %b4_i2
  %pb4_3 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %b4_i3
  store float %fb0, ptr addrspace(3) %pb4_0, align 4
  store float %fb1, ptr addrspace(3) %pb4_1, align 4
  store float %fb2, ptr addrspace(3) %pb4_2, align 4
  store float %fb3, ptr addrspace(3) %pb4_3, align 4

  %dwz = call i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32> %va4, i32 %off4_b, i32 0, i32 0)
  %uz0 = and i32 %dwz, 255
  %dwz1 = lshr i32 %dwz, 8
  %uz1 = and i32 %dwz1, 255
  %dwz2 = lshr i32 %dwz, 16
  %uz2 = and i32 %dwz2, 255
  %uz3 = lshr i32 %dwz, 24
  %fz0_r = uitofp i32 %uz0 to float
  %fz1_r = uitofp i32 %uz1 to float
  %fz2_r = uitofp i32 %uz2 to float
  %fz3_r = uitofp i32 %uz3 to float
  %fz0 = fmul float %fz0_r, 0x3F70101020000000
  %fz1 = fmul float %fz1_r, 0x3F70101020000000
  %fz2 = fmul float %fz2_r, 0x3F70101020000000
  %fz3 = fmul float %fz3_r, 0x3F70101020000000

  %z4_i0 = add i32 %b4_i0, 192
  %z4_i1 = add i32 %z4_i0, 1
  %z4_i2 = add i32 %z4_i0, 2
  %z4_i3 = add i32 %z4_i0, 3
  %pz4_0 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %z4_i0
  %pz4_1 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %z4_i1
  %pz4_2 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %z4_i2
  %pz4_3 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %z4_i3
  store float %fz0, ptr addrspace(3) %pz4_0, align 4
  store float %fz1, ptr addrspace(3) %pz4_1, align 4
  store float %fz2, ptr addrspace(3) %pz4_2, align 4
  store float %fz3, ptr addrspace(3) %pz4_3, align 4
  br label %ld_a4_tiles

ld_a4_tiles:
  %sb_t = lshr i32 %tid, 4
  %lt_t = and i32 %tid, 15
  %sbx_t = and i32 %sb_t, 1
  %sby_t = lshr i32 %sb_t, 1
  %bx_t = add i32 %gx2, %sbx_t
  %by_t = add i32 %gy2, %sby_t
  %psb_pkt = getelementptr [16 x i32], ptr addrspace(3) @s_pk16, i32 0, i32 %sb_t
  %pk_t = load i32, ptr addrspace(3) %psb_pkt, align 4
  %kx_t = and i32 %pk_t, 31
  %ky_t = lshr i32 %pk_t, 5
  %vx16_t = add i32 %kx_t, -15
  %vy16_t = add i32 %ky_t, -15
  %vx0 = shl i32 %vx16_t, 2
  %vy0 = shl i32 %vy16_t, 2
  %bx6 = mul i32 %bx_t, 6
  %by6 = mul i32 %by_t, 6
  %ax4_base = add i32 %bx6, %vx0
  %ax4_m2 = add i32 %ax4_base, -2
  %ay4_base = add i32 %by6, %vy0
  %ay4_m2 = add i32 %ay4_base, -2
  %sb120_0 = mul i32 %sb_t, 120
  %sb120 = add i32 %sb120_0, 384
  br label %a4t_loop

a4t_loop:
  %gi4 = phi i32 [ %lt_t, %ld_a4_tiles ], [ %gi4n, %a4t_nx ]
  %in30 = icmp ult i32 %gi4, 30
  br i1 %in30, label %a4t_do, label %a4t_sync
a4t_do:
  %gm3 = mul i32 %gi4, 21846
  %tr10 = lshr i32 %gm3, 16
  %tr10_3 = mul i32 %tr10, 3
  %gc3 = sub i32 %gi4, %tr10_3
  %tc4 = shl i32 %gc3, 2
  %xa0 = add i32 %ax4_m2, %tc4
  %ya0 = add i32 %ay4_m2, %tr10
  %ya_c0 = call i32 @llvm.smax.i32(i32 %ya0, i32 0)
  %ya_c = call i32 @llvm.smin.i32(i32 %ya_c0, i32 269)
  %tr_off = mul i32 %tr10, 12
  %t_off0 = add i32 %sb120, %tr_off
  %t_i0 = add i32 %t_off0, %tc4

  %xa_in0 = icmp sge i32 %xa0, 0
  %xa_in1 = icmp sle i32 %xa0, 476
  %xa_fast = and i1 %xa_in0, %xa_in1
  br i1 %xa_fast, label %a4_fast4, label %a4_clamp4

a4_fast4:
  %r4_off = mul i32 %ya_c, 480
  %o4_0 = add i32 %r4_off, %xa0
  %al4_0 = and i32 %o4_0, -4
  %rm4 = and i32 %o4_0, 3
  %dw4_0 = call i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32> %va4, i32 %al4_0, i32 0, i32 0)
  %is_al4 = icmp eq i32 %rm4, 0
  br i1 %is_al4, label %a4_unpk4, label %a4_ld_hi
a4_ld_hi:
  %al4_1 = add i32 %al4_0, 4
  %dw4_1 = call i32 @llvm.amdgcn.raw.buffer.load.i32(<4 x i32> %va4, i32 %al4_1, i32 0, i32 0)
  %s4_lo = shl i32 %rm4, 3
  %s4_hi = sub i32 32, %s4_lo
  %p4_lo = lshr i32 %dw4_0, %s4_lo
  %p4_hi = shl i32 %dw4_1, %s4_hi
  %dw4_m = or i32 %p4_lo, %p4_hi
  br label %a4_unpk4
a4_unpk4:
  %dw4 = phi i32 [ %dw4_0, %a4_fast4 ], [ %dw4_m, %a4_ld_hi ]
  %u4_0 = and i32 %dw4, 255
  %d4_s1 = lshr i32 %dw4, 8
  %u4_1 = and i32 %d4_s1, 255
  %d4_s2 = lshr i32 %dw4, 16
  %u4_2 = and i32 %d4_s2, 255
  %u4_3 = lshr i32 %dw4, 24
  %f4_0r = uitofp i32 %u4_0 to float
  %f4_1r = uitofp i32 %u4_1 to float
  %f4_2r = uitofp i32 %u4_2 to float
  %f4_3r = uitofp i32 %u4_3 to float
  %f4_0 = fmul float %f4_0r, 0x3F70101020000000
  %f4_1 = fmul float %f4_1r, 0x3F70101020000000
  %f4_2 = fmul float %f4_2r, 0x3F70101020000000
  %f4_3 = fmul float %f4_3r, 0x3F70101020000000
  br label %a4_st4

a4_clamp4:
  %xa1 = add i32 %xa0, 1
  %xa2 = add i32 %xa0, 2
  %xa3 = add i32 %xa0, 3
  %fa_0 = call float @ld_u8_via_i32(<4 x i32> %va4, i32 %xa0, i32 %ya_c, i32 480, i32 269, i32 479)
  %fa_1 = call float @ld_u8_via_i32(<4 x i32> %va4, i32 %xa1, i32 %ya_c, i32 480, i32 269, i32 479)
  %fa_2 = call float @ld_u8_via_i32(<4 x i32> %va4, i32 %xa2, i32 %ya_c, i32 480, i32 269, i32 479)
  %fa_3 = call float @ld_u8_via_i32(<4 x i32> %va4, i32 %xa3, i32 %ya_c, i32 480, i32 269, i32 479)
  br label %a4_st4

a4_st4:
  %av4_0 = phi float [ %f4_0, %a4_unpk4 ], [ %fa_0, %a4_clamp4 ]
  %av4_1 = phi float [ %f4_1, %a4_unpk4 ], [ %fa_1, %a4_clamp4 ]
  %av4_2 = phi float [ %f4_2, %a4_unpk4 ], [ %fa_2, %a4_clamp4 ]
  %av4_3 = phi float [ %f4_3, %a4_unpk4 ], [ %fa_3, %a4_clamp4 ]
  %pa4_0 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %t_i0
  %t_i1 = add i32 %t_i0, 1
  %pa4_1 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %t_i1
  store float %av4_0, ptr addrspace(3) %pa4_0, align 4
  store float %av4_1, ptr addrspace(3) %pa4_1, align 4
  %in_col10 = icmp ult i32 %gc3, 2
  br i1 %in_col10, label %a4_st23, label %a4t_nx
a4_st23:
  %t_i2 = add i32 %t_i0, 2
  %t_i3 = add i32 %t_i0, 3
  %pa4_2 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %t_i2
  %pa4_3 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %t_i3
  store float %av4_2, ptr addrspace(3) %pa4_2, align 4
  store float %av4_3, ptr addrspace(3) %pa4_3, align 4
  br label %a4t_nx
a4t_nx:
  %gi4n = add i32 %gi4, 16
  %mgi4 = icmp ult i32 %gi4n, 32
  br i1 %mgi4, label %a4t_loop, label %a4t_sync

a4t_sync:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  %tid_tz = call i32 @vbar(i32 %tid)
  %lt_f = and i32 %tid_tz, 15
  %sb_f = lshr i32 %tid_tz, 4
  %sbx_f = and i32 %sb_f, 1
  %sby_f = lshr i32 %sb_f, 1
  %sbx6 = mul i32 %sbx_f, 6
  %sby6 = mul i32 %sby_f, 6
  br label %tz_loop

tz_loop:
  %tzi = phi i32 [ %lt_f, %a4t_sync ], [ %tzin, %tz_next ]
  %tex_acc = phi float [ 0.0, %a4t_sync ], [ %tex_accn, %tz_next ]
  %zd_acc = phi float [ 0.0, %a4t_sync ], [ %zd_accn, %tz_next ]
  %in_tz = icmp ult i32 %tzi, 36
  br i1 %in_tz, label %tz_do, label %tz_skip
tz_do:
  %tzmul = mul i32 %tzi, 10923
  %r6 = lshr i32 %tzmul, 16
  %r6_6 = mul i32 %r6, 6
  %c6 = sub i32 %tzi, %r6_6
  %br = add i32 %sby6, %r6
  %bc = add i32 %sbx6, %c6
  %br13 = mul i32 %br, 13
  %bi0 = add i32 %br13, %bc
  %zi0 = add i32 %bi0, 192
  %pb_c = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %bi0
  %pz_c = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %zi0
  %vb_c = load float, ptr addrspace(3) %pb_c, align 4
  %vz_c = load float, ptr addrspace(3) %pz_c, align 4
  %dz0 = fsub float %vz_c, %vb_c
  %adz0 = call float @llvm.fabs.f32(float %dz0)
  %zd_1 = fadd float %zd_acc, %adz0

  %has_gx = icmp ult i32 %c6, 5
  %bi_rx = select i1 %has_gx, i32 1, i32 0
  %bi_r = add i32 %bi0, %bi_rx
  %pb_r = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %bi_r
  %vb_r = load float, ptr addrspace(3) %pb_r, align 4
  %dgx = fsub float %vb_r, %vb_c
  %agx = call float @llvm.fabs.f32(float %dgx)
  %agxs = select i1 %has_gx, float %agx, float 0.0

  %has_gy = icmp ult i32 %r6, 5
  %bi_dy = select i1 %has_gy, i32 13, i32 0
  %bi_d = add i32 %bi0, %bi_dy
  %pb_d = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %bi_d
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
  %prv16 = getelementptr [64 x float], ptr addrspace(3) @s_rval, i32 0, i32 %tid_tz
  %fzi_0 = add i32 %tid_tz, 960
  %pfz = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %fzi_0
  store float %tex_accn, ptr addrspace(3) %prv16, align 4
  store float %zd_accn, ptr addrspace(3) %pfz, align 4
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  %in4_tz = icmp ult i32 %lt_f, 4
  br i1 %in4_tz, label %tz_r4, label %tz_r4_sync
tz_r4:
  %ot4 = add i32 %tid_tz, 4
  %ot8 = add i32 %tid_tz, 8
  %ot12 = add i32 %tid_tz, 12
  %pt4 = getelementptr [64 x float], ptr addrspace(3) @s_rval, i32 0, i32 %ot4
  %pt8 = getelementptr [64 x float], ptr addrspace(3) @s_rval, i32 0, i32 %ot8
  %pt12 = getelementptr [64 x float], ptr addrspace(3) @s_rval, i32 0, i32 %ot12
  %oz4 = add i32 %fzi_0, 4
  %oz8 = add i32 %fzi_0, 8
  %oz12 = add i32 %fzi_0, 12
  %pz4 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %oz4
  %pz8 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %oz8
  %pz12 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %oz12
  %tv0 = load float, ptr addrspace(3) %prv16, align 4
  %tv1 = load float, ptr addrspace(3) %pt4, align 4
  %tv2 = load float, ptr addrspace(3) %pt8, align 4
  %tv3 = load float, ptr addrspace(3) %pt12, align 4
  %tv01 = fadd float %tv0, %tv1
  %tv23 = fadd float %tv2, %tv3
  %tvs4 = fadd float %tv01, %tv23
  store float %tvs4, ptr addrspace(3) %prv16, align 4
  %zv0 = load float, ptr addrspace(3) %pfz, align 4
  %zv1 = load float, ptr addrspace(3) %pz4, align 4
  %zv2 = load float, ptr addrspace(3) %pz8, align 4
  %zv3 = load float, ptr addrspace(3) %pz12, align 4
  %zv01 = fadd float %zv0, %zv1
  %zv23 = fadd float %zv2, %zv3
  %zvs4 = fadd float %zv01, %zv23
  store float %zvs4, ptr addrspace(3) %pfz, align 4
  br label %tz_r4_sync
tz_r4_sync:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  %is_lt0 = icmp eq i32 %lt_f, 0
  br i1 %is_lt0, label %save_meta, label %f25_sync0
save_meta:
  %u_t1 = add i32 %tid_tz, 1
  %u_t2 = add i32 %tid_tz, 2
  %u_t3 = add i32 %tid_tz, 3
  %qt1 = getelementptr [64 x float], ptr addrspace(3) @s_rval, i32 0, i32 %u_t1
  %qt2 = getelementptr [64 x float], ptr addrspace(3) @s_rval, i32 0, i32 %u_t2
  %qt3 = getelementptr [64 x float], ptr addrspace(3) @s_rval, i32 0, i32 %u_t3
  %tx0 = load float, ptr addrspace(3) %prv16, align 4
  %tx1 = load float, ptr addrspace(3) %qt1, align 4
  %tx2 = load float, ptr addrspace(3) %qt2, align 4
  %tx3 = load float, ptr addrspace(3) %qt3, align 4
  %tx01 = fadd float %tx0, %tx1
  %tx23 = fadd float %tx2, %tx3
  %tex_raw = fadd float %tx01, %tx23
  %tex_sb = fmul float %tex_raw, 0x3F9C71C720000000
  %sb4 = lshr i32 %tid_tz, 2
  %pm0 = getelementptr [16 x float], ptr addrspace(3) @s_sbmeta, i32 0, i32 %sb4
  store float %tex_sb, ptr addrspace(3) %pm0, align 4
  %uz1_i = add i32 %fzi_0, 1
  %uz2_i = add i32 %fzi_0, 2
  %uz3_i = add i32 %fzi_0, 3
  %qz1 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %uz1_i
  %qz2 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %uz2_i
  %qz3 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %uz3_i
  %zx0 = load float, ptr addrspace(3) %pfz, align 4
  %zx1 = load float, ptr addrspace(3) %qz1, align 4
  %zx2 = load float, ptr addrspace(3) %qz2, align 4
  %zx3 = load float, ptr addrspace(3) %qz3, align 4
  %zx01 = fadd float %zx0, %zx1
  %zx23 = fadd float %zx2, %zx3
  %zd_raw = fadd float %zx01, %zx23
  %zd_sb = fmul float %zd_raw, 0x3F9C71C720000000
  %sb4_1 = or i32 %sb4, 1
  %pm1 = getelementptr [16 x float], ptr addrspace(3) @s_sbmeta, i32 0, i32 %sb4_1
  store float %zd_sb, ptr addrspace(3) %pm1, align 4
  br label %f25_sync0

f25_sync0:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  %tid_25 = call i32 @vbar(i32 %tid)
  %sb_25 = lshr i32 %tid_25, 4
  %lt_25 = and i32 %tid_25, 15
  %sbx_25 = and i32 %sb_25, 1
  %sby_25 = lshr i32 %sb_25, 1
  %sbx6_25 = mul i32 %sbx_25, 6
  %sby6_25 = mul i32 %sby_25, 6
  %sb120_a = mul i32 %sb_25, 120
  %sb120_25 = add i32 %sb120_a, 384
  %sb32_a = shl i32 %sb_25, 5
  %sb32 = add i32 %sb32_a, 960
  br label %f25_loop

f25_loop:
  %fi = phi i32 [ %lt_25, %f25_sync0 ], [ %fin, %f25_next ]
  %fb_s = phi float [ 1000.0, %f25_sync0 ], [ %fb_sn, %f25_next ]
  %fb_k = phi i32 [ 12, %f25_sync0 ], [ %fb_kn, %f25_next ]
  %in25 = icmp ult i32 %fi, 25
  br i1 %in25, label %f25_do, label %f25_skip
f25_do:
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
  %ai_base = add i32 %sb120_25, %ar12
  %ai0 = add i32 %ai_base, %fxi
  %ai_x = add i32 %ai0, %rx
  %br_f = add i32 %sby6_25, %ry
  %br_f13 = mul i32 %br_f, 13
  %bi_f0 = add i32 %br_f13, %sbx6_25
  %bi_fx = add i32 %bi_f0, %rx

  %pa0 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %ai_x
  %ai1 = add i32 %ai_x, 1
  %pa1 = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %ai1
  %av0 = load float, ptr addrspace(3) %pa0, align 4
  %av1 = load float, ptr addrspace(3) %pa1, align 4
  %pb0f = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %bi_fx
  %bi_f1 = add i32 %bi_fx, 1
  %pb1f = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %bi_f1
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
  br i1 %mry, label %f6_row, label %f6_done, !llvm.loop !1

f6_done:
  %fs_nrm = fmul float %fs_accn, 0x3F9C71C720000000
  %fs_idx = add i32 %sb32, %fi
  %pfsad = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %fs_idx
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
  %tid_r25 = call i32 @vbar(i32 %tid_25)
  call void @reduce16_min_idx(i32 %tid_r25, float %fb_sn, i32 %fb_kn)

  %tid_em = call i32 @vbar(i32 %tid_r25)
  %in4 = icmp ult i32 %tid_em, 4
  br i1 %in4, label %emit_sb, label %exit

emit_sb:
  %ex_sbx = and i32 %tid_em, 1
  %ex_sby = lshr i32 %tid_em, 1
  %ex_bx = add i32 %gx2, %ex_sbx
  %ex_by = add i32 %gy2, %ex_sby
  %by_ok = icmp ult i32 %ex_by, 45
  br i1 %by_ok, label %emit_do, label %exit

emit_do:
  %esb_kv0 = shl i32 %tid_em, 5
  %esb_kv1 = or i32 %esb_kv0, 1
  %esb32_0 = shl i32 %tid_em, 5
  %esb32 = add i32 %esb32_0, 960
  %esb4 = shl i32 %tid_em, 2
  %p_fbs = getelementptr [128 x i32], ptr addrspace(3) @s_rkv, i32 0, i32 %esb_kv0
  %p_fbk = getelementptr [128 x i32], ptr addrspace(3) @s_rkv, i32 0, i32 %esb_kv1
  %fbsn_i = load i32, ptr addrspace(3) %p_fbs, align 8
  %fbsn = bitcast i32 %fbsn_i to float
  %fbk = load i32, ptr addrspace(3) %p_fbk, align 4

  %pm_tex = getelementptr [16 x float], ptr addrspace(3) @s_sbmeta, i32 0, i32 %esb4
  %esb4_1 = or i32 %esb4, 1
  %esb4_2 = or i32 %esb4, 2
  %pm_zd = getelementptr [16 x float], ptr addrspace(3) @s_sbmeta, i32 0, i32 %esb4_1
  %pm_pk = getelementptr [16 x float], ptr addrspace(3) @s_sbmeta, i32 0, i32 %esb4_2
  %tex = load float, ptr addrspace(3) %pm_tex, align 4
  %zdiff = load float, ptr addrspace(3) %pm_zd, align 4
  %peak = load float, ptr addrspace(3) %pm_pk, align 4

  %psb_mv2 = getelementptr [16 x i32], ptr addrspace(3) @s_pk16, i32 0, i32 %tid_em
  %pk_em = load i32, ptr addrspace(3) %psb_mv2, align 4
  %ekx_em = and i32 %pk_em, 31
  %eky_em = lshr i32 %pk_em, 5
  %evx16 = add i32 %ekx_em, -15
  %evy16 = add i32 %eky_em, -15
  %evx0 = shl i32 %evx16, 2
  %evy0 = shl i32 %evy16, 2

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
  %pxl = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %k_xl
  %pxr = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %k_xr
  %pyl = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %k_yl
  %pyr = getelementptr [1440 x float], ptr addrspace(3) @s_a16, i32 0, i32 %k_yr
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

  %pz = getelementptr i8, ptr addrspace(4) %tbl, i64 64
  %tz = load <8 x i32>, ptr addrspace(4) %pz, align 32, !invariant.load !0
  %pc = getelementptr i8, ptr addrspace(4) %tbl, i64 112
  %cn = load <4 x i32>, ptr addrspace(4) %pc, align 16, !invariant.load !0
  %psmp = getelementptr i8, ptr addrspace(4) %tbl, i64 192
  %vsmp = load <4 x i32>, ptr addrspace(4) %psmp, align 16, !invariant.load !0
  %zr = extractelement <4 x i32> %cn, i32 0
  %rev = icmp ne i32 %zr, 0
  %px24 = mul i32 %ex_bx, 24
  %py24 = mul i32 %ex_by, 24
  %zpx0 = add i32 %px24, 6
  %zpx1 = add i32 %px24, 18
  %zpy0 = add i32 %py24, 6
  %zpy1 = add i32 %py24, 18
  %z00 = call float @zld(<8 x i32> %tz, i32 %zpx0, i32 %zpy0)
  %z10 = call float @zld(<8 x i32> %tz, i32 %zpx1, i32 %zpy0)
  %z01 = call float @zld(<8 x i32> %tz, i32 %zpx0, i32 %zpy1)
  %z11 = call float @zld(<8 x i32> %tz, i32 %zpx1, i32 %zpy1)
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
  %bidx = mul i32 %ex_by, 80
  %bidx2 = add i32 %bidx, %ex_bx
  %boff = shl i32 %bidx2, 4
  call void @llvm.amdgcn.raw.buffer.store.v4f32(<4 x float> %out3, <4 x i32> %vsmp, i32 %boff, i32 0, i32 0)
  br label %exit

exit:
  ret void
}

attributes #0 = { "amdgpu-flat-work-group-size"="64,64" "amdgpu-num-vgpr"="24" "denormal-fp-math-f32"="preserve-sign,preserve-sign" }
!0 = !{}
!1 = distinct !{!1, !2}
!2 = !{!"llvm.loop.unroll.disable"}
