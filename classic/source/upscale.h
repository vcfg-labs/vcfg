// UPSCALE (feat120 UPS): a game that scans out below 1080p is shown through our own 1080p buffers, enlarged by
// classic/shaders/ups4.ll on the game's GPU queue, and frame generation works on those (generation AFTER the upscale).
//
// When the game registers its low-resolution buffers, ours of 1920x1080 are registered in their place, one for one at the same
// indices (ups_front_register). Every flip first gets our pass, the game's buffer i -> our buffer i, between the game's
// rendering and its flip tail (ups_front_take, top of flip_inner_ex). Everything behind it - both generators, the overlay, the
// pacers, 100 / 120 Hz - sees a game with a 1080p scan-out. The game's own "buffer i has left the screen" wait protects our
// buffer i, so no index or status mapping is needed. VideoOutSubmitFlip titles: the pass is submitted alone and waited for on
// the CPU (ups_front_vout).
//
// SHARED: a game that leaves no 8 MB of DirectMemory per buffer. Our 1080p buffers then live in FlexibleMemory, which cannot be
// scanned out: the plugin works on them, but VideoOut keeps the game's own low-resolution buffers under the same indices
// (vo_register_raw), so a real frame is enlarged by the display controller and a generated one comes from the canvas. Only for
// the canvas (g_safe): 2.36 registers its buffers in one group with the game's. On real frames the overlay goes on the game's own
// buffer, behind our pass (main.c osd_picture).
//
// Switch: LOG_DIR/upscale, absent or "0" = nothing below runs beyond integer tests per flip. Text: a number and perhaps the word
// "old" or "pre". The number (10 .. 150, default 80) is how much softness of the game's picture is undone (ups_kernel; useful 71 .. 97),
// with "old", and in SHARED unless it is 80, the sharpness of the cubic times 100 (50 = Catmull-Rom). The switch is read when the
// game registers its buffers, the sharpness again every 2 s on the io thread. Without the file it is on when the menu's render
// mode has made the game's scan-out smaller (g_ups_auto, render_mode.h).
//
// UNSCALE: a game that puts out 1920x1080 but draws its scene at 1280x720 and enlarges it itself, with a bilinear scaler. Our
// buffers take the place of the game's here as well, and the pass undoes that scaler and enlarges better (ups4.ll, fourth path);
// what does not come from the scaler (HUD, menus) stays as it is, pixel by pixel. On when the menu's render mode makes this start
// draw at 1280x720 (g_uns_auto, render_mode.h). LOG_DIR/unscale wins over that and over the row "Upscaler"; neither when the game
// registers its buffers = nothing. "0" = our buffers get the game's frame as it is, so it can be switched on in play. Another
// number 71 .. 97 = the softness undone, as above, else 89. Not while the scan says the scene has another size (scene.h; without
// frame generation or game vectors nobody scans, and the shader's own check does), and it rests 10 s when most pixels with an edge
// are not the scaler's. Needs the DirectMemory; not on a Pro.
//
// SHARPEN: every other game that draws less for the menu's render mode and enlarges its picture itself, in a way nobody can undo
// (temporal, interlaced). Its finished frame is sharpened (ups4.ll, sixth path) as far as the mode has made it soft, in the game's own
// buffer before the flip: one pass writes the changes into 2 MB of ours, a second one adds them where there are any. So nothing is
// registered, it can start and stop in play, real and generated frames both come from the sharp one, and with "Soft" nothing runs.
// What has been sharpened carries a mark in its alpha, which no screen shows: a game that shows a buffer again without drawing it
// anew (a pause, a loading picture) does not get it sharper each time. A title that reads its last picture again is left alone
// (gv_own_read, as with "pre").
// The 2 MB: DirectMemory as soon as 24 MB stay free besides, once the generator has its buffers; they go back when the game is
// refused memory (shp_give_back). Else FlexibleMemory. LOG_DIR/sharpen: "0" = off, another number = percent of the usual strength;
// wins over the row.
//
// Memory, at the game's registration, once: 8 MB per buffer of the game, DirectMemory when 64 MB stay free for the game, else
// (SHARED) FlexibleMemory when 16 MB stay free; + 64 KB FlexibleMemory. The GPU is several times slower on FlexibleMemory (the
// pass 1.6 .. 2.2 ms instead of 0.24, the canvas passes that read our picture 2.6 .. 3.1 times), so SHARED uses one buffer in
// the netpool while the canvas runs from there with its own history (ups_place; console 2026-12-22 CUSA13801 at 1280x720:
// 39 + 38 frames before, 43 + 42 with it). LOG_DIR/ups_pool = "0": off.
//
// SHARED below 1280x720: VideoOut refuses every such size (VOPROBE, 2026-12-22) and the game's buffers are too small to pass for a
// larger one. It then gets buffers of ours of 1280x720, 3.75 MB of DirectMemory each, and the second pass goes there. Without the
// memory the refusal reaches the game, which dies of it: g_ups.half says beforehand, in a start at a larger size, whether there is
// enough (render_mode.h).
#pragma once
#include "vout_letgo.h"

#define UPS_OUT_W 1920u
#define UPS_OUT_H 1080u
#define UPS_BUF_BYTES 0x800000u        // 1920 x 1088 x 4 rounded up to the 64 KB grid, both tilings
#define UPS_BUF_NEO 0x900000u          // the same on a PS4 Pro: tiled surfaces there are padded to 2048 x 1152
#define UPS_KEEP_FREE 0x4000000u       // DirectMemory left to the game
#define UPS_KEEP_FLEX (16u << 20)      // SHARED: FlexibleMemory left to the game
#define UPS_FRONT_MAX 4u               // the most game buffers FRONT stands in for (4 x 8 MB)
#define UPS_SLOTS 16u                  // command buffers in flight: up to 4 flips per frame, 4 frames
#define UPS_SLOT_BYTES 0x800u          // table 0x00..0x7F, stamps 0x80..0x9F, numbers 0xA0..0xDF, counters 0xE0..0xE7, a stamp 0xE8, command buffer 0x100..
#define UPS_SLOT_KERNEL 0xA0u           // 16 floats: ups_kernel
#define UPS_SLOT_COUNT 0xE0u            // 2 counters the fourth path of ups4.ll writes
#define UPS_SLOT_MID 0xE8u              // GPU time between the first pass and the second
#define UPS_SLOT_DCB 0x100u
#define UPS_SLOT_T2 0x780u              // table of another pass (SHARED: a size VideoOut refuses, or "pre")
#define UPS_SLOT_T3 0x700u              // and of a third ("pre")
#define UPS_DCB_DW ((UPS_SLOT_T3 - UPS_SLOT_DCB) / 4u)
#define UPS_SMALL_BYTES 0x3C0000u      // 1280 x 768 x 4, both tilings: a buffer of ours that VideoOut shows
#define UPS_KEEP_SMALL 0xA00000u       // ... DirectMemory left besides them: 8 MB for the generated frame, 2 MB for the game
#define UPS_CODE_OFF 0x0u
#define UPS_SLOTS_OFF 0x2000u
#define UPS_CTL_BYTES 0x10000u
#define UPS_HEAD_DW 160u               // the most ups_build writes before the tail (measured by the test)
_Static_assert(UPS4_NWORDS * 4u <= UPS_SLOTS_OFF, "ups4 fits in front of the slots");
_Static_assert(UPS_SLOTS_OFF + UPS_SLOTS * UPS_SLOT_BYTES <= UPS_CTL_BYTES, "the slots fit the control block");
_Static_assert(UPS_HEAD_DW + 128u <= UPS_DCB_DW, "our pass + the longest flip tail fit a slot");

static uint32_t ups_buf_bytes(void) { return g_is_neo > 0 ? UPS_BUF_NEO : UPS_BUF_BYTES; }

// The menu row "Upscaler" (config key upscaler, 1 = Sharp): the third path of ups4.ll or the first, UNSCALE or the frame as it is. It
// acts at once. The flag files win over it. In SHARED Sharp is "pre" (console 2026-12-23: 0.43 ms instead of 0.24, the detail of a still
// scene stays the same for 45 s, so nothing adds up). 0 = the row does nothing there.
#define UPS_PRE_ROW 1
static int g_uns_auto;               // render_mode.h: this start draws a scene of 1280x720 and the scan-out may stay 1920x1080
static volatile int g_uns_verdict;   // for its record: 1 = the game enlarges it in the known way, 2 = in another one
static int rm_now(void);             // render_mode.h: the mode the game draws at now, 0 = its own size

typedef struct { int on; uint32_t c100; } UpsCfg;

