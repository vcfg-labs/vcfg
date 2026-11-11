#!/usr/bin/env python3
"""gw2: no pcnet on a gv_wide velocity target (flag file /data/bb_probe/pcw, '1' = the old behaviour).

pcnet (pcnet.py _vel) reads the game vector as raw * scale, without the per-axis decode of a gv_wide target
(CV_GWIDE, used by gmv_splat_w) and without the display px -> target size mapping. canvas_build therefore keeps a
gv_wide target in cv_mv_order (gmv gather, gmv_splat_w with the decode) and does not keep pc_vcopy's vprev of such a
frame (cv_pc_vseq = 0), so the next standard frame does not start the net from stale vectors.

A. static: the guard sits in the pcmode expression, vprev is dropped, the flag is read in canvas_flags_io like f1q.
B. the real canvas_build (test_gv_wide harness): a standard target of a listed title runs pcnet as before (pcmode
   == depth A valid from the second frame); a gv_wide target never does (cv_mv_order with gmv_splat_w, the decode in
   the table, cv_pc_vseq 0), one log line per change; pcw '1' brings pcnet back on the wide target; the guard back
   on; the first standard frame after a wide one has no A vectors, the next one is pcnet again.
"""
import sys

import test_gv_wide as tgw

SRC = tgw.SRC

MAIN = r"""
static int lines_guard = 0, lines_back = 0;
int main(void) {
    uint32_t tail[64]={PKT3(0x10,63,0)},*d=0;
    uint64_t b=0x123400000ull, mid=0x125000000ull, pool=(uint64_t)(uintptr_t)g_work, code=pool+CV_CODE_OFFSET, a=0;
    CHECK(CV_WIDE==1 && CV_PC && CV_PCW==1);
    uint32_t n=canvas_build(&d,b,mid,1920,8,0,1,33333,1,1,15,tail);
    CHECK(n);
    finish(1,3.f);
    uint16_t *zz=(uint16_t *)(g_work+CV_DEPTH_A_OFFSET);
    for (unsigned j=0;j<480u*270u;j++) zz[j]=(uint16_t)(0x2000u+(j%977u));
    zz=(uint16_t *)(g_work+CV_DEPTH_B_OFFSET);
    for (unsigned j=0;j<480u*270u;j++) zz[j]=(uint16_t)(0x2000u+(j%977u));
    zfg_mode=1; mvfg_mode=1; wide_on=1; cv_initialized_pool=0;
    CHECK(cv_pcw==0u);   /* no file: guard on */
    uint32_t seq=2, seen=0;
    /* phase: 0 standard, 1 wide (guard), 2 wide + pcw '1', 3 wide (guard again), 4 standard after wide */
    static const unsigned plen[5]={5u,5u,5u,3u,5u};
    for (unsigned ph=0;ph<5u;ph++) {
        wide_tgt = ph>=1u && ph<=3u;
        if (ph==2u || ph==3u) {
            flags_have=1; flags_n=3; flags_file[0]=1; flags_file[1]=0; flags_file[2]=1;   /* gmv_flags = default 1 0 1 */
            pcl_file_word = ph==2u ? "1\n" : "x";                                          /* pcw (and f1q: on) */
            simulated_us+=3000000u; canvas_flags_io();
            CHECK(cv_pcw==(ph==2u ? 1u : 0u) && cv_f1q==1u && cv_gmv_flags==CV_GMV_FLAGS_DEFAULT);
            flags_have=0;
        }
        for (unsigned f=0;f<plen[ph];f++,seq++) {
            good_stats();
            n=canvas_build(&d,b,mid,1920,8,seq%4u,seq,33333,1,1,15,tail);
            uint32_t *t=(uint32_t *)(ctl+(seq%4u)*CV_SLOT_BYTES);
            uint32_t pcm=t[CV_PTABLE/4u], zu=t[CV_ZFLAGS/4u+1u];
            CHECK(n && t[CV_GTABLE/4u]==1 && cv_mv_wide==(uint32_t)wide_tgt);
            CHECK(splat_code(d,n,t,&a) && a==code+(wide_tgt ? cv_passw[0].offset : cv_pass[cv_passw[0].of].offset));
            if (ph==1u || ph==3u) {
                float w4[4]; memcpy(w4,t+CV_GWIDE/4u,16);
                CHECK(pcm==0 && cv_pc_vseq==0 && w4[0]==1920.f && w4[1]==1080.f);   /* gather with the decode, no vprev */
            } else if (f==0u) {
                CHECK(pcm==0);   /* first frame: no A vectors (start / after the guard / standard after wide) */
            } else {
                CHECK(pcm==zu);  /* as before: pcnet whenever depth A is valid */
                seen+=pcm;
            }
            if (ph==0u && f) CHECK(cv_pc_vseq==seq);
            /* the order dispatched: cv_mv_order with the guard */
            const uint8_t *ord=pcm ? cv_pc_order : cv_mv_order;
            uint32_t cnt=pcm ? CV_PC_COUNT : CV_MV_COUNT, nd=0, o=0;
            while (o<n-64u) {
                uint32_t header=d[o], op=(header>>8)&255u;
                if (op==0x15u) { CHECK(nd<cnt && d[o+1]==cv_pass[ord[nd]].gx && d[o+2]==cv_pass[ord[nd]].gy); nd++; }
                o+=((header>>16)&0x3fffu)+2u;
            }
            CHECK(nd==cnt && !strcmp(cv_pass[ord[cnt-2u]].name,"pc_vcopy"));
            CHECK(cv_pcw_glogged==(uint32_t)(ph==1u || ph==3u));
            finish(seq,0.f);
        }
        if (ph==2u) CHECK(seen>=4u);   /* pcw 1: pcnet on the wide target again */
    }
    CHECK(seen>=10u && mvfg_invalid_calls==0);
    /* R-GW2: pc-lite (no gather) on a gv_wide target: the native frame (return 0) as without vectors, not a cold copy
       of B every frame; a standard target and pcw '1' still build */
    g_cv_lite=3; g_cv_flex=0; g_cv_720=0; g_pre_work_sz=CV_PCL_POOL_HY; cv_initialized_pool=0;
    for (unsigned ph=0;ph<4u;ph++) {
        wide_tgt = ph==1u || ph==2u;
        if (ph>=2u) {
            flags_have=1; flags_n=3; flags_file[0]=1; flags_file[1]=0; flags_file[2]=1;
            pcl_file_word = ph==2u ? "1" : "x";
            simulated_us+=3000000u; canvas_flags_io(); flags_have=0;
            CHECK(cv_pcw==(ph==2u ? 1u : 0u));
        }
        for (unsigned f=0;f<3u;f++,seq++) {
            good_stats();
            n=canvas_build(&d,b,mid,1920,8,seq%4u,seq,33333,1,1,15,tail);
            if (ph==1u) { CHECK(n==0 && cv_mv_prev==0 && cv_pc_vseq==0); continue; }
            CHECK(n);
            finish(seq,0.f);
        }
    }
    g_cv_lite=0; g_pre_work_sz=CV_POOL_BYTES; cv_initialized_pool=0;
    printf("canvas pcw pc-lite: gv_wide target -> native frame (no cold copy of B), standard / pcw 1 build\n");
    printf("canvas pcw: standard target pcnet as before, gv_wide target gather + decode and no vprev, pcw 1 = old, "
           "no stale vprev after a wide frame (%u pcnet frames)\n", seen);
    return 0;
}
"""


