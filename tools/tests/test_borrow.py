#!/usr/bin/env python3
"""borrow (classic/source/borrow.h): a display buffer the game never shows as the target of the generated frame. The real header runs
here on a fake game: which buffer counts as idle, every reason not to take one, and every reason to give it back before the next flip."""
import pathlib
import subprocess
import tempfile

import host_cc

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"


def read(n):
    return (SRC / n).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


HDR, MAIN = read("borrow.h"), read("main.c")
T = r"""
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <malloc.h>
#define aligned_alloc(a, n) _aligned_malloc(n, a)
#endif
#define VCFG_NETPOOL 1
#define LOG_DIR "/x"
#define VCFG_TRACE_VERSION "9.9"
#define MEM_BORROW 5
static char g_log[8192];
#define STAGE(...) do { size_t k_ = strlen(g_log); snprintf(g_log + k_, sizeof(g_log) - k_, __VA_ARGS__); strncat(g_log, "\n", sizeof(g_log) - strlen(g_log) - 1); } while (0)
typedef struct { uint64_t start, end; int prot, type, flex, direct, pooled, committed; } MppVq;
typedef struct { uint32_t format, tilingMode, aspectRatio, width, height, pitchInPixel, option, reserved0; uint64_t reserved1; } VoAttr;
static char g_title_id[] = "CUSA00001";
static int g_np_mem, g_mbuf_state, g_mid1080, g_canvas_mode, armed, flag = 1, lost_file, wrote_file, direct = 1, prot = 0x33, unreadable;
static uint64_t g_cv_np_scan, base, size, grown;
#define ONE 0x10000u
static int mem_on(int i) { return i == MEM_BORROW && flag; }
static void mem_arm(int i) { armed |= 1 << i; }
static void mem_disarm(int i) { armed &= ~(1 << i); }
static int mpp_ps4_vq(uint64_t va, MppVq *q)
{
    memset(q, 0, sizeof(*q));
    if (va < base || va >= base + size) return -1;
    q->start = base; q->end = base + size + grown; q->direct = direct; q->prot = prot; q->type = 3;
    return 0;
}
static int vcfg_probe_copy(void *d, const void *s, size_t n) { if (unreadable) return 0; memcpy(d, s, n); return 1; }
static size_t safe_surface_stride(void) { return ONE; }
static int sceKernelOpen(const char *p, int f, int m) { (void)p; (void)m; if (f) { wrote_file++; return 3; } return lost_file ? 3 : -1; }
static long sceKernelWrite(int fd, const void *p, size_t n) { (void)fd; (void)p; return (long)n; }
static int sceKernelClose(int fd) { (void)fd; return 0; }
static int flag_fd_text(int fd, char *t, size_t n) { if (fd < 0) return 0; snprintf(t, n, "x v=9.9"); return 1; }
static int mark_holds(const char *c, const char *v) { return strstr(c, v) != NULL; }
#include "h.h"
static int fails;
#define CHECK(c) do { if (!(c)) { printf("line %d: %s\n%s", __LINE__, #c, g_log); fails++; } } while (0)
static uint8_t *mem;
static uint64_t now;
static VoAttr A = { .format = 0x80000000u, .width = 1920, .height = 1080, .pitchInPixel = 1920 };
static int writes = -1, still;   // the game writes into this buffer without showing it; still: it shows one picture only
static void reset(int n, uint32_t step)
{
    void *va[8];
    memset(&g_br, 0, sizeof(g_br)); g_log[0] = 0;
    g_np_mem = g_mbuf_state = g_canvas_mode = armed = lost_file = wrote_file = unreadable = still = 0;
    g_cv_np_scan = grown = 0; direct = 1; prot = 0x33; flag = 1; writes = -1;
    memset(mem, 0, size);
    for (int i = 0; i < n; i++) va[i] = mem + (size_t)i * step;
    br_reg(0, n, va, &A);
}
static void run(int flips, int turn)
{
    for (int f = 0; f < flips; f++) {
        if (writes >= 0) mem[(size_t)writes * ONE] = (uint8_t)f;
        br_flip(still ? 0 : f % turn);
        now += 16667u;
        br_io_tick(now);
    }
}
static uint64_t take(void)
{
    const uint64_t t = br_find(ONE);
    if (t) { g_cv_np_scan = t; g_np_mem = 1; g_mbuf_state = 1; }
    return t;
}
int main(void)
{
    size = 8 * ONE; mem = aligned_alloc(ONE, size); base = (uint64_t)(uintptr_t)mem;
    reset(3, ONE); run(120, 2);
    CHECK(take() == base + 2 * ONE && g_br.state == BR_ON && armed);
    run(599, 2); CHECK(g_mbuf_state == 1 && armed);
    run(1, 2); CHECK(!armed);
    run(3000, 2); CHECK(g_mbuf_state == 1);
    br_flip(2);                                       // the game shows it: stopped at this very flip
    CHECK(g_mbuf_state == -1 && g_br.state == BR_ENDED && strstr(g_log, "the game shows it"));
    g_mbuf_state = 1; br_flip(0); CHECK(g_mbuf_state == -1);     // a later set-up does not turn it on again
    CHECK(!take());

    reset(3, ONE); run(120, 3); CHECK(!take() && !armed);        // all three turn
    reset(2, ONE); run(120, 2); CHECK(!take());
    reset(3, ONE); run(89, 2); CHECK(!take());                   // too early
    reset(3, ONE); writes = 2; run(120, 2); CHECK(!take());      // drawn into, never shown
    reset(3, ONE); run(120, 2); mem[2 * ONE] = 9; CHECK(!take());  // the last look counts too
    reset(3, ONE); still = 1; run(120, 2); CHECK(!take() && strstr(g_log, "does not turn"));
    reset(3, ONE / 2); run(120, 2); CHECK(!take() && strstr(g_log, "shares memory"));
    reset(3, ONE); g_br.t.b[2].key.w = 1280; run(120, 2); CHECK(!take() && strstr(g_log, "another size"));
    reset(3, ONE); unreadable = 1; run(120, 2); CHECK(!take());
    reset(3, ONE); run(120, 2); direct = 0; CHECK(!take());
    reset(3, ONE); run(120, 2); prot = 0x03; CHECK(!take());
    reset(3, ONE); run(120, 2); lost_file = 1; CHECK(!take());
    reset(3, ONE); run(60, 2); { void *v[1] = { mem + 2 * ONE }; br_reg(2, 1, v, &A); } run(60, 2); CHECK(!take());   // registered a second ago

    reset(3, ONE); run(120, 2); CHECK(take());
    { void *v[2] = { mem, mem + ONE }; br_reg(0, 2, v, &A); }
    CHECK(g_mbuf_state == 1); br_flip(0); CHECK(g_mbuf_state == -1 && !g_br.lost);
    reset(3, ONE); run(120, 2); CHECK(take()); grown = ONE; br_flip(0); CHECK(g_mbuf_state == -1 && !armed);
    reset(3, ONE); run(120, 2); CHECK(take()); g_np_mem = 0; g_mbuf_state = 1; br_flip(0); br_flip(1); CHECK(g_mbuf_state == 1 && g_br.state == BR_ENDED);   // a new scan-out of our own is not touched
    CHECK(!br_refused(-1));
    reset(3, ONE); run(120, 2); CHECK(br_find(ONE) && br_refused((int32_t)0x80290005) && !armed && g_br.lost && !br_refused(-1));
    now += 1000000; br_io_tick(now); CHECK(wrote_file == 1);
    return fails != 0;
}
"""
IDLE_LOG = r"""
int main(void)   // without the flag: the count only
{
    size = 8 * ONE; mem = aligned_alloc(ONE, size); base = (uint64_t)(uintptr_t)mem;
    reset(3, ONE); flag = 0; run(3700, 2);
    CHECK(strstr(g_log, "borrow: 1 of 3 registered game buffers idle at flip 60") && strstr(g_log, ": idx 2 for 60"));
    CHECK(strstr(g_log, "at flip 360") && strstr(g_log, "(never shown)"));
    CHECK(g_br.state == BR_OFF && !g_br.t.b[2].nsig && !armed && !g_mbuf_state);
    char s[24]; int all;
    CHECK(br_list(&g_br.t, s, sizeof(s), &all) == 1 && all == 3 && strlen(s) < sizeof(s));
    return fails != 0;
}
"""


