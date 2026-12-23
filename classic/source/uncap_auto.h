// UNCAP AUTO (feat120 AUTO): the menu row "Unlock FPS", config key uncap_auto (0 = off, the default). Some games limit
// themselves to 30 on the base console only. neomap.h finds the places that ask "is this a Pro?"; here is which of them look
// like that limit, and the trial that finds out: one change per start, and the result is kept in a file. Base console only.
//
// Candidates: functions, not places. Around a place there has to be a frame time or the reading of a clock; a frame rate alone
// is no evidence, it only helps in the order. Out are functions that name a picture above 1080p or belong to the video
// output, and a place that answers for others. All questions of one function are answered together.
//
// The first start changes nothing and only looks. Limited = 28.5..31.5 for 20 s in a row and in no 10 s above 30.3: a limit is
// never passed upwards, a slow GPU is not that even. That stays, whatever else the game shows. Above 33.5 for 10 s is only noted
// ("fast"): half of the titles that hold 30 have a faster menu (32 of 61 in the logs of the testers), so it ends nothing. The
// next starts look on, without the search for places, until the game does hold 30. (A full GPU can hold a game at an even 30 as
// well: such a game is tried for nothing.) A start on trial for render_mode.h may be this first one, it changes nothing.
// Then one candidate a start. The mark ("open") is on the disk before the first byte changes. Looked at once a second:
//   a scan-out larger than in the first start, or a main target larger than both    out ("size")
//   it ended with a crash report, without a frame or after the frames had stopped   out ("died"); the second one ends the search
//   above 33.5 for 10 s                     good: used from now on, until two starts in a row are bad (died, or held at 30)
//   a pause (below) says free               good, for a game that was fast by itself two of them. Never asked again
//   held at 30 for 60 s in a row, and the   no effect, out. It outweighs a fast menu: good takes three seconds above 33.5 for each
//   last pause says held                    second held, and a game that was fast by itself counts as held for 60 s already
//   slower                                  the GPU or the CPU is the limit: says nothing
//   the game is closed before any of this   says nothing; three times in a row: the next candidate, and after the last one the
//                                           first again. A start in which the GPU was full does not count
// The answer stays in force until the game ends, so the verdict can still change in the same start, both ways.
//
// The pause. With generated frames a full GPU holds a free game at 30 too: at 120 Hz a pair takes whole refreshes, and four of
// them are 30.0, even and never passed (console 2026-12-23: 27 ms of the game and 6 of the canvas). So after 15 s in a row
// at 30 the generation pauses for 3 s, less than once a minute, and the last two of them are measured:
//   above 33.5                                                       free
//   at 30, and the GPU had nothing to do for more than one refresh   held: the game had room to be faster
//   else                                                             nothing, and the next pause comes after twice the time. The GPU
//                           is full, or the game waits for the refresh after its work, which looks like 30 as well. Or the flips
//                           do not go through the GPU's queue, so that its end is not seen
//
// Seconds count from frame UA_SHOWN on, while nothing of this plugin holds the game near 30 (ua_held), and not in a frame
// without a scene (fewer than UA_SCENE draws: a film, a loading picture, a flat menu). The draws come from gvlook.h; where no
// frame of the game can ever be counted, the first 3600 frames say nothing, and later the game is taken for one with a fast menu.
//
// NOT SEEN: the game's own speed. A game that moves on by a fixed step a frame runs too fast without its limit, and the rate
// looks good. Only the player can tell; the row switches it off.
//
// Not in a start in which render_mode.h tries a size, not beside a flag file LOG_DIR/uncap.
//
// LOG_DIR/uncap-<TITLE>.txt, one line per executable (hash of all the places and of the bytes around the candidates), the
// newest first. A game update is another hash and starts over:
//   title <id> app 01.24 list <hash> none 0 fast 0 ref 300 1920x1080 pick -1 open 0 seen 1 sure 0 again 0 crash 0 tried 0:1,1:2 end
// sure = a pause has shown pick to be right; fast = it was above 33.5 by itself; ref = the rate it held by itself in tenths (0 = none yet) and its scan-out; tried = candidate:why (UA_NO ...).
// A line without its "end" or with a value that is no number is dropped. Deleting the file starts over.
#pragma once
/* uncap auto core (pure: tools/tests/test_uncap_auto.py compiles it on the PC, behind the cores of neomap.h and render_mode.h) */
#define UA_CANDS 3
#define UA_PLACES 16           // questions in one function
#define UA_LINES 4
#define UA_TEXT 1000
#define UA_MAX_DEAD 2
#define UA_MAX_SHORT 3
#define UA_SHOWN 900u          // frames
#define UA_SCENE 128u          // draws
enum { UA_LOW = 285, UA_TOP = 303, UA_HIGH = 315, UA_FREE = 335 };   // tenths of a frame per second; UA_TOP: the mean of UA_BLOCK_S
enum { UA_BLOCK_S = 10, UA_REF_S = 20, UA_FREE_S = 10, UA_SAME_S = 60, UA_WEIGHT = 3 };   // seconds in a row; seconds above for one held
enum { UA_LOOK_S = 15, UA_GAP_S = 75, UA_GAP_MAX = 600 };   // seconds at 30 before a pause, between two (room for UA_SAME_S)
enum { UA_NO = 1, UA_DIED = 2, UA_SIZE = 4, UA_SHORT = 8, UA_WHY = 15, UA_GOOD = 16 };   // why a candidate is out; the verdict good
typedef struct { uintptr_t from; uint32_t rank; } UaCand;      // a function, by its first byte
typedef struct {
    uint32_t list;                 // the executable
    char app[8];                   // the game's version: a finished search needs no scan
    int none;                      // 1 = nothing left to try
    int fast;                      // 1 = without a change it was above UA_FREE as well
    int ref, w, h;                 // without a change: the rate it held, its scan-out
    int pick, open;                // proven candidate, candidate of the start in progress; -1 = none
    int seen, sure, again;         // 0 no frame yet, 1 frames, 2 they have stopped, 3 a proven one was held at 30, 4 the GPU was full; -; bad or early starts in a row
    long long crash;               // signature of the crash report when the mark was set
    uint8_t why[UA_CANDS];         // 0 = not out
} UaRec;
// The last second; seconds in a row at 30 and above; the mean rate of the last UA_BLOCK_S at 30; all seconds held (in rows of UA_SAME_S) and above
typedef struct { uint32_t flips, rate, sum; uint64_t t; int cap, fast, mean, held, above; } UaRate;
// The pause: its second (0 = none), seconds until the next one, the time between two; what the pauses in a row have said (free > 0);
// samples of the GPU, those with nothing to do; the rate of the last one
typedef struct { int run, wait, gap, score; uint32_t flips, all, idle, rate; uint64_t t; } UaLook;

