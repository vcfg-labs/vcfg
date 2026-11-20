/* C236T step 1: the classic 2.36 frame generation as a canvas tier, behind the flag /data/bb_probe/c236tier.
   Included by canvas_live.h (before canvas_harvest) when CV_C236 is 1 (main.c); host tests of canvas_live.h without it
   compile none of this, and a plugin without the flag file runs exactly as before (g_cv_c236 0: no branch is taken).

   Flag (read once by plugin_load, raw kernel IO): "all" / "1" / "*" = every title, or CUSA ids (any separators, a
   regional family counts); "0" as the first token = off; no file / empty = off.
   Frame: the title is listed, the canvas runs (full or lite-with-history pool, 1080p, no canvas_720), and the frame
   has NO game vectors: no vector target, no cam_mv / egomo frame, no shadow check (the frame the own-flow tiers would
   build; unconfirmed vectors keep the own flow, their check needs it), no c2_nonvec. canvas_build_locked then emits
   the passes of build_dcb_flow8: pyr8 me3 me2 gm8 fgs8 me1 mf8 | WaitFlipDone(mid) | phase8 warp8 [rcas8, the mid only,
   as post_mid_only()] writing the canvas scanout (mid), then the canvas's own retain_b (B -> history) on the canvas
   table. Same shader code as the classic path (g_sh8_off, loaded in every mode by gpu_init), same dispatch sizes.
     work: its own 0x190000 bytes (W8_END 0x18C000) of FlexibleMemory, alloc_flex_gpu once at the first canvas set-up;
           never the global work pointer, which is the net's pool scratch in canvas mode. No memory: the flag is
           ignored with one log line (no retry).
     P:    the canvas history = B of the previous canvas frame (retain_b is the last pass of every canvas order, also of
           this one), 1920 pitch, linear (tile 8), its own T#. Not the game's previous buffer: on a 2-buffer ring the
           game renders into it again before this frame is shown; the history is the canvas's copy of exactly that
           frame. A cold canvas frame (seq gap, new handle / format, the governor's cold request) has no valid history:
           P = B there.
     repeat (flags bit 1, phase8 t = 0: the mid is P): the first frame of the tier after any other route, a cold
           frame, and a period > 66.7 ms (the classic repeat guard). The first frame's me passes still run, so the next
           frame finds this pair's pyramid and F (no F of an older pair is read on a warm frame).
     pyramid warm (FG8_FLAG_PYR_WARM, parity alternating): the previous canvas frame was this tier and seq is
           contiguous (its C is this P); the history makes the classic key "P == last C" never true, so the key is
           the sequence.
     t: phase8's own (adaptive with the 'phase' option, else 0.5); the canvas has no PLL t.
     governor: not sampled on these frames and its tier kept (its tiers are own-flow tiers; the 2.36 cost would be
           charged to them), also through gpu_busy_skips of a 2.36 frame; logged. No route change is reported to it.
   Leaving the tier (vectors found, shadow, c2): one real B (t[60] = t[61] = 1), as the vector path does when it leaves:
   the net's encode / evidence state is from before the 2.36 frames. */
#define CV_C236_FILE "/data/bb_probe/c236tier"
#define CV_C236_WORK_BYTES 0x190000u
#define CV_C236_N 11u        /* stamps after: pyr8 me3 me2 gm8 fgs8 me1 mf8 phase8 warp8 rcas8 retain_b */
#define CV_C236_WAIT 7u      /* WaitFlipDone(mid) before the 8th (phase8) */
#define CV_C236_LOG_US 20000000ull
_Static_assert(W8_END <= CV_C236_WORK_BYTES, "2.36 work layout fits its block");
_Static_assert(CV_C236_N < CV_COUNT, "2.36 stamps fit the canvas stamp page (the wait stamp is CV_COUNT + 1)");

static int g_cv_c236;          /* 0 off, 1 listed (set up at the first canvas frame), 2 on */
static uint8_t *cv_c236_work;  /* the tier's own 2.36 work memory */
static uint32_t cv_c236_prev, cv_c236_pseq, cv_c236_par, cv_c236_held;
static uint32_t cv_pend_c236;  /* the pending canvas frame: 0 another route, 1 a 2.36 frame, 2 a 2.36 repeat frame */
static uint64_t cv_c236_ticks[CV_C236_N], cv_c236_fence, cv_c236_dcb, cv_c236_win, cv_c236_log_t;
static uint32_t cv_c236_n, cv_c236_rep_n, cv_c236_on_n, cv_c236_off_n;

