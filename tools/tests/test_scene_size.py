#!/usr/bin/env python3
"""The scene size next to the scan-out size (classic/source/scene.h, gv.c scene_note).

A game may draw its scene at 1280x720 / 1440x810 / 1600x900 (or half the scan-out) and scale it up itself. The real gv.c
runs on the host and gets the target tables of real frames (scene_frames.json: one frame per title and scene size, names
without titles) as finished scans:
  1. scene_read on every table: the size of the scene, or no statement; never a scaled scene for a 1920x1080 one;
  2. a title with an mv= pin: at 2/3 its velocity target of 1280x720 is found with a decode of 1.5 display px per
     velocity px, and its depth target of the same size; back at 1920x1080 the pin counts again;
  3. a 1920x1080 scene: the log of every decision is the one of the commit before this feature, byte for byte;
  4. made tables: scan-outs of 3840x2160 and 2560x1440, checkerboard (half width) refused, a half-size scene taken only
     when no larger scene target is drawn, 960x540 helper targets next to a 1920x1080 scene change nothing;
  5. gvcache: a record belongs to the scene size it was made at; the records of both sizes live side by side.
"""
import json
import os
import pathlib
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import history_files  # noqa: E402
import test_searchmode as SM  # noqa: E402

ROOT = SM.ROOT
OUT = ROOT / "build" / "tests" / "scene_size"
BASE = "f6ab6109"         # the last commit without scene.h
FRAMES = pathlib.Path(os.environ.get("VCFG_SCENE_FRAMES", str(HERE / "scene_frames.json")))
FMT = {"Z16": 1, "Z24": 2, "Z32F": 3, "INV": 0, "8": 1, "16": 2, "8_8": 3, "32": 4, "16_16": 5, "10_11_11": 6,
       "11_11_10": 7, "10_10_10_2": 8, "2_10_10_10": 9, "8_8_8_8": 10, "32_32": 11, "16_16_16_16": 12,
       "32_32_32_32": 14}
NUM = ["UNORM", "SNORM", "USCALED", "SSCALED", "UINT", "SINT", "SRGB", "FLOAT"]


def c_frames(frames: list) -> str:
    """the tables as C data: struct row = the columns of scan_<n>.txt"""
    o = ["typedef struct { uint64_t base; uint8_t depth, fmt, num, tile; uint16_t w, h, pitch, ah, bpp, slots, flags, ord;"
         " uint32_t draws, z, first, last, ps, cs, samp; } row_t;",
         "typedef struct { const char *name; uint32_t draws, disp, n; const row_t *r; } tab_t;"]
    for i, f in enumerate(frames):
        o.append(f"static const row_t rows_{i}[] = {{")
        for b, fmt, num, w, h, pitch, ah, tile, bpp, draws, z, first, last, slots, flags, ps, cs, samp, ordn in f["rt"]:
            o.append(f"{{{b}ull,{int(fmt[0] == 'Z')},{FMT[fmt]},{NUM.index(num)},{tile},{w},{h},{pitch},{ah},{bpp},{slots},"
                     f"{flags},{ordn},{draws},{z},{first},{last},{ps},{cs},{samp}}},")
        o.append("};")
    o.append("static const tab_t tabs[] = {")
    for i, f in enumerate(frames):
        o.append(f"{{\"{f['name']}\",{f['draws']},{f['disp']},{len(f['rt'])},rows_{i}}},")
    o.append("};\n#define NTABS ((int)(sizeof(tabs) / sizeof(tabs[0])))")
    return "\n".join(o)


FEED = r"""
static const char *g_mvfg_txt = NULL;
static uint32_t g_out_w = 1920u, g_out_h = 1080u;
static void one_row(const row_t *s, uint32_t events)
{
    pm4_rt_t *r = &g_scan.rt[g_scan.nrt++];
    memset(r, 0, sizeof(*r));
    r->base = s->base; r->d.depth = s->depth; r->d.fmt = s->fmt; r->d.num = s->num; r->d.tile = s->tile;
    r->d.pitch = s->pitch; r->d.alloc_h = s->ah; r->w = s->w; r->h = s->h; r->bpp = s->bpp; r->nch = 2u;
    r->size = (uint64_t)s->pitch * s->ah * s->bpp;
    r->slot_mask = s->slots; r->draws = s->draws; r->zdraws = s->z; r->first_draw = s->first; r->last_draw = s->last;
    r->flags = s->flags; r->samp_ps = s->ps; r->samp_cs = s->cs; r->samp_draw = s->samp; r->ordinal = s->ord;
    r->samp_last = (s->flags & PM4RT_SAMPLED) ? events : 0u;
    if (!(s->flags & PM4RT_TSONLY)) { r->wdraws = s->draws; r->wzdraws = s->z; }
    if (s->depth) r->zfunc[6] = s->z;   // reversed Z, GREATER_EQUAL
}
static void frame_new(uint32_t draws, uint32_t disp)
{
    memset(&g_scan, 0, sizeof(g_scan));
    memset(&g_scan_rs, 0, sizeof(g_scan_rs));
    g_scan.draws = draws; g_scan.dispatches = disp; g_scan.calls = 1u; g_scan.entries = 1u;
    g_sc_hcalls = g_sc_hentries = 1u; g_sc_hbig = 0;
}
static void scan_done(void)   // the finished scan goes through the real IO tick
{
    g_scan_state = 2;
    g_now += 2000000u;
    gv_io_tick();
    g_scan_state = 0;
}
static const tab_t *tab(const char *name)
{
    for (int i = 0; i < NTABS; i++) if (!strcmp(tabs[i].name, name)) return &tabs[i];
    printf("no table %s\n", name); exit(1);
}
static void load_tab(const tab_t *t)
{
    frame_new(t->draws, t->disp);
    for (uint32_t i = 0; i < t->n; i++) one_row(&t->r[i], t->draws + t->disp);
}
static void feed(const char *name) { load_tab(tab(name)); scan_done(); }
static void start(const char *mvfg)
{
    g_mvfg_txt = mvfg;
    reset_runtime("CUSA00001", "01.00", NULL, NULL, NULL);
    gv_set_display((const uint64_t[2]){ SIM_DISP0, SIM_DISP1 }, 2, g_out_w, g_out_h);
}
// what the canvas gets
static int canvas_v(uint32_t *w, uint32_t *h, float dec[4])
{
    uint32_t t[8], bytes, gen; uint64_t a; float sc;
    if (!gv_mvfg_target(t, &a, &bytes, &gen, &sc)) return 0;
    *w = (t[2] & 0x3FFFu) + 1u; *h = ((t[2] >> 14) & 0x3FFFu) + 1u;
    if (!gv_mvfg_wide(dec)) { dec[0] = dec[1] = sc; dec[2] = dec[3] = 0.f; }
    return 1;
}
static int canvas_z(uint32_t *w, uint32_t *h)
{
    uint32_t t[8], bytes, gen; uint64_t a; int rev;
    if (!gv_zfg_target(t, &a, &bytes, &rev, &gen)) return 0;
    *w = (t[2] & 0x3FFFu) + 1u; *h = ((t[2] >> 14) & 0x3FFFu) + 1u;
    return 1;
}
"""

