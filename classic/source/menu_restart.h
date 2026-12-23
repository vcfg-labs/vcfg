// menu_restart.h - the game starts itself again from the menu (part of main.c, io thread).
//
// Some rows only take effect at a start of the game (opt_wants_restart: their text says so). Holding cross alone on such a row
// for MR_HOLD_US saves the menu and asks the system to run the game's own program again. Nothing else ever does that: no timer,
// no other button, no row that does not ask for it. Letting go in time, another button, another row or a pad nobody reads any
// more ends the hold.
//
// The call: sceSystemServiceLoadExec(path, argv) replaces the running program by another one of the same title, which is how
// games of several programs change between them. A game starts with /app0/eboot.bin, and argv may be NULL. Seen on a base
// console (2026-12-23): about 40 s later the title is back, the plugin loader has treated the new process as a start of the
// game, and what was chosen in the menu is in force.
// A game that is in a second program of its own (another file, or an eboot.bin in a folder below /app0) does not get the
// offer: what that program was told at its start is not known here, and neither is what the first one does without it.
//
// Not while a save is open: the game writes into a folder that the system mounts for it, /savedata0 to /savedata15, and what it
// wrote counts when the folder is given back. A mounted folder is on another device than the root, whether an empty one stays
// behind or not (from the names and from how a file system works; not seen on a console yet). A save that is only read keeps the
// player waiting as well. Not covered: the small save memory that a game hands to the system without a folder.
//
// Before the call everything of ours comes to rest, in this order and each step with a limit of its own (mr_rest): the message is
// on the screen, nothing more is generated and the GPU is done with ours, the display is back at 60 Hz and has stayed there, and the
// game's thread waits behind its last flip until that is shown. The buffers stay registered: the kernel takes them back with the
// process, as whenever a game is closed. A display that does not come back to 60 Hz: no restart, the game goes on.
#define MR_HOLD_US 2000000ull
#define MR_SEEN_US 300000ull      // the message: three frames of the game, or this long
#define MR_GPU_US 200000ull       // the last generated frame on the GPU
#define MR_STILL_US 2000000ull    // 60 Hz read without a break for this long: the link and its copy protection were seen to settle 0.2 s before the call
#define MR_STILL_MAX_US 6000000ull
#define MR_IDLE_US 500000ull      // the last flips
#define MR_WAIT_US 10000000ull    // the game's thread waits no longer than this, also when the system never ends the program
#define MR_PAD_US 250000ull
int32_t sceSystemServiceLoadExec(const char *path, char *const argv[]);

