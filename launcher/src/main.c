// VCFG launcher, console side: video output, controller, files. Drawing and screens live in ui.c / app.c.
// Settings files (read by the plugins at the next game start):
//   new engine:     /data/bb_probe/vcfg.ini              enabled, preset, sharp, enhance, overlay, opacity
//   classic engine: /data/bb_probe/config-<TITLE>.ini    framegen, preset, sharpness, enhance, overlay, menu_opacity, two_buffer, present_copy
//   launcher:       /data/bb_probe/vcfg_launcher.ini     defaults and overlay style
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <stdarg.h>
#include <dirent.h>
#include <errno.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <orbis/libkernel.h>
#include <orbis/VideoOut.h>
#include <orbis/Pad.h>
#include <orbis/UserService.h>
#include <orbis/Sysmodule.h>
#include <orbis/SystemService.h>
#include "app.h"
#include "icon_fit.h"
#include "update_keys.h"
#if VCFG_ENABLE_SELF_UPDATE
#include "update_client.h"
#endif
#include "../../overlay/menu_combo.h"
#include "../../overlay/other_fg.h"
#include "../../overlay/title_families.h"
#include "../../overlay/vo_mode_hfr.h"
#include <GoldHEN.h>
#define STB_IMAGE_IMPLEMENTATION
#define STBI_ONLY_PNG
#define STBI_NO_STDIO_FAILURE_STRINGS
#include "../third_party/stb_image.h"

#define W 1920
#define H 1080
#define PLUG "/data/GoldHEN/plugins/"
#define INI "/data/GoldHEN/plugins.ini"
#define CFGDIR "/data/bb_probe"