SAME_MAIN = r"""
int main(int argc, char **argv)
{
    snprintf(g_bb_dir, sizeof(g_bb_dir), "%s", argv[1]);
    for (int i = 0; i < NTABS; i++) {
        const tab_t *t = &tabs[i];
        // the pin of the title = its velocity target of that size, the pin of another address, no pin
        uint64_t v = 0;
        for (uint32_t k = 0; k < t->n; k++)
            if (t->r[k].fmt == 5 && !t->r[k].depth && t->r[k].w == 1920u && t->r[k].h == 1080u) v = t->r[k].base;
        for (int mode = 0; mode < 3; mode++) {
            char m[64];
            snprintf(m, sizeof(m), mode == 0 ? "CUSA00001\n" : "CUSA00001 mv=%010llx\n",
                     (unsigned long long)(mode == 1 && v ? v : 0x0955500000ull));
            start(m);
            for (int n = 0; n < 3; n++) { load_tab(t); scan_done(); }
            printf("== %s mode %d: V %d %010llx %ux%u wide %d hyp %d | Z %d %010llx %ux%u\n%s\n", t->name, mode, V.ok,
                   (unsigned long long)V.addr, V.w, V.h, V.wide, V.hyp, Z.ok, (unsigned long long)Z.addr, Z.w, Z.h, g_log);
        }
    }
    return 0;
}
"""


