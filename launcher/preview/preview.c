// PC preview: renders a launcher screen into a caller buffer. Built as a DLL by preview.py. The words of 05 CHECK-UP come from the app's own rules (checkup.h).
#include "../src/app.h"

// A game's last start, for the scenes of 05 CHECK-UP
#define LAST "version=2.38\nengine=canvas\nmult=2\nlast_s=60\nplay_s=1840\nend=unknown\nsize=1920x1080\nhdr=0\nlock=60\nupscaling=off/off\nunlock=0/off\ntier=0\n"
static void start_of(Game *g, const char *last)
{
    CuIn *in = &g->cu.in;
    cu_parse(last, &in->last);
    in->fg = g->s.fg; in->fg_ver = 1; in->hz = 60; in->lock = 60;
    cu_judge(in, &g->cu.out);
}

static App g_app;
static Fonts g_fonts;
static Arena g_arena;

__declspec(dllexport) int vcfg_preview(uint32_t *px, int w, int h, const uint8_t *logo, const uint8_t *text, const uint8_t *mono,
                                       uint8_t *mem, size_t memsize, int scene, int ngames, const char **titles, const char **ids,
                                       const uint8_t **icons, const int *iw, const int *ih)
{
    const int light = scene >= 100;   // scene + 100: the same screen in the light theme
    scene %= 100;
    g_arena = (Arena){ mem, memsize, 0 };
    if (!face_init(&g_fonts.logo, logo, 124, &g_arena) || !face_init(&g_fonts.title, text, 37, &g_arena) ||
        !face_init(&g_fonts.mono, mono, 25, &g_arena) || !face_init(&g_fonts.num, logo, 80, &g_arena) ||
        !face_init(&g_fonts.big, logo, 150, &g_arena)) return -1;
    ui_memset(&g_app, 0, sizeof(g_app));
    App *a = &g_app; a->f = &g_fonts;
    a->defaults = SETTINGS_DEFAULT;
    a->overlay_pos = 4; a->overlay_opacity = 80; a->plugin_state = 1;
    for (int i = 0; i < ngames && i < 24; i++) {
        Game *g = &a->games[i];
        for (int k = 0; titles[i][k] && k < 63; k++) g->title[k] = titles[i][k];
        for (int k = 0; ids[i][k] && k < 11; k++) g->id[k] = ids[i][k];
        g->engine = i == 0 ? ENGINE_NEW : ENGINE_CLASSIC; g->installed = i < 4; g->testing = i == 3;
        g->icon = icons[i]; g->iw = iw[i]; g->ih = ih[i];
        g->opt = GAMEOPT_DEFAULT;
        g->s = (Settings){ i != 3, i == 1, 40, 1, 0, 0, 1, i == 0 ? 1 : 0, i == 0 ? 120 : 60, i == 0 ? 4 : 2 };
    }
    a->ngames = ngames;
    ui_memcpy(a->version, "2.37", 5);
    ui_memcpy(a->console_id, "A1B2C3D4", 9);
    a->dark_theme = (scene == 9) ? 0 : 1;
    a->notify = 1;
    a->tab = scene == 2 ? TAB_DEFAULTS : scene == 3 ? TAB_OVERLAY : scene == 4 ? TAB_INSTALL :
             ((scene >= 6 && scene <= 9) || scene >= 16) ? TAB_CHECK : (scene >= 10 && scene <= 12) ? TAB_BETA : TAB_GAMES;
    if (scene >= 10 && scene <= 12) {   // ENGSEL: 06 BETA with each FG path value
        a->fg_path = scene - 10; a->pro_try = scene == 11; a->nlog = 2;
        ui_memcpy(a->log[0], "FG PATH: AUTO - FROM THE NEXT GAME START.", 42);
        ui_memcpy(a->log[1], "SETTINGS SAVED", 15);
    }
    a->detail = scene == 1; a->row = scene == 1 ? 8 : 0; a->sel = scene == 5 ? 3 : 0;
    if (scene >= 13 && scene <= 15 && ngames > 2) {   // a game's full list: FG on with a render scale (dark, light), FG off with Unlock FPS
        Game *g = &a->games[2]; a->sel = 2; a->detail = 1; a->row = scene == 15 ? 14 : 12;
        a->dark_theme = scene != 14;
        g->s.target_hz = 120; g->s.fg_mult = 3; g->s.fg_ver = 1; g->opt.rscale = 2; g->opt.uncap = 1;
        if (scene == 15) { g->s.fg = 0; g->s.target_hz = 60; g->opt.rscale = 0; g->menu_off = 1; }
    }
    if (a->tab == TAB_CHECK && ngames > 1) {
        Game *g = &a->games[1]; a->sel = 1;
        snprintf(a->inst[0], sizeof(a->inst[0]), "Installed right: the plugins are those of this app, and plugins.ini names 41 games."); a->ninst = 1;
        static const char works[] = LAST "fg=1\nmode=quality\nran=quality\nhz=60\nown_fps=30.0\nshown_fps=60.0\nreal_pct=99\nall_pct=96\ngpu_ms=5.9\nroom_ms=6.1\nrung=1080\nvectors=game\n",
                          full[] = LAST "fg=1\nmode=quality\nran=quality\nhz=60\nown_fps=26.6\nshown_fps=46.2\nreal_pct=74\nall_pct=71\ngpu_ms=6.4\nroom_ms=0.4\nrung=720\nvectors=own\n",
                          hdr[] = LAST "fg=0\nwhy=hdr\nmode=quality\nhz=60\nown_fps=30.0\nshown_fps=30.0\nreal_pct=0\nall_pct=0\n";
        if (scene == 6 || scene == 9) start_of(g, works);                              // works, dark and light
        else if (scene == 7 || scene == 8) start_of(g, full);                          // the GPU is full, with the suggestion; and once it is taken
        else if (scene == 18) start_of(g, hdr);
        else if (scene == 19) { g->cu.in.crash = 1; g->cu.in.crash_s = 731; g->cu.in.crash_fg = -1; start_of(g, ""); }
        else if (scene == 20) { g->s.fg = 0; start_of(g, works); }
        else start_of(g, works);
        if (scene == 8) g->cu.done = CUS_PERF;
        if (scene == 16) {                                                             // something is given up: RETRY; and the console has something to say
            g->cu.in.paused = CUP_START; g->cu.in.last.why[0] = 0;
            start_of(g, LAST "fg=0\nwhy=paused\nmode=quality\nhz=60\nown_fps=30.0\nshown_fps=30.0\nreal_pct=0\nall_pct=0\n");
            a->old_recipes = 4; a->inst_bad = 1;
            snprintf(a->inst[0], sizeof(a->inst[0]), "Another frame generation plugin is on in 3 games with VCFG. Keep one of the two there.");
        }
        if (scene == 17) {                                                             // the clean-up list
            static const struct { const char *id; int gone, files; uint32_t kb; } k[] = { { "CUSA18723", 1, 14, 11880 }, { "CUSA00002", 0, 6, 8810 }, { "CUSA07211", 1, 12, 8420 }, { "CUSA13795", 1, 9, 4730 },
                                                                                          { "CUSA00003", 0, 3, 4290 }, { "CUSA28863", 1, 5, 214 }, { "CUSA03448", 1, 2, 96 } };
            a->clean_open = 1; a->clean_state = CLEAN_LOOKED;
            for (int i = 0; i < 7; i++) {
                CleanRow *r = &a->clean[a->nclean++];
                snprintf(r->id, sizeof(r->id), "%s", k[i].id); r->gone = k[i].gone; r->files = k[i].files; r->kb = k[i].kb;
                a->clean_files += r->files; a->clean_kb += r->kb;
            }
        }
    }
    if (scene == 4) { a->debug_log = 1; a->net_telemetry = 1; ui_memcpy(a->telemetry_host, "192.168.1.100", 14); a->telemetry_port = 8765; a->nlog = 2; ui_memcpy(a->log[0], "COPIED VCFG.PRX (395 KB)", 25); ui_memcpy(a->log[1], "PLUGINS.INI BACKED UP, 4 GAMES MAPPED", 38); }
    if (scene >= 21 && scene <= 28) a->tab = TAB_GAMES;
    if (scene == 21) { a->turned_off = 1; }                                            // the screens that are seldom seen: turned off, a crash, a hotkey, errors, updates
    if (scene == 22 && ngames > 2) { a->games[0].dev.has_crash = a->games[1].dev.has_crash = a->games[2].dev.has_crash = 1; a->sel = 1; }
    if (scene == 23) { a->tab = TAB_OVERLAY; a->rec = 1; a->row = 3; ui_memcpy(a->rec_msg, "NOT SAVED: PRESS AT LEAST TWO", 30); }
    if (scene == 24) { a->tab = TAB_BETA; a->beta_state = -1; ui_memcpy(a->beta_msg, "NET ERR 3", 10); ui_memcpy(a->status, "SEND ERROR (ERR 3)", 19); }
    if (scene == 25) { a->tab = TAB_BETA; a->beta_state = 1; ui_memcpy(a->beta_msg, "ID #A1B2C3", 11); }
    if (scene >= 26 && scene <= 28) {
        a->upd_prompt = scene == 26 ? 1 : scene == 27 ? 2 : 0; a->upd_busy = scene == 28; a->upd_pct = 40; a->upd_size_kb = 2311;
        ui_memcpy(a->upd_cur_ver, "2.37", 5); ui_memcpy(a->upd_new_ver, "2.38", 5); ui_memcpy(a->upd_prev_ver, "2.36", 5);
        ui_memcpy(a->upd_changelog_en, "Steadier frames after a loading screen.", 40);
    }
    if (scene == 29) { a->tab = TAB_INSTALL; a->plugin_state = 2; }
    if (scene == 30) a->bin_off = 1;
    if (light) a->dark_theme = 0;
    Canvas c = { px, w, h, w };
    app_draw(&c, a);
    return (int)g_arena.used;
}
