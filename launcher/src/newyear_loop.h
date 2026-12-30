// New Year theme (overlay/season.h): when the snow of newyear_snow.h is drawn and shown. Included once, by main.c, in front of present().
// The app is as before: it draws when something has changed. In between its loop slept 16 ms a turn; now some of these turns are a step of the snow:
//     step (draw, flip, wait for the flip: at most one frame) - sleep 8 ms - sleep 16 ms - step ...     30 steps a second at 60 Hz
// Buttons are read before each of the three, so an input waits for 17 ms at most, as before. A step starts 24 ms after the last flip, in the middle
// of a frame: it is never late by a hair. When a step ends its flip has been seen, so nothing is on its way when the app draws a new picture.
// Work of the app (saving, installing, sending, starting a game) runs inside a turn of the loop: no snow then, and present() without flakes.
// A call that fails, or a flip that is not seen in 100 ms: ny_off, no step ever again, one last clean picture.
#pragma once
#include "newyear_snow.h"

static NySnow g_ny;
static int ny_off, ny_started, ny_flakes, ny_phase;

static void ny_flakes_on(int dark)   // the loop is about to draw and present the finished picture
{
    if (ny_off) return;
    if (!ny_started) { ny_start(&g_ny); ny_started = 1; }
    g_ny.dark = dark != 0; ny_flakes = 1;
}
static void ny_presented(const uint32_t *px)   // in present(): the whole picture is in g_fb[g_cur], not shown yet
{
    if (ny_flakes) ny_full(&g_ny, g_fb[g_cur], px, g_cur, g_ny.dark);
    ny_flakes = 0; ny_phase = 1;
    g_ny.row = 0;   // the other buffer has an older picture
}
static int ny_turn(const uint32_t *px, int *redraw)   // 1 = this turn is done, 0 = the loop sleeps its 16 ms
{
    if (ny_off || !ny_started) return 0;
    if (ny_band(&g_ny, g_fb[g_cur], px, g_cur)) return 0;
    if (ny_phase == 1) { ny_phase = 2; sceKernelUsleep(8000); return 1; }
    if (ny_phase == 2) { ny_phase = 0; return 0; }
    ny_phase = 1;
    ny_step(&g_ny, g_fb[g_cur], px, g_cur);
    OrbisKernelEvent ev; int n = 0; OrbisKernelUseconds none = 0, to = 100000;
    for (int i = 0; i < 4 && sceKernelWaitEqueue(g_q, &ev, 1, &n, &none) == 0 && n > 0; i++) n = 0;   // events of older flips
    n = 0;
    if (sceVideoOutSubmitFlip(g_vo, g_cur, 1, 0) < 0) { ny_off = 1; *redraw = 1; return 1; }          // the buffer is still ours
    if (sceKernelWaitEqueue(g_q, &ev, 1, &n, &to) != 0 || n < 1) { ny_off = 1; *redraw = 1; }
    g_cur ^= 1;
    return 1;
}