MAIN = r"""
#define NEAR(a, b) ((a) > (b) - 0.001f && (a) < (b) + 0.001f)
static row_t Row(uint64_t base, int depth, int fmt, int num, uint32_t w, uint32_t h, uint32_t pitch, uint32_t ah,
                 uint32_t draws, uint32_t flags)
{
    row_t r;
    memset(&r, 0, sizeof(r));
    r.base = base; r.depth = (uint8_t)depth; r.fmt = (uint8_t)fmt; r.num = (uint8_t)num; r.w = (uint16_t)w;
    r.h = (uint16_t)h; r.pitch = (uint16_t)pitch; r.ah = (uint16_t)ah; r.bpp = 4u; r.slots = depth ? 0x100u : 1u;
    r.draws = r.z = draws; r.first = 1u; r.last = draws; r.flags = (uint16_t)flags; r.ps = 1u;
    return r;
}
// a scene of w x h in pitch x ah: depth, colour, velocity (16_16 FLOAT); base tells the scenes apart
static void scene_rows(uint64_t base, uint32_t w, uint32_t h, uint32_t pitch, uint32_t ah, uint32_t draws)
{
    row_t z = Row(base, 1, 3, 7, w, h, pitch, ah, draws, PM4RT_SAMPLED);
    row_t c = Row(base + 0x4000000ull, 0, 12, 7, w, h, pitch, ah, draws, PM4RT_SAMPLED);
    row_t v = Row(base + 0x8000000ull, 0, 5, 7, w, h, pitch, ah, draws, PM4RT_SAMPLED);
    one_row(&z, 2000u); one_row(&c, 2000u); one_row(&v, 2000u);
}
static int kind_of(uint32_t dw, uint32_t dh, scene_t *s) { return scene_read(&g_scan, dw, dh, s); }

static void part1(void)
{
    int n[6] = { 0 };
    for (int i = 0; i < NTABS; i++) {
        scene_t s; char want[40];
        load_tab(&tabs[i]);
        int k = kind_of(1920u, 1080u, &s);
        snprintf(want, sizeof(want), "-%s-%ux%u", k == SCENE_FULL ? "same" : k == SCENE_PART ? "part" : k == SCENE_SCALED ?
                 "scaled" : k == SCENE_NONE ? "none" : "?", s.w, s.h);
        if (k == SCENE_NONE) *strrchr(want, '-') = 0;
        if (!strstr(tabs[i].name, want)) { printf("%s: read as %s\n", tabs[i].name, want); exit(1); }
        n[k]++;
    }
    printf("1 scene_read on %d real tables: %d at the scan-out size, %d part (DRS), %d scaled, %d without a statement\n",
           NTABS, n[SCENE_FULL], n[SCENE_PART], n[SCENE_SCALED], n[SCENE_NONE]);
}

#define PIN "CUSA00001 mv=08c2610000\n"   // the velocity target of h-same-1920x1080
static void part2(void)
{
    uint32_t w, h; float d[4];
    // the pinned title at 2/3: the first complete game scan is enough
    start(PIN);
    ASSERT(!g_gvwide_fg && g_mvfg && g_mv_npin == 1);
    feed("h-scaled-1280x720");
    ASSERT(log_seen("GV SCENE 1280x720 in 1280x768, scan-out 1920x1080: scaled") && g_gvwide_fg && g_mvsearch);
    ASSERT(V.ok && V.wide && V.addr == 0x08bdc30000ull && !strcmp(V.dec.name, "px*s"));
    ASSERT(canvas_v(&w, &h, d) && w == 1280u && h == 720u && NEAR(d[0], 1.5f) && NEAR(d[1], 1.5f) && d[2] == 0.f && d[3] == 0.f);
    ASSERT(canvas_z(&w, &h) && w == 1280u && h == 720u && Z.addr == 0x08a1630000ull);
    ASSERT(!log_seen("not active after scan"));
    printf("2 pinned title at 1280x720: velocity %ux%u '%s' %.3f %.3f after one scan, depth %ux%u\n", V.w, V.h, V.dec.name,
           (double)d[0], (double)d[1], Z.w, Z.h);
    // back at the scan-out size: one odd scan changes nothing, two in a row do; the pin counts again
    log_clear();
    feed("h-same-1920x1080");
    ASSERT(g_scene.kind == SCENE_SCALED && V.addr == 0x08bdc30000ull && !log_seen("GV SCENE"));
    feed("h-same-1920x1080");
    ASSERT(g_scene.kind == SCENE_FULL && log_seen("GV SCENE 1920x1080") && !scene_scaled());
    feed("h-same-1920x1080");
    ASSERT(V.ok && V.addr == 0x08c2610000ull && canvas_v(&w, &h, d) && w == 1920u && h == 1080u);
    ASSERT(NEAR(d[0], 1.f) && NEAR(d[1], 1.f) && canvas_z(&w, &h) && w == 1920u && h == 1080u);
    printf("  back at 1920x1080 after two scans: the pinned target %010llx, %.3f %.3f\n", (unsigned long long)V.addr,
           (double)d[0], (double)d[1]);
    // a search that waits for its retry (every candidate failed at one size) starts again at once at another size
    start("CUSA00001\n");
    feed("h-same-1920x1080");
    g_mvw_dead[g_mvw_ndead++] = V.addr;   // as the give-up leaves it
    gv_mvfg_invalid_gen(V.gen); g_mvw_gaveup = 1; g_mvw_retry_pend = 1;
    feed("h-same-1920x1080");
    ASSERT(!V.ok);
    feed("h-scaled-1280x720");
    ASSERT(!V.ok || V.w == 1280u);   // a target no trial has touched has its turn in the pause (test_search_half.py)
    feed("h-scaled-1280x720");
    ASSERT(V.ok && V.addr == 0x08bdc30000ull);
    // without the code slot of the wide pass: said once, no wide target
    start(PIN);
    gv_wide_code_ready(0);
    feed("h-scaled-1280x720");
    ASSERT(!V.ok && !g_gvwide_fg && log_seen("the gmv_splat_w code slot is not staged"));
    // the other titles at a scaled scene, searched from the start: the target and the units per size
    static const struct { const char *name; uint32_t w, h; } t[] = {
        { "f-scaled-1280x720", 1280u, 720u }, { "f-same-1920x1080", 1920u, 1080u } };
    for (int i = 0; i < 2; i++) {
        start("CUSA00001\n");
        feed(t[i].name);
        ASSERT(canvas_v(&w, &h, d) && w == t[i].w && h == t[i].h && !strcmp(V.dec.name, "u-uv"));
        ASSERT(NEAR(d[0], 3840.f) && NEAR(d[1], 2160.f) && NEAR(d[2], -1920.f) && NEAR(d[3], -1080.f));
        ASSERT(canvas_z(&w, &h) && w == t[i].w && h == t[i].h);
    }
    printf("  a UNORM velocity (UV units) keeps its decode at both sizes: display px do not depend on the scene\n");
    // px units per scene size, the full-size velocity target and one of half the scene per side
    static const uint32_t s[][4] = { { 1600u, 900u, 1792u, 1024u }, { 1440u, 810u, 1536u, 896u }, { 1280u, 720u, 1280u, 768u } };
    for (int i = 0; i < 6; i++) {
        const uint32_t *q = s[i / 2], half = 1u + ((uint32_t)i & 1u);
        start("CUSA00001\n");
        frame_new(600u, 40u);
        scene_rows(0x0a00000000ull, q[0], q[1], q[2], q[3], 300u);
        if (half == 2u) { pm4_rt_t *r = &g_scan.rt[2]; r->w = q[0] / 2u; r->h = q[1] / 2u; }
        scan_done();
        ASSERT(canvas_v(&w, &h, d) && w == q[0] / half && h == q[1] / half && canvas_z(&w, &h) && w == q[0]);
        ASSERT(NEAR(d[0], 1920.f / (float)(q[0] / half)) && NEAR(d[1], 1080.f / (float)(q[1] / half)));
    }
    printf("  px units at 1600x900, 1440x810 and 1280x720: 1.2, 1.333, 1.5 display px; twice that for a half-size target\n");
}

static void part4(void)
{
    static const struct { uint32_t dw, dh, w, h, p, a; int kind; } t[] = {
        { 1920, 1080, 1920, 1080, 2048, 1152, SCENE_FULL },   { 1920, 1080, 1600, 900, 1792, 1024, SCENE_SCALED },
        { 1920, 1080, 1440, 810, 1536, 896, SCENE_SCALED },   { 1920, 1080, 1280, 720, 1280, 768, SCENE_SCALED },
        { 1920, 1080, 960, 540, 1024, 576, SCENE_SCALED },    { 1920, 1080, 1748, 984, 2048, 1152, SCENE_PART },
        { 1920, 1080, 2560, 1440, 2560, 1536, SCENE_SCALED }, { 1920, 1080, 960, 1080, 1024, 1152, SCENE_HALFW },
        { 1920, 1080, 640, 360, 768, 384, SCENE_ODD },        { 1920, 1080, 3840, 2160, 3840, 2176, SCENE_SCALED },
        { 3840, 2160, 3840, 2160, 3840, 2176, SCENE_FULL },   { 3840, 2160, 3200, 1800, 3328, 1920, SCENE_SCALED },
        { 3840, 2160, 2560, 1440, 2560, 1536, SCENE_SCALED }, { 3840, 2160, 1920, 1080, 2048, 1152, SCENE_SCALED },
        { 3840, 2160, 1920, 2160, 2048, 2176, SCENE_HALFW },  { 3840, 2160, 3072, 1728, 3840, 2176, SCENE_PART },
        { 3840, 2160, 1280, 720, 1280, 768, SCENE_ODD },      { 2560, 1440, 2560, 1440, 2560, 1536, SCENE_FULL },
        { 2560, 1440, 1920, 1080, 2048, 1152, SCENE_SCALED }, { 2560, 1440, 1280, 1440, 1280, 1536, SCENE_HALFW } };
    const int n = (int)(sizeof(t) / sizeof(t[0]));
    for (int i = 0; i < n; i++) {
        scene_t s;
        frame_new(600u, 40u);
        scene_rows(0x0a00000000ull, t[i].w, t[i].h, t[i].p, t[i].a, 300u);
        row_t hud = Row(0x0a20000000ull, 0, 10, 0, t[i].dw, t[i].dh, t[i].dw, t[i].dh, 90u, 0u);
        hud.z = 0u;   // the picture the scene is scaled to: drawn without a depth test
        one_row(&hud, 640u);
        int k = kind_of(t[i].dw, t[i].dh, &s);
        if (k != t[i].kind || s.w != t[i].w || s.h != t[i].h) { printf("%ux%u at %ux%u: %d\n", t[i].w, t[i].h, t[i].dw, t[i].dh, k); exit(1); }
    }
    printf("4 %d pairs of scan-out (1920x1080, 2560x1440, 3840x2160) and scene read right\n", n);
    // a refused scene: one log line for the session, the search works as before
    g_out_w = 3840u; g_out_h = 2160u;
    start("CUSA00001\n");
    for (int i = 0; i < 4; i++) { frame_new(600u, 40u); scene_rows(0x0a00000000ull, 1920u, 2160u, 2048u, 2176u, 300u); scan_done(); }
    char *l = strstr(g_log, "GV SCENE 1920x2160");
    ASSERT(l && strstr(l, "half width (checkerboard), not supported") && !strstr(l + 1, "GV SCENE") && !scene_scaled());
    // 3840x2160 with a scene of 2560x1440: px of the velocity grid -> 1.5 display px
    uint32_t w, h; float d[4];
    start("CUSA00001\n");
    frame_new(600u, 40u); scene_rows(0x0a00000000ull, 2560u, 1440u, 2560u, 1536u, 300u); scan_done();
    ASSERT(canvas_v(&w, &h, d) && w == 2560u && h == 1440u && NEAR(d[0], 1.5f) && canvas_z(&w, &h) && w == 2560u);
    g_out_w = 1920u; g_out_h = 1080u;
    // half the scan-out: a scene of its own ...
    start("CUSA00001\n");
    frame_new(600u, 40u); scene_rows(0x0a00000000ull, 960u, 540u, 1024u, 576u, 300u); scan_done();
    ASSERT(scene_scaled() && canvas_v(&w, &h, d) && w == 960u && h == 540u && NEAR(d[0], 2.f) && NEAR(d[1], 2.f));
    ASSERT(canvas_z(&w, &h) && w == 960u && h == 540u);
    // ... and never a helper target: a larger scene target with one single draw is enough
    for (uint32_t big = 1u; big <= 300u; big *= 17u) {
        scene_t s;
        frame_new(600u, 40u); scene_rows(0x0a00000000ull, 960u, 540u, 1024u, 576u, 300u);
        row_t z = Row(0x0b00000000ull, 1, 3, 7, 1920u, 1080u, 2048u, 1152u, big, 0u);
        one_row(&z, 640u);
        ASSERT(kind_of(1920u, 1080u, &s) != SCENE_SCALED);
        frame_new(600u, 40u); scene_rows(0x0a00000000ull, 960u, 540u, 1024u, 576u, 300u);
        row_t c = Row(0x0b00000000ull, 0, 12, 7, 1920u, 1080u, 1920u, 1088u, big, 0u);
        one_row(&c, 640u);
        ASSERT(kind_of(1920u, 1080u, &s) != SCENE_SCALED);
    }
    printf("  half the scan-out: taken as the scene (velocity x2, depth 960x540), refused next to any larger scene target\n");
}

static void helpers(int with)   // a 1920x1080 scene, with or without 960x540 helper targets of its own
{
    frame_new(900u, 40u);
    scene_rows(0x0a00000000ull, 1920u, 1080u, 2048u, 1152u, 300u);
    if (with) {
        row_t z = Row(0x0b00000000ull, 1, 3, 7, 960u, 540u, 1024u, 576u, 250u, PM4RT_SAMPLED);
        row_t v = Row(0x0b08000000ull, 0, 5, 7, 960u, 540u, 1024u, 576u, 250u, PM4RT_SAMPLED);
        one_row(&z, 940u); one_row(&v, 940u);
    }
    scan_done();
}
static void part4b(void)
{
    uint32_t w, h; float d[4];
    for (int pin = 0; pin < 2; pin++) {
        start(pin ? "CUSA00001 mv=0a08000000\n" : "CUSA00001\n");
        helpers(1); helpers(1);
        ASSERT(g_scene.kind == SCENE_FULL && !scene_scaled() && !log_seen("GV SCENE") && g_gvwide_fg == !pin);
        ASSERT(V.ok && V.addr == 0x0a08000000ull && canvas_v(&w, &h, d) && w == 1920u && NEAR(d[0], 1.f));
        ASSERT(Z.addr == 0x0a00000000ull && canvas_z(&w, &h) && w == 1920u);
    }
    // the depth bound of 1280x720 holds for a 960x540 target of a 1920x1080 scene
    ASSERT(!z_drs_usable_wh(960u, 540u, 3u) && z_drs_usable_wh(1280u, 720u, 3u));
    printf("  960x540 helper targets next to a 1920x1080 scene: the full-size targets as today, pinned or not\n");
}

#define GMAIN GV_DIR "/gvcache-CUSA00001.txt"
#define GSIZE GV_DIR "/gvcache-CUSA00001-1280.txt"
static void restart(const char *mvfg)   // the next session: the gvcache files stay
{
    int n = 0;
    memset(g_keep_p, 0, sizeof(g_keep_p));
    for (int i = 0; i < 16 && n < 4; i++)
        if (g_fs[i].used && strstr(g_fs[i].path, "gvcache-")) {
            strcpy(g_keep_p[n], g_fs[i].path); strcpy(g_keep_t[n++], g_fs[i].text);
        }
    start(mvfg);
    memset(g_keep_p, 0, sizeof(g_keep_p));
}
static void idle(void) { g_now += 100000u; gv_io_tick(); g_scan_state = 0; }
static void goods(void)   // the canvas checks and the plausible depth frames that confirm the targets
{
    idle();
    for (int i = 0; i < 45; i++) { gv_mvfg_good(); gv_zfg_good(); }
    g_now += 100000u; gv_io_tick();
}
static void bads(void)    // the canvas finds the seeded targets wrong
{
    gv_zfg_invalid(Z.gen); gv_mvfg_invalid_gen(V.gen);
    g_now += 100000u; gv_io_tick();
}
static const char *text_of(const char *path)   // without the CR of a text file written on a PC
{
    static char b[4][1024]; static int n;
    char *o = b[n = (n + 1) & 3], *q = o;
    for (const char *s = fs_get(path); s && *s; s++) if (*s != '\r') *q++ = *s;
    *q = 0;
    return o;
}
static int has(const char *path, const char *s) { return strstr(text_of(path), s) != NULL; }
// the size changes in the running game
static void part6(void)
{
    uint32_t w, h; float d[4];
    // told (render_mode.h): from that moment the canvas gets no target of the old size, although the search is locked
    memset(g_keep_p, 0, sizeof(g_keep_p));
    start(PIN);
    feed("h-same-1920x1080"); goods(); idle(); idle();
    ASSERT(g_search_locked && canvas_v(&w, &h, d) && canvas_z(&w, &h));
    gv_scene_changed();
    ASSERT(!canvas_v(&w, &h, d) && !canvas_z(&w, &h) && V.ok && Z.ok);
    idle();
    ASSERT(V.ok && Z.ok);   // frames of the old size are still under way: a scan now would find it again
    for (int i = 0; i < 4; i++) idle();
    ASSERT(!V.ok && !Z.ok && !g_search_locked && g_scene.kind == SCENE_NONE && log_seen("the game was told another size"));
    for (int i = 0; i < 20; i++) idle();
    ASSERT(!V.ok && !Z.ok);   // the record of the old size is not seeded again while nobody knows the new one
    feed("h-scaled-1280x720"); idle();
    ASSERT(g_scene.kind == SCENE_SCALED && canvas_v(&w, &h, d) && w == 1280u && NEAR(d[0], 1.5f) && canvas_z(&w, &h) && w == 1280u);
    ASSERT(has(GMAIN, "mv 08c2610000 "));
    goods(); idle();
    // and back: the first scan opens the record of that size, which is seeded at once
    gv_scene_changed();
    for (int i = 0; i < 5; i++) idle();
    ASSERT(!V.ok && !Z.ok);
    feed("h-same-1920x1080"); idle(); idle();
    ASSERT(g_scene.kind == SCENE_FULL && canvas_v(&w, &h, d) && w == 1920u && NEAR(d[0], 1.f) && canvas_z(&w, &h) && w == 1920u);
    // an IO thread that stands still does not keep the vectors away for good
    gv_scene_changed();
    ASSERT(!canvas_v(&w, &h, d));
    g_now += 1000000u;
    ASSERT(canvas_v(&w, &h, d));
    // not told (the game does it itself) while the search is on: two scans tell it, and targets of the old size go even if
    // no new one is in sight. A locked search does not scan: there the canvas check has to fail first, as before
    memset(g_keep_p, 0, sizeof(g_keep_p));
    start(PIN);
    feed("h-same-1920x1080");
    for (int i = 0; i < 2; i++) {
        ASSERT(!g_search_locked && V.ok && V.w == 1920u);
        frame_new(600u, 40u);
        row_t z = Row(0x0b00000000ull, 1, 3, 7, 1280u, 720u, 1280u, 768u, 300u, PM4RT_SAMPLED), c = Row(0x0b04000000ull, 0, 10, 0, 1280u, 720u, 1280u, 768u, 300u, PM4RT_SAMPLED);
        one_row(&z, 2000u); one_row(&c, 2000u);
        scan_done();
    }
    ASSERT(g_scene.kind == SCENE_SCALED && !V.ok && !canvas_v(&w, &h, d) && Z.ok && Z.w == 1280u);
    // a menu at the scan-out size with a small 3D view of an item is no scaled scene: nothing is thrown away
    start(PIN);
    feed("h-same-1920x1080");
    for (int i = 0; i < 3; i++) {
        ASSERT(!g_search_locked);
        frame_new(300u, 10u);
        row_t ui = Row(0x0c00000000ull, 0, 10, 0, 1920u, 1080u, 1920u, 1088u, 200u, 0u);
        row_t z = Row(0x0c04000000ull, 1, 3, 7, 1280u, 720u, 1280u, 768u, 40u, PM4RT_SAMPLED), c = Row(0x0c08000000ull, 0, 10, 0, 1280u, 720u, 1280u, 768u, 40u, PM4RT_SAMPLED);
        ui.z = 0u;
        one_row(&ui, 400u); one_row(&z, 400u); one_row(&c, 400u);
        scan_done();
    }
    ASSERT(g_scene.kind == SCENE_FULL && V.ok && V.addr == 0x08c2610000ull && GC.size == 0u);
    printf("6 a new size in the running game: told, no old target from the next frame on and found after one scan; not told, after two; "
           "a menu with a 3D view of an item changes nothing\n");
}
static void part5(void)
{
    static char full[1024], small[1024];
    for (int pin = 1; pin >= 0; pin--) {
        const char *list = pin ? PIN : "CUSA00001\n";
        // session 1 at 1920x1080: the file as before this feature
        memset(g_keep_p, 0, sizeof(g_keep_p));
        start(list);
        feed("h-same-1920x1080"); goods();
        ASSERT(has(GMAIN, "mv 08c2610000 ") && !has(GMAIN, "scene ") && !has(GMAIN, "last ") && !fs_get(GSIZE));
        snprintf(full, sizeof(full), "%s", text_of(GMAIN));
        full[strlen(full) - strlen(GVC_STAMP)] = 0;   // the last line of every record
        // session 2 at 1280x720: seeded from it; the canvas fails the targets, nothing is counted, the file is kept
        restart(list);
        idle();
        ASSERT(V.seeded && V.addr == 0x08c2610000ull && Z.seeded);
        bads(); bads();
        feed("h-scaled-1280x720");
        idle();
        ASSERT(log_seen("belongs to another scene size: kept, not used for 1280x720") && GC.size == 1280u && !GC.fails);
        ASSERT(V.ok && !V.seeded && V.addr == 0x08bdc30000ull && Z.ok && Z.w == 1280u);
        goods();
        ASSERT(has(GSIZE, "mv 08bdc30000 fmt 5 num 7 w 1280 h 720 ") && has(GSIZE, " dec 1.5:1.5:0:0 dn px*s"));
        ASSERT(!strncmp(text_of(GMAIN), full, strlen(full)) && !strcmp(text_of(GMAIN) + strlen(full), "last 1280\n" GVC_STAMP));
        snprintf(small, sizeof(small), "%s", text_of(GSIZE));
        // session 3 at 1280x720: its own record from the start (a pinned title: the depth; the first scan has the rest)
        restart(list);
        idle();
        ASSERT(Z.seeded && Z.addr == 0x08a1630000ull && (pin || (V.seeded && V.addr == 0x08bdc30000ull && V.dec.ax == 1.5f)));
        feed("h-scaled-1280x720"); goods();
        ASSERT(V.addr == 0x08bdc30000ull && !strcmp(text_of(GSIZE), small) && has(GMAIN, "last 1280") && has(GMAIN, "fails 0"));
        // session 4 at 1920x1080 again: the small record fails before the size is known (not counted), then the first file
        restart(list);
        idle(); bads();
        ASSERT(log_seen("before the scene size is known: not counted"));
        feed("h-same-1920x1080"); idle(); feed("h-same-1920x1080"); goods();
        ASSERT(GC.size == 0u && V.ok && V.addr == 0x08c2610000ull && Z.w == 1920u);
        ASSERT(!strncmp(text_of(GMAIN), full, strlen(full)) && !strcmp(text_of(GMAIN) + strlen(full), "last 1\n" GVC_STAMP));
        ASSERT(!strcmp(text_of(GSIZE), small));
        // session 5 at 1920x1080: the first file at once
        restart(list);
        idle();
        ASSERT(V.seeded && V.addr == 0x08c2610000ull && Z.seeded && GC.size == 0u);
    }
    // a menu at 1280x720 whose scans do not tell the size (no scene in them), but show the velocity target: the stored
    // depth of the scan-out size is not seeded beside it, and a failed decode of it does not cost the stored velocity
    for (int sized = 0; sized < 2; sized++) {
        memset(g_keep_p, 0, sizeof(g_keep_p));
        start("CUSA00001\n");
        feed("h-same-1920x1080"); goods();
        restart("CUSA00001\n");
        if (sized) { strcpy(small, text_of(GMAIN)); strcpy(small + strlen(small) - strlen(GVC_STAMP), "last 1\n" GVC_STAMP); fs_set(GMAIN, small); }
        idle();
        ASSERT(V.seeded && Z.seeded && Z.w == 1920u);
        if (sized) {   // records of two sizes: the scans go on although both targets are seeded
            P.t_scan = g_now; g_now += 4100000u; idle();
            ASSERT(!P.t_scan || P.t_scan == g_now);
        }
        for (int i = 0; i < 2; i++) {
            frame_new(200u, 40u);
            row_t v = Row(0x0b08000000ull, 0, 5, 7, 1280u, 720u, 1280u, 768u, 150u, PM4RT_SAMPLED);
            v.z = 0u;
            one_row(&v, 240u);
            scan_done();
        }
        for (int i = 0; i < 150; i++) idle();   // 15 s: past the pause of a seeded target that failed
        ASSERT(g_scene.kind == SCENE_NONE && V.ok && !V.seeded && V.w == 1280u && !Z.ok && !z_have());
        goods();   // confirmed before a scan tells the size: used, but the other size's record is not overwritten
        ASSERT(GC.vconf && GC.held && log_seen("no scan has told this one: not stored") && __atomic_load_n(&V.id, __ATOMIC_ACQUIRE));
        ASSERT(has(GMAIN, "mv 08c2610000 ") && has(GMAIN, "z 08a2710000 "));
        gv_mvfg_invalid_gen(V.gen); idle(); idle();
        ASSERT(has(GMAIN, "mv 08c2610000 ") && has(GMAIN, "z 08a2710000 "));
        // the game itself: the size, the right depth
        frame_new(600u, 40u); scene_rows(0x0b00000000ull, 1280u, 720u, 1280u, 768u, 300u); scan_done();
        idle();
        ASSERT(g_scene.kind == SCENE_SCALED && Z.ok && Z.addr == 0x0b00000000ull && GC.size == 1280u);
        ASSERT(has(GMAIN, "mv 08c2610000 ") && has(GMAIN, "last 1280"));
    }
    // the same before a scene of the scan-out size: once a scan tells it, a confirmed target of 1280x720 is stored as ever
    memset(g_keep_p, 0, sizeof(g_keep_p));
    start("CUSA00001\n");
    feed("h-same-1920x1080"); goods();
    restart("CUSA00001\n");
    idle();
    for (int i = 0; i < 2; i++) {
        frame_new(200u, 40u);
        row_t v = Row(0x0b08000000ull, 0, 5, 7, 1280u, 720u, 1280u, 768u, 150u, PM4RT_SAMPLED);
        v.z = 0u;
        one_row(&v, 240u);
        scan_done();
    }
    goods();
    ASSERT(GC.held && has(GMAIN, "mv 08c2610000 "));
    feed("h-same-1920x1080"); idle(); idle();
    ASSERT(g_scene.kind == SCENE_FULL && !GC.size && !GC.held && V.addr == 0x0b08000000ull);
    ASSERT(has(GMAIN, "mv 0b08000000 ") && has(GMAIN, "z 08a2710000 ") && !has(GMAIN, "last "));
    // a pinned title: the record of the smaller scene is seeded at once too, the one of the pin stays as the standard gate reads it
    memset(g_keep_p, 0, sizeof(g_keep_p));
    start(PIN);
    feed("h-same-1920x1080"); goods();
    restart(PIN);
    feed("h-scaled-1280x720"); goods();
    restart(PIN);
    idle();
    ASSERT(g_scene.kind == SCENE_NONE && V.seeded && V.wide && V.addr == 0x08bdc30000ull && NEAR(V.dec.ax, 1.5f));
    feed("h-scaled-1280x720"); idle();
    ASSERT(V.ok && V.addr == 0x08bdc30000ull && Z.w == 1280u);
    restart(PIN);
    idle(); feed("h-same-1920x1080"); idle();
    ASSERT(g_scene.kind == SCENE_FULL && V.seeded && !V.wide && V.addr == 0x08c2610000ull && Z.w == 1920u);
    // its first session was at the smaller scene: the pin's target, found by the wide gate that is open then, is stored so
    // that the standard gate of the next session can seed it
    memset(g_keep_p, 0, sizeof(g_keep_p));
    start(PIN);
    feed("h-scaled-1280x720"); goods();
    restart(PIN);
    idle(); feed("h-same-1920x1080"); idle(); feed("h-same-1920x1080"); goods();
    ASSERT(V.ok && V.wide && !V.seeded && V.addr == 0x08c2610000ull && GC.size == 1u && GC.vconf && has(GMAIN, "last 1\n"));
    restart(PIN);
    idle();
    ASSERT(!g_gvwide_fg && V.seeded && !V.wide && V.addr == 0x08c2610000ull && GC.size == 1u);
    // a title that always draws at 1600x900: one file, the first one, seeded at once; an older file without the line too
    memset(g_keep_p, 0, sizeof(g_keep_p));
    start("CUSA00001\n");
    feed("j-scaled-1600x900"); goods();
    ASSERT(has(GMAIN, "z ") && has(GMAIN, "scene 1792\n") && !has(GMAIN, "last "));
    char old[1024];
    snprintf(old, sizeof(old), "%s", text_of(GMAIN));
    strcpy(strstr(old, "scene 1792"), GVC_STAMP);
    fs_set(GMAIN, old);
    restart("CUSA00001\n");
    idle();
    ASSERT(Z.seeded && Z.w == 1600u);
    feed("j-scaled-1600x900"); idle();
    ASSERT(GC.size == 0u && Z.ok && Z.w == 1600u && has(GMAIN, "scene 1792\n") && !log_seen("another scene size"));
    printf("5 gvcache: records of 1920x1080 and 1280x720 live side by side over 5 sessions, no failure counted; a title "
           "that always draws at 1600x900 keeps its one file\n");
}

// CUSA18723, 2026-12-24: the last session had another scene size, so its file is open first. The search tries 'px' meanwhile
static void set_dec(const char *dec)   // the main record gets another decode
{
    static char t[1024];
    const char *m = text_of(GMAIN), *a = strstr(m, " dec "), *e = a ? strchr(a, '\n') : NULL;
    ASSERT(a && e);
    snprintf(t, sizeof(t), "%.*s dec %s%s", (int)(a - m), m, dec, e);
    fs_set(GMAIN, t);
}
static void guess(uint64_t addr, float ax, float ay, const char *name)   // what the search tries, no word of the canvas yet
{
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
    V.ok = 1; V.seeded = 0; V.wide = 1; V.pinned = 0; V.id = 0; V.addr = addr; V.w = 1920u; V.h = 1080u; V.hyp = 0; V.nhyp = 11;
    memset(&V.dec, 0, sizeof(V.dec)); V.dec.ax = ax; V.dec.ay = ay; strcpy(V.dec.name, name);
    __atomic_add_fetch(&V.gen, 1u, __ATOMIC_ACQ_REL);
}
static void two_files(void)   // a session at 1920x1080 whose decode is -ndc, then one at 1280x720; the next one begins
{
    memset(g_keep_p, 0, sizeof(g_keep_p));
    start("CUSA00001\n");
    feed("h-same-1920x1080"); goods();
    ASSERT(has(GMAIN, "mv 08c2610000 ") && V.wide && !V.seeded);
    restart("CUSA00001\n");
    feed("h-scaled-1280x720"); idle(); feed("h-scaled-1280x720"); goods();
    ASSERT(has(GMAIN, "last 1280") && fs_get(GSIZE));
    set_dec("-960:-540:0:0 dn -ndc");
    restart("CUSA00001\n");
    idle();
    ASSERT(GC.size == 1280u);
}
static void part7(void)
{
    // the size is told while the search has a guess: the stored decode takes its place at once
    two_files();
    guess(0x08c2610000ull, 1.f, 1.f, "px");
    gvc_open(0u);
    ASSERT(GC.v.ok && !V.ok && log_seen("takes its place"));
    idle();
    ASSERT(V.ok && V.seeded && V.wide && V.addr == 0x08c2610000ull && NEAR(V.dec.ax, -960.f) && !strcmp(V.dec.name, "-ndc"));
    // the same decode at another address (a title that places its targets anew at every start) is no guess: it goes on
    two_files();
    guess(0x08c3610000ull, -960.f, -540.f, "-ndc");
    gvc_open(0u);
    ASSERT(GC.v.ok && V.ok && !V.seeded && V.addr == 0x08c3610000ull);
    // so does one the canvas has confirmed or that is held by identity
    for (int k = 0; k < 2; k++) {
        two_files();
        guess(0x08c2610000ull, 1.f, 1.f, "px");
        if (k) V.id = 1; else GC.vconf = 1;
        gvc_open(0u);
        ASSERT(GC.v.ok && V.ok && !V.seeded && NEAR(V.dec.ax, 1.f));
    }
    // a guess the canvas refuses: the record of another decode stays and is tried next; the record's own decode goes, as before
    for (int own = 0; own < 2; own++) {
        two_files();
        gvc_open(0u);
        guess(0x08c2610000ull, own ? -960.f : 1.f, own ? -540.f : 1.f, own ? "-ndc" : "px");
        g_mvinv_apply = 1; gv_mvfg_invalid(); g_mvinv_apply = 0;
        ASSERT(!V.ok && (g_gvc_req & GVC_REQ_V_DROP));
        idle();
        ASSERT(own ? !GC.v.ok && !has(GMAIN, "mv 08c2610000 ") : GC.v.ok && has(GMAIN, "mv 08c2610000 ") && has(GMAIN, "dn -ndc"));
        ASSERT(own || (V.seeded && NEAR(V.dec.ax, -960.f)));
    }
    printf("7 the file of another scene size was open first: the stored decode takes the place of a guess, and a refused guess does not wipe it\n");
}

// "none 2": two starts of this version searched to the end of their time in play. That holds for the scene size they had
#define NONE2(size) "gvcache 2\ntitle CUSA00001\nver 01.00\nfails 0\nnone 2\n" size GVC_STAMP
static void none_file(const char *text)
{
    memset(g_keep_p, 0, sizeof(g_keep_p));
    strcpy(g_keep_p[0], GMAIN); strcpy(g_keep_t[0], text);
    g_cut_all = 0;
    start("CUSA00001\n");
    memset(g_keep_p, 0, sizeof(g_keep_p));
    idle(); idle();
    ASSERT(GC.none == 2u && !g_mvw_gaveup && !g_mv_done && !log_seen("not searched again"));   // nobody knows the size yet
}
static void shadow_rows(void)   // the depth of a scene load: shadow maps with many draws
{
    row_t s[3] = { Row(0x0d00000000ull, 1, 3, 7, 256u, 256u, 256u, 256u, 365u, PM4RT_SAMPLED), Row(0x0d04000000ull, 1, 3, 7, 1440u, 1440u, 1440u, 1440u, 447u, PM4RT_SAMPLED),
                   Row(0x0d08000000ull, 1, 3, 7, 2048u, 1024u, 2048u, 1024u, 500u, PM4RT_SAMPLED) };
    for (int i = 0; i < 3; i++) { one_row(&s[i], 2000u); g_scan.rt[g_scan.nrt - 1u].score = 90; }
}
static void part8(void)
{
    uint32_t w, h; float d[4];
    // the same size: the first complete scan tells it, and the search is over
    none_file(NONE2(""));
    feed("h-same-1920x1080"); idle();
    ASSERT(g_mvw_gaveup && g_mv_done && !V.ok && log_seen("not searched again until the next version"));
    // the game changes its size later on: that one is searched
    frame_new(600u, 40u);
    for (int i = 0; i < 2; i++) feed("h-scaled-1280x720");
    idle(); feed("h-scaled-1280x720");
    ASSERT(g_scene.kind == SCENE_SCALED && GC.size == 1280u && !g_mvw_gaveup && !g_mv_done && canvas_v(&w, &h, d) && w == 1280u && log_seen("was said of another scene size"));
    ASSERT(has(GMAIN, "none 2\n"));
    // another size from the start, and the other way round
    none_file(NONE2(""));
    feed("h-scaled-1280x720"); idle(); feed("h-scaled-1280x720");
    ASSERT(GC.size == 1280u && !g_mvw_gaveup && !g_mv_done && canvas_v(&w, &h, d) && w == 1280u && !log_seen("not searched again") && has(GMAIN, "none 2\n"));
    none_file(NONE2("scene 1280\n"));
    feed("h-same-1920x1080"); idle(); feed("h-same-1920x1080");
    ASSERT(GC.size == 1u && !g_mv_done && canvas_v(&w, &h, d) && w == 1920u && !log_seen("not searched again"));
    none_file(NONE2("scene 1280\n"));
    feed("h-scaled-1280x720"); idle();
    ASSERT(g_mv_done && log_seen("not searched again"));
    // a game no scan gets through never tells its size: four such scans are enough
    none_file(NONE2(""));
    for (int i = 0; i < 10; i++) {   // every other one is a light walk
        ASSERT(g_cut_all >= 4u || !g_mv_done);
        frame_new(600u, 40u); g_scan.abort = PM4_ABORT_TIME;
        scan_done();
    }
    ASSERT(g_scene.kind == SCENE_NONE && g_mv_done);

    // an opening film has the depth and the draws of the play behind it, but nobody holds a stick
    memset(g_keep_p, 0, sizeof(g_keep_p));
    start("CUSA00001\n");
    feed("h-same-1920x1080"); goods(); idle();
    ASSERT(ZP.ok && ZP.addr == Z.addr);
    load_tab(tab("h-same-1920x1080"));
    g_play_scans = 0; g_stick_used = g_stick_n;
    for (int i = 0; i < 20; i++) cut_note(&g_scan);
    ASSERT(!g_play_scans);
    uint64_t t = 5000000u;
    for (int i = 0; i < 100; i++) { t += 16000u; gv_stick(t); }   // 1.6 s, looked at every 16 ms
    cut_note(&g_scan); ASSERT(!g_play_scans);
    for (int s = 0; s < 6; s++) { for (int i = 0; i < 180; i++) { t += 16000u; gv_stick(t); } cut_note(&g_scan); cut_note(&g_scan); }
    ASSERT(g_play_scans >= 6u && g_play_scans <= 9u);

    // shadow maps are no picture, alone or beside the scene; half width and a letterboxed scene are
    start("CUSA00001\n");
    frame_new(900u, 40u); shadow_rows(); ASSERT(z_pick(&g_scan) < 0);
    row_t z = Row(0x0e00000000ull, 1, 3, 7, 1920u, 817u, 1920u, 832u, 60u, PM4RT_SAMPLED), hw = Row(0x0e00000000ull, 1, 3, 7, 960u, 1080u, 1024u, 1088u, 60u, PM4RT_SAMPLED);
    one_row(&z, 2000u); ASSERT(z_pick(&g_scan) == 3);
    frame_new(900u, 40u); shadow_rows(); one_row(&hw, 2000u); ASSERT(z_pick(&g_scan) == 3);

    // dynamic resolution: the identified target keeps its generation and its trust at every step
    start("CUSA00001\n");
    row_t sc = Row(0x0b00000000ull, 1, 3, 7, 1920u, 1080u, 1920u, 1088u, 300u, PM4RT_SAMPLED), v = Row(0x0b08000000ull, 0, 5, 7, 1920u, 1080u, 1920u, 1088u, 300u, PM4RT_SAMPLED);
    for (int i = 0; i < 2; i++) { frame_new(600u, 40u); one_row(&sc, 2000u); one_row(&v, 2000u); scan_done(); }
    ASSERT(V.ok && V.wide && V.addr == v.base);
    V.id = 1;
    const uint32_t g0 = V.gen, lost = V.lost;
    static const uint16_t step[5][2] = { { 1600, 900 }, { 1536, 864 }, { 1728, 972 }, { 1600, 900 }, { 1920, 1080 } };
    for (int i = 0; i < 5; i++) {
        frame_new(600u, 40u); v.w = step[i][0]; v.h = step[i][1];
        one_row(&v, 2000u); mv_collect(&g_scan); (void)mvfg_pick();
        ASSERT(V.ok && V.id && V.gen == g0 && V.lost == lost && !(V.drs_seq & 1u) && canvas_v(&w, &h, d) && w == v.w && h == v.h);
    }
    // another allocation, another format, or a decode made for the size: another surface, as before
    for (int k = 0; k < 3; k++) {
        const typeof(V) keep = V;
        row_t o = v; o.w = 1600u; o.h = 900u;
        if (k == 0) o.pitch = 1664u; else if (k == 1) o.num = 0u; else strcpy(V.dec.name, "px*s");
        frame_new(600u, 40u); one_row(&o, 2000u); mv_collect(&g_scan);
        ASSERT(!V.ok && !V.id && V.lost == lost + 1u);
        V = keep; g_mvc_n = 0;
    }

    // two targets at one address: the one drawn last lies there. The other one, seen first and with more draws, says nothing about it
    for (int order = 0; order < 2; order++) {
        start("CUSA00001\n");
        row_t old = Row(0x0b08000000ull, 0, 5, 0, 1920u, 1080u, 1920u, 1088u, 90u, PM4RT_SAMPLED | PM4RT_ALIASED), now = Row(0x0b08000000ull, 0, 5, 7, 1920u, 1080u, 1920u, 1088u, 60u, PM4RT_SAMPLED);
        now.first = 100u; now.last = 150u;
        frame_new(600u, 40u); P.scans = 1;
        one_row(order ? &now : &old, 2000u); mv_collect(&g_scan);   // the other one alone first: a scan cut short
        ASSERT(g_mvc_n == 1);
        frame_new(600u, 40u); P.scans = 2;
        one_row(order ? &now : &old, 2000u); one_row(order ? &old : &now, 2000u); mv_collect(&g_scan);
        ASSERT(g_mvc_n == 1 && g_mvc[0].d.num == 7u && !(g_mvc[0].flags & PM4RT_ALIASED) && !g_mvc[0].whole);
    }
    printf("8 'none' ends the search of its own scene size only; a film is no play; shadow maps are no scene depth; dynamic resolution keeps the target; the last "
           "of two targets at an address counts\n");
}

int main(int argc, char **argv)
{
    snprintf(g_bb_dir, sizeof(g_bb_dir), "%s", argv[1]);
    part1(); part2(); part4(); part4b(); part5();
    part6(); part7(); part8();
    printf("all checks passed\n");
    return 0;
}
"""


