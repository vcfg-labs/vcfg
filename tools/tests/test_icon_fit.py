"""launcher/src/icon_fit.h: icons are kept small, so a big game library fits into the app's memory (public issue #54)."""
import subprocess
import tempfile
from pathlib import Path

import host_cc

ROOT = Path(__file__).resolve().parents[2]
SRC = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "icon_fit.h"
static unsigned char *flat(int w, int h, int v) { unsigned char *p = malloc((size_t)w * h * 4); memset(p, v, (size_t)w * h * 4); return p; }
static void size(int w, int h, int ew, int eh)
{
    unsigned char *p = icon_fit(flat(w, h, 77), &w, &h, 256);
    assert(w == ew && h == eh);
    for (int i = 0; i < w * h * 4; i++) assert(p[i] == 77);
    free(p);
}
int main(void)
{
    size(512, 512, 256, 256); size(1500, 1500, 256, 256); size(257, 257, 256, 256);
    size(1920, 1080, 256, 144); size(1080, 1920, 144, 256); size(4000, 3, 256, 1);
    int w = 256, h = 200; unsigned char *a = flat(w, h, 5), *b = icon_fit(a, &w, &h, 256);
    assert(a == b && w == 256 && h == 200); free(b);
    w = h = 512; a = flat(w, h, 0);
    for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) { a[(y * w + x) * 4] = x < 256 ? 200 : 0; a[(y * w + x) * 4 + 3] = (x & 1) ? 255 : 0; }
    a = icon_fit(a, &w, &h, 256);
    assert(a[127 * 4] == 200 && a[128 * 4] == 0 && a[3] == 128);   /* edges stay, pairs are averaged, channels stay apart */
    free(a);
    assert(icon_fit(NULL, &w, &h, 256) == NULL);
    size_t held = 0;
    for (int i = 0; i < 512; i++) {   /* a full list of 512x512 icons */
        w = h = 512; free(icon_fit(flat(w, h, 1), &w, &h, icon_side(held)));
        assert(w == (i < 96 ? 512 : 256)); held += (size_t)w * h * 4;
    }
    assert(held == (96u + 416u / 4) << 20);
    held = 0;
    int kept = 0;
    for (int i = 0; i < 1000; i++) {   /* more icons than the budget: the rest is freed and gets the placeholder */
        w = h = 512; unsigned char *p = icon_take(flat(w, h, 1), &w, &h, &held);
        assert((p != NULL) == (i < 512) && held <= ICON_MAX_BYTES); kept += p != NULL; free(p);
        assert(icon_room(held) == (i < 511));
    }
    assert(kept == 512 && held == ICON_MAX_BYTES);
    held = ICON_MAX_BYTES - 1000; w = h = 16; a = icon_take(flat(w, h, 1), &w, &h, &held);
    assert(!a && held == ICON_MAX_BYTES - 1000);
    assert(icon_take(NULL, &w, &h, &held) == NULL);
    puts("ok");
}
'''


def main():
    with tempfile.TemporaryDirectory() as d:
        c, exe = Path(d) / "t.c", Path(d) / "t"
        c.write_text(SRC)
        subprocess.run(host_cc.cmd("-std=c11", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
                                   f"-I{ROOT / 'launcher/src'}", str(c), "-o", str(exe), cc=host_cc.find("cc", "gcc", "clang")), check=True)
        subprocess.run([str(exe)], check=True)
    main_c = (ROOT / "launcher/src/main.c").read_text(encoding="utf-8")
    load = main_c.index("stbi_load(p, &w, &h, &ch, 4)")
    assert "icon_take(img, &w, &h, &icon_held)" in main_c[load:load + 300], "the launcher keeps the full size icon"


if __name__ == "__main__":
    main()