static int g_mr_first = -1;       // the running program is the game's first: not asked yet, no, yes
static int mr_first_program(void)
{
    if (g_mr_first >= 0) return g_mr_first;
    OrbisKernelModuleInfo mi;
    struct proc_info pi;
    memset(&pi, 0, sizeof(pi));
    if (sys_sdk_proc_info(&pi) != 0) pi.path[0] = 0;
    pi.path[sizeof(pi.path) - 1] = 0;
    const char *in = strstr(pi.path, "/app0/");
    g_mr_first = rs_image(&mi) && (!in || !strcmp(in, "/app0/eboot.bin"));   // the path counts only where it is told
    lg("MENU RESTART: %s (%s)\n", g_mr_first ? "offered" : "not offered, the game is in another program than its first", pi.path);
    return g_mr_first;
}
static int mr_row_waits(void)   // the selected row wants a new start: 1, and 2 when that is to try frame generation once more
{
    int vis[OPT_ROW_N + 3];
    OptState s;
    fg_config_t c = g_menu_edit;
    opt_state_now(&c, &s);
    int n = opt_menu_rows_cv(c.framegen, c.preset, c.fps_lock, g_canvas_mode, vis), sel = g_menu_sel;
    n = opt_menu_add_uncap(vis, opt_menu_add_render(vis, n, s.rm), s.uc);
    n = opt_menu_add_upscaler(vis, n, s.us);
    return sel < 0 || sel >= n || !opt_wants_restart(opt_row_stat(&s, vis[sel])) ? 0 : vis[sel] == OPT_ROW_FG && s.fg_retry ? 2 : 1;
}
static void mr_say(const char *t)
{
    g_menu_open = 0;            // a toast is not drawn over the open menu
    snprintf(g_osd_toast, sizeof(g_osd_toast), "%s", t);
    g_osd_toast_until = sceKernelGetProcessTime() + 5000000ull;
}
static int mr_saving(void)   // 1 = a save is open
{
    char p[16];
    Ps4Stat root, st;
    const int known = ps4_stat("/", &root) == 0;
    for (int i = 0; i < 16; i++) {
        snprintf(p, sizeof(p), "/savedata%d", i);
        if (ps4_stat(p, &st) != 0 || (known && st.st_dev == root.st_dev)) continue;
        lg("MENU RESTART: %s is open, the game may be saving: not now\n", p);
        return 1;
    }
    return 0;
}
static int mr_flips_left(void)   // flips that are not on the screen yet; 0 where nobody can tell
{
    VoFlipStatus fs;
    memset(&fs, 0, sizeof(fs));
    if (g_handle < 0 || read_flip_status(g_handle, &fs) != 0) return 0;
    return (fs.flipPendingNum > 0 ? (int)fs.flipPendingNum : 0) + (fs.gcQueueNum > 0 ? (int)fs.gcQueueNum : 0);
}
static int mr_rest(int hz)   // 1: the program can be replaced. 0: the display is not at 60 Hz
{
    const uint64_t t0 = sceKernelGetProcessTime();
    const uint32_t f0 = g_flips + g_vo_submit_flips;
    while (g_flips + g_vo_submit_flips - f0 < 3u && sceKernelGetProcessTime() - t0 < MR_SEEN_US) sceKernelUsleep(5000);
    if (g_inject_on == 8 && g_mbuf_state == 1) (void)valve_hibernate_and_drain_gpu();   // comes back by itself (try_recover_hibernated_work_at)
    const uint64_t t1 = sceKernelGetProcessTime();
    while (canvas_release_blocked() && sceKernelGetProcessTime() - t1 < MR_GPU_US) sceKernelUsleep(1000);
    const uint64_t t2 = sceKernelGetProcessTime();
    int out = 60;
    if (hz > 60) {
        hz_revert();
        uint64_t t = sceKernelGetProcessTime(), since = t;
        const uint64_t end = t + MR_STILL_MAX_US;
        while (t - since < MR_STILL_US && t < end) {
            sceKernelUsleep(50000);
            t = sceKernelGetProcessTime();
            out = hz_query_active(g_hz_vo_mod);
            if (out != 60) since = t;
        }
        if (t - since < MR_STILL_US) { STAGE("MENU RESTART: the display is not back at 60 Hz (%d), nothing done", out); return 0; }
        if (g_inject_on == 8 && g_mbuf_state == 1) (void)valve_hibernate_and_drain_gpu();   // it may have come back meanwhile
    }
    const uint64_t t3 = sceKernelGetProcessTime();
    __atomic_store_n(&g_mr_hold_until, t3 + MR_WAIT_US, __ATOMIC_RELEASE);
    int left = 1, still = 0;
    while (still < 3 && sceKernelGetProcessTime() - t3 < MR_IDLE_US) {   // three looks in a row: a flip may be on its way in
        sceKernelUsleep(10000);
        left = mr_flips_left();
        still = left || canvas_release_blocked() ? 0 : still + 1;
    }
    STAGE("MENU RESTART: at rest: message %u ms, GPU %u ms, 60 Hz %u ms, flips %u ms%s (%d left)", (unsigned)((t1 - t0) / 1000u), (unsigned)((t2 - t1) / 1000u),
       (unsigned)((t3 - t2) / 1000u), (unsigned)((sceKernelGetProcessTime() - t3) / 1000u), still < 3 ? ", NOT all through" : "", left);
    return 1;
}
static void mr_go(uint64_t now)
{
    __atomic_store_n(&g_cfg_save_req, 1, __ATOMIC_RELEASE);
    if (menu_save_io(now)) { g_menu_open = 0; lg("MENU RESTART: the settings could not be saved, nothing done\n"); return; }   // the toast is there
    if (mr_saving()) { mr_say("SAVING, WAIT"); return; }
    const int hz = __atomic_load_n(&g_out_hz, __ATOMIC_ACQUIRE);
    lg("MENU RESTART: the player asked for it, starting /app0/eboot.bin again\n");
    mr_say("RESTARTING THE GAME");
    g_osd_toast_until = sceKernelGetProcessTime() + 2u * MR_WAIT_US;   // the last thing on the screen
    rm_wanted(1);   // render_mode.h: not a start that died
    const int rest = mr_rest(hz);
    const int saving = rest && mr_saving();   // again: this has taken its time
    int32_t r = -1;
    if (rest && !saving) {
        ua_restarts();
        hz_try_over(0, 1);
        STAGE("MENU RESTART: starting /app0/eboot.bin");
        lg_drain();
        if (g_log) fflush(g_log);
        r = sceSystemServiceLoadExec("/app0/eboot.bin", NULL);
        lg("MENU RESTART: the system answered 0x%08x\n", (unsigned)r);
    }
    __atomic_store_n(&g_hz_apply_req, r < 0 && hz > 60 ? HZ_ASKED : 0, __ATOMIC_RELEASE);   // the save asked for the rate again: not in a game that is ending
    if (r >= 0) return;   // the game's thread goes on waiting, MR_WAIT_US at most: this program ends here
    __atomic_store_n(&g_mr_hold_until, 0ull, __ATOMIC_RELEASE);
    rm_wanted(0);
    mr_say(saving ? "SAVING, WAIT" : "RESTART REFUSED: CLOSE + START GAME");
}
// io thread, behind menu_save_io
static void menu_restart_io(uint64_t now)
{
    static int open, armed, row;
    static uint32_t news;
    static uint64_t since, read_at;
    if (!g_menu_open) { open = g_mr_hold = 0; return; }
    if (!open) { open = 1; armed = 0; since = 0; }
    if (!mr_first_program()) return;
    if (news != g_pad_news) { news = g_pad_news; read_at = now; }
    const uint32_t b = g_pad_last_raw & 0xFFFFu;
    const int asked = __atomic_load_n(&g_hz_confirm_until, __ATOMIC_ACQUIRE) != 0;   // cross answers for the new output rate
    if (b != PAD_CROSS || now - read_at > MR_PAD_US || g_menu_sel != row || asked) {
        armed = !(b & PAD_CROSS) && !asked;   // a hold begins with a press on the row
        since = 0; row = g_menu_sel; g_mr_hold = 1;
        return;
    }
    if (!armed) return;
    if (!since) {
        if (mr_row_waits()) { since = now; g_mr_hold = 2; } else armed = 0;
    } else if (now - since >= MR_HOLD_US) {
        armed = 0; since = 0; g_mr_hold = 1;
        const int waits = mr_row_waits();
        if (waits == 2) safe_state_write(1);   // display memory taken late, and one start that does not arrive ends it again
        if (waits) mr_go(now);
    }
}
