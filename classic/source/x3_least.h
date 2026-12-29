// x3_least.h - X3 RESERVE: what a game leaves free of its FlexibleMemory at the least, learned while it is played. Included by main.c.
// Flag file LOG_DIR/x3_least:
//   no file  a dry run in every title that holds the display reserve: the note is written and nothing is taken by it. The log says once what would have
//            been taken, and whether the title would have run out
//   "1"      the note gives x3 and x4 their pictures (x3 at 100 Hz too)
//   "blind"  the same, and the step (below) is never seen: shows how a wrong note ends, in a start in which nothing goes wrong
//   "0"      off, and the note has the one line it had before
// An own pool (sysflex.h) goes by the same note with a flag file of its own, LOG_DIR/own_pool_least. Off without it.
//
// The number of frame 120 (mlr_note) means two things. A game can keep its save in memory (sceSaveDataSetupSaveDataMemory) and says how much it wants for
// that: CUSA18723 28967040 bytes in one piece, in some starts before frame 120 and in others behind it. So it has 74 MB then, or 45, and 45 from there on
// either way. (Eight of 22 titles on one console have such a memory, the others 8 MB of it and less.) So 40 MB had to stay for the game whatever the
// number said, and a game that had paid for its save already was refused x3 and x4.
// Here the LEAST of a start is kept, without what is ours, and goes into the same note (flex120-<TITLE>, the second line; the first is the number of frame
// 120, which older versions read). Beside a least that can be trusted XL_LEFT is enough.
//
// What must not happen is a number that is too high: then that piece is refused, the game says that the save cannot be loaded, and the free
// memory never shows it. Of the calls that ask for FlexibleMemory only BatchMap comes through a hook of ours (g_xl_refused). Giving the reserve
// back would not help the game at that moment either: it is DirectMemory, and the end of the game's arena has the FlexibleMemory by then. So:
//  - Trusted is only a least from a start in which that piece was SEEN to go (the step: XL_STEP at once), and which was played: a stick held out for a
//    minute in all, two minutes behind frame 120. One without the step may come from a player who has not loaded a save yet: it is noted as "play" for
//    the dry run and gives nothing. xl_save_mem says for the log whether the piece is there; nothing goes by that yet.
//  - It holds for the version of the game and of the plugin it was written with. CUSA18723 1.00 leaves 150 MB, 1.24 45. The first start of another version
//    of the game does not go by the number of frame 120 either.
//  - A start that takes more on its word than the old rule gives has "taken" in the note, on the disk before the memory is taken. Only the step takes the
//    word away again. The start after one that has left it goes by the old rule, and the least counts again once it was learned anew. After a second one,
//    or a crash in such a start (xl_crashed), it is over for this version of the plugin, until RETRY in the app.
//  - Such a start that ended before frame 120 died of this (or was closed in the logos): the guard of the display reserve is not told (rm_blame).
//  - Only a lower number is ever written over a least.
#ifndef VCFG_X3_LEAST_H
#define VCFG_X3_LEAST_H

