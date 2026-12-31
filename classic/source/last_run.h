// last_run.h: what the last start of a game did, in one small text per title: LOG_DIR/last-<TITLE>.txt, "key=value" lines, for the CHECK-UP
// tab of the app (launcher/src/checkup.h reads it). It is not a log: every write takes the place of the one before, and nothing here is
// sent to the server; the player's own report carries the file as it carries every other one.
//
// The numbers are the ones the counter, the menu and the log already show, looked at once a second by the io thread. A second counts as
// play when the game shows frames and the plugin does not know better: not its loading screen, not our menu, not a still picture, not with
// our memory given back. The rates are those of the last LR_SECS seconds of play; play_s and all_pct are of the whole start. No line at all
// for what nobody has measured. A setting changed in the game starts the minute anew: the numbers are those of the settings in the file.
//
// Only the io thread and plugin_unload write, with the kernel's own calls (as vcfg_session.h, whose macros these are): never a thread of the
// game, no stdio, nothing in plugin_load.
#pragma once
#include <stdint.h>
#include <stdio.h>
#include <string.h>

/* last run core (pure and VS_* files only: tools/tests/test_last_run.py compiles it on the PC) */
#define LR_SECS 60u             // the last minute
#define LR_FIRST_S 20u          // the first write: a start that is closed within a minute has its say too
#define LR_BOOT_US 60000000ull  // ... and one that shows no play at all says so after this time
#define LR_QUIET_US 3000000ull  // no frame of the game for so long: it is in the background, or about to end
#define LR_MAX 1024

typedef struct { uint32_t us, frames, made, shown_x10, gpu_us, lat_us, lat_n, room_us, room_n, fill; } LrSec;   // one second of play. fill: only the gaps between the game's frames were filled (free60.h)
typedef struct {
    LrSec s[LR_SECS];
    uint32_t n;                 // seconds of play so far; s[] keeps the last LR_SECS of them
    uint32_t from, sig;         // the first of them with the settings of now; those settings
    uint64_t frames, made;      // of all of them
    uint32_t written;           // n at the last write
    int any;                    // written at all
    uint64_t quiet;             // since when no frame has come, 0 = they come
} LrRing;

static inline uint32_t lr_held(const LrRing *r) { const uint32_t n = r->n - r->from; return n < LR_SECS ? n : LR_SECS; }   // the last of them: s[(n - 1 - i) % LR_SECS]
static inline const LrSec *lr_at(const LrRing *r, uint32_t i) { return &r->s[(r->n - 1u - i) % LR_SECS]; }
static inline void lr_settings(LrRing *r, uint32_t sig) { if (sig != r->sig) { r->sig = sig; r->from = r->n; } }
static inline void lr_add(LrRing *r, const LrSec *s)
{
    r->s[r->n % LR_SECS] = *s;
    r->n++;
    r->frames += s->frames;
    r->made += s->made < s->frames ? s->made : s->frames;
}
// A second of play? frames in us; canvas = frames our passes have finished, still = of them those that showed a still picture or a load
static inline int lr_plays(uint32_t us, uint32_t frames, uint32_t canvas, uint32_t still, int away)
{
    return !away && us && (uint64_t)frames * 1000000ull >= 8ull * us && !(canvas && still * 2u > canvas);
}
// Time to write? now, up: process time and time since the start; moved: frames came since the last look
static inline int lr_due(LrRing *r, uint64_t now, uint64_t up, int moved)
{
    if (moved) r->quiet = 0; else if (!r->quiet) r->quiet = now ? now : 1u;
    if (r->written < LR_FIRST_S && r->n >= LR_FIRST_S) return 1;
    if (!r->any) return up >= LR_BOOT_US;
    if (r->n >= r->written + LR_SECS) return 1;
    return r->quiet && now - r->quiet >= LR_QUIET_US && r->n > r->written;
}
static inline void lr_wrote(LrRing *r) { r->any = 1; r->written = r->n; }