static const NeoSite *ua_place(const NeoMap *calls, const NeoMap *readers, uint32_t i) { return i < calls->n ? &calls->s[i] : &readers->s[i - calls->n]; }
// The candidates, best first, into c; of[i] = 1 + the candidate place i belongs to, 0 = none.
static uint32_t ua_rule(const NeoMap *calls, const NeoMap *readers, uintptr_t lo, uintptr_t hi, const GiImp *im, int (*inside)(uintptr_t va, size_t len), UaCand *c, uint8_t *of)
{
    const uint32_t all = calls->n + readers->n;
    uint32_t n = 0;
    uintptr_t from, to;
    uint8_t b[8];
    memset(of, 0, all);
    for (uint32_t i = 0; i < all; i++) {
        const NeoSite *s = ua_place(calls, readers, i);
        uint32_t near, k = 0;
        const char *num;
        if (s->fn > 1u || !neo_answer(s, b)) continue;                     // "is this a PS5?" is another question
        const uint32_t what = neo_clue(s->at, lo, hi, im, inside, &near, &num), rank = neo_rank(what, near);
        if (!(what & (NEO_TIME | NEO_CLOCK)) || neo_bar(s->at, lo, hi, im) || neo_for_all(calls, readers, i)) continue;
        neo_func(s->at, lo, hi, &from, &to);
        while (k < n && c[k].from != from) k++;
        if (k < n && c[k].rank <= rank) continue;
        if (k == n) { if (n < UA_CANDS) n++; else if (c[--k].rank <= rank) continue; }
        for (; k > 0 && c[k - 1u].rank > rank; k--) c[k] = c[k - 1u];
        c[k] = (UaCand){ from, rank };
    }
    for (uint32_t i = 0; i < all && n; i++) {
        const NeoSite *s = ua_place(calls, readers, i);
        if (s->fn > 1u || !neo_answer(s, b)) continue;
        neo_func(s->at, lo, hi, &from, &to);
        for (uint32_t k = 0; k < n; k++) if (c[k].from == from && !neo_for_all(calls, readers, i)) of[i] = (uint8_t)(k + 1u);
    }
    return n;
}
static uint32_t ua_hash(const NeoMap *calls, const NeoMap *readers, uintptr_t lo, uintptr_t hi, const uint8_t *of)
{
    uint32_t h = 2166136261u;
    for (uint32_t i = 0; i < calls->n + readers->n; i++) {
        const NeoSite *s = ua_place(calls, readers, i);
        const uint32_t v[2] = { (uint32_t)(s->at - lo), s->fn | (uint32_t)s->kind << 8 | (uint32_t)s->yes << 16 | (uint32_t)of[i] << 24 };
        h = fnv1a_bytes(h, v, sizeof(v));
        if (of[i] && s->at - lo >= 16u && hi - s->at >= 32u) h = fnv1a_bytes(h, (const void *)(s->at - 16u), 48);
    }
    return h ? h : 1u;
}