static int cv_c236_tok(char c) { return (c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '*'; }
/* the flag file's text (NULL: no file) -> is this title listed */
static int __attribute__((unused)) cv_c236_listed(const char *text, const char *title)
{
    if (!text) return 0;
    int first = 1;
    for (const char *s = text; *s;) {
        while (*s && !cv_c236_tok(*s)) s++;
        const char *e = s;
        while (*e && cv_c236_tok(*e)) e++;
        uint32_t n = (uint32_t)(e - s);
        if (!n) break;
        if (first && n == 1u && s[0] == '0') return 0;
        first = 0;
        if (n == 1u && (s[0] == '1' || s[0] == '*')) return 1;
        if (n == 3u && s[0] == 'a' && s[1] == 'l' && s[2] == 'l') return 1;
        if (n == 9u && s[0] == 'C' && s[1] == 'U' && s[2] == 'S' && s[3] == 'A' && cv_title_token(s, n, title)) return 1;
        s = e;
    }
    return 0;
}

/* once, at the first frame the canvas is set up: the 2.36 work memory (FlexibleMemory, 0 bytes of DirectMemory) */
static void cv_c236_setup(void)
{
    if (cv_c236_work) { g_cv_c236 = 2; return; }   /* kept for the process: never allocated twice */
    g_cv_c236 = 0;
    if (!g_sh8_ok || !g_sh8_off[0] || !g_sh8_off[9] || !g_sh8_off[5]) {
        lg("C236: c236tier flag ignored: the 2.36 shaders are not loaded in g_gpu\n");
        return;
    }
    size_t fa = 0;
    if (((int32_t (*)(size_t *))(void *)sceKernelAvailableFlexibleMemorySize)(&fa) != 0 || fa < CV_C236_WORK_BYTES + (16u << 20)) {
        lg("C236: c236tier flag ignored: FlexibleMemory free 0x%zx < 0x%x + 16 MB kept for the game\n", fa, CV_C236_WORK_BYTES);
        return;
    }
    uint8_t *w = (uint8_t *)alloc_flex_gpu(CV_C236_WORK_BYTES, 0x10000u);
    if (!w) {
        lg("C236: c236tier flag ignored: no FlexibleMemory for the 2.36 work (0x%x bytes)\n", CV_C236_WORK_BYTES);
        return;
    }
    memset(w, 0, CV_C236_WORK_BYTES);
    CV_SFENCE();
    cv_c236_work = w;
    cv_c236_prev = cv_c236_held = 0u;
    g_cv_c236 = 2;
    lg("C236: tier armed for %s (flag " CV_C236_FILE "): work %p 0x%x bytes FlexibleMemory (alloc_flex_gpu, own pointer, "
       "not the net's scratch), P = the canvas history %010llx (%s), pool %s; frames without game vectors run the 2.36 "
       "passes instead of the own flow\n", g_title_id, (void *)w, CV_C236_WORK_BYTES,
       (unsigned long long)cv_addr(CV_HISTORY_OFFSET),
       (g_cv_np & CV_NP_HISTORY) ? "netpool" : g_cv_hist ? "its own DirectMemory block" : g_cv_lite ? "lite pool" : "canvas pool",
       canvas_mode_name());
}

/* may this frame run the tier (the caller decided: no vectors / shadow / c2) */
static int cv_c236_frame_ok(void)
{
    return g_cv_c236 == 2 && cv_c236_work && (g_cv_lite == 0 || g_cv_lite == 1) && !g_cv_720;
}

/* the governor keeps its tier while a 2.36 frame is pending (its tiers are the own flow's); each kind logged once per
   episode of the tier (bit 1: frame samples, bit 2: gpu_busy_skips) */
static int cv_c236_gov_hold(uint32_t bit, const char *why)
{
    if (!cv_pend_c236) return 0;
    if (!(cv_c236_held & bit)) {
        cv_c236_held |= bit;
        lg("C236: budget governor holds tier %u (%s of a 2.36 frame: not charged to the own-flow tiers)\n", cv_gov_tier, why);
    }
    return 1;
}

/* the 2.36 passes of build_dcb_flow8 into the canvas DCB (stamps ts[k + 1] after pass k, ts[CV_COUNT + 1] after the
   wait, as the canvas order loop). NULL: WaitFlipDone refused (status in *wait_status) */
static uint32_t *cv_c236_emit(uint32_t *p, uint64_t ts, uint64_t B, uint64_t history, uint64_t mid, uint32_t pitch,
                              uint32_t tile, uint32_t dfmt, uint32_t slot, uint32_t seq, int32_t handle,
                              uint32_t mid_index, int cold, int repeat, uint32_t *par_out, int32_t *wait_status)
{
    uint8_t *slotb = g_gpu + SLOT0 + slot * SLOT_SZ;
    uint32_t *tb = (uint32_t *)(slotb + 0xB00u);   /* the slot's 2.36 table, as build_dcb_flow8 (unused by the canvas) */
    uint64_t tbl = (uint64_t)(uintptr_t)tb, gb = (uint64_t)(uintptr_t)g_gpu;
    volatile uint32_t *stats = (volatile uint32_t *)(slotb + STATS_OFF);
    for (int i = 0; i < 8; i++) stats[i] = 0xFFFFFFFFu;
    int warm = !cold && cv_c236_prev && cv_c236_pseq + 1u == seq;
    uint32_t r = warm ? (cv_c236_par ^ 1u) : 0u;
    uint64_t P = cold ? B : history;
    uint32_t flags = fg8_c236_flags(warm, repeat);
    fill_table8_wh(tb, P, B, mid, 1920u, 1080u, pitch, tile, r, mid_index & 0x7FFFu, flags, cv_c236_work, g_mon, stats);
    /* the history has its own T# (1920 pitch, linear); all three with the data format read once by the caller */
    canvas_scene_texture(tb + 0, P, 1920u, 1080u, cold ? pitch : 1920u, cold ? tile : 8u, dfmt);
    canvas_scene_texture(tb + 8, B, 1920u, 1080u, pitch, tile, dfmt);
    canvas_scene_texture(tb + 16, mid, 1920u, 1080u, pitch, tile, dfmt);
    uint32_t rcas = fg8_c236_post(tb, slotb);
    const FgDim D = fg_dim(1920u, 1080u);
#define C236_DISPATCH(x, y) do { *p++ = PKT3(0x15, 4, 1); *p++ = (x); *p++ = (y); *p++ = 1; *p++ = 1; } while (0)
#define C236_STAMP(k) do { p = canvas_stamp(p, ts + ((k) + 1u) * 8u, 1, 0); } while (0)
    *p++ = PKT3(0x58, 6, 0); *p++ = 0x88400000u; *p++ = 1; *p++ = 0; *p++ = 0; *p++ = 0; *p++ = 0x0au;   /* inv scalar cache */
    *p++ = PKT3(0x76, 3, 1); *p++ = 0x240; *p++ = (uint32_t)tbl; *p++ = (uint32_t)(tbl >> 32);
    SET_PASS(g_sh8_off[0], PYR8_RSRC1, PYR8_RSRC2);   C236_DISPATCH(D.px, D.py);   PASS_BARRIER(); C236_STAMP(0u);
    SET_PASS(g_sh8_off[1], ME3_RSRC1, ME3_RSRC2);     C236_DISPATCH(D.m3x, D.m3y); PASS_BARRIER(); C236_STAMP(1u);
    SET_PASS(g_sh8_off[2], ME2_RSRC1, ME2_RSRC2);     C236_DISPATCH(D.m2x, D.m2y); PASS_BARRIER(); C236_STAMP(2u);
    SET_PASS(g_sh8_off[7], GM8_RSRC1, GM8_RSRC2);     C236_DISPATCH(1, 1);         PASS_BARRIER(); C236_STAMP(3u);
    SET_PASS(g_sh8_off[8], FGS8_RSRC1, FGS8_RSRC2);   C236_DISPATCH(32, 1);        PASS_BARRIER(); C236_STAMP(4u);
    SET_PASS(g_sh8_off[3], ME1_RSRC1, ME1_RSRC2);     C236_DISPATCH(D.px, D.py);   PASS_BARRIER(); C236_STAMP(5u);
    SET_PASS(g_sh8_off[9], MF8_RSRC1, MF8_RSRC2);     C236_DISPATCH(D.px, D.py);   PASS_BARRIER(); C236_STAMP(6u);
    int32_t status = insert_wait_flip_done(p, 7, handle, mid_index);   /* the mid is off screen before it is written */
    if (status != 0) { *wait_status = status; return NULL; }
    p += 7;
    p = canvas_stamp(p, ts + (CV_COUNT + 1u) * 8u, 1, 0);
    if (flags & 1u) { *p++ = PKT3(0x58, 6, 0); *p++ = 0x80C40000; *p++ = 1; *p++ = 0; *p++ = 0; *p++ = 0; *p++ = 0x0A; }
    SET_PASS(g_sh8_off[4], PHASE8_RSRC1, PHASE8_RSRC2); C236_DISPATCH(1, 1);       PASS_BARRIER(); C236_STAMP(7u);
    SET_PASS(g_sh8_off[5], WARP8_RSRC1, WARP8_RSRC2); C236_DISPATCH(D.wx, D.wy);   PASS_BARRIER(); C236_STAMP(8u);
    if (rcas) { SET_PASS(g_sh8_off[14], RCAS8_RSRC1, RCAS8_RSRC2); C236_DISPATCH(D.wx, D.wy); PASS_BARRIER(); }
    C236_STAMP(9u);
#undef C236_STAMP
#undef C236_DISPATCH
    *par_out = r;
    return p;
}

/* harvest of a 2.36 frame: its own pass times (not the net's cv_pass_ticks; retain_b goes to its usual column) and
   one line every 20 s */
static void cv_c236_harvest(volatile uint64_t *t, uint64_t before_gather, uint64_t fence)
{
    uint64_t sum = 0;
    for (uint32_t k = 0; k < CV_C236_N; ++k) {
        uint64_t start = k == CV_C236_WAIT ? before_gather : t[k];
        uint64_t d = t[k + 1] >= start ? t[k + 1] - start : 0;
        cv_c236_ticks[k] += d;
        if (k + 1u < CV_C236_N) sum += d;
        else cv_pass_ticks[CV_RETAIN_PASS] += d;
    }
    cv_c236_win += sum;
    cv_c236_fence += fence;
    cv_c236_dcb += t[CV_C236_N] > t[0] && t[CV_C236_N] - t[0] > fence ? t[CV_C236_N] - t[0] - fence : 0;
    cv_c236_n++;
    if (cv_pend_c236 == 2u) cv_c236_rep_n++;
    uint64_t now = sceKernelGetProcessTime();
    if (!cv_c236_log_t) cv_c236_log_t = now;
    if (!cv_rate || now < cv_c236_log_t + CV_C236_LOG_US) return;
    double s = 1.0 / ((double)cv_rate * cv_c236_n);
    const uint64_t *k = cv_c236_ticks;
    double pyr = s * k[0], mot = s * (k[1] + k[2] + k[3] + k[4] + k[5] + k[6]), wp = s * (k[7] + k[8] + k[9]);
    lg("C236 ms: pyr8 %.3f me3 %.3f me2 %.3f gm8+fgs8 %.3f me1 %.3f mf8 %.3f fence %.3f phase8 %.3f warp8 %.3f rcas8 %.3f "
       "retain_b %.3f | pyramid %.2f + motion %.2f + warp/post %.2f = %.2f ms, canvas total %.2f ms (frames %u, repeats %u, "
       "switches on %u off %u, %u s)\n", s * k[0], s * k[1], s * k[2], s * (k[3] + k[4]), s * k[5], s * k[6],
       s * cv_c236_fence, s * k[7], s * k[8], s * k[9], s * k[10], pyr, mot, wp, pyr + mot + wp, s * cv_c236_dcb,
       cv_c236_n, cv_c236_rep_n, cv_c236_on_n, cv_c236_off_n, (uint32_t)((now - cv_c236_log_t) / 1000000ull));
    memset(cv_c236_ticks, 0, sizeof(cv_c236_ticks));
    cv_c236_fence = cv_c236_dcb = 0;
    cv_c236_n = cv_c236_rep_n = cv_c236_on_n = cv_c236_off_n = 0u;
    cv_c236_log_t = now;
}