// The flag's text; NULL or an unusable text = off / the defaults. "0" alone is off, as with the other flags.
static UpsCfg ups_parse(const char *s)
{
    UpsCfg c = { 0, 80u };
    if (!s) return c;
    uint32_t v = 0, seen = 0;
    while (*s == ' ' || *s == '\t' || *s == '\r' || *s == '\n') s++;
    while (*s >= '0' && *s <= '9') { if (v < 100000u) v = v * 10u + (uint32_t)(*s - '0'); s++; seen = 1; }
    if (seen && !v) return c;
    c.on = 1;
    if (v >= 10u && v <= 150u) c.c100 = v;
    return c;
}
// Which scan-outs the stage takes: both sides below 1080p, not a side pane or a postage stamp.
static int ups_size_ok(uint32_t w, uint32_t h, uint32_t pitch)
{
    return w >= 640u && h >= 360u && w < UPS_OUT_W && h < UPS_OUT_H && pitch >= w && pitch <= 4096u;
}
// A word anywhere in the flag's text.
static int ups_word(const char *s, const char *w) { return s && strstr(s, w) != NULL; }
// UNSCALE, the text of its flag: -1 = no file, 0 = off, else the softness.
static int uns_parse(const char *s)
{
    if (!s) return -1;
    if (!ups_parse(s).on) return 0;
    while (*s == ' ' || *s == '\t' || *s == '\r' || *s == '\n') s++;
    int v = 0;
    while (*s >= '0' && *s <= '9' && v < 1000) v = v * 10 + (*s++ - '0');
    return v < 71 || v > 97 ? 89 : v;
}
// Of the pixels counted since the last look: 1 = most are not the scaler's, 0 = they are, -1 = too few to say.
static int uns_foreign(uint32_t edges, uint32_t left) { return edges < 5000u ? -1 : left > edges / 10u * 6u; }
// A game may round the rows it is given (810 -> 812). VideoOut takes 16:9 only, and the rows below may be empty: up to 15 of
// them are left out, on the screen and in our pass alike, so that real and generated frames show the same rectangle.
static uint32_t ups_rows(uint32_t w, uint32_t h)
{
    uint32_t r = w / 16u * 9u;
    return w % 16u == 0u && h > r && h - r < 16u ? r : h;
}
// The flip tail of a command buffer: the driver's NOP packet (0x687507xx) that ends it. 0 = none.
static uint32_t ups_tail_dw(const uint32_t *dw, uint32_t nd)
{
    uint32_t s = nd > 128u ? nd - 128u : 0u;
    for (uint32_t i = s; i + 16u <= nd; i++) {
        uint32_t len = ((dw[i] >> 16) & 0x3FFFu) + 2u;
        if ((dw[i] & 0xC000FF00u) == 0xC0001000u && (dw[i + 1u] >> 8) == 0x687507u && i + len == nd && len <= 128u) return len;
    }
    return 0u;
}
static void ups_fill_table(uint32_t *t, uint64_t src, uint32_t w, uint32_t h, uint32_t pitch, uint64_t dst, uint32_t ow, uint32_t oh,
                           uint32_t opitch, uint32_t tidx, uint32_t c100, int as_vout)
{
    float *f = (float *)(void *)t;
    for (int i = 0; i < 32; i++) t[i] = 0u;
    make_t(t, src, w, h, pitch, tidx);
    make_t(t + 8, dst, ow, oh, opitch, tidx);
    f[16] = 1.0f / (float)ow; f[17] = 1.0f / (float)oh; f[18] = (float)w; f[19] = (float)h;
    f[20] = 1.0f / (float)w; f[21] = 1.0f / (float)h; f[22] = (float)c100 / 100.0f;
    f[23] = !as_vout ? 0.0f : ((uint64_t)w << 20) % ow == 0u ? 0.01f : -0.01f;   // ups4.ll, second path: is the step w / ow exact in binary
    t[24] = 2u | (2u << 3) | (2u << 6);                   // S#: clamp to edge, normalised, bilinear, no mips
    t[26] = (1u << 20) | (1u << 22);
}
// The 16 numbers of the third path of ups4.ll for a picture of softness c100: 80 = .38 of a texel of its own size (the default),
// one step = .01, from 71 (.29, as crisp as a box of one texel) to 97 (.55). Fitted at .289, .38, .467 and .55 (DEV_SR.md section
// 10), straight lines between them. c, h, o1, o2, each as { e0, e1, d0, d1 }.
static void ups_kernel(float *k, uint32_t c100)
{
    static const float at[4] = { 0.289f, 0.38f, 0.467f, 0.55f };
    static const float fit[4][16] = {
        { 0.34898f, -0.19345f, -1.40531f, 3.57206f, 0.50771f, -0.07679f, -1.27009f, 1.52620f, -0.15576f, 0.51252f, 0.34285f, -1.37212f, 0.03038f, -0.07861f, -0.07249f, 0.26462f },
        { 0.45780f, -0.36080f, -1.67975f, 3.97568f, 0.48357f, -0.14644f, -1.37956f, 2.35036f, -0.19926f, 0.63474f, 0.47987f, -1.84608f, 0.04419f, -0.12544f, -0.11262f, 0.41500f },
        { 0.54940f, -0.48374f, -1.94362f, 4.34003f, 0.49436f, -0.19817f, -1.50879f, 2.81129f, -0.23491f, 0.72826f, 0.60378f, -2.21411f, 0.05689f, -0.17104f, -0.14980f, 0.53994f },
        { 0.62734f, -0.56908f, -2.19218f, 4.64372f, 0.52648f, -0.24300f, -1.65391f, 3.07628f, -0.26161f, 0.79068f, 0.70506f, -2.45528f, 0.06707f, -0.20825f, -0.17874f, 0.61900f }
    };
    float s = ((float)c100 - 42.0f) / 100.0f;
    s = s < at[0] ? at[0] : s > at[3] ? at[3] : s;
    int i = s <= at[1] ? 0 : s <= at[2] ? 1 : 2;
    float w = (s - at[i]) / (at[i + 1] - at[i]);
    for (int j = 0; j < 16; j++) k[j] = fit[i][j] + (fit[i + 1][j] - fit[i][j]) * w;
}
// The 6 numbers of the fourth path for softness s100 (.01 texel): 4 taps an axis, their weights fitted as above (DEV_SR.md, "The 6
// numbers"), folded with the undoing of the bilinear scaler (1.25 and -0.25 of two neighbours). Output x = m - 1, m, m + 1 lies at
// 5/6, 1/2, 1/6 between two texels, and texel k is made of the pixels 3q - 1 and 3q, q = (k + 1) / 2. Two of the taps of the outer
// two fall outside the four pixels read (0.02 and less): they go to the last one on that side.
static void uns_numbers(float *k, uint32_t s100)
{
    static const float at[4] = { 0.289f, 0.38f, 0.467f, 0.55f };
    static const float fit[4][6] = {
        { -0.0089f, -0.9109f, 1.9249f, -1.0188f, 1.6313f, -2.5721f },
        { -0.0224f, -1.0247f, 2.2419f, -1.2079f, 1.7819f, -3.0267f },
        { -0.0418f, -1.1132f, 2.5118f, -1.3661f, 1.9419f, -3.4275f },
        { -0.0663f, -1.1773f, 2.7343f, -1.4942f, 2.1079f, -3.7814f }
    };
    float s = (float)s100 / 100.0f - 0.42f, P[6], a[4], w[2][4];
    s = s < at[0] ? at[0] : s > at[3] ? at[3] : s;
    int i = s <= at[1] ? 0 : s <= at[2] ? 1 : 2;
    float v = (s - at[i]) / (at[i + 1] - at[i]);
    for (int j = 0; j < 6; j++) P[j] = fit[i][j] + (fit[i + 1][j] - fit[i][j]) * v;
    for (int r = 0; r < 2; r++) {
        float f = r ? 0.5f : 5.0f / 6.0f, g = 1.0f - f, h = 0.5f - f;
        a[0] = P[0] + f * (P[1] + f * (P[2] + f * P[3]));                  // texels -1, 0, 1, 2
        a[3] = P[0] + g * (P[1] + g * (P[2] + g * P[3]));
        float t = 1.0f - a[0] - a[3], o = h * (P[4] + P[5] * h * h);
        a[1] = 0.5f * t + o; a[2] = 0.5f * t - o;
        if (!r) {                                                          // m - 1: texels of the pixels (-4 -3) (-1 0) (-1 0) (+2 +3)
            w[0][0] = 1.25f * a[1] - 0.25f * a[2] + a[0];
            w[0][1] = 1.25f * a[2] - 0.25f * a[1];
            w[0][2] = 1.25f * a[3]; w[0][3] = -0.25f * a[3];
        } else {                                                           // m: (-2 -1) (-2 -1) (+1 +2) (+1 +2)
            w[1][0] = w[1][3] = 1.25f * a[0] - 0.25f * a[1];
            w[1][1] = w[1][2] = 1.25f * a[1] - 0.25f * a[0];
        }
    }
    k[0] = w[1][0]; k[1] = 0.5f * (w[0][0] + w[0][3]) - w[1][0]; k[2] = 0.5f * (w[0][3] - w[0][0]);
    k[3] = w[1][1]; k[4] = 0.5f * (w[0][1] + w[0][2]) - w[1][1]; k[5] = 0.5f * (w[0][2] - w[0][1]);
}
// Our pass: wait for the game's rendering, wait until the buffer of this index has left the screen, enlarge, write back.
// The same packets as build_dcb_post8 (main.c). `wait` = what sceGnmInsertWaitFlipDone wrote (7 dwords). small: then the second
// pass, our picture at UPS_SMALL_W x UPS_SMALL_H into the buffer VideoOut shows. Returns dwords.
#define UPS_SMALL_W 1280u
#define UPS_SMALL_H 720u
typedef struct { uint32_t tab, gx, gy; } UpsRun;   // one dispatch: its table in the slot, groups
static uint32_t ups_build(uint32_t *p0, uint64_t ctl, uint32_t slot, uint32_t seq, uint64_t src, uint32_t src_bytes,
                          const uint32_t wait[7], const UpsRun *run, uint32_t runs)
{
    uint64_t sb = ctl + UPS_SLOTS_OFF + (uint64_t)slot * UPS_SLOT_BYTES, ts = sb + 0x80u, l1 = sb + 0x90u, l2 = sb + 0x98u;
    uint64_t pg = ctl + UPS_CODE_OFF;
    uint32_t *p = p0;
#define UPS_EOP(a_, sel_, v_) do { *p++ = PKT3(0x47, 5, 0); *p++ = 0x00000528; *p++ = (uint32_t)(a_); \
        *p++ = (sel_) | ((uint32_t)((a_) >> 32) & 0xFFFFu); *p++ = (v_); *p++ = 0; } while (0)
#define UPS_WAIT(a_, v_) do { *p++ = PKT3(0x3C, 6, 0); *p++ = 0x13; *p++ = (uint32_t)(a_); *p++ = (uint32_t)((a_) >> 32); \
        *p++ = (v_); *p++ = 0xFFFFFFFFu; *p++ = 0x0A; } while (0)