static int ua_tried_read(const char *s, UaRec *r)
{
    uint32_t k, why;
    if (!strcmp(s, "-")) return 1;
    while (*s) {
        if (!(s = rs_num(s, &k)) || *s != ':' || !(s = rs_num(s + 1, &why)) || k >= UA_CANDS || !why || why > UA_WHY || r->why[k]) return 0;
        r->why[k] = (uint8_t)why;
        if (*s && *s++ != ',') return 0;
    }
    return 1;
}
static int ua_read_line(const char **s, const char *title, UaRec *r)   // one line at *s, *s behind it; 0 = not usable
{
    char k[12], v[48];
    int good = 1, named = 0, end = 0;
    memset(r, 0, sizeof(*r));
    r->pick = r->open = -1;
    while (good && !end && rm_word(s, k, sizeof(k))[0]) {
        if (!strcmp(k, "end")) { end = 1; continue; }
        rm_word(s, v, sizeof(v));
        if (!strcmp(k, "title")) { named = 1; good = !strcmp(v, title); }
        else if (!strcmp(k, "app")) snprintf(r->app, sizeof(r->app), "%.7s", strcmp(v, "-") ? v : "");
        else if (!strcmp(k, "list")) {
            for (const char *p = v; *p && good; p++) {
                const int d = *p >= '0' && *p <= '9' ? *p - '0' : *p >= 'a' && *p <= 'f' ? *p - 'a' + 10 : -1;
                good = d >= 0;
                r->list = r->list << 4 | (uint32_t)(d & 15);
            }
        } else if (!strcmp(k, "none")) good = rm_int(v, 0, 1, &r->none);
        else if (!strcmp(k, "fast")) good = rm_int(v, 0, 1, &r->fast);
        else if (!strcmp(k, "ref")) {
            good = rm_int(v, 0, UA_HIGH, &r->ref);
            char *x = strchr((char *)rm_word(s, v, sizeof(v)), 'x');
            if (x) *x = 0;
            good = good && x && rm_int(v, 0, 9999, &r->w) && rm_int(x + 1, 0, 9999, &r->h) && (!r->ref || (r->w && r->h));
        } else if (!strcmp(k, "pick")) good = rm_int(v, -1, UA_CANDS - 1, &r->pick);
        else if (!strcmp(k, "open")) good = rm_int(v, -1, UA_CANDS - 1, &r->open);
        else if (!strcmp(k, "seen")) good = rm_int(v, 0, 4, &r->seen);
        else if (!strcmp(k, "sure")) good = rm_int(v, 0, 1, &r->sure);
        else if (!strcmp(k, "again")) good = rm_int(v, 0, 99, &r->again);
        else if (!strcmp(k, "crash")) {
            for (const char *p = v; *p && good; p++) { good = *p >= '0' && *p <= '9' && p - v < 18; r->crash = r->crash * 10 + (*p - '0'); }
        } else if (!strcmp(k, "tried")) good = ua_tried_read(v, r);
        else good = 0;
    }
    while (**s && **s != '\n') (*s)++;
    if (**s) (*s)++;
    return good && named && end && r->list;
}
static int ua_read(const char *s, const char *title, UaRec *rec)   // the usable lines, at most UA_LINES
{
    int n = 0;
    while (*s && n < UA_LINES) n += ua_read_line(&s, title, &rec[n]);
    return n;
}
static int ua_write(char *out, size_t cap, const char *title, const UaRec *rec, int n)
{
    size_t at = 0;
    for (int i = 0; i < n && at < cap; i++) {
        const UaRec *r = &rec[i];
        int any = 0;
        at += (size_t)snprintf(out + at, cap - at, "title %s app %s list %08x none %d fast %d ref %d %dx%d pick %d open %d seen %d sure %d again %d crash %lld tried ", title,
                               r->app[0] ? r->app : "-", r->list, r->none, r->fast, r->ref, r->w, r->h, r->pick, r->open, r->seen, r->sure, r->again, r->crash);
        for (int k = 0; k < UA_CANDS && at < cap; k++)
            if (r->why[k]) at += (size_t)snprintf(out + at, cap - at, "%s%d:%u", any++ ? "," : "", k, r->why[k]);
        if (at < cap) at += (size_t)snprintf(out + at, cap - at, "%s end\n", any ? "" : "-");
    }
    return at < cap ? (int)at : 0;
}
static UaRec *ua_take(UaRec *rec, int *n, uint32_t list)   // the record of this executable, moved to the front, or a new one
{
    int at = 0;
    UaRec r;
    while (at < *n && rec[at].list != list) at++;
    if (at < *n) r = rec[at];
    else {
        memset(&r, 0, sizeof(r));
        r.list = list;
        r.pick = r.open = -1;
        if (*n < UA_LINES) ++*n;
        at = *n - 1;
    }
    memmove(&rec[1], &rec[0], (size_t)at * sizeof(r));
    rec[0] = r;
    return rec;
}
static int ua_next(const UaRec *r, uint32_t n)   // the candidate of a start, out of n; -1 = none left
{
    int dead = 0;
    if (r->pick >= 0) return (uint32_t)r->pick < n ? r->pick : -1;
    for (int k = 0; k < UA_CANDS; k++) dead += (r->why[k] & UA_DIED) != 0;
    for (int late = 0; late <= UA_SHORT; late += UA_SHORT)   // those that were never judged come again behind the others
        for (uint32_t k = 0; k < n && dead < UA_MAX_DEAD; k++) if (r->why[k] == late) return (int)k;
    return -1;
}
// The mark of the start before this one. crash = there is a crash report the mark does not know.
enum { UA_CLOSED = 1, UA_AGAIN, UA_REFUSED };   // nothing against it; once more; out
static int ua_settle(UaRec *r, int crash, int *died)
{
    const int k = r->open, proven = k >= 0 && k == r->pick, out = k >= 0 && r->why[k];   // out: it had its verdict and the game went on with the change
    *died = k >= 0 && (crash || r->seen == 0 || r->seen == 2);
    if (k < 0) return 0;
    r->open = -1;
    if (!*died && (out || (proven && r->seen != 3))) { r->again = 0; return UA_CLOSED; }
    if (!*died && r->seen == 4) return UA_AGAIN;
    if (!out && ++r->again < (proven ? 2 : *died ? 1 : UA_MAX_SHORT)) return UA_AGAIN;
    r->again = 0;
    if (proven) r->pick = -1;
    r->sure = 0;
    r->why[k] |= *died ? UA_DIED : proven ? UA_NO : UA_SHORT;
    return UA_REFUSED;
}
static void ua_second(UaRate *s, uint32_t flips, uint64_t now, int blind)   // one second more; blind = its rate says nothing about the game
{
    s->rate = s->t && now > s->t ? (uint32_t)((uint64_t)(flips - s->flips) * 10000000ull / (now - s->t)) : 0u;
    s->flips = flips;
    s->t = now;
    s->cap = !blind && s->rate >= UA_LOW && s->rate <= UA_HIGH ? s->cap + 1 : 0;
    s->sum = s->cap ? s->sum + s->rate : 0u;
    if (s->cap && s->cap % UA_BLOCK_S == 0) {
        s->mean = (int)(s->sum / UA_BLOCK_S);
        if (s->sum > UA_TOP * UA_BLOCK_S) s->cap = 0;   // passed upwards: no limit
        s->sum = 0;
    }
    s->fast = !blind && s->rate > UA_FREE ? s->fast + 1 : 0;
    if (s->cap >= UA_SAME_S) s->held += s->cap == UA_SAME_S ? UA_SAME_S : 1;
    if (s->fast >= UA_FREE_S) s->above += s->fast == UA_FREE_S ? UA_FREE_S : 1;
}
static int ua_alone(UaRec *r, const UaRate *s, int w, int h)   // a start without a change; 1 = something new for the record
{
    const int limited = !r->ref && s->cap >= UA_REF_S, fast = !r->fast && s->fast >= UA_FREE_S;
    if (limited) { r->ref = s->mean; r->w = w; r->h = h; }
    if (fast) r->fast = 1;
    return limited || fast;
}
// What a pause says: 1 free, -1 held, 0 nothing. all = 0: nobody knows what the GPU did
static int ua_look_says(uint32_t rate, uint32_t idle, uint32_t all, uint32_t hz)
{
    if (rate > UA_FREE) return 1;
    return rate >= UA_LOW && rate <= UA_HIGH && all && hz && idle * 100u >= all * (3000u / hz + 5u) ? -1 : 0;   // a frame at 30 is hz / 30 refreshes
}
static int ua_look_second(UaLook *l, const UaRate *s, int want, uint32_t hz)   // one second more. 1 = a pause has ended
{
    if (!l->run) {
        if (l->wait) l->wait--;
        l->run = want && !l->wait && s->cap >= UA_LOOK_S;
        return 0;
    }
    if (!want) { l->run = 0; l->wait = UA_GAP_S; return 0; }
    if (++l->run == 2) { l->flips = s->flips; l->t = s->t; l->idle = l->all = 0; }   // the first second: the last pairs leave the screen
    if (l->run < 4) return 0;
    l->run = 0;
    l->rate = s->t > l->t ? (uint32_t)((uint64_t)(s->flips - l->flips) * 10000000ull / (s->t - l->t)) : 0u;
    const int says = ua_look_says(l->rate, l->idle, l->all, hz);
    l->gap = says || !l->gap ? UA_GAP_S : l->gap < UA_GAP_MAX ? 2 * l->gap : l->gap;
    l->wait = l->gap;
    if (says) l->score = says > 0 ? (l->score > 0 ? l->score : 0) + 1 : (l->score < 0 ? l->score : 0) + says;
    return 1;
}
// A start with a candidate. easy = it could have been this fast without a change: it was once, or nobody knows whether there is a
// scene. so = the game's own scan-out (0 = not registered yet), t = its main target in a frame of that many draws
static int ua_verdict(const UaRec *r, const UaRate *s, int score, int easy, uint32_t so_w, uint32_t so_h, uint32_t t_w, uint32_t t_h, uint32_t draws)
{
    const uint32_t w = (uint32_t)r->w > so_w ? (uint32_t)r->w : so_w, h = (uint32_t)r->h > so_h ? (uint32_t)r->h : so_h;   // the scan-out is smaller with render_mode
    if (so_w > (uint32_t)r->w + 15u || so_h > (uint32_t)r->h + 15u || (draws >= 128u && (t_w > w + 16u || t_h > h + 16u))) return UA_SIZE;
    const int no = score < 0 ? s->held : 0, held = easy && no < UA_SAME_S ? UA_SAME_S : no;
    return score > easy || (s->above >= UA_FREE_S && s->above >= UA_WEIGHT * held) ? UA_GOOD : no ? UA_NO : 0;
}
static void ua_judge(UaRec *r, int k, int v)   // the mark stays: what the game dies of later in this start is the change as well
{
    r->again = 0;
    if (v == UA_GOOD) { r->pick = k; r->why[k] = 0; return; }
    if (r->pick == k) r->pick = -1;
    r->sure = 0;
    r->why[k] |= (uint8_t)v;
}
/* end uncap auto core */

