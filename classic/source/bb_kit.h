// BB KIT: the files the app copies from its package to /data/bb_probe (the pool of memory, the search for game vectors, the notes for them).
// The package of 2.38-beta3 went out without them: a new player got no pool and no vectors, and an update over the air brings only the
// plugins. So the plugin has a copy and writes it where the folder never got one. Whoever took out single files keeps it that way.
// plugin_load, raw kernel calls only, before the first file is read.
#pragma once
#include "bb_kit_data.h"
static int g_bb_kit_done;   // files written in this start, negative: that many could not be written
static int bb_kit_there(const char *path)
{
    const int fd = sceKernelOpen(path, 0 /*O_RDONLY*/, 0);
    if (fd < 0) return 0;
    sceKernelClose(fd);
    return 1;
}
static void bb_kit_restore(void)
{
    if (bb_kit_there(LOG_DIR "/netpool") || bb_kit_there(LOG_DIR "/gv_scan")) return;
    sceKernelMkdir(LOG_DIR, 0777);
    int ok = 0, bad = 0;
    for (unsigned i = 0; i < sizeof(k_bb_kit) / sizeof(k_bb_kit[0]) && !bad; i++) {   // one that fails ends it: the two last ones are missing then, and the next start tries again
        char p[96];
        snprintf(p, sizeof(p), LOG_DIR "/%s", k_bb_kit[i].name);
        if (bb_kit_there(p)) continue;
        const int fd = sceKernelOpen(p, 0x601 /*O_WRONLY|O_CREAT|O_TRUNC*/, 0666);
        const int good = fd >= 0 && sceKernelWrite(fd, k_bb_kit[i].data, k_bb_kit[i].size) == (ssize_t)k_bb_kit[i].size;
        if (fd >= 0) sceKernelClose(fd);
        if (good) ok++;
        else { bad++; if (fd >= 0) sceKernelUnlink(p); }
    }
    g_bb_kit_done = bad ? -bad : ok;
}