/* x3 least core (tools/tests/test_x3_least.py) */
#define XL_LEFT 18u               // MB that stay for the game beside a number that is trusted. Our own blocks for the vectors want 16 beside themselves (gvp_map)
#define XL_KEPT 4u                // ... for what the old rule gives already: it is taken back only when even that is not left. CUSA18723 has run with 6
#define XL_STEP 26u               // MB taken at once: the memory for the save of CUSA18723 is 27.6. 24 of ours for the upscaler are no step
#define XL_ASK 32u                // MB really free: more than a game can ask for its save, so it was not refused
#define XL_POOL_LEFT 24u          // MB beside an own pool: 8 over the line at which it goes back
#define XL_POOL_LOW 16u           // that line (MP_OWN_LOW)
#define XL_POOL_OLD 48u           // the old rule (MP_OWN_SPARE)
#define XL_LOOK_US 100000ull      // between two looks
#define XL_STEP_US 1000000ull     // "at once": against the number of a second ago
#define XL_GAP_US 10000000ull     // nobody looked for so long (a loading without flips): then it is no step
#define XL_SURE_US 120000000ull   // behind frame 120
#define XL_PLAY 600u              // looks with a stick held out: a minute
#define XL_LOST 2                 // XlNote.failed: not again in this version
#define XL_TEXT 160
typedef struct {
    unsigned at120, least;        // MB without what is ours; at120 0: not known
    char how;                     // least comes from a start with the step ('s'), or from one that was only played ('p'); 0: not known
    char taken;                   // the last start took more on the word of the note, and the step has not come in it
    char failed;                  // such starts before it
    char again;                   // learned anew since the first of them; never set behind XL_LOST
    char game[8];                 // the version of the game
} XlNote;
typedef struct {
    uint64_t t, ref_t, from;      // the last look; that of ref; frame 120
    unsigned title, ref, least;   // KB free without what is ours: at the last look, a second ago, the least
    unsigned held;                // looks with a stick held out since frame 120
    char looks;                   // 0, 1 the first one, 2 least is there
    char step, tight, refused;    // the step was seen; less than XL_ASK was free at a look; a hook has seen the game refused
} XlWatch;
// Of two looks in a row the higher one counts: a picture of ours that is mapped and not in the books yet, or a tail of the arena on its way back, would be
// the least for good.
static void xl_look(XlWatch *w, uint64_t now, size_t free_b, size_t ours_b)
{
    const unsigned kb = (unsigned)((free_b + ours_b) >> 10), v = w->title > kb ? w->title : kb;
    const int late = now - w->t > XL_GAP_US, pair = w->looks && !late;
    w->t = now;
    if (late) w->ref_t = 0;
    if (free_b >> 20 < XL_ASK) w->tight = 1;
    w->title = kb;
    if (!w->looks) w->looks = 1;
    if (!pair) return;
    if (w->looks < 2 || v < w->least) w->least = v;
    w->looks = 2;
    if (w->ref_t && w->ref >= v + (XL_STEP << 10)) w->step = 1;
    if (!w->ref_t || now - w->ref_t >= XL_STEP_US) { w->ref = v; w->ref_t = now; }
}
// The note after this look. trial: this start took more than the old rule gives, on the word of the note
static void xl_learn(XlNote *n, const XlWatch *w, uint64_t now, int trial)
{
    const unsigned mb = w->least >> 10;
    if (w->looks < 2 || !w->from) return;
    if (n->how && mb < n->least) n->least = mb;
    if (w->refused) {
        if (trial) n->taken = 1;   // also when a step was seen before
        return;
    }
    if (trial) {
        if (w->step) n->taken = n->failed = n->again = 0;
        return;
    }
    if (now - w->from < XL_SURE_US || w->held < XL_PLAY || (w->tight && !w->step)) return;
    if (!n->how) n->least = mb;
    n->how = w->step || n->how == 's' ? 's' : 'p';
    if (w->step && n->failed && n->failed < XL_LOST) n->again = 1;
}
static int xl_format(char *t, size_t size, const XlNote *n, const char *ver)
{
    char least[40] = "least not known", failed[16] = "";
    if (n->how) snprintf(least, sizeof(least), "%u MB least, %s", n->least, n->how == 's' ? "step" : "play");
    if (n->failed) snprintf(failed, sizeof(failed), ", failed %d", n->failed);
    return snprintf(t, size, "%u MB\n%s, game %s%s%s%s v=%s\n", n->at120, least, n->game[0] ? n->game : "?", n->taken ? ", taken" : "", failed, n->again ? ", anew" : "", ver);
}
static unsigned xl_num(const char **p)
{
    unsigned v = 0;
    for (; **p >= '0' && **p <= '9' && v < 100000u; (*p)++) v = v * 10u + (unsigned)(**p - '0');
    return v;
}
static void xl_parse(const char *t, XlNote *n, const char *ver)   // the least holds for the version that wrote it: what is ours is another amount in the next
{
    memset(n, 0, sizeof(*n));
    n->at120 = xl_num(&t);
    t = strchr(t, '\n');
    if (!t || !mark_holds(t, ver)) return;   // of an older version, or cut off
    const char *g = strstr(++t, ", game "), *f = strstr(t, ", failed ");
    if (!g) return;
    g += 7;
    for (unsigned i = 0; i < sizeof(n->game) - 1u && *g && *g != ',' && *g != ' '; i++) n->game[i] = *g++;
    n->taken = strstr(t, ", taken") != NULL;
    n->again = strstr(t, ", anew") != NULL;
    n->failed = !f ? 0 : f[9] == '1' ? 1 : XL_LOST;
    if (*t < '0' || *t > '9') return;
    n->least = xl_num(&t);
    n->how = !strncmp(t, " MB least, step", 15) ? 's' : !strncmp(t, " MB least, play", 15) ? 'p' : 0;
    if (!n->how) n->least = 0;
}
// plugin_load: the last start has left "taken", so the piece for the save was not seen to go. excused: something else on trial has the blame
static void xl_settle(XlNote *n, int excused)
{
    n->taken = 0;
    if (excused) return;
    if (n->failed < XL_LOST) n->failed++;
    n->again = 0;
}
static int xl_trusted(const XlNote *n) { return n->how == 's' && !n->taken && (!n->failed || n->again); }
static int xl_beside(const XlNote *n, int asked, int scaled, unsigned left)   // so many that `left` MB stay
{
    return mlr_count(asked, ((size_t)n->least + (MLR_FLEX_LEFT >> 20) - left) << 20, scaled);
}
// Buffers for x3 / x4 in the next start. old: by the number of frame 120. Fewer than that only where the title has shown that it would run out
static int xl_count(const XlNote *n, int asked, int old, int scaled)
{
    if (!xl_trusted(n)) return old;
    const int sure = xl_beside(n, asked, scaled, XL_LEFT), most = xl_beside(n, asked, scaled, XL_KEPT);
    return sure > old ? sure : old < most ? old : most;
}
// MB of FlexibleMemory that have to stay beside an own pool, 0 = by the old rule. mb: free now, without what is ours. It is what the title will still
// take, and XL_POOL_LEFT; more than the old rule asks only where the pool would have to go back
static unsigned xl_spare(const XlNote *n, unsigned mb)
{
    if (!xl_trusted(n)) return 0u;
    const unsigned more = mb > n->least ? mb - n->least : 0u;
    return more + XL_POOL_LEFT <= XL_POOL_OLD ? more + XL_POOL_LEFT : more + XL_POOL_LOW > XL_POOL_OLD ? more + XL_POOL_LOW : XL_POOL_OLD;
}
// The dry run: buffers for x4 by any least, "play" too, where that is more than the old rule gives. 0 = nothing to say
static int xl_would(const XlNote *n, int old, int scaled)
{
    const int sure = n->how ? xl_beside(n, 2, scaled, XL_LEFT) : 0;
    return sure > old ? sure : 0;
}
static unsigned xl_would_mb(int n, int scaled) { return (SS_RESERVE >> 20) * (unsigned)(1 + (scaled ? 3 : 0) + n); }   // as mlr_count counts it
/* end x3 least core */

