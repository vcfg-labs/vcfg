// SEARCH MARK: the search for the game's vectors walks the game's own command lists on its thread. A start behind an update searches with
// nothing remembered, and where that ends the game it would end it at every start, while the crash handler would blame our memory and switch
// generation off after two of them. So the search answers for itself, in LOG_DIR/search-<TITLE>.lost:
//   a crash in a walk, or early in a start that is searching (and no memory was refused): no search in this version, and nothing else is
//   adapted. The next start runs without one; if it dies early too, the search was not it: that crash and all later
//   ones outside a walk count as ever.
//   "No search" holds for every walk: the canvas', the scan-only one behind a refusal, and those of a classic start (gv_search_close).
//   an end without a word (a game with a signal handler of its own, a console that stands still, a cut of the power, a game that was killed from
//   outside): the second one in a row counts. start_mark.h tells some of them apart, but not a console that hung from one whose plug was pulled. A game that was closed says nothing, nor does one of which nobody knows who was in front.
// "<why> v=<version>" is a pause (busy_memo.h mark_holds, the launcher's CHECK-UP and RETRY), "armed: .." is a start that has not told yet.
// Part of main.c; the rules: tools/tests/test_search_mark.py
#pragma once
/* search mark core */
enum { SH_NONE, SH_CLOSED, SH_COUNT, SH_AGAIN, SH_FREE };   // no mark; no search; this end counts: write the mark; the first one: search once more; it was not the search
static inline int sh_judge(const char *b, const char *ver, unsigned run)
{
    int missed;
    if (!b[0]) return SH_NONE;
    if (mark_holds(b, ver)) return strncmp(b, "cleared", 7) ? SH_CLOSED : SH_FREE;
    const int j = sm_judge(b, run, &missed);
    if (j == SM_VERDICT || j == SM_CLOSED || !strstr(b, ver)) return SH_NONE;       // of another version, or a closed game
    if (j == SM_STOOD) return missed ? SH_COUNT : SH_AGAIN;
    if (strlen(b) <= SM_MISSED_AT || b[SM_FRONT_AT] == SM_NOT_KNOWN) return SH_NONE;
    return missed ? SH_COUNT : SH_AGAIN;
}
// a crash: 1 = the search answers for it. early: before the frame the other counts of crashes end at
static inline int sh_blame(int in_walk, int searching, int early, int refused) { return in_walk || (searching && early && !refused); }
/* end search mark core */
#ifndef SH_HOST_TEST
static struct { volatile int armed; int closed, said, freed, missed, wanted; char front, why[100]; SmLook look; } g_smk;
static void sh_path(char *p, size_t n) { snprintf(p, n, LOG_DIR "/search-%s.lost", g_title_id); }
static void sh_put(const char *t)   // also called by the crash handler: no lock, no log
{
    char p[96];
    sh_path(p, sizeof(p));
    const int fd = sceKernelOpen(p, 0x601, 0666);
    if (fd < 0) return;
    sceKernelWrite(fd, t, strlen(t));
    sceKernelFsync(fd);
    sceKernelClose(fd);
}
static void sh_drop(void) { char p[96]; sh_path(p, sizeof(p)); sceKernelUnlink(p); }
static void search_mark_load(void)   // plugin_load, behind gv_probe_load
{
    char p[96], t[128] = {0};
    sh_path(p, sizeof(p));
    if (!flag_fd_text(sceKernelOpen(p, 0, 0), t, sizeof(t))) return;
    const int j = sh_judge(t, VCFG_TRACE_VERSION, start_run());
    STAGE("search mark: '%s' -> %s", t, j == SH_NONE ? "says nothing" : j == SH_AGAIN ? "one start ended without a word, searched once more" : j == SH_FREE ? "a start without a search crashed too, searched as ever" : "no search in this version");
    if (j == SH_NONE) { sh_drop(); return; }
    g_smk.missed = j == SH_AGAIN; g_smk.freed = j == SH_FREE;
    if (j == SH_AGAIN || j == SH_FREE) return;
    if (j == SH_COUNT) sh_put("two starts in a row ended without a word while they searched v=" VCFG_TRACE_VERSION "\n");
    snprintf(g_smk.why, sizeof(g_smk.why), "%s", j == SH_COUNT ? "two starts in a row ended without a word while they searched" : t);
    g_smk.closed = 1; g_search_closed = 1;
    gv_search_close();   // RETRY in the VCFG app searches again
}
static void search_mark_io(uint64_t now)   // io thread, in front of gv_io_tick: the mark is there before the first walk
{
    static uint64_t next;
    if (g_smk.closed && !g_smk.said) { g_smk.said = 1; lg("SEARCH CLOSED by " LOG_DIR "/search-%s.lost: %s. No game vectors in this version, not the stored ones either; RETRY in the app opens it\n", g_title_id, g_smk.why); }
    if (g_smk.closed || g_smk.freed || g_smk.wanted || __atomic_load_n(&g_in_crash, __ATOMIC_ACQUIRE)) return;
    const int on = gv_searching();
    if (!on) { if (g_smk.armed) { g_smk.armed = 0; g_smk.missed = 0; sh_drop(); } return; }
    if (g_smk.armed && now < next) return;
    next = now + 250000ull;
    const char f = pro_front_look(&g_smk.look, now);
    if (g_smk.armed && f == g_smk.front) return;
    char t[128];
    sm_text(t, sizeof(t), start_run(), g_smk.missed, "searching for vectors, " VCFG_TRACE_VERSION);
    t[SM_FRONT_AT] = g_smk.front = f;
    sh_put(t);
    g_smk.armed = 1;
}
static void search_wanted(int on)   // start_wanted.h: the player asks for a new start, this end says nothing
{
    g_smk.wanted = on;
    if (on && g_smk.armed) { g_smk.armed = 0; sh_drop(); }
}
static int search_crashed(const void *uctx, int early)
{
    const uintptr_t sp = uctx ? (uintptr_t)((const uint64_t *)uctx)[31] : 0;   // uc[31] = RSP, [28] = RIP
    const int walk = sp && gv_in_walk(sp);
    if (g_smk.closed) { if (early && !walk) sh_put("cleared: a start without a search crashed too v=" VCFG_TRACE_VERSION "\n"); return 0; }
    if (!sh_blame(walk, g_smk.armed && !RM_TRYING && !UA_TRYING && !CR_TRYING && !XL_TRYING, early, g_dbg_alloc_fail > 0 || g_crash_game_oom)) {
        if (g_smk.armed) sh_drop();
        return 0;
    }
    sh_put(walk ? "a walk of the game's lists crashed v=" VCFG_TRACE_VERSION "\n" : "a start that searched crashed v=" VCFG_TRACE_VERSION "\n");
    return 1;
}
#endif
