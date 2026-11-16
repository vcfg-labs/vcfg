; user_sgprs=2
; tgid_y=1
; EGOMO pass 1 (egomo_pyr): anti-aliased 480x270 (L4), 120x68 (L16) u8 and 60x34 (L32) u16 luma pyramids of A and B.
; Dispatch (30, 34) groups of 64 lanes. Each group covers 16x8 L4 cells (64x32 display px), 4x2 L16 cells, and 2x1 L32 cells.
; L32 (60x34 u16 sums of 2x2 L16 cells in [0..1020]) is packed at +0x2000 inside V# A16_y / B16_y when size >= 0x3100.
; Pure 7-bit ASCII, own code (MIT), 0 fdiv / 0 sqrt / 0 scratch.
; table (CV_EGO_TAB): +0x00 T# A, +0x20 T# B, +0x60 S#, +0x80 V# A4_y, +0x90 V# B4_y, +0xA0 V# A16_y, +0xB0 V# B16_y
target triple = "amdgcn--"
declare <4 x float> @llvm.amdgcn.image.sample.lz.2d.v4f32.f32(i32 immarg, float, float, <8 x i32>, <4 x i32>, i1 immarg, i32 immarg, i32 immarg)
declare void @llvm.amdgcn.raw.buffer.store.i32(i32, <4 x i32>, i32, i32, i32 immarg)
declare void @llvm.amdgcn.s.barrier()
declare float @llvm.floor.f32(float)
declare float @llvm.minnum.f32(float, float)
declare float @llvm.maxnum.f32(float, float)
declare i32 @llvm.umin.i32(i32, i32)

@l4f = internal addrspace(3) global [128 x float] undef, align 16
@l16u = internal addrspace(3) global [8 x i32] undef, align 16

define internal float @tap_luma(<8 x i32> %t, <4 x i32> %s, float %u, float %v) alwaysinline {
  %c = call <4 x float> @llvm.amdgcn.image.sample.lz.2d.v4f32.f32(i32 7, float %u, float %v, <8 x i32> %t, <4 x i32> %s, i1 false, i32 0, i32 0)
  %r = extractelement <4 x float> %c, i32 0
  %g = extractelement <4 x float> %c, i32 1
  %b = extractelement <4 x float> %c, i32 2
  %yr = fmul float %r, 0x3FCB367A00000000
  %yg = fmul float %g, 0x3FE6E2EB20000000
  %yb = fmul float %b, 0x3FB27BB300000000
  %s0 = fadd float %yr, %yg
  %y = fadd float %s0, %yb
  ret float %y
}

define internal float @cell4_luma(<8 x i32> %t, <4 x i32> %s, i32 %x4, i32 %y4) alwaysinline {
  %yc = call i32 @llvm.umin.i32(i32 %y4, i32 269)
  %px = shl i32 %x4, 2
  %py = shl i32 %yc, 2
  %pxf = uitofp i32 %px to float
  %pyf = uitofp i32 %py to float
  %x1 = fadd float %pxf, 1.0
  %x3 = fadd float %pxf, 3.0
  %y1 = fadd float %pyf, 1.0
  %y3 = fadd float %pyf, 3.0
  %u0 = fmul float %x1, 0x3F41111120000000
  %u1 = fmul float %x3, 0x3F41111120000000
  %v0 = fmul float %y1, 0x3F4E573AC0000000
  %v1 = fmul float %y3, 0x3F4E573AC0000000
  %a0 = call float @tap_luma(<8 x i32> %t, <4 x i32> %s, float %u0, float %v0)
  %a1 = call float @tap_luma(<8 x i32> %t, <4 x i32> %s, float %u1, float %v0)
  %a2 = call float @tap_luma(<8 x i32> %t, <4 x i32> %s, float %u0, float %v1)
  %a3 = call float @tap_luma(<8 x i32> %t, <4 x i32> %s, float %u1, float %v1)
  %s0 = fadd float %a0, %a1
  %s1 = fadd float %a2, %a3
  %sm = fadd float %s0, %s1
  %av = fmul float %sm, 0.25
  ret float %av
}

