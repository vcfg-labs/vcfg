// RENDER MODE (feat120 MODES): the menu row "Render scale", config key render_mode: 0 off (default), 1 Quality 1600x900,
// 2 Balanced 1440x810, 3 Performance 1280x720, 4 Ultra Performance 960x540. render_scale.h finds the places that hold the game's 1920x1080; here is
// which one of them is changed, and what a start has taught about it. Unreal Engine 4 has no such places. There the code that
// reads r.ScreenPercentage gets 83 / 75 / 67 / 50 instead (ue_scale.h), the only candidate of its list, number 0, from the first
// frame on: the game goes on scanning out 1920x1080 and scales its own picture up, so the upscaler stays off and the verdict
// asks for a target of the size alone (in a menu the 1920x1080 one may have the most draws). No such code found, or its page
// does not open: the variable is held live (rs_io_tick), without a record.
//
// One place (candidate) is changed per start, the best ranked one that has not failed, at the size the player asked for.
// Before the change the record gets a mark ("open"). After RM_FLIPS frames the io thread decides:
//   good       the game's own scan-out has the size asked for and no main target is larger -> "pick", used from then on
//              or it is 1920x1080 as ever and the scene alone has the size (rm_scene): the game scales its picture up itself
//   no effect  anything else: the mark goes, the next start tries the next candidate; where the game's code asks for the size (rm_is_reader):
//              it may have been a menu, so this start goes on looking and the next one tries the same again. Three starts in which the scene
//              itself has shown no effect for a minute (rm_flat), or a scene that the game puts on the screen as small as it is: the game gets its
//              own value back while it runs, and the next starts leave it alone until the player asks again (row Off and on, RETRY)
// Every start settles the mark of the one before. That start died when it left a crash report, or before the verdict had
// stopped showing frames or stood without one for RM_BLACK_US. The candidate is then not used again at that size (a proven one:
// after the second time in a row) and this start goes on with the next one. A game the player closed early costs nothing. One that
// ended before a frame, without a report and before RM_BLACK_US, can be either: once more on trial, twice where it has worked.
// What died without a crash report is asked again under another version of the plugin (rm_forget). What has crashed the game stays off through an update,
// or every version costs the player the same crashes again (CUSA13323, 2.38 betas); the launcher's RETRY forgets the record.
// A menu alone proves less than the scene: until that was seen at this size the start stays on trial, also for the crash
// handler. And a place that has worked at one size is the right place: what goes wrong at another size costs that size only.
// Half the size (mode 4) is different in two ways. VideoOut refuses every scan-out below 1280x720, and a game that gets this error
// dies: a place that sizes the scan-out is asked for 960x540 only after a start at 1280x720 has seen that a picture can be shown
// (RM_ROOM, ups_front_register); until then, and where it cannot, the game runs at 1280x720. And a 1080p scene has helper targets
// of 960x540 in every other frame, so there the target with the most depth tested draws decides. What goes wrong at half costs half only.
// RM_MAX_DEAD dead starts or RM_MAX_TRIES candidates end the search: "not possible in this game", nothing is changed any
// more.
// RM_MAX_CRASHED starts on trial that left a crash report, at whatever candidate or size, stop it before that (OPT_RM_CRASHED): each one costs
// the player a crash, and there can be nine. A start without a report may have been closed by the player and does not count. What the
// scene has proven goes on working. The count is zero again when a scene proves a size, and when the player asks again: the row Off and on, or
// RETRY in the launcher. The marks stay then, so the next start goes on with the next candidate.
//
// LOG_DIR/rmode-<TITLE>.txt, one line per executable of the title (the hash of its candidate list), the newest first:
//   title <id> list <hash> app 01.06 none 0 pick 3 ok 8 open -1 mode 3 seen 0 again 0 crash 0 tried 0:1,2:8 end
// tried = candidate:why, bit 0 = no effect, bit 1..4 = died at mode 1..4 (or no effect there: 4, and a place the scene has proven). ok = the modes the pick is proven
// at, the same bits; bit 0 = its main target was seen too, so nothing takes the verdict back any more; bit 5 = RM_ROOM. A game update is another list, so it starts over; the old line stays for a way back. A line without its "end" or
// with a value that is no number is damaged and dropped. A line written by hand needs the number of the candidate only
// ("pick 3", numbers in rscale-<TITLE>.txt) and wins once. Deleting the file starts over.
//
// Sizes: a scan-out has to be 16:9 to the pixel for VideoOut, which 1440x810 is (1440x808 and 1440x816 are not). A game may round
// the rows itself: CUSA13801 registered 1440x812, VideoOut refused it (console, 2026-12-22); upscale.h leaves such rows out. They
// need no grid: tiled surfaces are padded below (810 -> 832 lines, as 900 -> 960 and 1080 -> 1088), the tiled pitch goes to
// the grid of 128 (1440 -> 1536, 1600 -> 1664) in the RegisterBuffers hook.
#pragma once
/* rmode core (pure: tools/tests/test_render_mode.py compiles this block on the PC) */
#define RM_LINES 4
#define RM_TRIED 16
#define RM_MAX_DEAD 3
#define RM_MAX_CRASHED 2
#define RM_NOEFF 4               // RmRec.seen: "no effect so far" (rm_unseen), only a crash report counts from there
#define RM_MAX_TRIES 6
#define RM_FLATS 3              // see "no effect" above
#define RM_FLAT_S 60            // seconds of play in front of such a scene. Under a minute is a title screen (a menu with a scene in it)
#define RM_FLAT_SCANS 3u
#define RM_FLIPS 900u
#define RM_BLACK_US 40000000ull // from plugin_load; the slowest game seen shows its 120th frame after 23 s
#define RM_SURE 5              // seconds in a row the verdict has to be the same
#define RM_NO_SCANS 3u          // "no effect" is for good: so many more frames of the scene have to agree with the first
#define RM_LOOK_US 3000000u
#define RM_TEXT 1200
#define RM_HALF 4
#define RM_ROOM (1 << 5)
#define RM_ZDRAWS 64u           // a frame with fewer depth tested draws says nothing about half the size
static uint16_t g_rm_w[5] = { 0, 1600, 1440, 1280, 960 }, g_rm_h[5] = { 0, 900, 810, 720, 540 };
static const uint16_t g_rm_base_h[5] = { 0, 900, 810, 720, 540 }, g_rm_pro_h[5] = { 0, 900, 900, 720, 540 };   // of 1920x1080. Nobody has seen a Pro take 1440x810
// A PS4 Pro draws games at up to 3840x2160, so there the modes are shares of the size this game has without us: 5/6, 3/4, 2/3 and
// 1/2 of each side. The base console keeps the table above, which is what rm_sizes makes of 1920x1080.
typedef struct { uint16_t so_w, so_h, w, h; } RmFull;   // the game without us: its scan-out, and its scene (smaller, or half as wide: checkerboard)
static RmFull g_rm_full = { 1920, 1080, 1920, 1080 };
// 1600x900 is a scene only: as a scan-out a Pro refused it both times it was asked (CUSA18723, CUSA12047; g_rm_scanout has 1280x720 there).
// VideoOut takes a scan-out of certain sizes only, 16:9 to the pixel is not enough: in the players' logs of 2.38-beta2 a Pro refused
// 1696x954, 2144x1206 and 2400x1350 (0x80290005) and the game died before its first frame. This is every size a Pro has taken in
// those logs, by its rows (16:9): 3360x1890 3200x1800 2880x1620 2560x1440 2240x1260 1920x1080 1600x900 1280x720. Never seen there:
// 1440x810, 960x540. The sizes below come out of it: the nearest to the share, of two the larger, and smaller than the mode
// before. Another shape gets the same rows and keeps its own width: 1920x2160 -> 1600x1800. That is a scene behind a 16:9 scan-out
// (checkerboard): in 139 notes of players' Pros no game puts out another shape than 16:9. If one did, rm_refused ends it.
#define RM_NTAKEN 8
static const uint16_t g_rm_taken[RM_NTAKEN + 1] = { 1890, 1800, 1620, 1440, 1260, 1080, 900, 720, 540 };   // the last one is no scan-out: half of 1920x1080, see RM_ROOM
static const uint16_t g_rm_scanout[RM_NTAKEN + 1] = { 1890, 1800, 1620, 1440, 1260, 1080, 720, 720, 540 };
static void rm_share(int mode, uint32_t full_w, uint32_t full_h, uint32_t *w, uint32_t *h)
{
    const int so = g_is_neo > 0 && g_rm_full.so_h == full_h;   // the size goes to VideoOut
    const uint16_t *taken = so ? g_rm_scanout : g_rm_taken;
    static const uint8_t num[5] = { 0, 5, 3, 2, 1 }, den[5] = { 1, 6, 4, 3, 2 };
    uint32_t rows = full_h;
    if (full_h == 1080u) rows = so && mode && mode < RM_HALF ? 720u : (g_is_neo > 0 ? g_rm_pro_h : g_rm_base_h)[mode];
    else for (int m = 1, i = 0; m <= mode; m++) {
        const uint32_t want = full_h * num[m] / den[m];
        while (i < RM_NTAKEN && taken[i] >= rows) i++;
        while (i < RM_NTAKEN && taken[i] > want && taken[i] - want > want - (taken[i + 1] < want ? taken[i + 1] : want)) i++;
        rows = taken[i < RM_NTAKEN || (m == 4 && !so) ? i : RM_NTAKEN - 1];   // below 1280x720 only half the size, and that needs RM_ROOM
    }
    *h = mode ? rows : 0u;
    *w = full_h ? (*h * full_w / full_h + 4u) & ~7u : 0u;
}
// The tables for a game of this size. Unreal's percentage counts from the scan-out: a scene that is smaller already shrinks from there.
static void rm_sizes(const RmFull *f)
{
    static const uint8_t pct[5] = { 0, 83, 75, 67, 50 };
    g_rm_full = *f;
    for (int m = 1; m <= RM_HALF; m++) {
        uint32_t w, h;
        rm_share(m, f->w, f->h, &w, &h);
        g_rm_w[m] = (uint16_t)w; g_rm_h[m] = (uint16_t)h;
        g_rm_pct[m] = (uint8_t)(f->h < f->so_h ? (pct[m] * f->h + f->so_h / 2u) / f->so_h : pct[m]);
    }
}
// What the menu says of a size: "2560x1440 -> 4K". "" at 1920x1080: the row has its own words for that.
static const char *rm_pair(char *out, size_t cap, int mode)
{
    const RmFull *f = &g_rm_full;
    out[0] = 0;
    if (mode < 1 || mode > RM_HALF || (f->so_w == 1920u && f->so_h == 1080u && f->w == 1920u && f->h == 1080u)) return out;
    int n = snprintf(out, cap, "%ux%u -> ", g_rm_w[mode], g_rm_h[mode]);
    if (n > 0 && (size_t)n < cap) snprintf(out + n, cap - (size_t)n, f->so_w == 3840u && f->so_h == 2160u ? "4K" : "%ux%u", f->so_w, f->so_h);
    return out;
}
typedef struct {
    uint32_t list;                                // the executable's candidate list, 0 = a line written by hand
    char app[8];                                  // the game's version, for the menu before a scan
    int none;                                     // 1 = the search is over without a result
    int pick, ok;                                 // proven candidate (-1 none), modes it is proven at
    int open, mode, seen, again;                  // start in progress: candidate (-1 none), mode, 0 no frame yet / 1 frames /
                                                  // 2 they have stopped; starts in a row that ended without a verdict
    long long crash;                              // signature of the crash report when the mark was set
    int foreign;                                  // UNSCALE cannot undo the scaler of this game
    int crashed, left, retry;                     // crashed starts on trial since a size was proven; the last start's candidate had its verdict, no
                                                  // good, and stayed in the game (g_rm_left); RETRY in the launcher has moved the crash report to .prev
    int small, flat;                              // the code that asks for the size: its scene stays small on the screen; starts without effect, RM_FLATS end it
    int counts;                                   // written by a version that counts the crashes (2.38-beta5): "crashed" missing means none
    int ntried;
    struct { uint16_t k, why; } tried[RM_TRIED];
} RmRec;

