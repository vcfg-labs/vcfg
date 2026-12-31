#!/usr/bin/env python3
"""Host tests of `shotseq N [stride]` (classic/source/shot_live.h): recorded frame pairs for tools/bench/hud_hold_bench.py.

  1. canvas_live.h: the camera vectors and depths are handed over with the conditions they are made under.
  2. The real shot_live.h in the harness of test_shot.py (-O0): the arguments; the plan of the copies for every count, stride and
     memory (sizes, no overlap, inside the allocation, the count cut to the memory, refused under 12, the headroom kept); the
     packets never take more room than those of `shot`; a run in the order of canvas_live.h with one vector buffer, two depth
     slots and one history that every frame overwrites; cut, hitch, shadow, no camera, no depth and a lost game frame keep their
     flags; a run that ends early is written; `shot` works after it.
  3. With the PC tools ($VCFG_SHOTSEQ_TOOLS: ps4ctl.py and shot_convert.py with shotseq): download, a damaged file stays on the
     console, the planes come back bit for bit in the pair folders, and hud_hold_bench.py runs on them.
"""
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import types
import zlib

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_shot as base  # noqa: E402

ROOT = base.ROOT
OUT = ROOT / "build" / "tests" / "shotseq"
TOOLS = pathlib.Path(os.environ.get("VCFG_SHOTSEQ_TOOLS", "E:/ngfg/port/scan/feat120/scratch/N28/shotseq"))
T = "CUSA05571"
W, H = 1920, 1080

# the run of the harness: 14 canvas frames. seq 1005 is a game frame without a canvas (the next one is cold)
SEQS = [1000, 1001, 1002, 1003, 1004, 1006, 1007, 1008, 1009, 1010, 1011, 1012, 1013, 1014]
NO_CAM, CUT, COLD, SHADOW, HITCH, NO_Z = 3, 4, 5, 8, 9, 11