static int g_xl;                     // the flag file: 0 off, 1 the dry run, 2 the note counts
static int g_xl_blind, g_xl_pool;    // "blind"; the flag file of the own pool
static int g_xl_watch;               // this start looks
static int g_xl_other;               // the note is of another version of the game
static int g_xl_dry, g_xl_dry_how;   // the dry run: so many buffers would have been taken, by a least of this kind
static volatile int g_xl_over;       // it has crashed: the io thread writes no more
static volatile int g_xl_io;         // the io thread runs: it looks from now on
static volatile int g_xl_stick;      // the pad's thread: a stick is held out
static XlNote g_xl_note, g_xl_disk;  // as it is now, and as it is in the file
static XlWatch g_xl_w;
static int safe_marker(int op);
static size_t xl_pool_bytes(void);   // an own pool that is held (main.c, behind sysflex.h)
static size_t xl_tails(void) { const size_t all = total_shaved_bytes(), due = shave_tails_unmapped(); return all > due ? all - due : 0u; }   // a tail costs FlexibleMemory from its map on
static size_t xl_ours(void) { return xl_tails() + mlr_ups_bytes() + xl_pool_bytes(); }
static int xl_pool_lost(void);       // the own pool of this start could not be made (main.c)
#define XL_SAY(fmt, ...) do { STAGE(fmt, __VA_ARGS__); lg(fmt "\n", __VA_ARGS__); } while (0)   // while the game runs: the boot log may be full