// The rate of the middle fifth of the seconds (sorted), x10: a second of a menu at 60 or of a hitch does not move it. 0 = no play yet
static inline uint32_t lr_mid(const LrRing *r, int shown)
{
    uint32_t v[LR_SECS];
    const uint32_t n = lr_held(r);
    for (uint32_t i = 0; i < n; i++) {
        const LrSec *s = lr_at(r, i);
        uint32_t x = shown ? s->shown_x10 : (uint32_t)((uint64_t)s->frames * 10000000ull / (s->us ? s->us : 1u)), j = i;
        while (j && v[j - 1u] > x) { v[j] = v[j - 1u]; j--; }
        v[j] = x;
    }
    if (!n) return 0;
    const uint32_t a = n * 2u / 5u, b = n - a;   // a minute of a menu at 60 and a scene at 30 is one of the two, not 45
    uint64_t sum = 0;
    for (uint32_t i = a; i < b; i++) sum += v[i];
    return (uint32_t)((sum + (b - a) / 2u) / (b - a));
}
static inline int lr_pct(uint64_t made, uint64_t frames) { return frames ? (int)((made * 100ull + frames / 2ull) / frames) : -1; }

typedef struct {
    const char *version, *engine, *why, *mode, *ran, *rung, *vectors, *ups_got, *unlock_got;   // "" or 0: no line
    uint32_t boot;
    int hz, mult, tier, hdr, w, h, lock, ups, unlock, next, mem_mb, pro;   // -1: no line
    const char *picture;   // where our picture lies when it is in memory of the title; "" or 0: no line
} LrNow;

static inline const char *lr_ups_name(int m) { return m == 1 ? "quality" : m == 2 ? "balanced" : m == 3 ? "performance" : m == 4 ? "ultra" : "off"; }
// At 60 Hz a game may keep its own rate, and a generated frame fills each gap (free60.h): then few of them are no lack.
static inline int lr_fill(const LrRing *r)
{
    uint32_t n = 0;
    for (uint32_t i = 0; i < lr_held(r); i++) n += lr_at(r, i)->fill != 0u;
    return n && n * 2u >= lr_held(r);
}
// Does the start make frames? One in ten is enough to say so: how many of them is a line of its own.
static inline int lr_fg(const LrRing *r)
{
    if (lr_fill(r)) return 1;
    uint64_t f = 0, m = 0;
    for (uint32_t i = 0; i < lr_held(r); i++) { f += lr_at(r, i)->frames; m += lr_at(r, i)->made; }
    return f && m * 10ull >= f;
}
// The text. Returns its length, 0 when it does not fit (never written then).
static inline int lr_format(char *b, size_t cap, const LrRing *r, const LrNow *x, int clean)
{
    size_t n = 0;
    int bad = 0;
#define LR_PUT(...) do { int k_ = bad ? -1 : snprintf(b + n, cap - n, __VA_ARGS__); if (k_ < 0 || (size_t)k_ >= cap - n) bad = 1; else n += (size_t)k_; } while (0)
#define LR_X10(key, v) LR_PUT(key "=%u.%u\n", (unsigned)(v) / 10u, (unsigned)(v) % 10u)
    uint64_t f = 0, m = 0, g = 0, gn = 0, l = 0, ln = 0, w = 0, wn = 0;
    for (uint32_t i = 0; i < lr_held(r); i++) {
        const LrSec *s = lr_at(r, i);
        f += s->frames; m += s->made < s->frames ? s->made : s->frames;
        if (s->gpu_us) { g += s->gpu_us; gn++; }
        l += s->lat_us; ln += s->lat_n; w += s->room_us; wn += s->room_n;
    }
    const int fg = lr_fg(r);
    LR_PUT("version=%s\nboot=%08x\nengine=%s\nfg=%d\n", x->version ? x->version : "?", (unsigned)x->boot, x->engine, fg);
    if (!fg && x->why && x->why[0]) LR_PUT("why=%s\n", x->why);
    if (!fg && x->next > 0) LR_PUT("next=1\n");
    LR_PUT("mode=%s\n", x->mode);
    if (fg && x->ran && x->ran[0]) LR_PUT("ran=%s\n", x->ran);
    if (x->hz > 0) LR_PUT("hz=%d\n", x->hz);
    if (fg && x->mult > 0) LR_PUT("mult=%d\n", x->mult);
    if (lr_fill(r)) LR_PUT("fill=1\n");
    if (lr_held(r)) { LR_X10("own_fps", lr_mid(r, 0)); LR_X10("shown_fps", lr_mid(r, 1)); }
    if (f) LR_PUT("real_pct=%d\nall_pct=%d\n", lr_pct(m, f), lr_pct(r->made, r->frames));
    if (fg && gn) LR_X10("gpu_ms", (g / gn + 50u) / 100u);
    if (fg && wn) LR_X10("room_ms", (w / wn + 50u) / 100u);
    if (fg && x->tier >= 0) LR_PUT("tier=%d\n", x->tier);
    if (fg && x->rung && x->rung[0]) LR_PUT("rung=%s\n", x->rung);
    if (fg && x->vectors && x->vectors[0]) LR_PUT("vectors=%s\n", x->vectors);
    if (ln) LR_X10("lat_ms", (l / ln + 50u) / 100u);
    if (x->w > 0 && x->h > 0) LR_PUT("size=%dx%d\nhdr=%d\n", x->w, x->h, x->hdr > 0);
    LR_PUT("lock=%d\nupscaling=%s/%s\nunlock=%d/%s\n", x->lock, lr_ups_name(x->ups), x->ups_got ? x->ups_got : "", x->unlock > 0, x->unlock_got ? x->unlock_got : "");
    if (x->mem_mb >= 0) LR_PUT("mem_free_mb=%d\n", x->mem_mb);
    if (x->pro > 0) LR_PUT("pro=1\n");
    if (x->picture && x->picture[0]) LR_PUT("picture=%s\n", x->picture);
    LR_PUT("last_s=%u\nplay_s=%u\nend=%s\n", (unsigned)lr_held(r), (unsigned)r->n, clean ? "clean" : "unknown");
#undef LR_X10
#undef LR_PUT
    return bad ? 0 : (int)n;
}

