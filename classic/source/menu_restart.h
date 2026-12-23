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
static int mr_row_waits(void)   // the selected row wants a new start: 1, and 2 when that is to try frame generation once more; -1 = known in a moment
{
    int vis[OPT_ROW_N + 3];
    OptState s;
    fg_config_t c = g_menu_edit;
    opt_state_now(&c, &s);
    int n = opt_menu_rows_cv(c.framegen, c.preset, c.fps_lock, g_canvas_mode, vis), sel = g_menu_sel;
    n = opt_menu_add_uncap(vis, opt_menu_add_render(vis, n, s.rm), s.uc);
    n = opt_menu_add_upscaler(vis, n, s.us);
    if (sel < 0 || sel >= n) return 0;
    if (vis[sel] == OPT_ROW_RENDER && s.rm == OPT_RM_LOOK) return -1;
    return !opt_wants_restart(opt_row_stat(&s, vis[sel])) ? 0 : vis[sel] == OPT_ROW_FG && s.fg_retry ? 2 : 1;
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
static void mr_go(uint64_t now)
{
    __atomic_store_n(&g_cfg_save_req, 1, __ATOMIC_RELEASE);
    if (menu_save_io(now)) { g_menu_open = 0; lg("MENU RESTART: the settings could not be saved, nothing done\n"); return; }   // the toast is there
    if (mr_saving()) { mr_say("SAVING, WAIT"); return; }
    const int hz = __atomic_load_n(&g_out_hz, __ATOMIC_ACQUIRE);
    lg("MENU RESTART: the player asked for it, starting /app0/eboot.bin again\n");
    rm_wanted(1);   // render_mode.h: not a start that died
    if (hz > 60) hz_revert();
    lg_drain();
    if (g_log) fflush(g_log);
    ua_restarts();
    const int saving = mr_saving();   // again, right in front of it: the display has taken its time
    const int32_t r = saving ? -1 : sceSystemServiceLoadExec("/app0/eboot.bin", NULL);
    if (!saving) lg("MENU RESTART: the system answered 0x%08x\n", (unsigned)r);
    if (r < 0) rm_wanted(0);
    __atomic_store_n(&g_hz_apply_req, r < 0 && hz > 60, __ATOMIC_RELEASE);   // the save asked for the rate again: not in a game that is ending
    mr_say(saving ? "SAVING, WAIT" : r < 0 ? "RESTART REFUSED: CLOSE + START GAME" : "RESTARTING THE GAME");
}
// io thread, behind menu_save_io
static void menu_restart_io(uint64_t now)
{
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
