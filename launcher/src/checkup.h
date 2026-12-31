// VCFG launcher, 05 CHECK-UP: what the last start of a game did, in one sentence, and at most one thing to change. From the plugin's
// last-<TITLE>.txt (classic/source/last_run.h) and from what the app knows besides. Pure functions, no IO, host-testable.
//
// A suggestion needs a number of that file, names one setting of 01 GAMES and never repeats what the player has already changed since.
#pragma once
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    int have;                       // the file is there and names a version
    unsigned boot;                  // the number of the start, as in the header of its trace
    int fg, next, canvas, fill;     // fill: the game kept its own rate at 60 Hz, and only the gaps got a generated frame
    int mode, ran;                  // 1 Quality, 2 Performance: asked, and what made the frames (0 = the file does not say)
    int hz, mult, pct, all, tier, w, h, hdr, lock, ups, unlock, mem, play, secs, pro;   // secs: seconds behind the numbers, play: of the whole start; -1 = the file does not say (ups 0..4, unlock 0 / 1)
    int own, shown, gpu, room, lat; // x10
    char version[24], why[12], rung[8], vec[12], ups_got[10], unlock_got[10];
} LastRun;

static inline int cu_str(const char *t, const char *key, char *out, size_t cap)
{
    const size_t kl = strlen(key);
    out[0] = 0;
    for (const char *p = t; p && *p; p = strchr(p, '\n'), p = p ? p + 1 : p) {
        if (strncmp(p, key, kl) || p[kl] != '=') continue;
        size_t n = 0;
        for (p += kl + 1; p[n] && p[n] != '\n' && p[n] != '\r' && n + 1 < cap; n++) out[n] = p[n];
        out[n] = 0;
        return 1;
    }
    return 0;
}
static inline int cu_int(const char *t, const char *key, int def)
{
    char v[24];
    return cu_str(t, key, v, sizeof(v)) && (v[0] == '-' || (v[0] >= '0' && v[0] <= '9')) ? atoi(v) : def;
}
static inline int cu_x10(const char *t, const char *key)   // "29.9" -> 299
{
    char v[24];
    if (!cu_str(t, key, v, sizeof(v)) || v[0] < '0' || v[0] > '9') return -1;
    const char *d = strchr(v, '.');
    return atoi(v) * 10 + (d && d[1] >= '0' && d[1] <= '9' ? d[1] - '0' : 0);
}
static inline int cu_mode(const char *t, const char *key)
{
    char v[16];
    return !cu_str(t, key, v, sizeof(v)) ? 0 : !strcmp(v, "performance") ? 2 : !strcmp(v, "quality") ? 1 : 0;
}
static inline void cu_parse(const char *t, LastRun *r)
{
    char v[24];
    memset(r, 0, sizeof(*r));
    r->have = t && cu_str(t, "version", r->version, sizeof(r->version)) && cu_str(t, "play_s", v, sizeof(v));
    if (!r->have) { r->version[0] = 0; return; }
    r->boot = cu_str(t, "boot", v, sizeof(v)) ? (unsigned)strtoul(v, NULL, 16) : 0u;
    r->fg = cu_int(t, "fg", 0) == 1;
    r->next = cu_int(t, "next", 0) == 1;
    r->fill = cu_int(t, "fill", 0) == 1;
    r->canvas = cu_str(t, "engine", v, sizeof(v)) && !strcmp(v, "canvas");
    r->mode = cu_mode(t, "mode"); r->ran = cu_mode(t, "ran");
    r->hz = cu_int(t, "hz", -1); r->mult = cu_int(t, "mult", -1); r->pct = cu_int(t, "real_pct", -1); r->all = cu_int(t, "all_pct", -1);
    r->tier = cu_int(t, "tier", -1); r->hdr = cu_int(t, "hdr", -1); r->lock = cu_int(t, "lock", 60); r->mem = cu_int(t, "mem_free_mb", -1); r->play = cu_int(t, "play_s", 0); r->secs = cu_int(t, "last_s", 0); r->pro = cu_int(t, "pro", 0);
    r->own = cu_x10(t, "own_fps"); r->shown = cu_x10(t, "shown_fps"); r->gpu = cu_x10(t, "gpu_ms"); r->room = cu_x10(t, "room_ms"); r->lat = cu_x10(t, "lat_ms");
    r->w = r->h = -1;
    if (cu_str(t, "size", v, sizeof(v)) && strchr(v, 'x')) { r->w = atoi(v); r->h = atoi(strchr(v, 'x') + 1); }
    cu_str(t, "why", r->why, sizeof(r->why)); cu_str(t, "rung", r->rung, sizeof(r->rung)); cu_str(t, "vectors", r->vec, sizeof(r->vec));
    if (cu_str(t, "upscaling", v, sizeof(v))) {   // "quality/on"
        static const char *const n[5] = { "off", "quality", "balanced", "performance", "ultra" };
        char *s = strchr(v, '/');
        if (s) { *s = 0; snprintf(r->ups_got, sizeof(r->ups_got), "%.9s", s + 1); }
        for (int i = 0; i < 5; i++) if (!strcmp(v, n[i])) r->ups = i;
    }
    if (cu_str(t, "unlock", v, sizeof(v))) {
        char *s = strchr(v, '/');
        r->unlock = v[0] == '1';
        if (s) snprintf(r->unlock_got, sizeof(r->unlock_got), "%.9s", s + 1);
    }
}