// For the log: MB of FlexibleMemory where libSceSaveData puts the memory for a save (its own words, "mmapAddr=880000000"). 0: none there
static unsigned xl_save_mem(void)
{
    OrbisKernelVirtualQueryInfo v;
    memset(&v, 0, sizeof(v));
    if (sceKernelVirtualQuery((const void *)(uintptr_t)0x880000000ull, 0, &v, sizeof(v)) != 0 || !v.isFlexibleMemory) return 0;
    return (unsigned)(((uintptr_t)v.unk02 - (uintptr_t)v.unk01) >> 20);
}
static int xl_put(const XlNote *n, int sync)
{
    char p[96], t[XL_TEXT];
    if (!sync && g_xl_over) return 0;   // the crash handler has the last word
    mlr_path(p, sizeof(p));
    xl_format(t, sizeof(t), n, VCFG_TRACE_VERSION);
    if (!mlr_write(p, t, sync)) return 0;
    g_xl_disk = *n;
    return 1;
}
static void xl_last_start(void)   // plugin_load, after cr_last_start and before the other self-healers look at the last start
{
    char p[96], t[XL_TEXT];
    const int has = mlr_read(LOG_DIR "/x3_least", t, sizeof(t));
    g_xl = !has ? 1 : t[0] == '0' ? 0 : 2;
    g_xl_blind = has && !strncmp(t, "blind", 5);
    if (!g_xl) return;
    g_xl_pool = mlr_read(LOG_DIR "/own_pool_least", t, sizeof(t)) && t[0] != '0';
    mlr_path(p, sizeof(p));
    if (mlr_read(p, t, sizeof(t))) xl_parse(t, &g_xl_note, VCFG_TRACE_VERSION);
    g_xl_disk = g_xl_note;
    if (g_xl_note.taken) {
        const int early = safe_marker(0) != 0, crashed = g_xl_note.failed >= XL_LOST, excused = g_rm_blamed;   // the marker is taken away at frame 120. No start has "taken" and XL_LOST but one that xl_crashed has written
        xl_settle(&g_xl_note, excused);
        STAGE("X3 LEAST: the last start took memory on the word of the note and %s%s -> %s", early ? "ended before frame 120" : "the memory for the save was not seen to go",
              excused ? ", something else was on trial" : "", excused ? "it says nothing" : g_xl_note.failed >= XL_LOST ? "not again in this version" : "40 MB stay until it is learned anew");
        xl_put(&g_xl_note, 1);
        if ((early || crashed) && !excused) rm_blame();   // not the fault of the beta defaults either
    }
    if (g_xl_note.game[0] && strcmp(g_xl_note.game, g_game_ver)) {
        STAGE("X3 LEAST: the note is of version %s of the game, this is %s: not known", g_xl_note.game, g_game_ver);
        g_xl_other = 1;
        memset(&g_xl_note, 0, sizeof(g_xl_note));
    }
    snprintf(g_xl_note.game, sizeof(g_xl_note.game), "%s", g_game_ver);
}
static int xl_take(int asked, int old)   // mlr_take: how many buffers
{
    if (g_xl != 2) return old;
    if (g_xl_other) return 0;   // the number of frame 120 is of that version too
    const int n = xl_count(&g_xl_note, asked, old, g_cfg.render_mode != 0);
    if (n > old) {
        g_xl_note.taken = 1;
        if (!xl_put(&g_xl_note, 1)) {
            g_xl_note.taken = 0;
            STAGE("X3 LEAST: the note cannot be written: %d buffer(s) as before", old);
            return old;
        }
        g_xl_trial = 1;
    }
    if (n != old) STAGE("X3 LEAST: %d buffer(s) instead of %d: %u MB were the least of an earlier start, %u stay", n, old, g_xl_note.least, n > old ? XL_LEFT : XL_KEPT);
    return n;
}
static void xl_none(void)   // mlr_take: the system had no memory for them, so this start is as any other
{
    if (!g_xl_trial) return;
    g_xl_trial = 0;
    g_xl_note.taken = 0;
    xl_put(&g_xl_note, 1);
}
static void xl_ready(void)   // plugin_load, behind the reserve
{
    if (!g_xl) return;
    g_xl_watch = g_ss_held || g_xl_pool;
    if (!g_ss_held) return;
    const XlNote *n = &g_xl_note;
    const int scaled = g_cfg.render_mode != 0, old = mlr_count(2, (size_t)n->at120 << 20, scaled);
    const char *how = n->how == 's' ? "step" : "play";
    g_xl_dry = g_xl == 1 ? xl_would(n, old, scaled) : 0;
    g_xl_dry_how = n->how;
    if (!n->how) STAGE("X3 LEAST: %s, the least is not known yet", g_xl == 1 ? "dry run" : "on");
    else if (g_xl_dry) STAGE("X3 LEAST: dry run, x4 would take %d buffer(s) instead of %d: %u MB were the least of an earlier start (%s), %u would be left", g_xl_dry, old, n->least, how,
                             n->least - xl_would_mb(g_xl_dry, scaled));
    else STAGE("X3 LEAST: %s, %u MB were the least of an earlier start (%s%s), %u at frame 120", g_xl == 1 ? "dry run, no more than by the old rule" : "on", n->least, how,
               n->failed >= XL_LOST ? ", not again in this version" : n->failed && !n->again ? ", not believed until learned anew" : "", n->at120);
}
static volatile int g_xl_in;
static void xl_tick(uint64_t now)   // the threads that flip, until the io thread runs; then that one
{
    if (!g_xl_watch || __atomic_exchange_n(&g_xl_in, 1, __ATOMIC_ACQUIRE)) return;
    size_t f = 0;
    if (now >= g_xl_w.t + XL_LOOK_US &&   // two threads: a time from before a wait can be older than the last look
        ((int32_t (*)(size_t *))(void *)sceKernelAvailableFlexibleMemorySize)(&f) == 0) xl_look(&g_xl_w, now, f, xl_ours());
    if (g_xl_blind) g_xl_w.step = 0;
    __atomic_store_n(&g_xl_in, 0, __ATOMIC_RELEASE);
}
static void xl_pad(int connected, uint32_t buttons, uint8_t lx, uint8_t ly, uint8_t rx, uint8_t ry)   // the pad's thread, every look of it
{
    if (!g_xl_watch || !connected || (buttons & 0x80000000u) || g_menu_open) return;   // the system or our menu has the pad
    if (lx < 0x38 || lx > 0xC8 || ly < 0x38 || ly > 0xC8 || rx < 0x38 || rx > 0xC8 || ry < 0x38 || ry > 0xC8) g_xl_stick = 1;
}
// The dry run: would the title have run out? At once when it would, and once when it has been played
static void xl_verdict(uint64_t now)
{
    static int said;   // 1: there was room, 2: there was not
    const XlWatch *w = &g_xl_w;
    if (!g_xl_dry || said > 1 || w->looks < 2) return;
    const unsigned mb = w->least >> 10, ours = xl_would_mb(g_xl_dry, g_cfg.render_mode != 0), s = (unsigned)((now - w->from) / 1000000u);
    const int short_ = mb < ours;
    if (!short_ && (said || now - w->from < XL_SURE_US || w->held < XL_PLAY)) return;
    said = short_ ? 2 : 1;
    XL_SAY("X3 LEAST: would have %s, %u s behind frame 120: the game leaves %u MB, x4 would have had %u of them (by a least of \"%s\", %s, %u MB for the save)", short_ ? "been refused" : "had room",
           s, mb, ours, g_xl_dry_how == 's' ? "step" : "play", w->step ? "the step seen" : "no step", xl_save_mem());
}
static void xl_io(uint64_t now)   // io thread
{
    static uint64_t next, wrote;
    static int said;
    if (!g_xl_watch || g_xl_over || now < next) return;
    next = now + XL_LOOK_US;
    g_xl_io = 1;
    xl_tick(now);
    if (__atomic_load_n(&g_xl_in, __ATOMIC_ACQUIRE)) return;   // a flip thread is still at its last look
    if (xl_pool_lost()) xl_none();
    if (g_flips + g_vo_submit_flips < INJECT_AFTER_FLIPS) return;
    if (!g_xl_w.from) g_xl_w.from = now;
    if (__atomic_exchange_n(&g_xl_stick, 0, __ATOMIC_ACQ_REL)) g_xl_w.held++;
    g_xl_w.refused = g_xl_refused != 0;
    if (g_xl_w.step && !said) {
        said = 1;
        XL_SAY("X3 LEAST: the game took %u MB or more at once, %u MB for the save, %u MB are the least so far (flip %u)", XL_STEP, xl_save_mem(), g_xl_w.least >> 10, g_flips + g_vo_submit_flips);
    }
    xl_verdict(now);
    xl_learn(&g_xl_note, &g_xl_w, now, g_xl_trial);
    const XlNote n = g_xl_note;
    if (!memcmp(&n, &g_xl_disk, sizeof(n)) || (n.taken == g_xl_disk.taken && wrote && now - wrote < 10000000ull)) return;
    if (!g_ss_held && !g_xl_trial && !g_xl_pool) return;   // a title this is not for
    wrote = now;
    if (xl_put(&n, n.taken || n.failed) && n.how)   // what says that a start went wrong has to outlive the power switch
        XL_SAY("X3 LEAST: %u MB of FlexibleMemory is the least without what is ours (%s%s), noted for the next start", n.least, n.how == 's' ? "step" : "play", n.taken ? ", taken" : "");
}
// The crash handler, a start that has taken memory on the word of the note: over for this version. No lock, no log
static void xl_crashed(void)
{
    if (!g_xl_trial || RM_TRYING || UA_TRYING || CR_TRYING) return;   // one thing on trial at a time: theirs comes first
    g_xl_over = 1;
    g_xl_note.failed = XL_LOST;
    g_xl_note.again = 0;
    xl_put(&g_xl_note, 1);
}
#ifdef VCFG_NETPOOL
static uint64_t xl_pool_spare(size_t flex)   // frame 120, no creator: bytes that have to stay beside an own pool, 0 = the old rule
{
    if (!g_xl_pool) return 0;
    return (uint64_t)xl_spare(&g_xl_note, (unsigned)((flex + xl_tails() + mlr_ups_bytes()) >> 20)) << 20;
}
static int xl_pool_mark(void)   // before a pool that the old rule would refuse. 0: the note cannot be written
{
    const char was = g_xl_note.taken;
    g_xl_note.taken = 1;
    if (!xl_put(&g_xl_note, 1)) { g_xl_note.taken = was; return 0; }
    g_xl_trial = 1;
    return 1;
}
#endif
#endif