// Why no frames are generated, one word for each thing a player can do about it. why = opt_status.h opt_fg's reason, which is the
// plugin's inert text where there is one. "" = it says none
static inline const char *lr_why_word(const char *why)
{
    static const char *const k[][2] = {
        { "flip count", "counts" }, { "60 fps", "native60" }, { "60fps", "native60" }, { "not needed", "native60" }, { "conflict", "two_vcfg" }, { "crashed", "crashed" }, { "failed twice", "crashed" },
        { "strike", "paused" }, { "given up", "paused" }, { "safe mode", "paused" }, { "pro_try", "paused" }, { "restart the game to use", "restart" }, { "stopped", "stopped" },
        { "hdr/fmt", "format" }, { "88740000", "hdr" }, { "hdr", "hdr" }, { "lowmem", "memory" }, { "play mem", "memory" }, { "work mem", "memory" },
        { "gpu mem", "memory" }, { "display mem", "memory" }, { "budget", "memory" }, { "pool", "memory" }, { "no mbuf", "memory" }, { "crisis", "memory" }, { "low memory", "memory" },
        { "own fps under", "slow" }, { "alone shows more", "alone" }, { "does better alone", "better" }, { "gpu busy", "gpu" }, { "gpu is full", "gpu" }, { "no gpu time", "gpu" }, { "too late", "late" }, { "stalled", "stall" },
        { "fmt", "format" }, { "format", "format" }, { "canvas res", "size" }, { "pro res", "size" }, { "res ", "size" }, { "starts in", "starting" }, { "starting", "starting" }, { "looking at", "starting" }, { "no gnm flip", "no_frames" }, { "no flip", "no_frames" },
        { "allocating", "restart" }, { "hibernating", "restart" }, { "no gnm", "unable" }, { "indices", "unable" }, { "buffers", "unable" }, { "surface", "unable" }, { "register", "unable" } };
    char low[64];
    size_t n = 0;
    for (; why && why[n] && n + 1u < sizeof(low); n++) low[n] = why[n] >= 'A' && why[n] <= 'Z' ? (char)(why[n] + 32) : why[n];
    low[n] = 0;
    if (!strncmp(low, "waiting", 7)) return "";   // for the buffers: no refusal (opt_fg_plain)
    for (unsigned i = 0; n && i < sizeof(k) / sizeof(k[0]); i++) if (strstr(low, k[i][0])) return k[i][1];
    return "";
}

// dir/last-<title>.txt through a temporary name. 0 = done
static inline int lr_file(const char *dir, const char *title, const char *txt, size_t len)
{
    char fin[96], tmp[104];
    if (!vs_is_cusa(title) || !len) return -1;
    if (snprintf(fin, sizeof(fin), "%s/last-%s.txt", dir, title) >= (int)sizeof(fin)) return -1;
    snprintf(tmp, sizeof(tmp), "%s.tmp", fin);
    int fd = VS_OPEN(tmp, VS_O_WCT, 0666);
    if (fd < 0) return -2;
    const long w = (long)VS_WRITE(fd, txt, len);
    if (w == (long)len) VS_FSYNC(fd);
    VS_CLOSE(fd);
    if (w != (long)len || VS_RENAME(tmp, fin) != 0) { VS_UNLINK(tmp); return -3; }
    return 0;
}
/* end last run core */