// What the plugin has given up in a game after failures (RETRY makes it forget that), one bit per kind
enum { CUP_START = 1, CUP_POOL = 2, CUP_CLASSIC = 4, CUP_SMALL = 8, CUP_PART = 16, CUP_SCALE = 32, CUP_UNLOCK = 64, CUP_PAD = 128, CUP_LATE = 256, CUP_CRASH = 512 };
static inline const char *cu_paused_say(unsigned p)
{
    return p & CUP_START ? "This game failed to start with VCFG, so frame generation is held back here."
         : p & CUP_CLASSIC ? "The new frame generation did not work here once, so the older one is used."
         : p & CUP_POOL ? "VCFG no longer asks for memory outside of this game: that failed once."
         : p & CUP_PART ? "A part of VCFG is off in this game: it crashed with it."
         : p & CUP_SMALL ? "Generated frames are 720p here: the game took the memory of the 1080p ones back once."
         : p & CUP_LATE ? "A start of this game ended too early once, so VCFG begins later in it."
         : p & CUP_SCALE ? "Upscaling has given up in this game."
         : p & CUP_UNLOCK ? "Unlock FPS has given up in this game."
         : p & CUP_PAD ? "The menu could not keep its buttons from this game."
         : p & CUP_CRASH ? "It forgets what VCFG has found out about this game: that may be the reason of the crash." : "";
}

typedef struct {
    LastRun last;
    int off;                        // VCFG is turned off (04 PLUGIN)
    int testing;                    // app.h TESTING_*: 1 unstable, 2 no memory
    int fg, fg_ver, hz, ups, unlock, lock;   // the settings of the game in the app, as they are now
    int classic;                    // FG path of this game is CLASSIC 2.36, by the player's own choice
    int old_engine;                 // a title of the first engine, which leaves no last-file
    int newer;                      // the last start is another one than that of the file: it was shorter than a minute
    int crash, crash_s;             // the last start crashed, after so many seconds (-1: the report does not say)
    int crash_fg;                   // 1 VCFG was on in it, 0 it had no part in the frames, -1 the report does not say
    int crash_other;                // another frame generation plugin was loaded in it too
    char crash_mod[40];             // the plugin of someone else that the fault lies in
    int ok120;                      // the player has kept 120 Hz on this console before
    int ups_no, unlock_seen;        // rmode-<TITLE>.txt: nothing works here; uncap-<TITLE>.txt: there, so it has been looked at
    unsigned paused;                // CUP_*
    int srv_off;                    // nobody answered at GoldHEN's payload port in the last start: BinLoader (Payload Server) was off
} CuIn;

enum { CUK_NONE, CUK_GOOD, CUK_FULL, CUK_IDLE, CUK_BAD };   // nothing known, works, works with too little GPU, makes no frames, crashed
enum { CUS_NONE, CUS_FG, CUS_PERF, CUS_SCALE, CUS_HZ, CUS_UNLOCK };
typedef struct { int kind, sug; char say[128], small[176], note[128]; } CuOut;

