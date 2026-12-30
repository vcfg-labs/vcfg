"""CUSA06381 vout-path GPU-synchronized flips: run the real helpers from classic/source/main.c as host bitcode.

Locks the hardware fix for the present-copy deadlock at frame 122 (CPU flips of our mid/copy reached the screen before
the GPU wrote them; the copy's WaitFlipDone then waited forever): only CUSA06381 takes the SubmitAndFlip path, the
placeholder it builds is the prepareFlip tail the gnm path already recognizes, and every failure falls back to CPU flips.

And the plate without a generated frame: our pass goes out by itself, is waited for, and the CPU flips. In 2.38-beta3 and beta4 its flip went
behind it on the GPU, so that no frame came on the screen before the counter was drawn on it. With the next list of the game in the
ring in front of it, a list that waits for this flip, two players' games stood still for good (CUSA00035, CUSA01069): test_vout_letgo.py.
Requires the configured LLVM tools; no console or plugin execution is involved.
"""
import json
import pathlib
import re
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[2]
cfg = json.loads((ROOT / 'config.json').read_text())
text = (ROOT / 'classic/source/main.c').read_text()


def function(name):
    start = re.search(r'^static [^\n]+\b' + name + r'\([^\n]*\)\n\{', text, re.M).start()
    pos = text.index('{', start)
    depth = 1
    end = pos + 1
    while depth:
        depth += (text[end] == '{') - (text[end] == '}')
        end += 1
    return text[start:end]


def require(pattern, what):
    if not re.search(pattern, text, re.S):
        raise SystemExit('vout gpu flip: missing ' + what)


# The vout hook must gate the GPU path on the title + present copy, and keep the CPU flips as the fallback.
require(r'int gpu_flip = vout_gpu_flip_title\(\) && !g_canvas_mode && dcb8 && g_pcopy_on && second_flip && !third_flip &&\s+'
        r'show_idx != u_idx', 'gpu_flip gate (title + no canvas + DCB8 area + present copy + mid/real pair)')
require(r'if \(!gpu_flip\) s_rc = vout_submit_dcb\(mine, n\);', 'CPU submit when the GPU flip is off or failed')
require(r'if \(!gpu_flip\) vr1 = vo_submit_flip_raw\(handle, \(int32_t\)flip_idx', 'CPU mid flip fallback')
require(r'show_idx = u_idx;\s+\}\s+\}\s+if \(vr2 != 0\)\s+vr2 = vo_submit_flip_raw\(handle, \(int32_t\)show_idx',
        'CPU real flip fallback to the game buffer')
# Every other title with a present copy (review block 4, 1): no CPU flip of the copy before the GPU has written it. The real lines of the hook.
i = text.index('if (!g_canvas_mode && !gpu_flip && second_flip && show_idx != u_idx &&')
if not text.index('if (!gpu_flip) s_rc = vout_submit_dcb(mine, n);') < i < text.index('if (!gpu_flip) vr1 = vo_submit_flip_raw('):
    raise SystemExit('vout gpu flip: the wait is not between the submit and the first CPU flip')
wait_block = text[i:text.index('\n                }', i) + len('\n                }')]
# From the choice of the flip to the submit by the CPU: the real lines of the hook
i = text.index('int gpu_flip = vout_gpu_flip_title()')
j = text.index('if (vo_hfr && cv_built && raw_dt_us', i)
k = text.index('if (!gpu_flip) s_rc = vout_submit_dcb(mine, n);', j)
m = text.index('if (!gpu_flip) vr1 = vo_submit_flip_raw(handle, (int32_t)flip_idx, mode, arg);', k)
if not k < text.index('if (alone && s_rc == 0) osd_vout_wait(vo_t_own);', k) < m:
    raise SystemExit('vout gpu flip: the plate is not waited for between its submit and the flip')
send_block = text[i:j] + '\n' + ''.join(text[x:text.index('\n', x) + 1] for x in (k, m))
# The gnm path recognizes game flip tails with this predicate; our placeholder must satisfy it.
require(r"t64\[0\] == 0xC03E1000u && \(t64\[1\] >> 8\) == 0x687507u", 'gnm-path prepareFlip tail predicate')