MAIN_C = r'''
#define NF 14
static uint8_t *rd(const char *name, size_t want)
{
    FILE *f = fopen(name, "rb");
    ASSERT(f);
    uint8_t *p = (uint8_t *)malloc(want);
    ASSERT(p && fread(p, 1, want, f) == want && fgetc(f) == EOF);
    fclose(f);
    return p;
}

static void check_plan(uint32_t want, uint32_t stride, size_t ps, size_t room)
{
    ShotSeqPlan s;
    uint32_t n = shotseq_plan(&s, want, stride, ps, room);
    const size_t least = s.first + SHOT_TS_PAGE_BYTES + SHOTSEQ_MIN * s.entry;
    ASSERT((n == 0u) == (room < least || want < SHOTSEQ_MIN));
    if (!n) return;
    ASSERT(n >= SHOTSEQ_MIN && n <= want && s.need <= room && s.ts_off + SHOT_TS_PAGE_BYTES == s.need && SHOTSEQ_MAX * 32u <= SHOT_TS_PAGE_BYTES);
    ASSERT(n == want || s.need + s.entry > room);          /* not cut by more than needed */
    size_t end = 0;                                         /* in the order they lie in: every part starts behind the one before */
    static const uint32_t first[2] = { SHOTSEQ_A, SHOTSEQ_ZA }, rest[3] = { SHOTSEQ_B, SHOTSEQ_CAM, SHOTSEQ_ZB };
    const size_t sz[SHOT_PLANES] = { ps, ps, SHOTSEQ_CAM_BYTES, SHOTSEQ_Z_BYTES, SHOTSEQ_Z_BYTES };
    for (uint32_t i = 0; i < n; ++i) {
        for (int k = 0; k < 2 && stride == 1u && !i; ++k) { size_t o = shotseq_off(&s, i, first[k]); ASSERT(o >= end && !(o & 255u)); end = o + sz[first[k]]; }
        for (int k = 0; k < 3; ++k) { size_t o = shotseq_off(&s, i, rest[k]); ASSERT(o >= end && !(o & 255u)); end = o + sz[rest[k]]; }
        for (int k = 0; k < 2 && stride > 1u; ++k) { size_t o = shotseq_off(&s, i, first[k]); ASSERT(o >= end && !(o & 255u)); end = o + sz[first[k]]; }
    }
    ASSERT(end <= s.ts_off);
}

/* one small canvas frame: submitted, finished, harvested by the next build */
static int small_frame(uint32_t *dcb, uint32_t seq, uint8_t *a, uint8_t *b, uint8_t *cam, uint8_t *z, uint32_t reset)
{
    sim_canvas_harvest();
    ShotFrameInfo fi;
    make_fi(&fi, seq, 0u, "pc_out", a, a, b, 4096u);
    fi.cam_addr = (uint64_t)(uintptr_t)cam; fi.cam_bytes = SHOTSEQ_CAM_BYTES; fi.cammode = 1u;
    fi.za_addr = fi.zb_addr = (uint64_t)(uintptr_t)z; fi.z_bytes = SHOTSEQ_Z_BYTES;
    int entered = 0;
    uint32_t *p = shot_emit_pre(dcb, dcb + 4992u, &fi, &entered);
    int active = entered;
    if (active) p = shot_emit_post(p, dcb + 4992u, &fi, &active);
    volatile uint32_t *lbl = &m_slots[seq & 3u];
    *lbl = 0u;
    if (entered) shot_on_submit(seq, lbl, active);
    if (active) exec_dma_dcb(dcb, p, NULL, NULL);
    m_now += 16683ull;
    *lbl = seq; m_pend_seq = seq; m_pend_reset = m_reset_reason = reset;
    return active;
}

int main(void)
{
    snprintf(m_title, sizeof(m_title), "%s", "CUSA05571");
    static uint32_t dcb[4992];                              /* CV_DCB .. CV_DCB_END */
    ShotCmd c;
    uint32_t st = 0u;

    /* arguments */
    ASSERT(shotseq_parse_args("CUSA05571 24", m_title, &c, &st) == 0 && c.k == 24u && st == 1u && !strcmp(c.req, "none"));
    ASSERT(shotseq_parse_args("CUSA05571 64 60 req=ab-1", m_title, &c, &st) == 0 && c.k == 64u && st == 60u && !strcmp(c.req, "ab-1"));
    ASSERT(shotseq_parse_args("CUSA00001 24", m_title, &c, &st) == -1 && shotseq_parse_args("", m_title, &c, &st) == -1);
    static const char *const bad[] = { "CUSA05571", "CUSA05571 11", "CUSA05571 65", "CUSA05571 24 0", "CUSA05571 24 61", "CUSA05571 24 1 1",
                                       "CUSA05571 24x", "CUSA05571 0024", "CUSA05571 24 req=", "CUSA05571 24 req=a req=b", "CUSA05571 24 req=a/b", "CUSA05571 tier" };
    for (size_t i = 0; i < sizeof(bad) / sizeof(bad[0]); ++i) ASSERT(shotseq_parse_args(bad[i], m_title, &c, &st) == -2);

    /* the plan */
    for (uint32_t want = 0u; want <= SHOTSEQ_MAX; ++want)
        for (uint32_t stride = 1u; stride <= 3u; ++stride)
            for (size_t mb = 0u; mb <= 1300u; mb += 7u) { check_plan(want, stride, 0x800000u, mb << 20); check_plan(want, stride, 0x870000u, mb << 20); }
    {
        ShotSeqPlan s;
        ASSERT(shotseq_plan(&s, 36u, 1u, 0x800000u, (size_t)4 << 30) == 36u);
        printf("PLAN entry %zu first %zu own_a_entry ", s.entry, s.first);
        ASSERT(shotseq_plan(&s, 36u, 2u, 0x800000u, (size_t)4 << 30) == 36u);
        printf("%zu\n", s.entry);
    }

    /* memory: refused under 12 with nothing taken; the pool that holds more is used; the headroom stays */
    m_dm_free = 160ull << 20; m_flex_free = 100ull << 20;
    shotseq_handle_cmd("CUSA05571 24 req=low1", m_now);
    ASSERT(g_shot_state == SHOT_IDLE && !m_alloc_calls && logs_count("shotseq refused req=low1") == 1 && logs_contain("insufficient memory"));
    m_dm_free = 200ull << 20; m_flex_free = 300ull << 20;
    shotseq_handle_cmd("CUSA05571 64 req=flex1", m_now);
    ASSERT(g_shot_state == SHOT_CAPTURING && m_last_alloc_flex == 1 && g_shot_seq.n < 64u && logs_contain("CUT to the memory"));
    ASSERT(g_shot_mem_sz + SHOT_FLEX_HEADROOM <= m_flex_free && g_shot_mem_sz + g_shot_seq.entry + SHOT_FLEX_HEADROOM > m_flex_free);
    shot_handle_cmd("CUSA05571 1 req=dup1", m_now);
    ASSERT(logs_contain("shot refused req=dup1"));
    shot_on_quit();
    ASSERT(g_shot_state == SHOT_IDLE && m_alloc_calls == m_free_calls && logs_contain("shotseq aborted req=flex1: quit"));
    m_fg_off = 1; shotseq_handle_cmd("CUSA05571 24 req=nofg", m_now); m_fg_off = 0;
    ASSERT(g_shot_state == SHOT_IDLE && logs_contain("shotseq refused req=nofg: frame generation is not active"));

    /* a run at full size, 20 asked, memory for 14 */
    const size_t zb = SHOTSEQ_Z_BYTES, cb = SHOTSEQ_CAM_BYTES, lin = 1920u * 1080u * 4u, til = 1920u * 1088u * 4u;
    clear_logs();
    m_flex_free = 0u;
    m_dm_free = SHOT_DM_HEADROOM + 0x850000u + SHOT_TS_PAGE_BYTES + 14u * 0x8C0000u + 0x700000u;
    shotseq_handle_cmd("CUSA05571 20 req=run1", m_now);
    ASSERT(g_shot_state == SHOT_CAPTURING && g_shot_seq.n == NF && m_last_alloc_flex == 0);
    uint8_t *hist = rd("in_hist.raw", lin), *zslot[2] = { rd("in_z_prev.raw", zb), (uint8_t *)malloc(zb) }, *cam = (uint8_t *)calloc(1, cb);
    uint8_t *game = (uint8_t *)malloc(til);
    static const uint32_t seqs[NF] = { @SEQS@ };
    uint32_t zpar = 1u, dw_max = 0u, prev = 999u;
    for (uint32_t i = 0; i < NF; ++i) {
        char fn[64];
        snprintf(fn, sizeof(fn), "in_b_%u.raw", i); uint8_t *b = rd(fn, til);
        snprintf(fn, sizeof(fn), "in_cam_%u.raw", i); uint8_t *v = rd(fn, cb);
        snprintf(fn, sizeof(fn), "in_z_%u.raw", i); uint8_t *z = rd(fn, zb);
        if (seqs[i] != prev + 1u) sim_canvas_harvest();     /* the game frame in between had no canvas */
        sim_canvas_harvest();
        memcpy(game, b, til);
        const int has_cam = i != @NO_CAM@ && i != @COLD@, has_z = i != @NO_Z@, cold = seqs[i] != prev + 1u;
        ShotFrameInfo fi;
        make_fi(&fi, seqs[i], 0u, "pc_out", hist, hist, game, (uint32_t)til);
        fi.a_bytes = (uint32_t)lin;
        fi.flip_period_us = 16683u;
        fi.cold = (uint32_t)cold; fi.hitch_or_cold = (uint32_t)(cold || i == @HITCH@);
        fi.shadow = i == @SHADOW@; fi.cammode = (uint32_t)has_cam;
        if (has_cam) { fi.cam_addr = (uint64_t)(uintptr_t)cam; fi.cam_bytes = (uint32_t)cb; }
        if (has_z) {
            fi.zb_addr = (uint64_t)(uintptr_t)zslot[zpar]; fi.z_bytes = (uint32_t)zb; fi.z_flags = 1u;
            if (!cold) fi.za_addr = (uint64_t)(uintptr_t)zslot[zpar ^ 1u];
        }
        int entered = 0;
        uint32_t *mid = shot_emit_pre(dcb, dcb + 4992u, &fi, &entered);
        ASSERT(entered == 1);
        int active = entered;
        uint32_t *p = shot_emit_post(mid, dcb + 4992u, &fi, &active);
        ASSERT(active == 1);
        volatile uint32_t *lbl = &m_slots[seqs[i] & 3u];
        *lbl = 0u;
        shot_on_submit(seqs[i], lbl, active);
        if ((uint32_t)(p - dcb) > dw_max) dw_max = (uint32_t)(p - dcb);
        /* the GPU: our first part; the passes, which write the vectors, a depth slot, A's depth (canvas_look) and the history; our second part */
        size_t c1 = 0, c2 = 0; int t1 = 0, t2 = 0;
        exec_dma_dcb(dcb, mid, &c1, &t1);
        ASSERT(t1 == 2 && c1 == (i ? 0u : lin + zb));
        if (has_cam) memcpy(cam, v, cb);
        if (has_z) { memcpy(zslot[zpar], z, zb); memset(zslot[zpar ^ 1u], 0xEE, zb); }
        memset(hist, 0xDD, lin);
        exec_dma_dcb(mid, p, &c2, &t2);
        ASSERT(t2 == 2 && c2 == til + (has_cam ? cb : 0u) + (has_z ? zb : 0u));
        *lbl = seqs[i]; m_pend_seq = seqs[i]; m_pend_reset = m_reset_reason = i == @CUT@ ? 2u : cold ? 3u : 0u;
        memset(game, 0x77, til);                            /* the game draws into its buffer again */
        if (has_z) zpar ^= 1u;
        /* the IO thread leaves the finished frame to the next build, but for the last one */
        const uint32_t had = g_shot_captured;
        shot_io_tick(m_now);
        ASSERT(i + 1u < NF ? g_shot_captured == had && g_shot_state == SHOT_CAPTURING : g_shot_captured == NF && g_shot_state == SHOT_WRITING);
        m_now += 16683ull;
        prev = seqs[i];
        free(b); free(v); free(z);
    }
    ASSERT(dw_max == 178u);                                 /* `shot` takes 213 (test_shot.py) */
    pump_io_until_idle(400, 4000, NULL);
    ASSERT(m_alloc_calls == m_free_calls && logs_count("shotseq done req=run1 saved=14 first=0 last=13") == 1);
    ASSERT(logs_count("REMOTE: shotseq frame req=run1") == NF && logs_count("shotseq skip") == 0 && logs_count("REMOTE: shot ") == 0);

    /* it stops for good after 13 frames: they are written, the last one, which no build harvested, too */
    uint8_t *sa = (uint8_t *)calloc(1, 4096u), *sb = (uint8_t *)calloc(1, 4096u);
    m_dm_free = 700ull << 20;
    clear_logs();
    shotseq_handle_cmd("CUSA05571 40 req=short1", m_now);
    for (uint32_t i = 0; i < 13u; ++i) ASSERT(small_frame(dcb, 2000u + i, sa, sb, cam, zslot[0], 0u) == 1);
    m_pend_seq = 0u;
    m_now += SHOT_CAP_TIMEOUT_US + 1000ull;
    shot_io_tick(m_now);
    ASSERT(g_shot_state == SHOT_WRITING && g_shot_captured == 13u && logs_contain("CUT SHORT req=short1"));
    pump_io_until_idle(10, 4000, NULL);
    ASSERT(m_alloc_calls == m_free_calls && logs_count("shotseq done req=short1 saved=13 first=14 last=26") == 1);
    /* and after 5 it is given up */
    clear_logs();
    shotseq_handle_cmd("CUSA05571 40 req=short2", m_now);
    for (uint32_t i = 0; i < 5u; ++i) ASSERT(small_frame(dcb, 2100u + i, sa, sb, cam, zslot[0], 0u) == 1);
    sim_canvas_harvest();
    m_now += SHOT_CAP_TIMEOUT_US + 1000ull;
    shot_io_tick(m_now);
    ASSERT(g_shot_state == SHOT_IDLE && m_alloc_calls == m_free_calls && logs_count("shotseq aborted req=short2: timed out") == 1);

    /* stride 3: every third frame, each with its own A */
    clear_logs();
    shotseq_handle_cmd("CUSA05571 12 3 req=str3", m_now);
    uint32_t taken = 0u;
    for (uint32_t i = 0; i < 40u && g_shot_state == SHOT_CAPTURING; ++i) taken += (uint32_t)small_frame(dcb, 2200u + i, sa, sb, cam, zslot[0], 0u);
    sim_canvas_harvest();
    ASSERT(taken == 12u && g_shot_state == SHOT_WRITING);
    for (uint32_t i = 0; i < 12u; ++i) {
        ASSERT(g_shot_meta[i].seq == 2200u + 3u * i && g_shot_meta[i].gap == 0u);
        ASSERT(g_shot_meta[i].plane[SHOTSEQ_A].bytes == 4096u && g_shot_meta[i].plane[SHOTSEQ_ZA].bytes == zb);
    }
    pump_io_until_idle(10, 4000, NULL);

    /* no room in the command list: nothing is emitted, no frame counts */
    clear_logs();
    shotseq_handle_cmd("CUSA05571 12 req=room", m_now);
    for (uint32_t room = 0u; room < 178u; ++room) {
        ShotFrameInfo fi;
        make_fi(&fi, 2300u, 0u, "pc_out", game, game, game, (uint32_t)til);
        fi.a_bytes = (uint32_t)lin; fi.cam_addr = fi.za_addr = fi.zb_addr = (uint64_t)(uintptr_t)cam; fi.cam_bytes = (uint32_t)cb; fi.z_bytes = (uint32_t)zb;
        dcb[room] = 0xCAFEF00Du;
        int entered = 0;
        uint32_t *p = shot_emit_pre(dcb, dcb + room, &fi, &entered);
        int active = entered;
        if (entered) { uint32_t *q = shot_emit_post(p, dcb + room, &fi, &active); ASSERT(q == p && !active); shot_on_submit(2300u, &m_slots[0], active); }
        else ASSERT(p == dcb);
        ASSERT(dcb[room] == 0xCAFEF00Du && g_shot_inflight_seq == 0u && g_shot_in_build == 0u);
    }
    shot_on_quit();

    /* `shot` after it is the old one */
    clear_logs();
    shot_handle_cmd("CUSA05571 1 req=after", m_now);
    ShotFrameInfo fi;
    make_fi(&fi, 2400u, 0u, "pc_out", sa, sa, sb, 4096u);
    ASSERT(sim_canvas_frame(dcb, 4992u, &fi, 0u) == 1);
    sim_canvas_harvest();
    pump_io_until_idle(5, 100, NULL);
    ASSERT(logs_count("REMOTE: shot done req=after saved=1") == 1 && logs_count("shotseq") == 0 && m_alloc_calls == m_free_calls);
    printf("DWORDS %u\n", dw_max);
    return 0;
}
'''


