// New Year theme (season.h): colours of the in-game menu and one small fir in its header. Included once, by vov.c, behind k_rgb.
// Still: it is drawn when the menu is drawn, that is when its content changes, into the same bitmap. The FPS counter keeps its own colours.
#pragma once
static const uint32_t ny_menu_rgb[C_N] = { 0, 0xf4f9fd /* snow */, 0x0c2a20 /* fir, almost black */, 0xf4c551 /* gold */, 0xf0625f /* red */, 0x4fb587 /* green */, 0x54657e, 0xdbe8f4 /* ice */ };
static const uint32_t *const ny_plain_rgb = k_rgb;
static const uint32_t *ny_rgb = k_rgb;
#define k_rgb ny_rgb
static uint32_t ny_ink(int fg, int bg)   // the colour of a text: red and green words on snow are darker than the red and green plates
{
    if (k_rgb == ny_menu_rgb && (bg == C_CREAM || bg == C_SEL)) { if (fg == C_RED) return 0xa91c28; if (fg == C_BLUE) return 0x17633f; }
    return k_rgb[fg];
}
#define NY_FIR(c, x, y) do {   /* 56 x 64: a fir of 7 x 8 squares in the menu's own colours, below the mark */ \
        static const char f[8][8] = { "...r...", "...#...", "..###..", "..##o..", ".#####.", ".#r###.", "#####o#", "...=..." }; \
        for (int j = 0; j < 8; j++) for (int i = 0; i < 7; i++) if (f[j][i] != '.') \
            rect(c, (x) + i * 8, (y) + j * 8, 8, 8, f[j][i] == '#' ? C_BLUE : f[j][i] == '=' ? C_INK : f[j][i] == 'o' ? C_CREAM : C_RED); \
    } while (0)
