; user_sgprs=2
; tgid_y=1
; EGOMO pass 1 (egomo_pyr): fused dual-plane anti-aliased 480x270 (L4), 120x68 (L16) u8 and 60x34 (L32) u16 luma pyramids.
; Dispatch (30, 34) groups of 64 lanes. Fuses A and B pyramid reduction across all 64 lanes using 2 workgroup barriers
; instead of 5: all 64 lanes pack L4 dwords (0..31 -> A4, 32..63 -> B4), 16 lanes reduce L16, and 4 lanes emit L16+L32.
; L32 (60x34 u16 sums of 2x2 L16 cells in [0..1020]) is packed at +0x2000 inside V# A16_y / B16_y when size >= 0x3100.
; Pure 7-bit ASCII, own code (MIT), 0 fdiv / 0 sqrt / 0 scratch, <= 24 VGPRs.
; table (CV_EGO_TAB): +0x00 T# A, +0x20 T# B, +0x60 S#, +0x80 V# A4_y, +0x90 V# B4_y, +0xA0 V# A16_y, +0xB0 V# B16_y
target triple = "amdgcn--"
declare <4 x float> @llvm.amdgcn.image.sample.lz.2d.v4f32.f32(i32 immarg, float, float, <8 x i32>, <4 x i32>, i1 immarg, i32 immarg, i32 immarg)
declare void @llvm.amdgcn.raw.buffer.store.i32(i32, <4 x i32>, i32, i32, i32 immarg)
declare void @llvm.amdgcn.s.barrier()
declare float @llvm.floor.f32(float)
declare float @llvm.minnum.f32(float, float)
declare float @llvm.maxnum.f32(float, float)
declare i32 @llvm.umin.i32(i32, i32)

@l4f = internal addrspace(3) global [256 x float] undef, align 16
@l16u = internal addrspace(3) global [16 x i32] undef, align 16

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

  %tx = and i32 %tid, 7
  %ty = lshr i32 %tid, 3
  %gx16 = shl i32 %gx, 4
  %gy8 = shl i32 %gy, 3
  %tx2 = shl i32 %tx, 1
  %x0 = add i32 %gx16, %tx2
  %x1 = or i32 %x0, 1
  %y4 = add i32 %gy8, %ty
  br label %pl_samp_loop
pl_samp_loop:
  %pls = phi i32 [ 0, %entry ], [ %plsn, %pl_samp_nx ]
  %is_pb = icmp eq i32 %pls, 1
  br i1 %is_pb, label %samp_b, label %samp_a
samp_a:
  %la0 = call float @cell4_luma(<8 x i32> %ta, <4 x i32> %sm, i32 %x0, i32 %y4)
  %li0 = shl i32 %tid, 1
  %pla0 = getelementptr [256 x float], ptr addrspace(3) @l4f, i32 0, i32 %li0
  store float %la0, ptr addrspace(3) %pla0, align 4
  %la1 = call float @cell4_luma(<8 x i32> %ta, <4 x i32> %sm, i32 %x1, i32 %y4)
  %li1 = or i32 %li0, 1
  %pla1 = getelementptr [256 x float], ptr addrspace(3) @l4f, i32 0, i32 %li1
  store float %la1, ptr addrspace(3) %pla1, align 4
  br label %pl_samp_nx
samp_b:
  %lb0 = call float @cell4_luma(<8 x i32> %tb, <4 x i32> %sm, i32 %x0, i32 %y4)
  %li0_b = shl i32 %tid, 1
  %bi0 = add i32 %li0_b, 128
  %plb0 = getelementptr [256 x float], ptr addrspace(3) @l4f, i32 0, i32 %bi0
  store float %lb0, ptr addrspace(3) %plb0, align 4
  %lb1 = call float @cell4_luma(<8 x i32> %tb, <4 x i32> %sm, i32 %x1, i32 %y4)
  %li1_b = or i32 %li0_b, 1
  %bi1 = add i32 %li1_b, 128
  %plb1 = getelementptr [256 x float], ptr addrspace(3) @l4f, i32 0, i32 %bi1
  store float %lb1, ptr addrspace(3) %plb1, align 4
  br label %pl_samp_nx
pl_samp_nx:
  %plsn = add i32 %pls, 1
  %mpls = icmp ult i32 %plsn, 2
  br i1 %mpls, label %pl_samp_loop, label %samp_done
samp_done:

  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  %pl_id = lshr i32 %tid, 5
  %lt32 = and i32 %tid, 31
  %r4 = lshr i32 %lt32, 2
  %c4g = and i32 %lt32, 3
  %c4 = shl i32 %c4g, 2
  %yr4 = add i32 %gy8, %r4
  %iny4 = icmp ult i32 %yr4, 270
  br i1 %iny4, label %st4_do, label %after4
st4_do:
  %b4i = shl i32 %tid, 2
  %b4i1 = or i32 %b4i, 1
  %b4i2 = or i32 %b4i, 2
  %b4i3 = or i32 %b4i, 3
  %p40 = getelementptr [256 x float], ptr addrspace(3) @l4f, i32 0, i32 %b4i
  %p41 = getelementptr [256 x float], ptr addrspace(3) @l4f, i32 0, i32 %b4i1
  %p42 = getelementptr [256 x float], ptr addrspace(3) @l4f, i32 0, i32 %b4i2
  %p43 = getelementptr [256 x float], ptr addrspace(3) @l4f, i32 0, i32 %b4i3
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
  %is_plb4 = icmp ne i32 %pl_id, 0
  br i1 %is_plb4, label %st4_b, label %st4_a