def build(hdr, t=T):
    with tempfile.TemporaryDirectory() as d:
        p = pathlib.Path(d)
        (p / "h.h").write_text(hdr, encoding="utf-8")
        (p / "t.c").write_text(t, encoding="utf-8")
        r = subprocess.run(host_cc.cmd("-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-Wno-format-truncation", "-Wno-unknown-warning-option", "-Wno-unused-but-set-global", str(p / "t.c"), "-o", str(p / "t.exe"), cc=host_cc.find("cc", "gcc", "clang")),
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        r = subprocess.run([str(p / "t.exe")], capture_output=True, text=True, timeout=30)
        return r.returncode, r.stdout


MUTANTS = [
    ("else if (b->sig != sig) b->changed = t->n;", ""),
    ("if (br_idle(t, i) < BR_IDLE) return b->seen", "if (0) return b->seen"),
    ("return turning >= 2 ? NULL", "return turning >= 0 ? NULL"),
    ("if (!ok) { b->nsig = 0; return; }", "(void)ok;"),
    ('if (idx == g_br.idx) br_end("the game shows it", 1);\n        else if', "if"),
    ('else if (g_br.moved) br_end("the game registered buffers again", 0);', ""),
    ("|| q.start != g_br.lo || q.end != g_br.hi", ""),
    ("ours && g_mbuf_state == 1", "g_mbuf_state == 1"),
    ("if (o->va < b->va + one && b->va < o->va + one)", "if (one == 1)"),
    ("if (br_idle(&g_br.t, i) >= BR_IDLE) br_sample(i, one);", ""),
]


def main():
    for t in (T, T[:T.index("int main(void)")] + IDLE_LOG):
        rc, out = build(HDR, t)
        assert rc == 0, out
    for a, b in MUTANTS:
        assert HDR.count(a) == 1, a
        rc, _ = build(HDR.replace(a, b))
        assert rc != 0, f"mutant lives: {a}"

    beta = MAIN[MAIN.index("k_beta_on[] = {"):]
    assert '"borrow"' not in beta[:beta.index("};")], "off without its file"
    use = MAIN.index("mem_on(MEM_BORROW)")
    assert MAIN.count("br_find(one)") == 1 and use < MAIN.index("br_find(one)") < use + 200
    assert "!m && !g_canvas_mode" in MAIN[use - 80:use]
    # both hooks look before anything of the flip is built or an early return
    inner = MAIN[MAIN.index("static int32_t flip_inner_ex(int has_wl"):]
    assert inner.index("br_flip((int)index)") < inner.index("owed_again(")
    vo = MAIN[MAIN.index("int32_t sceVideoOutSubmitFlip_hook(int32_t handle, int32_t index, uint32_t mode, int64_t arg)\n{"):]
    assert "if (!vcfg_in_submit_get()) { br_flip(index);" in vo[:vo.index("vt_rec(")]
    # a refusal is not written down as the memory pool's
    ref = MAIN[MAIN.index("if (r1 < 0 && g_np_mem)"):]
    assert ref.index("br_refused(r1)") < ref.index("np_scan_refused_write(r1)")
    assert MAIN.count("br_reg(startIndex, bufferNum, addresses, attr);") == 1 and MAIN.count("br_io_tick(sceKernelGetProcessTime());") == 1
    print("PASS")


if __name__ == "__main__":
    main()
