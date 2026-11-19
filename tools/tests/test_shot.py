#!/usr/bin/env python3
"""Host tests for TASK SHOT:
  1. Source guards & LF line endings (#if VCFG_DEV_REMOTE isolation in main.c / canvas_live.h / shot_live.h)
  2. Real C shot_live.h host harness (compiled via clang):
     - FIPS 180-4 SHA-256 vectors
     - Command parser (valid/default/tier/req, invalid K/title/flags)
     - State machine: command during no FG, allocation refused (headroom guard + OOM),
       pool selection (CUSA08519 DM vs CUSA01113 Flex vs CUSA00207 refused),
       normal K=3 capture with simulated GPU PACKET3_DMA_DATA execution + atomic file write + SHA-256 + free,
       tier wait + tier switch mid-capture, tier 20 s timeout fallback,
       two commands in a row, game quits mid-capture (retired & unretired), capture timeout
  3. Converter (tools/shot/shot_convert.py):
     - Bijection + round-trip on synthetic tiled 8-bit (0x80002200, 0x80000000) & 10-bit (0x88000000, 0x88002200)
     - ycocg420 history decoding
     - 3-up strip, |G-(A+B)/2| heat map, automatic B[0] tiled vs A[1] linear DETILE-CHECK
     - Real triple from E:/ngfg/cap08519/run/bench_0000.json (both rgba16le and quantized tiled raw round-trip)
"""
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image

HERE = pathlib.Path(__file__).resolve().parent
ROOT = pathlib.Path(os.environ.get("VCFG_TEST_ROOT", str(HERE.parents[1]))).resolve()
OUT = ROOT / "build" / "tests" / "shot"
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
LLVM = pathlib.Path(CFG["llvm_bin"])

sys.path.insert(0, str(ROOT / "tools" / "shot"))
import shot_convert  # noqa: E402