static struct {
    UaRec rec[UA_LINES];
    int n;
    UaRec *r;            // the record of this executable (rec[0]), 0 = nothing is watched in this start
    int want;            // the key at this start
    int k;               // the candidate changed at this start, -1 = none
    int proven;          // it was proven in an earlier start
    int st;              // OPT_UC_*, 0 = nothing decided
    int hold;            // seconds in a row the plugin itself has held the game
    int lock;            // ... by the player's FPS lock
    uint32_t cands;
    UaCand cand[UA_CANDS];
    uint8_t of[2 * NEO_MAX];
    UaRate rate;
    UaLook look;
    int full;            // the last pause: at 30 with generated frames the GPU is full
    BetaWatch watch;
} g_ua = { .k = -1 };

static int ua_save(void)   // 1 = on the disk
{
    static char p[64], tmp[72], t[UA_TEXT];
    snprintf(p, sizeof(p), LOG_DIR "/uncap-%s.txt", g_title_id);
    snprintf(tmp, sizeof(tmp), "%s.tmp", p);
    const int n = ua_write(t, sizeof(t), g_title_id, g_ua.rec, g_ua.n), fd = n > 0 ? sceKernelOpen(tmp, 0x601 /*O_WRONLY|O_CREAT|O_TRUNC*/, 0666) : -1;
    if (fd < 0) return 0;
    const long w = (long)sceKernelWrite(fd, t, (size_t)n);
    const int kept = sceKernelFsync(fd) >= 0;   // a hang may need the power switch: the mark has to be there after it
    sceKernelClose(fd);
    return kept && w == n && sceKernelRename(tmp, p) >= 0;
}
// plugin_load, before rm_last_start and the first self-healer. No record: one refused open.
static void ua_last_start(void)
{
    static char p[64], t[UA_TEXT];
    snprintf(p, sizeof(p), LOG_DIR "/uncap-%s.txt", g_title_id);
    if (!mem_read_text(p, t, sizeof(t))) return;
    g_ua.n = ua_read(t, g_title_id, g_ua.rec);
    const long long sig = rm_crash_sig();
    for (int i = 0; i < g_ua.n; i++) {
        UaRec *r = &g_ua.rec[i];
        const int k = r->open, seen = r->seen, crash = sig && sig != r->crash, proven = k >= 0 && k == r->pick;
        int died;
        const int s = ua_settle(r, crash, &died);
        if (!s) continue;
        STAGE("UNCAP AUTO: the last start with candidate %d (%s): %s%s -> %s", k, proven ? "proven" : "on trial", seen == 0 ? "no frame shown" : seen == 1 ? "frames shown" : seen == 2 ? "frames had stopped" : seen == 3 ? "held at 30" : "the GPU was full",
              crash ? ", crash report" : "", s == UA_CLOSED ? "nothing against it" : s == UA_AGAIN ? "one more try" : "not used again");
        if (died && !proven) { rm_blame(); g_rm_excused = 1; }   // neither frame generation nor a proven render size
        ua_save();
    }
}
static int ua_put(int k)   // plugin_load: every question of candidate k gets a yes. 0 = not all could be written, the game is as it was
{
    static struct { uintptr_t at; size_t n; uint8_t b[8]; } old[UA_PLACES];
    uint32_t done = 0;
    int ok = 1;
    for (uint32_t i = 0; i < g_neo.n + g_neo_v.n && ok; i++) {
        const NeoSite *s = neo_site(i);
        uint8_t b[8];
        if (g_ua.of[i] != k + 1) continue;
        if (done == UA_PLACES) { ok = 0; break; }
        old[done].at = s->at;
        old[done].n = neo_answer(s, b);
        memcpy(old[done].b, (const void *)s->at, old[done].n);
        done++;
        ok = gi_put(s->at, b, old[done - 1u].n, gi_prot(&g_neo_mi, s->at));
    }
    for (uint32_t i = 0; i < done && !ok; i++) gi_put(old[i].at, old[i].b, old[i].n, gi_prot(&g_neo_mi, old[i].at));
    STAGE("UNCAP AUTO: %u places of the function at 0x%08llx %s", done, neo_va(g_ua.cand[k].from), ok ? "are told this is a Pro" : "NOT written, the game stays as it is");
    return ok;
}
static void ua_result(int v)
{
    UaRec *r = g_ua.r;
    ua_judge(r, g_ua.k, v);
    g_ua_trying = v != UA_GOOD;
    g_ua.st = v == UA_GOOD ? OPT_UC_ON : ua_next(r, g_ua.cands) >= 0 ? OPT_UC_NEXT : OPT_UC_NONE;
    r->none = g_ua.st == OPT_UC_NONE;
    ua_save();
}
static UaRec *ua_version(void)   // the newest record of the game's version, 0 = none
{
    for (int i = 0; i < g_ua.n; i++) if (g_ua.rec[i].app[0] && !strcmp(g_ua.rec[i].app, gv_appver())) return &g_ua.rec[i];
    return 0;
}
static void ua_boot(void)   // plugin_load, after rs_boot, uc_boot and neo_boot
{
    Ps4Stat st;
    g_ua.want = g_cfg.uncap_auto;
    if (!g_ua.want || g_is_neo > 0) return;
    if (g_neo_census || ps4_stat(LOG_DIR "/uncap", &st) == 0) { g_ua.st = OPT_UC_FILE; STAGE("UNCAP AUTO: a flag file (uncap, neomap) decides, nothing done"); return; }
    UaRec *was = ua_version();
    if (was && (was->none || (was->fast && !was->ref))) {   // without the search for the places
        g_ua.st = was->none ? OPT_UC_NONE : OPT_UC_FREE;
        if (!was->none) g_ua.r = was;
        STAGE("UNCAP AUTO: version %s: %s", was->app, was->none ? "nothing left to try" : "never held at 30 so far, looking on");
        return;
    }
    if (!rs_image(&g_neo_mi)) { g_ua.st = OPT_UC_NONE; STAGE("UNCAP AUTO: no eboot.bin among the modules, nothing done"); return; }
    const uint64_t t0 = sceKernelGetProcessTime();
    neo_imports();
    neo_scan();
    const uintptr_t lo = (uintptr_t)g_neo_mi.segmentInfo[0].address, hi = lo + rs_readable(lo, g_neo_mi.segmentInfo[0].size, vcfg_va_readable);
    g_ua.cands = ua_rule(&g_neo, &g_neo_v, lo, hi, g_neo_imp, neo_inside, g_ua.cand, g_ua.of);
    UaRec *r = ua_take(g_ua.rec, &g_ua.n, ua_hash(&g_neo, &g_neo_v, lo, hi, g_ua.of));
    const int k = ua_next(r, g_ua.cands);
    uint32_t places = 0;
    for (uint32_t i = 0; i < g_neo.n + g_neo_v.n; i++) places += g_ua.of[i] != 0u;
    snprintf(r->app, sizeof(r->app), "%.7s", gv_appver());
    STAGE("UNCAP AUTO: %u of %u places, in %u functions, look like the limit of the frame rate; the game by itself %d.%d fps, %dx%d; now candidate %d, proven %d | %u us", places,
          g_neo.n + g_neo_v.n, g_ua.cands, r->ref / 10, r->ref % 10, r->w, r->h, k, r->pick, (unsigned)(sceKernelGetProcessTime() - t0));
    r->none = k < 0;
    if (r->none) { g_ua.st = OPT_UC_NONE; ua_save(); return; }
    if (g_rm_trying) STAGE("UNCAP AUTO: this start tries a render size and changes nothing else%s", r->ref ? "" : ", but it is measured");
    if (g_rm_trying && r->ref) { g_ua.st = OPT_UC_WAIT; return; }
    if (!r->ref) { g_ua.st = r->fast ? OPT_UC_FREE : OPT_UC_REF; g_ua.r = r; return; }
    if (r->why[k]) for (int i = 0; i < UA_CANDS; i++) if (r->why[i] == UA_SHORT) r->why[i] = 0;   // another round
    r->open = k; r->seen = 0; r->crash = rm_crash_sig();
    if (!ua_save()) { r->open = -1; g_ua.st = OPT_UC_NEXT; STAGE("UNCAP AUTO: " LOG_DIR "/uncap-%s.txt cannot be written, so the game stays as it is", g_title_id); return; }
    g_ua.r = r;
    g_ua.k = k;
    if (!ua_put(k)) { r->open = -1; ua_result(UA_NO); g_ua.r = 0; g_ua.k = -1; g_ua_trying = 0; return; }
    g_ua.proven = k == r->pick;
    g_ua_trying = !g_ua.proven;
    g_ua.st = g_ua_trying ? OPT_UC_TRY : OPT_UC_ON;
}
// Is the rate this plugin's doing? The player's FPS lock at 30 or lower (2), or (1) the 30 of a pair at 60 Hz or at x4, which
// lock_hold keeps for frames without a pair too (tight), a flip rate of the game that VideoOut still gets. n = the refreshes a
// frame of the game takes at least.
static int ua_held(void)
{
    const int own = __atomic_load_n(&g_hw_flip_rate_applied, __ATOMIC_RELAXED);
    const uint32_t hz = (uint32_t)__atomic_load_n(&g_out_hz, __ATOMIC_RELAXED), em = VCFG_EFF_MULT_NOW();
    if (player_lock() <= 30) return 2;
    if (g_lock_late) return 1;   // lock60_sync
    const int pairs = __atomic_load_n(&g_st_fg_on, __ATOMIC_RELAXED) || __atomic_load_n(&g_lk.tight, __ATOMIC_RELAXED);
    const uint32_t n = !pairs ? (own > 0 ? (uint32_t)own + 1u : 1u) : slotplan_on() ? slotplan_n_min() : em;
    return hz < 36u * n;
}
// io thread: while something is open, frames are counted for it (gvlook.h): the search for vectors ends when it has them, often in a
// menu. rm = what render_mode.h asks for, us between two frames, 0 = nothing
static uint32_t ua_looking(uint32_t rm)
{
    const UaRec *r = g_ua.r;
    if (!r || g_flips + g_vo_submit_flips < UA_SHOWN || r->sure) return rm;
    const uint32_t us = (g_ua.k < 0 ? r->ref || r->fast : r->why[g_ua.k] || !g_ua_trying) ? 10u * RM_LOOK_US : RM_LOOK_US;
    return rm && rm < us ? rm : us;
}
#define UA_PAUSE 2   // bit of g_fg60_hold: as fg60, no generated frames while the game's own rate is watched
static void ua_io_tick(uint64_t now)   // io thread, once a second; in a pause every call takes a sample of the GPU
{
    static uint64_t next;
    static uint32_t vo;
    UaRec *r = g_ua.r;
    if (!r) return;
    if (g_ua.look.run > 1) {
        g_ua.look.all++;
        g_ua.look.idle += !__atomic_load_n(&g_cur_gcq, __ATOMIC_ACQUIRE) && __atomic_load_n(&g_sub_flip, __ATOMIC_ACQUIRE) == __atomic_load_n(&g_vo_sub_w, __ATOMIC_ACQUIRE);
    }
    if (now < next) return;
    next = now + 1000000ull;
    const uint32_t flips = g_flips + g_vo_submit_flips;
    const int held = ua_held(), k = g_ua.k;
    uint32_t w = 0, h = 0;
    const uint32_t drawn = gv_main_target(&w, &h), draws = flips >= UA_SHOWN ? gv_frame_draws() : 0u;   // 0 = nobody has counted them
    const int blind = held || g_ua.rate.flips < UA_SHOWN || !g_ups.own_w || (draws ? draws < UA_SCENE : flips < 4u * UA_SHOWN);   // the whole second
    g_ua.hold = held ? g_ua.hold + 1 : 0;
    g_ua.lock = held == 2;
    ua_second(&g_ua.rate, flips, now, blind);
    if (k < 0) {   // the start without a change
        const int small = g_rm.k >= 0;   // render_mode.h has made a scan-out of 1920x1080 smaller
        if (!ua_alone(r, &g_ua.rate, small ? 1920 : (int)g_ups.own_w, small ? 1080 : (int)g_ups.own_h)) return;
        g_ua.st = r->ref ? OPT_UC_NEXT : OPT_UC_FREE;
        const int kept = ua_save();
        lg("UNCAP AUTO: the game by itself, frame %u, %u draws: %u.%u fps%s -> %s%s\n", flips, draws, g_ua.rate.rate / 10u, g_ua.rate.rate % 10u, r->fast ? ", it has been above 33.5" : "",
           r->ref ? "it is held at 30, the next start tries" : "not held at 30 so far, looking on", kept ? "" : " (NOT saved)");
        return;
    }
    if (flips >= INJECT_AFTER_FLIPS && (g_ua_trying || flips < UA_SHOWN || !r->seen)) {
        const int was = r->seen, s = beta_watch_tick(&g_ua.watch, flips);
        if (s == 1) r->seen = 2;
        else if (!was || s == 0) r->seen = 1;
        if (r->seen != was) ua_save();
    }
    UaLook *l = &g_ua.look;
    const uint32_t hz = (uint32_t)__atomic_load_n(&g_out_hz, __ATOMIC_RELAXED);
    const int paused = l->run > 0, easy = r->fast || !draws;
    if (l->run > 1 && g_vo_submit_flips != vo) l->idle = l->all = 0;   // flips that do not go through the GPU's queue: its end is not seen
    if (ua_look_second(l, &g_ua.rate, !blind && !r->why[k] && !r->sure, hz)) {
        const int says = ua_look_says(l->rate, l->idle, l->all, hz);
        g_ua.full = says > 0 || (!says && l->all && l->rate >= UA_LOW);
        if (!says && l->all && l->idle * 10u < l->all && r->seen == 1 && !g_ua.proven && r->pick != k) { r->seen = 4; ua_save(); }
        lg("UNCAP AUTO: a pause without generated frames: %u.%u fps, the GPU had nothing to do for %d %% -> %s (%d in a row)\n", l->rate / 10u, l->rate % 10u, l->all ? (int)(l->idle * 100u / l->all) : -1,
           says > 0 ? "free, with generated frames the GPU is full" : says ? "held at 30" : "says nothing", l->score);
    }
    if (l->run == 2) vo = g_vo_submit_flips;
    if (l->run && !paused) __atomic_fetch_or(&g_fg60_hold, UA_PAUSE, __ATOMIC_ACQ_REL);
    if (!l->run && paused) __atomic_fetch_and(&g_fg60_hold, ~UA_PAUSE, __ATOMIC_ACQ_REL);
    if (r->why[k] & UA_SIZE) return;
    const int v = ua_verdict(r, &g_ua.rate, l->score, easy, g_ups.own_w, g_ups.own_h, w, h, draws ? drawn : 0u), shown = v == UA_NO ? 3 : 1,
              sure = r->sure || (v == UA_GOOD && l->score > easy);
    if (!v) return;
    if (v != UA_SIZE && g_ua.proven) {   // one start held at 30 can be a long film: the next one decides (ua_settle)
        if ((r->seen == shown && r->sure == sure) || r->seen == 2) return;
        r->seen = shown; r->sure = sure;
        g_ua.st = v == UA_NO ? OPT_UC_TRY : OPT_UC_ON;
        ua_save();
    } else {
        if (v == UA_GOOD ? r->pick == k && r->sure == sure : (r->why[k] & v) != 0) return;
        r->sure = sure;
        ua_result(v);
    }
    lg("UNCAP AUTO: candidate %d of %u%s at frame %u: %u.%u fps, %d s above 33.5, %d s held at 30, scan-out %ux%u, main target %ux%u (%u draws) -> %s\n", k, g_ua.cands, g_ua.proven ? " (proven)" : "",
       flips, g_ua.rate.rate / 10u, g_ua.rate.rate % 10u, g_ua.rate.above, g_ua.rate.held, g_ups.own_w, g_ups.own_h, w, h, draws,
       v == UA_GOOD ? "works, used from now on" : v == UA_NO ? "no effect" : "a larger picture, not used again");
}
static int ua_row(int want, int *boot)   // the menu: what the row says. *boot = the key this start was made with
{
    *boot = want || g_ua.k >= 0 ? g_ua.want : 0;   // off, and nothing was changed: no new start needed
    if (g_is_neo > 0) return OPT_UC_HIDDEN;
    if (g_ua.full && g_ua.rate.cap && (g_ua.st == OPT_UC_TRY || g_ua.st == OPT_UC_ON)) return g_ua.st == OPT_UC_ON ? OPT_UC_ON_FULL : OPT_UC_FULL;
    if (g_ua.st) return g_ua.hold >= 5 && (g_ua.st == OPT_UC_REF || g_ua.st == OPT_UC_TRY) ? (g_ua.lock ? OPT_UC_LOCK : OPT_UC_HELD) : g_ua.st;
    const UaRec *r = want ? 0 : ua_version();
    return r && r->none ? OPT_UC_HIDDEN : OPT_UC_OPEN;
}
