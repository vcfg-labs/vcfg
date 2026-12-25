// CANVAS RESERVE: a start without memory for the canvas teaches the next one. Included by main.c.
// canvres-<title>.txt: the canvas found no memory, and the game had asked how much is free and left what we had taken off that answer, 8 MB. So it
// goes by the answer, and the next start takes CV_BOOT_RESERVE off it, the room for the whole canvas. CUSA05571 always gets it (the built-in list)
// and runs well with it: 32 MB of the 1.3 to 3 GB such games take at once. In the testers' logs of 2026-12-24 seven of 39 titles without memory for
// the canvas ask, and have no FlexibleMemory for a pool either (sysflex.h).
// canvres-<title>.lost: it did not work. Not again in this version.
// A start with it is on trial until the game has shown frames for a minute (ok 1). A trial start that crashed ends it; one that ended before frame 120
// without a report may have been closed by the player and is tried once more; one that showed frames and ended within the minute, three times more. What dies on
// trial is the reserve's fault and nobody else's: the other self-healers forget that start (rm_blame) and the crash handler adapts nothing. Where it has
// worked, only two starts in a row that crash end it. One thing on trial at a time: it waits for a render size or a frame limit (render_mode.h, uncap_auto.h).
#ifndef VCFG_CANVAS_RESERVE_H
#define VCFG_CANVAS_RESERVE_H
#define CR_SURE_US 60000000ull
#define CR_SURE_FLIPS 1200u          // in that minute: a game that stands still proves nothing
typedef struct { int ok, tries, seen, bad, open; long long crash; } CrMemo;   // open: a start with it has begun, crash: the report that was there then
static CrMemo g_cr;
static int g_cr_over;                // this start has nothing more to say
static void rm_blame(void);          // render_mode.h
static long long rm_crash_sig(void);
/* canvas reserve core */
enum { CR_NONE = 0, CR_WRITE, CR_DROP, CR_WAIT };
// there: canvres-<title>.txt is on the disk, but this start did without it
static int cr_refuse_step(int on, int lowmem, int had, int there, int asked, int lost)
{
    if (!on || !lowmem) return CR_NONE;
    return had ? CR_DROP : there ? CR_WAIT : asked && !lost ? CR_WRITE : CR_NONE;
}
// plugin_load: how did the last start with it end? crash: a new report. excused: something else was on trial there and has taken the blame. 1 = give it up
static int cr_settle(CrMemo *m, int crash, int excused)
{
    if (!m->open) return 0;
    m->open = 0;
    if (m->ok) { m->bad = crash && !excused ? m->bad + 1 : 0; return m->bad >= 2; }
    return crash || m->tries >= (m->seen ? 4 : 2);
}
static long long cr_num(const char *t, const char *key)
{
    const char *p = strstr(t, key);
    long long v = 0;
    if (p) for (p += strlen(key); *p >= '0' && *p <= '9'; p++) v = v * 10 + (*p - '0');
    return v;
}
static int cr_parse(const char *t, CrMemo *m)
{
    memset(m, 0, sizeof(*m));
    if (!strstr(t, " v=")) return 0;   // cut off: no memo
    m->ok = cr_num(t, " ok ") != 0; m->tries = (int)cr_num(t, " tries "); m->seen = cr_num(t, " seen ") != 0;
    m->bad = (int)cr_num(t, " bad "); m->open = cr_num(t, " open ") != 0; m->crash = cr_num(t, " crash ");
    return 1;
}
/* end canvas reserve core */
static void cr_path(char *p, size_t n, const char *end) { snprintf(p, n, LOG_DIR "/canvres-%s.%s", g_title_id, end); }
static int cr_load(CrMemo *m)
{
    char p[64], t[160];
    cr_path(p, sizeof(p), "txt");
    memset(m, 0, sizeof(*m));
    return flag_fd_text(sceKernelOpen(p, 0, 0), t, sizeof(t)) && cr_parse(t, m);
}
static int cr_read(void) { CrMemo m; return cr_load(&m); }
static int cr_lost_read(void)
{
    char p[64], t[160];
    cr_path(p, sizeof(p), "lost");
    return flag_fd_text(sceKernelOpen(p, 0, 0), t, sizeof(t)) && mark_holds(t, VCFG_TRACE_VERSION);
}
static int cr_put(const char *end, const char *t, int n)   // 1 = on the disk, whole; the old file stays when it does not fit
{
    char p[64], tmp[64];
    cr_path(p, sizeof(p), end);
    cr_path(tmp, sizeof(tmp), "tmp");
    const int fd = sceKernelOpen(tmp, 0x601 /*O_WRONLY|O_CREAT|O_TRUNC*/, 0666);
    if (fd < 0) return 0;
    const long w = (long)sceKernelWrite(fd, t, (size_t)n);
    const int kept = sceKernelFsync(fd) >= 0;   // a hang may need the power switch: the mark has to be there after it
    sceKernelClose(fd);
    return kept && w == n && sceKernelRename(tmp, p) >= 0;
}
static int cr_save(const CrMemo *m)
{
    char t[160];
    return cr_put("txt", t, snprintf(t, sizeof(t), "reserve ok %d tries %d seen %d bad %d open %d crash %lld v=%s\n", m->ok, m->tries, m->seen, m->bad, m->open, m->crash, VCFG_TRACE_VERSION));
}
static void cr_drop(const char *why)
{
    char p[64], t[160];
    g_cr_over = 1;   // first: the io thread writes the .txt no more
    cr_path(p, sizeof(p), "txt");
    sceKernelUnlink(p);
    cr_put("lost", t, snprintf(t, sizeof(t), "%s v=%s\n", why, VCFG_TRACE_VERSION));
}
// A refusal of this start: 1 = the next one asks for the room (no classic memo then)
static int cr_on_refuse(const char *why)
{
    const int st = cr_refuse_step(g_ss_enabled && g_canvas_mode && g_is_neo <= 0, why && strstr(why, "LOWMEM") != NULL, g_cv_res_memo, cr_read(), g_avail_reserve_n > 0u, cr_lost_read());
    if (st == CR_DROP) {
        cr_drop("no memory for the canvas with the reserve either");
        STAGE("canvas reserve: frame %u refused %s with 0x%x bytes less told to the game (%u answers) -> not again in this version", g_flips, why, CV_BOOT_RESERVE, g_cv_boot_reserve_n);
    } else if (st == CR_WAIT) {
        STAGE("canvas reserve: frame %u refused %s, this start did without the room -> the next one keeps it", g_flips, why);
        return 1;
    } else if (st == CR_WRITE) {
        const CrMemo m = { 0 };
        if (!cr_save(&m)) return 0;
        STAGE("canvas reserve: frame %u refused %s, the game took all but the 8 MB it was not told of (%u answers) -> canvres-%s.txt: the next start keeps 0x%x for the canvas",
              g_flips, why, g_avail_reserve_n, g_title_id, CV_BOOT_RESERVE);
        return 1;
    }
    return 0;
}
static void cr_last_start(void)   // plugin_load, after rm_last_start and before the other self-healers look at the last start
{
    if (!cr_load(&g_cr) || !g_cr.open) return;
    const long long sig = rm_crash_sig();
    const int crash = sig && sig != g_cr.crash, tried = !g_cr.ok, seen = g_cr.seen, drop = cr_settle(&g_cr, crash, g_rm_blamed);
    STAGE("canvas reserve: the last start with it (%s, try %d, %u in a row): %s%s -> %s", tried ? "on trial" : "it has worked", g_cr.tries, (unsigned)g_cr.bad,
          crash ? "crash report" : seen || !tried ? "frames shown" : "ended before frame 120", g_rm_blamed ? ", something else was on trial" : "",
          drop ? "not again in this version" : "kept");
    if (tried && (crash || !seen)) rm_blame();
    if (drop) cr_drop(crash ? "a start with the reserve crashed" : "starts with the reserve ended early");
    else cr_save(&g_cr);
}
// plugin_load, before the game asks for memory; canvas: this start may run the canvas
static void cr_boot(int canvas)
{
    CrMemo m;
    if (!canvas || !g_ss_enabled || g_is_neo > 0 || !cr_load(&m)) return;
    if (!m.ok && (g_rm_trying || g_ua_trying)) { STAGE("canvas reserve: not in this start, something else is on trial"); return; }
    if (!m.ok) { m.tries++; m.seen = 0; }
    m.open = 1;
    m.crash = rm_crash_sig();
    if (!cr_save(&m)) { STAGE("canvas reserve: canvres-%s.txt cannot be written: not in this start", g_title_id); return; }
    g_cr = m;
    g_cv_res_memo = 1;
    g_cr_trying = !m.ok;
    STAGE("canvas reserve: canvres-%s.txt -> a canvas start tells the game of less memory (%s)", g_title_id, m.ok ? "it has worked" : "on trial");
}
static void cr_io(uint64_t now)   // io thread, from frame 120 on
{
    static uint64_t t0;
    static uint32_t f0;
    if (!g_cv_res_memo || g_cr_over) return;
    const uint32_t flips = g_flips + g_vo_submit_flips;
    if (!t0) {
        if (flips < INJECT_AFTER_FLIPS) return;
        t0 = now; f0 = flips;
        if (!g_cv_boot_reserve_n) {   // no answer was cut: a classic start after all, or the game did not ask this time
            g_cr.open = 0;
            if (!g_cr.ok) g_cr.tries--;
            g_cr_over = 1; g_cr_trying = 0;
        } else if (g_cr.ok) { g_cr_over = 1; return; }
        else g_cr.seen = 1;
        cr_save(&g_cr);
        return;
    }
    if (now - t0 < CR_SURE_US) return;
    if (flips - f0 >= CR_SURE_FLIPS) {
        g_cr.ok = 1; g_cr.tries = g_cr.bad = 0;
        g_cr_over = 1; g_cr_trying = 0;
        cr_save(&g_cr);
        lg("canvas reserve: the game runs with it, canvres-%s.txt stays\n", g_title_id);
    }
    t0 = now; f0 = flips;
}
#endif