def driver(tree: pathlib.Path, name: str, body: str):
    drv = SM.DRIVER_C
    pre = drv[:drv.index("static void run_t5_r1(")]
    m = "if (a >= 0x0700000000ull && a < 0x0701000000ull) {"
    assert pre.count(m) == 1
    pre = pre.replace(m, "if (a >= 0x0800000000ull && a < 0x1000000000ull) { *out_s = a & ~0xFFFFull; "
                         "*out_e = (a & ~0xFFFFull) + 0x4000000ull; *out_direct = 1; return 1; }\n    " + m)
    hook = 'fs_set(GV_DIR "/profile", "*\\n");'
    assert pre.count(hook) == 1
    pre = pre.replace(hook, hook + '\n    if (g_mvfg_txt) fs_set(GV_DIR "/mv_fg", g_mvfg_txt);'
                      '\n    for (int i = 0; i < 4; i++) if (g_keep_p[i][0]) fs_set(g_keep_p[i], g_keep_t[i]);')
    pre = pre.replace("static void reset_runtime(", "static const char *g_mvfg_txt;\n"
                      "static char g_keep_p[4][112], g_keep_t[4][1024];   // files that survive a restart\n"
                      "static void reset_runtime(", 1)
    d = OUT / name
    (d / "inc").mkdir(parents=True, exist_ok=True)
    (d / "inc" / "Common.h").write_text(SM.COMMON_H, encoding="utf-8")
    src, bc = d / "driver.c", d / "driver.bc"
    src.write_text(pre + body, encoding="utf-8")
    _, cc, lli = SM.find_toolchain()
    subprocess.run([cc, "--target=x86_64-pc-windows-msvc", "-O1", "-fno-builtin", "-w", "-DGV_FIT=1", "-I", str(d / "inc"),
                    "-I", str(tree / "classic" / "source"), "-I", str(tree / "overlay"), "-emit-llvm", "-c", str(src),
                    "-o", str(bc)], check=True, timeout=300)
    bb = d / "bb"
    bb.mkdir(exist_ok=True)
    for p in bb.iterdir():
        p.unlink()
    r = subprocess.run([lli, "--dlopen=msvcrt.dll", str(bc), str(bb)], capture_output=True, text=True, timeout=600)
    if r.returncode:
        print(r.stdout[-6000:], r.stderr[-3000:])
        raise SystemExit(f"{name}: exit {r.returncode}")
    return r.stdout