def check_sources():
    cv = (ROOT / "classic/source/canvas_live.h").read_text(encoding="utf-8")
    sl = (ROOT / "classic/source/shot_live.h").read_text(encoding="utf-8")

    def struct(t):
        return " ".join(t[t.index("typedef struct {\n    uint64_t a_addr"):t.index("} ShotFrameInfo;")].split("/*")[0].split()), \
            [x.split("/*")[0].strip() for x in t[t.index("typedef struct {\n    uint64_t a_addr"):t.index("} ShotFrameInfo;")].splitlines()]
    assert struct(cv)[1] == struct(sl)[1], "ShotFrameInfo differs between canvas_live.h and shot_live.h"
    assert "#define CV_CAM_BYTES (480u * 270u * 4u)" in cv
    plan = (ROOT / "classic/source/canvas_plan.h").read_text(encoding="utf-8")
    assert "#define CV_DEPTH_BYTES 259200u" in plan and 480 * 270 * 2 == 259200
    # xcam8 and the passes lie between the two halves of the copy, the label behind both
    order = [cv.index(x) for x in ("p = shot_emit_pre(p, shot_dcb_end", "if (cammode) {   /* xcam8:", "p = shot_emit_post(p, shot_dcb_end", "    p = canvas_stamp(p, label, 0, seq);")]
    assert order == sorted(order), order
    main = (ROOT / "classic/source/main.c").read_text(encoding="utf-8")
    assert main.count('!strcmp(cmd, "shotseq")') == 1
    print("shotseq test 1/3: sources: OK")


