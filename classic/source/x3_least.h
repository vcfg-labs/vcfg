// x3_least.h - X3 RESERVE: what a game leaves free of its FlexibleMemory at the least, learned while it is played. Included by main.c.
// Flag file LOG_DIR/x3_least: without it, or with "0" in it, off, and the rule is MLR_FLEX_LEFT as before.
//
// The number of frame 120 (mlr_note) means two things. The library that loads the saves takes 29 to 31 MB in one piece, in some starts before frame 120
// and in others behind it: CUSA18723 has 74 MB then, or 45, and 45 from there on either way. So 40 MB had to stay for the game whatever the
// number said, and a game that had given its library the memory already was refused x3 and x4 for a need that was paid.
// Here the LEAST of a start is kept, without what is ours, and once it can be trusted it goes into the same note (flex120-<TITLE>, the second line; the
// first is the number of frame 120, which older versions read). Beside it XL_LEFT is enough. In the players' logs of 2.38 the least of
// one start is that of the next one within 6 MB in 25 of 26 titles, and two minutes behind frame 120 no title of the reserve went lower by over 5.
//
// What must not happen is a number that is too high: then the library is refused, the game says that the save cannot be loaded, and the free
// memory never shows it. Of the calls that ask for FlexibleMemory only BatchMap comes through a hook of ours (g_xl_refused). Giving the reserve
// back would not help the game at that moment either: it is DirectMemory, and the end of the game's arena has the FlexibleMemory by then. So the
// number has to be right before, and a wrong one has to end by itself:
//  - It is trusted from a start in which the game was played (a stick held out for a minute in all; a title screen does not ask for that), and in which
//    a library cannot have been refused: XL_ASK was really free at every look, or the library was seen to get its piece (a step of XL_STEP).
//  - A start that takes more on the word of the note than the old rule would is on trial, "open" in the note, until it was played for 15 s: with a save that
//    does not load nobody plays. One that ends before may have been a look at the menu; after two in a row the next start goes by the old rule and learns
//    anew. After one already, when the note is from a start with the step and this one has not shown it: then the library was refused. The same
//    when a refusal was seen in a hook, and such a start teaches nothing.
//  - From then on only a lower number is written, whatever the start.
// The same number says how much an own pool (sysflex.h) may take beside the game: xl_pool_spare.
#ifndef VCFG_X3_LEAST_H
#define VCFG_X3_LEAST_H

