// The New Year look of ONE release (2.38-beta5): colours and decoration of the app and of the in-game menu, snow in the app. Nothing else asks for it.
// Switch it off: VCFG_NEW_YEAR 0. Every picture is then the one from before the theme and no code of it is compiled.
// Delete it: remove this file, overlay/newyear_menu.h, launcher/src/newyear.h, launcher/src/newyear_snow.h, launcher/src/newyear_loop.h, tools/tests/test_new_year.py,
// and every "#if VCFG_NEW_YEAR ... #endif" with the include of season.h (grep VCFG_NEW_YEAR: app.c, main.c, vov.c; an #else part is the old line and stays).
#pragma once
#ifndef VCFG_NEW_YEAR
#define VCFG_NEW_YEAR 1
#endif