define internal i32 @u8q(float %v) alwaysinline {
  %c0 = call float @llvm.maxnum.f32(float %v, float 0.0)
  %c1 = call float @llvm.minnum.f32(float %c0, float 1.0)
  %s = fmul float %c1, 255.0
  %h = fadd float %s, 0.5
  %fl = call float @llvm.floor.f32(float %h)
  %u = fptoui float %fl to i32
  ret i32 %u
}

define internal void @pyr_plane(<8 x i32> %t, <4 x i32> %sm, <4 x i32> %v4, <4 x i32> %v16,
                                i32 %gx, i32 %gy, i32 %tid, i1 %sync_end) alwaysinline {
entry:
  %tx = and i32 %tid, 7
  %ty = lshr i32 %tid, 3
  %gx16 = shl i32 %gx, 4
  %gy8 = shl i32 %gy, 3
  %tx2 = shl i32 %tx, 1
  %x0 = add i32 %gx16, %tx2
  %x1 = or i32 %x0, 1
  %y4 = add i32 %gy8, %ty
  %l0 = call float @cell4_luma(<8 x i32> %t, <4 x i32> %sm, i32 %x0, i32 %y4)
  %l1 = call float @cell4_luma(<8 x i32> %t, <4 x i32> %sm, i32 %x1, i32 %y4)
  %li0 = shl i32 %tid, 1
  %li1 = or i32 %li0, 1
  %pl0 = getelementptr [128 x float], ptr addrspace(3) @l4f, i32 0, i32 %li0
  %pl1 = getelementptr [128 x float], ptr addrspace(3) @l4f, i32 0, i32 %li1
  store float %l0, ptr addrspace(3) %pl0, align 4
  store float %l1, ptr addrspace(3) %pl1, align 4
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  %in32 = icmp ult i32 %tid, 32
  br i1 %in32, label %st4, label %after4
st4:
  %r4 = lshr i32 %tid, 2
  %c4g = and i32 %tid, 3
  %c4 = shl i32 %c4g, 2
  %yr4 = add i32 %gy8, %r4
  %iny4 = icmp ult i32 %yr4, 270
  br i1 %iny4, label %st4_do, label %after4
st4_do:
  %b4i = shl i32 %tid, 2
  %p40 = getelementptr [128 x float], ptr addrspace(3) @l4f, i32 0, i32 %b4i
  %b4i1 = or i32 %b4i, 1
  %p41 = getelementptr [128 x float], ptr addrspace(3) @l4f, i32 0, i32 %b4i1
  %b4i2 = or i32 %b4i, 2
  %p42 = getelementptr [128 x float], ptr addrspace(3) @l4f, i32 0, i32 %b4i2
  %b4i3 = or i32 %b4i, 3
  %p43 = getelementptr [128 x float], ptr addrspace(3) @l4f, i32 0, i32 %b4i3
  %f40 = load float, ptr addrspace(3) %p40, align 4
  %f41 = load float, ptr addrspace(3) %p41, align 4
  %f42 = load float, ptr addrspace(3) %p42, align 4
  %f43 = load float, ptr addrspace(3) %p43, align 4
  %q40 = call i32 @u8q(float %f40)
  %q41 = call i32 @u8q(float %f41)
  %q42 = call i32 @u8q(float %f42)
  %q43 = call i32 @u8q(float %f43)
  %s41 = shl i32 %q41, 8
  %s42 = shl i32 %q42, 16
  %s43 = shl i32 %q43, 24
  %o4a = or i32 %q40, %s41
  %o4b = or i32 %s42, %s43
  %pk4 = or i32 %o4a, %o4b
  %row4 = mul i32 %yr4, 480
  %col4 = add i32 %gx16, %c4
  %off4 = add i32 %row4, %col4
  call void @llvm.amdgcn.raw.buffer.store.i32(i32 %pk4, <4 x i32> %v4, i32 %off4, i32 0, i32 0)
  br label %after4

after4:
  %in8 = icmp ult i32 %tid, 8
  br i1 %in8, label %do16, label %sync16
do16:
  %r16 = lshr i32 %tid, 2
  %c16 = and i32 %tid, 3
  %rb = shl i32 %r16, 2
  %cb = shl i32 %c16, 2
  br label %loop16
loop16:
  %dr = phi i32 [ 0, %do16 ], [ %drn, %loop16 ]
  %acc = phi float [ 0.0, %do16 ], [ %accn, %loop16 ]
  %rr = add i32 %rb, %dr
  %ri0 = shl i32 %rr, 4
  %idx0 = add i32 %ri0, %cb
  %idx1 = add i32 %idx0, 1
  %idx2 = add i32 %idx0, 2
  %idx3 = add i32 %idx0, 3
  %q0p = getelementptr [128 x float], ptr addrspace(3) @l4f, i32 0, i32 %idx0
  %q1p = getelementptr [128 x float], ptr addrspace(3) @l4f, i32 0, i32 %idx1
  %q2p = getelementptr [128 x float], ptr addrspace(3) @l4f, i32 0, i32 %idx2
  %q3p = getelementptr [128 x float], ptr addrspace(3) @l4f, i32 0, i32 %idx3
  %v00 = load float, ptr addrspace(3) %q0p, align 4
  %v01 = load float, ptr addrspace(3) %q1p, align 4
  %v02 = load float, ptr addrspace(3) %q2p, align 4
  %v03 = load float, ptr addrspace(3) %q3p, align 4
  %rs0 = fadd float %v00, %v01
  %rs1 = fadd float %v02, %v03
  %rsm = fadd float %rs0, %rs1
  %accn = fadd float %acc, %rsm
  %drn = add i32 %dr, 1
  %more = icmp ult i32 %drn, 4
  br i1 %more, label %loop16, label %done16
done16:
  %m16 = fmul float %accn, 0.0625
  %q16 = call i32 @u8q(float %m16)
  %pu16 = getelementptr [8 x i32], ptr addrspace(3) @l16u, i32 0, i32 %tid
  store i32 %q16, ptr addrspace(3) %pu16, align 4
  br label %sync16

sync16:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  %in2 = icmp ult i32 %tid, 2
  br i1 %in2, label %st16, label %chk_sync_end
st16:
  %u0i = shl i32 %tid, 2
  %u1i = or i32 %u0i, 1
  %u2i = or i32 %u0i, 2
  %u3i = or i32 %u0i, 3
  %pu0 = getelementptr [8 x i32], ptr addrspace(3) @l16u, i32 0, i32 %u0i
  %pu1 = getelementptr [8 x i32], ptr addrspace(3) @l16u, i32 0, i32 %u1i
  %pu2 = getelementptr [8 x i32], ptr addrspace(3) @l16u, i32 0, i32 %u2i
  %pu3 = getelementptr [8 x i32], ptr addrspace(3) @l16u, i32 0, i32 %u3i
  %b0 = load i32, ptr addrspace(3) %pu0, align 4
  %b1 = load i32, ptr addrspace(3) %pu1, align 4
  %b2 = load i32, ptr addrspace(3) %pu2, align 4
  %b3 = load i32, ptr addrspace(3) %pu3, align 4
  %sb1 = shl i32 %b1, 8
  %sb2 = shl i32 %b2, 16
  %sb3 = shl i32 %b3, 24
  %ob0 = or i32 %b0, %sb1
  %ob1 = or i32 %sb2, %sb3
  %pk16 = or i32 %ob0, %ob1
  %gy2 = shl i32 %gy, 1
  %yr16 = add i32 %gy2, %tid
  %row16 = mul i32 %yr16, 120
  %gx4 = shl i32 %gx, 2
  %off16 = add i32 %row16, %gx4
  call void @llvm.amdgcn.raw.buffer.store.i32(i32 %pk16, <4 x i32> %v16, i32 %off16, i32 0, i32 0)
  %is_t0 = icmp eq i32 %tid, 0
  %v16_sz = extractelement <4 x i32> %v16, i32 2
  %has32 = icmp uge i32 %v16_sz, 12544
  %do32 = and i1 %is_t0, %has32
  br i1 %do32, label %st32, label %chk_sync_end

st32:
  %pu4 = getelementptr [8 x i32], ptr addrspace(3) @l16u, i32 0, i32 4
  %pu5 = getelementptr [8 x i32], ptr addrspace(3) @l16u, i32 0, i32 5
  %pu6 = getelementptr [8 x i32], ptr addrspace(3) @l16u, i32 0, i32 6
  %pu7 = getelementptr [8 x i32], ptr addrspace(3) @l16u, i32 0, i32 7
  %b4 = load i32, ptr addrspace(3) %pu4, align 4
  %b5 = load i32, ptr addrspace(3) %pu5, align 4
  %b6 = load i32, ptr addrspace(3) %pu6, align 4
  %b7 = load i32, ptr addrspace(3) %pu7, align 4
  %s32_0a = add i32 %b0, %b1
  %s32_0b = add i32 %b4, %b5
  %s32_0 = add i32 %s32_0a, %s32_0b
  %s32_1a = add i32 %b2, %b3
  %s32_1b = add i32 %b6, %b7
  %s32_1 = add i32 %s32_1a, %s32_1b
  %s32_1sh = shl i32 %s32_1, 16
  %pk32 = or i32 %s32_0, %s32_1sh
  %row32 = mul i32 %gy, 60
  %gx2 = shl i32 %gx, 1
  %idx32 = add i32 %row32, %gx2
  %off32_rel = shl i32 %idx32, 1
  %off32 = add i32 %off32_rel, 8192
  call void @llvm.amdgcn.raw.buffer.store.i32(i32 %pk32, <4 x i32> %v16, i32 %off32, i32 0, i32 0)
  br label %chk_sync_end

chk_sync_end:
  br i1 %sync_end, label %do_sync_end, label %done
do_sync_end:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire
  br label %done
done:
  ret void
}