#define UPS_ACQ(c_, n_, b_) do { *p++ = PKT3(0x58, 6, 0); *p++ = (c_); *p++ = (n_); *p++ = 0; *p++ = (uint32_t)((b_) >> 8); \
        *p++ = (uint32_t)((b_) >> 40); *p++ = 0x0A; } while (0)
    *p++ = PKT3(0x46, 1, 0); *p++ = 0x0000002E;           // the game's colour writes out, its shaders done
    *p++ = PKT3(0x46, 1, 0); *p++ = 0x00000407;
    UPS_EOP(l1, 0x40000000u, seq);
    UPS_WAIT(l1, seq);
    UPS_ACQ(0x82003FC0u, src_bytes >> 8, src);
    UPS_ACQ(0x80C40000u, 1u, 0ull);
    UPS_ACQ(0x88400000u, 1u, 0ull);
    for (int i = 0; i < 7; i++) *p++ = wait[i];
    UPS_EOP(ts, 0x60000000u, 0u);
    *p++ = PKT3(0x76, 4, 1); *p++ = 0x207; *p++ = 64; *p++ = 1; *p++ = 1;
    *p++ = PKT3(0x76, 3, 1); *p++ = 0x240; *p++ = (uint32_t)(sb + run[0].tab); *p++ = (uint32_t)((sb + run[0].tab) >> 32);
    *p++ = PKT3(0x76, 3, 1); *p++ = 0x20C; *p++ = (uint32_t)(pg >> 8); *p++ = (uint32_t)(pg >> 40);
    *p++ = PKT3(0x76, 3, 1); *p++ = 0x212; *p++ = UPS4_RSRC1; *p++ = UPS4_RSRC2;
    for (uint32_t i = 0; i < runs; i++) {
        if (i) { *p++ = PKT3(0x76, 3, 1); *p++ = 0x240; *p++ = (uint32_t)(sb + run[i].tab); *p++ = (uint32_t)((sb + run[i].tab) >> 32); }
        *p++ = PKT3(0x15, 4, 1); *p++ = run[i].gx; *p++ = run[i].gy; *p++ = 1; *p++ = 1;
        *p++ = PKT3(0x46, 1, 0); *p++ = 0x00000407;
        if (!i && runs > 1u) UPS_EOP(sb + UPS_SLOT_MID, 0x60000000u, 0u);
        UPS_ACQ(0x80400000u, 1u, 0ull);
    }
    UPS_EOP(ts + 8u, 0x60000000u, 0u);
    UPS_EOP(l2, 0x40000000u, seq);
    UPS_WAIT(l2, seq);
    UPS_ACQ(0x80C40000u, 1u, 0ull);
#undef UPS_EOP
#undef UPS_WAIT
#undef UPS_ACQ
    return (uint32_t)(p - p0);
}
// SHARPEN: the weights of the sixth path (beside, diagonal, at two) for the modes 1600x900, 1440x810, 1280x720 and 960x540, at pct
// percent. Fitted on finished 1080p frames of 12 games made smaller, soft as a temporal scaler leaves them, and enlarged again, with
// grain drawn at full size over them that has to stay as it is (DEV_SHARP.md).
static void shp_weights(uint32_t *t, int mode, uint32_t pct)   // t[28]: 5 = the whole picture is written, + 8 = in place
{
    static const float w[4][3] = { { 0.0115f, -0.0530f, -0.0489f }, { 0.0379f, -0.0636f, -0.0778f }, { 0.0898f, -0.0609f, -0.1328f }, { 0.1123f, -0.0762f, -0.1660f } };
    float *f = (float *)(void *)t;
    t[28] = 5u;
    for (int i = 0; i < 3; i++) f[29 + i] = w[mode - 1][i] * (float)pct / 100.0f;
}
/* end upscale core */

static struct {
    volatile uint32_t c100;
    volatile int file;                 // LOG_DIR/upscale is there: it decides, not the menu row
    volatile int pre;                  // the word "pre": SHARED, the game's own picture is sharpened before the display takes it
    int late;                          // this pass goes out behind the flip: the game's buffer is on the screen
    volatile int old;                  // the word "old" in the flag file: the first path of ups4.ll everywhere, to compare
    int undo;                          // UNSCALE: the game's buffers are 1920x1080 themselves, this memory is for that
    volatile int undo_soft;            // its flag file: -1 = none, 0 = the frame as it is, else the softness
    volatile int undo_said;            // the last look at the counters: 0 none yet, 1 at work, 2 not the scaler's picture
    volatile int undo_rest;            // looks of the io thread it still rests, most of the picture is not the scaler's
    volatile uint32_t undo_edges, undo_left;   // pixels counted by the shader, all passes (they wrap)
    int state;                         // 0 not set up, 1 ready, -1 refused for the session
    uint32_t seq;                      // pass number (never 0)
    int32_t handle;
    uint8_t *mem, *ctl;
    long phys;
    VoAttr fgame;                      // FRONT: the attributes the game registered, without the rows ups_rows leaves out
    uint32_t small;                    // SHARED: VideoOut shows UPS_SMALL_W x H at this pitch in the buffers `show`, 0 = the game's as fgame
    void **show;                       // fsrc, or flow when the game's are too small for that
    void *flow[UPS_FRONT_MAX];         // ours of UPS_SMALL_BYTES, made when VideoOut has refused a set below that size
    long low_phys;
    int idle;                          // SHARED: frame generation is off, our picture is not made
    int half;                          // a start with a set below 1280x720 can show a picture, too (0 = not known, or no memory)
    uint32_t own_w, own_h;             // size of the game's own set, taken or not
    int no;                            // OPT_US_*: why it was not taken, 0 = nothing was asked of us
    uint32_t fn, fmax;                 // buffers in use now (0 = the set on the screen is not ours) and allocated
    int shared;                        // FRONT: ours are not on the screen, the game's are
    int pooled;                        // SHARED: every index stands for the one buffer in the netpool
    void *fsrc[UPS_FRONT_MAX];         // the game's buffer behind each index
    void *fdst[UPS_FRONT_MAX];         // ours, registered in its place
    uint8_t busy[UPS_SLOTS];           // the slot's stamps have not been read yet
    // GPU time of the pass, written on the flip thread, printed by the io thread
    uint64_t ts_sum, ts_first; uint32_t ts_n, ts_max;   // ts_first: of the first of several passes
    uint64_t cal_ts, cal_cpu;
    uint32_t shown, no_tail, missed;
    volatile uint32_t line_ready; float line_avg, line_max, line_first; uint32_t line_n;
} g_ups = { .c100 = 80u };

// SHARPEN, the set of the game on the screen
#define SHP_BYTES 0x210000u             // 240 x 135 blocks of 64 changes, and a byte for each block (ups4.ll, "in place")
#define SHP_KEEP 0x1800000u             // DirectMemory left free besides ours: two more frames of the generator and what mids_live.h leaves. Ours goes back when asked for
#define SHP_FLIPS 600u                 // no memory before: the generator comes first (frame 120, or a little later)
static struct {
    uint64_t src[16];                  // the game's buffers of 1920x1080 by index, 0 = not one we can work on
    int32_t handle;
    VoAttr a;
    uint8_t *va; long phys;            // DirectMemory of ours, NULL = none. phys stays until it is released, va only while passes may use it
    uint8_t *flex;                     // or FlexibleMemory, for good
    uint64_t at; int mode;             // flip thread: the memory and the mode of this pass
    volatile int in;                   // a flip hook is about to use the memory
    volatile int backs;                // the game needed it back: 1 = not again in this start, 2 = it is on its way
    volatile uint32_t done;            // the flip of the last pass, 0 = none
    int own;                           // the scanner watches the set (gv_set_own)
    volatile int pct;                  // the flag file: -1 = none, 0 = off, else percent
    uint32_t last;                     // the flip of the last look for memory
    uint32_t blocks, passes;           // since the last line: of 2040 blocks a pass, how many had a change
} g_shp = { .pct = -1 };