def base_tree() -> pathlib.Path:
    d = OUT / ("base_" + BASE)
    history_files.extract(BASE, d)
    return d


def part_same(frames: list) -> None:
    full = [f for f in frames if "-same-" in f["name"] or "-none-" in f["name"]]
    body = c_frames(full) + FEED + SAME_MAIN
    new, old = driver(ROOT, "same_new", body), driver(base_tree(), "same_base", body)
    a, b = new.split("== ")[1:], old.split("== ")[1:]
    assert len(a) == len(b) == 3 * len(full)
    square = named = 0
    line = re.compile(r"^GVW scan \d+: \d+ vector-like targets; depth .*$", re.M)   # which depth it names: once the one with the most draws, now the one that is taken
    for x, y in zip(a, b):
        p, q = line.findall(x), line.findall(y)
        assert len(p) == len(q)
        for i, j in zip(p, q):
            if i != j:
                assert re.search(r" (\d+)x\1 zdraws ", j) or "NOT the shape" in i, (i, j)      # it was a shadow map, or there is none but shadow maps
                named += 1
        x, y = line.sub("", x), line.sub("", y)
        p, q = x.splitlines()[0], y.splitlines()[0]
        m = re.search(r" \| Z 1 [0-9a-f]+ (\d+)x\1$", q)   # a frame without a scene: the base took a shadow map for the depth, which the canvas cannot read
        if m:
            assert p.split(" | ")[0] == q.split(" | ")[0] and p.endswith(" | Z 0 0000000000 0x0"), (p, q)
            square += 1
        elif x != y:
            for p, q in zip(x.splitlines(), y.splitlines()):
                if p != q:
                    raise SystemExit(f"{x.splitlines()[0]}\n new  {p}\n base {q}")
            raise SystemExit(f"{x.splitlines()[0]}: one log is longer")
    v = sum(" V 1 " in x.splitlines()[0] for x in a)
    print(f"3 {len(full)} frames of a 1920x1080 scene (or none) x 3 pin cases: log and decisions identical to {BASE} "
          f"({v} with a velocity target), but for {square} whose only depth is a square shadow map: none now; {named} lines name the depth that is taken, not the shadow map")


def main() -> None:
    frames = json.loads(FRAMES.read_text(encoding="utf-8"))
    out = driver(ROOT, "main", c_frames(frames) + FEED + MAIN)
    print(out.strip())
    assert "all checks passed" in out
    part_same(frames)
    print("test_scene_size: OK")


if __name__ == "__main__":
    main()