#ifndef LR_CORE_ONLY
static LrRing g_lr;                      // io thread; plugin_unload once that thread has let go (g_lr_state)
static volatile uint32_t g_lr_state;     // 0 free, 1 the io thread is in it, 2 the program ends: only plugin_unload from here on

static const char *lr_why(const OptState *s)
{
    if (!s->framegen) return s->detected_60fps && s->out_hz < 100 ? "native60" : "off";
    if (s->stopped == 2 || s->crisis_native) return "memory";
    const OptStat o = opt_fg(s);
    const char *w = o.st == OPT_ACTIVE ? "" : lr_why_word(o.why);   // "720p frames, low memory" is no refusal
    if (w[0]) return w;
    switch (g_mon_on ? g_lr_gate : __atomic_load_n(&g_fgs_why, __ATOMIC_RELAXED)) {
    case FGW_HIBERNATION: return "loading";
    case FGW_GAME_60FPS: case FGW_FG60_HOLD: return "native60";
    case FGW_GOV_BUSY: return "gpu";
    case FGW_VOUT_LATE: return "late";
    case FGW_FORMAT: return "format";
    case FGW_RESOLUTION: return "size";
    case FGW_CANVAS_FAULT: case FGW_CANVAS_STOP: return "stopped";
    case FGW_NATIVE_PATH: return "path";
    case FGW_NONE: case FGW_NOT_SHOWN: case FGW_UNSEEN: return !s->fg_path ? "other" : lr_held(&g_lr) ? "gpu" : "noplay";   // generated, and next to all of it copies of the game's frame; no second of play: only a title screen so far
    default: return "other";
    }
}
static const char *lr_rm_got(int rm)
{
    switch (rm) {
    case OPT_RM_ON: case OPT_RM_LIVE: case OPT_RM_NOHALF: return "on";
    case OPT_RM_NOMEM: return "soft";
    case OPT_RM_TRY: case OPT_RM_WAIT: case OPT_RM_STEP: case OPT_RM_NEXT: case OPT_RM_UNSEEN: return "testing";
    case OPT_RM_NONE: case OPT_RM_BACK: return "no";
    case OPT_RM_NOSIZE: return "size";
    case OPT_RM_CRASHED: return "crashed";
    default: return "off";
    }
}
static const char *lr_uc_got(int uc)
{
    switch (uc) {
    case OPT_UC_ON: return "on";
    case OPT_UC_ON_FULL: case OPT_UC_FULL: return "full";
    case OPT_UC_REF: case OPT_UC_SEEK: case OPT_UC_TRY: case OPT_UC_NEXT: case OPT_UC_WAIT: return "testing";
    case OPT_UC_HELD: case OPT_UC_LOCK: case OPT_UC_HZ: return "held";
    case OPT_UC_FREE: return "free";
    case OPT_UC_NONE: case OPT_UC_STAY: return "no";
    default: return "off";
    }
}
static int lr_write(int clean)
{
    static char b[LR_MAX];
    fg_config_t c = g_cfg;
    OptState s;
    opt_state_now(&c, &s);
    LrNow x;
    memset(&x, 0, sizeof(x));
    x.version = VCFG_TRACE_VERSION;
    x.boot = vcfg_boot_nonce();
    x.engine = g_canvas_mode ? "canvas" : g_mbuf_state == 1 ? "classic" : "off";
    x.why = lr_why(&s);
    // noted for the next start: it tries another way. Refused for memory: only where that is not the second start in a row (mem_next)
    x.next = s.fg_next == 1 || (g_mem_next >= 0 ? g_mem_next : g_ss_refused == 1 || !strcmp(g_ladder_tag_last, "classic_memo"));
    x.mode = s.fg_ver == 2 ? "performance" : "quality";
    x.ran = s.active_ver == 2 ? "performance" : "quality";
    x.hz = s.out_hz; x.mult = s.eff_mult;
    x.tier = g_canvas_mode ? s.gov_tier : -1;
    x.rung = !g_canvas_mode ? "" : g_cv_720 ? "720" : g_cv_lite ? "lite" : "1080";
    x.vectors = !g_canvas_mode ? "" : s.cv_gv_state == 3 ? "game" : s.cv_gv_state == 4 ? "camera" : s.cv_gv_state ? "searching" : "own";
    x.pro = g_is_neo > 0;
    x.picture = picture_place();
    x.w = (int)g_bw; x.h = (int)g_bh; x.hdr = g_attr.format == 0x88740000u;
    x.lock = s.fps_lock;
    x.ups = s.render_mode; x.ups_got = s.render_mode ? lr_rm_got(s.rm) : "off";
    x.unlock = s.uncap_auto; x.unlock_got = s.uncap_auto ? lr_uc_got(s.uc) : "off";
    x.mem_mb = (int)(dm_avail(0x4000) >> 20);
    const int n = lr_format(b, sizeof(b), &g_lr, &x, clean);
    const int rc = lr_file(LOG_DIR, g_title_id, b, (size_t)n);
    lr_wrote(&g_lr);   // also after a failure: the next one is due in a minute, not in a second
    return rc;
}
// io thread, once a second
static void lr_io_tick(uint64_t now)
{
    static uint64_t last, lat_us, lat_n, room_us, room_n, frames, hits;
    static uint32_t canvas, still, copies;
    static int said;
    if (last && now - last < 1000000ull) return;
    uint32_t st = 0;
    if (!__atomic_compare_exchange_n(&g_lr_state, &st, 1u, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) return;
    const uint64_t f = g_vs.frames_native, h = g_vs.fg_hits, lu = g_lr_lat_us, ln = g_lr_lat_n, ru = g_lr_room_us, rn = g_lr_room_n;
    const uint32_t cn = cv_lr_done, cs = cv_lr_still, cc = cv_lr_copies;
    const uint32_t dc = cc - copies, dh = (uint32_t)(h - hits);
    LrSec s;
    memset(&s, 0, sizeof(s));
    s.us = last ? (uint32_t)(now - last) : 0u;
    s.frames = (uint32_t)(f - frames);
    s.made = dh > dc ? dh - dc : 0u;   // a copy of the game's own frame is no generated picture
    s.lat_us = (uint32_t)(lu - lat_us); s.lat_n = (uint32_t)(ln - lat_n);
    s.room_us = (uint32_t)(ru - room_us); s.room_n = (uint32_t)(rn - room_n);
    s.gpu_us = s.made ? __atomic_load_n(&g_last_gpu_ms_x100, __ATOMIC_RELAXED) * 10u : 0u;
    s.fill = s.made && free60_on();
    s.shown_x10 = s.made && g_mon_on ? __atomic_load_n(&g_osd_out_fps_x10, __ATOMIC_RELAXED) : s.us ? (uint32_t)((uint64_t)s.frames * 10000000ull / s.us) : 0u;   // the counter's rule
    lr_settings(&g_lr, (uint32_t)__atomic_load_n(&g_out_hz, __ATOMIC_RELAXED) + 128u * ((uint32_t)(g_cfg.framegen != 0) + 2u * (uint32_t)(g_cfg.fg_ver == 2) + 4u * ((uint32_t)g_cfg.fg_mult & 7u) +
                32u * ((uint32_t)g_cfg.fps_lock & 63u) + 2048u * ((uint32_t)g_cfg.render_mode & 7u) + 16384u * (uint32_t)(g_cfg.uncap_auto != 0)));
    const int away = g_menu_open || gv_loading_now() || __atomic_load_n(&g_mem_hibernating, __ATOMIC_ACQUIRE) || g_flips + g_vo_submit_flips < INJECT_AFTER_FLIPS;
    if (last && lr_plays(s.us, s.frames, cn - canvas, cs - still, away)) lr_add(&g_lr, &s);
    const int moved = f != frames;
    last = now; frames = f; hits = h; lat_us = lu; lat_n = ln; room_us = ru; room_n = rn; canvas = cn; still = cs; copies = cc;
    if (lr_due(&g_lr, now, now - g_vs.t0_us, moved)) {
        const int rc = lr_write(0);
        if (!said || rc) lg("last run: %s (%u s of play)\n", rc ? "NOT written" : "written", g_lr.n);
        said = 1;
    }
    __atomic_store_n(&g_lr_state, 0u, __ATOMIC_RELEASE);
}
static void lr_now(void)   // io thread: the player has asked for a new start of the game (menu_restart.h)
{
    uint32_t st = 0;
    if (!__atomic_compare_exchange_n(&g_lr_state, &st, 1u, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) return;
    (void)lr_write(1);
    __atomic_store_n(&g_lr_state, 0u, __ATOMIC_RELEASE);
}
static void lr_exit(void)   // plugin_unload, before anything is taken down
{
    for (int i = 0; i < 200; i++) {
        uint32_t st = 0;
        if (__atomic_compare_exchange_n(&g_lr_state, &st, 2u, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) { (void)lr_write(1); return; }
        if (st == 2u) return;
        sceKernelUsleep(1000);
    }
}
#endif
