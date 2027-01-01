// slow_file.h - a file call of ours that took half a second or more, by its name, in the log. The game's disk queue is long while it loads, and a create, a
// truncate or an unlink waits behind it: 5.8 s in the first flip of CUSA10213, 7.9 s for one unlink in play, and when it is the game's flip thread that waits,
// the picture stands still (RAWSUB SLOW own). No lock: two at once may lose one. The worst one since the last line is kept.
#pragma once
#define SF_US 500000ull
static struct { const char *volatile what; volatile uint32_t ms, flip; } g_sf;
static uint64_t sf_begin(void) { return sceKernelGetProcessTime(); }
static void sf_end(const char *what, uint64_t t0, uint32_t flip)
{
    const uint64_t dt = sceKernelGetProcessTime() - t0;
    if (dt < SF_US || dt / 1000ull <= __atomic_load_n(&g_sf.ms, __ATOMIC_RELAXED)) return;
    g_sf.what = what; g_sf.flip = flip;
    __atomic_store_n(&g_sf.ms, (uint32_t)(dt / 1000ull), __ATOMIC_RELEASE);
}
#define SLOW_FILE(what, call) do { const uint64_t sf_t0 = sf_begin(); call; sf_end((what), sf_t0, g_flips + g_vo_submit_flips); } while (0)