define amdgpu_cs void @main(ptr addrspace(4) inreg %tbl, i32 inreg %gx, i32 inreg %gy, i32 %tid) #0 {
entry:
  %ta = load <8 x i32>, ptr addrspace(4) %tbl, align 32, !invariant.load !0
  %pb = getelementptr i8, ptr addrspace(4) %tbl, i64 32
  %tb = load <8 x i32>, ptr addrspace(4) %pb, align 32, !invariant.load !0
  %ps = getelementptr i8, ptr addrspace(4) %tbl, i64 96
  %sm = load <4 x i32>, ptr addrspace(4) %ps, align 16, !invariant.load !0
  %pa4 = getelementptr i8, ptr addrspace(4) %tbl, i64 128
  %va4 = load <4 x i32>, ptr addrspace(4) %pa4, align 16, !invariant.load !0
  %pb4 = getelementptr i8, ptr addrspace(4) %tbl, i64 144
  %vb4 = load <4 x i32>, ptr addrspace(4) %pb4, align 16, !invariant.load !0
  %pa16 = getelementptr i8, ptr addrspace(4) %tbl, i64 160
  %va16 = load <4 x i32>, ptr addrspace(4) %pa16, align 16, !invariant.load !0
  %pb16 = getelementptr i8, ptr addrspace(4) %tbl, i64 176
  %vb16 = load <4 x i32>, ptr addrspace(4) %pb16, align 16, !invariant.load !0
  call void @pyr_plane(<8 x i32> %ta, <4 x i32> %sm, <4 x i32> %va4, <4 x i32> %va16, i32 %gx, i32 %gy, i32 %tid, i1 true)
  call void @pyr_plane(<8 x i32> %tb, <4 x i32> %sm, <4 x i32> %vb4, <4 x i32> %vb16, i32 %gx, i32 %gy, i32 %tid, i1 false)
  ret void
}

attributes #0 = { "amdgpu-flat-work-group-size"="64,64" "amdgpu-waves-per-eu"="10,10" "denormal-fp-math-f32"="preserve-sign,preserve-sign" }
!0 = !{}