def tex(rng, h, w):
    """a smooth random picture, 0..255"""
    g = rng.random((h // 24 + 2, w // 24 + 2, 3)) * 200 + 20
    y, x = np.arange(h) / 24.0, np.arange(w) / 24.0
    y0, x0 = y.astype(int), x.astype(int)
    fy, fx = (y - y0)[:, None, None], (x - x0)[None, :, None]
    return ((g[y0][:, x0] * (1 - fx) + g[y0][:, x0 + 1] * fx) * (1 - fy) + (g[y0 + 1][:, x0] * (1 - fx) + g[y0 + 1][:, x0 + 1] * fx) * fy)


def make_inputs(d: pathlib.Path, conv):
    """A camera that turns 12 px a frame over a picture, a text that stands; what the canvas would hold for each frame."""
    rng = np.random.default_rng(5571)
    world, other = tex(rng, H, W + 12 * 16), tex(rng, H, W + 12 * 16)
    text = (rng.random((40, 300)) < .3).repeat(2, 0).repeat(2, 1)
    want = []

    def picture(i, w):
        im = np.rint(w[:, 12 * i:12 * i + W]).astype(np.uint32)
        im[500:580, 600:1200][text] = 250
        return im

    def raw(im, linear):
        u = (im[..., 0] | im[..., 1] << 8 | im[..., 2] << 16 | 0xFF000000).astype("<u4")
        return conv.tile_u32(u, W, 1 if linear else 0, 8 if linear else 10)
    hist = picture(0, world)
    (d / "in_hist.raw").write_bytes(raw(hist, True))
    z_prev = rng.random((270, 480)).astype("<f2")
    (d / "in_z_prev.raw").write_bytes(z_prev.tobytes())
    for i in range(len(SEQS)):
        im = picture(i + 1, other if i >= CUT else world)
        cam = np.zeros((270, 480, 2), "<f2")
        cam[..., 0] = 12.0                      # A(p + v) = B(p): the picture went left by 12
        cam[0, i] = np.nan                      # tells the frames apart
        z = rng.random((270, 480)).astype("<f2")
        (d / f"in_b_{i}.raw").write_bytes(raw(im, False))
        (d / f"in_cam_{i}.raw").write_bytes(cam.tobytes())
        (d / f"in_z_{i}.raw").write_bytes(z.tobytes())
        want.append((im, cam.tobytes(), z.tobytes()))
    return hist, z_prev.tobytes(), want


def run_harness(d: pathlib.Path):
    OUT.mkdir(parents=True, exist_ok=True)
    src, exe = OUT / "shotseq_host.c", OUT / ("shotseq_host.exe" if os.name == "nt" else "shotseq_host")
    code = base.HARNESS_C[:base.HARNESS_C.index("int main(int argc")] + MAIN_C
    for k, v in dict(SEQS=", ".join(f"{s}u" for s in SEQS), NO_CAM=NO_CAM, CUT=CUT, COLD=COLD, SHADOW=SHADOW, HITCH=HITCH, NO_Z=NO_Z).items():
        code = code.replace(f"@{k}@", str(v))
    src.write_text(code, encoding="utf-8")
    clang = base.LLVM / ("clang.exe" if os.name == "nt" else "clang")
    r = subprocess.run([str(clang), "-O0", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-D_CRT_SECURE_NO_WARNINGS", f"-I{ROOT / 'classic' / 'source'}", str(src), "-o", str(exe)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    r = subprocess.run([str(exe)], cwd=str(d), capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not list(d.glob("*.tmp"))
    metas = [json.loads((d / f"shotseq-{T}-{i}.json").read_text(encoding="utf-8")) for i in range(len(SEQS))]
    for i, m in enumerate(metas):
        assert (m["kind"], m["seq"], m["shot_count"], m["asked"], m["stride"], m["req"]) == ("shotseq", SEQS[i], 14, 20, 1, "run1"), m
        have = {p for p, v in m["planes"].items() if v["bytes"]}
        want = {"b", "cam", "zb"} | ({"a", "za"} if i == 0 else set())
        want -= ({"cam"} if i in (NO_CAM, COLD) else set()) | ({"zb"} if i == NO_Z else set())
        assert have == want, (i, have)
        for p, v in m["planes"].items():
            f = d / f"shotseq-{T}-{i}-{p}.raw"
            assert f.exists() == bool(v["bytes"]), f
            if v["bytes"]:
                raw = f.read_bytes()
                assert len(raw) == v["bytes"] and f"{zlib.crc32(raw):08x}" == v["crc32"], f
        assert m["reset_reason"] == (2 if i == CUT else 3 if i == COLD else 0) and m["gap"] == (1 if i == COLD else 0), (i, m)
        assert (m["cold"], m["hitch_or_cold"]) == (int(i == COLD), int(i in (COLD, HITCH))) and m["shadow"] == int(i == SHADOW), (i, m)
        assert m["cammode"] == int(i not in (NO_CAM, COLD)) and m["z_reversed"] == int(i != NO_Z)
    print("shotseq test 2/3: shot_live.h (-O0):", " | ".join(r.stdout.split("\n")).strip(" |"))


def load_tools():
    if not all((TOOLS / f).is_file() and "shotseq" in (TOOLS / f).read_text(encoding="utf-8") for f in ("ps4ctl.py", "shot_convert.py")):
        return None
    mods = []
    for name in ("shot_convert", "ps4ctl"):
        spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
        sys.modules[name] = mod = importlib.util.module_from_spec(spec)      # ps4ctl imports the converter by this name
        sys.dont_write_bytecode = True
        spec.loader.exec_module(mod)
        mods.append(mod)
    return mods


def check_tools(conv, ctl, d: pathlib.Path, hist, z_prev, want):
    files = {p.name: p.read_bytes() for p in d.glob(f"shotseq-{T}-*") if int(p.stem.split("-")[2]) < len(SEQS)}
    console, lines, sent = dict(files), [], []

    class Ftp:
        def nlst(self, _):
            return list(console)

        def retrbinary(self, cmd, cb):
            n = cmd.rsplit("/", 1)[-1]
            if n not in console:
                raise ctl.ftplib.error_perm("550 no file")
            cb(console[n])

        def storbinary(self, cmd, f):
            console[cmd.rsplit("/", 1)[-1]] = f.read()

        def rename(self, a, b):
            console[b.rsplit("/", 1)[-1]] = console.pop(a.rsplit("/", 1)[-1])

        def delete(self, p):
            del console[p.rsplit("/", 1)[-1]]

        def quit(self):
            pass

    class Clock:                                  # the plugin answers while the PC sleeps
        now = 1000.0
        strftime = staticmethod(lambda *_: "20260101-000000")

        def time(self):
            return self.now

        def sleep(self, s):
            self.now += s
            if "remote.txt" in console:
                sent.append(console.pop("remote.txt").decode())
                req = sent[-1].split("req=")[1].strip()
                for n in [n for n in console if n.endswith(".json")]:
                    console[n] = files[n].replace(b'"req":"run1"', f'"req":"{req}"'.encode())
                lines.append("REMOTE: shotseq done req=foreign saved=2 first=50 last=51 trigger=immediate tier=0 dir=/data")
                lines.append(answer.replace("REQ", req))
    ctl._ftp, ctl.time = Ftp, Clock()
    ctl.own_console, ctl.klog_receiver_alive = (lambda: None), (lambda: True)
    ctl.status = lambda: {"code": "200", "title": T}
    ctl.live_mark, ctl.live_since, ctl.probe_log = (lambda: len(lines)), (lambda m: "\n".join(lines[m:])), (lambda: "")
    ctl.socket = types.SimpleNamespace()          # nothing here may reach a network
    answer = "REMOTE: shotseq refused req=REQ: insufficient memory"
    assert ctl.shotseq(20, out=d / "no") == 1 and sent[-1].startswith(f"shotseq {T} 20 1 req=") and set(console) == set(files)
    assert ctl.shotseq(11) == 2 and ctl.shotseq(20, expect_title="CUSA00001") == 1 and len(sent) == 1
    # one damaged file: that frame stays on the console, the others go, a second call fetches it
    answer = "REMOTE: shotseq done req=REQ saved=14 first=0 last=13 trigger=immediate tier=0 dir=/data"
    out = d / "got"
    victim = f"shotseq-{T}-6-cam.raw"
    console[victim] = b"\x01" + files[victim][1:] if files[victim][0] != 1 else b"\x02" + files[victim][1:]
    assert ctl.shotseq(20, out=out, convert=False) == 1
    assert set(console) == {n for n in files if n.split("-")[2].split(".")[0] == "6"}, sorted(console)
    console[victim] = files[victim]
    assert ctl.shotseq_get(T, "", 6, 6, out) == 0 and not console
    for n, raw in files.items():
        if n.endswith(".raw"):
            assert (out / n).read_bytes() == raw, n

    rect = [600, 500, 1200, 580]
    s = conv.convert_seq(out, text_rects=[rect])
    # frame 1005 was lost: 1006 has no A; every other frame makes a pair
    assert s["pairs"] == 13 and [x["seq"] for x in s["skipped"]] == [1006] and s["longest_run"] == 8 and s["cuts"] == 1, s
    assert abs(s["fps"] - 59.94) < .01 and s["blockiness"] < 1.5 and s["camera_shadow"] == 1 and s["with_camera"] == 12, s
    pairs = {}
    for p in sorted((out / "pairs").glob("pair_*")):
        m = json.loads((p / "meta.json").read_text(encoding="utf-8"))
        pairs[m["frame_b"]] = (p, m)
    for i, seq in enumerate(SEQS):
        if seq == 1006:
            continue
        p, m = pairs[seq]
        assert m["frame_a"] == seq - 1 and m["text_rect"] == [rect] and (m["w"], m["h"]) == (W, H)
        a_im, a_z = (hist, z_prev) if i == 0 else (want[i - 1][0], want[i - 1][2])
        for name, im in (("a.rgba", a_im), ("b.rgba", want[i][0])):
            got = np.fromfile(p / name, np.uint8).reshape(H, W, 4)
            assert np.array_equal(got[..., :3], im) and (got[..., 3] == 255).all(), (seq, name)
        nan = lambda f: np.isnan(np.fromfile(p / f, "<f2")).all()      # noqa: E731
        assert nan("cam.bin") if i == NO_CAM else (p / "cam.bin").read_bytes() == want[i][1], seq
        assert nan("depth_b.bin") if i == NO_Z else (p / "depth_b.bin").read_bytes() == want[i][2], seq
        assert nan("depth_a.bin") if i == NO_Z + 1 else (p / "depth_a.bin").read_bytes() == a_z, seq
        assert m["missing"] == (["cam"] if i == NO_CAM else ["depth_b"] if i == NO_Z else ["depth_a"] if i == NO_Z + 1 else [])
        assert (m["camera"], m["camera_shadow"], m["cut"], m["hitch"]) == (int(i != NO_CAM), int(i == SHADOW), int(i == CUT), int(i == HITCH)), m
        if i not in (NO_CAM, CUT):              # along the vectors A is B, but for the text
            assert m["camera_fit"]["camera_255"] < .35 * m["camera_fit"]["still_255"] and m["camera_fit"]["median_px"] == 12, m
    try:
        conv.convert_seq(out)
    except FileExistsError:
        pass
    else:
        raise AssertionError("pairs were written over")

    bench = ROOT / "tools" / "bench" / "hud_hold_bench.py"
    r = subprocess.run([sys.executable, "-W", "error", str(bench), str(out / "pairs")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    rows = [x.split() for x in r.stdout.splitlines() if x.startswith("pair_")]
    assert len(rows) == 13 and "# totals pairs 13" in r.stdout, r.stdout
    hits = {int(x[1].split(">")[1]): int(x[2].split("/")[0]) for x in rows}
    cuts = {int(x[1].split(">")[1]): int(x[-1]) for x in rows}
    assert hits[1000] > 0 and hits[1010] > 0 and hits[1003] == 0, hits      # the text is found, and not without vectors
    assert cuts[1004] == 1 and cuts[1007] == 2 and not any(v for k, v in cuts.items() if k not in (1004, 1007)), cuts
    print("shotseq test 3/3: download, converter, hud_hold_bench.py:", r.stdout.splitlines()[-4].strip("# "))


if __name__ == "__main__":
    check_sources()
    tools = load_tools()
    with tempfile.TemporaryDirectory(prefix="shotseq-") as td:
        d = pathlib.Path(td)
        made = make_inputs(d, tools[0] if tools else base.shot_convert)
        run_harness(d)
        if tools:
            check_tools(*tools, d, *made)
        else:
            print(f"SKIPPED: download and converter, needs ps4ctl.py and shot_convert.py with shotseq in {TOOLS} ($VCFG_SHOTSEQ_TOOLS)")
    print("test_shotseq: OK")