// Supported.testing: TESTING_UNSTABLE = no plugin line and FG forced off (unstable on this title); TESTING_NO_MEMORY =
// the same, because the game leaves no DirectMemory for display buffers (NO MBUF). The values are in app.h.
// VCFG_DM_DIAG (see app.h; set only by build_all.sh --dm-diag): a TESTING_NO_MEMORY title gets the normal classic plugin
// line and the memprobe flag file, to learn from a field report whether its DirectMemory pool leaves >= 8 MiB not seen
// mapped (classic/source/memprobe.h POOL lines, /data/bb_probe/mem-<TITLE>.txt in the report).
typedef struct { const char *id, *prx; int engine, testing; } Supported;
// Titles verified on hardware (docs/COMPATIBILITY.md); the classic engine is the older v1.16 plugin line.
static const Supported k_sup[] = {
    { "CUSA07439", "vcfg16.prx", ENGINE_NEW, 0 },
    { "CUSA08519", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA00411", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA00207", "vcfg_classic51.prx", ENGINE_CLASSIC_BB, 0 },
    { "CUSA17419", "vcfg_alt_16.prx", ENGINE_CLASSIC_ALT, 0 },
    { "CUSA00918", "vcfg_alt_16.prx", ENGINE_CLASSIC_ALT, 0 },
    { "CUSA04529", "vcfg_alt_16.prx", ENGINE_CLASSIC_ALT, 0 },
    { "CUSA11456", "vcfg_alt_16.prx", ENGINE_CLASSIC_ALT, 0 },
    { "CUSA05571", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA08809", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA00557", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA09171", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA13801", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA14209", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA12054", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA16734", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA36842", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA01015", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA33388", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA34384", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA15778", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA00083", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA02320", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA03388", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA02299", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA09311", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA18534", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA10123", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA08364", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA08344", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA10454", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA11100", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA15090", "vcfg_classic51.prx", ENGINE_CLASSIC, TESTING_NO_MEMORY },   // NO MBUF: not enough display memory for frame generation on this title
    { "CUSA18723", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA36375", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA06548", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA10237", "vcfg_classic51.prx", ENGINE_CLASSIC, TESTING_UNSTABLE },   // unsupported: testing = no plugin line, FG forced off
    { "CUSA11260", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA32946", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA28561", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA01154", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA04841", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA17722", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA32836", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA01113", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA00009", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA00093", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA00265", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA00362", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA01766", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA02703", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA02902", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA18824", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA24360", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA29008", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA33277", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA40994", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA42311", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA02962", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA01004", "vcfg_classic51.prx", ENGINE_CLASSIC, 0 },
    { "CUSA19035", "vcfg_classic51.prx", ENGINE_CLASSIC, TESTING_UNSTABLE },   // unsupported: crashes in the hook trampoline even in safe state 2
    { "CUSA20133", "vcfg_classic51.prx", ENGINE_CLASSIC, TESTING_NO_MEMORY },   // NO MBUF: not enough display memory for frame generation on this title
    { "CUSA18097", "vcfg_classic51.prx", ENGINE_CLASSIC, TESTING_NO_MEMORY },   // NO MBUF: DM pool full at plugin load, no display buffer fits
    { "CUSA12771", "vcfg_classic51.prx", ENGINE_CLASSIC, TESTING_NO_MEMORY },   // NO MBUF: DM pool full at plugin load, no display buffer fits
};
#define NSUP (int)(sizeof(k_sup) / sizeof(k_sup[0]))
static const char *k_files[] = { "vcfg16.prx", "vcfg_classic51.prx", "vcfg_alt_16.prx" };
static const char *const k_bb_kit[] = {
    "physhm_creator.bin", "physhm_creator.sig", "physhm-d.go",
    "netpool", "gv_scan", "cam_cb", "egomo", "mv_fg", "depth_fg", "hud_CUSA08519", "debug_log"
};
// Double-buffered titles that run best with 2-BUFFER present copy + virtual flip queue: AUTO = 2-BUFFER.
static int auto_2buf(const char *id)
{
    return vcfg_in_family(id, "CUSA05571") || vcfg_in_family(id, "CUSA08809") ||
           vcfg_in_family(id, "CUSA17419") || vcfg_in_family(id, "CUSA14209") ||
           vcfg_in_family(id, "CUSA36375") || vcfg_in_family(id, "CUSA08519") ||
           vcfg_in_family(id, "CUSA11456") || vcfg_in_family(id, "CUSA01015") ||
           vcfg_in_family(id, "CUSA15778") || vcfg_in_family(id, "CUSA00083") ||
           vcfg_in_family(id, "CUSA02299") || vcfg_in_family(id, "CUSA08344") ||
           vcfg_in_family(id, "CUSA10454") || vcfg_in_family(id, "CUSA11100") ||
           vcfg_in_family(id, "CUSA15090") || vcfg_in_family(id, "CUSA18723") ||
           vcfg_in_family(id, "CUSA00009") || vcfg_in_family(id, "CUSA42311") ||
           vcfg_in_family(id, "CUSA02962") || vcfg_in_family(id, "CUSA01004");
}
static int auto_alt(const char *id)
{
    return vcfg_in_family(id, "CUSA17419") || vcfg_in_family(id, "CUSA04529") || vcfg_in_family(id, "CUSA11456");
}
static const Supported *sup_for_title(const char *id)
{
    const char *fam = vcfg_title_family(id);
    for (int i = 0; i < NSUP; i++) if (!strcmp(fam, k_sup[i].id)) return &k_sup[i];
    return NULL;
}
#define MAPMAX 2048  // plugins.ini sections we manage: the verified table + regional aliases + every game in the list (App.games)
#define ENGFILE CFGDIR "/vcfg_engines.ini"   // the player's engine choice per game: CUSAxxxxx=<SEL_*>, AUTO not written
#define FGPFILE CFGDIR "/vcfg_fgpaths.ini"   // the player's FG path per game: CUSAxxxxx=<FGS_*>, FGS_GLOBAL not written
#define BUFFILE CFGDIR "/vcfg_buffers.ini"   // the player's buffer mode choice per game: CUSAxxxxx=<BUF_*>, AUTO not written
static const char *prx_of(int engine)
{
    if (engine == ENGINE_NEW) return k_files[0];
    if (engine == ENGINE_CLASSIC_ALT) return k_files[2];
    return k_files[1];
}
static const Game *find_game(const App *a, const char *id)
{
    for (int i = 0; i < a->ngames; i++) if (!strcmp(a->games[i].id, id)) return &a->games[i];
    return NULL;
}
// Overlay only (issue #41, 03 OVERLAY "With FG off"): a game with FG off and its overlay on stays mapped, to the classic
// engine (the new engine has no such mode), and its config-<TITLE>.ini says overlay_only=1: no FG set-up, the counter only.
static int hz_sanitize(int h) { return (h == 100 || h == 120) ? h : 60; }
static int mult_sanitize(int m) { return (m >= 3 && m <= MULT_AUTO) ? m : 2; }
static int fg_ver_sanitize(int v) { return v == 2 ? 2 : 1; }
static int ov_only(const App *a, const Game *g) { return a->overlay_only && g && !g->testing && !g->s.fg && g->s.overlay > 0; }
// "With FG off" on SHARPEN: a game with FG off and Sharpness or Anti-aliasing on stays mapped too, and its file says post_only=1:
// the plugin sharpens the game's own frame. It includes OVERLAY ONLY, so the row sets both keys.
static int post_only(const App *a, const Game *g) { return a->post_only && g && !g->testing && !g->s.fg && (g->s.sharp > 0 || g->s.enhance > 0); }
// The same without the counter: the output rate, or FG switched off in the game's own menu (config-<TITLE>.ini as the plugin saves it,
// MENU_SAVED, or menu_off=1 once the app has rewritten it). Without the plugin that menu would be gone, and with it the way back.
// Switched off here, in the app, the game is taken out of plugins.ini as ever.
#define MENU_SAVED "(saved from L3+R3 menu)"
static int hz_only(const Game *g) { return g && !g->testing && !testing_blocks(g->testing) && !g->s.fg && (hz_sanitize(g->s.target_hz) > 60 || g->menu_off); }
static const char *ov_prx(const Game *g) { return prx_of(game_engine(g) == ENGINE_NEW ? ENGINE_CLASSIC : game_engine(g)); }

static FILE *g_log;
static void vlog(const char *fmt, ...)
{
    if (!g_log) return;
    va_list a; va_start(a, fmt); vfprintf(g_log, fmt, a); va_end(a); fflush(g_log);
}
static unsigned char *read_all(const char *path, size_t *n)
{
    *n = 0; FILE *f = fopen(path, "rb"); if (!f) return NULL;
    fseek(f, 0, SEEK_END); long len = ftell(f); rewind(f);
    if (len < 0 || len > (48L << 20)) { fclose(f); return NULL; }
    unsigned char *b = malloc((size_t)len + 1); if (!b) { fclose(f); return NULL; }
    size_t got = fread(b, 1, (size_t)len, f); fclose(f);
    if (got != (size_t)len) { free(b); return NULL; }
    b[len] = 0; *n = (size_t)len; return b;
}
#ifdef _WIN32   // the PC tests
#define vcfg_sync(f) _commit(_fileno(f))
#else
#define vcfg_sync(f) fsync(fileno(f))
#endif
static int write_raw(const char *path, const void *d, size_t n)
{
    FILE *f = fopen(path, "wb");
    if (!f) { remove(path); f = fopen(path, "wb"); }
    if (!f) return -1;
    size_t w = fwrite(d, 1, n, f);
    int bad = fflush(f) != 0 || (vcfg_sync(f) != 0 && errno != EINVAL);
    int c = fclose(f); return (w == n && !bad && !c) ? 0 : -1;
}
static int replace_with(const char *tmp, const char *path)   // the old file stays unless the new one takes its place
{
    if (!rename(tmp, path)) return 0;
    if ((errno == EEXIST || errno == EACCES) && !remove(path) && !rename(tmp, path)) return 0;
    remove(tmp); return -1;
}
static int g_write_failed;   // save_settings: say so instead of "SAVED"
// Never leaves a half-written file (full drive, power cut): a temporary file, synced, then renamed. Unchanged = untouched.
static int write_all(const char *path, const void *d, size_t n)
{
    size_t m = 0; unsigned char *old = read_all(path, &m); int same = old && m == n && !memcmp(old, d, n); free(old);
    if (same) return 0;
    char tmp[256]; snprintf(tmp, sizeof(tmp), "%s.vcfg_tmp", path);
    if (write_raw(tmp, d, n)) { remove(tmp); g_write_failed = 1; return -1; }
    if (replace_with(tmp, path)) { g_write_failed = 1; return -1; }
    return 0;
}
static int write_verified(const char *path, const void *d, size_t n)
{
    char tmp[256]; snprintf(tmp, sizeof(tmp), "%s.vcfg_tmp", path);
    if (write_raw(tmp, d, n)) { remove(tmp); return -1; }
    size_t m = 0; unsigned char *b = read_all(tmp, &m); int ok = b && m == n && !memcmp(b, d, n); free(b);
    if (!ok) { remove(tmp); return -1; }
    return replace_with(tmp, path);
}

// ---- game metadata from the console (title from param.sfo, icon0.png) ----
static int sfo_str(const unsigned char *b, size_t n, const char *key, char *out, size_t on)
{
    if (n < 20 || *(const uint32_t *)b != 0x46535000u) return 0;
    uint32_t keys = *(const uint32_t *)(b + 8), data = *(const uint32_t *)(b + 12), cnt = *(const uint32_t *)(b + 16);
    for (uint32_t i = 0; i < cnt && 20 + (i + 1) * 16 <= n; i++) {
        const unsigned char *e = b + 20 + i * 16;
        uint16_t ko = *(const uint16_t *)e; uint32_t len = *(const uint32_t *)(e + 4), doff = *(const uint32_t *)(e + 12);
        if (keys + ko >= n || data + doff + len > n) continue;
        if (!strcmp((const char *)b + keys + ko, key)) {
            size_t k = 0; for (; k + 1 < on && k < len && b[data + doff + k]; k++) out[k] = (char)b[data + doff + k];
            out[k] = 0; return k > 0;
        }
    }
    return 0;
}
// The app sandbox cannot read these folders (drwx------ root); main() wraps the calls in a GoldHEN jailbreak.
static const char *const k_roots[] = { "", "/mnt/ext0", "/mnt/ext1", "/mnt/ext2", "/mnt/ext3" };   // internal drive, then extended storage (external HDD)
#define NROOT ((int)(sizeof(k_roots) / sizeof(k_roots[0])))
// What the game scan saw on each root, for the bug report (an external drive that cannot be listed, a full list).
typedef struct { int listed, err, found, added, known, not_installed, full; } ScanRoot;
static ScanRoot g_scan[NROOT];
// Where a title's icon can be: appmeta (internal or external sub-folder), the title's own sce_sys on its drive, an installed patch.
static const char *const k_icon_tpl[] = {
    "%s/user/appmeta/%s/icon0.png",
    "%s/user/appmeta/%s/icon0_08.png",
    "%s/user/appmeta/external/%s/icon0.png",
    "%s/user/appmeta/external/%s/icon0_08.png",
    "%s/user/app/%s/sce_sys/icon0.png",
    "%s/user/app/%s/icon0.png",
    "%s/user/patch/%s/sce_sys/icon0.png",
    "%s/system_data/priv/appmeta/%s/icon0.png",
    "%s/system_data/priv/appmeta/external/%s/icon0.png"
};
// Debug log aid: what is in a folder (names only), to learn the layout of extended storage from a tester's log.
static void vlog_dir(const char *path)
{
    DIR *d = opendir(path);
    if (!d) { vlog("  ls %s: cannot open\n", path); return; }
    char line[400]; int len = snprintf(line, sizeof(line), "  ls %s:", path); int cnt = 0; struct dirent *e;
    while ((e = readdir(d)) && cnt < 24) {
        if (e->d_name[0] == '.') continue;
        len += snprintf(line + len, sizeof(line) - (size_t)len, " %s", e->d_name); cnt++;
        if (len > (int)sizeof(line) - 40) break;
    }
    closedir(d); vlog("%s\n", line);
}
// Folder layout snapshot for the bug report (taken inside the jailbreak window: the report is built later without it).
// Names only. Shows where an external drive keeps its games, which neither of us can see from here.
static char g_layout[8192]; static int g_layout_n;
static void layout_put(const char *fmt, ...)
{
    if (g_layout_n >= (int)sizeof(g_layout) - 2) return;
    va_list ap; va_start(ap, fmt); int n = vsnprintf(g_layout + g_layout_n, sizeof(g_layout) - (size_t)g_layout_n, fmt, ap); va_end(ap);
    if (n > 0) g_layout_n += n < (int)sizeof(g_layout) - g_layout_n ? n : (int)sizeof(g_layout) - g_layout_n - 1;
}
static void layout_ls(const char *path)
{
    DIR *d = opendir(path);
    if (!d) { layout_put("%s: cannot open (errno %d)\n", path, errno); return; }
    layout_put("%s:", path); int cnt = 0, total = 0; struct dirent *e;
    while ((e = readdir(d))) {
        if (e->d_name[0] == '.') continue;
        total++; if (cnt < 40) { layout_put(" %s", e->d_name); cnt++; }
    }
    closedir(d); layout_put(" (%d entries)\n", total);
}
static void layout_snapshot(void)
{
    g_layout_n = 0; g_layout[0] = 0;
    layout_ls("/mnt");
    layout_ls("/user/appmeta/external");
    layout_ls("/system_data/priv/appmeta/external");
    for (int r = 1; r < NROOT; r++) {
        char d[96];
        layout_ls(k_roots[r]);
        snprintf(d, sizeof(d), "%s/user", k_roots[r]); layout_ls(d);
        snprintf(d, sizeof(d), "%s/user/app", k_roots[r]); layout_ls(d);
        snprintf(d, sizeof(d), "%s/user/appmeta", k_roots[r]); layout_ls(d);
    }
    for (int r = 1; r < NROOT; r++) {   // what a game folder on an external drive holds, and the other top folders
        char d[160];
        for (int i = 0; i < NSUP; i++) {
            snprintf(d, sizeof(d), "%s/user/app/%s", k_roots[r], k_sup[i].id); DIR *x = opendir(d); if (x) { closedir(x); layout_ls(d); }
            snprintf(d, sizeof(d), "%s/user/patch/%s", k_roots[r], k_sup[i].id); x = opendir(d); if (x) { closedir(x); layout_ls(d); }
        }
        snprintf(d, sizeof(d), "%s/system_data", k_roots[r]); layout_ls(d);
        snprintf(d, sizeof(d), "%s/user/addcont", k_roots[r]); layout_ls(d);
    }
    // Where each supported title is found: 1 = folder exists.
    static const char *const subs[] = { "user/app", "user/appmeta", "user/patch" };
    for (int i = 0; i < NSUP; i++) {
        layout_put("%s:", k_sup[i].id);
        for (int r = 0; r < NROOT; r++) for (int t = 0; t < 3; t++) {
            char d[160]; snprintf(d, sizeof(d), "%s/%s/%s", k_roots[r], subs[t], k_sup[i].id);
            DIR *x = opendir(d); layout_put(" %s=%d", d, x ? 1 : 0); if (x) closedir(x);
        }
        layout_put("\n");
    }
}

static void load_meta(Game *g)
{
    static size_t icon_held;   // bytes of all icons so far: they are never freed
    char p[160]; size_t n = 0; unsigned char *b = NULL;
    for (int r = 0; r < NROOT && !b; r++) {
        snprintf(p, sizeof(p), "%s/user/appmeta/%s/param.sfo", k_roots[r], g->id); b = read_all(p, &n);
    }
    if (!b) { snprintf(p, sizeof(p), "/user/appmeta/external/%s/param.sfo", g->id); b = read_all(p, &n); }
    for (int r = 0; r < NROOT && !b; r++) {   // extended storage keeps no appmeta on /mnt/ext*: check game sce_sys or internal appmeta/external
        snprintf(p, sizeof(p), "%s/user/app/%s/sce_sys/param.sfo", k_roots[r], g->id); b = read_all(p, &n);
    }
    if (!b) { snprintf(p, sizeof(p), "/system_data/priv/appmeta/%s/param.sfo", g->id); b = read_all(p, &n); }
    if (!b) { snprintf(p, sizeof(p), "/system_data/priv/appmeta/external/%s/param.sfo", g->id); b = read_all(p, &n); }
    if (b) { g->installed = 1; sfo_str(b, n, "TITLE", g->title, sizeof(g->title)); sfo_str(b, n, "APP_VER", g->version, sizeof(g->version)); free(b); }
    for (int r = 0; r < NROOT; r++) {   // an installed update has the newer APP_VER
        snprintf(p, sizeof(p), "%s/user/patch/%s/sce_sys/param.sfo", k_roots[r], g->id);
        if ((b = read_all(p, &n))) { sfo_str(b, n, "APP_VER", g->version, sizeof(g->version)); free(b); break; }
    }
    int no_room = 0;   // an icon file exists, but the icons already take all the memory they may
    for (int r = 0; r < NROOT && !g->icon && !no_room; r++) {
        for (int t = 0; t < (int)(sizeof(k_icon_tpl) / sizeof(k_icon_tpl[0])) && !g->icon && !no_room; t++) {
            if (r && strstr(k_icon_tpl[t], "system_data")) continue;     // internal only
            snprintf(p, sizeof(p), k_icon_tpl[t], k_roots[r], g->id);
            if (!icon_room(icon_held)) {   // the file still says that the game is installed
                FILE *f = fopen(p, "rb");
                if (f) { fclose(f); g->installed = no_room = 1; }
                continue;
            }
            int w, h, ch; unsigned char *img = stbi_load(p, &w, &h, &ch, 4);
            if (!img) continue;
            g->installed = 1;
            g->icon = icon_take(img, &w, &h, &icon_held);
            if (g->icon) { g->iw = w; g->ih = h; vlog("game %s icon from %s\n", g->id, p); }
            else no_room = 1;
        }
    }
    if (no_room) vlog("game %s icon left out: %zu MB of icons held\n", g->id, icon_held >> 20);
    else if (!g->icon) {   // no picture anywhere: record the folder layout for the log (load_meta runs once per title)
        for (int r = 0; r < NROOT; r++) {
            char d[160];
            snprintf(d, sizeof(d), "%s/user", k_roots[r]); vlog_dir(d);
            snprintf(d, sizeof(d), "%s/user/appmeta/%s", k_roots[r], g->id); vlog_dir(d);
            snprintf(d, sizeof(d), "%s/user/app/%s", k_roots[r], g->id); vlog_dir(d);
        }
    }
    for (int r = 0; r < NROOT && !g->installed; r++) {
        snprintf(p, sizeof(p), "%s/user/app/%s/app.json", k_roots[r], g->id); FILE *f = fopen(p, "rb"); if (f) { fclose(f); g->installed = 1; }
    }
    // Extended storage (external HDD) has an empty user/appmeta, so a non-empty game folder there is the only sign of an installed game.
    for (int r = 1; r < NROOT && !g->installed; r++) {
        char d[160]; snprintf(d, sizeof(d), "%s/user/app/%s", k_roots[r], g->id);
        DIR *x = opendir(d);
        if (x) { struct dirent *e; while ((e = readdir(x))) if (e->d_name[0] != '.') { g->installed = 1; break; } closedir(x); }
    }
    // Last resort: a settings file (only written for installed games, see save_settings).
    if (!g->installed) { snprintf(p, sizeof(p), CFGDIR "/config-%s.ini", g->id); FILE *f = fopen(p, "rb"); if (f) { fclose(f); g->installed = 1; } }
    vlog("game %s installed=%d version=%s title='%s' icon=%dx%d\n", g->id, g->installed, g->version, g->title, g->iw, g->ih);
}

// ---- settings files ----
static int ini_int(const char *text, const char *key, int def)
{
    int res = def;
    size_t kl = strlen(key);
    for (const char *p = text; p && *p; ) {
        while (*p == ' ' || *p == '\t') p++;
        if (!strncmp(p, key, kl)) { const char *q = p + kl; while (*q == ' ') q++; if (*q == '=') res = atoi(q + 1); }
        p = strchr(p, '\n'); if (p) p++;
    }
    return res;
}
static void ini_str(const char *text, const char *key, char *out, size_t cap, const char *def)
{
    snprintf(out, cap, "%s", def ? def : "");
    if (!text) return;
    size_t kl = strlen(key);
    for (const char *p = text; *p;) {
        while (*p == ' ' || *p == '\t') p++;
        if (!strncmp(p, key, kl) && (p[kl] == '=' || p[kl] == ' ')) {
            p += kl;
            while (*p == ' ' || *p == '\t' || *p == '=') p++;
            size_t i = 0;
            while (p[i] && p[i] != '\r' && p[i] != '\n' && p[i] != ';' && p[i] != '#') i++;
            while (i > 0 && (p[i - 1] == ' ' || p[i - 1] == '\t')) i--;
            if (i >= cap) i = cap - 1;
            memcpy(out, p, i);
            out[i] = 0;
            return;
        }
        while (*p && *p != '\n') p++;
        if (*p == '\n') p++;
    }
}
static int file_exists(const char *p) { FILE *f = fopen(p, "rb"); if (f) fclose(f); return f != NULL; }
/* keep keys core */
// Per-title keys the app has no row for (beta21): the in-game menu or a hand edit sets them in config-<CUSA>.ini, and
// save_settings rewrites that file from its own rows. keep_keys_append copies each one that is on (non-zero) in the
// old file text into the new one as key=1, so an app save does not turn it off. force_fg: absent or 0 = off, nothing
// is written. post_budget, late_tail, fade_hi (the experimental keys, README) are on by default in a beta build
// (plugin BETADEF), so an explicit 0 is kept as key=0 too; absent writes nothing (the plugin default decides).
static const char *const k_keep_keys[] = { "force_fg", "post_budget", "late_tail", "fade_hi" };
static size_t keep_keys_append(char *buf, size_t cap, const char *old)
{
    size_t n = strlen(buf);
    if (!old) return n;
    for (size_t i = 0; i < sizeof(k_keep_keys) / sizeof(k_keep_keys[0]); i++) {
        int on = ini_int(old, k_keep_keys[i], 0) != 0;
        int present = on || ini_int(old, k_keep_keys[i], 1) == 0;   // the last value is 0 (not absent)
        if (!on && (i == 0 || !present)) continue;                   // force_fg = 0 writes nothing (its default)
        size_t need = strlen(k_keep_keys[i]) + 3u;   // "=1\n" / "=0\n"
        if (n + need < cap) n += (size_t)snprintf(buf + n, cap - n, "%s=%d\n", k_keep_keys[i], on);
    }
    return n;
}
/* end keep keys core */
// Preserve in-game OSD per-title settings that have no row in the launcher UI so saving in the app never resets them.
static size_t keep_osd_keys_append(char *buf, size_t cap, const char *old)
{
    static const char *const k_osd_keys[] = { "hud_protect", "game_vectors", "cv_gv", "dbg_mark_gen", "dbg_rec_shift", "menu_hold_ms", "audio_fix", "render_mode", "uncap_auto", "upscaler" };
    size_t n = strlen(buf);
    if (!old) return n;
    for (size_t i = 0; i < sizeof(k_osd_keys) / sizeof(k_osd_keys[0]); i++) {
        int v = ini_int(old, k_osd_keys[i], -99999);
        if (v == -99999) continue;
        char tmp[32];
        int tl = snprintf(tmp, sizeof(tmp), "%s=%d\n", k_osd_keys[i], v);
        if (tl > 0 && n + (size_t)tl < cap) { memcpy(buf + n, tmp, (size_t)tl + 1u); n += (size_t)tl; }
    }
    return n;
}
/* game opt core */
// The per-game rows of the app (GameOpt): read from config-<TITLE>.ini, and only the ones moved in the app are written. drop_opt_keys takes the
// old value of those out of the file text first, so the keep_* functions below do not carry it along.
static const struct { unsigned bit; const char *key; } k_opt_keys[] = { { OPTB_RSCALE, "render_mode" }, { OPTB_UNCAP, "uncap_auto" }, { OPTB_UPS, "upscaler" },
                                                                        { OPTB_HUD, "hud_protect" }, { OPTB_GV, "cv_gv" }, { OPTB_FORCE, "force_fg" } };
#define OPT_KEYS (sizeof(k_opt_keys) / sizeof(k_opt_keys[0]))
static GameOpt opt_from_ini(const char *t)
{
    GameOpt o = GAMEOPT_DEFAULT;
    int rs = ini_int(t, "render_mode", 0);
    o.rscale = rs >= 1 && rs <= 4 ? rs : 0;
    o.uncap = ini_int(t, "uncap_auto", 0) != 0;
    o.ups = ini_int(t, "upscaler", 1) != 0;
    o.hud = ini_int(t, "hud_protect", 1) > 0;
    o.gv = ini_int(t, "cv_gv", 1) != 0;
    o.force = ini_int(t, "force_fg", 0) != 0;
    return o;
}
static size_t opt_append(char *buf, size_t cap, const GameOpt *o)
{
    const int v[OPT_KEYS] = { o->rscale, o->uncap, o->ups, o->hud, o->gv, o->force };
    size_t n = strlen(buf);
    for (size_t i = 0; i < OPT_KEYS; i++)
        if ((o->changed & k_opt_keys[i].bit) && n + strlen(k_opt_keys[i].key) + 4u < cap) n += (size_t)snprintf(buf + n, cap - n, "%s=%d\n", k_opt_keys[i].key, v[i]);
    return n;
}
/* end game opt core */
/* keep rest core */
// Every other key of the old file (mode, upscale_factor, a row a newer plugin added, ...) is carried as written: the app
// rewrites only what it has a row for. Not carried: what the app leaves out on purpose (overlay_only, post_only, menu_off) and
// upscale, the plugin's second name for enhance.
static int ini_line_key(const char *p, const char *e, char *key, size_t cap, const char **val)
{
    while (p < e && (*p == ' ' || *p == '\t')) p++;
    if (p >= e || *p == ';' || *p == '#' || *p == '[') return 0;
    size_t k = 0;
    while (p < e && *p != '=' && *p != ' ' && *p != '\t' && k + 1 < cap) key[k++] = *p++;
    key[k] = 0;
    while (p < e && (*p == ' ' || *p == '\t')) p++;
    if (!k || p >= e || *p != '=') return 0;
    p++;
    while (p < e && (*p == ' ' || *p == '\t')) p++;
    *val = p;
    return 1;
}
static int ini_has_key(const char *text, size_t n, const char *key)
{
    char k[32]; const char *v;
    for (const char *p = text, *end = text + n; p < end; ) {
        const char *e = p; while (e < end && *e != '\r' && *e != '\n') e++;
        if (ini_line_key(p, e, k, sizeof(k), &v) && !strcmp(k, key)) return 1;
        p = e < end ? e + 1 : end;
    }
    return 0;
}
static size_t keep_rest_append(char *buf, size_t cap, const char *old)
{
    size_t n = strlen(buf);
    const size_t n0 = n;
    if (!old) return n;
    for (const char *p = old; *p; ) {
        const char *e = p; while (*e && *e != '\r' && *e != '\n') e++;
        char k[32]; const char *v;
        if (ini_line_key(p, e, k, sizeof(k), &v) && strcmp(k, "overlay_only") && strcmp(k, "post_only") && strcmp(k, "menu_off") && strcmp(k, "upscale") &&
            !ini_has_key(buf, n0, k)) {
            const char *ve = e; while (ve > v && (ve[-1] == ' ' || ve[-1] == '\t')) ve--;
            size_t need = strlen(k) + (size_t)(ve - v) + 2u;
            if (n + need < cap) n += (size_t)snprintf(buf + n, cap - n, "%s=%.*s\n", k, (int)(ve - v), v);
        }
        p = *e ? e + 1 : e;
    }
    return n;
}
// The app's two profile resets (05 DEV AUTO, the advisor's AUTO profile) take only the pipeline keys out of
// config-<TITLE>.ini; everything set in the game's menu stays.
static size_t drop_pipeline_keys(char *text)
{
    static const char *const k_pipe[] = { "manual_mode", "two_buffer", "present_copy", "shave_mode", "reg_mode", "pace_order", "post_mid", "tile_idx", "mode" };
    char *w = text;
    for (char *p = text; *p; ) {
        char *e = p; while (*e && *e != '\n') e++;
        if (*e) e++;
        char k[32]; const char *v; int drop = 0;
        if (ini_line_key(p, e, k, sizeof(k), &v))
            for (size_t i = 0; i < sizeof(k_pipe) / sizeof(k_pipe[0]); i++) if (!strcmp(k, k_pipe[i])) drop = 1;
        if (!drop) { memmove(w, p, (size_t)(e - p)); w += e - p; }
        p = e;
    }
    *w = 0;
    return (size_t)(w - text);
}
static void drop_opt_keys(char *text, unsigned changed)
{
    char *w = text;
    if (!text || !changed) return;
    for (char *p = text; *p; ) {
        char *e = p; while (*e && *e != '\n') e++;
        if (*e) e++;
        char k[32]; const char *v; int drop = 0;
        if (ini_line_key(p, e, k, sizeof(k), &v))
            for (size_t i = 0; i < OPT_KEYS; i++) if ((changed & k_opt_keys[i].bit) && !strcmp(k, k_opt_keys[i].key)) drop = 1;
        if (!drop) { memmove(w, p, (size_t)(e - p)); w += e - p; }
        p = e;
    }
    *w = 0;
}
/* end keep rest core */
/* pro try core */
// PROTRY (2026-11-27), PROPATH (2026-11-29): the old 06 BETA L2 Pro switch is gone; pro_try is still carried (pro_try=0/1,
// absent = 0) in vcfg_launcher.ini and every config-<CUSA>.ini, harmless: the plugin ignores it since PROPATH (FG PATH
// decides on a Pro). pro_try_strike_name: the R2 FG PATH change deletes the per-title strikes pro_try-<CUSA>.strike
// (and pro_cls-<CUSA>.strike), the player's reset of a paused Pro title.
static int pro_try_from_ini(const char *t) { return ini_int(t ? t : "", "pro_try", 0) != 0 ? 1 : 0; }
static size_t pro_try_append(char *buf, size_t cap, int on)
{
    size_t n = strlen(buf);
    if (n + 12u < cap) n += (size_t)snprintf(buf + n, cap - n, "pro_try=%d\n", on ? 1 : 0);
    return n;
}
static int pro_try_strike_name(char *out, size_t cap, const char *dir, const char *id)
{
    return snprintf(out, cap, "%s/pro_try-%s.strike", dir, id);
}
// ENGSEL (2026-11-29): the FG path, 06 BETA, R2: 0 AUTO, 1 NEW, 2 CLASSIC 2.36. Kept in vcfg_launcher.ini (fg_path, absent
// or any other value = AUTO) and written into every config-<CUSA>.ini as fg_path=N; the plugin reads it once at the
// game start (classic/source/fgpath.h). A game's own choice (01 GAMES, FG path) wins; it is kept in FGPFILE, because the config files
// have always held the value of 06 BETA and cannot tell which one the player chose.
static int fg_path_from_ini(const char *t) { int v = ini_int(t ? t : "", "fg_path", 0); return (v == 1 || v == 2) ? v : 0; }
static size_t fg_path_append(char *buf, size_t cap, int v)
{
    size_t n = strlen(buf);
    if (v != 1 && v != 2) v = 0;
    if (n + 12u < cap) n += (size_t)snprintf(buf + n, cap - n, "fg_path=%d\n", v);
    return n;
}
static int fg_path_next(int v) { return (v == 0) ? 1 : (v == 1) ? 2 : 0; }
/* end pro try core */
// FPS lock: the most frames the game makes itself (the plugin's pace_policy.h, the same steps and default). 60 comes first
// (index 0 = default everywhere here), so the row counts up from 20 and goes round as the other rows do.
#define DEV_LOCKS 9
static const int k_dev_locks[DEV_LOCKS] = { 60, 20, 25, 30, 35, 40, 45, 50, 55 };
static const int k_dev_tiles[7] = { -1, 10, 14, 13, 9, 12, 11 };
// The lock a config file means (parse_ini_file_ex of the plugin): before the key lock_rule 0 was "unlocked" and 30 the default that
// every saved file carried, chosen or not.
static int lock_from_ini(const char *t)
{
    int v = ini_int(t, "fps_lock", 60);
    if (v <= 0 || v > 60 || (v == 30 && !ini_int(t, "lock_rule", 0))) return 60;
    return v < 20 ? 20 : v;
}
static int lock_to_dev(int lk)   // a value between two steps: the next one
{
    int i = (lk + 4) / 5 - 3;
    return i >= 1 && i < DEV_LOCKS ? i : 0;
}
static int tile_to_dev(int ti)
{
    for (int i = 1; i < 7; i++) if (k_dev_tiles[i] == ti) return i;
    return 0;
}
static int kv_uint_after(const char *s, const char *key, unsigned def)
{
    const char *p = strstr(s, key);
    if (!p) return (int)def;
    return atoi(p + strlen(key));
}
// Regime readings of the trace. The plugin writes one window line every 2-3 s; the first ones (7 s) are still the warm-up,
// so the Advisor reads the last TR_WIN windows of each line, from the "last lines" part of the trace when there is one,
// and takes their median. Values are fixed point x100 ("8.19" -> 819).
#define TR_WIN 16
static int x100_at(const char *p)
{
    while (*p == ' ') p++;
    int v = 0, frac = 0, nf = 0;
    while (*p >= '0' && *p <= '9') { v = v * 10 + (*p - '0'); p++; if (v > 1000000) break; }
    if (*p == '.') { p++; while (*p >= '0' && *p <= '9' && nf < 2) { frac = frac * 10 + (*p - '0'); nf++; p++; } }
    if (nf == 1) frac *= 10;
    return v * 100 + frac;
}
// Value after key inside the line that starts at ln (up to its newline); -1 when the key is not on that line.
static int line_x100(const char *ln, const char *key)
{
    const char *e = strchr(ln, '\n');
    const char *p = strstr(ln, key);
    if (!p || (e && p > e)) return -1;
    return x100_at(p + strlen(key));
}
static int median_x100(const int *v, int n)
{
    if (n <= 0) return -1;
    int s[TR_WIN];
    for (int i = 0; i < n; i++) {
        int x = v[i], j = i;
        while (j > 0 && s[j - 1] > x) { s[j] = s[j - 1]; j--; }
        s[j] = x;
    }
    return (n & 1) ? s[n / 2] : (s[n / 2 - 1] + s[n / 2]) / 2;
}
typedef struct {
    int n_gpu, ours, fence;              // "GPU time of our passes: ... = X ms (+ fence wait F)"
    int n_split, warp, rcas, pcopy;      // "PASSES split ms: warp8 W rcas8+osd R pcopy8 P"
    int n_stat, fps, drops;              // "STAT gnm: F flips/s, max dt D ms": windows with a real frame held a refresh too long
    int n_cad, pace_to, missed, hz;      // CADENCE: pace timeouts, missed (median), refresh
} TraceRegime;
static void trace_regime(const char *ts, TraceRegime *r)
{
    memset(r, 0, sizeof(*r));
    r->ours = r->fence = r->warp = r->rcas = r->pcopy = r->fps = r->pace_to = r->missed = r->hz = -1;
    if (!ts) return;
    const char *base = strstr(ts, "---- last lines");
    if (!base) base = ts;
    int ours[TR_WIN], fence[TR_WIN], warp[TR_WIN], rcas[TR_WIN], pcopy[TR_WIN], fps[TR_WIN], dt[TR_WIN], pto[TR_WIN], mis[TR_WIN], hz[TR_WIN];
    int ng = 0, ns = 0, nst = 0, nc = 0;
    for (const char *p = base; (p = strstr(p, "GPU time of our passes:")) != NULL; p++) {
        const char *eq = strstr(p, " = ");
        const char *e = strchr(p, '\n');
        int f = line_x100(p, "fence wait ");
        if (!eq || (e && eq > e) || f < 0) continue;
        ours[ng % TR_WIN] = x100_at(eq + 3); fence[ng % TR_WIN] = f; ng++;
    }
    for (const char *p = base; (p = strstr(p, "PASSES split ms:")) != NULL; p++) {
        int w = line_x100(p, "warp8 "), rc = line_x100(p, "rcas8+osd "), pc = line_x100(p, "pcopy8 ");
        if (w < 0 || rc < 0 || pc < 0) continue;
        warp[ns % TR_WIN] = w; rcas[ns % TR_WIN] = rc; pcopy[ns % TR_WIN] = pc; ns++;
    }
    for (const char *p = base; (p = strstr(p, "STAT gnm:")) != NULL; p++) {
        int f = line_x100(p, "STAT gnm:"), d = line_x100(p, "max dt ");
        if (f < 0 || d < 0) continue;
        fps[nst % TR_WIN] = f; dt[nst % TR_WIN] = d; nst++;
    }
    for (const char *p = base; (p = strstr(p, "CADENCE (")) != NULL; p++) {
        int t = line_x100(p, "pace timeouts "), m = line_x100(p, "missed "), h = line_x100(p, "refresh ");
        if (t < 0 || m < 0) continue;
        pto[nc % TR_WIN] = t / 100; mis[nc % TR_WIN] = m / 100; hz[nc % TR_WIN] = h; nc++;
    }
    r->n_gpu = ng < TR_WIN ? ng : TR_WIN;
    r->n_split = ns < TR_WIN ? ns : TR_WIN;
    r->n_stat = nst < TR_WIN ? nst : TR_WIN;
    r->n_cad = nc < TR_WIN ? nc : TR_WIN;
    r->ours = median_x100(ours, r->n_gpu); r->fence = median_x100(fence, r->n_gpu);
    r->warp = median_x100(warp, r->n_split); r->rcas = median_x100(rcas, r->n_split); r->pcopy = median_x100(pcopy, r->n_split);
    r->fps = median_x100(fps, r->n_stat);
    r->pace_to = median_x100(pto, r->n_cad); r->missed = median_x100(mis, r->n_cad); r->hz = median_x100(hz, r->n_cad);
    if (r->hz < 2000) r->hz = 5994;
    // A real frame held one refresh or more past its slot: 2 refreshes at 25+ fps, 3 below (x100 ms = 100000 * n / hz).
    int nvb = r->fps >= 2500 ? 2 : 3;
    int lim = (int)((100000LL * 100 * nvb + 50000LL * 100) / r->hz);   // n + 0.5 refreshes, x100 ms
    for (int i = 0; i < r->n_stat; i++) if (dt[i] > lim) r->drops++;
}
static void add_tail_lines(DevCfg *d, const char *src)
{
    if (!src || !*src) return;
    const char *lines[64];
    int lens[64];
    int cnt = 0;
    const char *p = src;
    while (*p) {
        while (*p == '\r' || *p == '\n' || *p == ' ') p++;
        if (!*p) break;
        const char *e = p;
        while (*e && *e != '\r' && *e != '\n') e++;
        if (e - p >= 4) {
            if (cnt == 64) {   // ring: keep the LAST 64 lines, the tail is what matters
                memmove(lines, lines + 1, 63 * sizeof(lines[0]));
                memmove(lens, lens + 1, 63 * sizeof(lens[0]));
                cnt = 63;
            }
            lines[cnt] = p;
            lens[cnt] = (int)(e - p);
            cnt++;
        }
        p = e;
    }
    int start = cnt > 4 ? cnt - 4 : 0;
    for (int i = start; i < cnt && d->n_tail < 4; i++) {
        int l = lens[i] < 78 ? lens[i] : 78;
        memcpy(d->log_tail[d->n_tail], lines[i], (size_t)l);
        d->log_tail[d->n_tail][l] = 0;
        d->n_tail++;
    }
}
static int count_substr(const char *s, const char *needle)
{
    if (!s || !needle || !needle[0]) return 0;
    int c = 0;
    size_t l = strlen(needle);
    const char *p = s;
    while ((p = strstr(p, needle)) != NULL) { c++; p += l; }
    return c;
}
static int last_reg_buf_num(const char *s)
{
    if (!s) return 0;
    int last = 0;
    const char *p = s;
    while ((p = strstr(p, "num=")) != NULL) {
        p += 4;
        int v = atoi(p);
        if (v > 0) last = v;
    }
    return last;
}
static const char *rec_shave_label(int m)
{
    return m == 2 ? "LATE (F120)" : (m == 1 ? "VALVE ONLY" : "EARLIEST");
}
static const char *rec_reg_label(int m, int long_form)
{
    return m == 2 ? (long_form ? "DEFERRED (F120)" : "DEFER REG") : (m == 1 ? "TOP GROUP" : "ALL BUFFERS");
}
static int is_tp_prx_name(const char *name)
{
    if (!name || !name[0]) return 0;
    if (!strstr(name, ".prx")) return 0;
    if (!strncmp(name, "libSce", 6) || !strncmp(name, "libkernel", 9) ||
        !strcmp(name, "libc.prx") || !strncmp(name, "vcfg", 4) ||
        !strncmp(name, "bb_probe", 8) || !strncmp(name, "GoldHEN", 7) ||
        !strcmp(name, "eboot.bin") || !strcmp(name, "PS4Util.prx") ||
        !strcmp(name, "Il2CppUserAssemblies.prx") || !strcmp(name, "MonoAssembliesPS4.prx") ||
        !strcmp(name, "fullgame.prx") || other_fg_prx(name) ||
        !strcmp(name, "gs_resident_plugin.prx") || !strcmp(name, "steamnetworkingsockets.prx") ||
        !strcmp(name, "Party.prx") || !strcmp(name, "logiWheel.prx") ||
        !strncmp(name, "EOSSDK", 6) || !strncmp(name, "libfmod", 7) || !strncmp(name, "libAk", 5))
        return 0;
    return 1;
}
static int extract_third_party_prx(const char *cs, char *out, size_t cap)
{
    out[0] = 0;
    if (!cs || !*cs || cap < 2) return 0;
    const char *m = strstr(cs, "THIRD_PARTY_PRX_FAULT:");
    if (m) {
        const char *q = strstr(m, "module='");
        if (q) {
            q += 8;
            size_t i = 0;
            while (q[i] && q[i] != '\'' && q[i] != '\r' && q[i] != '\n' && i + 1 < cap) {
                out[i] = q[i];
                i++;
            }
            out[i] = 0;
            if (out[0] && strcmp(out, "unknown") != 0) return 1;
            out[0] = 0;
        }
    }
    const char *limit = strstr(cs, "LOADED MODULES");
    const char *p = cs;
    while ((p = strstr(p, ".prx")) != NULL) {
        if (limit && p >= limit) break;
        const char *end = p + 4;
        if (*end == '+') {
            const char *beg = p;
            while (beg > cs) {
                char c = beg[-1];
                if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' || c == '-' || c == '.')
                    beg--;
                else
                    break;
            }
            size_t len = (size_t)(end - beg);
            if (len > 4 && len < cap) {
                char cand[64];
                if (len < sizeof(cand)) {
                    memcpy(cand, beg, len);
                    cand[len] = 0;
                    if (is_tp_prx_name(cand)) {
                        snprintf(out, cap, "%s", cand);
                        return 1;
                    }
                }
            }
        }
        p = end;
    }
    if (m) {
        snprintf(out, cap, "3rd-party.prx");
        return 1;
    }
    return 0;
}
// Find key in t; for "inert" / "inert:", ignore matches on "options effective:" lines unless framegen itself is inert.
// ---- advisor: the plugin's frame-120 verdict (2.37+) ----
// Since 2.37 the plugin decides at frame 120 what this start can do and says so in one boot-log line:
//   LADDER step N (tag): why | DM free ...
// The advisor reads the LAST such line and tells the player what it means and what to do, in his terms. What the open
// beta 14 logs showed people actually meet (2026-11-18, 21 sessions): PS4 Pro and 720p / HDR titles handed to the
// classic engine, titles short of display memory that need a second start, titles already at 60 fps. None of these is
// a fault to repair with a DEV profile, so no profile is recommended (rec_manual 0). 1 = a verdict was explained.
static const char *advisor_last(const char *s, const char *key)
{
    const char *last = NULL;
    for (const char *p = s ? strstr(s, key) : NULL; p; p = strstr(p + 1, key)) last = p;
    return last;
}
static int advisor_ladder(DevCfg *d, const char *id, const char *bs, const char *ts, int ts_prev)
{
    // the verdict is written at frame 120, often after the boot log has stopped: the trace file is searched first,
    // but only the current start's trace (ts_prev: ts is the previous start's .prev fallback, another boot than bs)
    const char *l = ts_prev ? NULL : advisor_last(ts, "LADDER step ");
    if (!l) l = advisor_last(bs, "LADDER step ");
    if (!l) return 0;
    char line[400];
    size_t n = 0;
    while (l[n] && l[n] != '\n' && n + 1 < sizeof(line)) { line[n] = l[n]; n++; }
    line[n] = 0;
    int step = line[12] >= '0' && line[12] <= '9' ? line[12] - '0' : -1; // NOLINT(clang-analyzer-core.UndefinedBinaryOperatorResult): false positive: line[12] is set by the length check above
    const char *tag = strchr(line, '(');
    if (step < 0 || !tag) return 0;
    tag++;
    int is = 0;
#define TAG(t) (strncmp(tag, t ")", sizeof(t)) == 0)
    d->rec_manual = 0;
    if (TAG("scan_only") && strstr(line, "(PRO ")) {
        // PROTRY: the plugin's PS4 Pro check (classic/source/prodiag.h pro_gate_tag); the same reasons as on screen
        // PROPATH: these come from FG PATH NEW (AUTO takes classic 2.36 instead) or from the classic strike
        int cls = strstr(line, "PRO CLASSIC STRIKE") != NULL, strike = strstr(line, "PRO TRY STRIKE") != NULL;
        int res = strstr(line, "PRO RES") != NULL, hdr = strstr(line, "HDR") != NULL;
        d->diag_kind = DIAG_INERT;
        snprintf(d->diag_cause, sizeof(d->diag_cause), "%s", cls ? "PS4 PRO: CLASSIC 2.36 FAILED HERE BEFORE" :
                 strike ? "PS4 PRO NEW MODE PAUSED: THE LAST TRY ENDED EARLY" : res ? "PS4 PRO: THE GAME FRAME IS ABOVE 1080P" :
                 hdr ? "PS4 PRO: THE GAME FRAME IS HDR" : "PS4 PRO: THIS FRAME FORMAT IS NOT SUPPORTED");
        snprintf(d->diag_stage, sizeof(d->diag_stage), "THE GAME RUNS WITHOUT IT");
        snprintf(d->diag_advice, sizeof(d->diag_advice), "%s", (cls || strike) ? "RESET: 06 BETA, R2 (FG PATH)" :
                 "FG PATH AUTO USES CLASSIC 2.36 HERE");
        snprintf(d->diag_detail, sizeof(d->diag_detail),
                 "On PS4 Pro the new mode (experimental) takes 1920x1080 SDR game frames only. %s",
                 cls ? "Classic 2.36 crashed or showed broken frames on this game, so frame generation is off." :
                 strike ? "The last try of this game ended before 20 s of generated frames, so it is paused." :
                 "FG PATH AUTO falls back to classic 2.36 by itself.");
        snprintf(d->step1, sizeof(d->step1), "%s", (cls || strike) ? "1. 06 BETA: press R2 (any change resets paused games)." :
                 "1. 06 BETA: R2 until FG PATH: AUTO.");
        snprintf(d->step2, sizeof(d->step2), "2. Press SQUARE to start %s again.", id);
        snprintf(d->step3, sizeof(d->step3), "3. A problem? Send the logs (06 BETA).");
        is = 1;
    } else if ((TAG("scan_only") && strstr(line, "LOWMEM")) ||
               (TAG("classic_refused") && (strstr(line, "DISPLAY MEM") || strstr(line, "NO MBUF")))) {
        // classic_refused on display memory (NO MBUF): classic already ran from plugin_load, so no retry is offered
        // the plugin says in this very line whether a second start will try again (classic/source/main.c ladder:
        // "...; the player is told a restart retries FG" - the memo is on the disk and the reserve is allowed)
        // (the first wording, "is told to restart the game", was written by test builds of 2026-11-18 only)
        int retry = strstr(line, "restart retries FG") != NULL || strstr(line, "told to restart the game") != NULL;
        d->diag_kind = DIAG_INERT;
        if (retry) {
            snprintf(d->diag_cause, sizeof(d->diag_cause), "NOT ENOUGH DISPLAY MEMORY ON THE FIRST START");
            snprintf(d->diag_stage, sizeof(d->diag_stage), "THE NEXT START RESERVES IT EARLIER");
            snprintf(d->diag_advice, sizeof(d->diag_advice), "CLOSE THE GAME AND START IT AGAIN");
            snprintf(d->diag_detail, sizeof(d->diag_detail),
                     "%s took all memory before frame generation could get its display buffers. VCFG noted it: the next start reserves them first and tries again. No profile change is needed.", id);
            snprintf(d->step1, sizeof(d->step1), "1. Close %s completely.", id);
            snprintf(d->step2, sizeof(d->step2), "2. Press SQUARE to start it again.");
            snprintf(d->step3, sizeof(d->step3), "3. Still off after that? Send the logs (06 BETA).");
        } else {
            snprintf(d->diag_cause, sizeof(d->diag_cause), "NOT ENOUGH MEMORY FOR FRAME GENERATION");
            snprintf(d->diag_stage, sizeof(d->diag_stage), "THE GAME RUNS WITHOUT IT");
            snprintf(d->diag_advice, sizeof(d->diag_advice), "NOTHING TO CHANGE: SEND THE LOGS (06 BETA)");
            snprintf(d->diag_detail, sizeof(d->diag_detail),
                     "%s leaves too little memory for frame generation and a second start would not change that. The game runs normally without it.", id);
            snprintf(d->step1, sizeof(d->step1), "1. Nothing to set: the game is not harmed.");
            snprintf(d->step2, sizeof(d->step2), "2. Send the logs from 06 BETA so it can be fixed.");
            snprintf(d->step3, sizeof(d->step3), "3. Press SQUARE to play.");
        }
        is = 1;
    } else if (TAG("classic_236") && strstr(line, "[fg_path CLASSIC honoured]")) {
        // ENGSEL: the player chose CLASSIC 2.36 on 06 BETA (classic/source/main.c ladder: "[fg_path CLASSIC honoured]")
        d->diag_kind = DIAG_OK;
        snprintf(d->diag_cause, sizeof(d->diag_cause), "YOUR CHOICE: CLASSIC 2.36 (06 BETA, R2)");
        snprintf(d->diag_stage, sizeof(d->diag_stage), "CLASSIC FRAME GENERATION ACTIVE");
        snprintf(d->diag_advice, sizeof(d->diag_advice), "NOTHING TO CHANGE");
        snprintf(d->diag_detail, sizeof(d->diag_detail),
                 "%s runs the classic 2.36 frame generation because FG PATH is CLASSIC 2.36 on 06 BETA. R2 there returns to AUTO.", id);
        snprintf(d->step1, sizeof(d->step1), "1. Nothing to set.");
        snprintf(d->step2, sizeof(d->step2), "2. Press SQUARE to play.");
        snprintf(d->step3, sizeof(d->step3), "3. A problem in the game? Send the logs (06 BETA).");
        is = 1;
    } else if ((TAG("classic_memo") || TAG("classic_236")) && !strstr(line, "HDR") && !strstr(line, "PQ")) {
        const char *why = strstr(line, "NEO") ? "PS4 PRO" : strstr(line, "RES") ? "THIS RESOLUTION" :
                          strstr(line, "LOWMEM") ? "LOW MEMORY" : "THIS GAME";
        int now = TAG("classic_236");
        d->diag_kind = now ? DIAG_OK : DIAG_INERT;
        snprintf(d->diag_cause, sizeof(d->diag_cause), "%s: THE CLASSIC ENGINE IS USED", why);
        snprintf(d->diag_stage, sizeof(d->diag_stage), now ? "CLASSIC FRAME GENERATION ACTIVE" : "ACTIVE FROM THE NEXT START");
        snprintf(d->diag_advice, sizeof(d->diag_advice), now ? "NOTHING TO CHANGE" : "CLOSE THE GAME AND START IT AGAIN");
        snprintf(d->diag_detail, sizeof(d->diag_detail),
                 "The new engine does not cover %s yet, so %s uses the classic 2.36 frame generation instead. This is expected, not a fault.",
                 strstr(line, "NEO") ? "PS4 Pro output" : strstr(line, "RES") ? "this output resolution" : "this case", id);
        snprintf(d->step1, sizeof(d->step1), now ? "1. Nothing to set." : "1. Close %s completely.", id);
        snprintf(d->step2, sizeof(d->step2), now ? "2. Press SQUARE to play." : "2. Press SQUARE to start it again.");
        snprintf(d->step3, sizeof(d->step3), "3. A problem in the game? Send the logs (06 BETA).");
        is = 1;
    } else if (TAG("flip_count")) {
        // the plugin keeps generated frames out of this game (classic/source/flip_args.h); the same reason as on screen
        d->diag_kind = DIAG_INERT;
        snprintf(d->diag_cause, sizeof(d->diag_cause), "FRAME GENERATION WOULD CRASH THIS GAME");
        snprintf(d->diag_stage, sizeof(d->diag_stage), "THE GAME RUNS WITHOUT IT");
        snprintf(d->diag_advice, sizeof(d->diag_advice), "NOTHING TO CHANGE: WAIT FOR AN UPDATE");
        snprintf(d->diag_detail, sizeof(d->diag_detail),
                 "%s counts its own frames and runs out of memory when frames are added, so VCFG keeps frame generation off here. The menu, the counter, 120 Hz and the FPS lock work.", id);
        snprintf(d->step1, sizeof(d->step1), "1. Nothing to set: no option changes this.");
        snprintf(d->step2, sizeof(d->step2), "2. A later version of VCFG may switch it on.");
        snprintf(d->step3, sizeof(d->step3), "3. Press SQUARE to play.");
        is = 1;
    } else if (TAG("native_60fps")) {
        d->diag_kind = DIAG_OK;
        snprintf(d->diag_cause, sizeof(d->diag_cause), "THE GAME ALREADY RUNS AT 60 FPS");
        snprintf(d->diag_stage, sizeof(d->diag_stage), "60 HZ BYPASS (SET 100/120 HZ FOR FG)");
        snprintf(d->diag_advice, sizeof(d->diag_advice), "SET OUTPUT HZ TO 100/120 FOR 2X FG");
        snprintf(d->diag_detail, sizeof(d->diag_detail),
                 "%s renders 60 FPS natively. At 60 Hz output VCFG stays out of the way; set Target Hz to 100 or 120 to enable 60 -> 100/120 FPS (x2) frame generation.", id);
        snprintf(d->step1, sizeof(d->step1), "1. Keep 60 Hz for native 60 FPS.");
        snprintf(d->step2, sizeof(d->step2), "2. Or select 100/120 Hz for x2 frame gen.");
        snprintf(d->step3, sizeof(d->step3), "3. Not really 60 FPS? Send the logs (06 BETA).");
        is = 1;
    } else if (step >= 1 && step <= 3) {
        int gv = (bs && strstr(bs, "FOUND vectors")) || (ts && strstr(ts, "FOUND vectors"));
        d->diag_kind = DIAG_OK;
        snprintf(d->diag_cause, sizeof(d->diag_cause), "FRAME GENERATION RAN (NEW ENGINE)");
        snprintf(d->diag_stage, sizeof(d->diag_stage), gv ? "USING THE GAME'S OWN MOTION VECTORS" : "USING ITS OWN MOTION ESTIMATE");
        snprintf(d->diag_advice, sizeof(d->diag_advice), "NOTHING TO CHANGE");
        snprintf(d->diag_detail, sizeof(d->diag_detail),
                 gv ? "Last session of %s ran 60 Hz frame generation on the game's motion vectors: the best case."
                    : "Last session of %s ran 60 Hz frame generation. The game's motion vectors were not found (yet), so VCFG estimated motion itself.", id);
        snprintf(d->step1, sizeof(d->step1), "1. Nothing to set.");
        snprintf(d->step2, sizeof(d->step2), "2. Press SQUARE to play.");
        snprintf(d->step3, sizeof(d->step3), "3. Picture problems? Send the logs (06 BETA).");
        is = 1;
    }
#undef TAG
    return is;
}
// ---- end advisor: the plugin's frame-120 verdict ----
static const char *strstr_trace_key(const char *t, const char *key)
{
    if (!t || !key || !*key) return NULL;
    int is_inert_key = (strcmp(key, "inert") == 0 || strcmp(key, "inert:") == 0);
    size_t klen = strlen(key);
    const char *h;
    for (const char *p = t; (h = strstr(p, key)) != NULL; p = h + klen) {
        if (is_inert_key) {
            const char *b = h;
            while (b > t && b[-1] != '\n') b--;
            size_t l = strcspn(b, "\n");
            const char *opt = strstr(b, "options effective:");
            if (opt && (size_t)(opt - b) < l) {
                const char *fgi = strstr(b, "framegen=on(inert");
                if (!fgi || (size_t)(fgi - b) >= l) continue;
            }
        }
        return h;
    }
    return NULL;
}
static void crash_plugin_version(const unsigned char *b, size_t n, char *out, size_t cap);
// Installed plugin version ("" = unknown). Set at startup and by the update check; not the launcher version.
static char g_plugin_ver[32];
static long file_mtime(const char *p) { struct stat st; return stat(p, &st) == 0 ? (long)st.st_mtime : 0; }
// Files that hold what works in a game as well as what the plugin has given up there. 1 = given up; path = the file.
//   rmode-, uncap-, pad-: "none 1", or for rmode- the size chosen now is refused. One line per version of the game, the running one first: what an older version did not take says nothing
//   adapt-: what makes the game start, or FG off after failed starts;  memstrike-, betaexp-: parts of the plugin that are off after crashes
static const char *const k_note[] = { "rmode-%s.txt", "uncap-%s.txt", "pad-%s.txt", "adapt-%s.ini", "memstrike-%s.ini", "betaexp-%s.ini" };
enum { NOTE_ADAPT = 3, NOTE_N = 6 };
// rmode-: the place that works in this game is not used at the size chosen now ("pick 5 ... tried 5:2", bit = size): a start at it failed. The row
// says "choose another one", so RETRY is the way back.
static int size_refused(const char *rec, const char *id)
{
    char path[64], key[16];
    size_t n = 0;
    snprintf(path, sizeof(path), CFGDIR "/config-%s.ini", id);
    char *c = (char *)read_all(path, &n);
    const int mode = c ? ini_int(c, "render_mode", 0) : 0;
    free(c);
    const char *p = strstr(rec, " pick "), *t = strstr(rec, " tried ");
    if (mode < 1 || mode > 4 || !p || !t || p[6] < '0' || p[6] > '9') return 0;
    const int pick = atoi(p + 6);
    for (int first = 1; *t; first = 0, t += strcspn(t, ",")) {
        t += first ? 7 : 1;
        const int kl = snprintf(key, sizeof(key), "%d:", pick);
        if (!strncmp(t, key, (size_t)kl)) return atoi(t + kl) >> mode & 1;
    }
    return 0;
}
static int note_gave_up(int i, const char *id, char *path, size_t cap)
{
    char fmt[64]; size_t n = 0;
    snprintf(fmt, sizeof(fmt), CFGDIR "/%s", k_note[i]);
    snprintf(path, cap, fmt, id);
    char *b = (char *)read_all(path, &n);
    if (!b) return 0;
    if (i < NOTE_ADAPT) b[strcspn(b, "\n")] = 0;
    int bad = i < NOTE_ADAPT ? strstr(b, " none 1 ") != NULL || (!i && size_refused(b, id)) : i == NOTE_ADAPT ? ini_int(b, "framegen", 1) == 0 || ini_int(b, "oom_fg_off", 0) > 0
              : strstr(b, "_off = 1") != NULL || ini_int(b, "off", 0) > 0;
    free(b);
    return bad;
}
// A failure memo the plugin keeps for a game: strikes, a no-pool mark, a state file that still says "failed", or an
// adapt file that switched FG off after failed starts.
static int game_fail_memo(const char *id)
{
    static const char *const k_strike[] = { "early", "late60", "camvec", "pro_try", "pro_cls" };
    char path[112];
    for (size_t i = 0; i < sizeof(k_strike) / sizeof(k_strike[0]); i++) {
        snprintf(path, sizeof(path), CFGDIR "/%s-%s.strike", k_strike[i], id);
        if (file_exists(path)) return 1;
    }
    snprintf(path, sizeof(path), CFGDIR "/netpool-%s.nopool", id);
    if (file_exists(path)) return 1;
    snprintf(path, sizeof(path), CFGDIR "/state-%s.ini", id);
    size_t n = 0;
    unsigned char *b = read_all(path, &n);
    int bad = b && (ini_int((const char *)b, "boot_pending", 0) > 0 || ini_int((const char *)b, "fail_count", 0) > 0);
    free(b);
    return bad || note_gave_up(NOTE_ADAPT, id, path, sizeof(path));
}
// The plugin has given up on something in a game that runs: "Render scale", "Unlock FPS" or keeping the menu's buttons from the game (rmode-, uncap-, pad-<TITLE>.txt,
// "none 1"), the 1080p generated frame (scanout-<TITLE>.lost), memory of the game's own for it (ownpool-<TITLE>.low, canvres-<TITLE>.lost), a part of itself that crashed (memstrike-, betaexp-<TITLE>.ini). Not a failure of the game, but RETRY can make it look again.
static int menu_row_gave_up(const char *id)
{
    char mark[112];
    snprintf(mark, sizeof(mark), CFGDIR "/scanout-%s.lost", id);
    if (file_exists(mark)) return 1;
    snprintf(mark, sizeof(mark), CFGDIR "/ownpool-%s.low", id);
    if (file_exists(mark)) return 1;
    snprintf(mark, sizeof(mark), CFGDIR "/canvres-%s.lost", id);
    if (file_exists(mark)) return 1;
    for (int i = 0; i < NOTE_N; i++) if (note_gave_up(i, id, mark, sizeof(mark))) return 1;
    return 0;
}
static void refresh_dev_status(Game *g)
{
    char path[96]; size_t n = 0, an = 0, bn = 0, tn = 0;
    DevCfg *d = &g->dev;
    snprintf(path, sizeof(path), CFGDIR "/safe-%s.state", g->id);
    unsigned char *sb = read_all(path, &n);
    d->safe_state = (sb && n >= 1 && sb[0] >= '0' && sb[0] <= '2') ? (sb[0] - '0') : 0;
    free(sb);

    snprintf(path, sizeof(path), CFGDIR "/adapt-%s.ini", g->id);
    unsigned char *ab = read_all(path, &an);
    d->has_adapt = ab != NULL;
    snprintf(path, sizeof(path), CFGDIR "/crash-%s.txt", g->id);
    unsigned char *cb = read_all(path, &n);
    int crash_exists = cb != NULL;
    long crash_t = crash_exists ? file_mtime(path) : 0;
    char crash_ver[32] = "";
    if (cb) crash_plugin_version(cb, n, crash_ver, sizeof(crash_ver));
    snprintf(path, sizeof(path), CFGDIR "/regdefer-%s", g->id);
    d->reg_deferred = file_exists(path);

    snprintf(path, sizeof(path), CFGDIR "/boot-%s.txt", g->id);
    unsigned char *bb = read_all(path, &bn);
    long proof_t = 0;   // newest current log that shows a start past frame 120
    if (bb && bn >= 8 && dv_log_proves_start((const char *)bb)) proof_t = file_mtime(path);
    if (!bb || bn < 8) {
        free(bb);
        snprintf(path, sizeof(path), CFGDIR "/boot-%s.prev.txt", g->id);
        bb = read_all(path, &bn);
    }
    snprintf(path, sizeof(path), CFGDIR "/trace-%s.txt", g->id);
    unsigned char *tb = read_all(path, &tn);
    if (tb && tn >= 8 && dv_log_proves_start((const char *)tb)) {
        long t = file_mtime(path);
        if (t > proof_t) proof_t = t;
    }
    int ts_prev = 0;   // the trace below is the previous start's .prev fallback
    if (!tb || tn < 8) {
        free(tb);
        snprintf(path, sizeof(path), CFGDIR "/trace-%s.prev.txt", g->id);
        tb = read_all(path, &tn);
        ts_prev = 1;
    }

    // An old crash file that a later good start outlived is not this game's current state (older plugins never rotate it).
    if (cb && dv_crash_superseded(crash_t, proof_t)) { free(cb); cb = NULL; }
    d->diag_kind      = DIAG_NONE;
    d->rec_row        = 0;
    d->rec_mask       = 0;
    d->rec_applied    = 0;
    d->rec_manual     = 0;
    d->rec_eng_sel    = SEL_AUTO;
    d->rec_buf_sel    = BUF_AUTO;
    d->rec_shave_mode = 0;
    d->rec_reg_mode   = 0;
    d->rec_pace_order = 0;
    d->rec_post_mid   = 0;
    d->rec_fps_lock   = 0;
    d->rec_tile_mode  = 0;
    d->n_tail         = 0;

    snprintf(d->diag_cause, sizeof(d->diag_cause), "NO CRASH RECORDED");
    snprintf(d->diag_stage, sizeof(d->diag_stage), "READY FOR TEST");
    snprintf(d->diag_advice, sizeof(d->diag_advice), "AUTO (ALGORITHM) PROFILE");
    snprintf(d->diag_detail, sizeof(d->diag_detail),
             "No crash or error log found for %s. Press R2 to ensure the recommended AUTO profile is active, then launch with SQUARE.",
             g->id);
    snprintf(d->step1, sizeof(d->step1), "1. Press R2 to apply the recommended Advisor profile.");
    snprintf(d->step2, sizeof(d->step2), "2. Press SQUARE to launch %s and test.", g->id);
    snprintf(d->step3, sizeof(d->step3), "3. If an issue occurs, return here and press R2.");

    const char *as = ab ? (const char *)ab : "";
    const char *cs = cb ? (const char *)cb : "";
    const char *bs = bb ? (const char *)bb : "";
    const char *ts = tb ? (const char *)tb : "";

    if (cb) add_tail_lines(d, cs);
    if (d->n_tail < 4 && tb) add_tail_lines(d, ts);
    if (d->n_tail < 4 && bb) add_tail_lines(d, bs);

    // Deterministic log-based telemetry (never depends on live UI sliders so R2 is 100% idempotent):
    int logged_shave   = kv_uint_after(cs, "shave_mode=", kv_uint_after(bs, "shave_mode=", 0));
    int logged_reg     = kv_uint_after(cs, "reg_mode=", kv_uint_after(bs, "reg_mode=", 0));
    int logged_pace    = kv_uint_after(cs, "pace_order=", kv_uint_after(bs, "pace_order=", 0));
    int shave2_failed  = (ini_int(as, "shave2_failed", 0) > 0 ||
                          (ab && ini_int(as, "shave_mode", 0) == 2 && ini_int(as, "adapt_ver", 0) < 234) ||
                          strstr(cs, "shave2_failed=1") != NULL || strstr(bs, "shave2_failed=1") != NULL);
    int no_shave2      = (logged_shave == 2 || shave2_failed);
    int last_num_b     = last_reg_buf_num(bs);
    int last_num_t     = last_reg_buf_num(ts);
    int last_num_c     = kv_uint_after(cs, "ngame=", 0);
    int has_3buf       = (last_num_b >= 3 || last_num_t >= 3 || last_num_c >= 3);
    int is_2b_log      = auto_2buf(g->id) ||
                         (!has_3buf && (last_num_b == 2 || last_num_t == 2 ||
                                        strstr(bs, "(count=2)") != NULL || strstr(ts, "(count=2)") != NULL ||
                                        strstr(ts, "double-buffered game") != NULL || strstr(ts, "1x1_gv_fallback") != NULL ||
                                        strstr(bs, " 1x1 ") != NULL));
    int multi_reg      = count_substr(bs, "RegisterBuffers enter:") + count_substr(ts, "RegisterBuffers handle=");
    int has_shave_log  = (strstr(bs, "arena shave #") != NULL ||
                          kv_uint_after(cs, "shave=", kv_uint_after(bs, "shave=", 0)) > 0);
    int has_vout_only  = (strstr(ts, "flips via sceVideoOutSubmitFlip") != NULL || strstr(ts, "vout_flip") != NULL);
    int has_60fps_inert= (strstr(ts, "60FPS NATIVE") != NULL || strstr(ts, "detected_60fps=1") != NULL || strstr(bs, "60FPS NATIVE") != NULL);
    int has_hdr_inert  = (strstr(ts, "HDR/FMT") != NULL || strstr(bs, "HDR/FMT") != NULL);
    int has_safe_mem   = (strstr(bs, "SAFE NO WORK MEM") != NULL || strstr(ts, "SAFE NO WORK MEM") != NULL ||
                          strstr(bs, "refused (NO WORK MEM)") != NULL || strstr(ts, "NO WORK MEM") != NULL ||
                          strstr(bs, "SAFE NO DISPLAY MEM") != NULL || strstr(ts, "SAFE NO DISPLAY MEM") != NULL ||
                          strstr(bs, "refused (NO DISPLAY MEM)") != NULL || strstr(ts, "NO DISPLAY MEM") != NULL ||
                          strstr(bs, "SAFE NO GPU MEM") != NULL || strstr(ts, "SAFE NO GPU MEM") != NULL ||
                          strstr(bs, "refused (NO GPU MEM)") != NULL || strstr(ts, "NO GPU MEM") != NULL);
    int has_inert_log  = (has_safe_mem || has_hdr_inert || has_60fps_inert ||
                          strstr(bs, "INERT:") != NULL || strstr(ts, "INERT:") != NULL ||
                          strstr(bs, "refused (") != NULL || strstr(ts, "safe mode: refused") != NULL);
    // Flip queue and GPU readings of the session's regime (median of the last windows, never the warm-up window).
    // CADENCE "missed" counts flips the monitor thread did not see, not frames that missed the screen: on CUSA02299
    // the unpinned monitor saw 3-14 of 60 generated frames while VideoOut showed all of them (M1R1 by FLIPLOG and the
    // camera), so it is shown in the text but decides nothing.
    TraceRegime tr;
    trace_regime(tb ? ts : NULL, &tr);
    unsigned pace_to   = tr.pace_to > 0 ? (unsigned)tr.pace_to : 0u;
    unsigned missed_vb = tr.missed > 0 ? (unsigned)tr.missed : 0u;
    int stalled        = strstr(ts, "STALL SNAPSHOT") != NULL || pace_to > 10;
    // No GPU headroom: real frames held past their slot in a quarter or more of the windows while our passes take
    // 6 ms or more of the GPU (the 30 fps budget is 33.4 ms and the game needs the rest). "game span" is not the game's
    // GPU cost (it is the time between our passes, idle included: span + ours stays ~33.4 ms whatever we cost).
    int gpu_tight      = tr.n_gpu >= 3 && tr.n_stat >= 4 && tr.ours >= 600 && tr.drops * 4 >= tr.n_stat;
    int fg_ran         = (strstr(ts, "mode4 #") != NULL || strstr(ts, "vout fg #") != NULL ||
                          strstr(bs, "gnm #100") != NULL || strstr(bs, "flip #100") != NULL);
    // alloc_dm logs a FAILED line for each range it tries; only a failure gpu_init never recovered from is OOM.
    int alloc_dm_oom   = (strstr(bs, "alloc_dm FAIL") != NULL && strstr(bs, "gpu_init ok") == NULL);

    if (!cb && advisor_ladder(d, g->id, bs, ts, ts_prev)) {
        // the plugin's own frame-120 verdict of the last start explains it better than the rules below (2.37+)
    } else if (cb) {
        const char *sig = strstr(cs, "SIGBUS") ? "SIGBUS" :
                          strstr(cs, "SIGILL") ? "SIGILL" :
                          strstr(cs, "SIGABRT") ? "SIGABRT" : "SIGSEGV";
        unsigned flips = (unsigned)kv_uint_after(cs, "flips=", 0);
        int in_sub     = kv_uint_after(cs, "in_submit=", 0);
        int afail      = kv_uint_after(cs, "alloc_fail=", 0);
        char tp_name[64];
        int tp_prx     = extract_third_party_prx(cs, tp_name, sizeof(tp_name));
        int oom = afail > 0 || strstr(cs, "AllocateDirectMemory") || strstr(cs, "MapDirectMemory") ||
                  strstr(bs, "dmem_FAIL") || strstr(ts, "gpu_init: no memory") || strstr(bs, "[LOWMEM] valve=0");
        if (tp_prx) {
            d->diag_kind  = DIAG_BOOT_EARLY;
            d->rec_manual = 0;
            snprintf(d->diag_cause, sizeof(d->diag_cause), "%s IN %s (3RD-PARTY PRX)", sig, tp_name);
            snprintf(d->diag_stage, sizeof(d->diag_stage), "EXTERNAL GOLDHEN PLUGIN FAULT");
            snprintf(d->diag_advice, sizeof(d->diag_advice), "CHECK / DISABLE %s IN PLUGINS.INI", tp_name);
            snprintf(d->diag_detail, sizeof(d->diag_detail),
                     "Crash (%s at flip %u) occurred inside third-party plugin %s, not inside VCFG.",
                     sig, flips, tp_name);
            snprintf(d->step1, sizeof(d->step1), "1. Fault address is inside %s.", tp_name);
            snprintf(d->step2, sizeof(d->step2), "2. Update or disable %s for %s in plugins.ini.", tp_name, g->id);
            snprintf(d->step3, sizeof(d->step3), "3. Press TRIANGLE to keep VCFG on AUTO.");
        } else if (oom) {
            d->diag_kind      = DIAG_OOM_BOOT;
            d->rec_manual     = 1;
            d->rec_eng_sel    = (g->engine == ENGINE_NEW) ? SEL_NEW : SEL_ALT;
            d->rec_buf_sel    = is_2b_log ? BUF_2BUF : BUF_AUTO;
            d->rec_shave_mode = no_shave2 ? 0 : ((flips == 0 && logged_shave >= 1) ? 2 : (has_shave_log ? 1 : 2));
            d->rec_reg_mode   = (flips == 0 && no_shave2) ? 0 : ((flips == 0) ? 2 : 1);
            d->rec_pace_order = is_2b_log ? 3 : 2;
            d->rec_post_mid   = 1;
            d->rec_row        = 2;
            snprintf(d->diag_cause, sizeof(d->diag_cause), "%s: GPU / DIRECT MEM OOM", sig);
            snprintf(d->diag_stage, sizeof(d->diag_stage), "VRAM EXHAUSTED AT FLIP %u", flips);
            snprintf(d->diag_advice, sizeof(d->diag_advice), "ALT + %s + %s (R2: APPLY ALL)",
                     rec_shave_label(d->rec_shave_mode),
                     rec_reg_label(d->rec_reg_mode, 0));
            snprintf(d->diag_detail, sizeof(d->diag_detail),
                     "DirectMemory conflict (%s at flip %u, alloc_fail=%d). Press R2 to apply ALT low-VRAM engine + %s + %s + MID ONLY.",
                     sig, flips, afail,
                     rec_shave_label(d->rec_shave_mode),
                     rec_reg_label(d->rec_reg_mode, 1));
            snprintf(d->step1, sizeof(d->step1), "1. Press R2 to apply the full Low-VRAM Advisor profile.");
            snprintf(d->step2, sizeof(d->step2), "2. Sets ALT Engine + %s + %s.",
                     rec_shave_label(d->rec_shave_mode),
                     rec_reg_label(d->rec_reg_mode, 1));
            snprintf(d->step3, sizeof(d->step3), "3. Press SQUARE to re-test the game.");
        } else if (flips == 0 || strstr(cs, "RegisterBuffers") || strstr(cs, "BatchMap")) {
            d->diag_kind      = DIAG_BOOT_EARLY;
            d->rec_manual     = 1;
            d->rec_eng_sel    = (g->engine == ENGINE_NEW) ? SEL_NEW : SEL_ALT;
            d->rec_buf_sel    = is_2b_log ? BUF_2BUF : BUF_AUTO;
            d->rec_shave_mode = no_shave2 ? 0 : ((strstr(cs, "RegisterBuffers") || strstr(bs, "BatchMap")) ? 1 : 2);
            d->rec_reg_mode   = no_shave2 ? 0 : ((logged_reg == 1) ? 2 : 1);
            d->rec_pace_order = is_2b_log ? 3 : 2;
            d->rec_post_mid   = 1;
            d->rec_row        = (d->rec_shave_mode == 2) ? 2 : 3;
            snprintf(d->diag_cause, sizeof(d->diag_cause), "%s BEFORE FIRST FRAME", sig);
            snprintf(d->diag_stage, sizeof(d->diag_stage), "EARLY BOOT / BUFFER REG HOOK");
            snprintf(d->diag_advice, sizeof(d->diag_advice), "ALT + %s + %s (R2: APPLY ALL)",
                     rec_shave_label(d->rec_shave_mode),
                     rec_reg_label(d->rec_reg_mode, 0));
            snprintf(d->diag_detail, sizeof(d->diag_detail),
                     "Crash (%s) during engine init before frame 1. Press R2 to isolate display buffers in %s and use %s memory hook.",
                     sig,
                     rec_reg_label(d->rec_reg_mode, 1),
                     rec_shave_label(d->rec_shave_mode));
            snprintf(d->step1, sizeof(d->step1), "1. Press R2 to apply the full Boot-Safe Advisor profile.");
            snprintf(d->step2, sizeof(d->step2), "2. Sets ALT + %s + %s.",
                     rec_shave_label(d->rec_shave_mode),
                     rec_reg_label(d->rec_reg_mode, 1));
            snprintf(d->step3, sizeof(d->step3), "3. Press SQUARE to test boot stability.");
        } else if (in_sub || strstr(cs, "SubmitAndFlip") || strstr(cs, "SubmitDone") ||
                   strstr(cs, "VideoOutSubmitFlip") || strstr(cs, "WaitOnAddress")) {
            d->diag_kind      = DIAG_FLIP_STALL;
            d->rec_manual     = 1;
            d->rec_eng_sel    = SEL_AUTO;
            d->rec_buf_sel    = is_2b_log ? BUF_2BUF : BUF_AUTO;
            d->rec_shave_mode = 1;
            d->rec_reg_mode   = 1;
            d->rec_pace_order = (logged_pace == 2 || is_2b_log) ? 3 : 2;
            d->rec_post_mid   = 1;
            d->rec_row        = 4;
            snprintf(d->diag_cause, sizeof(d->diag_cause), "%s IN FLIP SUBMIT (F%u)", sig, flips);
            snprintf(d->diag_stage, sizeof(d->diag_stage), "SUBMIT / VBLANK PACER CONFLICT");
            snprintf(d->diag_advice, sizeof(d->diag_advice), "%s + TOP GROUP + MID ONLY (R2)",
                     d->rec_pace_order == 3 ? "TIMER (PAIR)" : "POST-SUBMIT");
            snprintf(d->diag_detail, sizeof(d->diag_detail),
                     "Crash (%s at flip %u, in_submit=%d) inside flip submission. Press R2 to configure %s pacing + TOP GROUP + MID ONLY.",
                     sig, flips, in_sub, d->rec_pace_order == 3 ? "TIMER (PAIR)" : "POST-SUBMIT");
            snprintf(d->step1, sizeof(d->step1), "1. Press R2 to apply the full Flip-Safe Advisor profile.");
            snprintf(d->step2, sizeof(d->step2), "2. Sets %s + TOP GROUP + VALVE ONLY.",
                     d->rec_pace_order == 3 ? "TIMER (PAIR)" : "POST-SUBMIT");
            snprintf(d->step3, sizeof(d->step3), "3. Press SQUARE to launch.");
        } else {
            d->diag_kind      = DIAG_REG_CONFLICT;
            d->rec_manual     = 1;
            d->rec_eng_sel    = (g->engine == ENGINE_NEW) ? SEL_NEW : SEL_ALT;
            d->rec_buf_sel    = is_2b_log ? BUF_2BUF : BUF_AUTO;
            d->rec_shave_mode = 1;
            d->rec_reg_mode   = 1;
            d->rec_pace_order = is_2b_log ? 3 : 2;
            d->rec_post_mid   = 1;
            d->rec_row        = 3;
            snprintf(d->diag_cause, sizeof(d->diag_cause), "%s AT FLIP %u", sig, flips);
            snprintf(d->diag_stage, sizeof(d->diag_stage), "MID-GAME ARENA / REG CONFLICT");
            snprintf(d->diag_advice, sizeof(d->diag_advice), "ALT + VALVE ONLY + TOP GROUP (R2)");
            snprintf(d->diag_detail, sizeof(d->diag_detail),
                     "Mid-session fault (%s at flip %u). Engine re-allocated display buffers or hit arena limits. Press R2 to apply full isolation profile.",
                     sig, flips);
            snprintf(d->step1, sizeof(d->step1), "1. Press R2 to apply VALVE ONLY + TOP GROUP (16-N).");
            snprintf(d->step2, sizeof(d->step2), "2. Sets %s pacing + MID ONLY post target.",
                     d->rec_pace_order == 3 ? "TIMER (PAIR)" : "POST-SUBMIT");
            snprintf(d->step3, sizeof(d->step3), "3. Press SQUARE to verify stability.");
        }
    } else if (d->safe_state > 0 && !has_inert_log && !fg_ran) {
        d->diag_kind      = DIAG_BOOT_EARLY;
        d->rec_manual     = 1;
        d->rec_eng_sel    = (g->engine == ENGINE_NEW) ? SEL_NEW : SEL_ALT;
        d->rec_buf_sel    = is_2b_log ? BUF_2BUF : BUF_AUTO;
        d->rec_shave_mode = no_shave2 ? 0 : ((multi_reg >= 2) ? 1 : 2);
        d->rec_reg_mode   = 1;
        d->rec_pace_order = is_2b_log ? 3 : 2;
        d->rec_post_mid   = 1;
        d->rec_row        = 2;
        snprintf(d->diag_cause, sizeof(d->diag_cause),
                 d->safe_state >= 2 ? "SAFE MODE: FG PAUSED FOR THIS GAME" : "SAFE MODE: LATE START (FRAME 120)");
        snprintf(d->diag_stage, sizeof(d->diag_stage),
                 d->safe_state >= 2 ? "PLUGIN SAFE MODE 2 (PASSIVE)" : "PLUGIN SAFE MODE 1 (DEFERRED)");
        snprintf(d->diag_advice, sizeof(d->diag_advice), "ALT + %s + TOP GROUP (R2: APPLY)",
                 rec_shave_label(d->rec_shave_mode));
        snprintf(d->diag_detail, sizeof(d->diag_detail),
                 "The plugin runs this game in safe mode (safe_state=%d) after %s before frame 120. Not a crash. R2 applies the Boot-Safe profile, R3 forgets the notes and retries.",
                 d->safe_state, d->safe_state >= 2 ? "2+ incomplete starts" : "an incomplete start");
        snprintf(d->step1, sizeof(d->step1), "1. Press R2 to apply ALT + %s + TOP GROUP.",
                 rec_shave_label(d->rec_shave_mode));
        snprintf(d->step2, sizeof(d->step2), "2. Or press TRIANGLE to restore AUTO (ALGORITHM).");
        snprintf(d->step3, sizeof(d->step3), "3. Press SQUARE to launch and test.");
    } else if (has_safe_mem || strstr(bs, "dmem_FAIL") || strstr(ts, "gpu_init: no memory") || strstr(ts, "work memory: none") || alloc_dm_oom) {
        d->diag_kind      = DIAG_OOM_BOOT;
        d->rec_manual     = 1;
        d->rec_eng_sel    = SEL_ALT;
        d->rec_buf_sel    = is_2b_log ? BUF_2BUF : BUF_AUTO;
        d->rec_shave_mode = 0;
        d->rec_reg_mode   = 1;
        d->rec_pace_order = is_2b_log ? 3 : 2;
        d->rec_post_mid   = 1;
        d->rec_row        = 1;
        snprintf(d->diag_cause, sizeof(d->diag_cause),
                 has_safe_mem ? "INERT: SAFE NO WORK / DISPLAY MEM" : "GPU WORK MEMORY ALLOC FAILED");
        snprintf(d->diag_stage, sizeof(d->diag_stage), "NOT ENOUGH FREE DIRECT MEMORY");
        snprintf(d->diag_advice, sizeof(d->diag_advice), "ALT ENGINE + VALVE+SHAVE + TOP GROUP (R2)");
        snprintf(d->diag_detail, sizeof(d->diag_detail),
                 "Game booted without crashing, but VCFG could not allocate DirectMemory for optical flow textures (dmem_FAIL in log).");
        snprintf(d->step1, sizeof(d->step1), "1. Press R2 to set ALT Engine + VALVE+SHAVE + TOP GROUP.");
        snprintf(d->step2, sizeof(d->step2), "2. Enables MID ONLY post target to save memory.");
        snprintf(d->step3, sizeof(d->step3), "3. Re-launch with SQUARE.");
    } else if (is_2b_log && !fg_ran &&
               (strstr_trace_key(ts, "inert") || strstr(ts, "no mid") || strstr(bs, "pcopy=0") || strstr(bs, "want_pcopy=0") || strstr(bs, "two_buffer=0"))) {
        d->diag_kind      = DIAG_2BUF_NEEDED;
        d->rec_manual     = 1;
        d->rec_eng_sel    = auto_alt(g->id) ? SEL_ALT : SEL_CLASSIC;
        d->rec_buf_sel    = BUF_2BUF;
        d->rec_shave_mode = 1;
        d->rec_reg_mode   = 1;
        d->rec_pace_order = 3;
        d->rec_post_mid   = 1;
        d->rec_row        = 1;
        snprintf(d->diag_cause, sizeof(d->diag_cause), "2-BUFFER / 1X1 FLIP WITHOUT PCOPY");
        snprintf(d->diag_stage, sizeof(d->diag_stage), "ONLY 2 DISPLAY BUFFERS REGISTERED");
        snprintf(d->diag_advice, sizeof(d->diag_advice), "2-BUFFER PCOPY + TOP GROUP + TIMER (R2)");
        snprintf(d->diag_detail, sizeof(d->diag_detail),
                 "Log shows a 2-buffer swapchain without extra mid-buffer slots. Press R2 to configure 2-BUFFER present copy + TOP GROUP + TIMER pacing.");
        snprintf(d->step1, sizeof(d->step1), "1. Press R2 to apply 2-BUFFER + TOP GROUP + TIMER.");
        snprintf(d->step2, sizeof(d->step2), "2. Sets VALVE ONLY + MID ONLY automatically.");
        snprintf(d->step3, sizeof(d->step3), "3. Press SQUARE to launch.");
    } else if (fg_ran) {
        if (stalled) {
            d->diag_kind      = DIAG_FLIP_STALL;
            d->rec_manual     = 1;
            d->rec_eng_sel    = SEL_AUTO;
            d->rec_buf_sel    = is_2b_log ? BUF_2BUF : BUF_AUTO;
            d->rec_shave_mode = (multi_reg >= 2) ? 1 : 0;
            d->rec_reg_mode   = 1;
            d->rec_pace_order = (logged_pace == 2 || is_2b_log) ? 3 : 2;
            d->rec_post_mid   = 1;
            d->rec_row        = 4;
            snprintf(d->diag_cause, sizeof(d->diag_cause), "FLIP PACING CONTENTION (%u TO, %u MISS)", pace_to, missed_vb);
            snprintf(d->diag_stage, sizeof(d->diag_stage), "FG ACTIVE WITH CADENCE STALLS");
            snprintf(d->diag_advice, sizeof(d->diag_advice), "%s + TOP GROUP + MID ONLY (R2)",
                     d->rec_pace_order == 3 ? "TIMER (PAIR)" : "POST-SUBMIT");
            snprintf(d->diag_detail, sizeof(d->diag_detail),
                     "FG ran, but trace recorded %u pace timeouts and %u missed vblanks. Press R2 to apply %s pacing + TOP GROUP + MID ONLY.",
                     pace_to, missed_vb, d->rec_pace_order == 3 ? "TIMER (PAIR)" : "POST-SUBMIT");
            snprintf(d->step1, sizeof(d->step1), "1. Press R2 to apply %s + TOP GROUP + MID ONLY.",
                     d->rec_pace_order == 3 ? "TIMER (PAIR)" : "POST-SUBMIT");
            snprintf(d->step2, sizeof(d->step2), "2. Eliminates flip queue contention on loading/cutscenes.");
            snprintf(d->step3, sizeof(d->step3), "3. Press SQUARE to launch.");
        } else if (strstr(ts, "CADENCE") == NULL) {
            d->diag_kind = DIAG_NONE;
            snprintf(d->diag_cause, sizeof(d->diag_cause), "TRACE LOG TRUNCATED (QUIETLOG)");
            snprintf(d->diag_stage, sizeof(d->diag_stage), "NO CADENCE LINES IN TRACE");
            snprintf(d->diag_advice, sizeof(d->diag_advice), "REMOVE QUIETLOG FOR CADENCE DIAG");
            snprintf(d->diag_detail, sizeof(d->diag_detail),
                     "Trace log for %s has no CADENCE lines (quietlog active or short run); cadence diagnostics are unavailable.",
                     g->id);
            snprintf(d->step1, sizeof(d->step1), "1. Remove quietlog_%s to restore CADENCE logging.", g->id);
            snprintf(d->step2, sizeof(d->step2), "2. Or press R2 to sync the AUTO profile.");
            snprintf(d->step3, sizeof(d->step3), "3. Press SQUARE to launch.");
        } else if (gpu_tight) {
            // The registration, pacing and memory recipe stay as they are (R2 changes nothing, do_apply_advice): the
            // fix is a cheaper post-process. Name the most expensive pass of the split.
            const char *pass = "WARP8";
            int pms = tr.warp;
            if (tr.rcas > pms) { pass = "RCAS8 (SHARPEN/AA)"; pms = tr.rcas; }
            if (tr.pcopy > pms) { pass = "PCOPY8 (2-BUFFER COPY)"; pms = tr.pcopy; }
            int rcas_top = tr.rcas >= 0 && tr.rcas >= tr.warp && tr.rcas >= tr.pcopy;
            d->diag_kind      = DIAG_GPU_HEADROOM;
            d->rec_manual     = d->manual_mode;
            d->rec_eng_sel    = d->manual_mode ? g->eng_sel : SEL_AUTO;
            d->rec_buf_sel    = d->manual_mode ? g->buf_sel : BUF_AUTO;
            d->rec_shave_mode = d->manual_mode ? d->shave_mode : 0;
            d->rec_reg_mode   = d->manual_mode ? d->reg_mode : 0;
            d->rec_pace_order = d->manual_mode ? d->pace_order : 0;
            d->rec_post_mid   = d->manual_mode ? d->post_mid : 0;
            d->rec_fps_lock   = d->manual_mode ? d->fps_lock : 0;
            d->rec_tile_mode  = d->manual_mode ? d->tile_mode : 0;
            d->rec_row        = 0;
            snprintf(d->diag_cause, sizeof(d->diag_cause), "NO GPU HEADROOM (OURS %d.%d MS, %d/%d DROPS)",
                     tr.ours / 100, (tr.ours % 100) / 10, tr.drops, tr.n_stat);
            snprintf(d->diag_stage, sizeof(d->diag_stage), "FG ACTIVE, GAME LOSES REAL FRAMES");
            snprintf(d->diag_advice, sizeof(d->diag_advice), rcas_top ? "LOWER SHARPNESS / AA (NO R2 CHANGE)" :
                     "LOWER POST-PROCESS COST (NO R2 CHANGE)");
            snprintf(d->diag_detail, sizeof(d->diag_detail),
                     "Our GPU passes take %d.%d ms per frame (largest: %s %d.%d ms) and the game held a frame too long in %d of %d windows. Flip queue OK (%u pace timeouts).",
                     tr.ours / 100, (tr.ours % 100) / 10, pass, pms / 100, (pms % 100) / 10, tr.drops, tr.n_stat, pace_to);
            snprintf(d->step1, sizeof(d->step1), rcas_top ? "1. VCFG game settings: Sharpness 0, Anti-aliasing OFF." :
                     "1. VCFG game settings: lower Sharpness and Anti-aliasing.");
            snprintf(d->step2, sizeof(d->step2), "2. Keep the current engine, buffers and pacing (R2: none).");
            snprintf(d->step3, sizeof(d->step3), "3. Press SQUARE, play the same scene and check again.");
        } else {
            d->diag_kind = DIAG_OK;
            if (g->experimental && is_2b_log) {
                d->rec_manual     = 1;
                d->rec_eng_sel    = auto_alt(g->id) ? SEL_ALT : SEL_CLASSIC;
                d->rec_buf_sel    = BUF_2BUF;
                d->rec_shave_mode = 1;
                d->rec_reg_mode   = 1;
                d->rec_pace_order = 3;
                d->rec_post_mid   = 1;
            }
            snprintf(d->diag_cause, sizeof(d->diag_cause), "LAST SESSION RAN NORMALLY");
            snprintf(d->diag_stage, sizeof(d->diag_stage), "FG PIPELINE ACTIVE & VERIFIED");
            snprintf(d->diag_advice, sizeof(d->diag_advice), "OPTIMAL PROFILE VERIFIED (R2: SYNC)");
            snprintf(d->diag_detail, sizeof(d->diag_detail),
                     "Last session of %s reached steady-state 60Hz frame generation with no crashes. Press R2 to ensure the verified profile is synced.",
                     g->id);
            snprintf(d->step1, sizeof(d->step1), "1. Press R2 to sync the verified Advisor profile.");
            snprintf(d->step2, sizeof(d->step2), "2. Garbled blocks? Cycle Tile Mode (0x0D / 0x0E / LINEAR).");
            snprintf(d->step3, sizeof(d->step3), "3. Uneven frame rate? Set FPS Lock to one the game holds.");
        }
    } else if (bb || tb) {
        // INERT only when a log really says so; a plain "no FG frames yet" boot is not an inert verdict
        d->diag_kind = has_inert_log ? DIAG_INERT : DIAG_NONE;
        if (has_hdr_inert) {
            d->rec_manual = 0;
            snprintf(d->diag_cause, sizeof(d->diag_cause), "PS4 HDR10 OUTPUT IS ENABLED");
            snprintf(d->diag_stage, sizeof(d->diag_stage), "10-BIT PQ SWAPCHAIN (0x88740000)");
            snprintf(d->diag_advice, sizeof(d->diag_advice), "DISABLE HDR IN PS4 VIDEO SETTINGS");
            snprintf(d->diag_detail, sizeof(d->diag_detail),
                     "Game registered a 10-bit HDR10 display buffer. Turn off HDR in PS4 Settings -> Sound and Screen -> Video Output Settings to run 60Hz FG.");
            snprintf(d->step1, sizeof(d->step1), "1. Open PS4 Settings -> Sound and Screen -> Video Output.");
            snprintf(d->step2, sizeof(d->step2), "2. Set HDR -> Off (switches game to 8-bit SDR).");
            snprintf(d->step3, sizeof(d->step3), "3. Launch %s again with SQUARE.", g->id);
        } else if (has_60fps_inert) {
            d->rec_manual     = 1;
            d->rec_eng_sel    = SEL_AUTO;
            d->rec_buf_sel    = is_2b_log ? BUF_2BUF : BUF_AUTO;
            d->rec_shave_mode = 1;
            d->rec_reg_mode   = 1;
            d->rec_pace_order = 2;
            d->rec_post_mid   = 1;
            d->rec_fps_lock   = lock_to_dev(30);
            d->rec_row        = 6;
            snprintf(d->diag_cause, sizeof(d->diag_cause), "UNLOCKED / 60 FPS NATIVE DETECTED");
            snprintf(d->diag_stage, sizeof(d->diag_stage), "60 HZ BYPASS (SET 100/120 HZ FOR 2X FG)");
            snprintf(d->diag_advice, sizeof(d->diag_advice), "100/120 HZ OR 30 FPS LOCK (R2)");
            snprintf(d->diag_detail, sizeof(d->diag_detail),
                     "Game ran above 48 FPS so 60 Hz bypass engaged. Select 100/120 Hz for 60 -> 100/120 FPS (x2), or press R2 to lock to 30 FPS for 60 Hz FG.");
            snprintf(d->step1, sizeof(d->step1), "1. Set Output Hz to 100/120 for 60 -> 120 FG.");
            snprintf(d->step2, sizeof(d->step2), "2. Or press R2 to lock 30 FPS at 60 Hz.");
            snprintf(d->step3, sizeof(d->step3), "3. Press SQUARE to launch.");
        } else {
            d->rec_manual     = 1;
            d->rec_eng_sel    = auto_alt(g->id) ? SEL_ALT : SEL_CLASSIC;
            d->rec_buf_sel    = is_2b_log ? BUF_2BUF : BUF_AUTO;
            d->rec_shave_mode = 1;
            d->rec_reg_mode   = 1;
            d->rec_pace_order = is_2b_log ? 3 : 2;
            d->rec_post_mid   = 1;
            d->rec_row        = (multi_reg >= 2) ? 3 : 4;
            snprintf(d->diag_cause, sizeof(d->diag_cause),
                     multi_reg >= 2 ? "LOADING SCREEN BUFFER RE-REG" :
                     (has_vout_only ? "DIRECT VIDEOOUT FLIP PATH" : "NO FG FRAMES GENERATED YET"));
            snprintf(d->diag_stage, sizeof(d->diag_stage),
                     multi_reg >= 2 ? "STREAMING SWAPCHAIN RESET" : "GAME EXITED EARLY OR INERT PATH");
            snprintf(d->diag_advice, sizeof(d->diag_advice), "TOP GROUP + %s + MID ONLY (R2)",
                     d->rec_pace_order == 3 ? "TIMER (PAIR)" : "POST-SUBMIT");
            snprintf(d->diag_detail, sizeof(d->diag_detail),
                     "Boot log exists for %s, but no FG frames were recorded. Press R2 to apply TOP GROUP (16-N) + %s pacing + VALVE ONLY.",
                     g->id, d->rec_pace_order == 3 ? "TIMER (PAIR)" : "POST-SUBMIT");
            snprintf(d->step1, sizeof(d->step1), "1. Press R2 to apply TOP GROUP + %s + VALVE ONLY.",
                     d->rec_pace_order == 3 ? "TIMER (PAIR)" : "POST-SUBMIT");
            snprintf(d->step2, sizeof(d->step2), "2. Isolates loading-screen buffer resets and flip pacing.");
            snprintf(d->step3, sizeof(d->step3), "3. Press SQUARE to launch and play past the menu.");
        }
    }

    {
        char gv[32] = "";
        size_t vn = 0;
        snprintf(path, sizeof(path), CFGDIR "/vcfg_ver_%s", g->id);
        unsigned char *vb = read_all(path, &vn);
        if (vb) {
            size_t k = 0;
            while (k < vn && k + 1 < sizeof(gv) && vb[k] > ' ') { gv[k] = (char)vb[k]; k++; }
            gv[k] = 0;
            free(vb);
        }
        DevVerdictIn vi;
        vi.has_crash = crash_exists; vi.crash_t = crash_t; vi.proof_t = proof_t;
        vi.safe_state = d->safe_state;
        vi.fail_memo = game_fail_memo(g->id);
        vi.hint_diag = d->diag_kind == DIAG_OOM_BOOT || d->diag_kind == DIAG_2BUF_NEEDED || d->diag_kind == DIAG_FLIP_STALL;
        vi.crash_ver = crash_ver; vi.game_ver = gv; vi.inst_ver = g_plugin_ver;
        DevVerdict v = dev_verdict(&vi);
        d->has_crash = v.crash_live;
        d->dv_state = v.state;
        // the plugin's low-memory notice sends the player to R3 RETRY: a refused canvas (classic-<id>.auto) is something to forget too
        snprintf(path, sizeof(path), CFGDIR "/classic-%s.auto", g->id);
        d->can_retry = v.can_retry || menu_row_gave_up(g->id) || file_exists(path);
        if (v.state == DV_NEWVER) {
            char old[64];
            snprintf(old, sizeof(old), "%s", d->diag_cause);
            snprintf(d->diag_cause, sizeof(d->diag_cause), "NEW VERSION: TRY AGAIN");
            snprintf(d->diag_stage, sizeof(d->diag_stage), "BEFORE: %.50s", old);
            snprintf(d->diag_advice, sizeof(d->diag_advice), "R3: RETRY, THEN SQUARE");
            snprintf(d->diag_detail, sizeof(d->diag_detail),
                     "The last failure of %s was on an older plugin than the installed one. Launch it again with SQUARE. R3 first forgets the old failure notes.",
                     g->id);
            snprintf(d->step1, sizeof(d->step1), "1. Press R3 to forget the old failure notes.");
            snprintf(d->step2, sizeof(d->step2), "2. Press SQUARE to launch %s again.", g->id);
            snprintf(d->step3, sizeof(d->step3), "3. If it fails again, return here and press R2.");
        }
    }

    // Compare current settings against the full Advisor target recipe (rec_*):
    int mask = 0;
    if (d->rec_manual == 0) {
        if (d->manual_mode != 0) {
            if (g->eng_sel != SEL_AUTO || g->buf_sel != BUF_AUTO) mask |= (1 << 1);
            if (d->shave_mode != 0) mask |= (1 << 2);
            if (d->reg_mode   != 0) mask |= (1 << 3);
            if (d->pace_order != 0) mask |= (1 << 4);
            if (d->post_mid   != 0) mask |= (1 << 5);
            if (d->fps_lock   != 0) mask |= (1 << 6);
            if (d->tile_mode  != 0) mask |= (1 << 7);
            if (!mask) mask = (1 << 1);
        }
    } else {
        int cur_eng = d->manual_mode ? g->eng_sel : SEL_AUTO;
        int cur_buf = d->manual_mode ? g->buf_sel : BUF_AUTO;
        int cur_shv = d->manual_mode ? d->shave_mode : 0;
        int cur_reg = d->manual_mode ? d->reg_mode   : 0;
        int cur_pac = d->manual_mode ? d->pace_order : 0;
        int cur_pst = d->manual_mode ? d->post_mid   : 0;
        int cur_lck = d->manual_mode ? d->fps_lock   : 0;
        int cur_til = d->manual_mode ? d->tile_mode  : 0;
        if (cur_eng != d->rec_eng_sel || cur_buf != d->rec_buf_sel) mask |= (1 << 1);
        if (cur_shv != d->rec_shave_mode) mask |= (1 << 2);
        if (cur_reg != d->rec_reg_mode)   mask |= (1 << 3);
        if (cur_pac != d->rec_pace_order) mask |= (1 << 4);
        if (cur_pst != d->rec_post_mid)   mask |= (1 << 5);
        if (cur_lck != d->rec_fps_lock)   mask |= (1 << 6);
        if (cur_til != d->rec_tile_mode)  mask |= (1 << 7);
        if (!d->manual_mode && !mask) mask = (1 << 1);
    }
    d->rec_mask    = mask;
    d->rec_applied = (mask == 0) ? 1 : 0;
    if (d->rec_applied) {
        d->rec_row = 0;
    } else if (d->rec_row == 0 || !(mask & (1 << d->rec_row))) {
        for (int i = 1; i <= 7; i++) {
            if (mask & (1 << i)) { d->rec_row = i; break; }
        }
    }

    free(ab); free(cb); free(bb); free(tb);
}
static void load_settings(App *a)
{
    size_t n; char path[96];
    unsigned char *l = read_all(CFGDIR "/vcfg_launcher.ini", &n);
    const char *t = l ? (const char *)l : "";
    a->defaults = (Settings){ ini_int(t, "fg", 1), ini_int(t, "preset", 0), ini_int(t, "sharp", 40), ini_int(t, "enhance", 1), ini_int(t, "overlay", 0),
                              ini_int(t, "below30", 0) != 0, ini_int(t, "shallow_queue", 0) != 0,
                              fg_ver_sanitize(ini_int(t, "fg_ver", 0)), hz_sanitize(ini_int(t, "target_hz", 60)), mult_sanitize(ini_int(t, "fg_mult", 2)) };
    a->overlay_pos = ini_int(t, "overlay_pos", 4); a->overlay_opacity = ini_int(t, "overlay_opacity", 80);
    a->overlay_only = ini_int(t, "overlay_only", 0) != 0;
    a->post_only = ini_int(t, "post_only", 0) != 0;
    a->menu_combo = menu_combo_sanitize((uint32_t)ini_int(t, "menu_combo", (int)MENU_COMBO_DEFAULT));   // preset or recorded mask, else L3 + R3
    a->dark_theme = ini_int(t, "dark_theme", 1);
    a->pro_try = pro_try_from_ini(t);   // PROTRY switch (06 BETA, L2)
    a->fg_path = fg_path_from_ini(t);   // ENGSEL FG path (06 BETA, R2)
    a->net_telemetry = ini_int(t, "auto_send", 1);
    ini_str(t, "telemetry_host", a->telemetry_host, sizeof(a->telemetry_host), "62.60.230.108");
    if (!a->telemetry_host[0]) snprintf(a->telemetry_host, sizeof(a->telemetry_host), "62.60.230.108");
    a->telemetry_port = ini_int(t, "telemetry_port", 8765);
    if (a->telemetry_port <= 0) a->telemetry_port = 8765;
    a->update_never_check = ini_int(t, "update_never_check", 0) != 0 ? 1 : 0;
    ini_str(t, "update_host", a->update_host, sizeof(a->update_host), "62.60.230.108");
    if (!a->update_host[0]) snprintf(a->update_host, sizeof(a->update_host), "62.60.230.108");
    a->update_port = ini_int(t, "update_port", 80);
    if (a->update_port <= 0 || a->update_port > 65535) a->update_port = 80;
    ini_str(t, "update_path", a->update_path, sizeof(a->update_path), "/vcfg/beta");
    if (a->update_path[0] != '/') snprintf(a->update_path, sizeof(a->update_path), "/vcfg/beta");
    {
        char lstr[16] = "";
        ini_str(t, "lang", lstr, sizeof(lstr), "");
        if (!strcmp(lstr, "ru") || !strcmp(lstr, "RU")) a->lang = 0;   /* the launcher is English only (owner, 2026-11-19) */
        else if (!strcmp(lstr, "en") || !strcmp(lstr, "EN")) a->lang = 0;
    }
    free(l);
    {
        unsigned char *ul = read_all(CFGDIR "/update.ini", &n);
        if (ul) {
            const char *us = (const char *)ul;
            char uhost[64] = "", upath[64] = "";
            ini_str(us, "host", uhost, sizeof(uhost), "");
            if (uhost[0]) snprintf(a->update_host, sizeof(a->update_host), "%s", uhost);
            int up = ini_int(us, "port", 0);
            if (up > 0 && up <= 65535) a->update_port = up;
            ini_str(us, "path", upath, sizeof(upath), "");
            if (upath[0] == '/') snprintf(a->update_path, sizeof(a->update_path), "%s", upath);
            a->update_never_check = ini_int(us, "never_check", a->update_never_check) != 0 ? 1 : 0;
            free(ul);
        }
    }
    unsigned char *tl = read_all(CFGDIR "/telemetry.ini", &n);
    if (!tl) tl = read_all("/data/vcfg_telemetry.ini", &n);
    if (tl) {
        const char *ts = (const char *)tl;
        char thost[64] = "";
        ini_str(ts, "host", thost, sizeof(thost), "");
        if (!thost[0]) ini_str(ts, "telemetry_host", thost, sizeof(thost), "");
        if (thost[0]) snprintf(a->telemetry_host, sizeof(a->telemetry_host), "%s", thost);
        int tp = ini_int(ts, "port", ini_int(ts, "telemetry_port", 0));
        if (tp > 0) a->telemetry_port = tp;
        a->net_telemetry = ini_int(ts, "auto_send", a->net_telemetry);
        free(tl);
    }
    unsigned char *e = read_all(ENGFILE, &n);
    for (int i = 0; i < a->ngames; i++) {
        int v = e ? ini_int((const char *)e, a->games[i].id, SEL_AUTO) : SEL_AUTO;
        a->games[i].eng_sel = (v >= 0 && v < SEL_COUNT) ? v : SEL_AUTO;
    }
    free(e);
    unsigned char *bf = read_all(BUFFILE, &n);
    for (int i = 0; i < a->ngames; i++) {
        int v = bf ? ini_int((const char *)bf, a->games[i].id, BUF_AUTO) : BUF_AUTO;
        a->games[i].buf_sel = (v >= 0 && v < BUF_COUNT) ? v : BUF_AUTO;
    }
    free(bf);
    unsigned char *fp = read_all(FGPFILE, &n);
    for (int i = 0; i < a->ngames; i++) {
        int v = fp ? ini_int((const char *)fp, a->games[i].id, FGS_GLOBAL) : FGS_GLOBAL;
        a->games[i].fgp_sel = (v >= 0 && v < FGS_COUNT) ? v : FGS_GLOBAL;
    }
    free(fp);
    for (int i = 0; i < a->ngames; i++) {
        Game *g = &a->games[i]; g->menu_off = 0; g->s = a->defaults; if (testing_blocks(g->testing)) g->s.fg = 0; if (!g->s.fg) g->s.target_hz = 60;
        memset(&g->dev, 0, sizeof(g->dev));
        g->opt = GAMEOPT_DEFAULT;
        if (g->eng_sel != SEL_AUTO || g->buf_sel != BUF_AUTO) g->dev.manual_mode = 1;
        int shave2_failed = 0;
        snprintf(path, sizeof(path), CFGDIR "/adapt-%s.ini", g->id);
        unsigned char *ab = read_all(path, &n);
        if (ab) {
            const char *as = (const char *)ab;
            int sm_a = ini_int(as, "shave_mode", g->dev.shave_mode);
            int rm_a = ini_int(as, "reg_mode", g->dev.reg_mode);
            int av_a = ini_int(as, "adapt_ver", 0);
            int s2f  = ini_int(as, "shave2_failed", 0);
            if (s2f > 0 || (sm_a == 2 && av_a < 234)) shave2_failed = 1;
            if (sm_a == 2 && shave2_failed) {
                sm_a = 0;
                rm_a = 0;
            }
            g->dev.shave_mode = sm_a;
            g->dev.reg_mode   = rm_a;
            g->dev.pace_order = ini_int(as, "pace_order", g->dev.pace_order);
            free(ab);
        }
        if (uses_vcfg_ini(g)) {
            unsigned char *b = read_all(CFGDIR "/vcfg.ini", &n);
            if (b) {
                const char *s = (const char *)b;
                g->s = (Settings){ ini_int(s, "enabled", 1), ini_int(s, "preset", 0), ini_int(s, "sharp", 40), ini_int(s, "enhance", 1), ini_int(s, "overlay", 0), 0, 0,
                                   fg_ver_sanitize(ini_int(s, "fg_ver", a->defaults.fg_ver)), hz_sanitize(ini_int(s, "target_hz", a->defaults.target_hz)), mult_sanitize(ini_int(s, "fg_mult", a->defaults.fg_mult)) };
                free(b);
            }
        } else {
            snprintf(path, sizeof(path), CFGDIR "/config-%s.ini", g->id);
            unsigned char *b = read_all(path, &n);
            if (b) {
                const char *s = (const char *)b;
                g->s = (Settings){ ini_int(s, "framegen", a->defaults.fg), ini_int(s, "preset", 0), ini_int(s, "sharpness", 40), ini_int(s, "enhance", 1), ini_int(s, "overlay", 0),
                                   ini_int(s, "below30", 0) != 0, ini_int(s, "shallow_queue", 0) != 0,
                                   fg_ver_sanitize(ini_int(s, "fg_ver", a->defaults.fg_ver)), hz_sanitize(ini_int(s, "target_hz", a->defaults.target_hz)), mult_sanitize(ini_int(s, "fg_mult", a->defaults.fg_mult)) };   // absent = plugin default
                g->menu_off = !ini_int(s, "framegen", 1) ? strstr(s, MENU_SAVED) ? 1 : ini_int(s, "menu_off", 0) : 0;
                int mm = ini_int(s, "manual_mode", 0);
                int pm = ini_int(s, "post_mid", 0);
                if (pm == 3) g->dev.post_mid = 3;
                g->opt = opt_from_ini(s);
                g->dev.fps_lock   = lock_to_dev(lock_from_ini(s));   // also in AUTO: the game's menu sets it, a later dev row must not reset it
                if (mm > 0) g->dev.manual_mode = 1;
                if (g->dev.manual_mode) {
                    int sm = ini_int(s, "shave_mode", 0);
                    if (shave2_failed && sm == 2) sm = 0;
                    if (sm > g->dev.shave_mode) g->dev.shave_mode = sm;
                    int rm = ini_int(s, "reg_mode", 0);   if (rm > g->dev.reg_mode)   g->dev.reg_mode   = rm;
                    int po = ini_int(s, "pace_order", 0); if (po > 0) g->dev.pace_order = po;
                    if (pm > 0) g->dev.post_mid = pm;
                    g->dev.tile_mode  = tile_to_dev(ini_int(s, "tile_idx", -1));
                }
                free(b);
            }
        }
        if (fg_locked(g->testing)) g->s.fg = 1;   // a saved framegen=0 must not keep the diagnostic plugin unmapped
        refresh_dev_status(g);
    }
    a->turned_off = file_exists(CFGDIR "/vcfg_off");
    if (a->turned_off) snprintf(a->status, sizeof(a->status), "VCFG IS TURNED OFF - PRESS CROSS ON 04 PLUGIN TO ENABLE");
}
// SLIM (owner, 2026-11-18; second review, B): the five options the app no longer offers are written as off, whatever
// an old vcfg_launcher.ini / config file brought in - CROSS on Defaults, the advisor's R2 and a plain overlay change
// all save the whole profile, and the bundled new-engine plugin reads preset / sharp / enhance from that file itself.
// post: "With FG off" is on SHARPEN, which keeps Sharpness and Anti-aliasing where frame generation is off (main.c cfg_slim).
static void settings_slim(Settings *s, int post)
{
    s->preset = 0; s->b30 = 0; s->shq = 0;
    if (!post || s->fg) { s->sharp = 0; s->enhance = 0; }
    s->fg_ver = fg_ver_sanitize(s->fg_ver);
    s->target_hz = hz_sanitize(s->target_hz);
    s->fg_mult = mult_sanitize(s->fg_mult);
}
// The PS4 Pro strikes of a game (canvas pro_try-, classic pro_cls-). Returns the number of files removed.
static int pro_strikes_clear(const char *id)
{
    char sp[128]; int n = 0;
    pro_try_strike_name(sp, sizeof(sp), CFGDIR, id);
    if (file_exists(sp) && remove(sp) == 0) n++;
    snprintf(sp, sizeof(sp), CFGDIR "/pro_cls-%s.strike", id);
    if (file_exists(sp) && remove(sp) == 0) n++;
    return n;
}
static void save_settings(App *a)
{
    char buf[2048], path[96];
    settings_slim(&a->defaults, a->post_only);
    for (int i = 0; i < a->ngames; i++) settings_slim(&a->games[i].s, a->post_only);
    if (file_exists(CFGDIR "/vcfg_off")) {
        a->turned_off = 1;
        snprintf(a->status, sizeof(a->status), "VCFG IS TURNED OFF - PRESS CROSS ON 04 PLUGIN TO ENABLE");
        vlog("settings not saved: vcfg_off=1\n");
        return;
    }
    sceKernelMkdir(CFGDIR, 0777);
    g_write_failed = 0;
    const unsigned combo = menu_combo_sanitize(a->menu_combo);   // validated mask, written to every file the plugins read
    snprintf(buf, sizeof(buf),
             "fg=%d\npreset=%d\nsharp=%d\nenhance=%d\noverlay=%d\nbelow30=%d\nshallow_queue=%d\n"
             "fg_ver=%d\ntarget_hz=%d\nfg_mult=%d\n"
             "overlay_pos=%d\noverlay_opacity=%d\noverlay_only=%d\npost_only=%d\nmenu_combo=%u\n"
             "dark_theme=%d\nauto_send=%d\ntelemetry_host=%s\ntelemetry_port=%d\n"
             "update_never_check=%d\nupdate_host=%s\nupdate_port=%d\nupdate_path=%s\n",
             a->defaults.fg, a->defaults.preset, a->defaults.sharp, a->defaults.enhance, a->defaults.overlay,
             a->defaults.b30, a->defaults.shq, a->defaults.fg_ver, a->defaults.target_hz, a->defaults.fg_mult,
             a->overlay_pos, a->overlay_opacity, a->overlay_only ? 1 : 0, a->post_only ? 1 : 0, combo, a->dark_theme,
             a->net_telemetry, a->telemetry_host, a->telemetry_port > 0 ? a->telemetry_port : 8765,
             a->update_never_check ? 1 : 0,
             a->update_host[0] ? a->update_host : "62.60.230.108",
             (a->update_port > 0 && a->update_port <= 65535) ? a->update_port : 80,
             a->update_path[0] == '/' ? a->update_path : "/vcfg/beta");
    pro_try_append(buf, sizeof(buf), a->pro_try);
    fg_path_append(buf, sizeof(buf), a->fg_path);
    write_all(CFGDIR "/vcfg_launcher.ini", buf, strlen(buf));
    for (int i = 0; i < a->ngames; i++) {
        if (!a->games[i].dev.manual_mode) {
            a->games[i].eng_sel = SEL_AUTO;
            a->games[i].buf_sel = BUF_AUTO;
        }
    }
    {
        static char eb[MAPMAX * 16]; size_t en = 0;
        for (int i = 0; i < a->ngames; i++)
            if (a->games[i].eng_sel != SEL_AUTO && en + 16 < sizeof(eb))
                en += (size_t)snprintf(eb + en, sizeof(eb) - en, "%s=%d\n", a->games[i].id, a->games[i].eng_sel);
        if (en) write_all(ENGFILE, eb, en); else remove(ENGFILE);
    }
    {
        static char bb[MAPMAX * 16]; size_t bn = 0;
        for (int i = 0; i < a->ngames; i++)
            if (a->games[i].buf_sel != BUF_AUTO && bn + 16 < sizeof(bb))
                bn += (size_t)snprintf(bb + bn, sizeof(bb) - bn, "%s=%d\n", a->games[i].id, a->games[i].buf_sel);
        if (bn) write_all(BUFFILE, bb, bn); else remove(BUFFILE);
    }
    {
        static char fb[MAPMAX * 16]; size_t fn = 0;
        for (int i = 0; i < a->ngames; i++)
            if (a->games[i].fgp_sel != FGS_GLOBAL && fn + 16 < sizeof(fb))
                fn += (size_t)snprintf(fb + fn, sizeof(fb) - fn, "%s=%d\n", a->games[i].id, a->games[i].fgp_sel);
        if (fn) write_all(FGPFILE, fb, fn); else remove(FGPFILE);
    }
    for (int i = 0; i < a->ngames; i++) {
        Game *g = &a->games[i]; Settings *s = &g->s; DevCfg *d = &g->dev;
        if (!g->installed) continue;
        if (uses_vcfg_ini(g)) {
            snprintf(buf, sizeof(buf), "enabled=%d\npreset=%d\nsharp=%d\nenhance=%d\noverlay=%d\nopacity=%d\nmenu_combo=%u\nfg_ver=%d\ntarget_hz=%d\nfg_mult=%d\n",
                     s->fg, s->preset, s->sharp, s->enhance, s->overlay, a->overlay_opacity, combo, s->fg_ver, s->target_hz, s->fg_mult);
            write_all(CFGDIR "/vcfg.ini", buf, strlen(buf));
        }
        if (!uses_vcfg_ini(g) || ov_only(a, g) || post_only(a, g) || hz_only(g)) {   // overlay/hz-only also writes config-<TITLE>.ini for the classic engine
            int bmode = game_buf(g);
            int pcopy = d->manual_mode ? ((g->buf_sel == BUF_2BUF) ? 1 : (g->buf_sel == BUF_STD) ? 2 : 0) : 0;
            int sm = d->manual_mode ? d->shave_mode : 0;
            int rm = d->manual_mode ? d->reg_mode   : 0;
            int po = d->manual_mode ? d->pace_order : 0;
            int pm = (d->manual_mode || d->post_mid == 3) ? d->post_mid : 0;
            int ti = d->manual_mode ? k_dev_tiles[d->tile_mode >= 0 && d->tile_mode < 7 ? d->tile_mode : 0] : -1;
            snprintf(path, sizeof(path), CFGDIR "/config-%s.ini", g->id);
            // FORCEFG and the experimental keys (force_fg, post_budget, late_tail, fade_hi) have no app row: the old
            // file text is kept until the new text is built, and keep_keys_append carries each key that is on.
            size_t cn = 0;
            unsigned char *cb = read_all(path, &cn);
            int lk = d->manual_mode || (g->opt.changed & OPTB_LOCK) ? k_dev_locks[d->fps_lock >= 0 && d->fps_lock < DEV_LOCKS ? d->fps_lock : 0]
                                    : lock_from_ini(cb ? (const char *)cb : "");   // set in the game's menu: kept
            if (cb && !d->manual_mode && pm == 0 && ini_int((const char *)cb, "post_mid", 0) == 3) {
                pm = 3;
                d->post_mid = 3;
            }
            int op = a->overlay_opacity;
            if (cb && !a->opacity_dirty) {
                int old_op = ini_int((const char *)cb, "menu_opacity", -1);
                if (old_op >= 20 && old_op <= 100) op = old_op;
            }
            snprintf(buf, sizeof(buf),
                     "framegen=%d\npreset=%d\nsharpness=%d\nenhance=%d\noverlay=%d\nmenu_opacity=%d\nmenu_combo=%u\n"
                     "manual_mode=%d\ntwo_buffer=%d\npresent_copy=%d\nshave_mode=%d\nreg_mode=%d\npace_order=%d\npost_mid=%d\nfps_lock=%d\nlock_rule=1\ntile_idx=%d\n"
                     "below30=%d\nshallow_queue=%d\nfg_ver=%d\ntarget_hz=%d\nfg_mult=%d\n",
                     s->fg, s->preset, s->sharp, s->enhance, s->overlay, op, combo,
                     d->manual_mode, bmode == BUF_2BUF, pcopy, sm, rm, po, pm, lk, ti, s->b30, s->shq,
                     s->fg_ver, s->target_hz, s->fg_mult);
            pro_try_append(buf, sizeof(buf), a->pro_try);   // PROTRY: the plugin reads pro_try from this file
            const int fgp = game_fg_path(a, g);
            fg_path_append(buf, sizeof(buf), fgp);   // ENGSEL: and fg_path
            if (cb && fg_path_from_ini((const char *)cb) != fgp) pro_strikes_clear(g->id);   // a new choice starts fresh, as R2 on 06 BETA
            drop_opt_keys((char *)cb, g->opt.changed);   // the rows moved in the app: the new value only
            opt_append(buf, sizeof(buf), &g->opt);
            keep_keys_append(buf, sizeof(buf), (const char *)cb);
            keep_osd_keys_append(buf, sizeof(buf), (const char *)cb);
            keep_rest_append(buf, sizeof(buf), (const char *)cb);
            const int turned_on = s->fg && cb && !ini_int((const char *)cb, "framegen", 1);
            free(cb);
            if (ov_only(a, g)) { size_t bl = strlen(buf); snprintf(buf + bl, sizeof(buf) - bl, "overlay_only=1\n"); }
            if (post_only(a, g)) { size_t bl = strlen(buf); snprintf(buf + bl, sizeof(buf) - bl, "post_only=1\n"); }
            if (!s->fg && g->menu_off) { size_t bl = strlen(buf); snprintf(buf + bl, sizeof(buf) - bl, "menu_off=%d\n", g->menu_off); }   // for the app's next start; the plugin does not read it
            write_all(path, buf, strlen(buf));
            snprintf(path, sizeof(path), CFGDIR "/tile_%s", g->id);
            if (ti >= 0) { char tb[16]; snprintf(tb, sizeof(tb), "%d\n", ti); write_all(path, tb, strlen(tb)); }
            else remove(path);
            // Safe mode is forgotten only for the game the player has just switched on (R3, R2 and 05 DEV AUTO remove it
            // themselves): a save writes every game, and an unrelated one must not undo another game's safe mode.
            if (turned_on) {
                snprintf(path, sizeof(path), CFGDIR "/safe-%s.state", g->id); remove(path);
                snprintf(path, sizeof(path), CFGDIR "/safe-%s.boot", g->id); remove(path);
                refresh_dev_status(g);
            }
        }
    }
    if (g_write_failed) {
        snprintf(a->status, sizeof(a->status), "NOT SAVED: CANNOT WRITE THE FILES (IS THE DRIVE FULL?)");
        vlog("settings NOT saved: write failed\n");
        return;
    }
    a->opacity_dirty = 0;
    for (int i = 0; i < a->ngames; i++) if (a->games[i].installed) a->games[i].opt.changed = 0u;
    vlog("settings saved\n");
}
static void addlog(App *a, const char *msg);
static void remap_if_changed(App *a);
static void reset_pipeline_keys(const char *id)
{
    char path[96]; size_t n = 0;
    snprintf(path, sizeof(path), CFGDIR "/config-%s.ini", id);
    unsigned char *b = read_all(path, &n);
    if (!b) return;
    size_t m = drop_pipeline_keys((char *)b);
    write_all(path, b, m);
    free(b);
}
static void do_reset_dev(App *a)
{
    if (!a->ngames) return;
    if (file_exists(CFGDIR "/vcfg_off")) {
        a->turned_off = 1;
        snprintf(a->status, sizeof(a->status), "VCFG IS TURNED OFF - PRESS CROSS ON 04 PLUGIN TO ENABLE");
        addlog(a, a->status);
        return;
    }
    Game *g = &a->games[a->sel];
    char path[96];
    g->eng_sel = SEL_AUTO;
    g->buf_sel = BUF_AUTO;
    g->s.b30   = 0;
    g->s.shq   = 0;
    const int lk = g->dev.fps_lock;   // stays in the file: the row shows it
    memset(&g->dev, 0, sizeof(g->dev));
    g->dev.fps_lock = lk;
    reset_pipeline_keys(g->id);
    snprintf(path, sizeof(path), CFGDIR "/safe-%s.state", g->id); remove(path);
    snprintf(path, sizeof(path), CFGDIR "/safe-%s.boot", g->id);  remove(path);
    snprintf(path, sizeof(path), CFGDIR "/adapt-%s.ini", g->id);  remove(path);
    snprintf(path, sizeof(path), CFGDIR "/crash-%s.txt", g->id);  remove(path);
    snprintf(path, sizeof(path), CFGDIR "/regdefer-%s", g->id);   remove(path);
    snprintf(path, sizeof(path), CFGDIR "/tile_%s", g->id);       remove(path);
    save_settings(a);
    remap_if_changed(a);
    refresh_dev_status(g);
    snprintf(a->status, sizeof(a->status), "AUTO (ALGORITHM) RESTORED FOR %s", g->id);
    addlog(a, a->status);
}
// R3: forget the plugin's failure notes of the selected game so it tries again. Settings (config-, tile_) stay. So does what the plugin has
// found and what works (Render scale, Unlock FPS, the healed start), unless the last start crashed or ended too early: then it may be the reason.
static void do_retry_game(App *a)
{
    if (!a->ngames) return;
    if (file_exists(CFGDIR "/vcfg_off")) {
        a->turned_off = 1;
        snprintf(a->status, sizeof(a->status), "VCFG IS TURNED OFF - PRESS CROSS ON 04 PLUGIN TO ENABLE");
        addlog(a, a->status);
        return;
    }
    static const char *const k_gone[] = {
        "safe-%s.state", "safe-%s.boot", "regdefer-%s", "state-%s.ini", "classic-%s.auto",
        "late60-%s.strike", "camvec-%s.strike", "pro_try-%s.strike", "pro_cls-%s.strike", "netpool-%s.nopool",
        "netpool_scan-%s.refused", "scanout-%s.miss", "scanout-%s.lost", "canvres-%s.lost", "ownpool-%s.low", "early-%s.strike" };
    Game *g = &a->games[a->sel];
    char path[128], fmt[64], prev[128];
    const int died = g->dev.has_crash || g->dev.safe_state >= 2;
    int left = 0;
    for (size_t i = 0; i < sizeof(k_gone) / sizeof(k_gone[0]); i++) {
        snprintf(fmt, sizeof(fmt), CFGDIR "/%s", k_gone[i]);
        snprintf(path, sizeof(path), fmt, g->id);
        if (file_exists(path) && remove(path) != 0) left++;
    }
    for (int i = 0; i < NOTE_N; i++)
        if ((note_gave_up(i, g->id, path, sizeof(path)) || died) && file_exists(path) && remove(path) != 0) left++;
    snprintf(path, sizeof(path), CFGDIR "/crash-%s.txt", g->id);
    snprintf(prev, sizeof(prev), CFGDIR "/crash-%s.prev.txt", g->id);
    if (file_exists(path)) { remove(prev); if (rename(path, prev) != 0) left++; }
    refresh_dev_status(g);
    if (left) snprintf(a->status, sizeof(a->status), "RETRY: %d FAILURE NOTES OF %s COULD NOT BE CLEARED", left, g->id);
    else snprintf(a->status, sizeof(a->status), "RETRY: OLD FAILURE NOTES CLEARED FOR %s - LAUNCH WITH SQUARE", g->id);
    addlog(a, a->status);
}
static void do_apply_advice(App *a)
{
    if (!a->ngames) return;
    if (file_exists(CFGDIR "/vcfg_off")) {
        a->turned_off = 1;
        snprintf(a->status, sizeof(a->status), "VCFG IS TURNED OFF - PRESS CROSS ON 04 PLUGIN TO ENABLE");
        addlog(a, a->status);
        return;
    }
    Game *g = &a->games[a->sel];
    DevCfg *d = &g->dev;
    char path[96];
    refresh_dev_status(g);
    if (d->diag_kind == DIAG_GPU_HEADROOM) {   // the fix is a game setting; engine, buffers, pacing and adapt-*.ini stay
        snprintf(a->status, sizeof(a->status), "NO GPU HEADROOM ON %s: LOWER SHARPNESS / AA (NOTHING CHANGED)", g->id);
        addlog(a, a->status);
        return;
    }
    if (d->rec_applied && g->s.fg && !d->has_adapt && !g->s.b30 && !g->s.shq) {
        snprintf(a->status, sizeof(a->status), "ADVISOR PROFILE ALREADY ACTIVE FOR %s (NO CHANGES)", g->id);
        addlog(a, a->status);
        return;
    }
    int focus_row = d->rec_row > 0 ? d->rec_row : 0;
    d->manual_mode = d->rec_manual;
    g->eng_sel     = d->rec_eng_sel;
    g->buf_sel     = d->rec_buf_sel;
    d->shave_mode  = d->rec_shave_mode;
    d->reg_mode    = d->rec_reg_mode;
    d->pace_order  = d->rec_pace_order;
    d->post_mid    = d->rec_post_mid;
    if (d->rec_manual) d->fps_lock = d->rec_fps_lock;
    d->tile_mode   = d->rec_tile_mode;
    g->s.fg  = 1;
    g->s.b30 = 0;
    g->s.shq = 0;
    if (!d->manual_mode && d->post_mid == 0) reset_pipeline_keys(g->id);
    if (focus_row >= 1 && focus_row <= 7) a->row = focus_row;
    snprintf(path, sizeof(path), CFGDIR "/safe-%s.state", g->id); remove(path);
    snprintf(path, sizeof(path), CFGDIR "/safe-%s.boot", g->id);  remove(path);
    snprintf(path, sizeof(path), CFGDIR "/adapt-%s.ini", g->id);  remove(path);
    if (!d->manual_mode) {
        snprintf(path, sizeof(path), CFGDIR "/tile_%s", g->id);   remove(path);
    }
    save_settings(a);
    remap_if_changed(a);
    refresh_dev_status(g);
    snprintf(a->status, sizeof(a->status),
             d->manual_mode ? "ADVISOR PROFILE APPLIED & SAVED FOR %s!" : "ADVISOR AUTO PROFILE APPLIED FOR %s!",
             g->id);
    addlog(a, a->status);
}

// ---- plugins.ini: point each installed/verified CUSAxxxxx at its own section; never use [default]; keep foreign lines ----
// GoldHEN loads [default] into EVERY launched process AND in addition to [CUSAxxxxx] (causing double PRX loads / non-game crashes).
// Instead, VCFG maps every installed CUSAxxxxx title explicitly and strips any stale VCFG entry from [default].
// Only titles that are on this console: GoldHEN reads the whole file at the start of every app, into the heap of that app and without a
// check of what malloc returns (plugin_loader/source/config.c), and the full table is about 190 sections on a console with a few games.
static int is_cusa_id(const char *s)
{
    if (!s || strlen(s) != 9 || strncmp(s, "CUSA", 4) != 0) return 0;
    for (int i = 4; i < 9; i++) if (s[i] < '0' || s[i] > '9') return 0;
    return 1;
}
typedef struct { char id[12]; const char *prx; const char *why; int guess; } Map;   // why: the reason prx is NULL, for the log; guess: see build_map
static Map g_map[MAPMAX]; static int g_nmap;
// CUSA folder names the startup scan saw under any user/app or appmeta listing, installed or not. A section of ours
// for a title outside g_map is dropped only when the title was seen in no listing and the internal listings that
// would show it worked (seen_listing); otherwise it is kept, so a title missed on one start keeps its mapping.
// Known limitation: a startup snapshot, so a title installed while the app runs counts as uninstalled until restart.
static char g_seen[MAPMAX][12]; static int g_nseen, g_seen_ok, g_seen_full;
// which: 0 = internal /user/app, 1 = /user/appmeta, 2 = /user/appmeta/external. Extended-storage titles are registered
// in /user/appmeta/external on the internal disk, so an unmounted drive does not make its titles look uninstalled;
// /user/appmeta/external missing (ENOENT) means no such title was ever registered. Any other failure trusts nothing.
static void seen_listing(int which, int listed, int err)
{
    if (listed || (which == 2 && err == ENOENT)) g_seen_ok |= 1 << which;
}
static void seen_add(const char *id)
{
    for (int i = 0; i < g_nseen; i++) if (!strcmp(g_seen[i], id)) return;
    if (g_nseen < MAPMAX) snprintf(g_seen[g_nseen++], sizeof(g_seen[0]), "%s", id); else g_seen_full = 1;
}
static int seen_here(const char *id)
{
    for (int i = 0; i < g_nseen; i++) if (!strcmp(g_seen[i], id)) return 1;
    return 0;
}
static int seen_gone(const char *id)   // confirmed: this title is not on the console
{
    return g_seen_ok == 7 && !g_seen_full && !seen_here(id);
}
// guess: a table title that nothing shows on this console, in the map only because a listing failed (the jailbreak did not work this time). Its section
// stays when it has one; ini_update writes a new one only into a file without any line of ours, where the table is all there is to go by.
static void build_map(const App *a)
{
    g_nmap = 0;
    for (int t = 0; t < NSUP && g_nmap < MAPMAX; t++) {
        int dup = 0;
        for (int k = 0; k < g_nmap; k++) if (!strcmp(g_map[k].id, k_sup[t].id)) { dup = 1; break; }
        if (dup) continue;
        const Game *g = find_game(a, k_sup[t].id);   // the player's engine choice, if the game is listed
        if (!g && seen_gone(k_sup[t].id)) continue;   // no section for a game that is not here
        Map *m = &g_map[g_nmap++]; snprintf(m->id, sizeof(m->id), "%s", k_sup[t].id); m->guess = !g && !seen_here(m->id);
        m->prx = testing_blocks(k_sup[t].testing) ? NULL : (ov_only(a, g) || post_only(a, g) || hz_only(g)) ? ov_prx(g) : (g && !g->s.fg) ? NULL : g ? prx_of(game_engine(g)) : k_sup[t].prx;
        m->why = testing_blocks(k_sup[t].testing) ? "testing" : "fg off";
    }
    for (unsigned ai = 0; ai < sizeof(k_vcfg_title_aliases) / sizeof(k_vcfg_title_aliases[0]) && g_nmap < MAPMAX; ai++) {
        const char *id = k_vcfg_title_aliases[ai].id;
        if (!is_cusa_id(id)) continue;
        const Supported *sup = sup_for_title(id);
        if (!sup) continue;
        int dup = 0;
        for (int k = 0; k < g_nmap; k++) if (!strcmp(g_map[k].id, id)) { dup = 1; break; }
        if (dup) continue;
        const Game *g = find_game(a, id);
        if (!g && seen_gone(id)) continue;
        Map *m = &g_map[g_nmap++]; snprintf(m->id, sizeof(m->id), "%s", id); m->guess = !g && !seen_here(id);
        if (!g) g = find_game(a, sup->id);
        m->prx = testing_blocks(sup->testing) ? NULL : (ov_only(a, g) || post_only(a, g) || hz_only(g)) ? ov_prx(g) : (g && !g->s.fg) ? NULL : g ? prx_of(game_engine(g)) : sup->prx;
        m->why = testing_blocks(sup->testing) ? "testing" : "fg off";
    }
    for (int i = 0; i < a->ngames && g_nmap < MAPMAX; i++) {
        const Game *g = &a->games[i];
        if (!is_cusa_id(g->id)) continue;
        int dup = 0;
        for (int k = 0; k < g_nmap; k++) if (!strcmp(g_map[k].id, g->id)) { dup = 1; break; }
        if (dup) continue;
        Map *m = &g_map[g_nmap++]; snprintf(m->id, sizeof(m->id), "%s", g->id); m->guess = 0;
        m->prx = (!testing_blocks(g->testing) && g->s.fg) ? prx_of(game_engine(g)) : (ov_only(a, g) || post_only(a, g) || hz_only(g)) ? ov_prx(g) : NULL;
        m->why = testing_blocks(g->testing) ? "testing" : "fg off";
    }
}
// How many titles of the map get a plugin line: 0 on a console without a game VCFG can load into
static int map_lines(void)
{
    int n = 0;
    for (int t = 0; t < g_nmap; t++) n += g_map[t].prx != NULL;
    return n;
}
/* ini state core */
static int ours(const char *l) { return strstr(l, PLUG "vcfg") || strstr(l, PLUG "bb_probe"); }
// 1 when a VCFG line is active (not a ';' / '#' comment) in [default]
static int ini_has_ours_in_default(const char *ini)
{
    if (!ini) return 0;
    int in_def = 0;
    for (const char *p = ini; *p; ) {
        size_t L = strcspn(p, "\r\n");
        char line[256];
        size_t cl = L < sizeof(line) - 1 ? L : sizeof(line) - 1;
        memcpy(line, p, cl); line[cl] = 0;
        const char *s = line; while (*s == ' ' || *s == '\t') s++;
        if (*s == '[') in_def = !strncmp(s, "[default]", 9);
        else if (in_def && *s && *s != ';' && *s != '#' && ours(s)) return 1;
        p += L; while (*p == '\r' || *p == '\n') p++;
    }
    return 0;
}
// 1 when 'path' is an active entry of a section other than [default]: the whole line, without leading/trailing
// spaces, tabs and CR, equals it. Comment lines (first character ';' or '#', as map_of and ini_has_ours_in_default
// read them) and lines before the first section header do not count.
static int ini_active_entry(const char *ini, const char *path)
{
    if (!ini || !path) return 0;
    size_t pl = strlen(path);
    int in_sec = 0;
    for (const char *p = ini; *p; ) {
        size_t L = strcspn(p, "\r\n");
        const char *s = p, *e = p + L;
        while (s < e && (*s == ' ' || *s == '\t')) s++;
        while (e > s && (e[-1] == ' ' || e[-1] == '\t' || e[-1] == '\r')) e--;
        // a section header is '[name]' with a name and the closing bracket; an unfinished '[' line or '[]' opens
        // nothing (and closes the section it stands in)
        if (s < e && *s == '[') {
            const char *cb = memchr(s, ']', (size_t)(e - s));
            in_sec = cb && cb - s >= 2 && strncmp(s, "[default]", 9) != 0;
        }
        else if (in_sec && (size_t)(e - s) == pl && !memcmp(s, path, pl)) return 1;
        p += L; while (*p == '\r' || *p == '\n') p++;
    }
    return 0;
}
static int ini_any_ours(const char *ini)
{
    return ini_active_entry(ini, PLUG "vcfg16.prx") || ini_active_entry(ini, PLUG "vcfg_classic51.prx") || ini_active_entry(ini, PLUG "vcfg_alt_16.prx");
}
// plugin_state's ini rule: a plugin file of ours in an active line of a game section when there is a game to map (mapped: map_lines),
// nothing of ours in [default]. Which files are there depends on the games of this console, one engine may be missing; a single title
// without its line is put right by remap_if_changed.
static int ini_state_ok(const char *ini, int mapped)
{
    return ini && !ini_has_ours_in_default(ini) && (!mapped || ini_any_ours(ini));
}
/* end ini state core */
static int map_of(const char *hdr)
{
    for (int t = 0; t < g_nmap; t++) {
        char h[24]; snprintf(h, sizeof(h), "[%s]", g_map[t].id);
        size_t hl = strlen(h);
        if (!strncmp(hdr, h, hl)) {
            const char *r = hdr + hl;
            while (*r == ' ' || *r == '\t') r++;
            if (!*r || *r == ';' || *r == '#') return t;
        }
    }
    return -1;
}
typedef struct { char *o; size_t n, cap; int bad; } Out;
static void emit(Out *w, const char *s)
{
    size_t L = strlen(s);
    if (w->bad) return;
    if (w->n + L + 2 >= w->cap) {
        size_t new_cap = w->cap * 2 + L + 65536;
        if (new_cap > (4u << 20)) { w->bad = 1; return; }
        char *nb = realloc(w->o, new_cap);
        if (!nb) { w->bad = 1; return; }
        w->o = nb;
        w->cap = new_cap;
    }
    memcpy(w->o + w->n, s, L); w->n += L;
}
// What the last ini_update changed, one line per section; do_ini writes it to the log once plugins.ini is written.
static char g_ini_ev[MAPMAX * 64]; static size_t g_ini_evn; static int g_ini_ev_cut;   // a first install maps every k_sup title
#define EV_MORE "plugins.ini: ... more events not logged\n"
static void ini_ev(const char *id, const char *what, const char *arg)
{
    if (g_ini_ev_cut) return;
    size_t room = sizeof(g_ini_ev) - sizeof(EV_MORE) - g_ini_evn;   // the marker always fits after the last event
    int k = snprintf(g_ini_ev + g_ini_evn, room, "plugins.ini: %s %s%s%s%s\n", id, what,
                     arg ? " (" : "", arg ? arg : "", arg ? ")" : "");
    if (k > 0 && (size_t)k < room) { g_ini_evn += (size_t)k; return; }
    memcpy(g_ini_ev + g_ini_evn, EV_MORE, sizeof(EV_MORE)); g_ini_evn += sizeof(EV_MORE) - 1; g_ini_ev_cut = 1;
}
static void emit_new(Out *w, int t)
{
    char b[128]; if (!g_map[t].prx) return;
    snprintf(b, sizeof(b), "[%s]\n" PLUG "%s\n", g_map[t].id, g_map[t].prx);
    emit(w, b);
    char m[64]; snprintf(m, sizeof(m), "MAPPED %s", g_map[t].prx); ini_ev(g_map[t].id, m, NULL);
}
// mine: the section's lines of ours as read, each after a '\n' ("\nline\nline\n"), to keep them or see what changed
typedef struct { char hdr[512]; char body[8192]; size_t bn; char mine[1024]; size_t mn; int mine_cut, have, cur, is_def, had_ours, cut; } Section;
static void sec_mine(Section *s, const char *line)
{
    size_t l = strlen(line);
    if (!s->mn) s->mine[s->mn++] = '\n';
    if (s->mn + l + 2 < sizeof(s->mine)) { memcpy(s->mine + s->mn, line, l); s->mn += l; s->mine[s->mn++] = '\n'; }
    else s->mine_cut = 1;   // logged by sec_flush when the section is kept
    s->mine[s->mn] = 0;
}
// The CUSAxxxxx id of a '[CUSAxxxxx]' header line, or 0
static int hdr_id(const char *hdr, char id[12])
{
    while (*hdr == ' ' || *hdr == '\t') hdr++;
    if (*hdr != '[' || strlen(hdr) < 11 || hdr[10] != ']') return 0;
    memcpy(id, hdr + 1, 9); id[9] = 0;
    return is_cusa_id(id);
}
static void sec_add(Section *s, const char *line)
{
    size_t l = strlen(line); if (s->bn + l + 1 < sizeof(s->body)) { memcpy(s->body + s->bn, line, l); s->bn += l; s->body[s->bn++] = '\n'; }
    else s->cut = 1;   // a line that does not fit fails the whole rewrite: another plugin's line is never dropped
}
static int g_ini_had;   // the file ini_update works on had a line of ours for a game
// Writes the buffered section: header + kept foreign lines (+ our line for enabled CUSAxxxxx); drops empty VCFG sections and stale [default].
static void sec_flush(Out *w, Section *s, int install, int *done)
{
    if (s->have) {
        if (s->is_def) {
            int drop_empty = s->had_ours;
            if (!(s->bn == 0 && drop_empty)) { emit(w, s->hdr); emit(w, "\n"); s->body[s->bn] = 0; emit(w, s->body); }
        } else {
            int dup = s->cur >= 0 && done[s->cur];
            char id[12] = "";
            if (s->cur >= 0) snprintf(id, sizeof(id), "%s", g_map[s->cur].id); else hdr_id(s->hdr, id);
            if (s->cur >= 0 && install && g_map[s->cur].prx && !dup && !(g_ini_had && g_map[s->cur].guess && !s->had_ours)) {
                char b[96]; snprintf(b, sizeof(b), PLUG "%s", g_map[s->cur].prx); sec_add(s, b);
                char nl[100]; snprintf(nl, sizeof(nl), "\n%s\n", b);
                if (!s->mn || !strstr(s->mine, nl)) { char m[64]; snprintf(m, sizeof(m), "MAPPED %s", g_map[s->cur].prx); ini_ev(id, m, NULL); }
            } else if (s->cur >= 0 && s->had_ours && !dup) ini_ev(id, "UNMAPPED", install ? g_map[s->cur].why : "vcfg removed");
            else if (s->cur < 0 && s->had_ours) {
                // a title outside g_map (not detected this start): keep our lines unless it is confirmed uninstalled
                if (install && is_cusa_id(id) && !seen_gone(id)) {
                    for (char *q = s->mine + 1, *e; (e = strchr(q, '\n')); q = e + 1) { *e = 0; sec_add(s, q); }
                    if (s->mine_cut) ini_ev(id, "KEPT, plugin lines truncated", NULL);
                }
                else ini_ev(is_cusa_id(id) ? id : s->hdr, "UNMAPPED", install ? "not installed" : "vcfg removed");
            }
            int drop_empty = (s->cur >= 0) ? 1 : s->had_ours;
            if (!(s->bn == 0 && drop_empty)) { emit(w, s->hdr); emit(w, "\n"); s->body[s->bn] = 0; emit(w, s->body); }
            if (s->cur >= 0) done[s->cur] = 1;
        }
    }
    s->have = 0; s->bn = 0; s->mn = 0; s->mine_cut = 0; s->cur = -1; s->is_def = 0; s->had_ours = 0;
}
static char *ini_update(const char *old, int install, size_t *outn)
{
    size_t cap = strlen(old) + (size_t)MAPMAX * 96 + 65536;
    Out w = { malloc(cap), 0, cap, 0 }; if (!w.o) return NULL;
    static Section sec; memset(&sec, 0, sizeof(sec)); sec.cur = -1;
    static int done[MAPMAX]; memset(done, 0, sizeof(done)); char line[512];
    g_ini_had = ini_any_ours(old);
    g_ini_evn = 0; g_ini_ev[0] = 0; g_ini_ev_cut = 0;
    for (const char *p = old; *p; ) {
        size_t L = strcspn(p, "\r\n");
        if (L >= sizeof(line)) {   // a comment may lose its tail, a line that means something may not
            const char *q = p; while (*q == ' ' || *q == '\t') q++;
            if (*q != ';' && *q != '#') w.bad = 1;
            L = sizeof(line) - 1;
        }
        memcpy(line, p, L); line[L] = 0; p += strcspn(p, "\r\n"); while (*p == '\r' || *p == '\n') p++;
        char *s = line; while (*s == ' ' || *s == '\t') s++;
        if (!*s) continue;
        if (*s == '[') {
            sec_flush(&w, &sec, install, done);
            // Titles with no section yet go to the end of the file (below), never in front of [default]: a title may have
            // its own section further down, and a second one of the same name would split its plugins.
            int is_def = !strncmp(s, "[default]", 9);
            snprintf(sec.hdr, sizeof(sec.hdr), "%s", line); sec.have = 1; sec.cur = is_def ? -1 : map_of(s); sec.is_def = is_def;
            continue;
        }
        if (ours(s)) { sec.had_ours = 1; sec_mine(&sec, s); continue; }
        if (!sec.have) { emit(&w, line); emit(&w, "\n"); continue; }
        sec_add(&sec, line);
    }
    sec_flush(&w, &sec, install, done);
    if (install) {
        for (int t = 0; t < g_nmap; t++) if (!done[t] && !(g_ini_had && g_map[t].guess)) emit_new(&w, t);
    }
    if (w.bad || sec.cut) { free(w.o); return NULL; }
    w.o[w.n] = 0; *outn = w.n; return w.o;
}
static void addlog(App *a, const char *msg)
{
    if (a->nlog == 6) { memmove(a->log[0], a->log[1], sizeof(a->log[0]) * 5); a->nlog = 5; }
    snprintf(a->log[a->nlog++], sizeof(a->log[0]), "%s", msg); vlog("%s\n", msg);
}
// Plugins pushed from the PC (E:/ngfg/deploy/push_plugins.py). The push writes CFGDIR/dev_plugins:
//   for_build=<the build number this package wrote to CFGDIR/launcher_build>
//   <file>=<size>:<FNV-1a 64 of the file, 16 hex digits>      one line per plugin file
// It is the owner's choice of a plugin set over THIS package: no clocks of two machines are compared. A package with
// another build number removes the marker and installs its own plugins; Cross on 04 PLUGIN (install) does too.
// The set is kept only while every file on the console matches its line: a damaged or half-pushed set is replaced
// by the package's complete one.
#ifndef VCFG_BUILD_EPOCH
#define VCFG_BUILD_EPOCH 0
#endif
#define DEVFILE CFGDIR "/dev_plugins"
#define BUILDFILE CFGDIR "/launcher_build"
/* dev manifest core */
static unsigned long long dev_fnv64(const unsigned char *d, size_t n)
{
    unsigned long long h = 0xcbf29ce484222325ull;
    for (size_t i = 0; i < n; i++) { h ^= d[i]; h *= 0x100000001b3ull; }
    return h;
}
// the manifest's value for 'key=' at the start of a line, or NULL
static const char *dev_line(const char *m, const char *key)
{
    size_t k = strlen(key);
    for (const char *p = m; p && *p; ) {
        if (!strncmp(p, key, k) && p[k] == '=') return p + k + 1;
        p = strchr(p, '\n');
        if (p) p++;
    }
    return NULL;
}
// 1 when the manifest names this build and the file's size and hash are the ones written for it
static int dev_file_ok(const char *m, const char *name, const unsigned char *d, size_t n)
{
    const char *v = dev_line(m, name);
    if (!v || !d) return 0;
    char *end = NULL;
    unsigned long long size = strtoull(v, &end, 10);
    if (end == v || *end != ':' || size != (unsigned long long)n) return 0;
    const char *hx = end + 1;
    unsigned long long h = strtoull(hx, &end, 16);
    if (end - hx != 16 || (*end != '\n' && *end != '\r' && *end != 0)) return 0;
    return h == dev_fnv64(d, n);
}
static int dev_for_build(const char *m, long long build)
{
    const char *v = dev_line(m, "for_build");
    return v && build > 0 && atoll(v) == build;
}
// The decisions, apart from the file system (third review, 1): 'the file is not there' is said only when that is
// PROVEN (stat says no such file); an error of open / read / memory is 'not known' and never a reason to install.
// A path: 1 it is there, 0 proven absent, -1 not known.
//
// The pushed set. mark: the marker's path state; m: its text, NULL when it could not be read; fst / d / n: every
// plugin file's path state, bytes (NULL when it could not be read) and length.
// 0 no pushed set, 1 every file matches, -1 a file is proven missing or different, -2 not known, 2 the marker is
// for another package (the caller removes it).
static int dev_decide(int mark, const char *m, long long build, int nf, const char *const *names, const int *fst,
                      const unsigned char *const *d, const size_t *n)
{
    if (mark == 0) return 0;
    if (mark < 0 || !m) return -2;
    if (!dev_for_build(m, build)) return 2;
    int bad = 0, unknown = 0;
    for (int i = 0; i < nf; i++) {
        if (fst[i] == 0) bad = 1;
        else if (fst[i] < 0 || !d[i]) unknown = 1;
        else if (!dev_file_ok(m, names[i], d[i], n[i])) bad = 1;
    }
    return bad ? -1 : unknown ? -2 : 1;
}
// One plugin file in plugin_state. dev: dev_decide's answer (2 counts as 0); fst: the file's path state; have: it was
// read; same: it equals the package's file. 0 not installed (install), 1 fine, 2 the package's file is needed,
// 4 cannot tell (nothing is installed on this account).
static int plug_file_decide(int dev, int fst, int have, int same)
{
    if (dev == 1) return have ? 1 : 4;                             // verified a moment ago: a failed re-read proves nothing
    if (dev == -2) return fst == 0 ? 0 : 4;
    if (!have) return 0;                                           // no pushed set: the package's rule, unchanged
    return same ? 1 : 2;
}
/* end dev manifest core */
static int path_state(const char *p)
{
    struct stat sb;
    if (stat(p, &sb) == 0) return 1;
    return errno == ENOENT ? 0 : -1;
}
// 0: no pushed set (or one for another package: the marker is removed, g_dev_other says so); 1: a pushed set,
// every file matches; -1: the marker is for this package and a file is PROVEN missing or different;
// -2: the check itself failed (the marker or a file is there but could not be read, no memory): nothing is known,
//     so nothing may be replaced on this account
static int g_dev_state, g_dev_other;
static int dev_plugins_state(void)
{
    enum { NF = (int)(sizeof(k_files) / sizeof(k_files[0])) };
    g_dev_other = 0;
    int mark = path_state(DEVFILE);
    if (mark == 0) return 0;
    size_t n = 0; unsigned char *m = mark > 0 ? read_all(DEVFILE, &n) : NULL;
    if (m) { unsigned char *z = realloc(m, n + 1); if (z) { m = z; m[n] = 0; } else { free(m); m = NULL; } }
    int fst[NF]; const unsigned char *d[NF]; size_t len[NF];
    for (int i = 0; i < NF; i++) {
        char dst[96];
        snprintf(dst, sizeof(dst), PLUG "%s", k_files[i]);
        len[i] = 0;
        d[i] = m ? read_all(dst, &len[i]) : NULL;
        fst[i] = d[i] ? 1 : path_state(dst);
    }
    int st = dev_decide(mark, (const char *)m, (long long)VCFG_BUILD_EPOCH, NF, k_files, fst, d, len);
    for (int i = 0; i < NF; i++) free((void *)d[i]);
    free(m);
    if (st == 2) { remove(DEVFILE); g_dev_other = 1; st = 0; }
    return st;
}
// 0 nothing installed, 1 in place, 2 the package's files must be installed, 3 a valid pushed set whose plugins.ini
// lines are wrong (the mapping is repaired, the pushed files stay), 4 a pushed set that could not be checked now
// (nothing is installed or replaced at this start)
// g_upd_diag: the last plugin_state's OTA diagnostics line (from the same scan that hashed the live plugins)
static char g_upd_diag[400];
static int upd_active_set_ok(int dev)
{
#if defined(VCFG_ENABLE_SELF_UPDATE) && VCFG_ENABLE_SELF_UPDATE
    VcfgUpdateEnv env = { "/data/GoldHEN/plugins", NULL, 80, "/vcfg/beta",
                          (uint64_t)VCFG_BUILD_EPOCH, NULL,
                          k_update_pk_primary, k_update_pk_next };
    return vcfg_update_active_set_diag(&env, dev == 0, g_upd_diag, sizeof(g_upd_diag));   // dev != 0: no hashing
#else
    (void)dev;
    snprintf(g_upd_diag, sizeof(g_upd_diag), "plugin_state: OTA off in this build");
    return 0;
#endif
}
static int plugin_state(void)   // after build_map
{
    int st = 1, unknown = 0, dev = g_dev_state = dev_plugins_state();
    int upd_ok = upd_active_set_ok(dev);   // 0 unless dev == 0 (a pushed set is not hashed against the records)
    int eff_dev = (dev == 1 || upd_ok) ? 1 : dev;
    for (int i = 0; i < (int)(sizeof(k_files) / sizeof(k_files[0])); i++) {
        char src[96], dst[96]; size_t n1, n2;
        snprintf(src, sizeof(src), "/app0/plugins/%s", k_files[i]); snprintf(dst, sizeof(dst), PLUG "%s", k_files[i]);
        unsigned char *a = read_all(src, &n1), *b = read_all(dst, &n2);
        int one = plug_file_decide(eff_dev, b ? 1 : path_state(dst), b != NULL, a && b && n1 == n2 && !memcmp(a, b, n1));
        if (one == 0) st = 0; else if (one == 4) unknown = 1; else if (st && one == 2) st = 2;
        free(a); free(b);
        if (!st) break;
    }
    size_t n; unsigned char *ini = read_all(INI, &n);
    if (st == 1 && !ini_state_ok((char *)ini, map_lines())) st = dev == 1 ? 3 : 2;
    if (st == 2 && upd_ok && dev == 0 && !ini_state_ok((char *)ini, map_lines())) st = 3;
    free(ini);
    if ((dev == -2 || unknown) && st) st = 4;
    return st;
}
// apply_reason fallback (docs/telemetry/session-v1.md "Apply reasons"): the last plugin change of a launcher start, one
// token ([A-Z0-9_], at most 32) and a newline. The plugins read it at load and send it when they have no reason of
// their own. A start that changes nothing removes it. Logged, so the app log names the reason too (BACKLOG: rollback).
#define REASONFILE CFGDIR "/plugin_reason"
static void plugin_reason_set(const char *tok)
{
    if (!tok) { remove(REASONFILE); vlog("plugin_reason=none\n"); return; }
    char l[40];
    int n = snprintf(l, sizeof(l), "%s\n", tok);
    if (n > 0 && n < (int)sizeof(l)) write_all(REASONFILE, l, (size_t)n);
    vlog("plugin_reason=%s\n", tok);
}
// The start's token from plugin_state's answer (st) and the pushed-set check (dev, other: g_dev_state, g_dev_other).
// 2 without a pushed set: the live plugins were neither the package's nor a verified OTA set, and the package's
// overwrite them (an older PKG over an OTA update looks like this).
static const char *plugin_reason_of(int off, int st, int dev, int other)
{
    if (off) return NULL;
    if (st == 4) return "PLUGIN_UNCHECKED";
    if (st == 3) return "PLUGIN_INI_REPAIR";
    if (st == 0) return "PLUGIN_INSTALL";
    if (st == 2) return dev == -1 ? "DEV_PUSH_BAD" : other ? "DEV_PUSH_OTHER" : "PKG_OVER_LIVE";
    return dev == 1 ? "DEV_PUSH" : NULL;
}
// "Turned off" marker: the app installs and maps the plugin by itself at every start, so a plain Square (remove from plugins.ini) was undone
// by the next start. While this file exists the app neither installs nor maps anything; Cross (install) removes it.
#define OFFFILE CFGDIR "/vcfg_off"
static int is_off(void) { FILE *f = fopen(OFFFILE, "rb"); if (f) { fclose(f); return 1; } return 0; }
static void set_off(int on) { if (on) write_all(OFFFILE, "1\n", 2); else remove(OFFFILE); }
#ifdef VCFG_DM_DIAG
// Switches memprobe on for the TESTING_NO_MEMORY titles and their regional aliases (classic/source/memprobe.h reads
// CFGDIR/memprobe_<TITLE> with the title id the game runs under, so every alias id needs its own file).
static void dm_diag_flag(const char *id)
{
    char p[96]; snprintf(p, sizeof(p), CFGDIR "/memprobe_%s", id);
    write_all(p, "1\n", 2);
}
static void dm_diag_flags(void)
{
    sceKernelMkdir(CFGDIR, 0777);
    for (int i = 0; i < NSUP; i++)
        if (k_sup[i].testing == TESTING_NO_MEMORY) dm_diag_flag(k_sup[i].id);
    for (unsigned ai = 0; ai < sizeof(k_vcfg_title_aliases) / sizeof(k_vcfg_title_aliases[0]); ai++) {
        const char *id = k_vcfg_title_aliases[ai].id;
        const Supported *sup = is_cusa_id(id) ? sup_for_title(id) : NULL;
        if (sup && sup->testing == TESTING_NO_MEMORY) dm_diag_flag(id);
    }
}
#endif
static int do_ini(App *a, int install)
{
    size_t n = 0; unsigned char *ini = read_all(INI, &n);
    // Only a plugins.ini that is PROVEN absent may be written from nothing: one that is there and cannot be read (mode,
    // I/O error, no memory) holds the user's other plugins and has no backup yet.
    if (!ini && path_state(INI) == 0) { ini = (unsigned char *)strdup(""); n = 0; if (!ini) return -1; }
    else if (!ini) { addlog(a, "CANNOT READ PLUGINS.INI - NOTHING CHANGED"); return -1; }
    else { char bk[128]; snprintf(bk, sizeof(bk), INI ".vcfg_backup_%lld", (long long)time(NULL)); if (write_all(bk, ini, n)) { free(ini); addlog(a, "CANNOT BACK UP PLUGINS.INI"); return -1; } }
    build_map(a);
#ifdef VCFG_DM_DIAG
    if (install) dm_diag_flags();
#endif
    size_t un = 0; char *u = ini_update((char *)ini, install, &un); free(ini);
    if (!u) { addlog(a, "PLUGINS.INI TOO LARGE"); return -1; }
    int rc = write_verified(INI, u, un); vlog("plugins.ini rc=%d\n%s\n", rc, u); free(u);
    if (!rc) vlog("%s", g_ini_ev);
    addlog(a, rc ? "CANNOT WRITE PLUGINS.INI" : (install ? "PLUGINS.INI BACKED UP, GAMES MAPPED" : "VCFG REMOVED FROM PLUGINS.INI"));
    return rc;
}
static int clean_dir(const char *dir, const char *const *prefixes, int np, const char *suffix);
static uint64_t exp_sig(const App *a);
static uint64_t g_exp_written;
static void sync_bb_kit(App *a)
{
    sceKernelMkdir(CFGDIR, 0777);
    int copied = 0, kept = 0, failed = 0;
    for (int i = 0; i < (int)(sizeof(k_bb_kit) / sizeof(k_bb_kit[0])); i++) {
        char src[96], dst[96], m[96]; size_t n1 = 0, n2 = 0;
        snprintf(src, sizeof(src), "/app0/bb_probe/%s", k_bb_kit[i]);
        snprintf(dst, sizeof(dst), CFGDIR "/%s", k_bb_kit[i]);
        unsigned char *sb = read_all(src, &n1);
        if (!sb) {
            snprintf(m, sizeof(m), "MISSING IN PACKAGE: bb_probe/%s", k_bb_kit[i]);
            addlog(a, m);
            failed++;
            continue;
        }
        unsigned char *db = read_all(dst, &n2);
        if (db && n1 == n2 && memcmp(sb, db, n1) == 0) {
            free(sb); free(db);
            kept++;
            continue;
        }
        free(db);
        int rc = write_verified(dst, sb, n1);
        free(sb);
        if (rc) {
            snprintf(m, sizeof(m), "CANNOT WRITE bb_probe/%s", k_bb_kit[i]);
            addlog(a, m);
            failed++;
        } else {
            copied++;
        }
    }
    if (copied > 0 || failed > 0) {
        char m[96];
        snprintf(m, sizeof(m), "BB_PROBE KIT: %d WRITTEN, %d UNCHANGED%s", copied, kept, failed ? ", ERRORS!" : "");
        addlog(a, m);
    } else {
        vlog("bb_probe kit: all %d files up to date\n", kept);
    }
}
static void do_install(App *a)
{
    remove(DEVFILE);   // the package's own plugins from here on
    set_off(0);
    a->turned_off = 0;
    a->status[0] = 0;
    sceKernelMkdir("/data/GoldHEN/plugins", 0777); sceKernelMkdir(CFGDIR, 0777);
    // Stage all 3 PKG plugins to <name>.new first so a read/write error never leaves a half-replaced live set.
    enum { NF = (int)(sizeof(k_files) / sizeof(k_files[0])) };
    for (int i = 0; i < NF; i++) {
        char src[96], stg[112], m[96]; size_t n;
        snprintf(src, sizeof(src), "/app0/plugins/%s", k_files[i]);
        snprintf(stg, sizeof(stg), PLUG "%s.new", k_files[i]);
        unsigned char *b = read_all(src, &n);
        if (!b) {
            for (int j = 0; j < i; j++) { char p[112]; snprintf(p, sizeof(p), PLUG "%s.new", k_files[j]); remove(p); }
            snprintf(m, sizeof(m), "MISSING IN PACKAGE: %s", k_files[i]); addlog(a, m);
            snprintf(a->status, sizeof(a->status), "%s", m); return;
        }
        int rc = write_verified(stg, b, n); free(b);
        if (rc) {
            for (int j = 0; j <= i; j++) { char p[112]; snprintf(p, sizeof(p), PLUG "%s.new", k_files[j]); remove(p); }
            snprintf(m, sizeof(m), "CANNOT WRITE %s", k_files[i]); addlog(a, m);
            snprintf(a->status, sizeof(a->status), "%s", m); return;
        }
    }
    for (int i = 0; i < NF; i++) {
        char stg[112], dst[96], m[96];
        snprintf(stg, sizeof(stg), PLUG "%s.new", k_files[i]);
        snprintf(dst, sizeof(dst), PLUG "%s", k_files[i]);
        if (rename(stg, dst) != 0) {
            snprintf(m, sizeof(m), "CANNOT INSTALL %s", k_files[i]); addlog(a, m);
            snprintf(a->status, sizeof(a->status), "%s", m); return;
        }
        struct stat sb; size_t sz = (stat(dst, &sb) == 0 && sb.st_size > 0) ? (size_t)sb.st_size : 0;
        snprintf(m, sizeof(m), "COPIED %s (%zu KB)", k_files[i], sz / 1024); addlog(a, m);
    }
#if defined(VCFG_ENABLE_SELF_UPDATE) && VCFG_ENABLE_SELF_UPDATE
    {
        VcfgUpdateEnv uenv = { "/data/GoldHEN/plugins", NULL, 80, "/vcfg/beta",
                               (uint64_t)VCFG_BUILD_EPOCH, a->version,
                               k_update_pk_primary, k_update_pk_next };
        (void)vcfg_update_on_pkg_reinstall(&uenv, NULL);
        snprintf(a->upd_cur_ver, sizeof(a->upd_cur_ver), "%s", a->version);
        a->upd_prev_ver[0] = 0;
        a->upd_can_rollback = 0;
    }
#endif
    sync_bb_kit(a);
    // Clear stale self-adapt / safe-watchdog / legacy experiment files from previous plugin versions on install/update:
    static const char *const stale_pfx[] = {
        "adapt-", "safe-", "state-", "vcfg_ver_", "tile_",
        "cut_blocks_", "postfix_", "gridmix_", "bench_capture", "a20_",
        "shave14_", "monev_", "iolazy_", "nospin_", "tracelite_", "quietlog_",
        "pace_timer_", "post_mid_only_"
    };
    clean_dir(CFGDIR, stale_pfx, (int)(sizeof(stale_pfx) / sizeof(stale_pfx[0])), NULL);
    remove(ENGFILE);
    remove(BUFFILE);
    for (int i = 0; i < a->ngames; i++) {
        a->games[i].eng_sel = SEL_AUTO;
        a->games[i].buf_sel = BUF_AUTO;
        const int lk = a->games[i].dev.fps_lock;
        memset(&a->games[i].dev, 0, sizeof(a->games[i].dev));
        a->games[i].dev.fps_lock = lk;
    }
    a->debug_log = file_exists(CFGDIR "/debug_log");
    save_settings(a);
    do_ini(a, 1);
    g_exp_written = exp_sig(a);
    a->plugin_state = plugin_state();
}

// Delete every VCFG file (plugins.ini mapping, plugin binaries, and EVERYTHING in /data/bb_probe). The app stays off until Cross.
static int clean_dir(const char *dir, const char *const *prefixes, int np, const char *suffix)
{
    DIR *d = opendir(dir); if (!d) return 0; int n = 0; struct dirent *e;
    while ((e = readdir(d))) {
        if (e->d_name[0] == '.') continue;
        int hit = (np <= 0);
        for (int i = 0; i < np; i++) if (!strncmp(e->d_name, prefixes[i], strlen(prefixes[i]))) hit = 1;
        if (hit && suffix) { size_t l = strlen(e->d_name), q = strlen(suffix); if (l < q || strcmp(e->d_name + l - q, suffix)) hit = 0; }
        if (!hit) continue;
        char p[192]; snprintf(p, sizeof(p), "%s/%s", dir, e->d_name);
        if (remove(p) == 0) {
            n++;
        } else {
            DIR *sub = opendir(p);
            if (sub) {
                closedir(sub);
                n += clean_dir(p, NULL, 0, NULL);
                rmdir(p);
            }
        }
    }
    closedir(d); return n;
}
static void do_clean(App *a)
{
    do_ini(a, 0);
    static const char *const plug[] = { "vcfg", "bb_probe" };
    int np = clean_dir("/data/GoldHEN/plugins", plug, 2, ".prx");
    clean_dir("/data/GoldHEN/plugins", plug, 2, ".vcfg_tmp");
    static const char *const bak[] = { "plugins.ini.vcfg_backup_", "plugins.ini.vcfg_tmp" };
    clean_dir("/data/GoldHEN", bak, 2, NULL);
    int nc = clean_dir(CFGDIR, NULL, 0, NULL);
#if defined(VCFG_ENABLE_SELF_UPDATE) && VCFG_ENABLE_SELF_UPDATE
    {   // the .old backup and the version records go with the plugins: nothing left to "restore" while turned off
        VcfgUpdateEnv uenv = { "/data/GoldHEN/plugins", NULL, 80, "/vcfg/beta",
                               (uint64_t)VCFG_BUILD_EPOCH, a->version,
                               k_update_pk_primary, k_update_pk_next };
        (void)vcfg_update_on_pkg_reinstall(&uenv, NULL);
        a->upd_prev_ver[0] = 0;
        a->upd_can_rollback = 0;
    }
#endif
    set_off(1);
    a->turned_off = 1;
    snprintf(a->status, sizeof(a->status), "VCFG IS TURNED OFF - PRESS CROSS ON 04 PLUGIN TO ENABLE");
    a->debug_log = 0;
    a->defaults = SETTINGS_DEFAULT;
    a->overlay_pos = 4;
    a->overlay_opacity = 80;
    a->menu_combo = MENU_COMBO_DEFAULT;
    a->dark_theme = 1;
    for (int i = 0; i < a->ngames; i++) {
        Game *g = &a->games[i];
        g->eng_sel = SEL_AUTO;
        g->buf_sel = BUF_AUTO;
        g->fgp_sel = FGS_GLOBAL;
        memset(&g->dev, 0, sizeof(g->dev));
        g->opt = GAMEOPT_DEFAULT; g->menu_off = 0;
        g->s = a->defaults;
        if (testing_blocks(g->testing)) g->s.fg = 0;
        if (fg_locked(g->testing)) g->s.fg = 1;
        refresh_dev_status(g);
    }
    char m[96]; snprintf(m, sizeof(m), "WIPED %d PLUGINS + %d FILES & RESET RAM.", np, nc); addlog(a, m);
    a->plugin_state = plugin_state();
}

// Per-title fg switches and engine choices change plugins.ini: rewrite it when a switch changed.
static uint64_t exp_sig(const App *a)
{
    uint64_t h = 1469598103934665603ull;
    for (int i = 0; i < a->ngames; i++) {
        for (const char *c = a->games[i].id; *c; c++) { h ^= (uint64_t)(unsigned char)*c; h *= 1099511628211ull; }
        h ^= (uint64_t)(a->games[i].s.fg != 0) + (uint64_t)i * 31u; h *= 1099511628211ull;
        h ^= (uint64_t)a->games[i].eng_sel * 7u + (uint64_t)i * 131u; h *= 1099511628211ull;   // engine choice changes the mapping
        h ^= (uint64_t)(ov_only(a, &a->games[i]) || post_only(a, &a->games[i]) || hz_only(&a->games[i])) * 13u + (uint64_t)i * 257u; h *= 1099511628211ull;   // overlay/hz-only keeps a FG-off game mapped
    }
    return h;
}
static uint64_t g_exp_written;
static void remap_if_changed(App *a)
{
    if (is_off()) return;   // turned off: plugins.ini stays without VCFG
    size_t n = 0, un = 0;
    unsigned char *ini = read_all(INI, &n);
    build_map(a);
    char *u = ini_update(ini ? (char *)ini : "", 1, &un);
    int differs = (!ini || !u || un != n || memcmp(u, ini, n) != 0);
    free(ini);
    free(u);
    if (!differs && exp_sig(a) == g_exp_written) return;
    if (!do_ini(a, 1)) g_exp_written = exp_sig(a);
}

// ---- debug log switch and bug report ----
#define VCFG_STR2(x) #x
#define VCFG_STR(x) VCFG_STR2(x)
#ifdef VCFG_VER
#define VCFG_VERSION VCFG_STR(VCFG_VER)   // build_pkg.ps1 passes -DVCFG_VER=<version>
#else
#define VCFG_VERSION "dev"
#endif
static void do_debug_toggle(App *a)
{
    a->debug_log = !a->debug_log;
    int rc = a->debug_log ? write_all(CFGDIR "/debug_log", "1\n", 2) : remove(CFGDIR "/debug_log");
    addlog(a, rc ? "CANNOT CHANGE THE DEBUG LOG SWITCH" : a->debug_log ? "DEBUG LOG ON: THE NEXT GAME START WRITES A LOG" : "DEBUG LOG OFF");
    if (rc) a->debug_log = !a->debug_log;
}
typedef struct { char *b; size_t n, cap; } Buf;
static void bput(Buf *r, const char *s, size_t n)
{
    if (!r->b || r->n + n + 1 > r->cap) return;
    memcpy(r->b + r->n, s, n); r->n += n; r->b[r->n] = 0;
}
static void bprintf(Buf *r, const char *fmt, ...)
{
    char t[512]; va_list v; va_start(v, fmt); int n = vsnprintf(t, sizeof(t), fmt, v); va_end(v);
    if (n > 0) bput(r, t, (size_t)n < sizeof(t) ? (size_t)n : sizeof(t) - 1);
}
// Lines a bundle never carries, written by older builds: the user number from sceUserServiceGetInitialUser
// ("pad poll: user N", the launcher's "uid=") and the game's name ("title '...'").
static int bundle_line_private(const char *l, size_t n)
{
    static const char *const k[] = { "pad poll: user ", "uid=", "title '" };
    for (size_t i = 0; i < sizeof(k) / sizeof(k[0]); i++) {
        size_t kl = strlen(k[i]);
        for (size_t j = 0; j + kl <= n; j++)
            if (!memcmp(l + j, k[i], kl)) return 1;
    }
    return 0;
}

static int bundle_digit(char c) { return c >= '0' && c <= '9'; }

// Every dotted quad of 1-3 digit groups (an IPv4 address) has each digit replaced by x.
static void bundle_mask_ipv4(char *l, size_t n)
{
    for (size_t i = 0; i < n; i++) {
        if (!bundle_digit(l[i]) || (i && (bundle_digit(l[i - 1]) || l[i - 1] == '.'))) continue;
        size_t j = i;
        int parts = 0;
        while (parts < 4) {
            size_t d = 0;
            while (j < n && bundle_digit(l[j]) && d < 4) { j++; d++; }
            if (d == 0 || d > 3) break;
            if (++parts < 4) { if (j < n && l[j] == '.') j++; else break; }
        }
        if (parts == 4 && !(j < n && (bundle_digit(l[j]) || l[j] == '.'))) {
            for (size_t k = i; k < j; k++) if (l[k] != '.') l[k] = 'x';
            i = j;
        }
    }
}

// Appends d[off..n) to r line by line, leaving out private lines and masking IPv4 addresses in the rest (d is
// changed). Returns how many lines were left out.
static int bundle_filter_put(Buf *r, unsigned char *d, size_t off, size_t n)
{
    int left_out = 0;
    while (off < n) {
        size_t e = off;
        while (e < n && d[e] != '\n') e++;
        size_t l = e - off + (e < n);
        if (bundle_line_private((const char *)d + off, e - off)) left_out++;
        else { bundle_mask_ipv4((char *)d + off, e - off); bput(r, (const char *)d + off, l); }
        off += l;
    }
    return left_out;
}

// Leaves out private lines and masks IPv4 addresses, as the log bundle does (manual report and crash upload).
static void bfile(Buf *r, const char *title, const char *path, size_t tail)
{
    size_t n = 0; unsigned char *d = read_all(path, &n);
    bprintf(r, "\n==== %s (%s, %zu bytes%s) ====\n", title, path, n, d && n > tail ? ", last part" : "");
    if (!d) { bprintf(r, "(missing)\n"); return; }
    size_t off = n > tail ? n - tail : 0;
    if (off) while (off < n && d[off - 1] != '\n') off++;   // start at a line
    int left_out = bundle_filter_put(r, d, off, n);
    if (left_out) bprintf(r, "(%d private line%s left out)\n", left_out, left_out == 1 ? "" : "s");
    free(d);
}
// One paragraph per trace: how far the game start got, whether FG ran, the first refusal / failure lines, the end.
static const char *find_line(const char *t, const char *key, char *out, size_t on)
{
    const char *h = strstr_trace_key(t, key); if (!h) return NULL;
    const char *b = h; while (b > t && b[-1] != '\n') b--;
    size_t l = strcspn(b, "\n");
    while (l > 0 && (b[l - 1] == ' ' || b[l - 1] == '\r')) l--;
    if (l >= on) l = on - 1;
    memcpy(out, b, l); out[l] = 0; return out;
}
static void summarize(Buf *r, const char *id, const char *which, const char *t)
{
    char v[24] = "?", secs[40] = "?", line[208];
    find_line(t, "version: ", v, sizeof(v)); find_line(t, "seconds since start: ", secs, sizeof(secs));
    int frame = strstr(t, "first SubmitAndFlip") || strstr(t, "first VideoOutSubmitFlip") || strstr(t, "A22_TITLE") || strstr(t, "gnm #1 ");
    int gpu = strstr(t, "gpu_init: ok") || strstr(t, "A20_ALLOC");
    int post = strstr(t, "inject #") != NULL || strstr(t, "vout inject #") != NULL;
    int fg = strstr(t, "mode4 #") || strstr(t, "vout fg #") || strstr(t, "kind=1") ||
             (post && !strstr_trace_key(t, "inert:") && !strstr(t, "INERT:") && !strstr(t, "framegen=0") && strstr(t, "extra buffer(s)"));
    int menu = strstr(t, "menu opened") || strstr(t, "A20_MENU open=1");
    bprintf(r, "%s, %s: %s | %s | first frame %s, GPU memory %s, FG frames %s, OSD/post injects %s, menu used %s\n", id, which, v, secs,
            frame ? "yes" : "NO", gpu ? "yes" : "no", fg ? "yes" : "no", post ? "yes" : "no", menu ? "yes" : "no");
    static const char *keys[] = { "STALL SNAPSHOT", "INERT:", "inert", "FAIL", "fail", "stop", "NATIVE_ONLY", "refus", "no memory", "dcb_unreadable" };
    int shown = 0;
    for (unsigned k = 0; k < sizeof(keys) / sizeof(keys[0]) && shown < 4; k++)
        if (find_line(t, keys[k], line, sizeof(line))) { bprintf(r, "    reason? %s\n", line); shown++; }
    const char *end = strstr(t, "---- end of trace ----");
    if (end && end > t) {   // last log line before the end marker: where the game start stopped if it crashed
        const char *e = end - 1, *b = e; while (b > t && b[-1] != '\n') b--;
        size_t l = (size_t)(e - b); if (l >= sizeof(line)) l = sizeof(line) - 1; memcpy(line, b, l); line[l] = 0;
        bprintf(r, "    last line: %s\n", line);
    }
}
// Every trace-<TITLE>[.prev].txt and boot-<TITLE>[.prev].txt in CFGDIR, sorted by title ID (not only the app's game list).
typedef struct { char id[12]; int prev; } TraceFile;
static int list_traces(TraceFile *out, int cap, int *err)
{
    *err = 0;
    DIR *d = opendir(CFGDIR);
    if (!d) { *err = errno; return 0; }
    int n = 0; struct dirent *e;
    while ((e = readdir(d)) && n < cap) {
        size_t pfx = 0;
        if (!strncmp(e->d_name, "trace-", 6)) pfx = 6;
        else if (!strncmp(e->d_name, "boot-", 5)) pfx = 5;
        else continue;
        size_t l = strlen(e->d_name); int prev = 0; const char *suf = ".txt";
        if (l > 9 && !strcmp(e->d_name + l - 9, ".prev.txt")) { prev = 1; suf = ".prev.txt"; }
        else if (l <= 4 || strcmp(e->d_name + l - 4, ".txt")) continue;
        size_t idl = l - pfx - strlen(suf);
        if (idl < 4 || idl >= sizeof(out[0].id)) continue;
        char id[12];
        memcpy(id, e->d_name + pfx, idl); id[idl] = 0;
        int dup = 0;
        for (int k = 0; k < n; k++) if (!strcmp(out[k].id, id) && out[k].prev == prev) { dup = 1; break; }
        if (dup) continue;
        memcpy(out[n].id, id, sizeof(out[n].id)); out[n].prev = prev; n++;
    }
    closedir(d);
    for (int i = 1; i < n; i++) for (int j = i; j > 0; j--) {
        int c = strcmp(out[j].id, out[j - 1].id);
        if (c > 0 || (c == 0 && out[j].prev >= out[j - 1].prev)) break;
        TraceFile t = out[j]; out[j] = out[j - 1]; out[j - 1] = t;
    }
    return n;
}
// Newest mtime of the trace-/boot-<id>.txt files of the last start of one title (not .prev); -1 when it has none.
static int64_t title_start_mtime(const char *id)
{
    int64_t best = -1;
    for (int f = 0; f < 2; f++) {
        char p[96]; struct stat sb;
        snprintf(p, sizeof(p), CFGDIR "/%s-%s.txt", f ? "boot" : "trace", id);
        if (stat(p, &sb) == 0 && (int64_t)sb.st_mtime > best) best = (int64_t)sb.st_mtime;
    }
    return best;
}
// Title of the newest game start: the trace-/boot-<TITLE>.txt (not .prev) with the latest mtime; "" and -1 when there
// is none. list_traces sorts by title ID, so tf[0] is not the last game. Returns that mtime.
static int64_t newest_trace_title(const TraceFile *tf, int nt, char *out, size_t on)
{
    int64_t best = -1;
    out[0] = 0;
    for (int k = 0; k < nt; k++) {
        if (tf[k].prev) continue;
        int64_t mt = title_start_mtime(tf[k].id);
        if (mt > best) { best = mt; snprintf(out, on, "%s", tf[k].id); }
    }
    return best;
}
// A manual report goes under the selected list row by default. It goes under the title of the newest start (K9) only
// when that start is newer than the selected row's own trace-/boot- file (or the row has none) and its files were
// written in the last REPORT_LAST_RUN_SECS: the user saves a report after the start that went wrong, normally within
// minutes; 6 h covers a long play session (the files are written during the whole start) plus time on the home screen,
// and an older start is a different session, so the row the user picked says more than it. A clock step of up to
// 5 min into the past is tolerated. No row and no recent start: "GLOBAL".
#define REPORT_LAST_RUN_SECS (6 * 3600)
static const char *report_title(const char *sel, int64_t sel_mt, const char *last, int64_t last_mt, int64_t now)
{
    int64_t age = now - last_mt;
    int recent = last[0] && last_mt >= 0 && age >= -300 && age <= REPORT_LAST_RUN_SECS;
    if (recent && (!sel || !sel[0] || last_mt > sel_mt)) return last;
    return sel && sel[0] ? sel : "GLOBAL";
}
// Last non-empty line of a text buffer (used for boot-<TITLE>.txt: the last stage reached before a start stopped).
static int last_line(const char *t, size_t n, char *out, size_t on)
{
    while (n && (t[n - 1] == '\n' || t[n - 1] == '\r')) n--;
    if (!n) return 0;
    size_t b = n; while (b && t[b - 1] != '\n') b--;
    size_t l = n - b; if (l >= on) l = on - 1;
    memcpy(out, t + b, l); out[l] = 0; return 1;
}
static uint32_t fnv1a_buf(const void *data, size_t len)
{
    const uint8_t *p = (const uint8_t *)data;
    uint32_t h = 2166136261u;
    for (size_t i = 0; i < len; i++) h = (h ^ p[i]) * 16777619u;
    return h ? h : 1u;
}

// ---- resilient HTTP uploader ----
typedef void (*net_prog_fn)(void *ud, size_t sent, size_t total);

#ifndef VCFG_NET_SYS_OVERRIDES
static uint64_t net_now_ms(void)
{
    return sceKernelGetProcessTime() / 1000ULL;   // monotonic: the wall clock jumps when the console sets its time
}

static int net_socket_tcp(void)
{
    int s = socket(AF_INET, SOCK_STREAM, 0);
    if (s < 0) return -1;
#ifdef SO_NOSIGPIPE
    { int one = 1; setsockopt(s, SOL_SOCKET, SO_NOSIGPIPE, &one, sizeof(one)); }
#endif
    return s;
}

static void net_close_sock(int s)
{
    if (s >= 0) close(s);
}

static void net_set_nonblock(int s, int nb)
{
    int fl = fcntl(s, F_GETFL, 0);
    if (fl >= 0) fcntl(s, F_SETFL, nb ? (fl | O_NONBLOCK) : (fl & ~O_NONBLOCK));
}

static int net_connect_ipv4(int s, const char *host, int port)
{
    struct sockaddr_in sa;
    memset(&sa, 0, sizeof(sa));
#if defined(__PS4__) || defined(__FreeBSD__) || defined(__APPLE__)
    sa.sin_len = sizeof(sa);
#endif
    sa.sin_family = AF_INET;
    sa.sin_port = htons((uint16_t)port);
    if (inet_pton(AF_INET, host, &sa.sin_addr) != 1) return -2;
    int rc = connect(s, (struct sockaddr *)&sa, sizeof(sa));
    if (rc == 0) return 0;
    if (errno == EINPROGRESS || errno == EINTR) return 1;
    return -4;
}

static int net_wait_io(int s, int for_write, int wait_ms)
{
    if (s < 0 || s >= FD_SETSIZE) return -1;
    if (wait_ms < 0) wait_ms = 0;
    for (;;) {
        fd_set fds;
        FD_ZERO(&fds);
        FD_SET(s, &fds);
        struct timeval tv = { wait_ms / 1000, (wait_ms % 1000) * 1000 };
        int rc = for_write ? select(s + 1, NULL, &fds, NULL, &tv)
                           : select(s + 1, &fds, NULL, NULL, &tv);
        if (rc < 0 && errno == EINTR) continue;
        return rc;
    }
}

static int net_finish_connect(int s)
{
    int so_err = 0;
    socklen_t slen = sizeof(so_err);
    if (getsockopt(s, SOL_SOCKET, SO_ERROR, &so_err, &slen) < 0 || so_err != 0) return -6;
    return 0;
}

static int net_is_temp_err(int err)
{
    if (err == EINTR) return 2;
    if (err == EAGAIN) return 1;
#ifdef EWOULDBLOCK
    if (err == EWOULDBLOCK) return 1;
#endif
    return 0;
}

static ssize_t net_send_once(int s, const void *buf, size_t len, int *out_retry)
{
    int sflags = 0;
#ifdef MSG_NOSIGNAL
    sflags |= MSG_NOSIGNAL;
#endif
    ssize_t nw = send(s, buf, len, sflags);
    if (out_retry) *out_retry = (nw < 0) ? net_is_temp_err(errno) : 0;
    return nw;
}

static ssize_t net_recv_once(int s, void *buf, size_t len, int *out_retry)
{
    ssize_t nr = recv(s, buf, len, 0);
    if (out_retry) *out_retry = (nr < 0) ? net_is_temp_err(errno) : 0;
    return nr;
}
#endif

static int net_send_all(int s, const void *buf, size_t len, uint64_t deadline_ms,
                        net_prog_fn prog_cb, void *prog_ud, size_t base_off, size_t total_len)
{
    const uint8_t *bp = (const uint8_t *)buf;
    size_t off = 0;
    while (off < len) {
        size_t chunk = (len - off > 32768u) ? 32768u : (len - off);
        int retry = 0;
        ssize_t nw = net_send_once(s, bp + off, chunk, &retry);
        if (nw > 0) {
            off += (size_t)nw;
            if (prog_cb && total_len > 0) prog_cb(prog_ud, base_off + off, total_len);
            continue;
        }
        if (nw == 0 || !retry) return -1;
        uint64_t now = net_now_ms();
        if (now >= deadline_ms) return -1;
        if (retry == 2) continue; // EINTR: retry immediately while within deadline
        uint64_t rem = deadline_ms - now;
        int wms = (rem > 1000ULL) ? 1000 : (int)rem;
        if (net_wait_io(s, 1, wms) < 0) return -1;
    }
    return 0;
}

// HTTP status of the last net_send_payload answer ("HTTP/1.x NNN"), 0 when there was no parsable status line.
// Read right after the call on the same thread (all sends run on the UI thread).
static int g_net_last_status;
// Absolute net_now_ms() limit for every wait inside net_send_payload (connect, send, read); 0 = none. Set by a caller
// with a total time budget (send_pending_sessions), on the UI thread only.
static uint64_t g_net_cap_ms;
// 1 when the body of the last net_send_payload answer holds "bundle=1": the server asks for one log bundle
// (docs/telemetry/session-v1.md "Log bundle"). Same thread rule as g_net_last_status.
static int g_net_last_bundle;

static uint64_t net_cap(uint64_t deadline_ms)
{
    return g_net_cap_ms && g_net_cap_ms < deadline_ms ? g_net_cap_ms : deadline_ms;
}

static int net_send_payload(const char *host, int port, const char *title_id, const char *kind,
                            const char *ctype, const char *cid, const char *fname,
                            const void *body, size_t len, size_t max_bytes,
                            int total_timeout_sec, net_prog_fn prog_cb, void *prog_ud,
                            char *id_out, size_t id_cap)
{
    g_net_last_status = 0;
    g_net_last_bundle = 0;
    if (id_out && id_cap) id_out[0] = 0;
    if (!host || !host[0] || !body || !len) return -1;
    if (port <= 0 || port > 65535) port = 8765;

    int s = net_socket_tcp();
    if (s < 0) return -3;

    // Non-blocking connect with 2.5s timeout so offline VPS never freezes the UI;
    // keep O_NONBLOCK enabled afterward so slow console uplinks retry cleanly on EAGAIN/EINTR/partial writes
    net_set_nonblock(s, 1);
    int crc = net_connect_ipv4(s, host, port);
    if (crc == -2) { net_close_sock(s); return -2; }
    if (crc < 0) { net_close_sock(s); return -4; }
    if (crc > 0) {
        uint64_t cnow = net_now_ms(), cdead = net_cap(cnow + 2500ULL);
        if (cdead <= cnow || net_wait_io(s, 1, (int)(cdead - cnow)) <= 0) { net_close_sock(s); return -5; }
        if (net_finish_connect(s) != 0) { net_close_sock(s); return -6; }
    }

    size_t send_len = (max_bytes > 0 && len > max_bytes) ? max_bytes : len;
    char extra[384] = "";
    size_t ex = 0;
    if (cid && cid[0]) ex += (size_t)snprintf(extra + ex, sizeof(extra) - ex, "X-VCFG-Console: %s\r\n", cid);
    if (fname && fname[0] && ex < sizeof(extra))
        ex += (size_t)snprintf(extra + ex, sizeof(extra) - ex, "X-VCFG-Filename: %s\r\n", fname);
    char hdr[896];
    int hlen = snprintf(hdr, sizeof(hdr),
                        "POST /api/v1/report HTTP/1.1\r\n"
                        "Host: %s:%d\r\n"
                        "User-Agent: VCFG-PS4/%s\r\n"
                        "Content-Type: %s\r\n"
                        "X-VCFG-Title: %s\r\n"
                        "X-VCFG-Titles: %s\r\n"
                        "X-VCFG-Kind: %s\r\n"
                        "X-VCFG-Version: %s\r\n"
                        "%s"
                        "Content-Length: %zu\r\n"
                        "Connection: close\r\n\r\n",
                        host, port, VCFG_VERSION,
                        (ctype && ctype[0]) ? ctype : "text/plain; charset=utf-8",
                        (title_id && title_id[0]) ? title_id : "GLOBAL",
                        (title_id && title_id[0]) ? title_id : "GLOBAL",
                        (kind && kind[0]) ? kind : "manual",
                        VCFG_VERSION, extra, send_len);
    if (hlen <= 0 || hlen >= (int)sizeof(hdr)) { net_close_sock(s); return -7; }

    uint64_t deadline_ms = net_cap(net_now_ms() + (uint64_t)(total_timeout_sec > 0 ? total_timeout_sec : 15) * 1000ULL);
    if (net_send_all(s, hdr, (size_t)hlen, deadline_ms, NULL, NULL, 0, 0) != 0) {
        net_close_sock(s);
        return -7;
    }
    if (prog_cb) prog_cb(prog_ud, 0, send_len);
    if (net_send_all(s, body, send_len, deadline_ms, prog_cb, prog_ud, 0, send_len) != 0) {
        net_close_sock(s);
        return -8;
    }

    uint64_t rdead_ms = net_now_ms() + 30000ULL;
    if (deadline_ms > rdead_ms) rdead_ms = deadline_ms;
    rdead_ms = net_cap(rdead_ms);
    char resp[512];
    size_t rlen = 0;
    while (rlen < sizeof(resp) - 1) {
        int retry = 0;
        ssize_t nr = net_recv_once(s, resp + rlen, sizeof(resp) - 1 - rlen, &retry);
        if (nr > 0) { rlen += (size_t)nr; continue; }
        if (nr == 0) break;
        if (!retry) {
            if (rlen > 0) break;
            net_close_sock(s);
            return -9;
        }
        uint64_t now = net_now_ms();
        if (now >= rdead_ms) break;
        if (retry == 2) continue;
        uint64_t rem = rdead_ms - now;
        int wms = (rem > 1000ULL) ? 1000 : (int)rem;
        if (net_wait_io(s, 0, wms) < 0) break;
    }
    net_close_sock(s);
    if (rlen == 0) return -9;
    resp[rlen] = 0;
    if (rlen >= 12 && strncmp(resp, "HTTP/1.", 7) == 0 && resp[8] == ' ' && resp[9] >= '1' && resp[9] <= '5' &&
        resp[10] >= '0' && resp[10] <= '9' && resp[11] >= '0' && resp[11] <= '9')
        g_net_last_status = (resp[9] - '0') * 100 + (resp[10] - '0') * 10 + (resp[11] - '0');
    const char *rbody = strstr(resp, "\r\n\r\n");
    g_net_last_bundle = rbody && strstr(rbody + 4, "bundle=1") != NULL;
    if (g_net_last_status ? (g_net_last_status < 200 || g_net_last_status >= 300) : !strstr(resp, "200")) return -10;
    const char *hash = strchr(resp, '#');
    if (hash && id_out && id_cap >= 8) {
        size_t k = 0;
        hash++;
        while (hash[k] && ((hash[k] >= '0' && hash[k] <= '9') || (hash[k] >= 'A' && hash[k] <= 'F') || (hash[k] >= 'a' && hash[k] <= 'f')) && k + 1 < id_cap && k < 8) {
            id_out[k] = hash[k];
            k++;
        }
        id_out[k] = 0;
    }
    return 0;
}

// cid: the VCFG ID (X-VCFG-Console); the server puts it into the report file name (vcfg_server.py)
static int net_send_report(const char *host, int port, const char *title_id, const char *kind, const char *cid,
                           const char *body, size_t len, char *id_out, size_t id_cap)
{
    return net_send_payload(host, port, title_id, kind, "text/plain; charset=utf-8",
                            cid, NULL, body, len, 500u << 10, 15, NULL, NULL, id_out, id_cap);
}

// The plugin version a crash file names: "  plugin_version: X" (2.37+), else the "  BUILD: version=X" line.
// out = "" when the file names none. Only [0-9A-Za-z.-], at most 24 chars (the server's file-name rule).
static void crash_plugin_version(const unsigned char *b, size_t n, char *out, size_t cap)
{
    out[0] = 0;
    char head[2048];
    size_t hn = n < sizeof(head) - 1 ? n : sizeof(head) - 1;
    memcpy(head, b, hn);
    head[hn] = 0;
    for (size_t i = 0; i < hn; i++) if (!head[i]) head[i] = ' ';
    const char *v = strstr(head, "plugin_version: ");
    if (v) v += 16;
    else if ((v = strstr(head, "BUILD: version=")) != NULL) v += 15;
    if (!v) return;
    size_t k = 0;
    while (k + 1 < cap && k < 24 && ((v[k] >= '0' && v[k] <= '9') || (v[k] >= 'A' && v[k] <= 'Z') ||
                                     (v[k] >= 'a' && v[k] <= 'z') || v[k] == '.' || v[k] == '-')) {
        out[k] = v[k];
        k++;
    }
    out[k] = 0;
}
// ---- end resilient HTTP uploader ----

#define CRASH_BUDGET_MS 8000   // all crash reports of one call, every wait included
static void check_auto_send_crashes(App *a)
{
    if (!a->net_telemetry || !a->telemetry_host[0]) return;
    size_t sn = 0;
    unsigned char *sent_raw = read_all(CFGDIR "/sent_crashes.ini", &sn);
    char sent_buf[2048];
    if (sent_raw && sn < sizeof(sent_buf)) { memcpy(sent_buf, sent_raw, sn); sent_buf[sn] = 0; }
    else sent_buf[0] = 0;
    free(sent_raw);

    int sent_any = 0;
    char last_id[16] = "", last_tid[16] = "";
    g_net_cap_ms = net_now_ms() + CRASH_BUDGET_MS;   // a stalled server holds the start-up (and the menu) no longer
    for (int i = 0; i < a->ngames; i++) {
        Game *g = &a->games[i];
        char cp[96]; snprintf(cp, sizeof(cp), CFGDIR "/crash-%s.txt", g->id);
        size_t cn = 0;
        unsigned char *cb = read_all(cp, &cn);
        if (!cb || !cn) { free(cb); continue; }
        int h_val = (int)(fnv1a_buf(cb, cn) & 0x7FFFFFFFu);
        char pver[32];
        crash_plugin_version(cb, cn, pver, sizeof(pver));
        free(cb);
        if (ini_int(sent_buf, g->id, 0) == h_val) continue;

        Buf b = { malloc(256u << 10), 0, 256u << 10 };
        if (!b.b) break;
        // Console / Plugin: the server names the file <ts>_crash_<cid>_<plugin version>_<ID>.txt from them
        bprintf(&b, "VCFG AUTO CRASH REPORT\nTitle: %s\nVersion: %s\nConsole: %s\n", g->id, VCFG_VERSION,
                a->console_id[0] ? a->console_id : "unknown");
        if (pver[0]) bprintf(&b, "Plugin: %s\n", pver);
        else bprintf(&b, "Plugin: %s (launcher version)\n", VCFG_VERSION);
        bfile(&b, "crash dump", cp, 32u << 10);
        char p[96];
        snprintf(p, sizeof(p), CFGDIR "/boot-%s.txt", g->id);
        if (file_exists(p)) bfile(&b, "boot stages", p, 32u << 10);
        snprintf(p, sizeof(p), CFGDIR "/boot-%s.prev.txt", g->id);
        if (file_exists(p)) bfile(&b, "boot stages (prev)", p, 24u << 10);
        snprintf(p, sizeof(p), CFGDIR "/trace-%s.txt", g->id);
        if (file_exists(p)) bfile(&b, "flight recorder", p, 48u << 10);
        snprintf(p, sizeof(p), CFGDIR "/trace-%s.prev.txt", g->id);
        if (file_exists(p)) bfile(&b, "flight recorder (prev)", p, 24u << 10);
        snprintf(p, sizeof(p), CFGDIR "/adapt-%s.ini", g->id);
        if (file_exists(p)) bfile(&b, "adapt recipe", p, 8u << 10);
        snprintf(p, sizeof(p), CFGDIR "/config-%s.ini", g->id);
        if (file_exists(p)) bfile(&b, "game config", p, 8u << 10);
        snprintf(p, sizeof(p), CFGDIR "/mem-%s.txt", g->id);
        if (file_exists(p)) bfile(&b, "memory probe", p, 64u << 10);

        char rep_id[16] = "";
        int rc = net_send_report(a->telemetry_host, a->telemetry_port, g->id, "crash", a->console_id, b.b, b.n, rep_id, sizeof(rep_id));
        free(b.b);
        vlog("auto-send crash %s -> rc=%d id=%s\n", g->id, rc, rep_id);
        if (rc == 0) {
            size_t cur = strlen(sent_buf);
            if (cur + 32 >= sizeof(sent_buf)) {
                const char *nl = strchr(sent_buf + 512, '\n');
                if (nl) {
                    size_t rem = strlen(nl + 1);
                    memmove(sent_buf, nl + 1, rem + 1);
                    cur = rem;
                } else {
                    sent_buf[0] = 0;
                    cur = 0;
                }
            }
            if (cur + 32 < sizeof(sent_buf))
                snprintf(sent_buf + cur, sizeof(sent_buf) - cur, "%s=%d\n", g->id, h_val);
            snprintf(last_id, sizeof(last_id), "%s", rep_id);
            snprintf(last_tid, sizeof(last_tid), "%s", g->id);
            sent_any++;
        } else {
            break; // VPS unreachable right now, stop trying remaining files
        }
    }
    g_net_cap_ms = 0;
    if (sent_any > 0) {
        write_all(CFGDIR "/sent_crashes.ini", sent_buf, strlen(sent_buf));
        char msg[96];
        snprintf(msg, sizeof(msg), "AUTO-SENT CRASH %s TO VPS (#%s)", last_tid, last_id[0] ? last_id : "OK");
        addlog(a, msg);
        snprintf(a->status, sizeof(a->status), "%s", msg);
    }
}

// ---- session summary upload (docs/telemetry/session-v1.md, Flow step 2) ----
#define SESSION_DIR "/data/bb_probe/sessions"
#define SESSION_MAX_SEND 50
#define SESSION_MAX_BYTES 8192
#define SESSION_LIVE_SECS 60
#define SESSION_MAX_REFUSED 3   // non-200 answers in one run: stop (the server is unhappy; try again next start)
#define SESSION_BUDGET_MS 5000  // whole upload, every wait included: it runs before video_init (black screen); files not
                                // reached stay for the next start
typedef struct { char name[48]; int64_t mt; } SessFile;
static int sess_cmp(const void *x, const void *y)
{
    const SessFile *p = x, *q = y;
    if (p->mt != q->mt) return p->mt < q->mt ? -1 : 1;
    return strcmp(p->name, q->name);
}

// ---- log bundle (docs/telemetry/session-v1.md "Log bundle") ----
// The server answers a session that shows a hidden failure with "bundle=1" (at most once per console + game a day).
// The launcher then sends one text bundle of that game's logs, in the same start and time budget as the sessions;
// when the budget is spent, the ask waits in BUNDLE_PENDING (CUSA line, then the session JSON) for a later start.
#define BUNDLE_PENDING CFGDIR "/bundle_pending"
#define BUNDLE_MAX_BYTES (256u << 10)
#define BUNDLE_MIN_MS 1500   // budget left under this: keep the ask for the next start

// The last cap bytes of CFGDIR/name (from a line start), without private lines, within the room left in r.
static void bundle_file(Buf *r, const char *name, size_t cap)
{
    char p[96];
    snprintf(p, sizeof(p), CFGDIR "/%s", name);
    size_t room = r->cap > r->n + 256 ? r->cap - r->n - 256 : 0;
    if (cap > room) cap = room;
    size_t n = 0;
    unsigned char *d = read_all(p, &n);
    if (!d) { bprintf(r, "\n--- %s: missing ---\n", name); return; }
    size_t off = n > cap ? n - cap : 0;
    if (off) while (off < n && d[off - 1] != '\n') off++;
    bprintf(r, "\n--- %s (%zu bytes%s) ---\n", name, n, off ? ", last part" : "");
    int left_out = bundle_filter_put(r, d, off, n);
    if (left_out) bprintf(r, "(%d private line%s left out)\n", left_out, left_out == 1 ? "" : "s");
    free(d);
}

// The title a probe log (CFGDIR/name) was written for: the first "title CUSAnnnnn" or "title=CUSAnnnnn" (the
// injection and first flip lines), else the first CUSA id in it; "" when it names none. 0 when the file is missing.
static int probe_title(const char *name, char out[12])
{
    char p[96];
    snprintf(p, sizeof(p), CFGDIR "/%s", name);
    size_t n = 0;
    unsigned char *d = read_all(p, &n);
    out[0] = 0;
    if (!d) return 0;
    for (size_t i = 0; i + 9 <= n; i++) {
        char id[12];
        memcpy(id, d + i, 9); id[9] = 0;
        if (!is_cusa_id(id) || (i + 9 < n && bundle_digit((char)d[i + 9]))) continue;
        int titled = i >= 6 && !memcmp(d + i - 6, "title", 5) && (d[i - 1] == ' ' || d[i - 1] == '=');
        if (titled || !out[0]) memcpy(out, id, 10);
        if (titled) break;
    }
    free(d);
    return 1;
}

// The JSON string value of "key" (only [0-9A-Za-z.-], at most cap - 1 chars); "" when absent.
static void bundle_json_str(const char *j, const char *key, char *out, size_t cap)
{
    char k[24];
    snprintf(k, sizeof(k), "\"%s\":\"", key);
    const char *v = j ? strstr(j, k) : NULL;
    size_t n = 0;
    if (v) {
        v += strlen(k);
        while (n + 1 < cap && (bundle_digit(v[n]) || (v[n] >= 'A' && v[n] <= 'Z') || (v[n] >= 'a' && v[n] <= 'z') ||
                               v[n] == '.' || v[n] == '-')) { out[n] = v[n]; n++; }
    }
    out[n] = 0;
}

// Body: header lines (Title, Version, Console, Plugin), the session JSON, then probe.log, trace, boot, config and
// adapt of this game only, each cut to its own cap; BUNDLE_MAX_BYTES in all. probe.log holds the last start of any
// game: it goes in only when it names this game, else probe.prev.log when that one does, else a note.
static void bundle_build(Buf *r, const char *cusa, const char *cid, const char *sess, size_t sn)
{
    char pv[25], f[48];
    bundle_json_str(sess, "vcfg_ver", pv, sizeof(pv));
    bprintf(r, "VCFG LOG BUNDLE\nTitle: %s\nVersion: %s\nConsole: %s\nPlugin: %s\n", cusa, VCFG_VERSION,
            cid && cid[0] ? cid : "unknown", pv[0] ? pv : "unknown");
    bprintf(r, "\n--- session (%zu bytes) ---\n", sn);
    bput(r, sess, sn);
    bprintf(r, "\n");
    char pt[12];
    int has_probe = probe_title("probe.log", pt);
    if (!strcmp(pt, cusa)) bundle_file(r, "probe.log", 96u << 10);
    else if (probe_title("probe.prev.log", pt) && !strcmp(pt, cusa)) bundle_file(r, "probe.prev.log", 96u << 10);
    else if (!has_probe) bprintf(r, "\n--- probe.log: missing ---\n");
    else bprintf(r, "\n--- probe.log is from another title, left out ---\n");
    snprintf(f, sizeof(f), "trace-%s.txt", cusa);  bundle_file(r, f, 64u << 10);
    snprintf(f, sizeof(f), "boot-%s.txt", cusa);   bundle_file(r, f, 32u << 10);
    snprintf(f, sizeof(f), "config-%s.ini", cusa); bundle_file(r, f, 8u << 10);
    snprintf(f, sizeof(f), "adapt-%s.ini", cusa);  bundle_file(r, f, 8u << 10);
    snprintf(f, sizeof(f), "mem-%s.txt", cusa);    bundle_file(r, f, 64u << 10);
}

// A session answer asked for a bundle: keep the ask (it replaces an older one) until it is sent.
static void bundle_ask(const unsigned char *sess, size_t sn)
{
    char cusa[16] = {0};
    bundle_json_str((const char *)sess, "cusa", cusa, sizeof(cusa));
    if (!is_cusa_id(cusa)) return;
    Buf b = { malloc(SESSION_MAX_BYTES + 32), 0, SESSION_MAX_BYTES + 32 };
    if (!b.b) return;
    bprintf(&b, "%s\n", cusa);
    bput(&b, (const char *)sess, sn);
    if (write_all(BUNDLE_PENDING, b.b, b.n) != 0) vlog("bundle_send: cannot keep the ask for %s\n", cusa);
    free(b.b);
}

// Sends the kept ask, if any, inside the time budget already set in g_net_cap_ms (send_pending_sessions).
static void send_log_bundle(App *a)
{
    size_t pn = 0;
    unsigned char *pend = read_all(BUNDLE_PENDING, &pn);
    if (!pend) return;
    char cusa[16] = "";
    size_t cl = strcspn((const char *)pend, "\n");
    if (cl < sizeof(cusa)) { memcpy(cusa, pend, cl); cusa[cl] = 0; }
    if (!is_cusa_id(cusa) || cl >= pn) { free(pend); remove(BUNDLE_PENDING); vlog("bundle_send: bad ask, deleted\n"); return; }
    if (net_now_ms() + BUNDLE_MIN_MS > g_net_cap_ms) { free(pend); vlog("bundle_send: %s kept (time budget)\n", cusa); return; }
    Buf b = { malloc(BUNDLE_MAX_BYTES), 0, BUNDLE_MAX_BYTES };
    if (!b.b) { free(pend); return; }
    bundle_build(&b, cusa, a->console_id, (const char *)pend + cl + 1, pn - cl - 1);
    free(pend);
    int rc = net_send_payload(a->telemetry_host, a->telemetry_port, cusa, "bundle", "text/plain; charset=utf-8",
                              a->console_id, NULL, b.b, b.n, BUNDLE_MAX_BYTES, 15, NULL, NULL, NULL, 0);
    if (rc == 0 || (rc == -10 && (g_net_last_status == 400 || g_net_last_status == 413))) remove(BUNDLE_PENDING);
    vlog("bundle_send: %s %s (%zu B, rc=%d, status %d)\n", cusa, rc == 0 ? "sent" : "kept", b.n, rc, g_net_last_status);
    free(b.b);
}
// ---- end log bundle ----

static void send_pending_sessions(App *a)
{
    // same gate as check_auto_send_crashes (auto_send=1 + host; the in-app L2 toggle just flips auto_send)
    if (!a->net_telemetry || !a->telemetry_host[0]) return;
    DIR *d = opendir(SESSION_DIR);
    if (!d) {   // no session to send: a bundle ask kept from an earlier start may still go
        g_net_cap_ms = net_now_ms() + SESSION_BUDGET_MS;
        send_log_bundle(a);
        g_net_cap_ms = 0;
        return;
    }
    SessFile fl[256];
    int nf = 0;
    struct dirent *e;
    while ((e = readdir(d)) && nf < 256) {
        size_t nl = strlen(e->d_name);
        if (strncmp(e->d_name, "session-", 8) != 0 || nl < 13 || nl >= sizeof(fl[0].name)) continue;
        if (strcmp(e->d_name + nl - 5, ".json") != 0) continue;
        char p[96]; snprintf(p, sizeof(p), SESSION_DIR "/%s", e->d_name);
        struct stat sb;
        if (stat(p, &sb) != 0) continue;
        snprintf(fl[nf].name, sizeof(fl[nf].name), "%s", e->d_name);
        fl[nf].mt = (int64_t)sb.st_mtime;
        nf++;
    }
    closedir(d);
    qsort(fl, (size_t)nf, sizeof(fl[0]), sess_cmp);

    int sent = 0, kept = 0, skipped = 0, tried = 0, refused = 0, dropped = 0, out_of_time = 0, asked = 0, net_down = 0;
    g_net_cap_ms = net_now_ms() + SESSION_BUDGET_MS;
    for (int i = 0; i < nf && tried < SESSION_MAX_SEND; i++) {
        if (net_now_ms() >= g_net_cap_ms) { out_of_time = nf - i; break; }
        char p[96]; snprintf(p, sizeof(p), SESSION_DIR "/%s", fl[i].name);
        size_t n = 0;
        unsigned char *b = read_all(p, &n);
        if (!b) { kept++; continue; }
        if (n == 0 || n > SESSION_MAX_BYTES) {   // empty (a write cut short) or too big: never sendable
            if (!skipped) vlog("session_send: %s has %zu B, deleted\n", fl[i].name, n);
            free(b); remove(p); skipped++; continue;
        }
        if (strstr((const char *)b, "\"end\":\"running\"") && (int64_t)time(NULL) - fl[i].mt < SESSION_LIVE_SECS) {
            free(b); skipped++; continue;
        }
        tried++;
        int rc = net_send_payload(a->telemetry_host, a->telemetry_port, NULL, "session", "application/json",
                                  NULL, NULL, b, n, 0, 15, NULL, NULL, NULL, 0);
        if (rc == 0 && g_net_last_bundle && !asked) { bundle_ask(b, n); asked = 1; }   // one bundle per start
        free(b);
        if (rc == 0) { remove(p); sent++; continue; }
        if (rc != 0 && rc != -10 && net_now_ms() >= g_net_cap_ms) { out_of_time = nf - i; break; }   // budget ran out inside the POST
        if (rc != -10) { kept++; net_down = 1; break; }   // network failure: stop, keep the rest
        // the server answered, not 200
        if (g_net_last_status == 400 || g_net_last_status == 413) {   // this file is refused for good: drop it
            remove(p);
            dropped++;
        } else {
            kept++;   // 429, 503, 5xx, no status: keep it for a later start
        }
        if (++refused >= SESSION_MAX_REFUSED) break;
    }
    if (!net_down) send_log_bundle(a);
    g_net_cap_ms = 0;
    vlog("session_send: sent %d, kept %d, skipped %d, dropped %d (refused), left %d (time budget)\n", sent, kept,
         skipped, dropped, out_of_time);
}
// ---- end session summary upload ----

static void do_telemetry_toggle(App *a)
{
    a->net_telemetry = !a->net_telemetry;
    save_settings(a);
    snprintf(a->status, sizeof(a->status), "NET TELEMETRY (AUTO-CRASH & REPORT UPLOAD): %s (%s)",
             a->net_telemetry ? "ON" : "OFF",
             a->telemetry_host[0] ? a->telemetry_host : "set host in /data/bb_probe/telemetry.ini");
    addlog(a, a->status);
    if (a->net_telemetry && a->telemetry_host[0]) check_auto_send_crashes(a);
}

static void do_report(App *a)
{
    Buf r = { malloc(4u << 20), 0, 4u << 20 };
    if (!r.b) { addlog(a, "OUT OF MEMORY FOR REPORT"); return; }
    time_t now = time(NULL);
    static TraceFile tf[128]; int terr = 0, nt = list_traces(tf, 128, &terr);
    const char *sel = (a->ngames && a->sel >= 0 && a->sel < a->ngames) ? a->games[a->sel].id : "";
    int64_t sel_mt = sel[0] ? title_start_mtime(sel) : -1;
    char last[sizeof(tf[0].id)]; int64_t last_mt = newest_trace_title(tf, nt, last, sizeof(last));
    const char *tid = report_title(sel, sel_mt, last, last_mt, (int64_t)now);
    OrbisKernelSwVersion sw; memset(&sw, 0, sizeof(sw)); sw.Size = sizeof(sw);
    int swr = sceKernelGetSystemSwVersion(&sw);
    bprintf(&r, "VCFG bug report\napp version: %s\nfirmware: %s\ntime: %lld\ndebug log: %s\nplugin state: %d\n", VCFG_VERSION,
            swr == 0 ? sw.VersionString : "?", (long long)now, a->debug_log ? "on" : "off", a->plugin_state);
    bprintf(&r, "selected: %s (last start file %lld)\nlast_run: %s (last start file %lld)\nfiled under: %s\n", sel[0] ? sel : "none",
            (long long)sel_mt, last[0] ? last : "none", (long long)last_mt, tid);
    bprintf(&r, "\n==== game scan (where the app looked for installed games) ====\n");
    for (int i = 0; i < NROOT; i++) {
        const ScanRoot *s = &g_scan[i];
        if (s->listed)
            bprintf(&r, "%s/user/app: CUSA folders %d, new %d, already listed %d, not installed %d, list full %d\n", k_roots[i],
                    s->found, s->added, s->known, s->not_installed, s->full);
        else bprintf(&r, "%s/user/app: cannot list (errno %d)\n", k_roots[i], s->err);
    }
    bprintf(&r, "games in the list: %d (room for %d)\n", a->ngames, (int)(sizeof(a->games) / sizeof(a->games[0])));
    bprintf(&r, "\n==== storage layout (names only; where an external drive keeps its games) ====\n");
    bput(&r, g_layout, strlen(g_layout));   // not bprintf("%s"): that truncates at 511 characters

    bprintf(&r, "\n==== summary (flight recorder, trace-<TITLE>.txt, %d files in " CFGDIR ") ====\n", nt);
    if (terr) bprintf(&r, "READ ERROR: cannot list " CFGDIR " (errno %d)\n", terr);
    for (int k = 0; k < nt; k++) {
        char p[96]; size_t n = 0;
        snprintf(p, sizeof(p), CFGDIR "/trace-%s%s.txt", tf[k].id, tf[k].prev ? ".prev" : "");
        unsigned char *d = read_all(p, &n);
        if (d) {
            summarize(&r, tf[k].id, tf[k].prev ? "game start before" : "last game start", (const char *)d);
            free(d);
        } else {
            bprintf(&r, "%s, %s: boot-only log (no trace-%s%s.txt written before exit)\n",
                    tf[k].id, tf[k].prev ? "game start before" : "last game start", tf[k].id, tf[k].prev ? ".prev" : "");
        }
        {   // classic engine: crash-safe early stages of that start (boot-<TITLE>.txt / .prev.txt)
            char bp[96], line[208]; size_t bn = 0;
            snprintf(bp, sizeof(bp), CFGDIR "/boot-%s%s.txt", tf[k].id, tf[k].prev ? ".prev" : "");
            unsigned char *bd = read_all(bp, &bn);
            if (bd && last_line((const char *)bd, bn, line, sizeof(line))) bprintf(&r, "    last early stage: %s\n", line);
            free(bd);
        }
        int listed = 0; for (int i = 0; i < a->ngames; i++) if (!strcmp(a->games[i].id, tf[k].id)) listed = 1;
        if (!listed && !tf[k].prev) bprintf(&r, "    (not in the app's game list)\n");
    }
    for (int i = 0; i < a->ngames; i++) {
        int has = 0; for (int k = 0; k < nt; k++) if (!strcmp(tf[k].id, a->games[i].id)) has = 1;
        if (!has) bprintf(&r, "%s: NOT COLLECTED (no trace file: the plugin has not run in this game yet, or GoldHEN did not load it;"
                          " not proof that the game was never started)\n", a->games[i].id);
    }
    bprintf(&r, "\n==== games ====\n");
    for (int i = 0; i < a->ngames; i++) {
        const Game *g = &a->games[i];
        bprintf(&r, "%s version=%s installed=%d experimental=%d fg=%d preset=%d sharp=%d enhance=%d overlay=%d fg_ver=%d target_hz=%d fg_mult=%d engine_choice=%d engine=%d buf_choice=%d buf=%d title='%s'\n", g->id,
                g->version[0] ? g->version : "?", g->installed, g->experimental, g->s.fg, g->s.preset, g->s.sharp, g->s.enhance,
                g->s.overlay, g->s.fg_ver, g->s.target_hz, g->s.fg_mult, g->eng_sel, game_engine(g), g->buf_sel, game_buf(g), g->title);
    }
    bprintf(&r, "\n==== plugin files ====\n");
    for (int i = 0; i < (int)(sizeof(k_files) / sizeof(k_files[0])); i++) {
        char p[96]; size_t n = 0; snprintf(p, sizeof(p), PLUG "%s", k_files[i]);
        unsigned char *d = read_all(p, &n); bprintf(&r, "%s %s %zu bytes\n", p, d ? "present" : "MISSING", n); free(d);
    }
    bfile(&r, "plugins.ini", INI, 128u << 10);
    bfile(&r, "launcher settings", CFGDIR "/vcfg_launcher.ini", 8u << 10);
    bfile(&r, "new engine settings", CFGDIR "/vcfg.ini", 8u << 10);
    bfile(&r, "engine choice per game", ENGFILE, 16u << 10);
    bfile(&r, "buffer choice per game", BUFFILE, 16u << 10);
    bfile(&r, "FG path choice per game", FGPFILE, 16u << 10);
    for (int i = 0; i < a->ngames; i++) {
        char p[96]; snprintf(p, sizeof(p), CFGDIR "/config-%s.ini", a->games[i].id);
        if (file_exists(p)) bfile(&r, "game settings", p, 8u << 10);
        snprintf(p, sizeof(p), CFGDIR "/adapt-%s.ini", a->games[i].id);
        if (file_exists(p)) bfile(&r, "auto-adapted settings", p, 8u << 10);
        snprintf(p, sizeof(p), CFGDIR "/crash-%s.txt", a->games[i].id);
        if (file_exists(p)) bfile(&r, "crash dump", p, 32u << 10);
        snprintf(p, sizeof(p), CFGDIR "/mem-%s.txt", a->games[i].id);
        if (file_exists(p)) bfile(&r, "memory probe", p, 64u << 10);
    }
    for (int k = 0; k < nt; k++) {
        char p[96]; snprintf(p, sizeof(p), CFGDIR "/trace-%s%s.txt", tf[k].id, tf[k].prev ? ".prev" : "");
        if (file_exists(p)) bfile(&r, tf[k].prev ? "flight recorder, game start before" : "flight recorder, last game start", p, 96u << 10);
        snprintf(p, sizeof(p), CFGDIR "/boot-%s%s.txt", tf[k].id, tf[k].prev ? ".prev" : "");
        if (file_exists(p)) bfile(&r, tf[k].prev ? "early start stages (classic), game start before" : "early start stages (classic), last game start", p, 48u << 10);
    }
    bfile(&r, "plugin log, last game start", CFGDIR "/probe.log", 1536u << 10);
    bfile(&r, "plugin log, the start before", CFGDIR "/probe.prev.log", 1024u << 10);
    bfile(&r, "app log", "/data/vcfg_launcher.log", 64u << 10);
    if (!a->debug_log) bprintf(&r, "\nNOTE: the debug log was off. Switch it on in the app (PLUGIN tab, triangle), reproduce, save again.\n");

    int rc = write_all("/data/vcfg_report.txt", r.b, r.n);
    char m[96]; snprintf(m, sizeof(m), rc ? "CANNOT WRITE /DATA/VCFG_REPORT.TXT" : "REPORT SAVED: /DATA/VCFG_REPORT.TXT (%zu KB)", r.n / 1024);
    addlog(a, m);
    // USB sticks are outside the app sandbox: write there under a GoldHEN jailbreak (like the game metadata).
    struct jailbreak_backup jb; memset(&jb, 0, sizeof(jb));
    int jrc = sys_sdk_jailbreak(&jb), usb = 0;
    for (int i = 0; i < 8 && !usb; i++) {
        char dir[32], p[64]; snprintf(dir, sizeof(dir), "/mnt/usb%d", i);
        DIR *d = opendir(dir); if (!d) continue; closedir(d);
        snprintf(p, sizeof(p), "%s/vcfg_report.txt", dir);
        if (!write_all(p, r.b, r.n)) { snprintf(m, sizeof(m), "ALSO ON THE USB STICK: %s", p); addlog(a, m); usb = 1; }
    }
    if (jrc == 0) sys_sdk_unjailbreak(&jb);
    if (!usb) addlog(a, "NO USB STICK: SAVED TO /DATA/VCFG_REPORT.TXT");

    if (a->net_telemetry && a->telemetry_host[0]) {
        // Filed under tid (report_title): the selected row, or the newer and recent last start (K9).
        char rep_id[16] = "";
        int nrc = net_send_report(a->telemetry_host, a->telemetry_port, tid, "manual", a->console_id, r.b, r.n, rep_id, sizeof(rep_id));
        if (nrc == 0) {
            snprintf(m, sizeof(m), "REPORT SENT TO VPS! ID: #%s", rep_id[0] ? rep_id : "OK");
            addlog(a, m);
            snprintf(a->status, sizeof(a->status), "%s", m);
        } else {
            snprintf(m, sizeof(m), "VPS UPLOAD FAILED (ERR %d) - SAVED LOCALLY", nrc);
            addlog(a, m);
            snprintf(a->status, sizeof(a->status), "%s", m);
        }
    } else if (!a->net_telemetry) {
        snprintf(a->status, sizeof(a->status), "SAVED /DATA/VCFG_REPORT.TXT (NET UPLOAD OFF - PRESS L2 TO ENABLE)");
    } else {
        snprintf(a->status, sizeof(a->status), "SAVED /DATA/VCFG_REPORT.TXT (SET host IN telemetry.ini FOR VPS UPLOAD)");
    }
    free(r.b);
}

static void present(const uint32_t *px);

// ---- BETA: one-button PKZIP packer (CRC-32 + RFC 1951 fixed-Huffman Deflate) & VPS uploader ----
static uint32_t zip_crc32(const uint8_t *p, size_t n)
{
    uint32_t c = 0xFFFFFFFFu;
    for (size_t i = 0; i < n; i++) {
        c ^= p[i];
        for (int b = 0; b < 8; b++) c = (c >> 1) ^ (0xEDB88320u & (uint32_t)-(int32_t)(c & 1u));
    }
    return ~c;
}
typedef struct { uint8_t *out; size_t cap, pos; uint64_t bitbuf; int bitcnt, bad; } DefBits;
static void db_put(DefBits *d, uint32_t code, int nbits)
{
    if (d->bad) return;
    d->bitbuf |= ((uint64_t)code << d->bitcnt);
    d->bitcnt += nbits;
    while (d->bitcnt >= 8) {
        if (d->pos >= d->cap) { d->bad = 1; return; }
        d->out[d->pos++] = (uint8_t)(d->bitbuf & 0xFFu);
        d->bitbuf >>= 8;
        d->bitcnt -= 8;
    }
}
static uint32_t db_rev(uint32_t v, int n)
{
    uint32_t r = 0;
    for (int i = 0; i < n; i++) { r = (r << 1) | (v & 1u); v >>= 1; }
    return r;
}
static void db_litlen(DefBits *d, int sym)
{
    if (sym <= 143) db_put(d, db_rev((uint32_t)(0x30 + sym), 8), 8);
    else if (sym <= 255) db_put(d, db_rev((uint32_t)(0x190 + (sym - 144)), 9), 9);
    else if (sym <= 279) db_put(d, db_rev((uint32_t)(sym - 256), 7), 7);
    else db_put(d, db_rev((uint32_t)(0xC0 + (sym - 280)), 8), 8);
}
static void db_match(DefBits *d, int len, int dist)
{
    static const int lbase[29] = {3,4,5,6,7,8,9,10,11,13,15,17,19,23,27,31,35,43,51,59,67,83,99,115,131,163,195,227,258};
    static const int lextra[29]= {0,0,0,0,0,0,0,0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4,  4,  5,  5,  5,  5,  0};
    static const int dbase[30] = {1,2,3,4,5,7,9,13,17,25,33,49,65,97,129,193,257,385,513,769,1025,1537,2049,3073,4097,6145,8193,12289,16385,24577};
    static const int dextra[30]= {0,0,0,0,1,1,2, 2, 3, 3, 4, 4, 5, 5,  6,  6,  7,  7,  8,  8,   9,   9,  10,  10,  11,  11,  12,   12,   13,   13};
    int lc = 28;
    for (int i = 0; i < 28; i++) if (len < lbase[i + 1]) { lc = i; break; }
    db_litlen(d, 257 + lc);
    if (lextra[lc]) db_put(d, (uint32_t)(len - lbase[lc]), lextra[lc]);
    int dc = 29;
    for (int i = 0; i < 29; i++) if (dist < dbase[i + 1]) { dc = i; break; }
    db_put(d, db_rev((uint32_t)dc, 5), 5);
    if (dextra[dc]) db_put(d, (uint32_t)(dist - dbase[dc]), dextra[dc]);
}
static size_t zip_deflate_fixed(const uint8_t *in, size_t n, uint8_t *out, size_t out_cap)
{
    if (!n || out_cap < 8) return 0;
    int32_t *ht = (int32_t *)malloc(32768u * sizeof(int32_t));
    if (!ht) return 0;
    for (size_t i = 0; i < 32768u; i++) ht[i] = -1;
    DefBits d = { out, out_cap, 0, 0, 0, 0 };
    db_put(&d, 1u, 1);   // BFINAL=1
    db_put(&d, 1u, 2);   // BTYPE=01 (fixed Huffman)
    size_t i = 0;
    while (i < n && !d.bad) {
        int best_len = 0, best_dist = 0;
        if (i + 3 <= n) {
            uint32_t hv = ((uint32_t)in[i] * 2654435761u ^ ((uint32_t)in[i + 1] << 8) ^ (uint32_t)in[i + 2]) & 32767u;
            int32_t p = ht[hv];
            ht[hv] = (int32_t)i;
            if (p >= 0 && i - (size_t)p <= 32768u) {
                size_t mp = (size_t)p, maxl = n - i < 258u ? n - i : 258u, l = 0;
                while (l < maxl && in[mp + l] == in[i + l]) l++;
                if (l >= 4 || (l == 3 && i - mp <= 4096u)) { best_len = (int)l; best_dist = (int)(i - mp); }
            }
        }
        if (best_len >= 3) {
            db_match(&d, best_len, best_dist);
            for (int k = 1; k < best_len && i + (size_t)k + 3 <= n; k++) {
                size_t j = i + (size_t)k;
                uint32_t hv = ((uint32_t)in[j] * 2654435761u ^ ((uint32_t)in[j + 1] << 8) ^ (uint32_t)in[j + 2]) & 32767u;
                ht[hv] = (int32_t)j;
            }
            i += (size_t)best_len;
        } else {
            db_litlen(&d, in[i++]);
        }
    }
    db_litlen(&d, 256);  // end of block
    if (d.bitcnt > 0) db_put(&d, 0u, 8 - d.bitcnt);
    free(ht);
    return d.bad ? 0 : d.pos;
}
typedef struct { char name[96]; uint16_t method; uint32_t crc, comp_sz, raw_sz, lhdr_off; } ZipEnt;
typedef struct { uint8_t *buf; size_t len, cap; ZipEnt ent[320]; int nent, bad; uint16_t dos_t, dos_d; } ZipPkg;
static int zp_grow(ZipPkg *z, size_t add)
{
    if (z->bad) return -1;
    if (z->len + add <= z->cap) return 0;
    size_t nc = z->cap ? z->cap * 2 : (256u << 10);
    while (nc < z->len + add) nc *= 2;
    if (nc > (48u << 20)) { z->bad = 1; return -1; }
    uint8_t *nb = (uint8_t *)realloc(z->buf, nc);
    if (!nb) { z->bad = 1; return -1; }
    z->buf = nb; z->cap = nc; return 0;
}
static void zp_u16(ZipPkg *z, uint16_t v) { if (!zp_grow(z, 2)) { z->buf[z->len++] = (uint8_t)v; z->buf[z->len++] = (uint8_t)(v >> 8); } }
static void zp_u32(ZipPkg *z, uint32_t v) { if (!zp_grow(z, 4)) { for (int i = 0; i < 4; i++) z->buf[z->len++] = (uint8_t)(v >> (i * 8)); } }
static void zp_bytes(ZipPkg *z, const void *p, size_t n) { if (n && !zp_grow(z, n)) { memcpy(z->buf + z->len, p, n); z->len += n; } }
static int zp_add(ZipPkg *z, const char *name, const uint8_t *data, size_t n)
{
    if (z->bad || z->nent >= 320 || !name || !name[0] || n > (24u << 20)) return -1;
    size_t nlen = strlen(name);
    if (nlen >= sizeof(z->ent[0].name)) return -1;
    uint32_t crc = zip_crc32(data, n);
    uint16_t method = 0;
    uint8_t *cbuf = NULL;
    size_t csz = n;
    if (n >= 48) {
        cbuf = (uint8_t *)malloc(n);
        if (cbuf) {
            size_t dsz = zip_deflate_fixed(data, n, cbuf, n - 1);
            if (dsz > 0 && dsz < n) { method = 8; csz = dsz; }
        }
    }
    ZipEnt *e = &z->ent[z->nent++];
    snprintf(e->name, sizeof(e->name), "%s", name);
    e->method = method; e->crc = crc; e->comp_sz = (uint32_t)csz; e->raw_sz = (uint32_t)n; e->lhdr_off = (uint32_t)z->len;
    zp_u32(z, 0x04034B50u); zp_u16(z, 20); zp_u16(z, 0); zp_u16(z, method);
    zp_u16(z, z->dos_t); zp_u16(z, z->dos_d);
    zp_u32(z, crc); zp_u32(z, (uint32_t)csz); zp_u32(z, (uint32_t)n);
    zp_u16(z, (uint16_t)nlen); zp_u16(z, 0);
    zp_bytes(z, name, nlen);
    zp_bytes(z, method == 8 ? cbuf : data, csz);
    free(cbuf);
    return z->bad ? -1 : 0;
}
static int zp_finish(ZipPkg *z)
{
    uint32_t cd_off = (uint32_t)z->len;
    for (int i = 0; i < z->nent; i++) {
        const ZipEnt *e = &z->ent[i];
        size_t nlen = strlen(e->name);
        zp_u32(z, 0x02014B50u); zp_u16(z, 20); zp_u16(z, 20); zp_u16(z, 0); zp_u16(z, e->method);
        zp_u16(z, z->dos_t); zp_u16(z, z->dos_d);
        zp_u32(z, e->crc); zp_u32(z, e->comp_sz); zp_u32(z, e->raw_sz);
        zp_u16(z, (uint16_t)nlen); zp_u16(z, 0); zp_u16(z, 0); zp_u16(z, 0); zp_u16(z, 0);
        zp_u32(z, 0); zp_u32(z, e->lhdr_off);
        zp_bytes(z, e->name, nlen);
    }
    uint32_t cd_sz = (uint32_t)z->len - cd_off;
    zp_u32(z, 0x06054B50u); zp_u16(z, 0); zp_u16(z, 0);
    zp_u16(z, (uint16_t)z->nent); zp_u16(z, (uint16_t)z->nent);
    zp_u32(z, cd_sz); zp_u32(z, cd_off); zp_u16(z, 0);
    return z->bad ? -1 : 0;
}
static int is_beta_pack_file(const char *name, int *is_diag)
{
    if (is_diag) *is_diag = 0;
    if (!name || !name[0] || name[0] == '.') return 0;
    if (!strncmp(name, "pairs-", 6) || !strncmp(name, "scan_raw_", 9)) return 0;
    if (strstr(name, ".old") || strstr(name, ".prev") || strstr(name, ".bak") ||
        strstr(name, ".vcfg_tmp") || strstr(name, ".tmp") || strstr(name, ".part")) return 0;
    if (!strcmp(name, "physhm_creator.bin") || !strcmp(name, "physhm_creator.sig") || !strcmp(name, "physhm-d.go") ||
        !strcmp(name, "vcfg_off") || !strcmp(name, "telemetry.ini") || !strcmp(name, "sent_crashes.ini") ||
        !strcmp(name, "vcfg_launcher.ini") || !strcmp(name, "vcfg_engines.ini") || !strcmp(name, "vcfg_buffers.ini")) return 0;
    size_t l = strlen(name);
    int ends_txt = (l >= 4 && !strcmp(name + l - 4, ".txt"));
    int ends_log = (l >= 4 && !strcmp(name + l - 4, ".log"));
    int ends_bin = (l >= 4 && !strcmp(name + l - 4, ".bin"));
    if (ends_txt || ends_log ||
        !strncmp(name, "scan-", 5) || !strncmp(name, "scan_", 5) ||
        !strncmp(name, "trace-", 6) || !strncmp(name, "boot-", 5) || !strncmp(name, "crash-", 6) ||
        !strncmp(name, "netpool-", 8) || !strncmp(name, "gvcache-", 8) || !strncmp(name, "gvw-", 4) ||
        !strncmp(name, "classic-", 8) || !strncmp(name, "voutrace-", 9) || !strncmp(name, "discovery", 9) ||
        (!strncmp(name, "evpack-", 7) && (ends_bin || (l >= 5 && !strcmp(name + l - 5, ".done")))) ||
        (!strncmp(name, "profile-", 8) && ends_bin)) {
        if (is_diag) *is_diag = 1;
        return 1;
    }
    if (!strncmp(name, "config-", 7) || !strncmp(name, "adapt-", 6) || !strncmp(name, "safe-", 5)) return 1;
    return 0;
}
static void extract_cusa_from_str(const char *s, char ids[][12], int *nids, int max_ids)
{
    if (!s || !nids) return;
    for (size_t i = 0; s[i]; i++) {
        if (s[i] == 'C' && s[i + 1] == 'U' && s[i + 2] == 'S' && s[i + 3] == 'A') {
            int ok = 1;
            for (int d = 4; d < 9; d++) if (s[i + d] < '0' || s[i + d] > '9') { ok = 0; break; }
            if (ok && (s[i + 9] < '0' || s[i + 9] > '9')) {
                char id[12]; memcpy(id, s + i, 9); id[9] = 0;
                int dup = 0;
                for (int k = 0; k < *nids; k++) if (!strcmp(ids[k], id)) { dup = 1; break; }
                if (!dup && *nids < max_ids) snprintf(ids[(*nids)++], 12, "%s", id);
                i += 8;
            }
        }
    }
}
// ---- beta pack: files of another version ----
// A pack is named after the version that sends it, but the folder keeps what older versions wrote: of 267 traces in
// the packs of open beta 14 only 42 were its own (2026-11-18), the rest 2.13..2.36, and five of six 'crashes' were
// old files. A boot / trace file says which version wrote it in its first lines; any other file of a title follows
// that title's boot file. A file whose version cannot be read is kept: only a proven other version is left out.
// 1 = the head names a version and it is not `mine`; 0 = it is `mine` or the head names none.
static int pack_head_other_version(const char *head, size_t n, const char *mine)
{
    if (!head || !mine || !mine[0]) return 0;
    size_t ml = strlen(mine);
    for (size_t i = 0; i + 9 <= n; i++) {
        if (memcmp(head + i, "version", 7) != 0) continue;
        if (i && ((head[i - 1] >= 'a' && head[i - 1] <= 'z') || (head[i - 1] >= 'A' && head[i - 1] <= 'Z') || head[i - 1] == '_'))
            continue;                                            // 'trace_version', 'subversion': another word
        size_t p = i + 7;
        if (head[p] == '=') p++;                                 // boot: "version=2.37-beta14 engine=..."
        else if (head[p] == ':' && p + 1 < n && head[p + 1] == ' ') p += 2;   // trace: "version: 2.37-beta14"
        else continue;
        size_t q = p;
        while (q < n && head[q] > ' ') q++;
        if (q == p || q == n) return 0;                          // no value, or cut by the end of what was read: unknown
        return !(q - p == ml && memcmp(head + p, mine, ml) == 0);
    }
    return 0;
}
static int pack_file_other_version(const char *dir, const char *name, const char *mine)
{
    char fp[256], head[1024];
    snprintf(fp, sizeof(fp), "%s/%s", dir, name);
    FILE *f = fopen(fp, "rb");
    if (!f) return 0;
    size_t n = fread(head, 1, sizeof(head), f);
    fclose(f);
    return pack_head_other_version(head, n, mine);
}
// the file `name` of the log folder was written by another version than `mine` (see above)
static int pack_stale_file(const char *dir, const char *name, const char *mine)
{
    if (!strncmp(name, "boot-", 5) || !strncmp(name, "trace-", 6)) return pack_file_other_version(dir, name, mine);
    // A crash file is judged by itself, never by the boot file next to it: another version may have run the title
    // after the crash (or before it) and rewritten boot (review 2026-11-18, A2). The handler truncates the file and
    // writes '  BUILD: version=' right under the '=== CRASH' line; a crash file without that line was written before
    // the line existed, by an older version than any that packs with this code.
    if (!strncmp(name, "crash-", 6)) {
        char fp[256], head[1024];
        snprintf(fp, sizeof(fp), "%s/%s", dir, name);
        FILE *f = fopen(fp, "rb");
        if (!f) return 0;
        size_t n = fread(head, 1, sizeof(head) - 1, f);
        fclose(f);
        head[n] = 0;
        const char *b = strstr(head, "BUILD: version=");
        // No build line: older ONLY when the report went on past where the line stands (the old layout has
        // FAULT_ADDR right under '=== CRASH'). The handler writes header + BUILD + FAULT_ADDR in one write that may
        // be cut short: a report that ends before FAULT_ADDR is unknown and stays (second review, A2.1).
        if (!b) return strstr(head, "=== CRASH") != NULL && strstr(head, "FAULT_ADDR") != NULL;
        return pack_head_other_version(b + 7, n - (size_t)(b + 7 - head), mine);
    }
    char ids[1][12];
    int nids = 0;
    extract_cusa_from_str(name, ids, &nids, 1);
    if (nids != 1) return 0;
    char boot[40];
    // A kept copy of the run before (scan-<id>.old.txt, evpack-..old.bin, profile-..old.bin, *.prev.*) follows the
    // boot file of THAT run, boot-<id>.prev.txt; without one its version is unknown and it stays (second review, A2.2)
    int older = strstr(name, ".old.") != NULL || strstr(name, ".prev.") != NULL;
    snprintf(boot, sizeof(boot), older ? "boot-%s.prev.txt" : "boot-%s.txt", ids[0]);
    return pack_file_other_version(dir, boot, mine);
}
// ---- end beta pack: files of another version ----
static void get_anon_console_id(char *out, size_t cap)
{
    size_t n = 0;
    unsigned char *raw = read_all("/data/vcfg_cid", &n);
    if (raw && n >= 8) {
        int ok = 1;
        for (int i = 0; i < 8; i++) {
            char ch = (char)raw[i];
            if (!((ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f') || (ch >= 'A' && ch <= 'F'))) { ok = 0; break; }
        }
        if (ok) {
            for (int i = 0; i < 8 && (size_t)(i + 1) < cap; i++)
                out[i] = (raw[i] >= 'A' && raw[i] <= 'F') ? (char)(raw[i] + 32) : (char)raw[i];
            out[8 < cap ? 8 : cap - 1] = 0;
            free(raw);
            return;
        }
    }
    free(raw);
    uint8_t seed[32];
    memset(seed, 0, sizeof(seed));
    int fd = open("/dev/urandom", O_RDONLY);
    if (fd >= 0) { ssize_t r = read(fd, seed, 16); (void)r; close(fd); }
    uint64_t t1 = (uint64_t)time(NULL);
#ifdef __PS4__
    uint64_t t2 = sceKernelGetProcessTime();
#else
    uint64_t t2 = (uint64_t)(uintptr_t)&seed;
#endif
    memcpy(seed + 16, &t1, 8);
    memcpy(seed + 24, &t2, 8);
    uint32_t h1 = fnv1a_buf(seed, 32);
    uint32_t h2 = zip_crc32(seed, 32) ^ 0xA5C35A3Cu;
    snprintf(out, cap, "%04x%04x", (unsigned)(h1 & 0xFFFFu), (unsigned)(h2 & 0xFFFFu));
    char line[16];
    snprintf(line, sizeof(line), "%s\n", out);
    write_all("/data/vcfg_cid", line, strlen(line));
}
#ifndef VCFG_FILE_STAT_OVERRIDE
static int beta_file_stat(const char *path, int64_t *out_mtime, size_t *out_size)
{
    struct stat st;
    if (stat(path, &st) != 0) return -1;
    if (out_mtime) *out_mtime = (int64_t)st.st_mtime;
    if (out_size) *out_size = st.st_size > 0 ? (size_t)st.st_size : 0u;
    return 0;
}
#endif

static int build_beta_zip_ver(const char *cfgdir, const char *cid, const char *fw, const char *plugin_ver,
                              ZipPkg *zp, int *out_diag_files, char *titles_csv, size_t csv_cap,
                              char *archive_name, size_t name_cap)
{
    const char *active_ver = (plugin_ver && plugin_ver[0]) ? plugin_ver : VCFG_VERSION;
    memset(zp, 0, sizeof(*zp));
    if (out_diag_files) *out_diag_files = 0;
    if (titles_csv && csv_cap) titles_csv[0] = 0;
    if (archive_name && name_cap) archive_name[0] = 0;

    time_t now = time(NULL);
    struct tm gmt; memset(&gmt, 0, sizeof(gmt));
    gmtime_r(&now, &gmt);
    int yr = gmt.tm_year + 1900;
    if (yr < 1980) yr = 2026;
    zp->dos_t = (uint16_t)(((gmt.tm_hour & 31) << 11) | ((gmt.tm_min & 63) << 5) | ((gmt.tm_sec / 2) & 31));
    zp->dos_d = (uint16_t)((((yr - 1980) & 127) << 9) | (((gmt.tm_mon + 1) & 15) << 5) | (gmt.tm_mday & 31));

    DIR *d = opendir(cfgdir);
    if (!d) return -1;
    char names[256][96];
    int64_t mtimes[256];
    size_t fsizes[256];
    uint8_t is_dg[256];
    int nfiles = 0, ndiag = 0, has_named_scan = 0;
    int64_t max_diag_mt = 0, probe_mt = 0;
    int has_probe = 0;
    struct dirent *e;
    while ((e = readdir(d)) && nfiles < 256) {
        int diag = 0;
        if (!is_beta_pack_file(e->d_name, &diag)) continue;
        char fp[256]; snprintf(fp, sizeof(fp), "%s/%s", cfgdir, e->d_name);
        DIR *sub = opendir(fp);
        if (sub) { closedir(sub); continue; }
        // written by another version than the active plugin set: left out HERE, before anything is chosen among the files
        if (pack_stale_file(cfgdir, e->d_name, active_ver)) continue;
        int64_t mt = 0; size_t fsz = 0;
        beta_file_stat(fp, &mt, &fsz);
        snprintf(names[nfiles], sizeof(names[0]), "%s", e->d_name);
        mtimes[nfiles] = mt;
        fsizes[nfiles] = fsz;
        is_dg[nfiles] = (uint8_t)(diag != 0);
        if (!strncmp(e->d_name, "scan-CUSA", 9)) has_named_scan = 1;
        if (!strcmp(e->d_name, "probe.log")) { has_probe = 1; probe_mt = mt; }
        if (diag && mt > max_diag_mt) max_diag_mt = mt;
        nfiles++;
    }
    closedir(d);

    for (int i = 1; i < nfiles; i++) for (int j = i; j > 0 && strcmp(names[j], names[j - 1]) < 0; j--) {
        char tmp[96]; memcpy(tmp, names[j], sizeof(tmp)); memcpy(names[j], names[j - 1], sizeof(tmp)); memcpy(names[j - 1], tmp, sizeof(tmp));
        int64_t mt = mtimes[j]; mtimes[j] = mtimes[j - 1]; mtimes[j - 1] = mt;
        size_t sz = fsizes[j]; fsizes[j] = fsizes[j - 1]; fsizes[j - 1] = sz;
        uint8_t dg = is_dg[j]; is_dg[j] = is_dg[j - 1]; is_dg[j - 1] = dg;
    }

    char probe_ids[16][12];
    int n_probe_ids = 0;
    if (has_probe) {
        char fp[256]; size_t fn = 0; snprintf(fp, sizeof(fp), "%s/probe.log", cfgdir);
        unsigned char *fb = read_all(fp, &fn);
        if (fb) { extract_cusa_from_str((const char *)fb, probe_ids, &n_probe_ids, 16); free(fb); }
    }
    const char *sess_cusa = (n_probe_ids > 0) ? probe_ids[n_probe_ids - 1] : "";
    int64_t sess_mt = (has_probe && probe_mt > 0) ? probe_mt : max_diag_mt;

    // Pick at most ONE latest-session profile-*.bin (excluding stale profiles from older sessions); ALWAYS keep evpack-*!
    int best_prof = -1;
    int64_t best_prof_mt = -1;
    for (int i = 0; i < nfiles; i++) {
        if (strncmp(names[i], "profile-", 8) != 0) continue;
        int64_t mt = mtimes[i];
        if (sess_mt > 0 && mt > 0 && mt + 1800 < sess_mt) continue;
        if (sess_cusa[0] && !strstr(names[i], sess_cusa) && probe_mt > 0 && mt < probe_mt) continue;
        if (best_prof < 0 || mt > best_prof_mt || (mt == best_prof_mt && strcmp(names[i], names[best_prof]) > 0)) {
            best_prof = i;
            best_prof_mt = mt;
        }
    }

    // Filter out older profile-*.bin, legacy scan_N.txt duplicates, and large (>= 8 KB) content-identical non-evpack duplicates
    uint32_t seen_h1[256], seen_h2[256];
    size_t seen_sz[256];
    int n_seen = 0, out_n = 0;
    char ids[64][12];
    int nids = 0;
    for (int i = 0; i < n_probe_ids && nids < 64; i++) snprintf(ids[nids++], 12, "%s", probe_ids[i]);

    for (int i = 0; i < nfiles; i++) {
        const char *nm = names[i];
        if (!strncmp(nm, "profile-", 8) && i != best_prof) continue;
        if (has_named_scan && !strncmp(nm, "scan_", 5)) continue;
        if (strncmp(nm, "evpack-", 7) != 0 && fsizes[i] >= 8192u) {
            int same_sz_exists = 0;
            for (int j = 0; j < nfiles; j++) if (j != i && fsizes[j] == fsizes[i]) { same_sz_exists = 1; break; }
            if (same_sz_exists) {
                char fp[256]; size_t fn = 0; snprintf(fp, sizeof(fp), "%s/%s", cfgdir, nm);
                unsigned char *fb = read_all(fp, &fn);
                if (fb && fn >= 8192u) {
                    uint32_t h1 = fnv1a_buf(fb, fn), h2 = zip_crc32(fb, fn);
                    free(fb);
                    int is_dup = 0;
                    for (int s = 0; s < n_seen; s++) {
                        if (seen_sz[s] == fn && seen_h1[s] == h1 && seen_h2[s] == h2) { is_dup = 1; break; }
                    }
                    if (is_dup) continue;
                    seen_sz[n_seen] = fn; seen_h1[n_seen] = h1; seen_h2[n_seen] = h2; n_seen++;
                } else {
                    free(fb);
                }
            }
        }
        if (out_n != i) {
            memcpy(names[out_n], names[i], sizeof(names[0]));
            is_dg[out_n] = is_dg[i];
        }
        if (is_dg[out_n]) {
            ndiag++;
            extract_cusa_from_str(names[out_n], ids, &nids, 64);
        }
        out_n++;
    }
    nfiles = out_n;
    if (out_diag_files) *out_diag_files = ndiag;
    if (ndiag == 0) return -2;

    for (int i = 1; i < nids; i++) for (int j = i; j > 0 && strcmp(ids[j], ids[j - 1]) < 0; j--) {
        char tmp[12]; memcpy(tmp, ids[j], sizeof(tmp)); memcpy(ids[j], ids[j - 1], sizeof(tmp)); memcpy(ids[j - 1], tmp, sizeof(tmp));
    }

    char csv[512] = "";
    size_t cl = 0;
    for (int i = 0; i < nids; i++) {
        if (cl + 12 < sizeof(csv))
            cl += (size_t)snprintf(csv + cl, sizeof(csv) - cl, "%s%s", i ? "," : "", ids[i]);
    }
    if (!csv[0]) snprintf(csv, sizeof(csv), "NONE");
    if (titles_csv && csv_cap) snprintf(titles_csv, csv_cap, "%s", csv);

    char slug[48] = "";
    if (nids == 0) snprintf(slug, sizeof(slug), "NOCUSA");
    else if (nids == 1) snprintf(slug, sizeof(slug), "%s", ids[0]);
    else if (nids == 2) snprintf(slug, sizeof(slug), "%s-%s", ids[0], ids[1]);
    else snprintf(slug, sizeof(slug), "%s+%d", ids[0], nids - 1);

    char ts[32];
    snprintf(ts, sizeof(ts), "%04d%02d%02d-%02d%02d%02d",
             yr, gmt.tm_mon + 1, gmt.tm_mday, gmt.tm_hour, gmt.tm_min, gmt.tm_sec);
    if (archive_name && name_cap)
        snprintf(archive_name, name_cap, "vcfg_%s_%s_v%s_%s.zip", cid, ts, active_ver, slug);

    Buf mf = { (char *)malloc(32768), 0, 32768 };
    if (!mf.b) return -3;
    bprintf(&mf, "vcfg_beta_manifest=1\nversion=%s\nlauncher_version=%s\nconsole_id=%s\nutc=%04d-%02d-%02dT%02d:%02d:%02dZ\nepoch=%lld\nfirmware=%s\ntitles=%s\nfiles_count=%d\n\n[files]\n",
            active_ver, VCFG_VERSION, cid, yr, gmt.tm_mon + 1, gmt.tm_mday, gmt.tm_hour, gmt.tm_min, gmt.tm_sec,
            (long long)now, (fw && fw[0]) ? fw : "?", csv, nfiles);
    for (int i = 0; i < nfiles; i++) bprintf(&mf, "%s\n", names[i]);
    zp_add(zp, "manifest.txt", (const uint8_t *)mf.b, mf.n);
    free(mf.b);

    for (int i = 0; i < nfiles && !zp->bad; i++) {
        char fp[256]; size_t fn = 0;
        snprintf(fp, sizeof(fp), "%s/%s", cfgdir, names[i]);
        unsigned char *fb = read_all(fp, &fn);
        if (!fb) continue;
        size_t nl = strlen(names[i]);
        int is_text = (nl >= 4 && (!strcmp(names[i] + nl - 4, ".log") || !strcmp(names[i] + nl - 4, ".txt")));
        if (is_text && fn > (2u << 20)) {
            const char *mid = "\n...[TRUNCATED REPEATED LOG MIDDLE]...\n";
            size_t ml = strlen(mid), head_sz = 64u << 10, tail_sz = ((2048u - 64u) << 10) - ml;
            memmove(fb + head_sz + ml, fb + (fn - tail_sz), tail_sz);
            memcpy(fb + head_sz, mid, ml);
            fn = head_sz + ml + tail_sz;
        }
        size_t cap_fn = fn > (16u << 20) ? (16u << 20) : fn;
        // binary kinds (.bin, .done) stay raw; every other admitted file gets the privacy filter
        int is_bin = (nl >= 4 && !strcmp(names[i] + nl - 4, ".bin")) || (nl >= 5 && !strcmp(names[i] + nl - 5, ".done"));
        if (!is_bin) {   // private lines left out and IPv4 addresses masked, as in the log bundle and the reports
            Buf t = { (char *)malloc(cap_fn + 64), 0, cap_fn + 64 };
            if (!t.b) { free(fb); continue; }
            int left_out = bundle_filter_put(&t, fb, 0, cap_fn);
            if (left_out) bprintf(&t, "(%d private line%s left out)\n", left_out, left_out == 1 ? "" : "s");
            zp_add(zp, names[i], (const uint8_t *)t.b, t.n);
            free(t.b);
        } else zp_add(zp, names[i], fb, cap_fn);
        free(fb);
    }
    if (zp_finish(zp) != 0 || zp->bad || !zp->buf || !zp->len) { free(zp->buf); zp->buf = NULL; return -4; }
    return 0;
}

static int build_beta_zip(const char *cfgdir, const char *cid, const char *fw,
                          ZipPkg *zp, int *out_diag_files, char *titles_csv, size_t csv_cap,
                          char *archive_name, size_t name_cap)
{
    return build_beta_zip_ver(cfgdir, cid, fw, NULL, zp, out_diag_files, titles_csv, csv_cap, archive_name, name_cap);
}

typedef struct {
    App *a;
    Canvas *c;
    uint32_t *back;
    int last_pct;
    uint64_t last_ms;
} BetaProgCtx;

static void beta_prog_cb(void *ud, size_t sent, size_t total)
{
    BetaProgCtx *p = (BetaProgCtx *)ud;
    if (!p || !p->a || !total) return;
    int pct = (int)((sent * 100ULL) / total);
    if (pct < 0) pct = 0;
    if (pct > 100) pct = 100;
    uint64_t now = net_now_ms();
    if (p->last_pct >= 0 && pct < 100) {
        if (pct == p->last_pct) return;
        if ((pct - p->last_pct) < 2 && (now - p->last_ms) < 200ULL) return;
    }
    p->last_pct = pct;
    p->last_ms = now;
    size_t skb = (sent + 1023u) / 1024u, tkb = (total + 1023u) / 1024u;
    snprintf(p->a->beta_msg, sizeof(p->a->beta_msg), "SENDING %d%%", pct);
    snprintf(p->a->status, sizeof(p->a->status), "SENDING LOGS TO VPS... %d%% (%zu / %zu KB)", pct, skb, tkb);
    if (p->c && p->back) { app_draw(p->c, p->a); present(p->back); }
}

static void do_beta_send(App *a, Canvas *c, uint32_t *back)
{
    const char *host = a->telemetry_host[0] ? a->telemetry_host : "62.60.230.108";
    int port = a->telemetry_port > 0 ? a->telemetry_port : 8765;
    a->beta_state = 0;
    snprintf(a->beta_msg, sizeof(a->beta_msg), "PACKING...");
    snprintf(a->status, sizeof(a->status), "PACKING & SENDING /DATA/BB_PROBE LOGS TO VPS...");
    if (c && back) { app_draw(c, a); present(back); }

    char cid[16] = "00000000";
    get_anon_console_id(cid, sizeof(cid));
    OrbisKernelSwVersion sw; memset(&sw, 0, sizeof(sw)); sw.Size = sizeof(sw);
    int swr = sceKernelGetSystemSwVersion(&sw);

    ZipPkg zp;
    int ndiag = 0;
    char csv[512] = "", zname[128] = "";
    const char *active_ver = a->upd_cur_ver[0] ? a->upd_cur_ver : VCFG_VERSION;
    int brc = build_beta_zip_ver(CFGDIR, cid, swr == 0 ? sw.VersionString : "?", active_ver,
                                 &zp, &ndiag, csv, sizeof(csv), zname, sizeof(zname));
    if (brc == -2 || ndiag == 0) {
        a->beta_state = -1;
        snprintf(a->beta_msg, sizeof(a->beta_msg), "NO LOGS YET");
        snprintf(a->status, sizeof(a->status), "SEND ERROR: NO LOGS IN /DATA/BB_PROBE YET - PLAY A GAME FIRST.");
        addlog(a, a->status);
        return;
    }
    if (brc != 0 || !zp.buf) {
        a->beta_state = -1;
        snprintf(a->beta_msg, sizeof(a->beta_msg), "PACK ERR %d", brc);
        snprintf(a->status, sizeof(a->status), "SEND ERROR: CANNOT PACK ARCHIVE (ERR %d)", brc);
        addlog(a, a->status);
        return;
    }

    BetaProgCtx pctx = { a, c, back, -1, 0 };
    char rep_id[16] = "";
    int nrc = net_send_payload(host, port, csv, "beta_logs", "application/zip",
                               cid, zname, zp.buf, zp.len, 48u << 20, 180, beta_prog_cb, &pctx, rep_id, sizeof(rep_id));
    size_t kb = (zp.len + 1023u) / 1024u;
    int packed_n = zp.nent > 0 ? zp.nent - 1 : ndiag;
    free(zp.buf);

    if (nrc == 0) {
        a->beta_state = 1;
        snprintf(a->beta_msg, sizeof(a->beta_msg), "ID #%s (%zu KB)", rep_id[0] ? rep_id : "OK", kb);
        snprintf(a->status, sizeof(a->status), "SENT OK (#%s) - %d FILES (%zu KB), CONSOLE %s",
                 rep_id[0] ? rep_id : "OK", packed_n, kb, cid);
        addlog(a, a->status);
    } else {
        a->beta_state = -1;
        snprintf(a->beta_msg, sizeof(a->beta_msg), "NET ERR %d", nrc);
        snprintf(a->status, sizeof(a->status), "SEND ERROR (ERR %d) - CHECK PS4 INTERNET OR VPS %s:%d", nrc, host, port);
        addlog(a, a->status);
    }
}

// ---- video ----
static int g_vo = -1; static void *g_fb[2]; static OrbisKernelEqueue g_q; static int g_cur;
static int video_init(void)
{
    static int ready;
    if (ready) return 0;
    g_vo = sceVideoOutOpen(0xff, 0, 0, NULL); if (g_vo < 0) { vlog("VideoOutOpen 0x%08x\n", g_vo); return -1; }
    size_t sz = 0x800000; off_t phys;
    for (int i = 0; i < 2; i++) {
        if (sceKernelAllocateDirectMemory(0, sceKernelGetDirectMemorySize(), sz, 0x200000, 3, &phys)) return -2;
        if (sceKernelMapDirectMemory(&g_fb[i], sz, 0x33, 0, phys, 0x200000)) return -3;
        memset(g_fb[i], 0, sz);
    }
    OrbisVideoOutBufferAttribute attr; memset(&attr, 0, sizeof(attr));
    sceVideoOutSetBufferAttribute(&attr, 0x80000000, 1 /*linear*/, 0, W, H, W);
    if (sceVideoOutRegisterBuffers(g_vo, 0, g_fb, 2, &attr) < 0) return -4;
    sceKernelCreateEqueue(&g_q, "vcfg_flip"); sceVideoOutAddFlipEvent(g_q, g_vo, NULL);
    sceVideoOutSetFlipRate(g_vo, 0);
    ready = 1;
    return 0;
}
static void present(const uint32_t *px)
{
    memcpy(g_fb[g_cur], px, (size_t)W * H * 4);
    sceVideoOutSubmitFlip(g_vo, g_cur, 1, 0);
    OrbisKernelEvent ev; int n = 0; OrbisKernelUseconds to = 100000; sceKernelWaitEqueue(g_q, &ev, 1, &n, &to);
    g_cur ^= 1;
}

static uint8_t *font_file(const char *name)
{
    char p[128]; size_t n; snprintf(p, sizeof(p), "/app0/assets/fonts/%s", name);
    uint8_t *b = read_all(p, &n); if (!b) vlog("font missing %s\n", p); return b;
}
static int g_uid = 0;
static void startup_splash(Fonts *f)
{
    uint32_t *px = malloc((size_t)W * H * 4);
    if (!px) return;
    Canvas c = { px, W, H, W };
    fill_rect(&c, 0, 0, W, H, 0xFF101010u);
    draw_text(&c, &f->title, 96, H / 2, "VCFG is starting: games, plugins, network...", 0xFFE8E8E8u, 0);
    present(px);
    free(px);
}
static void quit(void)
{
    if (g_log) { fclose(g_log); g_log = NULL; }
    if (sceSysmoduleLoadModuleInternal(ORBIS_SYSMODULE_INTERNAL_SYSTEM_SERVICE) == 0) sceSystemServiceLoadExec("exit", NULL);
    for (;;) sceKernelUsleep(1000000);
}
static void do_launch_game(App *a, Canvas *c, uint32_t *back)
{
    if (!a->ngames) return;
    Game *g = &a->games[a->sel];
    if (!g->installed) {
        snprintf(a->status, sizeof(a->status), "%s IS NOT INSTALLED.", g->id);
        return;
    }
    save_settings(a);
    remap_if_changed(a);
    snprintf(a->status, sizeof(a->status), "%s. LAUNCHING %s...", g_write_failed ? "SETTINGS NOT SAVED" : "SAVED", g->id);
    app_draw(c, a);
    present(back);

    // Must be jailbroken BEFORE calling SceLncService IPC, otherwise SceLncService rejects with 0x8094000F!
    struct jailbreak_backup jb;
    memset(&jb, 0, sizeof(jb));
    int jrc = sys_sdk_jailbreak(&jb);

    int h_sys = sceSysmoduleLoadModuleInternal(ORBIS_SYSMODULE_INTERNAL_SYSTEM_SERVICE);
    int m = sceKernelLoadStartModule("/system/common/lib/libSceSystemService.sprx", 0, NULL, 0, NULL, NULL);
    int (*p_init)(void) = NULL;
    int (*p_launch)(const char *, const char **, void *) = NULL;
    int (*p_sys)(const char *, const char **, void *) = NULL;

    if (m >= 0) {
        sceKernelDlsym(m, "sceLncUtilInitialize", (void **)&p_init);
        sceKernelDlsym(m, "sceLncUtilLaunchApp", (void **)&p_launch);
        sceKernelDlsym(m, "sceSystemServiceLaunchApp", (void **)&p_sys);
    }
    // In libSceSystemService.sprx, sceSystemServiceLaunchApp (vaddr 0x4600) calls sceLncUtilLaunchApp (vaddr 0x58b0)
    // via a near E8 call at +0x41, and sceLncUtilInitialize (vaddr 0x5890) sits 0x20 bytes before sceLncUtilLaunchApp.
    if (p_sys && (!p_launch || !p_init)) {
        const uint8_t *code = (const uint8_t *)(uintptr_t)p_sys;
        for (int off = 0x28; off <= 0x58; off++) {
            if (code[off] == 0xE8) {
                int32_t rel = 0;
                memcpy(&rel, code + off + 1, 4);
                if (rel > 0x800 && rel < 0x3000) {
                    const uint8_t *cand = code + off + 5 + rel;
                    if (cand[0] == 0x48 && cand[1] == 0x89 && cand[2] == 0xD1) {
                        if (!p_launch) p_launch = (int (*)(const char *, const char **, void *))(uintptr_t)cand;
                        const uint8_t *init_cand = cand - 0x20;
                        if (!p_init && init_cand[0] == 0x48 && init_cand[1] == 0x8D && init_cand[2] == 0x3D)
                            p_init = (int (*)(void))(uintptr_t)init_cand;
                        break;
                    }
                }
            }
        }
    }

    // For the PC's console control (tools/vctl): how far the launch utility's launch function lies after the exported
    // sceSystemServiceLaunchApp. It is measured HERE, in our own process, by the search above that has run before
    // every launch since 2.x - a mistake in it ends only this app. vctl, which runs inside a system process, never
    // searches: it gets this number from the PC. The number is written only AFTER the function found at that distance
    // has been called here and answered 'started' (0): a measurement that was never proven by a call, or a start where
    // the search or the call failed, leaves no file - an older one is removed (fifth review, 3).
    int init_rc = p_init ? p_init() : -1;
    if (init_rc == 0 && p_sys && p_launch && (uintptr_t)p_launch > (uintptr_t)p_sys &&
        (uintptr_t)p_init + 0x20 == (uintptr_t)p_launch) {
        char rl[64];
        int rn = snprintf(rl, sizeof(rl), "rel=%08llx\nbuild=%lld\n",
                          (unsigned long long)((uintptr_t)p_launch - (uintptr_t)p_sys), (long long)VCFG_BUILD_EPOCH);
        write_all(CFGDIR "/lnc_rel", rl, (size_t)rn);
    } else remove(CFGDIR "/lnc_rel");

    // Hardware SceLncService IPC expects a 24-byte (0x18) packed parameter struct:
    typedef struct __attribute__((packed)) {
        uint32_t size;
        int32_t  user_id;
        uint32_t app_opt;
        uint64_t crash_report;
        uint32_t check_flag;
    } LncParam24;

    LncParam24 p24;
    memset(&p24, 0, sizeof(p24));
    p24.size = sizeof(p24); // 24 (0x18)
    p24.user_id = g_uid;

    LncAppParam p32;
    memset(&p32, 0, sizeof(p32));
    p32.size = sizeof(p32); // 32 (0x20)
    p32.user_id = g_uid;

    int rc = -1;
    if (p_launch) {
        rc = p_launch(g->id, NULL, &p24);
        if (rc < 0) rc = p_launch(g->id, NULL, &p32);
    }
    if (rc < 0) {
        typedef int (*LaunchAppFn)(const char *, const char **, void *);
        LaunchAppFn fn_sys = p_sys ? p_sys : (LaunchAppFn)(uintptr_t)&sceSystemServiceLaunchApp;
        rc = fn_sys(g->id, NULL, NULL);
        if (rc < 0) rc = fn_sys(g->id, NULL, &p24);
    }

    vlog("launch %s: jb=%d h_sys=%d m=%d p_init=%p(rc=0x%x) p_launch=%p rc=0x%08x\n",
         g->id, jrc, h_sys, m, (void *)(uintptr_t)p_init, (unsigned)init_rc, (void *)(uintptr_t)p_launch, (unsigned)rc);
    if (rc >= 0) {
        if (g_log) fflush(g_log);
        sceKernelUsleep(1500000);
        return;
    }
    if (jrc == 0) sys_sdk_unjailbreak(&jb);
    snprintf(a->status, sizeof(a->status), "CANNOT LAUNCH %s (0x%08X)", g->id, (unsigned)rc);
    addlog(a, a->status);
}

#if defined(VCFG_ENABLE_SELF_UPDATE) && VCFG_ENABLE_SELF_UPDATE
static VcfgUpdManifest g_upd_manifest;
static int g_upd_have_manifest;

static VcfgUpdateEnv upd_make_env(const App *a)
{
    VcfgUpdateEnv e;
    e.plug_dir       = "/data/GoldHEN/plugins";
    e.host           = (a && a->update_host[0]) ? a->update_host : VCFG_UPDATE_DEFAULT_HOST;
    e.port           = (a && a->update_port > 0 && a->update_port <= 65535) ? a->update_port : VCFG_UPDATE_DEFAULT_PORT;
    e.base_path      = (a && a->update_path[0] == '/') ? a->update_path : VCFG_UPDATE_DEFAULT_PATH;
    e.launcher_build = (uint64_t)VCFG_BUILD_EPOCH;
    e.pkg_version    = VCFG_VERSION;   // full string (App.version is a 16-byte UI copy: audit M3)
    e.pk_primary     = k_update_pk_primary;
    e.pk_next        = k_update_pk_next;
    return e;
}

static void upd_refresh_info(App *a)
{
    VcfgUpdateEnv env = upd_make_env(a);
    VcfgUpdInfo info;
    char old_ver[sizeof(g_plugin_ver)];
    snprintf(old_ver, sizeof(old_ver), "%s", g_plugin_ver);
    if (vcfg_update_get_info(&env, &info)) {
        // a pushed dev set carries no version record: installed_ver would be this PKG's version, so it is unknown here
        snprintf(g_plugin_ver, sizeof(g_plugin_ver), "%s", dev_plugins_state() == 1 ? "" : info.installed_ver);
        snprintf(a->upd_cur_ver, sizeof(a->upd_cur_ver), "%s",
                 info.installed_ver[0] ? info.installed_ver : a->version);
        snprintf(a->upd_prev_ver, sizeof(a->upd_prev_ver), "%s", info.prev_ver);
        a->upd_can_rollback = info.can_rollback ? 1 : 0;
    } else {
        snprintf(a->upd_cur_ver, sizeof(a->upd_cur_ver), "%s", a->version);
        a->upd_prev_ver[0] = 0;
        a->upd_can_rollback = 0;
        g_plugin_ver[0] = 0;
    }
    if (strcmp(old_ver, g_plugin_ver) != 0)
        for (int i = 0; i < a->ngames; i++) refresh_dev_status(&a->games[i]);
}

// Hand-off for a once-a-day "VCFG update available - open the launcher" notice inside a game (plugin side not
// built: classic/source). The plugin would GET <host>:<port><path>/manifest.json at most once a day, read "seq",
// and show one notification when it is above `seq` here; it installs nothing. check=0: never_check / off / dev.
#define UPD_NOTICE_FILE CFGDIR "/upd_notice.ini"
static void upd_write_notice(App *a)
{
    VcfgUpdateEnv env = upd_make_env(a);
    VcfgUpdInfo info;
    if (!vcfg_update_get_info(&env, &info)) return;
    char b[256];
    int n = snprintf(b, sizeof(b), "seq=%llu\nhost=%s\nport=%d\npath=%s\ncheck=%d\n",
                     (unsigned long long)info.installed_seq, env.host, env.port, env.base_path,
                     (!is_off() && !a->update_never_check && g_dev_state != 1 &&
                      vcfg_update_keys_configured(k_update_pk_primary, k_update_pk_next)) ? 1 : 0);
    if (n > 0 && (size_t)n < sizeof(b)) write_all(UPD_NOTICE_FILE, b, (size_t)n);
}

typedef struct {
    App *a;
    Canvas *c;
    uint32_t *back;
    int last_pct;
    uint64_t last_ms;
} UpdUiCtx;

static void upd_ui_progress(void *ud, int stage, size_t done, size_t total)
{
    UpdUiCtx *u = (UpdUiCtx *)ud;
    if (!u || !u->a) return;
    int pct = total > 0 ? (int)((done * 100ull) / total) : 0;
    if (pct < 0) pct = 0;
    if (pct > 100) pct = 100;
    uint64_t now = net_now_ms();
    if (stage == 1 && u->last_pct >= 0 && pct < 100 && (pct - u->last_pct) < 2 && (now - u->last_ms) < 200ull)
        return;
    u->last_pct = pct;
    u->last_ms = now;
    u->a->upd_pct = pct;
    int ru = u->a->lang != 0;
    if (stage == 0) snprintf(u->a->upd_msg, sizeof(u->a->upd_msg), ru ? "ПРОВЕРКА МАНИФЕСТА..." : "CHECKING MANIFEST...");
    else if (stage == 1) snprintf(u->a->upd_msg, sizeof(u->a->upd_msg), ru ? "ЗАГРУЗКА ПЛАГИНОВ... %d%%" : "DOWNLOADING PLUGINS... %d%%", pct);
    else if (stage == 2) snprintf(u->a->upd_msg, sizeof(u->a->upd_msg), ru ? "ПРОВЕРКА SHA-256... %d%%" : "VERIFYING SHA-256... %d%%", pct);
    else snprintf(u->a->upd_msg, sizeof(u->a->upd_msg), ru ? "ЗАМЕНА ФАЙЛОВ... %d%%" : "INSTALLING FILES... %d%%", pct);
    if (u->c && u->back) { app_draw(u->c, u->a); present(u->back); }
}

static void upd_startup_recover(App *a)
{
    if (!is_off() && dev_plugins_state() != 1) {
        VcfgUpdateEnv env = upd_make_env(a);
        char msg[96] = "";
        int rrc = vcfg_update_recover(&env, NULL, msg, sizeof(msg));
        if (rrc != VCFG_UPD_REC_NONE && msg[0]) {
            addlog(a, msg);
            snprintf(a->upd_msg, sizeof(a->upd_msg), "%s", msg);
        }
    }
    upd_refresh_info(a);
}

// ENGSEL: 06 BETA, R2: AUTO -> NEW -> CLASSIC 2.36 -> AUTO, saved at once (every config-<CUSA>.ini), next game start.
static void do_fg_path_cycle(App *a)
{
    a->fg_path = fg_path_next(a->fg_path);
    int cleared = 0;   // PROPATH: the player's reset - the PS4 Pro strikes (canvas pro_try-, classic pro_cls-) go
    for (int i = 0; i < a->ngames; i++) cleared += pro_strikes_clear(a->games[i].id);
    if (cleared) vlog("fg_path: %d PS4 Pro strike file(s) removed\n", cleared);
    save_settings(a);
    snprintf(a->status, sizeof(a->status), "FG PATH: %s - FROM THE NEXT GAME START.",
             a->fg_path == 1 ? "NEW (CANVAS ALWAYS)" : a->fg_path == 2 ? "CLASSIC 2.36" : "AUTO");
    addlog(a, a->status);
}

static void do_update_set_never(App *a, int never)
{
    a->update_never_check = never ? 1 : 0;
    save_settings(a);
    upd_write_notice(a);   // the in-game daily check follows the switch at once (upd_notice.ini check=)
    int ru = a->lang != 0;
    snprintf(a->upd_msg, sizeof(a->upd_msg),
             a->update_never_check ? (ru ? "АВТОПРОВЕРКА ОТКЛЮЧЕНА (НИКОГДА)" : "AUTO-CHECK DISABLED (NEVER CHECK)")
                                   : (ru ? "АВТОПРОВЕРКА ВКЛЮЧЕНА" : "AUTO-CHECK ENABLED"));
    snprintf(a->status, sizeof(a->status), "%s", a->upd_msg);
    addlog(a, a->upd_msg);
}

static void do_update_decline(App *a)
{
    g_upd_have_manifest = 0;
    int ru = a->lang != 0;
    snprintf(a->upd_msg, sizeof(a->upd_msg), ru ? "ОБНОВЛЕНИЕ ОТЛОЖЕНО" : "UPDATE DEFERRED (LATER)");
    snprintf(a->status, sizeof(a->status), "%s", a->upd_msg);
    addlog(a, a->upd_msg);
}

static void do_update_check(App *a, Canvas *c, uint32_t *back, int manual)
{
    int ru = a->lang != 0;
    if (is_off()) {
        if (manual) {
            snprintf(a->upd_msg, sizeof(a->upd_msg), ru ? "VCFG ОТКЛЮЧЕН" : "VCFG IS TURNED OFF");
            snprintf(a->status, sizeof(a->status), "%s", a->upd_msg);
        }
        return;
    }
    int dev_act = (dev_plugins_state() == 1);
    if (dev_act) {
        if (manual) {
            snprintf(a->upd_msg, sizeof(a->upd_msg), ru ? "АКТИВНЫ DEV-ПЛАГИНЫ (PUSH_PLUGINS)" : "DEV PLUGINS ACTIVE (PUSH_PLUGINS)");
            snprintf(a->status, sizeof(a->status), "%s", a->upd_msg);
            addlog(a, a->upd_msg);
        }
        return;
    }
    if (!vcfg_update_keys_configured(k_update_pk_primary, k_update_pk_next)) {
        vlog("update disabled: unconfigured public key or crypto unavailable\n");
        if (manual) {
            snprintf(a->upd_msg, sizeof(a->upd_msg), ru ? "ОБНОВЛЕНИЯ ОТКЛЮЧЕНЫ: НЕТ КЛЮЧА ПОДПИСИ" : "UPDATES DISABLED: NO SIGNING KEY");
            snprintf(a->status, sizeof(a->status), "%s", a->upd_msg);
            addlog(a, a->upd_msg);
        }
        return;
    }
    VcfgUpdateEnv env = upd_make_env(a);
    UpdUiCtx uctx = { a, c, back, -1, 0 };
    VcfgUpdateOps ops;
    memset(&ops, 0, sizeof(ops));
    if (manual) {
        a->upd_busy = 1;
        a->upd_pct = 0;
        snprintf(a->upd_msg, sizeof(a->upd_msg), ru ? "ПРОВЕРКА ОБНОВЛЕНИЙ..." : "CHECKING FOR UPDATES...");
        if (c && back) { app_draw(c, a); present(back); }
        ops.on_progress = upd_ui_progress;
        ops.progress_ud = &uctx;
    }
    int key_slot = -1;
    int rc = vcfg_update_check_remote(&env, manual ? &ops : NULL, dev_act, &g_upd_manifest, &key_slot);
    a->upd_busy = 0;
    vlog("update check manual=%d rc=%d slot=%d host=%s port=%d net_line=%d errno=%d\n", manual, rc, key_slot,
         a->update_host, a->update_port, g_vcfg_upd_net_line, g_vcfg_upd_net_errno);

    if (rc == VCFG_UPD_AVAILABLE || (rc == VCFG_UPD_AVAILABLE_ROLLED_BACK && manual)) {
        g_upd_have_manifest = 1;
        snprintf(a->upd_new_ver, sizeof(a->upd_new_ver), "%s", g_upd_manifest.version);
        a->upd_size_kb = (uint32_t)((vcfg_update_download_bytes(&g_upd_manifest) + 1023ull) / 1024ull);
        snprintf(a->upd_changelog_en, sizeof(a->upd_changelog_en), "%s", g_upd_manifest.changelog_en);
        snprintf(a->upd_changelog_ru, sizeof(a->upd_changelog_ru), "%s", g_upd_manifest.changelog_ru);
        a->upd_prompt = 1;
        snprintf(a->upd_msg, sizeof(a->upd_msg), ru ? "ДОСТУПНО ОБНОВЛЕНИЕ: %s" : "UPDATE AVAILABLE: %s", g_upd_manifest.version);
        return;
    }
    if (rc == VCFG_UPD_AVAILABLE_ROLLED_BACK) {
        // startup: the user restored the previous version away from this build - say it once, no modal
        g_upd_have_manifest = 0;
        snprintf(a->upd_msg, sizeof(a->upd_msg), "%s IS AVAILABLE AGAIN (YOU RESTORED THE PREVIOUS VERSION): TRIANGLE INSTALLS IT",
                 g_upd_manifest.version);
        addlog(a, a->upd_msg);
        return;
    }
    g_upd_have_manifest = 0;
    if (!manual && rc == VCFG_UPD_NEEDS_NEW_PKG) {
        snprintf(a->upd_msg, sizeof(a->upd_msg), "A NEWER VCFG NEEDS A NEW LAUNCHER PKG: INSTALL IT BY HAND");
        addlog(a, a->upd_msg);
        return;
    }
    if (!manual) return; // Startup check continues silently on up-to-date / timeout / unreachable.
    if (rc == VCFG_UPD_NO_UPDATE) {
        snprintf(a->upd_msg, sizeof(a->upd_msg), ru ? "ОБНОВЛЕНИЙ НЕТ" : "UP TO DATE");
    } else if (rc == VCFG_UPD_NEEDS_NEW_PKG) {
        snprintf(a->upd_msg, sizeof(a->upd_msg), ru ? "ТРЕБУЕТСЯ НОВЫЙ PKG ЛАУНЧЕРА" : "NEW LAUNCHER PKG REQUIRED");
    } else if (rc == VCFG_UPD_ERR_NO_CRYPTO || rc == VCFG_UPD_ERR_UNCONFIGURED_KEY) {
        snprintf(a->upd_msg, sizeof(a->upd_msg), ru ? "ПРОВЕРКА ПОДПИСИ НЕ НАСТРОЕНА" : "UPDATE SIGNATURE VERIFIER NOT CONFIGURED");
    } else if (rc == VCFG_UPD_ERR_BAD_SIG) {
        snprintf(a->upd_msg, sizeof(a->upd_msg), ru ? "ОШИБКА ПОДПИСИ МАНИФЕСТА" : "UPDATE REJECTED: BAD SIGNATURE");
    } else if (rc == VCFG_UPD_ERR_BAD_MANIFEST || rc == VCFG_UPD_ERR_TOO_LARGE) {
        snprintf(a->upd_msg, sizeof(a->upd_msg), "UPDATE REJECTED: BAD MANIFEST ON THE SERVER (%d)", rc);
    } else {
        snprintf(a->upd_msg, sizeof(a->upd_msg), ru ? "СЕРВЕР ОБНОВЛЕНИЙ НЕДОСТУПЕН (%d)" : "UPDATE SERVER UNREACHABLE (%d)", rc);
    }
    snprintf(a->status, sizeof(a->status), "%s", a->upd_msg);
    addlog(a, a->upd_msg);
}

static void do_update_install(App *a, Canvas *c, uint32_t *back)
{
    int ru = a->lang != 0;
    a->upd_prompt = 0;
    if (!g_upd_have_manifest) return;
    VcfgUpdateEnv env = upd_make_env(a);
    UpdUiCtx uctx = { a, c, back, -1, 0 };
    VcfgUpdateOps ops;
    memset(&ops, 0, sizeof(ops));
    ops.on_progress = upd_ui_progress;
    ops.progress_ud = &uctx;

    a->upd_busy = 1;
    a->upd_pct = 0;
    int rc = vcfg_update_apply(&env, &ops, &g_upd_manifest);
    a->upd_busy = 0;
    g_upd_have_manifest = 0;
    vlog("update apply rc=%d ver=%s\n", rc, g_upd_manifest.version);

    if (rc == VCFG_UPD_OK) {
        static const char *const clean_pfx[] = { "vcfg_ver_", "safe-", "adapt-" };
        clean_dir(CFGDIR, clean_pfx, 3, NULL);
        upd_refresh_info(a);
        a->plugin_state = plugin_state();
        plugin_reason_set("OTA_UPDATED");
        upd_write_notice(a);
        snprintf(a->upd_msg, sizeof(a->upd_msg),
                 ru ? "УСТАНОВЛЕНО %s (ПРЕДЫДУЩУЮ ВЕРСИЮ МОЖНО ВЕРНУТЬ НА 06 BETA)"
                    : "UPDATED TO %s (PREVIOUS VERSION CAN BE RESTORED ON 06 BETA)", g_upd_manifest.version);
    } else if (rc == VCFG_UPD_ERR_HASH_MISMATCH) {
        upd_refresh_info(a);
        snprintf(a->upd_msg, sizeof(a->upd_msg), ru ? "ОШИБКА SHA-256: СТАРЫЕ ПЛАГИНЫ СОХРАНЕНЫ" : "HASH MISMATCH: PREVIOUS PLUGINS KEPT");
    } else if (rc == VCFG_UPD_ERR_DISK_FULL) {
        upd_refresh_info(a);
        snprintf(a->upd_msg, sizeof(a->upd_msg), ru ? "НЕ ХВАТАЕТ МЕСТА НА ДИСКЕ" : "DISK FULL: PREVIOUS PLUGINS KEPT");
    } else {
        upd_refresh_info(a);
        snprintf(a->upd_msg, sizeof(a->upd_msg), ru ? "ОШИБКА УСТАНОВКИ (%d): ПРЕЖНЯЯ ВЕРСИЯ СОХРАНЕНА" : "UPDATE FAILED (%d): PREVIOUS PLUGINS KEPT", rc);
    }
    snprintf(a->status, sizeof(a->status), "%s", a->upd_msg);
    addlog(a, a->upd_msg);
}

// Safety net (launcher start): the live set came from an update, a verified backup exists, and a game that ran
// the new version did not reach its first frame or left a strike of this version -> offer the rollback (modal).
#define UPD_HEALTH_ACK CFGDIR "/upd_health_ack"
static char g_upd_health_key[64];   // "<version> <CUSA>" of the offer on screen, written to UPD_HEALTH_ACK on CIRCLE
static void upd_health_check(App *a)
{
    if (a->turned_off || g_dev_state == 1) return;
    VcfgUpdateEnv env = upd_make_env(a);
    VcfgUpdInfo info;
    if (!vcfg_update_get_info(&env, &info) || !info.is_updated || !info.can_rollback) return;
    static const char *ids[sizeof(a->games) / sizeof(a->games[0])];
    int n = 0;
    for (int i = 0; i < a->ngames; i++) if (a->games[i].installed) ids[n++] = a->games[i].id;
    VcfgUpdHealth h;
    if (!vcfg_update_health(CFGDIR, info.installed_ver, ids, n, &h)) return;
    snprintf(g_upd_health_key, sizeof(g_upd_health_key), "%s %s", info.installed_ver, h.first_bad);
    size_t an = 0;
    unsigned char *ack = read_all(UPD_HEALTH_ACK, &an);
    int asked = ack && an >= strlen(g_upd_health_key) && !memcmp(ack, g_upd_health_key, strlen(g_upd_health_key));
    free(ack);
    vlog("update health: version %s started %d, no frame %d, fg short %d, first bad %s, asked before %d\n",
         info.installed_ver, h.started, h.no_frame, h.fg_short, h.first_bad, asked);
    if (asked) return;
    snprintf(a->upd_changelog_en, sizeof(a->upd_changelog_en), "%s (installed by update): %s %s.%s", info.installed_ver,
             h.first_bad, h.no_frame ? "did not reach its first frame at the last start"
                                     : "stopped frame generation before 600 good frames",
             h.bad > 1 ? " Other games too." : "");
    a->upd_prompt = 2;
    plugin_reason_set("UPDATE_HEALTH_BAD");
    addlog(a, "UPDATE MAY HAVE BROKEN A GAME: CROSS RESTORES THE PREVIOUS VERSION");
}

static void do_update_health_keep(App *a)
{
    write_all(UPD_HEALTH_ACK, g_upd_health_key, strlen(g_upd_health_key));
    snprintf(a->upd_msg, sizeof(a->upd_msg), "KEPT %s. THE PREVIOUS VERSION STAYS ON 06 BETA (CIRCLE)", a->upd_cur_ver);
    snprintf(a->status, sizeof(a->status), "%s", a->upd_msg);
    addlog(a, a->upd_msg);
}

static void do_update_rollback(App *a)
{
    int ru = a->lang != 0;
    if (is_off()) {
        snprintf(a->upd_msg, sizeof(a->upd_msg), "VCFG IS TURNED OFF: NOTHING TO RESTORE");
        snprintf(a->status, sizeof(a->status), "%s", a->upd_msg);
        return;
    }
    VcfgUpdateEnv env = upd_make_env(a);
    char restored[32] = "";
    int rc = vcfg_update_rollback(&env, NULL, restored, sizeof(restored));
    vlog("update rollback rc=%d ver=%s\n", rc, restored);
    upd_refresh_info(a);
    if (rc == VCFG_UPD_OK) {
        static const char *const clean_pfx[] = { "vcfg_ver_", "safe-", "adapt-" };
        clean_dir(CFGDIR, clean_pfx, 3, NULL);
        a->plugin_state = plugin_state();
        plugin_reason_set("ROLLBACK_USER");
        upd_write_notice(a);
        snprintf(a->upd_msg, sizeof(a->upd_msg),
                 ru ? "ВОЗВРАЩЕНА ПРЕДЫДУЩАЯ ВЕРСИЯ: %s"
                    : "RESTORED PREVIOUS VERSION: %s", restored[0] ? restored : a->upd_cur_ver);
    } else if (rc == VCFG_UPD_ERR_NO_PREVIOUS) {
        snprintf(a->upd_msg, sizeof(a->upd_msg), ru ? "НЕТ СОХРАНЕННОЙ ПРЕДЫДУЩЕЙ ВЕРСИИ" : "NO PREVIOUS VERSION AVAILABLE");
    } else if (rc == VCFG_UPD_ERR_BACKUP_BAD) {
        snprintf(a->upd_msg, sizeof(a->upd_msg),
                 "PREVIOUS VERSION IS DAMAGED (HASH MISMATCH): NOT RESTORED. CROSS ON 04 PLUGIN INSTALLS THE PKG SET");
    } else {
        snprintf(a->upd_msg, sizeof(a->upd_msg), ru ? "ОШИБКА ВОССТАНОВЛЕНИЯ (%d)" : "RESTORE FAILED (%d)", rc);
    }
    snprintf(a->status, sizeof(a->status), "%s", a->upd_msg);
    addlog(a, a->upd_msg);
}
#endif

static void launcher_recover_hz_live(void)
{
    if (!file_exists(CFGDIR "/hz_live")) return;
    size_t hlen = 0;
    unsigned char *hbuf = read_all(CFGDIR "/hz_live", &hlen);
    VoHzLiveFile hlf;
    int have_hlf = hbuf && vo_hz_live_parse(hbuf, hlen, &hlf);
    free(hbuf);
    const VoModeHfr *saved_ptr = (have_hlf && hlf.has_saved && vo_mode_valid(&hlf.saved_mode)) ? &hlf.saved_mode : NULL;

    typedef int32_t (*VoGetCurFn)(uint64_t, VoModeHfr *);
    typedef int32_t (*AvsInitFn)(void);
    typedef int32_t (*AvsChg3Fn)(uint64_t, const void *, const uint32_t *, const VoModeHfr *, const uint32_t *, const void *, uint64_t);

    VoModeHfr cur;
    memset(&cur, 0xff, sizeof(cur));
    cur.size = (uint32_t)sizeof(cur);
    VoGetCurFn f_getcur = NULL;
    int32_t grc = -1;
    int vo = (int)sceKernelLoadStartModule("/system/common/lib/libSceVideoOut.sprx", 0, NULL, 0, NULL, NULL);
    if (vo > 0) {
        void *p = NULL;
        if (sceKernelDlsym(vo, "sceVideoOutGetCurrentOutputMode_", &p) == 0 && p) {
            f_getcur = (VoGetCurFn)p;
            grc = f_getcur(0x7000, &cur);
        }
    }
    int cur_hz = (grc == 0) ? vo_hz_from_code(cur.refresh_rate) : -1;
    if (cur_hz > 0 && cur_hz <= 60) {
        vlog("hz_live: output already %d Hz (ref=%llu res=%llu), cleared stale marker without mode switch\n",
             cur_hz, (unsigned long long)cur.refresh_rate, (unsigned long long)cur.resolution);
        remove(CFGDIR "/hz_live");
        return;
    }
    if (cur_hz < 0) {   /* the system itself goes back to 60 Hz when a game leaves the screen: never switch blind */
        vlog("hz_live: output status unreadable (grc=0x%08x), no mode switch, marker kept\n", (unsigned)grc);
        return;
    }

    int32_t rc1 = -1, rc2 = -1, grc2 = -1;
    int after_hz = -1;
    int av = (int)sceKernelLoadStartModule("/system/common/lib/libSceAvSetting.sprx", 0, NULL, 0, NULL, NULL);
    if (av > 0) {
        void *f_init = NULL, *f_chg3 = NULL;
        if (sceKernelDlsym(av, "sceAvSettingInit", &f_init) == 0 && f_init) ((AvsInitFn)f_init)();
        if (sceKernelDlsym(av, "sceAvSettingChangeOutputMode3", &f_chg3) == 0 && f_chg3) {
            VoModeHfr rev, anym;
            memset(&anym, 0xff, sizeof(anym));
            anym.size = (uint32_t)sizeof(anym);
            /* The live mode (it read as > 60 Hz) with the refresh set to 60 Hz wins: the launcher does not know the
               EDID crc, so it cannot tell whether the marker's stored mode belongs to the display connected now. The
               marker's mode is the fallback only when the live descriptor is not usable. */
            const VoModeHfr *live_ptr = (grc == 0 && vo_mode_valid(&cur)) ? &cur : NULL;
            vo_mode_build_revert60(&rev, live_ptr ? NULL : saved_ptr, live_ptr);
            rc1 = ((AvsChg3Fn)f_chg3)(0x7000, NULL, NULL, &rev, NULL, NULL, 0x8000);
            rc2 = ((AvsChg3Fn)f_chg3)(0x7000, NULL, NULL, &anym, NULL, NULL, 0);
        }
    }
    VoModeHfr after;
    memset(&after, 0xff, sizeof(after));
    after.size = (uint32_t)sizeof(after);
    if (f_getcur) {
        grc2 = f_getcur(0x7000, &after);
        after_hz = (grc2 == 0) ? vo_hz_from_code(after.refresh_rate) : -1;
        for (int wp = 0; rc1 == 0 && after_hz > 60 && wp < 5; wp++) {
            sceKernelUsleep(10000);
            memset(&after, 0xff, sizeof(after));
            after.size = (uint32_t)sizeof(after);
            grc2 = f_getcur(0x7000, &after);
            after_hz = (grc2 == 0) ? vo_hz_from_code(after.refresh_rate) : -1;
        }
    }
    vlog("hz_live: revert pre_hz=%d rc1=0x%08x rc2=0x%08x post_grc=0x%08x post_hz=%d ref=%llu res=%llu saved=%d\n",
         cur_hz, (unsigned)rc1, (unsigned)rc2, (unsigned)grc2, after_hz,
         (unsigned long long)after.refresh_rate, (unsigned long long)after.resolution, saved_ptr != NULL);
    if (rc1 == 0 && grc2 == 0 && after_hz > 0 && after_hz <= 60) {
        remove(CFGDIR "/hz_live");
        vlog("hz_live: confirmed %d Hz output, marker removed\n", after_hz);
    } else {
        vlog("hz_live: revert not confirmed as <=60 Hz, keeping marker for retry\n");
    }
}

static uint64_t dirty_since = 0;
int main(void)
{
    sceKernelMkdir(CFGDIR, 0777);
    g_log = fopen("/data/vcfg_launcher.log", "w");
    vlog("VCFG launcher start\n");
    static Fonts fonts; static App app; App *a = &app; a->f = &fonts; snprintf(a->version, sizeof(a->version), "%s", VCFG_VERSION);
    snprintf(g_plugin_ver, sizeof(g_plugin_ver), "%s", VCFG_VERSION);
    {
        int32_t sys_lang = ORBIS_SYSTEM_PARAM_LANG_ENGLISH_US;
        if (sceSystemServiceParamGetInt(ORBIS_SYSTEM_SERVICE_PARAM_ID_LANG, &sys_lang) == 0 &&
            sys_lang == ORBIS_SYSTEM_PARAM_LANG_RUSSIAN) {
            a->lang = 0;   /* English only: the rest of the UI has no Russian */
        }
    }
    Arena arena = { malloc(24 << 20), 24 << 20, 0 };
    uint8_t *disp = font_file("InterDisplay-Medium.ttf"), *text = font_file("Inter-Medium.ttf"), *mono = font_file("JetBrainsMono-Medium.ttf");
    if (!arena.base || !disp || !text || !mono || !face_init(&fonts.logo, disp, 124, &arena) || !face_init(&fonts.title, text, 37, &arena) ||
        !face_init(&fonts.mono, mono, 25, &arena) || !face_init(&fonts.num, disp, 80, &arena) || !face_init(&fonts.big, disp, 150, &arena)) {
        vlog("init failed\n"); quit();
    }
    struct jailbreak_backup jb; memset(&jb, 0, sizeof(jb));
    int jrc = sys_sdk_jailbreak(&jb);           // fonts are loaded already: /app0 is not reachable while jailbroken
    vlog("jailbreak rc=%d\n", jrc);
    // The scan, an install and the start-up network calls take seconds: the screen says so instead of staying black.
    if (!video_init()) startup_splash(&fonts);
    launcher_recover_hz_live();
    get_anon_console_id(a->console_id, sizeof(a->console_id));
    for (char *p = a->console_id; *p; p++) if (*p >= 'a' && *p <= 'f') *p = (char)(*p - 32);
    vlog("VCFG ID: %s\n", a->console_id);
    for (int i = 0; i < NSUP; i++) {
        Game *g = &a->games[a->ngames++]; memset(g, 0, sizeof(*g));
        snprintf(g->id, sizeof(g->id), "%s", k_sup[i].id); g->engine = k_sup[i].engine; g->def_buf = auto_2buf(k_sup[i].id) ? BUF_2BUF : BUF_STD; g->testing = k_sup[i].testing;
        load_meta(g);
        if (!g->installed) a->ngames--;
    }
    // Every installed CUSAxxxxx game (internal, external HDD, or disc appmeta) is discovered and mapped explicitly by section.
    static const char *const k_extra_meta[] = { "/user/appmeta", "/user/appmeta/external" };
    for (int r = 0; r < NROOT + 2; r++) {
    char ap[64];
    if (r < NROOT) snprintf(ap, sizeof(ap), "%s/user/app", k_roots[r]);
    else snprintf(ap, sizeof(ap), "%s", k_extra_meta[r - NROOT]);
    DIR *dir = opendir(ap);
    ScanRoot dummy_sr; memset(&dummy_sr, 0, sizeof(dummy_sr));
    ScanRoot *sr = (r < NROOT) ? &g_scan[r] : &dummy_sr;
    if (dir) {
        struct dirent *e;
        sr->listed = 1;
        while ((e = readdir(dir))) {
            if (!is_cusa_id(e->d_name)) continue;
            sr->found++;
            seen_add(e->d_name);
            int known = 0; for (int i = 0; i < a->ngames; i++) if (!strcmp(a->games[i].id, e->d_name)) known = 1;
            if (known) { sr->known++; continue; }
            if (a->ngames >= (int)(sizeof(a->games) / sizeof(a->games[0]))) { sr->full++; continue; }   // counted, shown in the report
            Game *g = &a->games[a->ngames++]; memset(g, 0, sizeof(*g));
            snprintf(g->id, sizeof(g->id), "%s", e->d_name);
            const Supported *sup = sup_for_title(e->d_name);
            g->engine = sup ? sup->engine : (auto_alt(e->d_name) ? ENGINE_CLASSIC_ALT : ENGINE_CLASSIC);
            g->def_buf = auto_2buf(e->d_name) ? BUF_2BUF : BUF_STD;
            g->testing = sup ? sup->testing : 0;
            g->experimental = sup ? 0 : 1;
            load_meta(g);
            if (!g->installed) { a->ngames--; sr->not_installed++; } else sr->added++;
        }
        closedir(dir);
    } else { sr->err = errno; vlog("cannot list %s (errno %d)\n", ap, sr->err); }
    if (r == 0 || r >= NROOT) seen_listing(r == 0 ? 0 : r - NROOT + 1, sr->listed, sr->err);
    if (sr->listed)
        vlog("scan %s: CUSA folders %d, new %d, already listed %d, not installed %d, list full %d\n", ap, sr->found, sr->added,
             sr->known, sr->not_installed, sr->full);
    }
    layout_snapshot();
    if (jrc == 0) vlog("unjailbreak rc=%d\n", sys_sdk_unjailbreak(&jb));
    // Hide games that are not installed. A title's section stays in plugins.ini until the scan confirms the title
    // uninstalled (seen_gone); a table title gets a new one only while that is not confirmed.
    { int k = 0; for (int i = 0; i < a->ngames; i++) if (a->games[i].installed) a->games[k++] = a->games[i]; a->ngames = k; }
    // Installed games first, keep the table order otherwise.
#define RANK(g) ((g).installed * 2 + !(g).experimental)   // verified first, installed first
    for (int i = 1; i < a->ngames; i++) for (int j = i; j > 0 && RANK(a->games[j]) > RANK(a->games[j - 1]); j--) {
        Game t = a->games[j]; a->games[j] = a->games[j - 1]; a->games[j - 1] = t;
    }
    sync_bb_kit(a);
#if defined(VCFG_ENABLE_SELF_UPDATE) && VCFG_ENABLE_SELF_UPDATE
    upd_startup_recover(a);
#endif
    load_settings(a);
    a->debug_log = file_exists(CFGDIR "/debug_log");
    g_exp_written = exp_sig(a);
    build_map(a);
    a->plugin_state = plugin_state();
    // diagnostics only (rollback beta18 -> beta17 seen in the field): plugin_state's own answer and OTA line (one
    // hashing of the live plugins, inside plugin_state), the dev_plugins marker always named
    vlog("plugin_state=%d dev=%d dev_plugins=%s package=%s; %s\n", a->plugin_state, g_dev_state,
         g_dev_other ? "removed (for another package)" : path_state(DEVFILE) > 0 ? "present" : "absent",
         VCFG_VERSION, g_upd_diag);
    {   // the build number of this package, for the PC's push; then what became of a pushed set
        char bn[32]; int bl = snprintf(bn, sizeof(bn), "%lld\n", (long long)VCFG_BUILD_EPOCH);
        write_all(BUILDFILE, bn, (size_t)bl);
        int dev = g_dev_state;      // the state plugin_state() decided on above: one check, one decision
        if (a->plugin_state == 4) { addlog(a, "PLUGINS COULD NOT BE CHECKED (READ ERROR): NOTHING IS CHANGED"); vlog("plugins unchecked, dev %d\n", dev); }
        else if (dev == 1) { addlog(a, "PLUGINS PUSHED FROM THE PC ARE KEPT (EVERY FILE MATCHES THE PUSH)"); vlog("dev plugins kept\n"); }
        else if (dev == -1) { addlog(a, "PUSHED PLUGINS DO NOT MATCH THEIR LIST: THE PACKAGE'S OWN ARE INSTALLED"); vlog("dev plugins damaged\n"); }
        else if (g_dev_other) { addlog(a, "PUSHED PLUGINS WERE FOR ANOTHER PACKAGE: THE PACKAGE'S OWN ARE INSTALLED"); vlog("dev plugins of another build\n"); }
    }
    a->turned_off = is_off();
    plugin_reason_set(plugin_reason_of(a->turned_off, a->plugin_state, g_dev_state, g_dev_other));
    if (a->turned_off) {
        snprintf(a->status, sizeof(a->status), "VCFG IS TURNED OFF - PRESS CROSS ON 04 PLUGIN TO ENABLE");
        addlog(a, "VCFG IS TURNED OFF. CROSS TURNS IT ON.");
    } else if (a->plugin_state == 4) {
        snprintf(a->status, sizeof(a->status), "PLUGINS NOT CHECKED (READ ERROR) - OPEN THE APP AGAIN BEFORE PLAYING");
    } else if (a->plugin_state == 3) {
        addlog(a, "PLUGINS.INI REPAIRED, PUSHED PLUGINS KEPT");
        do_ini(a, 1);
        a->plugin_state = plugin_state();
    } else if (a->plugin_state != 1) {
        addlog(a, a->plugin_state ? "UPDATING PLUGINS" : "INSTALLING PLUGINS");
        do_install(a);
        load_settings(a);
    } else {
        remap_if_changed(a);
    }
    check_auto_send_crashes(a);
    send_pending_sessions(a);

    if (video_init()) { vlog("video init failed\n"); quit(); }
    int uid = 0; sceUserServiceInitialize(NULL); sceUserServiceGetInitialUser(&uid); g_uid = uid;
    scePadInit(); int pad = scePadOpen(uid, 0, 0, NULL);
    vlog("pad=%d\n", pad);   // never the user number: it is private (docs/telemetry/session-v1.md "Never sent")

    uint32_t *back = malloc((size_t)W * H * 4); Canvas c = { back, W, H, W };
    if (!back) { vlog("no memory for the screen buffer, %d games listed\n", a->ngames); quit(); }
#if defined(VCFG_ENABLE_SELF_UPDATE) && VCFG_ENABLE_SELF_UPDATE
    if (!vcfg_update_keys_configured(k_update_pk_primary, k_update_pk_next)) {
        vlog("update startup disabled: unconfigured public key or crypto unavailable\n");
    } else if (!a->turned_off && !a->update_never_check && g_dev_state != 1) {
        do_update_check(a, &c, back, 0);
    }
    if (!a->upd_prompt) upd_health_check(a);   // safety net after an update (offers the rollback, never silent)
    upd_write_notice(a);
#endif
    // OpenOrbis SystemService.h declares void sceSystemServiceGetStatus() with no struct; use zeroed 256 B buffer.
    typedef struct {
        int32_t eventNum;
        uint8_t isSystemUiOverlaid;
        uint8_t isInBackgroundExecution;
        uint8_t isCpuMode7CpuNormal;
        uint8_t isGameLiveStreamingOnAir;
        uint8_t isOutOfVrPlayArea;
        uint8_t reserved[247];
    } VcfgSysServiceStatus;
    typedef int32_t (*GetSysStatusFn)(VcfgSysServiceStatus *);
    GetSysStatusFn fn_sys_status = NULL;
    {
        int sm = sceKernelLoadStartModule("/system/common/lib/libSceSystemService.sprx", 0, NULL, 0, NULL, NULL);
        if (sm >= 0) sceKernelDlsym(sm, "sceSystemServiceGetStatus", (void **)&fn_sys_status);
    }
    uint32_t prev = 0; uint64_t hold_t = 0; int redraw = 1;
    dirty_since = 0;
    for (;;) {
        OrbisPadData d; memset(&d, 0, sizeof(d));
        uint32_t btn = (pad >= 0 && scePadReadState(pad, &d) == 0 && d.connected) ? d.buttons : 0;
        uint32_t edge = btn & ~prev;
        uint64_t now = sceKernelGetProcessTime();
        uint32_t dirs = btn & (PAD_UP | PAD_DOWN | PAD_LEFT | PAD_RIGHT);
        if (edge & dirs) hold_t = now + 380000;
        else if (dirs && now > hold_t) { edge |= dirs; hold_t = now + 110000; }   // key repeat
        prev = btn;
        if (app_pad(a, btn)) redraw = 1;   // hotkey recording needs the held buttons, not only the presses
        if (edge) {
            int act = app_input(a, edge); redraw = 1;
            if (a->dirty) dirty_since = now;
            if (act == ACT_INSTALL) { do_install(a); a->dirty = 0; dirty_since = 0; }
            else if (act == ACT_REMOVE || act == ACT_CLEAN) { do_clean(a); a->dirty = 0; dirty_since = 0; }
            else if (act == ACT_DEBUG) do_debug_toggle(a);
            else if (act == ACT_TELEMETRY_TOGGLE) do_telemetry_toggle(a);
            else if (act == ACT_REPORT) do_report(a);
            else if (act == ACT_RESET_DEV) { do_reset_dev(a); a->dirty = 0; dirty_since = 0; }
            else if (act == ACT_APPLY_ADVICE) { do_apply_advice(a); a->dirty = 0; dirty_since = 0; }
            else if (act == ACT_RETRY_GAME) do_retry_game(a);
            else if (act == ACT_SAVE) { save_settings(a); remap_if_changed(a); a->dirty = 0; dirty_since = 0; }
            else if (act == ACT_LAUNCH) { a->dirty = 0; dirty_since = 0; do_launch_game(a, &c, back); }
            else if (act == ACT_BETA_SEND) do_beta_send(a, &c, back);
            else if (act == ACT_FG_PATH_CYCLE) do_fg_path_cycle(a);
#if defined(VCFG_ENABLE_SELF_UPDATE) && VCFG_ENABLE_SELF_UPDATE
            else if (act == ACT_UPDATE_HEALTH_KEEP) do_update_health_keep(a);
#endif
#if defined(VCFG_ENABLE_SELF_UPDATE) && VCFG_ENABLE_SELF_UPDATE
            else if (act == ACT_UPDATE_CHECK) do_update_check(a, &c, back, 1);
            else if (act == ACT_UPDATE_INSTALL) do_update_install(a, &c, back);
            else if (act == ACT_UPDATE_DECLINE) do_update_decline(a);
            else if (act == ACT_UPDATE_NEVER) do_update_set_never(a, 1);
            else if (act == ACT_UPDATE_TOGGLE_NEVER) do_update_set_never(a, !a->update_never_check);
            else if (act == ACT_UPDATE_ROLLBACK) do_update_rollback(a);
#endif
            else if (act == ACT_SAVE_EXIT) {
                if (!is_off()) { save_settings(a); remap_if_changed(a); }
                a->dirty = 0; dirty_since = 0;
                if (!g_write_failed) snprintf(a->status, sizeof(a->status), "SAVED. START A GAME, HOLD THE MENU HOTKEY FOR 3 S.");
                app_draw(&c, a); present(back); sceKernelUsleep(900000); quit();
            }
        }
        if (a->dirty && !a->rec) {
            int flush_now = 0;
            if (fn_sys_status) {
                VcfgSysServiceStatus st;
                memset(&st, 0, sizeof(st));
                if (fn_sys_status(&st) == 0 && (st.isSystemUiOverlaid || st.isInBackgroundExecution))
                    flush_now = 1;
            }
            if (!dirty_since) dirty_since = now;
            if (flush_now || now >= dirty_since + 450000ULL) {
                if (!is_off()) { save_settings(a); remap_if_changed(a); }
                a->dirty = 0;
                dirty_since = 0;
            }
        }
        if (redraw) { app_draw(&c, a); present(back); redraw = 0; }
        else sceKernelUsleep(16000);
    }
}
