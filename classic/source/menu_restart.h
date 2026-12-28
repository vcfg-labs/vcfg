// menu_restart.h - the game starts itself again from the menu (part of main.c, io thread).
//
// Some rows only take effect at a start of the game (opt_wants_restart: their text says so). Cross on such a row applies what is
// chosen, as on every row, and asks on the bottom line of the menu, because what the player has not saved in the game is lost. Cross once
// more within MR_ASK_US saves the menu and asks the system to run the game's own program again. Nothing else ever does that: no timer, no
// other button, no row that does not ask for it. Any other button takes the question back, circle does only that (main.c pad_menu_real).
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
// All that time (4 to 6 s at 120 Hz) g_menu_open is 2: the message is there in place of the menu, no button works anything, and the game
// goes on getting a pad that nobody touches (pad_keep.h).
#define MR_SEEN_US 300000ull      // the message: three frames of the game, or this long
#define MR_GPU_US 200000ull       // the last generated frame on the GPU
#define MR_STILL_US 2000000ull    // 60 Hz read without a break for this long: the link and its copy protection were seen to settle 0.2 s before the call
#define MR_STILL_MAX_US 6000000ull
#define MR_IDLE_US 500000ull      // the last flips
#define MR_WAIT_US 10000000ull    // the game's thread waits no longer than this, also when the system never ends the program
int32_t sceSystemServiceLoadExec(const char *path, char *const argv[]);
static void start_wanted(int on);   // start_wanted.h: not a start that died, for everything that would take it for one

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
static int mr_row_waits(void)   // the selected row wants a new start: 1, and 2 when that is to try frame generation once more; -1 = known in a moment
{
    int vis[OPT_ROW_N + 3];
    OptState s;
    fg_config_t c = g_menu_edit;
    opt_state_now(&c, &s);
    int n = opt_menu_rows_cv(c.framegen, c.preset, c.fps_lock, g_canvas_mode, vis);
    n = opt_menu_add_post(vis, n, s.post);
    n = opt_menu_add_uncap(vis, opt_menu_add_render(vis, n, s.rm), s.uc);
    n = opt_menu_add_upscaler(vis, n, s.us);
    const int sel = opt_menu_index_of(vis, n, g_menu_row);
    if (sel < 0) return 0;
    if (vis[sel] == OPT_ROW_RENDER && s.rm == OPT_RM_LOOK) return -1;
    return !opt_wants_restart(opt_row_stat(&s, vis[sel])) ? 0 : vis[sel] == OPT_ROW_FG && s.fg_retry ? 2 : 1;
}
static void mr_say(const char *t)
{
    g_menu_open = 0;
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
    lr_now();   // last_run.h
    snprintf(g_osd_toast, sizeof(g_osd_toast), "RESTARTING THE GAME");   // not mr_say: the menu does not close in between
    g_osd_toast_until = sceKernelGetProcessTime() + 3u * MR_WAIT_US;   // the last thing on the screen
    __atomic_store_n(&g_menu_open, 2, __ATOMIC_RELEASE);
    start_wanted(1);
    const int rest = mr_rest(hz);
    const int saving = rest && mr_saving();   // again: this has taken its time
    int32_t r = -1;
    if (rest && !saving) {
#ifdef VCFG_NETPOOL
        own_restarts();
#endif
        STAGE("MENU RESTART: starting /app0/eboot.bin");
        lg_drain();
        if (g_log) fflush(g_log);
        r = sceSystemServiceLoadExec("/app0/eboot.bin", NULL);
        lg("MENU RESTART: the system answered 0x%08x\n", (unsigned)r);
    }
    __atomic_store_n(&g_hz_apply_req, r < 0 && hz > 60 ? HZ_ASKED : 0, __ATOMIC_RELEASE);   // the save asked for the rate again: not in a game that is ending
    if (r >= 0) return;   // the game's thread goes on waiting, MR_WAIT_US at most: this program ends here
    __atomic_store_n(&g_mr_hold_until, 0ull, __ATOMIC_RELEASE);
    start_wanted(0);
    if (hz > 60) hz_io_tick(sceKernelGetProcessTime());   // first the picture: the change takes 2 s, and its own message would take the place of this one
    if (__atomic_load_n(&g_hz_confirm_until, __ATOMIC_ACQUIRE)) g_menu_open = 0;   // it asks
    else mr_say(saving ? "SAVING, WAIT" : "RESTART REFUSED: CLOSE + START GAME");
}
// io thread, behind menu_save_io
static void menu_restart_io(uint64_t now)
{
    if (g_menu_open == 2) {   // the system took the call: this program ends here. Has it not by then, the game goes on
        if (now >= __atomic_load_n(&g_mr_hold_until, __ATOMIC_ACQUIRE)) g_menu_open = 0;
        return;
    }
    g_mr_can = g_menu_open && mr_first_program();
    if (!g_mr_can || __atomic_load_n(&g_hz_confirm_until, __ATOMIC_ACQUIRE)) {   // cross answers for the new output rate
        __atomic_store_n(&g_mr_until, 0, __ATOMIC_RELEASE);
        g_mr_press = 0;
        return;
    }
    const int press = __atomic_exchange_n(&g_mr_press, 0, __ATOMIC_ACQ_REL);
    if (!press) return;
    const int waits = mr_row_waits();
    __atomic_store_n(&g_mr_until, press == 1 && waits > 0 ? now + MR_ASK_US : 0, __ATOMIC_RELEASE);
    if (waits < 0) g_mr_press = press;
    if (press != 2 || waits <= 0) return;
    if (waits == 2) safe_state_write(1);   // display memory taken late, and one start that does not arrive ends it again
    mr_go(now);
}