/* x3 least core (tools/tests/test_x3_least.py) */
#define XL_LEFT 16u               // MB that stay for the game beside a number that is trusted
#define XL_KEPT 8u                // ... for what the old rule gives already: it is taken back only when even that is not left
#define XL_STEP 24u               // MB taken at once: a library that loads the saves (29 to 31 seen)
#define XL_ASK 32u                // MB really free: it was not refused
#define XL_POOL_LEFT 24u          // MB beside an own pool: 8 over the line at which it goes back
#define XL_POOL_LOW 16u           // that line (MP_OWN_LOW)
#define XL_POOL_OLD 48u           // the old rule (MP_OWN_SPARE)
#define XL_LOOK_US 100000ull      // between two looks
#define XL_STEP_US 1000000ull     // "at once": against the number of a second ago
#define XL_GAP_US 10000000ull     // nobody looked for so long (a loading without flips): then it is no step
#define XL_SURE_US 120000000ull   // behind frame 120
#define XL_PLAY 600u              // looks with a stick held out: a minute
#define XL_AGAIN 150u             // 15 s, for a start on trial
#define XL_OPEN 2                 // XlNote.open from which on the least is not believed
typedef struct {
    unsigned at120, least;        // MB without what is ours; at120 0: not known
    int how;                      // least is trusted by: 's' the step, 'p' the game was played and enough was free, 0 nothing
    int open;                     // starts in a row that took more on its word and were not played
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
// The note after this look. trial: this start took more than the old rule gives, on the word of the note; was: open before it
static void xl_learn(XlNote *n, const XlWatch *w, uint64_t now, int trial, int was)
{
    const unsigned mb = w->least >> 10;
    if (w->looks < 2 || !w->from) return;
    if (n->how && mb < n->least) n->least = mb;
    if (trial) n->open = w->refused ? XL_OPEN : w->held >= XL_AGAIN ? 0 : (n->how == 's' && !w->step) || was ? XL_OPEN : 1;
    if (w->refused || now - w->from < XL_SURE_US || w->held < XL_PLAY || (w->tight && !w->step)) return;
    if (!n->how) n->least = mb;
    n->how = w->step ? 's' : 'p';
    n->open = 0;
}
static int xl_format(char *t, size_t size, const XlNote *n, const char *ver)
{
    static const char *const open[XL_OPEN + 1] = { "", ", open 1", ", open 2" };
    const int k = snprintf(t, size, "%u MB\n", n->at120);
    return !n->how ? k : k + snprintf(t + k, size - (size_t)k, "%u MB least, %s%s v=%s\n", n->least, n->how == 's' ? "step" : "play", open[n->open], ver);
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
    t++;
    const unsigned least = xl_num(&t);
    if (strncmp(t, " MB least, ", 11) != 0 || (strncmp(t + 11, "step", 4) != 0 && strncmp(t + 11, "play", 4) != 0)) return;
    n->least = least;
    n->how = t[11] == 's' ? 's' : 'p';
    n->open = strncmp(t + 15, ", open ", 7) != 0 ? 0 : t[22] == '1' ? 1 : XL_OPEN;
}
static int xl_trusted(const XlNote *n) { return n->how && n->open < XL_OPEN; }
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
/* end x3 least core */

static int g_xl_on;                  // the flag file, read in plugin_load
static int g_xl_trial, g_xl_pool;    // this start took more on the word of the note; it has no creator, an own pool was asked for
static int g_xl_was, g_xl_over;      // XlNote.open before this start; the player restarts the game, this start says nothing more
static volatile int g_xl_io;         // the io thread runs: it looks from now on
static volatile int g_xl_stick;      // the pad's thread: a stick is held out
static XlNote g_xl_note, g_xl_disk;  // as it is now, and as it is in the file
static XlWatch g_xl_w;
static size_t xl_pool_bytes(void);   // an own pool that is held (main.c, behind sysflex.h)
static size_t xl_ours(void) { return total_shaved_bytes() + mlr_ups_bytes() + xl_pool_bytes(); }   // as in mlr_note, and the pool
static int xl_wanted_mult(void) { return g_cfg.framegen && g_cfg.target_hz >= 100 && (g_cfg.fg_mult == 3 || g_cfg.fg_mult == 4); }

static void xl_boot(void)   // plugin_load, before mlr_take
{
    char p[96], t[96];
    g_xl_on = mlr_read(LOG_DIR "/x3_least", t, sizeof(t)) && t[0] != '0';
    if (!g_xl_on) return;
    mlr_path(p, sizeof(p));
    if (mlr_read(p, t, sizeof(t))) xl_parse(t, &g_xl_note, VCFG_TRACE_VERSION);
    g_xl_disk = g_xl_note;
    g_xl_was = g_xl_note.open;
    STAGE("X3 LEAST: on, the note says %u MB at frame 120, least %u MB (%s)", g_xl_note.at120, g_xl_note.least,
          !g_xl_note.how ? "not known" : !xl_trusted(&g_xl_note) ? "not believed, the starts on its word were not played: 40 MB stay" :
          g_xl_note.how == 's' ? "step" : "play");
}
static int xl_take(int asked, int old)   // mlr_take: how many buffers
{
    if (!g_xl_on) return old;
    const int n = xl_count(&g_xl_note, asked, old, g_cfg.render_mode != 0);
    if (n != old) STAGE("X3 LEAST: %d buffer(s) instead of %d: %u MB were the least of an earlier start, %u stay", n, old, g_xl_note.least, n > old ? XL_LEFT : XL_KEPT);
    if (n > old) g_xl_trial = 1;
    return n;
}
static void xl_tick(uint64_t now)   // the threads that flip, until the io thread runs; then that one
{
    static volatile int in;
    if (!g_xl_on || now - g_xl_w.t < XL_LOOK_US || __atomic_exchange_n(&in, 1, __ATOMIC_ACQUIRE)) return;
    size_t f = 0;
    if (((int32_t (*)(size_t *))(void *)sceKernelAvailableFlexibleMemorySize)(&f) == 0) xl_look(&g_xl_w, now, f, xl_ours());
    __atomic_store_n(&in, 0, __ATOMIC_RELEASE);
}
static void xl_pad(int connected, uint32_t buttons, uint8_t lx, uint8_t ly, uint8_t rx, uint8_t ry)   // the pad's thread, every look of it
{
    if (!g_xl_on || !connected || (buttons & 0x80000000u) || g_menu_open) return;   // the system or our menu has the pad
    if (lx < 0x38 || lx > 0xC8 || ly < 0x38 || ly > 0xC8 || rx < 0x38 || rx > 0xC8 || ry < 0x38 || ry > 0xC8) g_xl_stick = 1;
}
static void xl_write(void)
{
    char p[96], t[96];
    mlr_path(p, sizeof(p));
    const XlNote n = g_xl_note;
    xl_format(t, sizeof(t), &n, VCFG_TRACE_VERSION);
    if (!mlr_write(p, t)) return;
    g_xl_disk = n;
    if (n.how)
        STAGE("X3 LEAST: %u MB of FlexibleMemory is the least without what is ours (%s, open %d), noted for the next start", n.least,
              n.how == 's' ? "step" : "play", n.open);
}
static void xl_io(uint64_t now)   // io thread
{
    static uint64_t next, wrote;
    static int said;
    if (!g_xl_on || g_xl_over || now < next) return;
    next = now + XL_LOOK_US;
    g_xl_io = 1;
    xl_tick(now);
    if (g_flips + g_vo_submit_flips < INJECT_AFTER_FLIPS) return;
    if (!g_xl_w.from) g_xl_w.from = now;
    if (__atomic_exchange_n(&g_xl_stick, 0, __ATOMIC_ACQ_REL)) g_xl_w.held++;
    g_xl_w.refused = g_xl_refused != 0;
    if (g_xl_w.step && !said) {
        said = 1;
        STAGE("X3 LEAST: the game took %u MB or more at once, %u MB are the least so far (flip %u)", XL_STEP, g_xl_w.least >> 10, g_flips + g_vo_submit_flips);
    }
    xl_learn(&g_xl_note, &g_xl_w, now, g_xl_trial, g_xl_was);
    if (!memcmp(&g_xl_note, &g_xl_disk, sizeof(g_xl_note)) || (wrote && now - wrote < 10000000ull)) return;
    if (!g_ss_held && !g_xl_trial && !g_xl_pool && !xl_wanted_mult()) return;   // a title this is not for
    wrote = now;
    xl_write();
}
// start_wanted.h: the player restarts the game from the menu, a start on trial says nothing then. 0: the system refused, it goes on
static void xl_wanted(int on)
{
    if (!g_xl_on) return;
    g_xl_over = on;   // 0: the next look says it again
    if (!on || !g_xl_trial || g_xl_note.open <= g_xl_was) return;
    g_xl_note.open = g_xl_was;
    xl_write();
}
#ifdef VCFG_NETPOOL
static uint64_t xl_pool_spare(size_t flex)   // frame 120, no creator: bytes that have to stay beside an own pool, 0 = the old rule
{
    if (!g_xl_on) return 0;
    g_xl_pool = 1;
    return (uint64_t)xl_spare(&g_xl_note, (unsigned)((flex + total_shaved_bytes() + mlr_ups_bytes()) >> 20)) << 20;
}
#endif
#endif