# File-scope definition (a function-local all-zero k_nop64_pkt also exists; the vout helpers use this one).
k_nop = re.search(r'^static const uint32_t k_nop64_pkt\[64\] = \{[^\n]*\};', text, re.M)[0]
out = ROOT / 'build/tests'
out.mkdir(parents=True, exist_ok=True)
source = out / 'vout_gpu_flip.c'
source.write_text('''#include <stdint.h>
extern int strcmp(const char *, const char *);
extern char *strcpy(char *, const char *);
#define PKT3(op, nbody, st) (0xC0000000u | (((uint32_t)(nbody) - 1u) << 16) | ((uint32_t)(op) << 8) | ((uint32_t)(st) << 1))
static char g_title_id[16] = "CUSA00000";
static int g_submit_free;
''' + k_nop + '\n' + function('vout_gpu_flip_title') + '\n' + function('vout_prepare_flip_tail') + '''
static int waits, on_time;
static int canvas_wait_screen(uint32_t slot, uint32_t seq) { (void)slot; (void)seq; waits++; return on_time; }
/* 0: the game's buffer alone, 1: the pair with the copy, 2: the pair with the game's buffer */
static int shown(int canvas, int gpu, int copy, int rc)
{
    const int g_canvas_mode = canvas, gpu_flip = gpu; const int32_t s_rc = rc; const uint32_t slot = 1u, vf = 9u, u_idx = 0u;
    uint32_t flip_idx = 5u, show_idx = copy ? 7u : 0u; int second_flip = 1, third_flip = 0;
    waits = 0;
    ''' + wait_block + '''
    if (!second_flip) return flip_idx == 0u && show_idx == 0u && !third_flip ? 0 : -1;
    return flip_idx != 5u ? -1 : show_idx == 7u ? 1 : 2;
}
/* one frame of a title that is not CUSA06381: what goes out, in its order. S our list by the CPU, F the CPU flip, G our list with the flip behind it */
static char sent[8]; static int nsent, gpu_refuses;
static void put(char c) { sent[nsent++] = c; sent[nsent] = 0; }
static int32_t vout_submit_dcb(uint32_t *l, uint32_t n) { (void)l; (void)n; put('S'); return 0; }
static int32_t vo_submit_flip_raw(int32_t h, int32_t i, uint32_t m, int64_t a) { (void)h; (void)m; (void)a; put(i == 3 ? 'F' : '?'); return 0; }
static int32_t vout_submit_and_flip(uint32_t *l, uint32_t n, int32_t h, uint32_t i, uint32_t m, int64_t a)
{
    (void)h; (void)m; (void)a;
    put(i == 3u && l[n - 64u] == 0xC03E1000u && l[n - 63u] == 0x68750777u ? 'G' : '?');   /* the driver looks for the tail at the end of the list */
    return gpu_refuses ? -5 : 0;
}
#define lg(...) ((void)0)
static const char *frame(int canvas, int pair, int built, int tail)
{
    static uint32_t list[200];
    const int g_canvas_mode = canvas, cv_built = built, second_flip = pair, third_flip = 0, g_pcopy_on = 0; const void *dcb8 = list; uint32_t *mine = list;
    const uint32_t n = tail ? 164u : 100u, u_idx = 3u, show_idx = 3u, flip_idx = 3u, mode = 1u; const int32_t handle = 1; const int64_t arg = 7;
    for (int i = 0; i < 200; i++) list[i] = 0x11u;
    if (tail) for (int i = 0; i < 64; i++) list[100 + i] = k_nop64_pkt[i];
    nsent = 0; sent[0] = 0;
    ''' + send_block + '''
    (void)s_rc; (void)vr1; (void)g_pcopy_on; (void)dcb8; (void)show_idx; (void)u_idx;
    return sent;
}
int main(void)
{
    if (strcmp(frame(0, 0, 0, 1), "SF") || strcmp(frame(1, 0, 0, 1), "SF")) return 20;   // the plate alone, classic and canvas: never a flip of the GPU
    if (strcmp(frame(0, 1, 0, 1), "SF") || strcmp(frame(1, 1, 1, 1), "SF")) return 21;   // a pair: as before, the CPU waits for it (below)
    if (strcmp(frame(1, 0, 1, 1), "SF") || strcmp(frame(0, 0, 0, 0), "SF")) return 22;   // a canvas list, or one without our placeholder
    g_submit_free = 2;                                                                   // submit_hold 0: nobody waits, so the pair's flip goes behind the list too
    if (strcmp(frame(0, 1, 0, 1), "G") || strcmp(frame(1, 1, 1, 1), "G") || strcmp(frame(1, 1, 1, 0), "SF")) return 24;
    if (strcmp(frame(0, 0, 0, 1), "SF") || strcmp(frame(1, 0, 0, 1), "SF")) return 25;   // the plate alone there as well
    gpu_refuses = 1; if (strcmp(frame(0, 1, 0, 1), "GSF")) return 23;                    // refused: list and flip by the CPU, no frame is lost
    g_submit_free = 0; gpu_refuses = 0;
    on_time = 1; if (shown(0, 0, 1, 0) != 1 || waits != 1) return 10;           // written in time: the pair as before
    on_time = 0; if (shown(0, 0, 1, 0) != 0 || waits != 1) return 11;           // late: neither the mid nor the copy
    if (shown(0, 0, 1, -1) != 0 || waits != 0) return 12;                      // refused by the GPU queue: nothing was written
    if (shown(0, 0, 0, 0) != 2 || shown(0, 1, 1, 0) != 1 || waits != 0) return 13;   // no copy, or flips on the GPU: no wait
    if (vout_gpu_flip_title()) return 1;
    strcpy(g_title_id, "CUSA06381");
    if (!vout_gpu_flip_title()) return 2;
    // Titles verified on the CPU-flip path must keep it.
    const char *keep[] = { "CUSA05571", "CUSA08809", "CUSA07820", "CUSA10249", "CUSA00552" };
    for (unsigned i = 0; i < sizeof(keep) / sizeof(keep[0]); i++) {
        strcpy(g_title_id, keep[i]);
        if (vout_gpu_flip_title()) return 3;
    }
    uint32_t t64[64];
    for (int i = 0; i < 64; i++) t64[i] = 0xDEADBEEFu;
    vout_prepare_flip_tail(t64);
    if (t64[0] != k_nop64_pkt[0] || t64[0] != 0xC03E1000u) return 4;          // NOP header covering all 64 dwords
    if (t64[1] != 0x68750777u || (t64[1] >> 8) != 0x687507u) return 5;         // prepareFlip marker
    for (int i = 2; i < 64; i++) if (t64[i] != 0u) return 6;                   // driver-owned space, zeroed
    return 0;
}
''', encoding='utf-8')
bitcode = out / 'vout_gpu_flip.bc'
llvm = pathlib.Path(cfg['llvm_bin'])
subprocess.run([str(llvm / 'clang.exe'), '--target=x86_64-pc-windows-msvc', '-O0', '-fno-builtin',
                '-emit-llvm', '-c', str(source), '-o', str(bitcode)], check=True)
subprocess.run([str(llvm / 'lli.exe'), '--dlopen=msvcrt.dll', str(bitcode)], check=True)
print('vout gpu flip: CUSA06381-only gate, prepareFlip placeholder, CPU fallbacks and the CPU flip of the plate passed')