#ifndef UPS_HOST_TEST
static uint8_t *ups_control(void)
{
    if (g_ups.ctl) return g_ups.ctl;   // SHARPEN had it first
    uint8_t *ctl = (uint8_t *)alloc_flex_gpu(UPS_CTL_BYTES, 0x10000u);
    if (ctl) memcpy(ctl + UPS_CODE_OFF, ups4_code, UPS4_NWORDS * 4u);
    return ctl;
}
static void ups_memory_back(void *m, long phys, uint32_t n)
{
    own_alloc_inc();
    sceKernelMunmap(m, (size_t)n * ups_buf_bytes());
    sceKernelReleaseDirectMemory(phys, (size_t)n * ups_buf_bytes());
    own_alloc_dec();
}
// DirectMemory the display can show, from the top of the game's range. NULL = nothing is kept.
static void *ups_direct(size_t need, long *phys_out, size_t align, int clear)
{
    size_t range = sceKernelGetDirectMemorySize();
    long top = (long)(range & ~(size_t)0x1FFFFFu), phys = 0;
    void *m = NULL;
    own_alloc_inc();
    int32_t r = sceKernelAllocateDirectMemory(top > (long)need ? top - (long)need : 0, top, need, align, 3 /*WC_GARLIC*/, &phys);
    if (r != 0) r = sceKernelAllocateDirectMemory(0, (long)range, need, align, 3, &phys);
    if (r == 0) {
        r = sceKernelMapDirectMemory(&m, need, 0x33, 0, phys, align);
        if (r != 0 || !m) { sceKernelReleaseDirectMemory(phys, need); m = NULL; }
    }
    own_alloc_dec();
    if (m && clear) memset(m, 0, need);
    *phys_out = phys;
    return m;
}
// n buffers of 8 MB in the game's DirectMemory and the control block with the shader. NULL = nothing is kept.
static void *ups_memory(uint32_t n, long *phys, uint8_t **ctl)
{
    void *m = ups_direct((size_t)n * ups_buf_bytes(), phys, 0x200000, 1);
    *ctl = m ? ups_control() : NULL;
    if (m && !*ctl) { ups_memory_back(m, *phys, n); m = NULL; }
    return m;
}
// The GPU time of a finished pass, before its slot is written again. 0 = the pass has not finished: the slot is not free.
static int ups_slot_free(uint32_t slot)
{
    volatile uint64_t *ts = (volatile uint64_t *)(void *)(g_ups.ctl + UPS_SLOTS_OFF + slot * UPS_SLOT_BYTES + 0x80u);
    if (!g_ups.busy[slot]) return 1;
    if ((uint32_t)ts[3] == 0u) return 0;
    if (g_ups.undo) {
        volatile uint32_t *n = (volatile uint32_t *)(void *)((uint8_t *)(uintptr_t)ts + (UPS_SLOT_COUNT - 0x80u));
        g_ups.undo_edges += n[0]; g_ups.undo_left += n[1];
    }
    if (!g_ups.fn) { g_shp.blocks += *(volatile uint32_t *)(void *)((uint8_t *)(uintptr_t)ts + (UPS_SLOT_COUNT - 0x80u)); g_shp.passes++; }
    if (ts[0] && ts[1] > ts[0] && ts[1] - ts[0] < 100000000ull) {
        uint32_t d = (uint32_t)(ts[1] - ts[0]);
        uint64_t cpu = sceKernelGetProcessTime();
        if (!g_ups.cal_ts) { g_ups.cal_ts = ts[0]; g_ups.cal_cpu = cpu; }
        const uint64_t mid = *(volatile uint64_t *)(void *)((uint8_t *)(uintptr_t)ts + (UPS_SLOT_MID - 0x80u));
        g_ups.ts_sum += d; g_ups.ts_n++;
        if (mid > ts[0] && mid < ts[1]) g_ups.ts_first += mid - ts[0];
        if (d > g_ups.ts_max) g_ups.ts_max = d;
        if (g_ups.ts_n >= 240u && cpu > g_ups.cal_cpu && !__atomic_load_n(&g_ups.line_ready, __ATOMIC_ACQUIRE)) {
            float per_ms = (float)(ts[0] - g_ups.cal_ts) * 1000.0f / (float)(cpu - g_ups.cal_cpu);   // the clock against the CPU's
            g_ups.line_avg = per_ms > 0.0f ? (float)g_ups.ts_sum / (float)g_ups.ts_n / per_ms : 0.0f;
            g_ups.line_max = per_ms > 0.0f ? (float)g_ups.ts_max / per_ms : 0.0f;
            g_ups.line_first = per_ms > 0.0f ? (float)g_ups.ts_first / (float)g_ups.ts_n / per_ms : 0.0f;
            g_ups.line_n = g_ups.ts_n; g_ups.ts_first = 0;
            g_ups.ts_sum = 0; g_ups.ts_n = 0; g_ups.ts_max = 0; g_ups.cal_ts = 0;
            __atomic_store_n(&g_ups.line_ready, 1u, __ATOMIC_RELEASE);
        }
    }
    g_ups.busy[slot] = 0;
    return 1;
}
typedef struct { void *d[GV_MAXE + 1]; uint32_t s[GV_MAXE + 1]; void *c[GV_MAXE + 1]; uint32_t cs[GV_MAXE + 1]; } UpsList;
// SHARED: the display controller enlarges the real frames, our picture is only what the generated ones are made of, and both are
// on the screen in turn: ours is made to look like the controller's (second path of ups4.ll). Not when the controller shows our
// own picture made smaller, and any other sharpness than 80 in the flag file gives the first path (to compare).
static int ups_as_vout(void) { return g_ups.shared && !g_ups.small && g_ups.c100 == 80u && !g_ups.old; }
// SHARED, the word "pre": the display controller softens what it enlarges, so the game's picture is sharpened at its own size
// first, where it lies (sixth path, in place; the changes go into the memory of our picture, which is free until our pass writes it). Both
// kinds of frames come from it then. Only at 1280x720 (what the weights are for) and with our picture in the netpool (FlexibleMemory
// is several times slower) or not made at all, frame generation off; not when the title reads an older picture out of these buffers: it would be sharpened again and again.
static int ups_pre_now(void)
{
    return (g_ups.file ? g_ups.pre : UPS_PRE_ROW && g_cfg.upscaler) && ups_as_vout() && (g_ups.pooled || g_ups.idle) && !g_ups.late && g_ups.fgame.width == 1280u && g_ups.fgame.height == 720u && !gv_own_read();
}
// Buffers of ours on the screen: real and generated frames both come from this pass, so it can be a better one (third path).
static int ups_own(void) { return !g_ups.shared && !g_ups.undo && (g_ups.file ? !g_ups.old : g_cfg.upscaler != 0); }
// UNSCALE: this frame's scene is 1280x720, enlarged by the game.
static int uns_soft(void) { return g_ups.undo_soft >= 0 ? g_ups.undo_soft : g_uns_auto && g_cfg.upscaler ? 89 : 0; }
static int uns_now(void)
{
    const uint32_t wh = gv_scene_wh();   // 0 = nobody has looked, or the scene is at full size: the shader's own check says it then
    return uns_soft() && !g_ups.undo_rest && (!wh || wh == (1280u << 16 | 720u)) && (g_uns_verdict != 2 || g_ups.undo_soft > 0);
}
// SHARPEN: for which mode the frame is made sharper now, 0 = not at all.
static int shp_mode(void) { return g_shp.pct >= 0 ? g_shp.pct ? rm_now() : 0 : g_cfg.upscaler ? rm_now() : 0; }
static uint32_t shp_pct(void) { return g_shp.pct > 0 ? (uint32_t)g_shp.pct : 100u; }
// The alpha of what has been sharpened: two bits of it in 2_10_10_10, else eight.
static float shp_mark(void) { return g_t_dfmt == 9u ? 1.0f / 3.0f : 254.0f / 255.0f; }
// The two passes in place (ups4.ll): t reads the picture and writes its changes to `mem`, t2 adds them. Steps of a change: levels, in
// 2_10_10_10 half levels.
static void shp_in_place(uint32_t *t, uint32_t *t2, uint64_t mem)
{
    const float unit = g_t_dfmt == 9u ? 511.5f : 255.0f;
    for (int i = 0; i < 2; i++) {
        uint32_t *k = i ? t2 : t;
        float *f = (float *)(void *)k;
        f[16] = unit; f[17] = 1.0f / unit;
        k[18] = (uint32_t)mem; k[19] = (uint32_t)(mem >> 32);
        f[i ? 29 : 22] = shp_mark();
    }
    t[28] |= 8u; t2[28] = 12u;
}
// The bytes of a picture of the game, for the flush before it is read. A tiled one covers more on a Neo (main.c, neo_tiled_scan_bytes): with
// the size of a base console the last rows of tiles were left out, and an old one could be seen there.
static uint32_t ups_bytes(const VoAttr *a, uint32_t h)
{
    if (a->tilingMode != 0) return a->pitchInPixel * h * 4u;
    return g_t_is_neo > 0 ? ((a->pitchInPixel + 255u) & ~255u) * ((h + 127u) & ~127u) * 4u : a->pitchInPixel * ((h + 63u) & ~63u) * 4u;
}
// The pass of the game's buffer idx into ours, written into the slot. `wait` = 7 dwords before the dispatch. Returns dwords.
static uint32_t ups_pass(uint32_t **q, uint32_t slot, uint32_t seq, uint32_t idx, const uint32_t wait[7])
{
    uint8_t *sb = g_ups.ctl + UPS_SLOTS_OFF + slot * UPS_SLOT_BYTES;
    const VoAttr *a = &g_ups.fgame;
    uint64_t src = (uint64_t)(uintptr_t)g_ups.fsrc[idx];
    ups_fill_table((uint32_t *)(void *)sb, src, a->width, a->height, a->pitchInPixel, (uint64_t)(uintptr_t)g_ups.fdst[idx],
                   UPS_OUT_W, UPS_OUT_H, UPS_OUT_W, tile_idx_now(), g_ups.c100, ups_as_vout());
    if (g_ups.undo) {
        int on = uns_now(), m = !on && g_uns_verdict == 2 && g_ups.undo_soft < 0 ? shp_mode() : 0;   // another scaler than the known one
        ((uint32_t *)(void *)sb)[28] = on ? 2u : 4u;
        if (m) { ((float *)(void *)sb)[22] = 2.0f; shp_weights((uint32_t *)(void *)sb, m, shp_pct()); }
        if (on) uns_numbers((float *)(void *)(sb + UPS_SLOT_KERNEL), (uint32_t)uns_soft());
        ((volatile uint64_t *)(void *)(sb + UPS_SLOT_COUNT))[0] = 0;
    }
    if (ups_own()) { ((uint32_t *)(void *)sb)[28] = 1u; ups_kernel((float *)(void *)(sb + UPS_SLOT_KERNEL), g_ups.c100); }
    const int pre = ups_pre_now();
    const UpsRun prerun[3] = { { UPS_SLOT_T2, a->width / 8u, a->height / 8u }, { UPS_SLOT_T3, a->width / 8u, a->height / 8u }, { 0u, UPS_OUT_W / 8u, UPS_OUT_H / 8u } };
    const UpsRun run[2] = { { 0u, UPS_OUT_W / 8u, UPS_OUT_H / 8u }, { UPS_SLOT_T2, UPS_SMALL_W / 8u, UPS_SMALL_H / 8u } };
    if (pre) {   // the game's picture sharpened where it lies, our memory for the changes, then our pass from there
        uint64_t mid = (uint64_t)(uintptr_t)g_ups.fdst[idx];
        uint32_t *t2 = (uint32_t *)(void *)(sb + UPS_SLOT_T2), *t3 = (uint32_t *)(void *)(sb + UPS_SLOT_T3);
        ups_fill_table(t2, src, a->width, a->height, a->pitchInPixel, src, a->width, a->height, a->pitchInPixel, tile_idx_now(), 0u, 0);
        ups_fill_table(t3, src, a->width, a->height, a->pitchInPixel, src, a->width, a->height, a->pitchInPixel, tile_idx_now(), 0u, 0);
        t2[28] = 3u;
        ((float *)(void *)t2)[29] = -0.0768f; ((float *)(void *)t2)[30] = -0.0053f; ((float *)(void *)t2)[31] = 0.0174f;
        shp_in_place(t2, t3, mid);
    }
    if (g_ups.small)
        ups_fill_table((uint32_t *)(void *)(sb + UPS_SLOT_T2), (uint64_t)(uintptr_t)g_ups.fdst[idx], UPS_OUT_W, UPS_OUT_H, UPS_OUT_W,
                       (uint64_t)(uintptr_t)g_ups.show[idx], UPS_SMALL_W, UPS_SMALL_H, g_ups.small, tile_idx_now(), 50u, 0);
    for (int i = 0; i < 4; i++) ((volatile uint64_t *)(void *)(sb + 0x80u))[i] = 0;
    *q = (uint32_t *)(void *)(sb + UPS_SLOT_DCB);
    return ups_build(*q, (uint64_t)(uintptr_t)g_ups.ctl, slot, seq, src, ups_bytes(a, a->height), wait, pre ? prerun : run, pre ? g_ups.idle ? 2u : 3u : g_ups.small ? 2u : 1u);
}
// SHARPEN: the game's buffer idx.
static uint32_t shp_pass(uint32_t **q, uint32_t slot, uint32_t seq, uint32_t idx, const uint32_t wait[7])
{
    static const UpsRun run[2] = { { 0u, UPS_OUT_W / 8u, UPS_OUT_H / 8u }, { UPS_SLOT_T2, UPS_OUT_W / 8u, UPS_OUT_H / 8u } };
    uint8_t *sb = g_ups.ctl + UPS_SLOTS_OFF + slot * UPS_SLOT_BYTES;
    uint32_t *t = (uint32_t *)(void *)sb, *t2 = (uint32_t *)(void *)(sb + UPS_SLOT_T2);
    const VoAttr *a = &g_shp.a;
    const uint64_t src = g_shp.src[idx];
    ups_fill_table(t, src, UPS_OUT_W, UPS_OUT_H, a->pitchInPixel, src, UPS_OUT_W, UPS_OUT_H, a->pitchInPixel, tile_idx_now(), 0u, 0);
    ups_fill_table(t2, src, UPS_OUT_W, UPS_OUT_H, a->pitchInPixel, src, UPS_OUT_W, UPS_OUT_H, a->pitchInPixel, tile_idx_now(), 0u, 0);
    shp_weights(t, g_shp.mode, shp_pct());
    shp_in_place(t, t2, g_shp.at);
    ((volatile uint64_t *)(void *)(sb + UPS_SLOT_COUNT))[0] = 0;
    for (int i = 0; i < 4; i++) ((volatile uint64_t *)(void *)(sb + 0x80u))[i] = 0;
    *q = (uint32_t *)(void *)(sb + UPS_SLOT_DCB);
    return ups_build(*q, (uint64_t)(uintptr_t)g_ups.ctl, slot, seq, src, ups_bytes(a, UPS_OUT_H), wait, run, 2u);
}
// The submit list with our pass between the game's rendering and its flip tail: L = the game's buffers, the last one without
// its tail, then ours (pass + tail). 0 = the list stays as it is.
static int ups_insert(UpsList *L, uint32_t *count, void **dcb, uint32_t *dcbSz, void **ccb, uint32_t *ccbSz, int32_t handle, uint32_t idx)
{
    uint32_t n = *count;
    const uint32_t *ld = (const uint32_t *)dcb[n - 1u];
    uint32_t nd = dcbSz[n - 1u] / 4u;
    uint32_t tail = ld && nd >= 16u && dcb_mem_ok((uintptr_t)ld, dcbSz[n - 1u]) ? ups_tail_dw(ld, nd) : 0u;
    if (!tail) { g_ups.no_tail++; return 0; }
    uint32_t seq = g_ups.seq + 1u ? g_ups.seq + 1u : 1u, slot = seq % UPS_SLOTS;
    if (!ups_slot_free(slot)) return 0;
    uint32_t wait[7], *q;
    if (insert_wait_flip_done(wait, 7, handle, idx) != 0) return 0;
    uint32_t m = g_ups.fn ? ups_pass(&q, slot, seq, idx, wait) : shp_pass(&q, slot, seq, idx, wait);
    memcpy(q + m, ld + (nd - tail), tail * 4u);
    for (uint32_t i = 0; i < n; i++) { L->d[i] = dcb[i]; L->s[i] = dcbSz[i]; L->c[i] = ccb ? ccb[i] : NULL; L->cs[i] = ccbSz ? ccbSz[i] : 0u; }
    uint32_t e = n;
    if (nd == tail) e = n - 1u;                    // only the tail: ours takes its place and keeps its constant buffer
    else { L->s[n - 1u] = (nd - tail) * 4u; L->c[e] = NULL; L->cs[e] = 0u; }
    L->d[e] = q; L->s[e] = (m + tail) * 4u;
    g_ups.busy[slot] = 1; g_ups.seq = seq; g_ups.shown++;
    *count = e + 1u;
    return 1;
}
// The driver refused a list: a pass of ours in it never runs and never writes its stamps. Its slot is free again; without this
// it would stay taken, and 16 flips later no pass would go out any more.
static void ups_refused(uint32_t count, void **dcb)
{
    for (uint32_t i = 0; g_ups.ctl && dcb && i < count; i++) {
        uintptr_t o = (uintptr_t)dcb[i] - (uintptr_t)(g_ups.ctl + UPS_SLOTS_OFF);
        if (o < UPS_SLOTS * UPS_SLOT_BYTES) g_ups.busy[o / UPS_SLOT_BYTES] = 0;
    }
}
// SHARED, on the flip thread before the pass. The game's buffers are on the screen, so ours only carry the picture from our
// pass to the canvas, which copies it into its history on the same ring, and our next pass waits for that: one buffer is
// enough. Without the canvas history (2.36, ring) the previous frame is read from its own buffer: back to one per index,
// and the next frame has no partner.
static void ups_place(void)
{
    uint64_t np = g_ups.shared ? __atomic_load_n(&g_ups_pool_va, __ATOMIC_ACQUIRE) : 0u;
    if (!np) return;
    int in = g_canvas_mode && g_cv_np == NP_ALL && !g_cv_lite;
    if (in == g_ups.pooled && g_buf[0] == (uint64_t)(uintptr_t)g_ups.fdst[0]) return;
    for (uint32_t i = 0; i < g_ups.fn; i++) {
        g_ups.fdst[i] = in ? (uint8_t *)(uintptr_t)np : g_ups.mem + (size_t)i * ups_buf_bytes();
        g_buf[i] = (uint64_t)(uintptr_t)g_ups.fdst[i];
    }
    if (!in) g_prev2_idx = g_prev_idx = 0xFFFFFFFFu;
    g_ups.pooled = in;
    g_ups.ts_sum = g_ups.ts_first = 0; g_ups.ts_n = 0; g_ups.ts_max = 0; g_ups.cal_ts = 0;
}
// SHARED with frame generation off: only generated frames are made of our picture, so it is not made. 1 = no pass at all, the game's
// frame goes out as it is; with "pre" the game's own picture is still sharpened. Where VideoOut shows our picture made smaller it
// is needed. Back on: ours holds an old picture, the next frame has no partner.
static int ups_idle(void)
{
    const int was = g_ups.idle;
    g_ups.idle = g_ups.shared && !g_ups.small && !g_cfg.framegen;
    if (was && !g_ups.idle) { pyr_cache_invalidate(); g_prev2_idx = g_prev_idx = 0xFFFFFFFFu; }
    return g_ups.idle && !ups_pre_now();
}
// FRONT, top of flip_inner_ex: 1 = the caller goes on with L; the index stays, it is our buffer's. 0 = not a flip of ours.
// -1 = our pass is not in this flip, so our buffer still holds the picture of its last turn, 2 to 4 frames old: the caller
// makes nothing from it, sends the frame alone, then ups_late. (Never another index instead: the game's next list waits until
// the buffer it draws has left the screen, and with two buffers that would be the one we put there again.)
static int ups_front_take(UpsList *L, int32_t handle, uint32_t *count, void **dcb, uint32_t *dcbSz, void **ccb, uint32_t *ccbSz, uint32_t idx)
{
    if (handle != g_ups.handle || idx >= g_ups.fn) return 0;
    ups_place();
    if (ups_idle()) return 0;
    if (*count && *count <= GV_MAXE - 2u && ups_insert(L, count, dcb, dcbSz, ccb, ccbSz, handle, idx)) return 1;
    g_ups.missed++;
    return -1;
}
// Our pass as a command buffer of its own, behind everything the game has sent; it waits for no flip. NULL = not sent.
static volatile uint64_t *ups_send(uint32_t idx)
{
    static const uint32_t none[7] = { PKT3(0x10, 6, 0) };
    uint32_t seq = g_ups.seq + 1u ? g_ups.seq + 1u : 1u, slot = seq % UPS_SLOTS, *q, z = 0;
    if (!ups_slot_free(slot)) return NULL;
    uint32_t m = (g_ups.fn ? ups_pass(&q, slot, seq, idx, none) : shp_pass(&q, slot, seq, idx, none)) * 4u;
    void *d = q, *c = NULL;
    vcfg_in_submit_inc();
    int32_t rc = HOOK_CONTINUE(sceGnmSubmitCommandBuffers, int32_t (*)(uint32_t, void **, uint32_t *, void **, uint32_t *), 1u, &d, &m, &c, &z);
    vcfg_in_submit_dec();
    if (rc != 0) return NULL;
    g_ups.busy[slot] = 1; g_ups.seq = seq; g_ups.shown++;
    return (volatile uint64_t *)(void *)(g_ups.ctl + UPS_SLOTS_OFF + slot * UPS_SLOT_BYTES + 0x80u);
}
// After a flip without our pass: the pass follows at once. It runs right behind the game's rendering, mostly before the screen
// takes the buffer: at worst one refresh is torn, instead of a whole frame from the past.
static void ups_late(uint32_t idx)
{
    g_ups.late = 1;
    if (idx < g_ups.fn) (void)ups_send(idx);
    g_ups.late = 0;
}
// FRONT for a game that flips with sceVideoOutSubmitFlip, i.e. after it saw its frame finished: our pass goes out as a buffer
// of its own (the buffer has left the screen: the game drew the next frame for it) and is waited for (it takes under half a
// millisecond on a free GPU), at most 40 ms, then the flip goes on. -1 = not finished: as in ups_front_take.
// A game that has the list of its next frame in the ring by then (vout_letgo.h) lost those 40 ms with every frame: for a pause nobody waits.
static VoLetgo g_vl_ups;
static int ups_vout_wait(volatile uint64_t *ts, uint64_t t0)   // t0: before it was sent. 1 = through
{
    const uint64_t t1 = sceKernelGetProcessTime();
    uint64_t now = t1;
    char how[24];
    while ((uint32_t)ts[3] == 0u && !vl_paused(&g_vl_ups) && now - t1 < 40000u) { sceKernelUsleep(100); now = sceKernelGetProcessTime(); }
    const int through = (uint32_t)ts[3] != 0u;
    if (vl_waited(&g_vl_ups, now, (uint32_t)(now - t0), through && t1 - t0 < VL_HELD_US, 1, 0u))
        lg("UPSCALE: our pass was never through before the flip (VideoOut): %s %s\n", g_ups.fn ? "nobody waits for it" : "the picture is not sharpened", vl_how(&g_vl_ups, now, how, sizeof(how)));
    return through;
}
static int ups_front_vout(int32_t handle, uint32_t idx)
{
    if (handle != g_ups.handle || idx >= g_ups.fn) return 0;
    ups_place();
    if (ups_idle()) return 0;
    const uint64_t t0 = sceKernelGetProcessTime();
    vl_over(&g_vl_ups, t0);
    volatile uint64_t *ts = ups_send(idx);
    if (ts && ups_vout_wait(ts, t0)) return 0;
    g_ups.missed++;
    return -1;
}
// The 2 MB for the changes, 0 = none now. Flip thread. Not cleared: written before it is read.
static uint64_t shp_room(uint32_t flips)
{
    uint8_t *va = __atomic_load_n(&g_shp.va, __ATOMIC_SEQ_CST);
    if (!va) va = g_shp.flex;
    if (va) return (uint64_t)(uintptr_t)va;
    if (flips < SHP_FLIPS || flips - g_shp.last < 64u || g_shp.backs == 2) return 0;
    g_shp.last = flips;
    long phys = 0;
    size_t fa = 0;
    if (!g_shp.backs && dm_avail(0x10000u) >= (size_t)SHP_BYTES + SHP_KEEP && (va = (uint8_t *)ups_direct(SHP_BYTES, &phys, 0x10000, 0)) != NULL) {
        g_shp.phys = phys;
        __atomic_store_n(&g_shp.va, va, __ATOMIC_SEQ_CST);
    } else if (((int32_t (*)(size_t *))(void *)sceKernelAvailableFlexibleMemorySize)(&fa) == 0 && fa >= (size_t)SHP_BYTES + UPS_KEEP_FLEX)
        g_shp.flex = va = (uint8_t *)alloc_flex_gpu(SHP_BYTES, 0x10000u);
    if (va) lg("SHARPEN: 2 MB of %s at flip %u, DirectMemory 0x%zx left free\n", g_shp.flex ? "FlexibleMemory" : "DirectMemory", flips, dm_avail(0x10000u));
    return (uint64_t)(uintptr_t)va;
}
static int shp_can(int32_t handle, uint32_t idx)
{
    if (!(g_shp.mode = shp_mode()) || idx >= 16u || !g_shp.src[idx] || handle != g_shp.handle || g_is_neo > 0) return 0;
    if (!g_shp.own) { g_shp.own = 1; gv_set_own((void *const *)(void *)g_shp.src, 16u); }
    if (!g_ups.ctl) g_ups.ctl = ups_control();
    return g_ups.ctl && !gv_own_read();
}
// Top of flip_inner_ex, as ups_front_take: 1 = the caller goes on with L, 0 = the frame goes out as the game made it.
static int shp_take(UpsList *L, int32_t handle, uint32_t *count, void **dcb, uint32_t *dcbSz, void **ccb, uint32_t *ccbSz, uint32_t idx)
{
    if (!shp_can(handle, idx) || !*count || *count > GV_MAXE - 2u) return 0;
    const uint32_t flips = g_flips + g_vo_submit_flips;
    int r = 0;
    __atomic_store_n(&g_shp.in, 1, __ATOMIC_SEQ_CST);
    if ((g_shp.at = shp_room(flips)) != 0) r = ups_insert(L, count, dcb, dcbSz, ccb, ccbSz, handle, idx);
    __atomic_store_n(&g_shp.in, 0, __ATOMIC_SEQ_CST);
    if (r) g_shp.done = flips;
    return r;
}
// A game that flips with sceVideoOutSubmitFlip, as ups_front_vout.
static int shp_vout(int32_t handle, uint32_t idx)
{
    if (!shp_can(handle, idx)) return 0;
    const uint32_t flips = g_flips + g_vo_submit_flips;
    const uint64_t t0 = sceKernelGetProcessTime();
    vl_over(&g_vl_ups, t0);
    if (vl_paused(&g_vl_ups)) return 0;            // the game's frame as it is
    volatile uint64_t *ts = NULL;
    __atomic_store_n(&g_shp.in, 1, __ATOMIC_SEQ_CST);
    if ((g_shp.at = shp_room(flips)) != 0) ts = ups_send(idx);
    __atomic_store_n(&g_shp.in, 0, __ATOMIC_SEQ_CST);
    if (ts) g_shp.done = flips;
    if (!ts || ups_vout_wait(ts, t0)) return 0;    // not sent: the game's frame as it is
    g_ups.missed++;
    return -1;                                     // still writing: as in ups_front_vout
}
// How much of a range the game releases lies in front of DirectMemory of ours: the rest is not the game's (debug_hooks.h, any thread).
static size_t ups_not_ours(long start, size_t len)
{
    const long at[3] = { g_shp.phys, g_ups.mem && !g_ups.shared ? g_ups.phys : 0, g_ups.flow[0] ? g_ups.low_phys : 0 };
    const size_t sz[3] = { SHP_BYTES, (size_t)g_ups.fmax * ups_buf_bytes(), (size_t)g_ups.fmax * UPS_SMALL_BYTES };
    for (int i = 0; i < 3; i++)
        if (at[i] && start < at[i] + (long)sz[i] && start + (long)len > at[i]) len = at[i] > start ? (size_t)(at[i] - start) : 0u;
    return len;
}
// The game was refused DirectMemory (debug_hooks.h), any thread: 1 = ours is back, ask again. No new pass gets it from here on;
// the ones under way have to be through. A GPU that does not get there in 100 ms: ours stays, nothing is freed under it. Not for a
// request that would not fit with it either (a block has a free piece on both sides; the added mids can go after it).
static int shp_give_back(long s, long e, size_t len)
{
    if (!g_shp.va || g_shp.phys >= e || g_shp.phys + (long)SHP_BYTES <= s || 2u * dm_avail_range(s, e, 0x4000u, NULL) + SHP_BYTES + ml_bytes() < len) return 0;
    const int was = __atomic_exchange_n(&g_shp.backs, 2, __ATOMIC_SEQ_CST);
    uint8_t *va = was == 2 ? NULL : __atomic_exchange_n(&g_shp.va, NULL, __ATOMIC_SEQ_CST);
    if (!va) { if (was != 2) g_shp.backs = was; return 0; }   // another thread is at it, or was
    for (const uint64_t t0 = sceKernelGetProcessTime();;) {
        int busy = __atomic_load_n(&g_shp.in, __ATOMIC_SEQ_CST);
        for (uint32_t s = 0; s < UPS_SLOTS; s++) busy |= g_ups.busy[s] && !((volatile uint64_t *)(void *)(g_ups.ctl + UPS_SLOTS_OFF + s * UPS_SLOT_BYTES + 0x80u))[3];
        if (!busy) break;
        if (sceKernelGetProcessTime() - t0 > 100000u) { __atomic_store_n(&g_shp.va, va, __ATOMIC_SEQ_CST); g_shp.backs = 0; return 0; }
        sceKernelUsleep(200);
    }
    const long phys = g_shp.phys;
    own_alloc_inc();
    sceKernelMunmap(va, SHP_BYTES);
    g_shp.phys = 0;                                // from here on the range is not ours
    sceKernelReleaseDirectMemory(phys, SHP_BYTES);
    own_alloc_dec();
    g_shp.backs = 1;
    STAGE("SHARPEN: the game needs memory: our 2 MB of DirectMemory are free again, FlexibleMemory from now on");
    return 1;
}
static int g_ups_auto = 0;   // render_mode.h changed the game's size at this start
static int32_t vo_register_try(int32_t handle, int32_t start, void *const *addresses, int32_t num, const VoAttr *attr)
{
    return HOOK_CONTINUE(sceVideoOutRegisterBuffers, int32_t (*)(int32_t, int32_t, void *const *, int32_t, const VoAttr *),
                         handle, start, addresses, num, attr);
}
static int ups_low(void)   // the buffers of 1280x720, once; 0 = no memory
{
    long phys = 0;
    uint8_t *m = g_ups.flow[0];
    if (!m && dm_avail(0x200000u) >= (size_t)g_ups.fmax * UPS_SMALL_BYTES + UPS_KEEP_SMALL) { m = ups_direct((size_t)g_ups.fmax * UPS_SMALL_BYTES, &phys, 0x200000, 1); g_ups.low_phys = phys; }
    for (uint32_t i = 0; m && i < g_ups.fmax; i++) g_ups.flow[i] = m + (size_t)i * UPS_SMALL_BYTES;
    return m != NULL;
}
// The registration of the game's hook ends here. SHARED: the game's set goes to VideoOut, without the rows ups_rows leaves out.
// Without us the game would be at 1080p, so a size VideoOut refuses must not reach it as an error (it closes the display and
// dies): then the set is registered as 1280x720, which VideoOut takes, inside the same memory, at the game's pitch or at 1280, and
// every pass of ours ends with our picture made smaller into it. A set too small for that: in buffers of ours (ups_low). A set that
// is not ours to stand in for: only without the rows.
static int32_t vo_register_raw(int32_t handle, int32_t start, void *const *addresses, int32_t num, const VoAttr *attr)
{
    int ours = 0;
    if (g_ups.shared && g_ups.fn && handle == g_ups.handle && addresses && start >= 0 && (uint32_t)start < g_ups.fn && addresses[0] == g_ups.fdst[start]) {
        if (num < 0 || (uint32_t)(start + num) > g_ups.fn) return -1;   // the game's and ours in one group: not possible here
        addresses = g_ups.fsrc + start; attr = &g_ups.fgame;
        ours = 1;
    }
    int32_t r = vo_register_try(handle, start, addresses, num, attr);
    // refused for its pitch, its size or its aspect
    if ((r != (int32_t)0x80290004 && r != (int32_t)0x80290005 && r != (int32_t)0x80290008) || !attr || !(g_ups.state || g_ups_auto)) return r;
    VoAttr a = *attr;
    a.height = ups_rows(a.width, a.height);
    int more = a.height != attr->height;
    if (ours) {
        more = a.width > UPS_SMALL_W && a.height > UPS_SMALL_H ? 2 : a.width < UPS_SMALL_W && ups_low() ? 1 : 0;
        g_ups.show = more == 1 ? g_ups.flow : g_ups.fsrc;
        addresses = g_ups.show + start;
        a.width = UPS_SMALL_W; a.height = UPS_SMALL_H;
    }
    for (; more; more--) {
        if (ours && more == 1) a.pitchInPixel = UPS_SMALL_W;
        int32_t q = vo_register_try(handle, start, addresses, num, &a);
        STAGE("UPSCALE: VideoOut refused the game's %ux%u pitch %u (0x%08x); as %ux%u pitch %u = 0x%08x", attr->width, attr->height,
              attr->pitchInPixel, (unsigned)r, a.width, a.height, a.pitchInPixel, (unsigned)q);
        if (q < 0) continue;
        if (ours) g_ups.small = a.pitchInPixel;
        return q;
    }
    return r;
}
// The flag's text; NULL = no file.
static int ups_pool_flag(void)
{
    char t[4] = { 0 };
    int fd = sceKernelOpen(LOG_DIR "/ups_pool", 0, 0);
    if (fd < 0) return 1;
    (void)sceKernelRead(fd, t, 3u);
    sceKernelClose(fd);
    return t[0] != '0';
}
static const char *ups_flag(char *t, size_t cap)
{
    int fd = sceKernelOpen(LOG_DIR "/upscale", 0, 0);
    if (fd < 0) return g_ups_auto ? "" : NULL;
    long n = (long)sceKernelRead(fd, t, cap - 1u);
    sceKernelClose(fd);
    t[n > 0 ? n : 0] = 0;
    return t;
}
static int uns_flag(void)
{
    char t[16];
    int fd = sceKernelOpen(LOG_DIR "/unscale", 0, 0);
    if (fd < 0) return -1;
    long n = (long)sceKernelRead(fd, t, sizeof(t) - 1u);
    sceKernelClose(fd);
    t[n > 0 ? n : 0] = 0;
    return uns_parse(t);
}
// SHARPEN. The game registers buffers: which of them are ours to work on. A new primary set (start 0) replaces all.
static void shp_note(int32_t handle, int32_t start, void *const *ad, int32_t num, const VoAttr *a)
{
    if (!start) memset(g_shp.src, 0, sizeof(g_shp.src));
    if (!a || !ad || start < 0 || num < 0 || start + num > 16) return;
    const int ok = a->width == UPS_OUT_W && a->height == UPS_OUT_H && a->pitchInPixel >= UPS_OUT_W && a->pitchInPixel <= 4096u &&
                   ((a->format >> 24) == 0x80u || a->format == 0x88000000u) &&
                   (!start || (a->pitchInPixel == g_shp.a.pitchInPixel && a->tilingMode == g_shp.a.tilingMode && a->format == g_shp.a.format));
    if (!start) { g_shp.handle = handle; g_shp.a = *a; }
    for (int32_t i = 0; i < num; i++) g_shp.src[start + i] = ok ? (uint64_t)(uintptr_t)ad[i] : 0u;
    if (!start && ok) {
        g_shp.own = 0;
    }
}
// FRONT, first thing in the RegisterBuffers hook: the game's low-resolution set 0..num-1 is registered as ours. The caller
// goes on with the replaced addresses and attributes, so the rest of the plugin records a 1080p scan-out.
static void ups_front_register(int32_t handle, int32_t start, void *const **addresses, int32_t num, const VoAttr **attr)
{
    const VoAttr *a = *attr;
    static VoAttr at;
    shp_note(handle, start, *addresses, num, a);
    if (start != 0 || !a || !*addresses) return;
    g_ups.own_w = a->width; g_ups.own_h = a->height;
    if (g_ups.state == 1) g_ups.fn = 0;            // a new primary set: ours only if it is taken below
    if (g_ups.state < 0) return;
    g_ups.no = g_shp.src[0] ? 0 : g_is_neo > 0 && a->width > UPS_OUT_W ? OPT_US_PRO : OPT_US_NONE;   // 1920x1080: SHARPEN is left
    const int undo = a->width == UPS_OUT_W && a->height == UPS_OUT_H && a->pitchInPixel <= 4096u;   // UNSCALE
    if ((!undo && !ups_size_ok(a->width, a->height, a->pitchInPixel)) || num < 2 || (uint32_t)num > UPS_FRONT_MAX) return;
    if ((a->format >> 24) != 0x80u && a->format != 0x88000000u) return;
    g_ups.no = 0;
    if (g_ups.state == 1 && undo != g_ups.undo) return;
    if (undo && g_ups.state == 0) {
        const int soft = uns_flag();
        if (soft < 0 && !g_uns_auto) return;
        (void)tile_idx_now();
        size_t need = (size_t)num * ups_buf_bytes(), av = dm_avail(0x200000u);
        long phys = 0;
        uint8_t *ctl = NULL, *m = g_is_neo > 0 || av < need + UPS_KEEP_FREE ? NULL : (uint8_t *)ups_memory((uint32_t)num, &phys, &ctl);
        if (!m) {   // state stays 0: nothing here is short for the render mode (render_mode.h)
            if (g_is_neo > 0) g_ups.no = OPT_US_PRO;   // else SHARPEN, which needs less
            STAGE("UNSCALE: off for this start (console neo=%d, 0x%zx needed; DirectMemory 0x%zx free, 0x%x stay the game's)", g_is_neo, need, av, UPS_KEEP_FREE);
            return;
        }
        g_ups.half = 1; g_ups.mem = m; g_ups.phys = phys; g_ups.ctl = ctl; g_ups.fmax = (uint32_t)num;
        g_ups.undo = 1; g_ups.undo_soft = soft;
        __atomic_store_n(&g_ups.state, 1, __ATOMIC_RELEASE);
    }
    if (g_ups.state == 0) {
        char t[48];
        const char *s = ups_flag(t, sizeof(t));
        UpsCfg c = ups_parse(s);
        if (!c.on) return;
        (void)tile_idx_now();                      // learns the console kind on first use
        size_t need = (size_t)num * ups_buf_bytes(), av = dm_avail(0x200000u);
        long phys = 0;
        uint8_t *ctl = NULL;
        // a Pro: only for a size the menu's row has chosen. Above 1080p VideoOut enlarges the game's own set there; ours is for the net
        void *m = (g_is_neo > 0 && !g_ups_auto) || av < need + UPS_KEEP_FREE ? NULL : ups_memory((uint32_t)num, &phys, &ctl);
        size_t fa = 0;
        if (!m && g_is_neo <= 0 && g_safe) {
            if (((int32_t (*)(size_t *))(void *)sceKernelAvailableFlexibleMemorySize)(&fa) == 0 && fa >= need + UPS_KEEP_FLEX) ctl = ups_control();
            if (ctl) m = alloc_flex_gpu(need, 0x10000u);
            if (m) { memset(m, 0, need); g_ups.shared = 1; g_og2 = 0; g_ups_pool_want = ups_pool_flag(); }   // g_og2: no one group, VideoOut does not know ours
        }
        if (!m) {
            STAGE("UPSCALE front: off for this start (console neo=%d, 0x%zx needed; DirectMemory 0x%zx free, 0x%x stay the game's; Flexible 0x%zx "
                  "free, 0x%x stay)", g_is_neo, need, av, UPS_KEEP_FREE, fa, UPS_KEEP_FLEX);
            g_ups.state = -1; g_ups.no = OPT_US_NOMEM;
            return;
        }
        g_ups.half = !g_ups.shared || av >= (size_t)num * UPS_SMALL_BYTES + UPS_KEEP_SMALL;
        g_ups.mem = (uint8_t *)m; g_ups.phys = phys; g_ups.ctl = ctl; g_ups.fmax = (uint32_t)num; g_ups.c100 = c.c100; g_ups.old = ups_word(s, "old"); g_ups.pre = ups_word(s, "pre"); g_ups.file = s == t;
        __atomic_store_n(&g_ups.state, 1, __ATOMIC_RELEASE);
    }
    if ((uint32_t)num > g_ups.fmax) return;
    g_ups.pooled = 0;                              // the next flip decides again (ups_place)
    for (int32_t i = 0; i < num; i++) { g_ups.fsrc[i] = (*addresses)[i]; g_ups.fdst[i] = g_ups.mem + (size_t)i * ups_buf_bytes(); }
    g_ups.fgame = *a;
    g_ups.fgame.height = ups_rows(a->width, a->height);
    g_ups.small = 0u;
    at = *a;
    at.width = UPS_OUT_W; at.height = UPS_OUT_H; at.pitchInPixel = UPS_OUT_W;
    g_ups.handle = handle;
    g_ups.fn = (uint32_t)num;
    if (g_ups.shared) gv_set_own(g_ups.fsrc, (uint32_t)num);
    STAGE("UPSCALE front: the game's %d buffers %ux%u pitch %u are %s ours of %ux%u (%p, 0x%zx DirectMemory left free), c %u/100", num,
          a->width, a->height, a->pitchInPixel, g_ups.shared ? "SHARED with" : "registered as", UPS_OUT_W, UPS_OUT_H, (void *)g_ups.mem, dm_avail(0x200000u), g_ups.c100);
    if (g_ups.fgame.height != a->height)
        STAGE("UPSCALE front: %u rows of the game's %u are shown (16:9)", g_ups.fgame.height, a->height);
    *addresses = g_ups.fdst;
    *attr = &at;
}
#ifdef OSD_GAME_LINE
// For the counter: our filter while Upscaling is at work. Sharp only when its pass has run in the last two seconds or so
static int ups_by(void)
{
    const uint32_t flips = g_flips + g_vo_submit_flips;
    return g_cfg.upscaler && !(g_ups.fn && g_ups.shared && !ups_pre_now()) && (g_ups.fn ? !g_ups.undo || (g_uns_verdict == 2 && g_ups.undo_soft < 0) : g_shp.done && flips - g_shp.done < 120u) ? OGL_SHARP : OGL_SOFT;
}
#endif
#ifdef OPT_ROW_UPSCALER   // a host harness without opt_status.h has no menu
// The state of the menu row "Upscaler". Of "Render scale": the mode in the menu, the one of this start, its state.
static int ups_row(int want, int boot, int rm)
{
    const uint32_t flips = g_flips + g_vo_submit_flips;
    if (!g_ups.fn) {
        if (g_ups.no) return g_ups.no;
        if (rm == OPT_RM_FILE || g_shp.pct >= 0) return OPT_US_FILE;
        if (!rm_now()) {
            if (rm == OPT_RM_NONE || rm == OPT_RM_CRASHED || rm == OPT_RM_NOSIZE || rm == OPT_RM_HIDDEN || rm == OPT_RM_BACK) return OPT_US_NOSCALE;
            return !want ? OPT_US_SCALE : want != boot && rm != OPT_RM_SOON && rm != OPT_RM_LOOK && rm != OPT_RM_PICK ? OPT_US_RESTART : OPT_US_WAIT;
        }
        if (g_is_neo > 0) return OPT_US_PRO;
        if (gv_own_read()) return OPT_US_NONE;
        if (!g_cfg.upscaler || (g_shp.done && flips - g_shp.done < 120u)) return OPT_US_ON;
        if (flips < SHP_FLIPS + 1200u) return OPT_US_CHECK;
        return g_shp.va || g_shp.flex ? OPT_US_CHECK : OPT_US_NOMEM;
    }
    if (g_ups.undo)
        return g_ups.undo_soft >= 0 || (g_uns_verdict == 2 && g_shp.pct >= 0) ? OPT_US_FILE : g_uns_verdict == 2 ? rm_now() ? OPT_US_ON : want ? OPT_US_WAIT : OPT_US_SCALE : g_ups.undo_said == 2 ? OPT_US_REST : g_ups.undo_said ? OPT_US_ON : OPT_US_CHECK;
    if (g_ups.file) return OPT_US_FILE;
    if (!g_ups.shared) return OPT_US_ON;
    if (!UPS_PRE_ROW) return OPT_US_LATER;
    if (g_ups.fgame.width != 1280u || g_ups.fgame.height != 720u) return OPT_US_SIZE;
    if (gv_own_read()) return OPT_US_NONE;
    if (g_ups.pooled || g_ups.idle) return OPT_US_ON;
    return !g_cfg.framegen || flips < 1200u || (g_ups_pool_va && g_canvas_mode && !g_cv_lite) ? OPT_US_CHECK : OPT_US_NONE;   // the pool comes with the canvas
}
#endif
// io thread, every 2 s: the switch of UNSCALE, and whether most of what it sees comes from the game's scaler at all.
static void uns_io(void)
{
    static uint32_t edges, left, other, foreign;
    static int was = -1;
    if (!g_ups.undo) return;
    g_ups.undo_soft = uns_flag();
    const int soft = uns_soft();
    if (soft != was) {
        was = soft; g_ups.undo_rest = 0; g_ups.undo_said = 0;
        lg("UNSCALE: %s, softness %d/100 (%s)\n", soft ? "on" : "off", soft, g_ups.undo_soft >= 0 ? "flag file" : "menu row");
    }
    // for the record of the render mode: two minutes of a scene, but none of 1280x720 or never the known scaler
    const uint32_t wh = gv_scene_wh();
    if (!g_uns_verdict && wh && wh != (1280u << 16 | 720u) && ++other >= 60u) g_uns_verdict = 2;
    uint32_t e = g_ups.undo_edges, l = g_ups.undo_left, de = e - edges, dl = l - left;
    edges = e; left = l;
    if (g_ups.undo_rest) { g_ups.undo_rest--; return; }
    int r = uns_foreign(de, dl);
    if (r > 0) g_ups.undo_rest = 5;
    if (!r) g_uns_verdict = 1;
    if (r > 0 && !g_uns_verdict && ++foreign >= 10u) g_uns_verdict = 2;
    if (r >= 0 && g_ups.undo_said != r + 1)
        lg("UNSCALE: %u%% of the pixels with an edge are left as the game made them: %s\n", dl / (de / 100u), r ? "resting, a new look every 12 s" : "at work");
    if (r >= 0) g_ups.undo_said = r + 1;
}
static void shp_flag(char *t)   // LOG_DIR/sharpen
{
    int fd = sceKernelOpen(LOG_DIR "/sharpen", 0, 0), v = -1;
    long n = fd < 0 ? 0 : (long)sceKernelRead(fd, t, 7u);
    if (fd >= 0) sceKernelClose(fd);
    for (long i = 0; i < n && t[i] >= '0' && t[i] <= '9'; i++) v = (v < 0 ? 0 : v * 10) + (t[i] - '0');
    if (v > 200) v = 200;
    if (v != g_shp.pct) { g_shp.pct = v; lg("SHARPEN: flag %d\n", v); }
}
// io thread, every 2 s: the switch; and the line with the GPU time of the last 240 passes
static void ups_io(uint64_t now)
{
    static uint64_t next;
    static UpsCfg last = { -1, 0 };
    if (__atomic_load_n(&g_ups.line_ready, __ATOMIC_ACQUIRE)) {
        lg("UPSCALE front: GPU %.3f ms avg (%.3f first) %.3f max per pass (%u passes, %ux%u -> 1080p, c %u/100%s) | upscaled %u, without a flip tail %u, flips without our pass %u | our picture in %s\n",
           (double)g_ups.line_avg, (double)g_ups.line_first, (double)g_ups.line_max, g_ups.line_n, g_ups.fn ? g_ups.fgame.width : UPS_OUT_W, g_ups.fn ? g_ups.fgame.height : UPS_OUT_H,
           g_ups.c100, !g_ups.fn ? ", sharpened in place" : ups_pre_now() ? ", sharpened first, then as the display controller" : ups_as_vout() ? ", as the display controller" : ups_own() ? ", 20 texels" : !g_ups.undo ? "" : uns_now() ? ", the game's scaler undone" : g_uns_verdict == 2 && g_ups.undo_soft < 0 && shp_mode() ? ", sharpened" : ", the frame as it is", g_ups.shown, g_ups.no_tail, g_ups.missed, !g_ups.fn ? "the game's buffer" : !g_ups.shared ? "DirectMemory" : g_ups.pooled ? "the netpool" : "FlexibleMemory");
        if (!g_ups.fn && g_shp.passes) lg("SHARPEN: something changed in %u%% of the blocks\n", (uint32_t)((uint64_t)g_shp.blocks * 100u / ((uint64_t)g_shp.passes * 2040u)));
        g_shp.blocks = g_shp.passes = 0;
        __atomic_store_n(&g_ups.line_ready, 0u, __ATOMIC_RELEASE);
    }
    if (now < next) return;
    next = now + 2000000ull;
    uns_io();
    char t[48];
    shp_flag(t);
    const char *s = ups_flag(t, sizeof(t));
    UpsCfg c = ups_parse(s);
    int old = c.on && ups_word(s, "old"), pre = c.on && ups_word(s, "pre");
    static int said;
    g_ups.file = s == t;
    if (((pre && g_ups.shared) || (!g_ups.fn && g_shp.own)) && gv_own_read() && !said) {
        said = 1;
        lg("UPSCALE: the title reads its last picture again: it is not sharpened (pre, SHARPEN)\n");
    }
    if (c.on == last.on && c.c100 == last.c100 && old == g_ups.old && pre == g_ups.pre) return;
    if (c.on || last.on > 0) lg("UPSCALE: flag %s: c %u/100%s%s\n", c.on ? "on" : "off", c.c100, old ? ", old" : "", pre ? ", pre" : "");
    last = c;
    g_ups.c100 = c.c100; g_ups.old = old; g_ups.pre = pre;
}
#endif
