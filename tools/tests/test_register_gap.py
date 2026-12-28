#!/usr/bin/env python3
"""Our display buffers beside other groups: the sequences of the players' logs (2.37, 2.38-beta2) through the real code.

Cut out of main.c and compiled on the PC: the whole RegisterBuffers hook of a late start, the piece of safe_try_activate that picks
the indices and registers ours, the surface size, and the terms of the flip hook that let a flip in. VideoOut is a model of
what the logs show: an index that is taken is refused with 0x80290010, a buffer that runs past its memory with 0x80290013, and a group
that is on the screen is not let go (0x80290009).

- CUSA02168, CUSA24769 (PS4 Pro): one memory, registered at 0..2 with a pitch of 3840 and at 3..5 with 1920, option 7; flips on 0..2.
- CUSA09171 and others with another FG plugin: its group at 14..15 (or 12..15, or of another size), flips on it. It has to stay there.
- Somebody wants an index of ours later: the call must go through.
"""
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
MAIN = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")


def between(s: str, a: str, b: str) -> str:
    i = s.index(a)
    return s[i:s.index(b, i)]


def fn(sig: str) -> str:
    m = re.search(r"^" + re.escape(sig) + r"[^;{]*\n\{\n.*?^\}\n", MAIN, re.M | re.S)
    return m.group(0) if m else ""


def parts() -> dict:
    hook = fn("int32_t sceVideoOutRegisterBuffers_hook(")
    a = hook.index("    if (attr && startIndex == 0 && bufferNum >= 2 && bufferNum <= 8 && addresses && (g_mbuf_state >= 0")
    hook = hook[:a] + hook[hook.index("    int32_t rn = vo_register_raw("):]   # that branch is for !g_safe
    act = fn("static void safe_try_activate(uint32_t handle)")
    first = "    int hi = g_game_idx_hi" if "    int hi = g_game_idx_hi" in act else "    int want_pcopy = !g_canvas_mode"
    flip = fn("static int32_t flip_inner_ex(")
    return {
        "HELPERS": fn("static int free_idx(") + fn("static int flip_idx_ok(") + fn("static void ours_leave("),
        "SIZE": fn("static size_t neo_tiled_scan_bytes(") + fn("static size_t surface_stride_ex(") + fn("static uint32_t game_idx_end("),
        "HOOK": hook,
        "WANT": between(act, first, "    if (g_classic_lean &&"),
        "ENOUGH": between(act, "    if (want > avail_idx) want = avail_idx;\n", "    // Allocate display buffers (m) FIRST"),
        "PLACE": between(act, "    int base = f", "    void *ext[8];"),
        "REGISTER": between(act, "        r1 = HOOK_CONTINUE(sceVideoOutRegisterBuffers", '        STAGE("safe mode RegisterBuffers (late group at %d, %d x 0x%zx) ='),
        "TABLES": between(act, "    for (int i = 0; i < nm; i++) g_buf[base + i]", "    g_pcopy_avail = (want_pcopy"),
        "LET_IN": re.search(r"&& dcb && dcbSz && (.+)\) \{\n", flip).group(1),
        "STRANGE": re.search(r"else if \(!flip_idx_ok\(index\)\) \{[^\n]*\n(.*?)            fgs_pass\(FGW_BUFFER_INDEX", flip, re.S).group(1),
        "PAIR": re.search(r"mid1080_res_ok\(\) && (g_prev_idx < .+?) && mbufs_ready\(handle\)\);", flip).group(1),
    }


C = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define ASSERT(c) do { if (!(c)) { printf("%s: line %d: %s\n", g_case, __LINE__, #c); exit(1); } } while (0)
static const char *g_case = "";
typedef struct { uint32_t format, tilingMode, aspectRatio, width, height, pitchInPixel, option, reserved; } VoAttr;
#define STAGE(...) ((void)0)
#define lg(...) ((void)0)
#define LOG_DIR "/data/bb_probe"
#define INJECT_AFTER_FLIPS 120
#define HOOK_CONTINUE(sym, type, ...) raw_##sym(__VA_ARGS__)
#define vo_register_raw raw_sceVideoOutRegisterBuffers
#define rm_answer(rc, a) ((void)(rc), (void)(a))

/* ---- VideoOut */
static uint64_t vo_va[16], vo_mem[8][2];        /* what is registered; the mapped memory */
static int vo_of[16], vo_used[4], vo_cur, vo_mems, vo_left, vo_late;   /* vo_left: polls until the buffer on the screen is a game's one again */
static int vo_neo;
static uint64_t vo_bytes(const VoAttr *a)       /* a tiled surface */
{
    if (!vo_neo) return (uint64_t)a->pitchInPixel * ((a->height + 63u) & ~63u) * 4u;
    return (uint64_t)((a->pitchInPixel + 255u) & ~255u) * ((a->height + 127u) & ~127u) * 4u;
}
static int32_t raw_sceVideoOutRegisterBuffers(int32_t h, int32_t s, void *const *a, int32_t n, const VoAttr *at)
{
    ASSERT(h == 1 && at && s >= 0 && n > 0 && s + n <= 16);
    for (int i = 0; i < n; i++) {
        uint64_t va = (uint64_t)(uintptr_t)a[i];
        int in = 0;
        for (int k = 0; k < vo_mems; k++) in |= va >= vo_mem[k][0] && va + vo_bytes(at) <= vo_mem[k][1];
        if (!in) return (int32_t)0x80290013;
    }
    for (int i = 0; i < n; i++) if (vo_va[s + i]) return (int32_t)0x80290010;
    int sl = 0;
    while (sl < 4 && vo_used[sl]) sl++;
    if (sl == 4) return (int32_t)0x8029000F;
    vo_used[sl] = 1;
    for (int i = 0; i < n; i++) { vo_va[s + i] = (uint64_t)(uintptr_t)a[i]; vo_of[s + i] = sl; }
    return sl;
}
static int32_t sceVideoOutUnregisterBuffers(int32_t h, int32_t sl)
{
    ASSERT(h == 1 && sl >= 0 && sl < 4);
    if (!vo_used[sl]) return (int32_t)0x8029000A;
    if (vo_cur >= 0 && vo_of[vo_cur] == sl) return (int32_t)0x80290009;
    for (int i = 0; i < 16; i++) if (vo_va[i] && vo_of[i] == sl) vo_va[i] = 0;
    vo_used[sl] = 0;
    return 0;
}
static uint32_t slept;
static int sceKernelUsleep(uint32_t us)
{
    slept += us;
    if (vo_left && !--vo_left) vo_cur = 0;     /* the game's half of the pair */
    return 0;
}

/* ---- the plugin's state and what the cut pieces call */
static uint64_t g_buf[16];
static uint16_t g_buf_pitch[16];
static int g_nbuf, g_mbuf_state, g_mid1080, g_nmid, g_pcopy_avail, g_pcopy_on, g_mbase = 16, g_ngame = 3, g_game_idx_hi, g_ext_attr_slot = -1, g_ext_nm;
static uint32_t g_bw, g_bh, g_pitch, g_prev_idx, g_prev2_idx, g_t_dfmt, g_cv_scanout_fmt, g_flips, g_dbg_allocs;
static int32_t g_handle = -1, g_game_attr_slot;
static VoAttr g_attr, g_ext_attr;
static void *g_ext_va[8], *g_pre_mem;
static size_t g_pre_size;
static int g_t_is_neo, g_fmt_supported = 1, g_safe = 1, g_safe_active, g_dbg_hooks, g_bench_enabled, g_og2_active, g_canvas_mode, g_known_game = 1, g_np_slim, g_cv_720;
static uint64_t g_scan_lin_lo, g_scan_lin_hi;
static char g_inert_reason[64], g_title_id[16] = "CUSA00001";
static struct { int mode; } g_rs_cmd;
static struct { int present_copy, target_hz, fg_mult; } g_cfg;
static const VoAttr *rs_scanout_note(const VoAttr *a, VoAttr *f) { (void)f; return a; }
static void cusa10249_apply_deferred_tail_if_needed(void) {}
static void flush_map_run(void) {}
static void crash_handlers_install(void) {}
static void bw_start(void) {}
static void pyr_cache_invalidate(void) {}
static void br_reg(int f, int n, void *const *v, const VoAttr *a) { (void)f; (void)n; (void)v; (void)a; }
static void psp_note(int32_t h, int32_t n, const VoAttr *a) { (void)h; (void)n; (void)a; }
static int spare_rereg(void) { return 1; } static void spare_reg_end(int *on) { (void)on; }
static void ups_front_register(int32_t h, int32_t s, void *const **a, int32_t n, const VoAttr **at) { (void)h; (void)s; (void)a; (void)n; (void)at; }
static void vov_set_format(uint32_t f) { (void)f; }
static void scan_lin_attr(VoAttr *a) { (void)a; }
static int og2_game_reregistered(int32_t h, const VoAttr *a, int hi) { (void)h; (void)a; (void)hi; return 0; }
static int fg_res_supported(uint32_t w, uint32_t h) { return w && h; }
static int vcfg_in_family(const char *t, const char *f) { return !strcmp(t, f); }
static uint32_t tile_idx_now(void) { return g_t_is_neo ? 10u : 8u; }
static const char *refused;
static void safe_refuse(const char *why) { refused = why; }
static void canvas_lite_drop(void) {}

@HELPERS@
@SIZE@
@HOOK@

/* ---- frame 120. Returns what VideoOut said to ours. */
static uint64_t next_va = 0x88ca00000ull;
static int late_nm, late_base; static size_t late_one;
static void activate_(uint32_t handle, int32_t *rc)
{
    size_t one = surface_stride_ex(1);
@WANT@
@ENOUGH@
    int nm = want;
    uint64_t need = ((uint64_t)one * (unsigned)nm + 0x1FFFFFu) & ~0x1FFFFFull;    /* alloc_mbufs */
    uint8_t *m = (uint8_t *)(uintptr_t)next_va;
    vo_mem[vo_mems][0] = next_va; vo_mem[vo_mems++][1] = next_va + need;
    next_va += need + 0x4000000u;
@PLACE@
    void *ext[8];
    for (int i = 0; i < nm; i++) ext[i] = m + (size_t)i * one;
    int32_t r1 = -1;
@REGISTER@
    *rc = r1; late_nm = nm; late_base = base; late_one = one;
    if (r1 < 0) return;
    g_ext_attr_slot = r1; g_ext_nm = nm; g_ext_attr = g_attr;
    for (int i = 0; i < nm; i++) g_ext_va[i] = ext[i];
@TABLES@
    g_nmid = nm; g_mbuf_state = 1; g_safe_active = 1;
}
static int32_t activate(int hz)
{
    int32_t rc = -1;
    g_cfg.target_hz = hz; g_cfg.fg_mult = 2; refused = NULL; g_flips = 120;
    activate_(1u, &rc);
    return rc;
}
static int let_in(uint32_t index) { return @LET_IN@; }                    /* the flip gets our pass (menu, overlay, generated frame) */
static int pair(uint32_t prev, uint32_t index) { (void)index; g_prev_idx = prev; return let_in(index) && g_mbuf_state == 1 && @PAIR@; }

static int flip(uint32_t index)                 /* one flip after the other. 1: a generated frame goes out in front of it */
{
    if (!let_in(index)) {
@STRANGE@
        return 0;
    }
    const int p = pair(g_prev_idx, index);
    g_prev2_idx = g_prev_idx; g_prev_idx = index;
    return p;
}

static VoAttr hd(uint32_t fmt, uint32_t pitch, uint32_t opt) { VoAttr a = { fmt, 0, 0, 1920, 1080, pitch, opt, 0 }; return a; }
static int32_t reg(int s, int n, uint64_t va, uint64_t step, VoAttr a)
{
    void *b[8];
    for (int i = 0; i < n; i++) b[i] = (void *)(uintptr_t)(va + step * (unsigned)i);
    vo_mem[vo_mems][0] = va; vo_mem[vo_mems++][1] = va + step * (unsigned)n;
    return sceVideoOutRegisterBuffers_hook(1, s, b, n, &a);
}
static void begin(const char *name, int neo)
{
    g_case = name; memset(vo_va, 0, sizeof(vo_va)); memset(vo_used, 0, sizeof(vo_used)); vo_cur = -1; vo_mems = vo_left = 0; slept = 0;
    memset(g_buf, 0, sizeof(g_buf)); memset(g_buf_pitch, 0, sizeof(g_buf_pitch)); memset(&g_attr, 0, sizeof(g_attr));
    g_bw = g_bh = g_pitch = 0; g_nbuf = g_mbuf_state = g_safe_active = g_ext_nm = g_game_idx_hi = 0; g_mbase = 16; g_ngame = 3; g_ext_attr_slot = -1;
    g_t_is_neo = vo_neo = neo; g_flips = 0; g_canvas_mode = 1; g_inert_reason[0] = 0;
}
static void ours_there(int nm)      /* VideoOut and our tables agree, and every buffer is inside its memory */
{
    ASSERT(g_mbuf_state == 1 && g_ext_nm == nm && g_ext_attr_slot > 0);
    for (int i = 0; i < nm; i++)
        ASSERT(vo_va[g_mbase + i] == (uint64_t)(uintptr_t)g_ext_va[i] && g_buf[g_mbase + i] == vo_va[g_mbase + i] && vo_of[g_mbase + i] == g_ext_attr_slot);
}

/* one memory in two groups: 0x80290014 and 0x80290013 in the logs */
static void two_pitches(const char *name, uint64_t va, int hz, int nm)
{
    begin(name, 1);
    ASSERT(reg(0, 3, va, 0x2000000u, hd(0x88000000u, 3840, 0)) == 0);
    ASSERT(reg(3, 3, va, 0x2000000u, hd(0x88000000u, 1920, 7)) == 1);
    vo_cur = 0;
    int32_t rc = activate(hz);
    if (rc < 0) printf("%s: ours refused with 0x%08x, %d x 0x%zx\n", name, (unsigned)rc, late_nm, late_one);
    ASSERT(rc == 2);
    ours_there(nm);
    ASSERT(g_mbase == 16 - nm && g_pitch == 3840 && g_ext_attr.pitchInPixel == 3840 && late_one >= 3840u * 1152u * 4u);
    ASSERT(pair(0, 1) && pair(1, 2) && pair(2, 0));
    ASSERT(!let_in(3) && !let_in(5));          /* the other view of that memory: our tables would read it with the wrong pitch */
}
/* another plugin's buffers: its group stays, ours go below, its flips get no generated frame but keep the menu */
static void beside(const char *name, int n, int fours, uint32_t w, int cur, int hz, int nm, int base)
{
    VoAttr g = hd(0x88000000u, 1920, 0), o = g;
    o.width = w; if (w != 1920) { o.height = 810; o.pitchInPixel = 1536; }
    begin(name, 0);
    ASSERT(reg(0, n, 0x2048000000ull, 0x7f8000u, g) == 0);
    ASSERT(reg(14, 2, 0x8d3e00000ull, 0x800000u, o) == 1);
    if (fours) ASSERT(reg(12, 2, 0x40e00000ull, 0x800000u, o) == 2);
    uint64_t was[16]; memcpy(was, vo_va, sizeof(was));
    vo_cur = cur;
    int32_t rc = activate(hz);
    for (int i = fours ? 12 : 14; i < 16; i++) ASSERT(vo_va[i] == was[i]);     /* 23 of 46 starts fell to 2-5 flips/s without them */
    if (rc < 0) printf("%s: ours refused with 0x%08x at %d\n", name, (unsigned)rc, late_base);
    ASSERT(rc > 0);
    ours_there(nm);
    ASSERT(g_mbase == base);
    ASSERT(pair(0, 1));
    ASSERT(!pair(14, 0) && !pair(0, 15) && !pair(14, 15));
    ASSERT(let_in(14) == (w == 1920));         /* a buffer we were not told the size of is left alone */
    /* the other one generates: its frame stands between two of the game's, and ours must not add a third. It stops: ours is back */
    g_prev_idx = g_prev2_idx = 0xFFFFFFFFu;
    ASSERT(!flip(0) && flip(1) && flip(0) && !flip(15) && !flip(1) && !flip(14) && !flip(0) && !flip(15) && !flip(1) && flip(0) && flip(1));
}
static void plain(const char *name, int groups, int n, int hz, int nm)
{
    begin(name, 0);
    for (int k = 0; k < groups; k++) ASSERT(reg(k * n, n, 0x900000000ull, 0x800000u, hd(0x80000000u, 1920, 0)) == k);
    vo_cur = 0;
    ASSERT(activate(hz) == groups);
    ours_there(nm);
    ASSERT(g_mbase == 16 - nm && g_nbuf == 16 && pair(0, 1));
}
/* after our set-up somebody registers first .. first + num - 1. stuck: ours never leaves the screen */
static void later(const char *name, int first, int num, uint32_t w, int stuck)
{
    VoAttr a = hd(0x80000000u, 1920, 0);
    begin(name, 0);
    ASSERT(reg(0, 3, 0x900000000ull, 0x800000u, a) == 0);
    vo_cur = 0;
    ASSERT(activate(120) == 1);
    ours_there(4);
    ASSERT(g_mbase == 12);
    vo_cur = 12; vo_left = stuck ? 0 : 40;     /* a generated frame is on the screen, 20 ms */
    if (w != 1920) { a.width = w; a.height = 720; a.pitchInPixel = w; }
    int32_t r = reg(first, num, 0xa00000000ull, 0x800000u, a);
    ASSERT(slept < 100000u);
    if (stuck) { ASSERT(r == (int32_t)0x80290010 && g_mbuf_state == -1); return; }
    if (r < 0) printf("%s: the caller got 0x%08x\n", name, (unsigned)r);
    ASSERT(r > 0);
    for (int i = 0; i < num; i++) ASSERT(vo_va[first + i] == 0xa00000000ull + 0x800000u * (unsigned)i);
    for (int i = 0; i < 3; i++) ASSERT(vo_va[i] && g_buf[i] == vo_va[i]);       /* the game's own first group was not touched */
    if (first >= 14) { ASSERT(g_mbuf_state == -1 && !strcmp(g_inert_reason, "INERT: DUAL PLUGIN CONFLICT") && !pair(0, 1)); return; }
    ours_there(4);
    ASSERT(g_mbase + 4 <= first || g_mbase >= first + num);
    if (w != 1920) ASSERT(!let_in(first));     /* the plane is not ours to draw on */
    ASSERT(g_ngame == 3 && g_nmid == 4 && pair(0, 1));
}
/* CUSA13323, CUSA11456 on a PS4 Pro: three groups in 3840x2160, one memory, then 2..3 again in 1920x1080 (7 starts of 6 consoles). late: ours are in place */
static VoAttr uhd(void) { VoAttr a = hd(0x80000000u, 3840, 0); a.width = 3840; a.height = 2160; return a; }
static int32_t again(int s, uint64_t va, VoAttr a) { ASSERT(sceVideoOutUnregisterBuffers(1, s / 2) == 0); return reg(s, 2, va, 0x1fe0000u, a); }
static void group_in_another_size(int late)
{
    const uint64_t va = 0x1507880000ull;
    begin(late ? "2..3 smaller, ours in place" : "2..3 smaller", 1);
    for (int k = 0; k < 3; k++) ASSERT(reg(2 * k, 2, va, 0x2400000u, uhd()) == k);
    vo_cur = 0;
    if (late) { ASSERT(activate(60) == 3); ours_there(g_ext_nm); }
    ASSERT(let_in(0) && let_in(2) && let_in(4));
    ASSERT(again(2, va + 0x40000u, hd(0x80000000u, 1920, 0)) == 1);
    ASSERT(!let_in(2) && !let_in(3));                              /* our tables are made for 3840x2160 */
    ASSERT(let_in(0) && let_in(1) && let_in(4) && let_in(5));
    if (late) { ours_there(g_ext_nm); ASSERT(pair(0, 1) && !pair(2, 3) && !pair(1, 2)); }
    vo_cur = 4;
    ASSERT(again(0, va, hd(0x80000000u, 1920, 0)) == 0);           /* the first group follows: now 4..5 are the others */
    ASSERT(let_in(0) && let_in(1) && !let_in(4) && !let_in(5));
    if (late) ASSERT(let_in(2) && let_in(3) && g_buf[2] == va + 0x40000u);   /* without ours a registration at 0 forgets every other group */
    vo_cur = 0;
    ASSERT(again(4, va, hd(0x80000000u, 1920, 0)) == 2 && let_in(4) && let_in(5));
}
/* a refused call changes nothing: another plugin tries 3..4 in 1280x720 while the game has 3..5 */
static void refused_in_another_size(void)
{
    VoAttr a = hd(0x80000000u, 1920, 0), o = a;
    o.width = 1280; o.height = 720; o.pitchInPixel = 1280;
    begin("refused in another size", 0);
    ASSERT(reg(0, 3, 0x900000000ull, 0x800000u, a) == 0 && reg(3, 3, 0x900000000ull, 0x800000u, a) == 1);
    ASSERT(reg(3, 2, 0xa00000000ull, 0x800000u, o) == (int32_t)0x80290010);
    ASSERT(let_in(3) && let_in(4) && g_buf[3] == 0x900000000ull);
}
/* the same pitch with other rows, CUSA02168 has 3840 for both of its sizes */
static void same_pitch(void)
{
    VoAttr a = uhd();
    a.width = 3200; a.height = 1800;
    begin("the same pitch", 1);
    ASSERT(reg(0, 3, 0x900000000ull, 0x2400000u, a) == 0 && reg(3, 3, 0x900000000ull, 0x2400000u, a) == 1);
    ASSERT(sceVideoOutUnregisterBuffers(1, 1) == 0);
    ASSERT(reg(3, 3, 0x900000000ull, 0x2400000u, hd(0x80000000u, 3840, 0)) == 1);
    ASSERT(let_in(0) && !let_in(3) && !let_in(5));
}
int main(int argc, char **argv)
{
    int t = argc > 1 ? atoi(argv[1]) : 0;
    if (t == 1) two_pitches("CUSA02168", 0x881400000ull, 120, 4);
    if (t == 2) two_pitches("CUSA24769", 0x881400000ull, 60, 1);
    if (t == 3) beside("CUSA09171", 3, 0, 1920, 15, 100, 3, 11);
    if (t == 4) beside("CUSA07412", 3, 0, 1920, 0, 60, 1, 13);
    if (t == 5) beside("CUSA08519", 2, 1, 1920, 1, 120, 4, 8);
    if (t == 6) beside("CUSA02299", 2, 1, 1440, 1, 120, 4, 8);
    if (t == 7) { plain("one group", 1, 3, 60, 1); plain("one group", 1, 3, 120, 4); plain("CUSA13323", 3, 2, 60, 1); plain("CUSA13323", 3, 2, 120, 4); }
    if (t == 8) later("the game over ours", 12, 2, 1920, 0);
    if (t == 9) later("the game below and over ours", 10, 3, 1920, 0);
    if (t == 10) later("another plugin over ours", 14, 2, 1920, 0);
    if (t == 11) later("a plane of another size over ours", 12, 2, 1280, 0);
    if (t == 12) later("ours never leaves the screen", 12, 2, 1920, 1);
    if (t == 13) group_in_another_size(0);
    if (t == 14) group_in_another_size(1);
    if (t == 15) { refused_in_another_size(); same_pitch(); }
    printf("ok\n");
    return 0;
}
"""


class RegisterGap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
        if not cc:
            raise unittest.SkipTest("no C compiler")
        src = C
        for k, v in parts().items():
            src = src.replace("@" + k + "@", v)
        cls.dir = tempfile.TemporaryDirectory()
        c, cls.exe = pathlib.Path(cls.dir.name, "m.c"), pathlib.Path(cls.dir.name, "m.exe")
        c.write_text(src, encoding="utf-8")
        r = subprocess.run([cc, "-O1", "-w", "-Werror=implicit-function-declaration", "-o", str(cls.exe), str(c)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[:4000]

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def run_case(self, n: int):
        r = subprocess.run([str(self.exe), str(n)], capture_output=True, text=True, timeout=20)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"))

    def test_two_groups_with_two_pitches_cusa02168(self): self.run_case(1)
    def test_two_groups_with_two_pitches_cusa24769(self): self.run_case(2)
    def test_beside_another_plugin_on_the_screen_cusa09171(self): self.run_case(3)
    def test_another_plugin_is_not_thrown_out_cusa07412(self): self.run_case(4)
    def test_beside_two_groups_of_it_cusa08519(self): self.run_case(5)
    def test_beside_groups_of_another_size_cusa02299(self): self.run_case(6)
    def test_no_other_group_stays_at_the_top(self): self.run_case(7)
    def test_the_game_wants_an_index_of_ours(self): self.run_case(8)
    def test_the_game_wants_part_of_ours(self): self.run_case(9)
    def test_another_plugin_wants_an_index_of_ours(self): self.run_case(10)
    def test_a_plane_of_another_size_over_ours(self): self.run_case(11)
    def test_ours_stuck_on_the_screen_does_not_hang(self): self.run_case(12)

    def test_a_group_comes_back_in_another_size(self): self.run_case(13)
    def test_a_group_comes_back_in_another_size_with_ours_there(self): self.run_case(14)
    def test_refused_or_of_the_same_pitch(self): self.run_case(15)

    def test_the_videoout_flip_hook_asks_the_same(self):
        vo = fn("int32_t sceVideoOutSubmitFlip_hook(")
        self.assertIn("&& flip_idx_ok(u_idx)) {", vo)
        self.assertRegex(vo, r"!flip_idx_ok\(u_idx\) && \(g_inject_on \|\| osd_only\)\) \{\n\s+g_prev2_idx = g_prev_idx = 0xFFFFFFFFu;[^\n]*\n\s+fgs_pass\(FGW_BUFFER_INDEX")
        self.assertIn("g_prev_idx < game_idx_end() && u_idx < game_idx_end() && mbufs_ready(", vo)


if __name__ == "__main__":
    unittest.main()