st4_a:
  call void @llvm.amdgcn.raw.buffer.store.i32(i32 %pk4, <4 x i32> %va4, i32 %off4, i32 0, i32 0)
  br label %after4
st4_b:
  call void @llvm.amdgcn.raw.buffer.store.i32(i32 %pk4, <4 x i32> %vb4, i32 %off4, i32 0, i32 0)
  br label %after4

after4:
  %in16 = icmp ult i32 %tid, 16
  br i1 %in16, label %do16, label %sync16
do16:
  %pl16 = lshr i32 %tid, 3
  %lt8 = and i32 %tid, 7
  %r16 = lshr i32 %lt8, 2
  %c16 = and i32 %lt8, 3
  %rb = shl i32 %r16, 2
  %cb = shl i32 %c16, 2
  %pl_off = shl i32 %pl16, 7
  br label %loop16
loop16:
  %dr = phi i32 [ 0, %do16 ], [ %drn, %loop16 ]
  %acc = phi float [ 0.0, %do16 ], [ %accn, %loop16 ]
  %rr = add i32 %rb, %dr
  %ri0 = shl i32 %rr, 4
  %idx_a = add i32 %ri0, %cb
  %idx0 = add i32 %pl_off, %idx_a
  %idx1 = add i32 %idx0, 1
  %idx2 = add i32 %idx0, 2
  %idx3 = add i32 %idx0, 3
  %q0p = getelementptr [256 x float], ptr addrspace(3) @l4f, i32 0, i32 %idx0
  %q1p = getelementptr [256 x float], ptr addrspace(3) @l4f, i32 0, i32 %idx1
  %q2p = getelementptr [256 x float], ptr addrspace(3) @l4f, i32 0, i32 %idx2
  %q3p = getelementptr [256 x float], ptr addrspace(3) @l4f, i32 0, i32 %idx3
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
  %pu16 = getelementptr [16 x i32], ptr addrspace(3) @l16u, i32 0, i32 %tid
  store i32 %q16, ptr addrspace(3) %pu16, align 4
  br label %sync16

sync16:
  fence syncscope("workgroup") release
  call void @llvm.amdgcn.s.barrier()
  fence syncscope("workgroup") acquire

  %in4 = icmp ult i32 %tid, 4
  br i1 %in4, label %st16, label %done
st16:
  %pl_s = lshr i32 %tid, 1
  %row_s = and i32 %tid, 1
  %is_b16 = icmp ne i32 %pl_s, 0
  %u0i = shl i32 %tid, 2
  %u1i = or i32 %u0i, 1
  %u2i = or i32 %u0i, 2
  %u3i = or i32 %u0i, 3
  %pu0 = getelementptr [16 x i32], ptr addrspace(3) @l16u, i32 0, i32 %u0i
  %pu1 = getelementptr [16 x i32], ptr addrspace(3) @l16u, i32 0, i32 %u1i
  %pu2 = getelementptr [16 x i32], ptr addrspace(3) @l16u, i32 0, i32 %u2i
  %pu3 = getelementptr [16 x i32], ptr addrspace(3) @l16u, i32 0, i32 %u3i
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
  %yr16 = add i32 %gy2, %row_s
  %row16 = mul i32 %yr16, 120
  %gx4 = shl i32 %gx, 2
  %off16 = add i32 %row16, %gx4
  br i1 %is_b16, label %st16_b, label %st16_a
st16_a:
  call void @llvm.amdgcn.raw.buffer.store.i32(i32 %pk16, <4 x i32> %va16, i32 %off16, i32 0, i32 0)
  br label %st16_after
st16_b:
  call void @llvm.amdgcn.raw.buffer.store.i32(i32 %pk16, <4 x i32> %vb16, i32 %off16, i32 0, i32 0)
  br label %st16_after
st16_after:
  %is_row0 = icmp eq i32 %row_s, 0
  %v16_sz = extractelement <4 x i32> %va16, i32 2
  %has32 = icmp uge i32 %v16_sz, 12544
  %do32 = and i1 %is_row0, %has32
  br i1 %do32, label %st32, label %done

st32:
  %u4i = add i32 %u0i, 4
  %u5i = add i32 %u0i, 5
  %u6i = add i32 %u0i, 6
  %u7i = add i32 %u0i, 7
  %pu4 = getelementptr [16 x i32], ptr addrspace(3) @l16u, i32 0, i32 %u4i
  %pu5 = getelementptr [16 x i32], ptr addrspace(3) @l16u, i32 0, i32 %u5i
  %pu6 = getelementptr [16 x i32], ptr addrspace(3) @l16u, i32 0, i32 %u6i
  %pu7 = getelementptr [16 x i32], ptr addrspace(3) @l16u, i32 0, i32 %u7i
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
  br i1 %is_b16, label %st32_b, label %st32_a
st32_a:
  call void @llvm.amdgcn.raw.buffer.store.i32(i32 %pk32, <4 x i32> %va16, i32 %off32, i32 0, i32 0)
  br label %done
st32_b:
  call void @llvm.amdgcn.raw.buffer.store.i32(i32 %pk32, <4 x i32> %vb16, i32 %off32, i32 0, i32 0)
  br label %done

done:
  ret void
}

attributes #0 = { "amdgpu-flat-work-group-size"="64,64" "amdgpu-num-vgpr"="24" "denormal-fp-math-f32"="preserve-sign,preserve-sign" }
!0 = !{}