def part_a() -> None:
    live = (SRC / "canvas_live.h").read_text(encoding="utf-8")
    assert "pcmode = !shadow && !wguard && (fl & 16u) && vok && zuse;" in live, "guard in pcmode"
    assert "wguard = cv_mv_wide && !__atomic_load_n(&cv_pcw, __ATOMIC_ACQUIRE);" in live, "guard only for cv_mv_wide"
    assert "cv_pc_vseq = shadow || wguard ? 0u : seq;" in live, "no vprev from a wide frame"
    assert 'fopen("/data/bb_probe/pcw", "r")' in live and "if (*c == '1') w = 1u;" in live, "pcw flag file"
    io = tgw.between(live, "static void canvas_flags_io(void)", "#if CV_PC\n/* the net flag")
    assert io.index('"/data/bb_probe/f1q"') < io.index('"/data/bb_probe/pcw"'), "pcw re-read with gmv_flags / f1q (2 s)"
    assert "CANVAS: gv_wide target: pcnet off, gmv gather (decode" in live and "cv_pcw_glogged = (uint32_t)wguard;" in live
    # R-GW2: the log not for the shadow's hypothesis, no 'no A' count on guarded frames, pc-lite native frame
    assert "if (!shadow && (uint32_t)wguard != cv_pcw_glogged)" in live
    assert "else if ((fl & 16u) && !shadow && !wguard) cv_pcn_noa++;" in live
    assert "& 16u) || wguard) {   /* no vectors, the net off, gv_wide */" in live
    # cv_mv_wide: reset every frame before the target read, set only in mv mode
    b = tgw.between(live, "    int pcmode = 0;", "int vok =")
    assert b.index("cv_mv_wide = 0;") < b.index("gv_mvfg_target(") < b.index("cv_mv_wide = (uint32_t)(gv_mvfg_wide(wd) == 1);")
    print("pcw static: guard in pcmode for cv_mv_wide only, vprev dropped, flag re-read with f1q, log once per change")


def part_b() -> None:
    text = (tgw.ROOT / "tools" / "tests" / "test_canvas_runtime.py").read_text(encoding="utf-8")
    sys.path.insert(0, str(tgw.ROOT / "tools" / "tests"))
    import test_canvas_runtime as tcr
    pre = tgw.between(text, "pre=r'''", "'''\n    checks=")[len("pre=r'''"):]
    head = tgw.CANVAS_MAIN[:tgw.CANVAS_MAIN.index("int main(void) {")]
    old = "static size_t cv_pool_need(void) { return CV_POOL_BYTES; }"
    assert head.count(old) == 1
    head = head.replace(old, "static size_t cv_pool_need(void) { return g_cv_lite == 3 ? CV_PCL_POOL_HY : CV_POOL_BYTES; }")
    code = tcr.macro('PKT3') + pre + tcr.DESC[tcr.DESC.index('static inline void make_t_ex'):
                                               tcr.DESC.index('static inline void fill_pcopy8_table')]
    code += tcr.macro('PASS_BARRIER') + tcr.macro('SET_PASS') + head + MAIN
    print(tgw.run_c("gvpcw_canvas", code).strip())


def main() -> None:
    part_a()
    part_b()
    print("test_gv_pcw: all checks passed")


if __name__ == "__main__":
    main()
