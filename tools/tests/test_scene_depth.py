#!/usr/bin/env python3
"""One rule for the depth of the scene (pm4scan.h pm4_picture, gv.c z_pick / z_shown, pm4scan.c pm4_rank): a target of another shape than a picture never wins
over one of that shape, however many draws it has. The real gv.c and pm4scan.c with made tables; the first frame is the one a console told of CUSA00512, whose
scene is 1920x817 beside a shadow map of 1440x1440 with 100 times its draws.
  - the target that is taken, the one the log names, and the one the camera search counts by, each with and without a known rectangle of the scene;
  - scaled scenes stay (1600x900, 1440x810, 1742x980), and a frame that has only shadow maps gives none;
  - a wrong one in use gives way to the first right one, a right one still waits for the second scan.
Each piece is taken out once: the test has to see it."""
import contextlib
import io
import pathlib
import shutil

import test_scene_size as S

OUT = S.OUT / "depth"
MAIN = r"""
static row_t dz(uint64_t base, uint32_t w, uint32_t h, uint32_t draws) { row_t r = { 0 }; r.base = base; r.depth = 1; r.fmt = 3; r.num = 7; r.tile = 5; r.w = (uint16_t)w; r.h = (uint16_t)h;
    r.pitch = (uint16_t)w; r.ah = (uint16_t)((h + 31u) & ~31u); r.bpp = 4; r.flags = PM4RT_SAMPLED; r.draws = r.z = draws; r.last = draws; r.ps = 8; return r; }
#define SCENE 0x0a04af0000ull
#define SHADOW 0x0a08a00000ull
#define HELPER 0x0a0c000000ull
#define RECT(w, h) do { g_sr.xy = (1920u - (w)) / 2u << 16 | (1080u - (h)) / 2u; g_sr.wh = (uint32_t)(w) << 16 | (h); g_sr.st = SR_SET; } while (0)
static void put(uint64_t base, uint32_t w, uint32_t h, uint32_t draws) { row_t r = dz(base, w, h, draws); one_row(&r, 2000u); }
static uint64_t shown(void)    // what the summary of a scan names
{
    const int i = z_shown(&g_scan);
    return i < 0 ? 0 : g_scan.rt[i].base;
}
static uint64_t cam(void)      // the depth the camera search counts by
{
    g_scan.cam_on = 1;
    pm4_rank(&g_scan, 1920u, 1080u);
    return g_scan.cam_main_ok ? g_scan.cam_main_base : 0;
}
static uint64_t pick(void) { const int i = z_pick(&g_scan); return i < 0 ? 0 : g_scan.rt[i].base; }
static void fresh(void) { start("CUSA00001\n"); memset(&g_sr, 0, sizeof(g_sr)); g_taa_depth = 0; frame_new(900u, 40u); }
int main(int argc, char **argv)
{
    snprintf(g_bb_dir, sizeof(g_bb_dir), "%s", argv[1]);
    static const uint16_t size[7][2] = { { 1920, 817 }, { 1920, 1080 }, { 1600, 900 }, { 1440, 810 }, { 1742, 980 }, { 1280, 720 }, { 960, 1080 } };
    static const uint16_t map[3][2] = { { 1440, 1440 }, { 2048, 2048 }, { 2048, 1024 } };
    for (int zfg = 0; zfg < 2; zfg++) for (int i = 0; i < 7; i++) for (int m = 0; m < 3; m++) for (int order = 0; order < 2; order++) {
        fresh(); g_zfg = zfg;
        if (order) put(SCENE, size[i][0], size[i][1], 6u);
        put(SHADOW, map[m][0], map[m][1], 611u);
        if (!order) put(SCENE, size[i][0], size[i][1], 6u);
        ASSERT(pick() == SCENE);
        ASSERT(shown() == SCENE);
        ASSERT(cam() == SCENE);
    }
    // nothing but shadow maps: no depth for the generator
    fresh(); g_zfg = 1; put(SHADOW, 1440u, 1440u, 611u); ASSERT(!pick() && shown() == SHADOW);
    mvw_scan_log(&g_scan); ASSERT(log_seen("NOT the shape of a picture"));
    fresh(); g_zfg = 1; put(SHADOW, 1440u, 1440u, 611u); put(SCENE, 1920u, 817u, 6u); mvw_scan_log(&g_scan); ASSERT(log_seen("1920x817 zdraws 6: NOT ~16:9") && !log_seen("1440x1440"));
    // the rectangle of the scene is known, the canvas has no memory for it (yet): its shape before another picture's
    for (int known = 0; known < 2; known++) {
        fresh(); g_zfg = 1; if (known) RECT(1920u, 817u);
        put(HELPER, 1200u, 900u, 300u); put(SCENE, 1920u, 817u, 6u);
        ASSERT((pick() == SCENE) == known && (shown() == SCENE) == known);
    }
    // a wrong one in use: the first right one takes its place. A right one: two scans that agree, as ever
    for (int wrong = 0; wrong < 2; wrong++) {
        fresh();
        for (int i = 0; i < 2; i++) { frame_new(900u, 40u); put(HELPER, 1920u, 817u, 60u); scan_done(); }
        ASSERT(Z.ok && Z.addr == HELPER);
        if (wrong) { Z.w = Z.h = 1440u; }
        frame_new(900u, 40u); put(HELPER, wrong ? 1440u : 1920u, wrong ? 1440u : 817u, 60u); put(SCENE, 1920u, 817u, 600u); g_scan.rt[1].score = 90;
        // the identity check has a target of its own: only the choice is looked at here
        scan_done();
        ASSERT((Z.addr == SCENE) == wrong);
    }
    printf("all checks passed\n");
    return 0;
}
"""
BROKEN = (
    ("pm4scan.h", "any shape is a picture", "return w * 10u >= h * 13u &&", "return 1 || w * 10u >= h * 13u &&"),
    ("pm4scan.h", "a power of two is a picture", " && ((rw & (rw - 1u)) || (h & (h - 1u)));", ";"),
    ("pm4scan.c", "the camera counts by the most draws", "if (bd < 0 || p > q || (p == q && z->zdraws > f->rt[bd].zdraws))", "if (bd < 0 || z->zdraws > f->rt[bd].zdraws)"),
    ("pm4scan.c", "a map of 2048x1024 has the aspect of the display", "z->h < 360u || !pm4_picture(z->w, z->h)) continue;", "z->h < 360u) continue;"),
    ("gv.c", "the log names the most draws", "const int k = !pm4_picture(z->w, z->h) ? 0 :", "const int k = 1 ? 0 :"),
    ("gv.c", "without depth_fg no shape is asked for", "if (r < 0) r = z_pick_pass(f, 1, 4);", "if (r < 0) r = z_pick_pass(f, 1, 0);"),
    ("gv.c", "the known rectangle is not asked for", "int r = z_pick_pass(f, 1, 5);", "int r = -1;"),
    ("gv.c", "a shadow map in use stays for another scan", "} else if (cur_ok && !pm4_picture(Z.w, Z.h) && pm4_picture(z->w, z->h)) {", "} else if (0) {"),
)