static uint32_t rm_hash(const RsList *l, uintptr_t base)
{
    uint32_t h = fnv1a_bytes(2166136261u, &l->n, sizeof(l->n));
    for (uint32_t i = 0; i < l->n; i++) {
        uint32_t v[4] = { (uint32_t)(l->c[i].w - base), (uint32_t)(l->c[i].h - l->c[i].w), l->c[i].kind, l->c[i].h_val };
        h = fnv1a_bytes(h, v, sizeof(v));
    }
    return h ? h : 1u;
}
// The next word of the line in out, "" at its end.
static const char *rm_word(const char **s, char *out, size_t cap)
{
    const char *p = *s;
    size_t n = 0;
    while (*p == ' ') p++;
    for (; *p && *p != ' ' && *p != '\n' && *p != '\r'; p++) if (n + 1u < cap) out[n++] = *p;
    out[n] = 0;
    *s = p;
    return out;
}
static int rm_int(const char *s, int lo, int hi, int *v)   // 0 = no number, or outside lo..hi
{
    int neg = *s == '-', x = 0;
    s += neg;
    if (!*s) return 0;
    for (; *s; s++) {
        if (*s < '0' || *s > '9' || x > 99999) return 0;
        x = x * 10 + (*s - '0');
    }
    *v = neg ? -x : x;
    return *v >= lo && *v <= hi;
}
static int rm_tried_read(const char *s, RmRec *r)
{
    if (!strcmp(s, "-")) return 1;
    while (*s) {
        uint32_t k, why;
        if (r->ntried >= RM_TRIED || !(s = rs_num(s, &k)) || *s != ':' || !(s = rs_num(s + 1, &why)) || k >= RS_MAX || why > 31u) return 0;
        r->tried[r->ntried].k = (uint16_t)k;
        r->tried[r->ntried++].why = (uint16_t)why;
        if (*s == ',') s++;
        else if (*s) return 0;
    }
    return 1;
}
// One line at *s into r, *s behind it. 0 = not usable: damaged, another title's, or empty.
// Behind "end", where older versions do not read: "scaler" = the game enlarges the smaller scene itself, but not in the way UNSCALE
// (upscale.h) can undo, so the next starts leave it alone. It has to be the first word there. "crashed 2", "left", "retry", "small", "flat 2": see RmRec.
static int rm_read_line(const char **s, const char *title, RmRec *r)
{
    char k[12], v[160];
    int good = 1, named = 0, end = 0;
    memset(r, 0, sizeof(*r));
    r->pick = r->open = -1;
    while (good && !end && rm_word(s, k, sizeof(k))[0]) {
        if (!strcmp(k, "end")) { end = 1; continue; }
        rm_word(s, v, sizeof(v));
        if (!strcmp(k, "title")) { named = 1; good = !strcmp(v, title); }
        else if (!strcmp(k, "list")) {
            for (const char *p = v; *p && good; p++) {
                int d = *p >= '0' && *p <= '9' ? *p - '0' : *p >= 'a' && *p <= 'f' ? *p - 'a' + 10 : -1;
                good = d >= 0;
                r->list = r->list << 4 | (uint32_t)(d & 15);
            }
        } else if (!strcmp(k, "app")) snprintf(r->app, sizeof(r->app), "%.7s", strcmp(v, "-") ? v : "");
        else if (!strcmp(k, "none")) good = rm_int(v, 0, 1, &r->none);
        else if (!strcmp(k, "pick")) good = rm_int(v, -1, RS_MAX - 1, &r->pick);
        else if (!strcmp(k, "ok")) good = rm_int(v, 0, 63, &r->ok);
        else if (!strcmp(k, "open")) good = rm_int(v, -1, RS_MAX - 1, &r->open);
        else if (!strcmp(k, "mode")) good = rm_int(v, 0, RM_HALF, &r->mode);
        else if (!strcmp(k, "seen")) good = rm_int(v, 0, RM_NOEFF, &r->seen);
        else if (!strcmp(k, "again")) good = rm_int(v, 0, 99, &r->again);
        else if (!strcmp(k, "crash")) {
            for (const char *p = v; *p && good; p++) { good = *p >= '0' && *p <= '9'; r->crash = r->crash * 10 + (*p - '0'); }
        } else if (!strcmp(k, "tried")) good = rm_tried_read(v, r);
        else good = 0;
    }
    while (end && rm_word(s, k, sizeof(k))[0]) {
        if (!strcmp(k, "scaler")) r->foreign = 1;
        else if (!strcmp(k, "crashed")) rm_int(rm_word(s, v, sizeof(v)), 0, 99, &r->crashed);
        else if (!strcmp(k, "left")) r->left = 1;
        else if (!strcmp(k, "counts")) r->counts = 1;
        else if (!strcmp(k, "small")) r->small = 1;
        else if (!strcmp(k, "flat")) rm_int(rm_word(s, v, sizeof(v)), 0, 99, &r->flat);
        else if (!strcmp(k, "retry")) r->retry = 1;
    }
    while (**s && **s != '\n') (*s)++;
    if (**s) (*s)++;
    return good && (named ? end && r->list : r->pick >= 0);
}
static int rm_read(const char *s, const char *title, RmRec *rec)   // the usable lines, at most RM_LINES
{
    int n = 0;
    while (*s && n < RM_LINES) n += rm_read_line(&s, title, &rec[n]);
    return n;
}
static int rm_write(char *out, size_t cap, const char *title, const RmRec *rec, int n)
{
    size_t at = 0;
    for (int i = 0; i < n && at < cap; i++) {
        const RmRec *r = &rec[i];
        at += (size_t)snprintf(out + at, cap - at, "title %s list %08x app %s none %d pick %d ok %d open %d mode %d seen %d again %d crash %lld tried ",
                               title, r->list, r->app[0] ? r->app : "-", r->none, r->pick, r->ok, r->open, r->mode, r->seen, r->again, r->crash);
        for (int j = 0; j < r->ntried && at < cap; j++)
            at += (size_t)snprintf(out + at, cap - at, "%s%u:%u", j ? "," : "", r->tried[j].k, r->tried[j].why);
        if (at < cap) at += (size_t)snprintf(out + at, cap - at, "%s end%s", r->ntried ? "" : "-", r->foreign ? " scaler" : "");
        if (at < cap && r->crashed) at += (size_t)snprintf(out + at, cap - at, " crashed %d", r->crashed);
        if (at < cap && r->flat) at += (size_t)snprintf(out + at, cap - at, " flat %d", r->flat);
        if (at < cap) at += (size_t)snprintf(out + at, cap - at, "%s%s%s\n", r->small ? " small" : "", r->left ? " left" : "", r->counts ? " counts" : "");
    }
    return at < cap ? (int)at : 0;
}
// The record of this executable, moved to the front: a line written by hand, else its own, else a new one.
static RmRec *rm_take(RmRec *rec, int *n, uint32_t list)
{
    int own = -1, hand = -1;
    for (int i = *n - 1; i >= 0; i--) {
        if (rec[i].list == list) own = i;
        if (!rec[i].list) hand = i;
    }
    int at = hand >= 0 ? hand : own;
    RmRec r;
    if (at >= 0) r = rec[at];
    else {
        memset(&r, 0, sizeof(r));
        r.pick = r.open = -1;
        r.counts = 1;
        if (*n < RM_LINES) (*n)++;
        at = *n - 1;
    }
    r.list = list;
    memmove(&rec[1], &rec[0], (size_t)at * sizeof(r));
    rec[0] = r;
    for (int i = 1; i < *n; i++)   // the line the hand-written one replaces
        if (rec[i].list == list || !rec[i].list) { memmove(&rec[i], &rec[i + 1], (size_t)(*n - i - 1) * sizeof(r)); (*n)--; i--; }
    return &rec[0];
}
static int rm_why(const RmRec *r, int k)
{
    for (int i = 0; i < r->ntried; i++) if (r->tried[i].k == k) return r->tried[i].why;
    return 0;
}
static void rm_mark(RmRec *r, int k, int bit)
{
    int i = 0;
    while (i < r->ntried && r->tried[i].k != k) i++;
    if (i == RM_TRIED) return;
    if (i == r->ntried) { r->tried[i].k = (uint16_t)k; r->tried[i].why = 0; r->ntried++; }
    r->tried[i].why |= (uint16_t)(1 << bit);
}
// A candidate that died at 1280x720 is out for every size; one that died at a larger size only for that size. The code that
// reads Unreal's render scale is known to be the right place: there it was the size.
static int rm_is_reader(const RsList *l) { return l->n && l->c[0].kind >= RS_READER; }   // or another engine's rate
static int rm_same(int mode)   // the bits of the modes with the same rows: on a Pro two rows of the menu can be one size
{
    int b = 0;
    for (int m = 1; m <= RM_HALF; m++) if (g_rm_h[m] == g_rm_h[mode]) b |= 1 << m;
    return b;
}
static int rm_out(const RsList *l, int why, int mode) { return (why & (1 | (rm_is_reader(l) ? 0 : 1 << 3) | rm_same(mode))) != 0; }
static int rm_proven(const RmRec *r, int k, int mode) { return k >= 0 && k == r->pick && (r->ok & rm_same(mode)); }
static int rm_firm(const RmRec *r, int k, int mode) { return rm_proven(r, k, mode) && (r->ok & 1); }   // in the scene, not in a menu alone
// Ranking. In every game measured the pair in writable data was the right one when there was one; then the 8-byte immediate
// and the two immediates of a call's arguments (registers, close together); immediates stored into memory fill tables.
static int rm_rank(const RsCand *c)
{
    if (c->full) return 6;                                                 // a Pro: the scan-out, when the scene has a size of its own
    if (c->h_val != g_rs_full[c->full][1]) return 5;                       // 1088: a film's height
    if (c->kind == RS_DATA || c->kind == RS_QUAD) return c->prot & 2 ? 0 : 4;
    if (c->kind == RS_MOVABS) return 1;
    const uint8_t w = ((const uint8_t *)c->w)[-1], h = ((const uint8_t *)c->h)[-1];   // the byte in front of an immediate
    return (w & 0xF8u) == 0xB8u && (h & 0xF8u) == 0xB8u && llabs((intptr_t)c->h - (intptr_t)c->w) <= 14 ? 2 : 3;
}
// The candidate that is left for this mode, -1 = none.
static int rm_left(const RsList *l, const RmRec *r, int mode)
{
    if (r->pick >= 0) {
        int why = rm_why(r, r->pick);
        if ((r->ok & 0x1E) && mode < 3) why &= ~(1 << 3);   // it has worked at a size: what died at 1280x720 was that size
        return (uint32_t)r->pick < l->n && !rm_out(l, why, mode) ? r->pick : -1;
    }
    int out = 0, dead = 0, best = -1, rank = 99;
    for (int i = 0; i < r->ntried; i++) {
        if (!rm_out(l, r->tried[i].why, mode)) continue;
        out++;
        dead += (r->tried[i].why & 1) == 0;
    }
    if (out >= RM_MAX_TRIES || dead >= RM_MAX_DEAD) return -1;
    for (uint32_t k = 0; k < l->n; k++) {
        int q = rm_rank(&l->c[k]);
        if (q < rank && !rm_out(l, rm_why(r, (int)k), mode)) { rank = q; best = (int)k; }
    }
    return best;
}
// The one for a start: none when trials have crashed the game too often, but for a size that works in the scene.
static int rm_next(const RsList *l, const RmRec *r, int mode)
{
    return r->crashed >= RM_MAX_CRASHED && !rm_firm(r, r->pick, mode) ? -1 : rm_left(l, r, mode);
}
// May this start ask for half the size? Unreal's reader at once: the scan-out stays. See the top.
static int rm_half(const RsList *l, const RmRec *r)
{
    if (g_rm_full.so_w >= 2560u) return rm_next(l, r, RM_HALF) >= 0;   // a Pro: half of that is a size VideoOut takes
    return rm_next(l, r, RM_HALF) >= 0 && (rm_is_reader(l) || (r->pick >= 0 && (r->ok & RM_ROOM)));
}
static void rm_begin(RmRec *r, int k, int mode, long long crash)   // the mark, before anything is changed
{
    if (r->mode != mode) r->again = 0;
    r->open = k; r->mode = mode; r->seen = 0; r->crash = crash; r->left = 0;
}
// The mark of the start before this one. crash = there is a crash report the mark does not know.
enum { RM_CLOSED = 1, RM_AGAIN, RM_REFUSED };   // nothing wrong with it; once more; not used again at this size
static int rm_settle(RmRec *r, int crash, int *died)
{
    int k = r->open, proven = rm_proven(r, k, r->mode);
    const int early = !crash && !r->seen;   // the player has closed it, or it died without a word
    *died = k >= 0 && (crash || (r->seen != 1 && r->seen != RM_NOEFF));
    if (k < 0) return 0;
    r->open = -1;
    if (crash && !rm_firm(r, k, r->mode)) r->crashed++;
    if (!*died && (proven || r->seen == RM_NOEFF)) { r->again = 0; return RM_CLOSED; }
    // not proven: three starts in a row that show frames and end before the verdict are no accident either
    const int firm = rm_firm(r, k, r->mode);
    if (++r->again < (early ? proven ? 3 : 2 : firm ? 2 : *died ? 1 : 3)) return RM_AGAIN;
    r->again = 0;
    rm_mark(r, k, r->mode);
    if (proven && !firm) {   // only a menu was seen: nothing is left of that, and the other places get their turn
        r->ok &= ~(1 << r->mode);
        if (!(r->ok & 0x1E)) { r->pick = -1; r->ok = 0; }
    }
    return RM_REFUSED;
}
static int rm_forget(RmRec *r)   // another version of the plugin: what died gets another chance, "no effect" stays. 1 = something was forgotten
{
    int n = 0, dead = 0, was = r->none | (g_is_neo > 0 && r->ok);
    for (int i = 0; i < r->ntried; i++) dead += (r->tried[i].why & 0xE) && r->tried[i].k != r->pick;
    const int old = !r->counts && dead >= RM_MAX_CRASHED;   // 2.38-beta2 to beta4 wrote no count: two dead places are taken for two crashes, this once. RETRY asks again
    r->counts = 1;
    if (old) r->crashed = RM_MAX_CRASHED;
    if (r->crashed) {
        const int ok = g_is_neo > 0 && r->ok;
        if (ok) r->ok = 0;
        return old | ok;
    }
    r->left = 0;
    if (g_is_neo > 0) r->ok = 0;   // the place stays the pick; what a mode means there may have changed with the version, so the size is on trial once more
    for (int i = 0; i < r->ntried; i++) {
        was |= r->tried[i].why & ~1;
        if (r->tried[i].why & 1) { r->tried[n].k = r->tried[i].k; r->tried[n++].why = 1; }
    }
    r->ntried = n;
    r->none = 0;   // rm_choose sets it again when nothing is left
    return was != 0;
}
// so = the game's own scan-out; t = its main target in a frame of that many draws (0 = no scan of a frame yet)
static int rm_effect(int mode, uint32_t so_w, uint32_t so_h, uint32_t t_w, uint32_t t_h, uint32_t draws)
{
    uint32_t w, h;
    rm_share(mode, g_rm_full.so_w, g_rm_full.so_h, &w, &h);
    if (so_w - w > 15u || so_h - h > 15u) return 0;   // some games round the size up (810 -> 812 rows)
    return draws < 128u || (t_w <= so_w + 16u && t_h <= so_h + 16u);
}
// The scan-out is 1920x1080 as ever: the scene alone may have shrunk. Only a frame of the scene can tell, -1 = none seen yet.
// has = that frame drew into a target of the size asked for. A half size one or a bloom step can have it by chance, so the
// main target must not be larger.
static int rm_scene(int mode, uint32_t t_w, uint32_t t_h, uint32_t draws, int has)
{
    if (draws < 128u) return -1;
    return has && t_w <= g_rm_w[mode] + 16u && t_h <= g_rm_h[mode] + 16u;
}
// Half the size where the scan-out stays 1920x1080: s = the target of the frame with the most depth tested draws, -1 = no scene in it.
static int rm_scene_half(uint32_t s_w, uint32_t s_h, uint32_t zdraws)
{
    if (zdraws < RM_ZDRAWS) return -1;
    return s_w + 16u - g_rm_w[RM_HALF] <= 32u && s_h + 16u - g_rm_h[RM_HALF] <= 32u;
}
static void rm_verdict(RmRec *r, int k, int mode, int good, int seen)   // seen = its main target was measured
{
    if (!good) {
        r->open = -1; r->again = 0;
        if (mode != RM_HALF && r->pick == k && (r->ok & 1) && (r->ok & 0x1E & ~(1 << mode))) { r->ok &= ~(1 << mode); rm_mark(r, k, mode); return; }
        if (mode == RM_HALF) r->ok &= ~(1 << RM_HALF);
        else if (r->pick == k) { r->pick = -1; r->ok = 0; }
        rm_mark(r, k, mode == RM_HALF ? RM_HALF : 0);
        return;
    }
    // the scene has proven this place at another size, and at this one there was a menu only: not in the record yet
    if (!seen && r->pick == k && (r->ok & 1) && !rm_proven(r, k, mode)) { r->again = 0; return; }
    if (r->pick != k) { r->pick = k; r->ok = 0; }
    if (!(r->ok >> mode & 1)) r->again = 0;
    r->ok |= 1 << mode | (seen != 0);
    if (seen) r->crashed = 0;
    if (seen) r->flat = 0;
    r->open = k;   // the mark stays: a crash later in the game counts too
    r->none = 0;
    for (int i = 0; i < r->ntried; i++) if (r->tried[i].k == k) r->tried[i].why &= (uint16_t)~(1 | 1 << mode);
}
// "No effect" where the game's code asks for the size: the place is known to be the right one, so this was a scene that does not go by it, a
// menu with a scene in it for one. It counts for this start, which goes on looking; nothing is held against the place or the size.
// The changed percentage stays in the game, so the mark stays as well: a crash of the scene behind that menu is learnt (review of 2026-12-25:
// 12 crashes in 12 starts without it).
static void rm_unseen(RmRec *r, int k, int mode)
{
    r->open = k; r->seen = RM_NOEFF; r->again = 0;
    if (r->pick != k) return;
    r->ok &= ~(1 << mode);
    if (!(r->ok & 0x1E)) r->pick = -1, r->ok = 0;
}
// The code that asks for the size is the right place and still no use: out at every size, as "no effect" is for any other place. There is only this one,
// so the player's "once more" has to take the mark back (rm_again).
static void rm_useless(RmRec *r, int k)
{
    rm_mark(r, k, 0);
    r->open = r->pick = -1; r->ok = r->again = 0; r->none = 1;
}
static int rm_again(RmRec *r)   // 1 = there was something to forget
{
    int n = 0;
    if (!r->small && !r->flat) return 0;
    for (int i = 0; i < r->ntried; i++) {
        r->tried[i].why &= (uint16_t)~1;
        if (r->tried[i].why) r->tried[n++] = r->tried[i];
    }
    r->ntried = n;
    r->small = r->flat = r->none = 0;
    return 1;
}
// What the menu says when a start at this mode has no candidate: OPT_RM_NOSIZE = another size is still possible, OPT_RM_CRASHED = it would be, but
// for the crashes.
static int rm_over(const RsList *l, const RmRec *r)
{
    for (int m = 1; m <= 3; m++) if (rm_left(l, r, m) >= 0) return r->crashed >= RM_MAX_CRASHED ? OPT_RM_CRASHED : OPT_RM_NOSIZE;
    return OPT_RM_NONE;
}
// A PS4 PRO. Its games put out 4K, 1800p, 1440p or 1080p, some by the console's video setting, and many draw a smaller or a half as
// wide scene behind it. So a start with a mode chosen and nothing known changes nothing: it notes the scan-out and the scene
// (LOG_DIR/rmsize-<TITLE>.txt), and the next start shares that. The scene is the target with the most depth tested draws, the largest
// one of RM_LEARN frames, since some games make it smaller when they are late. How the cases are told apart:
//   the scene as large as the scan-out                    one full size, as on the base console
//   smaller, or larger, or half as wide (checkerboard)    the shares count from the scene; its pair is looked for first, then the scan-out's
#define RM_LEARN 5u
#define RM_LEARN_S 120u          // no scene in this many seconds of play: the row stops saying "testing", the search goes on
static int rm_size_read(const char *s, RmFull *f)   // "3840x2160 1920x2160 end"
{
    uint32_t v[4];
    for (int i = 0; i < 4; i++) {
        if (!(s = rs_num(s, &v[i])) || v[i] < 640u >> (i & 1) || v[i] > 4096u || (!(i & 1) && *s++ != 'x')) return 0;
    }
    if (strncmp(s, " end", 4)) return 0;
    *f = (RmFull){ (uint16_t)v[0], (uint16_t)v[1], (uint16_t)v[2], (uint16_t)v[3] };
    return 1;
}
typedef struct { uint32_t n, scan, so_w, so_h, w, h; } RmLearn;
// One look a second: so = the registered scan-out, s = the scene of the last walked frame. 1 = *f is known.
static int rm_learn(RmLearn *l, uint32_t so_w, uint32_t so_h, uint32_t s_w, uint32_t s_h, uint32_t zdraws, uint32_t scan, RmFull *f)
{
    if (!so_w || so_w != l->so_w || so_h != l->so_h) { memset(l, 0, sizeof(*l)); l->so_w = so_w; l->so_h = so_h; l->scan = scan; return 0; }
    if (scan == l->scan || zdraws < RM_ZDRAWS || s_w < 640u || s_h < 360u) return 0;
    l->scan = scan;
    if (s_w * s_h > l->w * l->h) { l->w = s_w; l->h = s_h; }
    if (++l->n < RM_LEARN) return 0;
    const int same = l->w + 16u - so_w <= 32u && l->h + 16u - so_h <= 32u;   // the viewport of some games is a few lines off
    *f = (RmFull){ (uint16_t)so_w, (uint16_t)so_h, (uint16_t)(same ? so_w : l->w), (uint16_t)(same ? so_h : l->h) };
    return 1;
}
// Is this scan-out one the start can have: the game's own, or the one a changed place asks for?
static int rm_so_fits(int mode, uint32_t so_w, uint32_t so_h)
{
    uint32_t w, h;
    if (so_w == g_rm_full.so_w && so_h - g_rm_full.so_h < 16u) return 1;
    rm_share(mode, g_rm_full.so_w, g_rm_full.so_h, &w, &h);
    return so_w - w <= 15u && so_h - h <= 15u;
}
/* end rmode core */