#define CU_MIN_PLAY 20              // seconds under which the numbers say nothing (last_run.h LR_FIRST_S)
#define CU_OWN_FULL 280             // a game of 30 that makes less than 28 ...
#define CU_PCT_FULL 80              // ... or gets a picture of its own for less than 80 of 100 frames
#define CU_OWN_FAST 400             // ... or so many that a 60 Hz picture has no room for generated ones
#define CU_ROOM_WRONG 340           // no picture of a pair can wait longer than the frame lasts: the probe has lost count
#define CU_ROOM_MANY 80             // a finished picture waits 8 ms and more for its turn: the GPU has time to spare
static inline int cu_fps(int x10) { return (x10 + 5) / 10; }
static inline int cu_held(const LastRun *r) { return r->lock > 0 && r->lock < 60 && r->own >= 0 && r->own + 15 >= r->lock * 10; }   // the player's own lock makes the rate
static inline int cu_fast(const LastRun *r) { return !r->fill && r->hz > 0 && r->hz < 100 && r->own > 315 && r->pct >= 0 && r->pct < CU_PCT_FULL; }   // more than pairs of 30 + 30 leave room for: frames are added only when it is slower
static inline int cu_spare(const LastRun *r) { return r->room >= CU_ROOM_MANY && r->room < CU_ROOM_WRONG; }
static inline int cu_full(const LastRun *r)
{
    if (!r->have || !r->fg || r->secs < CU_MIN_PLAY || r->own < 0 || cu_fast(r)) return 0;
    if (cu_spare(r)) return 0;
    return (!r->fill && r->pct >= 0 && r->pct < CU_PCT_FULL) || (r->own < CU_OWN_FULL && !cu_held(r));
}
// Performance makes its frames without the game's vectors, in pairs and not on a PS4 Pro (classic/source/canvas_live.h, c236): elsewhere Quality runs all the same
static inline int cu_perf_helps(const LastRun *r)
{
    return r->canvas && r->ran == 1 && r->mult <= 2 && !r->pro && strcmp(r->vec, "game") && strcmp(r->vec, "camera");
}
// The first start behind an update looks for the game's vectors anew: what it costs and which mode fits is known once that is over.
// Ten minutes at the most: in some games the word stays for ever
static inline int cu_searching(const LastRun *r) { return r->canvas && r->ran != 2 && !strcmp(r->vec, "searching") && r->play < 600; }
// The settings are no longer those of that start: what it says is no advice for the next one
static inline int cu_changed(const CuIn *in)
{
    const LastRun *r = &in->last;
    return (r->mode && r->mode != (in->fg_ver == 2 ? 2 : 1)) || r->ups != in->ups || r->unlock != (in->unlock != 0) || r->lock != in->lock;
}
// It looked like a game of 60 and was slow in play: the next start does better
static inline int cu_later(const LastRun *r) { return r->next && r->own >= 0 && r->own < 550; }
// The last start asked for frames, and nothing that the player can set brings them. 2: the game makes 60, and the output stays at 60 Hz
static inline int cu_hopeless(const CuIn *in)
{
    const LastRun *r = &in->last;
    if (r->have && !r->fg && !cu_later(r) && !strcmp(r->why, "native60") && r->hz < 100 && in->hz < 100) return 2;
    return r->have && !r->fg && !r->next && (!strcmp(r->why, "memory") || !strcmp(r->why, "counts") || !strcmp(r->why, "unable") || !strcmp(r->why, "late") || !strcmp(r->why, "stall") || !strcmp(r->why, "format") || !strcmp(r->why, "size"));
}
static inline int cu_suggest(const CuIn *in)
{
    const LastRun *r = &in->last;
    if (in->off || in->testing || in->crash) return CUS_NONE;
    if (!in->fg) return cu_hopeless(in) ? CUS_NONE : CUS_FG;
    if (!r->have || in->newer || in->paused & CUP_START || cu_changed(in)) return CUS_NONE;
    if (cu_full(r)) {
        if (cu_searching(r)) return CUS_NONE;
        if (in->fg_ver != 2 && cu_perf_helps(r)) return CUS_PERF;
        return r->room >= 0 && !in->ups && !in->ups_no ? CUS_SCALE : CUS_NONE;   // a game that is slow by itself gains nothing
    }
    if (r->secs < CU_MIN_PLAY || r->own < 0) return CUS_NONE;
    if (r->own >= CU_OWN_FAST && r->hz > 0 && r->hz < 100 && in->hz < 100 && in->ok120 && in->lock >= 60) return CUS_HZ;
    if (r->fg && r->hz >= 100 && r->mult == 2 && r->own >= 290 && r->own <= 310 && r->pct >= CU_PCT_FULL && cu_spare(r) && !in->unlock && !in->unlock_seen && in->lock >= 60 && !r->pro) return CUS_UNLOCK;
    return CUS_NONE;
}
// The suggestion in words: [0] the setting, [1] what it does, [2] once it is done
static inline const char *cu_sug_say(int sug, int part)
{
    static const char *const t[6][3] = {
        { "NOTHING TO CHANGE", "", "" },
        { "SWITCH FRAME GENERATION ON", "VCFG makes frames in this game again from the next start, where it can.", "FRAME GENERATION IS ON NOW" },
        { "FG MODE: PERFORMANCE", "The light way to make the frames. It leaves the game more of the GPU, the picture is a little softer.", "FG MODE IS PERFORMANCE NOW" },
        { "UPSCALING: QUALITY", "The game draws a smaller picture, VCFG enlarges it. The first starts are tests: the game may crash in one.", "UPSCALING IS QUALITY NOW" },
        { "REFRESH RATE: 120 HZ", "This console has shown 120 Hz before. There every frame of this game can get a generated one, up to 120.", "REFRESH RATE IS 120 HZ NOW" },
        { "UNLOCK FPS: ON", "The game holds itself at 30, and the GPU has time to spare. The first starts look for its limit.", "UNLOCK FPS IS ON NOW" } };
    return t[sug >= 0 && sug < 6 ? sug : 0][part >= 0 && part < 3 ? part : 0];
}
static inline void cu_time(char *b, size_t n, int s)
{
    if (s < 0) snprintf(b, n, "%s", "");
    else if (s < 90) snprintf(b, n, " after %d second%s", s, s == 1 ? "" : "s");
    else snprintf(b, n, " after %d minutes", (s + 30) / 60);
}
static inline void cu_judge(const CuIn *in, CuOut *o)
{
    const LastRun *r = &in->last;
    const int own = cu_fps(r->own), shown = cu_fps(r->shown), known = r->have && !in->newer && r->secs >= CU_MIN_PLAY && r->own >= 0;
    char t[40];
    memset(o, 0, sizeof(*o));
    o->sug = cu_suggest(in);
#define SAY(k, ...) do { o->kind = (k); snprintf(o->say, sizeof(o->say), __VA_ARGS__); } while (0)
#define NOTE(...) snprintf(o->note, sizeof(o->note), __VA_ARGS__)
    if (in->off) { SAY(CUK_IDLE, "VCFG is turned off."); NOTE("04 PLUGIN, CROSS turns it on."); return; }
    if (in->testing) { SAY(CUK_IDLE, in->testing == 2 ? "This game leaves no memory for generated frames." : "VCFG stays out of this game: it does not run with it."); NOTE("It runs as it does without VCFG."); return; }
    if (in->crash) {
        cu_time(t, sizeof(t), in->crash_s);
        SAY(CUK_BAD, "The game crashed%s.", t);
        if (in->crash_mod[0]) NOTE("The fault is in another plugin: %s. Try the game without it.", in->crash_mod);
        else if (in->crash_other) NOTE("Another frame generation plugin was on in this game too. Switch one of the two off.");
        else if (in->crash_fg == 0) NOTE("VCFG made no frames in that start, as far as the report shows. The logs help: 06 BETA, CROSS.");
        else NOTE("Send the logs, so that it can be fixed: 06 BETA, CROSS.");
        return;
    }
    if (known) {   // the numbers of that start, whatever is said above them
        int n = snprintf(o->small, sizeof(o->small), "GAME %d FPS", own);
        if (r->fg) n += snprintf(o->small + n, sizeof(o->small) - (size_t)n, "  /  SHOWN %d FPS", shown);
        if (r->fg && r->gpu > 0) n += snprintf(o->small + n, sizeof(o->small) - (size_t)n, "  /  OUR GPU TIME %d.%d MS", r->gpu / 10, r->gpu % 10);
        if (r->fg && r->ran) n += snprintf(o->small + n, sizeof(o->small) - (size_t)n, "  /  FG MODE %s", r->ran == 2 ? "PERFORMANCE" : "QUALITY");
        if (r->hz > 0) snprintf(o->small + n, sizeof(o->small) - (size_t)n, "  /  %d HZ", r->hz);
    }
    if (!in->fg) {
        SAY(CUK_IDLE, "Frame generation is off: you switched it off for this game.");
        if (cu_hopeless(in) == 2 && own >= 55) NOTE("The game makes 60 by itself. Frames are added to that only at 120 Hz.");
        else if (cu_hopeless(in)) NOTE("With it on, VCFG could not add frames in the last start either.");
        return;
    }
    if (in->old_engine) { SAY(CUK_IDLE, "This game runs on the first engine of VCFG, which keeps no notes."); NOTE("Its settings are on 01 GAMES."); return; }
    if (!r->have) { SAY(CUK_NONE, "Play this game for a minute, then look here."); return; }
    if (in->newer) { SAY(CUK_NONE, "The last start was too short to say anything."); NOTE("Play for a minute, then look here."); return; }
    if (r->fg && !known && r->play >= CU_MIN_PLAY) { SAY(CUK_NONE, "A setting was changed at the end of the last start."); NOTE("Play for a minute with it, then look here."); return; }
    if (r->fg && !known) { SAY(CUK_NONE, "The last start was too short to say anything."); NOTE("Play for a minute, then look here."); return; }
    if (r->fg) {
        if (cu_fast(r)) { SAY(CUK_IDLE, "The game makes %d by itself: too fast for generated frames at 60 Hz.", own); NOTE("They come when it is slower. On a 120 Hz TV VCFG can double every frame."); }
        else if (cu_full(r)) SAY(CUK_FULL, r->room < 0 ? "The game is slow here: it makes %d, you see %d." : "The GPU is full: the game makes %d, you see %d.", own, shown);   // room: measured on the canvas path only
        else SAY(CUK_GOOD, "Works: the game makes %d, you see %d.", own, shown);
        if (cu_fast(r)) return;
        if (r->fill) { if (o->kind == CUK_GOOD) NOTE("It runs at its own rate, and VCFG adds the frames it misses."); return; }
        if (o->kind == CUK_FULL && cu_searching(r)) NOTE("VCFG was still learning this game. Play it some minutes more, then look here.");
        else if (!strcmp(r->rung, "720") && in->srv_off) NOTE("Generated frames are 720p: BinLoader (Payload Server) was off. Turn it on in GoldHEN.");
        else if (!strcmp(r->rung, "720")) NOTE("Generated frames are 720p: the game is short of memory. That is normal.");
        else if (r->pct >= 0 && r->pct < CU_PCT_FULL) NOTE("%d of 100 frames got a generated one of their own, the others were shown twice.", r->pct);
        else if (r->mode == 1 && r->ran == 2 && !r->canvas && !in->classic) NOTE("Quality cannot run in this game, so VCFG uses Performance by itself.");
        else if (cu_held(r) && r->lock * (r->mult > 1 ? r->mult : 2) < r->hz) NOTE("Your FPS lock holds the game at %d.", r->lock);
        else if (o->kind == CUK_GOOD && r->all >= 0 && r->all < 50) NOTE("Only %d of 100 frames of the whole start had a generated one: menus, loading, or a full GPU.", r->all);
    } else if (!strcmp(r->why, "off")) SAY(CUK_IDLE, "Frame generation was off in the last start. It is on now.");
    else if (!strcmp(r->why, "native60") && !cu_later(r)) {
        if (r->hz >= 100) SAY(CUK_IDLE, "This game makes %d by itself. VCFG added nothing.", known ? own : 60);
        else SAY(CUK_IDLE, "This game already makes 60. On a 120 Hz TV VCFG can show 120.");
        if (r->hz < 100 && in->hz >= 100) NOTE("120 Hz is set, but the TV ran at 60. In the game: menu, Refresh rate.");
        else if (r->hz < 100 && known && own < 55) NOTE("It made %d at the end. If that is its rate, set FPS lock to 30 in 01 GAMES.", own);
    } else if (!strcmp(r->why, "hdr")) { SAY(CUK_IDLE, "HDR is on. VCFG needs it off."); NOTE("PS4 Settings > Sound and Screen > Video Output Settings > HDR."); }
    else if (r->next && known && own >= 55 && r->hz < 100) SAY(CUK_IDLE, "This game already makes 60. On a 120 Hz TV VCFG can show 120.");
    else if (!strcmp(r->why, "memory") && in->srv_off) {   // before the others: they would say that the game is the reason
        SAY(CUK_IDLE, "BinLoader was off: no memory for generated frames.");
        NOTE(in->paused ? "Turn on BinLoader (Payload Server): GoldHEN > Server Settings. Then press R3 here." : "Turn on BinLoader (Payload Server): GoldHEN > Server Settings. Then start the game again.");
    }
    else if (r->next && !strcmp(r->why, "memory")) { SAY(CUK_IDLE, "One more start is needed: close the game and start it again."); NOTE("The game took all the memory first. The next start keeps some for VCFG, and frames are expected then."); }
    else if (r->next || !strcmp(r->why, "restart")) { SAY(CUK_IDLE, "Close the game and start it again."); NOTE("Frame generation tries another way in the next start."); }
    else if (!strcmp(r->why, "memory") && (r->ups != in->ups || (r->hz >= 100 && in->hz < 100))) { SAY(CUK_IDLE, "A setting has changed since the last start: start the game once more."); NOTE("The game left no memory for generated frames then."); }
    else if (!strcmp(r->why, "memory")) { SAY(CUK_IDLE, "This game leaves no memory for generated frames."); NOTE("It runs as it does without VCFG."); }
    else if (!strcmp(r->why, "gpu") || !strcmp(r->why, "slow") || !strcmp(r->why, "alone")) { SAY(CUK_FULL, "The GPU is full: the game makes %d, and VCFG added nothing.", known ? own : 0); if (!known) SAY(CUK_FULL, "The GPU is full: VCFG added nothing."); }
    else if (!strcmp(r->why, "better")) { if (known) SAY(CUK_IDLE, "This game makes %d by itself. Generated frames would cost it more than they add.", own); else SAY(CUK_IDLE, "This game does better without generated frames."); NOTE("They come when it is slower. On a 120 Hz TV VCFG can double every frame."); }
    else if (!strcmp(r->why, "format") || !strcmp(r->why, "size")) SAY(CUK_IDLE, "VCFG cannot read the picture of this game yet.");
    else if (!strcmp(r->why, "path")) SAY(CUK_IDLE, "The game showed its picture in a way VCFG cannot add frames to.");
    else if (!strcmp(r->why, "unable")) SAY(CUK_IDLE, "VCFG cannot add frames to this game yet.");
    else if (!strcmp(r->why, "late") && r->all >= 5) SAY(CUK_IDLE, "At the end, generated frames came too late for this game.");   // the last minute only: below, how many it had before
    else if (!strcmp(r->why, "late")) { SAY(CUK_IDLE, "Generated frames come too late for this game, so VCFG adds none."); NOTE("The game keeps its own rate. VCFG tries again every few minutes."); }
    else if (!strcmp(r->why, "stall")) { SAY(CUK_IDLE, "Each generated frame stopped this game for half a second, so VCFG makes none."); NOTE("The game keeps its own rate. The next start tries again."); }
    else if (!strcmp(r->why, "counts")) SAY(CUK_IDLE, "This game would crash with generated frames, so VCFG adds none.");
    else if (!strcmp(r->why, "two_vcfg")) SAY(CUK_IDLE, "Two VCFG plugins are on in this game. Keep one.");
    else if (!strcmp(r->why, "paused") || !strcmp(r->why, "crashed")) SAY(CUK_IDLE, "Frame generation is held back here after a failure.");
    else if (!strcmp(r->why, "stopped")) { SAY(CUK_IDLE, "Frame generation stopped during the game."); NOTE("Send the logs, so that it can be fixed: 06 BETA, CROSS."); }
    else if (!strcmp(r->why, "noplay")) { SAY(CUK_NONE, "The last start showed only a menu or a still picture."); NOTE("Play for a minute, then look here."); }
    else if (!strcmp(r->why, "loading") || !strcmp(r->why, "starting") || !known) { SAY(CUK_NONE, "The last start was too short to say anything."); NOTE("Play for a minute, then look here."); }
    else if (!strcmp(r->why, "no_frames")) { SAY(CUK_IDLE, "VCFG saw no picture of this game."); NOTE("Send the logs, so that it can be fixed: 06 BETA, CROSS."); }
    else { SAY(CUK_IDLE, "No frames were generated, and VCFG does not know why."); NOTE("Send the logs, so that it can be fixed: 06 BETA, CROSS."); }
    if (!r->fg && !o->note[0] && r->all >= 5) NOTE("Earlier in that start %d of 100 frames had a generated one.", r->all);
#undef SAY
#undef NOTE
}