# ---- 1. Source guards & LF checks ----
def check_source_guards():
    for rel in ("classic/source/shot_live.h", "classic/source/canvas_live.h", "classic/source/main.c"):
        raw = (ROOT / rel).read_bytes()
        assert b"\r\n" not in raw, f"{rel} contains CRLF line endings"

    for rel in ("classic/source/main.c", "classic/source/canvas_live.h"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        stack = []
        for no, line in enumerate(text.splitlines(), 1):
            s = line.strip()
            if s.startswith("#if"):
                is_dev = (s == "#if VCFG_DEV_REMOTE") or (s == "#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE")
                stack.append(is_dev)
            elif s.startswith("#el"):
                if stack:
                    stack[-1] = False
            elif s.startswith("#endif"):
                stack.pop()
            elif any(tok in line for tok in ("shot_live.h", "ShotFrameInfo", "shot_emit_", "shot_on_", "shot_io_tick", "shot_handle_cmd")):
                assert any(stack), f"{rel}:{no} references shot outside VCFG_DEV_REMOTE guard: {s}"
        assert not stack, f"unbalanced #if in {rel}"

    sl = (ROOT / "classic/source/shot_live.h").read_text(encoding="utf-8")
    assert "#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE" in sl
    print("shot test 1/3: source guards & LF line endings: OK")


# ---- 2. Real C shot_live.h host harness ----
HARNESS_C = r'''
#define VCFG_DEV_REMOTE 1
#define SHOT_HOST_TEST 1

#include <stdint.h>
#include <stddef.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#include <io.h>
#define shot_unlink_impl _unlink
#else
#include <unistd.h>
#define shot_unlink_impl unlink
#endif

#define ASSERT(x) do { if (!(x)) { fprintf(stderr, "ASSERT FAILED line %d: %s\n", __LINE__, #x); exit(1); } } while (0)

static uint64_t m_now = 10000000ull;
static size_t   m_dm_free = 340ull << 20;
static size_t   m_flex_free = 11ull << 20;
static int      m_alloc_fail = 0;
static int      m_alloc_calls = 0, m_free_calls = 0;
static int      m_last_alloc_flex = -1;
static void    *m_last_freed_va = NULL;
static uint32_t m_bw = 1920, m_bh = 1080, m_pitch = 1920;
static int      m_canvas = 1, m_fg_off = 0, m_fault = 0, m_mbuf = 1;
static uint32_t m_reset_reason = 0;
static uint32_t m_hud_file = 0x000e711bu, m_hud_act = 0x000e711bu;
static int32_t  m_hud_prot = 1;
static char     m_title[16] = "CUSA08519";
static char     m_dir[256] = ".";
static char     m_logs[64][320];
static int      m_log_n = 0;

static void clear_logs(void) { m_log_n = 0; }
static int logs_contain(const char *sub)
{
    for (int i = 0; i < m_log_n; ++i)
        if (strstr(m_logs[i], sub)) return 1;
    return 0;
}

static uint64_t shot_now_us(void) { return m_now; }
static size_t   shot_dm_avail(void) { return m_dm_free; }
static size_t   shot_flex_avail(void) { return m_flex_free; }
static void    *shot_alloc_dm_onion(size_t sz, long *phys_out)
{
    if (m_alloc_fail) return NULL;
    m_alloc_calls++;
    m_last_alloc_flex = 0;
    if (phys_out) *phys_out = 0x10000000L;
    /* Cap host malloc size by scaling? No: test uses small plane_bytes via override? Wait: 72 MB fits easily in host RAM! */
    void *p = malloc(sz);
    ASSERT(p != NULL);
    return p;
}
static void *shot_alloc_flex(size_t sz)
{
    if (m_alloc_fail) return NULL;
    m_alloc_calls++;
    m_last_alloc_flex = 1;
    void *p = malloc(sz);
    ASSERT(p != NULL);
    return p;
}
static void shot_free_mem_raw(void *va, long phys, size_t sz, int is_flex)
{
    (void)phys; (void)sz; (void)is_flex;
    m_free_calls++;
    m_last_freed_va = va;
    free(va);
}
static void shot_fg_ready(uint32_t *w, uint32_t *h, uint32_t *pitch, int *canvas, int *fg_off, int *fault, int *mbuf)
{
    *w = m_bw; *h = m_bh; *pitch = m_pitch;
    *canvas = m_canvas; *fg_off = m_fg_off; *fault = m_fault; *mbuf = m_mbuf;
}
static uint32_t shot_read_reset_reason(void) { return m_reset_reason; }
static void shot_hud_state(uint32_t *file_p, uint32_t *act_p, int32_t *prot)
{
    *file_p = m_hud_file; *act_p = m_hud_act; *prot = m_hud_prot;
}
static const char *shot_title(void) { return m_title; }
static void shot_unlink(const char *p) { shot_unlink_impl(p); }
static void shot_usleep(uint32_t us) { m_now += us; }
#define SHOT_DIR "%s"
static void shot_log(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    if (m_log_n < 64) {
        vsnprintf(m_logs[m_log_n], sizeof(m_logs[0]), fmt, ap);
        m_log_n++;
    }
    va_end(ap);
}

/* Override SHOT_DIR cleanly via macro to m_dir using a tiny helper */
#undef SHOT_DIR
#include "shot_live.h"

/* Simulate GPU execution of PACKET3_DMA_DATA packets inside a DCB slice [start..end) */
static int exec_dma_dcb(const uint32_t *start, const uint32_t *end, size_t *bytes_copied_out)
{
    int packets = 0;
    size_t total = 0;
    const uint32_t *p = start;
    while (p < end) {
        uint32_t hdr = *p++;
        uint32_t op = (hdr >> 8) & 0xFFu;
        uint32_t nbody = ((hdr >> 16) & 0x3FFFu) + 1u;
        ASSERT(p + nbody <= end);
        if (op == 0x50u) {
            ASSERT(nbody == 6u);
            uint32_t ctrl = p[0];
            uint64_t src = (uint64_t)p[1] | ((uint64_t)(p[2] & 0xFFFFu) << 32);
            uint64_t dst = (uint64_t)p[3] | ((uint64_t)(p[4] & 0xFFFFu) << 32);
            uint32_t sz_w = p[5];
            ASSERT(ctrl == 0x80000000u);
            ASSERT((sz_w & 0x40000000u) != 0u);
            uint32_t n = sz_w & 0x1FFFFFu;
            ASSERT(n > 0u && n <= 0x100000u);
            memcpy((void *)(uintptr_t)dst, (const void *)(uintptr_t)src, n);
            total += n;
            packets++;
        } else if (op == 0x58u) {
            ASSERT(nbody == 6u);
        } else {
            ASSERT(0 && "unexpected PM4 opcode in shot DCB slice");
        }
        p += nbody;
    }
    if (bytes_copied_out) *bytes_copied_out = total;
    return packets;
}

static void fill_pattern(uint8_t *buf, size_t len, uint8_t seed)
{
    for (size_t i = 0; i < len; ++i) buf[i] = (uint8_t)((i * 31u + seed * 17u + (i >> 8)) & 0xFFu);
}

static void make_fi(ShotFrameInfo *fi, uint32_t seq, uint32_t tier, const char *pass,
                    uint8_t *a, uint8_t *g, uint8_t *b, uint32_t bytes)
{
    memset(fi, 0, sizeof(*fi));
    fi->a_addr = (uint64_t)(uintptr_t)a;
    fi->g_addr = (uint64_t)(uintptr_t)g;
    fi->b_addr = (uint64_t)(uintptr_t)b;
    fi->seq = seq;
    fi->format = 0x80002200u; fi->dfmt = 10u;
    fi->width = 1920u; fi->height = 1080u; fi->pitch = 1920u;
    fi->tiling_mode = 0u; fi->tile_idx = 10u; fi->neo = 0u;
    fi->a_w = 1920u; fi->a_h = 1080u; fi->a_pitch = 1920u; fi->a_tiling = 1u; fi->a_tile_idx = 8u; fi->a_bytes = bytes;
    fi->g_w = 1920u; fi->g_h = 1080u; fi->g_pitch = 1920u; fi->g_tiling = 0u; fi->g_tile_idx = 10u; fi->g_bytes = bytes;
    fi->b_w = 1920u; fi->b_h = 1080u; fi->b_pitch = 1920u; fi->b_tiling = 0u; fi->b_tile_idx = 10u; fi->b_bytes = bytes;
    fi->gov_tier = tier;
    fi->lite_level = 0; fi->cv_720 = 0;
    fi->pcmode = (tier == 0u) ? 1u : 0u;
    fi->mvmode = 1u; fi->shadow = 0u;
    fi->gmv_flags = 141u;
    fi->flip_period_us = 33366u; fi->route = 1u;
    fi->out_pass = pass;
}

int main(int argc, char **argv)
{
    ASSERT(argc >= 2);
    snprintf(m_dir, sizeof(m_dir), "%s", argv[1]);

    /* 1. SHA-256 NIST vectors */
    {
        char h[65];
        shot_sha256_hex((const uint8_t *)"", 0, h);
        ASSERT(strcmp(h, "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855") == 0);
        shot_sha256_hex((const uint8_t *)"abc", 3, h);
        ASSERT(strcmp(h, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad") == 0);
        const char *m2 = "abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq";
        shot_sha256_hex((const uint8_t *)m2, strlen(m2), h);
        ASSERT(strcmp(h, "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1") == 0);
    }

    /* 2. Command parser */
    {
        ShotCmd c;
        ASSERT(shot_parse_args("CUSA08519", "CUSA08519", &c) == 0 && c.k == 3u && c.wait_tier == 0 && strcmp(c.req, "none") == 0);
        ASSERT(shot_parse_args("CUSA08519 1", "CUSA08519", &c) == 0 && c.k == 1u && c.wait_tier == 0);
        ASSERT(shot_parse_args("CUSA08519 8 tier req=deadbeef", "CUSA08519", &c) == 0 && c.k == 8u && c.wait_tier == 1 && strcmp(c.req, "deadbeef") == 0);
        ASSERT(shot_parse_args("CUSA08519 tier req=0123abcd", "CUSA08519", &c) == 0 && c.k == 3u && c.wait_tier == 1 && strcmp(c.req, "0123abcd") == 0);
        ASSERT(shot_parse_args("CUSA08519 tier 2", "CUSA08519", &c) == 0 && c.k == 2u && c.wait_tier == 1);
        ASSERT(shot_parse_args("CUSA00207 3", "CUSA08519", &c) == -1 && strcmp(c.title, "CUSA00207") == 0);
        ASSERT(shot_parse_args("", "CUSA08519", &c) == -1);
        ASSERT(shot_parse_args("CUSA08519 0", "CUSA08519", &c) == -2);
        ASSERT(shot_parse_args("CUSA08519 9", "CUSA08519", &c) == -2);
        ASSERT(shot_parse_args("CUSA08519 3 4", "CUSA08519", &c) == -2);
        ASSERT(shot_parse_args("CUSA08519 tier tier", "CUSA08519", &c) == -2);
        ASSERT(shot_parse_args("CUSA08519 req=", "CUSA08519", &c) == -2);
        ASSERT(shot_parse_args("CUSA08519 req=bad!char", "CUSA08519", &c) == -2);
        ASSERT(shot_parse_args("CUSA08519 bogus", "CUSA08519", &c) == -2);
    }

    /* 3. Refusal during no FG */
    {
        clear_logs(); m_canvas = 0;
        shot_handle_cmd("CUSA08519 3 req=nofg0001", m_now);
        ASSERT(g_shot_state == SHOT_IDLE && m_alloc_calls == 0 && m_log_n == 1 && logs_contain("shot refused req=nofg0001"));
        m_canvas = 1; m_fg_off = 1; clear_logs();
        shot_handle_cmd("CUSA08519 3 req=nofg0002", m_now);
        ASSERT(g_shot_state == SHOT_IDLE && m_alloc_calls == 0 && m_log_n == 1 && logs_contain("shot refused req=nofg0002"));
        m_fg_off = 0; m_fault = 1; clear_logs();
        shot_handle_cmd("CUSA08519 3 req=nofg0003", m_now);
        ASSERT(g_shot_state == SHOT_IDLE && m_alloc_calls == 0 && m_log_n == 1 && logs_contain("shot refused req=nofg0003"));
        m_fault = 0;
    }

    /* 4. Refusal on insufficient headroom (CUSA00207 profile: 10 MB DM, 23 MB Flex) + OOM */
    {
        m_dm_free = 10ull << 20; m_flex_free = 23ull << 20; clear_logs();
        shot_handle_cmd("CUSA08519 3 req=lowm0001", m_now);
        ASSERT(g_shot_state == SHOT_IDLE && m_alloc_calls == 0 && m_log_n == 1 && logs_contain("insufficient memory"));

        /* CUSA01113 profile: 100 MB DM (< 72+64), 394 MB Flex -> must choose Flex */
        m_dm_free = 100ull << 20; m_flex_free = 394ull << 20; clear_logs();
        shot_handle_cmd("CUSA08519 3 req=flex0001", m_now);
        ASSERT(g_shot_state == SHOT_CAPTURING && m_last_alloc_flex == 1);
        shot_on_quit();
        ASSERT(g_shot_state == SHOT_IDLE && m_alloc_calls == m_free_calls);

        /* Allocation failure */
        m_dm_free = 340ull << 20; m_flex_free = 11ull << 20; m_alloc_fail = 1; clear_logs();
        shot_handle_cmd("CUSA08519 2 req=oom00001", m_now);
        ASSERT(g_shot_state == SHOT_IDLE && m_log_n == 1 && logs_contain("allocation failed"));
        m_alloc_fail = 0;
    }

    /* 5. Normal K=3 capture (CUSA08519 profile: 340 MB DM, 11 MB Flex -> dm_onion), GPU DMA_DATA, SHA-256, JSON, free */
    const uint32_t test_bytes = 65536u;
    uint8_t *surf_a = (uint8_t *)malloc(test_bytes);
    uint8_t *surf_g = (uint8_t *)malloc(test_bytes);
    uint8_t *surf_b = (uint8_t *)malloc(test_bytes);
    ASSERT(surf_a && surf_g && surf_b);
    uint32_t dcb[512];
    volatile uint32_t gpu_label = 0;
    {
        m_dm_free = 340ull << 20; m_flex_free = 11ull << 20; clear_logs();
        shot_handle_cmd("CUSA08519 3 req=norm0001", m_now);
        ASSERT(g_shot_state == SHOT_CAPTURING && m_last_alloc_flex == 0);

        /* Two commands in a row while capturing: second must be ignored */
        shot_handle_cmd("CUSA08519 2 req=dup00001", m_now);
        ASSERT(logs_contain("shot ignored req=dup00001"));
        ASSERT(g_shot_state == SHOT_CAPTURING && g_shot_want_k == 3u);

        for (uint32_t f = 0; f < 3u; ++f) {
            fill_pattern(surf_a, test_bytes, (uint8_t)(10u + f * 3u));
            fill_pattern(surf_g, test_bytes, (uint8_t)(11u + f * 3u));
            fill_pattern(surf_b, test_bytes, (uint8_t)(12u + f * 3u));
            ShotFrameInfo fi;
            make_fi(&fi, 500u + f, 0u, "pc_out", surf_a, surf_g, surf_b, test_bytes);
            int entered = 0;
            uint32_t *p = shot_emit_pre(dcb, dcb + 512, &fi, &entered);
            ASSERT(entered == 1);
            int active = entered;
            uint32_t *mid_p = p;
            p = shot_emit_post(p, dcb + 512, &fi, &active);
            ASSERT(active == 1);
            shot_on_submit(500u + f, &gpu_label, active);

            /* Simulate GPU executing DMA_DATA packets */
            size_t c1 = 0, c2 = 0;
            ASSERT(exec_dma_dcb(dcb, mid_p, &c1) >= 1 && c1 == test_bytes);
            ASSERT(exec_dma_dcb(mid_p, p, &c2) >= 2 && c2 == 2u * test_bytes);
            gpu_label = 500u + f;
            shot_on_gpu_done(500u + f, 0u);
            m_now += 33366ull;
        }
        ASSERT(g_shot_state == SHOT_WRITING);
        shot_io_tick(m_now);
        ASSERT(g_shot_state == SHOT_IDLE);
        ASSERT(m_alloc_calls == m_free_calls);
        ASSERT(logs_contain("shot done req=norm0001 saved=3 first=0 last=2 trigger=immediate"));
    }

    /* 6. Tier wait + tier switch mid-capture (frame 0: tier=1 gmv_gather, frame 1: tier=2 tr_gather_fast, frame 2: tier=0 pc_out) */
    {
        clear_logs();
        shot_handle_cmd("CUSA08519 3 tier req=tier0001", m_now);
        ASSERT(g_shot_state == SHOT_WAIT_TIER);

        /* While tier == 0 for 5 s, nothing captured */
        for (int s = 0; s < 5; ++s) {
            m_now += 1000000ull;
            ShotFrameInfo fi;
            make_fi(&fi, 600u + (uint32_t)s, 0u, "pc_out", surf_a, surf_g, surf_b, test_bytes);
            int entered = 0;
            uint32_t *p = shot_emit_pre(dcb, dcb + 512, &fi, &entered);
            ASSERT(entered == 0 && p == dcb);
            shot_io_tick(m_now);
            ASSERT(g_shot_state == SHOT_WAIT_TIER);
        }

        /* Now tier drops to 1, then 2, then back to 0 mid-capture */
        const uint32_t tiers[3] = { 1u, 2u, 0u };
        const char *passes[3] = { "gmv_gather", "tr_gather_fast", "pc_out" };
        for (uint32_t f = 0; f < 3u; ++f) {
            fill_pattern(surf_a, test_bytes, (uint8_t)(40u + f));
            fill_pattern(surf_g, test_bytes, (uint8_t)(50u + f));
            fill_pattern(surf_b, test_bytes, (uint8_t)(60u + f));
            ShotFrameInfo fi;
            make_fi(&fi, 700u + f, tiers[f], passes[f], surf_a, surf_g, surf_b, test_bytes);
            int entered = 0;
            uint32_t *p = shot_emit_pre(dcb, dcb + 512, &fi, &entered);
            ASSERT(entered == 1);
            int active = entered;
            uint32_t *mid_p = p;
            p = shot_emit_post(p, dcb + 512, &fi, &active);
            ASSERT(active == 1);
            shot_on_submit(700u + f, &gpu_label, active);
            size_t c1 = 0, c2 = 0;
            exec_dma_dcb(dcb, mid_p, &c1);
            exec_dma_dcb(mid_p, p, &c2);
            gpu_label = 700u + f;
            shot_on_gpu_done(700u + f, f == 2u ? 1u : 0u);
            m_now += 33366ull;
        }
        ASSERT(g_shot_state == SHOT_WRITING);
        shot_io_tick(m_now);
        ASSERT(g_shot_state == SHOT_IDLE && m_alloc_calls == m_free_calls);
        ASSERT(logs_contain("shot done req=tier0001 saved=3 first=3 last=5 trigger=tier tier=1"));
    }

    /* 7. Tier wait 20 s timeout fallback */
    {
        clear_logs();
        shot_handle_cmd("CUSA08519 1 tier req=tout0001", m_now);
        ASSERT(g_shot_state == SHOT_WAIT_TIER);
        m_now += SHOT_TIER_WAIT_US + 1000ull;
        ShotFrameInfo fi;
        make_fi(&fi, 800u, 0u, "pc_out", surf_a, surf_g, surf_b, test_bytes);
        int entered = 0;
        uint32_t *p = shot_emit_pre(dcb, dcb + 512, &fi, &entered);
        ASSERT(entered == 1);
        int active = entered;
        uint32_t *mid_p = p;
        p = shot_emit_post(p, dcb + 512, &fi, &active);
        shot_on_submit(800u, &gpu_label, active);
        ASSERT(g_shot_state == SHOT_WAIT_GPU);
        exec_dma_dcb(dcb, mid_p, NULL);
        exec_dma_dcb(mid_p, p, NULL);
        gpu_label = 800u;
        /* Let IO thread detect label directly without canvas_harvest */
        shot_io_tick(m_now);
        ASSERT(g_shot_state == SHOT_IDLE && m_alloc_calls == m_free_calls);
        ASSERT(logs_contain("shot done req=tout0001 saved=1 first=6 last=6 trigger=tier_timeout tier=0"));
    }

    /* 8. Game quits mid-capture (both retired and unretired GPU) */
    {
        clear_logs();
        shot_handle_cmd("CUSA08519 3 req=quit0001", m_now);
        ShotFrameInfo fi;
        make_fi(&fi, 900u, 0u, "pc_out", surf_a, surf_g, surf_b, test_bytes);
        int entered = 0;
        uint32_t *p = shot_emit_pre(dcb, dcb + 512, &fi, &entered);
        int active = entered;
        p = shot_emit_post(p, dcb + 512, &fi, &active);
        shot_on_submit(900u, &gpu_label, active);
        gpu_label = 900u; /* GPU retired */
        shot_on_quit();
        ASSERT(g_shot_state == SHOT_IDLE && m_alloc_calls == m_free_calls);
        ASSERT(logs_contain("shot cancelled req=quit0001: quit") && logs_contain("retired=1"));

        /* Unretired GPU on quit: must NOT free staging VA */
        clear_logs();
        int before_free = m_free_calls;
        shot_handle_cmd("CUSA08519 2 req=quit0002", m_now);
        void *leaked_va = g_shot_mem;
        make_fi(&fi, 901u, 0u, "pc_out", surf_a, surf_g, surf_b, test_bytes);
        entered = 0;
        p = shot_emit_pre(dcb, dcb + 512, &fi, &entered);
        active = entered;
        p = shot_emit_post(p, dcb + 512, &fi, &active);
        shot_on_submit(901u, &gpu_label, active);
        /* gpu_label stays 900 (not 901) */
        shot_on_quit();
        ASSERT(g_shot_state == SHOT_IDLE && m_free_calls == before_free);
        ASSERT(logs_contain("shot cancelled req=quit0002: quit") && logs_contain("retired=0"));
        free(leaked_va); /* clean up host memory in test */
    }

    /* 9. Capture timeout when FG stops after arming */
    {
        clear_logs();
        int before_free = m_free_calls;
        shot_handle_cmd("CUSA08519 3 req=tmo00001", m_now);
        ASSERT(g_shot_state == SHOT_CAPTURING);
        m_now += SHOT_CAP_TIMEOUT_US + 1000ull;
        shot_io_tick(m_now);
        ASSERT(g_shot_state == SHOT_IDLE && m_free_calls == before_free + 1);
        ASSERT(logs_contain("shot aborted req=tmo00001: timed out"));
    }

    free(surf_a); free(surf_g); free(surf_b);
    printf("C harness OK: alloc=%d free=%d next_n=%u\n", m_alloc_calls, m_free_calls, g_shot_next_n);
    return 0;
}
'''


def run_c_harness():
    OUT.mkdir(parents=True, exist_ok=True)
    # Replace SHOT_DIR with m_dir cleanly by defining SHOT_DIR via a small helper macro in the harness
    code = HARNESS_C.replace(
        '#undef SHOT_DIR\n#include "shot_live.h"',
        '#define SHOT_DIR "."\n#include "shot_live.h"',
    )
    src = OUT / "shot_host.c"
    exe = OUT / ("shot_host.exe" if os.name == "nt" else "shot_host")
    src.write_text(code, encoding="utf-8")
    clang = LLVM / ("clang.exe" if os.name == "nt" else "clang")
    r = subprocess.run(
        [str(clang), "-O1", "-Wall", "-Wextra", "-Wno-unused-function",
         f"-I{ROOT / 'classic' / 'source'}", str(src), "-o", str(exe)],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        raise RuntimeError(f"clang failed:\n{r.stdout}\n{r.stderr}")

    with tempfile.TemporaryDirectory(prefix="shot-c-test-") as td:
        tdp = pathlib.Path(td)
        run = subprocess.run([str(exe), str(tdp)], cwd=str(tdp), capture_output=True, text=True)
        if run.returncode != 0:
            raise RuntimeError(f"C harness failed ({run.returncode}):\n{run.stdout}\n{run.stderr}")
        # Verify the 7 triples written by cases 5, 6, 7 (indices 0..6)
        for idx in range(7):
            jp = tdp / f"shot-CUSA08519-{idx}.json"
            assert jp.exists(), f"missing {jp.name}"
            meta = json.loads(jp.read_text(encoding="utf-8"))
            assert meta["title"] == "CUSA08519" and meta["index"] == idx
            for part in ("a", "g", "b"):
                rp = tdp / f"shot-CUSA08519-{idx}-{part}.raw"
                raw = rp.read_bytes()
                assert len(raw) == meta["planes"][part]["bytes"] == 65536
                assert hashlib.sha256(raw).hexdigest() == meta["planes"][part]["sha256"]
        # Verify tier switch metadata on indices 3, 4, 5
        m3 = json.loads((tdp / "shot-CUSA08519-3.json").read_text(encoding="utf-8"))
        m4 = json.loads((tdp / "shot-CUSA08519-4.json").read_text(encoding="utf-8"))
        m5 = json.loads((tdp / "shot-CUSA08519-5.json").read_text(encoding="utf-8"))
        assert (m3["gov_tier"], m3["out_pass"], m3["trigger"]) == (1, "gmv_gather", "tier")
        assert (m4["gov_tier"], m4["out_pass"], m4["trigger"]) == (2, "tr_gather_fast", "tier")
        assert (m5["gov_tier"], m5["out_pass"], m5["reset_reason"]) == (0, "pc_out", 1)
        m6 = json.loads((tdp / "shot-CUSA08519-6.json").read_text(encoding="utf-8"))
        assert m6["trigger"] == "tier_timeout" and m6["gov_tier"] == 0
        print("shot test 2/3: C shot_live.h parser + state machine + DMA_DATA + SHA-256 + JSON:", run.stdout.strip())


# ---- 3. Converter tests (synthetic tiled + 10-bit + ycocg420 + real cap08519 triple) ----
def test_converter():
    # 3a. Bijection over 1920x1088 for both Liverpool variants
    for var in ("liverpool", "liverpool_b"):
        idx = shot_convert._display_2dthin_map(1088, 1920, variant=var)
        flat = idx.ravel()
        assert flat.size == 1920 * 1088
        assert np.unique(flat).size == flat.size and flat.min() == 0 and flat.max() == flat.size - 1

    # 3b. Synthetic 8-bit (0x80002200 RGBA & 0x80000000 BGRA) and 10-bit (0x88000000 & 0x88002200) tiled round-trip
    w, h, pitch = 1920, 1080, 1920
    yy = np.arange(h, dtype=np.uint32)[:, None]
    xx = np.arange(w, dtype=np.uint32)[None, :]
    r8 = (xx * 255 // (w - 1)) & 0xFF
    g8 = (yy * 255 // (h - 1)) & 0xFF
    b8 = (((xx >> 4) ^ (yy >> 4)) * 17) & 0xFF

    # 0x80002200: byte0=R, byte1=G, byte2=B, byte3=255
    u8_rgba = (r8 | (g8 << 8) | (b8 << 16) | (np.uint32(0xFF) << 24)).astype("<u4")
    tiled = shot_convert.tile_u32(u8_rgba, pitch, 0, 10)
    assert len(tiled) == 1920 * 1088 * 4
    det = shot_convert.detile_u32(tiled, w, h, pitch, 0, 10)
    assert np.array_equal(det, u8_rgba)
    rgb = shot_convert.decode_pixels_float(det, 0x80002200, 10)
    assert np.allclose(rgb[..., 0], r8 / 255.0) and np.allclose(rgb[..., 2], b8 / 255.0)

    # 0x80000000: byte0=B, byte1=G, byte2=R, byte3=255
    u8_bgra = (b8 | (g8 << 8) | (r8 << 16) | (np.uint32(0xFF) << 24)).astype("<u4")
    det_b = shot_convert.detile_u32(shot_convert.tile_u32(u8_bgra, pitch, 0, 10), w, h, pitch, 0, 10)
    rgb_b = shot_convert.decode_pixels_float(det_b, 0x80000000, 10)
    assert np.allclose(rgb_b, rgb)

    # 0x88000000 (10-bit A2R10G10B10: [9:0]=B, [19:10]=G, [29:20]=R)
    r10 = (xx * 1023 // (w - 1)) & 0x3FF
    g10 = (yy * 1023 // (h - 1)) & 0x3FF
    b10 = ((xx + yy) & 0x3FF)
    u10_bgr = (b10 | (g10 << 10) | (r10 << 20) | (np.uint32(3) << 30)).astype("<u4")
    det10 = shot_convert.detile_u32(shot_convert.tile_u32(u10_bgr, pitch, 0, 10), w, h, pitch, 0, 10)
    assert np.array_equal(det10, u10_bgr)
    rgb10 = shot_convert.decode_pixels_float(det10, 0x88000000, 9)
    assert np.allclose(rgb10[..., 0], r10 / 1023.0) and np.allclose(rgb10[..., 1], g10 / 1023.0) and np.allclose(rgb10[..., 2], b10 / 1023.0)
    # 0x88002200 (10-bit A2B10G10R10: [9:0]=R, [19:10]=G, [29:20]=B)
    u10_rgb = (r10 | (g10 << 10) | (b10 << 20) | (np.uint32(3) << 30)).astype("<u4")
    rgb10_2 = shot_convert.decode_pixels_float(u10_rgb, 0x88002200, 9)
    assert np.allclose(rgb10_2, rgb10)

    # 3c. ycocg420 history decoding
    y_plane = np.full((h, w), 128, dtype=np.uint8)
    cc_plane = np.full((h // 2, w // 2, 2), 128, dtype=np.uint8)
    yc_rgb = shot_convert.decode_ycocg420_float(y_plane.tobytes() + cc_plane.tobytes(), w, h)
    assert yc_rgb.shape == (h, w, 3) and np.allclose(yc_rgb, 128.0 / 255.0, atol=1e-3)

    # 3d. Full 2-frame synthetic shot conversion (with B[0] tiled vs A[1] linear DETILE-CHECK)
    with tempfile.TemporaryDirectory(prefix="shot-conv-") as td:
        tdp = pathlib.Path(td)
        frames_u32 = [u8_rgba, np.roll(u8_rgba, 16, axis=1), np.roll(u8_rgba, 32, axis=1)]
        for i in range(2):
            a_raw = shot_convert.tile_u32(frames_u32[i], pitch, 1, 8)         # linear history
            g_u32 = np.roll(frames_u32[i], 8, axis=1)                         # shifted midpoint
            g_raw = shot_convert.tile_u32(g_u32, pitch, 0, 10)                # tiled mid
            b_raw = shot_convert.tile_u32(frames_u32[i + 1], pitch, 0, 10)    # tiled B
            for part, data in (("a", a_raw), ("g", g_raw), ("b", b_raw)):
                (tdp / f"shot-CUSA08519-{i}-{part}.raw").write_bytes(data)
            meta = {
                "schema": 1, "title": "CUSA08519", "req": "syn00001", "index": i, "seq": 100 + i,
                "format": 0x80002200, "dfmt": 10, "width": w, "height": h, "pitch": pitch,
                "tiling_mode": 0, "tile_idx": 10, "out_pass": "pc_out", "gov_tier": 0,
                "pcmode": 1, "mvmode": 1, "shadow": 0, "cold": 0,
                "planes": {
                    "a": {"width": w, "height": h, "pitch": pitch, "tiling_mode": 1, "tile_idx": 8, "layout": "rgba",
                          "bytes": len(a_raw), "sha256": hashlib.sha256(a_raw).hexdigest()},
                    "g": {"width": w, "height": h, "pitch": pitch, "tiling_mode": 0, "tile_idx": 10, "layout": "rgba",
                          "bytes": len(g_raw), "sha256": hashlib.sha256(g_raw).hexdigest()},
                    "b": {"width": w, "height": h, "pitch": pitch, "tiling_mode": 0, "tile_idx": 10, "layout": "rgba",
                          "bytes": len(b_raw), "sha256": hashlib.sha256(b_raw).hexdigest()},
                },
            }
            (tdp / f"shot-CUSA08519-{i}.json").write_text(json.dumps(meta), encoding="utf-8")
        res = shot_convert.convert_path(tdp)
        assert len(res) == 2
        assert np.allclose(res[0]["imgs"]["b"], res[1]["imgs"]["a"])
        with Image.open(tdp / "png" / "shot-CUSA08519-0-strip.png") as strip_im:
            assert strip_im.size == (w * 3 + 4, h)
        with Image.open(tdp / "png" / "shot-CUSA08519-0-heat.png") as heat_im:
            assert heat_im.size == (w, h)

    # 3e. Real triple from E:/ngfg/cap08519/run/bench_0000.json (if present on host)
    cap_json = pathlib.Path("E:/ngfg/cap08519/run/bench_0000.json")
    if cap_json.exists():
        sample_out = pathlib.Path("E:/ngfg/port/scan/neonshot/cap08519_check")
        res_real = shot_convert.convert_path(cap_json, out_dir=sample_out, strip_scale=0.5)
        assert len(res_real) == 1
        st = res_real[0]["stats"]
        assert 0.1 < st["mean_255"] < 80.0 and st["p99_255"] > st["mean_255"]
        # Also test round-trip through 8-bit tiled shot format using the real pixels
        with tempfile.TemporaryDirectory(prefix="shot-real-tiled-") as td:
            tdp = pathlib.Path(td)
            imgs = res_real[0]["imgs"]
            for part, (tm, ti) in (("a", (1, 8)), ("g", (0, 10)), ("b", (0, 10))):
                u8 = shot_convert.to_u8(imgs[part]).astype(np.uint32)
                u32 = (u8[..., 0] | (u8[..., 1] << 8) | (u8[..., 2] << 16) | (np.uint32(0xFF) << 24)).astype("<u4")
                raw = shot_convert.tile_u32(u32, pitch, tm, ti)
                (tdp / f"shot-CUSA08519-0-{part}.raw").write_bytes(raw)
            planes = {}
            for part, (tm, ti) in (("a", (1, 8)), ("g", (0, 10)), ("b", (0, 10))):
                raw = (tdp / f"shot-CUSA08519-0-{part}.raw").read_bytes()
                planes[part] = {"width": w, "height": h, "pitch": pitch, "tiling_mode": tm, "tile_idx": ti,
                                "layout": "rgba", "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
            meta = {"schema": 1, "title": "CUSA08519", "req": "real0001", "index": 0, "seq": 4080,
                    "format": 0x80002200, "dfmt": 10, "width": w, "height": h, "pitch": pitch,
                    "tiling_mode": 0, "tile_idx": 10, "out_pass": "bench_mid", "gov_tier": 0,
                    "pcmode": 0, "mvmode": 0, "shadow": 0, "planes": planes}
            (tdp / "shot-CUSA08519-0.json").write_text(json.dumps(meta), encoding="utf-8")
            res_rt = shot_convert.convert_path(tdp)
            assert abs(res_rt[0]["stats"]["mean_255"] - st["mean_255"]) < 0.25
        print(f"shot test 3/3: converter synthetic (8-bit/10-bit/tiled/ycocg) + real cap08519 triple (mean={st['mean_255']:.2f}/255): OK")
    else:
        print("shot test 3/3: converter synthetic (8-bit/10-bit/tiled/ycocg) OK (cap08519 absent)")


if __name__ == "__main__":
    check_source_guards()
    run_c_harness()
    test_converter()
