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
#define MR_HOLD_US 2000000ull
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