static struct {
    RmRec rec[RM_LINES];
    int n;
    RmRec *r;        // the record of this executable (rec[0]), 0 = no scan at this start
    int k, mode;     // changed at this start: candidate (-1 none) and mode; mode also when there was no candidate
    int want;        // the mode of the menu at this start: 4 while mode is 3 = half is not possible, or not known yet
    int room;        // that is known now
    int st;          // OPT_RM_*, decided at this start; 0 = nothing decided
    int result;      // the verdict so far, -1 = none
    int last, same;  // what the measurements say, and for how many seconds
    uint32_t from;   // the scan they began with
    int sure;        // the verdict has seen the scene
    int small;       // gv_scene_small: no measurement of the targets takes that back
    int flat_s, flat;                // rm_flat: seconds of the scene without effect; this trial has counted
    uint32_t flat_n, flat_scan, flat_flips;   // scans of it; the last one; the flips a second ago
    BetaWatch watch;
    int memo;        // rm_memo has looked
    int asked;       // rm_size_note has looked for the note of an earlier start
    uint32_t learn_s, learn_flips;   // seconds it has watched the running game for its scene; the flips at the last one
} g_rm = { .k = -1, .result = -1, .last = -1 };

static int g_uns_auto;               // upscale.h: this start draws a scene of 1280x720 and the scan-out may stay 1920x1080
static volatile int g_uns_verdict;   // ... what it has seen: 1 = the game enlarges it in the known way, 2 = in another one
// The record has more than one thread now: the io thread once a second, the black watch and the restart from the menu, and the game's own
// thread in rm_refused. Whoever changes it or writes the file holds this. 0 = somebody else has it, after ms milliseconds.
static volatile uint32_t g_rm_lock;
static int rm_lock(int ms)
{
    for (; __atomic_exchange_n(&g_rm_lock, 1u, __ATOMIC_ACQUIRE); ms--) {
        if (ms <= 0) return 0;
        sceKernelUsleep(1000);
    }
    return 1;
}
static void rm_unlock(void) { __atomic_store_n(&g_rm_lock, 0u, __ATOMIC_RELEASE); }
static int rm_save(void)   // 1 = on the disk
{
    static char p[64], tmp[72], t[RM_TEXT];
    snprintf(p, sizeof(p), LOG_DIR "/rmode-%s.txt", g_title_id);
    snprintf(tmp, sizeof(tmp), "%s.tmp", p);
    int n = rm_write(t, sizeof(t), g_title_id, g_rm.rec, g_rm.n);
    int fd = n > 0 ? sceKernelOpen(tmp, 0x601 /*O_WRONLY|O_CREAT|O_TRUNC*/, 0666) : -1;
    if (fd < 0) return 0;
    long w = (long)sceKernelWrite(fd, t, (size_t)n);
    sceKernelFsync(fd);   // a hang may need the power switch: the mark has to be there after it
    sceKernelClose(fd);
    return w == n && sceKernelRename(tmp, p) >= 0;
}
static long long rm_crash_sig_of(const char *ext)   // ".prev.txt": RETRY in the launcher has moved it there, with its time and size
{
    static char p[64];
    static Ps4Stat st;
    snprintf(p, sizeof(p), LOG_DIR "/crash-%s%s", g_title_id, ext);
    int rc = ps4_stat(p, &st);
    return beta_crash_sig(rc == 0, rc == 0 ? (long long)st.st_mtim.tv_sec : 0, rc == 0 ? (long long)st.st_size : 0);
}
static long long rm_crash_sig(void) { return rm_crash_sig_of(".txt"); }
// ... its strikes as well (main.c: pro_cls, pro_try, late60, camvec) and the count of the pad hook. A strike says "armed" until a crash or
// the watchdog has put its own word there; those stay. Whether it is the last start's or an older one is not known: one forgiven too many
// costs a try that is guarded again, one too few keeps a game on the older engine, or without, for the whole version.
static void rm_unstrike(void)
{
    static const char *const k_name[] = { "pro_cls-%s.strike", "pro_try-%s.strike", "late60-%s.strike", "camvec-%s.strike", "pad-%s.txt" };
    static char p[64], f[40], t[96];
    for (int i = 0; i < 5; i++) {
        snprintf(f, sizeof(f), LOG_DIR "/%s", k_name[i]);
        snprintf(p, sizeof(p), f, g_title_id);
        if (!mem_read_text(p, t, sizeof(t))) continue;
        const int two = i == 3 && strstr(t, " 2") != NULL;   // camvec counts, and 2 is off
        if (i < 2 ? !strncmp(t, "armed", 5) : i < 4 || (strstr(t, "none 0") && !strstr(t, "tries -"))) {   // "tries -1": the hook has held
            sceKernelUnlink(p);
            const int fd = two ? sceKernelOpen(p, 0x601 /*O_WRONLY|O_CREAT|O_TRUNC*/, 0666) : -1;
            if (fd >= 0) { sceKernelWrite(fd, "camvec 1\n", 9); sceKernelClose(fd); }
            STAGE("RENDER MODE: %s of that start is taken back", p);
        }
        if (!i) i = 1;   // with a classic strike there the last start was a classic one, or none at all: the canvas' is older
    }
}
// The last start died of a changed constant: what the other self-healers would blame on frame generation is taken back
// before they read it (the crash handler wrote nothing for them, RM_TRYING).
static void rm_blame(void)
{
    static char p[64], t[512];
    g_rm_blamed = 1;
    safe_marker(2);
    rm_unstrike();
    snprintf(p, sizeof(p), LOG_DIR "/betaexp-%s.ini", g_title_id);
    if (mem_read_text(p, t, sizeof(t))) {
        beta_exp_parse(t, &g_bx);
        g_bx.exp = 0;   // as a start without the beta defaults: not judged
        beta_exp_write();
    }
    static Ps4Stat st;
    snprintf(p, sizeof(p), LOG_DIR "/crash-%s.txt", g_title_id);
    if (ps4_stat(p, &st) != 0) return;
    long long counted = 0;
    snprintf(p, sizeof(p), LOG_DIR "/memstrike-%s.ini", g_title_id);
    uint32_t struck = mem_read_text(p, t, sizeof(t)) ? mem_strike_parse(t, &counted) : 0u;
    int n = mem_strike_format(t, sizeof(t), struck, (long long)st.st_mtim.tv_sec), fd = sceKernelOpen(p, 0x601, 0666);
    if (fd < 0) return;
    if (n > 0) sceKernelWrite(fd, t, (size_t)n < sizeof(t) ? (size_t)n : sizeof(t) - 1u);
    sceKernelClose(fd);
}
static int g_rm_sized;   // a Pro: the size is known (rm_known), or was noted in this start
static int rm_ready(void) { return g_is_neo <= 0 || g_rm_sized == 1; }
static void rm_size_path(char *p, size_t cap) { snprintf(p, cap, LOG_DIR "/rmsize-%s.txt", g_title_id); }
static int rm_known(void)   // rs_boot on a Pro: the size an earlier start has noted
{
    static char p[64], t[64];
    RmFull f;
    rm_size_path(p, sizeof(p));
    if (!mem_read_text(p, t, sizeof(t)) || !rm_size_read(t, &f)) { STAGE("RENDER MODE: PS4 Pro, the game's size is not known yet: this start notes it"); return 0; }
    rm_sizes(&f);
    const int same = f.w == f.so_w && f.h == f.so_h;
    g_rs_full[0][0] = f.w; g_rs_full[0][1] = f.h;
    g_rs_full[1][0] = same ? 0 : f.so_w; g_rs_full[1][1] = same ? 0 : f.so_h;
    g_rm_sized = 1;
    STAGE("RENDER MODE: PS4 Pro, scan-out %ux%u, scene %ux%u", f.so_w, f.so_h, f.w, f.h);
    return 1;
}
static void rm_size_note(void)   // io thread, once a second, a Pro start that knows no size and has a mode chosen
{
    static RmLearn l;
    char p[64], t[48];
    uint32_t w = 0, h = 0;
    const uint32_t z = gv_scene_target(&w, &h);
    RmFull f;
    const uint32_t flips = g_flips + g_vo_submit_flips;
    if (flips >= RM_FLIPS && flips != g_rm.learn_flips && g_rm.learn_s < RM_LEARN_S) g_rm.learn_s++;
    g_rm.learn_flips = flips;
    if (!g_rm.asked && g_ups.own_w) {   // the mode was off at this start, so rm_known has not looked
        static char old[64];
        g_rm.asked = 1;
        rm_size_path(p, sizeof(p));
        if (mem_read_text(p, old, sizeof(old)) && rm_size_read(old, &f) && f.so_w == g_ups.own_w && f.so_h == g_ups.own_h) {
            rm_sizes(&f);
            g_rm_sized = 2;
            lg("RENDER MODE: PS4 Pro, scan-out %ux%u, scene %ux%u: noted before, the next start uses it\n", f.so_w, f.so_h, f.w, f.h);
            return;
        }
    }
    if (!rm_learn(&l, g_ups.own_w, g_ups.own_h, w, h, z, gv_target_scans(), &f)) return;
    rm_size_path(p, sizeof(p));
    const int n = snprintf(t, sizeof(t), "%ux%u %ux%u end\n", f.so_w, f.so_h, f.w, f.h), fd = sceKernelOpen(p, 0x601, 0666);
    if (fd >= 0) { sceKernelWrite(fd, t, (size_t)n); sceKernelClose(fd); }
    rm_sizes(&f);   // for the words of the row
    g_rm_sized = 2;
    lg("RENDER MODE: PS4 Pro, scan-out %ux%u, scene %ux%u: noted, the next start uses it\n", f.so_w, f.so_h, f.w, f.h);
}
static int g_rm_excused;   // uncap_auto.h, just before: the last start died of a change on trial there, so a proven size is not blamed
// plugin_load, before the first self-healer reads its marks. No record: one refused open.
static void rm_last_start(void)
{
    static char p[64], t[RM_TEXT];
    snprintf(p, sizeof(p), LOG_DIR "/rmode-%s.txt", g_title_id);
    if (!mem_read_text(p, t, sizeof(t))) return;
    g_rm.n = rm_read(t, g_title_id, g_rm.rec);
    int forgot = 0, stamped = 0;
    for (int i = 0; i < g_rm.n && g_title_upgraded; i++) stamped += !g_rm.rec[i].counts, forgot += rm_forget(&g_rm.rec[i]);
    if (forgot) { STAGE("RENDER MODE: another version of the plugin: sizes that ended without a crash may be tried again, what crashed stays off"); rm_save(); }
    else if (stamped) rm_save();
    for (int i = 0; i < g_rm.n; i++) {
        RmRec *r = &g_rm.rec[i];
        const long long sig = rm_crash_sig_of(r->retry ? ".prev.txt" : ".txt");
        int k = r->open, proven = rm_proven(r, k, r->mode), seen = r->seen, crash = sig && sig != r->crash, died;
        if (g_rm_excused && proven) { crash = 0; r->seen = 1; }
        proven = rm_firm(r, k, r->mode);
        int s = rm_settle(r, crash, &died);
        const int left = r->left, again = r->retry || (!g_cfg.render_mode && r->crashed >= RM_MAX_CRASHED);
        if (left && crash && !g_rm_excused) { r->crashed++; rm_blame(); }   // its candidate has a mark already, and the crash is the trial's all the same (RM_TRYING)
        if (again) r->crashed = 0;
        if (!g_cfg.render_mode && rm_again(r)) { STAGE("RENDER MODE: switched off -> the next size chosen is tried again"); rm_save(); }
        r->left = r->retry = 0;
        if (left || again) {
            STAGE("RENDER MODE: %s, crashed trials: %d of %d", again ? "asked again" : crash ? "the last start crashed with a size that had no effect or was refused" : "the last start ended without a crash report", r->crashed, RM_MAX_CRASHED);
            rm_save();
        }
        if (!s) continue;
        STAGE("RENDER MODE: the last start at %ux%u with candidate %d (%s): %s%s -> %s", g_rm_w[r->mode], g_rm_h[r->mode], k,
              proven ? "proven" : "no verdict yet", seen == 0 ? "ended before a frame" : seen == 1 ? "frames shown" : seen == RM_NOEFF ? "no effect so far" : seen == 2 ? "frames had stopped" : "no frame for 40 s",
              crash ? ", crash report" : "", s == RM_CLOSED ? "kept" : s == RM_AGAIN ? "one more try" : "not used again at this size");
        if (died && !proven) rm_blame();
        rm_save();
    }
}
// rs_boot, after the scan: the candidate of this start as the command "set <n> <w>x<h>", or nothing.
static void rm_choose(uintptr_t base)
{
    int had = g_rm.n, m = g_cfg.render_mode;
    RmRec *r = g_rm.r = rm_take(g_rm.rec, &g_rm.n, rm_hash(&g_rs, base));
    g_rm.want = m;
    if (m == RM_HALF && !rm_half(&g_rs, r)) m = RM_HALF - 1;
    g_rm.mode = m;
    snprintf(r->app, sizeof(r->app), "%.7s", gv_appver());
    int k = rm_next(&g_rs, r, m);
    if (g_is_neo > 0 && !rm_is_reader(&g_rs) && g_rm_h[m] >= g_rm_full.h) k = -1;   // 1280x720: there is no smaller size
    if (k < 0) {
        g_rm.st = rm_over(&g_rs, r);
        STAGE("RENDER MODE: %ux%u: no candidate left of %u (%d tried, pick %d, crashed trials %d of %d) -> the game stays as it is", g_rm_w[m], g_rm_h[m],
              g_rs.n, r->ntried, r->pick, r->crashed, RM_MAX_CRASHED);
        int none = g_rm.st == OPT_RM_NONE;
        if (g_rm.n != had || r->none != none) { r->none = none; rm_save(); }
        return;
    }
    int proven = rm_proven(r, k, m);
    rm_begin(r, k, m, rm_crash_sig());
    if (!rm_save()) {
        r->open = -1;
        STAGE("RENDER MODE: " LOG_DIR "/rmode-%s.txt cannot be written, so the game stays as it is", g_title_id);
        return;
    }
    g_rm.k = k;
    g_rm.st = proven ? OPT_RM_ON : OPT_RM_TRY;
    g_rm_trying = !proven;
    g_uns_auto = proven && m == 3 && g_is_neo <= 0 && !r->foreign && (!rm_is_reader(&g_rs) || g_rs.c[0].kind == RS_RATIO);   // a percentage gives no 1280x720
    if (rm_is_reader(&g_rs)) {
        STAGE("RENDER MODE: %u%% where the game reads its %s (%s)", g_rm_pct[m], g_rs.c[0].kind == RS_RATE ? "render rate" : g_rs.c[0].kind == RS_RATIO ? "number in the list of ratios" : "r.ScreenPercentage", proven ? "proven" : "on trial");
        return;
    }
    g_ups_auto = 1;
    g_rs_cmd.mode = 3; g_rs_cmd.nset = 1; g_rs_cmd.set[0] = (uint16_t)k;
    rm_share(m, g_rs_full[g_rs.c[k].full][0], g_rs_full[g_rs.c[k].full][1], &g_rs_cmd.w, &g_rs_cmd.h);
    STAGE("RENDER MODE: %ux%u with candidate %d of %u (%s)", g_rs_cmd.w, g_rs_cmd.h, k, g_rs.n, proven ? "proven" : "on trial");
}
static int rm_reader_list(void)   // the readers as a list of one candidate, 0 = none
{
    if (!g_us.n || !g_us.room || g_us.dropped) return 0;
    memset(&g_rs, 0, sizeof(g_rs));
    g_rs.n = 1;
    g_rs.c[0].w = g_us.at[0]; g_rs.c[0].h = g_us.room; g_rs.c[0].h_val = g_us.n; g_rs.c[0].kind = RS_READER;
    return 1;
}
// rs_boot, Unreal 4. 1 = the record has decided: the code reads this mode's percentage now, or the game stays as it is.
static int rm_reader(const OrbisKernelModuleInfo *mi)
{
    us_scan(mi);
    const uintptr_t base = (uintptr_t)mi->segmentInfo[0].address;
    if (!rm_reader_list()) return 0;
    rm_choose(base);
    if (g_rm.k < 0 || us_write(&g_us, g_rm_pct[g_rm.mode], g_us_prot)) { g_us_by = g_rm.k >= 0; return 1; }
    STAGE("RENDER MODE: the code that reads r.ScreenPercentage cannot be changed");
    g_rm.r->open = -1;   // no fault of the size
    rm_save();
    g_rm.k = -1; g_rm.st = 0; g_rm_trying = 0;
    return 0;
}
static int rm_rate_list(const OrbisKernelModuleInfo *mi)
{
    if (!rr_scan()) return 0;
    memset(&g_rs, 0, sizeof(g_rs));
    g_rs.n = 1;
    g_rs.c[0].w = g_rr.ptr; g_rs.c[0].h = g_rr.ptr + g_rr.field; g_rs.c[0].kind = RS_RATE;
    return 1;
}
// rs_boot, not Unreal: 1 = the game asks for a rate. The object with it is made later: rm_live writes it.
static int rm_rate(const OrbisKernelModuleInfo *mi)
{
    if (!rm_rate_list(mi)) return 0;
    rm_choose((uintptr_t)mi->segmentInfo[0].address);
    g_us_by = 3;
    return 1;
}
// rs_boot, neither of the two: 1 = the game has a list of ratios. Its code gets the number before it runs, so there is nothing live.
static int rm_ratio(const OrbisKernelModuleInfo *mi)
{
    if (!rq_scan()) return 0;
    memset(&g_rs, 0, sizeof(g_rs));
    g_rs.n = 1;
    g_rs.c[0].w = g_rq.put; g_rs.c[0].h = g_rq.boot; g_rs.c[0].kind = RS_RATIO;
    rm_choose((uintptr_t)mi->segmentInfo[0].address);
    if (g_rm.k < 0 || rq_write(&g_rq, g_rm.mode, mi->segmentInfo[0].prot)) return 1;
    STAGE("RENDER MODE: the code that applies the ratio cannot be changed");
    g_rm.r->open = -1;   // no fault of the size
    rm_save();
    g_rm.k = -1; g_rm.st = 0; g_rm_trying = 0;
    return 1;
}
static void rm_result(int good, int seen)
{
    RmRec *r = g_rm.r;
    g_rm.result = good;
    const int unseen = !good && rm_is_reader(&g_rs) && g_rm.mode != RM_HALF;   // half: the next start goes to 1280x720
    if (good && r->seen == RM_NOEFF) r->seen = 1;
    if (unseen) rm_unseen(r, g_rm.k, g_rm.mode);
    else rm_verdict(r, g_rm.k, g_rm.mode, good, seen);
    g_rm_trying = good && !rm_firm(r, g_rm.k, g_rm.mode);
    g_rm_left = !good;
    snprintf(r->app, sizeof(r->app), "%.7s", gv_appver());
    const int next = g_rm.mode == RM_HALF ? RM_HALF - 1 : g_rm.mode;   // after half the next start goes back to 1280x720
    g_rm.st = good ? OPT_RM_ON : unseen ? OPT_RM_UNSEEN : rm_next(&g_rs, r, next) >= 0 ? OPT_RM_NEXT : rm_over(&g_rs, r);
    r->none = g_rm.st == OPT_RM_NONE;
    r->left = !good && r->open < 0;
    rm_save();
}
// rs_boot: the bytes were not the ones the scan had seen, or their page did not open. The game is as it was.
static void rm_not_written(void)
{
    rm_result(0, 0);
    g_rm.k = -1; g_rm_left = g_rm.r->left = 0;
    rm_save();
    g_ups_auto = 0;
}
// A start at a smaller scan-out without memory for the 1080p buffers left classic-<TITLE>.auto (see the end of rm_io), and that
// start is over. The game is at 1920x1080 again, so the canvas gets it back from the next start on. A Pro: classic_memo_res_check.
static void rm_memo(void)
{
    char line[160], p[96];
    if (g_rm.memo || !g_rm.n || g_flips + g_vo_submit_flips < INJECT_AFTER_FLIPS || g_ups.own_w != UPS_OUT_W || g_ups.own_h != UPS_OUT_H) return;
    g_rm.memo = 1;
    if (!classic_memo_read(line, sizeof(line)) || strncmp(line, "CANVAS RES", 10) || strstr(line, " 1920x1080 ")) return;
    classic_memo_path(p, sizeof(p));
    sceKernelUnlink(p);
    lg("RENDER MODE: the game draws 1920x1080 again -> classic-%s.auto (%s) deleted\n", g_title_id, line);
}
// io thread, once a second
static int rm_dark(void) { return g_rm.k >= 0 && g_rm.r && g_rm.r->open >= 0 && !g_rm.r->seen; }   // no frame of this start has been seen yet (black_watch.h)
static void rm_black(void) { if (!rm_lock(200)) return; g_rm.r->seen = 3; rm_save(); rm_unlock(); }
// The game thread, in the RegisterBuffers hook: VideoOut does not take the size (0x80290005), and most games die of that at once. The mark is
// written now, so that it does not hang on a crash report. A picture that is not 16:9 comes from a place that sizes one half of it
// (checkerboard): wrong at every size. Else it was this size. The code that reads a percentage leaves the scan-out alone.
// It is also the end of the trial: a game that lives on has asked for the size, and the verdict of rm_io would call that "works".
static void rm_refused(uint32_t w, uint32_t h)
{
    if (g_rm.k < 0 || !g_rm.r || rm_is_reader(&g_rs) || !rm_lock(200)) return;
    RmRec *r = g_rm.r;
    const int k = g_rm.k;
    // Some games register twice, the second time seconds later. Once frames were shown, only the very size this start has asked for is ours.
    const int own = w == g_rm_full.so_w && h >= g_rm_full.so_h && h - g_rm_full.so_h < 16u;   // the size it has without us
    if (k >= 0 && r->open >= 0 && !own && !rm_proven(r, k, g_rm.mode) && (rm_dark() || (h >= g_rs_cmd.h && h - g_rs_cmd.h < 16u))) {
        const uint32_t rows = w / 16u * 9u;
        const int half = w % 16u || h < rows || h - rows > 15u;   // 2144x1208 is 2144x1206 with its rows rounded up
        for (int m = 1; m <= RM_HALF; m++) if (half || m == g_rm.mode) rm_mark(r, k, m);
        r->open = -1; r->again = 0;
        g_rm.k = -1; g_rm.result = 0;
        g_rm_trying = 0; g_rm_left = 1;   // RM_TRYING: the crash that may follow adapts nothing
        g_rm.st = rm_next(&g_rs, r, g_rm.mode) >= 0 ? OPT_RM_NEXT : rm_over(&g_rs, r);
        r->none = g_rm.st == OPT_RM_NONE;
        r->left = 1;
        const int kept = rm_save();
        STAGE("RENDER MODE: VideoOut does not take %ux%u: candidate %d is not used again %s%s", w, h, k, half ? "at any size" : "at this size",
              kept ? "" : " (the record could not be written)");
    }
    rm_unlock();
}
static int rm_change(int m);
// The code that asks for the size gives the game its own again, in the running game: what rm_live does for "off", but the row stays and the record
// says why. Whoever asks for the list of ratios has made its targets already: that one goes on until the game ends.
static void rm_back(void)
{
    RmRec *r = g_rm.r;
    const int ratio = g_rs.c[0].kind == RS_RATIO;
    rm_useless(r, g_rm.k);
    if (ratio) {
        g_rm.result = 0; g_rm.small = 1; g_rm.st = OPT_RM_NONE; g_rm_trying = 0;
        r->left = g_rm_left = 1;   // a crash from here on is still its own
        rm_save();
        return;
    }
    // The pointers are asked all or none, and one of code that has not run is empty: then the finished object of the variable tells. Neither of them: no number
    // is made up (100 is not what every game has: 71 on a Pro). rm_live goes on asking, and the next start is the game's own in any case
    if (g_us_by == 1 && !g_us_game && !(g_us_game = us_game(&g_us, g_us_own, vcfg_va_readable))) g_us_game = rs_ue_value(&g_rs_ue, vcfg_va_readable);
    rm_change(g_rm.want);
    g_rm_left = g_us_by == 1 && !g_us_game;
    if (g_rm_left) { r->left = 1; rm_save(); }
}
// Is there a target of the size that the changed number makes of the game's? On a Pro the sizes of the modes are those VideoOut takes, and the percentage
// is rounded: 53 percent of 3840x2160 gave 2036x1144 where the verdict asks for 1920x1080 (CUSA07187, and 47 percent 1805x1016 in CUSA37522; players' logs of
// 2.38-beta5). That "no effect" is wrong: nothing is counted.
static int rm_follows(void)
{
    const int kind = g_rs.c[0].kind, ratio = kind == RS_RATIO;
    const float s = kind == RS_READER ? us_float(g_rm_pct[g_rm.mode]) / 100.0f : kind == RS_RATE && g_rr_put > 0.0f ? g_rr_put : rr_share(g_rm.mode);
    const uint32_t w = ratio ? g_rm_full.w : g_rm_full.so_w, h = ratio ? g_rm_full.h : g_rm_full.so_h;
    return gv_has_target((uint32_t)((float)w * s + 0.5f), (uint32_t)((float)h * s + 0.5f));
}
// "No effect" stands, and it is the scene that says so: depth tested draws, our menu closed, the game running. Once per trial
static int rm_flat(uint32_t flips)   // 1 = this trial counts now
{
    uint32_t w, h;
    const uint32_t scans = gv_target_scans(), was = g_rm.flat_flips;
    g_rm.flat_flips = flips;
    if (g_rm.flat || g_rm.small || g_rm.result != 0 || g_rm.mode == RM_HALF || flips == was || g_menu_open) return 0;
    if (gv_main_target(&w, &h) < 128u || gv_scene_target(&w, &h) < RM_ZDRAWS || rm_follows()) return 0;
    g_rm.flat_n += scans != g_rm.flat_scan;
    g_rm.flat_scan = scans;
    if (++g_rm.flat_s < RM_FLAT_S || g_rm.flat_n < RM_FLAT_SCANS) return 0;
    return g_rm.flat = 1;
}
static void rm_io_step(void)
{
    RmRec *r = g_rm.r;
    if (g_is_neo > 0 && !g_rm_sized && g_cfg.render_mode > 0 && !g_rs_file) rm_size_note();
    if (r && !g_cfg.render_mode && r->crashed >= RM_MAX_CRASHED) {   // switched off by the player: the next choice of a size asks again
        r->crashed = 0;
        rm_save();
        lg("RENDER MODE: switched off -> the next size chosen is tried again\n");
    }
    if (r && !g_cfg.render_mode && rm_again(r)) {
        rm_save();
        lg("RENDER MODE: switched off -> the next size chosen is tried again\n");
    }
    if (g_rm.k < 0) { rm_memo(); return; }
    if (g_uns_auto && g_uns_verdict == 2 && !r->foreign) {
        r->foreign = 1;
        rm_save();
        lg("RENDER MODE: the way this game enlarges its scene cannot be undone: the next starts only sharpen its picture\n");
    }
    if (g_is_neo > 0 && g_rm.result < 0 && g_ups.own_w && !rm_so_fits(g_rm.mode, g_ups.own_w, g_ups.own_h)) {   // another video setting: the note is old
        char p[64];
        rm_size_path(p, sizeof(p));
        sceKernelUnlink(p);
        lg("RENDER MODE: PS4 Pro, the game puts out %ux%u now, not %ux%u: the next start notes it anew\n", g_ups.own_w, g_ups.own_h, g_rm_full.so_w, g_rm_full.so_h);
        if (r->open >= 0) { r->open = -1; r->again = 0; rm_save(); }
        g_rm.k = -1; g_rm.st = 0; g_rm.want = 0; g_rm_trying = 0;
        return;
    }
    uint32_t flips = g_flips + g_vo_submit_flips;
    const int firm = rm_firm(r, g_rm.k, g_rm.mode);
    if (r->open >= 0 && r->seen != RM_NOEFF) g_rm_trying = !firm;   // whose fault a crash is. plugin_load has asked it already (uncap_auto.h), for a menu's verdict: no trial
    if (flips < INJECT_AFTER_FLIPS) return;
    if (r->open >= 0 && r->seen != RM_NOEFF && (g_rm.result < 0 || !firm)) {   // a hang leaves no crash report
        int was = r->seen, s = beta_watch_tick(&g_rm.watch, flips);
        if (s == 1) r->seen = 2;
        else if (!was || was == 3 || s == 0) r->seen = 1;
        if (r->seen != was) rm_save();
        if (r->seen == 2) return;
    }
#ifdef GV_HAS_SCENE_SMALL
    // The scan-out is 1920x1080 as ever and the scene alone is smaller: that is a success only where the game enlarges it. CUSA07408 on a PS4 Pro shows
    // 1280x720 in the corner (Discord, 31.12.2026), and rm_scene had called it "works". The place is not used again at any size, also one that was proven so
    const int reader = rm_is_reader(&g_rs), alike = flips >= RM_FLIPS && g_ups.own_w == g_rm_full.so_w && g_ups.own_h - g_rm_full.so_h < 16u;
    // The same with r.ScreenPercentage at 75 (an Unreal title at 1920x1080, a player's photo, 2.1.2027). These engines draw into targets that can be larger than the
    // scene and enlarge a part of them, so there only the draw on the display buffer itself counts
    if (reader && alike && !g_rm.small && gv_scene_small() > 1) {
        lg("RENDER MODE: %ux%u: the game shows the scene as small as it is -> its own size again\n", g_rm_w[g_rm.mode], g_rm_h[g_rm.mode]);
        r->small = 1;
        rm_back();
        return;
    }
    if (!reader && alike && g_rm.result != 0 && gv_scene_small()) {
        if (r->pick == g_rm.k) r->ok = 0;
        rm_result(0, 1);
        g_rm.small = 1;
        lg("RENDER MODE: candidate %d at %ux%u: the game shows the scene as small as it is -> not used\n", g_rm.k, g_rm_w[g_rm.mode], g_rm_h[g_rm.mode]);
    }
#endif
    // the main target of a loading picture or a menu may come first: the verdict can change until a proven one saw the scene's
    if (g_rm.small) { }   // seen: no target of the right size takes that back
    else if (flips >= RM_FLIPS && g_ups.own_w && !(rm_proven(r, g_rm.k, g_rm.mode) && (r->ok & 1))) {
        uint32_t w = 0, h = 0, draws = gv_main_target(&w, &h), scans = gv_target_scans();
        const int has = gv_has_target(g_rm_w[g_rm.mode], g_rm_h[g_rm.mode]), alone = g_ups.own_w == g_rm_full.so_w && g_ups.own_h - g_rm_full.so_h < 16u;
        int good = rm_is_reader(&g_rs) ? draws < 128u || has
                 : alone ? rm_scene(g_rm.mode, w, h, draws, has) : rm_effect(g_rm.mode, g_ups.own_w, g_ups.own_h, w, h, draws);
        if (g_rm.mode == RM_HALF && alone) { const uint32_t z = gv_scene_target(&w, &h); good = rm_scene_half(w, h, z); }
        if (good < 0 && !draws && flips >= 4u * RM_FLIPS) good = 0;   // no frame of this game is ever scanned
        const int now = good < 0 ? -1 : good * 2 + (draws >= 128u);
        if (now != g_rm.last || now < 0) { g_rm.same = 0; g_rm.from = scans; }
        g_rm.same++;
        g_rm.last = now;
        // where the scene alone decides, one scan is not enough
        if (now >= 0 && g_rm.same >= RM_SURE && (!alone || draws < 128u || scans != g_rm.from) &&
            (good || !alone || draws < 128u || scans - g_rm.from >= RM_NO_SCANS) && (good != g_rm.result || now == 3)) {
            rm_result(good, now == 3);
            g_rm.sure = draws >= 128u;
            lg("RENDER MODE: candidate %d at %ux%u: the game's scan-out %ux%u, main target %ux%u (%u draws) -> %s\n", g_rm.k,
               g_rm_w[g_rm.mode], g_rm_h[g_rm.mode], g_ups.own_w, g_ups.own_h, w, h, draws, good ? "works" : "no effect");
        }
    } else if (flips >= RM_FLIPS && g_ups.own_w && g_rm.result < 0) g_rm.result = 1;   // proven before: only a crash report counts from here
    if (rm_is_reader(&g_rs) && rm_flat(flips)) {
        r->flat++;
        lg("RENDER MODE: no effect on the scene for a minute, %d of %d%s\n", r->flat, RM_FLATS, r->flat < RM_FLATS ? "" : " -> its own size again");
        if (r->flat >= RM_FLATS) { rm_back(); return; }
        rm_save();
    }
    // Half was asked for and this start runs at 1280x720 for it: could it be shown? Where the scan-out is still 1920x1080, always.
    if (g_rm.want == RM_HALF && g_rm.mode != RM_HALF && !g_rm.room && flips >= RM_FLIPS && rm_proven(r, g_rm.k, g_rm.mode)) {
        const int room = g_ups.own_w == UPS_OUT_W || g_ups.half ? RM_ROOM : 0;
        g_rm.room = 1;
        lg("RENDER MODE: 960x540 %s\n", room ? "can be shown: the next start tries it" : "cannot be shown, no memory for buffers of 1280x720: the game stays at 1280x720");
        if ((r->ok & RM_ROOM) != room) { r->ok ^= RM_ROOM; rm_save(); }
    }
    // no memory for the 1080p buffers: the canvas refused the low scan-out and wrote classic-<TITLE>.auto. It serves this
    // mode, not the game at 1080p
    char line[16];
    if (g_ups.state < 0 && !g_cfg.render_mode && classic_memo_read(line, sizeof(line)) && !strncmp(line, "CANVAS RES", 10)) {
        char p[96];
        classic_memo_path(p, sizeof(p));
        sceKernelUnlink(p);
        lg("RENDER MODE: switched off -> classic-%s.auto (written at %ux%u) deleted\n", g_title_id, g_ups.own_w, g_ups.own_h);
    }
}
static void rm_io(void) { if (!rm_lock(0)) return; rm_io_step(); rm_unlock(); }   // the next second does it
// The running game gets the mode m, 0 = its own value. The mark is on the disk first, as at a start: a death costs this mode only.
static int rm_change(int m)   // 0 = not possible
{
    RmRec *r = g_rm.r;
    const int want = m;
    if (m == RM_HALF && !rm_half(&g_rs, r)) m = RM_HALF - 1;
    const int k = m ? rm_next(&g_rs, r, m) : -1, proven = rm_proven(r, k, m);
    if (k >= 0) rm_begin(r, k, m, rm_crash_sig());
    else { r->open = -1; r->again = r->left = 0; }
    const int saved = rm_save();
    if (!saved) r->open = -1;
    if (!saved && k >= 0) {
        STAGE("RENDER MODE: " LOG_DIR "/rmode-%s.txt cannot be written, so the game stays as it is", g_title_id);
        return 0;
    }
    // In front of the write: behind it the engine may throw the targets away that we still read
#ifdef GV_HAS_SCENE_CHANGED
    gv_scene_changed();
#endif
    if (g_us_by != 3 && k >= 0) {   // 3: rm_live writes it
        const float p = us_float(g_rm_pct[m]);
        if (!us_two(g_us_by == 1 ? g_us.room : (uintptr_t)g_us_own, p, p, g_us_by == 1 ? g_us_prot : 2)) { r->open = -1; rm_save(); return 0; }
        if (g_us_by == 2) us_point(&g_us, g_us_own);
    } else if (g_us_by == 2) us_point(&g_us, g_us_game);   // by 1: rm_live copies the game's value
    if (g_rr.over >= 3u) { g_rr.over = g_rr.fresh = 0; g_rr_put = 0.0f; }   // rr_hold had given up: the player asks again, nothing of ours is there
    g_rm.want = want; g_rm.mode = m; g_rm.k = k;
    g_rm.st = k >= 0 ? proven ? OPT_RM_ON : OPT_RM_TRY : want ? rm_over(&g_rs, r) : 0;
    g_rm_trying = k >= 0 && !proven;
    g_rm.result = g_rm.last = -1; g_rm.same = g_rm.sure = g_rm.small = 0;
    g_rm.flat_s = g_rm.flat = 0; g_rm.flat_n = 0;
    memset(&g_rm.watch, 0, sizeof(g_rm.watch));
    if (k >= 0) lg("RENDER MODE: the running game reads %u%% now (%s, %s)\n", g_rm_pct[m], g_us_by == 1 ? "room" : g_us_by == 2 ? "pointer" : "rate", proven ? "proven" : "on trial");
    else lg("RENDER MODE: the running game reads its own value again\n");
    return 1;
}
// Once a second. The first look after a write shows what the engine has made of ours, a rounded value for one: that is ours then. Taken for
// the player's it would be made smaller again and again. Any other value is the game's: the player has been in its settings. An engine
// that puts something else there three times in a row does not want ours: it has its own rate back until the player chooses again.
static int rr_hold(float share)   // 1 = the float is there, and ours to write
{
    volatile float *v = rr_value(&g_rr, vcfg_va_readable);
    if (!v || g_rr.over > 2u) return 0;
    const float now = *v, off = now > g_rr_put ? now - g_rr_put : g_rr_put - now;
    const int ours = g_rr_put > 0.0f && off < (g_rr.fresh ? 0.101f : 0.03f);   // g_rr_put 0: nothing of ours in it
    g_rr.over = g_rr.fresh && !ours ? g_rr.over + 1u : 0u;
    g_rr.fresh = 0;
    if (ours) g_rr_put = now;
    else {
        if (!g_rr.over) g_rr.first = now;
        g_rr_own = now;
    }
    if (g_rr.over > 2u) {
        if (now < g_rr.first) *v = g_rr.first;
        lg("RENDER MODE: the game does not keep our render rate (%.3f now), left alone\n", (double)now);
        return 0;
    }
    const float put = share < 1.0f && g_rr_own * share < g_rr.lo ? g_rr.lo : g_rr_own * share;
    if (ours && put == g_rr.ask) return 1;
    if (now != put) { *v = put; lg("RENDER MODE: the game's render rate %.3f -> %.3f\n", (double)g_rr_own, (double)put); }
    g_rr.fresh = share < 1.0f;
    g_rr.ask = put;
    g_rr_put = share < 1.0f ? put : 0.0f;
    return 1;
}
// menu_restart.h: the player asks for the new start that comes now, so the end of this one says nothing about its size, before the first frame
// or without a verdict. on = 0: the system has refused.
static void rm_wanted(int on)
{
    static int open = -1;
    RmRec *r = g_rm.r;
    if (!r || (on ? r->open : open) < 0 || !rm_lock(200)) return;
    if (on) { open = r->open; r->open = -1; if (rm_proven(r, open, r->mode)) r->again = 0; }
    else { r->open = open; open = -1; }
    rm_save();
    rm_unlock();
}
// Does the running game take the mode m, another one than now? For its own value that has to be known.
static int g_rm_stay = -1;   // a mode it did not get: the record could not be written
static volatile int g_rm_busy;   // rm_live is looking at the game: until then the menu cannot tell
static int rm_can(int m)
{
    return g_us_by && m != g_rm.want && m != g_rm_stay && (g_us_by == 3 || g_us_game || (m && rm_next(&g_rs, g_rm.r, m) >= 0));
}
// io thread, once a second: the row was changed in the running game. Unreal 4 with readers of r.ScreenPercentage takes it at once,
// and so does the engine that asks for a rate;
// 0 = this game does not (every other one is changed before it runs, so at the next start; Unreal without readers: rs_io_tick).
static int rm_live(void)
{
    static int last = -1;
    const int m = g_cfg.render_mode, was = last;
    last = m;
    if (g_rs_file || !rm_ready()) return 0;
    if (!g_rs_ue_done && (m > 0 || (g_menu_open && g_menu_edit.render_mode > 0))) {   // off at the start: nothing was searched before a size was picked
        static OrbisKernelModuleInfo mi;
        g_rm_busy = 1;
        g_rs_ue_done = 1;
        if (rs_image(&mi)) rs_ue_boot(&mi);
        if (g_rs_ue.n) us_scan(&mi);
        else if (mi.segmentCount && rm_rate_list(&mi)) g_us_by = 3;
        if (g_us_by == 3 || (g_rs_ue.n && rm_reader_list())) {
            g_rm.r = rm_take(g_rm.rec, &g_rm.n, rm_hash(&g_rs, (uintptr_t)mi.segmentInfo[0].address));
            snprintf(g_rm.r->app, sizeof(g_rm.r->app), "%.7s", gv_appver());
        }
        g_rm_busy = 0;
    }
    if (!g_rm.r || !rm_is_reader(&g_rs)) return 0;
    if (!g_us_game && g_us_by != 3) g_us_game = us_game(&g_us, g_us_own, vcfg_va_readable);
    if (!g_us_by) {
        if (!g_us_game || g_rs_ue_val) return 0;   // the code has not asked for the value yet, or the variable is held already
        g_us_by = 2; g_rs_ue_read = 1;
    }
    if (m != was) g_rm_stay = -1;   // the row may be on its way to another mode
    else if (rm_can(m) && rm_lock(0)) {   // the record is in use: the next second
        if (!rm_change(m)) g_rm_stay = m;
        rm_unlock();
    }
    if (g_us_by == 1 && g_rm.k < 0 && g_us_game) us_two(g_us.room, g_us_game[0], g_us_game[1], g_us_prot);   // off: what the game's settings say
    if (g_us_by == 3) rr_hold(g_rm.k >= 0 ? rr_share(g_rm.mode) : 1.0f);   // also after "no effect": the scene may come after a menu
    return 1;
}
// io thread: a start on trial has frames walked for it (gvlook.h), one every RM_LOOK_US, until the scene has decided. The search
// for vectors alone does not do: it ends when it has them, often in front of the first frame of the scene, and is off without
// frame generation. "Works" ends it; after "no effect" it goes on, ten times as seldom: that may have been a busy menu.
static uint32_t rm_looking(void)
{
    if (g_is_neo > 0 && !g_rm_sized && g_cfg.render_mode > 0 && !g_rs_file) return g_flips + g_vo_submit_flips < RM_FLIPS ? 0 : RM_LOOK_US;
    if (g_rm.k < 0 || g_flips + g_vo_submit_flips < RM_FLIPS || (rm_proven(g_rm.r, g_rm.k, g_rm.mode) && (g_rm.r->ok & 1))) return 0;
    return g_rm.sure ? 10u * RM_LOOK_US : RM_LOOK_US;
}
// upscale.h: the mode the running game draws at, 0 = its own size. Also on trial; not after "no effect", and not in an engine that
// took its own rate back. Any thread.
static int rm_now(void)
{
    if (g_rm.k < 0) return g_rs_ue_val && !g_rs_ue_read && !g_rs_file ? g_cfg.render_mode : 0;   // Unreal, the variable held
    return g_rm.result == 0 || (g_us_by == 3 && g_rr.over > 2u) ? 0 : g_rm.mode;
}
// The words with the sizes for a game that is not 1920x1080 (opt_status.h rm_text).
static void rm_words(char *out, size_t cap, int want, int boot)
{
    char p[28];
    out[0] = 0;
    if (rm_pair(p, sizeof(p), want)[0]) snprintf(out, cap, want == boot ? "it works: %s" : "restart for %s", p);
}
// The menu: what the row says. want = the mode in the menu, *boot = the mode this start was made with.
static int rm_row(int want, int *boot)
{
    *boot = want || g_rm.k >= 0 ? g_rm.want : 0;   // off, and nothing was changed: no new start needed
    if (g_rs_file) return OPT_RM_FILE;
    if (g_is_neo > 0 && !g_rm_sized && want) { *boot = want; return g_rm.learn_s < RM_LEARN_S ? OPT_RM_TRY : OPT_RM_UNSEEN; }   // the size is being noted
    if (want && rm_ready() && (!g_rs_ue_done || g_rm_busy) && g_menu_open) return OPT_RM_LOOK;   // rm_live, within a second; a Pro start that has just noted the size does not look
    if (want != g_cfg.render_mode && (rm_can(want) || (g_rs_ue.n && !g_rs_ue_read))) return OPT_RM_PICK;
    if (rm_can(want)) return OPT_RM_SOON;
    if (g_us_by == 3 && want && g_rm.k >= 0 && g_rr.over > 2u) return OPT_RM_BACK;
    if (g_rs_ue.n && !g_rs_ue_read) return g_rs_ue_val ? OPT_RM_LIVE : OPT_RM_WAIT;
    if (g_rm.st == OPT_RM_ON && g_rm.want != g_rm.mode)
        return rm_half(&g_rs, g_rm.r) ? OPT_RM_STEP : g_rm.room || rm_next(&g_rs, g_rm.r, RM_HALF) < 0 ? OPT_RM_NOHALF : OPT_RM_TRY;
    if (g_rm.st == OPT_RM_ON && rm_is_reader(&g_rs) && !g_rm.sure && !rm_firm(g_rm.r, g_rm.k, g_rm.mode)) return OPT_RM_TRY;   // a flat menu says nothing: the scan-out stays
    if (want && g_rm.r && rm_next(&g_rs, g_rm.r, want) < 0 && rm_left(&g_rs, g_rm.r, want) >= 0) return OPT_RM_CRASHED;   // also from a size that works
    if (g_rm.st == OPT_RM_CRASHED && (!want || rm_next(&g_rs, g_rm.r, want) >= 0)) return OPT_RM_OPEN;   // off, or on again after it, or a size that works
    if (g_rm.st) return g_rm.st == OPT_RM_ON && g_ups.state < 0 ? OPT_RM_NOMEM : g_rm.st;
    for (int i = 0; i < g_rm.n && !want; i++)
        if (g_rm.rec[i].none && g_rm.rec[i].app[0] && !strcmp(g_rm.rec[i].app, gv_appver())) return OPT_RM_HIDDEN;
    return OPT_RM_OPEN;
}
// A size picked in the open menu is not in force before it has rested for a second, cross or the closing of the menu (main.c menu_save_io).
// 1 = the running game would take it at once, or nobody has looked yet.
static int rm_waits(int want)
{
    int boot;
    if (want == g_cfg.render_mode) return 0;
    const int rm = rm_row(want, &boot);
    return rm == OPT_RM_PICK || rm == OPT_RM_LOOK;
}
static int rm_looks(int want)   // 1 = nobody has looked yet
{
    int boot;
    return want != g_cfg.render_mode && rm_row(want, &boot) == OPT_RM_LOOK;
}
