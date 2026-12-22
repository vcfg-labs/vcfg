// menu_restart.h - the game starts itself again from the menu (part of main.c, io thread).
//
// Some rows only take effect at a start of the game (opt_wants_restart: their text says so). With the flag file
// LOG_DIR/menu_restart, looked for each time the menu opens, holding cross alone on such a row for MR_HOLD_US saves the menu
// and asks the system to run the game's own program again. Nothing else ever does that: no timer, no other button, no row that
// does not ask for it. Letting go in time, another button, another row or a pad nobody reads any more ends the hold.
//
// The call: sceSystemServiceLoadExec(path, argv) replaces the running program by another one of the same title, which is how
// games of several programs change between them. A game's own program is /app0/eboot.bin, and argv may be NULL: a published
// PS4 homebrew restarts itself with exactly this call. The new process has the title's id, so the plugin loader has to treat it
// as a start of the game; that has to be seen on a console before the flag file goes.
#define MR_HOLD_US 2000000ull
#define MR_PAD_US 250000ull
int32_t sceSystemServiceLoadExec(const char *path, char *const argv[]);

static int mr_row_waits(void)   // the selected row wants a new start
{
    int vis[OPT_ROW_N + 2];
    OptState s;
    fg_config_t c = g_menu_edit;
    opt_state_now(&c, &s);
    int n = opt_menu_rows_cv(c.framegen, c.preset, c.fps_lock, g_canvas_mode, vis), sel = g_menu_sel;
    n = opt_menu_add_uncap(vis, opt_menu_add_render(vis, n, s.rm), s.uc);
    return sel >= 0 && sel < n && opt_wants_restart(opt_row_stat(&s, vis[sel]));
}
static void mr_say(const char *t)
{
    g_menu_open = 0;            // a toast is not drawn over the open menu
    snprintf(g_osd_toast, sizeof(g_osd_toast), "%s", t);
    g_osd_toast_until = sceKernelGetProcessTime() + 5000000ull;
}
static void mr_go(uint64_t now)
{
    __atomic_store_n(&g_cfg_save_req, 1, __ATOMIC_RELEASE);
    if (menu_save_io(now)) { g_menu_open = 0; lg("MENU RESTART: the settings could not be saved, nothing done\n"); return; }   // the toast is there
    const int hz = __atomic_load_n(&g_out_hz, __ATOMIC_ACQUIRE);
    lg("MENU RESTART: the player asked for it, starting /app0/eboot.bin again\n");
    if (hz > 60) hz_revert();
    lg_drain();
    if (g_log) fflush(g_log);
    const int32_t r = sceSystemServiceLoadExec("/app0/eboot.bin", NULL);
    lg("MENU RESTART: the system answered 0x%08x\n", (unsigned)r);
    __atomic_store_n(&g_hz_apply_req, r < 0 && hz > 60, __ATOMIC_RELEASE);   // the save asked for the rate again: not in a game that is ending
    mr_say(r < 0 ? "RESTART REFUSED: CLOSE + START GAME" : "RESTARTING THE GAME");
}
// io thread, behind menu_save_io
static void menu_restart_io(uint64_t now)
{
    static int open, on, armed, row;
    static uint64_t since, ts, read_at;
    if (!g_menu_open) { open = g_mr_hold = 0; return; }
    if (!open) {
        Ps4Stat st;
        open = 1; armed = 0; since = 0;
        on = ps4_stat(LOG_DIR "/menu_restart", &st) == 0;
    }
    if (!on) return;
    if (ts != g_pad_last_ts) { ts = g_pad_last_ts; read_at = now; }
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
        if (mr_row_waits()) mr_go(now);
    }
}