def tree(k: int, name: str, old: str, new: str) -> pathlib.Path:
    d = OUT / f"broken{k}"
    shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(S.ROOT / "classic" / "source", d / "classic" / "source")
    shutil.copytree(S.ROOT / "overlay", d / "overlay")
    p = d / "classic" / "source" / name
    b = p.read_bytes()
    assert b.count(old.encode()) == 1, (name, old, b.count(old.encode()))
    p.write_bytes(b.replace(old.encode(), new.encode()))
    return d


def main() -> None:
    body = "typedef struct { uint64_t base; uint8_t depth, fmt, num, tile; uint16_t w, h, pitch, ah, bpp, slots, flags, ord; uint32_t draws, z, first, last, ps, cs, samp; } row_t;\n" \
           "typedef struct { const char *name; uint32_t draws, disp, n; const row_t *r; } tab_t;\n#define NTABS 0\nstatic const tab_t tabs[1];\n" + S.FEED + MAIN
    out = S.driver(S.ROOT, "depth_main", body)
    assert "all checks passed" in out, out[-3000:]
    for k, (name, what, old, new) in enumerate(BROKEN):
        try:
            with contextlib.redirect_stdout(io.StringIO()) as said:
                S.driver(tree(k, name, old, new), f"depth_broken{k}", body)
        except SystemExit:
            assert "ASSERT FAILED" in said.getvalue(), (what, said.getvalue()[-500:])
            print("seen:", what)
            continue
        raise SystemExit(f"not seen: {what}")
    print(f"test_scene_depth: OK, {len(BROKEN)} broken copies fail")


if __name__ == "__main__":
    main()
